"""
Tests TDD — Sprint B4 · Observabilidad, Feedback Unificado y Hardening Final P1:
  1. `GET /api/v1/healthz/`: AllowAny, HTTP 200 cuando DB + Redis responden y HTTP 503
     degraded cuando alguno falla (sin filtrar excepciones crudas, trazas ni credenciales).
  2. `POST /api/v1/auth/user-feedback/`: persiste `page_path` opcional en `UserFeedback`.
  3. `GET /api/v1/auth/admin/user-feedback/`: HTTP 200 para admin con restaurante/email/ruta,
     HTTP 401 sin auth y HTTP 403 estricto para `OWNER` y `SALES_REP`.
  4. `GET /api/v1/finance/invoices/{id}/status/`: incluye clave `"error"` legible cuando
     `status == ERROR`.
"""

from __future__ import annotations

from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from finance.models import Invoice
from users.models import CustomUser, Restaurant, UserFeedback

HEALTHZ_URL = "/api/v1/healthz/"
USER_FEEDBACK_URL = "/api/v1/auth/user-feedback/"
ADMIN_USER_FEEDBACK_URL = "/api/v1/auth/admin/user-feedback/"


class SprintB4ObservabilityAndFeedbackTests(TestCase):
    """Pruebas integrales del Sprint B4 para healthcheck, feedback Beta y errores OCR."""

    client: APIClient

    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()

        self.admin = CustomUser.objects.create_user(
            email="admin_b4@simbionte.test",
            password="AdminPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
            is_staff=True,
        )
        self.owner = CustomUser.objects.create_user(
            email="owner_b4@simbionte.test",
            password="OwnerPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
            beta_expires_at=timezone.now() + timezone.timedelta(days=60),
        )
        self.restaurant = Restaurant.objects.create(
            owner=self.owner,
            name="Bistró La Prueba",
            is_pro=True,
        )
        self.sales_rep = CustomUser.objects.create_user(
            email="sales_b4@simbionte.test",
            password="SalesPassword123!",
            role=CustomUser.Role.SALES_REP,
        )

    def test_healthz_returns_200_when_db_and_cache_are_healthy(self) -> None:
        res = self.client.get(HEALTHZ_URL)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json(), {"status": "ok", "db": "ok", "redis": "ok"})

    def test_healthz_returns_503_without_leaking_exceptions_when_redis_or_db_fails(self) -> None:
        with patch(
            "config.urls.cache.set",
            side_effect=RuntimeError("redis://secret_user:top_secret_pw@internal.redis:6379/0"),
        ):
            res_redis = self.client.get(HEALTHZ_URL)

        self.assertEqual(res_redis.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(
            res_redis.json(),
            {"status": "degraded", "db": "ok", "redis": "error"},
        )
        self.assertNotIn("top_secret_pw", res_redis.content.decode("utf-8"))

        with patch(
            "config.urls.connection.cursor",
            side_effect=RuntimeError("postgres://postgres:db_secret_pass@db:5432/simbionte"),
        ):
            res_db = self.client.get(HEALTHZ_URL)

        self.assertEqual(res_db.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(
            res_db.json(),
            {"status": "degraded", "db": "error", "redis": "ok"},
        )
        self.assertNotIn("db_secret_pass", res_db.content.decode("utf-8"))

    def test_user_feedback_persists_page_path_and_admin_endpoint_enforces_rbac(self) -> None:
        self.client.force_authenticate(user=self.owner)
        with patch("utils.helpers.safe_celery_delay") as mock_delay:
            create_res = self.client.post(
                USER_FEEDBACK_URL,
                data={
                    "rating": 5,
                    "message": "El escáner de albaranes va rapidísimo.",
                    "whatsapp": "+34611223344",
                    "page_path": "/scanner",
                },
                format="json",
            )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        mock_delay.assert_called_once()

        feedback = UserFeedback.objects.get(id=create_res.json()["id"])
        self.assertEqual(feedback.page_path, "/scanner")
        self.assertEqual(feedback.user, self.owner)

        # Sin autenticación -> 401
        anon_client = APIClient()
        self.assertEqual(
            anon_client.get(ADMIN_USER_FEEDBACK_URL).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        # OWNER y SALES_REP -> 403
        self.client.force_authenticate(user=self.owner)
        self.assertEqual(
            self.client.get(ADMIN_USER_FEEDBACK_URL).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.client.force_authenticate(user=self.sales_rep)
        self.assertEqual(
            self.client.get(ADMIN_USER_FEEDBACK_URL).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Admin -> 200 con metadatos de restaurante y ruta
        self.client.force_authenticate(user=self.admin)
        admin_res = self.client.get(ADMIN_USER_FEEDBACK_URL)
        self.assertEqual(admin_res.status_code, status.HTTP_200_OK)
        rows = admin_res.json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["user_email"], self.owner.email)
        self.assertEqual(rows[0]["restaurant_name"], "Bistró La Prueba")
        self.assertEqual(rows[0]["page_path"], "/scanner")
        self.assertEqual(rows[0]["message"], "El escáner de albaranes va rapidísimo.")
        self.assertEqual(rows[0]["rating"], 5)

    def test_invoice_status_includes_readable_error_message_when_status_is_error(self) -> None:
        invoice_with_detail = Invoice.objects.create(
            restaurant=self.restaurant,
            status=Invoice.Status.ERROR,
            ocr_error_code="budget_cap_exceeded",
            ocr_error_detail="Límite mensual de presupuesto IA alcanzado temporalmente. Contacta con soporte.",
        )
        invoice_code_only = Invoice.objects.create(
            restaurant=self.restaurant,
            status=Invoice.Status.ERROR,
            ocr_error_code="ocr_timeout",
            ocr_error_detail="",
        )

        self.client.force_authenticate(user=self.owner)

        res1 = self.client.get(f"/api/v1/finance/invoices/{invoice_with_detail.id}/status/")
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        data1 = res1.json()
        self.assertEqual(data1["status"], Invoice.Status.ERROR)
        self.assertEqual(
            data1["error"],
            "Límite mensual de presupuesto IA alcanzado temporalmente. Contacta con soporte.",
        )

        res2 = self.client.get(f"/api/v1/finance/invoices/{invoice_code_only.id}/status/")
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        data2 = res2.json()
        self.assertEqual(data2["status"], Invoice.Status.ERROR)
        self.assertEqual(
            data2["error"],
            "El análisis OCR superó el tiempo máximo permitido para este documento.",
        )
