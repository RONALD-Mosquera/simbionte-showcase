"""
finance/services/baseline_service.py
------------------------------------
Motor financiero, contable y de Nudges Día 1 para la Carga Manual Histórica (3M).

Responsabilidades:
  - Cálculo dinámico de ventana de 3 meses calendario cerrados (Europe/Madrid).
  - Validación Anti-PII (rechazo estricto de datos personales de empleados/bancos).
  - Reglas de coherencia contable (Hard Blocks y Soft Warnings).
  - Estimación Rápida (Camino B - 60s) con ratios sectoriales hostelería España.
  - Generación idempotente de los 4 Nudges Día 1 en `finance.Alert`.
  - Actualización de `ai_core.DashboardSnapshot` sin contaminar `Invoice` ni `ProcessingUsage`.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from django.utils import timezone
from rest_framework.exceptions import ValidationError as DRFValidationError

from finance.models import Alert, MonthlyFinancialBaseline

BASELINE_ALERT_MARKER = "[BASELINE_3M]"

SPANISH_MONTH_NAMES: dict[int, str] = {
    1: "Enero",
    2: "Febrero",
    3: "Marzo",
    4: "Abril",
    5: "Mayo",
    6: "Junio",
    7: "Julio",
    8: "Agosto",
    9: "Septiembre",
    10: "Octubre",
    11: "Noviembre",
    12: "Diciembre",
}

SPANISH_MONTH_SHORT: dict[int, str] = {
    1: "Ene",
    2: "Feb",
    3: "Mar",
    4: "Abr",
    5: "May",
    6: "Jun",
    7: "Jul",
    8: "Ago",
    9: "Sep",
    10: "Oct",
    11: "Nov",
    12: "Dic",
}

ECONOMIC_NON_NEGATIVE_FIELDS: tuple[str, ...] = (
    # Bloque 1: Ingresos
    "total_sales",
    "sales_sala",
    "sales_delivery",
    "sales_other",
    "iva_repercutido",
    # Bloque 2: COGS (excepto inventory_variation)
    "fb_purchases",
    "food_purchases",
    "beverage_purchases",
    "estimated_waste",
    # Bloque 3: Personal
    "labor_gross_salaries",
    "labor_kitchen_cost",
    "labor_sala_cost",
    "labor_management_cost",
    "labor_social_security",
    "labor_other_costs",
    # Bloque 4: OPEX
    "fixed_rent_costs",
    "electricity_cost",
    "gas_water_cost",
    "tpv_delivery_commissions",
    "advisory_software_cost",
    "insurance_maintenance_cost",
    "other_fixed_costs",
    # Bloque 5: Impuestos AEAT
    "tax_obligations",
    "tax_mod_303",
    "tax_mod_111",
    "tax_mod_115",
    "tax_mod_130_202",
    # Bloque 6: Tesorería / Operativa
    "loan_debt_payments",
    "closing_bank_balance",
)

ALL_ECONOMIC_DECIMAL_FIELDS: tuple[str, ...] = ECONOMIC_NON_NEGATIVE_FIELDS + ("inventory_variation",)

PII_FORBIDDEN_KEYS: frozenset[str] = frozenset(
    {
        "employee_name",
        "nombre_empleado",
        "nombreempleado",
        "empleado",
        "dni",
        "nie",
        "nif_empleado",
        "nifempleado",
        "naf",
        "num_ss",
        "numero_ss",
        "iban",
        "cuenta_bancaria",
        "email",
        "correo",
        "telefono",
        "phone",
        "movil",
        "whatsapp",
    }
)


MAX_DECIMAL_ABS = Decimal("9999999999.99")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _to_decimal(val: Any) -> Decimal | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        parsed = val if isinstance(val, Decimal) else Decimal(str(val).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not parsed.is_finite() or abs(parsed) > MAX_DECIMAL_ABS:
        return None
    return _q2(parsed)


def _d0(val: Any) -> Decimal:
    parsed = _to_decimal(val)
    return parsed if parsed is not None else Decimal("0.00")


# ---------------------------------------------------------------------------
# Ventana dinámica de 3 meses calendario cerrados (Europe/Madrid)
# ---------------------------------------------------------------------------

def get_target_three_months(reference_date: date | None = None) -> list[dict[str, Any]]:
    """
    Devuelve los últimos 3 meses calendario cerrados en zona local (Europe/Madrid),
    ordenados cronológicamente [M-3, M-2, M-1].

    Ejemplo: reference_date = 2026-11-12 -> Ago 2026 (M-3), Sep 2026 (M-2), Oct 2026 (M-1).
    """
    ref = reference_date or timezone.localdate()
    year = ref.year
    month = ref.month

    months_desc: list[tuple[int, int]] = []
    for _ in range(3):
        month -= 1
        if month == 0:
            month = 12
            year -= 1
        months_desc.append((year, month))

    months_asc = list(reversed(months_desc))
    slots = ("M-3", "M-2", "M-1")

    result: list[dict[str, Any]] = []
    for slot, (y, m) in zip(slots, months_asc, strict=True):
        result.append(
            {
                "slot": slot,
                "period_year": y,
                "period_month": m,
                "period_key": f"{y}-{m:02d}",
                "label": f"{SPANISH_MONTH_NAMES[m]} {y}",
                "short_label": f"{SPANISH_MONTH_SHORT[m]} {y}",
            }
        )
    return result


# ---------------------------------------------------------------------------
# Anti-PII & Hard Blocks
# ---------------------------------------------------------------------------

def _normalize_key(raw_key: str) -> str:
    return (
        raw_key.strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("/", "_")
    )


def validate_no_pii_payload(payload: Any, depth: int = 0, max_depth: int = 16) -> None:
    """
    Rechaza recursivamente cualquier clave PII (nombres de empleados, DNI, NIE, NAF,
    IBAN, email, teléfono) en payloads JSON o diccionarios de carga histórica,
    limitando la profundidad máxima de recursión (Anti-DoS).
    """
    if depth > max_depth:
        raise DRFValidationError(
            {
                "code": "max_depth_exceeded",
                "detail": "Profundidad máxima de JSON excedida.",
            }
        )
    if isinstance(payload, dict):
        for key, value in payload.items():
            norm = _normalize_key(str(key))
            if norm in PII_FORBIDDEN_KEYS:
                raise DRFValidationError(
                    {
                        "code": "pii_forbidden",
                        "detail": (
                            f"El campo '{key}' contiene o solicita datos personales (PII) "
                            "prohibidos en el módulo de carga financiera agregada."
                        ),
                    }
                )
            validate_no_pii_payload(value, depth=depth + 1, max_depth=max_depth)
    elif isinstance(payload, list):
        for item in payload:
            validate_no_pii_payload(item, depth=depth + 1, max_depth=max_depth)


def validate_hard_blocks(
    month_dict: Any,
    *,
    target_months: list[dict[str, Any]] | None = None,
    confirm: bool = False,
) -> list[str]:
    """
    Valida reglas bloqueantes antes de guardar/confirmar un mes.
    Devuelve una lista de mensajes de error (vacía si es válido).
    """
    if not isinstance(month_dict, dict):
        return ["Cada elemento de 'months' debe ser un objeto JSON válido."]

    errors: list[str] = []
    target_months = target_months or get_target_three_months()
    allowed_periods = {(m["period_year"], m["period_month"]) for m in target_months}

    p_year = month_dict.get("period_year")
    p_month = month_dict.get("period_month")
    if p_year is None or p_month is None or isinstance(p_year, bool) or isinstance(p_month, bool):
        errors.append("El periodo (period_year, period_month) debe ser numérico válido.")
        return errors
    try:
        period_tuple = (int(p_year), int(p_month))
    except (TypeError, ValueError):
        errors.append("El periodo (period_year, period_month) debe ser numérico válido.")
        return errors

    if period_tuple not in allowed_periods:
        errors.append(
            f"El periodo {period_tuple[0]}-{period_tuple[1]:02d} está fuera de la ventana "
            "permitida de los últimos 3 meses cerrados."
        )

    opening_days = month_dict.get("opening_days", 26)
    if isinstance(opening_days, bool):
        errors.append("opening_days debe ser un entero entre 1 y 31.")
    else:
        try:
            od_val = opening_days if opening_days is not None else 26
            if isinstance(od_val, float) and not od_val.is_integer():
                raise ValueError("float no entero")
            od_int = int(od_val)
            if isinstance(od_val, str) and str(od_int) != od_val.strip():
                raise ValueError("str no entero")
            if od_int < 1 or od_int > 31:
                errors.append("opening_days debe estar entre 1 y 31.")
        except (TypeError, ValueError):
            errors.append("opening_days debe ser un entero entre 1 y 31.")

    for field in ECONOMIC_NON_NEGATIVE_FIELDS:
        raw_val = month_dict.get(field)
        if raw_val is None or raw_val == "":
            continue
        dec_val = _to_decimal(raw_val)
        if dec_val is None:
            errors.append(
                f"El campo '{field}' no tiene un importe numérico finito válido (rango 0.00 – {MAX_DECIMAL_ABS})."
            )
        elif dec_val < Decimal("0.00"):
            errors.append(f"El campo '{field}' no puede ser negativo ({dec_val}).")

    inv_var = month_dict.get("inventory_variation")
    if inv_var is not None and inv_var != "" and _to_decimal(inv_var) is None:
        errors.append(
            f"El campo 'inventory_variation' no tiene un importe numérico finito válido "
            f"(rango -{MAX_DECIMAL_ABS} – {MAX_DECIMAL_ABS})."
        )

    if confirm:
        total_sales = _to_decimal(month_dict.get("total_sales"))
        if total_sales is None or total_sales <= Decimal("0.00"):
            errors.append(
                f"Las ventas netas totales (total_sales) deben ser mayores a 0 para confirmar "
                f"el periodo {period_tuple[0]}-{period_tuple[1]:02d}."
            )

    return errors


# ---------------------------------------------------------------------------
# Soft Warnings contables (alertan sin bloquear)
# ---------------------------------------------------------------------------

def _extract_value(obj: Any, field: str) -> Decimal | None:
    if isinstance(obj, dict):
        return _to_decimal(obj.get(field))
    return _to_decimal(getattr(obj, field, None))


def _compute_row_ratios(row: Any) -> dict[str, Decimal]:
    sales = _d0(_extract_value(row, "total_sales"))
    fb_direct = _extract_value(row, "fb_purchases")
    food = _d0(_extract_value(row, "food_purchases"))
    bev = _d0(_extract_value(row, "beverage_purchases"))
    fb_purchases = fb_direct if fb_direct is not None else (food + bev)

    inv_var = _d0(_extract_value(row, "inventory_variation"))
    effective_cogs = max(Decimal("0.00"), fb_purchases + inv_var)

    gross_direct = _extract_value(row, "labor_gross_salaries")
    gross = (
        gross_direct
        if gross_direct is not None
        else (
            _d0(_extract_value(row, "labor_kitchen_cost"))
            + _d0(_extract_value(row, "labor_sala_cost"))
            + _d0(_extract_value(row, "labor_management_cost"))
        )
    )
    ss_cost = _extract_value(row, "labor_social_security")
    other_labor = _d0(_extract_value(row, "labor_other_costs"))
    total_labor = gross + (ss_cost if ss_cost is not None else Decimal("0.00")) + other_labor

    opex = (
        _d0(_extract_value(row, "fixed_rent_costs"))
        + _d0(_extract_value(row, "electricity_cost"))
        + _d0(_extract_value(row, "gas_water_cost"))
        + _d0(_extract_value(row, "tpv_delivery_commissions"))
        + _d0(_extract_value(row, "advisory_software_cost"))
        + _d0(_extract_value(row, "insurance_maintenance_cost"))
        + _d0(_extract_value(row, "other_fixed_costs"))
    )

    tax_direct = _extract_value(row, "tax_obligations")
    total_taxes = (
        tax_direct
        if tax_direct is not None
        else (
            _d0(_extract_value(row, "tax_mod_303"))
            + _d0(_extract_value(row, "tax_mod_111"))
            + _d0(_extract_value(row, "tax_mod_115"))
            + _d0(_extract_value(row, "tax_mod_130_202"))
        )
    )

    if sales > Decimal("0.00"):
        food_pct = _q2((effective_cogs / sales) * Decimal("100"))
        labor_pct = _q2((total_labor / sales) * Decimal("100"))
        prime_pct = _q2(((effective_cogs + total_labor) / sales) * Decimal("100"))
        gross_margin_pct = _q2(((sales - effective_cogs) / sales) * Decimal("100"))
    else:
        food_pct = Decimal("0.00")
        labor_pct = Decimal("0.00")
        prime_pct = Decimal("0.00")
        gross_margin_pct = Decimal("0.00")

    return {
        "sales": sales,
        "fb_purchases": fb_purchases,
        "effective_cogs": effective_cogs,
        "gross_salaries": gross,
        "total_labor": total_labor,
        "total_opex": opex,
        "total_taxes": total_taxes,
        "food_cost_ratio": food_pct,
        "labor_cost_ratio": labor_pct,
        "prime_cost_ratio": prime_pct,
        "gross_margin_pct": gross_margin_pct,
    }


def compute_soft_warnings(month_dict: dict[str, Any] | MonthlyFinancialBaseline) -> list[dict[str, Any]]:
    """
    Evalúa reglas de coherencia contable no bloqueantes para un mes.
    """
    warnings: list[dict[str, Any]] = []
    ratios = _compute_row_ratios(month_dict)

    p_year = month_dict.get("period_year") if isinstance(month_dict, dict) else month_dict.period_year
    p_month = month_dict.get("period_month") if isinstance(month_dict, dict) else month_dict.period_month
    period_key = f"{p_year}-{int(p_month):02d}" if p_year and p_month else ""

    sales = ratios["sales"]
    gross = ratios["gross_salaries"]
    ss_cost = _extract_value(month_dict, "labor_social_security")
    iva_rep = _extract_value(month_dict, "iva_repercutido")
    rent = _d0(_extract_value(month_dict, "fixed_rent_costs"))
    mod_115 = _d0(_extract_value(month_dict, "tax_mod_115"))
    waste = _extract_value(month_dict, "estimated_waste")

    # 1. SS Empresa / Salarios Brutos fuera de 26% - 38%
    if gross > Decimal("0.00") and ss_cost is not None:
        ss_ratio = (ss_cost / gross) * Decimal("100")
        if ss_ratio < Decimal("26.00") or ss_ratio > Decimal("38.00"):
            warnings.append(
                {
                    "code": "SS_RATIO_OUT_OF_RANGE",
                    "field": "labor_social_security",
                    "period": period_key,
                    "severity": "warning",
                    "message": (
                        f"La Seguridad Social empresa representa un {ss_ratio:.1f}% de los salarios brutos "
                        "(rango habitual España: 26%–38%). Verifica si introdujiste salario neto en lugar de bruto."
                    ),
                }
            )

    # 2. IVA Repercutido / Ventas Netas fuera de 8% - 12%
    if sales > Decimal("0.00") and iva_rep is not None and iva_rep > Decimal("0.00"):
        iva_ratio = (iva_rep / sales) * Decimal("100")
        if iva_ratio < Decimal("8.00") or iva_ratio > Decimal("12.00"):
            warnings.append(
                {
                    "code": "IVA_RATIO_OUT_OF_RANGE",
                    "field": "iva_repercutido",
                    "period": period_key,
                    "severity": "warning",
                    "message": (
                        f"El IVA repercutido supone un {iva_ratio:.1f}% sobre ventas netas "
                        "(rango esperado en hostelería: 8%–12%). Revisa si las ventas ya incluían IVA."
                    ),
                }
            )

    # 3. Food Cost % < 18% o > 50%
    if sales > Decimal("0.00") and ratios["effective_cogs"] > Decimal("0.00"):
        fc = ratios["food_cost_ratio"]
        if fc < Decimal("18.00") or fc > Decimal("50.00"):
            warnings.append(
                {
                    "code": "FOOD_COST_ANOMALY",
                    "field": "fb_purchases",
                    "period": period_key,
                    "severity": "warning",
                    "message": (
                        f"Tu Food Cost es del {fc:.1f}% (fuera del rango usual 18%–50%). "
                        "Comprueba si faltan facturas de compra o existe sobrecoste/merma."
                    ),
                }
            )

    # 4. Prime Cost % > 75%
    if sales > Decimal("0.00") and ratios["prime_cost_ratio"] > Decimal("75.00"):
        warnings.append(
            {
                "code": "PRIME_COST_HIGH",
                "field": "prime_cost_ratio",
                "period": period_key,
                "severity": "warning",
                "message": (
                    f"Prime Cost en {ratios['prime_cost_ratio']:.1f}% (>75%). "
                    "Nivel crítico de rentabilidad operativa: revisa materia prima y turnos."
                ),
            }
        )

    # 5. Modelo 115 / Alquiler Base distinto de 19% ± 1%
    if rent > Decimal("0.00") and mod_115 > Decimal("0.00"):
        ret_ratio = (mod_115 / rent) * Decimal("100")
        if ret_ratio < Decimal("18.00") or ret_ratio > Decimal("20.00"):
            warnings.append(
                {
                    "code": "MOD_115_RENT_MISMATCH",
                    "field": "tax_mod_115",
                    "period": period_key,
                    "severity": "warning",
                    "message": (
                        f"El Modelo 115 equivale al {ret_ratio:.1f}% del alquiler base "
                        "(la retención estándar en España es del 19% ± 1%)."
                    ),
                }
            )

    # 6. Merma estimada == 0 o None
    if (sales > Decimal("0.00") or ratios["fb_purchases"] > Decimal("0.00")) and (
        waste is None or waste == Decimal("0.00")
    ):
        est_35 = _q2(ratios["fb_purchases"] * Decimal("0.035"))
        warnings.append(
            {
                "code": "WASTE_ZERO_ESTIMATE",
                "field": "estimated_waste",
                "period": period_key,
                "severity": "info",
                "message": (
                    f"No has declarado merma (0 €). El estándar oculto en hostelería ronda el 3,5% "
                    f"de tus compras F&B (~{est_35:.2f} €/mes)."
                ),
            }
        )

    return warnings


# ---------------------------------------------------------------------------
# Camino B — Estimación Rápida (60s)
# ---------------------------------------------------------------------------

def generate_quick_estimate_draft(
    restaurant: Any,
    avg_monthly_sales: Decimal | float | int | str,
    staff_count: int,
    reference_date: date | None = None,
) -> list[dict[str, Any]]:
    """
    Genera un borrador editable de 3 meses basado en ratios estándar de hostelería España
    sin confirmarlo automáticamente.
    """
    sales = _to_decimal(avg_monthly_sales)
    if sales is None or sales <= Decimal("0.00"):
        raise DRFValidationError({"avg_monthly_sales": "La facturación media mensual debe ser mayor a 0."})
    if staff_count < 0:
        raise DRFValidationError({"staff_count": "El tamaño de equipo no puede ser negativo."})

    sales = _q2(sales)
    iva_rep = _q2(sales * Decimal("0.10"))
    fb_purchases = _q2(sales * Decimal("0.30"))
    est_waste = _q2(fb_purchases * Decimal("0.035"))

    if staff_count > 0:
        gross_salaries = _q2(Decimal(staff_count) * Decimal("1650.00"))
    else:
        gross_salaries = Decimal("0.00")
    ss_empresa = _q2(gross_salaries * Decimal("0.31"))

    rent = _q2(sales * Decimal("0.10"))
    electricity = _q2(sales * Decimal("0.035"))
    gas_water = _q2(sales * Decimal("0.015"))
    other_fixed = _q2(sales * Decimal("0.03"))

    target_months = get_target_three_months(reference_date)
    drafts: list[dict[str, Any]] = []
    for meta in target_months:
        drafts.append(
            {
                "period_year": meta["period_year"],
                "period_month": meta["period_month"],
                "status": MonthlyFinancialBaseline.Status.DRAFT,
                "source": MonthlyFinancialBaseline.Source.QUICK_ESTIMATE,
                "currency": "EUR",
                "opening_days": 26,
                "total_sales": str(sales),
                "iva_repercutido": str(iva_rep),
                "fb_purchases": str(fb_purchases),
                "estimated_waste": str(est_waste),
                "labor_gross_salaries": str(gross_salaries),
                "labor_social_security": str(ss_empresa),
                "fixed_rent_costs": str(rent),
                "electricity_cost": str(electricity),
                "gas_water_cost": str(gas_water),
                "other_fixed_costs": str(other_fixed),
            }
        )
    return drafts


# ---------------------------------------------------------------------------
# Resumen agregado 3M y Nudges Día 1
# ---------------------------------------------------------------------------

def _calc_aeat_weekly_reserve(baselines: list[MonthlyFinancialBaseline]) -> Decimal:
    if not baselines:
        return Decimal("0.00")
    monthly_tax_estimates: list[Decimal] = []
    for b in baselines:
        declared_taxes = b.total_taxes_cost
        if declared_taxes > Decimal("0.00"):
            monthly_tax_estimates.append(declared_taxes)
        else:
            iva_rep = b._d(b.iva_repercutido)
            if iva_rep <= Decimal("0.00") and b._d(b.total_sales) > Decimal("0.00"):
                iva_rep = b._d(b.total_sales) * Decimal("0.10")
            est_deductible_iva = b.effective_fb_purchases * Decimal("0.10")
            net_vat = max(Decimal("0.00"), iva_rep - est_deductible_iva)
            monthly_tax_estimates.append(net_vat)

    avg_monthly_tax = sum(monthly_tax_estimates, Decimal("0.00")) / Decimal(len(monthly_tax_estimates))
    return _q2(avg_monthly_tax / Decimal("4.33"))


def compute_3m_summary(baselines: list[MonthlyFinancialBaseline]) -> dict[str, Any]:
    """Calcula KPIs consolidados de la ventana 3M a partir de baselines ORM."""
    if not baselines:
        return {
            "months_count": 0,
            "confirmed_count": 0,
            "total_sales_3m": 0.0,
            "avg_monthly_sales": 0.0,
            "sales_trend_pct": 0.0,
            "food_cost_ratio": 0.0,
            "labor_cost_ratio": 0.0,
            "prime_cost_ratio": 0.0,
            "gross_margin_pct": 0.0,
            "break_even_monthly": 0.0,
            "break_even_daily": 0.0,
            "aeat_weekly_reserve": 0.0,
            "monthly_leak_vs_60_pct": 0.0,
        }

    ordered = sorted(baselines, key=lambda b: (b.period_year, b.period_month))
    count = Decimal(len(ordered))

    total_sales = sum((b._d(b.total_sales) for b in ordered), Decimal("0.00"))
    total_cogs = sum((b.effective_cogs for b in ordered), Decimal("0.00"))
    total_labor = sum((b.total_labor_cost for b in ordered), Decimal("0.00"))
    total_opex = sum((b.total_opex_cost for b in ordered), Decimal("0.00"))
    avg_days = sum((Decimal(b.opening_days or 26) for b in ordered), Decimal("0.00")) / count

    avg_sales = _q2(total_sales / count)
    if total_sales > Decimal("0.00"):
        food_pct = _q2((total_cogs / total_sales) * Decimal("100"))
        labor_pct = _q2((total_labor / total_sales) * Decimal("100"))
        prime_pct = _q2(((total_cogs + total_labor) / total_sales) * Decimal("100"))
        gross_margin = _q2(((total_sales - total_cogs) / total_sales) * Decimal("100"))
        contrib_ratio = Decimal("1.00") - (total_cogs / total_sales)
        if contrib_ratio > Decimal("0.00"):
            avg_structural = (total_labor + total_opex) / count
            be_monthly = _q2(avg_structural / contrib_ratio)
            be_daily = _q2(be_monthly / avg_days) if avg_days > Decimal("0") else Decimal("0.00")
        else:
            be_monthly = Decimal("0.00")
            be_daily = Decimal("0.00")
    else:
        food_pct = Decimal("0.00")
        labor_pct = Decimal("0.00")
        prime_pct = Decimal("0.00")
        gross_margin = Decimal("0.00")
        be_monthly = Decimal("0.00")
        be_daily = Decimal("0.00")

    sales_trend_pct = Decimal("0.00")
    if len(ordered) >= 2:
        first_s = ordered[0]._d(ordered[0].total_sales)
        last_s = ordered[-1]._d(ordered[-1].total_sales)
        if first_s > Decimal("0.00"):
            sales_trend_pct = _q2(((last_s - first_s) / first_s) * Decimal("100"))

    leak_vs_60 = Decimal("0.00")
    if avg_sales > Decimal("0.00") and prime_pct > Decimal("60.00"):
        leak_vs_60 = _q2(avg_sales * ((prime_pct - Decimal("60.00")) / Decimal("100")))

    aeat_weekly = _calc_aeat_weekly_reserve(ordered)

    return {
        "months_count": len(ordered),
        "confirmed_count": sum(1 for b in ordered if b.status == MonthlyFinancialBaseline.Status.CONFIRMED),
        "total_sales_3m": float(_q2(total_sales)),
        "avg_monthly_sales": float(avg_sales),
        "sales_trend_pct": float(sales_trend_pct),
        "food_cost_ratio": float(food_pct),
        "labor_cost_ratio": float(labor_pct),
        "prime_cost_ratio": float(prime_pct),
        "gross_margin_pct": float(gross_margin),
        "break_even_monthly": float(be_monthly),
        "break_even_daily": float(be_daily),
        "aeat_weekly_reserve": float(aeat_weekly),
        "monthly_leak_vs_60_pct": float(leak_vs_60),
    }


def _upsert_baseline_alert(
    *,
    restaurant,
    alert_type: str,
    should_trigger: bool,
    severity: str,
    title: str,
    description: str,
    action_suggestion: str,
) -> Alert | None:
    """
    Crea, actualiza o descarta de forma idempotente la alerta marcada con `[BASELINE_3M]`
    para evitar duplicados al re-confirmar o recalcular.
    """
    existing = (
        Alert.objects.filter(
            restaurant=restaurant,
            type=alert_type,
            is_dismissed=False,
            description__contains=BASELINE_ALERT_MARKER,
        )
        .order_by("-created_at")
        .first()
    )

    if not should_trigger:
        if existing is not None:
            existing.is_dismissed = True
            existing.dismissed_at = timezone.now()
            existing.save(update_fields=["is_dismissed", "dismissed_at"])
        return None

    tagged_desc = description if BASELINE_ALERT_MARKER in description else f"{description} {BASELINE_ALERT_MARKER}"

    if existing is not None:
        existing.severity = severity
        existing.title = title
        existing.description = tagged_desc
        existing.action_suggestion = action_suggestion
        existing.save(update_fields=["severity", "title", "description", "action_suggestion"])
        return existing

    return Alert.objects.create(
        restaurant=restaurant,
        type=alert_type,
        severity=severity,
        title=title,
        description=tagged_desc,
        action_suggestion=action_suggestion,
    )


def generate_initial_nudges(
    restaurant,
    confirmed_baselines: list[MonthlyFinancialBaseline] | None = None,
) -> list[Alert]:
    """
    Genera o actualiza de forma idempotente los 4 Nudges Día 1 en `finance.Alert`:
      1. Prime Cost en peligro (>65% HIGH / >72% CRITICAL)
      2. Déficit sobre Break-even diario (media diaria M-1 < break_even_daily)
      3. Reserva semanal Hucha AEAT
      4. Fuga por merma oculta (merma == 0 o > 8% sobre compras F&B)
    """
    if confirmed_baselines is None:
        confirmed_baselines = list(
            MonthlyFinancialBaseline.objects.filter(
                restaurant=restaurant,
                status=MonthlyFinancialBaseline.Status.CONFIRMED,
                is_deleted=False,
            ).order_by("period_year", "period_month")
        )
    else:
        confirmed_baselines = sorted(
            [b for b in confirmed_baselines if not b.is_deleted and b.status == MonthlyFinancialBaseline.Status.CONFIRMED],
            key=lambda b: (b.period_year, b.period_month),
        )

    if not confirmed_baselines:
        return []

    summary = compute_3m_summary(confirmed_baselines)
    prime_pct = Decimal(str(summary["prime_cost_ratio"]))
    avg_sales = Decimal(str(summary["avg_monthly_sales"]))
    leak_eur = Decimal(str(summary["monthly_leak_vs_60_pct"]))

    emitted: list[Alert] = []

    # 1. Prime Cost en peligro
    trigger_prime = prime_pct > Decimal("65.00")
    prime_sev = Alert.Severity.CRITICAL if prime_pct > Decimal("72.00") else Alert.Severity.HIGH
    a1 = _upsert_baseline_alert(
        restaurant=restaurant,
        alert_type=Alert.AlertType.PRIME_COST_HIGH,
        should_trigger=trigger_prime,
        severity=prime_sev,
        title=f"Prime Cost en {prime_pct:.1f}% (objetivo < 60%)",
        description=(
            f"Tu Prime Cost medio de los últimos {len(confirmed_baselines)} meses es del {prime_pct:.1f}%, "
            f"superando el umbral saludable (60–65%). Estás perdiendo aprox. {leak_eur:.2f} €/mes en margen."
        ),
        action_suggestion=(
            f"Audita esta semana tus 5 compras F&B principales y cuadrantes de turno para recuperar "
            f"hasta {leak_eur:.2f} €/mes y bajar el Prime Cost por debajo del 65%."
        ),
    )
    if a1:
        emitted.append(a1)

    # 2. Déficit sobre Break-even diario (M-1)
    latest = confirmed_baselines[-1]
    m1_days = Decimal(str(latest.opening_days or 26))
    m1_sales = latest._d(latest.total_sales)
    m1_daily_avg = _q2(m1_sales / m1_days) if m1_days > 0 else Decimal("0.00")
    m1_be_daily = latest.break_even_daily
    trigger_be = m1_be_daily > Decimal("0.00") and m1_daily_avg < m1_be_daily
    deficit_daily = _q2(m1_be_daily - m1_daily_avg) if trigger_be else Decimal("0.00")
    deficit_sev = (
        Alert.Severity.CRITICAL
        if (m1_be_daily > Decimal("0.00") and (deficit_daily / m1_be_daily) > Decimal("0.20"))
        else Alert.Severity.HIGH
    )
    a2 = _upsert_baseline_alert(
        restaurant=restaurant,
        alert_type=Alert.AlertType.BREAK_EVEN_DEFICIT,
        should_trigger=trigger_be,
        severity=deficit_sev,
        title=f"Déficit diario de {deficit_daily:.2f} €/día sobre Break-even",
        description=(
            f"En {SPANISH_MONTH_NAMES[latest.period_month]} facturaste {m1_daily_avg:.2f} €/día de media, "
            f"por debajo de tu punto de equilibrio diario ({m1_be_daily:.2f} €/día)."
        ),
        action_suggestion=(
            f"Necesitas incrementar ventas en {deficit_daily:.2f} €/día o recortar costes fijos "
            f"para cubrir estructura sin quemar caja."
        ),
    )
    if a2:
        emitted.append(a2)

    # 3. Reserva semanal Hucha AEAT
    aeat_weekly = Decimal(str(summary["aeat_weekly_reserve"]))
    trigger_aeat = aeat_weekly > Decimal("0.00")
    a3 = _upsert_baseline_alert(
        restaurant=restaurant,
        alert_type=Alert.AlertType.AEAT_TAX_RESERVE,
        should_trigger=trigger_aeat,
        severity=Alert.Severity.MEDIUM,
        title=f"Reserva semanal Hucha AEAT: {aeat_weekly:.2f} €/semana",
        description=(
            f"Según tus datos declarados, debes apartar {aeat_weekly:.2f} € cada semana en tu "
            "Hucha AEAT para llegar al día 20 del trimestre sin tensiones de tesorería."
        ),
        action_suggestion=(
            f"Programa una transferencia automática de {aeat_weekly:.2f} € cada lunes a una cuenta "
            "apartada para liquidaciones AEAT (Mod. 303/111/115)."
        ),
    )
    if a3:
        emitted.append(a3)

    # 4. Fuga por merma oculta (merma == 0 o > 8% sobre compras)
    total_purchases = sum((b.effective_fb_purchases for b in confirmed_baselines), Decimal("0.00"))
    total_waste = sum((b._d(b.estimated_waste) for b in confirmed_baselines), Decimal("0.00"))
    waste_pct = (
        _q2((total_waste / total_purchases) * Decimal("100"))
        if total_purchases > Decimal("0.00")
        else Decimal("0.00")
    )
    is_zero_waste = total_waste == Decimal("0.00") and (total_purchases > Decimal("0.00") or avg_sales > Decimal("0.00"))
    is_excess_waste = total_purchases > Decimal("0.00") and waste_pct > Decimal("8.00")
    trigger_waste = is_zero_waste or is_excess_waste

    if is_excess_waste:
        waste_title = f"Merma crítica del {waste_pct:.1f}% sobre compras F&B"
        waste_desc = (
            f"Has declarado {total_waste:.2f} € de merma sobre {total_purchases:.2f} € en compras "
            f"({waste_pct:.1f}%, umbral recomendado 3–6%)."
        )
        waste_action = "Implanta registro diario de descartes por turno y ajusta pedidos perecederos."
        waste_sev = Alert.Severity.HIGH
    else:
        est_hidden = _q2((total_purchases / Decimal(len(confirmed_baselines))) * Decimal("0.035")) if total_purchases > 0 else Decimal("0.00")
        waste_title = "Fuga por merma oculta sin medir (0 € declarado)"
        waste_desc = (
            f"Declaraste 0 € en merma. En hostelería española la merma no medida ronda el 3,5% "
            f"(~{est_hidden:.2f} €/mes de fuga invisible en compras)."
        )
        waste_action = "Empieza a pesar mermas de cocina y barra durante 7 días para aflorar margen."
        waste_sev = Alert.Severity.MEDIUM

    a4 = _upsert_baseline_alert(
        restaurant=restaurant,
        alert_type=Alert.AlertType.MERMA_RISK,
        should_trigger=trigger_waste,
        severity=waste_sev,
        title=waste_title,
        description=waste_desc,
        action_suggestion=waste_action,
    )
    if a4:
        emitted.append(a4)

    return emitted


def recalculate_dashboard_snapshot(
    restaurant,
    confirmed_baselines: list[MonthlyFinancialBaseline] | None = None,
):
    """
    Actualiza `ai_core.DashboardSnapshot` con el mes más reciente confirmado del baseline.
    No modifica `Invoice` ni `ProcessingUsage`.
    """
    from ai_core.models import DashboardSnapshot

    if confirmed_baselines is None:
        confirmed_baselines = list(
            MonthlyFinancialBaseline.objects.filter(
                restaurant=restaurant,
                status=MonthlyFinancialBaseline.Status.CONFIRMED,
                is_deleted=False,
            ).order_by("period_year", "period_month")
        )
    if not confirmed_baselines:
        return None

    latest = sorted(confirmed_baselines, key=lambda b: (b.period_year, b.period_month))[-1]
    sales = latest._d(latest.total_sales)
    cogs = latest.effective_cogs
    labor = latest.total_labor_cost
    gross_margin_eur = _q2(sales - cogs)
    active_alerts = Alert.objects.filter(restaurant=restaurant, is_dismissed=False).count()

    snapshot, _ = DashboardSnapshot.objects.update_or_create(
        restaurant=restaurant,
        period_year=latest.period_year,
        period_month=latest.period_month,
        defaults={
            "total_revenue": sales,
            "total_cost_of_goods": cogs,
            "total_labor_cost": labor,
            "food_cost_ratio": float(latest.food_cost_ratio),
            "labor_cost_ratio": float(latest.labor_cost_ratio),
            "gross_margin": gross_margin_eur,
            "active_alerts_count": active_alerts,
            "is_stale": False,
        },
    )
    return snapshot
