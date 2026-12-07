from django.contrib import admin
from .models import (
    AdvisorBaselineLink,
    FiscalConfig,
    Invoice,
    InvoiceLineItem,
    InventoryItem,
    LaborCost,
    Alert,
    BankConnection,
    BankTransaction,
    MonthlyFinancialBaseline,
    MonthlyBaselineAuditLog,
    Recipe,
    RecipeIngredient,
    StaffingConfig,
    StaffShift,
    StaffShiftAuditLog,
    WasteLog,
)


class InvoiceLineItemInline(admin.TabularInline):
    model = InvoiceLineItem
    extra = 0


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ["id", "restaurant", "supplier", "date", "total_amount", "status", "source"]
    list_filter = ["status", "source", "restaurant"]
    search_fields = ["supplier", "supplier_tax_id", "invoice_number"]
    inlines = [InvoiceLineItemInline]


@admin.register(InventoryItem)
class InventoryItemAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "category", "current_stock", "unit", "total_waste"]
    list_filter = ["category", "restaurant"]
    search_fields = ["name", "sku"]


@admin.register(LaborCost)
class LaborCostAdmin(admin.ModelAdmin):
    list_display = [
        "restaurant",
        "labor_category",
        "period_start",
        "period_end",
        "total_labor_cost",
        "labor_cost_ratio",
        "is_within_target_margin",
    ]
    list_filter = ["labor_category", "period_type", "restaurant"]
    search_fields = ["employee_name", "restaurant__name"]


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ["restaurant", "type", "severity", "is_dismissed", "created_at"]
    list_filter = ["type", "severity", "is_dismissed", "restaurant"]


@admin.register(BankConnection)
class BankConnectionAdmin(admin.ModelAdmin):
    list_display = ["institution_name", "restaurant", "status", "last_sync"]
    list_filter = ["status"]


admin.site.register(BankTransaction)


@admin.register(MonthlyFinancialBaseline)
class MonthlyFinancialBaselineAdmin(admin.ModelAdmin):
    list_display = [
        "restaurant",
        "period_year",
        "period_month",
        "status",
        "source",
        "data_trust_tier",
        "is_fiscal_auditable",
        "total_sales",
        "is_deleted",
    ]
    list_filter = ["status", "source", "is_deleted", "period_year", "period_month"]
    readonly_fields = ["id", "data_trust_tier", "is_fiscal_auditable", "created_at", "updated_at"]


@admin.register(MonthlyBaselineAuditLog)
class MonthlyBaselineAuditLogAdmin(admin.ModelAdmin):
    list_display = ["restaurant", "baseline", "action", "actor_user", "file_sha256", "created_at"]
    list_filter = ["action"]
    readonly_fields = [
        "id",
        "baseline",
        "restaurant",
        "action",
        "actor_user",
        "actor_role",
        "source_ip",
        "file_sha256",
        "previous_state",
        "new_state",
        "created_at",
    ]

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AdvisorBaselineLink)
class AdvisorBaselineLinkAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "restaurant",
        "advisor_label",
        "status",
        "expires_at",
        "used_at",
        "revoked_at",
        "created_at",
    ]
    list_filter = ["status", "created_at"]
    exclude = ["token_hash"]
    readonly_fields = [
        "id",
        "restaurant",
        "created_by",
        "advisor_label",
        "status",
        "expires_at",
        "used_at",
        "revoked_at",
        "created_at",
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(StaffingConfig)
class StaffingConfigAdmin(admin.ModelAdmin):
    list_display = ["restaurant", "opening_time", "closing_time", "target_sales_per_staff_hour", "updated_at"]
    search_fields = ["restaurant__name"]


@admin.register(StaffShift)
class StaffShiftAdmin(admin.ModelAdmin):
    list_display = [
        "staff_label",
        "restaurant",
        "role",
        "hourly_cost",
        "start_time",
        "end_time",
        "day_of_week",
        "is_active",
    ]
    list_filter = ["role", "is_active", "day_of_week"]
    search_fields = ["staff_label", "restaurant__name"]


@admin.register(StaffShiftAuditLog)
class StaffShiftAuditLogAdmin(admin.ModelAdmin):
    list_display = [
        "restaurant",
        "shift",
        "changed_by",
        "previous_start_time",
        "previous_end_time",
        "new_start_time",
        "new_end_time",
        "source",
        "created_at",
    ]
    list_filter = ["source", "created_at"]
    readonly_fields = [
        "id",
        "restaurant",
        "shift",
        "changed_by",
        "previous_start_time",
        "previous_end_time",
        "new_start_time",
        "new_end_time",
        "source",
        "created_at",
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(FiscalConfig)
class FiscalConfigAdmin(admin.ModelAdmin):
    list_display = ["restaurant", "irpf_rate", "iva_rate", "monthly_social_security", "is_configured", "updated_at"]
    list_filter = ["is_configured"]
    search_fields = ["restaurant__name"]


class RecipeIngredientInline(admin.TabularInline):
    model = RecipeIngredient
    extra = 0


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ["name", "restaurant", "category", "sale_price", "is_active", "updated_at"]
    list_filter = ["is_active", "category", "restaurant"]
    search_fields = ["name", "pos_product_name", "restaurant__name"]
    inlines = [RecipeIngredientInline]


@admin.register(WasteLog)
class WasteLogAdmin(admin.ModelAdmin):
    list_display = ["inventory_item", "restaurant", "date", "quantity", "reason", "estimated_cost", "created_at"]
    list_filter = ["reason", "date", "restaurant"]
    search_fields = ["inventory_item__name", "notes", "restaurant__name"]




