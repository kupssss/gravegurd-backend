import io
import os
from datetime import date, timedelta
from decimal import Decimal

from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.cache import never_cache
from django.db import transaction, models
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse

from .models import AdminCredential, AdminLog, MemorialRecord, Payment

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph,
    Spacer, HRFlowable,
)


def home(request):
    """Manila South Cemetery — landing page."""
    return render(request, "home.html")


def how_it_works(request):
    """Manila South Cemetery — how it works page."""
    return render(request, "pages/how-it-works.html")


def about_the_project(request):
    """Manila South Cemetery — about the project page."""
    return render(request, "pages/about-the-project.html")


def about_us(request):
    """Manila South Cemetery — about us page."""
    return render(request, "pages/about-us.html")

def download(request):
    return render(request, 'pages/download.html')

def download_apk(request):
    apk_path = os.path.join(settings.BASE_DIR, 'downloads', 'graveguard.apk')
    if not os.path.exists(apk_path):
        raise Http404("APK not found. Please contact the developers.")
    return FileResponse(
        open(apk_path, 'rb'),
        as_attachment=True,
        filename='GraveGuard-v1.0.0.apk',
        content_type='application/vnd.android.package-archive',
    )




# ============================================================
# CONSTANTS
# ============================================================

MAX_ATTEMPTS = 3
LOCKOUT_MINUTES = 15
SESSION_TIMEOUT_MINUTES = 30
SESSION_KEY = "admin_id"


# ============================================================
# HELPERS
# ============================================================

def _log_action(action, actor=None, target=None, note=""):
    """Write an entry to the AdminLog table."""
    actor_username = ""
    actor_name = ""
    if actor is not None:
        actor_username = actor.username
        actor_name = actor.full_name

    AdminLog.objects.create(
        action=action,
        actor_username=actor_username,
        actor_name=actor_name,
        target_username=target or "",
        note=note or "",
    )


def _is_administrator(request):
    """Return True if the signed in admin has the administrator role."""
    return request.session.get("admin_role") == "admin"


def _is_locked_out(request):
    until = request.session.get("lockout_until")
    if not until:
        return False
    try:
        until_dt = timezone.datetime.fromisoformat(until)
    except (TypeError, ValueError):
        return False
    if timezone.now() < until_dt:
        return True
    request.session.pop("lockout_until", None)
    request.session.pop("failed_attempts", None)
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
    """Return the AdminCredential for the current session, or None."""
    admin_id = request.session.get(SESSION_KEY)
    if not admin_id:
        return None
    try:
        return AdminCredential.objects.get(pk=admin_id)
    except AdminCredential.DoesNotExist:
        request.session.flush()
        return None


def _admin_guard(request):
    """Redirect to login if the session is missing or expired."""
    admin_id = request.session.get(SESSION_KEY)
    if not admin_id:
        return redirect("admin-login")

    last_seen = request.session.get("last_seen")
    if last_seen:
        try:
            last_seen_dt = timezone.datetime.fromisoformat(last_seen)
        except (TypeError, ValueError):
            last_seen_dt = None
        if last_seen_dt is not None:
            elapsed = timezone.now() - last_seen_dt
            if elapsed > timedelta(minutes=SESSION_TIMEOUT_MINUTES):
                request.session.flush()
                return redirect("admin-login")

    request.session["last_seen"] = timezone.now().isoformat()
    return None


# ============================================================
# ADMIN LOGIN / LOGOUT
# ============================================================

@never_cache
@require_http_methods(["GET", "POST"])
@csrf_protect
def admin_login(request):
    if request.session.get(SESSION_KEY):
        return redirect("admin-homepage")

    error = None

    if _is_locked_out(request):
        return render(request, "pages/adminlogin.html", {
            "error": "locked",
            "lockout_minutes": LOCKOUT_MINUTES,
        })

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")

        if not username or not password:
            error = "empty"
        else:
            try:
                credential = AdminCredential.objects.get(username=username)
            except AdminCredential.DoesNotExist:
                credential = None

            if credential is None or not credential.check_password(password):
                _log_action("login_failed", note=f"username: {username}")
                locked = _register_failure(request)
                if locked:
                    return render(request, "pages/adminlogin.html", {
                        "error": "locked",
                        "lockout_minutes": LOCKOUT_MINUTES,
                    })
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



@never_cache
def admin_homepage(request):
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    today = timezone.localdate()

    total_graves = MemorialRecord.objects.count()
    pending_verifications = MemorialRecord.objects.filter(
        verified=False
    ).exclude(status="vacant").count()

    payments_this_year = (
        Payment.objects
        .filter(paid_on__year=today.year)
        .aggregate(total=Sum("amount"))["total"] or 0
    )

    cluster_rows = (
        MemorialRecord.objects
        .values("cluster")
        .annotate(
            total=Count("id"),
            vacant=Count("id", filter=Q(status="vacant")),
        )
        .order_by("cluster")
    )
    cluster_rows = list(cluster_rows)

    total_plots = sum(row["total"] for row in cluster_rows)
    total_available = sum(row["vacant"] for row in cluster_rows)
    total_occupied = total_plots - total_available
    total_clusters = len(cluster_rows)
    available_plots = total_available
    renewals_due = MemorialRecord.objects.filter(
        next_due_date__gte=today,
        next_due_date__lte=today + timedelta(days=30),
    ).exclude(status="vacant").count()

    vacancy_snapshot = []
    for row in cluster_rows:
        total = row["total"]
        vacant = row["vacant"]
        occupied = total - vacant
        occupied_pct = round((occupied / total) * 100) if total else 0
        vacancy_snapshot.append({
            "name": f"Cluster {row['cluster']}",
            "available": vacant,
            "total": total,
            "pct": 100 - occupied_pct,    
            "occupied_pct": occupied_pct, 
        })

    overall_pct = (
        round((total_occupied / total_plots) * 100)
        if total_plots else 0
    )
    recent_feed = _build_recent_feed(limit=8)

    context = {
        "admin": admin,
        "total_graves": total_graves,
        "pending_verifications": pending_verifications,
        "payments_this_year": payments_this_year,
        "available_plots": available_plots,
        "total_clusters": total_clusters,
        "renewals_due": renewals_due,
        "vacancy_snapshot": vacancy_snapshot,
        "total_available": total_available,
        "total_occupied": total_occupied,
        "total_plots": total_plots,
        "overall_pct": overall_pct,
        "recent_feed": recent_feed,
    }
    return render(request, "pages/admin-homepage.html", context)


