"""
users/tests/test_lemon_squeezy_webhook.py
-----------------------------------------
Suite TDD obligatoria para Fase 1.5 del Sprint 1:
  - [S1-F5-01] LemonSqueezyWebhookView (SEC-06), Anti-Takeover, Idempotencia,
               GuaranteeRefundRegistry, Kill-Switch PSD2, AdminStatsView (149€),
               N8NWhatsAppChatWebhookView (plan PRO), cobertura IsProPlan.
  - [S1-F5-02] Fair Use ("warn", 500 docs), GET billing/usage/, POST billing/customer-portal/.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APIRequestFactory

from finance.models import BankConnection
from users.models import CustomUser, GuaranteeRefundRegistry, Restaurant, TrialRegistry
from users.permissions import IsActivePaidPlan, IsProPlan


class LemonSqueezyWebhookAndKillSwitchTests(TestCase):
    client: APIClient
    WEBHOOK_URL = "/api/v1/auth/webhooks/lemon-squeezy/"
    SECRET = "ls-test-webhook-secret-2026"  # noqa: S105

    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()
        self.owner = CustomUser.objects.create_user(
            email="ls_owner@simbionte.net",
            password="StrongPassword123!",  # noqa: S106
            role=CustomUser.Role.OWNER,
            phone="+34 611 223 344",
            is_pro=False,
            subscription_plan="FREE",
        )
        self.restaurant = Restaurant.objects.create(
            name="Asador Blindado",
            owner=self.owner,
            tax_id="B-12345678",
            is_pro=False,
        )

    def _post_webhook(self, payload_dict: dict[str, Any], *, secret: str | None = None) -> Any:
        raw_body = json.dumps(payload_dict).encode("utf-8")
        used_secret = self.SECRET if secret is None else secret
        sig = hmac.new(used_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        with override_settings(LEMON_SQUEEZY_WEBHOOK_SECRET=self.SECRET):
            return self.client.post(
                self.WEBHOOK_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
            )

    def test_subscription_created_active_and_on_trial_persist_ids_and_rep_code(self) -> None:
        payload_active = {
            "meta": {
                "event_name": "subscription_created",
                "custom_data": {
                    "user_id": str(self.owner.id),
                    "sales_rep_code": "REP_MADRID_01",
                },
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_1001",
                "attributes": {
                    "status": "active",
                    "customer_id": 9001,
                    "user_email": self.owner.email,
                    "renews_at": "2027-01-01T00:00:00Z",
                },
            },
        }
        res = self._post_webhook(payload_active)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json()["status"], "success")

        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertTrue(self.restaurant.is_pro)
        self.assertEqual(self.owner.subscription_plan, "PRO")
        self.assertEqual(self.owner.lemon_squeezy_customer_id, "9001")
        self.assertEqual(self.owner.lemon_squeezy_subscription_id, "sub_1001")
        self.assertEqual(self.owner.sales_rep_code, "REP_MADRID_01")

        # on_trial también activa is_pro en cuenta libre/no pagada
        self.owner.is_pro = False
        self.owner.subscription_status = CustomUser.SubscriptionStatus.FREE
        self.owner.has_paid_subscription = False
        self.owner.save(update_fields=["is_pro", "subscription_status", "has_paid_subscription"])
        payload_trial = {
            "meta": {
                "event_name": "subscription_updated",
                "custom_data": {"user_id": str(self.owner.id)},
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_1001",
                "attributes": {
                    "status": "on_trial",
                    "customer_id": 9001,
                    "user_email": self.owner.email,
                },
            },
        }
        res_trial = self._post_webhook(payload_trial)
        self.assertEqual(res_trial.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertTrue(self.restaurant.is_pro)

    def test_subscription_updated_revokes_on_unpaid_past_due_paused_expired_and_expired_cancelled(self) -> None:
        past_iso = (timezone.now() - timedelta(days=1)).isoformat()
        future_iso = (timezone.now() + timedelta(days=5)).isoformat()

        for bad_status, extra_attrs in (
            ("past_due", {}),
            ("unpaid", {}),
            ("paused", {}),
            ("expired", {}),
            ("cancelled", {}),
            ("cancelled", {"ends_at": past_iso}),
        ):
            self.owner.is_pro = True
            self.owner.subscription_plan = "PRO"
            self.owner.lemon_squeezy_subscription_id = "sub_2002"
            self.owner.save(update_fields=["is_pro", "subscription_plan", "lemon_squeezy_subscription_id"])
            self.restaurant.is_pro = True
            self.restaurant.save(update_fields=["is_pro"])

            payload = {
                "meta": {
                    "event_name": "subscription_updated",
                    "custom_data": {"user_id": str(self.owner.id)},
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_2002",
                    "attributes": {
                        "status": bad_status,
                        "user_email": self.owner.email,
                        **extra_attrs,
                    },
                },
            }
            res = self._post_webhook(payload)
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.owner.refresh_from_db()
            self.restaurant.refresh_from_db()
            self.assertFalse(self.owner.is_pro, msg=f"Status {bad_status} debió revocar user.is_pro")
            self.assertFalse(self.restaurant.is_pro, msg=f"Status {bad_status} debió revocar restaurant.is_pro")
            self.assertEqual(self.owner.subscription_plan, "FREE")

        # cancelled con ends_at futuro conserva acceso hasta finalizar el periodo pagado
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.save(update_fields=["is_pro", "subscription_plan"])
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])

        res_grace = self._post_webhook(
            {
                "meta": {
                    "event_name": "subscription_updated",
                    "custom_data": {"user_id": str(self.owner.id)},
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_2002",
                    "attributes": {
                        "status": "cancelled",
                        "ends_at": future_iso,
                        "user_email": self.owner.email,
                    },
                },
            }
        )
        self.assertEqual(res_grace.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertTrue(self.restaurant.is_pro)

    def test_anti_takeover_blocks_cancellation_with_mismatched_subscription_id(self) -> None:
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.lemon_squeezy_subscription_id = "sub_real_owner_777"
        self.owner.save(update_fields=["is_pro", "subscription_plan", "lemon_squeezy_subscription_id"])
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])

        # Atacante envía email de víctima con otro subscription_id y sin custom_data.user_id
        payload = {
            "meta": {"event_name": "subscription_cancelled"},
            "data": {
                "type": "subscriptions",
                "id": "sub_attacker_999",
                "attributes": {
                    "status": "cancelled",
                    "user_email": self.owner.email,
                },
            },
        }
        res = self._post_webhook(payload)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertTrue(self.restaurant.is_pro)

        # Con subscription_id coincidente sí cancela
        res_valid = self._post_webhook(
            {
                "meta": {"event_name": "subscription_expired"},
                "data": {
                    "type": "subscriptions",
                    "id": "sub_real_owner_777",
                    "attributes": {
                        "status": "expired",
                        "user_email": self.owner.email,
                    },
                },
            }
        )
        self.assertEqual(res_valid.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertFalse(self.owner.is_pro)
        self.assertFalse(self.restaurant.is_pro)

    def test_webhook_idempotency_and_signature_before_cache(self) -> None:
        payload = {
            "meta": {
                "event_name": "subscription_created",
                "webhook_id": "wh_idemp_001",
                "custom_data": {"user_id": str(self.owner.id)},
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_idemp_1",
                "attributes": {
                    "status": "active",
                    "customer_id": 555,
                    "user_email": self.owner.email,
                },
            },
        }
        # Firma inválida NO debe registrar la clave de idempotencia
        res_bad_sig = self._post_webhook(payload, secret="wrong-secret")  # noqa: S106
        self.assertEqual(res_bad_sig.status_code, status.HTTP_403_FORBIDDEN)

        # Primer envío válido activa PRO
        res_1 = self._post_webhook(payload)
        self.assertEqual(res_1.status_code, status.HTTP_200_OK)
        self.assertEqual(res_1.json()["status"], "success")
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_pro)

        # Simulamos revocación posterior en BD y reenvío exacto del primer webhook
        self.owner.is_pro = False
        self.owner.save(update_fields=["is_pro"])
        res_2 = self._post_webhook(payload)
        self.assertEqual(res_2.status_code, status.HTTP_200_OK)
        self.assertEqual(res_2.json()["status"], "duplicate")
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.is_pro)

    @patch("finance.services.banking.factory.get_bank_adapter")
    def test_order_refunded_creates_registry_and_triggers_kill_switch_psd2(self, mock_get_adapter: MagicMock) -> None:
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.save(update_fields=["is_pro", "subscription_plan"])
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])

        gc_conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_name="CaixaBank",
            institution_id="CAIXABANK_CAIXESBB",
            external_connection_id="req_gc_kill_01",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        n43_conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.NORMA43,
            institution_name="Norma 43",
            institution_id="NORMA43",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )

        mock_adapter = MagicMock()
        mock_adapter.revoke_connection.return_value = True
        mock_get_adapter.return_value = mock_adapter

        payload = {
            "meta": {
                "event_name": "order_refunded",
                "custom_data": {"user_id": str(self.owner.id)},
            },
            "data": {
                "type": "orders",
                "id": "ord_refund_9001",
                "attributes": {
                    "status": "refunded",
                    "user_email": self.owner.email,
                },
            },
        }
        res = self._post_webhook(payload)
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertFalse(self.owner.is_pro)
        self.assertFalse(self.restaurant.is_pro)
        self.assertEqual(self.owner.subscription_plan, "FREE")

        reg = GuaranteeRefundRegistry.objects.get(order_id="ord_refund_9001")
        self.assertEqual(reg.restaurant_id, self.restaurant.id)
        self.assertEqual(reg.user_id, self.owner.id)
        self.assertEqual(reg.tax_id_sha256, GuaranteeRefundRegistry.hash_tax_id("B12345678"))
        self.assertEqual(reg.phone_sha256, GuaranteeRefundRegistry.hash_phone("+34611223344"))
        self.assertNotIn("B12345678", reg.tax_id_sha256)
        self.assertNotIn("611223344", reg.phone_sha256)

        mock_get_adapter.assert_called_once_with(BankConnection.Provider.GOCARDLESS)
        mock_adapter.revoke_connection.assert_called_once_with(gc_conn)

        n43_conn.refresh_from_db()
        self.assertFalse(n43_conn.is_active)
        self.assertEqual(n43_conn.status, BankConnection.Status.DISCONNECTED)

    def test_refund_without_order_id_is_idempotent_in_registry(self) -> None:
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.save(update_fields=["is_pro", "subscription_plan"])
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])

        for attempt in ("retry-1", "retry-2"):
            payload = {
                "meta": {
                    "event_name": "order_refunded",
                    "webhook_id": f"wh_no_ord_{attempt}",
                    "custom_data": {"user_id": str(self.owner.id)},
                },
                "data": {
                    "type": "orders",
                    "id": "",
                    "attributes": {
                        "status": "refunded",
                        "user_email": self.owner.email,
                    },
                },
            }
            res = self._post_webhook(payload)
            self.assertEqual(res.status_code, status.HTTP_200_OK)

        regs = GuaranteeRefundRegistry.objects.filter(
            user_id=self.owner.id,
            restaurant_id=self.restaurant.id,
            order_id="",
        )
        self.assertEqual(regs.count(), 1)

    def test_subscription_payment_refunded_prioritizes_attributes_order_id(self) -> None:
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.lemon_squeezy_subscription_id = "sub_refund_555"
        self.owner.save(
            update_fields=["is_pro", "subscription_plan", "lemon_squeezy_subscription_id"]
        )
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])

        sub_invoice_payload = {
            "meta": {
                "event_name": "subscription_payment_refunded",
                "custom_data": {"user_id": str(self.owner.id)},
            },
            "data": {
                "type": "subscription-invoices",
                "id": "sub_inv_555",
                "attributes": {
                    "status": "refunded",
                    "order_id": "ord_shared_555",
                    "subscription_id": "sub_refund_555",
                    "user_email": self.owner.email,
                },
            },
        }
        order_refunded_payload = {
            "meta": {
                "event_name": "order_refunded",
                "custom_data": {"user_id": str(self.owner.id)},
            },
            "data": {
                "type": "orders",
                "id": "ord_shared_555",
                "attributes": {
                    "status": "refunded",
                    "user_email": self.owner.email,
                },
            },
        }

        res_sub = self._post_webhook(sub_invoice_payload)
        res_ord = self._post_webhook(order_refunded_payload)
        self.assertEqual(res_sub.status_code, status.HTTP_200_OK)
        self.assertEqual(res_ord.status_code, status.HTTP_200_OK)

        self.assertEqual(
            GuaranteeRefundRegistry.objects.filter(user_id=self.owner.id).count(),
            1,
        )
        reg = GuaranteeRefundRegistry.objects.get(user_id=self.owner.id)
        self.assertEqual(reg.order_id, "ord_shared_555")

    def test_order_refunded_falls_back_to_restaurant_phone_when_user_phone_empty(self) -> None:
        self.owner.phone = ""
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.save(update_fields=["phone", "is_pro", "subscription_plan"])
        self.restaurant.phone = "+34 699 112 233"
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["phone", "is_pro"])

        payload = {
            "meta": {
                "event_name": "order_refunded",
                "custom_data": {"user_id": str(self.owner.id)},
            },
            "data": {
                "type": "orders",
                "id": "ord_rest_phone_01",
                "attributes": {
                    "status": "refunded",
                    "user_email": self.owner.email,
                },
            },
        }
        res = self._post_webhook(payload)
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        reg = GuaranteeRefundRegistry.objects.get(order_id="ord_rest_phone_01")
        self.assertEqual(
            reg.phone_sha256,
            GuaranteeRefundRegistry.hash_phone("+34699112233"),
        )

    def test_non_ascii_x_signature_returns_403_not_500(self) -> None:
        raw_body = json.dumps({"meta": {"event_name": "subscription_created"}, "data": {}}).encode("utf-8")
        with override_settings(LEMON_SQUEEZY_WEBHOOK_SECRET=self.SECRET):
            res = self.client.post(
                self.WEBHOOK_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIGNATURE="firma-no-ascii-ñáéíóú-🔐",
            )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    @patch("finance.services.banking.factory.get_bank_adapter")
    def test_strict_anti_takeover_blocks_activation_overwrite_and_email_refund(
        self, mock_get_adapter: MagicMock
    ) -> None:
        # Usuario ya vinculado a un customer_id y subscription_id legítimos
        self.owner.is_pro = False
        self.owner.subscription_plan = "FREE"
        self.owner.lemon_squeezy_customer_id = "cust_legit_100"
        self.owner.lemon_squeezy_subscription_id = "sub_legit_100"
        self.owner.save(
            update_fields=["is_pro", "subscription_plan", "lemon_squeezy_customer_id", "lemon_squeezy_subscription_id"]
        )
        self.restaurant.is_pro = False
        self.restaurant.save(update_fields=["is_pro"])

        # (a) Compra fraudulenta por user_email intentando sobrescribir customer_id / subscription_id -> bloqueada
        spoof_activate_payload = {
            "meta": {"event_name": "subscription_created"},
            "data": {
                "type": "subscriptions",
                "id": "sub_attacker_999",
                "attributes": {
                    "status": "active",
                    "customer_id": 999999,
                    "user_email": self.owner.email,
                },
            },
        }
        res_act = self._post_webhook(spoof_activate_payload)
        self.assertEqual(res_act.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertFalse(self.owner.is_pro)
        self.assertFalse(self.restaurant.is_pro)
        self.assertEqual(self.owner.lemon_squeezy_customer_id, "cust_legit_100")
        self.assertEqual(self.owner.lemon_squeezy_subscription_id, "sub_legit_100")

        # (b) order_refunded por user_email sin subscription_id sobre usuario PRO con customer_id distinto -> bloqueado
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.save(update_fields=["is_pro", "subscription_plan"])
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])
        BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_name="BBVA",
            institution_id="BBVA_ES",
            external_connection_id="req_bbva_safe",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )

        spoof_refund_payload = {
            "meta": {"event_name": "order_refunded"},
            "data": {
                "type": "orders",
                "id": "ord_spoof_999",
                "attributes": {
                    "status": "refunded",
                    "customer_id": 888888,
                    "user_email": self.owner.email,
                },
            },
        }
        res_ref = self._post_webhook(spoof_refund_payload)
        self.assertEqual(res_ref.status_code, status.HTTP_200_OK)

        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertTrue(self.restaurant.is_pro)
        self.assertFalse(GuaranteeRefundRegistry.objects.filter(order_id="ord_spoof_999").exists())
        mock_get_adapter.assert_not_called()

    def test_webhook_and_signal_logs_contain_no_pii_or_attributes(self) -> None:
        payload = {
            "meta": {
                "event_name": "subscription_created",
                "custom_data": {"user_id": str(self.owner.id), "secret_note": "pii-leak-check"},
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_log_audit_1",
                "attributes": {
                    "status": "active",
                    "customer_id": 77711,
                    "user_email": self.owner.email,
                },
            },
        }
        with self.assertLogs("users", level="INFO") as captured:
            res = self._post_webhook(payload)
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        # También probar usuario no encontrado (sin meta/attributes en logs)
        missing_payload = {
            "meta": {"event_name": "subscription_cancelled", "secret_note": "pii-leak-check"},
            "data": {
                "type": "subscriptions",
                "id": "sub_unknown_404",
                "attributes": {"status": "cancelled", "user_email": "unknown_pii@simbionte.net"},
            },
        }
        with self.assertLogs("users", level="WARNING") as captured_warn:
            res_missing = self._post_webhook(missing_payload)
        self.assertEqual(res_missing.status_code, status.HTTP_200_OK)

        combined_logs = "\n".join([*captured.output, *captured_warn.output])
        self.assertNotIn(self.owner.email, combined_logs)
        self.assertNotIn("unknown_pii@simbionte.net", combined_logs)
        self.assertNotIn("pii-leak-check", combined_logs)
        self.assertNotIn("customer_portal", combined_logs)

    @patch("finance.services.banking.factory.get_bank_adapter")
    def test_single_matching_billing_id_allows_refund_and_cancellation_while_empty_blocks(
        self, mock_get_adapter: MagicMock
    ) -> None:
        mock_adapter = MagicMock()
        mock_adapter.revoke_connection.return_value = True
        mock_get_adapter.return_value = mock_adapter

        def _reset_pro_user_with_both_ids() -> None:
            self.owner.is_pro = True
            self.owner.subscription_plan = "PRO"
            self.owner.lemon_squeezy_customer_id = "cust_dual_100"
            self.owner.lemon_squeezy_subscription_id = "sub_dual_100"
            self.owner.save(
                update_fields=[
                    "is_pro",
                    "subscription_plan",
                    "lemon_squeezy_customer_id",
                    "lemon_squeezy_subscription_id",
                ]
            )
            self.restaurant.is_pro = True
            self.restaurant.save(update_fields=["is_pro"])

        # (c) Sin custom_data.user_id y sin customer_id ni subscription_id -> bloqueado en ambos eventos
        _reset_pro_user_with_both_ids()
        for evt, dtype, status_val in (
            ("order_refunded", "orders", "refunded"),
            ("subscription_cancelled", "subscriptions", "cancelled"),
        ):
            res_blocked = self._post_webhook(
                {
                    "meta": {"event_name": evt},
                    "data": {
                        "type": dtype,
                        "id": "" if dtype == "subscriptions" else "ord_no_ids_00",
                        "attributes": {"status": status_val, "user_email": self.owner.email},
                    },
                }
            )
            self.assertEqual(res_blocked.status_code, status.HTTP_200_OK)
            self.owner.refresh_from_db()
            self.restaurant.refresh_from_db()
            self.assertTrue(self.owner.is_pro)
            self.assertTrue(self.restaurant.is_pro)
        self.assertFalse(GuaranteeRefundRegistry.objects.filter(order_id="ord_no_ids_00").exists())
        mock_get_adapter.assert_not_called()

        # (b) subscription_cancelled sin customer_id y sin custom_data.user_id pero con subscription_id coincidente -> revoca
        res_cancel = self._post_webhook(
            {
                "meta": {"event_name": "subscription_cancelled"},
                "data": {
                    "type": "subscriptions",
                    "id": "sub_dual_100",
                    "attributes": {"status": "cancelled", "user_email": self.owner.email},
                },
            }
        )
        self.assertEqual(res_cancel.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertFalse(self.owner.is_pro)
        self.assertFalse(self.restaurant.is_pro)

        # (a) order_refunded sin subscription_id y sin custom_data.user_id pero con customer_id coincidente -> revoca + registro + Kill-Switch
        _reset_pro_user_with_both_ids()
        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_name="Santander",
            institution_id="SANTANDER_ES",
            external_connection_id="req_sant_dual",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        res_refund = self._post_webhook(
            {
                "meta": {"event_name": "order_refunded"},
                "data": {
                    "type": "orders",
                    "id": "ord_dual_match_100",
                    "attributes": {
                        "status": "refunded",
                        "customer_id": "cust_dual_100",
                        "user_email": self.owner.email,
                    },
                },
            }
        )
        self.assertEqual(res_refund.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertFalse(self.owner.is_pro)
        self.assertFalse(self.restaurant.is_pro)
        self.assertTrue(GuaranteeRefundRegistry.objects.filter(order_id="ord_dual_match_100").exists())
        mock_get_adapter.assert_called_once_with(BankConnection.Provider.GOCARDLESS)
        mock_adapter.revoke_connection.assert_called_once_with(conn)


class AdminMrrAndProCoverageTests(TestCase):
    client: APIClient
    HMAC_SECRET = "test-n8n-whatsapp-hmac-secret-2026"  # noqa: S105

    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()

        self.admin = CustomUser.objects.create_superuser(
            email="admin_f5@simbionte.net",
            password="AdminPassword123!",  # noqa: S106
        )

        self.pro_owner = CustomUser.objects.create_user(
            email="pro_owner_f5@simbionte.net",
            password="StrongPassword123!",  # noqa: S106
            role=CustomUser.Role.OWNER,
            phone="+34622334455",
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
            has_paid_subscription=True,
            lemon_squeezy_customer_id="cust_pro_42",
        )
        self.pro_restaurant = Restaurant.objects.create(
            name="Local PRO",
            owner=self.pro_owner,
            tax_id="B77777771",
            is_pro=True,
        )
        self.pro_staff = CustomUser.objects.create_user(
            email="pro_staff_f5@simbionte.net",
            password="StrongPassword123!",  # noqa: S106
            role=CustomUser.Role.STAFF,
            is_pro=False,
        )
        self.pro_restaurant.staff_members.add(self.pro_staff)

        self.free_owner = CustomUser.objects.create_user(
            email="free_owner_f5@simbionte.net",
            password="StrongPassword123!",  # noqa: S106
            role=CustomUser.Role.OWNER,
            phone="+34633445566",
            is_pro=False,
            subscription_plan="FREE",
        )
        self.free_restaurant = Restaurant.objects.create(
            name="Local FREE",
            owner=self.free_owner,
            tax_id="B88888882",
            is_pro=False,
        )

    def test_admin_stats_uses_149_eur_pro_pricing(self) -> None:
        trial_owner = CustomUser.objects.create_user(
            email="trial_excluded_stats@simbionte.net",
            password="StrongPassword123!",  # noqa: S106
            role=CustomUser.Role.OWNER,
            phone="+34644556677",
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            has_paid_subscription=False,
        )
        Restaurant.objects.create(
            name="Local TRIAL Excluido",
            owner=trial_owner,
            tax_id="B99999993",
            is_pro=True,
        )

        self.client.force_authenticate(user=self.admin)
        res = self.client.get("/api/v1/auth/admin/stats/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        kpis = res.json()["kpis"]
        self.assertEqual(kpis["usuarios_activos"], 1)
        self.assertEqual(kpis["mrr_actual"], 149)
        self.assertEqual(kpis["ltv_promedio"], "N/A")

    def test_n8n_whatsapp_chat_rejects_free_plan_with_403(self) -> None:
        raw_body = json.dumps({"phone": "+34633445566", "message": "Hola"}).encode("utf-8")
        ts_val = str(int(time.time()))
        evt_val = f"evt-{uuid.uuid4().hex[:16]}"
        sig = hmac.new(
            self.HMAC_SECRET.encode("utf-8"),
            f"{ts_val}.".encode() + raw_body,
            hashlib.sha256,
        ).hexdigest()
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            res = self.client.post(
                "/api/v1/auth/webhooks/n8n-whatsapp-chat/",
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIMBIONTE_TIMESTAMP=ts_val,
                HTTP_X_SIMBIONTE_EVENT_ID=evt_val,
                HTTP_X_SIMBIONTE_SIGNATURE=f"sha256={sig}",
            )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res.json()["code"], "pro_plan_required")

    def test_n8n_whatsapp_chat_rejects_expired_or_null_trial_with_403(self) -> None:
        trial_owner = CustomUser.objects.create_user(
            email="wa_chat_expired_trial@simbionte.net",
            password="StrongPassword123!",  # noqa: S106
            role=CustomUser.Role.OWNER,
            phone="+34699887766",
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=timezone.now() - timedelta(minutes=5),
        )
        Restaurant.objects.create(
            name="Local Trial Expirado Chat",
            owner=trial_owner,
            tax_id="B88888899",
            is_pro=True,
        )

        def _send_chat(msg: str) -> Any:
            evt_val = f"evt-{uuid.uuid4().hex[:16]}"
            raw_body = json.dumps(
                {"event_id": evt_val, "phone": "+34699887766", "message": msg}
            ).encode("utf-8")
            ts_val = str(int(time.time()))
            sig = hmac.new(
                self.HMAC_SECRET.encode("utf-8"),
                f"{ts_val}.".encode() + raw_body,
                hashlib.sha256,
            ).hexdigest()
            with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
                return self.client.post(
                    "/api/v1/auth/webhooks/n8n-whatsapp-chat/",
                    data=raw_body,
                    content_type="application/json",
                    HTTP_X_SIMBIONTE_TIMESTAMP=ts_val,
                    HTTP_X_SIMBIONTE_EVENT_ID=evt_val,
                    HTTP_X_SIMBIONTE_SIGNATURE=f"sha256={sig}",
                )

        res_expired = _send_chat("Hola expirado")
        self.assertEqual(res_expired.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_expired.json()["code"], "pro_plan_required")

        trial_owner.trial_ends_at = None
        trial_owner.save(update_fields=["trial_ends_at"])
        res_null = _send_chat("Hola null")
        self.assertEqual(res_null.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_null.json()["code"], "pro_plan_required")

    def test_is_pro_plan_coverage_across_ai_core_and_finance_endpoints(self) -> None:
        protected_get_urls = [
            "/api/v1/dashboard/dashboard/",
            "/api/v1/dashboard/kpis/",
            "/api/v1/dashboard/alerts/",
            "/api/v1/dashboard/gamification/",
            "/api/v1/finance/baseline/",
            "/api/v1/finance/baseline/template/",
            "/api/v1/finance/baseline/advisor-links/",
            "/api/v1/finance/efficiency/",
            "/api/v1/finance/efficiency/shifts/",
            "/api/v1/finance/menu-engineering/",
            "/api/v1/finance/waste-logs/",
        ]
        protected_post_urls = [
            ("/api/v1/dashboard/chat/", {"message": "Hola"}),
            ("/api/v1/finance/baseline/skip/", {}),
            ("/api/v1/finance/baseline/quick-estimate/", {"avg_monthly_sales": "20000", "staff_count": 3}),
            ("/api/v1/finance/baseline/recalculate/", {}),
        ]

        # FREE owner -> 403 en todos los endpoints protegidos por Opción A Blindada
        self.client.force_authenticate(user=self.free_owner)
        for url in protected_get_urls:
            res = self.client.get(url)
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN, msg=f"FREE debió recibir 403 en GET {url}")
        for url, body in protected_post_urls:
            res = self.client.post(url, data=body, format="json")
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN, msg=f"FREE debió recibir 403 en POST {url}")

        # STAFF de local PRO puede leer endpoints permitidos (sin tener is_pro propio)
        self.client.force_authenticate(user=self.pro_staff)
        for url in (
            "/api/v1/dashboard/dashboard/",
            "/api/v1/dashboard/kpis/",
            "/api/v1/dashboard/alerts/",
            "/api/v1/dashboard/gamification/",
            "/api/v1/finance/baseline/",
            "/api/v1/finance/efficiency/",
            "/api/v1/finance/menu-engineering/",
            "/api/v1/finance/waste-logs/",
        ):
            res = self.client.get(url)
            self.assertEqual(res.status_code, status.HTTP_200_OK, msg=f"STAFF PRO debió recibir 200 en GET {url}")

        # OWNER PRO pasa permisos en todos (puede devolver 400 por datos faltantes en recalculate, nunca 403)
        self.client.force_authenticate(user=self.pro_owner)
        for url in protected_get_urls:
            res = self.client.get(url)
            self.assertNotEqual(res.status_code, status.HTTP_403_FORBIDDEN, msg=f"PRO no debió recibir 403 en GET {url}")

    def test_advisor_portal_and_recovery_status_remain_accessible_without_pro_jwt(self) -> None:
        anon = APIClient()
        res_portal = anon.get("/api/v1/finance/baseline/advisor-portal/session/")
        self.assertEqual(res_portal.status_code, status.HTTP_410_GONE)

        with override_settings(N8N_INTERNAL_API_TOKEN="internal-token-123"):  # noqa: S106
            res_rec = anon.get(
                f"/api/v1/finance/baseline/recovery-status/?restaurant_id={self.free_restaurant.id}",
                HTTP_X_INTERNAL_SERVICE_TOKEN="internal-token-123",  # noqa: S106
            )
        self.assertEqual(res_rec.status_code, status.HTTP_200_OK)

    def test_billing_usage_endpoint_returns_500_limit_and_warn_default(self) -> None:
        self.client.force_authenticate(user=self.pro_owner)
        res = self.client.get("/api/v1/finance/billing/usage/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        self.assertEqual(data["plan"], "PRO")
        self.assertEqual(data["limit"], 500)
        self.assertEqual(data["enforcement"], "warn")
        self.assertEqual(data["used"], 0)
        self.assertEqual(data["remaining"], 500)
        self.assertFalse(data["is_warning"])

    @patch("finance.views.requests.get")
    def test_billing_customer_portal_endpoint(self, mock_requests_get: MagicMock) -> None:
        # 1. Sin lemon_squeezy_customer_id -> 400 controlado
        self.client.force_authenticate(user=self.free_owner)
        res_missing = self.client.post("/api/v1/finance/billing/customer-portal/")
        self.assertEqual(res_missing.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_missing.json()["code"], "missing_customer_id")

        # 2. STAFF rechazado con 403 (IsOwnerRole)
        self.client.force_authenticate(user=self.pro_staff)
        res_staff = self.client.post("/api/v1/finance/billing/customer-portal/")
        self.assertEqual(res_staff.status_code, status.HTTP_403_FORBIDDEN)

        # 3. OWNER con customer_id y API key configurada -> 200 con URL firmada
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "data": {
                "id": "cust_pro_42",
                "attributes": {
                    "urls": {
                        "customer_portal": "https://simbionte.lemonsqueezy.com/billing?expires=123&signature=abc",
                    }
                },
            }
        }
        mock_requests_get.return_value = mock_resp

        self.client.force_authenticate(user=self.pro_owner)
        with override_settings(LEMON_SQUEEZY_API_KEY="ls_test_api_key_secret"):
            res_ok = self.client.post("/api/v1/finance/billing/customer-portal/")

        self.assertEqual(res_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(
            res_ok.json()["url"],
            "https://simbionte.lemonsqueezy.com/billing?expires=123&signature=abc",
        )
        mock_requests_get.assert_called_once_with(
            "https://api.lemonsqueezy.com/v1/customers/cust_pro_42",
            headers={
                "Authorization": "Bearer ls_test_api_key_secret",
                "Accept": "application/vnd.api+json",
            },
            timeout=10,
            allow_redirects=False,
        )

        # 4. Rechaza con 502 si customer_portal apunta a dominio externo o contiene credenciales
        for bad_url in (
            "https://evil.example/portal",
            "https://user:pass@app.lemonsqueezy.com/billing",
        ):
            mock_bad = MagicMock()
            mock_bad.status_code = 200
            mock_bad.json.return_value = {
                "data": {"attributes": {"urls": {"customer_portal": bad_url}}}
            }
            mock_requests_get.return_value = mock_bad
            with override_settings(LEMON_SQUEEZY_API_KEY="ls_test_api_key_secret"):
                res_bad = self.client.post("/api/v1/finance/billing/customer-portal/")
            self.assertEqual(res_bad.status_code, status.HTTP_502_BAD_GATEWAY)
            self.assertEqual(res_bad.json()["code"], "invalid_portal_url")


class Sprint2TrialWebhookAndPermissionsTests(TestCase):
    """
    Suite TDD obligatoria para [S2-F2-02]:
      - Máquina de estados en `LemonSqueezyWebhookView`: `ON_TRIAL`, `ACTIVE`,
        revocación inmediata si cancela en `ON_TRIAL` aunque `ends_at` sea futuro,
        `PAST_DUE`, `EXPIRED`, `CANCELLED` y registro inmutable en `TrialRegistry`.
      - Validación fail-closed temporal en `IsProPlan` y nuevo permiso `IsActivePaidPlan`.
    """

    client: APIClient
    WEBHOOK_URL = "/api/v1/auth/webhooks/lemon-squeezy/"
    SECRET = "ls-s2-f2-02-secret-2026"  # noqa: S105

    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()
        self.factory = APIRequestFactory()
        self.admin = CustomUser.objects.create_superuser(
            email="s2_admin_perm@simbionte.net",
            password="AdminPassword123!",  # noqa: S106
        )
        self.owner = CustomUser.objects.create_user(
            email="s2_trial_owner@simbionte.net",
            password="StrongPassword123!",  # noqa: S106
            role=CustomUser.Role.OWNER,
            phone="+34644556677",
            is_pro=False,
            subscription_plan="FREE",
        )
        self.restaurant = Restaurant.objects.create(
            name="Resto Trial S2",
            owner=self.owner,
            tax_id="B12345674",
            is_pro=False,
        )
        self.staff = CustomUser.objects.create_user(
            email="s2_trial_staff@simbionte.net",
            password="StrongPassword123!",  # noqa: S106
            role=CustomUser.Role.STAFF,
            is_pro=False,
        )
        self.restaurant.staff_members.add(self.staff)

    def _post_webhook(self, payload_dict: dict[str, Any]) -> Any:
        raw_body = json.dumps(payload_dict).encode("utf-8")
        sig = hmac.new(self.SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        with override_settings(LEMON_SQUEEZY_WEBHOOK_SECRET=self.SECRET):
            return self.client.post(
                self.WEBHOOK_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
            )

    def test_on_trial_webhook_sets_status_trial_ends_at_and_records_trial_registry(self) -> None:
        trial_end = (timezone.now() + timedelta(days=7)).replace(microsecond=0)
        payload = {
            "meta": {
                "event_name": "subscription_created",
                "custom_data": {
                    "user_id": str(self.owner.id),
                    "restaurant_id": str(self.restaurant.id),
                },
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_trial_s2_01",
                "attributes": {
                    "status": "on_trial",
                    "customer_id": 88001,
                    "user_email": self.owner.email,
                    "trial_ends_at": trial_end.isoformat(),
                    "renews_at": trial_end.isoformat(),
                },
            },
        }
        res = self._post_webhook(payload)
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertTrue(self.restaurant.is_pro)
        self.assertEqual(self.owner.subscription_plan, "PRO")
        self.assertEqual(self.owner.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertIsNotNone(self.owner.trial_ends_at)
        self.assertEqual(self.owner.trial_ends_at, trial_end)
        self.assertTrue(TrialRegistry.has_used_trial(tax_id="B12345674"))
        self.assertTrue(TrialRegistry.has_used_trial(phone="+34644556677"))

        # Fallback a renews_at si trial_ends_at viene nulo
        renews_only = (timezone.now() + timedelta(days=6)).replace(microsecond=0)
        res_fallback = self._post_webhook(
            {
                "meta": {
                    "event_name": "subscription_updated",
                    "custom_data": {"user_id": str(self.owner.id)},
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_trial_s2_01",
                    "attributes": {
                        "status": "on_trial",
                        "customer_id": 88001,
                        "trial_ends_at": None,
                        "renews_at": renews_only.isoformat(),
                    },
                },
            }
        )
        self.assertEqual(res_fallback.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.trial_ends_at, renews_only)

    def test_active_webhook_clears_trial_ends_at_and_sets_active_status(self) -> None:
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
        self.owner.trial_ends_at = timezone.now() + timedelta(days=2)
        self.owner.save(
            update_fields=["is_pro", "subscription_plan", "subscription_status", "trial_ends_at"]
        )

        res = self._post_webhook(
            {
                "meta": {
                    "event_name": "subscription_updated",
                    "custom_data": {"user_id": str(self.owner.id)},
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_active_s2_01",
                    "attributes": {
                        "status": "active",
                        "customer_id": 88002,
                        "renews_at": (timezone.now() + timedelta(days=30)).isoformat(),
                    },
                },
            }
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertEqual(self.owner.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)
        self.assertIsNone(self.owner.trial_ends_at)

    def test_cancel_during_on_trial_revokes_immediately_even_with_future_ends_at(self) -> None:
        future_iso = (timezone.now() + timedelta(days=5)).isoformat()

        for evt in ("subscription_updated", "subscription_cancelled"):
            self.owner.is_pro = True
            self.owner.subscription_plan = "PRO"
            self.owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
            self.owner.trial_ends_at = timezone.now() + timedelta(days=5)
            self.owner.lemon_squeezy_subscription_id = "sub_trial_cancel_01"
            self.owner.save(
                update_fields=[
                    "is_pro",
                    "subscription_plan",
                    "subscription_status",
                    "trial_ends_at",
                    "lemon_squeezy_subscription_id",
                ]
            )
            self.restaurant.is_pro = True
            self.restaurant.save(update_fields=["is_pro"])

            res = self._post_webhook(
                {
                    "meta": {
                        "event_name": evt,
                        "webhook_id": f"wh_trial_cancel_{evt}",
                        "custom_data": {"user_id": str(self.owner.id)},
                    },
                    "data": {
                        "type": "subscriptions",
                        "id": "sub_trial_cancel_01",
                        "attributes": {
                            "status": "cancelled",
                            "ends_at": future_iso,
                        },
                    },
                }
            )
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.owner.refresh_from_db()
            self.restaurant.refresh_from_db()
            self.assertFalse(self.owner.is_pro, msg=f"{evt} en ON_TRIAL debió revocar inmediatamente")
            self.assertFalse(self.restaurant.is_pro)
            self.assertEqual(self.owner.subscription_plan, "FREE")
            self.assertEqual(self.owner.subscription_status, CustomUser.SubscriptionStatus.CANCELLED)
            self.assertIsNone(self.owner.trial_ends_at)

    def test_failed_charge_and_expired_webhooks_map_subscription_status(self) -> None:
        cases = (
            ("subscription_updated", "past_due", CustomUser.SubscriptionStatus.PAST_DUE),
            ("subscription_updated", "unpaid", CustomUser.SubscriptionStatus.PAST_DUE),
            ("subscription_updated", "expired", CustomUser.SubscriptionStatus.EXPIRED),
            ("subscription_expired", "expired", CustomUser.SubscriptionStatus.EXPIRED),
        )
        for idx, (evt, ls_status, expected_status) in enumerate(cases):
            self.owner.is_pro = True
            self.owner.subscription_plan = "PRO"
            self.owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
            self.owner.trial_ends_at = timezone.now() + timedelta(days=1)
            self.owner.save(
                update_fields=[
                    "is_pro",
                    "subscription_plan",
                    "subscription_status",
                    "trial_ends_at",
                ]
            )
            self.restaurant.is_pro = True
            self.restaurant.save(update_fields=["is_pro"])

            res = self._post_webhook(
                {
                    "meta": {
                        "event_name": evt,
                        "webhook_id": f"wh_fail_{idx}",
                        "custom_data": {"user_id": str(self.owner.id)},
                    },
                    "data": {
                        "type": "subscriptions",
                        "id": f"sub_fail_{idx}",
                        "attributes": {"status": ls_status},
                    },
                }
            )
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.owner.refresh_from_db()
            self.restaurant.refresh_from_db()
            self.assertFalse(self.owner.is_pro)
            self.assertFalse(self.restaurant.is_pro)
            self.assertEqual(self.owner.subscription_plan, "FREE")
            self.assertEqual(self.owner.subscription_status, expected_status)
            self.assertIsNone(self.owner.trial_ends_at)

    def test_is_pro_plan_temporal_fail_closed_for_owner_and_staff(self) -> None:
        perm = IsProPlan()
        view = MagicMock()

        def _check(u: CustomUser) -> bool:
            req = self.factory.get("/api/v1/dashboard/kpis/")
            req.user = u
            return perm.has_permission(req, view)

        # 1. ON_TRIAL vigente -> True para OWNER y STAFF
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
        self.owner.trial_ends_at = timezone.now() + timedelta(hours=2)
        self.owner.save(
            update_fields=["is_pro", "subscription_plan", "subscription_status", "trial_ends_at"]
        )
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])
        self.assertTrue(_check(self.owner))
        self.assertTrue(_check(self.staff))
        self.assertTrue(_check(self.admin))

        # 2. ON_TRIAL expirado -> False fail-closed (y HTTP 403 en endpoint real)
        self.owner.trial_ends_at = timezone.now() - timedelta(minutes=1)
        self.owner.save(update_fields=["trial_ends_at"])
        self.assertFalse(_check(self.owner))
        self.assertFalse(_check(self.staff))
        self.assertTrue(_check(self.admin))

        self.client.force_authenticate(user=self.owner)
        res_403 = self.client.get("/api/v1/dashboard/kpis/")
        self.assertEqual(res_403.status_code, status.HTTP_403_FORBIDDEN)

        # 3. ON_TRIAL sin trial_ends_at (None) -> False fail-closed
        self.owner.trial_ends_at = None
        self.owner.save(update_fields=["trial_ends_at"])
        self.assertFalse(_check(self.owner))
        self.assertFalse(_check(self.staff))

    def test_is_active_paid_plan_blocks_on_trial_and_allows_active_or_admin(self) -> None:
        perm = IsActivePaidPlan()
        view = MagicMock()
        self.assertEqual(
            perm.message,
            "Esta función requiere suscripción de pago confirmada "
            "(no disponible durante los 7 días de despliegue inicial).",
        )

        def _check(u: CustomUser) -> bool:
            req = self.factory.get("/api/v1/finance/protected/")
            req.user = u
            return perm.has_permission(req, view)

        # ADMIN siempre True
        self.assertTrue(_check(self.admin))

        # ON_TRIAL -> False para OWNER y STAFF
        self.owner.is_pro = True
        self.owner.subscription_plan = "PRO"
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
        self.owner.trial_ends_at = timezone.now() + timedelta(days=5)
        self.owner.save(
            update_fields=["is_pro", "subscription_plan", "subscription_status", "trial_ends_at"]
        )
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])
        self.assertFalse(_check(self.owner))
        self.assertFalse(_check(self.staff))

        # ACTIVE + is_pro=True -> True para OWNER y STAFF
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
        self.owner.trial_ends_at = None
        self.owner.save(update_fields=["subscription_status", "trial_ends_at"])
        self.assertTrue(_check(self.owner))
        self.assertTrue(_check(self.staff))

        # STAFF falla si owner.is_pro es False aunque restaurant.is_pro sea True
        CustomUser.objects.filter(pk=self.owner.pk).update(is_pro=False)
        self.owner.refresh_from_db()
        # Recargar staff desde DB para evitar cache de relación owner
        fresh_staff = CustomUser.objects.get(pk=self.staff.pk)
        self.assertFalse(_check(self.owner))
        self.assertFalse(_check(fresh_staff))

    def test_zero_total_order_created_never_promotes_trial_to_active_in_either_order(self) -> None:
        paid_perm = IsActivePaidPlan()
        pro_perm = IsProPlan()
        view = MagicMock()

        def _check_perm(perm_obj: Any, u: CustomUser) -> bool:
            req = self.factory.get("/api/v1/finance/protected/")
            req.user = u
            return perm_obj.has_permission(req, view)

        trial_end = (timezone.now() + timedelta(days=7)).replace(microsecond=0)

        # Caso A: subscription_created(on_trial) llega ANTES que order_created(paid, total=0)
        res_sub_first = self._post_webhook(
            {
                "meta": {
                    "event_name": "subscription_created",
                    "webhook_id": "wh_order_trial_case_a_1",
                    "custom_data": {"user_id": str(self.owner.id)},
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_trial_order_a",
                    "attributes": {
                        "status": "on_trial",
                        "customer_id": 91001,
                        "trial_ends_at": trial_end.isoformat(),
                    },
                },
            }
        )
        self.assertEqual(res_sub_first.status_code, status.HTTP_200_OK)

        res_order_after = self._post_webhook(
            {
                "meta": {
                    "event_name": "order_created",
                    "webhook_id": "wh_order_trial_case_a_2",
                    "custom_data": {
                        "user_id": str(self.owner.id),
                        "sales_rep_code": "REP_TRIAL_01",
                    },
                },
                "data": {
                    "type": "orders",
                    "id": "ord_zero_after_1",
                    "attributes": {
                        "status": "paid",
                        "total": 0,
                        "subtotal": 0,
                        "customer_id": 91001,
                    },
                },
            }
        )
        self.assertEqual(res_order_after.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertEqual(self.owner.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertEqual(self.owner.trial_ends_at, trial_end)
        self.assertEqual(self.owner.sales_rep_code, "REP_TRIAL_01")
        self.assertTrue(_check_perm(pro_perm, self.owner))
        self.assertFalse(_check_perm(paid_perm, self.owner))

        # Caso B: order_created(paid, total=0) llega ANTES que subscription_created(on_trial)
        owner_b = CustomUser.objects.create_user(
            email="s2_order_first@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34655667788",
            is_pro=False,
            subscription_plan="FREE",
        )
        Restaurant.objects.create(
            name="Resto Order First",
            owner=owner_b,
            tax_id="B76543214",
            is_pro=False,
        )

        res_order_first = self._post_webhook(
            {
                "meta": {
                    "event_name": "order_created",
                    "webhook_id": "wh_order_trial_case_b_1",
                    "custom_data": {"user_id": str(owner_b.id)},
                },
                "data": {
                    "type": "orders",
                    "id": "ord_zero_before_1",
                    "attributes": {
                        "status": "paid",
                        "total": 0,
                        "subtotal": 0,
                        "customer_id": 91002,
                    },
                },
            }
        )
        self.assertEqual(res_order_first.status_code, status.HTTP_200_OK)
        owner_b.refresh_from_db()
        self.assertFalse(owner_b.is_pro)
        self.assertEqual(owner_b.subscription_status, CustomUser.SubscriptionStatus.FREE)
        self.assertIsNone(owner_b.trial_ends_at)
        self.assertFalse(_check_perm(paid_perm, owner_b))

        res_sub_second = self._post_webhook(
            {
                "meta": {
                    "event_name": "subscription_created",
                    "webhook_id": "wh_order_trial_case_b_2",
                    "custom_data": {"user_id": str(owner_b.id)},
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_trial_order_b",
                    "attributes": {
                        "status": "on_trial",
                        "customer_id": 91002,
                        "trial_ends_at": trial_end.isoformat(),
                    },
                },
            }
        )
        self.assertEqual(res_sub_second.status_code, status.HTTP_200_OK)
        owner_b.refresh_from_db()
        self.assertTrue(owner_b.is_pro)
        self.assertEqual(owner_b.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertEqual(owner_b.trial_ends_at, trial_end)
        self.assertTrue(_check_perm(pro_perm, owner_b))
        self.assertFalse(_check_perm(paid_perm, owner_b))

        # Caso C: order_created(paid, total > 0) fuera de ON_TRIAL sí promueve a ACTIVE
        owner_c = CustomUser.objects.create_user(
            email="s2_order_paid@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34666778899",
            is_pro=False,
            subscription_plan="FREE",
        )
        Restaurant.objects.create(
            name="Resto Order Paid",
            owner=owner_c,
            tax_id="B98765431",
            is_pro=False,
        )
        res_paid_order = self._post_webhook(
            {
                "meta": {
                    "event_name": "order_created",
                    "webhook_id": "wh_order_paid_c_1",
                    "custom_data": {"user_id": str(owner_c.id)},
                },
                "data": {
                    "type": "orders",
                    "id": "ord_paid_1428",
                    "attributes": {
                        "status": "paid",
                        "total": 142800,
                        "customer_id": 91003,
                    },
                },
            }
        )
        self.assertEqual(res_paid_order.status_code, status.HTTP_200_OK)
        owner_c.refresh_from_db()
        self.assertTrue(owner_c.is_pro)
        self.assertEqual(owner_c.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)
        self.assertIsNone(owner_c.trial_ends_at)
        self.assertTrue(_check_perm(paid_perm, owner_c))

    def test_webhook_releases_idempotency_on_exception_and_guards_trial_transitions(self) -> None:
        from unittest.mock import patch

        from finance.models import BankConnection

        trial_owner = CustomUser.objects.create_user(
            email="ls_trial_transition@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34677889900",
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            has_paid_subscription=False,
        )
        trial_resto = Restaurant.objects.create(
            name="Resto Trial Transition",
            owner=trial_owner,
            tax_id="B76543219",
            is_pro=True,
        )
        plaid_conn = BankConnection.objects.create(
            restaurant=trial_resto,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_trial",
            institution_name="Santander",
            cursor="trial_30d_cursor",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )

        # 1. Fallo interno en webhook debe liberar clave de idempotencia para permitir reintento
        fail_payload = {
            "meta": {
                "event_name": "subscription_updated",
                "webhook_id": "wh_retry_idemp_1",
                "custom_data": {"user_id": str(trial_owner.id)},
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_retry_1",
                "attributes": {"status": "active", "customer_id": 92001},
            },
        }
        with patch(
            "users.views.LemonSqueezyWebhookView._sync_restaurant_pro",
            side_effect=RuntimeError("DB transient error"),
        ):
            res_fail = self._post_webhook(fail_payload)
            self.assertEqual(res_fail.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)

        # Reintento exitoso con exactamente el mismo webhook_id: NO debe devolver duplicate
        with patch("users.views.safe_celery_delay", return_value=(None, True)) as mock_delay:
            with self.captureOnCommitCallbacks(execute=True):
                res_retry = self._post_webhook(fail_payload)
        self.assertEqual(res_retry.status_code, status.HTTP_200_OK)
        self.assertEqual(res_retry.json()["status"], "success")

        trial_owner.refresh_from_db()
        plaid_conn.refresh_from_db()
        self.assertEqual(trial_owner.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)
        self.assertTrue(trial_owner.has_paid_subscription)
        self.assertIsNone(plaid_conn.cursor)
        mock_delay.assert_called_once()
        self.assertEqual(mock_delay.call_args.args[1], plaid_conn.id)

        # 2. Un evento tardío status="on_trial" NO debe degradar a un usuario ya ACTIVE pagado
        res_stale = self._post_webhook(
            {
                "meta": {
                    "event_name": "subscription_updated",
                    "webhook_id": "wh_stale_trial_1",
                    "custom_data": {"user_id": str(trial_owner.id)},
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_retry_1",
                    "attributes": {"status": "on_trial", "customer_id": 92001},
                },
            }
        )
        self.assertEqual(res_stale.status_code, status.HTTP_200_OK)
        trial_owner.refresh_from_db()
        self.assertEqual(trial_owner.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)

        # 3. _revoke_restaurant_bank_connections limpia credenciales también para NORMA43
        from users.views import _revoke_restaurant_bank_connections

        n43_conn = BankConnection.objects.create(
            restaurant=trial_resto,
            provider=BankConnection.Provider.NORMA43,
            institution_id="norma43",
            institution_name="Norma 43",
            cursor="c_n43",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        _revoke_restaurant_bank_connections(trial_resto)
        n43_conn.refresh_from_db()
        self.assertFalse(n43_conn.is_active)
        self.assertEqual(n43_conn.status, BankConnection.Status.DISCONNECTED)
        self.assertIsNone(n43_conn.cursor)

    @patch("finance.services.banking.factory.get_bank_adapter")
    def test_subscription_expired_and_metadata_hardening_h8_h18_h27_h44(
        self, mock_get_adapter: MagicMock
    ) -> None:
        mock_adapter = MagicMock()
        mock_adapter.revoke_connection.return_value = True
        mock_get_adapter.return_value = mock_adapter

        # [H18] _find_user por email case-insensitive y [H27] renews_at inválido no rompe save()
        res_activate = self._post_webhook(
            {
                "meta": {
                    "event_name": "subscription_created",
                    "webhook_id": "wh_case_email_and_bad_dt",
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_case_01",
                    "attributes": {
                        "status": "active",
                        "customer_id": 93001,
                        "user_email": f"  {self.owner.email.upper()}  ",
                        "renews_at": "invalid-date-format",
                    },
                },
            }
        )
        self.assertEqual(res_activate.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_pro)
        self.assertIsNone(self.owner.subscription_renews_at)

        # [H8] & [H44] subscription_expired revoca conexiones bancarias y scrub siempre ejecuta (incluso si revoke_connection tiene éxito)
        gc_conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_name="CaixaBank",
            institution_id="CAIXABANK_CAIXESBB",
            external_connection_id="req_gc_exp_01",
            encrypted_access_token=b"encrypted-secret-token",
            cursor="cursor-exp-01",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        res_expired = self._post_webhook(
            {
                "meta": {
                    "event_name": "subscription_expired",
                    "webhook_id": "wh_sub_expired_killswitch",
                    "custom_data": {"user_id": str(self.owner.id)},
                },
                "data": {
                    "type": "subscriptions",
                    "id": "sub_case_01",
                    "attributes": {
                        "status": "expired",
                        "user_email": self.owner.email,
                    },
                },
            }
        )
        self.assertEqual(res_expired.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.restaurant.refresh_from_db()
        gc_conn.refresh_from_db()
        self.assertFalse(self.owner.is_pro)
        self.assertFalse(self.restaurant.is_pro)
        self.assertEqual(self.owner.subscription_status, CustomUser.SubscriptionStatus.EXPIRED)
        mock_get_adapter.assert_called_once_with(BankConnection.Provider.GOCARDLESS)
        mock_adapter.revoke_connection.assert_called_once_with(gc_conn)
        self.assertFalse(gc_conn.is_active)
        self.assertEqual(gc_conn.status, BankConnection.Status.DISCONNECTED)
        self.assertIsNone(gc_conn.encrypted_access_token)
        self.assertIsNone(gc_conn.cursor)
