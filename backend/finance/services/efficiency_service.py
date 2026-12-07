"""
finance/services/efficiency_service.py
--------------------------------------
Motor de cálculo real de Eficiencia Operativa, Smart Staffing e ingesta segura
de cuadrantes (.csv / .xlsx) con aislamiento multi-tenant.
"""

from __future__ import annotations

import csv
import datetime
import io
import math
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

import openpyxl
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError as DRFValidationError

from finance.models import StaffingConfig, StaffShift
from finance.services.baseline_excel import (
    MAX_COMPRESSED_BYTES,
    _check_cell_formula_injection,
    _validate_zip_container,
)
from pos_integrations.services import PosterClient, UnifiedPOSQueryService

_MADRID_TZ = ZoneInfo("Europe/Madrid")
MAX_IMPORT_ROWS = 200
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2})?$")

_HEADER_ALIASES: dict[str, str] = {
    "nombre_empleado": "staff_label",
    "empleado": "staff_label",
    "nombre": "staff_label",
    "puesto": "staff_label",
    "staff_label": "staff_label",
    "rol": "role",
    "role": "role",
    "departamento": "role",
    "coste_hora_eur": "hourly_cost",
    "coste_hora": "hourly_cost",
    "coste": "hourly_cost",
    "hourly_cost": "hourly_cost",
    "inicio_turno_1": "start_time",
    "inicio_1": "start_time",
    "inicio": "start_time",
    "start_time": "start_time",
    "fin_turno_1": "end_time",
    "fin_1": "end_time",
    "fin": "end_time",
    "end_time": "end_time",
    "inicio_turno_2": "second_start_time",
    "inicio_2": "second_start_time",
    "second_start_time": "second_start_time",
    "fin_turno_2": "second_end_time",
    "fin_2": "second_end_time",
    "second_end_time": "second_end_time",
    "dia_semana": "day_of_week",
    "day_of_week": "day_of_week",
}

_ROLE_ALIASES: dict[str, str] = {
    "cocina": StaffShift.Role.COCINA,
    "kitchen": StaffShift.Role.COCINA,
    "sala": StaffShift.Role.SALA,
    "camarero": StaffShift.Role.SALA,
    "camarera": StaffShift.Role.SALA,
    "barra": StaffShift.Role.BARRA,
    "barman": StaffShift.Role.BARRA,
    "encargado": StaffShift.Role.ENCARGADO,
    "encargada": StaffShift.Role.ENCARGADO,
    "gerente": StaffShift.Role.ENCARGADO,
    "manager": StaffShift.Role.ENCARGADO,
    "delivery": StaffShift.Role.DELIVERY,
    "reparto": StaffShift.Role.DELIVERY,
    "repartidor": StaffShift.Role.DELIVERY,
    "otros": StaffShift.Role.OTROS,
    "other": StaffShift.Role.OTROS,
}


