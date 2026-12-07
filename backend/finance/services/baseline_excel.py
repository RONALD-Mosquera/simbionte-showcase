"""
finance/services/baseline_excel.py
----------------------------------
Motor seguro 100% servidor para exportación e importación de plantilla `.xlsx`
del módulo de Carga Manual Histórica (3 Meses).

Controles de Seguridad (OWASP / CIO_SIMBIONTE):
  - Cero escritura en disco (todo en `io.BytesIO` / RAM).
  - Validación pre-descompresión con `zipfile`:
      * Extensión `.xlsx` + magic bytes `PK\\x03\\x04`
      * Tamaño comprimido <= 2 MB
      * Entradas ZIP <= 50
      * Tamaño descomprimido acumulado <= 10 MB
      * Ratio de compresión <= 100:1 (Anti-Zip Bomb)
      * Rechazo de `vbaProject.bin`, `activeX`, `embeddings`, `externalLinks`
  - Anti-XXE obligatorio con `defusedxml` + bloqueo `<!DOCTYPE` / `<!ENTITY` / `TargetMode="External"`.
  - Anti-Formula Injection (CWE-1236) en exportación (sanitización) e importación (`data_type == 'f'` y prefijos peligrosos).
  - Anti-PII: rechazo de columnas con DNI, NIE, NAF, IBAN, Empleado, Email, Teléfono.
"""

from __future__ import annotations

import hashlib
import logging
import re
import zipfile
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any, NoReturn

import defusedxml.ElementTree as DET
from defusedxml.common import DefusedXmlException
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from rest_framework.exceptions import ValidationError as DRFValidationError

from finance.services.baseline_service import (
    ALL_ECONOMIC_DECIMAL_FIELDS,
    ECONOMIC_NON_NEGATIVE_FIELDS,
    MAX_DECIMAL_ABS,
    PII_FORBIDDEN_KEYS,
    compute_soft_warnings,
    get_target_three_months,
)

logger = logging.getLogger(__name__)

MAX_COMPRESSED_BYTES = 2 * 1024 * 1024        # 2 MB
MAX_UNCOMPRESSED_BYTES = 10 * 1024 * 1024     # 10 MB
MAX_ZIP_ENTRIES = 50
MAX_COMPRESSION_RATIO = 100.0
ZIP_MAGIC_BYTES = b"PK\x03\x04"

FORBIDDEN_ZIP_MARKERS = (
    "vbaproject.bin",
    "activex",
    "embeddings",
    "externallinks",
    "macrosheets",
    "dialogsheets",
    ".xlm",
)

DANGEROUS_FORMULA_PREFIXES = ("=", "+", "@", "\t", "\r", "\n")
_DDE_PATTERN = re.compile(r"^(?:cmd\s*\||[A-Za-z0-9_.\-]*\|[^\r\n]*!)", re.IGNORECASE)

