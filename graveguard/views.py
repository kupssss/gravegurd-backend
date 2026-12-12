import io
import json
import math
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote
from django.contrib import messages
from django.shortcuts import redirect
from django.core.exceptions import ValidationError

from functools import wraps

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from .models import (
    AdminCredential,
    AdminLog,
    AuthToken,         
    LeaseOutcome,
    MemorialRecord,
    Payment,
    PlotInspection,
    Registration,
    Ticket,             
    TicketReply,       
    parse_human_date,
    term_number_from_death_text,
    GENDER_OR_NONE,
    CIVIL_STATUS_CHOICES,
    ID_TYPE_CHOICES,
    RELATION_CHOICES,
    PROOF_DOC_CHOICES,
    RESERVE_FOR_CHOICES,
    PAYMENT_METHOD_CHOICES,
    CLUSTER_PREF_CHOICES,
)

from .analytics_engine import (
    RISK_RULES,
    analyze_all,
    collections_history,
    data_readiness,
    fit_forecast,
    forecast_renewals,
    shift_month,
    summarize_risk,
)

MAX_ATTEMPTS = 3
LOCKOUT_MINUTES = 15
SESSION_TIMEOUT_MINUTES = 30
SESSION_KEY = "admin_id"

STATUS_CHOICES = ("occupied", "reserved", "vacant")
ADMIN_ROLES = ("admin", "staff")


# ------------------------------------------------------------
# Public pages
# ------------------------------------------------------------

def home(request):
    return render(request, "home.html")


def how_it_works(request):
    return render(request, "pages/how-it-works.html")


def about_the_project(request):
    return render(request, "pages/about-the-project.html")


def about_us(request):
    return render(request, "pages/about-us.html")


def download(request):
    return render(request, "pages/download.html")



import os
from django.conf import settings
from django.http import FileResponse, Http404

def download_apk(request):
    apk_path = os.path.join(settings.BASE_DIR, 'downloads', 'graveguard.apk')
    if not os.path.exists(apk_path):
        raise Http404("APK not found. Please contact the developers.")
    return FileResponse(
        open(apk_path, 'rb'),
        as_attachment=True,
        filename='graveguard.apk',
        content_type='application/vnd.android.package-archive'
    )


def download_apk(request):
    apk_path = os.path.join(settings.BASE_DIR, "downloads", "graveguard.apk")
    if not os.path.exists(apk_path):
        raise Http404("APK not found. Please contact the developers.")
    return FileResponse(
        open(apk_path, "rb"),
        as_attachment=True,
        filename="GraveGuard-v1.0.0.apk",
        content_type="application/vnd.android.package-archive",
    )


# ------------------------------------------------------------
# Session and auth helpers
# ------------------------------------------------------------

def _log_action(action, actor=None, target=None, note=""):
    AdminLog.objects.create(
        action=action,
        actor_username=actor.username if actor else "",
        actor_name=actor.full_name if actor else "",
        target_username=target or "",
        note=note or "",
    )


def _is_administrator(admin):
    return admin.role == "admin"


