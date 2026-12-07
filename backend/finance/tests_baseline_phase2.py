"""
finance/tests_baseline_phase2.py
--------------------------------
Tests exhaustivos de Fase 2 para el módulo Baseline 3 Meses:
  - Hito 1: Magic Link Temporal para Gestoría (72h, uso único, Zero-Data-Leak,
            anti-sobrescritura 409, throttling 10/min, rate-limit 5/24h, Anti-PII, RBAC/IDOR)
  - Hito 2: Webhook saliente n8n via Celery on_commit (`baseline.skipped`),
            firma HMAC-SHA256 exacta con `data=raw_body`, campo `timestamp` COO,
            respeto opt-out WhatsApp, y endpoint M2M `recovery-status/` fail-closed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import openpyxl
from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from ai_core.models import AIEngineConfig, DashboardSnapshot
from billing.models import ProcessingUsage
from finance.models import (
    AdvisorBaselineLink,
    Alert,
    BankConnection,
    Invoice,
    MonthlyBaselineAuditLog,
    MonthlyFinancialBaseline,
)
from finance.services.baseline_service import get_target_three_months
from finance.tasks import send_baseline_skipped_webhook_task
from pos_integrations.models import POSConnection
from users.models import CustomUser, Restaurant


def _build_valid_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Resumen_3_Meses"
    months = get_target_three_months()
    ws.append([
        "Bloque",
        "Concepto",
        "Clave_Tecnica",
        months[0]["period_key"],
        months[1]["period_key"],
        months[2]["period_key"],
    ])
    ws.append(["1. Ingresos", "Ventas Netas", "total_sales", 24000, 25000, 26000])
    ws.append(["2. Compras", "Compras F&B", "fb_purchases", 7200, 7500, 7800])
    ws.append(["3. Personal", "Salarios Brutos", "labor_gross_salaries", 5500, 5500, 5600])
    ws.append(["3. Personal", "SS Empresa", "labor_social_security", 1700, 1700, 1730])
    ws.append(["4. Costes Fijos", "Alquiler", "fixed_rent_costs", 2100, 2100, 2100])
    ws.append(["6. Tesorería", "Días Apertura", "opening_days", 26, 26, 27])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


class Phase2BaseTestCase(TestCase):
    owner_client: Any
    staff_client: Any
    other_client: Any
    anon_client: Any

    def setUp(self):
        cache.clear()
        self.owner = CustomUser.objects.create_user(
            email="owner_p2@simbionte.net",
            password="StrongPassword123!",
            first_name="Carlos",
            last_name="Gómez",
            phone="+34611223344",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant = Restaurant.objects.create(
            owner=self.owner,
            name="Taberna Simbionte",
            tax_id="B99887766",
            historical_onboarding_status=Restaurant.HistoricalOnboardingStatus.PENDING,
        )
        self.staff = CustomUser.objects.create_user(
            email="staff_p2@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
        )
        self.restaurant.staff_members.add(self.staff)

        self.other_owner = CustomUser.objects.create_user(
            email="other_owner_p2@simbionte.net",
            password="StrongPassword123!",
            phone="+34699887766",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.other_restaurant = Restaurant.objects.create(
            owner=self.other_owner,
            name="Otro Bar S.L.",
            tax_id="B11223344",
        )

        self.owner_client = APIClient()
        self.owner_client.force_authenticate(user=self.owner)

        self.staff_client = APIClient()
        self.staff_client.force_authenticate(user=self.staff)

        self.other_client = APIClient()
        self.other_client.force_authenticate(user=self.other_owner)

        self.anon_client = APIClient()

    def _assert_portal_security_headers(self, response):
        self.assertEqual(response["Cache-Control"], "no-store, no-cache, must-revalidate")
        self.assertEqual(response["Pragma"], "no-cache")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")


class AdvisorLinkManagementTests(Phase2BaseTestCase):
    @override_settings(FRONTEND_APP_URL="https://app.simbionte.net")
    def test_c1_create_list_auto_revoke_rate_limit_rbac_and_anti_pii(self):
        # RBAC: STAFF no puede listar ni generar enlaces
        self.assertEqual(
            self.staff_client.get("/api/v1/finance/baseline/advisor-links/").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.staff_client.post(
                "/api/v1/finance/baseline/advisor-links/",
                {"advisor_label": "Asesoría Norte"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Anti-PII en advisor_label (email, IBAN, DNI, móvil)
        for bad_label in (
            "gestor@asesoria.es",
            "ES9121000418450200051332",
            "12345678Z",
            "+34 611223344",
        ):
            bad_res = self.owner_client.post(
                "/api/v1/finance/baseline/advisor-links/",
                {"advisor_label": bad_label},
                format="json",
            )
            self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Crear 1er enlace
        res1 = self.owner_client.post(
            "/api/v1/finance/baseline/advisor-links/",
            {"advisor_label": "Gestoría Centro"},
            format="json",
        )
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        token1 = res1.data["token"]
        link1_id = res1.data["id"]
        self.assertEqual(res1.data["status"], "ACTIVE")
        self.assertEqual(res1.data["advisor_url"], f"https://app.simbionte.net/advisor/baseline/{token1}")

        link1_db = AdvisorBaselineLink.objects.get(id=link1_id)
        self.assertEqual(link1_db.token_hash, hashlib.sha256(token1.encode("utf-8")).hexdigest())
        self.assertNotEqual(link1_db.token_hash, token1)
        delta = link1_db.expires_at - link1_db.created_at
        self.assertTrue(timedelta(hours=71, minutes=59) <= delta <= timedelta(hours=72, minutes=1))

        # Crear 2º enlace -> revoca automáticamente el 1º
        res2 = self.owner_client.post(
            "/api/v1/finance/baseline/advisor-links/",
            {"advisor_label": "Gestoría Centro 2"},
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        token2 = res2.data["token"]
        link1_db.refresh_from_db()
        self.assertEqual(link1_db.status, AdvisorBaselineLink.Status.REVOKED)
        self.assertIsNotNone(link1_db.revoked_at)

        # El token 1 revocado devuelve 410 inmediatamente
        s1 = self.anon_client.get(
            "/api/v1/finance/baseline/advisor-portal/session/",
            HTTP_X_ADVISOR_TOKEN=token1,
        )
        self.assertEqual(s1.status_code, status.HTTP_410_GONE)
        self._assert_portal_security_headers(s1)

        # GET /advisor-links/ nunca expone token ni token_hash
        list_res = self.owner_client.get("/api/v1/finance/baseline/advisor-links/")
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data["links"]), 2)
        for item in list_res.data["links"]:
            self.assertNotIn("token", item)
            self.assertNotIn("token_hash", item)

        # Anti-IDOR: otro restaurante no puede revocar el enlace 2
        idor_res = self.other_client.post(f"/api/v1/finance/baseline/advisor-links/{res2.data['id']}/revoke/")
        self.assertEqual(idor_res.status_code, status.HTTP_404_NOT_FOUND)

        # Crear enlaces 3, 4, 5 -> OK; el 6º en 24h -> 429
        for idx in range(3, 6):
            r = self.owner_client.post(
                "/api/v1/finance/baseline/advisor-links/",
                {"advisor_label": f"Enlace {idx}"},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_201_CREATED)

        res6 = self.owner_client.post(
            "/api/v1/finance/baseline/advisor-links/",
            {"advisor_label": "Enlace 6"},
            format="json",
        )
        self.assertEqual(res6.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(res6.data["code"], "advisor_link_rate_limit")

        # Token2 ya fue auto-revocado por enlace 3; revocar enlace 5 explícitamente via DELETE
        last_id = self.owner_client.get("/api/v1/finance/baseline/advisor-links/").data["links"][0]["id"]
        del_res = self.owner_client.delete(f"/api/v1/finance/baseline/advisor-links/{last_id}/")
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        self.assertEqual(del_res.data["status"], "REVOKED")
        self.assertEqual(
            self.anon_client.get(
                "/api/v1/finance/baseline/advisor-portal/session/",
                HTTP_X_ADVISOR_TOKEN=token2,
            ).status_code,
            status.HTTP_410_GONE,
        )


class AdvisorPortalZeroDataLeakAndSubmitTests(Phase2BaseTestCase):
    def _create_active_link(self) -> tuple[str, str]:
        res = self.owner_client.post(
            "/api/v1/finance/baseline/advisor-links/",
            {"advisor_label": "Asesoría Fiscal BCN"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        return res.data["id"], res.data["token"]

    def test_submit_returns_410_before_400_for_invalid_or_inactive_tokens(self):
        submit_url = "/api/v1/finance/baseline/advisor-portal/submit/"

        # Sin token, malformado o inexistente con body vacío `{}` -> 410 (jamás 400)
        for headers in (
            {},
            {"HTTP_X_ADVISOR_TOKEN": "bad!token"},
            {"HTTP_X_ADVISOR_TOKEN": "X" * 40},
        ):
            r = self.anon_client.post(submit_url, {}, format="json", **headers)
            self.assertEqual(r.status_code, status.HTTP_410_GONE)
            self._assert_portal_security_headers(r)
            self.assertEqual(r.data["code"], "advisor_link_unavailable")

        # Token expirado con body `{}` -> 410
        exp_id, exp_token = self._create_active_link()
        AdvisorBaselineLink.objects.filter(id=exp_id).update(
            expires_at=timezone.now() - timedelta(minutes=5)
        )
        r_exp = self.anon_client.post(
            submit_url, {}, format="json", HTTP_X_ADVISOR_TOKEN=exp_token
        )
        self.assertEqual(r_exp.status_code, status.HTTP_410_GONE)
        self._assert_portal_security_headers(r_exp)

        # Token revocado con body `{}` -> 410
        rev_id, rev_token = self._create_active_link()
        self.owner_client.post(f"/api/v1/finance/baseline/advisor-links/{rev_id}/revoke/")
        r_rev = self.anon_client.post(
            submit_url, {}, format="json", HTTP_X_ADVISOR_TOKEN=rev_token
        )
        self.assertEqual(r_rev.status_code, status.HTTP_410_GONE)
        self._assert_portal_security_headers(r_rev)

    def test_c2_zero_data_leak_session_template_and_410_variants(self):
        target = get_target_three_months()
        # Crear datos previos en DRAFT + factura + alerta que JAMÁS deben filtrarse al portal
        MonthlyFinancialBaseline.objects.create(
            restaurant=self.restaurant,
            period_year=target[0]["period_year"],
            period_month=target[0]["period_month"],
            status=MonthlyFinancialBaseline.Status.DRAFT,
            total_sales=Decimal("44444.00"),
            fb_purchases=Decimal("12345.00"),
        )
        Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Proveedor Secreto S.L.",
            total_amount=Decimal("999.00"),
        )

        link_id, token = self._create_active_link()

        session_res = self.anon_client.get(
            "/api/v1/finance/baseline/advisor-portal/session/",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(session_res.status_code, status.HTTP_200_OK)
        self._assert_portal_security_headers(session_res)
        self.assertEqual(session_res.data["restaurant_display_name"], "Taberna Simbionte")
        self.assertNotIn("tax_id", session_res.data)
        self.assertNotIn("owner", session_res.data)
        self.assertNotIn("historical_onboarding_status", session_res.data)
        serialized_dump = json.dumps(session_res.data, default=str)
        self.assertNotIn("44444", serialized_dump)
        self.assertNotIn("12345", serialized_dump)
        self.assertNotIn("B99887766", serialized_dump)
        self.assertNotIn("Proveedor Secreto", serialized_dump)
        for m in session_res.data["months"]:
            self.assertIsNone(m["total_sales"])
            self.assertIsNone(m["fb_purchases"])

        # Plantilla vacía descargable sin cifras previas
        tpl_res = self.anon_client.get(
            "/api/v1/finance/baseline/advisor-portal/template/",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(tpl_res.status_code, status.HTTP_200_OK)
        self._assert_portal_security_headers(tpl_res)
        wb = openpyxl.load_workbook(BytesIO(tpl_res.content), data_only=False)
        ws = wb["Resumen_3_Meses"]
        all_values = [cell.value for row in ws.iter_rows() for cell in row]
        self.assertNotIn(44444.0, all_values)
        self.assertNotIn("44444.00", all_values)

        # Tokens ausente / malformado / inexistente -> 410 homogéneo
        for headers in (
            {},
            {"HTTP_X_ADVISOR_TOKEN": "invalid!@#"},
            {"HTTP_X_ADVISOR_TOKEN": "A" * 40},
        ):
            r = self.anon_client.get("/api/v1/finance/baseline/advisor-portal/session/", **headers)
            self.assertEqual(r.status_code, status.HTTP_410_GONE)
            self._assert_portal_security_headers(r)
            self.assertEqual(r.data["code"], "advisor_link_unavailable")

        # Link expirado -> 410
        AdvisorBaselineLink.objects.filter(id=link_id).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        exp_res = self.anon_client.get(
            "/api/v1/finance/baseline/advisor-portal/session/",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(exp_res.status_code, status.HTTP_410_GONE)
        self._assert_portal_security_headers(exp_res)

    def test_c3_c6_advisor_excel_import_submit_auto_confirm_and_anti_hermes(self):
        _, token = self._create_active_link()
        target = get_target_three_months()

        # C6: Import Excel en portal (0 escrituras en BD)
        xlsx_bytes = _build_valid_xlsx_bytes()
        upload = SimpleUploadedFile(
            "gestoria_3m.xlsx",
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        imp_res = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/import-excel/",
            {"file": upload},
            format="multipart",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(imp_res.status_code, status.HTTP_200_OK)
        self._assert_portal_security_headers(imp_res)
        self.assertFalse(imp_res.data["has_errors"])
        file_sha = imp_res.data["file_sha256"]
        self.assertEqual(MonthlyFinancialBaseline.objects.filter(restaurant=self.restaurant).count(), 0)

        # C6: Validación Anti-PII y Hard Blocks en submit
        pii_res = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/submit/",
            {
                "months": [
                    {
                        "period_year": target[0]["period_year"],
                        "period_month": target[0]["period_month"],
                        "total_sales": "24000.00",
                        "employee_name": "Juan Pérez",
                    }
                ]
            },
            format="json",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(pii_res.status_code, status.HTTP_400_BAD_REQUEST)
        self._assert_portal_security_headers(pii_res)

        zero_sales_res = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/submit/",
            {
                "months": [
                    {
                        "period_year": target[0]["period_year"],
                        "period_month": target[0]["period_month"],
                        "total_sales": "0.00",
                    }
                ]
            },
            format="json",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(zero_sales_res.status_code, status.HTTP_400_BAD_REQUEST)

        # C3: Envío válido con restaurante en PENDING -> auto-CONFIRMED + COMPLETED + Snapshot + Nudges
        payload_months = [
            {
                "period_year": m["period_year"],
                "period_month": m["period_month"],
                "total_sales": "25000.00",
                "fb_purchases": "7500.00",
                "labor_gross_salaries": "5500.00",
                "labor_social_security": "1700.00",
                "fixed_rent_costs": "2100.00",
                "opening_days": 26,
            }
            for m in target
        ]
        submit_res = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/submit/",
            {"months": payload_months, "file_sha256": file_sha},
            format="json",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(submit_res.status_code, status.HTTP_200_OK)
        self._assert_portal_security_headers(submit_res)
        self.assertEqual(submit_res.data["status"], "submitted")

        self.restaurant.refresh_from_db()
        self.assertEqual(
            self.restaurant.historical_onboarding_status,
            Restaurant.HistoricalOnboardingStatus.COMPLETED,
        )

        rows = MonthlyFinancialBaseline.objects.filter(restaurant=self.restaurant, is_deleted=False)
        self.assertEqual(rows.count(), 3)
        for row in rows:
            self.assertEqual(row.status, MonthlyFinancialBaseline.Status.CONFIRMED)
            self.assertEqual(row.source, MonthlyFinancialBaseline.Source.ADVISOR_MAGIC_LINK)
            self.assertEqual(row.data_trust_tier, MonthlyFinancialBaseline.TRUST_TIER_SELF_DECLARED)
            self.assertFalse(row.is_fiscal_auditable)
            self.assertIsNone(row.updated_by)

        # Audit log
        logs = MonthlyBaselineAuditLog.objects.filter(restaurant=self.restaurant)
        self.assertEqual(logs.count(), 3)
        for log in logs:
            self.assertEqual(log.action, MonthlyBaselineAuditLog.Action.ADVISOR_SUBMITTED)
            self.assertIsNone(log.actor_user)
            self.assertEqual(log.actor_role, "EXTERNAL_ADVISOR")
            self.assertEqual(log.file_sha256, file_sha)

        # Cero contaminación Anti-HERMES
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant).count(), 0)
        self.assertEqual(ProcessingUsage.objects.count(), 0)
        self.assertTrue(DashboardSnapshot.objects.filter(restaurant=self.restaurant).exists())
        self.assertTrue(Alert.objects.filter(restaurant=self.restaurant).exists())

        # C10: Reuso del token ya consumido -> 410
        replay_res = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/submit/",
            {"months": payload_months},
            format="json",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(replay_res.status_code, status.HTTP_410_GONE)
        self._assert_portal_security_headers(replay_res)

    def test_c4_conflict_409_never_overwrites_confirmed_or_consumes_link(self):
        target = get_target_three_months()
        MonthlyFinancialBaseline.objects.create(
            restaurant=self.restaurant,
            period_year=target[0]["period_year"],
            period_month=target[0]["period_month"],
            status=MonthlyFinancialBaseline.Status.CONFIRMED,
            total_sales=Decimal("31000.00"),
            confirmed_at=timezone.now(),
        )
        self.restaurant.historical_onboarding_status = Restaurant.HistoricalOnboardingStatus.COMPLETED
        self.restaurant.save(update_fields=["historical_onboarding_status"])

        link_id, token = self._create_active_link()

        # Intentar sobrescribir mes[0] ya CONFIRMED -> 409 Conflict y link sigue ACTIVE
        conflict_res = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/submit/",
            {
                "months": [
                    {
                        "period_year": target[0]["period_year"],
                        "period_month": target[0]["period_month"],
                        "total_sales": "11111.00",
                    }
                ]
            },
            format="json",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(conflict_res.status_code, status.HTTP_409_CONFLICT)
        self._assert_portal_security_headers(conflict_res)
        self.assertEqual(conflict_res.data["code"], "confirmed_baseline_conflict")

        # Valor original intacto y link NO consumido
        existing = MonthlyFinancialBaseline.objects.get(
            restaurant=self.restaurant,
            period_year=target[0]["period_year"],
            period_month=target[0]["period_month"],
        )
        self.assertEqual(existing.total_sales, Decimal("31000.00"))
        link_db = AdvisorBaselineLink.objects.get(id=link_id)
        self.assertEqual(link_db.status, AdvisorBaselineLink.Status.ACTIVE)

        # Enviar mes[1] (no confirmado aún) cuando ya está COMPLETED -> se guarda como DRAFT y consume link
        draft_res = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/submit/",
            {
                "months": [
                    {
                        "period_year": target[1]["period_year"],
                        "period_month": target[1]["period_month"],
                        "total_sales": "27500.00",
                    }
                ]
            },
            format="json",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(draft_res.status_code, status.HTTP_200_OK)
        m2 = MonthlyFinancialBaseline.objects.get(
            restaurant=self.restaurant,
            period_year=target[1]["period_year"],
            period_month=target[1]["period_month"],
        )
        self.assertEqual(m2.status, MonthlyFinancialBaseline.Status.DRAFT)
        self.assertEqual(m2.source, MonthlyFinancialBaseline.Source.ADVISOR_MAGIC_LINK)
        link_db.refresh_from_db()
        self.assertEqual(link_db.status, AdvisorBaselineLink.Status.SUBMITTED)

    def test_c5_advisor_portal_throttling_10_per_minute(self):
        cache.clear()
        for idx in range(10):
            r = self.anon_client.get(
                "/api/v1/finance/baseline/advisor-portal/session/",
                HTTP_X_ADVISOR_TOKEN=f"bad_token_attempt_{idx:02d}_12345",
            )
            self.assertEqual(r.status_code, status.HTTP_410_GONE)

        r11 = self.anon_client.get(
            "/api/v1/finance/baseline/advisor-portal/session/",
            HTTP_X_ADVISOR_TOKEN="bad_token_attempt_11_12345",
        )
        self.assertEqual(r11.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self._assert_portal_security_headers(r11)


class BaselineSkipWebhookAndRecoveryStatusTests(Phase2BaseTestCase):
    def _run_baseline_skipped_webhook(self, skipped_at_iso: str) -> dict[str, Any]:
        return cast(Any, send_baseline_skipped_webhook_task).run(self.restaurant.id, skipped_at_iso)

    @override_settings(N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/webhook/baseline-skipped")
    @patch("finance.views_baseline.safe_celery_delay")
    def test_c7_skip_triggers_on_commit_only_on_pending_transition_and_is_fail_open(self, mock_delay):
        mock_delay.return_value = (None, True)
        AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=True)

        with self.captureOnCommitCallbacks(execute=True):
            res1 = self.owner_client.post("/api/v1/finance/baseline/skip/")
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(res1.data["historical_onboarding_status"], "SKIPPED")
        mock_delay.assert_called_once()
        called_task, called_rid, called_ts = mock_delay.call_args[0]
        self.assertEqual(called_task, send_baseline_skipped_webhook_task)
        self.assertEqual(called_rid, self.restaurant.id)
        self.assertTrue(bool(called_ts))

        # Segundo skip (ya en SKIPPED) NO re-dispara webhook
        mock_delay.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            res2 = self.owner_client.post("/api/v1/finance/baseline/skip/")
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        mock_delay.assert_not_called()

    @override_settings(N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/webhook/baseline-skipped")
    @patch("finance.views_baseline.safe_celery_delay")
    def test_c7_skip_fail_closed_without_ai_engine_config(self, mock_delay):
        mock_delay.return_value = (None, True)
        with self.captureOnCommitCallbacks(execute=True):
            res = self.owner_client.post("/api/v1/finance/baseline/skip/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["historical_onboarding_status"], "SKIPPED")
        mock_delay.assert_not_called()

    @override_settings(N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/webhook/baseline-skipped")
    @patch("finance.tasks.requests.post", side_effect=ConnectionError("broker/network down"))
    def test_c7_skip_remains_200_even_if_celery_or_http_degrades(self, _mock_post):
        with patch("finance.views_baseline.safe_celery_delay", return_value=(None, False)):
            with self.captureOnCommitCallbacks(execute=True):
                res = self.owner_client.post("/api/v1/finance/baseline/skip/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["historical_onboarding_status"], "SKIPPED")

    @override_settings(
        FRONTEND_APP_URL="https://app.simbionte.net",
        N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/webhook/baseline-skipped",
        N8N_WEBHOOK_HMAC_SECRET="super-secret-hmac-key-2026",
    )
    @patch("finance.tasks.requests.post")
    def test_c8_webhook_task_signs_exact_raw_body_with_timestamp_and_gdpr_min_payload(self, mock_post):
        AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=True)
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.raise_for_status.return_value = None
        mock_post.return_value = fake_resp

        skipped_iso = timezone.now().isoformat()
        result = self._run_baseline_skipped_webhook(skipped_iso)
        self.assertEqual(result["status"], "sent")
        mock_post.assert_called_once()

        args, kwargs = mock_post.call_args
        self.assertEqual(args[0], "https://n8n.simbionte.test/webhook/baseline-skipped")
        self.assertIsNone(kwargs.get("json"))
        raw_body = kwargs["data"]
        self.assertIsInstance(raw_body, bytes)
        self.assertEqual(kwargs["timeout"], (2, 4))
        self.assertFalse(kwargs["allow_redirects"])

        headers = kwargs["headers"]
        ts_header = headers["X-Simbionte-Timestamp"]
        sig_header = headers["X-Simbionte-Signature"]
        expected_sig = hmac.new(
            b"super-secret-hmac-key-2026",
            f"{ts_header}.".encode("utf-8") + raw_body,
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(sig_header, f"sha256={expected_sig}")

        payload = json.loads(raw_body.decode("utf-8"))
        self.assertEqual(headers["X-Simbionte-Event-Id"], payload["event_id"])
        self.assertEqual(payload["event"], "baseline.skipped")
        self.assertEqual(payload["restaurant_id"], self.restaurant.id)
        self.assertEqual(payload["restaurant_name"], "Taberna Simbionte")
        self.assertEqual(payload["owner_first_name"], "Carlos")
        self.assertEqual(payload["whatsapp"], "+34611223344")
        self.assertEqual(payload["baseline_url"], "https://app.simbionte.net/finance/baseline")
        self.assertEqual(payload["advisor_invite_url"], "https://app.simbionte.net/finance/baseline?tab=advisor")
        self.assertEqual(payload["skipped_at"], skipped_iso)
        # COO contract: timestamp ISO-8601 presente
        self.assertIn("timestamp", payload)
        datetime.fromisoformat(payload["timestamp"])
        # GDPR minimal: sin email, CIF ni tokens
        self.assertNotIn("email", payload)
        self.assertNotIn("tax_id", payload)
        self.assertNotIn("token", payload)

    @override_settings(
        N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/webhook/baseline-skipped",
        N8N_WEBHOOK_HMAC_SECRET="",
    )
    @patch("finance.tasks.requests.post")
    def test_c8_webhook_task_aborts_fail_closed_without_hmac_secret(self, mock_post):
        res = self._run_baseline_skipped_webhook(timezone.now().isoformat())
        self.assertEqual(res["status"], "aborted_missing_hmac_secret")
        mock_post.assert_not_called()

    @override_settings(
        N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/webhook/baseline-skipped",
        N8N_WEBHOOK_HMAC_SECRET="secret",
    )
    @patch("finance.tasks.requests.post")
    def test_c8_webhook_task_respects_whatsapp_opt_out(self, mock_post):
        AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=False)
        res = self._run_baseline_skipped_webhook(timezone.now().isoformat())
        self.assertEqual(res["status"], "skipped_opt_out")
        mock_post.assert_not_called()

    @override_settings(
        N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/webhook/baseline-skipped",
        N8N_WEBHOOK_HMAC_SECRET="baseline-e164-secret",
    )
    @patch("finance.tasks.requests.post")
    def test_c8_webhook_task_normalizes_e164_phone_and_rejects_invalid_phone(self, mock_post):
        AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=True)
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.raise_for_status.return_value = None
        mock_post.return_value = fake_resp

        # Teléfono español de 9 dígitos con espacios -> normalizado a +34...
        self.owner.phone = "611 22 33 44"
        self.owner.save(update_fields=["phone"])
        res_ok = self._run_baseline_skipped_webhook(timezone.now().isoformat())
        self.assertEqual(res_ok["status"], "sent")
        sent_headers = mock_post.call_args.kwargs["headers"]
        sent_payload = json.loads(mock_post.call_args.kwargs["data"].decode("utf-8"))
        self.assertEqual(sent_payload["whatsapp"], "+34611223344")
        self.assertEqual(sent_headers["X-Simbionte-Event-Id"], sent_payload["event_id"])

        # Teléfono inválido -> aborta de forma segura antes de enviar
        mock_post.reset_mock()
        self.owner.phone = "invalid-phone"
        self.owner.save(update_fields=["phone"])
        res_bad = self._run_baseline_skipped_webhook(timezone.now().isoformat())
        self.assertEqual(res_bad["status"], "skipped_invalid_phone")
        mock_post.assert_not_called()

    @override_settings(N8N_INTERNAL_API_TOKEN="internal-n8n-secret-token")
    def test_c9_recovery_status_m2m_security_and_blind_mode_signals(self):
        url = f"/api/v1/finance/baseline/recovery-status/?restaurant_id={self.restaurant.id}"

        # Sin token / token incorrecto -> 401
        self.assertEqual(self.anon_client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.anon_client.get(url, HTTP_X_INTERNAL_SERVICE_TOKEN="wrong-token").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        # Token vacío en settings -> fail-closed 401
        with override_settings(N8N_INTERNAL_API_TOKEN=""):
            self.assertEqual(
                self.anon_client.get(url, HTTP_X_INTERNAL_SERVICE_TOKEN="anything").status_code,
                status.HTTP_401_UNAUTHORIZED,
            )

        # Query params inválidos -> 400 / 404
        self.assertEqual(
            self.anon_client.get(
                "/api/v1/finance/baseline/recovery-status/?restaurant_id=abc",
                HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.anon_client.get(
                "/api/v1/finance/baseline/recovery-status/?restaurant_id=999999",
                HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token",
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )

        # Estado inicial en modo ciego sin AIEngineConfig -> fail-closed (should_nudge=False)
        self.restaurant.historical_onboarding_status = Restaurant.HistoricalOnboardingStatus.SKIPPED
        self.restaurant.save(update_fields=["historical_onboarding_status"])
        r_no_cfg = self.anon_client.get(
            url,
            HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token",
        )
        self.assertEqual(r_no_cfg.status_code, status.HTTP_200_OK)
        self.assertTrue(r_no_cfg.data["is_blind_mode"])
        self.assertFalse(r_no_cfg.data["should_nudge"])
        self.assertEqual(r_no_cfg.data["reason"], "whatsapp_opt_out")

        # Opt-out explícito WhatsApp -> sigue blind_mode pero should_nudge=False
        ai_cfg = AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=False)
        r_opt_out = self.anon_client.get(url, HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token")
        self.assertTrue(r_opt_out.data["is_blind_mode"])
        self.assertFalse(r_opt_out.data["should_nudge"])
        self.assertEqual(r_opt_out.data["reason"], "whatsapp_opt_out")

        # Opt-in explícito WhatsApp -> blind_mode_active y should_nudge=True
        ai_cfg.notify_via_whatsapp = True
        ai_cfg.save(update_fields=["notify_via_whatsapp"])
        r_blind = self.anon_client.get(url, HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token")
        self.assertEqual(r_blind.status_code, status.HTTP_200_OK)
        self.assertTrue(r_blind.data["is_blind_mode"])
        self.assertTrue(r_blind.data["should_nudge"])
        self.assertEqual(r_blind.data["reason"], "blind_mode_active")

        # POS FAILED no saca de blind_mode
        pos = POSConnection.objects.create(
            user=self.owner,
            provider_name=POSConnection.Provider.AGORA,
            is_active=True,
            sync_status=POSConnection.SyncStatus.FAILED,
        )
        r_pos_failed = self.anon_client.get(url, HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token")
        self.assertTrue(r_pos_failed.data["is_blind_mode"])
        self.assertTrue(r_pos_failed.data["should_nudge"])

        # POS COMPLETED saca de blind_mode
        pos.sync_status = POSConnection.SyncStatus.COMPLETED
        pos.save(update_fields=["sync_status"])
        r_pos_ok = self.anon_client.get(url, HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token")
        self.assertFalse(r_pos_ok.data["is_blind_mode"])
        self.assertFalse(r_pos_ok.data["should_nudge"])
        self.assertEqual(r_pos_ok.data["reason"], "pos_connected")
        pos.is_active = False
        pos.save(update_fields=["is_active"])

        # BankConnection LINKED saca de blind_mode
        bank = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_name="BBVA",
            institution_id="ins_bbva",
            is_active=True,
            status=BankConnection.Status.LINKED,
        )
        r_bank = self.anon_client.get(url, HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token")
        self.assertFalse(r_bank.data["is_blind_mode"])
        self.assertFalse(r_bank.data["should_nudge"])
        self.assertEqual(r_bank.data["reason"], "bank_connected")
        bank.is_active = False
        bank.save(update_fields=["is_active"])

        # Baseline CONFIRMED saca de blind_mode
        target = get_target_three_months()
        MonthlyFinancialBaseline.objects.create(
            restaurant=self.restaurant,
            period_year=target[0]["period_year"],
            period_month=target[0]["period_month"],
            status=MonthlyFinancialBaseline.Status.CONFIRMED,
            total_sales=Decimal("22000.00"),
            confirmed_at=timezone.now(),
        )
        r_base = self.anon_client.get(url, HTTP_X_INTERNAL_SERVICE_TOKEN="internal-n8n-secret-token")
        self.assertFalse(r_base.data["is_blind_mode"])
        self.assertFalse(r_base.data["should_nudge"])
        self.assertEqual(r_base.data["reason"], "baseline_confirmed")

    @patch("finance.tasks.requests.post")
    def test_c8_webhook_task_anti_ssrf_blocks_disallowed_schemes_and_hosts(self, mock_post):
        AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=True)
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.raise_for_status.return_value = None
        mock_post.return_value = fake_resp

        for blocked_url in (
            "ftp://evil.com/hook",
            "http://external.evil.com/hook",
            "http://169.254.169.254/latest/meta-data/",
            "file:///etc/passwd",
        ):
            mock_post.reset_mock()
            with override_settings(
                DEBUG=False,
                N8N_BASELINE_SKIP_WEBHOOK_URL=blocked_url,
                N8N_WEBHOOK_HMAC_SECRET="secret",
            ):
                res = self._run_baseline_skipped_webhook(timezone.now().isoformat())
            self.assertEqual(res["status"], "aborted_invalid_webhook_url", msg=blocked_url)
            mock_post.assert_not_called()

        for allowed_url in (
            "http://n8n:5678/webhook/baseline-skipped",
            "https://n8n.simbionte.net/webhook/baseline-skipped",
        ):
            mock_post.reset_mock()
            with override_settings(
                DEBUG=False,
                N8N_BASELINE_SKIP_WEBHOOK_URL=allowed_url,
                N8N_WEBHOOK_HMAC_SECRET="secret",
            ):
                res = self._run_baseline_skipped_webhook(timezone.now().isoformat())
            self.assertEqual(res["status"], "sent", msg=allowed_url)
            mock_post.assert_called_once()


class BaselineSecurityHardeningTests(Phase2BaseTestCase):
    def test_non_dict_json_payloads_return_400_never_500_and_410_without_token(self):
        # 1) PUT /api/v1/finance/baseline/ con lista/primitivo -> 400
        for raw_body in ("[]", '"hello"', "123"):
            res = self.owner_client.put(
                "/api/v1/finance/baseline/",
                data=raw_body,
                content_type="application/json",
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(res.data["code"], "invalid_payload")

        # 2) POST /api/v1/finance/baseline/advisor-links/ con lista/primitivo -> 400
        for raw_body in ("[]", '"hello"'):
            res = self.owner_client.post(
                "/api/v1/finance/baseline/advisor-links/",
                data=raw_body,
                content_type="application/json",
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(res.data["code"], "invalid_payload")

        # 3) POST /api/v1/finance/baseline/advisor-portal/submit/ con token válido + `[]` -> 400
        create_res = self.owner_client.post(
            "/api/v1/finance/baseline/advisor-links/",
            {"advisor_label": "Gestoría"},
            format="json",
        )
        token = create_res.data["token"]
        res_valid_token = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/submit/",
            data="[]",
            content_type="application/json",
            HTTP_X_ADVISOR_TOKEN=token,
        )
        self.assertEqual(res_valid_token.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_valid_token.data["code"], "invalid_payload")

        # 4) POST /api/v1/finance/baseline/advisor-portal/submit/ con token inválido + `[]` -> 410
        res_bad_token = self.anon_client.post(
            "/api/v1/finance/baseline/advisor-portal/submit/",
            data="[]",
            content_type="application/json",
            HTTP_X_ADVISOR_TOKEN="invalid_token_xyz_123456",
        )
        self.assertEqual(res_bad_token.status_code, status.HTTP_410_GONE)
        self.assertEqual(res_bad_token.data["code"], "advisor_link_unavailable")

    def test_n8n_workflow_json_hmac_and_expressions_integrity(self):
        workflow_path = Path(settings.BASE_DIR).parent / "n8n_baseline_recovery_workflow.json"
        self.assertTrue(workflow_path.exists(), f"No existe {workflow_path}")

        raw_text = workflow_path.read_text(encoding="utf-8")
        self.assertNotIn("={{.", raw_text)
        self.assertNotIn("{{.", raw_text)
        self.assertNotIn("{{['Parse & Store State']", raw_text)
        self.assertNotIn('{{["Parse & Store State"]', raw_text)

        data = json.loads(raw_text)
        nodes_by_name = {node["name"]: node for node in data["nodes"]}

        webhook_node = nodes_by_name["Webhook Baseline Skipped"]
        self.assertTrue(webhook_node["parameters"]["options"].get("rawBody") is True)

        hmac_node = nodes_by_name["Verify HMAC Signature"]
        js_code = hmac_node["parameters"]["jsCode"]
        for expected_snippet in (
            "$input.first()",
            "$env.N8N_WEBHOOK_HMAC_SECRET",
            "timingSafeEqual",
            "sha256=",
            "`${timestampHeader}.${bodyStr}`",
        ):
            self.assertIn(expected_snippet, js_code)
        self.assertNotIn("= ;", js_code)

        node_bin = shutil.which("node")
        if node_bin:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".js", encoding="utf-8", delete=True
            ) as tmp_js:
                tmp_js.write(js_code)
                tmp_js.flush()
                proc = subprocess.run(
                    [node_bin, "--check", tmp_js.name],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"Error de sintaxis JS en Verify HMAC Signature: {proc.stderr}",
            )

    def test_h22_baseline_get_client_ip_and_batch_locking_order(self):
        from rest_framework.settings import api_settings
        from rest_framework.test import APIRequestFactory

        from finance.views_baseline import _get_client_ip, _persist_months_batch

        factory = APIRequestFactory()
        req_spoof = factory.get(
            "/api/v1/finance/baseline/",
            REMOTE_ADDR="198.51.100.10",
            HTTP_X_FORWARDED_FOR="evil.spoof, 203.0.113.5",
        )
        with patch.object(api_settings, "NUM_PROXIES", 0):
            self.assertEqual(_get_client_ip(req_spoof), "198.51.100.10")
        with patch.object(api_settings, "NUM_PROXIES", 1):
            self.assertEqual(_get_client_ip(req_spoof), "203.0.113.5")

        req_bad_ip = factory.get("/api/v1/finance/baseline/", REMOTE_ADDR="not-an-ip")
        with patch.object(api_settings, "NUM_PROXIES", 0):
            self.assertIsNone(_get_client_ip(req_bad_ip))

        # _persist_months_batch ordena por (period_year, period_month) y bloquea Restaurant
        months = get_target_three_months()
        reversed_input = [
            {
                "period_year": m["period_year"],
                "period_month": m["period_month"],
                "total_sales": "10000.00",
            }
            for m in reversed(months)
        ]
        with patch(
            "finance.views_baseline.Restaurant.objects.select_for_update",
            wraps=Restaurant.objects.select_for_update,
        ) as lock_spy:
            saved, _ = _persist_months_batch(
                restaurant=self.restaurant,
                user=self.owner,
                months_input=reversed_input,
                mode=MonthlyFinancialBaseline.Status.DRAFT,
                source_ip="198.51.100.10",
            )
        lock_spy.assert_called_once()
        self.assertEqual(
            [(b.period_year, b.period_month) for b in saved],
            [(m["period_year"], m["period_month"]) for m in months],
        )

