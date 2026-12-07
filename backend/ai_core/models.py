"""
ai_core/models.py
-----------------
Modelos de la app ai_core — Motor Analítico de Simbionte.

ARQUITECTURA v1.0:
  Los modelos financieros (Invoice, InventoryItem, LaborCost, Alert,
  BankConnection, BankTransaction) han sido movidos a la app 'finance'
  para una arquitectura modular limpia.

  ai_core es responsable ÚNICAMENTE del motor analítico:
    - Snapshots de métricas calculadas (optimización de lecturas en Dashboard)
    - Caché de resultados de análisis IA para no recalcular en cada request
    - Configuración del motor por restaurante (umbrales, preferencias)

  Los servicios del motor están en ai_core/services/:
    - services/ai_cfo.py            → Lógica heurística y de deduplicación
    - services/llm_agent.py         → Agente CFO con IA (LLM)
    - services/llm_router.py        → Enrutador híbrido de modelos (Gemini/DeepSeek)
    - services/metrics_service.py   → Cálculo de KPIs del dashboard
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

#: Margen de seguridad antes de la expiración de un ``CachedContent``.
#: Usar una caché a punto de expirar provoca un fallo a mitad de la llamada.
CACHE_EXPIRY_SAFETY_MINUTES = 5


class DashboardSnapshot(models.Model):
    """
    Snapshot de métricas del dashboard para un período dado.

    Almacena los resultados calculados del motor analítico para evitar
    recalcular en cada request al dashboard. Se regenera periódicamente
    via tarea Celery (Fase 2) o bajo demanda.

    Todos los campos numéricos pueden ser null si todavía no hay
    suficientes datos para calcularlos.
    """

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="dashboard_snapshots",
        verbose_name=_("restaurante"),
    )

    # --- Período del snapshot ---
    period_month = models.PositiveIntegerField(_("mes"))  # 1-12
    period_year = models.PositiveIntegerField(_("año"))

    # --- KPIs financieros calculados ---
    total_revenue = models.DecimalField(
        _("ingresos totales"), max_digits=14, decimal_places=2, null=True, blank=True
    )
    total_cost_of_goods = models.DecimalField(
        _("coste total materias primas"), max_digits=14, decimal_places=2, null=True, blank=True
    )
    total_labor_cost = models.DecimalField(
        _("coste total personal"), max_digits=14, decimal_places=2, null=True, blank=True
    )
    food_cost_ratio = models.FloatField(
        _("food cost ratio (%)"), null=True, blank=True
    )
    labor_cost_ratio = models.FloatField(
        _("labor cost ratio (%)"), null=True, blank=True
    )
    gross_margin = models.DecimalField(
        _("margen bruto"), max_digits=14, decimal_places=2, null=True, blank=True
    )

    # --- Métricas de actividad ---
    invoice_count = models.PositiveIntegerField(_("facturas procesadas"), default=0)
    active_alerts_count = models.PositiveIntegerField(_("alertas activas"), default=0)
    ocr_accuracy_avg = models.FloatField(
        _("precisión OCR media (%)"), null=True, blank=True
    )

    # --- Control de caché ---
    calculated_at = models.DateTimeField(_("calculado en"), auto_now=True)
    is_stale = models.BooleanField(
        _("datos desactualizados"),
        default=False,
        help_text=_("True si hay nuevas facturas desde el último cálculo."),
    )

    class Meta:
        verbose_name = _("Snapshot de Dashboard")
        verbose_name_plural = _("Snapshots de Dashboard")
        unique_together = [("restaurant", "period_month", "period_year")]
        ordering = ["-period_year", "-period_month"]

    def __str__(self) -> str:
        return f"{self.restaurant.name} — {self.period_month:02d}/{self.period_year}"


class AIEngineConfig(models.Model):
    """
    Configuración personalizable del motor IA por restaurante.

    Permite ajustar los umbrales de alerta al contexto específico
    de cada negocio (tipo de restaurante, zona geográfica, temporada).
    """

    restaurant = models.OneToOneField(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="ai_config",
        verbose_name=_("restaurante"),
    )

    # --- Umbrales de labor cost ---
    labor_cost_target_min = models.FloatField(
        _("labor cost objetivo mínimo (%)"),
        default=20.0,
        help_text=_("Porcentaje mínimo de labor cost sobre ventas. Alerta si baja de aquí."),
    )
    labor_cost_target_max = models.FloatField(
        _("labor cost objetivo máximo (%)"),
        default=35.0,
        help_text=_("Porcentaje máximo de labor cost sobre ventas. Alerta si supera esto."),
    )

    # --- Umbrales de food cost ---
    food_cost_target_min = models.FloatField(
        _("food cost objetivo mínimo (%)"),
        default=25.0,
    )
    food_cost_target_max = models.FloatField(
        _("food cost objetivo máximo (%)"),
        default=35.0,
    )

    # --- Preferencias de notificación ---
    notify_via_whatsapp = models.BooleanField(_("notificar por WhatsApp"), default=False)
    notify_via_email = models.BooleanField(_("notificar por email"), default=False)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Configuración Motor IA")
        verbose_name_plural = _("Configuraciones Motor IA")

    def __str__(self) -> str:
        return f"Config IA — {self.restaurant.name}"


class TokenUsageLog(models.Model):
    """
    Registro de telemetría de cada llamada al motor IA.

    POR QUÉ EXISTE
    --------------
    El plan original del Ticket 2.1 se comprometía a "reducir costes hasta un 90 %"
    sin ninguna forma de medirlo. Este modelo es esa forma de medirlo.

    Es la **fuente de verdad del Unit Economics**: sin estas filas no se puede
    afirmar ni refutar un ahorro, ni calibrar un presupuesto de tokens con datos
    en lugar de con una constante inventada.

    Se registra **una fila por llamada real a un proveedor**. Las llamadas
    simuladas (sin API key) no se registran: contaminarían las métricas de coste.
    """

    class TaskType(models.TextChoices):
        OCR_EXTRACTION = "ocr_extraction", _("Extracción OCR de factura")
        CAUSAL_AUDIT = "causal_audit", _("Auditoría causal")
        CFO_CHAT = "cfo_chat", _("Conversación con el CFO IA")

    class Outcome(models.TextChoices):
        SUCCESS = "success", _("Éxito")
        ERROR = "error", _("Error")
        FALLBACK = "fallback", _("Fallback / degradado")

    # --- Tenant (nullable: hay llamadas legítimas sin restaurante, ej. healthcheck) ---
    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="token_usage_logs",
        null=True,
        blank=True,
        verbose_name=_("restaurante"),
    )

    # --- Clasificación de la llamada ---
    task_type = models.CharField(
        _("tipo de tarea"),
        max_length=32,
        choices=TaskType.choices,
        db_index=True,
    )
    provider = models.CharField(_("proveedor"), max_length=32)
    model = models.CharField(_("modelo"), max_length=128)

    # --- Consumo medido ---
    input_tokens = models.PositiveIntegerField(_("tokens de entrada"), default=0)
    output_tokens = models.PositiveIntegerField(_("tokens de salida"), default=0)
    cached_tokens = models.PositiveIntegerField(
        _("tokens servidos desde caché"),
        default=0,
        help_text=_("Subconjunto de input_tokens. DeepSeek: prompt_cache_hit_tokens."),
    )
    tokens_truncated = models.PositiveIntegerField(
        _("tokens descartados por presupuesto"),
        default=0,
        help_text=_("Tokens que el TokenBudgetManager eliminó antes de la llamada."),
    )

    # --- Coste calculado (en el momento de la llamada, con el tarifario vigente) ---
    cost_usd = models.DecimalField(_("coste (USD)"), max_digits=12, decimal_places=6, default=Decimal(0))
    cost_eur = models.DecimalField(_("coste (EUR)"), max_digits=12, decimal_places=6, default=Decimal(0))
    saved_usd = models.DecimalField(
        _("ahorro por caché (USD)"),
        max_digits=12,
        decimal_places=6,
        default=Decimal(0),
        help_text=_("Diferencia frente a enviar los tokens cacheados como no cacheados."),
    )

    # --- Calidad del dato ---
    count_method = models.CharField(
        _("método de conteo"),
        max_length=16,
        default="tiktoken",
        help_text=_("provider | tiktoken | heuristic. 'provider' es el único exacto."),
    )
    is_estimate = models.BooleanField(
        _("conteo estimado"),
        default=True,
        help_text=_("True si el conteo no proviene del contador nativo del proveedor."),
    )

    # --- Resultado y latencia ---
    outcome = models.CharField(
        _("resultado"), max_length=16, choices=Outcome.choices, default=Outcome.SUCCESS
    )
    latency_ms = models.PositiveIntegerField(_("latencia (ms)"), default=0)
    error_message = models.TextField(_("mensaje de error"), blank=True, default="")

    created_at = models.DateTimeField(_("registrado en"), auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("Registro de Consumo IA")
        verbose_name_plural = _("Registros de Consumo IA")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "created_at"], name="ai_token_rest_created_idx"),
            models.Index(fields=["model", "created_at"], name="ai_token_model_created_idx"),
        ]

    def __str__(self) -> str:
        tenant = self.restaurant.name if self.restaurant else "sin-tenant"
        return f"{tenant} · {self.model} · {self.input_tokens}+{self.output_tokens} tok · ${self.cost_usd}"

    @property
    def cache_hit_rate(self) -> float:
        """Fracción de tokens de entrada servidos desde caché (0.0 – 1.0)."""
        if not self.input_tokens:
            return 0.0
        return self.cached_tokens / self.input_tokens


class CachedContentRecord(models.Model):
    """
    Registro de un objeto ``CachedContent`` explícito de Gemini.

    POR QUÉ SE PERSISTE
    -------------------
    La caché explícita de Gemini **se factura por almacenamiento mientras existe**.
    Sin un registro de qué cachés están vivas, cuándo expiran y a qué versión de
    reglas corresponden, se acumulan objetos huérfanos generando coste invisible
    y se sirve contenido obsoleto tras un cambio de reglas.

    Este modelo es la fuente de verdad para:
      1. **Reutilización**: no crear un caché nuevo si ya hay uno vivo y vigente.
      2. **Invalidación**: borrar el caché anterior al cambiar ``rules_version``.
      3. **Auditoría de coste**: cuántos objetos de caché se están pagando.

    ``restaurant`` es nullable porque el bloque estático es **compartido entre
    todos los tenants**: la caché de las reglas Anti-HERMES es única y global.
    Las cachés de perfil de local sí llevan tenant.
    """

    class Scope(models.TextChoices):
        GLOBAL_RULES = "global_rules", _("Reglas estáticas (compartida entre tenants)")
        TENANT_PROFILE = "tenant_profile", _("Perfil del local (por tenant)")

    scope = models.CharField(_("alcance"), max_length=32, choices=Scope.choices)

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="cached_contents",
        null=True,
        blank=True,
        verbose_name=_("restaurante"),
        help_text=_("Vacío para cachés de alcance global (reglas compartidas)."),
    )

    # --- Identificación del objeto remoto ---
    provider = models.CharField(_("proveedor"), max_length=32, default="google")
    model = models.CharField(_("modelo"), max_length=128)
    cache_name = models.CharField(
        _("nombre del recurso de caché"),
        max_length=255,
        unique=True,
        help_text=_("Ej. 'cachedContents/abc123'. Se usa en config.cached_content."),
    )

    # --- Clave lógica de invalidación ---
    rules_version = models.CharField(_("versión de reglas"), max_length=32)
    content_hash = models.CharField(
        _("hash del contenido"),
        max_length=64,
        help_text=_("sha256 del bloque cacheado. Detecta cambios sin bumpear versión."),
    )

    # --- Ciclo de vida ---
    token_count = models.PositiveIntegerField(_("tokens cacheados"), default=0)
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    expires_at = models.DateTimeField(_("expira en"), db_index=True)
    is_active = models.BooleanField(_("activo"), default=True, db_index=True)
    deleted_at = models.DateTimeField(_("borrado en"), null=True, blank=True)

    class Meta:
        verbose_name = _("Contenido Cacheado (Gemini)")
        verbose_name_plural = _("Contenidos Cacheados (Gemini)")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["scope", "rules_version", "is_active"], name="ai_cache_scope_ver_idx"),
            models.Index(fields=["restaurant", "is_active"], name="ai_cache_rest_active_idx"),
        ]

    def __str__(self) -> str:
        scope = self.get_scope_display()
        tenant = self.restaurant.name if self.restaurant else "global"
        return f"{scope} · {tenant} · v{self.rules_version} · {self.token_count} tok"

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_usable(self) -> bool:
        """Un caché sirve si está activo, no ha expirado y no se ha borrado.

        Se aplica un margen de seguridad sobre la expiración: usar un caché a
        punto de expirar provoca un fallo a mitad de la llamada.
        """
        if not self.is_active or self.deleted_at is not None:
            return False
        return timezone.now() < self.expires_at - timedelta(minutes=CACHE_EXPIRY_SAFETY_MINUTES)
