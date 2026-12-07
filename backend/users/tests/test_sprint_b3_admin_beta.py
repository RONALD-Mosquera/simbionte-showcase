"""
Tests TDD — Sprint B3 · Alta Asistida BETA_FOUNDER, Telemetría Admin sin N+1 y Control de Acceso:
  1. `POST /api/v1/auth/admin/users/`: alta BETA_FOUNDER con password temporal CSPRNG de
     12 caracteres sin caracteres ambiguos (válida para login JWT real y nunca expuesta tras crear),
     cero filas en `TrialRegistry`, `has_paid_subscription=False`, `legal_accepted=False`,
     expiración a 60 días y cupo 150.
  2. `PATCH /api/v1/auth/admin/users/{id}/`: extensión de días, ajuste de cupo a 200 y
     suspensión `EXPIRED` (`is_pro=False`) preservando `Invoice` y `Alert`.
  3. `GET /api/v1/auth/admin/users/` y `GET /api/v1/auth/admin/stats/`: métricas exactas por local
     (`ocr_used_month`, `ocr_errors_count`, `ai_cost_eur_month`) sin N+1, más `telemetry`
     y `beta_cohort_summary`.
  4. Bloqueo estricto `HTTP 403` para usuarios `OWNER` y `SALES_REP` en todos los endpoints admin.
"""

from __future__ import annotations

from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from ai_core.models import TokenUsageLog
from billing.models import ProcessingUsage
from billing.periods import current_period
from billing.services import fair_use
from finance.models import Alert, Invoice
from users.models import CustomUser, Restaurant, TrialRegistry

ADMIN_USERS_URL = "/api/v1/auth/admin/users/"
ADMIN_STATS_URL = "/api/v1/auth/admin/stats/"
LOGIN_URL = "/api/v1/auth/login/"

_AMBIGUOUS_CHARS = set("0O1lI")