# Definición ordenada de filas de la plantilla Excel (Bloque, Concepto, Clave_Tecnica, Tier)
TEMPLATE_ROW_SPEC: tuple[tuple[str, str, str, str], ...] = (
    # Bloque 1: Ingresos
    ("1. Ingresos", "Ventas Netas Totales (Base sin IVA) *", "total_sales", "Tier 1"),
    ("1. Ingresos", "IVA Repercutido (€)", "iva_repercutido", "Tier 1"),
    ("1. Ingresos", "Ventas Sala / Barra (€)", "sales_sala", "Tier 2"),
    ("1. Ingresos", "Ventas Delivery / Take Away (€)", "sales_delivery", "Tier 2"),
    ("1. Ingresos", "Otros Ingresos Operativos (€)", "sales_other", "Tier 2"),
    # Bloque 2: COGS
    ("2. Compras F&B", "Compras Totales F&B (Base sin IVA) *", "fb_purchases", "Tier 1"),
    ("2. Compras F&B", "Compras Comida (Food) (€)", "food_purchases", "Tier 2"),
    ("2. Compras F&B", "Compras Bebida (Beverage) (€)", "beverage_purchases", "Tier 2"),
    ("2. Compras F&B", "Variación de Existencias (+/- €)", "inventory_variation", "Tier 2"),
    ("2. Compras F&B", "Merma Estimada (€)", "estimated_waste", "Tier 2"),
    # Bloque 3: Personal
    ("3. Personal", "Salarios Brutos Totales (€) *", "labor_gross_salaries", "Tier 1"),
    ("3. Personal", "Seguridad Social Empresa (€) *", "labor_social_security", "Tier 1"),
    ("3. Personal", "Desglose Personal Cocina (€)", "labor_kitchen_cost", "Tier 2"),
    ("3. Personal", "Desglose Personal Sala / Barra (€)", "labor_sala_cost", "Tier 2"),
    ("3. Personal", "Desglose Dirección / Reparto (€)", "labor_management_cost", "Tier 2"),
    ("3. Personal", "Otros Costes Laborales (€)", "labor_other_costs", "Tier 2"),
    # Bloque 4: OPEX
    ("4. Costes Fijos", "Alquiler Local (Base sin IVA) (€) *", "fixed_rent_costs", "Tier 1"),
    ("4. Costes Fijos", "Electricidad (€)", "electricity_cost", "Tier 1"),
    ("4. Costes Fijos", "Gas y Agua (€)", "gas_water_cost", "Tier 1"),
    ("4. Costes Fijos", "Comisiones TPV y Delivery (€)", "tpv_delivery_commissions", "Tier 2"),
    ("4. Costes Fijos", "Gestoría y Software (€)", "advisory_software_cost", "Tier 2"),
    ("4. Costes Fijos", "Seguros y Mantenimiento (€)", "insurance_maintenance_cost", "Tier 2"),
    ("4. Costes Fijos", "Otros Costes Fijos (€)", "other_fixed_costs", "Tier 2"),
    # Bloque 5: Impuestos AEAT
    ("5. Impuestos AEAT", "Total Impuestos Liquidados (€)", "tax_obligations", "Tier 1"),
    ("5. Impuestos AEAT", "Modelo 303 — IVA (€)", "tax_mod_303", "Tier 2"),
    ("5. Impuestos AEAT", "Modelo 111 — IRPF Nóminas/Prof. (€)", "tax_mod_111", "Tier 2"),
    ("5. Impuestos AEAT", "Modelo 115 — IRPF Alquiler (€)", "tax_mod_115", "Tier 2"),
    ("5. Impuestos AEAT", "Modelo 130/202 — Pago Fraccionado (€)", "tax_mod_130_202", "Tier 2"),
    # Bloque 6: Tesorería / Operativa
    ("6. Tesorería", "Cuotas Préstamos / ICO / Leasing (€)", "loan_debt_payments", "Tier 2"),
    ("6. Tesorería", "Saldo Bancario Cierre de Mes (€)", "closing_bank_balance", "Tier 1"),
    ("6. Tesorería", "Días de Apertura al Mes (1-31)", "opening_days", "Tier 1"),
)

VALID_TECHNICAL_KEYS: frozenset[str] = frozenset(row[2] for row in TEMPLATE_ROW_SPEC)

_PLAIN_NUMERIC_RE = re.compile(r"^-?\d+(?:[.,]\d+)?$")


def sanitize_excel_cell(value: Any) -> str:
    """
    Sanitiza texto exportado a Excel frente a CWE-1236 (CSV/Formula Injection y DDE).
    Preserva ceros numéricos (`0`, `Decimal("0.00")`) y neutraliza prefijos de control.
    """
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("\t", "\r", "\n"):
        return f"'{text}"
    stripped = text.lstrip(" \t\r\n\u00a0")
    if stripped.startswith(("=", "+", "-", "@")) or _DDE_PATTERN.match(stripped):
        return f"'{text}"
    return text


def _raise_excel_error(code: str, detail: str) -> NoReturn:
    raise DRFValidationError({"code": code, "detail": detail})


# ---------------------------------------------------------------------------
# Exportación segura de Plantilla .xlsx
# ---------------------------------------------------------------------------

def build_baseline_template_xlsx(
    restaurant: Any,
    months_data: list[dict[str, Any]] | None = None,
    reference_date=None,
) -> bytes:
    """
    Genera en memoria (`BytesIO`) la plantilla oficial `simbionte_historico_3_meses.xlsx`
    con dos hojas (`Resumen_3_Meses` e `Instrucciones`) y validaciones decimales.
    """
    target_months = get_target_three_months(reference_date)
    by_period: dict[tuple[int, int], dict[str, Any]] = {}
    for row in months_data or []:
        y = row.get("period_year")
        m = row.get("period_month")
        if y and m:
            by_period[(int(y), int(m))] = row

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Resumen_3_Meses"

    # Encabezado descriptivo sanitizado (CWE-1236)
    safe_name = sanitize_excel_cell(getattr(restaurant, "name", "Restaurante"))
    ws["A1"] = sanitize_excel_cell(f"Simbionte — Carga Histórica 3 Meses | {safe_name}")
    ws["A1"].font = Font(bold=True, size=13, color="FFFFFF")
    ws["A1"].fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    ws.merge_cells("A1:G1")

    ws["A2"] = (
        "Introduce importes en EUR (sin IVA en ventas/compras). "
        "No incluyas datos personales (DNI, NAF, IBAN, nombres de empleados) ni fórmulas en las celdas de meses."
    )
    ws["A2"].font = Font(italic=True, size=9, color="334155")
    ws.merge_cells("A2:G2")

    headers = [
        "Bloque",
        "Concepto",
        "Clave_Tecnica",
        f"{target_months[0]['short_label']} ({target_months[0]['period_key']})",
        f"{target_months[1]['short_label']} ({target_months[1]['period_key']})",
        f"{target_months[2]['short_label']} ({target_months[2]['period_key']})",
        "Media_3M (Auto)",
    ]

    header_row = 4
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    for col_idx, header_text in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=sanitize_excel_cell(header_text))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center" if col_idx >= 4 else "left")

    non_neg_dv = DataValidation(
        type="decimal",
        operator="greaterThanOrEqual",
        formula1="0",
        allow_blank=True,
        errorTitle="Valor inválido",
        error="Solo se permiten importes numéricos mayores o iguales a 0.",
    )
    days_dv = DataValidation(
        type="whole",
        operator="between",
        formula1="1",
        formula2="31",
        allow_blank=True,
        errorTitle="Días inválidos",
        error="Introduce un número entero entre 1 y 31.",
    )
    ws.add_data_validation(non_neg_dv)
    ws.add_data_validation(days_dv)

    start_data_row = header_row + 1
    for idx, (bloque, concepto, key, tier) in enumerate(TEMPLATE_ROW_SPEC):
        row_num = start_data_row + idx
        ws.cell(row=row_num, column=1, value=sanitize_excel_cell(f"{bloque} ({tier})"))
        ws.cell(row=row_num, column=2, value=sanitize_excel_cell(concepto))
        ws.cell(row=row_num, column=3, value=key)

        for m_idx, meta in enumerate(target_months):
            col_idx = 4 + m_idx
            period_row = by_period.get((meta["period_year"], meta["period_month"]), {})
            raw_val = period_row.get(key)
            cell = ws.cell(row=row_num, column=col_idx)
            if raw_val is not None and raw_val != "":
                try:
                    cell.value = int(raw_val) if key == "opening_days" else float(Decimal(str(raw_val)))
                except (InvalidOperation, ValueError):
                    cell.value = None
            elif key == "opening_days":
                cell.value = 26

            if key == "opening_days":
                cell.number_format = "0"
                days_dv.add(cell)
            else:
                cell.number_format = "#,##0.00"
                if key != "inventory_variation":
                    non_neg_dv.add(cell)

        # Columna informativa calculada (solo lectura informativa, ignorada en import)
        avg_cell = ws.cell(
            row=row_num,
            column=7,
            value=f"=IFERROR(AVERAGE(D{row_num}:F{row_num}),0)",
        )
        avg_cell.number_format = "0.0" if key == "opening_days" else "#,##0.00"
        avg_cell.font = Font(color="64748B", italic=True)

    # Ajustar anchos
    widths = {1: 24, 2: 40, 3: 26, 4: 20, 5: 20, 6: 20, 7: 18}
    for col_idx, width in widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    # Ocultar visualmente la columna técnica C pero mantenerla accesible
    ws.column_dimensions["C"].hidden = True

    # Hoja 2: Instrucciones para el hostelero y su gestoría
    ws_info: Any = wb.create_sheet(title="Instrucciones")
    instructions = [
        ("Guía de Relleno — Simbionte Histórico 3 Meses", True),
        ("", False),
        ("1. Qué meses rellenar:", True),
        ("   Las columnas M-3, M-2 y M-1 corresponden a los últimos 3 meses calendario cerrados.", False),
        ("2. Criterio fiscal y contable:", True),
        ("   - Introduce Ventas Netas y Compras F&B en BASE IMPONIBLE (sin IVA).", False),
        ("   - Los campos marcados con * son el mínimo recomendado (Tier 1 Express).", False),
        ("   - Los campos Tier 2 permiten mayor precisión si tu gestoría te facilita el balance.", False),
        ("3. Seguridad y privacidad (GDPR / Anti-HERMES):", True),
        ("   - NO añadas columnas ni datos personales (nombres de empleados, DNI, NIE, NAF, IBAN, emails).", False),
        ("   - NO escribas fórmulas (=SUM, =..., etc.) dentro de las celdas de datos mensuales.", False),
        ("   - Esta carga histórica no consume tu cuota de facturas OCR del plan PRO.", False),
    ]
    for row_idx, (line, is_bold) in enumerate(instructions, start=1):
        c = ws_info.cell(row=row_idx, column=1, value=sanitize_excel_cell(line))
        if is_bold:
            c.font = Font(bold=True, size=11)
    ws_info.column_dimensions["A"].width = 95

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Importación Segura .xlsx (100% en RAM)
# ---------------------------------------------------------------------------

def _validate_zip_container(raw_bytes: bytes, filename: str) -> None:
    """
    Validación pre-descompresión y Anti-XXE sobre el contenedor OOXML (.xlsx).
    """
    lower_name = (filename or "").strip().lower()
    if not lower_name.endswith(".xlsx"):
        _raise_excel_error(
            "invalid_extension",
            "Formato no permitido: solo se aceptan archivos .xlsx sin macros.",
        )

    if not raw_bytes:
        _raise_excel_error("empty_file", "El archivo .xlsx está vacío.")

    if len(raw_bytes) > MAX_COMPRESSED_BYTES:
        _raise_excel_error(
            "file_too_large",
            "El archivo supera el límite máximo permitido de 2 MB.",
        )

    if raw_bytes[:4] != ZIP_MAGIC_BYTES:
        _raise_excel_error(
            "invalid_magic_bytes",
            "El archivo no tiene una cabecera válida de libro Excel OOXML (.xlsx).",
        )

    try:
        zf = zipfile.ZipFile(BytesIO(raw_bytes), "r")
    except zipfile.BadZipFile:
        _raise_excel_error("corrupt_zip", "El archivo .xlsx está corrupto o no es un ZIP válido.")

    with zf:
        infos = zf.infolist()
        if len(infos) == 0:
            _raise_excel_error("empty_zip", "El archivo .xlsx no contiene entradas internas.")
        if len(infos) > MAX_ZIP_ENTRIES:
            _raise_excel_error(
                "zip_too_many_entries",
                f"El archivo excede el máximo de entradas ZIP permitidas ({MAX_ZIP_ENTRIES}).",
            )

        total_uncompressed = 0
        actual_uncompressed = 0
        for info in infos:
            entry_lower = info.filename.lower()
            for marker in FORBIDDEN_ZIP_MARKERS:
                if marker in entry_lower:
                    _raise_excel_error(
                        "forbidden_ooxml_part",
                        f"Archivo rechazado por seguridad: contiene componente prohibido ({marker}).",
                    )
            if entry_lower.endswith(".bin"):
                _raise_excel_error(
                    "forbidden_binary_part",
                    "Archivo rechazado por seguridad: contiene binarios/macros (.bin) no permitidos.",
                )

            if info.compress_size == 0 and info.file_size > 0:
                _raise_excel_error("suspicious_zip_ratio", "Archivo rechazado: entrada ZIP anómala.")
            if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_COMPRESSION_RATIO:
                _raise_excel_error(
                    "zip_bomb_detected",
                    "Archivo rechazado: ratio de compresión anómalo (posible Zip Bomb).",
                )

            total_uncompressed += info.file_size
            if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                _raise_excel_error(
                    "zip_uncompressed_too_large",
                    "El contenido descomprimido supera el límite máximo de 10 MB.",
                )

            remaining = MAX_UNCOMPRESSED_BYTES - actual_uncompressed
            try:
                with zf.open(info, "r") as member:
                    entry_bytes = member.read(remaining + 1)
            except Exception as exc:
                logger.warning("Corrupt or unreadable ZIP entry '%s': %s", info.filename, exc)
                _raise_excel_error(
                    "corrupt_zip_entry",
                    "No se pudo leer o descomprimir una entrada del archivo .xlsx.",
                )

            actual_len = len(entry_bytes)
            actual_uncompressed += actual_len
            if actual_uncompressed > MAX_UNCOMPRESSED_BYTES:
                _raise_excel_error(
                    "zip_uncompressed_too_large",
                    "El contenido descomprimido supera el límite máximo de 10 MB.",
                )
            if actual_len != info.file_size:
                _raise_excel_error(
                    "zip_header_mismatch",
                    "Archivo rechazado por seguridad: inconsistencia en cabecera de compresión ZIP.",
                )

            # Inspección XML y .rels con defusedxml (Anti-XXE y Anti-ExternalLinks)
            if entry_lower.endswith((".xml", ".rels")):
                xml_bytes = entry_bytes
                xml_lower = xml_bytes.lower()
                if b"<!doctype" in xml_lower or b"<!entity" in xml_lower:
                    _raise_excel_error(
                        "xxe_detected",
                        "Archivo rechazado por seguridad: contiene declaraciones DTD/ENTITY prohibidas.",
                    )

                if entry_lower.endswith(".rels") and b'targetmode="external"' in xml_lower:
                    _raise_excel_error(
                        "external_link_detected",
                        "Archivo rechazado por seguridad: contiene referencias externas (TargetMode=External).",
                    )

                try:
                    root = DET.fromstring(xml_bytes)
                except DefusedXmlException as exc:
                    logger.warning("XML/XXE blocked in Excel upload (%s): %s", info.filename, exc)
                    _raise_excel_error(
                        "xxe_detected",
                        "Archivo rechazado por seguridad: estructura XML/XXE no permitida.",
                    )
                except Exception as exc:
                    logger.warning("Invalid XML structure in Excel upload (%s): %s", info.filename, exc)
                    _raise_excel_error(
                        "invalid_xml",
                        "Estructura XML inválida en el archivo .xlsx.",
                    )

                if entry_lower.endswith(".rels"):
                    for elem in root.iter():
                        tmode = elem.attrib.get("TargetMode", "")
                        if str(tmode).strip().lower() == "external":
                            _raise_excel_error(
                                "external_link_detected",
                                "Archivo rechazado por seguridad: relación externa detectada en .rels.",
                            )


def _check_cell_formula_injection(cell_value: Any, data_type: str | None, coord: str) -> None:
    if data_type == "f":
        _raise_excel_error(
            "formula_injection_blocked",
            f"Celda {coord}: no se permiten fórmulas en los datos importados.",
        )
    if isinstance(cell_value, str):
        stripped = cell_value.lstrip()
        if not stripped:
            return
        if stripped.startswith(DANGEROUS_FORMULA_PREFIXES):
            _raise_excel_error(
                "formula_injection_blocked",
                f"Celda {coord}: prefijo de fórmula no permitido por seguridad (CWE-1236).",
            )
        if _DDE_PATTERN.match(stripped):
            _raise_excel_error(
                "formula_injection_blocked",
                f"Celda {coord}: secuencia DDE/cmd no permitida por seguridad (CWE-1236).",
            )
        # Bloquear cadenas tipo "-cmd|...", "-SUM(...)", "-1+1" dejando pasar negativos numéricos como "-150.50"
        if stripped.startswith("-") and not _PLAIN_NUMERIC_RE.match(stripped.replace(" ", "")):
            # También permitimos formato español "-1.250,50" si solo contiene dígitos, puntos y comas
            cleaned = stripped.replace(".", "").replace(",", "").replace(" ", "")
            if not (cleaned.startswith("-") and cleaned[1:].isdigit()):
                _raise_excel_error(
                    "formula_injection_blocked",
                    f"Celda {coord}: expresión potencialmente peligrosa bloqueada (CWE-1236).",
                )


def _check_header_no_pii(text: str) -> None:
    norm = (
        text.strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("/", "_")
    )
    if norm in PII_FORBIDDEN_KEYS:
        _raise_excel_error(
            "pii_forbidden",
            f"Columna o cabecera prohibida por GDPR (PII detectada: '{text}').",
        )
    # También detectar si una cabecera incluye palabras PII claras como DNI/NIE/NAF/IBAN
    tokens = set(re.split(r"[\s_\-/():]+", text.strip().lower()))
    for pii_tok in ("dni", "nie", "nif_empleado", "naf", "iban", "empleado", "employee_name", "telefono"):
        if pii_tok in tokens:
            _raise_excel_error(
                "pii_forbidden",
                f"Columna o cabecera prohibida por GDPR (PII detectada: '{text}').",
            )


def _validate_finite_decimal(parsed: Decimal, raw_val: Any) -> Decimal:
    if not parsed.is_finite() or abs(parsed) > MAX_DECIMAL_ABS:
        raise ValueError(f"Importe fuera de rango o no finito: '{raw_val}'")
    try:
        return parsed.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Importe no numérico: '{raw_val}'") from exc


def _parse_es_en_decimal(raw_val: Any) -> Decimal | None:
    """
    Parsea números en formato EN (12500.50, 12,500.50) o ES (12.500,50, 12500,50).
    Lanza ValueError si no es un número finito válido dentro del rango permitido.
    """
    if raw_val is None:
        return None
    if isinstance(raw_val, bool):
        raise ValueError("Booleano no válido como importe.")
    if isinstance(raw_val, (int, float, Decimal)):
        try:
            parsed = raw_val if isinstance(raw_val, Decimal) else Decimal(str(raw_val))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"Importe no numérico: '{raw_val}'") from exc
        return _validate_finite_decimal(parsed, raw_val)

    s = str(raw_val).strip().replace("€", "").replace(" ", "")
    if not s:
        return None

    # Determinar separador decimal si hay tanto '.' como ','
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            # Formato ES: 12.500,50
            s = s.replace(".", "").replace(",", ".")
        else:
            # Formato EN: 12,500.50
            s = s.replace(",", "")
    elif "," in s:
        # Si hay una única coma y 1-2 decimales -> decimal ES; si hay múltiples o 3 dígitos tras coma -> miles o decimal
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) <= 2:
            s = s.replace(",", ".")
        elif len(parts) == 2 and len(parts[1]) == 3 and len(parts[0].lstrip("-")) <= 3:
            # Ambiguo, tratamos coma única como decimal si no hay puntos
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")

    try:
        parsed = Decimal(s)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Importe no numérico: '{raw_val}'") from exc
    return _validate_finite_decimal(parsed, raw_val)


def parse_and_validate_baseline_excel(
    file_obj: Any,
    expected_months: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Valida y parsea en RAM un archivo `.xlsx` sin persistir nada en base de datos.
    Devuelve preview estructurado con `file_sha256`, `months`, `cell_errors`, `warnings`.
    """
    expected_months = expected_months or get_target_three_months()
    filename = getattr(file_obj, "name", "upload.xlsx")

    file_size = getattr(file_obj, "size", None)
    if isinstance(file_size, int) and file_size > MAX_COMPRESSED_BYTES:
        _raise_excel_error(
            "file_too_large",
            "El archivo supera el límite máximo permitido de 2 MB.",
        )

    if hasattr(file_obj, "seek"):
        file_obj.seek(0)
    raw_bytes = file_obj.read(MAX_COMPRESSED_BYTES + 1)
    if isinstance(raw_bytes, str):
        raw_bytes = raw_bytes.encode("utf-8")
    if len(raw_bytes) > MAX_COMPRESSED_BYTES:
        _raise_excel_error(
            "file_too_large",
            "El archivo supera el límite máximo permitido de 2 MB.",
        )

    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    _validate_zip_container(raw_bytes, filename)

    try:
        wb = openpyxl.load_workbook(BytesIO(raw_bytes), read_only=True, data_only=False)
    except Exception as exc:
        logger.warning("Failed to open uploaded workbook: %s", exc)
        _raise_excel_error("corrupt_workbook", "No se pudo abrir el libro Excel (.xlsx inválido o corrupto).")

    try:
        if "Resumen_3_Meses" not in wb.sheetnames:
            _raise_excel_error(
                "missing_sheet",
                "La plantilla debe contener la hoja 'Resumen_3_Meses'.",
            )
        ws = wb["Resumen_3_Meses"]

        # Leer hasta un máximo acotado de filas/columnas de Resumen_3_Meses
        all_rows = list(ws.iter_rows(max_row=200, max_col=20, values_only=False))
    finally:
        wb.close()

    # Localizar fila de cabeceras (busca 'Clave_Tecnica' o 'Concepto')
    header_row_idx: int | None = None
    col_map: dict[str, int] = {}
    month_col_indices: dict[int, int] = {}  # m_idx (0,1,2) -> col_idx (0-based)

    for r_idx, row in enumerate(all_rows):
        row_texts = [str(c.value).strip() if c.value is not None else "" for c in row]
        # Verificar anti-PII y anti-formula en cabeceras
        for c in row:
            if c.value is not None and isinstance(c.value, str):
                _check_header_no_pii(c.value)

        lower_texts = [t.lower() for t in row_texts]
        if "clave_tecnica" in lower_texts or "concepto" in lower_texts:
            header_row_idx = r_idx
            for c_idx, text in enumerate(row_texts):
                h_cell = row[c_idx]
                h_coord = getattr(h_cell, "coordinate", f"R{r_idx + 1}C{c_idx + 1}")
                _check_cell_formula_injection(h_cell.value, getattr(h_cell, "data_type", None), h_coord)
                t_low = text.lower()
                if t_low == "clave_tecnica":
                    col_map["key"] = c_idx
                elif t_low == "concepto":
                    col_map["concept"] = c_idx
                else:
                    for m_idx, meta in enumerate(expected_months):
                        if (
                            meta["period_key"] in text
                            or meta["short_label"].lower() in t_low
                            or meta["label"].lower() in t_low
                            or meta["slot"].lower() in t_low
                        ):
                            month_col_indices[m_idx] = c_idx
            break

    if header_row_idx is None or "key" not in col_map:
        _raise_excel_error(
            "invalid_template_structure",
            "Estructura de plantilla no reconocida: falta la cabecera 'Clave_Tecnica'.",
        )

    # Fallback posicional si las columnas D/E/F fueron renombradas conservando el orden M-3, M-2, M-1
    if len(month_col_indices) < 3:
        key_col = col_map["key"]
        for m_idx in range(3):
            if m_idx not in month_col_indices:
                candidate_col = key_col + 1 + m_idx
                month_col_indices[m_idx] = candidate_col

    # Inicializar diccionarios de los 3 meses
    parsed_months: list[dict[str, Any]] = [
        {
            "period_year": meta["period_year"],
            "period_month": meta["period_month"],
            "period_key": meta["period_key"],
            "label": meta["label"],
            "source": "EXCEL_IMPORT",
            "status": "DRAFT",
            "opening_days": 26,
        }
        for meta in expected_months
    ]

    cell_errors: list[dict[str, Any]] = []
    concept_col = col_map.get("concept")
    key_col = col_map["key"]

    for r_offset, row in enumerate(all_rows[header_row_idx + 1:], start=header_row_idx + 2):
        # Verificar todas las celdas no-Media_3M por fórmula o PII en etiquetas
        if concept_col is not None and concept_col < len(row):
            c_concept = row[concept_col]
            c_coord = getattr(c_concept, "coordinate", f"R{r_offset}C{concept_col + 1}")
            _check_cell_formula_injection(c_concept.value, getattr(c_concept, "data_type", None), c_coord)
            if isinstance(c_concept.value, str):
                _check_header_no_pii(c_concept.value)

        if key_col >= len(row):
            continue
        c_key = row[key_col]
        k_coord = getattr(c_key, "coordinate", f"R{r_offset}C{key_col + 1}")
        _check_cell_formula_injection(c_key.value, getattr(c_key, "data_type", None), k_coord)
        tech_key = str(c_key.value or "").strip()
        if not tech_key or tech_key not in VALID_TECHNICAL_KEYS:
            continue

        for m_idx, col_idx in month_col_indices.items():
            if col_idx >= len(row):
                continue
            cell = row[col_idx]
            coord = getattr(cell, "coordinate", f"R{r_offset}C{col_idx + 1}")
            _check_cell_formula_injection(cell.value, cell.data_type, coord)

            if cell.value is None or (isinstance(cell.value, str) and not cell.value.strip()):
                continue

            try:
                dec_val = _parse_es_en_decimal(cell.value)
            except ValueError as exc:
                cell_errors.append(
                    {
                        "cell": coord,
                        "field": tech_key,
                        "period": parsed_months[m_idx]["period_key"],
                        "message": str(exc),
                    }
                )
                continue

            if dec_val is None:
                continue

            if tech_key == "opening_days":
                int_val = int(dec_val)
                if dec_val != Decimal(int_val) or int_val < 1 or int_val > 31:
                    cell_errors.append(
                        {
                            "cell": coord,
                            "field": tech_key,
                            "period": parsed_months[m_idx]["period_key"],
                            "message": f"opening_days debe ser un entero entre 1 y 31 (recibido: {cell.value}).",
                        }
                    )
                else:
                    parsed_months[m_idx][tech_key] = int_val
            elif tech_key in ECONOMIC_NON_NEGATIVE_FIELDS and dec_val < Decimal("0.00"):
                cell_errors.append(
                    {
                        "cell": coord,
                        "field": tech_key,
                        "period": parsed_months[m_idx]["period_key"],
                        "message": f"El importe no puede ser negativo ({dec_val}).",
                    }
                )
            elif tech_key in ALL_ECONOMIC_DECIMAL_FIELDS:
                parsed_months[m_idx][tech_key] = str(dec_val)

    warnings: list[dict[str, Any]] = []
    for m_dict in parsed_months:
        warnings.extend(compute_soft_warnings(m_dict))

    return {
        "file_sha256": file_sha256,
        "months": parsed_months,
        "cell_errors": cell_errors,
        "warnings": warnings,
        "has_errors": bool(cell_errors),
    }
