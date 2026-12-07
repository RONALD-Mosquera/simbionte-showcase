"""
finance/services/fiscal_service.py
----------------------------------
Servicio puro para cálculos fiscales reales y multi-tenant (Anti-HERMES estricto).

Solo utiliza fuentes verificadas del restaurante:
  - Ventas TPV (`POSSaleRecord` y `POSReceipt` unificados via `UnifiedPOSQueryService`)
  - Facturas de proveedor procesadas (`Invoice`, status=PROCESSED)
  - Costes laborales reales (`LaborCost`)
  - Parámetros fiscales del propietario (`FiscalConfig`)

NUNCA consume `MonthlyFinancialBaseline` (`is_fiscal_auditable=False`).
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Literal, TypedDict
from zoneinfo import ZoneInfo

from django.db.models import Count, Q, Sum
from django.utils import timezone

from finance.models import Alert, FiscalConfig, Invoice, LaborCost
from pos_integrations.services import UnifiedPOSQueryService
from users.models import Restaurant

_MADRID_TZ = ZoneInfo("Europe/Madrid")
_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100.00")

DEFAULT_IRPF_RATE = Decimal("15.00")
DEFAULT_IVA_RATE = Decimal("21.00")
DEFAULT_MONTHLY_SS = Decimal("0.00")


class FiscalConfigDict(TypedDict):
    irpf_rate: float
    iva_rate: float
    monthly_social_security: float
    is_configured: bool


class FiscalPeriodProjectionDict(TypedDict):
    total_deuda: float
    iva_cobrado: float
    iva_pagado: float
    iva_neto: float
    irpf: float
    seg_social: float
    ventas_netas: float
    gastos_deducibles: float
    has_data: bool
    invoice_count: int
    pos_count: int
    labor_count: int


class FiscalProjectionDict(TypedDict):
    config: FiscalConfigDict
    month: FiscalPeriodProjectionDict
    quarter: FiscalPeriodProjectionDict


def _empty_period_projection() -> FiscalPeriodProjectionDict:
    return {
        "total_deuda": 0.0,
        "iva_cobrado": 0.0,
        "iva_pagado": 0.0,
        "iva_neto": 0.0,
        "irpf": 0.0,
        "seg_social": 0.0,
        "ventas_netas": 0.0,
        "gastos_deducibles": 0.0,
        "has_data": False,
        "invoice_count": 0,
        "pos_count": 0,
        "labor_count": 0,
    }


def _period_bounds(
    today: datetime.date,
    period: Literal["month", "quarter"],
) -> tuple[datetime.date, datetime.date, datetime.datetime, datetime.datetime]:
    if period == "month":
        start_date = today.replace(day=1)
    else:
        quarter_start_month = ((today.month - 1) // 3) * 3 + 1
        start_date = datetime.date(today.year, quarter_start_month, 1)

    start_dt = datetime.datetime.combine(start_date, datetime.time.min, tzinfo=_MADRID_TZ)
    end_dt = datetime.datetime.combine(today, datetime.time.max, tzinfo=_MADRID_TZ)
    return start_date, today, start_dt, end_dt


def _calculate_period_projection(
    restaurant: Restaurant,
    fiscal_cfg: FiscalConfig | None,
    irpf_rate: Decimal,
    monthly_ss: Decimal,
    today: datetime.date,
    period: Literal["month", "quarter"],
) -> FiscalPeriodProjectionDict:
    start_date, end_date, start_dt, end_dt = _period_bounds(today, period)

    # 1. Ventas TPV reales unificadas (POSSaleRecord + POSReceipt sin doble conteo)
    pos_summary = UnifiedPOSQueryService.get_sales_summary(
        restaurant,
        start_dt=start_dt,
        end_dt=end_dt,
    )
    pos_count = int(pos_summary.get("ticket_count") or 0)
    pos_gross = Decimal(pos_summary.get("gross_total") or _ZERO)
    iva_cobrado = Decimal(pos_summary.get("tax_total") or _ZERO)
    ventas_netas = max(_ZERO, Decimal(pos_summary.get("net_total") or (pos_gross - iva_cobrado)))

    # 2. Facturas soportadas verificadas (solo status=PROCESSED, excluyendo MISMATCH)
    invoices_qs = (
        Invoice.objects.filter(
            restaurant=restaurant,
            status=Invoice.Status.PROCESSED,
        )
        .exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)
        .filter(
            Q(date__isnull=False, date__gte=start_date, date__lte=end_date)
            | Q(date__isnull=True, created_at__gte=start_dt, created_at__lte=end_dt)
        )
    )
    invoice_count = 0
    iva_pagado = _ZERO
    gastos_facturas_neto = _ZERO
    for inv in invoices_qs.only(
        "subtotal_amount", "tax_amount", "total_amount", "document_type", "is_merged"
    ):
        invoice_count += 1
        tax_val = inv.tax_amount if inv.tax_amount is not None else _ZERO
        if inv.document_type == Invoice.DocumentType.INVOICE:
            iva_pagado += tax_val
        if inv.subtotal_amount is not None:
            gastos_facturas_neto += max(_ZERO, inv.subtotal_amount)
        else:
            total_val = inv.total_amount if inv.total_amount is not None else _ZERO
            gastos_facturas_neto += max(_ZERO, total_val - tax_val)

    # 3. Costes laborales reales solapados en el periodo
    labor_agg = LaborCost.objects.filter(
        restaurant=restaurant,
        period_start__lte=end_date,
        period_end__gte=start_date,
    ).aggregate(
        labor_count=Count("id"),
        gross_sum=Sum("gross_salary"),
        other_sum=Sum("other_costs"),
        ss_sum=Sum("social_security_cost"),
    )
    labor_count = int(labor_agg.get("labor_count") or 0)
    labor_salary_total = Decimal(labor_agg.get("gross_sum") or _ZERO) + Decimal(
        labor_agg.get("other_sum") or _ZERO
    )
    labor_ss_total = Decimal(labor_agg.get("ss_sum") or _ZERO)

    has_activity = pos_count > 0 or invoice_count > 0 or labor_count > 0
    has_custom_ss = (
        fiscal_cfg is not None
        and fiscal_cfg.is_configured
        and fiscal_cfg.monthly_social_security > _ZERO
    )
    if not (has_activity or has_custom_ss):
        return _empty_period_projection()

    iva_neto = round(float(iva_cobrado - iva_pagado), 2)
    iva_a_ingresar = max(0.0, iva_neto)

    gastos_deducibles_dec = gastos_facturas_neto + labor_salary_total + labor_ss_total
    base_imponible = max(_ZERO, ventas_netas - gastos_deducibles_dec)
    irpf_amount = round(float(base_imponible * (irpf_rate / _HUNDRED)), 2)

    if labor_ss_total > _ZERO:
        seg_social_amount = round(float(labor_ss_total), 2)
    elif has_custom_ss:
        multiplier = Decimal(3 if period == "quarter" else 1)
        seg_social_amount = round(float(monthly_ss * multiplier), 2)
    else:
        seg_social_amount = 0.0

    total_deuda = round(iva_a_ingresar + irpf_amount + seg_social_amount, 2)

    return {
        "total_deuda": total_deuda,
        "iva_cobrado": round(float(iva_cobrado), 2),
        "iva_pagado": round(float(iva_pagado), 2),
        "iva_neto": iva_neto,
        "irpf": irpf_amount,
        "seg_social": seg_social_amount,
        "ventas_netas": round(float(ventas_netas), 2),
        "gastos_deducibles": round(float(gastos_deducibles_dec), 2),
        "has_data": True,
        "invoice_count": invoice_count,
        "pos_count": pos_count,
        "labor_count": labor_count,
    }


def compute_fiscal_health_score(
    restaurant: Restaurant,
    *,
    total_balance: float | Decimal | None = None,
) -> int:
    """
    Fuente única de verdad para el score de salud fiscal Anti-HERMES (0..100).
    Penaliza por alertas abiertas (CRITICAL -15, HIGH -8, MEDIUM -3) y saldo negativo (-10).
    """
    counts = Alert.objects.filter(restaurant=restaurant, is_dismissed=False).aggregate(
        critical_count=Count("id", filter=Q(severity=Alert.Severity.CRITICAL)),
        high_count=Count("id", filter=Q(severity=Alert.Severity.HIGH)),
        medium_count=Count("id", filter=Q(severity=Alert.Severity.MEDIUM)),
    )
    critical_count = counts.get("critical_count") or 0
    high_count = counts.get("high_count") or 0
    medium_count = counts.get("medium_count") or 0

    penalty = (critical_count * 15) + (high_count * 8) + (medium_count * 3)
    if total_balance is not None and Decimal(str(total_balance)) < _ZERO:
        penalty += 10
    return max(0, min(100, 100 - penalty))


def build_fiscal_projection(restaurant: Restaurant) -> FiscalProjectionDict:
    """
    Construye la proyección fiscal completa (configuración + mes + trimestre)
    para un restaurante usando exclusivamente datos reales verificados.
    """
    fiscal_cfg = FiscalConfig.objects.filter(restaurant=restaurant).first()
    irpf_rate = fiscal_cfg.irpf_rate if fiscal_cfg else DEFAULT_IRPF_RATE
    iva_rate = fiscal_cfg.iva_rate if fiscal_cfg else DEFAULT_IVA_RATE
    monthly_ss = fiscal_cfg.monthly_social_security if fiscal_cfg else DEFAULT_MONTHLY_SS
    is_configured = fiscal_cfg.is_configured if fiscal_cfg else False

    today = timezone.localtime(timezone.now(), _MADRID_TZ).date()

    return {
        "config": {
            "irpf_rate": float(irpf_rate),
            "iva_rate": float(iva_rate),
            "monthly_social_security": float(monthly_ss),
            "is_configured": is_configured,
        },
        "month": _calculate_period_projection(
            restaurant=restaurant,
            fiscal_cfg=fiscal_cfg,
            irpf_rate=irpf_rate,
            monthly_ss=monthly_ss,
            today=today,
            period="month",
        ),
        "quarter": _calculate_period_projection(
            restaurant=restaurant,
            fiscal_cfg=fiscal_cfg,
            irpf_rate=irpf_rate,
            monthly_ss=monthly_ss,
            today=today,
            period="quarter",
        ),
    }