class AdminBetaOnboardingAndTelemetryTests(TestCase):
    """Pruebas integrales de Sprint B3 para `/frontend-admin` y gestión Beta Fundadores."""

    def setUp(self) -> None:
        cache.clear()
        self.admin = CustomUser.objects.create_user(
            email="founder_admin@simbionte.test",
            password="AdminPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
            is_staff=True,
            is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def test_create_beta_founder_issues_temp_password_once_and_never_touches_trial_registry(
        self,
    ) -> None:
        res = self.client.post(
            ADMIN_USERS_URL,
            data={
                "name": "Taberna La Carmela",
                "contact_name": "Carlos Ruiz",
                "email": "Carlos@LaCarmela.ES",
                "tax_id": "B12345674",
                "phone": "+34611223344",
                "subscription_status": "BETA_FOUNDER",
                "beta_days": 60,
                "beta_monthly_invoice_limit": 150,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, msg=res.json())
        payload = res.json()

        temp_pw = payload.get("temporary_password")
        self.assertIsInstance(temp_pw, str)
        self.assertEqual(len(temp_pw), 12)
        self.assertTrue(set(temp_pw).isdisjoint(_AMBIGUOUS_CHARS))
        self.assertEqual(payload["login_email"], "carlos@lacarmela.es")
        self.assertEqual(payload["status"], "BETA_FOUNDER")
        self.assertEqual(payload["ocr_limit_month"], 150)
        self.assertEqual(payload["beta_days_remaining"], 60)
        self.assertFalse(payload["has_paid_subscription"])
        self.assertFalse(payload["legal_accepted"])
        self.assertEqual(TrialRegistry.objects.count(), 0)

        owner = CustomUser.objects.get(email="carlos@lacarmela.es")
        self.assertTrue(owner.is_pro)
        self.assertEqual(owner.subscription_status, CustomUser.SubscriptionStatus.BETA_FOUNDER)
        self.assertFalse(owner.has_paid_subscription)
        self.assertIsNone(owner.legal_terms_accepted_at)
        self.assertNotEqual(owner.password, temp_pw)
        self.assertTrue(owner.check_password(temp_pw))

        # Contraseña temporal válida para login JWT real
        anon = APIClient()
        login_res = anon.post(
            LOGIN_URL,
            data={"email": "carlos@lacarmela.es", "password": temp_pw},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        self.assertIn("access", login_res.json())

        # GET posterior no vuelve a exponer `temporary_password`
        list_res = self.client.get(ADMIN_USERS_URL)
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertNotIn("temporary_password", list_res.json()[0])

        # Email duplicado y `beta_days` fuera de rango rechazados HTTP 400
        dup_res = self.client.post(
            ADMIN_USERS_URL,
            data={
                "name": "Otro Local",
                "email": "carlos@lacarmela.es",
                "subscription_status": "BETA_FOUNDER",
            },
            format="json",
        )
        self.assertEqual(dup_res.status_code, status.HTTP_400_BAD_REQUEST)

        bad_days_res = self.client.post(
            ADMIN_USERS_URL,
            data={
                "name": "Local Mal Dias",
                "email": "mal_dias@simbionte.test",
                "subscription_status": "BETA_FOUNDER",
                "beta_days": 400,
            },
            format="json",
        )
        self.assertEqual(bad_days_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_patch_extends_days_adjusts_quota_and_suspends_preserving_data(self) -> None:
        create_res = self.client.post(
            ADMIN_USERS_URL,
            data={
                "name": "Asador Norte",
                "email": "asador@simbionte.test",
                "subscription_status": "BETA_FOUNDER",
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        rest_id = create_res.json()["id"]
        rest = Restaurant.objects.get(id=rest_id)

        inv = Invoice.objects.create(
            restaurant=rest,
            supplier="Proveedor Carnes",
            status=Invoice.Status.PROCESSED,
            source=Invoice.Source.MANUAL,
            total_amount=Decimal("420.00"),
        )
        alert = Alert.objects.create(
            restaurant=rest,
            type=Alert.AlertType.PRICE_SPIKE,
            severity=Alert.Severity.HIGH,
            description="Subida de solomillo",
        )

        # Extender a 90 días y subir cupo a 200
        patch_res = self.client.patch(
            f"{ADMIN_USERS_URL}{rest_id}/",
            data={
                "status": "BETA_FOUNDER",
                "beta_days": 90,
                "beta_monthly_invoice_limit": 200,
            },
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        patch_data = patch_res.json()
        self.assertEqual(patch_data["ocr_limit_month"], 200)
        self.assertEqual(patch_data["beta_days_remaining"], 90)
        self.assertFalse(patch_data["has_paid_subscription"])
        self.assertEqual(TrialRegistry.objects.count(), 0)

        # Suspender acceso (EXPIRED) sin borrar facturas ni alertas
        suspend_res = self.client.patch(
            f"{ADMIN_USERS_URL}{rest_id}/",
            data={"status": "EXPIRED"},
            format="json",
        )
        self.assertEqual(suspend_res.status_code, status.HTTP_200_OK)
        rest.refresh_from_db()
        rest.owner.refresh_from_db()
        self.assertFalse(rest.is_pro)
        self.assertFalse(rest.owner.is_pro)
        self.assertEqual(rest.owner.subscription_status, CustomUser.SubscriptionStatus.EXPIRED)
        self.assertFalse(rest.owner.has_paid_subscription)
        self.assertTrue(Invoice.objects.filter(id=inv.id).exists())
        self.assertTrue(Alert.objects.filter(id=alert.id).exists())

        # Reactivar como BETA_FOUNDER
        reactivate_res = self.client.patch(
            f"{ADMIN_USERS_URL}{rest_id}/",
            data={"status": "BETA_FOUNDER", "beta_days": 45},
            format="json",
        )
        self.assertEqual(reactivate_res.status_code, status.HTTP_200_OK)
        rest.refresh_from_db()
        rest.owner.refresh_from_db()
        self.assertTrue(rest.is_pro)
        self.assertEqual(rest.owner.subscription_status, CustomUser.SubscriptionStatus.BETA_FOUNDER)

    def test_admin_users_list_and_stats_return_accurate_metrics_and_telemetry(self) -> None:
        res_1 = self.client.post(
            ADMIN_USERS_URL,
            data={
                "name": "Local Metricas 1",
                "email": "m1@simbionte.test",
                "subscription_status": "BETA_FOUNDER",
                "beta_days": 10,
            },
            format="json",
        )
        res_2 = self.client.post(
            ADMIN_USERS_URL,
            data={
                "name": "Local Metricas 2",
                "email": "m2@simbionte.test",
                "subscription_status": "BETA_FOUNDER",
                "beta_days": 55,
            },
            format="json",
        )
        rest_1 = Restaurant.objects.get(id=res_1.json()["id"])
        rest_2 = Restaurant.objects.get(id=res_2.json()["id"])
        rest_2.owner.mark_legal_terms_accepted(version="beta-v1.0")

        # Consumir 2 facturas OCR en rest_1 + 1 factura ERROR + 1 log IA
        for idx in range(2):
            inv = Invoice.objects.create(
                restaurant=rest_1,
                supplier=f"Prov {idx}",
                status=Invoice.Status.PROCESSED,
                source=Invoice.Source.MANUAL,
            )
            assert inv.file is not None
            inv.file.name = f"invoices/test_{idx}.pdf"
            inv.save(update_fields=["file"])
            fair_use.reserve_invoice_processing(inv)

        Invoice.objects.create(
            restaurant=rest_1,
            supplier="Prov Err",
            status=Invoice.Status.ERROR,
            ocr_error_code="documento_invalido",
            source=Invoice.Source.MANUAL,
        )
        TokenUsageLog.objects.create(
            restaurant=rest_1,
            task_type=TokenUsageLog.TaskType.OCR_EXTRACTION,
            provider="google",
            model="gemini-flash-lite-latest",
            input_tokens=1000,
            output_tokens=200,
            cached_tokens=400,
            cost_usd=Decimal("0.456522"),
            cost_eur=Decimal("0.420000"),
            latency_ms=320,
            outcome=TokenUsageLog.Outcome.SUCCESS,
        )

        self.assertEqual(
            ProcessingUsage.objects.filter(
                restaurant=rest_1, period=current_period(), is_billable=True
            ).count(),
            2,
        )

        list_res = self.client.get(ADMIN_USERS_URL)
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        rows = {row["id"]: row for row in list_res.json()}

        row1 = rows[rest_1.id]
        self.assertEqual(row1["ocr_used_month"], 2)
        self.assertEqual(row1["ocr_limit_month"], 150)
        self.assertEqual(row1["ocr_errors_count"], 1)
        self.assertAlmostEqual(row1["ai_cost_eur_month"], 0.42, places=2)
        self.assertIsNotNone(row1["last_invoice_at"])
        self.assertFalse(row1["legal_accepted"])

        row2 = rows[rest_2.id]
        self.assertEqual(row2["ocr_used_month"], 0)
        self.assertTrue(row2["legal_accepted"])

        stats_res = self.client.get(ADMIN_STATS_URL)
        self.assertEqual(stats_res.status_code, status.HTTP_200_OK)
        stats_data = stats_res.json()

        telemetry = stats_data["telemetry"]
        self.assertEqual(telemetry["ai_calls_month"], 1)
        self.assertAlmostEqual(telemetry["ai_cost_eur_month"], 0.42, places=2)
        self.assertAlmostEqual(telemetry["global_ai_cap_eur"], 15.0, places=2)
        self.assertGreater(telemetry["global_ai_cap_pct"], 0.0)
        self.assertAlmostEqual(telemetry["cache_hit_rate_pct"], 40.0, places=1)
        self.assertEqual(telemetry["ocr_errors_7d"], 1)

        cohort = stats_data["beta_cohort_summary"]
        self.assertEqual(cohort["total_beta_locals"], 2)
        self.assertEqual(cohort["active_beta_locals"], 2)
        self.assertEqual(cohort["expiring_soon_15d"], 1)
        self.assertEqual(cohort["pending_legal_consent"], 1)

    def test_owner_and_sales_rep_are_blocked_with_403_on_admin_endpoints(self) -> None:
        owner = CustomUser.objects.create_user(
            email="normal_owner@simbionte.test",
            password="OwnerPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        rest = Restaurant.objects.create(owner=owner, name="Local Normal", is_pro=True)
        sales_rep = CustomUser.objects.create_user(
            email="comercial@simbionte.test",
            password="SalesRepPassword123!",
            role=CustomUser.Role.SALES_REP,
            assigned_sales_rep_code="REP-ES-01",
        )

        for actor in (owner, sales_rep):
            actor_client = APIClient()
            actor_client.force_authenticate(user=actor)
            self.assertEqual(actor_client.get(ADMIN_USERS_URL).status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(
                actor_client.post(
                    ADMIN_USERS_URL,
                    data={"name": "Bypass", "email": "b@simbionte.test", "subscription_status": "BETA_FOUNDER"},
                    format="json",
                ).status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                actor_client.patch(
                    f"{ADMIN_USERS_URL}{rest.id}/",
                    data={"status": "ACTIVE"},
                    format="json",
                ).status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(actor_client.get(ADMIN_STATS_URL).status_code, status.HTTP_403_FORBIDDEN)