def _build_recent_feed(limit=8):
    """
    Map AdminLog rows onto the small feed the dashboard renders.
    The AdminLog model has plain-string actor fields (no FK),
    and a `get_action_display()` method from its choices.
    """
    kind_map = {
        "login":           ("login",  "→"),
        "logout":          ("login",  "←"),
        "login_failed":    ("remove", "!"),
        "admin_added":     ("add",    "+"),
        "admin_deleted":   ("remove", "−"),
        "record_added":    ("add",    "+"),
        "record_updated":  ("info",   "·"),
        "record_deleted":  ("remove", "−"),
        "payment_recorded":("add",    "₱"),
        "vacancy_updated": ("info",   "·"),
    }

    feeds = []
    for log in AdminLog.objects.order_by("-created_at")[:limit]:
        kind, mark = kind_map.get(log.action, ("info", "·"))

        meta_parts = []
        if log.actor_name:
            meta_parts.append(log.actor_name)
        if log.target_username:
            meta_parts.append(f"→ {log.target_username}")
        if log.note:
            meta_parts.append(log.note)

        feeds.append({
            "kind": kind,
            "mark": mark,
            "title": log.get_action_display(),
            "meta": " · ".join(meta_parts),
            "time": log.created_at,
        })
    return feeds
    return render(request, "pages/admin-homepage.html", context)


@never_cache
def admin_analytics(request):
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    today = timezone.localdate()
    range_days = _parse_range(request.GET.get("range", "30"))

    # ----------------------------------------------------------------
    # Counters row
    # ----------------------------------------------------------------
    live_admin_count = AdminCredential.objects.count()

    cutoff = timezone.now() - timedelta(minutes=15)
    live_session_count = (
        AdminLog.objects
        .filter(action="login", created_at__gte=cutoff)
        .values("actor_username")
        .distinct()
        .count()
    )

    live_page_views = AdminLog.objects.count()

    # ----------------------------------------------------------------
    # Activity line chart — daily AdminLog counts
    # ----------------------------------------------------------------
    range_start = today - timedelta(days=range_days - 1)

    daily_rows = (
        AdminLog.objects
        .filter(created_at__date__gte=range_start)
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(total=Count("id"))
        .order_by("day")
    )
    daily_map = {row["day"]: row["total"] for row in daily_rows}

    traffic_series = []
    for i in range(range_days):
        d = range_start + timedelta(days=i)
        traffic_series.append({
            "date": d,
            "count": daily_map.get(d, 0),
        })

    traffic_max = max((p["count"] for p in traffic_series), default=0) or 1
    traffic_points = _build_line_points(traffic_series, traffic_max)
    traffic_x_labels = _build_x_labels(traffic_series, count=5)
    traffic_y_labels = _build_y_labels(traffic_max, count=5)

    # ----------------------------------------------------------------
    # Bar chart: graves per cluster
    # ----------------------------------------------------------------
    cluster_rows = list(
        MemorialRecord.objects
        .values("cluster")
        .annotate(total=Count("id"))
        .order_by("cluster")
    )

    cluster_max = max((row["total"] for row in cluster_rows), default=0) or 1
    cluster_bars = _build_bar_rects(cluster_rows, cluster_max)

    # ----------------------------------------------------------------
    # Donut: verified vs pending
    # ----------------------------------------------------------------
    non_vacant = MemorialRecord.objects.exclude(status="vacant")
    verified_count = non_vacant.filter(verified=True).count()
    pending_count = non_vacant.filter(verified=False).count()
    donut_total = verified_count + pending_count

    circumference = 2 * 3.141592653589793 * 80  # r=80
    if donut_total:
        verified_pct = verified_count / donut_total
    else:
        verified_pct = 0

    donut_verified_dash = f"{circumference * verified_pct:.2f} {circumference:.2f}"
    donut_pending_dash = f"{circumference * (1 - verified_pct):.2f} {circumference:.2f}"
    donut_pending_offset = -circumference * verified_pct

    # ----------------------------------------------------------------
    # Area chart: monthly payments (last 12 months)
    # ----------------------------------------------------------------
    twelve_months_ago = (today.replace(day=1) - timedelta(days=365)).replace(day=1)

    monthly_rows = (
        Payment.objects
        .filter(paid_on__gte=twelve_months_ago)
        .annotate(month=TruncMonth("paid_on"))
        .values("month")
        .annotate(total=Sum("amount"))
        .order_by("month")
    )

    monthly_map = {}
    for row in monthly_rows:
        m = row["month"]
        if hasattr(m, "date"):
            m = m.date()
        key = m.replace(day=1)
        monthly_map[key] = float(row["total"])

    payment_series = []
    cursor = twelve_months_ago
    for _ in range(12):
        key = cursor.replace(day=1)
        payment_series.append({
            "date": key,
            "month_label": key.strftime("%b"),
            "total": monthly_map.get(key, 0.0),
        })
        if key.month == 12:
            cursor = key.replace(year=key.year + 1, month=1)
        else:
            cursor = key.replace(month=key.month + 1)

    payment_max = max((p["total"] for p in payment_series), default=0.0) or 1.0
    payment_paths = _build_area_paths(payment_series, payment_max)
    payment_x_labels = [
        {"x": 60 + i * ((780 - 60) / 11), "label": p["month_label"]}
        for i, p in enumerate(payment_series)
    ]
    payment_y_labels = _build_y_labels_currency(payment_max, count=5)

    # ----------------------------------------------------------------
    # Meter statuses
    # ----------------------------------------------------------------
    has_traffic = any(p["count"] for p in traffic_series)
    has_clusters = len(cluster_rows) > 0
    has_donut = donut_total > 0
    has_payments = any(p["total"] for p in payment_series)

    context = {
        "admin": admin,
        "range_days": range_days,

        "live_admin_count": live_admin_count,
        "live_session_count": live_session_count,
        "live_page_views": live_page_views,

        "traffic_series": traffic_series,
        "traffic_points": traffic_points,
        "traffic_x_labels": traffic_x_labels,
        "traffic_y_labels": traffic_y_labels,
        "traffic_max": traffic_max,
        "has_traffic": has_traffic,

        "cluster_bars": cluster_bars,
        "has_clusters": has_clusters,

        "verified_count": verified_count,
        "pending_count": pending_count,
        "donut_total": donut_total,
        "donut_verified_dash": donut_verified_dash,
        "donut_pending_dash": donut_pending_dash,
        "donut_pending_offset": donut_pending_offset,
        "has_donut": has_donut,

        "payment_paths": payment_paths,
        "payment_x_labels": payment_x_labels,
        "payment_y_labels": payment_y_labels,
        "payment_max": payment_max,
        "has_payments": has_payments,
    }
    return render(request, "pages/admin-analytics.html", context)


