"""
Tests TDD para la Fase 5 (Omnicanalidad WhatsApp + n8n Bidireccional — Finanzas y Alertas):
  - POST /api/v1/finance/invoices/whatsapp-upload/ (multipart + JSON file_base64)
  - Validación HMAC-SHA256, ventana temporal, anti-replay, resolución E.164 unívoca
  - Plan PRO requerido, Magic Bytes válidos vs spoofed, reserva atómica Fair Use (402)
  - Tarea Celery `send_critical_alert_whatsapp_task` (HMAC, anti-SSRF, opt-out WhatsApp)
  - Disparo desde `ai_core.services.ai_cfo.check_sleeping_dogs` al crear alerta CRITICAL
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import time
import uuid
from decimal import Decimal
from typing import Any, cast
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from ai_core.models import AIEngineConfig
from ai_core.services import ai_cfo
from billing.models import ProcessingUsage
from finance.models import Alert, Invoice
from finance.tasks import process_invoice_ocr, send_critical_alert_whatsapp_task
from users.models import CustomUser, Restaurant


class WhatsAppInvoiceUploadTests(APITestCase):
    HMAC_SECRET = "finance-whatsapp-hmac-secret-2026"
    URL = "/api/v1/finance/invoices/whatsapp-upload/"

    def setUp(self):
        cache.clear()
        self.owner = CustomUser.objects.create_user(
            email="wa_fin_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34 622 334 455",
            first_name="Marta",
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant = Restaurant.objects.create(
            name="Asador WhatsApp",
            owner=self.owner,
            tax_id="B55443322",
            is_pro=True,
        )

    @staticmethod
    def _signed_headers(
        raw_body: bytes,
        secret: str,
        *,
        ts: int | None = None,
        event_id: str | None = None,
    ) -> dict[str, Any]:
        ts_val = str(int(time.time()) if ts is None else ts)
        evt_val = event_id or f"evt-{uuid.uuid4().hex[:16]}"
        sig = hmac.new(
            secret.encode("utf-8"),
            f"{ts_val}.".encode("utf-8") + raw_body,
            hashlib.sha256,
        ).hexdigest()
        return {
            "HTTP_X_SIMBIONTE_TIMESTAMP": ts_val,
            "HTTP_X_SIMBIONTE_EVENT_ID": evt_val,
            "HTTP_X_SIMBIONTE_SIGNATURE": f"sha256={sig}",
        }

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-wa-1"), True))
    def test_multipart_upload_valid_pdf_creates_whatsapp_invoice_and_reserves_fair_use(self, mock_delay):
        pdf_file = SimpleUploadedFile(
            "factura_wa.pdf",
            b"%PDF-1.4\n%Valid PDF bytes",
            content_type="application/pdf",
        )
        raw_body = encode_multipart(
            BOUNDARY,
            {"phone": "0034 622-33-44-55", "supplier": "Makro", "file": pdf_file},
        )
        headers = self._signed_headers(raw_body, self.HMAC_SECRET)

        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp = self.client.post(
                self.URL,
                data=raw_body,
                content_type=MULTIPART_CONTENT,
                **headers,
            )

        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED, msg=resp.data)
        self.assertEqual(resp.data["status"], Invoice.Status.PENDING_OCR)
        self.assertEqual(resp.data["source"], Invoice.Source.WHATSAPP)
        self.assertNotIn("whatsapp_e164", resp.data)
        self.assertEqual(resp.data["quota"]["used"], 1)

        inv = Invoice.objects.get(id=resp.data["invoice_id"])
        self.assertEqual(inv.restaurant_id, self.restaurant.id)
        self.assertEqual(inv.source, Invoice.Source.WHATSAPP)
        self.assertEqual(inv.supplier, "Makro")
        self.assertTrue(ProcessingUsage.objects.filter(invoice_uuid=inv.id).exists())
        mock_delay.assert_called_once_with(process_invoice_ocr, str(inv.id))

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-wa-2"), True))
    def test_json_base64_upload_valid_jpeg_succeeds_and_spoofed_magic_bytes_rejected(self, mock_delay):
        # 1) JPEG válido en base64
        jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01"
        payload_ok = {
            "phone": "622334455",
            "filename": "ticket_camara.jpg",
            "file_base64": base64.b64encode(jpeg_bytes).decode("ascii"),
            "content_type": "image/jpeg",
        }
        raw_ok = json.dumps(payload_ok).encode("utf-8")
        headers_ok = self._signed_headers(raw_ok, self.HMAC_SECRET)

        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp_ok = self.client.post(self.URL, data=raw_ok, content_type="application/json", **headers_ok)

        self.assertEqual(resp_ok.status_code, status.HTTP_202_ACCEPTED, msg=resp_ok.data)
        self.assertEqual(resp_ok.data["source"], Invoice.Source.WHATSAPP)
        mock_delay.assert_called_once()

        # 2) Spoofed Magic Bytes (.pdf con contenido HTML) debe rechazarse con 400
        mock_delay.reset_mock()
        payload_spoof = {
            "phone": "+34622334455",
            "filename": "malicioso.pdf",
            "file_base64": base64.b64encode(b"<html>fake pdf</html>").decode("ascii"),
        }
        raw_spoof = json.dumps(payload_spoof).encode("utf-8")
        headers_spoof = self._signed_headers(raw_spoof, self.HMAC_SECRET)

        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp_spoof = self.client.post(self.URL, data=raw_spoof, content_type="application/json", **headers_spoof)

        self.assertEqual(resp_spoof.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("file", resp_spoof.data)
        mock_delay.assert_not_called()

        # 3) Filename traversal Windows / relativo (.. o ..\\..\\)
        for bad_name in ("..", ".", "..\\..\\"):
            payload_bad_name = {
                "phone": "+34622334455",
                "filename": bad_name,
                "file_base64": base64.b64encode(b"%PDF-1.4 ok").decode("ascii"),
            }
            raw_bad = json.dumps(payload_bad_name).encode("utf-8")
            headers_bad = self._signed_headers(raw_bad, self.HMAC_SECRET)
            with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
                r_bad = self.client.post(self.URL, data=raw_bad, content_type="application/json", **headers_bad)
            self.assertEqual(r_bad.status_code, status.HTTP_400_BAD_REQUEST, msg=bad_name)
            self.assertEqual(r_bad.data["code"], "invalid_filename")

    def test_upload_requires_pro_plan_and_enforces_fair_use_402(self):
        # 1) Propietario sin plan PRO -> 403
        self.owner.is_pro = False
        self.owner.save(update_fields=["is_pro"])
        raw_body = json.dumps(
            {
                "phone": "+34622334455",
                "filename": "doc.pdf",
                "file_base64": base64.b64encode(b"%PDF-1.4 ok").decode("ascii"),
            }
        ).encode("utf-8")
        headers = self._signed_headers(raw_body, self.HMAC_SECRET)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            r_non_pro = self.client.post(self.URL, data=raw_body, content_type="application/json", **headers)
        self.assertEqual(r_non_pro.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(r_non_pro.data["code"], "pro_plan_required")

        # 2) Cuota Fair Use agotada en modo enforce -> 402 y rollback atómico de Invoice
        self.owner.is_pro = True
        self.owner.save(update_fields=["is_pro"])
        raw_quota = json.dumps(
            {
                "phone": "+34622334455",
                "filename": "doc2.pdf",
                "file_base64": base64.b64encode(b"%PDF-1.4 ok").decode("ascii"),
            }
        ).encode("utf-8")
        headers_quota = self._signed_headers(raw_quota, self.HMAC_SECRET)
        with override_settings(
            N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET,
            FAIR_USE_ENFORCEMENT="enforce",
            PLAN_LIMITS={"PRO": {"max_locals": 1, "max_invoices_per_month": 0}},
        ):
            r_quota = self.client.post(self.URL, data=raw_quota, content_type="application/json", **headers_quota)

        self.assertEqual(r_quota.status_code, status.HTTP_402_PAYMENT_REQUIRED)
        self.assertEqual(r_quota.data["code"], "fair_use_exceeded")
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant).count(), 0)

        from billing.models import QuotaNudge
        from billing.periods import current_period

        self.assertTrue(
            QuotaNudge.objects.filter(
                restaurant=self.restaurant,
                period=current_period(),
                threshold=QuotaNudge.Threshold.EXHAUSTED,
            ).exists()
        )

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-wa-mime"), True))
    def test_json_base64_upload_accepts_mime_type_fallback(self, mock_delay):
        payload_mime = {
            "phone": "+34622334455",
            "filename": "ticket_mime.png",
            "file_base64": base64.b64encode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR").decode("ascii"),
            "mime_type": "image/png",
        }
        raw_mime = json.dumps(payload_mime).encode("utf-8")
        headers_mime = self._signed_headers(raw_mime, self.HMAC_SECRET)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp = self.client.post(
                self.URL,
                data=raw_mime,
                content_type="application/json",
                **headers_mime,
            )
        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED, msg=resp.data)
        mock_delay.assert_called_once()

    def test_upload_security_hmac_replay_and_ambiguous_phone(self):
        raw_body = json.dumps(
            {
                "phone": "+34622334455",
                "filename": "doc.pdf",
                "file_base64": base64.b64encode(b"%PDF-1.4 ok").decode("ascii"),
            }
        ).encode("utf-8")

        # Secreto vacío -> 401
        headers_ok = self._signed_headers(raw_body, self.HMAC_SECRET, event_id="evt-wa-up-0001")
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=""):
            r_no_sec = self.client.post(self.URL, data=raw_body, content_type="application/json", **headers_ok)
        self.assertEqual(r_no_sec.status_code, status.HTTP_401_UNAUTHORIZED)

        # Timestamp expirado -> 401
        headers_exp = self._signed_headers(raw_body, self.HMAC_SECRET, ts=int(time.time()) - 400)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            r_exp = self.client.post(self.URL, data=raw_body, content_type="application/json", **headers_exp)
        self.assertEqual(r_exp.status_code, status.HTTP_401_UNAUTHORIZED)

        # Replay mismo X-Simbionte-Event-Id -> 409
        with patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="t1"), True)):
            with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
                r1 = self.client.post(self.URL, data=raw_body, content_type="application/json", **headers_ok)
                r2 = self.client.post(self.URL, data=raw_body, content_type="application/json", **headers_ok)
        self.assertEqual(r1.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(r2.status_code, status.HTTP_409_CONFLICT)

        # Ambigüedad >1 owners con mismo teléfono -> 403
        dup = CustomUser.objects.create_user(
            email="wa_dup_fin@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="622334455",
            is_pro=True,
        )
        Restaurant.objects.create(name="Otro Resto", owner=dup, tax_id="B00001111")
        raw_body_ambig = json.dumps(
            {
                "phone": "+34622334455",
                "filename": "doc_ambig.pdf",
                "file_base64": base64.b64encode(b"%PDF-1.4 ok").decode("ascii"),
            }
        ).encode("utf-8")
        headers_ambig = self._signed_headers(raw_body_ambig, self.HMAC_SECRET)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            r_amb = self.client.post(self.URL, data=raw_body_ambig, content_type="application/json", **headers_ambig)
        self.assertEqual(r_amb.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(r_amb.data["code"], "ambiguous_phone")


class CriticalAlertWhatsAppWebhookTests(TestCase):
    """Tests TDD para WF-04: envío proactivo de alertas CRITICAL hacia n8n/WhatsApp."""

    def setUp(self):
        self.owner = CustomUser.objects.create_user(
            email="wa_alert_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="633445566",
            first_name="Elena",
        )
        self.restaurant = Restaurant.objects.create(
            name="La Brasa",
            owner=self.owner,
            tax_id="B77889900",
        )
        self.alert = Alert.objects.create(
            restaurant=self.restaurant,
            type=Alert.AlertType.MERMA_RISK,
            severity=Alert.Severity.CRITICAL,
            title="Sleeping Dog Perecederos",
            description="Compra elevada de perecederos el lunes.",
            action_suggestion="Revisar cámara frigorífica.",
        )

    @override_settings(
        N8N_CRITICAL_ALERT_WEBHOOK_URL="https://n8n.simbionte.test/webhook/critical-alert",
        N8N_WEBHOOK_HMAC_SECRET="critical-alert-secret-2026",
        FRONTEND_APP_URL="https://app.simbionte.net",
    )
    @patch("finance.tasks.requests.post")
    def test_send_critical_alert_whatsapp_task_signs_hmac_and_normalizes_e164(self, mock_post):
        AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=True)
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.raise_for_status.return_value = None
        mock_post.return_value = fake_resp

        res = cast(Any, send_critical_alert_whatsapp_task).run(self.alert.id)
        self.assertEqual(res["status"], "sent")
        mock_post.assert_called_once()

        args, kwargs = mock_post.call_args
        self.assertEqual(args[0], "https://n8n.simbionte.test/webhook/critical-alert")
        raw_body = kwargs["data"]
        headers = kwargs["headers"]
        ts = headers["X-Simbionte-Timestamp"]
        expected_sig = hmac.new(
            b"critical-alert-secret-2026",
            f"{ts}.".encode("utf-8") + raw_body,
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(headers["X-Simbionte-Signature"], f"sha256={expected_sig}")
        self.assertIn("X-Simbionte-Event-Id", headers)

        payload = json.loads(raw_body.decode("utf-8"))
        self.assertEqual(payload["event"], "alert.critical")
        self.assertEqual(payload["alert_id"], self.alert.id)
        self.assertEqual(payload["whatsapp"], "+34633445566")
        self.assertTrue(payload["notify_via_whatsapp"])
        self.assertNotIn("owner_first_name", payload)
        self.assertEqual(payload["alerts_url"], "https://app.simbionte.net/alerts")

    @override_settings(
        N8N_CRITICAL_ALERT_WEBHOOK_URL="https://n8n.simbionte.test/webhook/critical-alert",
        N8N_WEBHOOK_HMAC_SECRET="critical-alert-secret-2026",
    )
    @patch("finance.tasks.requests.post")
    def test_send_critical_alert_respects_whatsapp_opt_out(self, mock_post):
        # Sin AIEngineConfig (sin opt-in explícito) -> skipped_opt_out
        res_no_cfg = cast(Any, send_critical_alert_whatsapp_task).run(self.alert.id)
        self.assertEqual(res_no_cfg["status"], "skipped_opt_out")
        mock_post.assert_not_called()

        AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=False)
        res = cast(Any, send_critical_alert_whatsapp_task).run(self.alert.id)
        self.assertEqual(res["status"], "skipped_opt_out")
        mock_post.assert_not_called()

    @override_settings(
        DEBUG=False,
        N8N_CRITICAL_ALERT_WEBHOOK_URL="http://169.254.169.254/latest/meta-data/",
        N8N_WEBHOOK_HMAC_SECRET="secret",
    )
    @patch("finance.tasks.requests.post")
    def test_send_critical_alert_blocks_ssrf_url(self, mock_post):
        res = cast(Any, send_critical_alert_whatsapp_task).run(self.alert.id)
        self.assertEqual(res["status"], "aborted_invalid_webhook_url")
        mock_post.assert_not_called()

    @override_settings(
        N8N_CRITICAL_ALERT_WEBHOOK_URL="https://n8n.simbionte.test/webhook/critical-alert",
    )
    @patch("utils.helpers.safe_celery_delay")
    def test_ai_cfo_sleeping_dogs_dispatches_critical_alert_task(self, mock_delay):
        # Lunes (weekday == 0), proveedor perecedero, importe > 200
        monday = datetime.date(2026, 11, 16)
        inv = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Frutas Pepe S.L.",
            date=monday,
            total_amount=Decimal("250.00"),
            status=Invoice.Status.PROCESSED,
            source=Invoice.Source.WHATSAPP,
        )
        ai_cfo.check_sleeping_dogs(inv)
        created_alert = Alert.objects.filter(
            restaurant=self.restaurant,
            invoice=inv,
            severity=Alert.Severity.CRITICAL,
        ).first()
        self.assertIsNotNone(created_alert)
        mock_delay.assert_called_once_with(send_critical_alert_whatsapp_task, created_alert.id)

    @override_settings(
        N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/webhook/baseline-skipped",
        N8N_WEBHOOK_HMAC_SECRET="baseline-secret-2026",
    )
    @patch("finance.tasks.requests.post")
    def test_baseline_skipped_webhook_fail_closed_without_ai_engine_config(self, mock_post):
        from finance.tasks import send_baseline_skipped_webhook_task

        # AIEngineConfig.notify_via_whatsapp default debe ser False
        self.assertFalse(cast(Any, AIEngineConfig._meta.get_field("notify_via_whatsapp")).default)

        # Sin AIEngineConfig -> fail-closed (skipped_opt_out)
        skip_task = cast(Any, send_baseline_skipped_webhook_task)
        res = skip_task.run(self.restaurant.id, timezone.now().isoformat())
        self.assertEqual(res["status"], "skipped_opt_out")
        mock_post.assert_not_called()

        # Con AIEngineConfig creado por defecto (default=False) -> también skipped_opt_out
        cfg = AIEngineConfig.objects.create(restaurant=self.restaurant)
        self.assertFalse(cfg.notify_via_whatsapp)
        res_default = skip_task.run(self.restaurant.id, timezone.now().isoformat())
        self.assertEqual(res_default["status"], "skipped_opt_out")
        mock_post.assert_not_called()
