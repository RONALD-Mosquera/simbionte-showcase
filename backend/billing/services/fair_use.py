"""
billing/services/fair_use.py
----------------------------
Motor de Fair Use: mide, decide y —solo si se le pide— bloquea.

FILOSOFÍA DEL MÓDULO
--------------------
Este módulo nace en modo `off`. No porque falte implementación, sino porque
**nadie sabe todavía cuántos clientes reales superan las 500 facturas al mes**:
el contador anterior nunca contó nada, así que no hay ni un dato. Bloquear sin
observar es bloquear a ciegas.

    off     → reserva y mide. Cero impacto visible para el cliente.
    warn    → además registra "habría bloqueado a este tenant" en el log.
    enforce → bloquea la ingesta OCR al agotarse la cuota.

QUÉ SIGNIFICA "RESERVAR"
------------------------
La unidad de cuota se toma **al aceptar** la factura, dentro de la misma
transacción que la crea. La alternativa (consumir cuando el OCR termina) tiene
un fallo fatal: N subidas simultáneas comprueban el límite a la vez, todas lo
ven disponible y todas pasan. Es la carrera clásica de comprobar-y-actuar.

La reserva es idempotente por construcción: `invoice_uuid` es único en base de
datos, así que un reintento de Celery (hasta 3 intentos configurados) no puede
consumir dos unidades. La garantía la da el motor de base de datos, no una
comprobación en Python que podría ejecutarse dos veces.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.db import transaction

from billing.exceptions import QuotaExceeded
from billing.models import ProcessingUsage, QuotaNudge
from billing.periods import current_period, resets_at
from billing.services.refund_policy import (
    REFUND_POLICY_VERSION,
    canonical_error_code,
    is_classified,
    should_refund,
)

logger = logging.getLogger("billing.fair_use")

# --- Modos de aplicación -----------------------------------------------------
MODE_OFF = "off"
MODE_WARN = "warn"
MODE_ENFORCE = "enforce"
VALID_MODES = frozenset({MODE_OFF, MODE_WARN, MODE_ENFORCE})

DEFAULT_CTA_URL = "https://app.simbionte.net/pricing?intent=enterprise"


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------

def get_enforcement_mode(restaurant: Any = None) -> str:
    """Modo activo, leído de `settings.FAIR_USE_ENFORCEMENT`.

    Durante el trial (`PRO_TRIAL`), la aplicación es obligatoriamente `enforce`
    (hard block al documento #31) con independencia del modo global.

    Ante un valor irreconocible se cae a `off` y se grita en el log. El sesgo
    es deliberado: un error de tecleo en una variable de entorno **no** debe
    bloquear la ingesta de un cliente que está pagando. Un fallo de
    configuración debe costar dinero, no clientes.
    """
    if restaurant is not None and resolve_plan(restaurant) in ("PRO_TRIAL", "BETA_FOUNDER"):
        return MODE_ENFORCE
    raw = str(getattr(settings, "FAIR_USE_ENFORCEMENT", MODE_OFF) or MODE_OFF)
    mode = raw.strip().lower()
    if mode not in VALID_MODES:
        logger.error(
            "[FairUse] FAIR_USE_ENFORCEMENT=%r no reconocido. Se aplica 'off' "
            "(medir sin bloquear). Valores válidos: %s.",
            raw, ", ".join(sorted(VALID_MODES)),
        )
        return MODE_OFF
    return mode


def plan_limits(plan: str) -> dict[str, Any]:
    """Límites del plan, con el plan por defecto como red de seguridad."""
    configured = getattr(settings, "PLAN_LIMITS", {}) or {}
    fallback_plan = getattr(settings, "FAIR_USE_DEFAULT_PLAN", "PRO")
    return (
        configured.get(plan)
        or configured.get(fallback_plan)
        or {"max_locals": 1, "max_invoices_per_month": None}
    )


def resolve_plan(restaurant: Any) -> str:
    """Plan efectivo del tenant.

    Se apoya en `is_pro` (que es el booleano que realmente gobierna el acceso a
    la app) y no solo en `subscription_plan`, porque hay restaurantes creados
    desde el panel interno con `is_pro=True` y `subscription_plan="FREE"`: su
    plan real es PRO, no importa lo que diga el campo de texto.
    """
    owner = getattr(restaurant, "owner", None)
    if owner is not None:
        from users.models import CustomUser

        if getattr(owner, "role", None) == CustomUser.Role.ADMIN_SIMBIONTE:
            return "ENTERPRISE"  # el equipo interno nunca se autolimita
        if getattr(owner, "subscription_status", None) == CustomUser.SubscriptionStatus.ON_TRIAL:
            return "PRO_TRIAL"
        if getattr(owner, "subscription_status", None) == CustomUser.SubscriptionStatus.BETA_FOUNDER:
            return "BETA_FOUNDER"
        declared = str(getattr(owner, "subscription_plan", "") or "").strip().upper()
        if declared == "ENTERPRISE":
            return "ENTERPRISE"
    if getattr(restaurant, "is_pro", False):
        return "PRO"
    return "FREE"


def invoice_limit_for(restaurant: Any) -> int | None:
    """Facturas/mes permitidas. `None` = sin techo."""
    plan = resolve_plan(restaurant)
    if plan == "BETA_FOUNDER":
        owner = getattr(restaurant, "owner", None)
        custom_limit = getattr(owner, "beta_monthly_invoice_limit", None) if owner is not None else None
        if custom_limit is not None:
            return int(custom_limit)
    return plan_limits(plan).get("max_invoices_per_month")


def locals_limit_for(restaurant: Any) -> int | None:
    return plan_limits(resolve_plan(restaurant)).get("max_locals")


def locals_used_for(restaurant: Any) -> int:
    from users.models import Restaurant

    owner_id = getattr(restaurant, "owner_id", None)
    if not owner_id:
        return 1
    return Restaurant.objects.filter(owner_id=owner_id).count()


# ---------------------------------------------------------------------------
# Medición
# ---------------------------------------------------------------------------

def used_invoices(restaurant: Any, period: str | None = None) -> int:
    """Unidades consumidas en el periodo. Cuenta el libro, no una proyección.

    La aplicación del límite lee **siempre** esta función. `current_invoice_count`
    es solo un espejo para pintar listas: si divergiera, no podría bloquear a
    nadie por error.
    """
    return ProcessingUsage.objects.filter(
        restaurant_id=restaurant.pk,
        period=period or current_period(),
        is_billable=True,
    ).count()


def upgrade_offer(reason: str = "invoice_quota") -> dict[str, str]:
    """Oferta de upsell que acompaña a todo bloqueo. El bloqueo vende o es un fallo."""
    cta_url = getattr(settings, "FAIR_USE_ENTERPRISE_CTA_URL", "") or DEFAULT_CTA_URL
    reasons = {
        "invoice_quota": "Gestionas más facturas de las que cubre tu plan.",
        "single_cif": "Gestionas más de un local.",
    }
    return {
        "target_plan": "ENTERPRISE",
        "cta_label": "Hablar con ventas",
        "cta_url": cta_url,
        "reason": reasons.get(reason, reasons["invoice_quota"]),
    }


@dataclass(frozen=True)
class QuotaStatus:
    """Fotografía del consumo de un tenant en un periodo."""

    plan: str
    period: str
    used: int
    limit: int | None
    mode: str
    locals_used: int = 1
    locals_limit: int | None = 1
    warning_ratio: float = 0.8
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def remaining(self) -> int | None:
        if self.limit is None:
            return None
        return max(0, self.limit - self.used)

    @property
    def percent(self) -> float:
        if not self.limit:
            return 100.0 if self.limit == 0 else 0.0
        return round(min(self.used / self.limit, 1.0) * 100, 2)

    @property
    def is_exhausted(self) -> bool:
        return self.limit is not None and self.used >= self.limit

    @property
    def is_warning(self) -> bool:
        if not self.limit or self.limit <= 0:
            return False
        return self.used >= math.ceil(self.limit * self.warning_ratio)

    @property
    def resets_at(self):
        return resets_at(self.period)

    def as_dict(self) -> dict[str, Any]:
        """Contrato público. Es lo que consume el frontend, no la BD."""
        return {
            "plan": self.plan,
            "period": self.period,
            "used": self.used,
            "limit": self.limit,
            "remaining": self.remaining,
            "percent": self.percent,
            "is_exhausted": self.is_exhausted,
            "is_warning": self.is_warning,
            "enforcement": self.mode,
            "resets_at": self.resets_at.isoformat(),
            "locals": {"used": self.locals_used, "limit": self.locals_limit},
            "upgrade_offer": upgrade_offer(),
        }


def get_quota_status(restaurant: Any, period: str | None = None) -> QuotaStatus:
    """Estado de cuota del tenant. Una sola consulta de conteo."""
    period = period or current_period()
    return QuotaStatus(
        plan=resolve_plan(restaurant),
        period=period,
        used=used_invoices(restaurant, period),
        limit=invoice_limit_for(restaurant),
        mode=get_enforcement_mode(restaurant),
        locals_used=locals_used_for(restaurant),
        locals_limit=locals_limit_for(restaurant),
        warning_ratio=float(getattr(settings, "FAIR_USE_WARNING_RATIO", 0.8)),
    )


def _warning_ratio() -> float:
    return float(getattr(settings, "FAIR_USE_WARNING_RATIO", 0.8))


def _cheap_status(restaurant: Any, period: str, used: int, mode: str) -> QuotaStatus:
    """Estado mínimo para el camino caliente: sin consultas adicionales.

    `get_quota_status` cuenta los locales del propietario, lo que en una subida
    de factura es una consulta que no aporta nada a la decisión. Aquí se
    construye con los datos que ya están en memoria.
    """
    return QuotaStatus(
        plan=resolve_plan(restaurant),
        period=period,
        used=used,
        limit=invoice_limit_for(restaurant),
        mode=mode,
        warning_ratio=_warning_ratio(),
    )


# ---------------------------------------------------------------------------
# Proyección (espejo para listados; nunca decide)
# ---------------------------------------------------------------------------

def _sync_projection(restaurant: Any, period: str, count: int | None = None) -> None:
    """Delegado en `billing.services.projection` (ver ahí la regla asimétrica)."""
    from billing.services.projection import sync_projection

    sync_projection(restaurant, period, count)


# ---------------------------------------------------------------------------
# Reserva (el camino caliente)
# ---------------------------------------------------------------------------

def _record_threshold_nudges(
    restaurant: Any,
    period: str,
    used: int,
    limit: int | None,
    warning_ratio: float,
) -> list[str]:
    """Registra (una sola vez por periodo y umbral) los avisos alcanzados.

    Idempotente por restricción de unicidad: dos peticiones simultáneas que
    crucen el umbral no generan dos avisos, porque la segunda choca contra la
    restricción y se ignora.

    Se registran los dos umbrales de forma independiente para poder auditar el
    embudo completo: cuántos clientes fueron avisados antes de ser bloqueados.
    Un plan sin cuota (límite 0) no genera aviso preventivo: sería ruido puro.
    """
    if limit is None:
        return []

    thresholds: list[str] = []
    if limit > 0 and used >= math.ceil(limit * warning_ratio):
        thresholds.append(QuotaNudge.Threshold.WARNING)
    if used >= limit:
        thresholds.append(QuotaNudge.Threshold.EXHAUSTED)

    fired: list[str] = []
    for threshold in thresholds:
        _, created = QuotaNudge.objects.get_or_create(
            restaurant_id=restaurant.pk,
            period=period,
            threshold=threshold,
            defaults={"used_at_trigger": used, "limit_at_trigger": limit},
        )
        if created:
            fired.append(threshold)
    return fired


def record_exhausted_nudge(restaurant: Any, period: str | None = None) -> list[str]:
    """
    Registra de forma idempotente el aviso de cuota agotada fuera de una transacción
    revertida por `QuotaExceeded` (para ser invocado tras el rollback en vistas).
    """
    resolved_period = period or current_period()
    used = used_invoices(restaurant, resolved_period)
    limit = invoice_limit_for(restaurant)
    if limit is None or used < limit:
        return []
    return _record_threshold_nudges(
        restaurant,
        resolved_period,
        used,
        limit,
        _warning_ratio(),
    )


@transaction.atomic
def reserve_invoice_processing(invoice: Any, mode: str | None = None) -> tuple[ProcessingUsage, bool]:
    """Reserva una unidad de cuota para la factura. Idempotente y atómica.

    Devuelve `(entrada, creada)`. Si la factura ya tenía entrada, la devuelve
    sin consumir de nuevo.

    Si el tenant está por encima del límite y el modo es `enforce`, lanza
    `QuotaExceeded`. Como el llamante está dentro de una transacción, la
    excepción revierte también la creación de la factura: un rechazo no deja
    rastro a medias.
    """
    from users.models import Restaurant

    period = current_period()

    # Serializa por tenant: dos subidas simultáneas del mismo restaurante se
    # atienden en orden, así que la segunda ve el consumo que dejó la primera.
    # En backends sin SELECT ... FOR UPDATE (SQLite) es un no-op y la garantía
    # la da el único sobre invoice_uuid.
    restaurant = Restaurant.objects.select_for_update().get(pk=invoice.restaurant_id)
    mode = mode or get_enforcement_mode(restaurant)

    existing = ProcessingUsage.objects.filter(invoice_uuid=invoice.pk).first()
    if existing is not None:
        logger.debug(
            "[FairUse] Reserva ya existente para factura %s (idempotencia).", invoice.pk
        )
        return existing, False

    used = used_invoices(restaurant, period)
    limit = invoice_limit_for(restaurant)
    ratio = _warning_ratio()

    if limit is not None and used >= limit:
        fired = _record_threshold_nudges(restaurant, period, used, limit, ratio)
        if fired:
            logger.warning(
                "[FairUse] Umbral(es) alcanzado(s) sin consumo nuevo: %s (tenant=%s, %s/%s).",
                ", ".join(fired), restaurant.pk, used, limit,
            )
        if mode == MODE_ENFORCE:
            logger.warning(
                "[FairUse] BLOQUEO: tenant=%s (%s) en %s/%s facturas del plan %s.",
                restaurant.pk, restaurant.name, used, limit, resolve_plan(restaurant),
            )
            raise QuotaExceeded(_exceeded_payload(_cheap_status(restaurant, period, used, mode)))
        if mode == MODE_WARN:
            logger.warning(
                "[FairUse] MODO WARN (no bloquea): el tenant=%s (%s) ya está en "
                "%s/%s facturas del plan %s. Con FAIR_USE_ENFORCEMENT=enforce "
                "esta subida se habría rechazado.",
                restaurant.pk, restaurant.name, used, limit, resolve_plan(restaurant),
            )

    entry = ProcessingUsage.objects.create(
        restaurant_id=restaurant.pk,
        period=period,
        kind=ProcessingUsage.Kind.INVOICE_OCR,
        invoice_uuid=invoice.pk,
        invoice=invoice,
    )
    _sync_projection(restaurant, period, count=used + 1)

    fired = _record_threshold_nudges(restaurant, period, used + 1, limit, ratio)
    if fired:
        logger.info(
            "[FairUse] Aviso(s) de cuota registrado(s) para tenant=%s: %s (%s/%s).",
            restaurant.pk, ", ".join(fired), used + 1, limit,
        )
    return entry, True


def _exceeded_payload(status: QuotaStatus) -> dict[str, Any]:
    """Payload único del bloqueo: lo comparten el motor y la respuesta HTTP."""
    reset = status.resets_at
    return {
        "code": "fair_use_exceeded",
        "detail": (
            f"Has alcanzado el límite de {status.limit} facturas de tu plan "
            f"{status.plan}. El procesamiento se reanuda el {reset:%d/%m/%Y}."
        ),
        "usage": {
            "used": status.used,
            "limit": status.limit,
            "period": status.period,
            "resets_at": reset.isoformat(),
        },
        "upgrade": upgrade_offer("invoice_quota"),
    }


# ---------------------------------------------------------------------------
# Devolución
# ---------------------------------------------------------------------------

@transaction.atomic
def refund_invoice_processing(invoice: Any, raw_error: str | None, force: bool = False) -> bool:
    """Devuelve la cuota si el fallo fue nuestro. Ver `refund_policy`.

    `force=True` se usa cuando el llamante ya sabe que no hubo trabajo real
    (p. ej. el motor corrió en modo simulación) y no hay código de error que
    clasificar.
    """
    code = canonical_error_code(raw_error)
    if not force and not should_refund(raw_error):
        if not is_classified(raw_error):
            logger.error(
                "[FairUse] Código de error no clasificado (%r) en la factura %s: "
                "NO se devuelve cuota. Añádelo a billing/services/refund_policy.py.",
                raw_error, invoice.pk,
            )
        return False

    entry = (
        ProcessingUsage.objects.select_for_update()
        .filter(invoice_uuid=invoice.pk, is_billable=True)
        .first()
    )
    if entry is None:
        return False

    if entry.refund("simulated" if force else code, REFUND_POLICY_VERSION):
        _sync_projection(entry.restaurant, entry.period)
        logger.info(
            "[FairUse] Cuota devuelta a tenant=%s por '%s' (factura=%s, periodo=%s).",
            entry.restaurant.id if entry.restaurant else "no-tenant", entry.refunded_reason, invoice.pk, entry.period,
        )
        return True
    return False