# ============================================================
# HELPERS
# ============================================================

def _parse_range(raw):
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 30
    return n if n in (30, 90, 365) else 30


def _build_line_points(series, max_val, x0=60, x1=780, y0=40, y1=280):
    """Return SVG polyline points string for the activity line."""
    if not series:
        return ""
    n = len(series)
    step = (x1 - x0) / max(n - 1, 1)
    pts = []
    for i, point in enumerate(series):
        x = x0 + i * step
        ratio = point["count"] / max_val if max_val else 0
        y = y1 - ratio * (y1 - y0)
        pts.append(f"{x:.1f},{y:.1f}")
    return " ".join(pts)


def _build_x_labels(series, count=5, x0=60, x1=780):
    """Return list of {x, label} for the X-axis."""
    if not series:
        return []
    n = len(series)
    step = (x1 - x0) / max(n - 1, 1)
    labels = []
    for i in range(count):
        idx = round(i * (n - 1) / (count - 1))
        point = series[idx]
        labels.append({
            "x": x0 + idx * step,
            "label": point["date"].strftime("%b %d"),
        })
    return labels


def _build_y_labels(max_val, count=5, y0=40, y1=280):
    """Return list of {y, label} gridline labels."""
    labels = []
    for i in range(count):
        ratio = 1 - (i / (count - 1))
        y = y1 - ratio * (y1 - y0)
        val = round(max_val * ratio)
        labels.append({"y": y, "label": str(val)})
    return labels


def _build_y_labels_currency(max_val, count=5, y0=40, y1=220):
    """Return list of {y, label} currency gridline labels."""
    labels = []
    for i in range(count):
        ratio = 1 - (i / (count - 1))
        y = y1 - ratio * (y1 - y0)
        val = max_val * ratio
        if val >= 1000:
            txt = f"₱{val/1000:.0f}k"
        else:
            txt = f"₱{val:.0f}"
        labels.append({"y": y, "label": txt})
    return labels


def _build_bar_rects(cluster_rows, max_val, x0=40, y_base=190, y_top=30, bar_w=22):
    """Return list of {x, y, width, height, label, value} for cluster bars."""
    if not cluster_rows:
        return []
    total_width = 390 - x0
    n = len(cluster_rows)
    slot = total_width / n
    bars = []
    for i, row in enumerate(cluster_rows):
        x = x0 + i * slot + (slot - bar_w) / 2
        ratio = row["total"] / max_val if max_val else 0
        h = ratio * (y_base - y_top)
        y = y_base - h
        bars.append({
            "x": x,
            "y": y,
            "width": bar_w,
            "height": max(h, 2),
            "label": f"C{row['cluster']}",
            "value": row["total"],
        })
    return bars


def _build_area_paths(series, max_val, x0=60, x1=780, y0=40, y1=220):
    """Return {line, area} path d strings for the payments area chart."""
    if not series:
        return {"line": "", "area": ""}
    n = len(series)
    step = (x1 - x0) / max(n - 1, 1)
    pts = []
    for i, point in enumerate(series):
        x = x0 + i * step
        ratio = point["total"] / max_val if max_val else 0
        y = y1 - ratio * (y1 - y0)
        pts.append((x, y))
    line_d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area_d = line_d + f" L{pts[-1][0]:.1f},{y1} L{pts[0][0]:.1f},{y1} Z"
    return {"line": line_d, "area": area_d}


from decimal import Decimal



