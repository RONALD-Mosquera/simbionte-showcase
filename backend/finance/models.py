"""
finance/models.py
-----------------
Módulo de Finanzas de Simbionte.

Contiene los modelos clave del Blueprint Técnico v1.0:
  - Invoice          → Facturas de proveedores (con soporte OCR e integración bancaria)
  - InvoiceLineItem  → Líneas de producto de cada factura (ex Transaction)
  - InventoryItem    → Inventario de materias primas con control de merma
  - LaborCost        → Seguimiento del coste de personal (20-35% margen objetivo)
  - Alert            → Alertas y nudges del motor de IA
  - BankConnection   → Conexiones Open Banking (Plaid / PSD2)
  - BankTransaction  → Movimientos bancarios importados

PRINCIPIO CLAVE: Todos los modelos tienen FK a 'users.Restaurant'
para garantizar el aislamiento total de datos entre tenants.
"""

import datetime
import hashlib
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models.functions import Lower
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from utils.crypto import CryptoDecryptionError, decrypt_value, encrypt_value

# ---------------------------------------------------------------------------
# Invoice — Facturas de proveedores
# ---------------------------------------------------------------------------

_INVOICE_IMMUTABILITY_ERROR_MSG = _(
    "Por cumplimiento normativo (Ley Anti-HERMES), las facturas procesadas "
    "o consolidadas son inmutables y no pueden modificarse ni eliminarse."
)

_IMMUTABLE_INVOICE_FIELDS: tuple[str, ...] = (
    "supplier",
    "supplier_tax_id",
    "invoice_number",
    "date",
    "subtotal_amount",
    "tax_amount",
    "total_amount",
    "currency",
    "file_sha256",
    "status",
    "source",
    "restaurant_id",
    "document_type",
    "recipient_tax_id",
    "tax_match_status",
)


class InvoiceImmutabilityError(ValidationError):
    """
    Excepción Anti-HERMES lanzada al intentar modificar o eliminar físicamente una
    factura procesada (`status == 'PROCESSED'`) o consolidada (`is_merged is True`).
    """


class InvoiceQuerySet(models.QuerySet):
    """QuerySet de `Invoice` con guardia Anti-HERMES contra borrado y bulk-update masivo."""

    def _has_immutable_rows(self) -> bool:
        return self.filter(
            models.Q(status=self.model.Status.PROCESSED) | models.Q(is_merged=True)
        ).exists()

    def delete(self):
        if self._has_immutable_rows():
            raise InvoiceImmutabilityError(_INVOICE_IMMUTABILITY_ERROR_MSG)
        return super().delete()

    def update(self, **kwargs):
        immutable_keys = set(_IMMUTABLE_INVOICE_FIELDS) | {"restaurant"}
        if self._has_immutable_rows() and (
            not kwargs
            or bool(set(kwargs) & immutable_keys)
            or kwargs.get("is_merged") is False
        ):
            raise InvoiceImmutabilityError(_INVOICE_IMMUTABILITY_ERROR_MSG)
        return super().update(**kwargs)


InvoiceManager = models.Manager.from_queryset(InvoiceQuerySet)


