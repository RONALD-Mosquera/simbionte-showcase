"""
pos_integrations/models.py
--------------------------
Modelos para la integración de Sistemas POS / TPV en Simbionte.

Arquitectura de Seguridad y Fiscal:
  - Tokens de API cifrados con django-cryptography (AES-256 via Fernet).
    La CRYPTOGRAPHY_KEY se lee EXCLUSIVAMENTE desde el .env, NUNCA hardcodeada.
  - field `merchant_id` para enrutamiento exacto de webhooks públicos.
  - field `sync_status` para feedback asíncrono del proceso Celery al frontend.
  - Idempotencia garantizada en POSSaleRecord vía unique_together(connection, ticket_number).
  - Desglose fiscal obligatorio (IVA) en `line_items` para el Motor Anti-HERMES.
"""

from typing import TYPE_CHECKING

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from utils.crypto import encrypt_value, decrypt_value


# ---------------------------------------------------------------------------
# POSConnection — Conexión activa a un proveedor de TPV
# ---------------------------------------------------------------------------

class POSConnection(models.Model):
    """
    Almacena la credenciales de conexión de un usuario con su sistema TPV.
    Los campos sensibles (api_key, access_token, refresh_token) se almacenan
    encriptados mediante django-cryptography (Fernet/AES-256).

    Flujo de vida:
      1. Usuario crea la conexión (POST /api/v1/pos/connect/).
      2. Backend devuelve 202 Accepted y lanza la tarea Celery.
      3. Celery actualiza sync_status mientras sincroniza el histórico.
      4. Frontend hace polling sobre GET /api/v1/pos/connections/ para reflejar estado.
    """

    class Provider(models.TextChoices):
        AGORA      = "AGORA",   _("Ágora TPV")
        REDSYS     = "REDSYS",  _("Redsys / Servired")
        SQUARE     = "SQUARE",  _("Square")
        LIGHTSPEED = "LIGHTSPEED", _("Lightspeed")
        POSTER     = "POSTER",  _("Poster POS")
        GENERIC    = "GENERIC", _("TPV Genérico (CSV)")

    class SyncStatus(models.TextChoices):
        PENDING   = "PENDING",   _("Pendiente")
        SYNCING   = "SYNCING",   _("Sincronizando...")
        COMPLETED = "COMPLETED", _("Completado")
        FAILED    = "FAILED",    _("Error de sincronización")

    # --- Vínculo al usuario propietario ---
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="pos_connections",
        verbose_name=_("usuario propietario"),
        limit_choices_to={"role": "OWNER"},
    )

    # --- Proveedor de TPV ---
    provider_name = models.CharField(
        _("proveedor TPV"),
        max_length=20,
        choices=Provider.choices,
        default=Provider.AGORA,
        db_index=True,
    )

    # -------------------------------------------------------------------------
    # CAMPOS ENCRIPTADOS (AES-256 Fernet via django-cryptography)
    # La clave maestra proviene de settings.CRYPTOGRAPHY_KEY que a su vez
    # lee desde la variable de entorno CRYPTOGRAPHY_KEY del .env.
    # Si la BD se compromete, estos campos son ilegibles sin la clave.
    # -------------------------------------------------------------------------
    _api_key = models.CharField(
        _("API Key"),
        max_length=512,
        blank=True,
        default="",
        db_column="api_key",
        help_text=_("Clave de API del TPV. Se cifra antes de persistir en la BD."),
    )
    _access_token = models.CharField(
        _("Access Token OAuth"),
        max_length=1024,
        blank=True,
        default="",
        db_column="access_token",
        help_text=_("Token de acceso OAuth2 (ej. Square). Cifrado."),
    )
    _refresh_token = models.CharField(
        _("Refresh Token OAuth"),
        max_length=1024,
        blank=True,
        default="",
        db_column="refresh_token",
        help_text=_("Token de renovación OAuth2. Cifrado."),
    )

    @property
    def api_key(self):
        return decrypt_value(self._api_key)

    @api_key.setter
    def api_key(self, value):
        self._api_key = encrypt_value(value)

    @property
    def access_token(self):
        return decrypt_value(self._access_token)

    @access_token.setter
    def access_token(self, value):
        self._access_token = encrypt_value(value)

    @property
    def refresh_token(self):
        return decrypt_value(self._refresh_token)

    @refresh_token.setter
    def refresh_token(self, value):
        self._refresh_token = encrypt_value(value)

    # --- Identificador único del terminal/negocio (para webhooks públicos) ---
    merchant_id = models.CharField(
        _("ID de comercio / terminal"),
        max_length=255,
        blank=True,
        default="",
        db_index=True,
        help_text=_(
            "Identificador que el TPV incluye en cada webhook. "
            "Se usa para enrutar el ticket al restaurante correcto "
            "sin necesidad de autenticación JWT."
        ),
    )

    # --- Estado y control ---
    is_active = models.BooleanField(_("activa"), default=True)
    last_sync = models.DateTimeField(
        _("última sincronización"),
        null=True,
        blank=True,
    )

    # --- URL del endpoint de la API del TPV ---
    api_url = models.URLField(
        _("URL base de la API del TPV"),
        max_length=512,
        blank=True,
        null=True,
        help_text=_(
            "Endpoint raíz de la API del TPV (ej. https://cloud.agorapos.com/api/v1/cliente_123). "
            "Requerido para sistemas on-premise o despliegues por cliente. "
            "DEBE comenzar por https://. "
            "Validado contra rangos de IP privados (Anti-SSRF) en el Serializer."
        ),
    )

    sync_status = models.CharField(
        _("estado de sincronización"),
        max_length=20,
        choices=SyncStatus.choices,
        default=SyncStatus.PENDING,
        db_index=True,
        help_text=_(
            "Refleja el estado de la tarea Celery para que el frontend "
            "pueda mostrar un loader mientras se descarga el histórico."
        ),
    )

    # --- Timestamps ---
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    if TYPE_CHECKING:
        id: int
        user_id: int

    class Meta:
        verbose_name = _("Conexión POS")
        verbose_name_plural = _("Conexiones POS")
        ordering = ["-created_at"]
        # Un usuario puede tener máximo una conexión activa por proveedor
        unique_together = [["user", "provider_name"]]
        constraints = [
            models.UniqueConstraint(
                fields=["provider_name", "merchant_id"],
                condition=Q(is_active=True) & ~Q(merchant_id=""),
                name="uniq_active_pos_provider_merchant",
            )
        ]

    def __str__(self) -> str:
        return f"{self.user.email} → {self.get_provider_name_display()} [{self.sync_status}]"