@never_cache
def admin_payments(request):
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    today = timezone.localdate()
    month_start = today.replace(day=1)

    # ----------------------------------------------------------------
    # Balance strip
    # ----------------------------------------------------------------
    total_balance = (
        Payment.objects.aggregate(total=Sum("amount"))["total"]
        or Decimal("0")
    )
    month_balance = (
        Payment.objects
        .filter(paid_on__gte=month_start, paid_on__lte=today)
        .aggregate(total=Sum("amount"))["total"]
        or Decimal("0")
    )

    # "Pending" = unpaid memorials that have a payment_amount set
    pending_balance = (
        MemorialRecord.objects
        .filter(is_paid=False)
        .exclude(status="vacant")
        .exclude(payment_amount__isnull=True)
        .aggregate(total=Sum("payment_amount"))["total"]
        or Decimal("0")
    )

    receipt_count = Payment.objects.count()

    # ----------------------------------------------------------------
    # Transaction list
    # ----------------------------------------------------------------
    payments = (
        Payment.objects
        .select_related("memorial", "recorded_by")
        .order_by("-paid_on", "-recorded_at")
    )

    # Optional filter by method via ?method=cash|bank_transfer|check|gcash
    method_filter = request.GET.get("method", "").strip()
    valid_methods = {m for m, _ in Payment.METHOD_CHOICES}
    if method_filter in valid_methods:
        payments = payments.filter(method=method_filter)

    transactions = []
    for i, p in enumerate(payments, start=1):
        memorial = p.memorial
        transactions.append({
            "no": i,
            "date": p.paid_on,
            "receipt_no": p.receipt_no,
            "payor": memorial.name if memorial and memorial.name else "—",
            "type": _payment_type_label(p),
            "plot": memorial.plot_key if memorial else "—",
            "amount": p.amount,
            "method": p.get_method_display(),
        })

    # ----------------------------------------------------------------
    # Method breakdown
    # ----------------------------------------------------------------
    method_totals = (
        Payment.objects
        .values("method")
        .annotate(count=Count("id"), total=Sum("amount"))
    )
    method_map = {row["method"]: row for row in method_totals}

    method_breakdown = []
    for code, label in Payment.METHOD_CHOICES:
        row = method_map.get(code, {"count": 0, "total": 0})
        total = float(row["total"] or 0)
        pct = (total / float(total_balance) * 100) if total_balance else 0
        method_breakdown.append({
            "code": code,
            "label": label,
            "count": row["count"] or 0,
            "total": total,
            "pct": round(pct, 1),
        })

    # ----------------------------------------------------------------
    # Latest receipt (right-side stub)
    # ----------------------------------------------------------------
    latest = payments.first() if method_filter not in valid_methods else Payment.objects.order_by("-paid_on", "-recorded_at").first()
    latest_receipt = None
    if latest:
        latest_receipt = {
            "receipt_no": latest.receipt_no,
            "date": latest.paid_on,
            "payor": latest.memorial.name if latest.memorial else "—",
            "type": _payment_type_label(latest),
            "plot": latest.memorial.plot_key if latest.memorial else "—",
            "amount": latest.amount,
            "method": latest.get_method_display(),
        }

    context = {
        "admin": admin,
        "total_balance": total_balance,
        "month_balance": month_balance,
        "pending_balance": pending_balance,
        "receipt_count": receipt_count,
        "transactions": transactions,
        "tx_count": len(transactions),
        "method_breakdown": method_breakdown,
        "latest_receipt": latest_receipt,
        "method_filter": method_filter,
        "valid_methods": valid_methods,
    }
    return render(request, "pages/admin-payments.html", context)


def _payment_type_label(payment):
    """
    Derive a human label from the payment note / memorial state.
    Falls back to a generic 'Payment'.
    """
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



