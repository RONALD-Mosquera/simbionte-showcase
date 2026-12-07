"""
Tests TDD — Sprint 2 · Fase 2.4 ([S2-F4-01]):
  Orquestación WF-05 Día 5–6 (`dispatch_trial_retention_day5_task`),
  ventana de servicio hostelería (`13:30-16:00`, `20:30-23:30 Europe/Madrid`),
  cálculo real de ahorros + facturas procesadas, idempotencia, firma HMAC-SHA256
  y validez estructural de `n8n_wf05_trial_retention_upgrade.json`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from ai_core.models import AIEngineConfig
from ai_core.tasks import (
    dispatch_trial_retention_day5_task,
    is_hospitality_offpeak_window,
)
from finance.models import Alert, Invoice
from users.models import CustomUser, Restaurant

_MADRID_TZ = ZoneInfo("Europe/Madrid")


class WF05TrialRetentionTaskTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.base_now = datetime(2026, 11, 23, 10, 30, tzinfo=_MADRID_TZ)

        # Día 5-6 elegible: termina en 2 días
        self.owner_day5 = CustomUser.objects.create_user(
            email="day5_owner@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=self.base_now + timedelta(days=2),
            phone="+34611223344",
            first_name="Carlos",
        )
        self.rest_day5 = Restaurant.objects.create(
            name="Bistró Sol",
            owner=self.owner_day5,
            is_pro=True,
            tax_id="B11223344",
        )
        AIEngineConfig.objects.create(restaurant=self.rest_day5, notify_via_whatsapp=True)

        # 2 facturas PROCESSED + 1 PENDING_OCR
        Invoice.objects.create(
            restaurant=self.rest_day5,
            supplier="Proveedor A",
            total_amount=Decimal("120.00"),
            status=Invoice.Status.PROCESSED,
        )
        Invoice.objects.create(
            restaurant=self.rest_day5,
            supplier="Proveedor B",
            total_amount=Decimal("80.00"),
            status=Invoice.Status.PROCESSED,
        )
        Invoice.objects.create(
            restaurant=self.rest_day5,
            supplier="Proveedor C",
            total_amount=Decimal("50.00"),
            status=Invoice.Status.PENDING_OCR,
        )

        # Alerta con ahorro cuantificable (433.00 / 4.33 = 100.00 €/semana)
        Alert.objects.create(
            restaurant=self.rest_day5,
            type=Alert.AlertType.OPPORTUNITY,
            severity=Alert.Severity.MEDIUM,
            title="Ahorro detectado en lácteos",
            description="Ahorro potencial: 433.00 €/mes negociando tarifa.",
        )

        # Excluido: Día 1 (faltan 6 días)
        self.owner_day1 = CustomUser.objects.create_user(
            email="day1_owner@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=self.base_now + timedelta(days=6),
            phone="+34611223355",
        )
        rest_day1 = Restaurant.objects.create(name="Local Día 1", owner=self.owner_day1, is_pro=True)
        AIEngineConfig.objects.create(restaurant=rest_day1, notify_via_whatsapp=True)

        # Excluido: < 1 día restante (Día 7)
        self.owner_day7 = CustomUser.objects.create_user(
            email="day7_owner@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=self.base_now + timedelta(hours=12),
            phone="+34611223366",
        )
        rest_day7 = Restaurant.objects.create(name="Local Día 7", owner=self.owner_day7, is_pro=True)
        AIEngineConfig.objects.create(restaurant=rest_day7, notify_via_whatsapp=True)

        # Excluido: Ya ACTIVE
        self.owner_active = CustomUser.objects.create_user(
            email="active_owner@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
            trial_ends_at=self.base_now + timedelta(days=2),
            phone="+34611223377",
        )
        rest_active = Restaurant.objects.create(name="Local Activo", owner=self.owner_active, is_pro=True)
        AIEngineConfig.objects.create(restaurant=rest_active, notify_via_whatsapp=True)

        # Excluido: opt-out WhatsApp
        self.owner_optout = CustomUser.objects.create_user(
            email="optout_owner@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=self.base_now + timedelta(days=2),
            phone="+34611223388",
        )
        rest_optout = Restaurant.objects.create(name="Local OptOut", owner=self.owner_optout, is_pro=True)
        AIEngineConfig.objects.create(restaurant=rest_optout, notify_via_whatsapp=False)

    def test_is_hospitality_offpeak_window_respects_lunch_and_dinner_peaks(self) -> None:
        self.assertTrue(is_hospitality_offpeak_window(datetime(2026, 11, 23, 13, 29, tzinfo=_MADRID_TZ)))
        self.assertFalse(is_hospitality_offpeak_window(datetime(2026, 11, 23, 13, 30, tzinfo=_MADRID_TZ)))
        self.assertFalse(is_hospitality_offpeak_window(datetime(2026, 11, 23, 15, 59, tzinfo=_MADRID_TZ)))
        self.assertTrue(is_hospitality_offpeak_window(datetime(2026, 11, 23, 16, 0, tzinfo=_MADRID_TZ)))
        self.assertTrue(is_hospitality_offpeak_window(datetime(2026, 11, 23, 20, 29, tzinfo=_MADRID_TZ)))
        self.assertFalse(is_hospitality_offpeak_window(datetime(2026, 11, 23, 20, 30, tzinfo=_MADRID_TZ)))
        self.assertFalse(is_hospitality_offpeak_window(datetime(2026, 11, 23, 23, 29, tzinfo=_MADRID_TZ)))
        self.assertTrue(is_hospitality_offpeak_window(datetime(2026, 11, 23, 23, 30, tzinfo=_MADRID_TZ)))

    @override_settings(
        N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL="https://n8n.simbionte.test/webhook/simbionte-trial-retention",
        N8N_WEBHOOK_HMAC_SECRET="wf05-secret-2026",
    )
    @patch("ai_core.tasks.requests.post")
    def test_dispatch_defers_during_peak_service_window(self, mock_post: MagicMock) -> None:
        peak_time = datetime(2026, 11, 23, 14, 15, tzinfo=_MADRID_TZ)
        result = dispatch_trial_retention_day5_task(now=peak_time, respect_service_window=True)
        self.assertEqual(result["status"], "deferred_peak_service_window")
        self.assertEqual(result["sent"], 0)
        mock_post.assert_not_called()

    @override_settings(
        N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL="https://n8n.simbionte.test/webhook/simbionte-trial-retention",
        N8N_WEBHOOK_HMAC_SECRET="wf05-secret-2026",
        FRONTEND_APP_URL="https://app.simbionte.net",
    )
    @patch("ai_core.tasks.requests.post")
    def test_dispatch_selects_day5_6_trials_computes_savings_and_signs_hmac(
        self, mock_post: MagicMock
    ) -> None:
        fake_resp = MagicMock()
        fake_resp.status_code = 202
        fake_resp.raise_for_status.return_value = None
        mock_post.return_value = fake_resp

        with patch.object(timezone, "now", return_value=self.base_now):
            # Asegurar que la alerta creada quede dentro de los últimos 7 días respecto a base_now
            Alert.objects.filter(restaurant=self.rest_day5).update(created_at=self.base_now - timedelta(days=1))
            result = dispatch_trial_retention_day5_task(now=self.base_now, respect_service_window=True)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["sent"], 1)
        self.assertEqual(result["skipped_opt_out"], 1)
        mock_post.assert_called_once()

        url, kwargs = mock_post.call_args[0][0], mock_post.call_args[1]
        self.assertEqual(url, "https://n8n.simbionte.test/webhook/simbionte-trial-retention")
        raw_body = kwargs["data"]
        headers = kwargs["headers"]

        ts = headers["X-Simbionte-Timestamp"]
        expected_sig = hmac.new(
            b"wf05-secret-2026",
            f"{ts}.".encode() + raw_body,
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(headers["X-Simbionte-Signature"], f"sha256={expected_sig}")
        self.assertIn("X-Simbionte-Event-Id", headers)

        payload = json.loads(raw_body.decode("utf-8"))
        self.assertEqual(payload["event"], "trial.retention_day5")
        self.assertEqual(payload["user_id"], self.owner_day5.id)
        self.assertEqual(payload["whatsapp"], "+34611223344")
        self.assertEqual(payload["processed_invoices_count"], 2)
        self.assertEqual(payload["detected_savings_eur"], 100.0)
        self.assertEqual(
            payload["annual_upgrade_url"],
            "https://app.simbionte.net/pricing?cycle=annual&upgrade=1",
        )
        self.assertIn("En 5 días detectamos 100.00 € en desviaciones sobre tus 2 facturas.", payload["message"])
        self.assertNotIn("prueba gratis", payload["message"].lower())
        self.assertNotIn("prueba gratuita", payload["message"].lower())

    @override_settings(
        N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL="https://n8n.simbionte.test/webhook/simbionte-trial-retention",
        N8N_WEBHOOK_HMAC_SECRET="wf05-secret-2026",
    )
    @patch("ai_core.tasks.requests.post")
    def test_dispatch_is_idempotent_and_cleans_cache_on_network_failure(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.side_effect = requests.exceptions.ConnectionError("n8n down")
        res_fail = dispatch_trial_retention_day5_task(now=self.base_now, respect_service_window=False)
        self.assertEqual(res_fail["sent"], 0)
        self.assertEqual(res_fail["failed"], 1)

        # Al recuperarse n8n, debe poder reintentar porque el fallo limpió la clave idempotente
        mock_post.side_effect = None
        fake_resp = MagicMock()
        fake_resp.status_code = 202
        fake_resp.raise_for_status.return_value = None
        mock_post.return_value = fake_resp

        res_ok = dispatch_trial_retention_day5_task(now=self.base_now, respect_service_window=False)
        self.assertEqual(res_ok["sent"], 1)

        # Segunda ejecución en el mismo ciclo -> idempotente (no reenvía)
        res_dup = dispatch_trial_retention_day5_task(now=self.base_now, respect_service_window=False)
        self.assertEqual(res_dup["sent"], 0)
        self.assertEqual(res_dup["skipped_duplicate"], 1)

    @override_settings(
        DEBUG=False,
        N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL="http://169.254.169.254/latest/meta-data/",
        N8N_WEBHOOK_HMAC_SECRET="wf05-secret-2026",
    )
    @patch("ai_core.tasks.requests.post")
    def test_dispatch_blocks_ssrf_url(self, mock_post: MagicMock) -> None:
        res = dispatch_trial_retention_day5_task(now=self.base_now, respect_service_window=False)
        self.assertEqual(res["status"], "aborted_invalid_webhook_url")
        mock_post.assert_not_called()

    def test_celery_beat_and_wf05_workflow_json_contract(self) -> None:
        beat = settings.CELERY_BEAT_SCHEDULE
        self.assertIn("dispatch-trial-retention-day5-morning", beat)
        self.assertIn("dispatch-trial-retention-day5-afternoon", beat)
        self.assertEqual(
            beat["dispatch-trial-retention-day5-morning"]["task"],
            "ai_core.tasks.dispatch_trial_retention_day5_task",
        )

        wf_path = Path(settings.BASE_DIR).parent / "n8n_wf05_trial_retention_upgrade.json"
        self.assertTrue(wf_path.exists())
        raw_text = wf_path.read_text(encoding="utf-8")
        self.assertNotIn("prueba gratis", raw_text.lower())
        self.assertNotIn("prueba gratuita", raw_text.lower())
        wf_data = json.loads(raw_text)
        node_types = {node["type"] for node in wf_data["nodes"]}
        self.assertIn("n8n-nodes-base.webhook", node_types)
        self.assertIn("n8n-nodes-base.wait", node_types)
        self.assertIn("n8n-nodes-base.httpRequest", node_types)

    @override_settings(
        N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL="https://n8n.simbionte.net/webhook/wf05",
        N8N_WEBHOOK_HMAC_SECRET="wf05-secret-2026",
    )
    @patch("ai_core.tasks.requests.post")
    def test_dispatch_fails_closed_when_cache_raises_redis_error(self, mock_post: MagicMock) -> None:
        from redis.exceptions import RedisError

        with patch("django.core.cache.cache.add", side_effect=RedisError("Redis unavailable")):
            res = dispatch_trial_retention_day5_task(now=self.base_now, respect_service_window=False)

        self.assertEqual(res["sent"], 0)
        self.assertEqual(res["failed"], 1)
        mock_post.assert_not_called()

    @override_settings(
        N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL="https://n8n.simbionte.test/webhook/simbionte-trial-retention",
        N8N_WEBHOOK_HMAC_SECRET="wf05-secret-2026",
    )
    @patch("ai_core.tasks.requests.post")
    def test_dispatch_excludes_inactive_owners_and_formats_days_remaining(
        self, mock_post: MagicMock
    ) -> None:
        fake_resp = MagicMock()
        fake_resp.status_code = 202
        fake_resp.raise_for_status.return_value = None
        mock_post.return_value = fake_resp

        # Desactivar owner_day5 -> no debe enviarse
        self.owner_day5.is_active = False
        self.owner_day5.save(update_fields=["is_active"])

        # Owner con 1 día restante -> "Mañana"
        owner_1d = CustomUser.objects.create_user(
            email="day6_1d@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_active=True,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=self.base_now + timedelta(days=1, hours=2),
            phone="+34611998877",
        )
        rest_1d = Restaurant.objects.create(name="Local 1D", owner=owner_1d, is_pro=True)
        AIEngineConfig.objects.create(restaurant=rest_1d, notify_via_whatsapp=True)

        # Owner con 3 días restantes -> "En 3 días"
        owner_3d = CustomUser.objects.create_user(
            email="day4_3d@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_active=True,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=self.base_now + timedelta(days=3),
            phone="+34611998866",
        )
        rest_3d = Restaurant.objects.create(name="Local 3D", owner=owner_3d, is_pro=True)
        AIEngineConfig.objects.create(restaurant=rest_3d, notify_via_whatsapp=True)

        res = dispatch_trial_retention_day5_task(now=self.base_now, respect_service_window=False)
        self.assertEqual(res["sent"], 2)
        bodies = [json.loads(call.kwargs["data"].decode("utf-8")) for call in mock_post.call_args_list]
        by_user = {b["user_id"]: b for b in bodies}
        self.assertNotIn(self.owner_day5.id, by_user)
        self.assertIn("Mañana se activa tu plan completo", by_user[owner_1d.id]["message"])
        self.assertIn("En 3 días se activa tu plan completo", by_user[owner_3d.id]["message"])
