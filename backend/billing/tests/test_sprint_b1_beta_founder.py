"""
Tests TDD — Sprint B1 · Beta Cerrada 60 días (BETA_FOUNDER), Feature Flags & Operativa Manual:
  1. Cupo BETA_FOUNDER (150 por defecto y override configurable) -> HTTP 402 en Web y WhatsApp.
  2. Exportaciones CSV habilitadas para BETA_FOUNDER vigente (ON_TRIAL sigue bloqueado HTTP 403).
  3. Exclusión explícita de BETA_FOUNDER del webhook n8n WF-05 (Día 5 trial retention).
  4. Kill-Switch nocturno expira BETA_FOUNDER tras `beta_expires_at` SIN borrar datos del local.
  5. Sin rastro en TrialRegistry, `has_paid_subscription=False` incluso tras PATCH admin,
     `skip_trial=True` al convertir en checkout y limpieza a 500 docs/mes tras webhook `ACTIVE`.
  6. Aislamiento HTTP 503 de Feature Flags (`FEATURE_OPEN_BANKING_ENABLED`,
     `FEATURE_POS_INTEGRATION_ENABLED`, `FEATURE_BILLING_CHECKOUT_ENABLED`, `FEATURE_CFO_CHAT_ENABLED`).
  7. `ManualZClose` & `ManualCashBalance`: validación Decimal, permisos, aislamiento multi-tenant,
     `source='MANUAL'` & `is_fiscal_auditable=False` (Anti-HERMES) e integración en `MetricsService`.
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
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from ai_core.models import AIEngineConfig
from ai_core.services.metrics_service import MetricsService
from ai_core.tasks import dispatch_trial_retention_day5_task
from billing.services import fair_use
from billing.tests.factories import (
    MediaIsolatedTestCase,
    make_ocr_invoice,
    make_restaurant,
    uploaded_pdf,
)
from finance.models import (
    Alert,
    Invoice,
    ManualCashBalance,
    ManualZClose,
    MonthlyFinancialBaseline,
)
from finance.tasks import revoke_expired_or_cancelled_trials_task
from users.models import CustomUser, Restaurant, TrialRegistry

UPLOAD_URL = "/api/v1/finance/invoices/upload/"
EXPORT_INVOICES_URL = "/api/v1/finance/invoices/export/"
EXPORT_REPORT_URL = "/api/v1/dashboard/export-report/"
WA_UPLOAD_URL = "/api/v1/finance/invoices/whatsapp-upload/"
WA_CHAT_URL = "/api/v1/auth/webhooks/n8n-whatsapp-chat/"
LS_WEBHOOK_URL = "/api/v1/auth/webhooks/lemon-squeezy/"
MANUAL_Z_URL = "/api/v1/finance/manual-z-closes/"
MANUAL_BAL_URL = "/api/v1/finance/manual-balances/"
FINANCE_METRICS_URL = "/api/v1/finance/metrics/"


def _sign_m2m_hmac(secret: str, payload: dict[str, Any], event_id: str | None = None) -> tuple[bytes, str, str, str]:
    evt = event_id or f"evt-{uuid.uuid4().hex[:12]}"
    raw_body = json.dumps(payload).encode("utf-8")
    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode("utf-8"),
        f"{ts}.".encode() + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return raw_body, ts, evt, f"sha256={sig}"


class BetaFounderQuotaAndEnforcementTests(MediaIsolatedTestCase):
    """Cupo 150 docs/mes (y override) en Web + WhatsApp y fail-closed cuando expira."""

    HMAC_SECRET = "sprint-b1-wa-hmac-secret"

    def setUp(self) -> None:
        cache.clear()
        self.restaurant = make_restaurant(
            email="beta1@simbionte.test",
            name="Restaurante Beta Uno",
            tax_id="B76543214",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=60),
            has_paid_subscription=False,
            phone="+34600112233",
        )
        self.owner = self.restaurant.owner
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner)

    def _post_whatsapp_pdf(self, content: bytes = b"%PDF-1.4 beta wa") -> Any:
        payload = {
            "event_id": f"evt-{uuid.uuid4().hex[:10]}",
            "phone": "+34600112233",
            "filename": "albaran_beta.pdf",
            "file_base64": base64.b64encode(content).decode("ascii"),
            "supplier": "Makro",
        }
        raw_body, ts, evt, sig = _sign_m2m_hmac(
            self.HMAC_SECRET, payload, event_id=payload["event_id"]
        )
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            return self.client.post(
                WA_UPLOAD_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIMBIONTE_TIMESTAMP=ts,
                HTTP_X_SIMBIONTE_EVENT_ID=evt,
                HTTP_X_SIMBIONTE_SIGNATURE=sig,
            )

    def test_beta_founder_resolves_150_limit_and_enforces_even_with_warn_setting(self) -> None:
        self.assertEqual(fair_use.resolve_plan(self.restaurant), "BETA_FOUNDER")
        self.assertEqual(fair_use.invoice_limit_for(self.restaurant), 150)
        with override_settings(FAIR_USE_ENFORCEMENT="warn"):
            self.assertEqual(fair_use.get_enforcement_mode(self.restaurant), fair_use.MODE_ENFORCE)

    @override_settings(FAIR_USE_ENFORCEMENT="warn")
    @patch("finance.views.safe_celery_delay", return_value=(None, False))
    def test_151st_upload_returns_402_on_web_and_whatsapp(self, _mock_delay: MagicMock) -> None:
        for i in range(150):
            inv = make_ocr_invoice(self.restaurant, supplier=f"Prov {i}")
            fair_use.reserve_invoice_processing(inv)

        res_web = self.client.post(
            UPLOAD_URL, {"file": uploaded_pdf("web151.pdf")}, format="multipart"
        )
        self.assertEqual(res_web.status_code, status.HTTP_402_PAYMENT_REQUIRED)
        self.assertEqual(res_web.json()["code"], "fair_use_exceeded")

        res_wa = self._post_whatsapp_pdf()
        self.assertEqual(res_wa.status_code, status.HTTP_402_PAYMENT_REQUIRED)
        self.assertEqual(res_wa.json()["code"], "fair_use_exceeded")

    @patch("finance.views.safe_celery_delay", return_value=(None, False))
    def test_custom_beta_monthly_invoice_limit_override_works(self, _mock_delay: MagicMock) -> None:
        for i in range(150):
            inv = make_ocr_invoice(self.restaurant, supplier=f"Prov {i}")
            fair_use.reserve_invoice_processing(inv)

        self.owner.beta_monthly_invoice_limit = 200
        self.owner.save(update_fields=["beta_monthly_invoice_limit"])
        self.assertEqual(fair_use.invoice_limit_for(self.restaurant), 200)

        res_151 = self.client.post(
            UPLOAD_URL, {"file": uploaded_pdf("override151.pdf")}, format="multipart"
        )
        self.assertEqual(res_151.status_code, status.HTTP_202_ACCEPTED)

        for i in range(151, 200):
            inv = make_ocr_invoice(self.restaurant, supplier=f"Prov {i}")
            fair_use.reserve_invoice_processing(inv)

        res_201 = self.client.post(
            UPLOAD_URL,
            {
                "file": SimpleUploadedFile(
                    "override201.pdf",
                    b"%PDF-1.4 factura numero 201 unica",
                    content_type="application/pdf",
                )
            },
            format="multipart",
        )
        self.assertEqual(res_201.status_code, status.HTTP_402_PAYMENT_REQUIRED)

    @patch("finance.views.safe_celery_delay", return_value=(None, False))
    def test_expired_or_missing_beta_expires_at_fails_closed_with_403(
        self, _mock_delay: MagicMock
    ) -> None:
        self.owner.beta_expires_at = timezone.now() - datetime.timedelta(minutes=5)
        self.owner.save(update_fields=["beta_expires_at"])

        res_web = self.client.post(
            UPLOAD_URL, {"file": uploaded_pdf("exp.pdf")}, format="multipart"
        )
        self.assertEqual(res_web.status_code, status.HTTP_403_FORBIDDEN)

        res_wa = self._post_whatsapp_pdf()
        self.assertEqual(res_wa.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_wa.json()["code"], "pro_plan_required")

        self.owner.beta_expires_at = None
        self.owner.save(update_fields=["beta_expires_at"])
        res_none = self._post_whatsapp_pdf(b"%PDF-1.4 beta none")
        self.assertEqual(res_none.status_code, status.HTTP_403_FORBIDDEN)


class BetaFounderExportsAndLifecycleTests(TestCase):
    """Exportaciones CSV, exclusión WF-05, Kill-Switch sin borrado y transición Día 45-60."""

    client: APIClient

    def setUp(self) -> None:
        cache.clear()
        self.beta_restaurant = make_restaurant(
            email="beta_life@simbionte.test",
            name="Beta Life",
            tax_id="B12345674",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=2),
            trial_ends_at=timezone.now() + datetime.timedelta(days=2),
            has_paid_subscription=False,
            phone="+34611000111",
        )
        self.beta_owner = self.beta_restaurant.owner
        AIEngineConfig.objects.create(restaurant=self.beta_restaurant, notify_via_whatsapp=True)

        self.trial_restaurant = make_restaurant(
            email="trial_life@simbionte.test",
            name="Trial Life",
            tax_id="B88990011",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=timezone.now() + datetime.timedelta(days=2),
            has_paid_subscription=False,
            phone="+34622000222",
        )
        self.trial_owner = self.trial_restaurant.owner
        AIEngineConfig.objects.create(restaurant=self.trial_restaurant, notify_via_whatsapp=True)

        self.client = APIClient()

    def test_csv_exports_allowed_for_active_beta_founder_but_locked_for_trial_and_expired_beta(
        self,
    ) -> None:
        self.client.force_authenticate(user=self.beta_owner)
        self.assertEqual(self.client.get(EXPORT_INVOICES_URL).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(EXPORT_REPORT_URL).status_code, status.HTTP_200_OK)

        self.client.force_authenticate(user=self.trial_owner)
        res_trial = self.client.get(EXPORT_INVOICES_URL)
        self.assertEqual(res_trial.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_trial.json()["code"], "trial_export_locked")

        self.beta_owner.beta_expires_at = timezone.now() - datetime.timedelta(hours=1)
        self.beta_owner.save(update_fields=["beta_expires_at"])
        self.client.force_authenticate(user=self.beta_owner)
        self.assertEqual(self.client.get(EXPORT_INVOICES_URL).status_code, status.HTTP_403_FORBIDDEN)

    @patch("ai_core.tasks.requests.post")
    def test_wf05_excludes_beta_founder_even_if_expires_in_2_days(
        self, mock_post: MagicMock
    ) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_post.return_value = mock_resp

        with override_settings(
            N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL="https://n8n.simbionte.test/webhook/wf05",
            N8N_WEBHOOK_HMAC_SECRET="wf05-secret",
        ):
            summary = dispatch_trial_retention_day5_task(
                now=timezone.now(), respect_service_window=False
            )

        self.assertEqual(summary["sent"], 1)
        self.assertEqual(mock_post.call_count, 1)
        raw_sent = mock_post.call_args.kwargs["data"]
        dispatched_payload = json.loads(raw_sent.decode("utf-8") if isinstance(raw_sent, bytes) else raw_sent)
        self.assertEqual(dispatched_payload["user_id"], self.trial_owner.id)
        self.assertNotEqual(dispatched_payload["user_id"], self.beta_owner.id)

    def test_kill_switch_revokes_expired_beta_founder_without_deleting_data(self) -> None:
        inv = Invoice.objects.create(
            restaurant=self.beta_restaurant,
            supplier="Proveedor Histórico",
            status=Invoice.Status.PROCESSED,
            source=Invoice.Source.MANUAL,
            total_amount=Decimal("240.00"),
        )
        alert = Alert.objects.create(
            restaurant=self.beta_restaurant,
            type=Alert.AlertType.PRICE_SPIKE,
            severity=Alert.Severity.HIGH,
            description="Subida de aceite",
        )
        zclose = ManualZClose.objects.create(
            restaurant=self.beta_restaurant,
            close_date=timezone.localdate(),
            cash_amount=Decimal("300.00"),
        )
        balance = ManualCashBalance.objects.create(
            restaurant=self.beta_restaurant,
            cash_balance=Decimal("1000.00"),
        )

        # Expiramos beta_owner mientras creamos un segundo BETA_FOUNDER vigente
        self.beta_owner.beta_expires_at = timezone.now() - datetime.timedelta(minutes=10)
        self.beta_owner.save(update_fields=["beta_expires_at"])

        active_beta_rest = make_restaurant(
            email="beta_still_active@simbionte.test",
            name="Beta Still Active",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=30),
            has_paid_subscription=False,
        )

        summary = cast(Any, revoke_expired_or_cancelled_trials_task)()
        self.assertGreaterEqual(summary["users_processed"], 1)

        self.beta_owner.refresh_from_db()
        self.beta_restaurant.refresh_from_db()
        self.assertFalse(self.beta_owner.is_pro)
        self.assertEqual(self.beta_owner.subscription_plan, "FREE")
        self.assertEqual(self.beta_owner.subscription_status, CustomUser.SubscriptionStatus.EXPIRED)
        self.assertFalse(self.beta_restaurant.is_pro)

        # Ningún dato del local debe eliminarse
        self.assertTrue(Restaurant.objects.filter(pk=self.beta_restaurant.pk).exists())
        self.assertTrue(Invoice.objects.filter(pk=inv.pk).exists())
        self.assertTrue(Alert.objects.filter(pk=alert.pk).exists())
        self.assertTrue(ManualZClose.objects.filter(pk=zclose.pk).exists())
        self.assertTrue(ManualCashBalance.objects.filter(pk=balance.pk).exists())

        # Beta vigente intacto
        active_beta_rest.owner.refresh_from_db()
        self.assertTrue(active_beta_rest.owner.is_pro)
        self.assertEqual(
            active_beta_rest.owner.subscription_status,
            CustomUser.SubscriptionStatus.BETA_FOUNDER,
        )

    @patch("finance.views.create_checkout_session")
    def test_no_trial_registry_admin_edit_keeps_unpaid_and_conversion_skips_trial_to_500_limit(
        self, mock_checkout: MagicMock
    ) -> None:
        self.assertEqual(TrialRegistry.objects.count(), 0)
        self.assertFalse(self.beta_owner.has_paid_subscription)

        # Admin actualiza límite/días beta: no escribe en TrialRegistry y mantiene has_paid_subscription=False
        superuser = CustomUser.objects.create_superuser(
            email="founder@simbionte.test", password="SuperSecret123!"
        )
        self.client.force_authenticate(user=superuser)
        res_patch = self.client.patch(
            f"/api/v1/auth/admin/users/{self.beta_restaurant.id}/",
            data={"beta_days": 45, "beta_monthly_invoice_limit": 180},
            format="json",
        )
        self.assertEqual(res_patch.status_code, status.HTTP_200_OK)
        self.beta_owner.refresh_from_db()
        self.assertFalse(self.beta_owner.has_paid_subscription)
        self.assertEqual(self.beta_owner.beta_monthly_invoice_limit, 180)
        self.assertEqual(TrialRegistry.objects.count(), 0)

        # Conversión Día 45-60: checkout fuerza skip_trial=True incluso pidiendo monthly + skip_trial=False
        mock_checkout.return_value = "https://simbionte.lemonsqueezy.com/checkout/abc"
        self.client.force_authenticate(user=self.beta_owner)
        with override_settings(FEATURE_BILLING_CHECKOUT_ENABLED=True):
            res_checkout = self.client.post(
                "/api/v1/finance/billing/checkout-session/",
                data={"cycle": "monthly", "skip_trial": False},
                format="json",
            )
        self.assertEqual(res_checkout.status_code, status.HTTP_200_OK)
        self.assertEqual(mock_checkout.call_args.kwargs["variant_key"], "CFO_PRO_MONTHLY_DIRECT")
        self.assertFalse(res_checkout.json()["trial_applied"])
        self.assertEqual(res_checkout.json()["variant_key"], "CFO_PRO_MONTHLY_DIRECT")

        # Llega webhook ACTIVE de Lemon Squeezy -> limpia campos Beta y sube a 500 docs/mes
        ls_secret = "ls-beta-conversion-secret"
        ls_payload = {
            "meta": {
                "event_name": "subscription_created",
                "webhook_id": "wh-beta-conv-1",
                "custom_data": {"user_id": str(self.beta_owner.id)},
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_beta_conv_1",
                "attributes": {
                    "status": "active",
                    "customer_id": 9001,
                    "user_email": self.beta_owner.email,
                    "variant_name": "Simbionte PRO Monthly",
                },
            },
        }
        raw_body = json.dumps(ls_payload).encode("utf-8")
        sig = hmac.new(ls_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        with override_settings(LEMON_SQUEEZY_WEBHOOK_SECRET=ls_secret):
            res_wh = self.client.post(
                LS_WEBHOOK_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
            )
        self.assertEqual(res_wh.status_code, status.HTTP_200_OK)

        self.beta_owner.refresh_from_db()
        self.assertEqual(self.beta_owner.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)
        self.assertTrue(self.beta_owner.has_paid_subscription)
        self.assertIsNone(self.beta_owner.beta_expires_at)
        self.assertIsNone(self.beta_owner.beta_monthly_invoice_limit)
        self.assertEqual(fair_use.resolve_plan(self.beta_restaurant), "PRO")
        self.assertEqual(fair_use.invoice_limit_for(self.beta_restaurant), 500)


class FeatureFlagsIsolationTests(TestCase):
    """Feature Flags deshabilitados devuelven HTTP 503 y se reflejan en `/api/v1/auth/me/`."""

    def setUp(self) -> None:
        cache.clear()
        self.restaurant = make_restaurant(
            email="flags_beta@simbionte.test",
            name="Flags Local",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=60),
            has_paid_subscription=False,
            phone="+34633445566",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.restaurant.owner)

    @override_settings(
        FEATURE_OPEN_BANKING_ENABLED=False,
        FEATURE_POS_INTEGRATION_ENABLED=False,
        FEATURE_BILLING_CHECKOUT_ENABLED=False,
        FEATURE_CFO_CHAT_ENABLED=False,
    )
    def test_disabled_features_return_503_and_expose_false_flags_in_me(self) -> None:
        res_me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(res_me.status_code, status.HTTP_200_OK)
        self.assertEqual(
            res_me.json()["features"],
            {
                "open_banking": False,
                "pos_integration": False,
                "billing_checkout": False,
                "cfo_chat": False,
            },
        )

        # Open Banking -> 503
        for method, url in (
            ("post", "/api/v1/finance/banking/create-link-token/"),
            ("get", "/api/v1/finance/banking/connections/"),
            ("get", "/api/v1/finance/banking/institutions/"),
            ("get", "/api/v1/finance/banking/transactions/"),
        ):
            res = getattr(self.client, method)(url)
            self.assertEqual(res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
            self.assertEqual(res.json()["code"], "feature_open_banking_disabled")

        # Finance Metrics sigue operando (200) para saldo/Cierre Z manual
        self.assertEqual(self.client.get(FINANCE_METRICS_URL).status_code, status.HTTP_200_OK)

        # POS -> 503
        for method, url in (
            ("get", "/api/v1/pos/connections/"),
            ("post", "/api/v1/pos/connect/"),
            ("get", "/api/v1/pos/poster/auth/"),
        ):
            res = getattr(self.client, method)(url)
            self.assertEqual(res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
            self.assertEqual(res.json()["code"], "feature_pos_disabled")

        # Billing Checkout / Portal -> 503
        for method, url in (
            ("post", "/api/v1/finance/billing/checkout-session/"),
            ("post", "/api/v1/finance/billing/customer-portal/"),
        ):
            res = getattr(self.client, method)(url)
            self.assertEqual(res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
            self.assertEqual(res.json()["code"], "feature_billing_disabled")

        # CFO Chat Web + WhatsApp -> 503
        res_chat = self.client.post("/api/v1/dashboard/chat/", data={"message": "Hola"}, format="json")
        self.assertEqual(res_chat.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(res_chat.json()["code"], "feature_cfo_chat_disabled")

        secret = "wa-chat-flag-secret"
        raw_body, ts, evt, sig = _sign_m2m_hmac(
            secret, {"phone": "+34633445566", "message": "Resumen"}
        )
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=secret):
            res_wa_chat = self.client.post(
                WA_CHAT_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIMBIONTE_TIMESTAMP=ts,
                HTTP_X_SIMBIONTE_EVENT_ID=evt,
                HTTP_X_SIMBIONTE_SIGNATURE=sig,
            )
        self.assertEqual(res_wa_chat.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(res_wa_chat.json()["code"], "feature_cfo_chat_disabled")


class ManualZCloseAndBalanceTests(TestCase):
    """Validación Decimal, RBAC, aislamiento multi-tenant, Anti-HERMES y MetricsService."""

    client: APIClient

    def setUp(self) -> None:
        cache.clear()
        self.rest_a = make_restaurant(
            email="manual_a@simbionte.test",
            name="Local Manual A",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=60),
            has_paid_subscription=False,
        )
        self.rest_b = make_restaurant(
            email="manual_b@simbionte.test",
            name="Local Manual B",
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + datetime.timedelta(days=60),
            has_paid_subscription=False,
        )
        self.staff_user = CustomUser.objects.create_user(
            email="staff_a@simbionte.test",
            password="StaffPassword123",
            role=CustomUser.Role.STAFF,
            is_pro=True,
        )
        self.rest_a.staff_members.add(self.staff_user)
        self.client = APIClient()

    def test_manual_endpoints_enforce_owner_and_pro_and_tenant_isolation(self) -> None:
        # STAFF no puede operar cierres ni saldos manuales
        self.client.force_authenticate(user=self.staff_user)
        self.assertEqual(self.client.get(MANUAL_Z_URL).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get(MANUAL_BAL_URL).status_code, status.HTTP_403_FORBIDDEN)

        # Owner A crea Cierre Z intentando suplantar source/is_fiscal_auditable
        self.client.force_authenticate(user=self.rest_a.owner)
        res_bad = self.client.post(
            MANUAL_Z_URL,
            data={"cash_amount": "-10.00", "card_amount": "100.00"},
            format="json",
        )
        self.assertEqual(res_bad.status_code, status.HTTP_400_BAD_REQUEST)

        res_z = self.client.post(
            MANUAL_Z_URL,
            data={
                "close_date": timezone.localdate().isoformat(),
                "cash_amount": "500.25",
                "card_amount": "800.75",
                "transfer_amount": "200.00",
                "other_expenses": "40.00",
                "notes": "Turno completo",
                "source": "TPV_API",
                "is_fiscal_auditable": True,
            },
            format="json",
        )
        self.assertEqual(res_z.status_code, status.HTTP_201_CREATED)
        z_data = res_z.json()
        self.assertEqual(Decimal(z_data["total_sales"]), Decimal("1501.00"))
        self.assertEqual(z_data["source"], "MANUAL")
        self.assertFalse(z_data["is_fiscal_auditable"])

        res_bal = self.client.post(
            MANUAL_BAL_URL,
            data={
                "cash_balance": "1200.50",
                "bank_balance": "8500.00",
                "crypto_balance": "0.00",
                "notes": "Arqueo cierre",
                "source": "PLAID",
                "is_fiscal_auditable": True,
            },
            format="json",
        )
        self.assertEqual(res_bal.status_code, status.HTTP_201_CREATED)
        bal_data = res_bal.json()
        self.assertEqual(Decimal(bal_data["total_balance"]), Decimal("9700.50"))
        self.assertEqual(bal_data["source"], "MANUAL")
        self.assertFalse(bal_data["is_fiscal_auditable"])

        # Metrics y MetricsService consumen valores manuales sin crear MonthlyFinancialBaseline
        res_metrics = self.client.get(FINANCE_METRICS_URL)
        self.assertEqual(res_metrics.status_code, status.HTTP_200_OK)
        self.assertAlmostEqual(res_metrics.json()["current_balance"], 9700.5)
        self.assertFalse(res_metrics.json()["has_bank_data"])

        dashboard_kpis = MetricsService.get_dashboard_metrics(self.rest_a)
        self.assertAlmostEqual(dashboard_kpis["cash_balance"], 9700.5)
        self.assertAlmostEqual(dashboard_kpis["pos_sales_today"], 1501.0)
        self.assertGreaterEqual(dashboard_kpis["avg_monthly_sales"], 1501.0)
        self.assertEqual(dashboard_kpis["data_source"], "verified_live")
        self.assertEqual(
            MonthlyFinancialBaseline.objects.filter(restaurant=self.rest_a).count(), 0
        )

        # Aislamiento estricto multi-tenant: Owner B no ve registros de Owner A
        self.client.force_authenticate(user=self.rest_b.owner)
        self.assertEqual(self.client.get(MANUAL_Z_URL).json(), [])
        self.assertEqual(self.client.get(MANUAL_BAL_URL).json(), [])