@never_cache
def admin_payments_export(request):
    """
    Stream the payments ledger as a formatted PDF.
    Mirrors the visual style of the web page.
    """
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    # ── Data (same filters as the web page) ─────────────────────
    method_filter = request.GET.get("method", "").strip()
    valid_methods = {m for m, _ in Payment.METHOD_CHOICES}

    payments_qs = (
        Payment.objects
        .select_related("memorial", "recorded_by")
        .order_by("-paid_on", "-recorded_at")
    )
    if method_filter in valid_methods:
        payments_qs = payments_qs.filter(method=method_filter)

    # Cap at 500 rows so huge ledgers don't hang the response
    payments_list = list(payments_qs[:500])

    # ── Totals (unfiltered — same as page) ──────────────────────
    total_balance = (
        Payment.objects.aggregate(total=Sum("amount"))["total"]
        or Decimal("0")
    )
    receipt_count = Payment.objects.count()

    # ── Palette matching admin-payments.css ────────────────────
    NAVY      = colors.HexColor("#1a2742")
    NAVY_DARK = colors.HexColor("#0f1a2e")
    RED       = colors.HexColor("#b83a2e")
    OFF_WHITE = colors.HexColor("#f5f2ec")
    MUTED     = colors.HexColor("#6b6f76")
    BORDER    = colors.HexColor("#c9c5bd")
    ZEBRA     = colors.HexColor("#faf8f4")
    LINE_GREY = colors.HexColor("#e9e6df")

    # ── Document ────────────────────────────────────────────────
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=14 * mm, rightMargin=14 * mm,
        topMargin=16 * mm, bottomMargin=14 * mm,
        title="Manila South Cemetery — Payments Ledger",
        author="GraveGuard Records Office",
    )
    doc_width = doc.width

    # ── Styles ──────────────────────────────────────────────────
    styles = getSampleStyleSheet()

    brand_style = ParagraphStyle(
        "BrandX", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=8, leading=10,
        textColor=MUTED, alignment=0, spaceAfter=2,
    )
    title_style = ParagraphStyle(
        "TitleX", parent=styles["Title"],
        fontName="Times-Bold", fontSize=22, leading=26,
        textColor=NAVY, alignment=0, spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "SubX", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8.5, leading=11,
        textColor=MUTED, alignment=0,
    )
    label_style = ParagraphStyle(
        "LabelX", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=7.5, leading=10,
        textColor=MUTED, alignment=0,
    )
    value_style = ParagraphStyle(
        "ValueX", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=13, leading=16,
        textColor=NAVY, alignment=0,
    )
    th_style = ParagraphStyle(
        "TH", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=7.5, leading=10,
        textColor=colors.white, alignment=0,
    )
    th_right = ParagraphStyle("THR", parent=th_style, alignment=2)
    td_style = ParagraphStyle(
        "TD", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8, leading=11,
        textColor=NAVY, alignment=0,
    )
    td_right = ParagraphStyle("TDR", parent=td_style, alignment=2)
    total_label = ParagraphStyle(
        "TL", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=9, leading=12,
        textColor=colors.white, alignment=2,
    )
    total_value = ParagraphStyle(
        "TV", parent=styles["Normal"],
        fontName="Times-Bold", fontSize=14, leading=16,
        textColor=colors.white, alignment=2,
    )
    foot_style = ParagraphStyle(
        "FootX", parent=styles["Normal"],
        fontName="Helvetica-Oblique", fontSize=7.5, leading=11,
        textColor=MUTED, alignment=1,
    )

    story = []

    # ══════════════════════════════════════════════════════════════
    # HEADER
    # ══════════════════════════════════════════════════════════════
    filter_note = (
        f" · Filtered: {method_filter.replace('_', ' ').title()}"
        if method_filter in valid_methods else ""
    )
    header = Table(
        [[
            Paragraph("MANILA SOUTH CEMETERY · RECORDS OFFICE", brand_style)
        ], [
            Paragraph("Payments Ledger", title_style)
        ], [
            Paragraph(
                f"Generated {timezone.localtime().strftime('%B %d, %Y at %I:%M %p')} "
                f"· {receipt_count} receipt{'s' if receipt_count != 1 else ''} on record"
                f"{filter_note}",
                subtitle_style,
            )
        ]],
        colWidths=[doc_width],
    )
    header.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    story.append(header)
    story.append(Spacer(1, 4))
    story.append(HRFlowable(
        width="100%", thickness=2, color=RED,
        spaceBefore=0, spaceAfter=10,
    ))

    # ══════════════════════════════════════════════════════════════
    # SUMMARY STRIP
    # ══════════════════════════════════════════════════════════════
    latest_receipt_no = (
        payments_list[0].receipt_no if payments_list else "—"
    )
    summary_data = [
        [
            Paragraph("TOTAL RECORDED", label_style),
            Paragraph("RECEIPTS ISSUED", label_style),
            Paragraph("LATEST RECEIPT", label_style),
            Paragraph("RUNNING BALANCE", label_style),
        ],
        [
            Paragraph(f"&#8369;{total_balance:,.2f}", value_style),
            Paragraph(str(receipt_count), value_style),
            Paragraph(latest_receipt_no or "—", value_style),
            Paragraph(f"&#8369;{total_balance:,.2f}", value_style),
        ],
    ]
    summary = Table(summary_data, colWidths=[doc_width / 4] * 4)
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
    story.append(summary)
    story.append(Spacer(1, 16))

    # ══════════════════════════════════════════════════════════════
    # LEDGER TABLE
    # ══════════════════════════════════════════════════════════════
    story.append(Paragraph("TRANSACTION LEDGER", label_style))
    story.append(Spacer(1, 5))

    header_row = [
        Paragraph("No.", th_style),
        Paragraph("Date", th_style),
        Paragraph("Receipt", th_style),
        Paragraph("Payor", th_style),
        Paragraph("Type", th_style),
        Paragraph("Method", th_style),
        Paragraph("Plot", th_style),
        Paragraph("Amount", th_right),
    ]
    rows = [header_row]

    for i, p in enumerate(payments_list, start=1):
        memorial = p.memorial
        payor = memorial.name if memorial and memorial.name else "—"
        plot = memorial.plot_key if memorial else "—"
        rows.append([
            Paragraph(f"{i:02d}", td_style),
            Paragraph(p.paid_on.strftime("%b %d, %Y") if p.paid_on else "—", td_style),
            Paragraph(p.receipt_no or "—", td_style),
            Paragraph(payor, td_style),
            Paragraph(_payment_type_label(p), td_style),
            Paragraph(p.get_method_display() or "—", td_style),
            Paragraph(plot or "—", td_style),
            Paragraph(f"&#8369;{p.amount:,.2f}", td_right),
        ])

    if not payments_list:
        rows.append([
            Paragraph("—", td_style),
            Paragraph("No transactions recorded yet", td_style),
            Paragraph("—", td_style),
            Paragraph("—", td_style),
            Paragraph("—", td_style),
            Paragraph("—", td_style),
            Paragraph("—", td_style),
            Paragraph("&#8369;0.00", td_right),
        ])

    col_widths = [
        12 * mm,   # No.
        24 * mm,   # Date
        26 * mm,   # Receipt
        52 * mm,   # Payor
        22 * mm,   # Type
        28 * mm,   # Method
        42 * mm,   # Plot
        26 * mm,   # Amount
    ]
    # Stretch the last column if we're short of full width
    used = sum(col_widths)
    if used < doc_width:
        col_widths[-1] += (doc_width - used)

    tx_table = Table(rows, colWidths=col_widths, repeatRows=1)
    tx_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE_GREY),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
    ]))
    story.append(tx_table)
    story.append(Spacer(1, 6))

    # ══════════════════════════════════════════════════════════════
    # RUNNING BALANCE BAR
    # ══════════════════════════════════════════════════════════════
    balance_bar = Table(
        [[
            Paragraph("RUNNING BALANCE", total_label),
            Paragraph(f"&#8369;{total_balance:,.2f}", total_value),
        ]],
        colWidths=[doc_width - 45 * mm, 45 * mm],
    )
    balance_bar.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY_DARK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(balance_bar)
    story.append(Spacer(1, 14))

    # ══════════════════════════════════════════════════════════════
    # FOOTER NOTE
    # ══════════════════════════════════════════════════════════════
    story.append(HRFlowable(
        width="100%", thickness=0.6, color=BORDER,
        spaceBefore=0, spaceAfter=6,
    ))
    story.append(Paragraph(
        "Every entry in this ledger is numbered, dated, and signed. "
        "Receipts are issued sequentially. No entry may be deleted — "
        "only corrected with a countersigned adjustment. "
        "Manila South Cemetery · Est. 1903 · Makati City, Metro Manila.",
        foot_style,
    ))

    # ── Build & return ──────────────────────────────────────────
    doc.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()

    filename = f"MSouth_Payments_Ledger_{date.today().strftime('%Y%m%d')}.pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response




