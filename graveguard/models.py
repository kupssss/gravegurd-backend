import calendar
import math
import re
from datetime import date, timedelta
from decimal import Decimal

import django
from django.contrib.auth.hashers import check_password as django_check_password
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q


# ============================================================
# SETTINGS YOU CAN CHANGE
# ============================================================

LEASE_TERM_YEARS = 5            # length of one lease / renewal term
BURIAL_OFFSET_DAYS = 5          # lease starts this many days after death (0 = on the death date)
LEASE_FEE = Decimal("5000.00")  # fee per term
PAYMENT_MUST_EQUAL_FEE = True   # False = accept any amount above zero
RENEWAL_WINDOW_DAYS = 90        # a payment this many days BEFORE a term starts counts for that term


# ============================================================
# DATE HELPERS
# ============================================================

def add_years(d, years):
    """Add years to a date. Feb 29 becomes Feb 28 on non-leap years."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def diff_ymd(start, end):
    """Exact (years, months, days) between two dates."""
    if end <= start:
        return (0, 0, 0)
    years = end.year - start.year
    months = end.month - start.month
    days = end.day - start.day
    if days < 0:
        months -= 1
        prev_month = end.month - 1 or 12
        prev_year = end.year if end.month > 1 else end.year - 1
        days += calendar.monthrange(prev_year, prev_month)[1]
    if months < 0:
        years -= 1
        months += 12
    return (years, months, days)


def ordinal(n):
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


# ============================================================
# ADMIN CREDENTIAL
# ============================================================

class AdminCredential(models.Model):
    ROLE_CHOICES = [
        ("admin", "Administrator"),
        ("staff", "Records Staff"),
        ("viewer", "Read Only"),
    ]

    id = models.AutoField(primary_key=True)
    username = models.CharField(max_length=50, unique=True)
    password = models.CharField(max_length=255)
    first_name = models.CharField(max_length=50)
    last_name = models.CharField(max_length=50)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="staff")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Admin Credential"
        verbose_name_plural = "Admin Credentials"
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return django_check_password(raw_password, self.password)

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def initials(self):
        return f"{self.first_name[:1]}{self.last_name[:1]}".upper() or "GU"


# ============================================================
# ADMIN LOG
# ============================================================

class AdminLog(models.Model):
    ACTION_CHOICES = [
        ("login", "Sign in"),
        ("logout", "Sign out"),
        ("login_failed", "Sign in failed"),
        ("admin_added", "Admin added"),
        ("admin_deleted", "Admin removed"),
        ("record_added", "Record added"),
        ("record_updated", "Record updated"),
        ("record_deleted", "Record removed"),
        ("payment_recorded", "Payment recorded"),
        ("vacancy_updated", "Vacancy updated"),
    ]

    id = models.AutoField(primary_key=True)
    action = models.CharField(max_length=30, choices=ACTION_CHOICES)
    actor_username = models.CharField(max_length=50, blank=True)
    actor_name = models.CharField(max_length=120, blank=True)
    target_username = models.CharField(max_length=50, blank=True)
    memorial = models.ForeignKey(
        "MemorialRecord",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="log_entries",
    )
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Admin Log"
        verbose_name_plural = "Admin Logs"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_action_display()} · {self.actor_username or 'unknown'} · {self.created_at:%Y-%m-%d %H:%M}"


# ============================================================
# DATE PARSER
# ============================================================

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10,
    "nov": 11, "dec": 12,
}


def parse_human_date(value):
    """
    Parse a free-text date into a date object.

    Handles: Dec 05,1955 | Dec 5 1955 | December 5, 1955 | Dec. 5, 1955 |
             Sept 23,2025 | 5 Dec 1955 | 5th of Dec 1955 | 1942-03-04 |
             03/04/1942 (month/day) | 03-04-1942 (month-day) | 1942

    Returns None if the string cannot be understood.
    """
    if not value:
        return None
    if isinstance(value, date):
        return value

    s = str(value).strip().lower()
    s = s.replace("\xa0", " ")
    s = s.replace("\u200b", "")
    s = s.replace("\u2013", "-")
    s = s.replace("\u2014", "-")
    s = re.sub(r"\s+", " ", s)

    m = re.match(r"([a-z]+)\.?\s+(\d{1,2}),?\s*(\d{4})", s)
    if m:
        month_name, day, year = m.groups()
        month = _MONTHS.get(month_name)
        if month:
            try:
                return date(int(year), month, int(day))
            except ValueError:
                pass

    m = re.match(r"(\d{1,2})(?:st|nd|rd|th)?(?:\s+of)?\s+([a-z]+)\.?,?\s*(\d{4})", s)
    if m:
        day, month_name, year = m.groups()
        month = _MONTHS.get(month_name)
        if month:
            try:
                return date(int(year), month, int(day))
            except ValueError:
                pass

    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = m.groups()
        try:
            return date(int(y), int(mo), int(d))
        except ValueError:
            pass

    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        mo, d, y = m.groups()
        try:
            return date(int(y), int(mo), int(d))
        except ValueError:
            pass

    m = re.match(r"(\d{1,2})-(\d{1,2})-(\d{4})", s)
    if m:
        mo, d, y = m.groups()
        try:
            return date(int(y), int(mo), int(d))
        except ValueError:
            pass

    m = re.match(r"^(\d{4})$", s)
    if m:
        try:
            return date(int(m.group(1)), 1, 1)
        except ValueError:
            pass

    return None


def term_number_from_death_text(death_text, today=None):
    """
    Current lease term number (1 = first lease, 2 = first renewal, ...)
    worked out from a free-text death date. Returns None if the date is unreadable.
    """
    death = parse_human_date(death_text)
    if not death:
        return None
    start = death + timedelta(days=BURIAL_OFFSET_DAYS)
    today = today or date.today()
    n = 1
    while add_years(start, LEASE_TERM_YEARS * n) <= today:
        n += 1
    return n


# ============================================================
# MEMORIAL RECORD
# ============================================================

class MemorialRecord(models.Model):

    STATUS_CHOICES = [
        ("occupied", "Occupied"),
        ("reserved", "Reserved"),
        ("vacant", "Vacant"),
    ]

    LEASE_YEAR_CHOICES = [
        (5, "5 years"),
        (4, "4 years"),
        (3, "3 years"),
        (2, "2 years"),
        (1, "1 year"),
    ]

    # -------- Location --------
    plot_key = models.CharField(max_length=20, unique=True, blank=True)
    cluster = models.PositiveSmallIntegerField()
    column_no = models.PositiveSmallIntegerField()
    row_no = models.PositiveSmallIntegerField()

    # -------- The deceased --------
    name = models.CharField(max_length=150, blank=True)
    birth_date = models.CharField(max_length=50, blank=True)
    death_date = models.CharField(max_length=50, blank=True)
    quote = models.TextField(blank=True)

    # -------- Photo --------
    photo = models.ImageField(upload_to="memorial_photos/", null=True, blank=True)
    photo_url = models.URLField(
        max_length=500,
        blank=True,
        help_text="Optional Google Drive link. Used if no local upload exists.",
    )

    # -------- Lease and payment --------
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="occupied")
    lease_years = models.PositiveSmallIntegerField(
        choices=LEASE_YEAR_CHOICES,
        null=True,
        blank=True,
    )
    payment_amount = models.DecimalField(
        max_digits=10, decimal_places=2,
        default=5000.00, null=True, blank=True,
    )
    is_paid = models.BooleanField(default=False)
    paid_on = models.DateField(null=True, blank=True)
    next_due_date = models.DateField(null=True, blank=True)
    paid_through_term = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Last lease term known to be paid. Set automatically. Covers records "
                  "that were already paid before automatic leases existed.",
    )

    # -------- Verification --------
    verified = models.BooleanField(default=False)
    notes = models.TextField(blank=True)

    # -------- Audit --------
    created_by = models.ForeignKey(
        AdminCredential,
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name="records_created",
    )
    updated_by = models.ForeignKey(
        AdminCredential,
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name="records_updated",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Memorial Record"
        verbose_name_plural = "Memorial Records"
        ordering = ["cluster", "column_no", "row_no"]
        indexes = [
            models.Index(fields=["cluster", "column_no", "row_no"]),
            models.Index(fields=["lease_years"]),
            models.Index(fields=["is_paid"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self):
        if self.status == "vacant":
            return f"{self.plot_key} · Vacant"
        return f"{self.plot_key} · {self.name}"

    # -------- Age --------

    @property
    def age(self):
        birth = parse_human_date(self.birth_date)
        death = parse_human_date(self.death_date)
        if not birth or not death:
            return ""
        years = death.year - birth.year
        if (death.month, death.day) < (birth.month, birth.day):
            years -= 1
        if years < 0:
            return ""
        return str(years)

    @property
    def age_label(self):
        a = self.age
        return f"{a} years old" if a else ""

    @property
    def age_display(self):
        if self.age:
            return self.age
        if self.birth_date and self.death_date:
            return "?"
        return ""

    # -------- Automatic lease --------

    @property
    def lease_start(self):
        """Death date + BURIAL_OFFSET_DAYS. None if the death date is unreadable."""
        death = parse_human_date(self.death_date)
        if not death:
            return None
        return death + timedelta(days=BURIAL_OFFSET_DAYS)

    @property
    def lease_term_number(self):
        """1 = first lease, 2 = second lease (1st renewal), ..."""
        start = self.lease_start
        if not start:
            return None
        n = 1
        today = date.today()
        while add_years(start, LEASE_TERM_YEARS * n) <= today:
            n += 1
        return n

    @property
    def lease_term_label(self):
        n = self.lease_term_number
        return f"{ordinal(n)} lease" if n else ""

    @property
    def renewal_count(self):
        """How many renewals have happened (0 during the first lease)."""
        n = self.lease_term_number
        return (n - 1) if n else None

    @property
    def current_term_start(self):
        n = self.lease_term_number
        if not n:
            return None
        return add_years(self.lease_start, LEASE_TERM_YEARS * (n - 1))

    @property
    def lease_end_date(self):
        n = self.lease_term_number
        if not n:
            return None
        return add_years(self.lease_start, LEASE_TERM_YEARS * n)

    @property
    def time_left(self):
        end = self.lease_end_date
        if not end:
            return None
        return diff_ymd(date.today(), end)

    @property
    def time_left_label(self):
        t = self.time_left
        if t is None:
            return ""
        y, m, d = t
        parts = []
        if y:
            parts.append(f"{y} year{'s' if y != 1 else ''}")
        if m:
            parts.append(f"{m} month{'s' if m != 1 else ''}")
        if d or not parts:
            parts.append(f"{d} day{'s' if d != 1 else ''}")
        return ", ".join(parts) + " left"

    def _computed_years_left(self):
        end = self.lease_end_date
        if not end:
            return None
        days = (end - date.today()).days
        return max(1, min(LEASE_TERM_YEARS, math.ceil(days / 365.25)))

    @property
    def lease_years_left(self):
        auto = self._computed_years_left()
        return auto if auto is not None else self.lease_years

    # -------- Which term does a payment date belong to? --------

    def term_for_date(self, d):
        """
        Term number a payment made on date d pays for.
        A payment up to RENEWAL_WINDOW_DAYS before a term starts counts for that term.
        """
        start = self.lease_start
        if not start or not d:
            return None
        n = 1
        while add_years(start, LEASE_TERM_YEARS * n) - timedelta(days=RENEWAL_WINDOW_DAYS) <= d:
            n += 1
        return n

    def _term_is_paid(self, n):
        # records already paid before automatic leases: trust the stored marker
        if self.paid_through_term and self.paid_through_term >= n:
            return True
        if not self.lease_start:
            return False
        for p in self.payments.all():
            t = self.term_for_date(p.paid_on)
            if t is not None and t >= n:
                return True
        return False

    @property
    def renewal_due(self):
        """True when the current term is 2 or higher and no payment covers it."""
        n = self.lease_term_number
        if not n or n == 1:
            return False
        return not self._term_is_paid(n)

    # -------- Status labels --------

    @property
    def lease_status(self):
        if self.status == "vacant":
            return "vacant"
        years = self.lease_years_left
        if not years:
            return "vacant"
        if self.renewal_due:
            return "critical"
        if years >= 4:
            return "active"
        if years >= 2:
            return "expiring"
        return "critical"

    @property
    def lease_status_label(self):
        return {
            "vacant": "Vacant",
            "active": "Active",
            "expiring": "Expiring",
            "critical": "Critical",
        }[self.lease_status]

    @property
    def payment_status_label(self):
        if self.status == "vacant":
            return "N/A"
        n = self.lease_term_number
        if n and n > 1:
            return "Renewal due" if self.renewal_due else "Paid"
        return "Paid" if self.is_paid else "Unpaid"

    @property
    def position(self):
        return f"Cluster {self.cluster} · Column {self.column_no} · Row {self.row_no}"

    @property
    def total_paid(self):
        return self.payments.aggregate(models.Sum("amount"))["amount__sum"] or 0

    @property
    def payment_count(self):
        return self.payments.count()

    @property
    def photo_display(self):
        if self.photo:
            try:
                return self.photo.url
            except ValueError:
                pass
        if self.photo_url:
            return self.photo_url
        return ""

    # -------- Save --------

    def _sync_lease_fields(self):
        """Keep stored lease_years / next_due_date in step with the automatic calculation."""
        end = self.lease_end_date
        if end:
            self.lease_years = self._computed_years_left()
            self.next_due_date = end
        elif self.paid_on and self.lease_years:  # fallback if death date is unreadable
            self.next_due_date = add_years(self.paid_on, self.lease_years)

    def save(self, *args, **kwargs):
        self.plot_key = f"CL{self.cluster}-C{self.column_no}-R{self.row_no}"

        if self.status == "vacant":
            self.name = ""
            self.birth_date = ""
            self.death_date = ""
            self.quote = ""
            self.photo = None
            self.photo_url = ""
            self.lease_years = None
            self.payment_amount = None
            self.is_paid = False
            self.paid_on = None
            self.next_due_date = None
            self.paid_through_term = None
            self.verified = False
        else:
            if self.is_paid and not self.paid_on and self.death_date:
                death = parse_human_date(self.death_date)
                if death:
                    # never in the future
                    self.paid_on = min(death + timedelta(days=BURIAL_OFFSET_DAYS), date.today())
            self._sync_lease_fields()

        is_new = self.pk is None
        was_paid = False
        if not is_new:
            was_paid = bool(
                MemorialRecord.objects.filter(pk=self.pk)
                .values_list("is_paid", flat=True)
                .first()
            )
        skip_auto_payment = getattr(self, "_skip_auto_payment", False)

        # atomic: if the payment is rejected, the record save is rolled back too
        with transaction.atomic():
            super().save(*args, **kwargs)

            if (
                self.status != "vacant"
                and self.is_paid
                and self.payment_amount
                and (is_new or not was_paid)
                and not skip_auto_payment
            ):
                Payment.objects.create(
                    memorial=self,
                    amount=self.payment_amount,
                    paid_on=self.paid_on or date.today(),
                    method="cash",
                    note="Initial payment on record creation." if is_new else "Marked as paid.",
                    recorded_by=self.updated_by or self.created_by,
                )

            # Marked as paid now: this covers whatever lease term is running today.
            if self.status != "vacant" and self.is_paid and (is_new or not was_paid):
                n = self.lease_term_number
                if n and (self.paid_through_term or 0) < n:
                    self.paid_through_term = n
                    MemorialRecord.objects.filter(pk=self.pk).update(paid_through_term=n)

    def renew(self, amount=None, paid_on=None, method="cash",
              reference_no="", note="", actor=None):
        """
        Record a renewal payment. Raises ValidationError if the payment is invalid.
        The term itself moves forward automatically; this only records the money.
        """
        paid_on = paid_on or date.today()
        term = self.term_for_date(paid_on)
        payment = Payment(
            memorial=self,
            amount=amount if amount is not None else LEASE_FEE,
            paid_on=paid_on,
            method=method,
            reference_no=reference_no,
            note=note or (f"Payment for {ordinal(term)} lease." if term else "Renewal payment."),
            recorded_by=actor,
        )
        payment.save()  # validates, then syncs this record's is_paid / paid_on
        self.refresh_from_db()
        return payment

    def _generate_receipt_no(self):
        """Kept for backward compatibility."""
        return Payment.next_receipt_no(self.paid_on)


# ============================================================
# PAYMENT
# ============================================================

def _positive_amount_constraint():
    # Django 5.1+ renamed CheckConstraint(check=...) to condition=...
    key = "condition" if django.VERSION >= (5, 1) else "check"
    return models.CheckConstraint(name="payment_amount_positive", **{key: Q(amount__gt=0)})


class Payment(models.Model):
    METHOD_CHOICES = [
        ("cash", "Cash"),
        ("bank_transfer", "Bank transfer"),
        ("check", "Check"),
        ("gcash", "GCash / E Wallet"),
    ]
    REFERENCE_REQUIRED_METHODS = ("bank_transfer", "check", "gcash")

    memorial = models.ForeignKey(
        MemorialRecord, on_delete=models.CASCADE, related_name="payments",
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=5000.00)
    paid_on = models.DateField()
    receipt_no = models.CharField(max_length=20, unique=True)
    method = models.CharField(max_length=20, choices=METHOD_CHOICES, default="cash")
    reference_no = models.CharField(
        max_length=50, blank=True,
        help_text="Required for bank transfer, check and GCash.",
    )
    note = models.CharField(max_length=255, blank=True)

    recorded_by = models.ForeignKey(
        AdminCredential,
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name="payments_recorded",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Payment"
        verbose_name_plural = "Payments"
        ordering = ["-paid_on", "-recorded_at"]
        constraints = [_positive_amount_constraint()]

    def __str__(self):
        return f"{self.receipt_no} · {self.memorial.plot_key} · ₱{self.amount}"

    # -------- Validation (runs from admin, views, shell, everywhere) --------

    def clean(self):
        super().clean()
        if not self.memorial_id:
            return

        errors = {}
        memorial = self.memorial

        if memorial.status == "vacant":
            raise ValidationError("You cannot record a payment for a vacant plot.")

        # amount
        if self.amount is not None:
            if self.amount <= 0:
                errors["amount"] = "Amount must be greater than zero."
            elif PAYMENT_MUST_EQUAL_FEE and Decimal(str(self.amount)) != LEASE_FEE:
                errors["amount"] = (
                    f"The lease fee is ₱{LEASE_FEE:,.2f} per {LEASE_TERM_YEARS}-year term."
                )

        # date
        if self.paid_on:
            if self.paid_on > date.today():
                errors["paid_on"] = "Payment date cannot be in the future."
            else:
                death = parse_human_date(memorial.death_date)
                if death and self.paid_on < death:
                    errors["paid_on"] = "Payment date cannot be before the date of death."

        # reference number
        if self.method in self.REFERENCE_REQUIRED_METHODS and not (self.reference_no or "").strip():
            errors["reference_no"] = "A reference number is required for this payment method."

        # duplicate payment for the same term
        if self.paid_on and "paid_on" not in errors:
            term = memorial.term_for_date(self.paid_on)
            if term:
                for p in memorial.payments.exclude(pk=self.pk):
                    if memorial.term_for_date(p.paid_on) == term:
                        errors["paid_on"] = (
                            f"The {ordinal(term)} lease is already paid (receipt {p.receipt_no})."
                        )
                        break

                covered = memorial.paid_through_term
                if (
                    "paid_on" not in errors
                    and covered and term <= covered
                    and memorial.payments.exclude(pk=self.pk).exists()
                ):
                    errors["paid_on"] = f"The {ordinal(term)} lease is already marked as paid."

        if errors:
            raise ValidationError(errors)

    # -------- Receipt number --------

    @staticmethod
    def next_receipt_no(paid_on=None):
        year = (paid_on or date.today()).year
        prefix = f"{year}-"
        latest = (
            Payment.objects
            .filter(receipt_no__startswith=prefix)
            .order_by("-receipt_no")
            .first()
        )
        last_num = 0
        if latest:
            try:
                last_num = int(latest.receipt_no.split("-")[1])
            except (IndexError, ValueError):
                last_num = 0
        return f"{prefix}{last_num + 1:04d}"

    # -------- Save --------

    def save(self, *args, **kwargs):
        is_new = self._state.adding

        with transaction.atomic():
            if not self.receipt_no:
                self.receipt_no = self.next_receipt_no(self.paid_on)
            if is_new:
                self.full_clean()  # last line of defence: nothing invalid reaches the database

            super().save(*args, **kwargs)

            if is_new:
                # keep the record's paid flag in step (queryset update avoids a save() loop)
                updates = {"is_paid": True, "payment_amount": self.amount}
                current_paid_on = (
                    MemorialRecord.objects.filter(pk=self.memorial_id)
                    .values_list("paid_on", flat=True)
                    .first()
                )
                if not current_paid_on or self.paid_on >= current_paid_on:
                    updates["paid_on"] = self.paid_on
                MemorialRecord.objects.filter(pk=self.memorial_id).update(**updates)

                rb = self.recorded_by
                AdminLog.objects.create(
                    action="payment_recorded",
                    actor_username=rb.username if rb else "",
                    actor_name=rb.full_name if rb else "",
                    memorial=self.memorial,
                    note=f"{self.receipt_no} · ₱{self.amount}",
                )


# ============================================================
# PLOT INSPECTION  (signs of family visits / upkeep)
# ============================================================

class PlotInspection(models.Model):
    RATING_CHOICES = [(i, str(i)) for i in range(1, 6)]  # 1 (worst) to 5 (best)

    memorial = models.ForeignKey(
        MemorialRecord, on_delete=models.CASCADE, related_name="inspections",
    )
    inspected_on = models.DateField(default=date.today)
    cleanliness = models.PositiveSmallIntegerField(
        choices=RATING_CHOICES, default=3,
        help_text="1 = overgrown / dirty, 5 = well kept.",
    )
    offerings = models.PositiveSmallIntegerField(
        choices=RATING_CHOICES, default=3,
        help_text="Flowers or candles. 1 = none, 5 = fresh and plentiful.",
    )
    plaque_condition = models.PositiveSmallIntegerField(
        choices=RATING_CHOICES, default=3,
        help_text="1 = damaged / unreadable, 5 = clean and intact.",
    )
    notes = models.CharField(max_length=255, blank=True)
    inspected_by = models.ForeignKey(
        AdminCredential, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="inspections_done",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Plot Inspection"
        verbose_name_plural = "Plot Inspections"
        ordering = ["-inspected_on", "-created_at"]   # newest first (analytics relies on this)
        indexes = [models.Index(fields=["memorial", "-inspected_on"])]

    def __str__(self):
        return f"{self.memorial.plot_key} · {self.inspected_on} · engagement {self.engagement_score}"

    @property
    def engagement_score(self):
        """0-100. Average of the three ratings, each rescaled from 1-5 to 0-100."""
        parts = [
            (v - 1) / 4 * 100
            for v in (self.cleanliness, self.offerings, self.plaque_condition)
        ]
        return round(sum(parts) / len(parts))

    def clean(self):
        super().clean()
        if self.inspected_on and self.inspected_on > date.today():
            raise ValidationError({"inspected_on": "Inspection date cannot be in the future."})


# ============================================================
# LEASE OUTCOME  (what actually happened when a term ended)
# ============================================================

class LeaseOutcome(models.Model):
    """
    One row per lease decision (renewed, lapsed, removed, transferred).

    plot_key and deceased_name are copied onto the row so the history survives
    even after the memorial record is deleted (memorial becomes NULL).
    """

    OUTCOME_CHOICES = [
        ("renewed", "Renewed"),
        ("lapsed", "Lapsed (not renewed)"),
        ("removed", "Removed"),
        ("transferred", "Transferred"),
    ]

    memorial = models.ForeignKey(
        MemorialRecord,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="outcomes",
    )
    plot_key = models.CharField(max_length=20, blank=True)
    deceased_name = models.CharField(max_length=150, blank=True)
    term_number = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="The lease term this outcome refers to (1 = first lease).",
    )
    outcome = models.CharField(max_length=20, choices=OUTCOME_CHOICES)
    decided_on = models.DateField(default=date.today)
    note = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(
        AdminCredential,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="outcomes_recorded",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Lease Outcome"
        verbose_name_plural = "Lease Outcomes"
        ordering = ["-decided_on", "-recorded_at"]
        indexes = [models.Index(fields=["outcome"])]

    def __str__(self):
        key = self.plot_key or (self.memorial.plot_key if self.memorial_id else "unknown plot")
        term = f"term {self.term_number}" if self.term_number else "term ?"
        return f"{key} · {term} · {self.get_outcome_display()}"

    def save(self, *args, **kwargs):
        # fill the copied fields from the linked record when they were not given
        if self.memorial_id:
            if not self.plot_key:
                self.plot_key = self.memorial.plot_key
            if not self.deceased_name:
                self.deceased_name = self.memorial.name
        super().save(*args, **kwargs)



# ============================================================
# REGISTRATION / KYC
# ============================================================

PURPOSE_CHOICES = [
    ("visitor", "Visitor (records lookup only)"),
    ("reserve", "Reserve a plot"),
    ("manage", "Manage a family grave"),
]

SEX_CHOICES = [("F", "Female"), ("M", "Male")]
GENDER_OR_NONE = [("", "—")] + SEX_CHOICES

CIVIL_STATUS_CHOICES = [
    ("single", "Single"),
    ("married", "Married"),
    ("widowed", "Widowed"),
    ("separated", "Separated"),
]

ID_TYPE_CHOICES = [
    ("philsys", "PhilSys National ID"),
    ("drivers_license", "Driver's License"),
    ("passport", "Passport"),
    ("umid", "UMID"),
    ("sss", "SSS ID"),
    ("prc", "PRC ID"),
    ("voters", "Voter's ID"),
    ("postal", "Postal ID"),
    ("senior", "Senior Citizen ID"),
]

RELATION_CHOICES = [
    ("spouse", "Spouse"),
    ("child", "Child"),
    ("parent", "Parent"),
    ("sibling", "Sibling"),
    ("grandchild", "Grandchild"),
    ("grandparent", "Grandparent"),
    ("niece_nephew", "Niece / Nephew"),
    ("other_relative", "Other relative"),
    ("legal_rep", "Legal representative"),
]

PROOF_DOC_CHOICES = [
    ("psa_marriage", "PSA Marriage Certificate"),
    ("psa_birth", "PSA Birth Certificate"),
    ("death_cert_informant", "Death Certificate (you are the informant)"),
    ("affidavit_kinship", "Affidavit of Kinship (notarized)"),
    ("barangay_cert", "Barangay Certificate of Relationship"),
    ("spa", "Special Power of Attorney"),
    ("court_order", "Court Order / Letters of Administration"),
    ("lease_receipt", "Lease receipt issued in your name"),
]

RESERVE_FOR_CHOICES = [
    ("myself", "Myself"),
    ("loved_one", "A loved one who passed"),
    ("family", "My family"),
]

PAYMENT_METHOD_CHOICES = [
    ("cash_office", "Cash at the office"),
    ("bank_transfer", "Bank transfer"),
    ("check", "Check"),
    ("gcash", "GCash / E-Wallet"),
]

CLUSTER_PREF_CHOICES = [("none", "No preference")] + [
    (str(i), f"Cluster {i}") for i in range(1, 5)
]


class Registration(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending review"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("cancelled", "Cancelled"),
    ]

    reference_no = models.CharField(max_length=20, unique=True, blank=True)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")

    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80)
    suffix = models.CharField(max_length=10, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    sex = models.CharField(max_length=1, choices=GENDER_OR_NONE, blank=True)
    civil_status = models.CharField(max_length=20, choices=CIVIL_STATUS_CHOICES, blank=True)
    nationality = models.CharField(max_length=60, blank=True)
    mobile = models.CharField(max_length=12)
    email = models.EmailField()

    street = models.CharField(max_length=200, blank=True)
    barangay = models.CharField(max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    province = models.CharField(max_length=100, blank=True)
    zip_code = models.CharField(max_length=4, blank=True)

    id_type = models.CharField(max_length=30, choices=ID_TYPE_CHOICES, blank=True)
    id_number = models.CharField(max_length=50, blank=True)
    id_front_image = models.ImageField(upload_to="registration/ids/", null=True, blank=True)
    selfie_image = models.ImageField(upload_to="registration/selfies/", null=True, blank=True)

    reserve_for = models.CharField(max_length=20, choices=RESERVE_FOR_CHOICES, blank=True)
    deceased = models.ForeignKey(
        MemorialRecord, on_delete=models.PROTECT,
        null=True, blank=True, related_name="reservations",
    )
    relationship = models.CharField(max_length=30, choices=RELATION_CHOICES, blank=True)
    preferred_cluster = models.CharField(max_length=10, choices=CLUSTER_PREF_CHOICES, blank=True)
    num_plots = models.PositiveSmallIntegerField(default=1)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, blank=True)
    reservation_notes = models.TextField(blank=True)

    grave = models.ForeignKey(
        MemorialRecord, on_delete=models.PROTECT,
        null=True, blank=True, related_name="managed_registrations",
    )
    proof_doc_type = models.CharField(max_length=40, choices=PROOF_DOC_CHOICES, blank=True)
    proof_name_on_doc = models.CharField(max_length=150, blank=True)
    proof_document = models.FileField(upload_to="registration/proofs/", null=True, blank=True)

    password = models.CharField(max_length=255)
    agreed_terms = models.BooleanField(default=False)
    agreed_privacy = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        AdminCredential, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="registrations_reviewed",
    )
    review_note = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = "Registration"
        verbose_name_plural = "Registrations"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["purpose"]),
            models.Index(fields=["email"]),
            models.Index(fields=["reference_no"]),
        ]

    def __str__(self):
        return f"{self.reference_no} · {self.full_name} ({self.get_purpose_display()})"

    def set_password(self, raw):
        from django.contrib.auth.hashers import make_password
        self.password = make_password(raw)

    def check_password(self, raw):
        from django.contrib.auth.hashers import check_password
        return check_password(raw, self.password)

    @property
    def full_name(self):
        parts = [self.first_name, self.middle_name, self.last_name, self.suffix]
        return " ".join(p for p in parts if p).strip()

    @property
    def requires_kyc(self):
        return self.purpose in ("reserve", "manage")

    def clean(self):
        from django.core.exceptions import ValidationError
        super().clean()
        errors = {}

        if self.purpose == "reserve":
            if not self.reserve_for:
                errors["reserve_for"] = "Please choose who this reservation is for."
            elif self.reserve_for == "loved_one":
                if not self.deceased_id:
                    errors["deceased"] = "Please select the deceased from the records."
                if not self.relationship:
                    errors["relationship"] = "Please specify your relationship."
            else:
                self.relationship = ""
                self.deceased = None

        if self.purpose == "manage":
            if not self.grave_id:
                errors["grave"] = "Please select the memorial record you manage."
            if not self.relationship:
                errors["relationship"] = "Please specify your relationship."

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.reference_no:
            self.reference_no = self._generate_reference()

        # Visitors skip manual review.
        if self.purpose == "visitor" and self.status == "pending":
            from django.utils import timezone
            self.status = "approved"
            if not self.reviewed_at:
                self.reviewed_at = timezone.now()
            if not self.review_note:
                self.review_note = "Auto-approved (visitor account, no KYC required)."

        super().save(*args, **kwargs)

    def _generate_reference(self):
        import random
        year = date.today().year
        while True:
            ref = f"GG-{year}-{random.randint(10000, 99999)}"
            if not Registration.objects.filter(reference_no=ref).exists():
                return ref

# ============================================================
# PASTE AT THE BOTTOM OF core/models.py
# ============================================================
import secrets
from django.db import models
from django.utils import timezone


# ============================================================
# MOBILE AUTH TOKEN  (issued at login, deleted at logout)
# ============================================================

class AuthToken(models.Model):
    key = models.CharField(max_length=64, unique=True, db_index=True)
    registration = models.ForeignKey(
        "Registration", on_delete=models.CASCADE, related_name="auth_tokens",
    )
    device = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Token for {self.registration.email} ({self.created_at:%Y-%m-%d})"

    @classmethod
    def issue(cls, registration, device=""):
        return cls.objects.create(
            registration=registration,
            key=secrets.token_hex(32),
            device=device[:120],
        )


# ============================================================
# SUPPORT TICKETS (general inquiries / messages)
# ============================================================

class Ticket(models.Model):
    TOPIC_CHOICES = [
        ("plot_inquiry", "Plot inquiry"),
        ("reservation", "Reservation"),
        ("records", "Records / memorial information"),
        ("payment", "Payment / lease"),
        ("account", "Account / registration"),
        ("feedback", "Feedback / suggestion"),
        ("live_agent", "Live agent (from chatbot)"),   # NEW
        ("other", "Other"),
    ]
    # Topics only accounts with purpose == "reserve" may open.
    RESERVE_ONLY_TOPICS = ("plot_inquiry", "reservation")

    STATUS_CHOICES = [
        ("open", "Open"),
        ("in_progress", "In progress"),
        ("answered", "Answered"),
        ("closed", "Closed"),
    ]
    PRIORITY_CHOICES = [
        ("low", "Low"),
        ("normal", "Normal"),
        ("high", "High"),
    ]
    SOURCE_CHOICES = [                                   # NEW
        ("app", "Messages screen"),
        ("chatbot", "Chatbot live agent"),
    ]
    CLOSED_BY_CHOICES = [("user", "User"), ("admin", "Staff")]   # NEW

    ticket_no = models.CharField(max_length=20, unique=True, blank=True)
    topic = models.CharField(max_length=20, choices=TOPIC_CHOICES, default="other")
    subject = models.CharField(max_length=150)
    message = models.TextField()

    registration = models.ForeignKey(
        "Registration", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="tickets",
    )
    sender_name = models.CharField(max_length=200)
    sender_email = models.EmailField()
    sender_phone = models.CharField(max_length=20, blank=True)

    memorial = models.ForeignKey(
        "MemorialRecord", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="tickets",
    )

    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="open")
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="normal")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="app")   # NEW
    assigned_to = models.ForeignKey(
        "AdminCredential", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="assigned_tickets",
    )

    admin_unread = models.BooleanField(default=True)
    user_unread = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Newest message from EITHER side. The app sorts the inbox by this, so a
    # ticket jumps to the top when staff reply (even on its very first reply).
    last_activity_at = models.DateTimeField(default=timezone.now, db_index=True)   # NEW
    last_reply_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.CharField(                                                  # NEW
        max_length=5, choices=CLOSED_BY_CHOICES, blank=True, default="",
    )

    class Meta:
        ordering = ["-last_activity_at", "-created_at"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["topic"]),
            models.Index(fields=["ticket_no"]),
            models.Index(fields=["sender_email"]),
        ]

    def __str__(self):
        return f"{self.ticket_no} · {self.subject}"

    @property
    def is_closed(self):
        return self.status == "closed"

    @property
    def is_active(self):
        return self.status != "closed"

    def save(self, *args, **kwargs):
        if not self.ticket_no:
            self.ticket_no = self._generate_ticket_no()
        if self.status == "closed":
            if not self.closed_at:
                self.closed_at = timezone.now()
            if not self.closed_by:
                self.closed_by = "admin"      # closed from the staff side
        else:
            self.closed_at = None
            self.closed_by = ""
        super().save(*args, **kwargs)

    def _generate_ticket_no(self):
        import random
        year = timezone.localdate().year
        while True:
            no = f"TK-{year}-{random.randint(10000, 99999)}"
            if not Ticket.objects.filter(ticket_no=no).exists():
                return no


class TicketReply(models.Model):
    SENDER_CHOICES = [
        ("user", "User"),
        ("admin", "Admin"),
        ("bot", "Chatbot"),          # NEW: bot lines saved with a live-agent transcript
    ]

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="replies")
    sender_type = models.CharField(max_length=5, choices=SENDER_CHOICES, default="user")
    registration = models.ForeignKey(
        "Registration", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="ticket_replies",
    )
    admin = models.ForeignKey(
        "AdminCredential", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="ticket_replies",
    )
    message = models.TextField()
    is_internal = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]      # id breaks ties for bulk-saved transcripts
        verbose_name = "Ticket reply"
        verbose_name_plural = "Ticket replies"

    def __str__(self):
        return f"{self.ticket.ticket_no} · {self.sender_type} · {self.created_at:%Y-%m-%d %H:%M}"

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if not is_new:
            return

        t = self.ticket
        now = timezone.now()
        fields = ["updated_at"]

        if self.sender_type == "admin" and not self.is_internal:
            if t.status != "closed":
                t.status = "answered"
            t.user_unread = True
            t.admin_unread = False
            t.last_reply_at = now
            t.last_activity_at = now
            fields += ["status", "user_unread", "admin_unread",
                       "last_reply_at", "last_activity_at"]
        elif self.sender_type == "user":
            if t.status == "answered":
                t.status = "open"
            t.admin_unread = True
            t.last_reply_at = now
            t.last_activity_at = now
            fields += ["status", "admin_unread", "last_reply_at", "last_activity_at"]

        t.save(update_fields=fields)