def _parse_iso(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _is_locked_out(request):
    until = _parse_iso(request.session.get("lockout_until"))
    if until is None:
        return False
    if timezone.now() < until:
        return True
    _clear_failures(request)
    return False


def _register_failure(request):
    attempts = request.session.get("failed_attempts", 0) + 1
    request.session["failed_attempts"] = attempts
    if attempts >= MAX_ATTEMPTS:
        until = timezone.now() + timedelta(minutes=LOCKOUT_MINUTES)
        request.session["lockout_until"] = until.isoformat()
        return True
    return False


def _clear_failures(request):
    request.session.pop("failed_attempts", None)
    request.session.pop("lockout_until", None)


def _load_admin(request):
    admin_id = request.session.get(SESSION_KEY)
    if not admin_id:
        return None
    try:
        return AdminCredential.objects.get(pk=admin_id)
    except AdminCredential.DoesNotExist:
        request.session.flush()
        return None


def _admin_guard(request):
    if not request.session.get(SESSION_KEY):
        return redirect("admin-login")

    last_seen = _parse_iso(request.session.get("last_seen"))
    if last_seen is not None:
        idle = timezone.now() - last_seen
        if idle > timedelta(minutes=SESSION_TIMEOUT_MINUTES):
            request.session.flush()
            return redirect("admin-login")

    request.session["last_seen"] = timezone.now().isoformat()
    return None


def _authenticate(request):
    """Return (admin, None) when signed in, or (None, redirect_response)."""
    guard = _admin_guard(request)
    if guard:
        return None, guard
    admin = _load_admin(request)
    if admin is None:
        return None, redirect("admin-login")
    return admin, None


# ------------------------------------------------------------
# Login / logout
# ------------------------------------------------------------

@never_cache
@require_http_methods(["GET", "POST"])
@csrf_protect
def admin_login(request):
    if request.session.get(SESSION_KEY):
        return redirect("admin-homepage")

    locked_context = {"error": "locked", "lockout_minutes": LOCKOUT_MINUTES}

    if _is_locked_out(request):
        return render(request, "pages/adminlogin.html", locked_context)

    error = None

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")

        if not username or not password:
            error = "empty"
        else:
            credential = AdminCredential.objects.filter(username=username).first()

            if credential is None or not credential.check_password(password):
                _log_action("login_failed", note=f"username: {username}")
                if _register_failure(request):
                    return render(request, "pages/adminlogin.html", locked_context)
                error = "invalid"
            else:
                _clear_failures(request)
                request.session.cycle_key()
                request.session[SESSION_KEY] = credential.id
                request.session["admin_username"] = credential.username
                request.session["admin_role"] = credential.role
                request.session["admin_name"] = credential.full_name
                request.session["last_seen"] = timezone.now().isoformat()
                _log_action("login", actor=credential, note="signed in")
                return redirect("admin-homepage")

    return render(request, "pages/adminlogin.html", {
        "error": error,
        "attempts_left": MAX_ATTEMPTS - request.session.get("failed_attempts", 0),
    })


def admin_logout(request):
    admin = _load_admin(request)
    if admin:
        _log_action("logout", actor=admin, note="signed out")
    request.session.flush()
    return redirect("admin-login")


# ------------------------------------------------------------
# Dashboard
# ------------------------------------------------------------

@never_cache
def admin_homepage(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    today = timezone.localdate()

    total_graves = MemorialRecord.objects.count()
    pending_verifications = (
        MemorialRecord.objects
        .filter(verified=False)
        .exclude(status="vacant")
        .count()
    )
    payments_this_year = (
        Payment.objects
        .filter(paid_on__year=today.year)
        .aggregate(total=Sum("amount"))["total"] or 0
    )
    renewals_due = (
        MemorialRecord.objects
        .filter(
            next_due_date__gte=today,
            next_due_date__lte=today + timedelta(days=30),
        )
        .exclude(status="vacant")
        .count()
    )

    cluster_rows = list(
        MemorialRecord.objects
        .values("cluster")
        .annotate(
            total=Count("id"),
            vacant=Count("id", filter=Q(status="vacant")),
        )
        .order_by("cluster")
    )

    total_plots = sum(row["total"] for row in cluster_rows)
    total_available = sum(row["vacant"] for row in cluster_rows)
    total_occupied = total_plots - total_available

    vacancy_snapshot = []
    for row in cluster_rows:
        occupied = row["total"] - row["vacant"]
        occupied_pct = round(occupied / row["total"] * 100) if row["total"] else 0
        vacancy_snapshot.append({
            "name": f"Cluster {row['cluster']}",
            "available": row["vacant"],
            "total": row["total"],
            "pct": 100 - occupied_pct,
            "occupied_pct": occupied_pct,
        })

    overall_pct = round(total_occupied / total_plots * 100) if total_plots else 0

    # --- Chart data: monthly payments for current year ---
    monthly_payments = [0] * 12
    for month, amount in (
        Payment.objects
        .filter(paid_on__year=today.year)
        .values_list("paid_on__month", "amount")
    ):
        monthly_payments[month - 1] += float(amount)

    # --- Chart data: monthly new records for current year ---
    monthly_records = [0] * 12
    for (month,) in (
        MemorialRecord.objects
        .filter(created_at__year=today.year)
        .values_list("created_at__month")
    ):
        monthly_records[month - 1] += 1

    # --- Chart data: status breakdown ---
    status_breakdown = {
        "Occupied": MemorialRecord.objects.filter(status="occupied").count(),
        "Reserved": MemorialRecord.objects.filter(status="reserved").count(),
        "Vacant": MemorialRecord.objects.filter(status="vacant").count(),
    }

    # --- Chart data: per-cluster comparison ---
    cluster_labels = [v["name"] for v in vacancy_snapshot]
    cluster_available = [v["available"] for v in vacancy_snapshot]
    cluster_occupied = [v["total"] - v["available"] for v in vacancy_snapshot]

    return render(request, "pages/admin-homepage.html", {
        "admin": admin,
        "total_graves": total_graves,
        "pending_verifications": pending_verifications,
        "payments_this_year": payments_this_year,
        "available_plots": total_available,
        "total_clusters": len(cluster_rows),
        "renewals_due": renewals_due,
        "vacancy_snapshot": vacancy_snapshot,
        "total_available": total_available,
        "total_occupied": total_occupied,
        "total_plots": total_plots,
        "overall_pct": overall_pct,
        "recent_feed": _build_recent_feed(limit=8),
        # Chart data
        "chart_months": ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        "chart_monthly_payments": monthly_payments,
        "chart_monthly_records": monthly_records,
        "chart_status_labels": list(status_breakdown.keys()),
        "chart_status_values": list(status_breakdown.values()),
        "chart_cluster_labels": cluster_labels,
        "chart_cluster_available": cluster_available,
        "chart_cluster_occupied": cluster_occupied,
    })


FEED_KINDS = {
    "login": ("login", "→"),
    "logout": ("login", "←"),
    "login_failed": ("remove", "!"),
    "admin_added": ("add", "+"),
    "admin_deleted": ("remove", "−"),
    "record_added": ("add", "+"),
    "record_updated": ("info", "·"),
    "record_deleted": ("remove", "−"),
    "payment_recorded": ("add", "₱"),
    "vacancy_updated": ("info", "·"),
}


def _build_recent_feed(limit=8):
    feed = []
    for log in AdminLog.objects.order_by("-created_at")[:limit]:
        kind, mark = FEED_KINDS.get(log.action, ("info", "·"))

        meta = []
        if log.actor_name:
            meta.append(log.actor_name)
        if log.target_username:
            meta.append(f"→ {log.target_username}")
        if log.note:
            meta.append(log.note)

        feed.append({
            "kind": kind,
            "mark": mark,
            "title": log.get_action_display(),
            "meta": " · ".join(meta),
            "time": log.created_at,
        })
    return feed


# ------------------------------------------------------------
# Analytics
# ------------------------------------------------------------


def _parse_range(raw):
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 30
    return n if n in (30, 90, 365) else 30


def _shift_month(d, months):
    index = d.year * 12 + (d.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def _build_line_points(series, max_val, x0=60, x1=780, y0=40, y1=280):
    if not series:
        return ""
    step = (x1 - x0) / max(len(series) - 1, 1)
    points = []
    for i, point in enumerate(series):
        ratio = point["count"] / max_val if max_val else 0
        points.append(f"{x0 + i * step:.1f},{y1 - ratio * (y1 - y0):.1f}")
    return " ".join(points)


def _build_x_labels(series, count=5, x0=60, x1=780):
    if not series:
        return []
    n = len(series)
    step = (x1 - x0) / max(n - 1, 1)
    labels = []
    for i in range(count):
        idx = round(i * (n - 1) / (count - 1))
        labels.append({
            "x": x0 + idx * step,
            "label": series[idx]["date"].strftime("%b %d"),
        })
    return labels


def _build_y_labels(max_val, count=5, y0=40, y1=280):
    labels = []
    for i in range(count):
        ratio = 1 - i / (count - 1)
        labels.append({
            "y": y1 - ratio * (y1 - y0),
            "label": str(round(max_val * ratio)),
        })
    return labels


def _build_y_labels_currency(max_val, count=5, y0=40, y1=220):
    labels = []
    for i in range(count):
        ratio = 1 - i / (count - 1)
        val = max_val * ratio
        text = f"₱{val / 1000:.0f}k" if val >= 1000 else f"₱{val:.0f}"
        labels.append({"y": y1 - ratio * (y1 - y0), "label": text})
    return labels


def _build_bar_rects(cluster_rows, max_val, x0=40, y_base=190, y_top=30, bar_w=22):
    if not cluster_rows:
        return []
    slot = (390 - x0) / len(cluster_rows)
    bars = []
    for i, row in enumerate(cluster_rows):
        ratio = row["total"] / max_val if max_val else 0
        height = ratio * (y_base - y_top)
        bars.append({
            "x": x0 + i * slot + (slot - bar_w) / 2,
            "y": y_base - height,
            "width": bar_w,
            "height": max(height, 2),
            "label": f"C{row['cluster']}",
            "value": row["total"],
        })
    return bars


def _build_area_paths(series, max_val, x0=60, x1=780, y0=40, y1=220):
    if not series:
        return {"line": "", "area": ""}
    step = (x1 - x0) / max(len(series) - 1, 1)
    pts = []
    for i, point in enumerate(series):
        ratio = point["total"] / max_val if max_val else 0
        pts.append((x0 + i * step, y1 - ratio * (y1 - y0)))
    line = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"{line} L{pts[-1][0]:.1f},{y1} L{pts[0][0]:.1f},{y1} Z"
    return {"line": line, "area": area}


# ---------- small formatting helpers (dates always carry the year) ----------

def _month_full(d):
    """November 2026"""
    return f"{d:%B} {d.year}"


def _month_year(d):
    """Nov 2026"""
    return f"{d:%b} {d.year}"


def _short_month(d):
    """Kept for older callers. Now includes the full year."""
    return _month_year(d)


def _date_label(d):
    """Nov 5, 2026"""
    return f"{d:%b} {d.day}, {d.year}"


def _peso(value):
    return f"₱{float(value or 0):,.0f}"


def _money_short(val):
    """₱1.5M, ₱12.5k, ₱800  (for chart axes)."""
    if val >= 1_000_000:
        return f"₱{val / 1_000_000:.1f}M".replace(".0M", "M")
    if val >= 1000:
        return f"₱{val / 1000:.1f}k".replace(".0k", "k")
    return f"₱{val:,.0f}"


def _nice_max(value):
    """Round a chart maximum up to a tidy number so axis labels are readable."""
    if not value or value <= 0:
        return 5000.0
    magnitude = 10 ** math.floor(math.log10(value))
    for m in (2, 4, 8, 10):
        if value <= m * magnitude:
            return float(m * magnitude)
    return float(10 * magnitude)


def _build_y_labels_money(max_val, count=5, y0=40, y1=220):
    labels = []
    for i in range(count):
        ratio = 1 - i / (count - 1)
        y = y1 - ratio * (y1 - y0)
        labels.append({
            "y": f"{y:.1f}",
            "ty": f"{y + 4:.1f}",   # baseline for the label text
            "label": _money_short(max_val * ratio),
        })
    return labels


# ---------- predictive chart helpers ----------

def _build_forecast_chart(hist_rows, fc_rows, x0=60, x1=780, y0=40, y1=220, vw=800.0, vh=240.0):
    """
    hist_rows : [{"date", "value", "count", "note"}]  past months (actual)
    fc_rows   : [{"date", "value", "note"}]            next months (forecast)
    Returns everything the template needs, including hover data for every month.
    """
    rows = [dict(r, kind="actual") for r in hist_rows] + [dict(r, kind="forecast") for r in fc_rows]
    n = len(rows)
    if not n:
        return {
            "points": [], "actual": "", "forecast": "", "x_labels": [],
            "y_labels": _build_y_labels_money(5000.0),
            "has_history": False, "has_actual_line": False, "has_forecast": False,
            "split_x": f"{x0:.1f}", "split_pct": "7.5", "region_w": "0",
            "forecast_total": 0.0,
        }

    step = (x1 - x0) / max(n - 1, 1)
    max_val = _nice_max(max(r["value"] for r in rows))

    coords = []
    points = []
    previous = None
    for i, r in enumerate(rows):
        x = x0 + i * step
        y = y1 - (r["value"] / max_val) * (y1 - y0)
        coords.append((x, y))

        if previous is None:
            change = ""
        else:
            diff = r["value"] - previous["value"]
            before = _month_full(previous["date"])
            if abs(diff) < 0.5:
                change = f"No change from {before}."
            else:
                change = f"{'Up' if diff > 0 else 'Down'} {_peso(abs(diff))} from {before}."

        detail_rows = [["Amount", _peso(r["value"])]]
        if r["kind"] == "actual":
            count = r.get("count") or 0
            detail_rows.append(["Payments recorded", str(count)])
            badge, badge_class = "Actual", "is-actual"
        else:
            badge, badge_class = "Forecast", "is-forecast"

        note = " ".join(part for part in (r.get("note", ""), change) if part)
        points.append({
            "title": _month_full(r["date"]),
            "badge": badge,
            "badge_class": badge_class,
            "rows_json": json.dumps(detail_rows, ensure_ascii=False),
            "note": note,
            "left_pct": f"{max(x - step / 2, 0) / vw * 100:.3f}",
            "w_pct": f"{step / vw * 100:.3f}",
            "y_pct": f"{y / vh * 100:.3f}",
        })
        previous = r

    n_hist = len(hist_rows)
    actual = ""
    if n_hist:
        actual = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in coords[:n_hist])

    forecast_path = ""
    if fc_rows:
        start = coords[n_hist - 1:] if n_hist else coords
        forecast_path = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in start)

    split_x = coords[n_hist - 1][0] if n_hist else x0

    x_labels = []
    for i, r in enumerate(rows):
        if (n - 1 - i) % 2 == 0:          # always labels the last month
            x_labels.append({"x": f"{coords[i][0]:.1f}", "label": _month_year(r["date"])})

    return {
        "points": points,
        "actual": actual,
        "forecast": forecast_path,
        "has_history": any(r["value"] for r in hist_rows),
        "has_actual_line": bool(n_hist),
        "has_forecast": bool(fc_rows),
        "split_x": f"{split_x:.1f}",
        "split_pct": f"{split_x / vw * 100:.2f}",
        "region_w": f"{max(x1 - split_x, 0):.1f}",
        "x_labels": x_labels,
        "y_labels": _build_y_labels_money(max_val),
        "forecast_total": sum(r["value"] for r in fc_rows),
    }


def _build_renewal_bars(buckets, x0=60, x1=780, y_base=220, y_top=40, vw=800.0, vh=240.0):
    """Three overlapping bars per month: everyone pays (back), expected, conservative (front)."""
    if not buckets:
        return {"bars": [], "x_labels": [], "y_labels": _build_y_labels_money(5000.0), "has_data": False}

    max_val = _nice_max(max((b["optimistic"] for b in buckets), default=0.0))
    slot = (x1 - x0) / len(buckets)
    bar_w = min(20.0, slot * 0.62)
    span = y_base - y_top

    def h(v):
        return max((v / max_val) * span, 0.0)

    bars = []
    x_labels = []
    for i, b in enumerate(buckets):
        slot_x = x0 + i * slot
        x = slot_x + (slot - bar_w) / 2
        opt_h, exp_h, con_h = h(b["optimistic"]), h(b["expected"]), h(b["conservative"])
        full = _month_full(b["date"])

        detail_rows = [
            ["Leases ending", str(b["count"])],
            ["Everyone pays", _peso(b["optimistic"])],
            ["Expected", _peso(b["expected"])],
            ["Conservative", _peso(b["conservative"])],
        ]
        note = (
            "" if b["count"]
            else "No lease ends this month, so no renewal fee falls due."
        )
        bars.append({
            "x": f"{x:.1f}",
            "w": f"{bar_w:.1f}",
            "opt_y": f"{y_base - opt_h:.1f}", "opt_h": f"{opt_h:.1f}",
            "exp_y": f"{y_base - exp_h:.1f}", "exp_h": f"{exp_h:.1f}",
            "con_y": f"{y_base - con_h:.1f}", "con_h": f"{con_h:.1f}",
            "title": full,
            "rows_json": json.dumps(detail_rows, ensure_ascii=False),
            "note": note,
            "left_pct": f"{slot_x / vw * 100:.3f}",
            "w_pct": f"{slot / vw * 100:.3f}",
            "y_pct": f"{(y_base - opt_h) / vh * 100:.3f}",
        })
        if i % 3 == 0:
            x_labels.append({"x": f"{x + bar_w / 2:.1f}", "label": _month_year(b["date"])})

    return {
        "bars": bars,
        "x_labels": x_labels,
        "y_labels": _build_y_labels_money(max_val),
        "has_data": any(b["optimistic"] for b in buckets),
    }


# ---------- risk list + detail modal helpers ----------

RISK_LEVEL_TEXT = {
    "high": (
        "Several signs add up on this lease at the same time, so the system ranks it near the top "
        "of the follow-up list. High does not mean the family will not renew. It means an early, "
        "friendly contact is worth the office's time."
    ),
    "medium": (
        "A few signs are present, but not enough to be a strong concern. A reminder before the lease "
        "ends is usually enough."
    ),
    "low": (
        "Very few signs were found. This lease is only on the list because the list always shows the "
        "ten highest scores."
    ),
}

RISK_ACTIONS = {
    "high": [
        "Contact the family early, in person or by phone, and ask whether they need any help with the renewal steps.",
        "Explain the renewal fee, the due date, and where to pay, in plain words.",
        "Check that the contact details on file are still correct.",
        "Follow the cemetery's notice period and policy. Never act on the score alone.",
    ],
    "medium": [
        "Send a friendly reminder a few months before the lease ends.",
        "Confirm the contact details on file are still correct.",
    ],
    "low": [
        "No special action is needed. Keep the usual reminder schedule.",
    ],
}

_REASON_GLOSS = (
    (("no inspection", "unknown", "not inspected"),
     "No recent plot inspection is on file, so the system could not see how the plot is being looked after. "
     "A small penalty is added for the unknown. It says nothing about the family."),
    (("overdue", "past due", "lapsed", "already ended", "expired"),
     "The lease end date has already passed and no renewal is on record yet."),
    (("not paid", "unpaid", "no payment", "outstanding"),
     "The office has no payment on record for the current lease term."),
    (("ends in", "ending", "due within", "due soon", "days left", "months left", "expires", "within a year"),
     "The lease end date is close, so a renewal decision is coming up soon."),
    (("clean",),
     "At the last inspection the plot looked less tidy than most. Plots that are cleaned and visited tend to be renewed more often."),
    (("flower", "candle", "offering"),
     "Few flowers or candles were seen at the last inspection. Regular offerings usually go with an engaged family."),
    (("plaque",),
     "The plaque looked worn or damaged at the last inspection."),
    (("renewal", "renewed", "previous term"),
     "This reflects what has happened with earlier lease terms on this plot."),
    (("verified", "ledger"),
     "The record has not yet been checked against the physical grave and the paper ledger."),
    (("age", "years since"),
     "This reflects how long it has been since the burial."),
)


def _reason_gloss(text):
    lowered = text.lower()
    for keywords, gloss in _REASON_GLOSS:
        if any(k in lowered for k in keywords):
            return gloss
    return ""


def _reason_items(a):
    """Turn whatever the analyser stored into [{'text', 'plain', 'points'}]."""
    items = []
    raw = a.get("reasons")
    if isinstance(raw, (list, tuple)):
        for entry in raw:
            text, pts = "", None
            if isinstance(entry, str):
                text = entry
            elif isinstance(entry, dict):
                text = str(entry.get("text") or entry.get("label") or entry.get("reason") or "")
                pts = entry.get("points", entry.get("pts"))
            elif isinstance(entry, (list, tuple)) and entry:
                text = str(entry[0])
                pts = entry[1] if len(entry) > 1 else None
            if text.strip():
                items.append((text.strip(" ."), pts))

    if not items:
        raw_text = str(a.get("reasons_text") or "")
        for part in re.split(r"[;\n]|\s·\s", raw_text):
            part = part.strip(" .")
            if part:
                items.append((part, None))

    return [
        {
            "text": text,
            "plain": _reason_gloss(text),
            "points": pts if isinstance(pts, (int, float)) and not isinstance(pts, bool) else None,
        }
        for text, pts in items
    ]


def _human_date(raw):
    """Return (label, date_or_None) from a saved text/date value."""
    if raw in (None, ""):
        return "", None
    parsed = None
    if isinstance(raw, datetime):
        parsed = raw.date()
    elif isinstance(raw, date):
        parsed = raw
    else:
        try:
            parsed = parse_human_date(str(raw).strip())
        except Exception:
            parsed = None
        if isinstance(parsed, datetime):
            parsed = parsed.date()
    if parsed:
        return f"{parsed:%B} {parsed.day}, {parsed.year}", parsed
    return str(raw), None


def _record_photo(rec):
    try:
        if rec.photo:
            return rec.photo.url
    except Exception:
        pass
    return getattr(rec, "photo_url", "") or ""


def _build_risk_list(analyses, today, limit=10):
    """
    Returns (rows, details, watch_count)
      rows    : what the table needs
      details : keyed by plot key, what the modal needs (JSON safe)
    The list always holds `limit` leases when that many are scored. Leases that meet the
    watch rule (medium/high and unpaid or due within a year) come first.
    """
    watch = [
        a for a in analyses
        if a["level"] != "low" and (a["unpaid"] or a["days_to_end"] <= 365)
    ]
    watch.sort(key=lambda a: (-a["score"], a["days_to_end"]))
    picked = watch[:limit]
    watch_count = len(picked)

    if len(picked) < limit:
        chosen = {a["plot_key"] for a in picked}
        rest = [a for a in analyses if a["plot_key"] not in chosen]
        rest.sort(key=lambda a: (-a["score"], a["days_to_end"]))
        picked += rest[:limit - len(picked)]

    keys = [a["plot_key"] for a in picked]
    records = {r.plot_key: r for r in MemorialRecord.objects.filter(plot_key__in=keys)}

    latest = {}
    ids = [r.id for r in records.values()]
    if ids:
        for item in (
            PlotInspection.objects
            .filter(memorial_id__in=ids)
            .select_related("inspected_by")
            .order_by("-inspected_on", "-created_at")
        ):
            latest.setdefault(item.memorial_id, item)

    rows = []
    details = {}
    for rank, a in enumerate(picked, start=1):
        reasons = _reason_items(a)
        days = a.get("days_to_end")
        due_date = ""
        if isinstance(days, int):
            due_date = _date_label(today + timedelta(days=days))
        amount = float(a.get("amount_due") or 0)
        level = a["level"]

        rows.append({
            "rank": rank,
            "plot_key": a["plot_key"],
            "name": a.get("name") or "",
            "term_label": a.get("term_label") or "",
            "due_text": a.get("due_text") or "",
            "due_date": due_date,
            "overdue": isinstance(days, int) and days < 0,
            "amount_due": amount,
            "level": level,
            "score": a["score"],
            "unpaid": bool(a.get("unpaid")),
            "top_reasons": reasons[:2],
            "more_reasons": max(len(reasons) - 2, 0),
            "is_watch": rank <= watch_count,
        })

        rec = records.get(a["plot_key"])
        birth_label = death_label = status_label = ""
        age = None
        photo = ""
        inspection = None
        if rec is not None:
            birth_label, birth = _human_date(rec.birth_date)
            death_label, death = _human_date(rec.death_date)
            if birth and death and death >= birth:
                age = death.year - birth.year - ((death.month, death.day) < (birth.month, birth.day))
            photo = _record_photo(rec)
            try:
                status_label = rec.get_status_display()
            except Exception:
                status_label = ""
            inspection = _inspection_item(latest.get(rec.id))

        details[a["plot_key"]] = {
            "plot_key": a["plot_key"],
            "name": (rec.name if rec and rec.name else a.get("name")) or "Unnamed",
            "status_label": status_label,
            "photo": photo,
            "birth": birth_label,
            "death": death_label,
            "age": age,
            "level": level,
            "level_label": level.title(),
            "score": a["score"],
            "level_text": RISK_LEVEL_TEXT.get(level, ""),
            "term_label": a.get("term_label") or "",
            "due_text": a.get("due_text") or "",
            "due_date": due_date,
            "days_to_end": days if isinstance(days, int) else None,
            "amount_due": amount,
            "unpaid": bool(a.get("unpaid")),
            "reasons": reasons,
            "inspection": inspection,
            "actions": RISK_ACTIONS.get(level, []),
            "record_url": f"{reverse('admin-graves')}?q={quote(a['plot_key'])}",
        }

    return rows, details, watch_count


@never_cache
def admin_analytics(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    today = timezone.localdate()
    this_month = today.replace(day=1)
    range_days = _parse_range(request.GET.get("range", "30"))

    live_admin_count = AdminCredential.objects.count()
    live_session_count = (
        AdminLog.objects
        .filter(action="login", created_at__gte=timezone.now() - timedelta(minutes=15))
        .values("actor_username")
        .distinct()
        .count()
    )
    live_page_views = AdminLog.objects.count()

    range_start = today - timedelta(days=range_days - 1)
    daily_map = {
        row["day"]: row["total"]
        for row in (
            AdminLog.objects
            .filter(created_at__date__gte=range_start)
            .annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(total=Count("id"))
            .order_by()
        )
    }
    traffic_series = [
        {"date": range_start + timedelta(days=i),
         "count": daily_map.get(range_start + timedelta(days=i), 0)}
        for i in range(range_days)
    ]
    traffic_max = max((p["count"] for p in traffic_series), default=0) or 1

    cluster_rows = list(
        MemorialRecord.objects
        .values("cluster")
        .annotate(total=Count("id"))
        .order_by("cluster")
    )
    cluster_max = max((row["total"] for row in cluster_rows), default=0) or 1

    non_vacant = MemorialRecord.objects.exclude(status="vacant")
    verified_count = non_vacant.filter(verified=True).count()
    pending_count = non_vacant.filter(verified=False).count()
    donut_total = verified_count + pending_count

    circumference = 2 * 3.141592653589793 * 80
    verified_share = verified_count / donut_total if donut_total else 0

    first_month = _shift_month(this_month, -11)
    monthly_map = {}
    monthly_rows = (
        Payment.objects
        .filter(paid_on__gte=first_month)
        .annotate(month=TruncMonth("paid_on"))
        .values("month")
        .annotate(total=Sum("amount"))
        .order_by()
    )
    for row in monthly_rows:
        month = row["month"]
        if isinstance(month, datetime):
            month = month.date()
        monthly_map[month.replace(day=1)] = float(row["total"])

    payment_series = []
    for i in range(12):
        month = _shift_month(first_month, i)
        payment_series.append({
            "date": month,
            "month_label": month.strftime("%b"),
            "total": monthly_map.get(month, 0.0),
        })
    payment_max = max((p["total"] for p in payment_series), default=0.0) or 1.0

    # ============================================================
    # PREDICTIVE PAYMENT ANALYTICS
    # ============================================================
    analyses, skipped = analyze_all(today)
    risk_summary = summarize_risk(analyses)
    renewal_forecast = forecast_renewals(analyses, months=24, today=today)
    renewal_chart = _build_renewal_bars(renewal_forecast["buckets"])

    hist_dates, hist_values = collections_history(today, months=24)
    fit = fit_forecast(hist_values, horizon=6, holdout=3)

    pay_counts = {}
    count_rows = (
        Payment.objects
        .filter(paid_on__gte=_shift_month(this_month, -24))
        .annotate(month=TruncMonth("paid_on"))
        .values("month")
        .annotate(n=Count("id"))
        .order_by()
    )
    for row in count_rows:
        month = row["month"]
        if isinstance(month, datetime):
            month = month.date()
        pay_counts[(month.year, month.month)] = row["n"]

    chart_dates = list(hist_dates[-12:])
    chart_values = list(hist_values[-12:])
    months_with_payments = sum(1 for v in chart_values if v)

    hist_rows = [
        {
            "date": d,
            "value": float(v or 0),
            "count": pay_counts.get((d.year, d.month), 0),
            "note": (
                f"Everything collected during {_month_full(d)}."
                if v else f"No payment was recorded in {_month_full(d)}."
            ),
        }
        for d, v in zip(chart_dates, chart_values)
    ]

    forecast_dates = [_shift_month(this_month, i) for i in range(6)]
    forecast_rows = []
    forecast_source = "none"

    if fit["usable"]:
        forecast_source = "trend"
        for d, v in zip(forecast_dates, fit["values"]):
            forecast_rows.append({
                "date": d,
                "value": float(v),
                "note": "Estimate based on the pattern of past monthly collections.",
            })
    else:
        by_month = {(b["date"].year, b["date"].month): b for b in renewal_forecast["buckets"]}
        schedule_rows = []
        for d in forecast_dates:
            b = by_month.get((d.year, d.month))
            if b and b["count"]:
                note = (
                    f"{b['count']} lease{'s' if b['count'] != 1 else ''} end this month. "
                    "Expected = lease fee × the chance each family renews."
                )
            else:
                note = "No lease ends this month, so no renewal fee is expected."
            schedule_rows.append({
                "date": d,
                "value": float(b["expected"]) if b else 0.0,
                "note": note,
            })
        if any(r["value"] for r in schedule_rows):
            forecast_source = "schedule"
            forecast_rows = schedule_rows

    forecast_chart = _build_forecast_chart(hist_rows, forecast_rows)

    forecast_info = {
        "source": forecast_source,
        "months_with_payments": months_with_payments,
        "months_needed": 4,
        "total": forecast_chart["forecast_total"],
        "first": _month_year(forecast_dates[0]),
        "last": _month_year(forecast_dates[-1]),
        "hist_first": _month_year(chart_dates[0]) if chart_dates else "",
        "hist_last": _month_year(chart_dates[-1]) if chart_dates else "",
    }

    forecast_accuracy = {
        "usable": fit["usable"],
        "method_label": fit["method_label"],
        "wape_pct": round(fit["wape"] * 100) if fit["wape"] is not None else None,
        "note": fit["note"],
        "forecast_total": sum(fit["values"]) if fit["usable"] else 0.0,
    }

    example_bucket = next((b for b in renewal_forecast["buckets"] if b["count"]), None)
    renewal_example = None
    if example_bucket:
        renewal_example = {
            "month": _month_full(example_bucket["date"]),
            "count": example_bucket["count"],
            "optimistic": example_bucket["optimistic"],
            "expected": example_bucket["expected"],
            "conservative": example_bucket["conservative"],
        }

    end12 = today + timedelta(days=365)
    end24 = today + timedelta(days=730)
    renewal_periods = {
        "p12": f"{_date_label(today)} to {_date_label(end12)}",
        "p24": f"{_date_label(today)} to {_date_label(end24)}",
    }

    risk_rows, risk_detail, watch_count = _build_risk_list(analyses, today, limit=10)

    readiness = data_readiness(analyses, skipped, hist_values)

        # ============================================================
    # EXCEL EXPORT PAYLOAD
    # ============================================================
    export_data = {
        "generated_on": timezone.localtime().strftime("%Y-%m-%d %H:%M:%S"),
        "kpis": [
            {
                "label": "Expected renewals next 12 months (PHP)",
                "value": float(renewal_forecast["totals12"]["expected"]),
            },
            {
                "label": "Outstanding now (PHP)",
                "value": float(renewal_forecast["outstanding"]["amount"]),
            },
            {
                "label": "High-risk leases",
                "value": risk_summary["high"],
            },
            {
                "label": "Total scored leases",
                "value": risk_summary["total"],
            },
        ],
        "forecast": [
            {
                "month": p.get("title", ""),
                "amount": float(p.get("value", 0)),
            }
            for p in forecast_chart.get("points", [])
        ],
        "renewal_scenarios": [
            {
                "period": "Next 12 months",
                "leases_ending": renewal_forecast["totals12"]["count"],
                "conservative": float(renewal_forecast["totals12"]["conservative"]),
                "expected": float(renewal_forecast["totals12"]["expected"]),
                "optimistic": float(renewal_forecast["totals12"]["optimistic"]),
            },
            {
                "period": "Next 24 months",
                "leases_ending": renewal_forecast["totals24"]["count"],
                "conservative": float(renewal_forecast["totals24"]["conservative"]),
                "expected": float(renewal_forecast["totals24"]["expected"]),
                "optimistic": float(renewal_forecast["totals24"]["optimistic"]),
            },
        ],
        "risk_leases": [
            {
                "rank": r["rank"],
                "plot_key": r["plot_key"],
                "name": r.get("name") or "",
                "term": r.get("term_label", ""),
                "due_date": r.get("due_date") or "",
                "amount_due": float(r.get("amount_due", 0)),
                "risk_level": r.get("level", ""),
                "risk_score": r.get("score", 0),
                "top_reasons": "; ".join(
                    t.get("text", "") for t in r.get("top_reasons", [])
                ),
            }
            for r in risk_rows
        ],
        "records": {
            "admins": live_admin_count,
            "active_sessions": live_session_count,
            "log_entries": live_page_views,
            "verified": verified_count,
            "pending": pending_count,
            "total": donut_total,
        },
        "clusters": [
            {
                "cluster": f"Cluster {row['cluster']}",
                "graves": row["total"],
            }
            for row in cluster_rows
        ],
        "monthly_payments": [
            {
                "month": p["month_label"],
                "amount": float(p["total"]),
            }
            for p in payment_series
        ],
    }

    return render(request, "pages/admin-analytics.html", {
        "admin": admin,
        "range_days": range_days,
        "today_label": _date_label(today),

        "live_admin_count": live_admin_count,
        "live_session_count": live_session_count,
        "live_page_views": live_page_views,

        "traffic_series": traffic_series,
        "traffic_points": _build_line_points(traffic_series, traffic_max),
        "traffic_x_labels": _build_x_labels(traffic_series, count=5),
        "traffic_y_labels": _build_y_labels(traffic_max, count=5),
        "traffic_max": traffic_max,
        "has_traffic": any(p["count"] for p in traffic_series),

        "cluster_bars": _build_bar_rects(cluster_rows, cluster_max),
        "cluster_max": cluster_max,
        "has_clusters": bool(cluster_rows),

        "verified_count": verified_count,
        "pending_count": pending_count,
        "donut_total": donut_total,
        "donut_verified_dash": f"{circumference * verified_share:.2f} {circumference:.2f}",
        "donut_pending_dash": f"{circumference * (1 - verified_share):.2f} {circumference:.2f}",
        "donut_pending_offset": -circumference * verified_share,
        "has_donut": donut_total > 0,

        "payment_paths": _build_area_paths(payment_series, payment_max),
        "payment_x_labels": [
            {"x": 60 + i * (720 / 11), "label": p["month_label"]}
            for i, p in enumerate(payment_series)
        ],
        "payment_y_labels": _build_y_labels_currency(payment_max, count=5),
        "payment_max": payment_max,
        "has_payments": any(p["total"] for p in payment_series),

        # ---- predictive ----
        "pred_has_records": bool(analyses),
        "risk_summary": risk_summary,
        "renewal_forecast": renewal_forecast,
        "renewal_chart": renewal_chart,
        "renewal_example": renewal_example,
        "renewal_periods": renewal_periods,
        "forecast_chart": forecast_chart,
        "forecast_info": forecast_info,
        "forecast_accuracy": forecast_accuracy,
        "risk_rows": risk_rows,
        "risk_detail": risk_detail,
        "watch_count": watch_count,
        "readiness": readiness,
        "risk_rules": RISK_RULES,

        # ---- excel export ----
        "export_data": export_data,
    })

@never_cache
def admin_grave_delete(request, record_id):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    if not _is_administrator(admin) or request.method != "POST":
        return redirect("admin-graves")

    record = MemorialRecord.objects.filter(pk=record_id).first()
    if record is None:
        return redirect("admin-graves")

    if record.status != "vacant":
        LeaseOutcome.objects.create(
            memorial=None,
            plot_key=record.plot_key,
            deceased_name=record.name,
            term_number=term_number_from_death_text(record.death_date),
            outcome="removed",
            note="Record was deleted from the system.",
            recorded_by=admin,
        )

    _log_action(
        "record_deleted",
        actor=admin,
        note=f"{record.plot_key} · {record.name or 'Vacant'}",
    )
    record.delete()
    return redirect("admin-graves")



# ------------------------------------------------------------
# Payments
# ------------------------------------------------------------

def _amount(value):
    return f"{Decimal(value or 0):,.2f}"


def _payment_type_label(payment):
    note = (payment.note or "").lower()
    if "renewal" in note:
        return "Renewal"
    if "initial" in note or "new record" in note:
        return "New Plot"
    if "transfer" in note:
        return "Transfer"
    if "marked as paid" in note:
        return "Marked Paid"
    return "Payment"


def _ordered_payments():
    return (
        Payment.objects
        .select_related("memorial", "recorded_by")
        .order_by("-paid_on", "-recorded_at")
    )


@never_cache
def admin_payments(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    today = timezone.localdate()
    zero = Decimal("0")

    total_balance = Payment.objects.aggregate(total=Sum("amount"))["total"] or zero
    month_balance = (
        Payment.objects
        .filter(paid_on__gte=today.replace(day=1), paid_on__lte=today)
        .aggregate(total=Sum("amount"))["total"] or zero
    )
    pending_balance = (
        MemorialRecord.objects
        .filter(is_paid=False, payment_amount__isnull=False)
        .exclude(status="vacant")
        .aggregate(total=Sum("payment_amount"))["total"] or zero
    )
    receipt_count = Payment.objects.count()

    valid_methods = {code for code, _ in Payment.METHOD_CHOICES}
    method_filter = request.GET.get("method", "").strip()

    payments = _ordered_payments()
    if method_filter in valid_methods:
        payments = payments.filter(method=method_filter)

    transactions = []
    page_total = zero
    for i, p in enumerate(payments, start=1):
        memorial = p.memorial
        page_total += p.amount or zero
        transactions.append({
            "no": i,
            "date": p.paid_on,
            "receipt_no": p.receipt_no,
            "payor": memorial.name if memorial and memorial.name else "—",
            "type": _payment_type_label(p),
            "plot": memorial.plot_key if memorial else "—",
            "amount": p.amount,
            "amount_display": _amount(p.amount),
            "method": p.get_method_display(),
        })

    method_map = {
        row["method"]: row
        for row in Payment.objects.values("method").annotate(
            count=Count("id"), total=Sum("amount")
        )
    }
    method_breakdown = []
    for code, label in Payment.METHOD_CHOICES:
        row = method_map.get(code, {"count": 0, "total": 0})
        total = row["total"] or zero
        pct = float(total) / float(total_balance) * 100 if total_balance else 0
        method_breakdown.append({
            "code": code,
            "label": label,
            "count": row["count"] or 0,
            "total": float(total),
            "total_display": _amount(total),
            "pct": round(pct, 1),
        })

    latest = _ordered_payments().first()
    latest_receipt = None
    if latest:
        memorial = latest.memorial
        latest_receipt = {
            "receipt_no": latest.receipt_no,
            "date": latest.paid_on,
            "payor": memorial.name if memorial else "—",
            "type": _payment_type_label(latest),
            "plot": memorial.plot_key if memorial else "—",
            "amount": latest.amount,
            "amount_display": _amount(latest.amount),
            "method": latest.get_method_display(),
        }

    return render(request, "pages/admin-payments.html", {
        "admin": admin,
        "total_balance": total_balance,
        "total_balance_display": _amount(total_balance),
        "month_balance": month_balance,
        "month_balance_display": _amount(month_balance),
        "pending_balance": pending_balance,
        "pending_balance_display": _amount(pending_balance),
        "page_total_display": _amount(page_total),
        "receipt_count": receipt_count,
        "transactions": transactions,
        "tx_count": len(transactions),
        "method_breakdown": method_breakdown,
        "latest_receipt": latest_receipt,
        "method_filter": method_filter,
        "valid_methods": valid_methods,
    })


# ------------------------------------------------------------
# PDF helpers
# ------------------------------------------------------------

NAVY = colors.HexColor("#1a2742")
NAVY_DARK = colors.HexColor("#0f1a2e")
RED = colors.HexColor("#b83a2e")
OFF_WHITE = colors.HexColor("#f5f2ec")
MUTED = colors.HexColor("#6b6f76")
BORDER = colors.HexColor("#c9c5bd")
ZEBRA = colors.HexColor("#faf8f4")
LINE_GREY = colors.HexColor("#e9e6df")

PDF_FOOTER_ADDRESS = "Manila South Cemetery · Est. 1903 · Makati City, Metro Manila."


def _pdf_styles():
    base = getSampleStyleSheet()

    def make(name, parent="Normal", **kw):
        return ParagraphStyle(name, parent=base[parent], **kw)

    th = make("TH", fontName="Helvetica-Bold", fontSize=7.5, leading=10,
              textColor=colors.white)
    td = make("TD", fontName="Helvetica", fontSize=8, leading=11, textColor=NAVY)

    return {
        "brand": make("Brand", fontName="Helvetica-Bold", fontSize=8, leading=10,
                      textColor=MUTED, spaceAfter=2),
        "title": make("Title", parent="Title", fontName="Times-Bold", fontSize=22,
                      leading=26, textColor=NAVY, alignment=0, spaceAfter=2),
        "subtitle": make("Sub", fontName="Helvetica", fontSize=8.5, leading=11,
                         textColor=MUTED),
        "label": make("Label", fontName="Helvetica-Bold", fontSize=7.5, leading=10,
                      textColor=MUTED),
        "value": make("Value", fontName="Helvetica-Bold", fontSize=13, leading=16,
                      textColor=NAVY),
        "th": th,
        "th_right": ParagraphStyle("THR", parent=th, alignment=2),
        "td": td,
        "td_right": ParagraphStyle("TDR", parent=td, alignment=2),
        "total_label": make("TL", fontName="Helvetica-Bold", fontSize=9, leading=12,
                            textColor=colors.white, alignment=2),
        "total_value": make("TV", fontName="Times-Bold", fontSize=14, leading=16,
                            textColor=colors.white, alignment=2),
        "foot": make("Foot", fontName="Helvetica-Oblique", fontSize=7.5, leading=11,
                     textColor=MUTED, alignment=1),
    }


def _pdf_document(buffer, title):
    return SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=14 * mm, rightMargin=14 * mm,
        topMargin=16 * mm, bottomMargin=14 * mm,
        title=title,
        author="GraveGuard Records Office",
    )


def _pdf_header(width, styles, title, subtitle):
    header = Table(
        [
            [Paragraph("MANILA SOUTH CEMETERY · RECORDS OFFICE", styles["brand"])],
            [Paragraph(title, styles["title"])],
            [Paragraph(subtitle, styles["subtitle"])],
        ],
        colWidths=[width],
    )
    header.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    return [
        header,
        Spacer(1, 4),
        HRFlowable(width="100%", thickness=2, color=RED, spaceBefore=0, spaceAfter=10),
    ]


def _pdf_summary(width, styles, items):
    summary = Table(
        [
            [Paragraph(label, styles["label"]) for label, _ in items],
            [Paragraph(value, styles["value"]) for _, value in items],
        ],
        colWidths=[width / len(items)] * len(items),
    )
    summary.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), OFF_WHITE),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE_GREY),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, LINE_GREY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    return summary