@never_cache
def admin_vacancy(request):
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    # ----------------------------------------------------------------
    # Summary strip
    # ----------------------------------------------------------------
    total_plots = MemorialRecord.objects.count()
    available_plots = MemorialRecord.objects.filter(status="vacant").count()
    occupied_plots = total_plots - available_plots
    cluster_count = (
        MemorialRecord.objects
        .values("cluster")
        .distinct()
        .count()
    )

    # ----------------------------------------------------------------
    # Cluster ledger
    # ----------------------------------------------------------------
    cluster_rows = (
        MemorialRecord.objects
        .values("cluster")
        .annotate(
            total=Count("id"),
            available=Count("id", filter=Q(status="vacant")),
        )
        .order_by("cluster")
    )

    clusters = []
    for row in cluster_rows:
        total = row["total"]
        avail = row["available"]
        occ = total - avail
        occ_pct = round((occ / total) * 100) if total else 0
        clusters.append({
            "name": f"Cluster {row['cluster']}",
            "columns": occ,  # placeholder — see note below
            "total": total,
            "available": avail,
            "occupied": occ,
            "pct": occ_pct,
        })

    # ----------------------------------------------------------------
    # Plot map — build a grid from the actual cluster/column/row data
    # ----------------------------------------------------------------
    records = MemorialRecord.objects.values(
        "cluster", "column_no", "row_no", "status", "plot_key", "name"
    )
    plot_lookup = {}
    max_row = 0
    max_col = 0
    for r in records:
        key = (r["cluster"], r["column_no"], r["row_no"])
        plot_lookup[key] = r
        if r["row_no"] > max_row:
            max_row = r["row_no"]
        if r["column_no"] > max_col:
            max_col = r["column_no"]

    # Group plots by cluster for the grid render
    cluster_grids = []
    for cluster_row in cluster_rows:
        cluster_no = cluster_row["cluster"]
        cluster_records = [
            r for r in records if r["cluster"] == cluster_no
        ]
        if not cluster_records:
            continue

        c_max_row = max(r["row_no"] for r in cluster_records)
        c_max_col = max(r["column_no"] for r in cluster_records)

        grid_rows = []
        for row_no in range(1, c_max_row + 1):
            cells = []
            for col_no in range(1, c_max_col + 1):
                rec = plot_lookup.get((cluster_no, col_no, row_no))
                if rec is None:
                    cells.append({
                        "state": "unsurveyed",
                        "plot_key": "",
                        "name": "",
                        "coord": f"{row_no}-{col_no:02d}",
                    })
                else:
                    state = "available" if rec["status"] == "vacant" else "occupied"
                    cells.append({
                        "state": state,
                        "plot_key": rec["plot_key"],
                        "name": rec["name"] or "",
                        "coord": f"{row_no}-{col_no:02d}",
                    })
            grid_rows.append({
                "row_no": row_no,
                "cells": cells,
            })

        cluster_grids.append({
            "cluster_no": cluster_no,
            "cluster_name": f"Cluster {cluster_no}",
            "max_col": c_max_col,
            "rows": grid_rows,
            "total": cluster_row["total"],
            "available": cluster_row["available"],
        })

    # Has any real data?
    has_data = total_plots > 0

    context = {
        "admin": admin,
        "total_plots": total_plots,
        "available_plots": available_plots,
        "occupied_plots": occupied_plots,
        "cluster_count": cluster_count,
        "clusters": clusters,
        "cluster_grids": cluster_grids,
        "has_data": has_data,
        "max_row": max_row,
        "max_col": max_col,
    }
    return render(request, "pages/admin-vacancy.html", context)



