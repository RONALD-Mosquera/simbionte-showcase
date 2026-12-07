"""
pos_integrations/admin.py
--------------------------
Registro del módulo de integración de TPVs en el panel de administración Django.

Nota de seguridad:
  - Los campos de tokens (api_key, access_token, refresh_token) están excluidos
    de la vista de lista (list_display) para no exponerlos en el panel admin.
  - Solo el admin de Simbionte (is_staff=True) puede acceder a este panel.
"""

from django.contrib import admin
from django.utils.html import format_html

from .models import POSConnection, POSReceipt, POSSaleRecord, PosterIntegration


@admin.register(POSConnection)
class POSConnectionAdmin(admin.ModelAdmin):
    list_display = [
        "user_email",
        "provider_badge",
        "merchant_id",
        "is_active",
        "sync_status_badge",
        "last_sync",
        "created_at",
    ]
    list_filter = ["provider_name", "is_active", "sync_status"]
    search_fields = ["user__email", "merchant_id"]
    readonly_fields = ["created_at", "updated_at", "last_sync", "sync_status"]
    ordering = ["-created_at"]

    # Excluir columnas con tokens cifrados del formulario de edición del admin
    exclude = ["_api_key", "_access_token", "_refresh_token"]

    @admin.display(description="Usuario", ordering="user__email")
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description="Proveedor")
    def provider_badge(self, obj):
        colors = {
            "AGORA":      "#8B5CF6",
            "REDSYS":     "#EF4444",
            "SQUARE":     "#10B981",
            "LIGHTSPEED": "#F59E0B",
            "GENERIC":    "#6B7280",
        }
        color = colors.get(obj.provider_name, "#6B7280")
        return format_html(
            '<span style="background:{};color:white;padding:2px 8px;border-radius:4px;font-size:11px;">{}</span>',
            color, obj.get_provider_name_display(),
        )

    @admin.display(description="Estado Sync")
    def sync_status_badge(self, obj):
        colors = {
            "PENDING":   "#6B7280",
            "SYNCING":   "#F59E0B",
            "COMPLETED": "#10B981",
            "FAILED":    "#EF4444",
        }
        color = colors.get(obj.sync_status, "#6B7280")
        return format_html(
            '<span style="background:{};color:white;padding:2px 8px;border-radius:4px;font-size:11px;">{}</span>',
            color, obj.get_sync_status_display(),
        )


@admin.register(POSSaleRecord)
class POSSaleRecordAdmin(admin.ModelAdmin):
    list_display = [
        "ticket_number",
        "connection_provider",
        "fecha",
        "total",
        "total_tax",
        "source",
        "created_at",
    ]
    list_filter = ["connection__provider_name", "source", "fecha"]
    search_fields = ["ticket_number", "connection__user__email", "connection__merchant_id"]
    readonly_fields = ["created_at", "raw_payload", "line_items"]
    ordering = ["-fecha"]
    date_hierarchy = "fecha"

    @admin.display(description="Proveedor", ordering="connection__provider_name")
    def connection_provider(self, obj):
        return obj.connection.get_provider_name_display()


@admin.register(PosterIntegration)
class PosterIntegrationAdmin(admin.ModelAdmin):
    list_display = ["poster_account_name", "tenant", "is_active", "created_at"]
    list_filter = ["is_active"]
    search_fields = ["poster_account_name", "tenant__name"]
    exclude = ["_access_token", "_webhook_secret"]
    readonly_fields = ["created_at", "updated_at"]

@admin.register(POSReceipt)
class POSReceiptAdmin(admin.ModelAdmin):
    list_display = ["poster_transaction_id", "tenant", "total_amount", "payment_method", "closed_at", "is_reconciled"]
    list_filter = ["is_reconciled", "payment_method", "closed_at"]
    search_fields = ["poster_transaction_id", "tenant__name"]
    readonly_fields = ["created_at", "raw_payload"]
    date_hierarchy = "closed_at"
