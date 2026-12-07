import hashlib
import hmac
import json
from typing import Any, cast
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.test import (
    APIClient,
    APIRequestFactory,
    APITestCase,
    force_authenticate,
)
from rest_framework.views import APIView

from users.exceptions import custom_exception_handler
from users.models import CustomUser, Restaurant
from users.permissions import IsRestaurantOwnerOrReadOnly
from users.views import (
    AdminRestaurantViewSet,
    AdminStatsView,
    BetaFeedbackViewSet,
    BetaLeadViewSet,
    LemonSqueezyWebhookView,
)


class CustomUserModelTests(TestCase):
    def setUp(self):
        self.owner = CustomUser.objects.create_user(
            email="owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            first_name="Propietario",
            last_name="Demo",
        )
        self.restaurant = Restaurant.objects.create(
            name="Restaurante Central",
            owner=self.owner,
        )
        self.staff = CustomUser.objects.create_user(
            email="staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            first_name="Empleado",
            last_name="Demo",
        )
        self.staff.workplaces.add(self.restaurant)

    def test_owner_get_restaurant(self):
        self.assertEqual(self.owner.get_restaurant, self.restaurant)

    def test_staff_get_restaurant(self):
        self.assertEqual(self.staff.get_restaurant, self.restaurant)

    def test_user_without_restaurant_returns_none(self):
        orphan_user = CustomUser.objects.create_user(
            email="orphan@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
        )
        self.assertIsNone(orphan_user.get_restaurant)


class LemonSqueezyWebhookTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.user = CustomUser.objects.create_user(
            email="subscriber@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.secret = "test-webhook-secret-xyz"

    def _generate_signature(self, payload: bytes, secret: str) -> str:
        return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()

    def test_webhook_rejects_missing_secret(self):
        payload = json.dumps({"data": {"id": "1"}}).encode("utf-8")
        request = self.factory.post(
            "/api/v1/auth/webhook/lemonsqueezy/",
            data=payload,
            content_type="application/json",
            HTTP_X_SIGNATURE="dummy",
        )
        with self.settings(LEMON_SQUEEZY_WEBHOOK_SECRET=""):
            view = LemonSqueezyWebhookView.as_view()
            response = view(request)
            self.assertEqual(response.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)

    def test_webhook_rejects_invalid_signature(self):
        payload = json.dumps({"data": {"id": "1"}}).encode("utf-8")
        request = self.factory.post(
            "/api/v1/auth/webhook/lemonsqueezy/",
            data=payload,
            content_type="application/json",
            HTTP_X_SIGNATURE="invalid_hex_signature",
        )
        with self.settings(LEMON_SQUEEZY_WEBHOOK_SECRET=self.secret):
            view = LemonSqueezyWebhookView.as_view()
            response = view(request)
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_webhook_subscription_created_updates_renews_at(self):
        renews_at_iso = "2026-12-31T23:59:59Z"
        payload_data = {
            "meta": {
                "event_name": "subscription_created",
                "custom_data": {"user_id": str(self.user.id)},
            },
            "data": {
                "attributes": {
                    "renews_at": renews_at_iso,
                    "status": "active",
                    "user_email": self.user.email,
                }
            },
        }
        payload_bytes = json.dumps(payload_data).encode("utf-8")
        sig = self._generate_signature(payload_bytes, self.secret)

        request = self.factory.post(
            "/api/v1/auth/webhook/lemonsqueezy/",
            data=payload_bytes,
            content_type="application/json",
            HTTP_X_SIGNATURE=sig,
        )
        with self.settings(LEMON_SQUEEZY_WEBHOOK_SECRET=self.secret):
            view = LemonSqueezyWebhookView.as_view()
            response = view(request)
            self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.user.refresh_from_db()
        self.assertTrue(self.user.is_pro)
        self.assertEqual(self.user.subscription_plan, "PRO")
        self.assertIsNotNone(self.user.subscription_renews_at)


class SecurityAndExceptionHandlerTests(TestCase):
    def test_custom_exception_handler_list_payload(self):
        exc = ValidationError(["Primer error", "Segundo error"])
        response = custom_exception_handler(exc, {})
        assert response is not None
        assert response.data is not None
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("errors", response.data)
        self.assertEqual(len(response.data["errors"]), 2)

    def test_custom_exception_handler_dict_payload(self):
        exc = ValidationError({"field_name": ["Campo requerido"]})
        response = custom_exception_handler(exc, {})
        assert response is not None
        assert response.data is not None
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["field_name"], ["Campo requerido"])


