"""
Tests TDD — Sprint B2 · Blindaje de Costes IA, Hardening OCR/PDF, Tarifas DeepSeek y Cortafuegos Legal:
  1. Circuit Breaker mensual IA global (15,00 €) y por restaurante (2,50 €),
     con fallback directo a BD si Redis falla, sin `self.retry()` en Celery y
     con reembolso automático de cuota Fair Use + `ocr_error_code='budget_cap_exceeded'`.
  2. Hardening OCR: rechazo HTTP 400 en PDFs > 10 páginas, cifrados o corruptos
     (Web y WhatsApp) y `InvoiceUploadRateThrottle` en subida web.
  3. Tarifas `deepseek-chat` y `deepseek-reasoner` en `token_engine.PRICING` y
     diagnóstico verde en `AIEngineHealthView`.
  4. Cortafuegos Legal RGPD / DPA + Anti-HERMES (`POST /api/v1/auth/accept-legal-terms/`
     y bloqueo HTTP 403 `legal_consent_required` en Web y WhatsApp cuando
     `ENFORCE_LEGAL_CONSENT_ON_UPLOAD=True`).
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import io
import json
import time
import uuid
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from pypdf import PdfWriter
from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.test import APIClient

from ai_core.models import TokenUsageLog
from ai_core.services.llm_agent import CFOLLMAgent
from ai_core.services.llm_router import HybridLLMRouter
from ai_core.services.token_budget import AIBudgetExceededError
from ai_core.services.token_engine import PRICING, compute_cost_eur, compute_cost_usd
from billing.models import ProcessingUsage
from billing.periods import current_period
from billing.services import fair_use
from billing.tests.factories import MediaIsolatedTestCase, make_ocr_invoice, make_restaurant
from finance.models import Invoice
from finance.tasks import process_invoice_ocr
from users.models import CustomUser

UPLOAD_URL = "/api/v1/finance/invoices/upload/"
WA_UPLOAD_URL = "/api/v1/finance/invoices/whatsapp-upload/"
ACCEPT_LEGAL_URL = "/api/v1/auth/accept-legal-terms/"
ME_URL = "/api/v1/auth/me/"
AI_HEALTH_URL = "/api/v1/dashboard/ai-health/"


def _build_pdf_bytes(num_pages: int, *, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=595, height=842)
    if password:
        writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _sign_m2m_hmac(secret: str, payload: dict[str, Any]) -> tuple[bytes, str, str, str]:
    evt = f"evt-{uuid.uuid4().hex[:12]}"
    raw_body = json.dumps(payload).encode("utf-8")
    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode("utf-8"),
        f"{ts}.".encode() + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return raw_body, ts, evt, f"sha256={sig}"


class AIBudgetCircuitBreakerTests(MediaIsolatedTestCase):
    """Circuit breaker de 15 € global y 2,50 € por tenant con reembolso de cuota en Celery."""

    def setUp(self) -> None:
        cache.clear()
        self.rest_a = make_restaurant(
            email="budget_a@simbionte.test",
            name="Restaurante Cap A",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=60),
        )
        self.rest_b = make_restaurant(
            email="budget_b@simbionte.test",
            name="Restaurante Cap B",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=60),
        )

    def test_tenant_cap_blocks_router_and_celery_without_retry_and_refunds_quota(self) -> None:
        TokenUsageLog.objects.create(
            restaurant=self.rest_a,
            task_type=TokenUsageLog.TaskType.OCR_EXTRACTION,
            provider="google",
            model="gemini-flash-lite-latest",
            input_tokens=1000,
            output_tokens=200,
            cost_usd=Decimal("2.800000"),
            cost_eur=Decimal("2.500000"),
            outcome=TokenUsageLog.Outcome.SUCCESS,
        )

        invoice = make_ocr_invoice(self.rest_a, supplier="Prov Cap")
        assert invoice.file is not None
        invoice.file.save(
            "cap_a.pdf",
            SimpleUploadedFile("cap_a.pdf", _build_pdf_bytes(1), content_type="application/pdf"),
            save=True,
        )
        fair_use.reserve_invoice_processing(invoice)
        self.assertEqual(
            ProcessingUsage.objects.filter(
                restaurant=self.rest_a, period=current_period(), is_billable=True
            ).count(),
            1,
        )

        with (
            override_settings(
                AI_ALLOW_SIMULATION=False,
                GOOGLE_API_KEY="fake-google-key",
                DEEPSEEK_API_KEY="fake-ds-key",
                BETA_GLOBAL_MONTHLY_AI_CAP_EUR=Decimal("15.00"),
                BETA_TENANT_MONTHLY_AI_CAP_EUR=Decimal("2.50"),
            ),
            patch("google.genai.Client") as mock_genai,
            patch.object(process_invoice_ocr, "retry") as mock_retry,
        ):
            with self.assertRaises(AIBudgetExceededError) as ctx:
                HybridLLMRouter().route_task(
                    "fast_extraction",
                    {"file_bytes": b"%PDF-1.4 demo", "file_mime": "application/pdf"},
                    restaurant_id=self.rest_a.id,
                )
            self.assertEqual(ctx.exception.scope, "tenant")

            # El agente CFO también queda bloqueado antes de llamar DeepSeek
            agent = CFOLLMAgent()
            agent._client = MagicMock(configured=True)
            with self.assertRaises(AIBudgetExceededError):
                agent.chat("¿Cómo va mi margen?", context=self.rest_a.id)
            agent._client.complete.assert_not_called()

            # Tarea Celery OCR: NO reintenta, marca ERROR con budget_cap_exceeded y reembolsa cuota
            result = process_invoice_ocr(str(invoice.id))
            mock_genai.assert_not_called()
            mock_retry.assert_not_called()

        self.assertEqual(result["status"], "ERROR")
        self.assertEqual(result["error"], "budget_cap_exceeded")

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.ERROR)
        self.assertEqual(invoice.ocr_error_code, "budget_cap_exceeded")
        self.assertIn("presupuesto", invoice.ocr_error_detail.lower())

        usage_row = ProcessingUsage.objects.get(invoice_uuid=invoice.pk)
        self.assertFalse(usage_row.is_billable)
        self.assertIsNotNone(usage_row.refunded_at)
        self.assertEqual(usage_row.refunded_reason, "budget_cap_exceeded")
        self.rest_a.refresh_from_db()
        self.assertEqual(self.rest_a.current_invoice_count, 0)

    def test_global_cap_blocks_clean_tenant_and_survives_redis_outage(self) -> None:
        # Otro restaurante consume 15.00 EUR globales
        TokenUsageLog.objects.create(
            restaurant=self.rest_a,
            task_type=TokenUsageLog.TaskType.OCR_EXTRACTION,
            provider="google",
            model="gemini-flash-lite-latest",
            input_tokens=5000,
            output_tokens=1000,
            cost_usd=Decimal("16.300000"),
            cost_eur=Decimal("15.000000"),
            outcome=TokenUsageLog.Outcome.SUCCESS,
        )

        invoice_b = make_ocr_invoice(self.rest_b, supplier="Prov Global")
        assert invoice_b.file is not None
        invoice_b.file.save(
            "cap_global.pdf",
            SimpleUploadedFile(
                "cap_global.pdf", _build_pdf_bytes(1), content_type="application/pdf"
            ),
            save=True,
        )
        fair_use.reserve_invoice_processing(invoice_b)

        with (
            override_settings(
                AI_ALLOW_SIMULATION=False,
                GOOGLE_API_KEY="fake-google-key",
                BETA_GLOBAL_MONTHLY_AI_CAP_EUR=Decimal("15.00"),
                BETA_TENANT_MONTHLY_AI_CAP_EUR=Decimal("2.50"),
            ),
            patch("ai_core.services.token_budget.cache.get", side_effect=RedisError("redis down")),
            patch("ai_core.services.token_budget.cache.set", side_effect=RedisError("redis down")),
            patch("google.genai.Client") as mock_genai,
        ):
            with self.assertRaises(AIBudgetExceededError) as ctx:
                HybridLLMRouter().route_task(
                    "fast_extraction",
                    {"file_bytes": b"%PDF-1.4 demo", "file_mime": "application/pdf"},
                    restaurant_id=self.rest_b.id,
                )
            self.assertEqual(ctx.exception.scope, "global")

            result = process_invoice_ocr(str(invoice_b.id))
            mock_genai.assert_not_called()

        self.assertEqual(result["error"], "budget_cap_exceeded")
        invoice_b.refresh_from_db()
        self.assertEqual(invoice_b.ocr_error_code, "budget_cap_exceeded")
        usage_b = ProcessingUsage.objects.get(invoice_uuid=invoice_b.pk)
        self.assertFalse(usage_b.is_billable)
        self.assertEqual(usage_b.refunded_reason, "budget_cap_exceeded")


class OCRPdfHardeningAndThrottleTests(MediaIsolatedTestCase):
    """Límite de 10 páginas PDF, rechazo corrupto/cifrado en Web+WhatsApp y rate-limit upload."""

    HMAC_SECRET = "b2-pdf-hardening-secret"

    def setUp(self) -> None:
        cache.clear()
        self.restaurant = make_restaurant(
            email="pdf_hard@simbionte.test",
            name="Local PDF",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=60),
            phone="+34644556677",
        )
        self.owner = self.restaurant.owner
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner)

    @patch("finance.views.safe_celery_delay", return_value=(None, False))
    def test_pdf_over_10_pages_and_encrypted_rejected_with_400_on_web_and_whatsapp(
        self, _mock_delay: MagicMock
    ) -> None:
        # 1. PDF válido de 3 páginas -> 202
        ok_pdf = SimpleUploadedFile(
            "ok_3p.pdf", _build_pdf_bytes(3), content_type="application/pdf"
        )
        res_ok = self.client.post(UPLOAD_URL, {"file": ok_pdf}, format="multipart")
        self.assertEqual(res_ok.status_code, status.HTTP_202_ACCEPTED)

        # 2. PDF de 11 páginas -> 400 (Web) sin crear Invoice ni ProcessingUsage extra
        too_many_bytes = _build_pdf_bytes(11)
        too_many_pdf = SimpleUploadedFile("11pages.pdf", too_many_bytes, content_type="application/pdf")
        res_11p = self.client.post(UPLOAD_URL, {"file": too_many_pdf}, format="multipart")
        self.assertEqual(res_11p.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("10 páginas", str(res_11p.json()))

        # 3. PDF de 11 páginas -> 400 también en WhatsApp M2M
        raw_body, ts, evt, sig = _sign_m2m_hmac(
            self.HMAC_SECRET,
            {
                "phone": "+34644556677",
                "filename": "wa_11pages.pdf",
                "file_base64": base64.b64encode(too_many_bytes).decode("ascii"),
            },
        )
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            res_wa_11p = self.client.post(
                WA_UPLOAD_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIMBIONTE_TIMESTAMP=ts,
                HTTP_X_SIMBIONTE_EVENT_ID=evt,
                HTTP_X_SIMBIONTE_SIGNATURE=sig,
            )
        self.assertEqual(res_wa_11p.status_code, status.HTTP_400_BAD_REQUEST)

        # 4. PDF cifrado -> 400
        enc_pdf = SimpleUploadedFile(
            "encrypted.pdf",
            _build_pdf_bytes(1, password="secret"),
            content_type="application/pdf",
        )
        res_enc = self.client.post(UPLOAD_URL, {"file": enc_pdf}, format="multipart")
        self.assertEqual(res_enc.status_code, status.HTTP_400_BAD_REQUEST)

        # 5. PDF corrupto bajo STRICT_PDF_STRUCTURE=True -> 400
        corrupt_pdf = SimpleUploadedFile(
            "corrupt.pdf", b"%PDF-1.4\nbad-corrupt-stream", content_type="application/pdf"
        )
        with override_settings(STRICT_PDF_STRUCTURE=True):
            res_corrupt = self.client.post(UPLOAD_URL, {"file": corrupt_pdf}, format="multipart")
        self.assertEqual(res_corrupt.status_code, status.HTTP_400_BAD_REQUEST)

        # Solo la factura válida de 3 páginas quedó persistida
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant).count(), 1)
        self.assertEqual(ProcessingUsage.objects.filter(restaurant=self.restaurant).count(), 1)

    @patch("finance.views.safe_celery_delay", return_value=(None, False))
    def test_upload_rate_throttle_enforces_429(self, _mock_delay: MagicMock) -> None:
        from users.throttling import InvoiceUploadRateThrottle

        with patch.object(InvoiceUploadRateThrottle, "get_rate", return_value="2/hour"):
            for idx in range(2):
                pdf = SimpleUploadedFile(
                    f"rate_{idx}.pdf",
                    _build_pdf_bytes(1) + f"%{idx}".encode(),
                    content_type="application/pdf",
                )
                res = self.client.post(UPLOAD_URL, {"file": pdf}, format="multipart")
                self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)

            third = SimpleUploadedFile(
                "rate_3.pdf", _build_pdf_bytes(1) + b"%3", content_type="application/pdf"
            )
            res_429 = self.client.post(UPLOAD_URL, {"file": third}, format="multipart")
            self.assertEqual(res_429.status_code, status.HTTP_429_TOO_MANY_REQUESTS)


class DeepSeekPricingAndHealthTests(TestCase):
    """Verifica tarifas `deepseek-chat` / `deepseek-reasoner` y AIEngineHealthView."""

    def test_deepseek_chat_priced_and_health_ok(self) -> None:
        self.assertIn("deepseek-chat", PRICING)
        self.assertIn("deepseek-reasoner", PRICING)

        usd = compute_cost_usd("deepseek-chat", 100_000, 10_000, cached_tokens=20_000)
        eur = compute_cost_eur("deepseek-chat", 100_000, 10_000, cached_tokens=20_000)
        self.assertGreater(usd, Decimal("0"))
        self.assertGreater(eur, Decimal("0"))

        admin = CustomUser.objects.create_user(
            email="admin_ds@simbionte.test",
            password="AdminPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
            is_staff=True,
        )
        client = APIClient()
        client.force_authenticate(user=admin)

        with override_settings(
            AI_ALLOW_SIMULATION=False,
            AI_ENGINE_SETTINGS={
                "GOOGLE_API_KEY": "google-ok",
                "DEEPSEEK_API_KEY": "deepseek-ok",
                "GEMINI_OCR_MODEL": "gemini-flash-lite-latest",
                "DEEPSEEK_MODEL": "deepseek-chat",
            },
        ):
            res: Any = client.get(AI_HEALTH_URL)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["status"], "ok")
        self.assertTrue(res.data["checks"]["reasoning_model_priced"])
        self.assertIn("deepseek-chat", res.data["priced_models"])
        self.assertEqual(res.data["warnings"], [])


class LegalConsentFirewallTests(MediaIsolatedTestCase):
    """Cortafuegos legal RGPD/DPA + Anti-HERMES y bloqueo de subidas sin consentimiento."""

    HMAC_SECRET = "b2-legal-wa-secret"

    def setUp(self) -> None:
        cache.clear()
        self.restaurant = make_restaurant(
            email="legal_beta@simbionte.test",
            name="Restaurante Legal",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=60),
            phone="+34655443322",
        )
        self.owner = self.restaurant.owner
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner)

    @override_settings(ENFORCE_LEGAL_CONSENT_ON_UPLOAD=True)
    @patch("finance.views.safe_celery_delay", return_value=(None, False))
    def test_upload_blocked_until_both_legal_checkboxes_accepted(
        self, _mock_delay: MagicMock
    ) -> None:
        res_me_before = self.client.get(ME_URL)
        self.assertEqual(res_me_before.status_code, status.HTTP_200_OK)
        self.assertFalse(res_me_before.json()["legal_accepted"])

        # Subida Web bloqueada HTTP 403 legal_consent_required
        pdf_bytes = _build_pdf_bytes(1)
        res_web_403 = self.client.post(
            UPLOAD_URL,
            {"file": SimpleUploadedFile("legal.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(res_web_403.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_web_403.json()["code"], "legal_consent_required")

        # Subida WhatsApp bloqueada HTTP 403 legal_consent_required
        raw_body, ts, evt, sig = _sign_m2m_hmac(
            self.HMAC_SECRET,
            {
                "phone": "+34655443322",
                "filename": "wa_legal.pdf",
                "file_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            },
        )
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            res_wa_403 = self.client.post(
                WA_UPLOAD_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIMBIONTE_TIMESTAMP=ts,
                HTTP_X_SIMBIONTE_EVENT_ID=evt,
                HTTP_X_SIMBIONTE_SIGNATURE=sig,
            )
        self.assertEqual(res_wa_403.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_wa_403.json()["code"], "legal_consent_required")
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant).count(), 0)

        # Rechazar aceptación parcial (una sola casilla)
        res_partial = self.client.post(
            ACCEPT_LEGAL_URL,
            {
                "accept_beta_terms_and_dpa": True,
                "accept_anti_hermes_disclaimer": False,
            },
            format="json",
        )
        self.assertEqual(res_partial.status_code, status.HTTP_400_BAD_REQUEST)

        # Aceptación completa -> persiste timestamps y desbloquea Web + WhatsApp
        res_accept = self.client.post(
            ACCEPT_LEGAL_URL,
            {
                "accept_beta_terms_and_dpa": True,
                "accept_anti_hermes_disclaimer": True,
            },
            format="json",
        )
        self.assertEqual(res_accept.status_code, status.HTTP_200_OK)
        self.assertTrue(res_accept.json()["legal_accepted"])

        self.owner.refresh_from_db()
        self.assertIsNotNone(self.owner.legal_terms_accepted_at)
        self.assertIsNotNone(self.owner.dpa_accepted_at)
        self.assertIsNotNone(self.owner.anti_hermes_disclaimed_at)
        self.assertEqual(self.owner.legal_terms_version, "beta-v1.0")

        res_web_202 = self.client.post(
            UPLOAD_URL,
            {"file": SimpleUploadedFile("legal_ok.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(res_web_202.status_code, status.HTTP_202_ACCEPTED)

        wa_bytes = _build_pdf_bytes(2)
        raw_body_ok, ts_ok, evt_ok, sig_ok = _sign_m2m_hmac(
            self.HMAC_SECRET,
            {
                "phone": "+34655443322",
                "filename": "wa_legal_ok.pdf",
                "file_base64": base64.b64encode(wa_bytes).decode("ascii"),
            },
        )
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            res_wa_202 = self.client.post(
                WA_UPLOAD_URL,
                data=raw_body_ok,
                content_type="application/json",
                HTTP_X_SIMBIONTE_TIMESTAMP=ts_ok,
                HTTP_X_SIMBIONTE_EVENT_ID=evt_ok,
                HTTP_X_SIMBIONTE_SIGNATURE=sig_ok,
            )
        self.assertEqual(res_wa_202.status_code, status.HTTP_202_ACCEPTED)