def _pdf_grid(rows, col_widths, padding):
    table = Table(rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), padding),
        ("RIGHTPADDING", (0, 0), (-1, -1), padding),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE_GREY),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
    ]))
    return table


def _pdf_total_bar(width, styles, label, value):
    bar = Table(
        [[Paragraph(label, styles["total_label"]),
          Paragraph(value, styles["total_value"])]],
        colWidths=[width - 45 * mm, 45 * mm],
    )
    bar.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY_DARK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    return bar


def _pdf_footer(styles, text):
    return [
        HRFlowable(width="100%", thickness=0.6, color=BORDER, spaceBefore=0, spaceAfter=6),
        Paragraph(f"{text} {PDF_FOOTER_ADDRESS}", styles["foot"]),
    ]


def _pdf_response(doc, buffer, story, prefix):
    doc.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()

    filename = f"{prefix}_{date.today():%Y%m%d}.pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _generated_stamp():
    return f"Generated {timezone.localtime():%B %d, %Y at %I:%M %p}"


def _plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


@never_cache
def admin_payments_export(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    valid_methods = {code for code, _ in Payment.METHOD_CHOICES}
    method_filter = request.GET.get("method", "").strip()

    payments_qs = _ordered_payments()
    if method_filter in valid_methods:
        payments_qs = payments_qs.filter(method=method_filter)
    payments = list(payments_qs[:500])

    total_balance = Payment.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    receipt_count = Payment.objects.count()

    buffer = io.BytesIO()
    doc = _pdf_document(buffer, "Manila South Cemetery — Payments Ledger")
    width = doc.width
    styles = _pdf_styles()
    td, td_right = styles["td"], styles["td_right"]

    filter_note = (
        f" · Filtered: {method_filter.replace('_', ' ').title()}"
        if method_filter in valid_methods else ""
    )
    subtitle = (
        f"{_generated_stamp()} · {_plural(receipt_count, 'receipt')} on record"
        f"{filter_note}"
    )

    story = _pdf_header(width, styles, "Payments Ledger", subtitle)

    latest_receipt_no = (payments[0].receipt_no if payments else None) or "—"
    total_text = f"&#8369;{_amount(total_balance)}"
    story.append(_pdf_summary(width, styles, [
        ("TOTAL RECORDED", total_text),
        ("RECEIPTS ISSUED", f"{receipt_count:,}"),
        ("LATEST RECEIPT", latest_receipt_no),
        ("RUNNING BALANCE", total_text),
    ]))
    story.append(Spacer(1, 16))

    story.append(Paragraph("TRANSACTION LEDGER", styles["label"]))
    story.append(Spacer(1, 5))

    rows = [[
        Paragraph("No.", styles["th"]),
        Paragraph("Date", styles["th"]),
        Paragraph("Receipt", styles["th"]),
        Paragraph("Payor", styles["th"]),
        Paragraph("Type", styles["th"]),
        Paragraph("Method", styles["th"]),
        Paragraph("Plot", styles["th"]),
        Paragraph("Amount", styles["th_right"]),
    ]]

    for i, p in enumerate(payments, start=1):
        memorial = p.memorial
        rows.append([
            Paragraph(f"{i:02d}", td),
            Paragraph(p.paid_on.strftime("%b %d, %Y") if p.paid_on else "—", td),
            Paragraph(p.receipt_no or "—", td),
            Paragraph(memorial.name if memorial and memorial.name else "—", td),
            Paragraph(_payment_type_label(p), td),
            Paragraph(p.get_method_display() or "—", td),
            Paragraph(memorial.plot_key if memorial else "—", td),
            Paragraph(f"&#8369;{_amount(p.amount)}", td_right),
        ])

    if not payments:
        rows.append(
            [Paragraph("—", td), Paragraph("No transactions recorded yet", td)]
            + [Paragraph("—", td)] * 5
            + [Paragraph("&#8369;0.00", td_right)]
        )

    col_widths = [12 * mm, 24 * mm, 26 * mm, 52 * mm, 22 * mm, 28 * mm, 42 * mm, 26 * mm]
    col_widths[-1] += max(width - sum(col_widths), 0)

    story.append(_pdf_grid(rows, col_widths, padding=6))
    story.append(Spacer(1, 6))
    story.append(_pdf_total_bar(width, styles, "RUNNING BALANCE", total_text))
    story.append(Spacer(1, 14))
    story.extend(_pdf_footer(
        styles,
        "Every entry in this ledger is numbered, dated, and signed. "
        "Receipts are issued sequentially. No entry may be deleted — "
        "only corrected with a countersigned adjustment.",
    ))

    return _pdf_response(doc, buffer, story, "MSouth_Payments_Ledger")


# ------------------------------------------------------------
# Vacancy
# ------------------------------------------------------------

def _cluster_summary():
    return list(
        MemorialRecord.objects
        .values("cluster")
        .annotate(
            total=Count("id"),
            available=Count("id", filter=Q(status="vacant")),
            columns=Count("column_no", distinct=True),
        )
        .order_by("cluster")
    )


def _pct(part, whole):
    return round(part / whole * 100) if whole else 0


# How many rows to draw per cluster in the web survey map.
MAP_ROWS = 4


@never_cache
def admin_vacancy(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    cluster_rows = _cluster_summary()
    total_plots = sum(row["total"] for row in cluster_rows)
    available_plots = sum(row["available"] for row in cluster_rows)
    occupied_plots = total_plots - available_plots
    vacancy_pct = _pct(available_plots, total_plots)

    clusters = []
    for row in cluster_rows:
        occupied = row["total"] - row["available"]
        clusters.append({
            "name": f"Cluster {row['cluster']}",
            "columns": row["columns"],
            "total": row["total"],
            "available": row["available"],
            "occupied": occupied,
            "pct": _pct(occupied, row["total"]),
            "avail_pct": _pct(row["available"], row["total"]),
        })

    top_clusters = sorted(
        (c for c in clusters if c["available"]),
        key=lambda c: (-c["available"], c["name"]),
    )[:5]
    most_vacant = top_clusters[0] if top_clusters else None

    next_open = [
        {"plot_key": r["plot_key"], "cluster": f"Cluster {r['cluster']}"}
        for r in (
            MemorialRecord.objects
            .filter(status="vacant")
            .order_by("cluster", "column_no", "row_no")
            .values("cluster", "plot_key")[:8]
        )
    ]

    # Build lookups per cluster, then render only MAP_ROWS rows.
    # Each cell's state follows the mobile app:
    #   vacant                                  -> available
    #   status in (occupied, reserved) + lease_status critical -> critical
    #   status in (occupied, reserved) otherwise -> occupied
    #   no record at that position               -> unsurveyed
    lookups = defaultdict(dict)
    max_col_per_cluster = {}

    for rec in MemorialRecord.objects.all():
        key = (rec.column_no, rec.row_no)
        lookups[rec.cluster][key] = rec
        if rec.column_no > max_col_per_cluster.get(rec.cluster, 0):
            max_col_per_cluster[rec.cluster] = rec.column_no

    cluster_grids = []
    for row in cluster_rows:
        cluster_no = row["cluster"]
        lookup = lookups.get(cluster_no, {})
        c_max_col = max_col_per_cluster.get(cluster_no, 0) or 1

        grid_rows = []
        for row_no in range(1, MAP_ROWS + 1):
            cells = []
            for col_no in range(1, c_max_col + 1):
                rec = lookup.get((col_no, row_no))
                coord = f"{row_no}-{col_no:02d}"

                if rec is None:
                    cells.append({
                        "state": "unsurveyed",
                        "plot_key": "",
                        "name": "",
                        "coord": coord,
                    })
                else:
                    if rec.status == "vacant":
                        state = "available"
                    elif rec.lease_status == "critical":
                        state = "critical"
                    else:
                        state = "occupied"

                    cells.append({
                        "state": state,
                        "plot_key": rec.plot_key,
                        "name": rec.name or "",
                        "coord": coord,
                    })
            grid_rows.append({"row_no": row_no, "cells": cells})

        cluster_grids.append({
            "cluster_no": cluster_no,
            "cluster_name": f"Cluster {cluster_no}",
            "max_col": c_max_col,
            "rows": grid_rows,
            "total": row["total"],
            "available": row["available"],
        })

    return render(request, "pages/admin-vacancy.html", {
        "admin": admin,
        "total_plots": total_plots,
        "available_plots": available_plots,
        "occupied_plots": occupied_plots,
        "vacancy_pct": vacancy_pct,
        "occupancy_pct": 100 - vacancy_pct if total_plots else 0,
        "cluster_count": len(cluster_rows),
        "clusters": clusters,
        "top_clusters": top_clusters,
        "most_vacant": most_vacant,
        "next_open": next_open,
        "cluster_grids": cluster_grids,
        "has_data": total_plots > 0,
    })


@never_cache
def admin_vacancy_export(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    cluster_rows = _cluster_summary()
    cluster_count = len(cluster_rows)
    total_plots = sum(row["total"] for row in cluster_rows)
    available_plots = sum(row["available"] for row in cluster_rows)
    occupied_plots = total_plots - available_plots
    overall_pct = _pct(occupied_plots, total_plots)
    vacancy_pct = _pct(available_plots, total_plots)

    buffer = io.BytesIO()
    doc = _pdf_document(buffer, "Manila South Cemetery — Vacancy Survey")
    width = doc.width
    styles = _pdf_styles()
    td, td_right = styles["td"], styles["td_right"]

    subtitle = (
        f"{_generated_stamp()} · {_plural(total_plots, 'plot')} "
        f"across {_plural(cluster_count, 'cluster')}"
    )
    story = _pdf_header(width, styles, "Vacancy Survey", subtitle)

    story.append(_pdf_summary(width, styles, [
        ("TOTAL PLOTS", f"{total_plots:,}"),
        ("AVAILABLE", f"{available_plots:,}"),
        ("VACANCY RATE", f"{vacancy_pct}%"),
        ("OCCUPIED", f"{occupied_plots:,}"),
        ("CLUSTERS", str(cluster_count)),
    ]))
    story.append(Spacer(1, 16))

    story.append(Paragraph("VACANCY BY CLUSTER", styles["label"]))
    story.append(Spacer(1, 5))

    rows = [[
        Paragraph("Cluster", styles["th"]),
        Paragraph("Columns", styles["th_right"]),
        Paragraph("Total Plots", styles["th_right"]),
        Paragraph("Available", styles["th_right"]),
        Paragraph("Vacancy", styles["th_right"]),
        Paragraph("Occupied", styles["th_right"]),
        Paragraph("Occupancy", styles["th_right"]),
    ]]

    for row in cluster_rows:
        occupied = row["total"] - row["available"]
        rows.append([
            Paragraph(f"Cluster {row['cluster']}", td),
            Paragraph(str(row["columns"]), td_right),
            Paragraph(f"{row['total']:,}", td_right),
            Paragraph(f"{row['available']:,}", td_right),
            Paragraph(f"{_pct(row['available'], row['total'])}%", td_right),
            Paragraph(f"{occupied:,}", td_right),
            Paragraph(f"{_pct(occupied, row['total'])}%", td_right),
        ])

    if not cluster_rows:
        rows.append(
            [Paragraph("No survey data loaded yet", td)]
            + [Paragraph("—", td_right)] * 5
            + [Paragraph("0%", td_right)]
        )

    first = 60 * mm
    rest = (width - first) / 6
    story.append(_pdf_grid(rows, [first] + [rest] * 6, padding=8))
    story.append(Spacer(1, 6))
    story.append(_pdf_total_bar(width, styles, "OVERALL OCCUPANCY", f"{overall_pct}%"))
    story.append(Spacer(1, 14))
    story.extend(_pdf_footer(
        styles,
        "Plots are marked only after physical verification. A plot's status is "
        "updated by hand and countersigned by the records administrator.",
    ))

    return _pdf_response(doc, buffer, story, "MSouth_Vacancy_Survey")


# ------------------------------------------------------------
# Administrators
# ------------------------------------------------------------

def _all_admins():
    return AdminCredential.objects.order_by("last_name", "first_name")


def _unauthorized(request, admin, template):
    return render(request, template, {
        "admin": admin,
        "is_admin_role": False,
        "unauthorized": True,
        "admins": [],
        "logs": [],
    })


@never_cache
def admin_admins(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    if not _is_administrator(admin):
        return _unauthorized(request, admin, "pages/admin-admins.html")

    context = {
        "admin": admin,
        "is_admin_role": True,
        "unauthorized": False,
        "admins": _all_admins(),
        "error": None,
    }

    if request.method != "POST":
        return render(request, "pages/admin-admins.html", context)

    username = request.POST.get("username", "").strip()
    password = request.POST.get("password", "")
    first_name = request.POST.get("first_name", "").strip()
    last_name = request.POST.get("last_name", "").strip()
    role = request.POST.get("role", "staff")

    if not (username and password.strip() and first_name and last_name):
        context["error"] = "Please fill in all fields."
    elif role not in ADMIN_ROLES:
        context["error"] = "Please choose a valid role."
    elif AdminCredential.objects.filter(username=username).exists():
        context["error"] = f"The username '{username}' is already taken."
    elif len(password) < 6:
        context["error"] = "Password must be at least 6 characters."

    if context["error"]:
        return render(request, "pages/admin-admins.html", context)

    with transaction.atomic():
        new_admin = AdminCredential(
            username=username,
            first_name=first_name,
            last_name=last_name,
            role=role,
        )
        new_admin.set_password(password)
        new_admin.save()
        _log_action(
            "admin_added",
            actor=admin,
            target=username,
            note=f"{new_admin.full_name} · role {new_admin.get_role_display()}",
        )

    context["admins"] = _all_admins()
    context["success"] = f"Administrator '{new_admin.full_name}' added."
    return render(request, "pages/admin-admins.html", context)


@never_cache
def admin_delete_admin(request, admin_id):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    if not _is_administrator(admin):
        return _unauthorized(request, admin, "pages/admin-admins.html")

    if request.method != "POST":
        return redirect("admin-admins")

    target = AdminCredential.objects.filter(pk=admin_id).first()
    if target is None:
        return redirect("admin-admins")

    if target.pk == admin.pk:
        return render(request, "pages/admin-admins.html", {
            "admin": admin,
            "is_admin_role": True,
            "unauthorized": False,
            "admins": _all_admins(),
            "error": "You cannot remove your own account while signed in.",
        })

    with transaction.atomic():
        _log_action(
            "admin_deleted",
            actor=admin,
            target=target.username,
            note=f"{target.full_name} · role {target.get_role_display()}",
        )
        target.delete()

    return redirect("admin-admins")


@never_cache
def admin_logs(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    if not _is_administrator(admin):
        return _unauthorized(request, admin, "pages/admin-logs.html")

    return render(request, "pages/admin-logs.html", {
        "admin": admin,
        "is_admin_role": True,
        "unauthorized": False,
        "logs": AdminLog.objects.order_by("-created_at")[:200],
    })



_FORM_KEYS = [
    "cluster", "column_no", "row_no", "status", "name",
    "birth_date", "death_date", "quote", "notes", "photo_url",
    "payment_amount", "paid_on", "is_paid", "verified",
]


def _can_edit(admin):
    """Viewers are read-only."""
    return getattr(admin, "role", "") in ("admin", "staff")


def _fmt(d):
    return f"{d:%b} {d.day}, {d.year}" if d else ""


def _long_date(d):
    """Stored text format, e.g. 'November 12, 2018'. parse_human_date() reads it back."""
    return f"{d:%B} {d.day}, {d.year}" if d else ""


def _fmt_dt(dt):
    if not dt:
        return ""
    if timezone.is_aware(dt):
        dt = timezone.localtime(dt)
    return dt.strftime("%b %d, %Y %I:%M %p")


def _money(value):
    return f"{value:,.2f}" if value is not None else ""


def _record_payload(r):
    """Everything the detail modal and the edit modal need for one record."""
    payments = list(r.payments.all())   
    total = sum((p.amount for p in payments), Decimal("0"))
    birth = parse_human_date(r.birth_date)
    death = parse_human_date(r.death_date)

    return {
        "id": r.id,
        "plot_key": r.plot_key,
        "position": r.position,
        "cluster": r.cluster,
        "column_no": r.column_no,
        "row_no": r.row_no,
        "status": r.status,
        "status_label": r.get_status_display(),

        "name": r.name,
        "age": r.age_display,
        "birth_text": r.birth_date,
        "death_text": r.death_date,
        "birth_iso": birth.isoformat() if birth else "",
        "death_iso": death.isoformat() if death else "",
        "birth_label": _fmt(birth) or r.birth_date,
        "death_label": _fmt(death) or r.death_date,
        "quote": r.quote,
        "notes": r.notes,
        "photo": r.photo_display,
        "photo_url": r.photo_url,

        "lease_term_label": r.lease_term_label,
        "renewal_count": r.renewal_count,
        "lease_start": _fmt(r.lease_start),
        "lease_end": _fmt(r.lease_end_date),
        "time_left": r.time_left_label,
        "lease_status": r.lease_status,
        "lease_status_label": r.lease_status_label,
        "renewal_due": r.renewal_due,

        "payment_status": r.payment_status_label,
        "is_paid": r.is_paid,
        "paid_on": _fmt(r.paid_on),
        "payment_amount": _money(r.payment_amount),
        "total_paid": _money(total),
        "payment_count": len(payments),
        "payments": [
            {
                "receipt_no": p.receipt_no,
                "paid_on": _fmt(p.paid_on),
                "amount": _money(p.amount),
                "method": p.get_method_display(),
                "reference_no": p.reference_no,
                "recorded_by": p.recorded_by.full_name if p.recorded_by else "",
            }
            for p in payments
        ],

        "verified": r.verified,
        "created_by": r.created_by.full_name if r.created_by else "",
        "created_at": _fmt_dt(r.created_at),
        "updated_by": r.updated_by.full_name if r.updated_by else "",
        "updated_at": _fmt_dt(r.updated_at),
    }


def _graves_context(request, admin):
    records = (
        MemorialRecord.objects
        .select_related("created_by", "updated_by")
        .prefetch_related("payments__recorded_by")
        .order_by("cluster", "column_no", "row_no")
    )

    query = request.GET.get("q", "").strip()
    if query:
        records = records.filter(Q(name__icontains=query) | Q(plot_key__icontains=query))

    status_filter = request.GET.get("status", "").strip()
    if status_filter in STATUS_CHOICES:
        records = records.filter(status=status_filter)

    records = list(records)

    return {
        "admin": admin,
        "is_admin_role": _is_administrator(admin),
        "can_edit": _can_edit(admin),
        "records": records,
        "records_data": {str(r.id): _record_payload(r) for r in records},
        "query": query,
        "status_filter": status_filter,
        "today": date.today(),
        "error": None,
        "success": None,
        "ui_state": {"open": "", "edit_id": None},
        "form_data": {},
    }


def _graves_fail(request, context, message, mode, record_id=None):
    """Re-render the page with the modal open and the typed values restored."""
    context["error"] = message
    context["ui_state"] = {"open": mode, "edit_id": record_id}
    context["form_data"] = {k: request.POST.get(k, "") for k in _FORM_KEYS}
    return render(request, "pages/admin-graves.html", context)


def _parse_record_form(post):
    """
    Read and check the plot / deceased fields.
    Returns (data, None) on success or (None, "error message").
    Dates arrive from the calendar as YYYY-MM-DD and are stored as 'November 12, 2018'.
    """
    try:
        cluster = int(post.get("cluster", 0))
        column_no = int(post.get("column_no", 0))
        row_no = int(post.get("row_no", 0))
    except (TypeError, ValueError):
        return None, "Cluster, column, and row must be numbers."

    if min(cluster, column_no, row_no) < 1:
        return None, "Cluster, column, and row must be positive numbers."

    status = post.get("status", "occupied")
    if status not in STATUS_CHOICES:
        status = "occupied"

    birth = death = None
    if status != "vacant":
        birth_raw = post.get("birth_date", "").strip()
        death_raw = post.get("death_date", "").strip()

        if birth_raw:
            birth = parse_human_date(birth_raw)
            if not birth:
                return None, "The birth date is not a valid date."
        if death_raw:
            death = parse_human_date(death_raw)
            if not death:
                return None, "The death date is not a valid date."

        today = date.today()
        if birth and birth > today:
            return None, "The birth date cannot be in the future."
        if death and death > today:
            return None, "The death date cannot be in the future."
        if birth and death and birth > death:
            return None, "The death date cannot be before the birth date."
        if status == "occupied" and not death:
            return None, "An occupied plot needs a death date so the lease can be worked out."

    data = {
        "plot_key": f"CL{cluster}-C{column_no}-R{row_no}",
        "fields": {
            "cluster": cluster,
            "column_no": column_no,
            "row_no": row_no,
            "status": status,
            "name": post.get("name", "").strip(),
            "birth_date": _long_date(birth),
            "death_date": _long_date(death),
            "quote": post.get("quote", "").strip(),
            "notes": post.get("notes", "").strip(),
            "photo_url": post.get("photo_url", "").strip(),
            "verified": post.get("verified") == "on",
        },
    }
    return data, None


def _apply_payment_fields(record, post):
    """Copy the 'first lease paid' fields onto the record. Returns an error message or None."""
    if post.get("is_paid") != "on":
        return None

    record.is_paid = True

    amount_raw = post.get("payment_amount", "").strip()
    if amount_raw:
        try:
            record.payment_amount = Decimal(amount_raw)
        except InvalidOperation:
            return "The payment amount is not a valid number."

    paid_raw = post.get("paid_on", "").strip()
    if paid_raw:
        try:
            record.paid_on = datetime.strptime(paid_raw, "%Y-%m-%d").date()
        except ValueError:
            return "The paid-on date is not a valid date."
    return None


# graves views

INSPECTION_RATING_FIELDS = ("cleanliness", "offerings", "plaque_condition")
INSPECTION_POST_KEYS = (
    "insp_inspected_on",
    "insp_cleanliness",
    "insp_offerings",
    "insp_plaque_condition",
    "insp_notes",
)


# ============================================================
# DATE HELPERS
# birth_date / death_date are stored as TEXT (CharField), not
# DateField, so anything that needs an ISO string or a pretty
# label must parse the raw string first.
# ============================================================

def _as_date(value):
    """Return a datetime.date from a stored date string, or None.

    Handles: None, '', real date/datetime objects, and raw strings
    via parse_human_date(). Never raises.
    """
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        parsed = parse_human_date(value)
    except Exception:
        return None
    return parsed or None


def _iso_or_blank(value):
    d = _as_date(value)
    return d.isoformat() if d else ""


def _label_or_blank(value):
    d = _as_date(value)
    return f"{d:%b} {d.day}, {d.year}" if d else ""


# ============================================================
# INSPECTION HELPERS
# ============================================================

def _parse_inspection_form(post, status="occupied"):
    if status == "vacant":
        return None, None

    ratings = {}
    blanks = 0
    for field in INSPECTION_RATING_FIELDS:
        raw = (post.get(f"insp_{field}") or "").strip()
        if not raw:
            blanks += 1
            continue
        try:
            value = int(raw)
        except ValueError:
            return None, "Inspection ratings must be numbers from 1 to 5."
        if not 1 <= value <= 5:
            return None, "Inspection ratings must be from 1 to 5."
        ratings[field] = value

    if blanks == len(INSPECTION_RATING_FIELDS):
        return None, None
    if blanks:
        return None, "Fill in all three inspection ratings or leave all of them blank."

    raw_date = (post.get("insp_inspected_on") or "").strip()
    if raw_date:
        try:
            inspected_on = datetime.strptime(raw_date, "%Y-%m-%d").date()
        except ValueError:
            return None, "The inspection date is not valid."
    else:
        inspected_on = timezone.localdate()

    if inspected_on > timezone.localdate():
        return None, "The inspection date cannot be in the future."

    data = dict(ratings)
    data["inspected_on"] = inspected_on
    data["notes"] = (post.get("insp_notes") or "").strip()[:255]
    return data, None


def _upsert_inspection(record, data, admin):
    if not data or record.status == "vacant":
        return None
    inspection = record.inspections.first()
    if inspection is None:
        inspection = PlotInspection(memorial=record)
    for key, value in data.items():
        setattr(inspection, key, value)
    inspection.inspected_by = admin
    inspection.save()
    return inspection


def _inspection_item(item):
    if item is None:
        return None
    day = item.inspected_on
    return {
        "inspected_on": day.isoformat(),
        "inspected_on_label": f"{day:%b} {day.day}, {day.year}",
        "cleanliness": item.cleanliness,
        "offerings": item.offerings,
        "plaque_condition": item.plaque_condition,
        "engagement": item.engagement_score,
        "notes": item.notes,
        "by": item.inspected_by.full_name if item.inspected_by else "",
    }


def _inspection_data():
    latest = {}
    counts = defaultdict(int)
    rows = (
        PlotInspection.objects
        .select_related("inspected_by")
        .order_by("-inspected_on", "-created_at")
    )
    for item in rows:
        counts[item.memorial_id] += 1
        if item.memorial_id not in latest:
            latest[item.memorial_id] = item

    payload = {}
    for rec in MemorialRecord.objects.values("id", "plot_key", "name", "status"):
        payload[str(rec["id"])] = {
            "plot_key": rec["plot_key"],
            "name": rec["name"],
            "status": rec["status"],
            "count": counts.get(rec["id"], 0),
            "latest": _inspection_item(latest.get(rec["id"])),
        }
    return payload


def _add_inspection_context(context, request):
    context["inspection_data"] = _inspection_data()
    if request.method == "POST":
        context["inspection_form"] = {key: request.POST.get(key, "") for key in INSPECTION_POST_KEYS}
    else:
        context["inspection_form"] = {}
    return context


# ============================================================
# RECORDS PAYLOAD (feeds admin-graves.js)
# ============================================================

def _records_payload(records):
    """
    Build the JSON payload the graves page hands to admin-graves.js.

    Returns a dict keyed by str(record.id). Every field here is read by
    renderDetail() or openEditForm() in admin-graves.js, so keep the
    keys in sync with those two functions.

    birth_date / death_date / paid_on are stored as text, so they are
    parsed with _as_date() before formatting.
    """
    payload = {}
    for r in records:
        payload[str(r.id)] = {
            # --- identity / plot ---
            "id": r.id,
            "plot_key": r.plot_key,
            "cluster": r.cluster,
            "column_no": r.column_no,
            "row_no": r.row_no,
            "position": getattr(r, "position_label", "") or "",
            "status": r.status,
            "status_label": r.get_status_display(),

            # --- deceased ---
            "name": r.name or "",
            "age": getattr(r, "age_display", "") or "",
            "birth_text": r.birth_date or "",
            "birth_iso": _iso_or_blank(r.birth_date),
            "birth_label": _label_or_blank(r.birth_date),
            "death_text": r.death_date or "",
            "death_iso": _iso_or_blank(r.death_date),
            "death_label": _label_or_blank(r.death_date),
            "quote": r.quote or "",
            "notes": r.notes or "",
            "photo": r.photo.url if r.photo else "",
            "photo_url": getattr(r, "photo_url", "") or "",

            # --- lease ---
            "lease_start": getattr(r, "lease_start_label", "") or "",
            "lease_end": getattr(r, "lease_end_label", "") or "",
            "lease_status": getattr(r, "lease_status", "") or "",
            "lease_status_label": getattr(r, "lease_status_display", "") or "",
            "lease_term_label": getattr(r, "lease_term_label", "") or "",
            "renewal_count": getattr(r, "renewal_count", 0) or 0,
            "time_left": getattr(r, "time_left_label", "") or "",

            # --- payment ---
            "is_paid": bool(getattr(r, "is_paid", False)),
            "renewal_due": bool(getattr(r, "renewal_due", False)),
            "payment_status": getattr(r, "payment_status_label", "Unpaid") or "Unpaid",
            "payment_amount": getattr(r, "payment_amount_display", "") or "",
            "total_paid": getattr(r, "total_paid_display", "") or "",
            "payment_count": getattr(r, "payment_count", 0) or 0,
            "paid_on": getattr(r, "paid_on_label", "") or _label_or_blank(getattr(r, "paid_on", None)),
            "payments": [
                {
                    "receipt_no": p.receipt_no,
                    "paid_on": _label_or_blank(p.paid_on),
                    "amount": f"{p.amount:,.2f}" if p.amount is not None else "",
                    "method": p.get_method_display() if hasattr(p, "get_method_display") else (p.method or ""),
                    "reference_no": p.reference_no or "",
                    "recorded_by": p.recorded_by.full_name if getattr(p, "recorded_by", None) else "",
                }
                for p in r.payments.all().order_by("-paid_on", "-id")
            ],

            # --- verification / audit ---
            "verified": bool(r.verified),
            "created_by": r.created_by.full_name if r.created_by else "",
            "created_at": _label_or_blank(r.created_at),
            "updated_by": r.updated_by.full_name if r.updated_by else "",
            "updated_at": _label_or_blank(r.updated_at),
        }
    return payload


# ============================================================
# GRAVES LIST VIEW
# ============================================================

from django.core.paginator import Paginator
from django.db.models import Q, Count


GRAVES_PER_PAGE = 100


@never_cache
def admin_graves(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    context = _add_inspection_context(_graves_context(request, admin), request)

    if request.method != "POST":
        return _render_graves_list(request, context)

    # ---- POST (add record) ----
    if not _can_edit(admin):
        return _graves_fail(request, context, "Your account has read-only access.", "add")

    data, error = _parse_record_form(request.POST)
    if error:
        return _graves_fail(request, context, error, "add")

    if MemorialRecord.objects.filter(plot_key=data["plot_key"]).exists():
        return _graves_fail(request, context, f"The plot {data['plot_key']} already has a record.", "add")

    inspection, error = _parse_inspection_form(request.POST, data["fields"]["status"])
    if error:
        return _graves_fail(request, context, error, "add")

    record = MemorialRecord(**data["fields"], created_by=admin, updated_by=admin)

    error = _apply_payment_fields(record, request.POST)
    if error:
        return _graves_fail(request, context, error, "add")

    if request.FILES.get("photo"):
        record.photo = request.FILES["photo"]

    try:
        with transaction.atomic():
            record.save()
            _upsert_inspection(record, inspection, admin)
    except ValidationError as e:
        return _graves_fail(request, context, " ".join(e.messages), "add")

    _log_action(
        "record_added",
        actor=admin,
        note=f"{record.plot_key} · {record.name or 'Vacant'}",
    )
    return redirect("admin-graves")


def _render_graves_list(request, context):
    """GET: filter + cluster chips + paginate GRAVES_PER_PAGE per page."""
    query = (request.GET.get("q") or "").strip()
    status_filter = (request.GET.get("status") or "").strip()
    cluster_filter = (request.GET.get("cluster") or "").strip()

    base = MemorialRecord.objects.all()

    if query:
        base = base.filter(Q(name__icontains=query) | Q(plot_key__icontains=query))
    if status_filter in ("occupied", "reserved", "vacant"):
        base = base.filter(status=status_filter)

    cluster_counts = (
        base.values("cluster")
        .annotate(total=Count("id"))
        .order_by("cluster")
    )
    clusters = [
        {"number": row["cluster"], "count": row["total"]}
        for row in cluster_counts
        if row["cluster"] is not None
    ]

    if not cluster_filter and clusters:
        cluster_filter = str(clusters[0]["number"])

    qs = base.order_by("cluster", "column_no", "row_no")
    if cluster_filter.isdigit():
        qs = qs.filter(cluster=int(cluster_filter))

    paginator = Paginator(qs, GRAVES_PER_PAGE)
    page_obj = paginator.get_page(request.GET.get("page") or 1)

    page_records = list(page_obj.object_list)

    context.update({
        "records": page_records,
        "page_obj": page_obj,
        "paginator": paginator,
        "clusters": clusters,
        "cluster_filter": cluster_filter,
        "query": query,
        "status_filter": status_filter,
        "records_data": _records_payload(page_records),
    })
    return render(request, "pages/admin-graves.html", context)

@never_cache
def admin_grave_update(request, record_id):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    if request.method != "POST" or not _can_edit(admin):
        return redirect("admin-graves")

    record = MemorialRecord.objects.filter(pk=record_id).first()
    if record is None:
        return redirect("admin-graves")

    context = _add_inspection_context(_graves_context(request, admin), request)

    data, error = _parse_record_form(request.POST)
    if error:
        return _graves_fail(request, context, error, "edit", record.id)

    clash = (
        MemorialRecord.objects
        .filter(plot_key=data["plot_key"])
        .exclude(pk=record.pk)
        .exists()
    )
    if clash:
        return _graves_fail(
            request, context, f"The plot {data['plot_key']} already has a record.", "edit", record.id,
        )

    inspection, error = _parse_inspection_form(request.POST, data["fields"]["status"])
    if error:
        return _graves_fail(request, context, error, "edit", record.id)

    fields = data["fields"]

    if fields["status"] != "vacant":
        for key in ("birth_date", "death_date"):
            old = getattr(record, key)
            if not fields[key] and old and not parse_human_date(old):
                fields[key] = old

    for key, value in fields.items():
        setattr(record, key, value)
    record.updated_by = admin

    if not record.is_paid:
        error = _apply_payment_fields(record, request.POST)
        if error:
            return _graves_fail(request, context, error, "edit", record.id)

    if request.FILES.get("photo"):
        record.photo = request.FILES["photo"]

    try:
        with transaction.atomic():
            record.save()
            _upsert_inspection(record, inspection, admin)
    except ValidationError as e:
        return _graves_fail(request, context, " ".join(e.messages), "edit", record.id)

    _log_action(
        "record_updated",
        actor=admin,
        note=f"{record.plot_key} · {record.name or 'Vacant'}",
    )
    return redirect("admin-graves")


@never_cache
@require_http_methods(["POST"])
def admin_grave_inspection(request, record_id):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    if not _can_edit(admin):
        return JsonResponse({"ok": False, "error": "Your account has read-only access."}, status=403)

    record = MemorialRecord.objects.filter(pk=record_id).first()
    if record is None:
        return JsonResponse({"ok": False, "error": "The record could not be found."}, status=404)

    if record.status == "vacant":
        return JsonResponse({"ok": False, "error": "A vacant plot cannot be inspected."}, status=400)

    inspection, error = _parse_inspection_form(request.POST, record.status)
    if error:
        return JsonResponse({"ok": False, "error": error}, status=400)
    if inspection is None:
        return JsonResponse({"ok": False, "error": "Fill in all three ratings."}, status=400)

    saved = _upsert_inspection(record, inspection, admin)

    _log_action(
        "record_updated",
        actor=admin,
        note=f"{record.plot_key} · Plot inspection",
    )
    return JsonResponse({
        "ok": True,
        "inspection": _inspection_item(saved),
        "count": record.inspections.count(),
    })


@never_cache
def admin_grave_delete(request, record_id):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    if not _is_administrator(admin) or request.method != "POST":
        return redirect("admin-graves")

    record = MemorialRecord.objects.filter(pk=record_id).first()
    if record is None:
        return redirect("admin-graves")

    if record.status != "vacant":
        LeaseOutcome.objects.create(
            memorial=None,
            plot_key=record.plot_key,
            deceased_name=record.name,
            term_number=term_number_from_death_text(record.death_date),
            outcome="removed",
            note="Record was deleted from the system.",
            recorded_by=admin,
        )

    _log_action(
        "record_deleted",
        actor=admin,
        note=f"{record.plot_key} · {record.name or 'Vacant'}",
    )
    record.delete()
    return redirect("admin-graves")

from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.conf import settings
from django.utils.html import strip_tags


def _email_theme(kind):
    """Colors + strings for each email type. Computed in Python so the
    template has no {% block %} tags inside bgcolor/style attributes."""
    themes = {
        "approved": {
            "accent_color": "#2e6b4a",
            "hero_bg": "#e6f2e9",
            "hero_eyebrow_color": "#2e6b4a",
            "hero_eyebrow": "REGISTRATION APPROVED",
        },
        "rejected": {
            "accent_color": "#b83a2e",
            "hero_bg": "#faebe8",
            "hero_eyebrow_color": "#b83a2e",
            "hero_eyebrow": "REGISTRATION UPDATE",
        },
        "cancelled": {
            "accent_color": "#6b6f76",
            "hero_bg": "#efeeea",
            "hero_eyebrow_color": "#5a6169",
            "hero_eyebrow": "ACCOUNT CANCELLED",
        },
    }
    return themes.get(kind, themes["approved"])


def _send_registration_email(reg, template_name, subject):
    """Render and send a registration status email. Fails silently."""
    try:
        kind = template_name.replace("email_", "").replace(".html", "")

        context = {
            "first_name": reg.first_name,
            "reference_no": reg.reference_no,
            "purpose": reg.purpose,
            "purpose_label": reg.get_purpose_display(),
            "review_note": reg.review_note,
            "site_url": getattr(settings, "SITE_URL", "http://127.0.0.1:8000"),
        }
        context.update(_email_theme(kind))   # ← THIS LINE WAS MISSING

        html_body = render_to_string(f"components/{template_name}", context)
        text_body = strip_tags(html_body)
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[reg.email],
        )
        msg.attach_alternative(html_body, "text/html")
        msg.send(fail_silently=False)
        return True
    except Exception as exc:
        print(f"[email] Failed to send {template_name} to {reg.email}: {exc}")
        return False

@never_cache
def admin_users(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    from .models import (
        GENDER_OR_NONE,
        CIVIL_STATUS_CHOICES,
        ID_TYPE_CHOICES,
        RELATION_CHOICES,
        PROOF_DOC_CHOICES,
        RESERVE_FOR_CHOICES,
        PAYMENT_METHOD_CHOICES,
        CLUSTER_PREF_CHOICES,
    )
    from django.contrib import messages
    from django.core.exceptions import ValidationError
    from django.core.paginator import Paginator
    from django.shortcuts import redirect

    q = (request.GET.get("q") or "").strip()
    status_filter = request.GET.get("status") or ""
    purpose_filter = request.GET.get("purpose") or ""

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        reg_id = request.POST.get("registration_id")
        reg = Registration.objects.filter(pk=reg_id).first() if reg_id else None

        if action in ("approve", "reject", "cancel") and reg:
            note = (request.POST.get("review_note") or "").strip()

            if action == "approve":
                reg.status = "approved"
                reg.review_note = note or "Approved."
            elif action == "reject":
                reg.status = "rejected"
                reg.review_note = note or "Rejected."
            else:
                reg.status = "cancelled"
                reg.review_note = note or "Cancelled by records office."

            reg.reviewed_at = timezone.now()
            reg.reviewed_by = admin
            reg.save()

            AdminLog.objects.create(
                action="record_updated",
                actor_username=admin.username if admin else "",
                actor_name=admin.full_name if admin else "",
                target_username=reg.reference_no,
                note=f"Registration {reg.status}: {reg.full_name}",
            )

            if action == "approve":
                _send_registration_email(
                    reg,
                    "email_approved.html",
                    "Your GraveGuard account is approved",
                )
            elif action == "reject":
                _send_registration_email(
                    reg,
                    "email_rejected.html",
                    "Update on your GraveGuard registration",
                )
            elif action == "cancel":
                _send_registration_email(
                    reg,
                    "email_cancelled.html",
                    "Your GraveGuard account has been cancelled",
                )

            messages.success(request, f"{reg.full_name} — {reg.get_status_display()}.")
            return redirect("admin-users")

        if action == "create":
            password = (request.POST.get("password") or "").strip()
            purpose = (request.POST.get("purpose") or "").strip()

            if len(password) < 8:
                messages.error(request, "Password must be at least 8 characters.")
                return redirect("admin-users")
            if purpose not in ("visitor", "reserve", "manage"):
                messages.error(request, "Please choose a valid purpose.")
                return redirect("admin-users")

            birth_date_raw = (request.POST.get("birth_date") or "").strip()
            birth_date = None
            if birth_date_raw:
                try:
                    from datetime import date as _date
                    birth_date = _date.fromisoformat(birth_date_raw)
                except ValueError:
                    birth_date = None

            reg = Registration(
                purpose=purpose,
                status="approved",
                first_name=(request.POST.get("first_name") or "").strip(),
                middle_name=(request.POST.get("middle_name") or "").strip(),
                last_name=(request.POST.get("last_name") or "").strip(),
                suffix=(request.POST.get("suffix") or "").strip(),
                birth_date=birth_date,
                sex=(request.POST.get("sex") or "").strip(),
                civil_status=(request.POST.get("civil_status") or "").strip(),
                nationality=(request.POST.get("nationality") or "").strip(),
                mobile=(request.POST.get("mobile") or "").strip(),
                email=(request.POST.get("email") or "").strip(),
                street=(request.POST.get("street") or "").strip(),
                barangay=(request.POST.get("barangay") or "").strip(),
                city=(request.POST.get("city") or "").strip(),
                province=(request.POST.get("province") or "").strip(),
                zip_code=(request.POST.get("zip_code") or "").strip(),
                id_type=(request.POST.get("id_type") or "").strip(),
                id_number=(request.POST.get("id_number") or "").strip(),
                reserve_for=(request.POST.get("reserve_for") or "").strip(),
                relationship=(request.POST.get("relationship") or "").strip(),
                preferred_cluster=(request.POST.get("preferred_cluster") or "").strip(),
                num_plots=int(request.POST.get("num_plots") or 1),
                payment_method=(request.POST.get("payment_method") or "").strip(),
                reservation_notes=(request.POST.get("reservation_notes") or "").strip(),
                proof_doc_type=(request.POST.get("proof_doc_type") or "").strip(),
                proof_name_on_doc=(request.POST.get("proof_name_on_doc") or "").strip(),
                agreed_terms=True,
                agreed_privacy=True,
                reviewed_at=timezone.now(),
                reviewed_by=admin,
                review_note="Created manually by records office.",
            )

            deceased_id = request.POST.get("deceased_id")
            if deceased_id:
                reg.deceased = MemorialRecord.objects.filter(pk=deceased_id).first()

            grave_id = request.POST.get("grave_id")
            if grave_id:
                reg.grave = MemorialRecord.objects.filter(pk=grave_id).first()

            if request.FILES.get("id_front_image"):
                reg.id_front_image = request.FILES["id_front_image"]
            if request.FILES.get("selfie_image"):
                reg.selfie_image = request.FILES["selfie_image"]
            if request.FILES.get("proof_document"):
                reg.proof_document = request.FILES["proof_document"]

            reg.set_password(password)

            try:
                reg.full_clean()
                reg.save()
                messages.success(request, f"User {reg.full_name} created ({reg.reference_no}).")
            except ValidationError:
                messages.error(request, "Could not create user. Please check the fields (email must be unique).")

            return redirect("admin-users")

    pending_qs = Registration.objects.filter(status="pending").order_by("-created_at")
    qs = Registration.objects.exclude(status="pending").order_by("-created_at")

    if q:
        qs = qs.filter(
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(email__icontains=q)
            | Q(reference_no__icontains=q)
            | Q(mobile__icontains=q)
        )
    if status_filter in ("approved", "rejected", "cancelled"):
        qs = qs.filter(status=status_filter)
    if purpose_filter in ("visitor", "reserve", "manage"):
        qs = qs.filter(purpose=purpose_filter)

    total = Registration.objects.count()
    pending = pending_qs.count()
    approved = Registration.objects.filter(status="approved").count()
    rejected = Registration.objects.filter(status="rejected").count()
    cancelled = Registration.objects.filter(status="cancelled").count()

    def _serialize(reg):
        decease = None
        if reg.deceased_id:
            d = reg.deceased
            decease = {
                "id": d.pk,
                "plot_key": d.plot_key,
                "name": d.name,
                "birth_date": d.birth_date,
                "death_date": d.death_date,
                "quote": d.quote,
                "cluster": d.cluster,
                "column_no": d.column_no,
                "row_no": d.row_no,
                "photo": d.photo_display,
                "lease_status": d.lease_status,
                "lease_status_label": d.lease_status_label,
            }

        grave = None
        if reg.grave_id:
            g = reg.grave
            grave = {
                "id": g.pk,
                "plot_key": g.plot_key,
                "name": g.name,
                "birth_date": g.birth_date,
                "death_date": g.death_date,
                "quote": g.quote,
                "cluster": g.cluster,
                "column_no": g.column_no,
                "row_no": g.row_no,
                "photo": g.photo_display,
                "lease_status": g.lease_status,
                "lease_status_label": g.lease_status_label,
                "lease_term_label": g.lease_term_label,
                "lease_end_date": g.lease_end_date.isoformat() if g.lease_end_date else None,
                "time_left_label": g.time_left_label,
                "payment_status_label": g.payment_status_label,
            }

        return {
            "id": reg.pk,
            "reference_no": reg.reference_no,
            "full_name": reg.full_name,
            "initials": (
                (reg.first_name[:1] + reg.last_name[:1]).upper()
                if reg.first_name and reg.last_name else "GU"
            ),
            "purpose": reg.get_purpose_display(),
            "purpose_key": reg.purpose,
            "status": reg.status,
            "status_label": reg.get_status_display(),
            "first_name": reg.first_name,
            "middle_name": reg.middle_name,
            "last_name": reg.last_name,
            "suffix": reg.suffix,
            "birth_date": reg.birth_date.isoformat() if reg.birth_date else "",
            "sex": reg.get_sex_display() if reg.sex else "",
            "civil_status": reg.get_civil_status_display() if reg.civil_status else "",
            "nationality": reg.nationality,
            "mobile": reg.mobile,
            "email": reg.email,
            "street": reg.street,
            "barangay": reg.barangay,
            "city": reg.city,
            "province": reg.province,
            "zip_code": reg.zip_code,
            "id_type": reg.get_id_type_display() if reg.id_type else "",
            "id_number": reg.id_number,
            "id_front_image": reg.id_front_image.url if reg.id_front_image else "",
            "selfie_image": reg.selfie_image.url if reg.selfie_image else "",
            "created_at": reg.created_at.strftime("%b %d, %Y · %H:%M"),
            "created_at_short": reg.created_at.strftime("%b %d, %Y"),
            "reviewed_at": reg.reviewed_at.strftime("%b %d, %Y · %H:%M") if reg.reviewed_at else "",
            "reviewed_by": reg.reviewed_by.full_name if reg.reviewed_by else "",
            "review_note": reg.review_note,
            "requires_kyc": reg.requires_kyc,
            "reserve_for": reg.get_reserve_for_display() if reg.reserve_for else "",
            "preferred_cluster": reg.preferred_cluster,
            "num_plots": reg.num_plots,
            "payment_method": reg.get_payment_method_display() if reg.payment_method else "",
            "reservation_notes": reg.reservation_notes,
            "relationship": reg.get_relationship_display() if reg.relationship else "",
            "proof_doc_type": reg.get_proof_doc_type_display() if reg.proof_doc_type else "",
            "proof_name_on_doc": reg.proof_name_on_doc,
            "proof_document": reg.proof_document.url if reg.proof_document else "",
            "deceased": decease,
            "grave": grave,
        }

    pending_users = [_serialize(r) for r in pending_qs]

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page") or 1)
    other_users = [_serialize(r) for r in page_obj.object_list]

    return render(request, "pages/admin-users.html", {
        "admin": admin,
        "pending_users": pending_users,
        "other_users": other_users,
        "page_obj": page_obj,
        "total": total,
        "pending": pending,
        "approved": approved,
        "rejected": rejected,
        "cancelled": cancelled,
        "q": q,
        "status_filter": status_filter,
        "purpose_filter": purpose_filter,
        "users_detail_json": {u["id"]: u for u in (pending_users + other_users)},
        "sex_choices": GENDER_OR_NONE,
        "civil_choices": CIVIL_STATUS_CHOICES,
        "id_type_choices": ID_TYPE_CHOICES,
        "relation_choices": RELATION_CHOICES,
        "proof_doc_choices": PROOF_DOC_CHOICES,
        "reserve_for_choices": RESERVE_FOR_CHOICES,
        "payment_method_choices": PAYMENT_METHOD_CHOICES,
        "cluster_pref_choices": CLUSTER_PREF_CHOICES,
    })



@never_cache
def admin_messages(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    from django.db.models import Q
    from django.core.paginator import Paginator

    q = (request.GET.get("q") or "").strip()
    status_filter = request.GET.get("status") or ""

    # ---- Unread tickets (always on top) ----
    unread_qs = (
        Ticket.objects
        .filter(admin_unread=True)
        .select_related("registration", "assigned_to")
        .order_by("-last_activity_at")
    )

    # ---- Everything else (respects filters) ----
    qs = (
        Ticket.objects
        .filter(admin_unread=False)
        .select_related("registration", "assigned_to")
        .order_by("-last_activity_at")
    )

    if status_filter in ("open", "in_progress", "answered", "closed"):
        qs = qs.filter(status=status_filter)

    if q:
        qs = qs.filter(
            Q(ticket_no__icontains=q)
            | Q(subject__icontains=q)
            | Q(sender_name__icontains=q)
            | Q(sender_email__icontains=q)
        )

    total = Ticket.objects.count()
    open_count = Ticket.objects.filter(status="open").count()
    in_progress = Ticket.objects.filter(status="in_progress").count()
    answered = Ticket.objects.filter(status="answered").count()
    closed_count = Ticket.objects.filter(status="closed").count()
    unread_count = unread_qs.count()

    def _serialize(t):
        last = t.replies.filter(is_internal=False).order_by("-created_at").first()
        snippet_src = last.message if last else t.message
        snippet = (snippet_src[:120] + "…") if len(snippet_src) > 120 else snippet_src
        return {
            "obj": t,
            "last_snippet": snippet,
            "last_sender": last.sender_type if last else "user",
            "last_when": last.created_at if last else t.created_at,
            "reply_count": t.replies.filter(is_internal=False).count(),
            "preview_name": t.registration.full_name if t.registration_id else t.sender_name,
            "preview_initials": (
                (t.registration.first_name[:1] + t.registration.last_name[:1]).upper()
                if t.registration_id and t.registration.first_name and t.registration.last_name
                else (t.sender_name[:2].upper() if t.sender_name else "GU")
            ),
        }

    unread_tickets = [_serialize(t) for t in unread_qs]

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page") or 1)
    other_tickets = [_serialize(t) for t in page_obj.object_list]

    return render(request, "pages/admin-messages.html", {
        "admin": admin,
        "unread_tickets": unread_tickets,
        "other_tickets": other_tickets,
        "page_obj": page_obj,
        "total": total,
        "open_count": open_count,
        "in_progress": in_progress,
        "answered": answered,
        "closed_count": closed_count,
        "unread_count": unread_count,
        "status_filter": status_filter,
        "q": q,
    })


@never_cache
def admin_message_thread(request, ticket_no):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    from django.contrib import messages
    from django.shortcuts import redirect

    ticket = Ticket.objects.filter(ticket_no=ticket_no).first()
    if not ticket:
        messages.error(request, "Ticket not found.")
        return redirect("admin-messages")

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        body = (request.POST.get("message") or "").strip()
        internal = bool(request.POST.get("is_internal"))

        if action == "reply" and body:
            TicketReply.objects.create(
                ticket=ticket,
                sender_type="admin",
                admin=admin,
                message=body,
                is_internal=internal,
            )
            if not internal and ticket.status != "closed":
                ticket.status = "answered"
                ticket.save(update_fields=["status", "updated_at"])
            messages.success(request, "Reply sent." if not internal else "Internal note saved.")
            return redirect("admin-message-thread", ticket_no=ticket.ticket_no)

        if action == "close":
            ticket.status = "closed"
            ticket.closed_at = timezone.now()
            ticket.closed_by = "admin"
            ticket.save(update_fields=["status", "closed_at", "closed_by", "updated_at"])
            AdminLog.objects.create(
                action="record_updated",
                actor_username=admin.username if admin else "",
                actor_name=admin.full_name if admin else "",
                target_username=ticket.ticket_no,
                note=f"Ticket closed: {ticket.subject}",
            )
            messages.success(request, f"Ticket {ticket.ticket_no} closed.")
            return redirect("admin-message-thread", ticket_no=ticket.ticket_no)

        if action == "reopen":
            ticket.status = "open"
            ticket.closed_at = None
            ticket.closed_by = ""
            ticket.save(update_fields=["status", "closed_at", "closed_by", "updated_at"])
            messages.success(request, f"Ticket {ticket.ticket_no} reopened.")
            return redirect("admin-message-thread", ticket_no=ticket.ticket_no)

        if action == "mark_in_progress":
            ticket.status = "in_progress"
            ticket.save(update_fields=["status", "updated_at"])
            messages.success(request, "Marked in progress.")
            return redirect("admin-message-thread", ticket_no=ticket.ticket_no)

        if action == "assign_me":
            ticket.assigned_to = admin
            ticket.save(update_fields=["assigned_to", "updated_at"])
            messages.success(request, "Assigned to you.")
            return redirect("admin-message-thread", ticket_no=ticket.ticket_no)

    # Opening the thread clears the admin unread flag
    if ticket.admin_unread:
        ticket.admin_unread = False
        ticket.save(update_fields=["admin_unread", "updated_at"])

    replies = ticket.replies.select_related("admin", "registration").order_by("created_at", "id")

    return render(request, "pages/admin-message-thread.html", {
        "admin": admin,
        "ticket": ticket,
        "replies": replies,
        "sender_name": ticket.registration.full_name if ticket.registration_id else ticket.sender_name,
        "sender_email": ticket.sender_email,
    })















# ------------------------------------------------------------
# Mobile app AP
# ------------------------------------------------------------


import json
from datetime import datetime

from django.core.exceptions import ValidationError
from django.db.models import Count, Max, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from .models import MemorialRecord, Payment, Registration


@never_cache
@require_GET
def memorial_list(request):
    records = []
    for r in MemorialRecord.objects.prefetch_related("payments"):
        photo = r.photo_display
        if photo and photo.startswith("/"):
            photo = request.build_absolute_uri(photo)

        records.append({
            "key": r.plot_key,
            "cluster": r.cluster,
            "column": r.column_no,
            "row": r.row_no,
            "status": r.status,
            "name": r.name,
            "birth_date": r.birth_date,
            "death_date": r.death_date,
            "quote": r.quote,
            "photo_url": photo,
            "notes": r.notes or "",
            "lease_years": r.lease_years,
            "lease_status": r.lease_status,
        })

    return JsonResponse({"count": len(records), "records": records})


@never_cache
@require_GET
def memorials_version(request):
    rec = MemorialRecord.objects.aggregate(last=Max("updated_at"), n=Count("id"))
    pay = Payment.objects.aggregate(last=Max("recorded_at"), n=Count("id"))

    parts = [
        rec["last"].isoformat() if rec["last"] else "0",
        str(rec["n"]),
        pay["last"].isoformat() if pay["last"] else "0",
        str(pay["n"]),
        timezone.localdate().isoformat(),
    ]
    return JsonResponse({"version": "|".join(parts)})


@never_cache
@require_GET
def memorial_search(request):
    q = (request.GET.get("q") or "").strip()
    if len(q) < 2:
        return JsonResponse({"results": []})

    qs = (
        MemorialRecord.objects
        .filter(status="occupied")
        .filter(Q(name__icontains=q) | Q(plot_key__icontains=q))
        .order_by("name")[:15]
    )

    results = [{
        "id": m.pk,
        "key": m.plot_key,
        "name": m.name,
        "cluster": m.cluster,
        "column": m.column_no,
        "row": m.row_no,
        "birth_date": m.birth_date,
        "death_date": m.death_date,
        "lease_status": m.lease_status,
    } for m in qs]

    return JsonResponse({"results": results})


@csrf_exempt
@require_http_methods(["POST"])
def submit_registration(request):
    if request.content_type and request.content_type.startswith("multipart/"):
        data = request.POST
        files = request.FILES
    else:
        try:
            data = json.loads(request.body.decode("utf-8"))
            files = {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"error": "Invalid JSON body."}, status=400)

    def _int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    def _bool(v):
        if isinstance(v, bool):
            return v
        return str(v).lower() in ("1", "true", "yes", "on")

    def _date(v):
        if not v:
            return None
        try:
            return datetime.strptime(v, "%Y-%m-%d").date()
        except ValueError:
            return None

    purpose = (data.get("purpose") or "").strip()
    if purpose not in ("visitor", "reserve", "manage"):
        return JsonResponse({"error": "Invalid purpose."}, status=400)

    password = (data.get("password") or "").strip()
    if len(password) < 8:
        return JsonResponse(
            {"error": "Password must be at least 8 characters."}, status=400,
        )

    agreed_terms = _bool(data.get("agreed_terms"))
    agreed_privacy = _bool(data.get("agreed_privacy"))
    if not agreed_terms or not agreed_privacy:
        return JsonResponse(
            {"error": "You must accept the terms and privacy consent."},
            status=400,
        )

    reg = Registration(
        purpose=purpose,
        first_name=(data.get("first_name") or "").strip(),
        middle_name=(data.get("middle_name") or "").strip(),
        last_name=(data.get("last_name") or "").strip(),
        suffix=(data.get("suffix") or "").strip(),
        birth_date=_date(data.get("birth_date")),
        sex=(data.get("sex") or "").strip(),
        civil_status=(data.get("civil_status") or "").strip(),
        nationality=(data.get("nationality") or "").strip(),
        mobile=(data.get("mobile") or "").strip(),
        email=(data.get("email") or "").strip(),
        street=(data.get("street") or "").strip(),
        barangay=(data.get("barangay") or "").strip(),
        city=(data.get("city") or "").strip(),
        province=(data.get("province") or "").strip(),
        zip_code=(data.get("zip_code") or "").strip(),
        id_type=(data.get("id_type") or "").strip(),
        id_number=(data.get("id_number") or "").strip(),
        reserve_for=(data.get("reserve_for") or "").strip(),
        relationship=(data.get("relationship") or "").strip(),
        preferred_cluster=(data.get("preferred_cluster") or "").strip(),
        num_plots=_int(data.get("num_plots")) or 1,
        payment_method=(data.get("payment_method") or "").strip(),
        reservation_notes=(data.get("reservation_notes") or "").strip(),
        proof_doc_type=(data.get("proof_doc_type") or "").strip(),
        proof_name_on_doc=(data.get("proof_name_on_doc") or "").strip(),
        agreed_terms=agreed_terms,
        agreed_privacy=agreed_privacy,
        id_front_image=files.get("id_front"),
        selfie_image=files.get("selfie"),
        proof_document=files.get("proof"),
    )

    deceased_id = _int(data.get("deceased_id"))
    if deceased_id:
        reg.deceased = MemorialRecord.objects.filter(pk=deceased_id).first()

    grave_id = _int(data.get("grave_id"))
    if grave_id:
        reg.grave = MemorialRecord.objects.filter(pk=grave_id).first()

    reg.set_password(password)

    try:
        reg.full_clean()
        reg.save()
    except ValidationError as e:
        return JsonResponse(
            {"error": "Validation failed.", "errors": e.message_dict},
            status=400,
        )

    # ---- Auto-approval email for visitors ----
    if reg.status == "approved":
        try:
            _send_registration_email(
                reg,
                "email_approved.html",
                "Your GraveGuard account is approved",
            )
        except Exception as exc:
            print(f"[email] auto-approve failed for {reg.email}: {exc}")

    return JsonResponse({
        "ok": True,
        "reference_no": reg.reference_no,
        "status": reg.status,
        "message": _registration_message(reg),
    })


def _registration_message(reg):
    if reg.purpose == "visitor":
        return (
            "Your visitor account is ready. Log in to browse records and "
            "check plot locations. Reserving plots and managing a family "
            "grave require an upgraded account."
        )
    if reg.purpose == "reserve":
        return (
            "Reservation request received. Our team will review it within "
            "1-3 business days and email you the result."
        )
    return (
        "Verification in progress. We are checking your proof of relationship. "
        "You will receive an email once it is reviewed."
    )

@never_cache
@require_GET
def registration_status(request, reference_no):
    reg = Registration.objects.filter(reference_no=reference_no).first()
    if not reg:
        return JsonResponse({"error": "Not found."}, status=404)
    return JsonResponse({
        "reference_no": reg.reference_no,
        "status": reg.status,
        "status_label": reg.get_status_display(),
        "purpose": reg.purpose,
        "review_note": reg.review_note,
        "created_at": reg.created_at.isoformat(),
    })
def _record_payload(m):
    """Small JSON description of a MemorialRecord (or None)."""
    if m is None:
        return None

    end = m.lease_end_date
    return {
        "id": m.pk,
        "key": m.plot_key,
        "cluster": m.cluster,
        "column": m.column_no,
        "row": m.row_no,
        "status": m.status,
        "name": m.name,
        "birth_date": m.birth_date,
        "death_date": m.death_date,
        "quote": m.quote,
        "lease_years": m.lease_years,
        "lease_status": m.lease_status,
        # real lease info computed by the model
        "lease_term_label": m.lease_term_label,
        "lease_end_date": end.isoformat() if end else None,
        "time_left_label": m.time_left_label,
        "renewal_due": m.renewal_due,
        "payment_status_label": m.payment_status_label,
    }


def _user_payload(reg):
    return {
        "reference_no": reg.reference_no,
        "full_name": reg.full_name,
        "first_name": reg.first_name,
        "last_name": reg.last_name,
        "email": reg.email,
        "mobile": reg.mobile,
        "purpose": reg.purpose,
        "purpose_label": reg.get_purpose_display(),
        "requires_kyc": reg.requires_kyc,
        "created_at": reg.created_at.isoformat(),

        "linked_grave_id": reg.grave_id,
        "linked_deceased_id": reg.deceased_id,
        "grave": _record_payload(reg.grave),        # manage accounts
        "deceased": _record_payload(reg.deceased),  # reserve accounts

        "relationship": reg.relationship,
        "relationship_label": (
            reg.get_relationship_display() if reg.relationship else ""
        ),
        "reserve_for": reg.reserve_for,
        "reserve_for_label": (
            reg.get_reserve_for_display() if reg.reserve_for else ""
        ),
        "preferred_cluster": reg.preferred_cluster,
        "num_plots": reg.num_plots,
        "payment_method": reg.payment_method,
        "payment_method_label": (
            reg.get_payment_method_display() if reg.payment_method else ""
        ),
    }


@csrf_exempt
@require_http_methods(["POST"])
def login_user(request):
    """
    POST /api/login/
    Body (JSON or form): email, password
    Returns a token on success. Send it as: Authorization: Bearer <token>
    """
    if request.content_type and request.content_type.startswith("multipart/"):
        data = request.POST
    else:
        try:
            data = json.loads(request.body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"error": "Invalid request body."}, status=400)
        if not isinstance(data, dict):
            return JsonResponse({"error": "Invalid request body."}, status=400)

    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return JsonResponse(
            {"error": "Email and password are required."}, status=400,
        )

    reg = (
        Registration.objects
        .select_related("grave", "deceased")
        .filter(email__iexact=email)
        .order_by("-created_at")
        .first()
    )

    if reg is None or not reg.check_password(password):
        return JsonResponse({
            "ok": False,
            "code": "invalid_credentials",
            "error": "That email and password combination doesn't match any account.",
        }, status=401)

    if reg.status == "pending":
        return JsonResponse({
            "ok": False,
            "code": "pending",
            "status": reg.status,
            "reference_no": reg.reference_no,
            "error": "Your account is still under review. We'll email you once it's approved.",
        }, status=403)

    if reg.status == "rejected":
        return JsonResponse({
            "ok": False,
            "code": "rejected",
            "status": reg.status,
            "reference_no": reg.reference_no,
            "review_note": reg.review_note,
            "error": "Your registration was not approved. Check the reason below.",
        }, status=403)

    if reg.status == "cancelled":
        return JsonResponse({
            "ok": False,
            "code": "cancelled",
            "status": reg.status,
            "reference_no": reg.reference_no,
            "error": "This registration has been cancelled. Please register again or contact support.",
        }, status=403)

    if reg.status == "approved":
        token = AuthToken.issue(
            reg, device=request.META.get("HTTP_USER_AGENT", ""),
        )
        return JsonResponse({
            "ok": True,
            "token": token.key,
            "user": _user_payload(reg),
        })

    return JsonResponse({
        "ok": False,
        "code": "unknown",
        "error": "We couldn't sign you in. Please contact support.",
    }, status=400)


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def _bearer(request):
    header = request.META.get("HTTP_AUTHORIZATION", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


def _json_body(request):
    """Parsed JSON body as a dict, or None if it is invalid."""
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def token_required(view):
    """Requires `Authorization: Bearer <token>` from a logged-in, approved user."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        key = _bearer(request)
        tok = (
            AuthToken.objects.select_related("registration")
            .filter(key=key).first() if key else None
        )
        if tok is None or tok.registration.status != "approved":
            return JsonResponse({
                "ok": False,
                "code": "unauthorized",
                "error": "Your session has expired. Please log in again.",
            }, status=401)

        AuthToken.objects.filter(pk=tok.pk).update(last_used_at=timezone.now())
        request.auth_token = tok
        request.registration = tok.registration
        return view(request, *args, **kwargs)
    return wrapper


import re
from django.db import transaction


def _ticket_summary(t):
    return {
        "ticket_no": t.ticket_no,
        "topic": t.topic,
        "topic_label": t.get_topic_display(),
        "subject": t.subject,
        "status": t.status,
        "status_label": t.get_status_display(),
        "source": t.source,
        "closed_by": t.closed_by or None,
        "plot_key": t.memorial.plot_key if t.memorial else None,
        "unread": t.user_unread,
        "created_at": t.created_at.isoformat(),
        "last_reply_at": t.last_reply_at.isoformat() if t.last_reply_at else None,
        "last_activity_at": t.last_activity_at.isoformat(),
    }


_SENDER_NAMES = {"bot": "GraveGuard Assistant", "admin": "GraveGuard Staff"}


def _reply_payload(r, user_name):
    return {
        "id": r.pk,
        "sender_type": r.sender_type,
        "sender_name": user_name if r.sender_type == "user"
                       else _SENDER_NAMES.get(r.sender_type, "GraveGuard Staff"),
        "message": r.message,
        "created_at": r.created_at.isoformat(),
    }


_LIVE_TRIGGER = re.compile(r"^\s*live[\s\-_]*agent\W*$", re.I)


@csrf_exempt
@require_http_methods(["POST"])
@token_required
def live_agent_request(request):
    """
    POST /api/tickets/live-agent/
    JSON: {"transcript": [{"from": "user"|"bot", "text": "..."}, ...]}

    Saves the whole chatbot conversation (user messages AND bot replies) so
    staff can read the problem from the start. If the user already has an open
    live-agent ticket the new lines are added to it instead of making another.
    """
    reg = request.registration
    data = _json_body(request)
    raw = (data or {}).get("transcript")
    if not isinstance(raw, list):
        return JsonResponse({"ok": False, "error": "Nothing to save."}, status=400)

    lines = []
    for item in raw[-200:]:
        if not isinstance(item, dict):
            continue
        who = "bot" if item.get("from") == "bot" else "user"
        text = str(item.get("text") or "").strip()[:3000]
        if text:
            lines.append((who, text))
    if not lines:
        return JsonResponse({"ok": False, "error": "Nothing to save."}, status=400)

    now = timezone.now()
    with transaction.atomic():
        ticket = (
            Ticket.objects.select_for_update()
            .filter(registration=reg, topic="live_agent")
            .exclude(status="closed")
            .first()
        )
        created = ticket is None

        if created:
            first_q = next(
                (t for w, t in lines if w == "user" and not _LIVE_TRIGGER.match(t)), "",
            )
            first_q = " ".join(first_q.split())
            subject = f"Live agent: {first_q}"[:150] if first_q else "Live agent request"
            ticket = Ticket.objects.create(
                topic="live_agent",
                subject=subject,
                message="Chat handed over to staff from the chatbot. "
                        "The full conversation is below.",
                registration=reg,
                sender_name=reg.full_name,
                sender_email=reg.email,
                sender_phone=(reg.mobile or "").strip()[:20],
                source="chatbot",
                last_reply_at=now,
                last_activity_at=now,
            )
        else:
            ticket.admin_unread = True
            ticket.last_reply_at = now
            ticket.last_activity_at = now
            if ticket.status == "answered":
                ticket.status = "open"
            ticket.save(update_fields=[
                "admin_unread", "last_reply_at", "last_activity_at",
                "status", "updated_at",
            ])

        # bulk_create skips TicketReply.save(), so the transcript does not
        # flip the ticket's status/unread flags line by line.
        TicketReply.objects.bulk_create([
            TicketReply(
                ticket=ticket,
                sender_type=who,
                registration=reg if who == "user" else None,
                message=text,
            )
            for who, text in lines
        ])

    return JsonResponse({
        "ok": True,
        "ticket_no": ticket.ticket_no,
        "created": created,
        "message": (
            f"Your conversation was saved as ticket {ticket.ticket_no}. "
            "Our staff will reply in your Messages."
        ),
    })


@csrf_exempt
@require_http_methods(["POST"])
@token_required
def ticket_close(request, ticket_no):
    """POST /api/tickets/<ticket_no>/close/  -> the user closes their own ticket."""
    reg = request.registration
    t = Ticket.objects.filter(ticket_no=ticket_no, registration=reg).first()
    if t is None:
        return JsonResponse({"ok": False, "error": "Ticket not found."}, status=404)

    if not t.is_closed:
        t.status = "closed"
        t.closed_by = "user"
        t.last_activity_at = timezone.now()
        t.save()
    return JsonResponse({"ok": True, "ticket_no": t.ticket_no, "status": t.status})


# ------------------------------------------------------------
# Logout
# ------------------------------------------------------------

@csrf_exempt
@require_http_methods(["POST"])
def logout_user(request):
    """
    POST /api/logout/
    Header: Authorization: Bearer <token>
    Optional JSON body: {"all_devices": true}
    Always answers ok, so logging out twice is harmless.
    """
    key = _bearer(request)
    if key:
        tok = AuthToken.objects.filter(key=key).first()
        if tok:
            body = _json_body(request) or {}
            if body.get("all_devices") is True:
                AuthToken.objects.filter(registration=tok.registration).delete()
            else:
                tok.delete()
    return JsonResponse({"ok": True, "message": "You have been logged out."})


# ------------------------------------------------------------
# Tickets
# ------------------------------------------------------------

@csrf_exempt
@require_http_methods(["GET", "POST"])
@token_required
def tickets_collection(request):
    """
    GET  /api/tickets/   -> the user's tickets
    POST /api/tickets/   -> open a new ticket
        JSON: topic, subject (optional), message, plot_key (optional), phone (optional)
    """
    reg = request.registration

    if request.method == "GET":
        qs = Ticket.objects.filter(registration=reg).select_related("memorial")
        return JsonResponse({
            "count": qs.count(),
            "unread": qs.filter(user_unread=True).count(),
            "tickets": [_ticket_summary(t) for t in qs],
        })

    data = _json_body(request)
    if data is None:
        return JsonResponse({"ok": False, "error": "Invalid request body."}, status=400)

    topic = (data.get("topic") or "other").strip()
    if topic not in dict(Ticket.TOPIC_CHOICES):
        return JsonResponse({"ok": False, "error": "Invalid topic."}, status=400)

    if topic in Ticket.RESERVE_ONLY_TOPICS and reg.purpose != "reserve":
        return JsonResponse({
            "ok": False,
            "code": "role_not_allowed",
            "error": "Your account role doesn't have access to this feature.",
        }, status=403)

    memorial = None
    plot_key = (data.get("plot_key") or "").strip().upper()
    if plot_key:
        memorial = MemorialRecord.objects.filter(plot_key=plot_key).first()

    message = (data.get("message") or "").strip()
    subject = (data.get("subject") or "").strip()

    if not subject:
        if memorial:
            subject = f"Inquiry for plot {memorial.plot_key}"
        else:
            subject = dict(Ticket.TOPIC_CHOICES)[topic]
    if not message:
        if memorial:
            message = "(No additional message)"
        else:
            return JsonResponse(
                {"ok": False, "error": "Please write a message."}, status=400,
            )

    if len(subject) > 150 or len(message) > 3000:
        return JsonResponse(
            {"ok": False, "error": "Subject or message is too long."}, status=400,
        )

    ticket = Ticket.objects.create(
        topic=topic,
        subject=subject,
        message=message,
        registration=reg,
        sender_name=reg.full_name,
        sender_email=reg.email,
        sender_phone=(data.get("phone") or reg.mobile or "").strip()[:20],
        memorial=memorial,
    )

    return JsonResponse({
        "ok": True,
        "ticket_no": ticket.ticket_no,
        "status": ticket.status,
        "message": (
            f"Your message was sent. Your ticket number is {ticket.ticket_no}. "
            "We'll get back to you soon."
        ),
    })


@never_cache
@require_GET
@token_required
def ticket_detail(request, ticket_no):
    """GET /api/tickets/<ticket_no>/  -> ticket + conversation"""
    reg = request.registration
    t = (
        Ticket.objects.select_related("memorial")
        .filter(ticket_no=ticket_no, registration=reg).first()
    )
    if t is None:
        return JsonResponse({"ok": False, "error": "Ticket not found."}, status=404)

    if t.user_unread:
        Ticket.objects.filter(pk=t.pk).update(user_unread=False)

    replies = t.replies.filter(is_internal=False)
    payload = _ticket_summary(t)
    payload.update({
        "ok": True,
        "unread": False,
        "message": t.message,
        "replies": [_reply_payload(r, reg.full_name) for r in replies],
    })
    return JsonResponse(payload)


@csrf_exempt
@require_http_methods(["POST"])
@token_required
def ticket_reply(request, ticket_no):
    """POST /api/tickets/<ticket_no>/reply/   JSON: {"message": "..."}"""
    reg = request.registration
    t = Ticket.objects.filter(ticket_no=ticket_no, registration=reg).first()
    if t is None:
        return JsonResponse({"ok": False, "error": "Ticket not found."}, status=404)

    if t.is_closed:
        return JsonResponse({
            "ok": False,
            "code": "closed",
            "error": "This ticket is closed. Please open a new one.",
        }, status=409)

    data = _json_body(request)
    message = ((data or {}).get("message") or "").strip()
    if not message:
        return JsonResponse({"ok": False, "error": "Please write a message."}, status=400)
    if len(message) > 3000:
        return JsonResponse({"ok": False, "error": "Message is too long."}, status=400)

    r = TicketReply.objects.create(
        ticket=t, sender_type="user", registration=reg, message=message,
    )
    return JsonResponse({"ok": True, "reply": _reply_payload(r, reg.full_name)})