"""
users/admin.py
--------------
Registro del CustomUser y modelos relacionados en el Django Admin.
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.translation import gettext_lazy as _

from .models import (
    BetaFeedback,
    BetaLead,
    CustomUser,
    GuaranteeRefundRegistry,
    Restaurant,
    TrialRegistry,
    UserFeedback,
)


@admin.register(CustomUser)
class CustomUserAdmin(BaseUserAdmin):
    """Admin personalizado para CustomUser (email como identificador)."""

    ordering = ["-date_joined"]
    list_display = [
        "email",
        "full_name",
        "role",
        "subscription_status",
        "is_pro",
        "is_active",
        "is_staff",
        "date_joined",
    ]
    list_filter = [
        "role",
        "subscription_status",
        "is_pro",
        "is_active",
        "is_staff",
        "access_source",
    ]
    search_fields = [
        "email",
        "first_name",
        "last_name",
        "sales_rep_code",
        "assigned_sales_rep_code",
        "lemon_squeezy_subscription_id",
    ]

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (_("Información personal"), {"fields": ("first_name", "last_name", "phone")}),
        (
            _("Rol y Plan"),
            {
                "fields": (
                    "role",
                    "is_pro",
                    "subscription_plan",
                    "subscription_status",
                    "has_paid_subscription",
                    "trial_ends_at",
                    "subscription_renews_at",
                    "lemon_squeezy_customer_id",
                    "lemon_squeezy_subscription_id",
                    "sales_rep_code",
                    "assigned_sales_rep_code",
                )
            },
        ),
        (_("Trazabilidad"), {"fields": ("access_source", "last_login_ip")}),
        (_("Permisos Django"), {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        (_("Fechas importantes"), {"fields": ("date_joined", "last_login")}),
    )

    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("email", "password1", "password2", "first_name", "last_name", "role"),
        }),
    )

    # El username ya no existe, usar email
    USERNAME_FIELD_OVERRIDE = "email"


@admin.register(Restaurant)
class RestaurantAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "tax_id", "is_pro", "current_invoice_count", "created_at"]
    list_filter = ["is_pro"]
    search_fields = ["name", "tax_id", "owner__email"]
    raw_id_fields = ["owner"]


@admin.register(BetaLead)
class BetaLeadAdmin(admin.ModelAdmin):
    list_display = ["restaurant_name", "name", "whatsapp", "email", "status", "utm_source", "created_at"]
    list_filter = ["status"]
    search_fields = ["name", "restaurant_name", "whatsapp", "email"]


@admin.register(BetaFeedback)
class BetaFeedbackAdmin(admin.ModelAdmin):
    list_display = ["rating", "whatsapp", "created_at"]
    ordering = ["-created_at"]


@admin.register(UserFeedback)
class UserFeedbackAdmin(admin.ModelAdmin):
    list_display = ["user", "rating", "created_at"]
    list_filter = ["rating"]
    search_fields = ["user__email", "message"]
    raw_id_fields = ["user"]


@admin.register(GuaranteeRefundRegistry)
class GuaranteeRefundRegistryAdmin(admin.ModelAdmin):
    list_display = ["order_id", "restaurant_id", "user_id", "tax_id_sha256", "phone_sha256", "refunded_at"]
    search_fields = ["order_id", "tax_id_sha256", "phone_sha256"]
    readonly_fields = ["tax_id_sha256", "phone_sha256", "restaurant_id", "user_id", "order_id", "refunded_at"]


@admin.register(TrialRegistry)
class TrialRegistryAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "tax_id_sha256",
        "phone_sha256",
        "lemon_squeezy_subscription_id",
        "first_trial_started_at",
    ]
    search_fields = ["tax_id_sha256", "phone_sha256", "lemon_squeezy_subscription_id"]
    readonly_fields = [
        "tax_id_sha256",
        "phone_sha256",
        "lemon_squeezy_subscription_id",
        "first_trial_started_at",
    ]
    ordering = ["-first_trial_started_at"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions
