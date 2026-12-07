"""
finance/tests_baseline.py
-------------------------
Tests exhaustivos de Fases 1 y 2 para el módulo híbrido:
  - Onboarding & Carga Manual Histórica (Últimos 3 Meses)
  - Inmutabilidad append-only de MonthlyBaselineAuditLog
  - Discriminadores Anti-HERMES (SELF_DECLARED_BASELINE, is_fiscal_auditable=False)
  - Cero contaminación de Invoice y Billing/ProcessingUsage
  - Motor Excel .xlsx 100% seguro (Anti-XXE, Anti-ZipBomb, Anti-Macro, Anti-ExternalLink, CWE-1236, Anti-PII)
  - Reglas contables, 4 Nudges Día 1 idempotentes, RBAC, Anti-IDOR y plan FREE permitido
"""

from __future__ import annotations

import zipfile
from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Any

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.test import TestCase
from rest_framework import status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APIClient

from ai_core.models import DashboardSnapshot
from billing.models import ProcessingUsage
from finance.models import (
    Alert,
    Invoice,
    MonthlyBaselineAuditLog,
    MonthlyFinancialBaseline,
)
from finance.services.baseline_excel import (
    MAX_COMPRESSED_BYTES,
    build_baseline_template_xlsx,
    parse_and_validate_baseline_excel,
    sanitize_excel_cell,
)
from finance.services.baseline_service import (
    BASELINE_ALERT_MARKER,
    compute_soft_warnings,
    get_target_three_months,
)
from users.models import CustomUser, Restaurant


def _build_minimal_xlsx_bytes(mutator=None) -> bytes:
    """Construye una plantilla .xlsx válida y permite mutar el workbook antes de serializar."""
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Resumen_3_Meses"
    months = get_target_three_months()
    ws.append(["Bloque", "Concepto", "Clave_Tecnica", months[0]["period_key"], months[1]["period_key"], months[2]["period_key"]])
    ws.append(["1. Ingresos", "Ventas Netas", "total_sales", 20000, 21000, 22000])
    ws.append(["2. Compras", "Compras F&B", "fb_purchases", 6000, 6300, 6600])
    ws.append(["2. Compras", "Variación Existencias", "inventory_variation", -250.5, 100, 0])
    ws.append(["3. Personal", "Salarios Brutos", "labor_gross_salaries", 4500, 4500, 4500])
    ws.append(["3. Personal", "SS Empresa", "labor_social_security", 1395, 1395, 1395])
    ws.append(["4. Costes Fijos", "Alquiler", "fixed_rent_costs", 2000, 2000, 2000])
    ws.append(["6. Tesorería", "Días Apertura", "opening_days", 26, 26, 27])
    if mutator:
        mutator(wb, ws, months)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rewrite_zip_bytes(raw_xlsx: bytes, extra_files: dict[str, bytes] | None = None, replace_files: dict[str, bytes] | None = None) -> bytes:
    """Reempaqueta un .xlsx en RAM inyectando o reemplazando entradas ZIP para tests de seguridad."""
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(raw_xlsx), "r") as zin, zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if replace_files and item.filename in replace_files:
                data = replace_files[item.filename]
            zout.writestr(item.filename, data)
        if extra_files:
            for name, content in extra_files.items():
                zout.writestr(name, content)
    return out.getvalue()


class BaselineModelAndWindowTests(TestCase):
    def setUp(self):
        self.owner = CustomUser.objects.create_user(
            email="owner_model@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_plan="FREE",
        )
        self.restaurant = Restaurant.objects.create(
            name="=CMD_Malicious_Name",
            owner=self.owner,
            tax_id="B12345678",
        )

    def test_target_three_months_year_crossing_and_local_window(self):
        jan_months = get_target_three_months(date(2026, 1, 15))
        self.assertEqual(
            [(m["period_year"], m["period_month"]) for m in jan_months],
            [(2025, 10), (2025, 11), (2025, 12)],
        )
        self.assertEqual([m["slot"] for m in jan_months], ["M-3", "M-2", "M-1"])

        nov_months = get_target_three_months(date(2026, 11, 12))
        self.assertEqual(
            [(m["period_year"], m["period_month"]) for m in nov_months],
            [(2026, 8), (2026, 9), (2026, 10)],
        )

    def test_anti_hermes_discriminators_immutable_on_save(self):
        months = get_target_three_months()
        b = MonthlyFinancialBaseline.objects.create(
            restaurant=self.restaurant,
            period_year=months[0]["period_year"],
            period_month=months[0]["period_month"],
            total_sales=Decimal("18000.00"),
            fb_purchases=Decimal("5400.00"),
            data_trust_tier="VERIFIED",
            is_fiscal_auditable=True,
        )
        b.refresh_from_db()
        self.assertEqual(b.data_trust_tier, MonthlyFinancialBaseline.TRUST_TIER_SELF_DECLARED)
        self.assertFalse(b.is_fiscal_auditable)

        # Intentar mutar después
        b.data_trust_tier = "VERIFIED"
        b.is_fiscal_auditable = True
        b.save()
        b.refresh_from_db()
        self.assertEqual(b.data_trust_tier, "SELF_DECLARED_BASELINE")
        self.assertFalse(b.is_fiscal_auditable)

    def test_audit_log_is_strictly_append_only(self):
        months = get_target_three_months()
        b = MonthlyFinancialBaseline.objects.create(
            restaurant=self.restaurant,
            period_year=months[0]["period_year"],
            period_month=months[0]["period_month"],
            total_sales=Decimal("10000.00"),
        )
        log = MonthlyBaselineAuditLog.objects.create(
            baseline=b,
            restaurant=self.restaurant,
            action=MonthlyBaselineAuditLog.Action.CREATED,
            actor_user=self.owner,
            new_state={"total_sales": "10000.00"},
        )

        # UPDATE ORM por instancia bloqueado
        log.action = MonthlyBaselineAuditLog.Action.CONFIRMED
        with self.assertRaises(PermissionError):
            log.save()

        # DELETE ORM por instancia bloqueado
        with self.assertRaises(PermissionError):
            log.delete()

        # QuerySet bulk update/delete bloqueados
        with self.assertRaises(PermissionError):
            MonthlyBaselineAuditLog.objects.filter(pk=log.pk).update(file_sha256="hacked")

        with self.assertRaises(PermissionError):
            MonthlyBaselineAuditLog.objects.filter(pk=log.pk).delete()

        self.assertEqual(MonthlyBaselineAuditLog.objects.count(), 1)


class BaselineExcelSecurityTests(TestCase):
    def setUp(self):
        self.owner = CustomUser.objects.create_user(
            email="excel_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant = Restaurant.objects.create(
            name="=2+2_Restaurante",
            owner=self.owner,
        )

    def test_template_export_sanitizes_formula_injection_and_roundtrip_import(self):
        self.assertEqual(sanitize_excel_cell(None), "")
        self.assertEqual(sanitize_excel_cell(0), "0")
        self.assertEqual(sanitize_excel_cell(Decimal("0.00")), "0.00")
        self.assertEqual(sanitize_excel_cell("\tfoo"), "'\tfoo")
        self.assertEqual(sanitize_excel_cell("\rbar"), "'\rbar")
        self.assertEqual(sanitize_excel_cell("\nbaz"), "'\nbaz")
        self.assertEqual(sanitize_excel_cell("=SUM(A1:A2)"), "'=SUM(A1:A2)")
        self.assertEqual(sanitize_excel_cell("+cmd"), "'+cmd")
        self.assertEqual(sanitize_excel_cell("Restaurante Normal"), "Restaurante Normal")

        xlsx_bytes = build_baseline_template_xlsx(self.restaurant, [])
        wb = openpyxl.load_workbook(BytesIO(xlsx_bytes), data_only=False)
        self.assertIn("Resumen_3_Meses", wb.sheetnames)
        self.assertIn("Instrucciones", wb.sheetnames)
        self.assertIn("'=2+2_Restaurante", str(wb["Resumen_3_Meses"]["A1"].value))

        # Rellenar la plantilla descargada con formato ES/EN y variación negativa
        ws = wb["Resumen_3_Meses"]
        for row in ws.iter_rows(min_row=5):
            key = row[2].value
            if key == "total_sales":
                row[3].value = "25.000,50"   # formato ES
                row[4].value = "26,500.25"   # formato EN
                row[5].value = 28000
            elif key == "fb_purchases":
                row[3].value = 7500
                row[4].value = 7950
                row[5].value = 8400
            elif key == "inventory_variation":
                row[3].value = "-350,25"
        out = BytesIO()
        wb.save(out)
        wb.close()

        f = SimpleUploadedFile("plantilla_ok.xlsx", out.getvalue())
        preview = parse_and_validate_baseline_excel(f, get_target_three_months())

        self.assertFalse(preview["has_errors"])
        self.assertEqual(len(preview["file_sha256"]), 64)
        self.assertEqual(preview["months"][0]["total_sales"], "25000.50")
        self.assertEqual(preview["months"][1]["total_sales"], "26500.25")
        self.assertEqual(preview["months"][2]["total_sales"], "28000.00")
        self.assertEqual(preview["months"][0]["inventory_variation"], "-350.25")
        self.assertEqual(MonthlyFinancialBaseline.objects.count(), 0)

    def test_rejects_non_xlsx_extension_and_invalid_magic_bytes(self):
        raw = _build_minimal_xlsx_bytes()
        with self.assertRaises(Exception) as ctx1:
            parse_and_validate_baseline_excel(SimpleUploadedFile("evil.xlsm", raw))
        self.assertIn("invalid_extension", str(ctx1.exception))

        with self.assertRaises(Exception) as ctx2:
            parse_and_validate_baseline_excel(SimpleUploadedFile("fake.xlsx", b"NOTAZIP123456"))
        self.assertIn("invalid_magic_bytes", str(ctx2.exception))

    def test_rejects_oversized_file_and_zip_bomb(self):
        oversized = b"PK\x03\x04" + (b"0" * (MAX_COMPRESSED_BYTES + 10))
        with self.assertRaises(Exception) as ctx1:
            parse_and_validate_baseline_excel(SimpleUploadedFile("big.xlsx", oversized))
        self.assertIn("file_too_large", str(ctx1.exception))

        # Zip bomb por ratio de compresión (> 100:1) con payload altamente compresible
        base = _build_minimal_xlsx_bytes()
        huge_xml = b"<root>" + (b"A" * 600_000) + b"</root>"
        bomb_bytes = _rewrite_zip_bytes(base, extra_files={"xl/bloat.xml": huge_xml})
        with self.assertRaises(Exception) as ctx2:
            parse_and_validate_baseline_excel(SimpleUploadedFile("bomb.xlsx", bomb_bytes))
        self.assertIn("zip_bomb_detected", str(ctx2.exception))

    def test_rejects_too_many_zip_entries(self):
        base = _build_minimal_xlsx_bytes()
        extras = {f"xl/dummy_{i}.txt": b"x" for i in range(55)}
        many_bytes = _rewrite_zip_bytes(base, extra_files=extras)
        with self.assertRaises(Exception) as ctx:
            parse_and_validate_baseline_excel(SimpleUploadedFile("many.xlsx", many_bytes))
        self.assertIn("zip_too_many_entries", str(ctx.exception))

    def test_rejects_macros_and_external_links_and_xxe(self):
        base = _build_minimal_xlsx_bytes()

        # 1. Macros vbaProject.bin
        macro_bytes = _rewrite_zip_bytes(base, extra_files={"xl/vbaProject.bin": b"\x00\x01macro"})
        with self.assertRaises(Exception) as ctx1:
            parse_and_validate_baseline_excel(SimpleUploadedFile("macro.xlsx", macro_bytes))
        self.assertIn("forbidden_ooxml_part", str(ctx1.exception))

        # 2. External link en ruta y TargetMode="External" en .rels
        ext_bytes = _rewrite_zip_bytes(
            base,
            extra_files={
                "xl/worksheets/_rels/sheet1.xml.rels": (
                    b'<?xml version="1.0" encoding="UTF-8"?>'
                    b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/externalLink" '
                    b'Target="https://evil.example.com/leak" TargetMode="External"/>'
                    b"</Relationships>"
                )
            },
        )
        with self.assertRaises(Exception) as ctx2:
            parse_and_validate_baseline_excel(SimpleUploadedFile("ext.xlsx", ext_bytes))
        self.assertIn("external_link_detected", str(ctx2.exception))

        # 3. XXE <!DOCTYPE / <!ENTITY
        xxe_bytes = _rewrite_zip_bytes(
            base,
            extra_files={
                "xl/evil.xml": (
                    b'<?xml version="1.0"?>'
                    b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
                    b"<foo>&xxe;</foo>"
                )
            },
        )
        with self.assertRaises(Exception) as ctx3:
            parse_and_validate_baseline_excel(SimpleUploadedFile("xxe.xlsx", xxe_bytes))
        self.assertIn("xxe_detected", str(ctx3.exception))

    def test_rejects_formula_injection_and_pii_headers_and_flags_negative_cell_errors(self):
        # Fórmula =SUM(...)
        formula_bytes = _build_minimal_xlsx_bytes(lambda wb, ws, m: ws.cell(row=2, column=4, value="=SUM(1,2)"))
        with self.assertRaises(Exception) as ctx1:
            parse_and_validate_baseline_excel(SimpleUploadedFile("formula.xlsx", formula_bytes))
        self.assertIn("formula_injection_blocked", str(ctx1.exception))

        # Prefijo -cmd|
        cmd_bytes = _build_minimal_xlsx_bytes(lambda wb, ws, m: ws.cell(row=2, column=4, value="-cmd|'/C calc'!A0"))
        with self.assertRaises(Exception) as ctx2:
            parse_and_validate_baseline_excel(SimpleUploadedFile("cmd.xlsx", cmd_bytes))
        self.assertIn("formula_injection_blocked", str(ctx2.exception))

        # Cabecera PII (DNI / IBAN)
        pii_bytes = _build_minimal_xlsx_bytes(lambda wb, ws, m: ws.cell(row=1, column=7, value="DNI"))
        with self.assertRaises(Exception) as ctx3:
            parse_and_validate_baseline_excel(SimpleUploadedFile("pii.xlsx", pii_bytes))
        self.assertIn("pii_forbidden", str(ctx3.exception))

        # Importe negativo en campo no negativo -> cell_errors sin excepción fatal
        neg_bytes = _build_minimal_xlsx_bytes(lambda wb, ws, m: ws.cell(row=2, column=4, value=-500))
        preview = parse_and_validate_baseline_excel(SimpleUploadedFile("neg.xlsx", neg_bytes))
        self.assertTrue(preview["has_errors"])
        self.assertEqual(len(preview["cell_errors"]), 1)
        self.assertEqual(preview["cell_errors"][0]["field"], "total_sales")


class BaselineAPIEndpointsAndNudgesTests(TestCase):
    client: Any

    def setUp(self):
        self.client: Any = APIClient()
        self.owner_a = CustomUser.objects.create_user(
            email="owner_a_base@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_a = Restaurant.objects.create(
            name="Bistro Alfa",
            owner=self.owner_a,
            tax_id="B11111111",
            is_pro=True,
        )

        self.staff_a = CustomUser.objects.create_user(
            email="staff_a_base@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
        )
        self.restaurant_a.staff_members.add(self.staff_a)

        self.owner_b = CustomUser.objects.create_user(
            email="owner_b_base@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_b = Restaurant.objects.create(
            name="Tasca Beta",
            owner=self.owner_b,
            tax_id="B22222222",
            is_pro=True,
        )

        self.orphan_owner = CustomUser.objects.create_user(
            email="orphan_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )

    def _months_payload(self, high_prime_and_deficit=True):
        targets = get_target_three_months()
        rows = []
        for _idx, m in enumerate(targets):
            if high_prime_and_deficit:
                rows.append(
                    {
                        "period_year": m["period_year"],
                        "period_month": m["period_month"],
                        "source": "MANUAL_WEB",
                        "opening_days": 26,
                        "total_sales": "20000.00",
                        "iva_repercutido": "2000.00",
                        "fb_purchases": "9000.00",         # 45% Food Cost
                        "estimated_waste": "0.00",         # Dispara merma oculta
                        "labor_gross_salaries": "5000.00",
                        "labor_social_security": "1550.00", # 31% SS -> total labor 6550 (32.75%) -> Prime 77.75%
                        "fixed_rent_costs": "4500.00",
                        "electricity_cost": "1000.00",
                    }
                )
            else:
                rows.append(
                    {
                        "period_year": m["period_year"],
                        "period_month": m["period_month"],
                        "source": "MANUAL_WEB",
                        "opening_days": 26,
                        "total_sales": "35000.00",
                        "iva_repercutido": "3500.00",
                        "fb_purchases": "9500.00",         # ~27.1%
                        "estimated_waste": "300.00",       # ~3.1% -> sin alerta de merma
                        "labor_gross_salaries": "7000.00",
                        "labor_social_security": "2170.00", # Prime ~53.3%
                        "fixed_rent_costs": "2000.00",
                        "electricity_cost": "600.00",
                    }
                )
        return rows

    def test_get_hydrated_baseline_requires_pro_under_opcion_a_blindada(self):
        free_owner = CustomUser.objects.create_user(
            email="free_base@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_plan="FREE",
        )
        Restaurant.objects.create(
            name="Bistro Free",
            owner=free_owner,
            tax_id="B99900011",
            is_pro=False,
        )
        self.client.force_authenticate(user=free_owner)
        res_free = self.client.get("/api/v1/finance/baseline/")
        self.assertEqual(res_free.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.owner_a)
        res = self.client.get("/api/v1/finance/baseline/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["historical_onboarding_status"], "PENDING")
        self.assertEqual(res.data["data_trust_tier"], "SELF_DECLARED_BASELINE")
        self.assertFalse(res.data["is_fiscal_auditable"])
        self.assertEqual(len(res.data["months"]), 3)
        self.assertEqual([m["slot"] for m in res.data["months"]], ["M-3", "M-2", "M-1"])

    def test_soft_warnings_rules(self):
        targets = get_target_three_months()
        warnings = compute_soft_warnings(
            {
                "period_year": targets[0]["period_year"],
                "period_month": targets[0]["period_month"],
                "total_sales": "10000.00",
                "iva_repercutido": "2100.00",        # 21% fuera de 8-12%
                "fb_purchases": "5500.00",           # 55% > 50%
                "labor_gross_salaries": "2500.00",
                "labor_social_security": "200.00",   # 8% fuera de 26-38%
                "fixed_rent_costs": "2000.00",
                "tax_mod_115": "100.00",             # 5% != 19%+-1%
                "estimated_waste": "0.00",           # 0 -> merma info
            }
        )
        codes = {w["code"] for w in warnings}
        self.assertIn("SS_RATIO_OUT_OF_RANGE", codes)
        self.assertIn("IVA_RATIO_OUT_OF_RANGE", codes)
        self.assertIn("FOOD_COST_ANOMALY", codes)
        self.assertIn("PRIME_COST_HIGH", codes)
        self.assertIn("MOD_115_RENT_MISMATCH", codes)
        self.assertIn("WASTE_ZERO_ESTIMATE", codes)

    def test_pii_rejected_in_json_payload(self):
        self.client.force_authenticate(user=self.owner_a)
        payload = {
            "mode": "DRAFT",
            "months": [
                {
                    **self._months_payload()[0],
                    "employee_name": "Juan Pérez",
                    "dni": "12345678A",
                }
            ],
        }
        res = self.client.put("/api/v1/finance/baseline/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(MonthlyFinancialBaseline.objects.count(), 0)

    def test_quick_estimate_confirm_audit_nudges_idempotency_and_zero_contamination(self):
        self.client.force_authenticate(user=self.owner_a)

        # 1. Camino B: Quick estimate (60s) -> crea borradores sin confirmar ni contaminar Invoice/Billing
        res_qe = self.client.post(
            "/api/v1/finance/baseline/quick-estimate/",
            {"avg_monthly_sales": "28000.00", "staff_count": 4},
            format="json",
        )
        self.assertEqual(res_qe.status_code, status.HTTP_200_OK)
        self.assertEqual(MonthlyFinancialBaseline.objects.filter(restaurant=self.restaurant_a, status="DRAFT").count(), 3)
        self.restaurant_a.refresh_from_db()
        self.assertEqual(self.restaurant_a.historical_onboarding_status, "PENDING")

        # 2. Import Excel Preview -> 0 escrituras en BD
        xlsx_bytes = build_baseline_template_xlsx(self.restaurant_a, [])
        upload = SimpleUploadedFile("preview.xlsx", xlsx_bytes)
        res_prev = self.client.post("/api/v1/finance/baseline/import-excel/", {"file": upload}, format="multipart")
        self.assertEqual(res_prev.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_prev.data["file_sha256"]), 64)
        # Sigue habiendo solo los 3 DRAFT del quick-estimate
        self.assertEqual(MonthlyFinancialBaseline.objects.filter(restaurant=self.restaurant_a, source="EXCEL_IMPORT").count(), 0)

        # 3. Confirmar con datos de estrés -> COMPLETED + DashboardSnapshot + 4 Nudges Día 1
        res_conf = self.client.put(
            "/api/v1/finance/baseline/",
            {"mode": "CONFIRMED", "months": self._months_payload(high_prime_and_deficit=True)},
            format="json",
        )
        self.assertEqual(res_conf.status_code, status.HTTP_200_OK)
        self.restaurant_a.refresh_from_db()
        self.assertEqual(self.restaurant_a.historical_onboarding_status, "COMPLETED")
        self.assertEqual(len(res_conf.data["nudges_generated"]), 4)

        active_alerts = Alert.objects.filter(
            restaurant=self.restaurant_a,
            is_dismissed=False,
            description__contains=BASELINE_ALERT_MARKER,
        )
        self.assertEqual(active_alerts.count(), 4)
        self.assertEqual(
            set(active_alerts.values_list("type", flat=True)),
            {
                Alert.AlertType.PRIME_COST_HIGH,
                Alert.AlertType.BREAK_EVEN_DEFICIT,
                Alert.AlertType.AEAT_TAX_RESERVE,
                Alert.AlertType.MERMA_RISK,
            },
        )
        self.assertTrue(DashboardSnapshot.objects.filter(restaurant=self.restaurant_a).exists())

        # 4. Re-confirmar / recalcular -> Idempotencia (no duplica alertas)
        res_recalc = self.client.post("/api/v1/finance/baseline/recalculate/")
        self.assertEqual(res_recalc.status_code, status.HTTP_200_OK)
        self.assertEqual(
            Alert.objects.filter(
                restaurant=self.restaurant_a,
                is_dismissed=False,
                description__contains=BASELINE_ALERT_MARKER,
            ).count(),
            4,
        )

        # 5. Actualizar con datos saludables -> descarta alertas de Prime Cost, Break-even y Merma
        res_healthy = self.client.put(
            "/api/v1/finance/baseline/",
            {"mode": "CONFIRMED", "months": self._months_payload(high_prime_and_deficit=False)},
            format="json",
        )
        self.assertEqual(res_healthy.status_code, status.HTTP_200_OK)
        remaining_types = set(
            Alert.objects.filter(
                restaurant=self.restaurant_a,
                is_dismissed=False,
                description__contains=BASELINE_ALERT_MARKER,
            ).values_list("type", flat=True)
        )
        self.assertEqual(remaining_types, {Alert.AlertType.AEAT_TAX_RESERVE})

        # 6. Cero contaminación de Invoice y ProcessingUsage
        self.assertEqual(Invoice.objects.count(), 0)
        self.assertEqual(ProcessingUsage.objects.count(), 0)
        # Logs inmutables registrados
        self.assertGreaterEqual(MonthlyBaselineAuditLog.objects.filter(restaurant=self.restaurant_a).count(), 6)

    def test_skip_endpoint_transitions_pending_only(self):
        self.client.force_authenticate(user=self.owner_a)
        res = self.client.post("/api/v1/finance/baseline/skip/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["historical_onboarding_status"], "SKIPPED")

        # Si confirma luego, pasa a COMPLETED y skip no vuelve a sobreescribirlo
        self.client.put(
            "/api/v1/finance/baseline/",
            {"mode": "CONFIRMED", "months": self._months_payload(high_prime_and_deficit=False)},
            format="json",
        )
        res2 = self.client.post("/api/v1/finance/baseline/skip/")
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.data["historical_onboarding_status"], "COMPLETED")

    def test_rbac_staff_blocked_on_mutations_and_tenant_isolation_and_orphan_owner(self):
        # STAFF puede leer GET /baseline/ y GET /template/
        self.client.force_authenticate(user=self.staff_a)
        self.assertEqual(self.client.get("/api/v1/finance/baseline/").status_code, status.HTTP_200_OK)
        res_tpl = self.client.get("/api/v1/finance/baseline/template/")
        self.assertEqual(res_tpl.status_code, status.HTTP_200_OK)
        self.assertEqual(
            res_tpl["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        # STAFF bloqueado (403) en cualquier mutación
        self.assertEqual(
            self.client.put(
                "/api/v1/finance/baseline/",
                {"mode": "DRAFT", "months": self._months_payload()},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.post("/api/v1/finance/baseline/skip/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post(
                "/api/v1/finance/baseline/quick-estimate/",
                {"avg_monthly_sales": "20000", "staff_count": 3},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.post("/api/v1/finance/baseline/recalculate/").status_code, status.HTTP_403_FORBIDDEN)

        # Orphan OWNER sin restaurante -> 403
        self.client.force_authenticate(user=self.orphan_owner)
        self.assertEqual(self.client.get("/api/v1/finance/baseline/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.put(
                "/api/v1/finance/baseline/",
                {"mode": "DRAFT", "months": self._months_payload()},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Anti-IDOR entre Tenant A y Tenant B
        self.client.force_authenticate(user=self.owner_a)
        self.client.put(
            "/api/v1/finance/baseline/",
            {"mode": "CONFIRMED", "months": self._months_payload(high_prime_and_deficit=True)},
            format="json",
        )
        self.client.force_authenticate(user=self.owner_b)
        res_b = self.client.get("/api/v1/finance/baseline/")
        self.assertEqual(res_b.status_code, status.HTTP_200_OK)
        self.assertEqual(res_b.data["historical_onboarding_status"], "PENDING")
        self.assertTrue(all(not m["exists_in_db"] for m in res_b.data["months"]))
        self.assertEqual(Alert.objects.filter(restaurant=self.restaurant_b).count(), 0)

    def test_draft_put_on_confirmed_month_updates_snapshot_nudges_and_audit_log(self):
        self.client.force_authenticate(user=self.owner_a)

        # 1. Confirmación inicial con Prime Cost alto -> 4 alertas y snapshot ~20.000 €/mes
        res_conf = self.client.put(
            "/api/v1/finance/baseline/",
            {"mode": "CONFIRMED", "months": self._months_payload(high_prime_and_deficit=True)},
            format="json",
        )
        self.assertEqual(res_conf.status_code, status.HTTP_200_OK)
        snap_before = (
            DashboardSnapshot.objects.filter(restaurant=self.restaurant_a)
            .order_by("-calculated_at")
            .first()
        )
        self.assertIsNotNone(snap_before)
        assert snap_before is not None
        self.assertEqual(snap_before.total_revenue, Decimal("20000.00"))
        self.assertEqual(
            Alert.objects.filter(
                restaurant=self.restaurant_a,
                is_dismissed=False,
                description__contains=BASELINE_ALERT_MARKER,
            ).count(),
            4,
        )

        # 2. Guardar con mode="DRAFT" sobre meses ya CONFIRMED usando cifras saludables
        logs_before = MonthlyBaselineAuditLog.objects.filter(restaurant=self.restaurant_a).count()
        res_draft = self.client.put(
            "/api/v1/finance/baseline/",
            {"mode": "DRAFT", "months": self._months_payload(high_prime_and_deficit=False)},
            format="json",
        )
        self.assertEqual(res_draft.status_code, status.HTTP_200_OK)
        self.assertTrue(all(m["status"] == "CONFIRMED" for m in res_draft.data["months"]))

        # Audit log debe registrar UPDATED_AFTER_CONFIRM (no DRAFT_SAVED)
        new_logs = list(
            MonthlyBaselineAuditLog.objects.filter(restaurant=self.restaurant_a)
            .order_by("created_at")[logs_before:]
        )
        self.assertEqual(len(new_logs), 3)
        self.assertTrue(
            all(log.action == MonthlyBaselineAuditLog.Action.UPDATED_AFTER_CONFIRM for log in new_logs)
        )

        # DashboardSnapshot y Alert nudges deben haberse actualizado con los nuevos valores
        snap_after = (
            DashboardSnapshot.objects.filter(restaurant=self.restaurant_a)
            .order_by("-calculated_at")
            .first()
        )
        self.assertIsNotNone(snap_after)
        assert snap_after is not None and snap_after.food_cost_ratio is not None
        self.assertEqual(snap_after.total_revenue, Decimal("35000.00"))
        self.assertLess(Decimal(str(snap_after.food_cost_ratio)), Decimal("30.00"))

        remaining_types = set(
            Alert.objects.filter(
                restaurant=self.restaurant_a,
                is_dismissed=False,
                description__contains=BASELINE_ALERT_MARKER,
            ).values_list("type", flat=True)
        )
        self.assertEqual(remaining_types, {Alert.AlertType.AEAT_TAX_RESERVE})

    def test_api_rejects_nan_infinity_overflow_bool_non_dict_depth_and_duplicates(self):
        self.client.force_authenticate(user=self.owner_a)
        base_months = self._months_payload(high_prime_and_deficit=False)

        # 1. IEEE-754 NaN / Infinity y desbordamiento de >12 dígitos -> HTTP 400 (nunca 500)
        for bad_val in ("NaN", "Infinity", "-Infinity", "9999999999999.00", True):
            payload_months = [dict(base_months[0]), dict(base_months[1]), dict(base_months[2])]
            payload_months[0]["total_sales"] = bad_val
            res = self.client.put(
                "/api/v1/finance/baseline/",
                {"mode": "CONFIRMED", "months": payload_months},
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST, msg=f"Failed for {bad_val!r}")

        # 2. Booleano en opening_days -> HTTP 400
        bad_days_months = [dict(base_months[0]), dict(base_months[1]), dict(base_months[2])]
        bad_days_months[0]["opening_days"] = True
        self.assertEqual(
            self.client.put(
                "/api/v1/finance/baseline/",
                {"mode": "CONFIRMED", "months": bad_days_months},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 3. Elemento no-dict en months -> HTTP 400
        self.assertEqual(
            self.client.put(
                "/api/v1/finance/baseline/",
                {"mode": "DRAFT", "months": ["not-a-dict"]},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 4. Más de 3 meses -> HTTP 400
        four_months = list(base_months) + [dict(base_months[0], period_month=1, period_year=2020)]
        self.assertEqual(
            self.client.put(
                "/api/v1/finance/baseline/",
                {"mode": "DRAFT", "months": four_months},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 5. Periodos duplicados en el mismo payload -> HTTP 400
        dup_months = [dict(base_months[0]), dict(base_months[0])]
        self.assertEqual(
            self.client.put(
                "/api/v1/finance/baseline/",
                {"mode": "DRAFT", "months": dup_months},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 6. Profundidad JSON > 16 -> HTTP 400
        deep: dict = {"leaf": 1}
        for _ in range(20):
            deep = {"nested": deep}
        deep_months = [dict(base_months[0]), dict(base_months[1]), dict(base_months[2])]
        deep_months[0]["extra_nested"] = deep
        self.assertEqual(
            self.client.put(
                "/api/v1/finance/baseline/",
                {"mode": "DRAFT", "months": deep_months},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 7. QuickEstimate con overflow o NaN -> HTTP 400
        self.assertEqual(
            self.client.post(
                "/api/v1/finance/baseline/quick-estimate/",
                {"avg_monthly_sales": "9999999999999.00", "staff_count": 3},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_excel_security_zip_spoof_macrosheets_dde_nan_and_no_trace_leak(self):
        # 1. DDE / cmd| sanitización en export y bloqueo en import (sin romper título con '|')
        self.assertEqual(sanitize_excel_cell("cmd|/c calc"), "'cmd|/c calc")
        self.assertEqual(sanitize_excel_cell("MSEXCEL|'\\foo'!bar"), "'MSEXCEL|'\\foo'!bar")
        self.assertEqual(
            sanitize_excel_cell("Simbionte — Carga Histórica 3 Meses | Restaurante"),
            "Simbionte — Carga Histórica 3 Meses | Restaurante",
        )

        dde_xlsx = _build_minimal_xlsx_bytes(lambda wb, ws, m: ws.__setitem__("D2", "cmd|/c calc"))
        with self.assertRaises(DRFValidationError) as ctx_dde:
            parse_and_validate_baseline_excel(SimpleUploadedFile("dde.xlsx", dde_xlsx))
        self.assertIn("formula_injection_blocked", str(ctx_dde.exception))

        # 2. Marcador prohibido xl/macrosheets/sheet1.xml
        base_xlsx = _build_minimal_xlsx_bytes()
        macro_buf = BytesIO()
        with zipfile.ZipFile(BytesIO(base_xlsx), "r") as zin, zipfile.ZipFile(macro_buf, "w") as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("xl/macrosheets/sheet1.xml", b"<worksheet/>")
        with self.assertRaises(DRFValidationError) as ctx_macro:
            parse_and_validate_baseline_excel(SimpleUploadedFile("macro.xlsx", macro_buf.getvalue()))
        self.assertIn("forbidden_ooxml_part", str(ctx_macro.exception))

        # 3. Rechazo pre-lectura por atributo .size > MAX_COMPRESSED_BYTES (sin leer stream)
        class _OversizedDummyFile:
            name = "huge.xlsx"
            size = MAX_COMPRESSED_BYTES + 1
            read_called = False

            def seek(self, _pos):
                pass

            def read(self, _n=-1):
                self.read_called = True
                return b""

        dummy = _OversizedDummyFile()
        with self.assertRaises(DRFValidationError) as ctx_size:
            parse_and_validate_baseline_excel(dummy)
        self.assertIn("file_too_large", str(ctx_size.exception))
        self.assertFalse(dummy.read_called)

        # 4. Spoofed ZIP header / consumo real > 10 MB descomprimido o CRC inválido detectado en streaming
        import os
        import struct

        real_payload = (os.urandom(16384) * 704)[: 11 * 1024 * 1024]  # ~11 MB
        spoof_buf = BytesIO()
        with zipfile.ZipFile(spoof_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("payload.txt", real_payload)
        raw_zip = bytearray(spoof_buf.getvalue())
        self.assertLess(len(raw_zip), MAX_COMPRESSED_BYTES)
        packed_real_size = struct.pack("<I", len(real_payload))
        packed_fake_size = struct.pack("<I", 10)
        patched_zip = bytes(raw_zip).replace(packed_real_size, packed_fake_size)
        with self.assertRaises(DRFValidationError) as ctx_bomb:
            parse_and_validate_baseline_excel(SimpleUploadedFile("spoof.xlsx", patched_zip))
        self.assertTrue(
            "zip_uncompressed_too_large" in str(ctx_bomb.exception)
            or "corrupt_zip_entry" in str(ctx_bomb.exception)
        )

        # 4b. Spoofed ZIP header con file_size inflado (ratio < 100 y CRC válido sobre flujo real) -> zip_header_mismatch
        small_payload = os.urandom(2048)
        mismatch_buf = BytesIO()
        with zipfile.ZipFile(mismatch_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("small.txt", small_payload)
        patched_small = mismatch_buf.getvalue().replace(
            struct.pack("<I", len(small_payload)),
            struct.pack("<I", len(small_payload) + 500),
        )
        with self.assertRaises(DRFValidationError) as ctx_mismatch:
            parse_and_validate_baseline_excel(SimpleUploadedFile("mismatch.xlsx", patched_small))
        self.assertIn("zip_header_mismatch", str(ctx_mismatch.exception))

        # 5. Valores XML NaN / overflow en celda -> cell_errors limpios (sin crash 500)
        nan_xlsx = _build_minimal_xlsx_bytes(lambda wb, ws, m: ws.__setitem__("D2", "NaN"))
        parsed_nan = parse_and_validate_baseline_excel(SimpleUploadedFile("nan.xlsx", nan_xlsx))
        self.assertTrue(parsed_nan["has_errors"])
        self.assertTrue(any(err["field"] == "total_sales" for err in parsed_nan["cell_errors"]))

        # 6. Archivo .xlsx corrupto con cabecera PK no filtra trazas ni excepciones internas
        self.client.force_authenticate(user=self.owner_a)
        corrupt_upload = SimpleUploadedFile("bad.xlsx", b"PK\x03\x04corrupted_not_a_real_zip_payload")
        res_bad = self.client.post(
            "/api/v1/finance/baseline/import-excel/",
            {"file": corrupt_upload},
            format="multipart",
        )
        self.assertEqual(res_bad.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn("Traceback", str(res_bad.data))
        self.assertNotIn("BadZipFile", str(res_bad.data))

    def test_orm_baseline_physical_delete_blocked_and_audit_log_protect(self):
        self.client.force_authenticate(user=self.owner_a)
        res = self.client.put(
            "/api/v1/finance/baseline/",
            {"mode": "CONFIRMED", "months": self._months_payload(high_prime_and_deficit=False)},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        baseline = MonthlyFinancialBaseline.objects.filter(restaurant=self.restaurant_a).first()
        self.assertIsNotNone(baseline)
        assert baseline is not None

        # Borrado físico directo en instancia bloqueado
        with self.assertRaises(PermissionError):
            baseline.delete()

        # Borrado en cascada / queryset bloqueado por PROTECT en MonthlyBaselineAuditLog.baseline
        with self.assertRaises(ProtectedError):
            MonthlyFinancialBaseline.objects.filter(pk=baseline.pk).delete()


