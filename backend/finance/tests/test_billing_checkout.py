"""
finance/tests/test_billing_checkout.py
--------------------------------------
Suite TDD para [S2-F2-01]:
  - Cliente server-side de Lemon Squeezy (`lemonsqueezy_client.py`)
  - Endpoint `POST /api/v1/finance/billing/checkout-session/`
  - Diferenciación Opción B: `monthly`/`semiannual` (trial 7 días solo primer uso)
    vs `annual` (siempre `CFO_PRO_ANNUAL_DIRECT`, cobro Día 1).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache, caches
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient
from users.models import (
    CustomUser,
    GuaranteeRefundRegistry,
    Restaurant,
    TrialRegistry,
)

from finance.services.lemonsqueezy_client import (
    LEMON_SQUEEZY_CHECKOUTS_URL,
    LemonSqueezyConfigurationError,
    LemonSqueezyGatewayError,
    create_checkout_session,
    resolve_checkout_variant_key,
    validate_lemon_squeezy_url,
)


def _variant_map_settings() -> dict[str, Any]:
    return {
        "LEMON_SQUEEZY_API_KEY": "ls_secret_api_key_test",
        "LEMON_SQUEEZY_STORE_ID": "1001",
        "FRONTEND_APP_URL": "https://app.simbionte.net",
        "LEMON_SQUEEZY_VARIANT_MAP": {
            "CFO_PRO_MONTHLY_TRIAL": "var_m_trial",
            "CFO_PRO_MONTHLY_DIRECT": "var_m_direct",
            "CFO_PRO_SEMIANNUAL_TRIAL": "var_s_trial",
            "CFO_PRO_SEMIANNUAL_DIRECT": "var_s_direct",
            "CFO_PRO_ANNUAL_DIRECT": "var_a_direct",
            "CFO_PRO_ANNUAL_TRIAL": None,
            "OPERACIONES_WAITLIST": "var_ops",
        },
    }


class LemonSqueezyClientUnitTests(TestCase):
    def test_resolve_checkout_variant_key_rules(self) -> None:
        # Annual NEVER grants trial
        for used in (False, True):
            for skip in (False, True):
                self.assertEqual(
                    resolve_checkout_variant_key("annual", has_used_trial=used, skip_trial=skip),
                    ("CFO_PRO_ANNUAL_DIRECT", False),
                )

        # Monthly & Semiannual grant trial only when not previously used and not skipped
        self.assertEqual(
            resolve_checkout_variant_key("monthly", has_used_trial=False, skip_trial=False),
            ("CFO_PRO_MONTHLY_TRIAL", True),
        )
        self.assertEqual(
            resolve_checkout_variant_key("semiannual", has_used_trial=False, skip_trial=False),
            ("CFO_PRO_SEMIANNUAL_TRIAL", True),
        )
        self.assertEqual(
            resolve_checkout_variant_key("monthly", has_used_trial=True, skip_trial=False),
            ("CFO_PRO_MONTHLY_DIRECT", False),
        )
        self.assertEqual(
            resolve_checkout_variant_key("semiannual", has_used_trial=True, skip_trial=False),
            ("CFO_PRO_SEMIANNUAL_DIRECT", False),
        )
        self.assertEqual(
            resolve_checkout_variant_key("monthly", has_used_trial=False, skip_trial=True),
            ("CFO_PRO_MONTHLY_DIRECT", False),
        )
        self.assertEqual(
            resolve_checkout_variant_key("semiannual", has_used_trial=False, skip_trial=True),
            ("CFO_PRO_SEMIANNUAL_DIRECT", False),
        )

        with self.assertRaises(ValueError):
            resolve_checkout_variant_key("weekly", has_used_trial=False)

    def test_validate_lemon_squeezy_url_strict(self) -> None:
        self.assertEqual(
            validate_lemon_squeezy_url("https://simbionte.lemonsqueezy.com/checkout/buy/abc"),
            "https://simbionte.lemonsqueezy.com/checkout/buy/abc",
        )
        self.assertEqual(
            validate_lemon_squeezy_url("https://lemonsqueezy.com/checkout/buy/abc"),
            "https://lemonsqueezy.com/checkout/buy/abc",
        )
        for bad_url in (
            "",
            "http://simbionte.lemonsqueezy.com/checkout",
            "https://evil.example/checkout",
            "https://user:pass@simbionte.lemonsqueezy.com/checkout",
            "https://simbionte.lemonsqueezy.com/checkout\r\nInjected: 1",
            "https://simbionte.lemonsqueezy.com\\evil",
        ):
            with self.assertRaises(LemonSqueezyGatewayError, msg=f"Debió fallar: {bad_url!r}"):
                validate_lemon_squeezy_url(bad_url)

    def test_create_checkout_session_rejects_forbidden_or_missing_config(self) -> None:
        with (
            override_settings(**_variant_map_settings()),
            self.assertRaises(LemonSqueezyConfigurationError),
        ):
            create_checkout_session(
                user_id=1,
                email="chef@simbionte.net",
                restaurant_id=10,
                variant_key="CFO_PRO_ANNUAL_TRIAL",
            )

        with (
            override_settings(
                LEMON_SQUEEZY_API_KEY="",
                LEMON_SQUEEZY_STORE_ID="1001",
                LEMON_SQUEEZY_VARIANT_MAP={"CFO_PRO_ANNUAL_DIRECT": "var_a"},
            ),
            self.assertRaises(LemonSqueezyConfigurationError),
        ):
            create_checkout_session(
                user_id=1,
                email="chef@simbionte.net",
                restaurant_id=10,
                variant_key="CFO_PRO_ANNUAL_DIRECT",
            )

    @patch("finance.services.lemonsqueezy_client.requests.post")
    def test_create_checkout_session_builds_jsonapi_payload_and_handles_gateway_errors(
        self, mock_post: MagicMock
    ) -> None:
        mock_ok = MagicMock()
        mock_ok.status_code = 201
        mock_ok.json.return_value = {
            "data": {
                "attributes": {
                    "url": "https://simbionte.lemonsqueezy.com/checkout/custom/chk_123"
                }
            }
        }
        mock_post.return_value = mock_ok

        with override_settings(**_variant_map_settings()):
            url = create_checkout_session(
                user_id=42,
                email="owner@resto.es",
                restaurant_id=99,
                variant_key="CFO_PRO_MONTHLY_TRIAL",
                sales_rep_code="REP_BCN_01",
            )

        self.assertEqual(url, "https://simbionte.lemonsqueezy.com/checkout/custom/chk_123")
        mock_post.assert_called_once()
        call_args = mock_post.call_args
        self.assertEqual(call_args.args[0], LEMON_SQUEEZY_CHECKOUTS_URL)
        self.assertEqual(call_args.kwargs["timeout"], 10)
        self.assertFalse(call_args.kwargs["allow_redirects"])
        sent_payload = call_args.kwargs["json"]
        self.assertEqual(sent_payload["data"]["relationships"]["store"]["data"]["id"], "1001")
        self.assertEqual(sent_payload["data"]["relationships"]["variant"]["data"]["id"], "var_m_trial")
        self.assertEqual(
            sent_payload["data"]["attributes"]["checkout_data"],
            {
                "email": "owner@resto.es",
                "custom": {
                    "user_id": "42",
                    "restaurant_id": "99",
                    "sales_rep_code": "REP_BCN_01",
                },
            },
        )
        self.assertEqual(
            sent_payload["data"]["attributes"]["product_options"]["redirect_url"],
            "https://app.simbionte.net/?checkout=success",
        )

        # Error de red -> LemonSqueezyGatewayError
        mock_post.side_effect = requests.Timeout("timeout")
        with override_settings(**_variant_map_settings()), self.assertRaises(LemonSqueezyGatewayError):
            create_checkout_session(
                user_id=42,
                email="owner@resto.es",
                restaurant_id=99,
                variant_key="CFO_PRO_MONTHLY_TRIAL",
            )


class BillingCheckoutSessionEndpointTests(TestCase):
    URL = "/api/v1/finance/billing/checkout-session/"
    client: APIClient

    def setUp(self) -> None:
        cache.clear()
        caches["throttle_fallback"].clear()
        self.client = APIClient()

        self.owner = CustomUser.objects.create_user(
            email="checkout_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34611223344",
        )
        self.restaurant = Restaurant.objects.create(
            name="Bistró Checkout",
            owner=self.owner,
            tax_id="B12345674",
        )
        self.staff = CustomUser.objects.create_user(
            email="checkout_staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
        )
        self.restaurant.staff_members.add(self.staff)

    def tearDown(self) -> None:
        cache.clear()
        caches["throttle_fallback"].clear()
        super().tearDown()

    def test_auth_and_rbac_guards(self) -> None:
        res_anon = self.client.post(self.URL, data={"cycle": "monthly"}, format="json")
        self.assertEqual(res_anon.status_code, status.HTTP_401_UNAUTHORIZED)

        self.client.force_authenticate(user=self.staff)
        res_staff = self.client.post(self.URL, data={"cycle": "monthly"}, format="json")
        self.assertEqual(res_staff.status_code, status.HTTP_403_FORBIDDEN)

    def test_input_validation_cycle_rep_code_skip_trial_and_onboarding(self) -> None:
        self.client.force_authenticate(user=self.owner)

        # Ciclo inválido
        res_bad_cycle = self.client.post(self.URL, data={"cycle": "weekly"}, format="json")
        self.assertEqual(res_bad_cycle.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_bad_cycle.json()["code"], "invalid_billing_cycle")

        # Código comercial inválido
        res_bad_rep = self.client.post(
            self.URL,
            data={"cycle": "monthly", "sales_rep_code": "REP$BAD SPACE!"},
            format="json",
        )
        self.assertEqual(res_bad_rep.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_bad_rep.json()["code"], "invalid_sales_rep_code")

        # skip_trial no booleano
        res_bad_skip = self.client.post(
            self.URL,
            data={"cycle": "monthly", "skip_trial": "yes"},
            format="json",
        )
        self.assertEqual(res_bad_skip.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_bad_skip.json()["code"], "invalid_skip_trial")

        # Onboarding incompleto: sin tax_id
        self.restaurant.tax_id = None
        self.restaurant.save(update_fields=["tax_id"])
        res_no_cif = self.client.post(self.URL, data={"cycle": "monthly"}, format="json")
        self.assertEqual(res_no_cif.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_no_cif.json()["code"], "onboarding_incomplete")

        # Onboarding incompleto: con tax_id pero sin phone
        self.restaurant.tax_id = "B12345674"
        self.restaurant.save(update_fields=["tax_id"])
        self.owner.phone = None
        self.owner.save(update_fields=["phone"])
        res_no_phone = self.client.post(self.URL, data={"cycle": "monthly"}, format="json")
        self.assertEqual(res_no_phone.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_no_phone.json()["code"], "onboarding_incomplete")

    @patch("finance.services.lemonsqueezy_client.requests.post")
    def test_differentiated_option_b_monthly_semiannual_vs_annual_and_skip_trial(
        self, mock_post: MagicMock
    ) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {
            "data": {"attributes": {"url": "https://simbionte.lemonsqueezy.com/checkout/buy/ok"}}
        }
        mock_post.return_value = mock_resp

        self.client.force_authenticate(user=self.owner)
        with override_settings(**_variant_map_settings()):
            # 1. Monthly limpio -> TRIAL
            res_m = self.client.post(
                self.URL,
                data={"cycle": "monthly", "sales_rep_code": "REP_01"},
                format="json",
            )
            self.assertEqual(res_m.status_code, status.HTTP_200_OK)
            self.assertEqual(res_m.json()["variant_key"], "CFO_PRO_MONTHLY_TRIAL")
            self.assertTrue(res_m.json()["trial_applied"])
            self.assertEqual(
                mock_post.call_args.kwargs["json"]["data"]["relationships"]["variant"]["data"]["id"],
                "var_m_trial",
            )

            # 2. Semiannual limpio -> TRIAL
            res_s = self.client.post(self.URL, data={"cycle": "semiannual"}, format="json")
            self.assertEqual(res_s.status_code, status.HTTP_200_OK)
            self.assertEqual(res_s.json()["variant_key"], "CFO_PRO_SEMIANNUAL_TRIAL")
            self.assertTrue(res_s.json()["trial_applied"])
            self.assertEqual(
                mock_post.call_args.kwargs["json"]["data"]["relationships"]["variant"]["data"]["id"],
                "var_s_trial",
            )

            # 3. Annual limpio -> SIEMPRE DIRECT (sin trial)
            res_a = self.client.post(self.URL, data={"cycle": "annual"}, format="json")
            self.assertEqual(res_a.status_code, status.HTTP_200_OK)
            self.assertEqual(res_a.json()["variant_key"], "CFO_PRO_ANNUAL_DIRECT")
            self.assertFalse(res_a.json()["trial_applied"])
            self.assertEqual(
                mock_post.call_args.kwargs["json"]["data"]["relationships"]["variant"]["data"]["id"],
                "var_a_direct",
            )

            # 4. skip_trial=True -> DIRECT
            res_skip = self.client.post(
                self.URL,
                data={"cycle": "monthly", "skip_trial": True},
                format="json",
            )
            self.assertEqual(res_skip.status_code, status.HTTP_200_OK)
            self.assertEqual(res_skip.json()["variant_key"], "CFO_PRO_MONTHLY_DIRECT")
            self.assertFalse(res_skip.json()["trial_applied"])

    @patch("finance.services.lemonsqueezy_client.requests.post")
    def test_anti_abuse_blocks_trial_when_cif_or_phone_in_trial_or_refund_registry(
        self, mock_post: MagicMock
    ) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {
            "data": {"attributes": {"url": "https://simbionte.lemonsqueezy.com/checkout/buy/direct"}}
        }
        mock_post.return_value = mock_resp

        self.client.force_authenticate(user=self.owner)

        # Caso A: CIF ya en TrialRegistry (aunque teléfono sea nuevo)
        TrialRegistry.record_trial(tax_id="B12345674", subscription_id="sub_old_1")
        with override_settings(**_variant_map_settings()):
            res_cif = self.client.post(self.URL, data={"cycle": "monthly"}, format="json")
        self.assertEqual(res_cif.status_code, status.HTTP_200_OK)
        self.assertEqual(res_cif.json()["variant_key"], "CFO_PRO_MONTHLY_DIRECT")
        self.assertFalse(res_cif.json()["trial_applied"])

        # Caso B: Cuenta nueva con CIF nuevo pero teléfono previo en GuaranteeRefundRegistry
        other_owner = CustomUser.objects.create_user(
            email="refund_abuser@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34699887766",
        )
        Restaurant.objects.create(
            name="Resto Nuevo",
            owner=other_owner,
            tax_id="B76543214",
        )
        GuaranteeRefundRegistry.objects.create(
            phone_sha256=GuaranteeRefundRegistry.hash_phone("+34699887766"),
            order_id="ord_prev_refund_1",
        )

        self.client.force_authenticate(user=other_owner)
        with override_settings(**_variant_map_settings()):
            res_ref = self.client.post(self.URL, data={"cycle": "semiannual"}, format="json")
        self.assertEqual(res_ref.status_code, status.HTTP_200_OK)
        self.assertEqual(res_ref.json()["variant_key"], "CFO_PRO_SEMIANNUAL_DIRECT")
        self.assertFalse(res_ref.json()["trial_applied"])

    @patch("finance.services.lemonsqueezy_client.requests.post")
    def test_missing_config_returns_503_and_invalid_gateway_url_returns_502(
        self, mock_post: MagicMock
    ) -> None:
        self.client.force_authenticate(user=self.owner)

        with override_settings(
            LEMON_SQUEEZY_API_KEY="",
            LEMON_SQUEEZY_STORE_ID="",
            LEMON_SQUEEZY_VARIANT_MAP={},
        ):
            res_503 = self.client.post(self.URL, data={"cycle": "annual"}, format="json")
        self.assertEqual(res_503.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(res_503.json()["code"], "billing_not_configured")

        mock_bad = MagicMock()
        mock_bad.status_code = 201
        mock_bad.json.return_value = {
            "data": {"attributes": {"url": "https://evil.example/phish"}}
        }
        mock_post.return_value = mock_bad
        with override_settings(**_variant_map_settings()):
            res_502 = self.client.post(self.URL, data={"cycle": "annual"}, format="json")
        self.assertEqual(res_502.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(res_502.json()["code"], "billing_gateway_error")

    @patch("finance.services.lemonsqueezy_client.requests.post")
    def test_has_paid_subscription_user_flag_blocks_trial_variant(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {
            "data": {"attributes": {"url": "https://simbionte.lemonsqueezy.com/checkout/buy/paid"}}
        }
        mock_post.return_value = mock_resp

        self.owner.has_paid_subscription = True
        self.owner.save(update_fields=["has_paid_subscription"])
        self.client.force_authenticate(user=self.owner)
        with override_settings(**_variant_map_settings()):
            res = self.client.post(self.URL, data={"cycle": "monthly"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json()["variant_key"], "CFO_PRO_MONTHLY_DIRECT")
        self.assertFalse(res.json()["trial_applied"])