def _strip_accents(value: str) -> str:
    nfkd = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _normalize_header(raw_header: Any) -> str:
    text = _strip_accents(str(raw_header or "").strip().lower())
    text = re.sub(r"[\s\-/]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return _HEADER_ALIASES.get(text, text)


def _normalize_role(raw_role: Any) -> str:
    key = _strip_accents(str(raw_role or "").strip().lower())
    return _ROLE_ALIASES.get(key, StaffShift.Role.OTROS)


def _time_to_minutes(value: datetime.time) -> int:
    return value.hour * 60 + value.minute


def _interval_hours(start: datetime.time, end: datetime.time) -> float:
    s_min = _time_to_minutes(start)
    e_min = _time_to_minutes(end)
    if s_min == e_min:
        return 0.0
    if e_min < s_min:
        e_min += 24 * 60
    return round((e_min - s_min) / 60.0, 2)


def _interval_segments(start: datetime.time, end: datetime.time) -> list[tuple[int, int]]:
    s_min = _time_to_minutes(start)
    e_min = _time_to_minutes(end)
    if s_min == e_min:
        return []
    if e_min > s_min:
        return [(s_min, e_min)]
    segments = [(s_min, 24 * 60)]
    if e_min > 0:
        segments.append((0, e_min))
    return segments


def _segment_covers_hour(
    start: datetime.time | None,
    end: datetime.time | None,
    hour: int,
) -> bool:
    if start is None or end is None:
        return False
    slot_start = hour * 60
    slot_end = (hour + 1) * 60
    return any(seg_start < slot_end and seg_end > slot_start for seg_start, seg_end in _interval_segments(start, end))


def _shift_covers_hour(shift: StaffShift, hour: int) -> bool:
    return _segment_covers_hour(shift.start_time, shift.end_time, hour) or _segment_covers_hour(
        shift.second_start_time, shift.second_end_time, hour
    )


def _compute_open_hours(opening_time: datetime.time, closing_time: datetime.time) -> list[int]:
    open_h = opening_time.hour
    close_h = closing_time.hour + (1 if closing_time.minute > 0 else 0)
    if close_h <= open_h:
        close_h += 24
    span = min(24, max(1, close_h - open_h))
    return [(open_h + offset) % 24 for offset in range(span)]


def _shift_tramo1_open_hours(shift: StaffShift, open_hours_set: set[int]) -> list[int]:
    start_h = shift.start_time.hour
    result: list[int] = []
    for offset in range(24):
        hour = (start_h + offset) % 24
        if _segment_covers_hour(shift.start_time, shift.end_time, hour) and hour in open_hours_set:
            result.append(hour)
    return result


def _accumulate_hourly_sale(
    totals_by_hour: dict[str, Decimal],
    dates_with_sales: set[datetime.date],
    raw_dt: datetime.datetime,
    total_val: Decimal,
    tax_val: Decimal,
) -> None:
    """Normaliza la fecha a Europe/Madrid y acumula venta neta por franja horaria."""
    local_dt = (
        timezone.localtime(raw_dt, _MADRID_TZ)
        if timezone.is_aware(raw_dt)
        else raw_dt.replace(tzinfo=_MADRID_TZ)
    )
    net_val = max(Decimal("0.00"), total_val - tax_val)
    hour_key = f"{local_dt.hour:02d}:00"
    totals_by_hour[hour_key] = totals_by_hour.get(hour_key, Decimal("0.00")) + net_val
    dates_with_sales.add(local_dt.date())


def _load_hourly_sales(
    restaurant: Any,
    config: StaffingConfig,
) -> tuple[dict[str, float], str]:
    now = timezone.now()
    thirty_days_ago = now - datetime.timedelta(days=30)

    sale_records_qs, unreconciled_receipts_qs = UnifiedPOSQueryService._get_scoped_querysets(
        restaurant,
        start_dt=thirty_days_ago,
    )
    pos_records = sale_records_qs.only("fecha", "total", "total_tax")

    totals_by_hour: dict[str, Decimal] = {}
    dates_with_sales: set[datetime.date] = set()

    for rec in pos_records:
        _accumulate_hourly_sale(
            totals_by_hour,
            dates_with_sales,
            rec.fecha,
            Decimal(rec.total or 0),
            Decimal(rec.total_tax or 0),
        )

    dummy_poster = PosterClient(connection=None)
    for receipt in unreconciled_receipts_qs:
        extracted = UnifiedPOSQueryService._extract_receipt_normalized_data(receipt, dummy_poster)
        _accumulate_hourly_sale(
            totals_by_hour,
            dates_with_sales,
            extracted["fecha"],
            Decimal(extracted["total"] or 0),
            Decimal(extracted["total_tax"] or 0),
        )

    if dates_with_sales:
        days_count = Decimal(len(dates_with_sales))
        hourly_sales = {
            h_key: round(float(total / days_count), 2)
            for h_key, total in totals_by_hour.items()
        }
        return hourly_sales, "pos_live"

    manual_raw = config.hourly_sales_estimates if isinstance(config.hourly_sales_estimates, dict) else {}
    hourly_sales = {}
    for key, val in manual_raw.items():
        try:
            num = float(val)
        except (TypeError, ValueError):
            continue
        if math.isfinite(num) and num >= 0:
            hourly_sales[str(key)] = round(num, 2)

    sales_source = "manual_estimate" if any(v > 0 for v in hourly_sales.values()) else "none"
    return hourly_sales, sales_source


def _format_shift_hours_label(shift: StaffShift) -> str:
    base = f"{shift.start_time:%H:%M} - {shift.end_time:%H:%M}"
    if shift.second_start_time is not None and shift.second_end_time is not None:
        return f"{base} / {shift.second_start_time:%H:%M} - {shift.second_end_time:%H:%M}"
    return base


def _compute_shift_optimizations(
    shifts: list[StaffShift],
    hourly_metrics: list[dict[str, Any]],
    open_hours: list[int],
    sales_source: str,
) -> list[dict[str, Any]]:
    open_hours_set = set(open_hours)
    excess_by_hour: dict[int, int] = {
        int(m["hour"].split(":")[0]): int(m["staff_scheduled"]) - int(m["staff_optimized"])
        for m in hourly_metrics
    }

    serialized_shifts: list[dict[str, Any]] = []
    for shift in shifts:
        tramo2_hours = (
            _interval_hours(shift.second_start_time, shift.second_end_time)
            if shift.second_start_time is not None and shift.second_end_time is not None
            else 0.0
        )
        original_hours = round(_interval_hours(shift.start_time, shift.end_time) + tramo2_hours, 2)

        opt_start = shift.start_time
        opt_end = shift.end_time
        opt_status = "kept"
        saving_eur = 0.0
        optimized_hours = original_hours

        if sales_source != "none":
            covered_tramo1 = _shift_tramo1_open_hours(shift, open_hours_set)
            trimmed_start = False
            trimmed_end = False

            while len(covered_tramo1) > 2 and excess_by_hour.get(covered_tramo1[0], 0) > 0:
                removed_h = covered_tramo1.pop(0)
                excess_by_hour[removed_h] -= 1
                trimmed_start = True

            while len(covered_tramo1) > 2 and excess_by_hour.get(covered_tramo1[-1], 0) > 0:
                removed_h = covered_tramo1.pop()
                excess_by_hour[removed_h] -= 1
                trimmed_end = True

            if trimmed_start and covered_tramo1:
                opt_start = datetime.time(covered_tramo1[0], 0)
            if trimmed_end and covered_tramo1:
                opt_end = datetime.time((covered_tramo1[-1] + 1) % 24, 0)

            candidate_hours = round(_interval_hours(opt_start, opt_end) + tramo2_hours, 2)
            saved_hours = max(0.0, round(original_hours - candidate_hours, 2))
            if saved_hours > 0 and (opt_start != shift.start_time or opt_end != shift.end_time):
                optimized_hours = candidate_hours
                saving_eur = round(saved_hours * float(shift.hourly_cost), 2)
                opt_status = "optimized"
            else:
                opt_start = shift.start_time
                opt_end = shift.end_time

        serialized_shifts.append(
            {
                "id": shift.pk,
                "staff_label": shift.staff_label,
                "role": shift.role,
                "role_display": str(StaffShift.Role(shift.role).label) if shift.role in StaffShift.Role.values else shift.role,
                "hourly_cost": float(shift.hourly_cost),
                "start_time": f"{shift.start_time:%H:%M}",
                "end_time": f"{shift.end_time:%H:%M}",
                "second_start_time": f"{shift.second_start_time:%H:%M}" if shift.second_start_time else None,
                "second_end_time": f"{shift.second_end_time:%H:%M}" if shift.second_end_time else None,
                "day_of_week": shift.day_of_week,
                "is_active": shift.is_active,
                "original_hours_label": _format_shift_hours_label(shift),
                "original_hours": original_hours,
                "optimized_start": f"{opt_start:%H:%M}",
                "optimized_end": f"{opt_end:%H:%M}",
                "optimized_hours_label": (
                    f"{opt_start:%H:%M} - {opt_end:%H:%M}"
                    + (
                        f" / {shift.second_start_time:%H:%M} - {shift.second_end_time:%H:%M}"
                        if shift.second_start_time is not None and shift.second_end_time is not None
                        else ""
                    )
                ),
                "optimized_hours": optimized_hours,
                "saving_eur": saving_eur,
                "status": opt_status,
            }
        )

    return serialized_shifts


def build_efficiency_overview(restaurant: Any, day_of_week: int | None = None) -> dict[str, Any]:
    """
    Construye el estado completo de eficiencia operativa para un restaurante.
    """
    config, _ = StaffingConfig.objects.get_or_create(restaurant=restaurant)

    shifts_qs = StaffShift.objects.filter(restaurant=restaurant, is_active=True)
    if day_of_week is not None:
        shifts_qs = shifts_qs.filter(Q(day_of_week=day_of_week) | Q(day_of_week__isnull=True))
    shifts = list(shifts_qs.order_by("start_time", "id"))

    hourly_sales, sales_source = _load_hourly_sales(restaurant, config)
    open_hours = _compute_open_hours(config.opening_time, config.closing_time)
    target_per_hour = float(config.target_sales_per_staff_hour)

    hourly_metrics: list[dict[str, Any]] = []
    for hour in open_hours:
        hour_str = f"{hour:02d}:00"
        staff_scheduled = sum(1 for s in shifts if _shift_covers_hour(s, hour))
        sales = round(float(hourly_sales.get(hour_str, 0.0)), 2)
        efficiency = round(sales / staff_scheduled, 2) if staff_scheduled > 0 else 0.0
        staff_optimized = max(1, math.ceil(sales / target_per_hour)) if sales > 0 else 0

        if staff_scheduled > staff_optimized:
            slot_status = "overstaffed"
        elif staff_scheduled < staff_optimized:
            slot_status = "understaffed"
        else:
            slot_status = "optimal"

        hourly_metrics.append(
            {
                "hour": hour_str,
                "sales": sales,
                "staff_scheduled": staff_scheduled,
                "staff_optimized": staff_optimized,
                "efficiency": efficiency,
                "status": slot_status,
            }
        )

    now_local = timezone.localtime(timezone.now(), _MADRID_TZ)
    current_hour = now_local.hour
    current_staff_count = (
        sum(1 for s in shifts if _shift_covers_hour(s, current_hour))
        if current_hour in set(open_hours)
        else 0
    )

    total_window_sales = sum(m["sales"] for m in hourly_metrics)
    total_staff_hours = sum(m["staff_scheduled"] for m in hourly_metrics)
    avg_sales_per_hour = round(total_window_sales / total_staff_hours, 2) if total_staff_hours > 0 else 0.0

    total_demand_or_staff = sum(max(m["staff_scheduled"], m["staff_optimized"]) for m in hourly_metrics)
    if total_demand_or_staff == 0:
        global_efficiency_pct = 0
    else:
        diff_sum = sum(abs(m["staff_scheduled"] - m["staff_optimized"]) for m in hourly_metrics)
        global_efficiency_pct = max(0, round(100 * (1 - diff_sum / max(1, total_demand_or_staff))))

    overstaffed_peak_hour: str | None = None
    max_over = 0
    understaffed_peak_hour: str | None = None
    max_under = 0
    for m in hourly_metrics:
        over = int(m["staff_scheduled"]) - int(m["staff_optimized"])
        if over > max_over:
            max_over = over
            overstaffed_peak_hour = str(m["hour"])
        under = int(m["staff_optimized"]) - int(m["staff_scheduled"])
        if under > max_under:
            max_under = under
            understaffed_peak_hour = str(m["hour"])

    shift_items = _compute_shift_optimizations(shifts, hourly_metrics, open_hours, sales_source)

    return {
        "config": {
            "opening_time": f"{config.opening_time:%H:%M}",
            "closing_time": f"{config.closing_time:%H:%M}",
            "target_sales_per_staff_hour": target_per_hour,
            "hourly_sales_estimates": config.hourly_sales_estimates or {},
            "updated_at": config.updated_at.isoformat() if config.updated_at else None,
        },
        "sales_source": sales_source,
        "kpis": {
            "current_staff_count": current_staff_count,
            "active_shifts_count": len(shifts),
            "scheduled_today_count": len(shifts),
            "avg_sales_per_hour": avg_sales_per_hour,
            "target_sales_per_hour": target_per_hour,
            "global_efficiency_pct": global_efficiency_pct,
            "overstaffed_peak_hour": overstaffed_peak_hour,
            "understaffed_peak_hour": understaffed_peak_hour,
        },
        "hourly_metrics": hourly_metrics,
        "shifts": shift_items,
    }


def _parse_time_value(raw_value: Any, field_label: str, *, required: bool) -> datetime.time | None:
    if raw_value is None:
        if required:
            raise DRFValidationError({"code": "invalid_time", "detail": f"Falta el campo horario '{field_label}'."})
        return None

    if isinstance(raw_value, datetime.datetime):
        return raw_value.time().replace(second=0, microsecond=0)
    if isinstance(raw_value, datetime.time):
        return raw_value.replace(second=0, microsecond=0)

    text = str(raw_value).strip()
    if not text:
        if required:
            raise DRFValidationError({"code": "invalid_time", "detail": f"Falta el campo horario '{field_label}'."})
        return None

    match = _TIME_RE.match(text)
    if not match:
        raise DRFValidationError(
            {"code": "invalid_time", "detail": f"Formato horario inválido en '{field_label}': '{text}'. Usa HH:MM."}
        )
    hour = int(match.group(1))
    minute = int(match.group(2))
    if hour == 24 and minute == 0:
        return datetime.time(0, 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise DRFValidationError(
            {"code": "invalid_time", "detail": f"Hora fuera de rango en '{field_label}': '{text}'."}
        )
    return datetime.time(hour, minute)


def _parse_decimal_non_neg(raw_value: Any, default: Decimal = Decimal("12.00")) -> Decimal:
    if raw_value is None or str(raw_value).strip() == "":
        return default
    cleaned = str(raw_value).strip().replace("€", "").replace(" ", "")
    if "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as err:
        raise DRFValidationError(
            {"code": "invalid_hourly_cost", "detail": f"Coste por hora inválido: '{raw_value}'."}
        ) from err
    if not dec.is_finite() or dec < Decimal("0.00"):
        raise DRFValidationError(
            {"code": "invalid_hourly_cost", "detail": f"El coste por hora debe ser >= 0: '{raw_value}'."}
        )
    return dec.quantize(Decimal("0.01"))


def _read_csv_rows(raw_bytes: bytes) -> list[list[Any]]:
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1")

    sample = text[:2048]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;")
        delimiter = dialect.delimiter
    except csv.Error:
        if sample.count(";") > sample.count(","):
            delimiter = ";"

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[list[Any]] = []
    for row_idx, row in enumerate(reader, start=1):
        if row_idx > MAX_IMPORT_ROWS + 1:
            raise DRFValidationError(
                {"code": "too_many_rows", "detail": f"El archivo supera el máximo de {MAX_IMPORT_ROWS} filas."}
            )
        if not any(cell.strip() for cell in row):
            continue
        for col_idx, cell in enumerate(row, start=1):
            _check_cell_formula_injection(cell, None, f"R{row_idx}C{col_idx}")
        rows.append(row)
    return rows


def _read_xlsx_rows(raw_bytes: bytes, filename: str) -> list[list[Any]]:
    _validate_zip_container(raw_bytes, filename)
    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=False, read_only=True)
    try:
        ws = wb.active
        if ws is None:
            raise DRFValidationError({"code": "empty_workbook", "detail": "El libro Excel no contiene hojas."})
        rows: list[list[Any]] = []
        for row_idx, row in enumerate(ws.iter_rows(values_only=False), start=1):
            if row_idx > MAX_IMPORT_ROWS + 1:
                raise DRFValidationError(
                    {"code": "too_many_rows", "detail": f"El archivo supera el máximo de {MAX_IMPORT_ROWS} filas."}
                )
            values: list[Any] = []
            has_content = False
            for cell in row:
                _check_cell_formula_injection(cell.value, getattr(cell, "data_type", None), cell.coordinate)
                if cell.value is not None and str(cell.value).strip() != "":
                    has_content = True
                values.append(cell.value)
            if has_content:
                rows.append(values)
        return rows
    finally:
        wb.close()


def import_shifts_from_file(
    restaurant: Any,
    file_obj: Any,
    replace_existing: bool = False,
) -> dict[str, Any]:
    """
    Importa de forma segura turnos de personal desde .csv o .xlsx (<= 2 MB, <= 200 filas).
    """
    filename = str(getattr(file_obj, "name", "") or "").strip()
    lower_name = filename.lower()
    if not lower_name.endswith((".csv", ".xlsx")):
        raise DRFValidationError(
            {"code": "invalid_extension", "detail": "Formato no permitido. Sube un archivo .csv o .xlsx."}
        )

    declared_size = getattr(file_obj, "size", None)
    if isinstance(declared_size, int) and not isinstance(declared_size, bool) and declared_size > MAX_COMPRESSED_BYTES:
        raise DRFValidationError(
            {"code": "file_too_large", "detail": "El archivo supera el límite máximo permitido de 2 MB."}
        )

    raw_bytes = file_obj.read(MAX_COMPRESSED_BYTES + 1)
    if not raw_bytes:
        raise DRFValidationError({"code": "empty_file", "detail": "El archivo está vacío."})
    if len(raw_bytes) > MAX_COMPRESSED_BYTES:
        raise DRFValidationError(
            {"code": "file_too_large", "detail": "El archivo supera el límite máximo permitido de 2 MB."}
        )

    if lower_name.endswith(".xlsx"):
        rows = _read_xlsx_rows(raw_bytes, filename)
    else:
        rows = _read_csv_rows(raw_bytes)

    if len(rows) < 2:
        raise DRFValidationError(
            {"code": "empty_schedule", "detail": "El archivo no contiene filas de turnos válidas."}
        )

    headers = [_normalize_header(h) for h in rows[0]]
    required_cols = {"staff_label", "start_time", "end_time"}
    if not required_cols.issubset(set(headers)):
        raise DRFValidationError(
            {
                "code": "missing_columns",
                "detail": "Faltan columnas obligatorias: Nombre_Empleado, Inicio_Turno_1, Fin_Turno_1.",
            }
        )

    shifts_to_create: list[StaffShift] = []
    for row_num, raw_row in enumerate(rows[1:], start=2):
        row_map: dict[str, Any] = {}
        for idx, col_key in enumerate(headers):
            if col_key and idx < len(raw_row):
                row_map[col_key] = raw_row[idx]

        staff_label = str(row_map.get("staff_label") or "").strip()
        if not staff_label:
            raise DRFValidationError(
                {"code": "invalid_row", "detail": f"Fila {row_num}: falta el nombre o etiqueta del empleado."}
            )

        role = _normalize_role(row_map.get("role"))
        hourly_cost = _parse_decimal_non_neg(row_map.get("hourly_cost"))
        start_time = _parse_time_value(row_map.get("start_time"), "Inicio_Turno_1", required=True)
        end_time = _parse_time_value(row_map.get("end_time"), "Fin_Turno_1", required=True)
        assert start_time is not None and end_time is not None
        if start_time == end_time:
            raise DRFValidationError(
                {"code": "invalid_row", "detail": f"Fila {row_num}: inicio y fin del tramo 1 no pueden ser iguales."}
            )

        second_start = _parse_time_value(row_map.get("second_start_time"), "Inicio_Turno_2", required=False)
        second_end = _parse_time_value(row_map.get("second_end_time"), "Fin_Turno_2", required=False)
        if (second_start is None) != (second_end is None):
            raise DRFValidationError(
                {
                    "code": "invalid_row",
                    "detail": f"Fila {row_num}: el segundo tramo requiere tanto inicio como fin.",
                }
            )
        if second_start is not None and second_end is not None and second_start == second_end:
            raise DRFValidationError(
                {"code": "invalid_row", "detail": f"Fila {row_num}: inicio y fin del tramo 2 no pueden ser iguales."}
            )

        raw_dow = row_map.get("day_of_week")
        day_of_week: int | None = None
        if raw_dow is not None and str(raw_dow).strip() != "":
            try:
                day_of_week = int(str(raw_dow).strip())
            except ValueError as err:
                raise DRFValidationError(
                    {"code": "invalid_row", "detail": f"Fila {row_num}: day_of_week debe ser un entero 0..6."}
                ) from err
            if not (0 <= day_of_week <= 6):
                raise DRFValidationError(
                    {"code": "invalid_row", "detail": f"Fila {row_num}: day_of_week debe estar entre 0 y 6."}
                )

        shifts_to_create.append(
            StaffShift(
                restaurant=restaurant,
                staff_label=staff_label[:120],
                role=role,
                hourly_cost=hourly_cost,
                start_time=start_time,
                end_time=end_time,
                second_start_time=second_start,
                second_end_time=second_end,
                day_of_week=day_of_week,
                is_active=True,
            )
        )

    with transaction.atomic():
        if replace_existing:
            StaffShift.objects.filter(restaurant=restaurant).delete()
        StaffShift.objects.bulk_create(shifts_to_create)

    return {
        "imported_count": len(shifts_to_create),
        "overview": build_efficiency_overview(restaurant),
    }