class UserPermissionsTests(TestCase):
    def setUp(self):
        self.owner = CustomUser.objects.create_user(
            email="owner_perm@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant = Restaurant.objects.create(name="Restaurante A", owner=self.owner)

        self.other_user = CustomUser.objects.create_user(
            email="other_perm@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.other_restaurant = Restaurant.objects.create(name="Restaurante B", owner=self.other_user)
        self.factory = APIRequestFactory()
        self.permission = IsRestaurantOwnerOrReadOnly()

    def test_owner_has_object_permission(self):
        request = self.factory.get("/")
        force_authenticate(request, user=self.owner)
        self.assertTrue(self.permission.has_object_permission(request, APIView(), self.restaurant))

    def test_non_owner_denied_object_permission_even_on_safe_methods(self):
        request = self.factory.get("/")
        force_authenticate(request, user=self.other_user)
        self.assertFalse(self.permission.has_object_permission(request, APIView(), self.restaurant))


class AdminAndFeedbackEndpointsSecurityTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.regular_user = CustomUser.objects.create_user(
            email="regular@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.admin_user = CustomUser.objects.create_superuser(
            email="admin@simbionte.net",
            password="AdminPassword123!",
        )

    def test_admin_restaurant_viewset_rejects_unauthenticated_and_regular_users(self):
        view = AdminRestaurantViewSet.as_view({"get": "list"})

        # 1. Unauthenticated
        req_unauth = self.factory.get("/api/users/admin/users/")
        res_unauth = view(req_unauth)
        self.assertEqual(res_unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        # 2. Regular Authenticated User (not staff)
        req_reg = self.factory.get("/api/users/admin/users/")
        force_authenticate(req_reg, user=self.regular_user)
        res_reg = view(req_reg)
        self.assertEqual(res_reg.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Admin / Staff User
        req_admin = self.factory.get("/api/users/admin/users/")
        force_authenticate(req_admin, user=self.admin_user)
        res_admin = view(req_admin)
        self.assertEqual(res_admin.status_code, status.HTTP_200_OK)

    def test_admin_stats_view_rejects_unauthenticated_and_regular_users(self):
        view = AdminStatsView.as_view()

        # 1. Unauthenticated
        req_unauth = self.factory.get("/api/users/admin/stats/")
        res_unauth = view(req_unauth)
        self.assertEqual(res_unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        # 2. Regular Authenticated User
        req_reg = self.factory.get("/api/users/admin/stats/")
        force_authenticate(req_reg, user=self.regular_user)
        res_reg = view(req_reg)
        self.assertEqual(res_reg.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Admin / Staff User
        req_admin = self.factory.get("/api/users/admin/stats/")
        force_authenticate(req_admin, user=self.admin_user)
        res_admin = view(req_admin)
        self.assertEqual(res_admin.status_code, status.HTTP_200_OK)

    def test_beta_lead_viewset_requires_admin(self):
        view = BetaLeadViewSet.as_view({"get": "list"})

        req_unauth = self.factory.get("/api/users/admin/leads/")
        res_unauth = view(req_unauth)
        self.assertEqual(res_unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        req_reg = self.factory.get("/api/users/admin/leads/")
        force_authenticate(req_reg, user=self.regular_user)
        res_reg = view(req_reg)
        self.assertEqual(res_reg.status_code, status.HTTP_403_FORBIDDEN)

        req_admin = self.factory.get("/api/users/admin/leads/")
        force_authenticate(req_admin, user=self.admin_user)
        res_admin = view(req_admin)
        self.assertEqual(res_admin.status_code, status.HTTP_200_OK)

    def test_beta_feedback_viewset_allows_public_post_but_restricts_get(self):
        # 1. Public POST should succeed (AllowAny on create)
        view_create = BetaFeedbackViewSet.as_view({"post": "create"})
        req_post = self.factory.post(
            "/api/users/feedback/",
            data={"rating": 5, "feedback_text": "Excelente simulador", "whatsapp": "+34600000000"},
            format="json",
        )
        res_post = view_create(req_post)
        self.assertEqual(res_post.status_code, status.HTTP_201_CREATED)

        # 2. Public GET should fail
        view_list = BetaFeedbackViewSet.as_view({"get": "list"})
        req_get_unauth = self.factory.get("/api/users/feedback/")
        res_get_unauth = view_list(req_get_unauth)
        self.assertEqual(res_get_unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        # 3. Regular User GET should be Forbidden (403)
        req_get_reg = self.factory.get("/api/users/feedback/")
        force_authenticate(req_get_reg, user=self.regular_user)
        res_get_reg = view_list(req_get_reg)
        self.assertEqual(res_get_reg.status_code, status.HTTP_403_FORBIDDEN)

        # 4. Admin GET should be OK (200)
        req_get_admin = self.factory.get("/api/users/feedback/")
        force_authenticate(req_get_admin, user=self.admin_user)
        res_get_admin = view_list(req_get_admin)
        self.assertEqual(res_get_admin.status_code, status.HTTP_200_OK)

    def test_admin_restaurant_partial_update_syncs_owner_is_pro(self):
        view = AdminRestaurantViewSet.as_view({"patch": "partial_update"})
        restaurant = Restaurant.objects.create(name="Restaurante Sync Test", owner=self.regular_user, is_pro=False)
        self.assertFalse(self.regular_user.is_pro)

        # 1. Update to ACTIVE / PRO
        req_patch = self.factory.patch(
            f"/api/users/admin/users/{restaurant.id}/",
            data={"status": "ACTIVE", "subscription_plan": "Simbionte PRO"},
            format="json",
        )
        force_authenticate(req_patch, user=self.admin_user)
        res = view(req_patch, pk=restaurant.id)
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        restaurant.refresh_from_db()
        self.regular_user.refresh_from_db()
        self.assertTrue(restaurant.is_pro)
        self.assertTrue(self.regular_user.is_pro)
        self.assertEqual(self.regular_user.subscription_plan, "PRO")

        # 2. Update to CANCELED
        req_cancel = self.factory.patch(
            f"/api/users/admin/users/{restaurant.id}/",
            data={"status": "CANCELED", "subscription_plan": "Beta Sandbox"},
            format="json",
        )
        force_authenticate(req_cancel, user=self.admin_user)
        res_cancel = view(req_cancel, pk=restaurant.id)
        self.assertEqual(res_cancel.status_code, status.HTTP_200_OK)

        restaurant.refresh_from_db()
        self.regular_user.refresh_from_db()
        self.assertFalse(restaurant.is_pro)
        self.assertFalse(self.regular_user.is_pro)
        self.assertEqual(self.regular_user.subscription_plan, "FREE")

        # 3. Cancelación explícita manteniendo subscription_plan="PRO" en payload debe cancelar (CANCELED tiene prioridad)
        req_reactivate = self.factory.patch(
            f"/api/users/admin/users/{restaurant.id}/",
            data={"status": "ACTIVE", "subscription_plan": "OPERACIONES"},
            format="json",
        )
        force_authenticate(req_reactivate, user=self.admin_user)
        res_ops = view(req_reactivate, pk=restaurant.id)
        self.assertEqual(res_ops.status_code, status.HTTP_200_OK)
        self.regular_user.refresh_from_db()
        self.assertEqual(self.regular_user.subscription_plan, "ENTERPRISE")

        req_cancel_keep_plan = self.factory.patch(
            f"/api/users/admin/users/{restaurant.id}/",
            data={"status": "CANCELED", "subscription_plan": "PRO"},
            format="json",
        )
        force_authenticate(req_cancel_keep_plan, user=self.admin_user)
        res_cancel_2 = view(req_cancel_keep_plan, pk=restaurant.id)
        self.assertEqual(res_cancel_2.status_code, status.HTTP_200_OK)
        restaurant.refresh_from_db()
        self.regular_user.refresh_from_db()
        self.assertFalse(restaurant.is_pro)
        self.assertFalse(self.regular_user.is_pro)
        self.assertEqual(self.regular_user.subscription_plan, "FREE")
        self.assertEqual(self.regular_user.subscription_status, CustomUser.SubscriptionStatus.CANCELLED)

    def test_update_profile_put_full_validation(self):
        from users.views import UpdateProfileView
        view = UpdateProfileView.as_view()

        req = self.factory.put(
            "/api/v1/auth/profile/",
            data={"first_name": "Ronald", "last_name": "Mosquera", "phone": "+34600112233"},
            format="json",
        )
        force_authenticate(req, user=self.regular_user)
        res = view(req)
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        self.regular_user.refresh_from_db()
        self.assertEqual(self.regular_user.first_name, "Ronald")
        self.assertEqual(self.regular_user.last_name, "Mosquera")

    def test_user_feedback_admin_search_fields(self):
        from django.contrib.admin.sites import AdminSite

        from users.admin import UserFeedbackAdmin
        from users.models import UserFeedback

        admin_instance = UserFeedbackAdmin(UserFeedback, AdminSite())
        self.assertIn("message", admin_instance.search_fields)
        self.assertNotIn("comment", admin_instance.search_fields)

        feedback = UserFeedback.objects.create(
            user=self.regular_user,
            rating=5,
            message="Excelente experiencia y análisis de costes.",
        )
        qs, use_distinct = admin_instance.get_search_results(
            request=self.factory.get("/"),
            queryset=UserFeedback.objects.all(),
            search_term="análisis",
        )
        self.assertTrue(qs.filter(id=feedback.id).exists())

    def test_user_feedback_view_dispatches_celery_task(self):
        from unittest.mock import patch

        from users.models import UserFeedback
        from users.views import UserFeedbackView

        view = UserFeedbackView.as_view()
        req = self.factory.post(
            "/api/v1/auth/user-feedback/",
            data={"rating": 5, "message": "Feedback test message", "whatsapp": "+34600123456"},
            format="json",
        )
        force_authenticate(req, user=self.regular_user)

        with patch("users.tasks.send_feedback_email_task.delay") as mock_delay:
            res = view(req)
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)
            self.assertTrue(mock_delay.called)
            created_fb = UserFeedback.objects.filter(user=self.regular_user).latest("id")
            mock_delay.assert_called_once_with(created_fb.id)

    def test_send_feedback_email_task_execution(self):
        from unittest.mock import patch

        from users.models import Restaurant, UserFeedback
        from users.tasks import send_feedback_email_task

        Restaurant.objects.create(name="Resto Test Feedback", owner=self.regular_user)
        feedback = UserFeedback.objects.create(
            user=self.regular_user,
            rating=4,
            message="Gran herramienta para cocina.",
            whatsapp="+34611223344",
        )

        with patch("users.tasks.send_mail") as mock_mail:
            res = send_feedback_email_task(feedback.id)
            self.assertEqual(res["status"], "success")
            self.assertTrue(mock_mail.called)
            args, kwargs = mock_mail.call_args
            self.assertIn("Resto Test Feedback", kwargs["subject"])
            self.assertIn("Gran herramienta para cocina.", kwargs["message"])

    def test_admin_restaurant_destroy_deletes_owner_atomically(self):
        from users.models import Restaurant
        owner = CustomUser.objects.create_user(
            email="to_be_deleted@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        resto = Restaurant.objects.create(name="Resto To Delete", owner=owner)

        view = AdminRestaurantViewSet.as_view({"delete": "destroy"})
        req = self.factory.delete(f"/api/users/admin/users/{resto.id}/")
        force_authenticate(req, user=self.admin_user)

        res = view(req, pk=resto.id)
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Restaurant.objects.filter(id=resto.id).exists())
        self.assertFalse(CustomUser.objects.filter(id=owner.id).exists())


class LemonSqueezyWebhookSecurityTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import caches

        cache.clear()
        caches["throttle_fallback"].clear()
        self.client = APIClient()
        self.secret = "test_webhook_secret_key"
        self.user = CustomUser.objects.create_user(
            email="subscriber@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )

    def test_webhook_handles_non_numeric_user_and_restaurant_id_gracefully(self):
        import hashlib
        import hmac
        import json

        from django.test import override_settings

        payload = {
            "meta": {
                "event_name": "subscription_created",
                "custom_data": {
                    "user_id": "non_numeric_abc",
                    "restaurant_id": "",
                }
            },
            "data": {
                "attributes": {
                    "status": "active",
                    "user_email": "subscriber@simbionte.net",
                    "renews_at": "2026-12-31T23:59:59Z",
                }
            }
        }
        raw_body = json.dumps(payload).encode("utf-8")
        signature = hmac.new(self.secret.encode("utf-8"), msg=raw_body, digestmod=hashlib.sha256).hexdigest()

        with override_settings(LEMON_SQUEEZY_WEBHOOK_SECRET=self.secret):
            response = self.client.post(
                "/api/v1/auth/webhooks/lemon-squeezy/",
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIGNATURE=signature,
            )
            self.assertEqual(response.status_code, 200)
            self.user.refresh_from_db()
            self.assertTrue(self.user.is_pro)
            self.assertEqual(self.user.subscription_plan, "PRO")


class WebAuthnSecurityAndFlowTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import cache

        self.client = APIClient()
        cache.clear()

        self.user = CustomUser.objects.create_user(
            email="passkey_user@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            first_name="Passkey",
            last_name="Tester",
        )
        self.restaurant = Restaurant.objects.create(name="Passkey Restaurant", owner=self.user)

    def test_generate_auth_options_requires_email(self):
        response = self.client.post("/api/v1/auth/webauthn/auth/generate/", data={}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_generate_auth_options_nonexistent_user_and_no_passkey_return_uniform_400(self):
        res_nonexistent = self.client.post(
            "/api/v1/auth/webauthn/auth/generate/",
            data={"email": "nonexistent@simbionte.net"},
            format="json",
        )
        res_no_passkey = self.client.post(
            "/api/v1/auth/webauthn/auth/generate/",
            data={"email": self.user.email},
            format="json",
        )
        self.assertEqual(res_nonexistent.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_no_passkey.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_nonexistent.json(), res_no_passkey.json())

    def test_generate_auth_options_with_credential_stores_challenge_in_cache(self):
        from django.core.cache import cache

        from users.models import WebAuthnCredential

        WebAuthnCredential.objects.create(
            user=self.user,
            credential_id="dGVzdF9jcmVkZW50aWFsX2lk",
            public_key="dGVzdF9wdWJsaWNfa2V5",
            sign_count=0,
        )

        response = self.client.post(
            "/api/v1/auth/webauthn/auth/generate/",
            data={"email": self.user.email},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("challenge", response.json())

        cached_challenge = cache.get(f"webauthn_auth_challenge_{self.user.id}")
        self.assertIsNotNone(cached_challenge)

    def test_credentials_list_requires_authentication(self):
        response = self.client.get("/api/v1/auth/webauthn/credentials/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_credentials_list_returns_tenant_isolation(self):
        from users.models import WebAuthnCredential

        # Credential de self.user
        WebAuthnCredential.objects.create(
            user=self.user,
            credential_id="cred_user_1",
            public_key="key1",
        )

        # Otro usuario
        other_user = CustomUser.objects.create_user(
            email="other_passkey@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        WebAuthnCredential.objects.create(
            user=other_user,
            credential_id="cred_other_user",
            public_key="key2",
        )

        self.client.force_authenticate(user=self.user)
        response = self.client.get("/api/v1/auth/webauthn/credentials/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["credential_id"], "cred_user_1")


class CompleteRegistrationOnboardingTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import caches

        cache.clear()
        caches["throttle_fallback"].clear()
        self.client = APIClient()

        # Usuario recién creado por Google (sin restaurante ni teléfono)
        self.google_user = CustomUser.objects.create_user(
            email="google_new@simbionte.net",
            password="TemporaryRandomPassword123!",
            role=CustomUser.Role.OWNER,
            first_name="Google",
            last_name="User",
        )

    def test_onboarding_requires_authentication(self):
        response = self.client.post("/api/v1/auth/onboarding/", data={}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_onboarding_validates_required_fields(self):
        self.client.force_authenticate(user=self.google_user)

        # Falta restaurante
        res1 = self.client.post("/api/v1/auth/onboarding/", data={"phone": "+34600112233"}, format="json")
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("nombre del restaurante", res1.json().get("error", "").lower())

        # Falta teléfono
        res2 = self.client.post("/api/v1/auth/onboarding/", data={"restaurant_name": "Mi Bar"}, format="json")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("teléfono", res2.json().get("error", "").lower())

    def test_onboarding_creates_restaurant_and_sets_phone(self):
        self.client.force_authenticate(user=self.google_user)

        response = self.client.post(
            "/api/v1/auth/onboarding/",
            data={
                "restaurant_name": "Asador El Roble",
                "phone": "+34 654 321 987",
                "tax_id": "B-98765431",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["restaurant"]["name"], "Asador El Roble")
        self.assertEqual(data["user"]["phone"], "+34654321987")
        self.assertIsNotNone(data["user"]["restaurant"])
        self.assertEqual(data["user"]["restaurant"]["id"], data["restaurant"]["id"])
        self.assertEqual(data["user"]["restaurant"]["name"], "Asador El Roble")
        self.assertEqual(data["user"]["restaurant_id"], data["restaurant"]["id"])

        # Verificar en base de datos (incluyendo phone en Restaurant normalizado a E.164)
        self.google_user.refresh_from_db()
        self.assertEqual(self.google_user.phone, "+34654321987")
        self.assertTrue(hasattr(self.google_user, "restaurant"))
        self.assertEqual(self.google_user.restaurant.name, "Asador El Roble")
        self.assertEqual(self.google_user.restaurant.phone, "+34654321987")
        self.assertEqual(self.google_user.restaurant.tax_id, "B98765431")

        # Enviar tax_id vacío en Sprint 2 devuelve 400 y preserva el CIF previo
        response_blank = self.client.post(
            "/api/v1/auth/onboarding/",
            data={
                "restaurant_name": "Asador El Roble II",
                "phone": "+34 654 000 111",
                "tax_id": "",
            },
            format="json",
        )
        self.assertEqual(response_blank.status_code, status.HTTP_400_BAD_REQUEST)
        self.google_user.restaurant.refresh_from_db()
        self.assertEqual(self.google_user.restaurant.tax_id, "B98765431")

        # Actualizar manteniendo el mismo CIF válido actualiza nombre y teléfono E.164
        response_update = self.client.post(
            "/api/v1/auth/onboarding/",
            data={
                "restaurant_name": "Asador El Roble II",
                "phone": "+34 654 000 111",
                "tax_id": "B98765431",
            },
            format="json",
        )
        self.assertEqual(response_update.status_code, status.HTTP_200_OK)
        self.google_user.restaurant.refresh_from_db()
        self.assertEqual(self.google_user.restaurant.name, "Asador El Roble II")
        self.assertEqual(self.google_user.restaurant.phone, "+34654000111")
        self.assertEqual(self.google_user.restaurant.tax_id, "B98765431")

    def test_restaurant_viewset_isolates_tenant_even_for_admin_simbionte(self):
        other_owner = CustomUser.objects.create_user(
            email="qa_test_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        Restaurant.objects.create(name="qa_test", owner=other_owner, tax_id="B00000001")

        admin_simbionte = CustomUser.objects.create_user(
            email="admin_tenant@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
        )
        own_restaurant = Restaurant.objects.create(
            name="Mi Propio Restaurante",
            owner=admin_simbionte,
            tax_id="B99999999",
        )

        self.client.force_authenticate(user=admin_simbionte)
        response = self.client.get("/api/v1/auth/restaurant/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], own_restaurant.id)
        self.assertEqual(results[0]["name"], "Mi Propio Restaurante")


class Phase1InfrastructureAndTaskTests(TestCase):
    def test_build_caches_uses_redis_when_configured_and_locmem_when_testing_or_empty(self):
        from config.settings import _build_caches

        prod_redis = _build_caches("redis://redis.internal:6379/0", is_testing=False)
        self.assertEqual(
            prod_redis["default"]["BACKEND"],
            "django.core.cache.backends.redis.RedisCache",
        )
        self.assertEqual(prod_redis["default"]["LOCATION"], "redis://redis.internal:6379/0")
        self.assertEqual(prod_redis["default"]["KEY_PREFIX"], "simbionte")

        dev_empty = _build_caches("", is_testing=False)
        self.assertEqual(
            dev_empty["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )

        test_mode = _build_caches("redis://localhost:6379/0", is_testing=True)
        self.assertEqual(
            test_mode["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )

    def test_send_feedback_email_task_resolves_staff_workplace_restaurant(self):
        from unittest.mock import patch

        from users.models import UserFeedback
        from users.tasks import send_feedback_email_task

        owner = CustomUser.objects.create_user(
            email="fb_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        restaurant = Restaurant.objects.create(name="La Taberna Staff", owner=owner)
        staff = CustomUser.objects.create_user(
            email="fb_staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
        )
        staff.workplaces.add(restaurant)
        feedback = UserFeedback.objects.create(
            user=staff,
            rating=5,
            message="Muy util en cocina.",
        )

        with patch("users.tasks.send_mail") as mock_mail:
            res = send_feedback_email_task(feedback.id)
            self.assertEqual(res["status"], "success")
            _, kwargs = mock_mail.call_args
            self.assertIn("La Taberna Staff", kwargs["subject"])
            self.assertIn("La Taberna Staff", kwargs["message"])


class ProfileMassAssignmentAndContractsTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import caches

        cache.clear()
        caches["throttle_fallback"].clear()
        self.client = APIClient()
        self.owner = CustomUser.objects.create_user(
            email="mass_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            first_name="Elena",
            last_name="Ruiz",
            subscription_plan="FREE",
            is_pro=False,
            access_source=CustomUser.AccessSource.FRONTEND,
        )
        self.restaurant = Restaurant.objects.create(
            name="Restaurante Mass",
            owner=self.owner,
            tax_id="B11223344",
        )
        self.staff = CustomUser.objects.create_user(
            email="staff_me@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            first_name="Carlos",
            last_name="Gomez",
        )
        self.staff.workplaces.add(self.restaurant)

    def test_patch_profile_blocks_mass_assignment_and_exposes_contract_fields(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.patch(
            "/api/v1/auth/profile/",
            data={
                "first_name": "Elena Editada",
                "subscription_plan": "ENTERPRISE",
                "access_source": "ADMIN",
                "is_pro": True,
                "role": "ADMIN_SIMBIONTE",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.first_name, "Elena Editada")
        self.assertEqual(self.owner.subscription_plan, "FREE")
        self.assertEqual(self.owner.access_source, CustomUser.AccessSource.FRONTEND)
        self.assertFalse(self.owner.is_pro)
        self.assertEqual(self.owner.role, CustomUser.Role.OWNER)

        payload = response.json()
        self.assertIn("is_staff", payload)
        self.assertIn("is_superuser", payload)
        self.assertIn("subscription_renews_at", payload)
        self.assertEqual(payload["restaurant_id"], self.restaurant.id)
        self.assertIsInstance(payload["restaurant"], dict)
        self.assertEqual(payload["restaurant"]["tax_id"], "B11223344")
        self.assertEqual(payload["restaurant"]["subscription_plan"], "FREE")

    def test_me_endpoint_resolves_staff_workplace_and_admin_flags(self):
        self.client.force_authenticate(user=self.staff)
        response = self.client.get("/api/v1/auth/me/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertIn("is_staff", data)
        self.assertIn("is_superuser", data)
        self.assertFalse(data["is_staff"])
        self.assertFalse(data["is_superuser"])
        self.assertEqual(data["restaurant_id"], self.restaurant.id)
        self.assertIsNotNone(data["restaurant"])
        self.assertEqual(data["restaurant"]["id"], self.restaurant.id)
        self.assertEqual(data["restaurant"]["tax_id"], "B11223344")
        self.assertEqual(data["restaurant"]["subscription_plan"], "FREE")

    def test_register_serializer_validates_password_strength(self):
        from users.serializers import RegisterSerializer

        weak_serializer = RegisterSerializer(
            data={
                "email": "weak@simbionte.net",
                "password": "password",
                "first_name": "Weak",
                "last_name": "User",
                "restaurant_name": "Resto Weak",
            }
        )
        self.assertFalse(weak_serializer.is_valid())
        self.assertIn("password", weak_serializer.errors)

        strong_serializer = RegisterSerializer(
            data={
                "email": "strong@simbionte.net",
                "password": "SimbionteClave!2026",
                "first_name": "Strong",
                "last_name": "User",
                "restaurant_name": "Resto Strong",
            }
        )
        self.assertTrue(strong_serializer.is_valid(), msg=strong_serializer.errors)

    def test_admin_restaurant_serializer_creates_owner_without_weak_random(self):
        from rest_framework.parsers import JSONParser
        from rest_framework.request import Request

        import users.serializers as users_serializers
        from users.serializers import AdminRestaurantSerializer

        admin = CustomUser.objects.create_superuser(
            email="sec_admin@simbionte.net",
            password="StrongAdminPassword123!",
        )
        wsgi_request = APIRequestFactory().post(
            "/api/v1/auth/admin/users/",
            data={"contact_name": "Luis Chef", "whatsapp": "+34699887766"},
            format="json",
        )
        wsgi_request.user = admin
        request = Request(wsgi_request, parsers=[JSONParser()])
        serializer = AdminRestaurantSerializer(
            data={"restaurant_name": "Resto Admin", "is_pro": True},
            context={"request": request},
        )
        self.assertTrue(serializer.is_valid(), msg=serializer.errors)
        restaurant = serializer.save()
        self.assertEqual(restaurant.name, "Resto Admin")
        self.assertTrue(restaurant.owner.email.startswith("owner_"))
        self.assertFalse(hasattr(users_serializers, "random"))


class JWTTokenClaimsAndGoogleOAuthTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import caches

        cache.clear()
        caches["throttle_fallback"].clear()
        self.client = APIClient()
        self.owner = CustomUser.objects.create_user(
            email="jwt_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        self.restaurant = Restaurant.objects.create(name="JWT Resto", owner=self.owner, is_pro=True)
        self.staff = CustomUser.objects.create_user(
            email="jwt_staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
        )
        self.staff.workplaces.add(self.restaurant)

    def test_custom_token_claims_for_staff_includes_restaurant_id(self):
        from users.serializers import CustomTokenObtainPairSerializer

        token = CustomTokenObtainPairSerializer.get_token(self.staff)
        self.assertEqual(token["role"], "STAFF")
        self.assertEqual(token["restaurant_id"], self.restaurant.id)
        self.assertEqual(token["email"], self.staff.email)

    def test_google_login_rejects_unauthorized_callback_url(self):
        from django.test import override_settings

        with override_settings(
            GOOGLE_AUTH_ALLOWED_CALLBACKS=["http://localhost:3000/api/auth/callback/google"]
        ):
            response = self.client.post(
                "/api/v1/auth/social/google/",
                data={
                    "code": "auth-code-xyz",
                    "callback_url": "https://evil.example.com/steal",
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_google_login_allows_whitelisted_callback_and_issues_custom_jwt_and_me_user(self):
        from unittest.mock import patch

        from django.test import override_settings
        from rest_framework_simplejwt.tokens import AccessToken

        provider_cfg = {
            "google": {
                "APP": {
                    "client_id": "test-google-client-id",
                    "secret": "test-google-client-secret",
                    "key": "",
                },
                "SCOPE": ["profile", "email"],
                "AUTH_PARAMS": {"access_type": "online"},
            }
        }
        with (
            override_settings(
                SOCIALACCOUNT_PROVIDERS=provider_cfg,
                GOOGLE_AUTH_ALLOWED_CALLBACKS=[
                    "http://localhost:3000/api/auth/callback/google",
                    "https://app.simbionte.net/api/auth/callback/google",
                ],
            ),
            patch(
                "allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token",
                return_value={"access_token": "mock-google-access-token"},
            ) as mock_get_token,
            patch(
                "allauth.socialaccount.providers.google.views.GoogleOAuth2Adapter._fetch_user_info",
                return_value={
                    "id": "google-uid-12345",
                    "email": "sso_fresh@simbionte.net",
                    "given_name": "Lucia",
                    "family_name": "Vega",
                    "verified_email": True,
                },
            ),
        ):
            response = self.client.post(
                "/api/v1/auth/social/google/",
                data={
                    "code": "valid-auth-code",
                    "callback_url": "https://app.simbionte.net/api/auth/callback/google/",
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK, msg=response.content)
        self.assertTrue(mock_get_token.called)
        payload = response.json()
        self.assertTrue(payload.get("access"))
        self.assertTrue(payload.get("refresh"))

        decoded = AccessToken(payload["access"])
        self.assertEqual(decoded["role"], "OWNER")
        self.assertEqual(decoded["email"], "sso_fresh@simbionte.net")
        self.assertIsNone(decoded["restaurant_id"])

        user_data = payload["user"]
        self.assertIn("is_staff", user_data)
        self.assertIn("is_superuser", user_data)
        self.assertIn("restaurant_id", user_data)
        self.assertIn("restaurant", user_data)
        self.assertEqual(user_data["subscription_plan"], "FREE")

    def test_google_first_signup_with_real_id_token_creates_user_and_social_account(self):
        import time
        from unittest.mock import patch

        import jwt
        from allauth.account.models import EmailAddress
        from allauth.socialaccount.models import SocialAccount
        from django.test import override_settings
        from rest_framework_simplejwt.tokens import AccessToken

        now = int(time.time())
        id_token_jwt = jwt.encode(
            {
                "iss": "https://accounts.google.com",
                "aud": "test-google-client-id",
                "sub": "google-sub-idtoken-999",
                "email": "first_signup_idtoken@simbionte.net",
                "email_verified": True,
                "given_name": "Mateo",
                "family_name": "Soler",
                "iat": now,
                "exp": now + 3600,
            },
            "dummy-signing-secret-for-test-32bytes!",
            algorithm="HS256",
        )
        provider_cfg = {
            "google": {
                "APP": {
                    "client_id": "test-google-client-id",
                    "secret": "test-google-client-secret",
                    "key": "",
                },
                "SCOPE": ["profile", "email"],
                "AUTH_PARAMS": {"access_type": "online"},
                "VERIFIED_EMAIL": False,
                "EMAIL_AUTHENTICATION": True,
            }
        }
        with (
            override_settings(
                SOCIALACCOUNT_PROVIDERS=provider_cfg,
                GOOGLE_AUTH_ALLOWED_CALLBACKS=[
                    "http://localhost:3000/api/auth/callback/google",
                    "https://app.simbionte.net/api/auth/callback/google",
                ],
            ),
            patch(
                "allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token",
                return_value={
                    "access_token": "mock-google-access-token",
                    "id_token": id_token_jwt,
                },
            ),
        ):
            response = self.client.post(
                "/api/v1/auth/social/google/",
                data={
                    "code": "valid-auth-code-idtoken",
                    "callback_url": "http://localhost:3000/api/auth/callback/google",
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK, msg=response.content)
        payload = response.json()
        created_user = CustomUser.objects.get(email="first_signup_idtoken@simbionte.net")
        self.assertEqual(created_user.first_name, "Mateo")
        self.assertEqual(created_user.last_name, "Soler")
        self.assertTrue(
            SocialAccount.objects.filter(
                user=created_user, provider="google", uid="google-sub-idtoken-999"
            ).exists()
        )
        self.assertTrue(
            EmailAddress.objects.filter(
                user=created_user, email="first_signup_idtoken@simbionte.net", verified=True
            ).exists()
        )
        decoded = AccessToken(payload["access"])
        self.assertEqual(decoded["email"], "first_signup_idtoken@simbionte.net")
        self.assertEqual(payload["user"]["email"], "first_signup_idtoken@simbionte.net")

    def test_google_login_existing_email_user_connects_social_account_without_500(self):
        import time
        from unittest.mock import patch

        import jwt
        from allauth.socialaccount.models import SocialAccount
        from django.test import override_settings
        from rest_framework_simplejwt.tokens import AccessToken

        now = int(time.time())
        id_token_jwt = jwt.encode(
            {
                "iss": "https://accounts.google.com",
                "aud": "test-google-client-id",
                "sub": "google-sub-existing-owner",
                "email": self.owner.email,
                "email_verified": True,
                "given_name": "Propietario",
                "family_name": "Existente",
                "iat": now,
                "exp": now + 3600,
            },
            "dummy-signing-secret-for-test-32bytes!",
            algorithm="HS256",
        )
        provider_cfg = {
            "google": {
                "APP": {
                    "client_id": "test-google-client-id",
                    "secret": "test-google-client-secret",
                    "key": "",
                },
                "SCOPE": ["profile", "email"],
                "AUTH_PARAMS": {"access_type": "online"},
                "VERIFIED_EMAIL": False,
                "EMAIL_AUTHENTICATION": True,
            }
        }
        with (
            override_settings(
                SOCIALACCOUNT_PROVIDERS=provider_cfg,
                GOOGLE_AUTH_ALLOWED_CALLBACKS=[
                    "http://localhost:3000/api/auth/callback/google",
                ],
            ),
            patch(
                "allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token",
                return_value={
                    "access_token": "mock-google-access-token",
                    "id_token": id_token_jwt,
                },
            ),
        ):
            response = self.client.post(
                "/api/v1/auth/social/google/",
                data={
                    "code": "valid-auth-code-existing",
                    "callback_url": "http://localhost:3000/api/auth/callback/google",
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK, msg=response.content)
        payload = response.json()
        self.assertTrue(
            SocialAccount.objects.filter(
                user=self.owner, provider="google", uid="google-sub-existing-owner"
            ).exists()
        )
        decoded = AccessToken(payload["access"])
        self.assertEqual(decoded["restaurant_id"], self.restaurant.id)
        self.assertEqual(payload["user"]["restaurant_id"], self.restaurant.id)

    def test_google_login_handles_oauth2_error_with_fallback_and_returns_400_when_unrecoverable(self):
        from unittest.mock import patch

        from allauth.socialaccount.providers.oauth2.client import OAuth2Error
        from django.test import override_settings

        provider_cfg = {
            "google": {
                "APP": {
                    "client_id": "expected-google-client-id",
                    "secret": "test-google-client-secret",
                    "key": "",
                },
                "SCOPE": ["profile", "email"],
                "AUTH_PARAMS": {"access_type": "online"},
                "VERIFIED_EMAIL": False,
                "EMAIL_AUTHENTICATION": True,
            }
        }
        # Caso A: id_token inválido pero _fetch_user_info responde OK -> 200 OK por fallback
        with (
            override_settings(
                SOCIALACCOUNT_PROVIDERS=provider_cfg,
                GOOGLE_AUTH_ALLOWED_CALLBACKS=["http://localhost:3000/api/auth/callback/google"],
            ),
            patch(
                "allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token",
                return_value={
                    "access_token": "valid-access-token-fallback",
                    "id_token": "corrupted.id.token",
                },
            ),
            patch(
                "allauth.socialaccount.providers.google.views.GoogleOAuth2Adapter._fetch_user_info",
                return_value={
                    "id": "google-fallback-uid-1",
                    "email": "fallback_user@simbionte.net",
                    "given_name": "Elena",
                    "family_name": "Fallback",
                    "verified_email": True,
                },
            ),
        ):
            res_fallback = self.client.post(
                "/api/v1/auth/social/google/",
                data={
                    "code": "code-with-corrupted-idtoken",
                    "callback_url": "http://localhost:3000/api/auth/callback/google",
                },
                format="json",
            )
        self.assertEqual(res_fallback.status_code, status.HTTP_200_OK, msg=res_fallback.content)

        # Caso B: Tanto id_token como _fetch_user_info lanzan OAuth2Error -> 400 Bad Request (nunca 500)
        with (
            override_settings(
                SOCIALACCOUNT_PROVIDERS=provider_cfg,
                GOOGLE_AUTH_ALLOWED_CALLBACKS=["http://localhost:3000/api/auth/callback/google"],
            ),
            patch(
                "allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token",
                return_value={
                    "access_token": "expired-access-token",
                    "id_token": "corrupted.id.token",
                },
            ),
            patch(
                "allauth.socialaccount.providers.google.views.GoogleOAuth2Adapter._fetch_user_info",
                side_effect=OAuth2Error("Request to user info failed"),
            ),
        ):
            res_err = self.client.post(
                "/api/v1/auth/social/google/",
                data={
                    "code": "code-both-fail",
                    "callback_url": "http://localhost:3000/api/auth/callback/google",
                },
                format="json",
            )
        self.assertEqual(res_err.status_code, status.HTTP_400_BAD_REQUEST, msg=res_err.content)
        self.assertIn("detail", res_err.json())

    def test_google_login_blocks_mixed_code_and_token_and_unverified_email_takeover(self):
        import time
        from unittest.mock import patch

        import jwt
        from allauth.socialaccount.models import SocialAccount
        from django.test import override_settings

        # 1. CWE-347: Mezclar code + access_token / id_token es rechazado con 400 Bad Request
        res_mixed = self.client.post(
            "/api/v1/auth/social/google/",
            data={
                "code": "attacker-dummy-code",
                "access_token": "attacker-access-token",
                "id_token": "forged.jwt.token",
                "callback_url": "http://localhost:3000/api/auth/callback/google",
            },
            format="json",
        )
        self.assertEqual(res_mixed.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. CWE-287: Email existente con email_verified=False de Google NO conecta la cuenta de la víctima
        now = int(time.time())
        unverified_id_token = jwt.encode(
            {
                "iss": "https://accounts.google.com",
                "aud": "test-google-client-id",
                "sub": "google-sub-unverified-attacker",
                "email": self.owner.email,
                "email_verified": False,
                "given_name": "Attacker",
                "family_name": "Unverified",
                "iat": now,
                "exp": now + 3600,
            },
            "dummy-signing-secret-for-test-32bytes!",
            algorithm="HS256",
        )
        provider_cfg = {
            "google": {
                "APP": {
                    "client_id": "test-google-client-id",
                    "secret": "test-google-client-secret",
                    "key": "",
                },
                "SCOPE": ["profile", "email"],
                "AUTH_PARAMS": {"access_type": "online"},
                "VERIFIED_EMAIL": False,
                "EMAIL_AUTHENTICATION": True,
            }
        }
        with (
            override_settings(
                SOCIALACCOUNT_PROVIDERS=provider_cfg,
                GOOGLE_AUTH_ALLOWED_CALLBACKS=["http://localhost:3000/api/auth/callback/google"],
            ),
            patch(
                "allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token",
                return_value={
                    "access_token": "mock-google-access-token",
                    "id_token": unverified_id_token,
                },
            ),
        ):
            res_unverified = self.client.post(
                "/api/v1/auth/social/google/",
                data={
                    "code": "code-unverified-email",
                    "callback_url": "http://localhost:3000/api/auth/callback/google",
                },
                format="json",
            )

        self.assertEqual(res_unverified.status_code, status.HTTP_400_BAD_REQUEST, msg=res_unverified.content)
        self.assertFalse(
            SocialAccount.objects.filter(
                user=self.owner, uid="google-sub-unverified-attacker"
            ).exists()
        )




class OnboardingAndRestaurantTenancyTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import caches

        cache.clear()
        caches["throttle_fallback"].clear()
        self.client = APIClient()
        self.owner1 = CustomUser.objects.create_user(
            email="onb1@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.owner2 = CustomUser.objects.create_user(
            email="onb2@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.staff = CustomUser.objects.create_user(
            email="onb_staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
        )

    def test_onboarding_requires_valid_tax_id_and_allows_distinct_owners(self):
        self.client.force_authenticate(user=self.owner1)
        res_blank_init = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Bar Uno", "phone": "+34600111222", "tax_id": ""},
            format="json",
        )
        self.assertEqual(res_blank_init.status_code, status.HTTP_400_BAD_REQUEST)

        res1 = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Bar Uno", "phone": "+34600111222", "tax_id": "B12345674"},
            format="json",
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(res1.json()["restaurant"]["tax_id"], "B12345674")

        self.client.force_authenticate(user=self.owner2)
        res2 = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Bar Dos", "phone": "+34600333444", "tax_id": "B76543214"},
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.json()["restaurant"]["tax_id"], "B76543214")

        # Reenviar onboarding sin tax_id o con tax_id="" falla con 400 y preserva el CIF previo
        self.client.force_authenticate(user=self.owner1)
        res_omit = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Bar Uno Plus", "phone": "+34600111222"},
            format="json",
        )
        self.assertEqual(res_omit.status_code, status.HTTP_400_BAD_REQUEST)

        res_blank = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Bar Uno Plus", "phone": "+34600111222", "tax_id": ""},
            format="json",
        )
        self.assertEqual(res_blank.status_code, status.HTTP_400_BAD_REQUEST)

        res_update = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Bar Uno Plus", "phone": "+34600111222", "tax_id": "B12345674"},
            format="json",
        )
        self.assertEqual(res_update.status_code, status.HTTP_200_OK)
        self.assertEqual(res_update.json()["restaurant"]["tax_id"], "B12345674")

    def test_onboarding_duplicate_tax_id_returns_400(self):
        Restaurant.objects.create(owner=self.owner1, name="Resto Uno", tax_id="B76543214")
        self.client.force_authenticate(user=self.owner2)
        res = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Resto Dos", "phone": "+34600999888", "tax_id": "B76543214"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_onboarding_blocks_staff_with_403(self):
        self.client.force_authenticate(user=self.staff)
        res = self.client.post(
            "/api/v1/auth/onboarding/",
            data={"restaurant_name": "Staff Illegal Resto", "phone": "+34600111999"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_restaurant_viewset_staff_readonly_and_owner_isolation(self):
        resto = Restaurant.objects.create(owner=self.owner1, name="Resto Tenant", tax_id="B10203040")
        self.staff.workplaces.add(resto)

        # STAFF puede leer en GET pero no mutar
        self.client.force_authenticate(user=self.staff)
        list_res = self.client.get("/api/v1/auth/restaurant/")
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.json()), 1)
        self.assertEqual(list_res.json()[0]["subscription_plan"], "FREE")

        detail_res = self.client.get(f"/api/v1/auth/restaurant/{resto.id}/")
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)

        patch_staff = self.client.patch(
            f"/api/v1/auth/restaurant/{resto.id}/",
            data={"name": "Hackeado"},
            format="json",
        )
        self.assertEqual(patch_staff.status_code, status.HTTP_403_FORBIDDEN)

        post_staff = self.client.post(
            "/api/v1/auth/restaurant/",
            data={"name": "Resto Ilegal"},
            format="json",
        )
        self.assertEqual(post_staff.status_code, status.HTTP_403_FORBIDDEN)

        del_staff = self.client.delete(f"/api/v1/auth/restaurant/{resto.id}/")
        self.assertEqual(del_staff.status_code, status.HTTP_403_FORBIDDEN)

        # OWNER ajeno no puede ver otro tenant
        self.client.force_authenticate(user=self.owner2)
        foreign_res = self.client.get(f"/api/v1/auth/restaurant/{resto.id}/")
        self.assertEqual(foreign_res.status_code, status.HTTP_404_NOT_FOUND)

        # OWNER con restaurante existente no provoca HTTP 500 al intentar POST duplicado
        self.client.force_authenticate(user=self.owner1)
        dup_post = self.client.post(
            "/api/v1/auth/restaurant/",
            data={"name": "Segundo Resto"},
            format="json",
        )
        self.assertEqual(dup_post.status_code, status.HTTP_400_BAD_REQUEST)

    def test_lemon_squeezy_enterprise_and_restaurant_sync(self):
        from django.test import override_settings

        resto = Restaurant.objects.create(owner=self.owner1, name="Resto LS", is_pro=False)
        secret = "ls-secret-enterprise"
        payload = json.dumps(
            {
                "meta": {
                    "event_name": "subscription_created",
                    "custom_data": {"user_id": str(self.owner1.id)},
                },
                "data": {
                    "attributes": {
                        "status": "active",
                        "variant_name": "Simbionte Enterprise Mensual",
                        "renews_at": "2027-01-01T00:00:00Z",
                    }
                },
            }
        ).encode("utf-8")
        sig = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()

        with override_settings(LEMON_SQUEEZY_WEBHOOK_SECRET=secret):
            res = self.client.post(
                "/api/v1/auth/webhooks/lemon-squeezy/",
                data=payload,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
            )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.owner1.refresh_from_db()
        resto.refresh_from_db()
        self.assertTrue(self.owner1.is_pro)
        self.assertEqual(self.owner1.subscription_plan, "ENTERPRISE")
        self.owner1.full_clean()
        self.assertTrue(resto.is_pro)


class WebAuthnHardeningTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import cache

        from users.models import WebAuthnCredential

        self.client = APIClient()
        cache.clear()
        self.user = CustomUser.objects.create_user(
            email="webauthn_hard@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            first_name="Biometric",
            last_name="Owner",
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant = Restaurant.objects.create(name="Resto Bio", owner=self.user, is_pro=True)
        self.other_user = CustomUser.objects.create_user(
            email="webauthn_other@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.WebAuthnCredential = WebAuthnCredential

    def test_generate_registration_options_excludes_existing_credentials_and_respects_runtime_settings(self):
        from django.test import override_settings
        from webauthn.helpers import bytes_to_base64url

        cred_b64 = bytes_to_base64url(b"existing-cred-bytes")
        self.WebAuthnCredential.objects.create(
            user=self.user,
            credential_id=cred_b64,
            public_key="dGVzdA==",
            sign_count=0,
        )

        self.client.force_authenticate(user=self.user)
        with override_settings(WEBAUTHN_RP_ID="app.simbionte.net", WEBAUTHN_RP_NAME="Simbionte Prod"):
            response = self.client.get("/api/v1/auth/webauthn/register/generate/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["rp"]["id"], "app.simbionte.net")
        self.assertEqual(data["rp"]["name"], "Simbionte Prod")
        excluded_ids = [item["id"] for item in data.get("excludeCredentials", [])]
        self.assertIn(cred_b64, excluded_ids)

    def test_verify_registration_filters_extra_fields_blocks_reassignment_and_supports_multi_origin(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from django.core.cache import cache
        from django.test import override_settings
        from webauthn.helpers import bytes_to_base64url

        foreign_cred_bytes = b"foreign-credential-id"
        foreign_cred_b64 = bytes_to_base64url(foreign_cred_bytes)
        self.WebAuthnCredential.objects.create(
            user=self.other_user,
            credential_id=foreign_cred_b64,
            public_key="dGVzdF9rZXk=",
            sign_count=0,
        )

        cache.set(f"webauthn_reg_challenge_{self.user.id}", bytes_to_base64url(b"reg-challenge"), timeout=300)
        self.client.force_authenticate(user=self.user)

        mock_verified = SimpleNamespace(
            credential_id=foreign_cred_bytes,
            credential_public_key=b"new-public-key",
            sign_count=1,
        )

        with (
            override_settings(
                WEBAUTHN_RP_ID="app.simbionte.net",
                WEBAUTHN_ORIGIN="https://app.simbionte.net, https://staging.simbionte.net/",
            ),
            patch("users.webauthn_views.verify_registration_response", return_value=mock_verified) as mock_verify,
        ):
            response = self.client.post(
                "/api/v1/auth/webauthn/register/verify/",
                data={
                    "id": foreign_cred_b64,
                    "rawId": foreign_cred_b64,
                    "type": "public-key",
                    "response": {"clientDataJSON": "e30", "attestationObject": "e30"},
                    "email": "attacker@evil.com",
                    "is_pro": True,
                },
                format="json",
            )

        self.assertIn(response.status_code, (status.HTTP_400_BAD_REQUEST, status.HTTP_409_CONFLICT))
        call_kwargs = mock_verify.call_args.kwargs
        self.assertNotIn("email", call_kwargs["credential"])
        self.assertNotIn("is_pro", call_kwargs["credential"])
        self.assertEqual(
            call_kwargs["expected_origin"],
            ["https://app.simbionte.net", "https://staging.simbionte.net"],
        )
        self.assertEqual(call_kwargs["expected_rp_id"], "app.simbionte.net")
        # La credencial ajena no debe haberse reasignado
        cred = self.WebAuthnCredential.objects.get(credential_id=foreign_cred_b64)
        self.assertEqual(cred.user, self.other_user)

    def test_verify_authentication_normalizes_id_mints_custom_jwt_and_masks_errors(self):
        import base64
        from types import SimpleNamespace
        from unittest.mock import patch

        from django.core.cache import cache
        from rest_framework_simplejwt.tokens import AccessToken
        from webauthn.helpers import bytes_to_base64url

        cred_bytes = b"auth-cred-bytes-1"
        cred_b64 = bytes_to_base64url(cred_bytes)
        self.WebAuthnCredential.objects.create(
            user=self.user,
            credential_id=cred_b64,
            public_key=base64.b64encode(b"pk-bytes").decode("utf-8"),
            sign_count=2,
        )

        # Con padding "=" para verificar tolerancia de normalización
        padded_id = f"{cred_b64}=="
        cache.set(f"webauthn_auth_challenge_{self.user.id}", bytes_to_base64url(b"auth-chal"), timeout=300)

        with patch(
            "users.webauthn_views.verify_authentication_response",
            return_value=SimpleNamespace(new_sign_count=7),
        ) as mock_verify:
            response = self.client.post(
                "/api/v1/auth/webauthn/auth/verify/",
                data={
                    "email": self.user.email,
                    "rawId": padded_id,
                    "type": "public-key",
                    "response": {
                        "clientDataJSON": "e30",
                        "authenticatorData": "e30",
                        "signature": "e30",
                    },
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn("email", mock_verify.call_args.kwargs["credential"])
        self.assertIsNone(cache.get(f"webauthn_auth_challenge_{self.user.id}"))

        data = response.json()
        decoded = AccessToken(data["access"])
        self.assertEqual(decoded["role"], "OWNER")
        self.assertTrue(decoded["is_pro"])
        self.assertEqual(decoded["restaurant_id"], self.restaurant.id)

        self.assertIn("is_staff", data["user"])
        self.assertIn("is_superuser", data["user"])
        self.assertEqual(data["user"]["restaurant_id"], self.restaurant.id)
        self.assertEqual(data["user"]["restaurant"]["subscription_plan"], "PRO")

        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.last_login)

        # Replay con el mismo reto debe fallar con 400
        replay = self.client.post(
            "/api/v1/auth/webauthn/auth/verify/",
            data={"email": self.user.email, "id": cred_b64},
            format="json",
        )
        self.assertEqual(replay.status_code, status.HTTP_400_BAD_REQUEST)

        # Excepción interna en verificación debe enmascararse
        cache.set(f"webauthn_auth_challenge_{self.user.id}", b"raw-bytes-challenge", timeout=300)
        with patch(
            "users.webauthn_views.verify_authentication_response",
            side_effect=RuntimeError("INTERNAL_CRYPTO_SECRET_DETAIL"),
        ):
            err_res = self.client.post(
                "/api/v1/auth/webauthn/auth/verify/",
                data={"email": self.user.email, "id": cred_b64, "type": "public-key", "response": {}},
                format="json",
            )
        self.assertEqual(err_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(err_res.json()["error"], "Verificación biométrica fallida")
        self.assertNotIn("INTERNAL_CRYPTO_SECRET_DETAIL", err_res.content.decode())

    def test_verify_authentication_anti_enumeration_no_burn_challenge_and_atomic_lock(self):
        import base64
        from types import SimpleNamespace
        from unittest.mock import patch

        from django.core.cache import cache
        from webauthn.helpers import bytes_to_base64url

        cred_b64 = bytes_to_base64url(b"victim-real-cred")
        self.WebAuthnCredential.objects.create(
            user=self.user,
            credential_id=cred_b64,
            public_key=base64.b64encode(b"pk-bytes").decode("utf-8"),
            sign_count=1,
        )
        challenge_key = f"webauthn_auth_challenge_{self.user.id}"
        challenge_val = bytes_to_base64url(b"victim-active-challenge")
        cache.set(challenge_key, challenge_val, timeout=300)

        # 1. Email inexistente -> 400 uniforme (nunca 404)
        res_unknown_email = self.client.post(
            "/api/v1/auth/webauthn/auth/verify/",
            data={"email": "nobody_here@simbionte.net", "id": "any-id"},
            format="json",
        )
        self.assertEqual(res_unknown_email.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_unknown_email.json(), {"error": "Verificación biométrica fallida"})

        # 2. Email real + credencial inválida/no registrada -> 400 uniforme Y NO quema el challenge
        res_wrong_cred = self.client.post(
            "/api/v1/auth/webauthn/auth/verify/",
            data={"email": self.user.email, "id": "wrong-id"},
            format="json",
        )
        self.assertEqual(res_wrong_cred.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_wrong_cred.json(), {"error": "Verificación biométrica fallida"})
        self.assertEqual(cache.get(challenge_key), challenge_val)

        # 3. Lock ocupado en caché -> rechaza doble consumo y preserva flujo sin romper
        with patch("users.webauthn_views.cache.add", return_value=False):
            res_locked = self.client.post(
                "/api/v1/auth/webauthn/auth/verify/",
                data={"email": self.user.email, "id": cred_b64, "type": "public-key", "response": {}},
                format="json",
            )
        self.assertEqual(res_locked.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_locked.json(), {"error": "Verificación biométrica fallida"})
        self.assertEqual(cache.get(challenge_key), challenge_val)

        # 4. Credencial real inmediatamente después completa login 200 OK
        with patch(
            "users.webauthn_views.verify_authentication_response",
            return_value=SimpleNamespace(new_sign_count=2),
        ):
            res_ok = self.client.post(
                "/api/v1/auth/webauthn/auth/verify/",
                data={"email": self.user.email, "id": cred_b64, "type": "public-key", "response": {}},
                format="json",
            )
        self.assertEqual(res_ok.status_code, status.HTTP_200_OK)
        self.assertIsNone(cache.get(challenge_key))

    def test_delete_credential_returns_404_when_missing_or_foreign(self):
        foreign_cred = self.WebAuthnCredential.objects.create(
            user=self.other_user,
            credential_id="foreign-del-cred",
            public_key="pk",
        )
        own_cred = self.WebAuthnCredential.objects.create(
            user=self.user,
            credential_id="own-del-cred",
            public_key="pk",
        )
        self.client.force_authenticate(user=self.user)

        res_missing = self.client.delete("/api/v1/auth/webauthn/credentials/999999/")
        self.assertEqual(res_missing.status_code, status.HTTP_404_NOT_FOUND)

        foreign_cred_id = foreign_cred.id
        own_cred_id = own_cred.id

        res_foreign = self.client.delete(f"/api/v1/auth/webauthn/credentials/{foreign_cred_id}/")
        self.assertEqual(res_foreign.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(self.WebAuthnCredential.objects.filter(id=foreign_cred_id).exists())

        res_own = self.client.delete(f"/api/v1/auth/webauthn/credentials/{own_cred_id}/")
        self.assertEqual(res_own.status_code, status.HTTP_200_OK)
        self.assertFalse(self.WebAuthnCredential.objects.filter(id=own_cred_id).exists())

    def test_removed_otp_request_endpoint_returns_404(self):
        res = self.client.post("/api/v1/auth/otp/request/", data={"email": self.user.email}, format="json")
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)


class Tier1CacheAndConnectionResilienceTests(TestCase):
    client: APIClient

    def setUp(self):
        from django.core.cache import caches

        from users.throttling import _local_emergency_cache

        caches["default"].clear()
        caches["throttle_fallback"].clear()
        _local_emergency_cache.clear()

        self.client = APIClient()
        self.user = CustomUser.objects.create_user(
            email="tier1_resilience@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            first_name="Tier",
            last_name="One",
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant = Restaurant.objects.create(
            name="Resto Resiliente",
            owner=self.user,
            is_pro=True,
        )

    def tearDown(self):
        from django.core.cache import caches

        from users.throttling import _local_emergency_cache

        caches["default"].clear()
        caches["throttle_fallback"].clear()
        _local_emergency_cache.clear()
        super().tearDown()

    def test_build_caches_loopback_and_remote_redis_and_invalid_ports(self):
        from unittest.mock import MagicMock, patch

        from config.settings import (
            _build_caches,
            _is_loopback_redis_url,
            _is_redis_tcp_reachable,
        )

        # 1. Loopback inalcanzable -> 'default' degrada a LocMemCache y mantiene 'throttle_fallback'
        with patch("config.settings.socket.create_connection", side_effect=OSError("Connection refused")):
            unreach_cfg = _build_caches("redis://localhost:6379/0", is_testing=False)
        self.assertEqual(
            unreach_cfg["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )
        self.assertIn("throttle_fallback", unreach_cfg)
        self.assertEqual(
            unreach_cfg["throttle_fallback"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )

        # 2. Loopback alcanzable -> RedisCache con OPTIONS de timeouts + throttle_fallback
        mock_conn = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.__exit__.return_value = False
        with patch("config.settings.socket.create_connection", return_value=mock_conn):
            reach_cfg = _build_caches("redis://127.0.0.1:6379/0", is_testing=False)
        self.assertEqual(
            reach_cfg["default"]["BACKEND"],
            "django.core.cache.backends.redis.RedisCache",
        )
        self.assertEqual(
            reach_cfg["default"]["OPTIONS"],
            {"socket_connect_timeout": 2, "socket_timeout": 2},
        )
        self.assertIn("throttle_fallback", reach_cfg)

        # 3. Host remoto -> RedisCache con OPTIONS + throttle_fallback sin probar loopback
        remote_cfg = _build_caches("redis://redis.internal:6379/0", is_testing=False)
        self.assertEqual(
            remote_cfg["default"]["BACKEND"],
            "django.core.cache.backends.redis.RedisCache",
        )
        self.assertEqual(
            remote_cfg["default"]["OPTIONS"],
            {"socket_connect_timeout": 2, "socket_timeout": 2},
        )
        self.assertIn("throttle_fallback", remote_cfg)

        # 4. Puertos o URLs inválidas no propagan ValueError
        self.assertTrue(_is_loopback_redis_url("redis://localhost:badport/0"))
        self.assertFalse(_is_loopback_redis_url("redis://[::1/0"))
        self.assertFalse(_is_redis_tcp_reachable("redis://localhost:badport/0"))
        self.assertFalse(_is_redis_tcp_reachable("redis://localhost:99999/0"))
        self.assertFalse(_is_redis_tcp_reachable("redis://localhost:0/0"))
        self.assertFalse(_is_redis_tcp_reachable("redis://[::1/0"))
        malformed_cfg = _build_caches("redis://localhost:badport/0", is_testing=False)
        self.assertEqual(
            malformed_cfg["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )

    def test_build_caches_redacts_redis_credentials_and_handles_invalid_remote_schemes_or_ports(self):
        from unittest.mock import patch

        from config.settings import _build_caches, _redact_redis_url

        self.assertEqual(
            _redact_redis_url("redis://:SuperSecret123@localhost:6379/0?token=xyz"),
            "redis://***@localhost:6379/0",
        )
        self.assertEqual(
            _redact_redis_url("rediss://admin:SecretPass@[::1]:6380/2?password=abc"),
            "rediss://***@[::1]:6380/2",
        )
        self.assertEqual(
            _redact_redis_url("unix:///var/run/redis.sock?password=secret"),
            "unix:///var/run/redis.sock",
        )
        self.assertEqual(
            _redact_redis_url("redis://:Secret@localhost:badport/0?token=xyz"),
            "redis://***@localhost/0",
        )
        self.assertEqual(_redact_redis_url("redis://[::1/0"), "<invalid-redis-url>")

        with (
            patch("config.settings.socket.create_connection", side_effect=OSError("Connection refused")),
            self.assertLogs("django", level="ERROR") as log_ctx,
        ):
            unreach_secret_cfg = _build_caches(
                "redis://:SuperSecret123@localhost:6379/0?token=xyz",
                is_testing=False,
            )

        self.assertEqual(
            unreach_secret_cfg["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )
        combined_logs = "\n".join(log_ctx.output)
        self.assertNotIn("SuperSecret123", combined_logs)
        self.assertNotIn("xyz", combined_logs)
        self.assertIn("localhost:6379/0", combined_logs)

        for bad_remote_url in (
            "http://user:RemoteSecret@redis.internal:6379/0?token=secretq",
            "redis://:RemoteSecret@redis.internal:badport/0?token=secretq",
            "redis://:RemoteSecret@redis.internal:99999/0?token=secretq",
            "redis://[::1/0",
        ):
            with self.assertLogs("django", level="ERROR") as invalid_logs:
                cfg = _build_caches(bad_remote_url, is_testing=False)
            self.assertEqual(
                cfg["default"]["BACKEND"],
                "django.core.cache.backends.locmem.LocMemCache",
            )
            merged = "\n".join(invalid_logs.output)
            self.assertNotIn("RemoteSecret", merged)
            self.assertNotIn("secretq", merged)

    def test_celery_broker_and_result_backend_respect_explicit_env_before_redis_url(self):
        import importlib.util
        import os
        from pathlib import Path
        from unittest.mock import patch

        from config.settings import _resolve_celery_endpoints

        self.assertEqual(
            _resolve_celery_endpoints(
                broker_url="amqp://broker.internal:5672//",
                result_backend="redis://results.internal:6380/2",
                redis_url="redis://shared.internal:6379/0",
            ),
            ("amqp://broker.internal:5672//", "redis://results.internal:6380/2"),
        )
        self.assertEqual(
            _resolve_celery_endpoints(
                broker_url="  ",
                result_backend="",
                redis_url="redis://shared.internal:6379/0",
            ),
            ("redis://shared.internal:6379/0", "redis://shared.internal:6379/0"),
        )
        self.assertEqual(
            _resolve_celery_endpoints(broker_url="", result_backend="", redis_url=""),
            ("redis://localhost:6379/0", "redis://localhost:6379/0"),
        )

        settings_path = Path(__file__).resolve().parents[2] / "config" / "settings.py"
        spec = importlib.util.spec_from_file_location("tier1_celery_settings_probe", settings_path)
        assert spec is not None and spec.loader is not None
        probe_mod = importlib.util.module_from_spec(spec)
        with (
            patch("dotenv.load_dotenv", return_value=False),
            patch.dict(
                os.environ,
                {
                    "REDIS_URL": "redis://shared.internal:6379/0",
                    "CELERY_BROKER_URL": "redis://explicit-broker.internal:6379/3",
                    "CELERY_RESULT_BACKEND": "redis://explicit-result.internal:6379/4",
                },
                clear=True,
            ),
        ):
            spec.loader.exec_module(probe_mod)

        self.assertEqual(
            probe_mod.CELERY_BROKER_URL,
            "redis://explicit-broker.internal:6379/3",
        )
        self.assertEqual(
            probe_mod.CELERY_RESULT_BACKEND,
            "redis://explicit-result.internal:6379/4",
        )

    def test_resilient_anon_throttle_degrades_to_fallback_and_enforces_limit_on_redis_error(self):
        from unittest.mock import patch

        from django.core.cache import caches
        from redis.exceptions import ConnectionError as RedisConnectionError

        from users.throttling import ResilientAnonRateThrottle

        default_cache = caches["default"]
        with (
            patch.dict(ResilientAnonRateThrottle.THROTTLE_RATES, {"anon": "2/min"}),
            patch.object(
                default_cache,
                "get",
                side_effect=RedisConnectionError("Redis primary down (get)"),
            ),
            patch.object(
                default_cache,
                "set",
                side_effect=RedisConnectionError("Redis primary down (set)"),
            ),
        ):
            res1 = self.client.post("/api/v1/auth/social/google/", data={}, format="json")
            res2 = self.client.post("/api/v1/auth/social/google/", data={}, format="json")
            res3 = self.client.post("/api/v1/auth/social/google/", data={}, format="json")

        self.assertNotEqual(res1.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertNotEqual(res2.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res3.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_resilient_anon_throttle_degrades_when_only_cache_set_fails(self):
        from unittest.mock import patch

        from django.core.cache import caches
        from redis.exceptions import ConnectionError as RedisConnectionError

        from users.throttling import ResilientAnonRateThrottle

        default_cache = caches["default"]
        with (
            patch.dict(ResilientAnonRateThrottle.THROTTLE_RATES, {"anon": "2/min"}),
            patch.object(
                default_cache,
                "get",
                side_effect=lambda *args, **kwargs: [],
            ) as mock_get,
            patch.object(
                default_cache,
                "set",
                side_effect=RedisConnectionError("Redis primary down (set only)"),
            ) as mock_set,
        ):
            res1 = self.client.post("/api/v1/auth/social/google/", data={}, format="json")
            res2 = self.client.post("/api/v1/auth/social/google/", data={}, format="json")
            res3 = self.client.post("/api/v1/auth/social/google/", data={}, format="json")

        self.assertTrue(mock_get.called)
        self.assertTrue(mock_set.called)
        self.assertNotEqual(res1.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertNotEqual(res2.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res3.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_resilient_user_throttle_degrades_to_fallback_and_enforces_limit_on_redis_error(self):
        from unittest.mock import patch

        from django.core.cache import caches
        from redis.exceptions import ConnectionError as RedisConnectionError

        from users.throttling import (
            ResilientUserRateThrottle,
            _get_fallback_cache,
            _local_emergency_cache,
        )

        default_cache = caches["default"]
        self.client.force_authenticate(user=self.user)
        with (
            patch.dict(ResilientUserRateThrottle.THROTTLE_RATES, {"user": "2/min"}),
            patch.object(
                default_cache,
                "get",
                side_effect=RedisConnectionError("Redis primary down (get)"),
            ),
            patch.object(
                default_cache,
                "set",
                side_effect=RedisConnectionError("Redis primary down (set)"),
            ),
        ):
            res1 = self.client.get("/api/v1/auth/me/")
            res2 = self.client.get("/api/v1/auth/me/")
            res3 = self.client.get("/api/v1/auth/me/")

        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(res3.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        # Además, si incluso 'throttle_fallback' no existe en caches, usa _local_emergency_cache
        class _EmptyCaches(dict):
            def __getitem__(self, key):
                raise KeyError(key)

        with (
            patch("users.throttling.caches", new=_EmptyCaches()),
            patch.dict(ResilientUserRateThrottle.THROTTLE_RATES, {"user": "1/min"}),
            patch.object(
                default_cache,
                "get",
                side_effect=RedisConnectionError("Redis primary down (get)"),
            ),
            patch.object(
                default_cache,
                "set",
                side_effect=RedisConnectionError("Redis primary down (set)"),
            ),
        ):
            self.assertIs(_get_fallback_cache(), _local_emergency_cache)
            emg_1 = self.client.get("/api/v1/auth/me/")
            emg_2 = self.client.get("/api/v1/auth/me/")
            throttle = ResilientUserRateThrottle()
            wait_val = throttle.wait()

        self.assertEqual(emg_1.status_code, status.HTTP_200_OK)
        self.assertEqual(emg_2.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIsInstance(wait_val, float)

    def test_throttle_wait_handles_redis_error_cleanly(self):
        from unittest.mock import patch

        from redis.exceptions import ConnectionError as RedisConnectionError

        from users.throttling import ResilientAnonRateThrottle

        with (
            patch.dict(ResilientAnonRateThrottle.THROTTLE_RATES, {"anon": "2/min"}),
            patch(
                "rest_framework.throttling.SimpleRateThrottle.wait",
                side_effect=[RedisConnectionError("Redis down in wait"), 12.5],
            ),
            patch("users.throttling._get_fallback_cache") as mock_fb,
        ):
            throttle = ResilientAnonRateThrottle()
            wait_seconds = throttle.wait()

        self.assertEqual(wait_seconds, 12.5)
        mock_fb.assert_called_once()

    def test_webauthn_views_fail_closed_with_503_when_cache_raises_connection_error(self):
        import base64
        from unittest.mock import patch

        from django.core.cache import cache
        from redis.exceptions import ConnectionError as RedisConnectionError
        from webauthn.helpers import bytes_to_base64url

        from users.models import WebAuthnCredential

        cred_b64 = bytes_to_base64url(b"tier1-webauthn-cred")
        WebAuthnCredential.objects.create(
            user=self.user,
            credential_id=cred_b64,
            public_key=base64.b64encode(b"public-key-bytes").decode("utf-8"),
            sign_count=0,
        )

        # 1. GenerateRegistrationOptionsView (cache.set falla) -> 503
        self.client.force_authenticate(user=self.user)
        with patch("users.webauthn_views.cache.set", side_effect=RedisConnectionError("Redis down")):
            res_reg_gen = self.client.get("/api/v1/auth/webauthn/register/generate/")
        self.assertEqual(res_reg_gen.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

        # 2. VerifyRegistrationView (cache.add / cache.get / cache.delete fallan) -> 503 sin bypass
        for failing_op in ("add", "get", "delete"):
            cache.clear()
            if failing_op != "get":
                cache.set(f"webauthn_reg_challenge_{self.user.id}", bytes_to_base64url(b"reg-chal"), timeout=300)
            with (
                patch(
                    f"users.webauthn_views.cache.{failing_op}",
                    side_effect=RedisConnectionError("Redis down"),
                ),
                patch("users.webauthn_views.verify_registration_response") as mock_verify_reg,
            ):
                res_reg_ver = self.client.post(
                    "/api/v1/auth/webauthn/register/verify/",
                    data={"id": cred_b64, "type": "public-key", "response": {}},
                    format="json",
                )
            self.assertEqual(
                res_reg_ver.status_code,
                status.HTTP_503_SERVICE_UNAVAILABLE,
                msg=f"Expected 503 when cache.{failing_op} fails during reg verify",
            )
            mock_verify_reg.assert_not_called()

        # 3. GenerateAuthenticationOptionsView (cache.set falla) -> 503
        self.client.force_authenticate(user=None)
        with patch("users.webauthn_views.cache.set", side_effect=RedisConnectionError("Redis down")):
            res_auth_gen = self.client.post(
                "/api/v1/auth/webauthn/auth/generate/",
                data={"email": self.user.email},
                format="json",
            )
        self.assertEqual(res_auth_gen.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

        # 4. VerifyAuthenticationView (cache.add / cache.get / cache.delete fallan) -> 503 sin bypass
        for failing_op in ("add", "get", "delete"):
            cache.clear()
            if failing_op != "get":
                cache.set(f"webauthn_auth_challenge_{self.user.id}", bytes_to_base64url(b"auth-chal"), timeout=300)
            with (
                patch(
                    f"users.webauthn_views.cache.{failing_op}",
                    side_effect=RedisConnectionError("Redis down"),
                ),
                patch("users.webauthn_views.verify_authentication_response") as mock_verify_auth,
            ):
                res_auth_ver = self.client.post(
                    "/api/v1/auth/webauthn/auth/verify/",
                    data={
                        "email": self.user.email,
                        "id": cred_b64,
                        "type": "public-key",
                        "response": {},
                    },
                    format="json",
                )
            self.assertEqual(
                res_auth_ver.status_code,
                status.HTTP_503_SERVICE_UNAVAILABLE,
                msg=f"Expected 503 when cache.{failing_op} fails during auth verify",
            )
            mock_verify_auth.assert_not_called()

    def test_emit_startup_infrastructure_log_reports_cache_and_redacts_secrets(self):
        from config.settings import _build_caches, emit_startup_infrastructure_log

        secret_redis = "redis://default:SuperRedisSecret99@redis.railway.internal:6379/0?token=leak"
        secret_broker = "rediss://admin:SuperBrokerSecret88@broker.internal:6380/1?auth=secret"

        redis_cfg = _build_caches(secret_redis, is_testing=False)
        with self.assertLogs("config.settings", level="INFO") as redis_logs:
            emit_startup_infrastructure_log(
                caches_cfg=redis_cfg,
                redis_url=secret_redis,
                celery_broker_url=secret_broker,
                is_testing=False,
                debug=False,
                source="wsgi",
            )
        merged_redis = "\n".join(redis_logs.output)
        self.assertIn("RedisCache", merged_redis)
        self.assertIn("redis://***@redis.railway.internal:6379/0", merged_redis)
        self.assertIn("rediss://***@broker.internal:6380/1", merged_redis)
        self.assertNotIn("SuperRedisSecret99", merged_redis)
        self.assertNotIn("SuperBrokerSecret88", merged_redis)
        self.assertNotIn("token=leak", merged_redis)
        self.assertNotIn("auth=secret", merged_redis)

        empty_cfg = _build_caches("", is_testing=False)
        with self.assertLogs("config.settings", level="WARNING") as empty_logs:
            emit_startup_infrastructure_log(
                caches_cfg=empty_cfg,
                redis_url="",
                celery_broker_url="redis://localhost:6379/0",
                is_testing=False,
                debug=False,
                source="wsgi",
            )
        merged_empty = "\n".join(empty_logs.output)
        self.assertIn("REDIS_URL no configurada o vacía", merged_empty)
        self.assertIn("LocMemCache", merged_empty)
        self.assertIn("Celery broker apunta a loopback", merged_empty)

        degraded_url = "redis://:DegradedPass77@localhost:badport/0?token=bad"
        degraded_cfg = _build_caches(degraded_url, is_testing=False)
        with self.assertLogs("config.settings", level="WARNING") as deg_logs:
            emit_startup_infrastructure_log(
                caches_cfg=degraded_cfg,
                redis_url=degraded_url,
                celery_broker_url="amqp://mq:BrokerPass55@mq.internal:5672//",
                is_testing=False,
                debug=False,
                source="celery",
            )
        merged_deg = "\n".join(deg_logs.output)
        self.assertIn("degradada a LocMemCache", merged_deg)
        self.assertIn("amqp://***@mq.internal:5672//", merged_deg)
        self.assertNotIn("DegradedPass77", merged_deg)
        self.assertNotIn("BrokerPass55", merged_deg)

        with self.assertNoLogs("config.settings", level="INFO"):
            emit_startup_infrastructure_log(
                caches_cfg=redis_cfg,
                redis_url=secret_redis,
                celery_broker_url=secret_broker,
                is_testing=True,
                debug=False,
                source="wsgi",
            )

    def test_container_deployment_scripts_enforce_exec_logging_and_build_collectstatic(self):
        from pathlib import Path

        backend_dir = Path(__file__).resolve().parents[2]
        dockerfile = (backend_dir / "Dockerfile").read_text(encoding="utf-8")
        entrypoint = (backend_dir / "entrypoint.sh").read_text(encoding="utf-8")
        start_sh = (backend_dir / "start.sh").read_text(encoding="utf-8")

        self.assertIn("manage.py collectstatic --noinput", dockerfile)
        self.assertNotIn("ENV SECRET_KEY", dockerfile)
        self.assertNotIn("ARG SECRET_KEY", dockerfile)
        self.assertIn("start-celery.sh", dockerfile)
        self.assertIn("exec gunicorn config.wsgi:application", dockerfile)
        self.assertIn("--access-logfile -", dockerfile)
        self.assertIn("--error-logfile -", dockerfile)
        self.assertIn("--worker-class gthread", dockerfile)
        self.assertIn("--workers", dockerfile)
        self.assertIn("--threads", dockerfile)

        self.assertIn("staticfiles/staticfiles.json", entrypoint)
        self.assertIn("SIMBIONTE_ENTRYPOINT_DONE=1", entrypoint)
        self.assertIn("exec \"$@\"", entrypoint)
        self.assertNotIn("Excediendo control maestro", entrypoint)

        self.assertIn("entrypoint.sh", start_sh)
        self.assertIn("--access-logfile -", start_sh)
        self.assertIn("--error-logfile -", start_sh)

        start_celery_sh = (backend_dir / "start-celery.sh").read_text(encoding="utf-8")
        self.assertIn("entrypoint.sh", start_celery_sh)
        self.assertIn("SKIP_DB_PREFLIGHT", start_celery_sh)
        self.assertIn("SIMBIONTE_ENTRYPOINT_DONE", start_celery_sh)
        self.assertIn("exec \"$SCRIPT_DIR/entrypoint.sh\" celery -A config worker", start_celery_sh)
        self.assertIn("--concurrency=", start_celery_sh)

    def test_requirements_pin_compatible_kombu_celery_and_redis_versions(self):
        import importlib.metadata as importlib_md
        from pathlib import Path
        from typing import Any
        from unittest.mock import patch

        import redis
        from kombu import Connection
        from packaging.version import Version

        backend_dir = Path(__file__).resolve().parents[2]
        req_lines = [
            line.split("#", 1)[0].strip()
            for line in (backend_dir / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.split("#", 1)[0].strip()
        ]

        self.assertIn("celery[redis]==5.4.0", req_lines)
        self.assertIn("redis==5.2.1", req_lines)

        kombu_pins = [line for line in req_lines if line.lower().startswith("kombu==")]
        self.assertEqual(len(kombu_pins), 1, "kombu debe estar fijado explícitamente en requirements.txt")
        pinned_kombu_ver = Version(kombu_pins[0].split("==", 1)[1])
        self.assertGreaterEqual(pinned_kombu_ver, Version("5.3.4"))
        self.assertLess(pinned_kombu_ver, Version("5.7.0"))

        installed_kombu = Version(importlib_md.version("kombu"))
        installed_redis = Version(redis.__version__)
        self.assertLess(installed_kombu, Version("5.7.0"))
        self.assertGreaterEqual(installed_redis, Version("5.2.1"))
        self.assertLess(installed_redis, Version("6.0.0"))

        # Verifica en runtime el flujo exacto que fallaba en producción:
        # ensure_connection() -> Transport.establish_connection() -> Channel._get_client()
        conn = Connection("redis://127.0.0.1:6379/0")
        try:
            with patch.object(redis.Redis, "ping", return_value=True):
                conn.ensure_connection(max_retries=0)
                channel: Any = conn.default_channel
            self.assertIs(channel.Client, redis.Redis)
            conn.close()
        finally:
            conn.release()

    def test_celery_logging_and_resilience_configuration(self):
        import io
        import logging
        import logging.config

        from celery.app.log import Logging as CeleryLogging
        from celery.utils.log import LOG_LEVELS
        from django.conf import settings as django_settings

        from config.celery import app as celery_app

        celery_log_cfg = django_settings.LOGGING["loggers"]["celery"]
        self.assertTrue(celery_log_cfg["propagate"])
        self.assertEqual(celery_log_cfg["handlers"], [])

        self.assertIs(django_settings.CELERY_BROKER_CONNECTION_RETRY, True)
        self.assertIs(django_settings.CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP, True)
        self.assertIs(django_settings.CELERY_BROKER_CHANNEL_ERROR_RETRY, True)

        broker_opts = django_settings.CELERY_BROKER_TRANSPORT_OPTIONS
        self.assertEqual(broker_opts["visibility_timeout"], 3600)
        self.assertEqual(broker_opts["socket_connect_timeout"], 5)
        self.assertGreater(broker_opts["socket_timeout"], 1)
        self.assertIs(broker_opts["socket_keepalive"], True)
        self.assertIs(broker_opts["retry_on_timeout"], True)
        self.assertEqual(broker_opts["health_check_interval"], 25)

        self.assertEqual(django_settings.CELERY_REDIS_SOCKET_CONNECT_TIMEOUT, 5)
        self.assertIs(django_settings.CELERY_REDIS_RETRY_ON_TIMEOUT, True)
        self.assertIs(django_settings.CELERY_REDIS_SOCKET_KEEPALIVE, True)
        self.assertEqual(django_settings.CELERY_REDIS_BACKEND_HEALTH_CHECK_INTERVAL, 25)

        # Regresión real: Celery vacía get_logger("celery").handlers en setup_logging_subsystem().
        # Verificamos que el logger `celery.worker` sigue entregando INFO y CRITICAL+traceback al stream raíz.
        root_logger = logging.getLogger()
        celery_logger = logging.getLogger("celery")
        celery_task_logger = logging.getLogger("celery.task")
        celery_redir_logger = logging.getLogger("celery.redirected")

        prev_root_handlers = list(root_logger.handlers)
        prev_root_level = root_logger.level
        prev_celery_state = (
            list(celery_logger.handlers),
            celery_logger.level,
            celery_logger.propagate,
        )
        prev_task_state = (
            list(celery_task_logger.handlers),
            celery_task_logger.level,
            celery_task_logger.propagate,
        )
        prev_redir_state = (
            list(celery_redir_logger.handlers),
            celery_redir_logger.level,
            celery_redir_logger.propagate,
        )
        prev_already_setup = CeleryLogging._setup

        try:
            logging.config.dictConfig(django_settings.LOGGING)
            CeleryLogging._setup = False
            buf = io.StringIO()
            celery_logging = CeleryLogging(celery_app)
            celery_logging.setup(loglevel=LOG_LEVELS["INFO"], logfile=buf)

            worker_log = logging.getLogger("celery.worker.consumer")
            worker_log.info("celery diagnostic visible info")
            try:
                raise RuntimeError("boom-celery-unrecoverable")
            except RuntimeError as exc:
                logging.getLogger("celery.worker").critical(
                    "Unrecoverable error: %r", exc, exc_info=True
                )

            output = buf.getvalue()
            self.assertIn("celery diagnostic visible info", output)
            self.assertIn("Unrecoverable error: RuntimeError('boom-celery-unrecoverable')", output)
            self.assertIn("Traceback (most recent call last):", output)
        finally:
            CeleryLogging._setup = prev_already_setup
            root_logger.handlers = prev_root_handlers
            root_logger.setLevel(prev_root_level)
            celery_logger.handlers, prev_c_lvl, celery_logger.propagate = prev_celery_state
            celery_logger.setLevel(prev_c_lvl)
            celery_task_logger.handlers, prev_t_lvl, celery_task_logger.propagate = prev_task_state
            celery_task_logger.setLevel(prev_t_lvl)
            celery_redir_logger.handlers, prev_r_lvl, celery_redir_logger.propagate = prev_redir_state
            celery_redir_logger.setLevel(prev_r_lvl)


class M2MHmacAndWhatsAppChatTests(APITestCase):
    """Tests TDD de seguridad M2M HMAC-SHA256, E.164 y chat WhatsApp <-> n8n."""

    HMAC_SECRET = "test-n8n-whatsapp-hmac-secret-2026"
    URL = "/api/v1/auth/webhooks/n8n-whatsapp-chat/"

    def setUp(self):
        cache.clear()
        self.owner = CustomUser.objects.create_user(
            email="wa_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="0034 611-22-33-44",
            first_name="Lucía",
            is_pro=True,
        )
        self.restaurant = Restaurant.objects.create(
            name="Bistró WhatsApp",
            owner=self.owner,
            tax_id="B98765432",
            city="Madrid",
        )

    @staticmethod
    def _signed_headers(raw_body: bytes, secret: str, *, ts: int | None = None, event_id: str | None = None) -> dict[str, Any]:
        import time
        import uuid

        ts_val = str(int(time.time()) if ts is None else ts)
        evt_val = event_id or f"evt-{uuid.uuid4().hex[:16]}"
        sig = hmac.new(
            secret.encode("utf-8"),
            f"{ts_val}.".encode() + raw_body,
            hashlib.sha256,
        ).hexdigest()
        return {
            "HTTP_X_SIMBIONTE_TIMESTAMP": ts_val,
            "HTTP_X_SIMBIONTE_EVENT_ID": evt_val,
            "HTTP_X_SIMBIONTE_SIGNATURE": f"sha256={sig}",
        }

    def _post_whatsapp(self, raw_body: bytes, headers: dict[str, Any]) -> Any:
        return cast(Any, self.client).post(
            self.URL,
            data=raw_body,
            content_type="application/json",
            **headers,
        )

    def test_normalize_e164_phone_variants(self):
        from utils.m2m_hmac import normalize_e164_phone

        self.assertEqual(normalize_e164_phone("+34 611 223 344"), "+34611223344")
        self.assertEqual(normalize_e164_phone("0034 (611)-22-33-44"), "+34611223344")
        self.assertEqual(normalize_e164_phone("611223344"), "+34611223344")
        self.assertEqual(normalize_e164_phone("911223344"), "+34911223344")
        self.assertEqual(normalize_e164_phone("+44 20 7946 0958"), "+442079460958")

        for bad in ("", "   ", "123", "abcdef", "+012345678"):
            with self.assertRaises(ValueError, msg=f"Debió fallar: {bad!r}"):
                normalize_e164_phone(bad)

    def test_rejects_empty_hmac_secret_fail_closed(self):
        raw_body = json.dumps({"phone": "+34611223344", "message": "Hola"}).encode("utf-8")
        headers = self._signed_headers(raw_body, self.HMAC_SECRET)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=""):
            resp = self._post_whatsapp(raw_body, headers)
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(resp.data["code"], "hmac_not_configured")

    def test_rejects_invalid_signature_and_expired_timestamp(self):
        import time

        raw_body = json.dumps({"phone": "+34611223344", "message": "Hola"}).encode("utf-8")
        bad_headers = self._signed_headers(raw_body, "wrong-secret")
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp_sig = self._post_whatsapp(raw_body, bad_headers)
        self.assertEqual(resp_sig.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(resp_sig.data["code"], "invalid_signature")

        expired_ts = int(time.time()) - 301
        exp_headers = self._signed_headers(raw_body, self.HMAC_SECRET, ts=expired_ts)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp_exp = self._post_whatsapp(raw_body, exp_headers)
        self.assertEqual(resp_exp.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(resp_exp.data["code"], "expired_timestamp")

    def test_rejects_replay_same_event_id(self):
        raw_body = json.dumps({"phone": "+34611223344", "message": "¿Qué bancos tengo?"}).encode("utf-8")
        headers = self._signed_headers(raw_body, self.HMAC_SECRET, event_id="evt-replay-unique-0001")
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            first = self._post_whatsapp(raw_body, headers)
            second = self._post_whatsapp(raw_body, headers)
        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(second.data["code"], "replay_detected")

    def test_rejects_ambiguous_phone_multiple_owners_and_unknown_phone(self):
        other_owner = CustomUser.objects.create_user(
            email="wa_owner_dup@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="611223344",  # mismo E.164 (+34611223344) en formato distinto
        )
        Restaurant.objects.create(name="Duplicado", owner=other_owner, tax_id="B11223344")

        raw_body = json.dumps({"phone": "+34 611 223 344", "message": "Hola"}).encode("utf-8")
        headers = self._signed_headers(raw_body, self.HMAC_SECRET)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp_ambig = self._post_whatsapp(raw_body, headers)
        self.assertEqual(resp_ambig.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(resp_ambig.data["code"], "ambiguous_phone")

        unknown_body = json.dumps({"phone": "+34699887766", "message": "Hola"}).encode("utf-8")
        headers_unk = self._signed_headers(unknown_body, self.HMAC_SECRET)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp_unk = self._post_whatsapp(unknown_body, headers_unk)
        self.assertEqual(resp_unk.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(resp_unk.data["code"], "owner_not_found")

    @patch("ai_core.services.llm_client.DeepSeekClient.complete")
    def test_whatsapp_chat_end_to_end_and_abstention_cta_url(self, mock_complete):
        from decimal import Decimal

        from ai_core.services.llm_client import LLMResponse
        from ai_core.services.telemetry import UsageRecord
        from finance.models import Invoice

        # 1) Abstención determinista cuando consulta bancos sin datos -> incluye URL absoluta
        abs_body = json.dumps({"phone": "611223344", "message": "¿Cuál es mi saldo bancario?"}).encode("utf-8")
        abs_headers = self._signed_headers(abs_body, self.HMAC_SECRET)
        with override_settings(
            N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET,
            FRONTEND_APP_URL="https://app.simbionte.net",
        ):
            r_abs = self._post_whatsapp(abs_body, abs_headers)

        self.assertEqual(r_abs.status_code, status.HTTP_200_OK)
        self.assertTrue(r_abs.data["abstained"])
        self.assertNotIn("whatsapp_e164", r_abs.data)
        self.assertEqual(r_abs.data["restaurant_id"], self.restaurant.id)
        self.assertEqual(r_abs.data["restaurant_name"], "Bistró WhatsApp")
        self.assertEqual(r_abs.data["missing_data_cta"]["route"], "/connect-bank")
        self.assertEqual(r_abs.data["missing_data_cta"]["url"], "https://app.simbionte.net/connect-bank")
        mock_complete.assert_not_called()

        # 2) Chat con datos reales de facturas (DeepSeekClient mockeado)
        inv = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Makro Madrid",
            invoice_number="MK-100",
            date=timezone.now().date(),
            subtotal_amount=Decimal("100.00"),
            tax_amount=Decimal("10.00"),
            total_amount=Decimal("110.00"),
            status=Invoice.Status.PROCESSED,
        )
        uuid8 = str(inv.id)[:8]

        def _fake_complete(**kwargs):
            self.assertFalse(kwargs["thinking"])
            return LLMResponse(
                text=f"Tu última factura de Makro es de 110.00 € [REF: Invoice#{uuid8}].",
                model="deepseek-flash",
                provider="deepseek",
                usage=UsageRecord(
                    model="deepseek-flash",
                    input_tokens=800,
                    output_tokens=40,
                    cached_tokens=600,
                    latency_ms=320,
                ),
            )

        mock_complete.side_effect = _fake_complete
        chat_body = json.dumps(
            {
                "phone": "+34 611 223 344",
                "message": "¿Qué facturas tengo de Makro?",
                "history": [{"role": "user", "content": "Hola"}],
            }
        ).encode("utf-8")
        chat_headers = self._signed_headers(chat_body, self.HMAC_SECRET)
        with override_settings(
            N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET,
            AI_ENGINE_SETTINGS={"DEEPSEEK_API_KEY": "test-key", "DEEPSEEK_MODEL": "deepseek-flash"},
        ):
            r_chat = self._post_whatsapp(chat_body, chat_headers)

        self.assertEqual(r_chat.status_code, status.HTTP_200_OK)
        self.assertFalse(r_chat.data["abstained"])
        self.assertIsNone(r_chat.data["missing_data_cta"])
        self.assertFalse(r_chat.data["grounding_violation"])
        self.assertEqual(len(r_chat.data["citations"]), 1)
        self.assertIn("110.00", r_chat.data["message"])
        self.assertNotIn("whatsapp_e164", r_chat.data)
        mock_complete.assert_called_once()

    def test_m2m_event_id_mismatch_and_signature_bound_replay_and_ip_ssrf(self):
        import time

        from utils.m2m_hmac import is_safe_n8n_webhook_url

        # 1) event_id en payload JSON distinto al header X-Simbionte-Event-Id -> 401
        mismatch_body = json.dumps(
            {"phone": "+34611223344", "message": "¿Qué bancos tengo?", "event_id": "evt-payload-9999"}
        ).encode("utf-8")
        mismatch_headers = self._signed_headers(
            mismatch_body, self.HMAC_SECRET, event_id="evt-header-1111"
        )
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            r_mismatch = self._post_whatsapp(mismatch_body, mismatch_headers)
        self.assertEqual(r_mismatch.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(r_mismatch.data["code"], "event_id_mismatch")

        # 2) Replay modificando solo X-Simbionte-Event-Id con la misma firma/timestamp/body -> 409
        fixed_ts = int(time.time())
        body_no_evt = json.dumps({"phone": "+34611223344", "message": "¿Qué bancos tengo?"}).encode("utf-8")
        h1 = self._signed_headers(body_no_evt, self.HMAC_SECRET, ts=fixed_ts, event_id="evt-sig-replay-001")
        h2 = self._signed_headers(body_no_evt, self.HMAC_SECRET, ts=fixed_ts, event_id="evt-sig-replay-002")
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            first = self._post_whatsapp(body_no_evt, h1)
            second = self._post_whatsapp(body_no_evt, h2)
        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(second.data["code"], "replay_detected")

        # 3) SSRF de literales IP privados/loopback/link-local bloqueados incluso en HTTPS
        with override_settings(DEBUG=False):
            for blocked_ip_url in (
                "https://169.254.169.254/latest/meta-data/",
                "https://10.0.0.5/hook",
                "http://192.168.1.10/hook",
                "https://[::1]/hook",
            ):
                safe, _, _ = is_safe_n8n_webhook_url(blocked_ip_url)
                self.assertFalse(safe, msg=f"Debió bloquearse: {blocked_ip_url}")

            for allowed_url in (
                "https://n8n.simbionte.net/webhook/chat",
                "http://127.0.0.1:5678/webhook/chat",
            ):
                safe, _, _ = is_safe_n8n_webhook_url(allowed_url)
                self.assertTrue(safe, msg=f"Debió permitirse: {allowed_url}")


class TrackB1aHardeningRegressionTests(APITestCase):
    """Tests TDD de regresión para Track B1a (Config, Auth, Users, Utils)."""

    def setUp(self):
        from django.core.cache import caches

        cache.clear()
        caches["throttle_fallback"].clear()
        self.admin = CustomUser.objects.create_superuser(
            email="b1a_admin@simbionte.net",
            password="AdminPassword123!",
        )

    def test_settings_h1_h16_h43_10_and_h44(self):
        import importlib.util
        import os
        from pathlib import Path

        from django.conf import settings as django_settings
        from django.core.exceptions import ImproperlyConfigured

        from config.settings import _resolve_celery_endpoints, _resolve_secret_key

        # [H1] Fail-closed SECRET_KEY cuando DEBUG=False, no testing y no collectstatic
        for bad_secret in (None, "", "   ", "short-secret", "django-insecure-" + "x" * 50):
            with self.assertRaises(ImproperlyConfigured):
                _resolve_secret_key(
                    bad_secret,
                    debug=False,
                    is_testing=False,
                    argv=["gunicorn"],
                )

        valid_secret = "s" * 50
        self.assertEqual(
            _resolve_secret_key(valid_secret, debug=False, is_testing=False, argv=["gunicorn"]),
            valid_secret,
        )
        self.assertTrue(
            _resolve_secret_key(None, debug=False, is_testing=False, argv=["manage.py", "collectstatic"])
        )

        # [H43.10] Celery usa memoria en _IS_TESTING si no hay override explícito
        self.assertEqual(
            _resolve_celery_endpoints("", "", "redis://prod:6379/0", is_testing=True),
            ("memory://", "cache+memory://"),
        )
        self.assertEqual(django_settings.CELERY_BROKER_URL, "memory://")
        self.assertEqual(django_settings.CELERY_RESULT_BACKEND, "cache+memory://")

        # [H44] Claves muertas eliminadas de AI_ENGINE_SETTINGS
        for dead_key in ("LLM_PROVIDER", "LLM_MODEL", "STATIC_RULES_VERSION"):
            self.assertNotIn(dead_key, django_settings.AI_ENGINE_SETTINGS)

        # [H16] SECURE_BROWSER_XSS_FILTER eliminado y proxy SSL headers activos con DEBUG=False
        self.assertFalse(hasattr(django_settings, "SECURE_BROWSER_XSS_FILTER"))
        settings_path = Path(__file__).resolve().parents[2] / "config" / "settings.py"
        spec = importlib.util.spec_from_file_location("b1a_prod_settings_probe", settings_path)
        assert spec is not None and spec.loader is not None
        probe_mod = importlib.util.module_from_spec(spec)
        with (
            patch("dotenv.load_dotenv", return_value=False),
            patch.dict(os.environ, {"DEBUG": "False", "SECRET_KEY": valid_secret}, clear=True),
        ):
            spec.loader.exec_module(probe_mod)
        self.assertFalse(hasattr(probe_mod, "SECURE_BROWSER_XSS_FILTER"))
        self.assertEqual(
            probe_mod.SECURE_PROXY_SSL_HEADER,
            ("HTTP_X_FORWARDED_PROTO", "https"),
        )
        self.assertTrue(probe_mod.USE_X_FORWARDED_HOST)

    def test_admin_partial_update_and_serializer_h2_h26(self):
        from rest_framework.parsers import JSONParser
        from rest_framework.request import Request

        from users.serializers import AdminRestaurantSerializer

        trial_owner = CustomUser.objects.create_user(
            email="b1a_trial_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=timezone.now() + timezone.timedelta(days=5),
            has_paid_subscription=False,
        )
        trial_resto = Restaurant.objects.create(name="Resto Trial H2", owner=trial_owner, is_pro=True)

        free_owner = CustomUser.objects.create_user(
            email="b1a_free_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_plan="FREE",
            subscription_status=CustomUser.SubscriptionStatus.FREE,
        )
        free_resto = Restaurant.objects.create(name="Resto Free H2", owner=free_owner, is_pro=False)

        self.client.force_authenticate(user=self.admin)

        # 1. PATCH solo nombre sobre ON_TRIAL no debe promocionar a ACTIVE ni tocar suscripción
        res_name = self.client.patch(
            f"/api/v1/auth/admin/users/{trial_resto.id}/",
            data={"restaurant_name": "Resto Trial Renombrado"},
            format="json",
        )
        self.assertEqual(res_name.status_code, status.HTTP_200_OK)
        trial_owner.refresh_from_db()
        self.assertEqual(trial_owner.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertFalse(trial_owner.has_paid_subscription)
        self.assertIsNotNone(trial_owner.trial_ends_at)

        # 2. PATCH solo subscription_plan sobre ON_TRIAL no promociona a ACTIVE/has_paid_subscription
        res_plan = self.client.patch(
            f"/api/v1/auth/admin/users/{trial_resto.id}/",
            data={"subscription_plan": "ENTERPRISE"},
            format="json",
        )
        self.assertEqual(res_plan.status_code, status.HTTP_200_OK)
        trial_owner.refresh_from_db()
        self.assertEqual(trial_owner.subscription_plan, "ENTERPRISE")
        self.assertEqual(trial_owner.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertFalse(trial_owner.has_paid_subscription)

        # 3. PATCH con is_pro=True sin status/plan sobre FREE no desincroniza Restaurant.is_pro vs owner.is_pro
        res_free_rename = self.client.patch(
            f"/api/v1/auth/admin/users/{free_resto.id}/",
            data={"restaurant_name": "Resto Free Renombrado", "is_pro": True},
            format="json",
        )
        self.assertEqual(res_free_rename.status_code, status.HTTP_200_OK)
        free_resto.refresh_from_db()
        free_owner.refresh_from_db()
        self.assertFalse(free_resto.is_pro)
        self.assertFalse(free_owner.is_pro)
        self.assertEqual(free_owner.subscription_status, CustomUser.SubscriptionStatus.FREE)
        self.assertEqual(res_free_rename.json()["status"], "FREE")

        # 4. AdminStatsView devuelve FREE (no TRIAL) para FREE + not is_pro
        stats_res = self.client.get("/api/v1/auth/admin/stats/")
        self.assertEqual(stats_res.status_code, status.HTTP_200_OK)
        by_id = {row["id"]: row for row in stats_res.json()["recent_users"]}
        self.assertEqual(by_id[free_resto.id]["status"], "FREE")

        # 5. [H26] AdminRestaurantSerializer.create con contact_name=None y is_pro=True
        wsgi_req = APIRequestFactory().post(
            "/api/v1/auth/admin/users/",
            data={"contact_name": None, "whatsapp": "+34688776655"},
            format="json",
        )
        wsgi_req.user = self.admin
        req = Request(wsgi_req, parsers=[JSONParser()])
        ser = AdminRestaurantSerializer(
            data={"restaurant_name": "Resto H26 Pro", "is_pro": True},
            context={"request": req},
        )
        self.assertTrue(ser.is_valid(), msg=ser.errors)
        created_resto = ser.save()
        self.assertEqual(created_resto.owner.first_name, "Propietario")
        self.assertTrue(created_resto.owner.is_pro)
        self.assertEqual(created_resto.owner.subscription_plan, "PRO")
        self.assertEqual(created_resto.owner.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)

    def test_webauthn_inactive_user_lock_and_throttling_and_lead_anti_enum_h15(self):
        import base64
        from types import SimpleNamespace

        from webauthn.helpers import bytes_to_base64url

        from users.models import BetaLead, WebAuthnCredential

        inactive_user = CustomUser.objects.create_user(
            email="inactive_webauthn@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_active=False,
        )
        cred_b64 = bytes_to_base64url(b"inactive-user-cred")
        WebAuthnCredential.objects.create(
            user=inactive_user,
            credential_id=cred_b64,
            public_key=base64.b64encode(b"pk-inactive").decode("utf-8"),
            sign_count=0,
        )

        # Usuario inactivo rechazado en generate y verify (mismo error homogéneo)
        res_gen_inact = self.client.post(
            "/api/v1/auth/webauthn/auth/generate/",
            data={"email": inactive_user.email},
            format="json",
        )
        res_gen_missing = self.client.post(
            "/api/v1/auth/webauthn/auth/generate/",
            data={"email": "missing_user_b1a@simbionte.net"},
            format="json",
        )
        self.assertEqual(res_gen_inact.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_gen_inact.json(), res_gen_missing.json())

        cache.set(f"webauthn_auth_challenge_{inactive_user.id}", bytes_to_base64url(b"chal"), timeout=300)
        with patch(
            "users.webauthn_views.verify_authentication_response",
            return_value=SimpleNamespace(new_sign_count=1),
        ) as mock_verify:
            res_ver_inact = self.client.post(
                "/api/v1/auth/webauthn/auth/verify/",
                data={"email": inactive_user.email, "id": cred_b64, "type": "public-key", "response": {}},
                format="json",
            )
        self.assertEqual(res_ver_inact.status_code, status.HTTP_400_BAD_REQUEST)
        mock_verify.assert_not_called()

        # VerifyAuthenticationView usa select_for_update() dentro de atomic()
        active_user = CustomUser.objects.create_user(
            email="active_lock_webauthn@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_active=True,
        )
        active_cred_b64 = bytes_to_base64url(b"active-lock-cred")
        WebAuthnCredential.objects.create(
            user=active_user,
            credential_id=active_cred_b64,
            public_key=base64.b64encode(b"pk-active").decode("utf-8"),
            sign_count=3,
        )
        cache.set(f"webauthn_auth_challenge_{active_user.id}", bytes_to_base64url(b"chal2"), timeout=300)
        with (
            patch("users.webauthn_views.WebAuthnCredential.objects.select_for_update", wraps=WebAuthnCredential.objects.select_for_update) as mock_sfu,
            patch(
                "users.webauthn_views.verify_authentication_response",
                return_value=SimpleNamespace(new_sign_count=4),
            ),
        ):
            res_ver_ok = self.client.post(
                "/api/v1/auth/webauthn/auth/verify/",
                data={"email": active_user.email, "id": active_cred_b64, "type": "public-key", "response": {}},
                format="json",
            )
        self.assertEqual(res_ver_ok.status_code, status.HTTP_200_OK)
        mock_sfu.assert_called_once()

        # BetaLeadCaptureView anti-enumeración + PublicBurstRateThrottle (15/min)
        lead_payload_1 = {
            "name": "Lead Uno",
            "restaurant_name": "Bar Uno",
            "whatsapp": "+34612340001",
        }
        lead_payload_dup = {
            "name": "Atacante",
            "restaurant_name": "Bar Fake",
            "whatsapp": "+34612340001",
        }
        r_lead_1 = self.client.post("/api/v1/auth/leads/capture/", data=lead_payload_1, format="json")
        r_lead_2 = self.client.post("/api/v1/auth/leads/capture/", data=lead_payload_dup, format="json")
        self.assertEqual(r_lead_1.status_code, status.HTTP_201_CREATED)
        self.assertEqual(r_lead_2.status_code, status.HTTP_201_CREATED)
        self.assertEqual(r_lead_1.json(), r_lead_2.json())
        self.assertEqual(BetaLead.objects.filter(whatsapp="+34612340001").count(), 1)
        self.assertEqual(BetaLead.objects.get(whatsapp="+34612340001").name, "Lead Uno")

        # AuthMutationRateThrottle (5/min) en login
        cache.clear()
        for _ in range(5):
            r = self.client.post(
                "/api/v1/auth/login/",
                data={"email": "nobody@simbionte.net", "password": "wrong"},
                format="json",
            )
            self.assertNotEqual(r.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        r_throttled = self.client.post(
            "/api/v1/auth/login/",
            data={"email": "nobody@simbionte.net", "password": "wrong"},
            format="json",
        )
        self.assertEqual(r_throttled.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_helpers_get_client_ip_safe_decimal_and_m2m_hmac_h22_h23_h43_11(self):
        from decimal import Decimal

        from utils.helpers import get_client_ip, safe_decimal
        from utils.m2m_hmac import resolve_owner_and_restaurant_by_phone

        # [H43.11] safe_decimal rechaza NaN / Infinity
        for non_finite in ("NaN", "Infinity", "-Infinity", float("nan"), float("inf")):
            self.assertEqual(safe_decimal(non_finite, default=Decimal("0.00")), Decimal("0.00"))
        self.assertEqual(safe_decimal("12.34"), Decimal("12.34"))

        # [H22] get_client_ip respeta NUM_PROXIES y valida IP
        factory = APIRequestFactory()
        req = factory.get(
            "/",
            HTTP_X_FORWARDED_FOR="198.51.100.1, 203.0.113.50, 10.0.0.2",
            REMOTE_ADDR="127.0.0.1",
        )
        with override_settings(REST_FRAMEWORK={"NUM_PROXIES": 0}):
            self.assertEqual(get_client_ip(req), "127.0.0.1")
        with override_settings(REST_FRAMEWORK={"NUM_PROXIES": 1}):
            self.assertEqual(get_client_ip(req), "10.0.0.2")
        with override_settings(REST_FRAMEWORK={"NUM_PROXIES": 2}):
            self.assertEqual(get_client_ip(req), "203.0.113.50")

        bad_xff_req = factory.get("/", HTTP_X_FORWARDED_FOR="not-an-ip", REMOTE_ADDR="192.0.2.10")
        with override_settings(REST_FRAMEWORK={"NUM_PROXIES": 1}):
            self.assertEqual(get_client_ip(bad_xff_req), "192.0.2.10")

        # [H23] resolve_owner_and_restaurant_by_phone excluye phone=None, usa índice y precarga campos de suscripción
        CustomUser.objects.create_user(
            email="nophone_h23@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone=None,
        )
        e164_owner = CustomUser.objects.create_user(
            email="e164_h23@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34677112233",
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
            has_paid_subscription=True,
        )
        Restaurant.objects.create(name="Resto E164 H23", owner=e164_owner, is_pro=True)

        owner, resto, e164, err = resolve_owner_and_restaurant_by_phone("+34 677 11 22 33")
        self.assertIsNone(err)
        self.assertIsNotNone(owner)
        self.assertIsNotNone(resto)
        self.assertEqual(e164, "+34677112233")
        assert owner is not None
        deferred = owner.get_deferred_fields()
        for field_name in (
            "subscription_status",
            "trial_ends_at",
            "subscription_plan",
            "has_paid_subscription",
        ):
            self.assertNotIn(field_name, deferred)