class Invoice(models.Model):
    """
    Factura de proveedor asociada a un Restaurante.

    Flujo de vida:
      PENDING → PROCESSING → PROCESSED (o ERROR / DUPLICATE)

    El campo 'source' indica si fue ingresada manualmente (foto móvil),
    importada vía Open Banking (TPV/Banco) o fusionada de ambas fuentes.
    """

    class Status(models.TextChoices):
        PENDING_OCR = "PENDING_OCR", _("En cola OCR (IA procesando)")  # Estado inicial tras subida
        PROCESSING = "PROCESSING", _("Procesando OCR")
        PROCESSED = "PROCESSED", _("Procesada")
        ERROR = "ERROR", _("Error en procesamiento")
        DUPLICATE = "DUPLICATE", _("Duplicada")

    class Source(models.TextChoices):
        MANUAL = "MANUAL", _("Manual (foto/archivo)")
        TPV = "TPV", _("Banco/TPV (Open Banking)")
        HYBRID = "HYBRID", _("Híbrido (fusionado)")
        WHATSAPP = "WHATSAPP", _("WhatsApp (bot omnicanal)")

    class TaxMatchStatus(models.TextChoices):
        MATCH = "MATCH", "MATCH"
        MISMATCH = "MISMATCH", "MISMATCH"
        MISSING_RECIPIENT = "MISSING_RECIPIENT", "MISSING_RECIPIENT"

    class DocumentType(models.TextChoices):
        INVOICE = "INVOICE", "INVOICE"
        SIMPLIFIED_INVOICE = "SIMPLIFIED_INVOICE", "SIMPLIFIED_INVOICE"
        DELIVERY_NOTE = "DELIVERY_NOTE", "DELIVERY_NOTE"
        OTHER = "OTHER", "OTHER"

    if TYPE_CHECKING:
        line_items: models.Manager["InvoiceLineItem"]

    # --- Identificadores ---
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # --- Relación con Tenant ---
    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="invoices",
        verbose_name=_("restaurante"),
    )

    # --- Datos de la factura ---
    supplier = models.CharField(_("proveedor"), max_length=255, blank=True)
    supplier_tax_id = models.CharField(
        _("CIF/NIF proveedor"),
        max_length=50,
        blank=True,
        null=True,
        help_text=_("Para cumplimiento fiscal Anti-HERMES."),
    )
    recipient_tax_id = models.CharField(
        _("CIF/NIF receptor"),
        max_length=32,
        blank=True,
        default="",
    )
    tax_match_status = models.CharField(
        _("estado coincidencia CIF receptor"),
        max_length=24,
        choices=TaxMatchStatus.choices,
        default=TaxMatchStatus.MISSING_RECIPIENT,
    )
    document_type = models.CharField(
        _("tipo de documento"),
        max_length=24,
        choices=DocumentType.choices,
        default=DocumentType.INVOICE,
    )
    invoice_number = models.CharField(
        _("número de factura"),
        max_length=100,
        blank=True,
        null=True,
    )
    date = models.DateField(_("fecha"), null=True, blank=True)
    due_date = models.DateField(_("fecha de vencimiento"), null=True, blank=True)

    # --- Importes ---
    subtotal_amount = models.DecimalField(
        _("subtotal (sin IVA)"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    tax_amount = models.DecimalField(
        _("IVA"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        default=Decimal("0.00"),
    )
    total_amount = models.DecimalField(
        _("total (con IVA)"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    currency = models.CharField(_("moneda"), max_length=3, default="EUR")

    # --- Archivo / OCR ---
    file = models.FileField(
        _("archivo de factura (PDF/imagen)"),
        upload_to="invoices/%Y/%m/",
        null=True,
        blank=True,
        help_text=_("Acepta PDF, JPG, PNG. El motor OCR lo leerá en background."),
    )
    file_sha256 = models.CharField(
        _("SHA-256 archivo"),
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )
    image_file = models.ImageField(
        _("imagen de factura (legacy)"),
        upload_to="invoices/%Y/%m/",
        null=True,
        blank=True,
    )
    ocr_raw_text = models.TextField(
        _("texto OCR sin procesar"),
        blank=True,
        help_text=_("Texto extraído por el motor OCR antes de parsear."),
    )
    ocr_confidence_score = models.FloatField(
        _("confianza OCR (%)"),
        null=True,
        blank=True,
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)],
        help_text=_("KPI crítico: Tasa de Precisión OCR. Target > 90%."),
    )
    ocr_provider = models.CharField(
        _("proveedor OCR usado"),
        max_length=100,
        blank=True,
        help_text=_("Telemetría: qué modelo IA procesó esta factura (ej. gemini-3.1-flash-lite)."),
    )
    ocr_error_code = models.CharField(
        _("código error OCR"),
        max_length=64,
        blank=True,
        default="",
        help_text=_("Código estructurado de fallo si la extracción OCR no completó."),
    )
    ocr_error_detail = models.CharField(
        _("detalle error OCR"),
        max_length=255,
        blank=True,
        default="",
        help_text=_("Mensaje resumido y seguro para el cliente sobre el fallo OCR."),
    )

    # --- Estado y fuente ---
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING_OCR,  # Default: siempre entra al pipeline IA
        db_index=True,
    )
    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        default=Source.MANUAL,
    )
    is_merged = models.BooleanField(
        _("fusionada"),
        default=False,
        help_text=_("True si esta factura fue fusionada con un movimiento bancario."),
    )

    # --- Timestamps de auditoría (inmutables para cumplimiento fiscal) ---
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    objects = InvoiceManager()

    class Meta:
        base_manager_name = "objects"
        verbose_name = _("Factura")
        verbose_name_plural = _("Facturas")
        ordering = ["-date", "-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "date"]),
            models.Index(fields=["restaurant", "status"]),
            models.Index(fields=["restaurant", "file_sha256"]),
            models.Index(fields=["supplier"]),
        ]

    if TYPE_CHECKING:
        restaurant_id: int

    def save(self, *args, **kwargs):
        db_alias = kwargs.get("using") or self._state.db or "default"
        if self.pk is not None:
            existing = (
                type(self)
                ._base_manager.using(db_alias)
                .filter(pk=self.pk)
                .values("is_merged", *_IMMUTABLE_INVOICE_FIELDS)
                .first()
            )
            if existing is not None and (
                existing["status"] == self.Status.PROCESSED or existing["is_merged"]
            ):
                if existing["is_merged"] and not self.is_merged:
                    raise InvoiceImmutabilityError(_INVOICE_IMMUTABILITY_ERROR_MSG)
                is_hybrid_merge = (
                    existing["status"] == self.Status.PROCESSED
                    and not existing["is_merged"]
                    and self.is_merged
                    and self.source == self.Source.HYBRID
                )
                is_duplicate_dedup = (
                    existing["status"] == self.Status.PROCESSED
                    and not existing["is_merged"]
                    and not self.is_merged
                    and self.status == self.Status.DUPLICATE
                )
                allowed_changed_fields: set[str] = set()
                if is_hybrid_merge:
                    allowed_changed_fields.add("source")
                    if existing["source"] == self.Source.TPV:
                        allowed_changed_fields.add("supplier")
                elif is_duplicate_dedup:
                    allowed_changed_fields.add("status")
                for field_name in _IMMUTABLE_INVOICE_FIELDS:
                    if field_name in allowed_changed_fields:
                        continue
                    if getattr(self, field_name) != existing[field_name]:
                        raise InvoiceImmutabilityError(_INVOICE_IMMUTABILITY_ERROR_MSG)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        db_alias = kwargs.get("using") or (args[0] if args else None) or self._state.db
        with transaction.atomic(using=db_alias):
            _assert_invoice_mutable_locked(type(self), self, db_alias)
            return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return f"Factura #{self.invoice_number or str(self.id)[:8]} — {self.supplier} ({self.status})"


def _assert_invoice_mutable_locked(
    model_cls: type[Invoice],
    instance: Invoice,
    using: str | None,
) -> None:
    """
    Verifica inmutabilidad Anti-HERMES adquiriendo bloqueo pesimista real por PK
    (`SELECT ... WHERE id = ... FOR UPDATE` sin filtrar `status`/`is_merged` en `WHERE`)
    para que PostgreSQL bloquee también filas `PENDING_OCR` frente a mutaciones concurrentes.
    """
    if instance.status == Invoice.Status.PROCESSED or instance.is_merged:
        raise InvoiceImmutabilityError(_INVOICE_IMMUTABILITY_ERROR_MSG)
    if instance.pk is not None:
        locked_row = (
            model_cls._base_manager.using(using)
            .select_for_update()
            .filter(pk=instance.pk)
            .order_by()
            .values("status", "is_merged")
            .first()
        )
        if locked_row is not None and (
            locked_row["status"] == Invoice.Status.PROCESSED or locked_row["is_merged"]
        ):
            raise InvoiceImmutabilityError(_INVOICE_IMMUTABILITY_ERROR_MSG)


@receiver(pre_delete, sender=Invoice)
def _guard_invoice_pre_delete(
    sender: type[Invoice],
    instance: Invoice,
    using: str,
    **kwargs: Any,
) -> None:
    """
    Guardia Anti-HERMES en `pre_delete`: deshabilita `fast_delete` en Django Collector
    y bloquea el borrado físico incluso por `CASCADE` (`restaurant.delete()`, etc.)
    cuando la factura está `PROCESSED` o `is_merged=True`.
    """
    with transaction.atomic(using=using):
        _assert_invoice_mutable_locked(sender, instance, using)


# ---------------------------------------------------------------------------
# InvoiceLineItem — Líneas de producto de una factura
# ---------------------------------------------------------------------------

class InvoiceLineItem(models.Model):
    """
    Línea de producto dentro de una Factura.
    Renombrado desde 'Transaction' para mayor claridad semántica.
    """

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="line_items",
        verbose_name=_("factura"),
    )
    product_name = models.CharField(_("producto"), max_length=255)
    quantity = models.DecimalField(
        _("cantidad"),
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    unit = models.CharField(_("unidad"), max_length=20, default="ud", blank=True)
    unit_price = models.DecimalField(
        _("precio unitario"),
        max_digits=12,
        decimal_places=4,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    total_price = models.DecimalField(
        _("precio total"),
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    class Meta:
        verbose_name = _("Línea de Factura")
        verbose_name_plural = _("Líneas de Factura")

    def __str__(self) -> str:
        return f"{self.product_name} × {self.quantity} {self.unit}"


# ---------------------------------------------------------------------------
# InventoryItem — Inventario de materias primas
# ---------------------------------------------------------------------------

class InventoryItem(models.Model):
    """
    Ítem de inventario de materias primas del restaurante.

    Permite al motor de IA detectar mermas, calcular el Food Cost
    y generar alertas de reposición y desperdicio.
    """

    class Category(models.TextChoices):
        FOOD = "FOOD", _("Alimentación")
        BEVERAGE = "BEVERAGE", _("Bebidas")
        CLEANING = "CLEANING", _("Limpieza")
        PACKAGING = "PACKAGING", _("Embalaje")
        OTHER = "OTHER", _("Otros")

    # --- Relación con Tenant ---
    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="inventory_items",
        verbose_name=_("restaurante"),
    )

    # --- Datos del producto ---
    name = models.CharField(_("nombre del producto"), max_length=255)
    sku = models.CharField(
        _("SKU"),
        max_length=100,
        blank=True,
        null=True,
        help_text=_("Código interno del producto."),
    )
    category = models.CharField(
        _("categoría"),
        max_length=20,
        choices=Category.choices,
        default=Category.FOOD,
    )
    unit = models.CharField(_("unidad de medida"), max_length=20, default="kg")

    # --- Stock ---
    current_stock = models.DecimalField(
        _("stock actual"),
        max_digits=12,
        decimal_places=3,
        default=Decimal("0.000"),
        validators=[MinValueValidator(Decimal("0.000"))],
    )
    min_stock_alert = models.DecimalField(
        _("stock mínimo para alerta"),
        max_digits=12,
        decimal_places=3,
        default=Decimal("0.000"),
        help_text=_("Se genera un Nudge de reposición cuando cae por debajo de este valor."),
    )
    standard_cost = models.DecimalField(
        _("coste estándar por unidad (€)"),
        max_digits=10,
        decimal_places=4,
        null=True,
        blank=True,
    )

    # --- Control de merma ---
    total_waste = models.DecimalField(
        _("merma acumulada"),
        max_digits=12,
        decimal_places=3,
        default=Decimal("0.000"),
        help_text=_("Merma total registrada. El motor IA la analiza para nudges."),
    )

    # --- Timestamps ---
    created_at = models.DateTimeField(auto_now_add=True)

    if TYPE_CHECKING:
        id: int
        restaurant_id: int
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Ítem de Inventario")
        verbose_name_plural = _("Ítems de Inventario")
        unique_together = [("restaurant", "name")]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "restaurant",
                name="uniq_inventory_restaurant_lower_name",
            )
        ]
        ordering = ["category", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.current_stock} {self.unit}) — {self.restaurant.name}"


