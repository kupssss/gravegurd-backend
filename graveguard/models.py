from django.db import models
from django.contrib.auth.hashers import make_password, check_password
from datetime import date, timedelta
import re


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
        return check_password(raw_password, self.password)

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

    Handles all of these:
        Dec 05,1955
        Dec 05, 1955
        Dec 5 1955
        December 5, 1955
        Dec. 5, 1955
        Sept 23,2025
        5 Dec 1955
        5th of Dec 1955
        1942-03-04
        03/04/1942
        03-04-1942
        1942

    Returns None if the string cannot be understood.
    """
    if not value:
        return None
    if isinstance(value, date):
        return value

    s = str(value).strip().lower()

    # Normalize whitespace and unicode chars
    s = s.replace("\xa0", " ")
    s = s.replace("\u200b", "")
    s = s.replace("\u2013", "-")
    s = s.replace("\u2014", "-")
    s = re.sub(r"\s+", " ", s)

    # 1. "dec 05,1955" / "dec 05, 1955" / "dec. 5, 1955" / "sept 23,2025"
    #    Note: \s* (not \s+) after comma so "dec 05,1955" (no space) also matches.
    m = re.match(r"([a-z]+)\.?\s+(\d{1,2}),?\s*(\d{4})", s)
    if m:
        month_name, day, year = m.groups()
        month = _MONTHS.get(month_name)
        if month:
            try:
                return date(int(year), month, int(day))
            except ValueError:
                pass

    # 2. "5 dec 1955" / "5 dec. 1955" / "5th of dec 1955" (day first)
    m = re.match(r"(\d{1,2})(?:st|nd|rd|th)?(?:\s+of)?\s+([a-z]+)\.?,?\s*(\d{4})", s)
    if m:
        day, month_name, year = m.groups()
        month = _MONTHS.get(month_name)
        if month:
            try:
                return date(int(year), month, int(day))
            except ValueError:
                pass

    # 3. "1942-03-04"
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = m.groups()
        try:
            return date(int(y), int(mo), int(d))
        except ValueError:
            pass

    # 4. "03/04/1942"
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        mo, d, y = m.groups()
        try:
            return date(int(y), int(mo), int(d))
        except ValueError:
            pass

    # 5. "03-04-1942"
    m = re.match(r"(\d{1,2})-(\d{1,2})-(\d{4})", s)
    if m:
        mo, d, y = m.groups()
        try:
            return date(int(y), int(mo), int(d))
        except ValueError:
            pass

    # 6. "1942" (year only, assume January 1)
    m = re.match(r"^(\d{4})$", s)
    if m:
        try:
            return date(int(m.group(1)), 1, 1)
        except ValueError:
            pass

    return None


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

    # -------- Lease status --------

    @property
    def lease_status(self):
        if self.status == "vacant" or not self.lease_years:
            return "vacant"
        if self.lease_years >= 4:
            return "active"
        if self.lease_years >= 2:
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
            self.verified = False
        else:
            if not self.paid_on and self.death_date:
                death = parse_human_date(self.death_date)
                if death:
                    self.paid_on = death + timedelta(days=5)

            if self.paid_on and self.lease_years:
                try:
                    self.next_due_date = self.paid_on.replace(
                        year=self.paid_on.year + self.lease_years
                    )
                except ValueError:
                    self.next_due_date = self.paid_on.replace(
                        year=self.paid_on.year + self.lease_years, day=28,
                    )

        is_new = self.pk is None

        was_paid = False
        if not is_new:
            try:
                was_paid = MemorialRecord.objects.get(pk=self.pk).is_paid
            except MemorialRecord.DoesNotExist:
                was_paid = False

        super().save(*args, **kwargs)

        if (
            self.status != "vacant"
            and self.is_paid
            and self.payment_amount
            and (is_new or not was_paid)
        ):
            Payment.objects.create(
                memorial=self,
                amount=self.payment_amount,
                paid_on=self.paid_on or date.today(),
                receipt_no=self._generate_receipt_no(),
                method="cash",
                note="Initial payment on record creation." if is_new else "Marked as paid.",
                recorded_by=self.updated_by or self.created_by,
            )

    def renew(self, years, amount, paid_on=None, method="cash", note="", actor=None):
        self.lease_years = years
        self.payment_amount = amount
        self.is_paid = True
        self.paid_on = paid_on or date.today()
        try:
            self.next_due_date = self.paid_on.replace(year=self.paid_on.year + years)
        except ValueError:
            self.next_due_date = self.paid_on.replace(year=self.paid_on.year + years, day=28)
        self.updated_by = actor or self.updated_by
        self.save()

        Payment.objects.create(
            memorial=self,
            amount=amount,
            paid_on=self.paid_on,
            receipt_no=self._generate_receipt_no(),
            method=method,
            note=note or f"Renewal for {years} years.",
            recorded_by=actor,
        )

    def _generate_receipt_no(self):
        year = (self.paid_on or date.today()).year
        prefix = f"{year}-"
        latest = (
            Payment.objects
            .filter(receipt_no__startswith=prefix)
            .order_by("-receipt_no")
            .first()
        )
        if latest:
            try:
                last_num = int(latest.receipt_no.split("-")[1])
            except (IndexError, ValueError):
                last_num = 0
        else:
            last_num = 0
        return f"{prefix}{last_num + 1:04d}"


# ============================================================
# PAYMENT
# ============================================================

class Payment(models.Model):
    METHOD_CHOICES = [
        ("cash", "Cash"),
        ("bank_transfer", "Bank transfer"),
        ("check", "Check"),
        ("gcash", "GCash / E Wallet"),
    ]

    memorial = models.ForeignKey(
        MemorialRecord, on_delete=models.CASCADE, related_name="payments",
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=5000.00)
    paid_on = models.DateField()
    receipt_no = models.CharField(max_length=20, unique=True)
    method = models.CharField(max_length=20, choices=METHOD_CHOICES, default="cash")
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

    def __str__(self):
        return f"{self.receipt_no} · {self.memorial.plot_key} · ₱{self.amount}"