# ---------------------------------------------------------------------------
# POSSaleRecord — Ticket de venta capturado (histórico o tiempo real)
# ---------------------------------------------------------------------------

class POSSaleRecord(models.Model):
    """
    Almacena la metadata de un ticket de venta normalizado desde el TPV.

    El campo `line_items` es el núcleo del Motor Anti-HERMES. Contiene
    el desglose de productos en formato JSON estándar Simbionte:

        [
          {
            "nombre": "Entrecot 300gr",
            "cantidad": 2,
            "precio_unitario": 24.50,
            "iva_percentage": 10,
            "tax_amount": 4.90
          },
          ...
        ]

    Esto permite a la IA:
      - Calcular el margen real por producto.
      - Detectar mermas (desperdicio) comparando con el inventario.
      - Cruzar ingresos con cuentas bancarias para el Escudo Anti-HERMES.
      - Detectar fraude interno (tickets sin IVA, importes anómalos).

    Idempotencia: unique_together(connection, ticket_number) previene la
    duplicación de ventas por reintentos de red del proveedor TPV.
    """

    connection = models.ForeignKey(
        POSConnection,
        on_delete=models.CASCADE,
        related_name="sale_records",
        verbose_name=_("conexión POS"),
    )

    # --- Identificador externo del ticket (del sistema TPV) ---
    ticket_number = models.CharField(
        _("número de ticket / transacción"),
        max_length=255,
        db_index=True,
        help_text=_(
            "ID único del ticket en el sistema TPV (ej. 'TKT-20240815-001'). "
            "Junto con 'connection', garantiza la idempotencia de la inserción."
        ),
    )

    # --- Datos económicos del ticket ---
    fecha = models.DateTimeField(_("fecha y hora del ticket"), default=timezone.now, db_index=True)

    total = models.DecimalField(
        _("total del ticket (con IVA)"),
        max_digits=10,
        decimal_places=2,
    )
    total_tax = models.DecimalField(
        _("total IVA del ticket"),
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text=_(
            "Suma de todos los tax_amount del line_items. "
            "Imprescindible para el Escudo Anti-HERMES (cumplimiento fiscal español)."
        ),
    )

    # -------------------------------------------------------------------------
    # DESGLOSE DE PRODUCTOS — El corazón del Motor IA
    # Formato estándar Simbionte (normalizado por los adaptadores en services.py):
    #   [{"nombre": str, "cantidad": int, "precio_unitario": float,
    #     "iva_percentage": int, "tax_amount": float}]
    # -------------------------------------------------------------------------
    line_items = models.JSONField(
        _("desglose de productos (líneas de ticket)"),
        default=list,
        help_text=_(
            "Array JSON normalizado con los productos vendidos, "
            "cantidades, precios unitarios, porcentaje de IVA y monto de IVA "
            "para cada línea."
        ),
    )

    # --- Metadata de origen ---
    raw_payload = models.JSONField(
        _("payload original del TPV"),
        default=dict,
        blank=True,
        help_text=_(
            "Payload RAW del TPV antes de normalizar. "
            "Para auditoría y re-procesamiento si el formato cambia."
        ),
    )
    source = models.CharField(
        _("fuente"),
        max_length=20,
        choices=[
            ("WEBHOOK", _("Webhook en tiempo real")),
            ("SYNC",    _("Sincronización histórica Celery")),
            ("MANUAL",  _("Carga manual CSV")),
        ],
        default="SYNC",
    )

    # --- Timestamps ---
    created_at = models.DateTimeField(_("registrado en"), auto_now_add=True)

    class Meta:
        verbose_name = _("Registro de Venta POS")
        verbose_name_plural = _("Registros de Ventas POS")
        ordering = ["-fecha"]
        # IDEMPOTENCIA: No duplicar tickets por reintentos del servidor TPV
        unique_together = [["connection", "ticket_number"]]
        indexes = [
            models.Index(fields=["connection", "fecha"]),
            models.Index(fields=["ticket_number"]),
        ]

    def __str__(self) -> str:
        return (
            f"Ticket #{self.ticket_number} | "
            f"{self.connection.get_provider_name_display()} | "
            f"Total: {self.total}€ (IVA: {self.total_tax}€) | "
            f"{self.fecha.strftime('%d/%m/%Y %H:%M')}"
        )