# ---------------------------------------------------------------------------
# LaborCost — Coste de personal (KPI crítico: 20-35% del margen)
# ---------------------------------------------------------------------------

class LaborCost(models.Model):
    """
    Registro de coste de personal por período de tiempo.

    El Blueprint Técnico define el rango objetivo de margen en personal
    como 20-35% sobre las ventas. Este modelo permite al motor de IA
    calcular si el restaurante está dentro del rango saludable y
    generar alertas prescriptivas cuando se desvía.

    Granularidad: puede registrarse por día, semana o mes.
    """

    class Period(models.TextChoices):
        DAILY = "DAILY", _("Diario")
        WEEKLY = "WEEKLY", _("Semanal")
        MONTHLY = "MONTHLY", _("Mensual")

    class LaborCategory(models.TextChoices):
        KITCHEN = "KITCHEN", _("Cocina")
        SALA = "SALA", _("Sala")
        MANAGEMENT = "MANAGEMENT", _("Gestión")
        DELIVERY = "DELIVERY", _("Delivery")
        CLEANING = "CLEANING", _("Limpieza")
        OTHER = "OTHER", _("Otros")

    # --- Relación con Tenant ---
    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="labor_costs",
        verbose_name=_("restaurante"),
    )

    # --- Período ---
    period_type = models.CharField(
        _("tipo de período"),
        max_length=10,
        choices=Period.choices,
        default=Period.MONTHLY,
    )
    period_start = models.DateField(_("inicio del período"))
    period_end = models.DateField(_("fin del período"))

    # --- Categoría de personal ---
    labor_category = models.CharField(
        _("categoría de personal"),
        max_length=20,
        choices=LaborCategory.choices,
        default=LaborCategory.SALA,
    )
    employee_name = models.CharField(
        _("nombre del empleado"),
        max_length=255,
        blank=True,
        help_text=_("Opcional. Para registros individuales en lugar de por categoría."),
    )

    # --- Importes de coste ---
    gross_salary = models.DecimalField(
        _("salario bruto (€)"),
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    social_security_cost = models.DecimalField(
        _("coste Seguridad Social empresa (€)"),
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text=_("Cuota patronal SS. Aprox 30% del salario bruto."),
    )
    other_costs = models.DecimalField(
        _("otros costes laborales (€)"),
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text=_("Uniformes, formación, dietas, etc."),
    )

    # --- Ventas del período (para calcular el ratio) ---
    total_revenue_period = models.DecimalField(
        _("ventas totales del período (€)"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text=_("Ventas en el mismo período. Permite al motor calcular el % labor cost."),
    )

    # --- Notas ---
    notes = models.TextField(_("notas"), blank=True)

    # --- Timestamps ---
    created_at = models.DateTimeField(auto_now_add=True)

    if TYPE_CHECKING:
        id: int
        restaurant_id: int
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Coste de Personal")
        verbose_name_plural = _("Costes de Personal")
        ordering = ["-period_start"]
        indexes = [
            models.Index(fields=["restaurant", "period_start", "period_end"]),
        ]

    def __str__(self) -> str:
        return (
            f"{self.restaurant.name} | {self.labor_category} | "
            f"{self.period_start} → {self.period_end} | "
            f"Total: {self.total_labor_cost:.2f}€"
        )

    @property
    def total_labor_cost(self) -> Decimal:
        """Coste total real de personal (incluyendo SS y otros conceptos)."""
        return self.gross_salary + self.social_security_cost + self.other_costs

    @property
    def labor_cost_ratio(self) -> float | None:
        """
        Ratio de coste de personal sobre ventas (%).
        El motor de IA usa esto para nudges. Target: 20-35%.
        Retorna None si no hay ventas registradas.
        """
        if self.total_revenue_period and self.total_revenue_period > 0:
            return float(self.total_labor_cost / self.total_revenue_period * 100)
        return None

    @property
    def is_within_target_margin(self) -> bool | None:
        """Verdadero si el ratio está dentro del rango objetivo 20-35%."""
        ratio = self.labor_cost_ratio
        if ratio is None:
            return None
        return 20.0 <= ratio <= 35.0


# ---------------------------------------------------------------------------
# Alert — Alertas y Nudges del Motor de IA
# ---------------------------------------------------------------------------

class Alert(models.Model):
    """
    Alertas prescriptivas generadas por el motor de IA (ai_core).

    Tipos de alerta alineados con el valor de Simbionte:
      - Protección del margen (labor cost, food cost)
      - Escudo Anti-HERMES (anomalías fiscales)
      - Merma y desperdicio
      - Oportunidades de ahorro
    """

    class AlertType(models.TextChoices):
        MERMA_RISK = "MERMA_RISK", _("Riesgo de Merma")
        FRAUD_DETECTED = "FRAUD_DETECTED", _("Posible Fraude / Anomalía Fiscal")
        PRICE_SPIKE = "PRICE_SPIKE", _("Subida de Precio de Proveedor")
        OPPORTUNITY = "OPPORTUNITY", _("Oportunidad de Ahorro")
        LABOR_COST_HIGH = "LABOR_COST_HIGH", _("Coste de Personal Elevado")
        LABOR_COST_LOW = "LABOR_COST_LOW", _("Coste de Personal Bajo (revisar)")
        INVOICE_LIMIT = "INVOICE_LIMIT", _("Límite de Facturas Fair Use")
        BANK_SYNC_ERROR = "BANK_SYNC_ERROR", _("Error de Sincronización Bancaria")
        STOCK_ALERT = "STOCK_ALERT", _("Alerta de Stock Mínimo")
        PRIME_COST_HIGH = "PRIME_COST_HIGH", _("Prime Cost Elevado")
        BREAK_EVEN_DEFICIT = "BREAK_EVEN_DEFICIT", _("Déficit sobre Punto de Equilibrio")
        AEAT_TAX_RESERVE = "AEAT_TAX_RESERVE", _("Reserva Semanal Hucha AEAT")

    class Severity(models.TextChoices):
        LOW = "LOW", _("Baja")
        MEDIUM = "MEDIUM", _("Media")
        HIGH = "HIGH", _("Alta")
        CRITICAL = "CRITICAL", _("Crítica")

    # --- Relaciones ---
    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="alerts",
        verbose_name=_("restaurante"),
    )
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="alerts",
        verbose_name=_("factura relacionada"),
    )
    labor_cost = models.ForeignKey(
        LaborCost,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="alerts",
        verbose_name=_("registro labor cost relacionado"),
    )
    inventory_item = models.ForeignKey(
        InventoryItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="alerts",
        verbose_name=_("ítem de inventario relacionado"),
    )

    # --- Contenido de la alerta ---
    type = models.CharField(_("tipo"), max_length=50, choices=AlertType.choices, db_index=True)
    severity = models.CharField(
        _("severidad"),
        max_length=10,
        choices=Severity.choices,
        default=Severity.MEDIUM,
    )
    title = models.CharField(_("título"), max_length=255, blank=True)
    description = models.TextField(_("descripción"))
    action_suggestion = models.TextField(
        _("acción sugerida"),
        blank=True,
        help_text=_("El 'Nudge' concreto que el CFO IA recomienda al gerente."),
    )

    # --- Estado ---
    is_dismissed = models.BooleanField(_("descartada"), default=False)
    dismissed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    if TYPE_CHECKING:
        id: int
        restaurant_id: int

    class Meta:
        verbose_name = _("Alerta")
        verbose_name_plural = _("Alertas")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "is_dismissed"]),
            models.Index(fields=["restaurant", "type"]),
        ]

    def __str__(self) -> str:
        return f"[{self.severity}] {self.type}: {self.description[:50]}..."


