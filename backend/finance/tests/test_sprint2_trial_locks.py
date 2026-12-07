"""
Tests TDD — Sprint 2 · Fase 2.3 (Opción B Diferenciada — Candados Anti-Trampa):
  [S2-F3-01] Cuota PRO_TRIAL (30 docs, enforce obligatorio) y ventana bancaria de 30 días.
  [S2-F3-02] Bloqueo de exportaciones/descargas en ON_TRIAL + CSV/JSON CWE-1236.
  [S2-F3-03] has_paid_subscription + Kill-Switch nocturno GDPR/PSD2 + Beat 02:30.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import importlib
import json
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any, cast
from unittest.mock import MagicMock, patch

from django.apps import apps as django_apps
from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APIRequestFactory

from billing.models import ProcessingUsage
from billing.services import fair_use
from billing.tests.factories import MediaIsolatedTestCase, make_ocr_invoice
from finance.models import Alert, BankConnection, BankTransaction, Invoice
from finance.services.banking.base import BankingError
from finance.services.banking.gocardless_adapter import (
    TRIAL_HISTORICAL_DAYS,
    GoCardlessAdapter,
)
from finance.tasks import revoke_expired_or_cancelled_trials_task
from users.models import CustomUser, Restaurant
from users.permissions import IsActivePaidPlan
from utils.helpers import sanitize_csv_cell


class _FakeGCResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class _FakeGoCardlessServer:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.booked: list[dict[str, Any]] = []

    def __call__(self, method: str, url: str, **kwargs: Any) -> _FakeGCResponse:
        self.calls.append((method, url, kwargs))
        path = url.removeprefix("https://bankaccountdata.gocardless.com/api/v2")
        if method == "POST" and path == "/token/new/":
            return _FakeGCResponse(200, {"access": "jwt-trial-test", "access_expires": 86400})
        if method == "GET" and path.startswith("/institutions/"):
            return _FakeGCResponse(200, {"id": "CAIXABANK_CAIXESBB", "name": "CaixaBank"})
        if method == "POST" and path == "/agreements/enduser/":
            return _FakeGCResponse(201, {"id": "agr-trial-1"})
        if method == "POST" and path == "/requisitions/":
            return _FakeGCResponse(201, {"id": "req-trial-1", "link": "https://ob.gocardless.com/start/req-trial-1"})
        if method == "DELETE" and path.startswith("/requisitions/"):
            return _FakeGCResponse(200, {})
        if method == "GET" and path.endswith("/transactions/"):
            return _FakeGCResponse(200, {"transactions": {"booked": self.booked}})
        return _FakeGCResponse(404, {})


def _create_tenant(
    email: str,
    *,
    role: str = CustomUser.Role.OWNER,
    is_pro: bool = True,
    plan: str = "PRO",
    sub_status: str = CustomUser.SubscriptionStatus.ON_TRIAL,
    trial_delta: datetime.timedelta | None = datetime.timedelta(days=5),
    has_paid: bool = False,
    tax_id: str = "B12345678",
) -> tuple[CustomUser, Restaurant]:
    trial_ends_at = timezone.now() + trial_delta if trial_delta is not None else None
    user = CustomUser.objects.create_user(
        email=email,
        password="StrongPassword123!",
        role=role,
        is_pro=is_pro,
        subscription_plan=plan,
        subscription_status=sub_status,
        trial_ends_at=trial_ends_at,
        has_paid_subscription=has_paid,
    )
    restaurant = Restaurant.objects.create(
        name=f"Local {email}",
        owner=user,
        is_pro=is_pro,
        tax_id=tax_id,
    )
    return user, restaurant


class TrialQuotaAndBankingTests(MediaIsolatedTestCase):
    """[S2-F3-01] Cuota PRO_TRIAL (30 docs, enforce) y ventana bancaria 30 días."""

    client: APIClient

    def setUp(self) -> None:
        cache.clear()
        self.owner, self.restaurant = _create_tenant(
            "trial_quota@simbionte.test",
            sub_status=CustomUser.SubscriptionStatus.ON_TRIAL,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner)

    def test_plan_limits_defines_pro_trial_30_docs(self) -> None:
        self.assertIn("PRO_TRIAL", settings.PLAN_LIMITS)
        self.assertEqual(settings.PLAN_LIMITS["PRO_TRIAL"]["max_locals"], 1)
        self.assertEqual(settings.PLAN_LIMITS["PRO_TRIAL"]["max_invoices_per_month"], 30)

    @override_settings(FAIR_USE_ENFORCEMENT="warn")
    def test_trial_resolves_pro_trial_with_mandatory_enforce_even_when_global_is_warn(self) -> None:
        self.assertEqual(fair_use.resolve_plan(self.restaurant), "PRO_TRIAL")
        self.assertEqual(fair_use.get_enforcement_mode(), "warn")
        self.assertEqual(fair_use.get_enforcement_mode(self.restaurant), "enforce")

        quota = fair_use.get_quota_status(self.restaurant).as_dict()
        self.assertEqual(quota["plan"], "PRO_TRIAL")
        self.assertEqual(quota["limit"], 30)
        self.assertEqual(quota["remaining"], 30)
        self.assertEqual(quota["enforcement"], "enforce")

    @override_settings(FAIR_USE_ENFORCEMENT="warn")
    @patch("finance.views.safe_celery_delay", return_value=(None, False))
    def test_trial_hard_blocks_31st_invoice_with_402_then_unlocks_500_when_active(
        self, _mock_delay: MagicMock
    ) -> None:
        for i in range(30):
            inv = make_ocr_invoice(self.restaurant, supplier=f"Proveedor {i}")
            fair_use.reserve_invoice_processing(inv)

        self.assertEqual(fair_use.used_invoices(self.restaurant), 30)

        # Subida #31 por HTTP -> HTTP 402 hard block aunque global FAIR_USE_ENFORCEMENT="warn"
        pdf31 = SimpleUploadedFile(
            "factura31.pdf",
            b"%PDF-1.4 factura numero 31 bloqueada en trial",
            content_type="application/pdf",
        )
        resp = self.client.post(
            "/api/v1/finance/invoices/upload/",
            {"file": pdf31, "supplier": "Proveedor 31"},
            format="multipart",
        )
        self.assertEqual(resp.status_code, status.HTTP_402_PAYMENT_REQUIRED)
        self.assertEqual(resp.json()["code"], "fair_use_exceeded")
        self.assertEqual(resp.json()["usage"]["used"], 30)
        self.assertEqual(resp.json()["usage"]["limit"], 30)
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant).count(), 30)
        self.assertEqual(ProcessingUsage.objects.filter(restaurant=self.restaurant).count(), 30)

        # Al pasar a ACTIVE: plan PRO, limit 500, remaining 470, enforcement warn
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
        self.owner.trial_ends_at = None
        self.owner.save(update_fields=["subscription_status", "trial_ends_at"])

        active_quota = fair_use.get_quota_status(self.restaurant).as_dict()
        self.assertEqual(active_quota["plan"], "PRO")
        self.assertEqual(active_quota["limit"], 500)
        self.assertEqual(active_quota["used"], 30)
        self.assertEqual(active_quota["remaining"], 470)
        self.assertEqual(active_quota["enforcement"], "warn")

        # Subida #31 ahora sí se acepta
        pdf31_retry = SimpleUploadedFile(
            "factura31_active.pdf",
            b"%PDF-1.4 factura numero 31 tras activar plan",
            content_type="application/pdf",
        )
        resp_ok = self.client.post(
            "/api/v1/finance/invoices/upload/",
            {"file": pdf31_retry, "supplier": "Proveedor 31"},
            format="multipart",
        )
        self.assertEqual(resp_ok.status_code, status.HTTP_202_ACCEPTED)

    @override_settings(GOCARDLESS_SECRET_ID="id", GOCARDLESS_SECRET_KEY="secret")
    def test_gocardless_create_link_session_uses_30_days_on_trial_and_180_on_active(self) -> None:
        self.assertEqual(TRIAL_HISTORICAL_DAYS, 30)
        fake = _FakeGoCardlessServer()
        adapter = GoCardlessAdapter()

        with patch("finance.services.banking.gocardless_adapter.requests.request", side_effect=fake):
            adapter.create_link_session(
                self.restaurant, "CAIXABANK_CAIXESBB", "https://app.simbionte.net/callback"
            )
        trial_agreement = next(
            k["json"] for m, u, k in fake.calls if m == "POST" and u.endswith("/agreements/enduser/")
        )
        self.assertEqual(trial_agreement["max_historical_days"], 30)

        # Al activar suscripción -> 180 días
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
        self.owner.save(update_fields=["subscription_status"])
        fake.calls.clear()

        with patch("finance.services.banking.gocardless_adapter.requests.request", side_effect=fake):
            adapter.create_link_session(
                self.restaurant, "CAIXABANK_CAIXESBB", "https://app.simbionte.net/callback"
            )
        active_agreement = next(
            k["json"] for m, u, k in fake.calls if m == "POST" and u.endswith("/agreements/enduser/")
        )
        self.assertEqual(active_agreement["max_historical_days"], 180)

    @override_settings(GOCARDLESS_SECRET_ID="id", GOCARDLESS_SECRET_KEY="secret")
    def test_gocardless_sync_clamps_30_days_in_trial_and_allows_180_days_on_active_resync(self) -> None:
        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_id="CAIXABANK_CAIXESBB",
            institution_name="CaixaBank",
            external_connection_id="req-1",
            agreement_id="agr-1",
            account_ids=["acc-1"],
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        today = timezone.localdate()
        recent_date = (today - datetime.timedelta(days=10)).isoformat()
        old_date = (today - datetime.timedelta(days=60)).isoformat()

        fake = _FakeGoCardlessServer()
        fake.booked = [
            {
                "transactionId": "tx-recent",
                "bookingDate": recent_date,
                "transactionAmount": {"amount": "-25.00", "currency": "EUR"},
                "creditorName": "MAKRO",
            },
            {
                "transactionId": "tx-old-60d",
                "bookingDate": old_date,
                "transactionAmount": {"amount": "-150.00", "currency": "EUR"},
                "creditorName": "SYR",
            },
        ]
        adapter = GoCardlessAdapter()

        # En ON_TRIAL: date_from = today - 30d y omite tx-old-60d
        with patch("finance.services.banking.gocardless_adapter.requests.request", side_effect=fake):
            res_trial = adapter.sync_transactions(conn, psu_ip="198.51.100.10")

        tx_call = next(k for m, u, k in fake.calls if u.endswith("/transactions/"))
        self.assertEqual(
            tx_call["params"]["date_from"],
            (today - datetime.timedelta(days=30)).isoformat(),
        )
        self.assertEqual(res_trial.added, 1)
        self.assertEqual(res_trial.skipped, 1)
        self.assertTrue(BankTransaction.objects.filter(connection=conn, plaid_transaction_id="tx-recent").exists())
        self.assertFalse(BankTransaction.objects.filter(connection=conn, plaid_transaction_id="tx-old-60d").exists())

        # Con last_sync antiguo (45 días atrás) sigue acotado a 30 días en trial
        conn.last_sync = timezone.now() - datetime.timedelta(days=45)
        conn.save(update_fields=["last_sync"])
        fake.calls.clear()
        with patch("finance.services.banking.gocardless_adapter.requests.request", side_effect=fake):
            adapter.sync_transactions(conn, psu_ip="198.51.100.10")
        tx_call_old_sync = next(k for m, u, k in fake.calls if u.endswith("/transactions/"))
        self.assertEqual(
            tx_call_old_sync["params"]["date_from"],
            (today - datetime.timedelta(days=30)).isoformat(),
        )

        # Tras pasar a ACTIVE, full_resync=True solicita 180 días e ingesta tx-old-60d
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
        self.owner.save(update_fields=["subscription_status"])
        fake.calls.clear()
        with patch("finance.services.banking.gocardless_adapter.requests.request", side_effect=fake):
            res_active = adapter.sync_transactions(conn, psu_ip="198.51.100.10", full_resync=True)

        tx_call_active = next(k for m, u, k in fake.calls if u.endswith("/transactions/"))
        self.assertEqual(
            tx_call_active["params"]["date_from"],
            (today - datetime.timedelta(days=180)).isoformat(),
        )
        self.assertEqual(res_active.added, 1)
        self.assertTrue(BankTransaction.objects.filter(connection=conn, plaid_transaction_id="tx-old-60d").exists())


class TrialExportLocksTests(TestCase):
    """[S2-F3-02] Bloqueo de exportaciones en ON_TRIAL y sanitización CWE-1236 en ACTIVE."""

    client: APIClient

    def setUp(self) -> None:
        self.owner, self.restaurant = _create_tenant(
            "export_owner@simbionte.test",
            sub_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            tax_id="B87654321",
        )
        self.staff = CustomUser.objects.create_user(
            email="export_staff@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            is_pro=True,
        )
        self.restaurant.staff_members.add(self.staff)

        self.other_owner, self.other_restaurant = _create_tenant(
            "other_export@simbionte.test",
            sub_status=CustomUser.SubscriptionStatus.ACTIVE,
            has_paid=True,
            tax_id="B11223344",
        )

        # Facturas del restaurante principal
        self.inv_match = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="=CMD|'/C calc'!A0",
            supplier_tax_id="B00000001",
            invoice_number="+INV-001",
            date=datetime.date(2026, 11, 10),
            subtotal_amount=Decimal("100.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("100.00"),
            status=Invoice.Status.PROCESSED,
            tax_match_status=Invoice.TaxMatchStatus.MATCH,
        )
        self.inv_missing = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="@SUM(1+1)",
            invoice_number="-TICKET-2",
            date=datetime.date(2026, 11, 11),
            subtotal_amount=Decimal("50.00"),
            tax_amount=Decimal("5.00"),
            total_amount=Decimal("55.00"),
            status=Invoice.Status.PROCESSED,
            tax_match_status=Invoice.TaxMatchStatus.MISSING_RECIPIENT,
        )
        # Excluidas por status o tax_match_status o tenant
        Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Factura Mismatch",
            status=Invoice.Status.PROCESSED,
            tax_match_status=Invoice.TaxMatchStatus.MISMATCH,
        )
        Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Factura Pending",
            status=Invoice.Status.PENDING_OCR,
            tax_match_status=Invoice.TaxMatchStatus.MATCH,
        )
        Invoice.objects.create(
            restaurant=self.other_restaurant,
            supplier="Factura Otro Tenant",
            status=Invoice.Status.PROCESSED,
            tax_match_status=Invoice.TaxMatchStatus.MATCH,
        )

        Alert.objects.create(
            restaurant=self.restaurant,
            type=Alert.AlertType.PRICE_SPIKE,
            severity=Alert.Severity.CRITICAL,
            title="=HYPERLINK(\"http://evil\",\"Subida\")",
            description="\t+25% en aceite",
            action_suggestion="Negociar tarifa",
        )

        self.client = APIClient()

    def test_is_active_paid_plan_sets_trial_export_locked_payload_and_resets_for_free(self) -> None:
        perm = IsActivePaidPlan()
        factory = APIRequestFactory()
        view = MagicMock()

        req_trial = factory.get("/api/v1/finance/invoices/export/")
        req_trial.user = self.owner
        self.assertFalse(perm.has_permission(req_trial, view))
        self.assertEqual(perm.code, "trial_export_locked")
        self.assertIsInstance(perm.message, dict)
        self.assertEqual(perm.message["code"], "trial_export_locked")
        self.assertEqual(perm.message["cta_url"], "/pricing")

        free_user = CustomUser.objects.create_user(
            email="free_perm@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_status=CustomUser.SubscriptionStatus.FREE,
        )
        req_free = factory.get("/api/v1/finance/invoices/export/")
        req_free.user = free_user
        self.assertFalse(perm.has_permission(req_free, view))
        self.assertEqual(perm.code, "active_paid_plan_required")

    def test_exports_blocked_on_trial_but_baseline_template_remains_open(self) -> None:
        self.client.force_authenticate(user=self.owner)

        for url in (
            "/api/v1/finance/invoices/export/",
            "/api/v1/dashboard/export-report/",
            "/api/v1/dashboard/export-report/?format=csv",
            "/api/v1/dashboard/export-report/?format=json",
        ):
            res = self.client.get(url)
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN, msg=f"Falló bloqueo en {url}")
            body = res.json()
            self.assertEqual(body["code"], "trial_export_locked")
            self.assertIn("cta_label", body)
            self.assertEqual(body["cta_url"], "/pricing")

        # STAFF también bloqueado durante el trial del owner
        self.client.force_authenticate(user=self.staff)
        res_staff = self.client.get("/api/v1/finance/invoices/export/")
        self.assertEqual(res_staff.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_staff.json()["code"], "trial_export_locked")

        # Plantilla vacía de onboarding NO está bloqueada
        self.client.force_authenticate(user=self.owner)
        res_tpl = self.client.get("/api/v1/finance/baseline/template/")
        self.assertEqual(res_tpl.status_code, status.HTTP_200_OK)

    def test_staff_with_residual_is_pro_rejected_by_is_pro_plan_when_owner_or_restaurant_not_pro(self) -> None:
        self.owner.is_pro = False
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
        self.owner.save(update_fields=["is_pro", "subscription_status"])
        self.restaurant.is_pro = True
        self.restaurant.save(update_fields=["is_pro"])
        self.staff.is_pro = True
        self.staff.save(update_fields=["is_pro"])

        self.client.force_authenticate(user=self.staff)
        res_owner_false = self.client.get("/api/v1/dashboard/kpis/")
        self.assertEqual(res_owner_false.status_code, status.HTTP_403_FORBIDDEN)

        self.owner.is_pro = True
        self.owner.save(update_fields=["is_pro"])
        self.restaurant.is_pro = False
        self.restaurant.save(update_fields=["is_pro"])
        res_rest_false = self.client.get("/api/v1/dashboard/kpis/")
        self.assertEqual(res_rest_false.status_code, status.HTTP_403_FORBIDDEN)

    def test_sanitize_csv_cell_neutralizes_spaces_nbsp_and_formula_prefixes(self) -> None:
        self.assertEqual(sanitize_csv_cell(" =cmd|'/C calc'!A0"), "' =cmd|'/C calc'!A0")
        self.assertEqual(sanitize_csv_cell("\u00a0+1+1"), "'\u00a0+1+1")
        self.assertEqual(sanitize_csv_cell(" \t-1+1"), "' \t-1+1")
        self.assertEqual(sanitize_csv_cell("\u00a0@SUM(A1)"), "'\u00a0@SUM(A1)")
        self.assertEqual(sanitize_csv_cell("\tfoo"), "'\tfoo")
        self.assertEqual(sanitize_csv_cell("\rbar"), "'\rbar")
        self.assertEqual(sanitize_csv_cell("\nbaz"), "'\nbaz")
        self.assertEqual(sanitize_csv_cell(Decimal("0.00")), "0.00")
        self.assertEqual(sanitize_csv_cell(0), "0")
        self.assertEqual(sanitize_csv_cell(None), "")
        self.assertEqual(sanitize_csv_cell("Makro España"), "Makro España")

    def test_invoices_export_csv_when_active_enforces_isolation_and_cwe1236(self) -> None:
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
        self.owner.has_paid_subscription = True
        self.owner.save(update_fields=["subscription_status", "has_paid_subscription"])

        self.client.force_authenticate(user=self.owner)
        res = self.client.get("/api/v1/finance/invoices/export/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertIn("text/csv", res["Content-Type"])
        self.assertEqual(
            res["Content-Disposition"],
            'attachment; filename="facturas_conciliadas.csv"',
        )
        csv_text = res.content.decode("utf-8")
        # Incluye MATCH y MISSING_RECIPIENT con sanitización CWE-1236 y conserva 0.00
        self.assertIn("'=CMD|'/C calc'!A0", csv_text)
        self.assertIn("'+INV-001", csv_text)
        self.assertIn("'@SUM(1+1)", csv_text)
        self.assertIn("'-TICKET-2", csv_text)
        self.assertIn("0.00", csv_text)
        # Excluye MISMATCH, PENDING_OCR y otro tenant
        self.assertNotIn("Factura Mismatch", csv_text)
        self.assertNotIn("Factura Pending", csv_text)
        self.assertNotIn("Factura Otro Tenant", csv_text)

    def test_dashboard_export_report_csv_and_json_when_active_with_rbac_and_cwe1236(self) -> None:
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
        self.owner.has_paid_subscription = True
        self.owner.save(update_fields=["subscription_status", "has_paid_subscription"])

        self.client.force_authenticate(user=self.owner)
        res_csv = self.client.get("/api/v1/dashboard/export-report/?format=csv")
        self.assertEqual(res_csv.status_code, status.HTTP_200_OK)
        self.assertIn("text/csv", res_csv["Content-Type"])
        self.assertEqual(
            res_csv["Content-Disposition"],
            'attachment; filename="informe_ejecutivo.csv"',
        )
        csv_text = res_csv.content.decode("utf-8")
        self.assertIn("'=HYPERLINK(", csv_text)
        self.assertIn("'\t+25% en aceite", csv_text)

        res_json = self.client.get("/api/v1/dashboard/export-report/?format=json")
        self.assertEqual(res_json.status_code, status.HTTP_200_OK)
        self.assertIn("application/json", res_json["Content-Type"])
        self.assertEqual(
            res_json["Content-Disposition"],
            'attachment; filename="informe_ejecutivo.json"',
        )
        parsed = json.loads(res_json.content.decode("utf-8"))
        self.assertEqual(parsed["restaurant_id"], self.restaurant.id)
        self.assertIn("metrics", parsed)
        self.assertEqual(len(parsed["alerts"]), 1)

        # STAFF recibe métricas sensibles redactadas cuando el propietario está ACTIVE
        self.client.force_authenticate(user=self.staff)
        res_staff_json = self.client.get("/api/v1/dashboard/export-report/?format=json")
        self.assertEqual(res_staff_json.status_code, status.HTTP_200_OK)
        parsed_staff = json.loads(res_staff_json.content.decode("utf-8"))
        self.assertIsNone(parsed_staff["metrics"]["cash_balance"])
        self.assertIsNone(parsed_staff["metrics"]["labor_cost"])

    def test_dashboard_export_respects_explicit_accept_json_and_invoices_rejects_json_406(self) -> None:
        self.owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
        self.owner.has_paid_subscription = True
        self.owner.save(update_fields=["subscription_status", "has_paid_subscription"])
        self.client.force_authenticate(user=self.owner)

        # Accept: application/json explícito (sin */*) -> JSON
        res_accept_json = self.client.get(
            "/api/v1/dashboard/export-report/",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(res_accept_json.status_code, status.HTTP_200_OK)
        self.assertIn("application/json", res_accept_json["Content-Type"])
        self.assertEqual(
            res_accept_json["Content-Disposition"],
            'attachment; filename="informe_ejecutivo.json"',
        )

        # Accept: */* o navegador -> CSV por defecto
        res_accept_any = self.client.get(
            "/api/v1/dashboard/export-report/",
            HTTP_ACCEPT="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        )
        self.assertEqual(res_accept_any.status_code, status.HTTP_200_OK)
        self.assertIn("text/csv", res_accept_any["Content-Type"])

        # InvoiceViewSet.export rechaza ?format=json explícitamente con HTTP 406
        res_inv_json = self.client.get("/api/v1/finance/invoices/export/?format=json")
        self.assertEqual(res_inv_json.status_code, status.HTTP_406_NOT_ACCEPTABLE)
        self.assertEqual(res_inv_json.json()["code"], "unsupported_export_format")

        # [H43.1] STAFF bloqueado en /invoices/export/ incluso cuando el propietario tiene plan ACTIVE
        self.client.force_authenticate(user=self.staff)
        res_staff_export = self.client.get("/api/v1/finance/invoices/export/")
        self.assertEqual(res_staff_export.status_code, status.HTTP_403_FORBIDDEN)


class WhatsAppTrialEnforcementTests(MediaIsolatedTestCase):
    """[S2-F3-01 / QA] WhatsAppInvoiceUploadView aplica cuota PRO_TRIAL (402) y fail-closed en trial expirado (403)."""

    client: APIClient
    WA_URL = "/api/v1/finance/invoices/whatsapp-upload/"
    HMAC_SECRET = "wa-trial-locks-hmac-secret"

    def setUp(self) -> None:
        cache.clear()
        self.owner, self.restaurant = _create_tenant(
            "wa_trial@simbionte.test",
            sub_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_delta=datetime.timedelta(days=5),
            tax_id="B77889900",
        )
        self.owner.phone = "+34611223344"
        self.owner.save(update_fields=["phone"])
        self.client = APIClient()

    def _post_wa(self) -> Any:
        evt_val = f"evt-{uuid.uuid4().hex[:12]}"
        payload = {
            "event_id": evt_val,
            "phone": "+34611223344",
            "filename": "factura_wa.pdf",
            "file_base64": base64.b64encode(b"%PDF-1.4 whatsapp trial test").decode("ascii"),
            "supplier": "Makro",
        }
        raw_body = json.dumps(payload).encode("utf-8")
        ts_val = str(int(time.time()))
        sig = hmac.new(
            self.HMAC_SECRET.encode("utf-8"),
            f"{ts_val}.".encode() + raw_body,
            hashlib.sha256,
        ).hexdigest()
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            return self.client.post(
                self.WA_URL,
                data=raw_body,
                content_type="application/json",
                HTTP_X_SIMBIONTE_TIMESTAMP=ts_val,
                HTTP_X_SIMBIONTE_EVENT_ID=evt_val,
                HTTP_X_SIMBIONTE_SIGNATURE=f"sha256={sig}",
            )

    @override_settings(FAIR_USE_ENFORCEMENT="warn")
    @patch("finance.views.safe_celery_delay", return_value=(None, False))
    def test_whatsapp_upload_blocks_31st_invoice_with_402_on_trial_and_403_when_expired(
        self, _mock_delay: MagicMock
    ) -> None:
        for i in range(30):
            inv = make_ocr_invoice(self.restaurant, supplier=f"WA Prev {i}")
            fair_use.reserve_invoice_processing(inv)

        res_402 = self._post_wa()
        self.assertEqual(res_402.status_code, status.HTTP_402_PAYMENT_REQUIRED)
        self.assertEqual(res_402.json()["code"], "fair_use_exceeded")

        # Trial expirado -> fail-closed HTTP 403
        self.owner.trial_ends_at = timezone.now() - datetime.timedelta(minutes=5)
        self.owner.save(update_fields=["trial_ends_at"])
        res_403_expired = self._post_wa()
        self.assertEqual(res_403_expired.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_403_expired.json()["code"], "pro_plan_required")

        # Trial sin trial_ends_at (None) -> fail-closed HTTP 403
        self.owner.trial_ends_at = None
        self.owner.save(update_fields=["trial_ends_at"])
        res_403_none = self._post_wa()
        self.assertEqual(res_403_none.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res_403_none.json()["code"], "pro_plan_required")


class TrialKillSwitchAndBeatTests(TestCase):
    """[S2-F3-03] has_paid_subscription, revoke_expired_or_cancelled_trials_task y beat 02:30."""

    client: APIClient

    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()

    def _post_webhook(self, payload_dict: dict[str, Any], secret: str = "ls-secret-s2f3") -> Any:
        raw = json.dumps(payload_dict).encode("utf-8")
        sig = hmac.new(secret.encode("utf-8"), msg=raw, digestmod=hashlib.sha256).hexdigest()
        with override_settings(LEMON_SQUEEZY_WEBHOOK_SECRET=secret):
            return self.client.post(
                "/api/v1/auth/webhooks/lemon-squeezy/",
                data=raw,
                content_type="application/json",
                HTTP_X_SIGNATURE=sig,
            )

    def test_webhook_sets_has_paid_subscription_only_on_real_payment(self) -> None:
        owner, _ = _create_tenant(
            "webhook_paid@simbionte.test",
            is_pro=False,
            plan="FREE",
            sub_status=CustomUser.SubscriptionStatus.FREE,
            trial_delta=None,
            has_paid=False,
        )
        trial_end = (timezone.now() + datetime.timedelta(days=7)).isoformat()

        # 1. Trial -> has_paid_subscription sigue False
        r1 = self._post_webhook({
            "meta": {
                "event_name": "subscription_created",
                "webhook_id": "wh_s2f3_1",
                "custom_data": {"user_id": str(owner.id)},
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_paid_test",
                "attributes": {"status": "on_trial", "customer_id": 88001, "trial_ends_at": trial_end},
            },
        })
        self.assertEqual(r1.status_code, 200)
        owner.refresh_from_db()
        self.assertEqual(owner.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertFalse(owner.has_paid_subscription)

        # 2. order_created con total=0 durante trial -> sigue False
        r2 = self._post_webhook({
            "meta": {
                "event_name": "order_created",
                "webhook_id": "wh_s2f3_2",
                "custom_data": {"user_id": str(owner.id)},
            },
            "data": {
                "type": "orders",
                "id": "ord_zero",
                "attributes": {"status": "paid", "total": 0, "customer_id": 88001},
            },
        })
        self.assertEqual(r2.status_code, 200)
        owner.refresh_from_db()
        self.assertFalse(owner.has_paid_subscription)

        # 3. subscription_updated active -> has_paid_subscription = True
        r3 = self._post_webhook({
            "meta": {
                "event_name": "subscription_updated",
                "webhook_id": "wh_s2f3_3",
                "custom_data": {"user_id": str(owner.id)},
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_paid_test",
                "attributes": {"status": "active", "customer_id": 88001},
            },
        })
        self.assertEqual(r3.status_code, 200)
        owner.refresh_from_db()
        self.assertEqual(owner.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)
        self.assertTrue(owner.has_paid_subscription)

        # 4. Cancelación posterior conserva has_paid_subscription = True
        r4 = self._post_webhook({
            "meta": {
                "event_name": "subscription_expired",
                "webhook_id": "wh_s2f3_4",
                "custom_data": {"user_id": str(owner.id)},
            },
            "data": {
                "type": "subscriptions",
                "id": "sub_paid_test",
                "attributes": {"status": "expired", "customer_id": 88001},
            },
        })
        self.assertEqual(r4.status_code, 200)
        owner.refresh_from_db()
        self.assertEqual(owner.subscription_status, CustomUser.SubscriptionStatus.EXPIRED)
        self.assertTrue(owner.has_paid_subscription)

        # 5. order_created con total > 0 fuera de trial también marca has_paid_subscription = True
        owner2, _ = _create_tenant(
            "webhook_order_paid@simbionte.test",
            is_pro=False,
            plan="FREE",
            sub_status=CustomUser.SubscriptionStatus.FREE,
            trial_delta=None,
            has_paid=False,
            tax_id="B44556677",
        )
        r5 = self._post_webhook({
            "meta": {
                "event_name": "order_created",
                "webhook_id": "wh_s2f3_5",
                "custom_data": {"user_id": str(owner2.id)},
            },
            "data": {
                "type": "orders",
                "id": "ord_real_49",
                "attributes": {"status": "paid", "total": 4900, "customer_id": 88002},
            },
        })
        self.assertEqual(r5.status_code, 200)
        owner2.refresh_from_db()
        self.assertTrue(owner2.has_paid_subscription)

    @override_settings(GOCARDLESS_SECRET_ID="id", GOCARDLESS_SECRET_KEY="secret")
    def test_kill_switch_revokes_and_purges_unpaid_expired_trials_only(self) -> None:
        # 1. Trial vencido hace 30h (sin pago) -> DEBE revocarse y purgarse
        expired_owner, expired_rest = _create_tenant(
            "ks_expired@simbionte.test",
            sub_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_delta=-datetime.timedelta(hours=30),
            has_paid=False,
            tax_id="B90000001",
        )
        inv_processed = Invoice.objects.create(
            restaurant=expired_rest,
            supplier="Proveedor Inmutable",
            status=Invoice.Status.PROCESSED,
            total_amount=Decimal("120.00"),
        )
        gc_conn = BankConnection.objects.create(
            restaurant=expired_rest,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_id="CAIXABANK_CAIXESBB",
            institution_name="CaixaBank",
            external_connection_id="req-expired",
            account_ids=["acc-exp-1"],
            oauth_reference="oauth-exp-ref",
            cursor="cursor-exp-1",
            encrypted_access_token=b"enc-gc-secret",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        n43_conn = BankConnection.objects.create(
            restaurant=expired_rest,
            provider=BankConnection.Provider.NORMA43,
            institution_id="NORMA43",
            institution_name="Norma 43",
            account_ids=["acc-n43-1"],
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        BankTransaction.objects.create(
            connection=gc_conn,
            plaid_transaction_id="tx-exp-1",
            date=timezone.localdate(),
            amount=Decimal("-120.00"),
            name="Cargo Makro",
            invoice_match=inv_processed,
        )
        BankTransaction.objects.create(
            connection=n43_conn,
            plaid_transaction_id="tx-exp-2",
            date=timezone.localdate(),
            amount=Decimal("200.00"),
            name="Ingreso TPV",
        )

        # 2. Trial cancelado (sin pago) con error de red en adaptador -> NO aborta, marca local y purga
        _cancelled_owner, cancelled_rest = _create_tenant(
            "ks_cancelled@simbionte.test",
            is_pro=False,
            plan="FREE",
            sub_status=CustomUser.SubscriptionStatus.CANCELLED,
            trial_delta=None,
            has_paid=False,
            tax_id="B90000002",
        )
        plaid_conn = BankConnection.objects.create(
            restaurant=cancelled_rest,
            provider=BankConnection.Provider.PLAID,
            institution_id="plaid_es",
            institution_name="Banco Plaid",
            external_connection_id="item-cancel",
            account_ids=["acc-plaid-1"],
            oauth_reference="oauth-plaid-ref",
            cursor="cursor-plaid-1",
            encrypted_access_token=b"enc-plaid-secret",
            status=BankConnection.Status.PENDING,
            is_active=True,
        )
        BankTransaction.objects.create(
            connection=plaid_conn,
            plaid_transaction_id="tx-canc-1",
            date=timezone.localdate(),
            amount=Decimal("-50.00"),
            name="Cargo cancelado",
        )

        # 3. Antiguo cliente de pago (has_paid_subscription=True) cancelado -> INTACTO
        _former_paid_owner, former_paid_rest = _create_tenant(
            "ks_former_paid@simbionte.test",
            is_pro=False,
            plan="FREE",
            sub_status=CustomUser.SubscriptionStatus.CANCELLED,
            trial_delta=None,
            has_paid=True,
            tax_id="B90000003",
        )
        former_paid_conn = BankConnection.objects.create(
            restaurant=former_paid_rest,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_id="BBVA_BBVAESMM",
            institution_name="BBVA",
            external_connection_id="req-paid",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        BankTransaction.objects.create(
            connection=former_paid_conn,
            plaid_transaction_id="tx-paid-1",
            date=timezone.localdate(),
            amount=Decimal("-99.00"),
            name="Cargo protegido GDPR cliente pago",
        )

        # 4. Trial aún dentro de periodo de gracia (<24h vencido) -> INTACTO
        grace_owner, grace_rest = _create_tenant(
            "ks_grace@simbionte.test",
            sub_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_delta=-datetime.timedelta(hours=10),
            has_paid=False,
            tax_id="B90000004",
        )
        grace_conn = BankConnection.objects.create(
            restaurant=grace_rest,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_id="SANTANDER",
            institution_name="Santander",
            external_connection_id="req-grace",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        BankTransaction.objects.create(
            connection=grace_conn,
            plaid_transaction_id="tx-grace-1",
            date=timezone.localdate(),
            amount=Decimal("-20.00"),
            name="Cargo en gracia 24h",
        )

        fake_gc = _FakeGoCardlessServer()
        failing_plaid_adapter = MagicMock()
        failing_plaid_adapter.revoke_connection.side_effect = BankingError("Plaid timeout")

        def _adapter_factory(provider: str) -> Any:
            if provider == BankConnection.Provider.GOCARDLESS:
                return GoCardlessAdapter()
            return failing_plaid_adapter

        with (
            patch("finance.tasks.get_bank_adapter", side_effect=_adapter_factory),
            patch("finance.services.banking.gocardless_adapter.requests.request", side_effect=fake_gc),
        ):
            summary = cast(Callable[[], dict[str, int]], revoke_expired_or_cancelled_trials_task)()

        self.assertEqual(summary["users_processed"], 2)
        self.assertEqual(summary["connections_revoked"], 3)
        self.assertEqual(summary["transactions_purged"], 3)
        self.assertEqual(summary["errors"], 1)

        # Expirado degradado + conexiones revocadas + BankTransactions purgadas + Invoice intacta
        expired_owner.refresh_from_db()
        expired_rest.refresh_from_db()
        self.assertFalse(expired_owner.is_pro)
        self.assertEqual(expired_owner.subscription_plan, "FREE")
        self.assertEqual(expired_owner.subscription_status, CustomUser.SubscriptionStatus.EXPIRED)
        self.assertFalse(expired_rest.is_pro)

        gc_conn.refresh_from_db()
        n43_conn.refresh_from_db()
        self.assertFalse(gc_conn.is_active)
        self.assertEqual(gc_conn.status, BankConnection.Status.DISCONNECTED)
        self.assertIsNone(gc_conn.encrypted_access_token)
        self.assertEqual(gc_conn.account_ids, [])
        self.assertIsNone(gc_conn.oauth_reference)
        self.assertIsNone(gc_conn.cursor)
        self.assertFalse(n43_conn.is_active)
        self.assertEqual(n43_conn.status, BankConnection.Status.DISCONNECTED)
        self.assertEqual(n43_conn.account_ids, [])
        self.assertEqual(BankTransaction.objects.filter(connection__restaurant=expired_rest).count(), 0)
        self.assertTrue(Invoice.objects.filter(pk=inv_processed.pk).exists())

        # Cancelado con error remoto queda localmente desactivado, limpiado y purgado
        plaid_conn.refresh_from_db()
        self.assertFalse(plaid_conn.is_active)
        self.assertEqual(plaid_conn.status, BankConnection.Status.DISCONNECTED)
        self.assertIsNone(plaid_conn.encrypted_access_token)
        self.assertEqual(plaid_conn.account_ids, [])
        self.assertIsNone(plaid_conn.oauth_reference)
        self.assertIsNone(plaid_conn.cursor)
        self.assertEqual(BankTransaction.objects.filter(connection__restaurant=cancelled_rest).count(), 0)

        # Antiguo cliente pago y trial en gracia <24h permanecen intactos
        former_paid_conn.refresh_from_db()
        self.assertTrue(former_paid_conn.is_active)
        self.assertEqual(BankTransaction.objects.filter(connection__restaurant=former_paid_rest).count(), 1)

        grace_owner.refresh_from_db()
        self.assertEqual(grace_owner.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertEqual(BankTransaction.objects.filter(connection__restaurant=grace_rest).count(), 1)

    def test_celery_beat_schedule_runs_trial_kill_switch_at_02_30_before_03_00_sync(self) -> None:
        beat = settings.CELERY_BEAT_SCHEDULE
        self.assertIn("revoke-expired-or-cancelled-trials", beat)
        entry = beat["revoke-expired-or-cancelled-trials"]
        self.assertEqual(entry["task"], "finance.tasks.revoke_expired_or_cancelled_trials_task")
        sched = entry["schedule"]
        self.assertEqual(sched._orig_hour, "2")
        self.assertEqual(sched._orig_minute, "30")
        self.assertIn("sync-all-active-bank-connections", beat)

    def test_kill_switch_counts_false_revoke_and_survives_unexpected_user_exception(self) -> None:
        _u1, r1 = _create_tenant(
            "ks_false_return@simbionte.test",
            is_pro=False,
            plan="FREE",
            sub_status=CustomUser.SubscriptionStatus.CANCELLED,
            trial_delta=None,
            has_paid=False,
            tax_id="B91000001",
        )
        conn1 = BankConnection.objects.create(
            restaurant=r1,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_id="BBVA_BBVAESMM",
            institution_name="BBVA",
            external_connection_id="req-false-1",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        _u2, r2 = _create_tenant(
            "ks_after_boom@simbionte.test",
            is_pro=False,
            plan="FREE",
            sub_status=CustomUser.SubscriptionStatus.EXPIRED,
            trial_delta=None,
            has_paid=False,
            tax_id="B91000002",
        )
        conn2 = BankConnection.objects.create(
            restaurant=r2,
            provider=BankConnection.Provider.NORMA43,
            institution_id="NORMA43",
            institution_name="Norma 43",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        BankTransaction.objects.create(
            connection=conn2,
            plaid_transaction_id="tx-after-boom",
            date=timezone.localdate(),
            amount=Decimal("-15.00"),
            name="Tx sobreviviente lote",
        )

        adapter_returning_false = MagicMock()
        adapter_returning_false.revoke_connection.return_value = False

        # Primera llamada a get_bank_adapter devuelve False; forzamos también error inesperado en tx purge de r1
        original_filter = BankTransaction.objects.filter
        call_state = {"raised": False}

        def _flaky_tx_filter(*args: Any, **kwargs: Any) -> Any:
            if not call_state["raised"] and kwargs.get("connection__restaurant") == r1:
                call_state["raised"] = True
                raise RuntimeError("Simulated DB glitch on r1")
            return original_filter(*args, **kwargs)

        with (
            patch("finance.tasks.get_bank_adapter", return_value=adapter_returning_false),
            patch("finance.tasks.BankTransaction.objects.filter", side_effect=_flaky_tx_filter),
        ):
            summary = cast(Callable[[], dict[str, int]], revoke_expired_or_cancelled_trials_task)()

        self.assertEqual(summary["users_processed"], 2)
        self.assertEqual(summary["connections_revoked"], 2)
        self.assertEqual(summary["transactions_purged"], 1)
        # 1 por remote_ok=False en conn1 + 1 por RuntimeError inesperado en r1
        self.assertEqual(summary["errors"], 2)
        conn2.refresh_from_db()
        self.assertFalse(conn2.is_active)
        self.assertEqual(conn2.status, BankConnection.Status.DISCONNECTED)
        self.assertEqual(conn1.restaurant_id, r1.id)

    def test_migration_0009_backfill_protects_sprint1_paid_clients_from_trial_locks_and_purge(self) -> None:
        migration_mod = importlib.import_module("users.migrations.0009_customuser_has_paid_subscription")
        sprint1_owner, sprint1_rest = _create_tenant(
            "sprint1_legacy@simbionte.test",
            is_pro=True,
            plan="PRO",
            sub_status=CustomUser.SubscriptionStatus.FREE,
            trial_delta=None,
            has_paid=False,
            tax_id="B92000001",
        )
        trial_owner, _ = _create_tenant(
            "new_trial_0009@simbionte.test",
            is_pro=True,
            plan="PRO",
            sub_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_delta=datetime.timedelta(days=4),
            has_paid=False,
            tax_id="B92000002",
        )
        admin_user = CustomUser.objects.create_user(
            email="admin_0009@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
            is_pro=True,
            subscription_status=CustomUser.SubscriptionStatus.FREE,
            has_paid_subscription=False,
        )

        migration_mod.backfill_paid_subscriptions(django_apps, None)

        sprint1_owner.refresh_from_db()
        trial_owner.refresh_from_db()
        admin_user.refresh_from_db()

        self.assertTrue(sprint1_owner.has_paid_subscription)
        self.assertEqual(sprint1_owner.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)
        self.assertFalse(trial_owner.has_paid_subscription)
        self.assertEqual(trial_owner.subscription_status, CustomUser.SubscriptionStatus.ON_TRIAL)
        self.assertTrue(admin_user.has_paid_subscription)
        self.assertEqual(admin_user.subscription_status, CustomUser.SubscriptionStatus.FREE)

        # No queda bloqueado en IsActivePaidPlan
        perm = IsActivePaidPlan()
        req = APIRequestFactory().get("/api/v1/finance/invoices/export/")
        req.user = sprint1_owner
        self.assertTrue(perm.has_permission(req, MagicMock()))

        # Si cancela después, el Kill-Switch NO purga sus datos bancarios
        sprint1_owner.subscription_status = CustomUser.SubscriptionStatus.CANCELLED
        sprint1_owner.is_pro = False
        sprint1_owner.save(update_fields=["subscription_status", "is_pro"])
        conn = BankConnection.objects.create(
            restaurant=sprint1_rest,
            provider=BankConnection.Provider.GOCARDLESS,
            institution_id="BBVA_BBVAESMM",
            institution_name="BBVA",
            external_connection_id="req-sprint1",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        BankTransaction.objects.create(
            connection=conn,
            plaid_transaction_id="tx-sprint1",
            date=timezone.localdate(),
            amount=Decimal("-88.00"),
            name="Cargo Sprint 1",
        )

        summary = cast(Callable[[], dict[str, int]], revoke_expired_or_cancelled_trials_task)()
        self.assertEqual(summary["transactions_purged"], 0)
        self.assertEqual(BankTransaction.objects.filter(connection=conn).count(), 1)

    def test_admin_restaurant_partial_update_syncs_subscription_status_and_paid_flag(self) -> None:
        admin = CustomUser.objects.create_user(
            email="admin_panel_sync@simbionte.test",
            password="StrongPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
            is_pro=True,
        )
        target_owner, target_rest = _create_tenant(
            "manual_admin_target@simbionte.test",
            is_pro=True,
            plan="PRO",
            sub_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_delta=datetime.timedelta(days=5),
            has_paid=False,
            tax_id="B93000001",
        )

        self.client.force_authenticate(user=admin)
        url = f"/api/v1/auth/admin/users/{target_rest.id}/"

        # Activar manualmente desde panel admin -> ACTIVE, trial_ends_at=None, has_paid_subscription=True
        res_act = self.client.patch(
            url,
            {"status": "ACTIVE", "subscription_plan": "PRO"},
            format="json",
        )
        self.assertEqual(res_act.status_code, status.HTTP_200_OK)
        target_owner.refresh_from_db()
        target_rest.refresh_from_db()
        self.assertTrue(target_owner.is_pro)
        self.assertTrue(target_rest.is_pro)
        self.assertEqual(target_owner.subscription_plan, "PRO")
        self.assertEqual(target_owner.subscription_status, CustomUser.SubscriptionStatus.ACTIVE)
        self.assertIsNone(target_owner.trial_ends_at)
        self.assertTrue(target_owner.has_paid_subscription)

        # Cancelar manualmente desde panel admin -> CANCELLED, trial_ends_at=None
        target_owner.trial_ends_at = timezone.now() + datetime.timedelta(days=2)
        target_owner.save(update_fields=["trial_ends_at"])
        res_canc = self.client.patch(
            url,
            {"status": "CANCELED", "subscription_plan": "FREE"},
            format="json",
        )
        self.assertEqual(res_canc.status_code, status.HTTP_200_OK)
        target_owner.refresh_from_db()
        target_rest.refresh_from_db()
        self.assertFalse(target_owner.is_pro)
        self.assertFalse(target_rest.is_pro)
        self.assertEqual(target_owner.subscription_plan, "FREE")
        self.assertEqual(target_owner.subscription_status, CustomUser.SubscriptionStatus.CANCELLED)
        self.assertIsNone(target_owner.trial_ends_at)

    def test_kill_switch_skips_already_purged_users_and_revalidates_has_paid_under_lock(self) -> None:
        # 1) Usuario ya purgado (CANCELLED, sin conexiones activas/pendientes y sin txs) no se reprocesa
        _purged_owner, purged_rest = _create_tenant(
            "ks_already_purged@simbionte.test",
            is_pro=False,
            plan="FREE",
            sub_status=CustomUser.SubscriptionStatus.CANCELLED,
            trial_delta=None,
            has_paid=False,
            tax_id="B94000001",
        )
        BankConnection.objects.create(
            restaurant=purged_rest,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_done",
            institution_name="Banco Ya Purgado",
            status=BankConnection.Status.DISCONNECTED,
            is_active=False,
        )

        # 2) Usuario cuyo pago entra concurrentemente justo antes de adquirir el bloqueo en la tarea
        race_owner, race_rest = _create_tenant(
            "ks_race_paid@simbionte.test",
            is_pro=True,
            plan="PRO",
            sub_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_delta=-datetime.timedelta(hours=30),
            has_paid=False,
            tax_id="B94000002",
        )
        race_conn = BankConnection.objects.create(
            restaurant=race_rest,
            provider=BankConnection.Provider.NORMA43,
            institution_id="NORMA43",
            institution_name="Norma 43 Race",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        BankTransaction.objects.create(
            connection=race_conn,
            plaid_transaction_id="tx-race-protected",
            date=timezone.localdate(),
            amount=Decimal("-45.00"),
            name="Tx protegida por pago concurrente",
        )

        orig_select_for_update = CustomUser.objects.select_for_update

        def _simulate_concurrent_payment(*args: Any, **kwargs: Any) -> Any:
            CustomUser.objects.filter(pk=race_owner.pk).update(
                has_paid_subscription=True,
                subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
            )
            return orig_select_for_update(*args, **kwargs)

        with patch("finance.tasks.CustomUser.objects.select_for_update", side_effect=_simulate_concurrent_payment):
            summary = cast(Callable[[], dict[str, int]], revoke_expired_or_cancelled_trials_task)()

        self.assertEqual(summary["users_processed"], 0)
        self.assertEqual(summary["connections_revoked"], 0)
        self.assertEqual(summary["transactions_purged"], 0)
        race_conn.refresh_from_db()
        self.assertTrue(race_conn.is_active)
        self.assertEqual(BankTransaction.objects.filter(connection=race_conn).count(), 1)
