from django.contrib import admin, messages
from django.utils.html import format_html

from .models import (
    AdminCredential,
    AdminLog,
    LeaseOutcome,
    MemorialRecord,
    Payment,
    PlotInspection,
    Registration,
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
# INLINES
# ============================================================

class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    can_delete = False
    fields = ("receipt_no", "paid_on", "amount", "method", "reference_no", "recorded_by")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class PlotInspectionInline(admin.TabularInline):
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
            ro += ["payment_amount", "is_paid", "paid_on"]
        return ro

    def save_model(self, request, obj, form, change):
        me = _current_admin(request)
        if not obj.pk:
            obj.created_by = me
        obj.updated_by = me
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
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
# PLOT INSPECTION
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


# ============================================================
# REGISTRATION
# ============================================================

@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    list_display = (
        "reference_no", "full_name", "purpose_badge", "status_badge",
        "reserve_for_label", "linked_grave", "email", "mobile", "created_at",
    )
    list_filter = ("purpose", "status", "reserve_for", "agreed_terms", "created_at")
    search_fields = (
        "reference_no", "first_name", "last_name",
        "email", "mobile", "deceased__name", "grave__name",
    )
    date_hierarchy = "created_at"
    readonly_fields = ("reference_no", "created_at", "reviewed_at")
    ordering = ("-created_at",)
    list_per_page = 25
    autocomplete_fields = ("deceased", "grave")
    actions = ["approve_selected", "reject_selected"]

    fieldsets = (
        ("Meta", {"fields": ("reference_no", "purpose", "status")}),
        ("Identity", {"fields": (
            ("first_name", "middle_name", "last_name", "suffix"),
            ("birth_date", "sex", "civil_status", "nationality"),
            ("mobile", "email"),
        )}),
        ("Home address (KYC)", {"classes": ("collapse",), "fields": (
            ("street", "barangay"), ("city", "province", "zip_code"),
        )}),
        ("Government ID (KYC)", {"classes": ("collapse",), "fields": (
            ("id_type", "id_number"), ("id_front_image", "selfie_image"),
        )}),
        ("Reservation (purpose = reserve)", {"classes": ("collapse",), "fields": (
            "reserve_for", "deceased", "relationship",
            ("preferred_cluster", "num_plots", "payment_method"),
            "reservation_notes",
        )}),
        ("Family-grave proof (purpose = manage)", {"classes": ("collapse",), "fields": (
            "grave", ("proof_doc_type", "proof_name_on_doc", "proof_document"),
        )}),
        ("Account & consent", {"fields": (
            "password", ("agreed_terms", "agreed_privacy"),
        )}),
        ("Review", {"fields": ("reviewed_by", "reviewed_at", "review_note")}),
        ("Audit", {"classes": ("collapse",), "fields": ("created_at",)}),
    )

    @admin.display(description="Purpose", ordering="purpose")
    def purpose_badge(self, obj):
        colors = {"visitor": "#5f6f81", "reserve": "#2f6b2f", "manage": "#8a3a1b"}
        return format_html(
            '<span style="background:{};color:#fff;padding:2px 8px;'
            'border-radius:10px;font-size:11px;font-weight:600;">{}</span>',
            colors.get(obj.purpose, "#666"), obj.get_purpose_display(),
        )

    @admin.display(description="Status", ordering="status")
    def status_badge(self, obj):
        colors = {
            "pending": "#b58900", "approved": "#2f6b2f",
            "rejected": "#b02a2a", "cancelled": "#666",
        }
        return format_html(
            '<span style="background:{};color:#fff;padding:2px 8px;'
            'border-radius:10px;font-size:11px;font-weight:600;">{}</span>',
            colors.get(obj.status, "#666"), obj.get_status_display(),
        )

    @admin.display(description="Reserve for")
    def reserve_for_label(self, obj):
        return obj.get_reserve_for_display() if obj.reserve_for else "—"

    @admin.display(description="Linked grave")
    def linked_grave(self, obj):
        m = obj.grave if obj.purpose == "manage" else obj.deceased
        if not m:
            return "—"
        return format_html(
            '<a href="/admin/core/memorialrecord/{}/change/">{}</a>',
            m.pk, m.name or m.plot_key,
        )

    @admin.action(description="Approve selected registrations")
    def approve_selected(self, request, queryset):
        updated = queryset.update(status="approved")
        self.message_user(request, f"{updated} approved.", messages.SUCCESS)

    @admin.action(description="Reject selected registrations")
    def reject_selected(self, request, queryset):
        updated = queryset.update(status="rejected")
        self.message_user(request, f"{updated} rejected.", messages.WARNING)