# ---------------------------------------------------------------------------
# BankConnection — Conexiones Open Banking (Plaid / PSD2)
# ---------------------------------------------------------------------------

class BankConnection(models.Model):
    """Conexión de cuenta bancaria de un Restaurante vía Open Banking."""

    class Provider(models.TextChoices):
        GOCARDLESS = "GOCARDLESS", _("GoCardless")
        PLAID = "PLAID", _("Plaid")
        NORMA43 = "NORMA43", _("Norma 43")

    class Status(models.TextChoices):
        PENDING = "PENDING", _("Pendiente de autorización")
        LINKED = "LINKED", _("Vinculado")
        EXPIRED = "EXPIRED", _("Caducado")
        ERROR = "ERROR", _("Error")
        DISCONNECTED = "DISCONNECTED", _("Desvinculado")

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="bank_connections",
        verbose_name=_("restaurante"),
    )
    provider = models.CharField(
        _("proveedor Open Banking"),
        max_length=20,
        choices=Provider.choices,
        default=Provider.PLAID,
    )
    institution_name = models.CharField(_("entidad bancaria"), max_length=255)
    institution_id = models.CharField(max_length=255)
    external_connection_id = models.CharField(
        _("ID conexión externa"),
        max_length=128,
        blank=True,
        default="",
        db_index=True,
        help_text=_("requisition_id en GoCardless / item_id en Plaid."),
    )
    agreement_id = models.CharField(
        _("ID acuerdo PSD2"),
        max_length=128,
        blank=True,
        default="",
        help_text=_("EndUserAgreement ID PSD2."),
    )
    account_ids = models.JSONField(
        _("cuentas vinculadas"),
        default=list,
        blank=True,
    )
    oauth_reference = models.CharField(
        _("referencia OAuth2"),
        max_length=128,
        unique=True,
        null=True,
        blank=True,
        help_text=_("Token anti-CSRF/IDOR para callback OAuth2."),
    )
    logo_url = models.URLField(blank=True, null=True)
    encrypted_access_token = models.BinaryField(_("access token encriptado"), blank=True, null=True)
    cursor = models.CharField(_("cursor de sincronización"), max_length=255, blank=True, null=True)
    is_active = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.LINKED)
    daily_sync_count = models.PositiveSmallIntegerField(
        _("sincronizaciones hoy"),
        default=0,
    )
    daily_sync_date = models.DateField(
        _("fecha contador sync"),
        null=True,
        blank=True,
        help_text=_("Guardia PSD2 de máximo 4 sincronizaciones por 24h."),
    )
    last_sync = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_("Caducidad del consentimiento PSD2 (180 días)."),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    if TYPE_CHECKING:
        id: int
        restaurant_id: int

    @property
    def access_token(self) -> str | None:
        """Descifra y devuelve el token en texto plano en memoria, sin escribirlo en DB."""
        if not self.encrypted_access_token:
            return None
        raw_bytes = bytes(self.encrypted_access_token)
        try:
            encoded_token = raw_bytes.decode()
        except UnicodeDecodeError as exc:
            raise CryptoDecryptionError(
                "Token bancario almacenado con codificación binaria corrupta."
            ) from exc
        return decrypt_value(encoded_token)

    @access_token.setter
    def access_token(self, value: str | None) -> None:
        """Cifra el token entrante y lo asigna al campo binario."""
        if value:
            enc = encrypt_value(value)
            self.encrypted_access_token = enc.encode()
        else:
            self.encrypted_access_token = None

    class Meta:
        verbose_name = _("Conexión Bancaria")
        verbose_name_plural = _("Conexiones Bancarias")

    def __str__(self) -> str:
        return f"{self.institution_name} ({self.restaurant.name})"


# ---------------------------------------------------------------------------
# BankTransaction — Movimientos bancarios importados
# ---------------------------------------------------------------------------

class BankTransaction(models.Model):
    """Movimiento bancario individual importado desde Open Banking / Norma 43."""

    connection = models.ForeignKey(
        BankConnection,
        on_delete=models.CASCADE,
        related_name="transactions",
        verbose_name=_("conexión bancaria"),
    )
    plaid_transaction_id = models.CharField(max_length=255, db_index=True)
    date = models.DateField(_("fecha"))
    amount = models.DecimalField(_("importe"), max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="EUR")
    name = models.CharField(_("descripción del banco"), max_length=255)
    raw_remittance_info = models.TextField(
        _("concepto bancario completo"),
        blank=True,
        default="",
    )
    merchant_name = models.CharField(max_length=255, blank=True, null=True)
    category = models.JSONField(blank=True, null=True)
    pending = models.BooleanField(default=False)
    is_removed = models.BooleanField(
        _("eliminado lógico"),
        default=False,
        db_index=True,
    )
    source_hash = models.CharField(
        _("hash origen idempotencia"),
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )

    invoice_match = models.ForeignKey(
        Invoice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bank_transactions",
        verbose_name=_("factura coincidente"),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    if TYPE_CHECKING:
        id: int

    class Meta:
        verbose_name = _("Movimiento Bancario")
        verbose_name_plural = _("Movimientos Bancarios")
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "plaid_transaction_id"],
                name="uniq_bank_tx_per_connection",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.date} | {self.amount}€ | {self.name[:40]}"


# ---------------------------------------------------------------------------
# MonthlyFinancialBaseline — Carga Manual Histórica (3 Meses) Anti-HERMES
# ---------------------------------------------------------------------------

def _non_neg_decimal_field(label: Any) -> models.DecimalField:
    return models.DecimalField(
        label,
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )


class MonthlyFinancialBaseline(models.Model):
    """
    Resumen financiero mensual autodeclarado (Onboarding Día 1 / Carga Manual 3M).

    BLINDAJE ANTI-HERMES:
      - Nunca genera filas en `finance.Invoice`, `InvoiceLineItem` ni `billing.ProcessingUsage`.
      - `data_trust_tier` es inmutablemente `"SELF_DECLARED_BASELINE"`.
      - `is_fiscal_auditable` es inmutablemente `False`.
      - Excluido de `ai_cfo.check_fraud()`, `check_and_handle_duplicates()` y conciliación PSD2.
    """

    TRUST_TIER_SELF_DECLARED = "SELF_DECLARED_BASELINE"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", _("Borrador")
        CONFIRMED = "CONFIRMED", _("Confirmado")

    class Source(models.TextChoices):
        MANUAL_WEB = "MANUAL_WEB", _("Tabla Web Manual")
        EXCEL_IMPORT = "EXCEL_IMPORT", _("Importación Excel")
        QUICK_ESTIMATE = "QUICK_ESTIMATE", _("Estimación Rápida")
        ADVISOR_MAGIC_LINK = "ADVISOR_MAGIC_LINK", _("Enlace Mágico Gestoría")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="monthly_baselines",
        verbose_name=_("restaurante"),
    )
    period_year = models.PositiveSmallIntegerField(_("año"))
    period_month = models.PositiveSmallIntegerField(
        _("mes"),
        validators=[MinValueValidator(1), MaxValueValidator(12)],
    )

    # --- Discriminadores inmutables Anti-HERMES ---
    data_trust_tier = models.CharField(
        _("nivel de confianza"),
        max_length=32,
        default=TRUST_TIER_SELF_DECLARED,
        editable=False,
    )
    is_fiscal_auditable = models.BooleanField(
        _("es fiscalmente auditable"),
        default=False,
        editable=False,
    )

    # --- Estado y fuente ---
    status = models.CharField(
        _("estado"),
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    source = models.CharField(
        _("fuente"),
        max_length=20,
        choices=Source.choices,
        default=Source.MANUAL_WEB,
    )
    is_deleted = models.BooleanField(_("eliminado lógico"), default=False, db_index=True)
    currency = models.CharField(_("moneda"), max_length=3, default="EUR")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_monthly_baselines",
        verbose_name=_("actualizado por"),
    )
    confirmed_at = models.DateTimeField(_("confirmado en"), null=True, blank=True)
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    # --- Bloque 1: Ingresos Operativos ---
    total_sales = _non_neg_decimal_field(_("ventas netas totales (base sin IVA)"))
    sales_sala = _non_neg_decimal_field(_("ventas sala/barra"))
    sales_delivery = _non_neg_decimal_field(_("ventas delivery/take away"))
    sales_other = _non_neg_decimal_field(_("otros ingresos"))
    iva_repercutido = _non_neg_decimal_field(_("IVA repercutido"))

    # --- Bloque 2: COGS / Materia Prima (F&B) ---
    fb_purchases = _non_neg_decimal_field(_("compras totales F&B"))
    food_purchases = _non_neg_decimal_field(_("compras comida"))
    beverage_purchases = _non_neg_decimal_field(_("compras bebida"))
    inventory_variation = models.DecimalField(
        _("variación de existencias"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("Puede ser positivo o negativo según variación de inventario."),
    )
    estimated_waste = _non_neg_decimal_field(_("merma estimada"))

    # --- Bloque 3: Personal (Labor Cost) ---
    labor_gross_salaries = _non_neg_decimal_field(_("salarios brutos totales"))
    labor_kitchen_cost = _non_neg_decimal_field(_("coste personal cocina"))
    labor_sala_cost = _non_neg_decimal_field(_("coste personal sala/barra"))
    labor_management_cost = _non_neg_decimal_field(_("coste personal dirección/reparto"))
    labor_social_security = _non_neg_decimal_field(_("seguridad social empresa"))
    labor_other_costs = _non_neg_decimal_field(_("otros costes laborales"))

    # --- Bloque 4: OPEX / Costes Fijos ---
    fixed_rent_costs = _non_neg_decimal_field(_("alquiler local (base)"))
    electricity_cost = _non_neg_decimal_field(_("electricidad"))
    gas_water_cost = _non_neg_decimal_field(_("gas y agua"))
    tpv_delivery_commissions = _non_neg_decimal_field(_("comisiones TPV y delivery"))
    advisory_software_cost = _non_neg_decimal_field(_("gestoría y software"))
    insurance_maintenance_cost = _non_neg_decimal_field(_("seguros y mantenimiento"))
    other_fixed_costs = _non_neg_decimal_field(_("otros costes fijos"))

    # --- Bloque 5: Impuestos AEAT ---
    tax_obligations = _non_neg_decimal_field(_("total impuestos liquidados"))
    tax_mod_303 = _non_neg_decimal_field(_("modelo 303 (IVA)"))
    tax_mod_111 = _non_neg_decimal_field(_("modelo 111 (IRPF nóminas/prof.)"))
    tax_mod_115 = _non_neg_decimal_field(_("modelo 115 (IRPF alquiler)"))
    tax_mod_130_202 = _non_neg_decimal_field(_("modelo 130/202 (pago fraccionado)"))

    # --- Bloque 6: Tesorería / Operativa ---
    loan_debt_payments = _non_neg_decimal_field(_("cuotas préstamos/ICO/leasing"))
    closing_bank_balance = _non_neg_decimal_field(_("saldo bancario cierre"))
    opening_days = models.PositiveSmallIntegerField(
        _("días de apertura al mes"),
        default=26,
        validators=[MinValueValidator(1), MaxValueValidator(31)],
    )

    class Meta:
        verbose_name = _("Baseline Financiero Mensual")
        verbose_name_plural = _("Baselines Financieros Mensuales")
        ordering = ["-period_year", "-period_month"]
        constraints = [
            models.UniqueConstraint(
                fields=["restaurant", "period_year", "period_month"],
                name="uniq_baseline_restaurant_period",
            ),
        ]
        indexes = [
            models.Index(fields=["restaurant", "status", "is_deleted"]),
            models.Index(fields=["restaurant", "period_year", "period_month"]),
        ]

    def save(self, *args, **kwargs):
        # Blindaje inmutable Anti-HERMES
        self.data_trust_tier = self.TRUST_TIER_SELF_DECLARED
        self.is_fiscal_auditable = False
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MonthlyFinancialBaseline no permite borrado físico en ORM; usa borrado lógico (is_deleted=True)."
        )

    def __str__(self) -> str:
        return (
            f"{self.restaurant.name} | {self.period_year}-{self.period_month:02d} "
            f"[{self.status} · {self.data_trust_tier}]"
        )

    @staticmethod
    def _d(value: Decimal | None) -> Decimal:
        return value if value is not None else Decimal("0.00")

    @property
    def effective_fb_purchases(self) -> Decimal:
        if self.fb_purchases is not None:
            return self.fb_purchases
        return self._d(self.food_purchases) + self._d(self.beverage_purchases)

    @property
    def effective_cogs(self) -> Decimal:
        cogs = self.effective_fb_purchases + self._d(self.inventory_variation)
        return cogs if cogs > Decimal("0.00") else Decimal("0.00")

    @property
    def total_labor_cost(self) -> Decimal:
        if self.labor_gross_salaries is not None:
            gross = self.labor_gross_salaries
        else:
            gross = (
                self._d(self.labor_kitchen_cost)
                + self._d(self.labor_sala_cost)
                + self._d(self.labor_management_cost)
            )
        return (gross + self._d(self.labor_social_security) + self._d(self.labor_other_costs)).quantize(
            Decimal("0.01")
        )

    @property
    def total_opex_cost(self) -> Decimal:
        return (
            self._d(self.fixed_rent_costs)
            + self._d(self.electricity_cost)
            + self._d(self.gas_water_cost)
            + self._d(self.tpv_delivery_commissions)
            + self._d(self.advisory_software_cost)
            + self._d(self.insurance_maintenance_cost)
            + self._d(self.other_fixed_costs)
        ).quantize(Decimal("0.01"))

    @property
    def total_taxes_cost(self) -> Decimal:
        if self.tax_obligations is not None:
            return self.tax_obligations.quantize(Decimal("0.01"))
        return (
            self._d(self.tax_mod_303)
            + self._d(self.tax_mod_111)
            + self._d(self.tax_mod_115)
            + self._d(self.tax_mod_130_202)
        ).quantize(Decimal("0.01"))

    @property
    def food_cost_ratio(self) -> Decimal:
        sales = self._d(self.total_sales)
        if sales <= Decimal("0.00"):
            return Decimal("0.00")
        return ((self.effective_cogs / sales) * Decimal("100")).quantize(Decimal("0.01"))

    @property
    def labor_cost_ratio(self) -> Decimal:
        sales = self._d(self.total_sales)
        if sales <= Decimal("0.00"):
            return Decimal("0.00")
        return ((self.total_labor_cost / sales) * Decimal("100")).quantize(Decimal("0.01"))

    @property
    def prime_cost_ratio(self) -> Decimal:
        sales = self._d(self.total_sales)
        if sales <= Decimal("0.00"):
            return Decimal("0.00")
        return (((self.effective_cogs + self.total_labor_cost) / sales) * Decimal("100")).quantize(
            Decimal("0.01")
        )

    @property
    def gross_margin_pct(self) -> Decimal:
        sales = self._d(self.total_sales)
        if sales <= Decimal("0.00"):
            return Decimal("0.00")
        return (((sales - self.effective_cogs) / sales) * Decimal("100")).quantize(Decimal("0.01"))

    @property
    def break_even_monthly(self) -> Decimal:
        sales = self._d(self.total_sales)
        if sales <= Decimal("0.00"):
            return Decimal("0.00")
        contribution_ratio = Decimal("1.00") - (self.effective_cogs / sales)
        if contribution_ratio <= Decimal("0.00"):
            return Decimal("0.00")
        structural_costs = self.total_labor_cost + self.total_opex_cost
        return (structural_costs / contribution_ratio).quantize(Decimal("0.01"))

    @property
    def break_even_daily(self) -> Decimal:
        days = Decimal(str(self.opening_days or 26))
        if days <= Decimal("0"):
            return Decimal("0.00")
        return (self.break_even_monthly / days).quantize(Decimal("0.01"))

    @property
    def net_operating_estimate(self) -> Decimal:
        sales = self._d(self.total_sales)
        return (
            sales - self.effective_cogs - self.total_labor_cost - self.total_opex_cost
        ).quantize(Decimal("0.01"))