@never_cache
def admin_vacancy_export(request):
    """
    Download the vacancy survey (summary + cluster ledger) as a PDF.
    """
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    # ── Data ────────────────────────────────────────────────────
    total_plots = MemorialRecord.objects.count()
    available_plots = MemorialRecord.objects.filter(status="vacant").count()
    occupied_plots = total_plots - available_plots

    cluster_rows = list(
        MemorialRecord.objects
        .values("cluster")
        .annotate(
            total=Count("id"),
            available=Count("id", filter=Q(status="vacant")),
            columns=Count("column_no", distinct=True),
        )
        .order_by("cluster")
    )
    cluster_count = len(cluster_rows)
    overall_pct = round((occupied_plots / total_plots) * 100) if total_plots else 0

    # ── Palette ─────────────────────────────────────────────────
    NAVY      = colors.HexColor("#1a2742")
    NAVY_DARK = colors.HexColor("#0f1a2e")
    RED       = colors.HexColor("#b83a2e")
    OFF_WHITE = colors.HexColor("#f5f2ec")
    MUTED     = colors.HexColor("#6b6f76")
    BORDER    = colors.HexColor("#c9c5bd")
    ZEBRA     = colors.HexColor("#faf8f4")
    LINE_GREY = colors.HexColor("#e9e6df")

    # ── Document ────────────────────────────────────────────────
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=14 * mm, rightMargin=14 * mm,
        topMargin=16 * mm, bottomMargin=14 * mm,
        title="Manila South Cemetery — Vacancy Survey",
        author="GraveGuard Records Office",
    )
    doc_width = doc.width

    # ── Styles ──────────────────────────────────────────────────
    styles = getSampleStyleSheet()

    def style(name, parent="Normal", **kw):
        return ParagraphStyle(name, parent=styles[parent], **kw)

    brand_style = style("VBrand", fontName="Helvetica-Bold", fontSize=8, leading=10,
                        textColor=MUTED, spaceAfter=2)
    title_style = style("VTitle", parent="Title", fontName="Times-Bold", fontSize=22,
                        leading=26, textColor=NAVY, alignment=0, spaceAfter=2)
    subtitle_style = style("VSub", fontName="Helvetica", fontSize=8.5, leading=11,
                           textColor=MUTED)
    label_style = style("VLabel", fontName="Helvetica-Bold", fontSize=7.5, leading=10,
                        textColor=MUTED)
    value_style = style("VValue", fontName="Helvetica-Bold", fontSize=13, leading=16,
                        textColor=NAVY)
    th_style = style("VTH", fontName="Helvetica-Bold", fontSize=7.5, leading=10,
                     textColor=colors.white)
    th_right = style("VTHR", fontName="Helvetica-Bold", fontSize=7.5, leading=10,
                     textColor=colors.white, alignment=2)
    td_style = style("VTD", fontName="Helvetica", fontSize=8.5, leading=11,
                     textColor=NAVY)
    td_right = style("VTDR", fontName="Helvetica", fontSize=8.5, leading=11,
                     textColor=NAVY, alignment=2)
    total_label = style("VTL", fontName="Helvetica-Bold", fontSize=9, leading=12,
                        textColor=colors.white, alignment=2)
    total_value = style("VTV", fontName="Times-Bold", fontSize=14, leading=16,
                        textColor=colors.white, alignment=2)
    foot_style = style("VFoot", fontName="Helvetica-Oblique", fontSize=7.5, leading=11,
                       textColor=MUTED, alignment=1)

    story = []

    # ══ HEADER ══════════════════════════════════════════════════
    header = Table(
        [
            [Paragraph("MANILA SOUTH CEMETERY · RECORDS OFFICE", brand_style)],
            [Paragraph("Vacancy Survey", title_style)],
            [Paragraph(
                f"Generated {timezone.localtime().strftime('%B %d, %Y at %I:%M %p')} "
                f"· {total_plots} plot{'s' if total_plots != 1 else ''} "
                f"across {cluster_count} cluster{'s' if cluster_count != 1 else ''}",
                subtitle_style,
            )],
        ],
        colWidths=[doc_width],
    )
    header.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    story.append(header)
    story.append(Spacer(1, 4))
    story.append(HRFlowable(width="100%", thickness=2, color=RED,
                            spaceBefore=0, spaceAfter=10))

    # ══ SUMMARY STRIP ═══════════════════════════════════════════
    summary = Table(
        [
            [Paragraph("TOTAL PLOTS", label_style),
             Paragraph("AVAILABLE", label_style),
             Paragraph("OCCUPIED", label_style),
             Paragraph("CLUSTERS", label_style)],
            [Paragraph(f"{total_plots:,}", value_style),
             Paragraph(f"{available_plots:,}", value_style),
             Paragraph(f"{occupied_plots:,}", value_style),
             Paragraph(str(cluster_count), value_style)],
        ],
        colWidths=[doc_width / 4] * 4,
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
    story.append(summary)
    story.append(Spacer(1, 16))

    # ══ CLUSTER LEDGER ══════════════════════════════════════════
    story.append(Paragraph("VACANCY BY CLUSTER", label_style))
    story.append(Spacer(1, 5))

    rows = [[
        Paragraph("Cluster", th_style),
        Paragraph("Columns", th_right),
        Paragraph("Total Plots", th_right),
        Paragraph("Available", th_right),
        Paragraph("Occupied", th_right),
        Paragraph("Occupancy", th_right),
    ]]

    for row in cluster_rows:
        total = row["total"]
        avail = row["available"]
        occ = total - avail
        pct = round((occ / total) * 100) if total else 0
        rows.append([
            Paragraph(f"Cluster {row['cluster']}", td_style),
            Paragraph(str(row["columns"]), td_right),
            Paragraph(f"{total:,}", td_right),
            Paragraph(f"{avail:,}", td_right),
            Paragraph(f"{occ:,}", td_right),
            Paragraph(f"{pct}%", td_right),
        ])

    if not cluster_rows:
        rows.append([
            Paragraph("No survey data loaded yet", td_style),
            Paragraph("—", td_right), Paragraph("—", td_right),
            Paragraph("—", td_right), Paragraph("—", td_right),
            Paragraph("0%", td_right),
        ])

    first = 70 * mm
    rest = (doc_width - first) / 5
    col_widths = [first] + [rest] * 5

    ledger = Table(rows, colWidths=col_widths, repeatRows=1)
    ledger.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE_GREY),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
    ]))
    story.append(ledger)
    story.append(Spacer(1, 6))

    # ══ OVERALL OCCUPANCY BAR ═══════════════════════════════════
    bar = Table(
        [[
            Paragraph("OVERALL OCCUPANCY", total_label),
            Paragraph(f"{overall_pct}%", total_value),
        ]],
        colWidths=[doc_width - 45 * mm, 45 * mm],
    )
    bar.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY_DARK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(bar)
    story.append(Spacer(1, 14))

    # ══ FOOTER NOTE ═════════════════════════════════════════════
    story.append(HRFlowable(width="100%", thickness=0.6, color=BORDER,
                            spaceBefore=0, spaceAfter=6))
    story.append(Paragraph(
        "Plots are marked only after physical verification. A plot's status is "
        "updated by hand and countersigned by the records administrator. "
        "Manila South Cemetery · Est. 1903 · Makati City, Metro Manila.",
        foot_style,
    ))

    # ── Build & return ──────────────────────────────────────────
    doc.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()

    filename = f"MSouth_Vacancy_Survey_{date.today().strftime('%Y%m%d')}.pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response









def admin_logout(request):
    """Clear the admin session and return to the login page."""
    request.session.flush()
    return redirect("admin-login")


@never_cache
def admin_admins(request):
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    # Role check
    if not _is_administrator(request):
        return render(request, "pages/admin-admins.html", {
            "admin": admin,
            "is_admin_role": False,
            "unauthorized": True,
            "admins": [],
        })

    context = {
        "admin": admin,
        "is_admin_role": True,
        "unauthorized": False,
        "admins": AdminCredential.objects.order_by("last_name", "first_name"),
        "error": None,
    }

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "").strip()
        first_name = request.POST.get("first_name", "").strip()
        last_name = request.POST.get("last_name", "").strip()
        role = request.POST.get("role", "staff")

        # Validate
        if not username or not password or not first_name or not last_name:
            context["error"] = "Please fill in all fields."
            return render(request, "pages/admin-admins.html", context)

        if AdminCredential.objects.filter(username=username).exists():
            context["error"] = f"The username '{username}' is already taken."
            return render(request, "pages/admin-admins.html", context)

        if len(password) < 6:
            context["error"] = "Password must be at least 6 characters."
            return render(request, "pages/admin-admins.html", context)

        # Create the new admin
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

        # Reload the page with a success flag
        context["admins"] = AdminCredential.objects.order_by("last_name", "first_name")
        context["success"] = f"Administrator '{new_admin.full_name}' added."
        return render(request, "pages/admin-admins.html", context)

    return render(request, "pages/admin-admins.html", context)


