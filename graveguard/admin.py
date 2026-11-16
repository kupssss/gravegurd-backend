from django.contrib import admin
from .models import AdminCredential, AdminLog, MemorialRecord, Payment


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


@admin.register(MemorialRecord)
class MemorialRecordAdmin(admin.ModelAdmin):
    list_display = (
        "plot_key", "name", "cluster", "column_no", "row_no",
        "status", "lease_years", "is_paid", "verified",
        "total_paid", "payment_count",
        "created_by", "created_at",
    )
    list_filter = ("status", "lease_years", "is_paid", "verified", "cluster")
    search_fields = ("plot_key", "name")
    ordering = ("cluster", "column_no", "row_no")
    readonly_fields = ("plot_key", "created_at", "updated_at")
    fieldsets = (
        ("Plot Address", {"fields": ("plot_key", "cluster", "column_no", "row_no", "status")}),
        ("The Deceased", {"fields": ("name", "birth_date", "death_date", "quote", "photo")}),
        ("Lease and Payment", {"fields": ("lease_years", "payment_amount", "is_paid", "paid_on", "next_due_date")}),
        ("Verification", {"fields": ("verified", "notes")}),
        ("Audit", {"fields": ("created_by", "updated_by", "created_at", "updated_at")}),
    )

    def save_model(self, request, obj, form, change):
        if not obj.pk:
            obj.created_by = getattr(request.user, "admincredential", None)
        obj.updated_by = getattr(request.user, "admincredential", None)
        super().save_model(request, obj, form, change)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "receipt_no", "memorial", "amount", "paid_on",
        "method", "recorded_by", "recorded_at",
    )
    list_filter = ("method", "paid_on")
    search_fields = ("receipt_no", "memorial__plot_key", "memorial__name")
    ordering = ("-paid_on", "-recorded_at")
    readonly_fields = ("receipt_no", "recorded_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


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