from django.contrib import admin

from .models import (
    AdminCredential,
    AdminLog,
    LeaseOutcome,
    MemorialRecord,
    Payment,
    PlotInspection,
)


def _current_admin(request):
    """Match the logged-in Django user to an AdminCredential by username."""
    return AdminCredential.objects.filter(username=request.user.username).first()


# ============================================================
# ADMIN CREDENTIAL
# ============================================================

@admin.register(AdminCredential)
class AdminCredentialAdmin(admin.ModelAdmin):
    list_display = ("id", "username", "first_name", "last_name", "role", "created_at")
    list_filter = ("role",)
    search_fields = ("username", "first_name", "last_name")
    ordering = ("last_name", "first_name")
    fieldsets = (
        ("Account", {"fields": ("username", "password")}),
        ("Identity", {"fields": ("first_name", "last_name")}),
        ("Access", {"fields": ("role",)}),
    )
    readonly_fields = ("created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        raw = form.cleaned_data.get("password")
        if raw and not raw.startswith(("pbkdf2_", "argon2", "bcrypt", "sha1$")):
            obj.set_password(raw)
        super().save_model(request, obj, form, change)


# ============================================================
# PAYMENT (inline on the memorial page, read-only)
# ============================================================

class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    can_delete = False
    fields = ("receipt_no", "paid_on", "amount", "method", "reference_no", "recorded_by")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


# ============================================================
# PLOT INSPECTION (inline on the memorial page, editable)
# ============================================================

class PlotInspectionInline(admin.TabularInline):
    """
    Add inspections right on the memorial record page.
    Ratings are 1 (worst) to 5 (best). Notes are optional and not used in the score.
    """
    model = PlotInspection
    extra = 1
    fields = ("inspected_on", "cleanliness", "offerings", "plaque_condition", "notes", "inspected_by")
    readonly_fields = ("inspected_by",)
    ordering = ("-inspected_on",)


# ============================================================
# MEMORIAL RECORD
# ============================================================

@admin.register(MemorialRecord)
class MemorialRecordAdmin(admin.ModelAdmin):
    list_display = (
        "plot_key", "name", "cluster", "column_no", "row_no",
        "status", "lease_term_label", "time_left_label", "lease_end_date",
        "payment_status_label", "verified",
        "total_paid", "payment_count",
        "created_by", "created_at",
    )
    list_filter = ("status", "is_paid", "verified", "cluster")
    search_fields = ("plot_key", "name")
    ordering = ("cluster", "column_no", "row_no")
    inlines = [PaymentInline, PlotInspectionInline]

    fieldsets = (
        ("Plot Address", {"fields": ("plot_key", "cluster", "column_no", "row_no", "status")}),
        ("The Deceased", {"fields": ("name", "birth_date", "death_date", "quote", "photo", "photo_url")}),
        ("Lease (automatic)", {"fields": (
            "lease_start", "lease_term_label", "lease_end_date", "time_left_label",
        )}),
        ("Payment", {"fields": ("payment_amount", "is_paid", "paid_on", "paid_through_term")}),
        ("Verification", {"fields": ("verified", "notes")}),
        ("Audit", {"fields": ("created_by", "updated_by", "created_at", "updated_at")}),
    )

    _always_readonly = (
        "plot_key", "created_at", "updated_at",
        "lease_start", "lease_term_label", "lease_end_date", "time_left_label",
        "paid_through_term",
    )

    def get_readonly_fields(self, request, obj=None):
        ro = list(self._always_readonly)
        if obj:
            # After the record exists, payments go through the Payment form
            # so every payment is validated and has a receipt.
            ro += ["payment_amount", "is_paid", "paid_on"]
        return ro

    def save_model(self, request, obj, form, change):
        me = _current_admin(request)
        if not obj.pk:
            obj.created_by = me
        obj.updated_by = me
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
        """Stamp new inspections with the staff member who entered them."""
        instances = formset.save(commit=False)
        me = _current_admin(request)
        for obj in instances:
            if isinstance(obj, PlotInspection) and not obj.pk:
                obj.inspected_by = me
            obj.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()


# ============================================================
# PAYMENT
# ============================================================

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "receipt_no", "memorial", "amount", "paid_on",
        "method", "reference_no", "recorded_by", "recorded_at",
    )
    list_filter = ("method", "paid_on")
    search_fields = ("receipt_no", "reference_no", "memorial__plot_key", "memorial__name")
    ordering = ("-paid_on", "-recorded_at")
    autocomplete_fields = ("memorial",)

    def get_readonly_fields(self, request, obj=None):
        if obj:
            # Payments are financial records: once saved they cannot be edited.
            return (
                "memorial", "amount", "paid_on", "receipt_no", "method",
                "reference_no", "note", "recorded_by", "recorded_at",
            )
        return ("receipt_no", "recorded_by", "recorded_at")

    def save_model(self, request, obj, form, change):
        if not change:
            obj.recorded_by = _current_admin(request)
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        return False


# ============================================================
# PLOT INSPECTION (stand-alone list, to browse all inspections)
# ============================================================

@admin.register(PlotInspection)
class PlotInspectionAdmin(admin.ModelAdmin):
    list_display = (
        "memorial", "inspected_on", "cleanliness", "offerings",
        "plaque_condition", "engagement_score", "inspected_by",
    )
    list_filter = ("inspected_on", "cleanliness", "offerings", "plaque_condition")
    search_fields = ("memorial__plot_key", "memorial__name", "notes")
    ordering = ("-inspected_on",)
    autocomplete_fields = ("memorial",)
    readonly_fields = ("inspected_by", "created_at")

    def save_model(self, request, obj, form, change):
        if not change:
            obj.inspected_by = _current_admin(request)
        super().save_model(request, obj, form, change)


# ============================================================
# LEASE OUTCOME
# ============================================================

@admin.register(LeaseOutcome)
class LeaseOutcomeAdmin(admin.ModelAdmin):
    list_display = (
        "plot_key", "deceased_name", "term_number", "outcome",
        "decided_on", "recorded_by", "recorded_at",
    )
    list_filter = ("outcome", "decided_on")
    search_fields = ("plot_key", "deceased_name", "note")
    ordering = ("-decided_on", "-recorded_at")
    readonly_fields = ("recorded_by", "recorded_at")

    def save_model(self, request, obj, form, change):
        if not change:
            obj.recorded_by = _current_admin(request)
        super().save_model(request, obj, form, change)


# ============================================================
# ADMIN LOG
# ============================================================

@admin.register(AdminLog)
class AdminLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "actor_username", "target_username", "memorial", "note")
    list_filter = ("action",)
    search_fields = ("actor_username", "target_username", "note", "memorial__plot_key")
    ordering = ("-created_at",)
    readonly_fields = (
        "action", "actor_username", "actor_name",
        "target_username", "memorial", "note", "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False