class ImmutableAuditLogQuerySet(models.QuerySet):
    """Bloquea mutaciones masivas UPDATE/BULK_UPDATE/DELETE en el audit log append-only."""

    def update(self, **kwargs):
        raise PermissionError(f"{self.model.__name__} es inmutable (append-only): UPDATE prohibido.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise PermissionError(f"{self.model.__name__} es inmutable (append-only): BULK_UPDATE prohibido.")

    def delete(self):
        raise PermissionError(f"{self.model.__name__} es inmutable (append-only): DELETE prohibido.")


class ImmutableAuditLogManager(models.Manager):
    def get_queryset(self):
        return ImmutableAuditLogQuerySet(self.model, using=self._db)


class MonthlyBaselineAuditLog(models.Model):
    """
    Registro de auditoría append-only inmutable para toda operación sobre
    `MonthlyFinancialBaseline` (creación, borrador, importación Excel, confirmación,
    edición posterior o borrado lógico).
    """

    class Action(models.TextChoices):
        CREATED = "CREATED", _("Creado")
        DRAFT_SAVED = "DRAFT_SAVED", _("Borrador guardado")
        EXCEL_IMPORTED = "EXCEL_IMPORTED", _("Importado desde Excel")
        CONFIRMED = "CONFIRMED", _("Confirmado")
        UPDATED_AFTER_CONFIRM = "UPDATED_AFTER_CONFIRM", _("Actualizado tras confirmación")
        SOFT_DELETED = "SOFT_DELETED", _("Eliminado lógico")
        ADVISOR_SUBMITTED = "ADVISOR_SUBMITTED", _("Enviado por Gestoría (Magic Link)")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    baseline = models.ForeignKey(
        MonthlyFinancialBaseline,
        on_delete=models.PROTECT,
        related_name="audit_logs",
        verbose_name=_("baseline mensual"),
    )
    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="baseline_audit_logs",
        verbose_name=_("restaurante"),
    )
    action = models.CharField(_("acción"), max_length=32, choices=Action.choices)
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("usuario actor"),
    )
    actor_role = models.CharField(_("rol actor"), max_length=32, blank=True, default="")
    source_ip = models.GenericIPAddressField(_("IP origen"), null=True, blank=True)
    file_sha256 = models.CharField(_("SHA-256 archivo"), max_length=64, blank=True, default="")
    previous_state = models.JSONField(_("estado previo"), default=dict, blank=True)
    new_state = models.JSONField(_("nuevo estado"), default=dict, blank=True)
    created_at = models.DateTimeField(_("registrado en"), auto_now_add=True)

    objects = ImmutableAuditLogManager()

    class Meta:
        verbose_name = _("Log Auditoría Baseline Mensual")
        verbose_name_plural = _("Logs Auditoría Baselines Mensuales")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "created_at"]),
            models.Index(fields=["baseline", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "MonthlyBaselineAuditLog es inmutable (append-only): no se permite UPDATE."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MonthlyBaselineAuditLog es inmutable (append-only): no se permite DELETE."
        )

    def __str__(self) -> str:
        return f"[{self.action}] {getattr(self, 'restaurant_id', None)} · {getattr(self, 'baseline_id', None)} · {self.created_at}"


class AdvisorBaselineLink(models.Model):
    """
    Magic Link temporal (72h, uso único) para que una gestoría externa cargue
    los últimos 3 meses cerrados sin requerir cuenta ni exponer datos del propietario.
    El token en texto plano NUNCA se almacena en base de datos; solo su SHA-256 hex.
    """

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", _("Activo")
        SUBMITTED = "SUBMITTED", _("Enviado")
        REVOKED = "REVOKED", _("Revocado")
        EXPIRED = "EXPIRED", _("Expirado")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="advisor_baseline_links",
        verbose_name=_("restaurante"),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_advisor_baseline_links",
        verbose_name=_("creado por"),
    )
    advisor_label = models.CharField(
        _("etiqueta gestoría"),
        max_length=120,
        blank=True,
        default="",
    )
    token_hash = models.CharField(
        _("hash SHA-256 token"),
        max_length=64,
        unique=True,
        db_index=True,
    )
    status = models.CharField(
        _("estado"),
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    expires_at = models.DateTimeField(_("expira en"))
    used_at = models.DateTimeField(_("usado en"), null=True, blank=True)
    revoked_at = models.DateTimeField(_("revocado en"), null=True, blank=True)
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)

    class Meta:
        verbose_name = _("Enlace Mágico Gestoría")
        verbose_name_plural = _("Enlaces Mágicos Gestoría")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "status"]),
            models.Index(fields=["restaurant", "created_at"]),
        ]

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()

    def __str__(self) -> str:
        return f"{getattr(self, 'restaurant_id', None)} · {self.advisor_label or 'Gestoría'} [{self.status}]"


# ---------------------------------------------------------------------------
# StaffingConfig & StaffShift — Control de Horarios y Eficiencia Operativa
# ---------------------------------------------------------------------------

class StaffingConfig(models.Model):
    """
    Configuración operativa de horarios y objetivo de productividad por restaurante.
    """

    restaurant = models.OneToOneField(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="staffing_config",
        verbose_name=_("restaurante"),
    )
    opening_time = models.TimeField(_("hora de apertura"), default=datetime.time(9, 0))
    closing_time = models.TimeField(_("hora de cierre"), default=datetime.time(23, 0))
    target_sales_per_staff_hour = models.DecimalField(
        _("objetivo venta/hora por empleado (€)"),
        max_digits=10,
        decimal_places=2,
        default=Decimal("150.00"),
        validators=[MinValueValidator(Decimal("1.00"))],
    )
    hourly_sales_estimates = models.JSONField(
        _("estimaciones de venta por hora"),
        default=dict,
        blank=True,
    )
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    class Meta:
        verbose_name = _("Configuración de Turnos")
        verbose_name_plural = _("Configuraciones de Turnos")

    def __str__(self) -> str:
        return f"{self.restaurant.name} ({self.opening_time:%H:%M}-{self.closing_time:%H:%M})"


