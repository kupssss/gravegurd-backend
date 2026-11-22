import io
import os
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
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

from .models import AdminCredential, AdminLog, MemorialRecord, Payment, parse_human_date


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


@never_cache
def admin_analytics(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    today = timezone.localdate()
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

    first_month = _shift_month(today.replace(day=1), -11)
    monthly_map = {}
    monthly_rows = (
        Payment.objects
        .filter(paid_on__gte=first_month)
        .annotate(month=TruncMonth("paid_on"))
        .values("month")
        .annotate(total=Sum("amount"))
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

    return render(request, "pages/admin-analytics.html", {
        "admin": admin,
        "range_days": range_days,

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
    })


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

    lookups = defaultdict(dict)
    max_row = max_col = 0
    for r in MemorialRecord.objects.values(
        "cluster", "column_no", "row_no", "status", "plot_key", "name"
    ):
        lookups[r["cluster"]][(r["column_no"], r["row_no"])] = r
        max_row = max(max_row, r["row_no"])
        max_col = max(max_col, r["column_no"])

    cluster_grids = []
    for row in cluster_rows:
        lookup = lookups.get(row["cluster"])
        if not lookup:
            continue

        c_max_col = max(col for col, _ in lookup)
        c_max_row = max(r for _, r in lookup)

        grid_rows = []
        for row_no in range(1, c_max_row + 1):
            cells = []
            for col_no in range(1, c_max_col + 1):
                rec = lookup.get((col_no, row_no))
                coord = f"{row_no}-{col_no:02d}"
                if rec is None:
                    cells.append({"state": "unsurveyed", "plot_key": "",
                                  "name": "", "coord": coord})
                else:
                    cells.append({
                        "state": "available" if rec["status"] == "vacant" else "occupied",
                        "plot_key": rec["plot_key"],
                        "name": rec["name"] or "",
                        "coord": coord,
                    })
            grid_rows.append({"row_no": row_no, "cells": cells})

        cluster_grids.append({
            "cluster_no": row["cluster"],
            "cluster_name": f"Cluster {row['cluster']}",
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
        "max_row": max_row,
        "max_col": max_col,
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


@never_cache
def admin_graves(request):
    admin, denied = _authenticate(request)
    if denied:
        return denied

    context = _graves_context(request, admin)

    if request.method != "POST":
        return render(request, "pages/admin-graves.html", context)

    if not _can_edit(admin):
        return _graves_fail(request, context, "Your account has read-only access.", "add")

    data, error = _parse_record_form(request.POST)
    if error:
        return _graves_fail(request, context, error, "add")

    if MemorialRecord.objects.filter(plot_key=data["plot_key"]).exists():
        return _graves_fail(request, context, f"The plot {data['plot_key']} already has a record.", "add")

    record = MemorialRecord(**data["fields"], created_by=admin, updated_by=admin)

    error = _apply_payment_fields(record, request.POST)
    if error:
        return _graves_fail(request, context, error, "add")

    if request.FILES.get("photo"):
        record.photo = request.FILES["photo"]

    try:
        record.save()   
    except ValidationError as e:
        return _graves_fail(request, context, " ".join(e.messages), "add")

    _log_action(
        "record_added",
        actor=admin,
        note=f"{record.plot_key} · {record.name or 'Vacant'}",
    )
    return redirect("admin-graves")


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

    context = _graves_context(request, admin)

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
        record.save()
    except ValidationError as e:
        return _graves_fail(request, context, " ".join(e.messages), "edit", record.id)

    _log_action(
        "record_updated",
        actor=admin,
        note=f"{record.plot_key} · {record.name or 'Vacant'}",
    )
    return redirect("admin-graves")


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

    _log_action(
        "record_deleted",
        actor=admin,
        note=f"{record.plot_key} · {record.name or 'Vacant'}",
    )
    record.delete()
    return redirect("admin-graves")






# ------------------------------------------------------------
# Mobile app API
# ------------------------------------------------------------

@require_GET
def memorial_list(request):
    records = []
    for r in MemorialRecord.objects.all():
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


@require_GET
def memorials_version(request):
    agg = MemorialRecord.objects.aggregate(last=Max("updated_at"), n=Count("id"))
    last = agg["last"].isoformat() if agg["last"] else "0"
    return JsonResponse({"version": f"{last}|{agg['n']}"})