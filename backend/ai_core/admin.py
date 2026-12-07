from django.contrib import admin

from .models import AIEngineConfig, CachedContentRecord, DashboardSnapshot, TokenUsageLog


@admin.register(DashboardSnapshot)
class DashboardSnapshotAdmin(admin.ModelAdmin):
    list_display = [
        "restaurant", "period_month", "period_year",
        "labor_cost_ratio", "food_cost_ratio",
        "invoice_count", "active_alerts_count", "is_stale", "calculated_at",
    ]
    list_filter = ["is_stale", "period_year"]
    search_fields = ["restaurant__name"]
    readonly_fields = ["calculated_at"]


@admin.register(AIEngineConfig)
class AIEngineConfigAdmin(admin.ModelAdmin):
    list_display = [
        "restaurant",
        "labor_cost_target_min", "labor_cost_target_max",
        "food_cost_target_min", "food_cost_target_max",
        "notify_via_whatsapp", "notify_via_email",
    ]
    search_fields = ["restaurant__name"]


@admin.register(TokenUsageLog)
class TokenUsageLogAdmin(admin.ModelAdmin):
    """Telemetría de consumo IA — la base del control de Unit Economics.

    Es de solo lectura: son datos de auditoría de coste. Editarlos a mano
    invalidaría cualquier cálculo de presupuesto.
    """

    list_display = [
        "created_at", "restaurant", "task_type", "model",
        "input_tokens", "cached_tokens", "cost_eur", "is_estimate", "outcome",
    ]
    list_filter = ["task_type", "provider", "model", "is_estimate", "outcome"]
    search_fields = ["restaurant__name", "model"]
    date_hierarchy = "created_at"
    readonly_fields = [f.name for f in TokenUsageLog._meta.fields]

    def has_add_permission(self, request):  # pragma: no cover - admin
        return False

    def has_change_permission(self, request, obj=None):  # pragma: no cover - admin
        return False


@admin.register(CachedContentRecord)
class CachedContentRecordAdmin(admin.ModelAdmin):
    """Cachés explícitas de Gemini. Se facturan por almacenamiento mientras existen."""

    list_display = [
        "cache_name", "scope", "restaurant", "model",
        "rules_version", "token_count", "created_at", "expires_at", "is_active",
    ]
    list_filter = ["scope", "provider", "model", "is_active"]
    search_fields = ["cache_name", "restaurant__name"]
    date_hierarchy = "created_at"