# ---------------------------------------------------------------------------
# PosterIntegration — Integración específica con Poster POS
# ---------------------------------------------------------------------------

class PosterIntegration(models.Model):
    """
    Integración de Poster POS (OAuth 2.0).
    Vinculado directamente a Restaurant (Tenant) para garantizar aislamiento multitenant.
    """
    tenant = models.OneToOneField(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="poster_integration",
        verbose_name=_("restaurante tenant"),
    )
    poster_account_name = models.CharField(
        _("nombre de cuenta Poster"),
        max_length=255,
        help_text=_("ej. 'mi-restaurante' (usado en el subdominio de Poster)"),
    )

    _access_token = models.CharField(
        _("Access Token"),
        max_length=1024,
        blank=True,
        default="",
        db_column="access_token",
        help_text=_("Token OAuth de Poster. Cifrado antes de persistir."),
    )
    _webhook_secret = models.CharField(
        _("Webhook Secret"),
        max_length=512,
        blank=True,
        default="",
        db_column="webhook_secret",
        help_text=_("Secreto para validar webhooks de Poster. Cifrado."),
    )

    @property
    def access_token(self):
        return decrypt_value(self._access_token)

    @access_token.setter
    def access_token(self, value):
        self._access_token = encrypt_value(value)

    @property
    def webhook_secret(self):
        return decrypt_value(self._webhook_secret)

    @webhook_secret.setter
    def webhook_secret(self, value):
        self._webhook_secret = encrypt_value(value)

    is_active = models.BooleanField(_("activa"), default=True)
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    class Meta:
        verbose_name = _("Integración Poster")
        verbose_name_plural = _("Integraciones Poster")

    def __str__(self) -> str:
        return f"Poster: {self.poster_account_name} ({self.tenant.name})"


# ---------------------------------------------------------------------------
# POSReceipt — Ticket de venta (Poster POS) - Data Inmutable
# ---------------------------------------------------------------------------

class POSReceipt(models.Model):
    """
    Data Inmutable (Auditoría Fiscal Anti-HERMES) para Poster POS.
    Guarda el payload crudo del webhook y los datos básicos del ticket.
    """
    tenant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="poster_receipts",
        verbose_name=_("restaurante tenant"),
    )
    poster_transaction_id = models.CharField(
        _("ID de transacción Poster"),
        max_length=100,
        db_index=True,
    )
    total_amount = models.DecimalField(
        _("monto total"),
        max_digits=10,
        decimal_places=2,
    )
    payment_method = models.CharField(
        _("método de pago"),
        max_length=50,
        help_text=_("Cash, Card, etc."),
    )
    closed_at = models.DateTimeField(_("fecha de cierre"))
    raw_payload = models.JSONField(
        _("payload original íntegro"),
        help_text=_("Payload RAW original del ticket. Vital para inmutabilidad fiscal."),
    )
    is_reconciled = models.BooleanField(
        _("está conciliado"),
        default=False,
        help_text=_("Indica si este ticket ya se reflejó en POSSaleRecord / métricas."),
    )
    created_at = models.DateTimeField(_("registrado en"), auto_now_add=True)

    class Meta:
        verbose_name = _("Recibo Poster POS")
        verbose_name_plural = _("Recibos Poster POS")
        unique_together = [["tenant", "poster_transaction_id"]]
        indexes = [
            models.Index(fields=["tenant", "closed_at"]),
        ]

    def __str__(self) -> str:
        return f"Poster Receipt #{self.poster_transaction_id} - Total: {self.total_amount}€"
