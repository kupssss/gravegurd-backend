# ============================================================
# analytics_engine.py
# ============================================================

"""
GraveGuard predictive payment analytics.  Pure Python, no extra packages.

Three parts:
  1. analyze_record / analyze_all : a rule-based risk score (0-100) for every plot
  2. forecast_renewals            : expected renewal income per month, from lease end dates
  3. fit_forecast                 : trend forecast of monthly collections, with a backtest

Every weight below is a starting assumption and can be changed in one place.
"""

from datetime import date, datetime
from statistics import mean

from django.db.models import Sum
from django.db.models.functions import TruncMonth

from .models import (
    LEASE_FEE,
    LEASE_TERM_YEARS,
    LeaseOutcome,
    MemorialRecord,
    Payment,
    PlotInspection,
    add_years,
)


# ============================================================
# SETTINGS YOU CAN CHANGE
# ============================================================

# Points added to a plot's risk score (maximum total is capped at 100).
W = {
    "unpaid": 25,               # current lease term not paid
    "overdue_30": 8,            # unpaid for more than 30 days (while tracked in the system)
    "overdue_90": 15,           # unpaid for more than 90 days (while tracked in the system)
    "late_30": 10,              # a past renewal was paid more than 30 days late
    "late_90": 20,              # a past renewal was paid more than 90 days late
    "no_history": 5,            # nothing on file about any payment
    "poor_engagement": 25,      # plot inspections show little sign of visits
    "fair_engagement": 12,
    "unknown_engagement": 8,    # no recent inspection, so we do not know
    "first_renewal": 10,        # family has no renewal track record yet
}

HIGH_AT = 60        # score at or above this = High risk
MEDIUM_AT = 30      # score at or above this = Medium risk

LATE_GRACE_DAYS = 30
INSPECTION_STALE_DAYS = 365     # an older inspection counts as "unknown"
POOR_ENGAGEMENT_BELOW = 35
GOOD_ENGAGEMENT_FROM = 65

# Assumed chance that a lease is renewed, by risk level.
# These are assumptions until enough real outcomes are logged to measure them.
RENEWAL_PROBABILITY = {"low": 0.95, "medium": 0.80, "high": 0.50}
CONSERVATIVE_SHIFT = 0.15       # conservative scenario = probability minus this (never below 0.20)

# Shown on the Analytics page so the panel can see exactly how the score works.
RISK_RULES = [
    ("Current lease term is unpaid", "+25"),
    ("Unpaid for more than 30 days / more than 90 days (counted from when the record entered the system)", "+8 / +15"),
    ("A past renewal was paid more than 30 days / more than 90 days late", "+10 / +20"),
    ("No payment history on file", "+5"),
    ("Plot inspections show poor / fair engagement", "+25 / +12"),
    ("No inspection in the last 12 months", "+8"),
    ("No renewal track record yet (first renewal)", "+10"),
]


# ============================================================
# SMALL HELPERS
# ============================================================