class StaffShift(models.Model):
    """
    Turno de personal asignado a un restaurante (soporta turno partido y cruce de medianoche).
    """

    class Role(models.TextChoices):
        COCINA = "COCINA", _("Cocina")
        SALA = "SALA", _("Sala")
        BARRA = "BARRA", _("Barra")
        ENCARGADO = "ENCARGADO", _("Encargado")
        DELIVERY = "DELIVERY", _("Delivery")
        OTROS = "OTROS", _("Otros")

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="staff_shifts",
        verbose_name=_("restaurante"),
    )
    staff_label = models.CharField(_("puesto / empleado"), max_length=120)
    role = models.CharField(
        _("rol"),
        max_length=20,
        choices=Role.choices,
        default=Role.SALA,
    )
    hourly_cost = models.DecimalField(
        _("coste por hora (€)"),
        max_digits=8,
        decimal_places=2,
        default=Decimal("12.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    start_time = models.TimeField(_("inicio tramo 1"))
    end_time = models.TimeField(_("fin tramo 1"))
    second_start_time = models.TimeField(_("inicio tramo 2"), null=True, blank=True)
    second_end_time = models.TimeField(_("fin tramo 2"), null=True, blank=True)
    day_of_week = models.SmallIntegerField(
        _("día de la semana"),
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(6)],
        help_text=_("None = plantilla diaria base; 0..6 = Lunes..Domingo."),
    )
    is_active = models.BooleanField(_("activo"), default=True, db_index=True)
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    class Meta:
        verbose_name = _("Turno de Personal")
        verbose_name_plural = _("Turnos de Personal")
        ordering = ["start_time", "id"]
        indexes = [
            models.Index(fields=["restaurant", "is_active"]),
            models.Index(fields=["restaurant", "day_of_week"]),
        ]

    def __str__(self) -> str:
        return f"{self.staff_label} ({self.role}) {self.start_time:%H:%M}-{self.end_time:%H:%M}"


class StaffShiftAuditLog(models.Model):
    """
    Registro de auditoría append-only inmutable para mutaciones de horarios
    aplicadas sobre `StaffShift` (optimización IA o ajustes explícitos).
    """

    class Source(models.TextChoices):
        AI_OPTIMIZATION = "AI_OPTIMIZATION", _("Optimización IA automática")
        MANUAL_EXPLICIT = "MANUAL_EXPLICIT", _("Ajuste explícito en Apply AI")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="shift_audit_logs",
        verbose_name=_("restaurante"),
    )
    shift = models.ForeignKey(
        StaffShift,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
        verbose_name=_("turno"),
    )
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="shift_audit_logs",
        verbose_name=_("modificado por"),
    )
    previous_start_time = models.TimeField(_("inicio previo"))
    previous_end_time = models.TimeField(_("fin previo"))
    new_start_time = models.TimeField(_("nuevo inicio"))
    new_end_time = models.TimeField(_("nuevo fin"))
    source = models.CharField(
        _("origen del cambio"),
        max_length=32,
        choices=Source.choices,
        default=Source.AI_OPTIMIZATION,
    )
    created_at = models.DateTimeField(_("registrado en"), auto_now_add=True)

    objects = ImmutableAuditLogManager()

    class Meta:
        verbose_name = _("Log Auditoría Turno")
        verbose_name_plural = _("Logs Auditoría Turnos")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "created_at"]),
            models.Index(fields=["shift", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "StaffShiftAuditLog es inmutable (append-only): no se permite UPDATE."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "StaffShiftAuditLog es inmutable (append-only): no se permite DELETE."
        )

    def __str__(self) -> str:
        return (
            f"[{self.source}] restaurant={getattr(self, 'restaurant_id', None)} "
            f"shift={getattr(self, 'shift_id', None)} "
            f"{self.previous_start_time:%H:%M}-{self.previous_end_time:%H:%M} -> "
            f"{self.new_start_time:%H:%M}-{self.new_end_time:%H:%M}"
        )


# ---------------------------------------------------------------------------
# FiscalConfig — Configuración Fiscal por Restaurante
# ---------------------------------------------------------------------------

class FiscalConfig(models.Model):
    """
    Parámetros fiscales configurados por el propietario del restaurante
    para el cálculo de proyección de deuda tributaria (IVA, IRPF, Seg. Social).
    """

    restaurant = models.OneToOneField(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="fiscal_config",
        verbose_name=_("restaurante"),
    )
    irpf_rate = models.DecimalField(
        _("IRPF estimado / retenido (%)"),
        max_digits=5,
        decimal_places=2,
        default=Decimal("15.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("60.00"))],
    )
    iva_rate = models.DecimalField(
        _("IVA promedio (%)"),
        max_digits=5,
        decimal_places=2,
        default=Decimal("21.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("30.00"))],
    )
    monthly_social_security = models.DecimalField(
        _("Seguridad Social mensual (€)"),
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    is_configured = models.BooleanField(
        _("configuración guardada por el propietario"),
        default=False,
    )
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    class Meta:
        verbose_name = _("Configuración Fiscal")
        verbose_name_plural = _("Configuraciones Fiscales")

    def __str__(self) -> str:
        return f"{self.restaurant.name} (IRPF {self.irpf_rate}%, IVA {self.iva_rate}%)"


# ---------------------------------------------------------------------------
# Recipe & RecipeIngredient — Escandallos y Coste Teórico de Carta
# ---------------------------------------------------------------------------

class Recipe(models.Model):
    """
    Escandallo / receta de un plato o producto de venta del restaurante.
    Permite calcular el Food Cost teórico y cruzarlo con las ventas del TPV
    para construir la Matriz BCG (Ingeniería de Menú).
    """

    if TYPE_CHECKING:
        id: int
        restaurant_id: int
        ingredients: models.Manager["RecipeIngredient"]

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="recipes",
        verbose_name=_("restaurante"),
    )
    name = models.CharField(_("nombre del plato"), max_length=255)
    category = models.CharField(_("categoría"), max_length=100, default="General")
    sale_price = models.DecimalField(
        _("precio de venta (€)"),
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    pos_product_name = models.CharField(
        _("nombre producto en TPV"),
        max_length=255,
        blank=True,
        default="",
        help_text=_("Nombre exacto en tickets TPV si difiere del nombre del escandallo."),
    )
    is_active = models.BooleanField(_("activo"), default=True, db_index=True)
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    class Meta:
        verbose_name = _("Escandallo / Receta")
        verbose_name_plural = _("Escandallos / Recetas")
        unique_together = [("restaurant", "name")]
        ordering = ["category", "name"]
        indexes = [
            models.Index(fields=["restaurant", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.sale_price} €) — {self.restaurant.name}"

    @property
    def theoretical_food_cost(self) -> Decimal:
        """Coste teórico total de la receta en Decimal (ROUND_HALF_UP)."""
        total = Decimal("0.00")
        for ingredient in self.ingredients.all():
            total += ingredient.ingredient_cost
        return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def gross_margin(self) -> Decimal:
        """Margen bruto unitario (sale_price - theoretical_food_cost)."""
        return (Decimal(str(self.sale_price)) - self.theoretical_food_cost).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    @property
    def food_cost_pct(self) -> Decimal:
        """Porcentaje de Food Cost teórico respecto al precio de venta."""
        price = Decimal(str(self.sale_price))
        if price <= Decimal("0.00"):
            return Decimal("0.00")
        return ((self.theoretical_food_cost / price) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )


class RecipeIngredient(models.Model):
    """
    Línea de ingrediente dentro de un escandallo, vinculada a `InventoryItem`.
    Modela cantidad bruta, cantidad neta y porcentaje estándar de merma (0..99%).
    """

    if TYPE_CHECKING:
        id: int
        recipe_id: int
        inventory_item_id: int

    recipe = models.ForeignKey(
        Recipe,
        on_delete=models.CASCADE,
        related_name="ingredients",
        verbose_name=_("receta"),
    )
    inventory_item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="recipe_usages",
        verbose_name=_("materia prima"),
    )
    gross_quantity = models.DecimalField(
        _("cantidad bruta"),
        max_digits=12,
        decimal_places=4,
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    net_quantity = models.DecimalField(
        _("cantidad neta"),
        max_digits=12,
        decimal_places=4,
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    waste_pct = models.DecimalField(
        _("merma estándar (%)"),
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("99.00"))],
    )
    unit = models.CharField(_("unidad"), max_length=20, default="kg")

    class Meta:
        verbose_name = _("Ingrediente de Receta")
        verbose_name_plural = _("Ingredientes de Receta")
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.inventory_item.name} ({self.gross_quantity} {self.unit}) -> {self.recipe.name}"

    def clean(self) -> None:
        super().clean()
        if (
            self.recipe_id
            and self.inventory_item_id
            and self.recipe.restaurant_id != self.inventory_item.restaurant_id
        ):
            raise ValidationError(
                _("El ítem de inventario debe pertenecer al mismo restaurante que la receta.")
            )

    def save(self, *args, **kwargs):
        if (
            self.recipe_id
            and self.inventory_item_id
            and self.recipe.restaurant_id != self.inventory_item.restaurant_id
        ):
            raise ValidationError(
                _("El ítem de inventario debe pertenecer al mismo restaurante que la receta.")
            )
        super().save(*args, **kwargs)

    @property
    def effective_gross_quantity(self) -> Decimal:
        """
        Devuelve la cantidad bruta efectiva ajustada por merma:
        `max(gross_quantity, net_quantity / (1 - waste_pct / 100))`.
        """
        waste = Decimal(str(self.waste_pct or Decimal("0.00")))
        divisor = Decimal("1.00") - (waste / Decimal("100"))
        if divisor <= Decimal("0.00"):
            divisor = Decimal("0.01")
        adjusted_from_net = Decimal(str(self.net_quantity)) / divisor
        return max(Decimal(str(self.gross_quantity)), adjusted_from_net)

    @property
    def ingredient_cost(self) -> Decimal:
        """Coste del ingrediente en Decimal sin redondeo intermedio."""
        unit_cost = (
            self.inventory_item.standard_cost
            if self.inventory_item_id and self.inventory_item.standard_cost is not None
            else Decimal("0.00")
        )
        return self.effective_gross_quantity * Decimal(str(unit_cost))


# ---------------------------------------------------------------------------
# WasteLog — Registro Diario de Mermas Reales
# ---------------------------------------------------------------------------

class WasteLog(models.Model):
    """
    Registro de mermas reales de materias primas asociadas a un restaurante.
    Al crearse mediante el servicio/API, actualiza atómicamente `total_waste`
    y descuenta `current_stock` en el `InventoryItem` correspondiente.
    """

    class Reason(models.TextChoices):
        SPOILAGE = "SPOILAGE", _("Caducidad / Deterioro")
        PREP_ERROR = "PREP_ERROR", _("Error de preparación")
        OVERPRODUCTION = "OVERPRODUCTION", _("Sobreproducción")
        DAMAGED = "DAMAGED", _("Producto dañado")
        OTHER = "OTHER", _("Otro")

    if TYPE_CHECKING:
        id: int
        restaurant_id: int
        inventory_item_id: int

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="waste_logs",
        verbose_name=_("restaurante"),
    )
    inventory_item = models.ForeignKey(
        InventoryItem,
        on_delete=models.CASCADE,
        related_name="waste_logs",
        verbose_name=_("ítem de inventario"),
    )
    logged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="waste_logs",
        verbose_name=_("registrado por"),
    )
    date = models.DateField(_("fecha"), default=datetime.date.today)
    quantity = models.DecimalField(
        _("cantidad"),
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    reason = models.CharField(
        _("motivo"),
        max_length=20,
        choices=Reason.choices,
        default=Reason.SPOILAGE,
    )
    notes = models.TextField(_("notas"), blank=True, default="")
    estimated_cost = models.DecimalField(
        _("coste estimado (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)

    class Meta:
        verbose_name = _("Registro de Merma")
        verbose_name_plural = _("Registros de Mermas")
        ordering = ["-date", "-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "date"]),
        ]

    def __str__(self) -> str:
        return f"Merma {self.inventory_item.name}: {self.quantity} ({self.reason}) [{self.date}]"

    def clean(self) -> None:
        super().clean()
        if (
            self.restaurant_id
            and self.inventory_item_id
            and self.restaurant_id != self.inventory_item.restaurant_id
        ):
            raise ValidationError(
                _("El ítem de inventario debe pertenecer al mismo restaurante.")
            )

    def save(self, *args, **kwargs):
        if (
            self.restaurant_id
            and self.inventory_item_id
            and self.restaurant_id != self.inventory_item.restaurant_id
        ):
            raise ValidationError(
                _("El ítem de inventario debe pertenecer al mismo restaurante.")
            )
        unit_cost = (
            self.inventory_item.standard_cost
            if self.inventory_item_id and self.inventory_item.standard_cost is not None
            else Decimal("0.00")
        )
        self.estimated_cost = (
            Decimal(str(self.quantity)) * Decimal(str(unit_cost))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# ManualZClose & ManualCashBalance — Operativa Manual Lean (Beta Fundadores)
# Explícitamente marcados is_fiscal_auditable=False (deslinde Anti-HERMES)
# ---------------------------------------------------------------------------

class ManualZClose(models.Model):
    """
    Registro diario manual de Cierre Z (efectivo, tarjeta, transferencia y gastos).
    Mantiene aislamiento estricto por `restaurant` y deslinde Anti-HERMES
    (`is_fiscal_auditable=False`, `source='MANUAL'`) respecto a datos verificados por TPV.
    """

    if TYPE_CHECKING:
        id: int
        restaurant_id: int

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="manual_z_closes",
        verbose_name=_("restaurante"),
    )
    logged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manual_z_closes",
        verbose_name=_("registrado por"),
    )
    close_date = models.DateField(_("fecha de cierre"), default=datetime.date.today, db_index=True)
    cash_amount = models.DecimalField(
        _("efectivo (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    card_amount = models.DecimalField(
        _("tarjeta (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    transfer_amount = models.DecimalField(
        _("transferencia (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    other_expenses = models.DecimalField(
        _("gastos de caja (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    total_sales = models.DecimalField(
        _("ventas totales declaradas (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    notes = models.TextField(_("notas"), blank=True, default="")
    source = models.CharField(_("origen"), max_length=20, default="MANUAL", editable=False)
    is_fiscal_auditable = models.BooleanField(
        _("auditable fiscalmente"),
        default=False,
        editable=False,
        help_text=_("Deslinde Anti-HERMES: los cierres Z manuales no sustituyen al SIF/TPV fiscal."),
    )
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)
    updated_at = models.DateTimeField(_("actualizado en"), auto_now=True)

    class Meta:
        verbose_name = _("Cierre Z Manual")
        verbose_name_plural = _("Cierres Z Manuales")
        ordering = ["-close_date", "-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "close_date"]),
        ]

    def __str__(self) -> str:
        return f"Cierre Z Manual {self.close_date} ({self.total_sales}€)"

    def save(self, *args, **kwargs):
        cash = Decimal(str(self.cash_amount or Decimal("0.00")))
        card = Decimal(str(self.card_amount or Decimal("0.00")))
        transfer = Decimal(str(self.transfer_amount or Decimal("0.00")))
        self.total_sales = (cash + card + transfer).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        self.source = "MANUAL"
        self.is_fiscal_auditable = False
        super().save(*args, **kwargs)


class ManualCashBalance(models.Model):
    """
    Instantánea manual de tesorería declarada (efectivo, banco y otros).
    Separada de `BankTransaction` y `MonthlyFinancialBaseline`, marcada con
    `source='MANUAL'` e `is_fiscal_auditable=False`.
    """

    if TYPE_CHECKING:
        id: int
        restaurant_id: int

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="manual_cash_balances",
        verbose_name=_("restaurante"),
    )
    logged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manual_cash_balances",
        verbose_name=_("registrado por"),
    )
    recorded_at = models.DateTimeField(_("fecha de registro"), default=timezone.now, db_index=True)
    cash_balance = models.DecimalField(
        _("saldo efectivo (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    bank_balance = models.DecimalField(
        _("saldo banco (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    crypto_balance = models.DecimalField(
        _("saldo cripto/otros (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    total_balance = models.DecimalField(
        _("saldo total (€)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    notes = models.TextField(_("notas"), blank=True, default="")
    source = models.CharField(_("origen"), max_length=20, default="MANUAL", editable=False)
    is_fiscal_auditable = models.BooleanField(
        _("auditable fiscalmente"),
        default=False,
        editable=False,
        help_text=_("Deslinde Anti-HERMES: los saldos manuales no son extracto bancario PSD2."),
    )
    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)

    class Meta:
        verbose_name = _("Saldo Manual")
        verbose_name_plural = _("Saldos Manuales")
        ordering = ["-recorded_at", "-created_at"]
        indexes = [
            models.Index(fields=["restaurant", "recorded_at"]),
        ]

    def __str__(self) -> str:
        return f"Saldo Manual {self.total_balance}€ ({self.recorded_at:%Y-%m-%d})"

    def save(self, *args, **kwargs):
        cash = Decimal(str(self.cash_balance or Decimal("0.00")))
        bank = Decimal(str(self.bank_balance or Decimal("0.00")))
        crypto = Decimal(str(self.crypto_balance or Decimal("0.00")))
        self.total_balance = (cash + bank + crypto).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        self.source = "MANUAL"
        self.is_fiscal_auditable = False
        super().save(*args, **kwargs)





