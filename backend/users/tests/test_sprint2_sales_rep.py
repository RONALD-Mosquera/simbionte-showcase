"""
Tests TDD — Sprint 2 · Fase 2.4 ([S2-F4-03]):
  Rol Comercial `SALES_REP`, aislamiento Zero Trust (`HTTP 403` en endpoints
  ADMIN_SIMBIONTE y de restaurante) y endpoint `GET /api/v1/auth/sales-rep/conversions/`
  estrictamente sin PII.
"""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.views import APIView

from finance.models import Invoice
from users.models import CustomUser, Restaurant
from users.permissions import (
    IsActivePaidPlan,
    IsAdminSimbionteRole,
    IsEnterprisePlan,
    IsProPlan,
    IsRestaurantOwnerOrReadOnly,
    IsSalesRepRole,
)


class SalesRepRoleAndZeroPIIEndpointTests(TestCase):
    client: APIClient

    def setUp(self) -> None:
        self.admin = CustomUser.objects.create_user(
            email="admin_salesrep_test@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
            is_staff=True,
        )
        self.rep1 = CustomUser.objects.create_user(
            email="rep1@partner.test",
            password="StrongPassword123!",
            role=CustomUser.Role.SALES_REP,
            assigned_sales_rep_code="REP_MAD_01",
            is_pro=True,  # incluso con flag residual, SALES_REP jamás obtiene acceso de restaurante
            subscription_plan="ENTERPRISE",
        )
        self.rep_empty = CustomUser.objects.create_user(
            email="rep_empty@partner.test",
            password="StrongPassword123!",
            role=CustomUser.Role.SALES_REP,
            assigned_sales_rep_code="",
        )

        # Referido 1: ON_TRIAL (REP_MAD_01)
        self.owner_trial = CustomUser.objects.create_user(
            email="pii_trial_secret@restaurante.es",
            password="StrongPassword123!",
            first_name="Marta",
            last_name="Secreta",
            phone="+34699000111",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=timezone.now() + timedelta(days=5),
            sales_rep_code="REP_MAD_01",
        )
        self.rest_trial = Restaurant.objects.create(
            name="Restaurante Confidencial Trial",
            address="Calle Secreta 123, Madrid",
            tax_id="B11223344",
            owner=self.owner_trial,
            is_pro=True,
        )
        Invoice.objects.create(
            restaurant=self.rest_trial,
            supplier="Proveedor Secreto S.L.",
            total_amount=Decimal("450.00"),
            status=Invoice.Status.PROCESSED,
        )

        # Referido 2: ACTIVE pagado (REP_MAD_01)
        self.owner_paid = CustomUser.objects.create_user(
            email="pii_paid_secret@restaurante.es",
            password="StrongPassword123!",
            first_name="Luis",
            last_name="Pagado",
            phone="+34699000222",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
            has_paid_subscription=True,
            sales_rep_code="REP_MAD_01",
        )
        self.rest_paid = Restaurant.objects.create(
            name="Restaurante Confidencial Pagado",
            address="Avenida Privada 45",
            tax_id="A12345674",
            owner=self.owner_paid,
            is_pro=True,
        )

        # Referido 3: CANCELLED (REP_MAD_01)
        self.owner_cancelled = CustomUser.objects.create_user(
            email="pii_cancelled@restaurante.es",
            password="StrongPassword123!",
            phone="+34699000333",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_plan="FREE",
            subscription_status=CustomUser.SubscriptionStatus.CANCELLED,
            sales_rep_code="REP_MAD_01",
        )
        self.rest_cancelled = Restaurant.objects.create(
            name="Restaurante Cancelado",
            tax_id="B12345674",
            owner=self.owner_cancelled,
            is_pro=False,
        )

        # Referido de otro comercial (REP_BCN_02)
        self.owner_other_rep = CustomUser.objects.create_user(
            email="other_rep_client@restaurante.es",
            password="StrongPassword123!",
            phone="+34699000444",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
            has_paid_subscription=True,
            sales_rep_code="REP_BCN_02",
        )
        self.rest_other = Restaurant.objects.create(
            name="Restaurante Barcelona Otro Rep",
            tax_id="C12345674",
            owner=self.owner_other_rep,
            is_pro=True,
        )

        self.client = APIClient()

    def test_permissions_classes_reject_sales_rep_for_admin_and_restaurant_privileges(self) -> None:
        factory = APIRequestFactory()
        req = factory.get("/")
        req.user = self.rep1
        view = APIView()

        self.assertTrue(IsSalesRepRole().has_permission(req, view))
        self.assertFalse(IsAdminSimbionteRole().has_permission(req, view))
        self.assertFalse(IsProPlan().has_permission(req, view))
        self.assertFalse(IsActivePaidPlan().has_permission(req, view))
        self.assertFalse(IsEnterprisePlan().has_permission(req, view))
        self.assertFalse(IsRestaurantOwnerOrReadOnly().has_permission(req, view))
        self.assertFalse(IsRestaurantOwnerOrReadOnly().has_object_permission(req, view, self.rest_trial))

    def test_get_restaurant_returns_none_for_sales_rep_even_if_linked_in_workplaces(self) -> None:
        self.rest_trial.staff_members.add(self.rep1)
        self.assertIsNone(self.rep1.get_restaurant)

    def test_sales_rep_receives_403_on_admin_and_finance_endpoints(self) -> None:
        self.client.force_authenticate(user=self.rep1)
        forbidden_endpoints = (
            "/api/v1/auth/admin/users/",
            "/api/v1/auth/admin/stats/",
            "/api/v1/auth/admin/leads/",
            "/api/v1/auth/restaurant/",
            "/api/v1/finance/invoices/",
            "/api/v1/finance/invoices/export/",
            "/api/v1/finance/billing/usage/",
            "/api/v1/finance/inventory/",
            "/api/v1/finance/labor/",
            "/api/v1/finance/efficiency/",
            "/api/v1/pos/connections/",
            "/api/v1/pos/connections/1/",
            "/api/v1/dashboard/export-report/",
            "/api/v1/dashboard/kpis/",
        )
        for url in forbidden_endpoints:
            res = self.client.get(url)
            self.assertEqual(
                res.status_code,
                status.HTTP_403_FORBIDDEN,
                msg=f"SALES_REP debía recibir HTTP 403 en {url}, recibió {res.status_code}",
            )

        res_feedback = self.client.post(
            "/api/v1/auth/user-feedback/",
            {"rating": 5, "message": "Intento comercial"},
            format="json",
        )
        self.assertEqual(res_feedback.status_code, status.HTTP_403_FORBIDDEN)

    def test_sales_rep_conversions_strict_filter_and_zero_pii(self) -> None:
        self.client.force_authenticate(user=self.rep1)
        # Intento de bypass por query param ?rep=REP_BCN_02 debe ignorarse completamente
        res = self.client.get("/api/v1/auth/sales-rep/conversions/?rep=REP_BCN_02")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        data = res.json()
        self.assertEqual(data["sales_rep_code"], "REP_MAD_01")
        self.assertEqual(data["total_referred"], 3)
        self.assertEqual(data["on_trial_count"], 1)
        self.assertEqual(data["active_paid_count"], 1)
        self.assertEqual(data["cancelled_count"], 1)
        self.assertEqual(len(data["conversions"]), 3)

        expected_refs = {
            f"LOCAL-{self.rest_trial.id:04d}",
            f"LOCAL-{self.rest_paid.id:04d}",
            f"LOCAL-{self.rest_cancelled.id:04d}",
        }
        returned_refs = {item["restaurant_ref"] for item in data["conversions"]}
        self.assertEqual(returned_refs, expected_refs)
        self.assertNotIn(f"LOCAL-{self.rest_other.id:04d}", returned_refs)

        allowed_item_keys = {
            "restaurant_ref",
            "subscription_status",
            "has_paid_subscription",
            "subscription_plan",
            "sales_rep_code",
            "created_at",
        }
        for item in data["conversions"]:
            self.assertEqual(set(item.keys()), allowed_item_keys)
            self.assertEqual(item["sales_rep_code"], "REP_MAD_01")

        # Verificación estricta de ausencia de PII en todo el JSON serializado
        serialized = json.dumps(data, ensure_ascii=False).lower()
        for forbidden_pii in (
            "pii_trial_secret",
            "pii_paid_secret",
            "699000111",
            "699000222",
            "b11223344",
            "a12345674",
            "calle secreta",
            "avenida privada",
            "marta secreta",
            "luis pagado",
            "confidencial",
            "proveedor secreto",
            "owner_name",
            "tax_id",
            "email",
            "phone",
            "address",
        ):
            self.assertNotIn(forbidden_pii, serialized)

    def test_sales_rep_without_assigned_code_gets_empty_result(self) -> None:
        self.client.force_authenticate(user=self.rep_empty)
        res = self.client.get("/api/v1/auth/sales-rep/conversions/?rep=REP_MAD_01")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        self.assertEqual(data["sales_rep_code"], "")
        self.assertEqual(data["total_referred"], 0)
        self.assertEqual(data["conversions"], [])

    def test_sales_rep_conversions_rejects_unauthenticated_and_owners_and_allows_admin(self) -> None:
        # Anónimo -> 401
        res_anon = self.client.get("/api/v1/auth/sales-rep/conversions/")
        self.assertEqual(res_anon.status_code, status.HTTP_401_UNAUTHORIZED)

        # OWNER -> 403
        self.client.force_authenticate(user=self.owner_trial)
        res_owner = self.client.get("/api/v1/auth/sales-rep/conversions/")
        self.assertEqual(res_owner.status_code, status.HTTP_403_FORBIDDEN)

        # ADMIN_SIMBIONTE -> 200 y puede filtrar por ?rep=REP_BCN_02; ?rep= inválido -> 400
        self.client.force_authenticate(user=self.admin)
        res_admin = self.client.get("/api/v1/auth/sales-rep/conversions/?rep=REP_BCN_02")
        self.assertEqual(res_admin.status_code, status.HTTP_200_OK)
        self.assertEqual(res_admin.json()["total_referred"], 1)
        self.assertEqual(
            res_admin.json()["conversions"][0]["restaurant_ref"],
            f"LOCAL-{self.rest_other.id:04d}",
        )

        res_admin_invalid = self.client.get("/api/v1/auth/sales-rep/conversions/?rep=<invalid!>")
        self.assertEqual(res_admin_invalid.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res_admin_invalid.json()["code"], "invalid_sales_rep_code")

    def test_profile_patch_cannot_escalate_assigned_sales_rep_code_or_role(self) -> None:
        self.client.force_authenticate(user=self.rep1)
        res_me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(res_me.status_code, status.HTTP_200_OK)
        self.assertEqual(res_me.json()["assigned_sales_rep_code"], "REP_MAD_01")

        self.client.patch(
            "/api/v1/auth/profile/",
            {
                "assigned_sales_rep_code": "REP_BCN_02",
                "role": "ADMIN_SIMBIONTE",
                "first_name": "Comercial",
            },
            format="json",
        )
        self.rep1.refresh_from_db()
        self.assertEqual(self.rep1.assigned_sales_rep_code, "REP_MAD_01")
        self.assertEqual(self.rep1.role, CustomUser.Role.SALES_REP)
        self.assertEqual(self.rep1.first_name, "Comercial")
