"""
billing/models.py
-----------------
Modelos de la cuota Fair Use (Ticket 2.2).

CONTEXTO
--------
`Restaurant.current_invoice_count` existía desde el primer día y **nunca se
incrementó ni una sola vez**: un contador desnormalizado sin escritor no tiene
quien lo mantenga y nadie detecta que miente.

Estos modelos son la fuente de verdad que faltaba. La diferencia de fondo con
un contador es que un libro de filas se puede **auditar**: permite responder
"¿qué facturas consumieron la cuota de este cliente?" con una consulta, en
lugar de con una creencia.
"""

from __future__ import annotations

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class ProcessingUsage(models.Model):
    """Una fila por factura admitida a procesamiento OCR. Fuente de verdad.

    DECISIONES QUE NO SON OBVIAS
    ----------------------------
    1. **La identidad de la factura viaja copiada** (`invoice_uuid`), no solo
       como clave foránea. Si el libro colgara de la factura con un CASCADE,
       borrar una factura devolvería su cuota y el límite sería trivialmente
       eludible: subir → borrar → subir. Con `on_delete=SET_NULL` + `uuid`
       único, borrar la factura **no** devuelve la cuota, y volver a subirla
       cuenta como un procesamiento nuevo (que lo es).

    2. **`period` se congela en la reserva**, no se deriva de `created_at`.
       Una tarea que empieza a las 23:59:58 del día 31 y reintenta a las
       00:00:01 no debe mudarse de mes: el trabajo se aceptó en el mes anterior.

    3. **`is_billable=False` no borra la fila.** Una devolución deja rastro
       (motivo, fecha y versión de la política). Sin ese rastro, "¿por qué este
       cliente tiene 480 si subió 500?" no tendría respuesta.
    """

    class Kind(models.TextChoices):
        INVOICE_OCR = "invoice_ocr", _("Factura procesada por OCR")

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="processing_usage",
        verbose_name=_("restaurante"),
    )

    period = models.CharField(
        _("periodo"),
        max_length=7,
        db_index=True,
        help_text=_("Mes natural en formato 'YYYY-MM', en la zona horaria local."),
    )
    kind = models.CharField(
        _("tipo de consumo"),
        max_length=32,
        choices=Kind.choices,
        default=Kind.INVOICE_OCR,
    )

    # --- Identidad (sobrevive al borrado de la factura) ---
    invoice_uuid = models.UUIDField(
        _("UUID de la factura"),
        unique=True,
        help_text=_(
            "Copia del identificador de la factura. Es la garantía de idempotencia: "
            "un reintento de Celery no puede consumir dos unidades."
        ),
    )
    invoice = models.ForeignKey(
        "finance.Invoice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="usage_entries",
        verbose_name=_("factura"),
        help_text=_("Vacío si la factura se borró. El consumo se conserva."),
    )

    # --- Devolución de la cuota ---
    is_billable = models.BooleanField(
        _("computa en la cuota"),
        default=True,
        help_text=_("False cuando el fallo fue nuestro y la unidad se devolvió."),
    )
    refunded_reason = models.CharField(
        _("motivo de la devolución"), max_length=64, blank=True, default=""
    )
    refund_policy_version = models.CharField(
        _("versión de la política de devolución"), max_length=16, blank=True, default=""
    )
    refunded_at = models.DateTimeField(_("devuelto en"), null=True, blank=True)

    created_at = models.DateTimeField(_("reservado en"), auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("Consumo de Procesamiento")
        verbose_name_plural = _("Consumos de Procesamiento")
        ordering = ["-created_at"]
        indexes = [
            # Índice que sirve a la consulta caliente: "¿cuánto lleva usado este
            # tenant en este mes?" y al desglose auditable por cliente.
            models.Index(
                fields=["restaurant", "period", "is_billable"],
                name="billing_usage_quota_idx",
            ),
        ]

    def __str__(self) -> str:
        estado = "computa" if self.is_billable else f"devuelto:{self.refunded_reason}"
        rest_id = self.restaurant.id if self.restaurant else "no-tenant"
        return f"{rest_id} · {self.period} · {self.kind} · {estado}"

    def refund(self, reason: str, policy_version: str = "") -> bool:
        """Devuelve la unidad de cuota. Idempotente: devolver dos veces no hace daño."""
        if not self.is_billable:
            return False
        self.is_billable = False
        self.refunded_reason = (reason or "")[:64]
        self.refund_policy_version = (policy_version or "")[:16]
        self.refunded_at = timezone.now()
        self.save(
            update_fields=[
                "is_billable",
                "refunded_reason",
                "refund_policy_version",
                "refunded_at",
            ]
        )
        return True


class QuotaNudge(models.Model):
    """Aviso de cuota ya emitido, para no repetirlo.

    Sin esta tabla, cada petición por encima del umbral generaría un aviso: el
    cliente que sube 40 facturas bloqueadas recibiría 40 correos, y el equipo
    comercial 40 oportunidades de venta del mismo cliente. La restricción de
    unicidad `(restaurante, periodo, umbral)` convierte el nudge en un evento
    de una sola vez por mes y umbral.

    En el Tramo A los avisos se **registran** pero no se **entregan**
    (`delivered_*` queda en False): primero se mide, después se avisa.
    """

    class Threshold(models.TextChoices):
        WARNING = "warning", _("Aviso preventivo (cerca del límite)")
        EXHAUSTED = "exhausted", _("Cuota agotada")

    restaurant = models.ForeignKey(
        "users.Restaurant",
        on_delete=models.CASCADE,
        related_name="quota_nudges",
        verbose_name=_("restaurante"),
    )
    period = models.CharField(_("periodo"), max_length=7)
    threshold = models.CharField(_("umbral"), max_length=16, choices=Threshold.choices)

    # --- Contexto del momento del aviso (para el email y para el panel) ---
    used_at_trigger = models.PositiveIntegerField(_("consumo al dispararse"), default=0)
    limit_at_trigger = models.PositiveIntegerField(
        _("límite al dispararse"), null=True, blank=True
    )

    # --- Entrega (Tramo C) ---
    delivered_to_customer = models.BooleanField(_("entregado al cliente"), default=False)
    delivered_to_team = models.BooleanField(_("entregado al equipo"), default=False)

    created_at = models.DateTimeField(_("creado en"), auto_now_add=True)

    class Meta:
        verbose_name = _("Aviso de Cuota")
        verbose_name_plural = _("Avisos de Cuota")
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["restaurant", "period", "threshold"],
                name="billing_nudge_unique",
            )
        ]

    def __str__(self) -> str:
        rest_id = self.restaurant.id if self.restaurant else "no-tenant"
        return f"{rest_id} · {self.period} · {self.threshold}"