def shift_month(d, months):
    index = d.year * 12 + (d.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def _level(score):
    if score >= HIGH_AT:
        return "high"
    if score >= MEDIUM_AT:
        return "medium"
    return "low"


# ============================================================
# 1. RISK SCORE FOR ONE PLOT
# ============================================================

def analyze_record(r, today):
    """
    Returns a dict describing one record's payment position and risk,
    or None if the lease cannot be worked out (no readable death date).
    """
    start = r.lease_start
    n = r.lease_term_number
    if not start or not n:
        return None

    term_start = add_years(start, LEASE_TERM_YEARS * (n - 1))
    end = add_years(start, LEASE_TERM_YEARS * n)
    days_to_end = (end - today).days

    unpaid = r.payment_status_label in ("Unpaid", "Renewal due")

    # Overdue days are counted from the later of (a) the day the term started and
    # (b) the day this record entered the system. Records typed in years after the
    # fact would otherwise show absurd delays (e.g. 1,000+ days) that nobody could
    # verify, because the system cannot know what was paid before it existed.
    tracked_since = r.created_at.date() if r.created_at else term_start
    overdue_from = max(term_start, tracked_since)
    overdue_days = max(0, (today - overdue_from).days) if unpaid else 0

    # ---- payment history (uses prefetched payments) ----
    payments = list(r.payments.all())
    late_days = []
    paid_renewal_terms = set()
    for p in payments:
        t = r.term_for_date(p.paid_on)
        if not t:
            continue
        due_from = add_years(start, LEASE_TERM_YEARS * (t - 1))
        # Only renewals (term 2+) have a real due date. A first-lease payment date
        # reflects burial / data entry, not how reliably the family pays.
        if t >= 2:
            late_days.append((p.paid_on - due_from).days)
        if 2 <= t < n:
            paid_renewal_terms.add(t)

    legacy_renewals = max(0, min(r.paid_through_term or 0, n - 1) - 1)
    prior_renewals = max(len(paid_renewal_terms), legacy_renewals)

    # ---- score ----
    points = []  # (text, points)

    if unpaid:
        points.append(("Renewal unpaid" if n > 1 else "First lease unpaid", W["unpaid"]))
        if overdue_days > 90:
            points.append((f"Overdue {overdue_days} days", W["overdue_90"]))
        elif overdue_days > 30:
            points.append((f"Overdue {overdue_days} days", W["overdue_30"]))

    worst_late = max(late_days) if late_days else 0
    if worst_late > 90:
        points.append((f"A past renewal was paid {worst_late} days late", W["late_90"]))
    elif worst_late > LATE_GRACE_DAYS:
        points.append((f"A past renewal was paid {worst_late} days late", W["late_30"]))

    if not payments and not r.paid_through_term:
        points.append(("No payment history on file", W["no_history"]))

    recent = [
        i for i in r.inspections.all()
        if (today - i.inspected_on).days <= INSPECTION_STALE_DAYS
    ][:3]
    engagement = round(mean(i.engagement_score for i in recent)) if recent else None

    if engagement is None:
        points.append(("No recent inspection", W["unknown_engagement"]))
    elif engagement < POOR_ENGAGEMENT_BELOW:
        points.append((f"Poor upkeep signs (engagement {engagement})", W["poor_engagement"]))
    elif engagement < GOOD_ENGAGEMENT_FROM:
        points.append((f"Fair upkeep signs (engagement {engagement})", W["fair_engagement"]))

    facing_first_renewal = (n >= 2 and unpaid) or (n == 1 and not unpaid and days_to_end <= 365)
    if prior_renewals == 0 and facing_first_renewal:
        points.append(("No renewal track record yet", W["first_renewal"]))

    score = min(100, sum(p for _, p in points))
    level = _level(score)

    top = sorted(points, key=lambda x: -x[1])[:3]
    reasons_text = "; ".join(f"{t} (+{p})" for t, p in top) if top else "No risk signals"

    if unpaid:
        due_text = f"Overdue {overdue_days} days" if overdue_days else "Due now"
    else:
        due_text = f"Due {end:%b} {end.day}, {end.year}"

    return {
        "id": r.id,
        "plot_key": r.plot_key,
        "name": r.name,
        "term_number": n,
        "term_label": r.lease_term_label,
        "lease_end": end,
        "days_to_end": days_to_end,
        "unpaid": unpaid,
        "overdue_days": overdue_days,
        "due_text": due_text,
        "amount_due": float(LEASE_FEE),
        "score": score,
        "level": level,
        "probability": RENEWAL_PROBABILITY[level],
        "reasons_text": reasons_text,
        "engagement": engagement,
    }


def analyze_all(today=None):
    """Analyse every non-vacant plot. Returns (list_of_analyses, number_skipped)."""
    today = today or date.today()
    qs = (
        MemorialRecord.objects
        .exclude(status="vacant")
        .prefetch_related("payments", "inspections")
    )
    results = []
    skipped = 0
    for r in qs:
        a = analyze_record(r, today)
        if a is None:
            skipped += 1
        else:
            results.append(a)
    return results, skipped


def summarize_risk(analyses):
    total = len(analyses)
    counts = {"high": 0, "medium": 0, "low": 0}
    for a in analyses:
        counts[a["level"]] += 1

    def pct(k):
        return round(100 * counts[k] / total) if total else 0

    return {
        "total": total,
        "high": counts["high"],
        "medium": counts["medium"],
        "low": counts["low"],
        "high_pct": pct("high"),
        "medium_pct": pct("medium"),
        "low_pct": max(0, 100 - pct("high") - pct("medium")) if total else 0,
    }


# ============================================================
# 2. EXPECTED RENEWAL INCOME (from lease end dates)
# ============================================================

def forecast_renewals(analyses, months=24, today=None):
    """
    Each paid plot owes the next fee on its lease end date.
    Expected income = fee x chance of renewal (from the risk level).
    Plots already unpaid are reported as 'outstanding now'.
    """
    today = today or date.today()
    first = today.replace(day=1)
    fee = float(LEASE_FEE)

    buckets = [
        {
            "date": shift_month(first, i),
            "count": 0,
            "conservative": 0.0,
            "expected": 0.0,
            "optimistic": 0.0,
        }
        for i in range(months)
    ]
    outstanding = {"count": 0, "amount": 0.0, "expected": 0.0}

    for a in analyses:
        p = a["probability"]
        if a["unpaid"]:
            outstanding["count"] += 1
            outstanding["amount"] += fee
            outstanding["expected"] += fee * p
            continue

        end = a["lease_end"]
        idx = (end.year - first.year) * 12 + (end.month - first.month)
        if 0 <= idx < months:
            b = buckets[idx]
            b["count"] += 1
            b["conservative"] += fee * max(0.20, p - CONSERVATIVE_SHIFT)
            b["expected"] += fee * p
            b["optimistic"] += fee

    def totals(n):
        part = buckets[:n]
        return {
            "count": sum(b["count"] for b in part),
            "conservative": sum(b["conservative"] for b in part),
            "expected": sum(b["expected"] for b in part),
            "optimistic": sum(b["optimistic"] for b in part),
        }

    return {
        "buckets": buckets,
        "totals12": totals(12),
        "totals24": totals(24),
        "outstanding": outstanding,
    }


# ============================================================
# 3. TREND FORECAST OF MONTHLY COLLECTIONS
# ============================================================

def collections_history(today=None, months=24):
    """Monthly payment totals for the last `months` COMPLETE months (current month excluded)."""
    today = today or date.today()
    this_month = today.replace(day=1)
    first = shift_month(this_month, -months)

    rows = (
        Payment.objects
        .filter(paid_on__gte=first, paid_on__lt=this_month)
        .annotate(month=TruncMonth("paid_on"))
        .values("month")
        .annotate(total=Sum("amount"))
        .order_by()
    )
    by_month = {}
    for row in rows:
        month = row["month"]
        if isinstance(month, datetime):
            month = month.date()
        by_month[month.replace(day=1)] = float(row["total"])

    dates = [shift_month(first, i) for i in range(months)]
    return dates, [by_month.get(d, 0.0) for d in dates]


def _linear(values, horizon):
    n = len(values)
    if n < 3:
        return None
    mx = (n - 1) / 2
    my = sum(values) / n
    denom = sum((x - mx) ** 2 for x in range(n))
    slope = (sum((x - mx) * (y - my) for x, y in enumerate(values)) / denom) if denom else 0.0
    intercept = my - slope * mx
    return [max(0.0, intercept + slope * (n + i)) for i in range(horizon)]


def _moving_average(values, horizon, window=3):
    if not values:
        return None
    base = mean(values[-window:])
    return [base] * horizon


def _wape(actual, predicted):
    """Weighted absolute percentage error. Safe when some months are zero."""
    total = sum(actual)
    if total <= 0:
        return None
    return sum(abs(a - p) for a, p in zip(actual, predicted)) / total


_METHOD_LABELS = {
    "linear": "linear trend",
    "moving_average": "3-month moving average",
}


def fit_forecast(values, horizon=6, holdout=3):
    """
    Back-test two simple methods on the last `holdout` months, keep the one with
    the lower error, and use it to forecast the next `horizon` months.
    """
    nonzero = sum(1 for v in values if v > 0)
    result = {
        "usable": False,
        "method": None,
        "method_label": "",
        "values": [],
        "wape": None,
        "mae": None,
        "nonzero_months": nonzero,
        "note": "",
    }

    if len(values) < holdout + 6 or nonzero < 4:
        result["note"] = (
            "Not enough payment history yet. At least 4 months with payments are "
            "needed before a trend forecast can be checked."
        )
        return result

    train, test = values[:-holdout], values[-holdout:]
    scored = {}
    for key, fn in (("linear", _linear), ("moving_average", _moving_average)):
        pred = fn(train, holdout)
        if pred is None:
            continue
        w = _wape(test, pred)
        if w is None:
            continue
        scored[key] = (w, mean(abs(a - p) for a, p in zip(test, pred)))

    if not scored:
        result["note"] = (
            "The last few months have no payments, so the forecast cannot be "
            "back-tested yet."
        )
        return result

    best = min(scored, key=lambda k: scored[k][0])
    fn = _linear if best == "linear" else _moving_average
    result.update(
        usable=True,
        method=best,
        method_label=_METHOD_LABELS[best],
        values=fn(values, horizon),
        wape=scored[best][0],
        mae=scored[best][1],
        note="Back-tested on the last 3 months of real payments.",
    )
    return result


# ============================================================
# DATA READINESS (shown to the panel: what the predictions rest on)
# ============================================================

def data_readiness(analyses, skipped, history_values):
    analysed = len(analyses)
    inspected = PlotInspection.objects.values("memorial").distinct().count()
    first_payment = Payment.objects.order_by("paid_on").values_list("paid_on", flat=True).first()

    return {
        "analysed": analysed,
        "excluded_no_date": skipped,
        "payments": Payment.objects.count(),
        "first_payment": first_payment,
        "months_with_payments": sum(1 for v in history_values if v > 0),
        "history_months": len(history_values),
        "inspected_plots": inspected,
        "inspection_pct": round(100 * inspected / analysed) if analysed else 0,
        "outcomes": LeaseOutcome.objects.count(),
    }