@never_cache
def admin_delete_admin(request, admin_id):
    """Delete an admin account. Only administrators can do this."""
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    if not _is_administrator(request):
        return render(request, "pages/admin-admins.html", {
            "admin": admin,
            "is_admin_role": False,
            "unauthorized": True,
            "admins": [],
        })

    if request.method != "POST":
        return redirect("admin-admins")

    try:
        target = AdminCredential.objects.get(pk=admin_id)
    except AdminCredential.DoesNotExist:
        return redirect("admin-admins")

    # Cannot delete yourself
    if target.pk == admin.pk:
        return render(request, "pages/admin-admins.html", {
            "admin": admin,
            "is_admin_role": True,
            "unauthorized": False,
            "admins": AdminCredential.objects.order_by("last_name", "first_name"),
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
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    if not _is_administrator(request):
        return render(request, "pages/admin-logs.html", {
            "admin": admin,
            "is_admin_role": False,
            "unauthorized": True,
            "logs": [],
        })

    return render(request, "pages/admin-logs.html", {
        "admin": admin,
        "is_admin_role": True,
        "unauthorized": False,
        "logs": AdminLog.objects.order_by("-created_at")[:200],
    })

# ============================================================
# GRAVES (list + add + delete)
# ============================================================

@never_cache
def admin_graves(request):
    """List all memorial records, with add and delete."""
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    # Build the query set
    records = MemorialRecord.objects.order_by("cluster", "column_no", "row_no")

    # Optional search
    q = request.GET.get("q", "").strip()
    if q:
        records = records.filter(
            models.Q(name__icontains=q) |
            models.Q(plot_key__icontains=q)
        )

    # Optional status filter
    status_filter = request.GET.get("status", "").strip()
    if status_filter in ("occupied", "reserved", "vacant"):
        records = records.filter(status=status_filter)

    context = {
        "admin": admin,
        "is_admin_role": _is_administrator(request),
        "records": records,
        "query": q,
        "status_filter": status_filter,
        "error": None,
        "success": None,
        "open_modal": False,
    }

    # Handle the add form POST
    if request.method == "POST":
        try:
            cluster = int(request.POST.get("cluster", 0))
            column_no = int(request.POST.get("column_no", 0))
            row_no = int(request.POST.get("row_no", 0))
        except (TypeError, ValueError):
            context["error"] = "Cluster, column, and row must be numbers."
            context["open_modal"] = True
            return render(request, "pages/admin-graves.html", context)

        if cluster < 1 or column_no < 1 or row_no < 1:
            context["error"] = "Cluster, column, and row must be positive numbers."
            context["open_modal"] = True
            return render(request, "pages/admin-graves.html", context)

        plot_key = f"CL{cluster}-C{column_no}-R{row_no}"

        if MemorialRecord.objects.filter(plot_key=plot_key).exists():
            context["error"] = f"The plot {plot_key} already has a record."
            context["open_modal"] = True
            return render(request, "pages/admin-graves.html", context)

        status = request.POST.get("status", "occupied")
        if status not in ("occupied", "reserved", "vacant"):
            status = "occupied"

        # Lease fields only apply to occupied or reserved
        lease_years = request.POST.get("lease_years") or None
        payment_amount = request.POST.get("payment_amount") or None
        is_paid = request.POST.get("is_paid") == "on"
        verified = request.POST.get("verified") == "on"

        record = MemorialRecord(
            cluster=cluster,
            column_no=column_no,
            row_no=row_no,
            status=status,
            name=request.POST.get("name", "").strip(),
            birth_date=request.POST.get("birth_date", "").strip(),
            death_date=request.POST.get("death_date", "").strip(),
            quote=request.POST.get("quote", "").strip(),
            notes=request.POST.get("notes", "").strip(),
            is_paid=is_paid,
            verified=verified,
            created_by=admin,
            updated_by=admin,
        )

        if lease_years:
            try:
                record.lease_years = int(lease_years)
            except ValueError:
                record.lease_years = None
        if payment_amount:
            try:
                record.payment_amount = float(payment_amount)
            except ValueError:
                record.payment_amount = None

        # Optional photo upload (only if there is a file)
        if request.FILES.get("photo"):
            record.photo = request.FILES["photo"]

        # Optional Google Drive URL
        record.photo_url = request.POST.get("photo_url", "").strip()

        # paid_on can be explicit or auto (5 days after death)
        paid_on_str = request.POST.get("paid_on", "").strip()
        if paid_on_str:
            try:
                from datetime import datetime
                record.paid_on = datetime.strptime(paid_on_str, "%Y-%m-%d").date()
            except ValueError:
                pass

        record.save()

        _log_action(
            "record_added",
            actor=admin,
            note=f"{record.plot_key} · {record.name or 'Vacant'}",
        )

        # Reload
        return redirect("admin-graves")

    return render(request, "pages/admin-graves.html", context)


@never_cache
def admin_grave_delete(request, record_id):
    """Delete a memorial record."""
    guard = _admin_guard(request)
    if guard:
        return guard

    admin = _load_admin(request)
    if admin is None:
        return redirect("admin-login")

    if not _is_administrator(request):
        return redirect("admin-graves")

    if request.method != "POST":
        return redirect("admin-graves")

    try:
        record = MemorialRecord.objects.get(pk=record_id)
    except MemorialRecord.DoesNotExist:
        return redirect("admin-graves")

    _log_action(
        "record_deleted",
        actor=admin,
        note=f"{record.plot_key} · {record.name or 'Vacant'}",
    )
    record.delete()

    return redirect("admin-graves")





from django.http import JsonResponse
from django.views.decorators.http import require_GET
from .models import MemorialRecord


@require_GET
def memorial_list(request):
    """GET /api/memorials/  ->  {"count": N, "records": [...]}"""
    qs = MemorialRecord.objects.all()

    records = []
    for r in qs:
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

from django.db.models import Max, Count
from django.http import JsonResponse
from .models import MemorialRecord

def memorials_version(request):
    agg = MemorialRecord.objects.aggregate(last=Max("updated_at"), n=Count("id"))
    last = agg["last"].isoformat() if agg["last"] else "0"
    return JsonResponse({"version": f"{last}|{agg['n']}"})
