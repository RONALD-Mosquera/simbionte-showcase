# ruff: noqa: S105, S106
"""
Tests TDD — Sprint 1 · Fase 1.3 (Open Banking España):
  [S1-F3-01] contrato/factoría · [S1-F3-02] normalizador ES · [S1-F3-03] GoCardless
  [S1-F3-04] Plaid + soft-delete · [S1-F3-05] Norma 43 · [S1-F3-06] endpoints/IDOR/Celery Beat
Ninguna prueba contacta con APIs reales de GoCardless ni Plaid.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable
from decimal import Decimal
from typing import Any, cast
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.settings import api_settings
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from finance.models import BankConnection, BankTransaction, Invoice
from finance.services.banking.base import (
    BankingError,
    BankingProviderError,
    BankProviderAdapter,
    BankSyncRateLimitError,
    NormalizedTransactionDTO,
    UnsupportedProviderError,
)
from finance.services.banking.factory import get_bank_adapter
from finance.services.banking.gocardless_adapter import GoCardlessAdapter
from finance.services.banking.norma43_parser import (
    Norma43Parser,
    Norma43ValidationError,
    import_norma43_file,
)
from finance.services.banking.normalizer_es import SpanishBankTransactionNormalizer
from finance.services.banking.plaid_adapter import PlaidAdapter
from finance.services.plaid_service import (
    _create_or_update_transaction,
    sync_transactions_for_connection,
)
from finance.tasks import sync_all_active_bank_connections_task
from finance.views_banking import SyncTransactionsView, _client_ip
from users.models import CustomUser, Restaurant

GC_BASE = "https://bankaccountdata.gocardless.com/api/v2"
GC_SETTINGS = {"GOCARDLESS_SECRET_ID": "test-id", "GOCARDLESS_SECRET_KEY": "test-key"}


def _make_owner(email: str, *, pro: bool = True) -> tuple[CustomUser, Restaurant]:
    owner = CustomUser.objects.create_user(
        email=email,
        password="StrongPassword123!",
        role=CustomUser.Role.OWNER,
        is_pro=pro,
        subscription_plan="PRO" if pro else "FREE",
    )
    restaurant = Restaurant.objects.create(name=f"Resto {email}", owner=owner, is_pro=pro)
    return owner, restaurant


def _make_gc_connection(
    restaurant: Restaurant, **overrides: Any
) -> BankConnection:
    fields: dict[str, Any] = {
        "restaurant": restaurant,
        "provider": BankConnection.Provider.GOCARDLESS,
        "institution_id": "CAIXABANK_CAIXESBB",
        "institution_name": "CaixaBank",
        "external_connection_id": "req-1",
        "agreement_id": "agr-1",
        "account_ids": ["acc-1"],
        "status": BankConnection.Status.LINKED,
    }
    fields.update(overrides)
    return BankConnection.objects.create(**fields)


class FakeResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class FakeGoCardless:
    """Router HTTP en memoria para la API Bank Account Data v2."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.booked: list[dict[str, Any]] = []
        self.requisition_status = "LN"
        self.delete_status = 200

    def count(self, method: str, suffix: str) -> int:
        return sum(1 for m, u, _ in self.calls if m == method and u.endswith(suffix))

    def __call__(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        path = url.removeprefix(GC_BASE)
        if method == "POST" and path == "/token/new/":
            return FakeResponse(200, {"access": "jwt-abc", "access_expires": 86400})
        if method == "GET" and path.startswith("/institutions/?") or path == "/institutions/":
            return FakeResponse(
                200,
                [{"id": "CAIXABANK_CAIXESBB", "name": "CaixaBank", "bic": "CAIXESBB", "logo": "x.png"}],
            )
        if method == "GET" and path.startswith("/institutions/"):
            return FakeResponse(200, {"id": "CAIXABANK_CAIXESBB", "name": "CaixaBank"})
        if method == "POST" and path == "/agreements/enduser/":
            return FakeResponse(201, {"id": "agr-1"})
        if method == "POST" and path == "/requisitions/":
            return FakeResponse(201, {"id": "req-1", "link": "https://ob.gocardless.com/psd2/start/req-1"})
        if method == "GET" and path == "/requisitions/req-1/":
            return FakeResponse(200, {"id": "req-1", "status": self.requisition_status, "accounts": ["acc-1"]})
        if method == "DELETE" and path == "/requisitions/req-1/":
            return FakeResponse(self.delete_status, {"summary": "ok"})
        if method == "GET" and path == "/accounts/acc-1/transactions/":
            return FakeResponse(200, {"transactions": {"booked": self.booked, "pending": []}})
        return FakeResponse(404, {"detail": "not found"})


def _patch_http(fake: Callable[..., FakeResponse]) -> Any:
    return patch("finance.services.banking.gocardless_adapter.requests.request", side_effect=fake)


# ===========================================================================
# [S1-F3-01] Contrato, DTOs y factoría
# ===========================================================================


class ContractAndFactoryTests(TestCase):
    def test_dto_rejects_float_and_exposes_sign_contract(self) -> None:
        with self.assertRaises(TypeError):
            NormalizedTransactionDTO(
                external_id="a", booking_date=datetime.date(2024, 1, 1), amount=10.5  # type: ignore[arg-type]
            )
        expense = NormalizedTransactionDTO("a", datetime.date(2024, 1, 1), Decimal("-10.00"))
        income = NormalizedTransactionDTO("b", datetime.date(2024, 1, 1), Decimal("10.00"))
        self.assertTrue(expense.is_expense and not expense.is_income)
        self.assertTrue(income.is_income and not income.is_expense)

    def test_factory_default_is_plaid_and_supports_gocardless(self) -> None:
        self.assertIsInstance(get_bank_adapter(), PlaidAdapter)
        self.assertIsInstance(get_bank_adapter("gocardless"), GoCardlessAdapter)
        with override_settings(BANKING_DEFAULT_PROVIDER="GOCARDLESS"):
            self.assertIsInstance(get_bank_adapter(), GoCardlessAdapter)

    def test_factory_rejects_norma43_and_unknown(self) -> None:
        with self.assertRaises(UnsupportedProviderError) as ctx:
            get_bank_adapter("NORMA43")
        self.assertIn("NORMA43", str(ctx.exception))
        with self.assertRaises(UnsupportedProviderError):
            get_bank_adapter("FOO")

    def test_adapters_satisfy_protocol(self) -> None:
        self.assertIsInstance(GoCardlessAdapter(), BankProviderAdapter)
        self.assertIsInstance(PlaidAdapter(), BankProviderAdapter)


# ===========================================================================
# [S1-F3-02] Normalizador ES
# ===========================================================================


class SpanishNormalizerTests(TestCase):
    def setUp(self) -> None:
        self.normalizer = SpanishBankTransactionNormalizer()

    def test_caixabank_array_is_unified_and_prefix_cleaned(self) -> None:
        raw = {
            "creditorName": "COMPRA TARJ. MAKRO AUTOSERVICIO MAYORISTA SA",
            "remittanceInformationUnstructuredArray": ["COMPRA TARJ. 5489XXXX1234", "MAKRO MADRID", "04-03-2024"],
        }
        result = self.normalizer.normalize(raw, Decimal("-45.30"))
        self.assertTrue(result.description.startswith("MAKRO AUTOSERVICIO MAYORISTA SA"))
        self.assertNotIn("COMPRA TARJ.", result.description.split(" | ")[0])
        self.assertEqual(result.counterparty, "MAKRO AUTOSERVICIO MAYORISTA SA")
        self.assertIn("MAKRO MADRID", result.raw_remittance_info)
        self.assertIn("04-03-2024", result.raw_remittance_info)

    def test_bbva_recibo_sepa_prefix(self) -> None:
        raw = {
            "creditorName": "RECIBO SEPA DE ENDESA ENERGIA SA",
            "remittanceInformationUnstructured": "RECIBO SEPA DE ENDESA ENERGIA SA FACT 2024/03",
        }
        result = self.normalizer.normalize(raw, Decimal("-310.12"))
        self.assertEqual(result.counterparty, "ENDESA ENERGIA SA")
        self.assertEqual(result.raw_remittance_info, "RECIBO SEPA DE ENDESA ENERGIA SA FACT 2024/03")

    def test_adeudo_prefix(self) -> None:
        result = self.normalizer.normalize({"creditorName": "ADEUDO DE VODAFONE ESPANA"}, Decimal("-60"))
        self.assertEqual(result.counterparty, "VODAFONE ESPANA")

    def test_sabadell_redsys_settlement_is_tagged(self) -> None:
        raw = {
            "debtorName": "REDSYS SERVICIOS DE PROCESAMIENTO",
            "remittanceInformationUnstructuredArray": ["ABONO LIQUIDACION TPV", "COMERCIO 0123456"],
        }
        result = self.normalizer.normalize(raw, Decimal("1250.00"))
        self.assertEqual(result.tags, ("POS_SETTLEMENT", "REDSYS"))

    def test_other_acquirers_are_tagged(self) -> None:
        for label in ("COMERCIA GLOBAL PAYMENTS", "GETNET SPAIN SL", "LIQUIDACION TPV 0045"):
            result = self.normalizer.normalize({"remittanceInformationUnstructured": label}, Decimal("300"))
            self.assertEqual(result.tags, ("POS_SETTLEMENT", "REDSYS"), label)

    def test_redsys_fee_charge_is_not_a_settlement(self) -> None:
        result = self.normalizer.normalize({"creditorName": "REDSYS COMISION TPV"}, Decimal("-12.00"))
        self.assertNotIn("POS_SETTLEMENT", result.tags)

    def test_ruralvia_tgss_and_aeat_and_payroll(self) -> None:
        tgss = self.normalizer.normalize(
            {"remittanceInformationUnstructured": "TGSS COTIZACION CCC 28123456789"}, Decimal("-1840.22")
        )
        self.assertIn("TGSS", tgss.tags)
        aeat = self.normalizer.normalize(
            {"remittanceInformationUnstructuredArray": ["AEAT", "MODELO 303 4T 2023"]}, Decimal("-2100.00")
        )
        self.assertIn("AEAT", aeat.tags)
        self.assertIn("MODELO_303", aeat.tags)
        for model in ("111", "115", "200"):
            res = self.normalizer.normalize({"remittanceInformationUnstructured": f"AEAT MODELO {model}"}, Decimal("-5"))
            self.assertIn(f"MODELO_{model}", res.tags)
        payroll = self.normalizer.normalize({"remittanceInformationUnstructured": "NOMINA MARZO"}, Decimal("-1200"))
        self.assertIn("NOMINA", payroll.tags)

    def test_plain_transaction_has_no_tags(self) -> None:
        result = self.normalizer.normalize({"creditorName": "PANADERIA PEPE"}, Decimal("-8.50"))
        self.assertEqual(result.tags, ())


# ===========================================================================
# [S1-F3-03] GoCardlessAdapter
# ===========================================================================


@override_settings(**GC_SETTINGS)
class GoCardlessAdapterTests(TestCase):
    owner: CustomUser
    restaurant: Restaurant

    def setUp(self) -> None:
        cache.clear()
        self.owner, self.restaurant = _make_owner("gc_owner@simbionte.net")

    def test_full_requisition_flow(self) -> None:
        fake = FakeGoCardless()
        adapter = GoCardlessAdapter()
        with _patch_http(fake):
            session = adapter.create_link_session(
                self.restaurant, "CAIXABANK_CAIXESBB", "https://app.simbionte.net/finance/callback"
            )
        self.assertEqual(session.link, "https://ob.gocardless.com/psd2/start/req-1")
        conn = BankConnection.objects.get(id=session.connection_id)
        self.assertEqual(conn.provider, "GOCARDLESS")
        self.assertEqual(conn.status, "PENDING")
        self.assertEqual(conn.agreement_id, "agr-1")
        self.assertEqual(conn.external_connection_id, "req-1")
        self.assertIsNotNone(conn.oauth_reference)
        self.assertGreaterEqual(len(conn.oauth_reference or ""), 40)
        self.assertEqual(session.reference, conn.oauth_reference)
        assert conn.expires_at is not None
        self.assertGreater(conn.expires_at, timezone.now() + datetime.timedelta(days=179))

        agreement_body = next(k for m, u, k in fake.calls if u.endswith("/agreements/enduser/"))["json"]
        self.assertEqual(agreement_body["access_valid_for_days"], 180)
        self.assertEqual(agreement_body["max_historical_days"], 180)
        requisition_body = next(k for m, u, k in fake.calls if u.endswith("/requisitions/") and m == "POST")["json"]
        self.assertEqual(requisition_body["reference"], conn.oauth_reference)
        self.assertEqual(requisition_body["redirect"], "https://app.simbionte.net/finance/callback")
        self.assertEqual(requisition_body["agreement"], "agr-1")

        with _patch_http(fake):
            done = adapter.complete_link_session(conn, {"ref": conn.oauth_reference})
        self.assertEqual(done.status, "LINKED")
        self.assertTrue(done.is_active)
        self.assertEqual(done.account_ids, ["acc-1"])

    def test_missing_credentials_fail_closed(self) -> None:
        with override_settings(GOCARDLESS_SECRET_ID="", GOCARDLESS_SECRET_KEY=""):
            with self.assertRaises(BankingError):
                GoCardlessAdapter().list_institutions("ES")

    def test_jwt_is_cached_between_calls(self) -> None:
        fake = FakeGoCardless()
        adapter = GoCardlessAdapter()
        with _patch_http(fake):
            adapter.list_institutions("ES")
            adapter.list_institutions("ES")
        self.assertEqual(fake.count("POST", "/token/new/"), 1)
        first_auth = next(k for m, u, k in fake.calls if "/institutions/" in u)["headers"]["Authorization"]
        self.assertEqual(first_auth, "Bearer jwt-abc")

    def test_list_institutions_returns_dtos(self) -> None:
        with _patch_http(FakeGoCardless()):
            items = GoCardlessAdapter().list_institutions("ES")
        self.assertEqual(items[0].id, "CAIXABANK_CAIXESBB")
        self.assertEqual(items[0].bic, "CAIXESBB")

    def _booked(self) -> list[dict[str, Any]]:
        return [
            {
                "transactionId": "t-expense",
                "bookingDate": "2024-03-04",
                "transactionAmount": {"amount": "-45.30", "currency": "EUR"},
                "creditorName": "MAKRO",
                "remittanceInformationUnstructured": "COMPRA TARJ. MAKRO MADRID",
            },
            {
                "transactionId": "t-income",
                "bookingDate": "2024-03-05",
                "transactionAmount": {"amount": "1250.00", "currency": "EUR"},
                "debtorName": "REDSYS",
                "remittanceInformationUnstructuredArray": ["ABONO LIQUIDACION TPV"],
            },
        ]

    def test_sync_respects_canonical_sign_and_is_idempotent(self) -> None:
        conn = _make_gc_connection(self.restaurant)
        fake = FakeGoCardless()
        fake.booked = self._booked()
        adapter = GoCardlessAdapter()
        with _patch_http(fake):
            first = adapter.sync_transactions(conn, psu_ip="203.0.113.7")
            second = adapter.sync_transactions(conn, psu_ip="203.0.113.7")
        self.assertEqual(first.added, 2)
        self.assertEqual(second.added, 0)
        self.assertEqual(BankTransaction.objects.filter(connection=conn).count(), 2)
        expense = BankTransaction.objects.get(connection=conn, plaid_transaction_id="t-expense")
        income = BankTransaction.objects.get(connection=conn, plaid_transaction_id="t-income")
        self.assertEqual(expense.amount, Decimal("-45.30"))
        self.assertEqual(income.amount, Decimal("1250.00"))
        self.assertEqual(expense.raw_remittance_info, "COMPRA TARJ. MAKRO MADRID")
        self.assertEqual(income.category, ["POS_SETTLEMENT", "REDSYS"])
        header_calls = [k for m, u, k in fake.calls if u.endswith("/transactions/")]
        self.assertTrue(all(k["headers"].get("Psu-Ip-Address") == "203.0.113.7" for k in header_calls))

    def test_background_sync_has_no_psu_header_and_fifth_is_rejected(self) -> None:
        conn = _make_gc_connection(self.restaurant)
        fake = FakeGoCardless()
        adapter = GoCardlessAdapter()
        with _patch_http(fake):
            for _ in range(4):
                adapter.sync_transactions(conn)
            with self.assertRaises(BankSyncRateLimitError):
                adapter.sync_transactions(conn)
        calls = [k for m, u, k in fake.calls if u.endswith("/transactions/")]
        self.assertEqual(len(calls), 4)
        self.assertNotIn("Psu-Ip-Address", calls[0]["headers"])
        conn.refresh_from_db()
        self.assertEqual(conn.daily_sync_count, 4)

    def test_counter_resets_when_day_changes_and_psu_sync_is_not_counted(self) -> None:
        yesterday = timezone.localdate() - datetime.timedelta(days=1)
        conn = _make_gc_connection(self.restaurant, daily_sync_count=4, daily_sync_date=yesterday)
        adapter = GoCardlessAdapter()
        with _patch_http(FakeGoCardless()):
            adapter.sync_transactions(conn)
        conn.refresh_from_db()
        self.assertEqual(conn.daily_sync_count, 1)
        self.assertEqual(conn.daily_sync_date, timezone.localdate())
        conn.daily_sync_count = 4
        conn.save(update_fields=["daily_sync_count"])
        with _patch_http(FakeGoCardless()):
            adapter.sync_transactions(conn, psu_ip="198.51.100.1")  # usuario en sesión: sin tope
        conn.refresh_from_db()
        self.assertEqual(conn.daily_sync_count, 4)

    def test_revoke_connection_deletes_requisition_and_marks_local(self) -> None:
        conn = _make_gc_connection(self.restaurant, oauth_reference="ref-x")
        fake = FakeGoCardless()
        with _patch_http(fake):
            self.assertTrue(GoCardlessAdapter().revoke_connection(conn))
        self.assertEqual(fake.count("DELETE", "/requisitions/req-1/"), 1)
        conn.refresh_from_db()
        self.assertEqual(conn.status, "DISCONNECTED")
        self.assertFalse(conn.is_active)
        self.assertIsNone(conn.oauth_reference)

    def test_revoke_is_robust_to_http_errors(self) -> None:
        conn = _make_gc_connection(self.restaurant)
        fake = FakeGoCardless()
        fake.delete_status = 500
        with _patch_http(fake):
            self.assertFalse(GoCardlessAdapter().revoke_connection(conn))
        conn.refresh_from_db()
        self.assertEqual(conn.status, "DISCONNECTED")  # Kill-Switch local siempre efectivo
        self.assertFalse(conn.is_active)

        conn2 = _make_gc_connection(self.restaurant, external_connection_id="req-gone")
        with _patch_http(FakeGoCardless()):  # 404 remoto = ya revocada
            self.assertTrue(GoCardlessAdapter().revoke_connection(conn2))

    def test_revoke_survives_network_exception(self) -> None:
        import requests

        conn = _make_gc_connection(self.restaurant)
        with patch(
            "finance.services.banking.gocardless_adapter.requests.request",
            side_effect=requests.ConnectionError("boom"),
        ):
            self.assertFalse(GoCardlessAdapter().revoke_connection(conn))
        conn.refresh_from_db()
        self.assertFalse(conn.is_active)

    def test_sync_empty_or_whitespace_psu_ip_consumes_background_slot(self) -> None:
        conn = _make_gc_connection(self.restaurant)
        fake = FakeGoCardless()
        adapter = GoCardlessAdapter()
        with _patch_http(fake):
            adapter.sync_transactions(conn, psu_ip="")
            adapter.sync_transactions(conn, psu_ip="   ")
            adapter.sync_transactions(conn, psu_ip="")
            adapter.sync_transactions(conn, psu_ip="   ")
            with self.assertRaises(BankSyncRateLimitError):
                adapter.sync_transactions(conn, psu_ip="")
        calls = [k for m, u, k in fake.calls if u.endswith("/transactions/")]
        self.assertEqual(len(calls), 4)
        self.assertTrue(all("Psu-Ip-Address" not in c["headers"] for c in calls))

    def test_sync_invalid_psu_ip_and_inactive_connection_fail_closed(self) -> None:
        conn = _make_gc_connection(self.restaurant)
        adapter = GoCardlessAdapter()
        with _patch_http(FakeGoCardless()):
            with self.assertRaises(BankingProviderError):
                adapter.sync_transactions(conn, psu_ip="not-an-ip")

        inactive = _make_gc_connection(self.restaurant, external_connection_id="req-inactive", is_active=False)
        with _patch_http(FakeGoCardless()):
            with self.assertRaises(BankingProviderError):
                adapter.sync_transactions(inactive, psu_ip="203.0.113.7")

    def test_create_link_session_rejects_invalid_institution_id(self) -> None:
        with _patch_http(FakeGoCardless()):
            with self.assertRaises(BankingProviderError):
                GoCardlessAdapter().create_link_session(
                    self.restaurant, "../evil", "https://app.simbionte.net/finance/callback"
                )


# ===========================================================================
# [S1-F3-04] Plaid: contrato de signo, soft-delete y reactivación
# ===========================================================================


class PlaidAdapterTests(TestCase):
    restaurant: Restaurant

    def setUp(self) -> None:
        _, self.restaurant = _make_owner("plaid_owner@simbionte.net")
        self.conn = BankConnection.objects.create(
            restaurant=self.restaurant, institution_id="ins_1", institution_name="BBVA"
        )
        self.conn.access_token = "access-sandbox-1"
        self.conn.save()

    def test_plaid_sign_contract(self) -> None:
        _create_or_update_transaction(
            self.conn, {"transaction_id": "p1", "date": "2024-03-01", "amount": 25.50, "name": "Gasto"}
        )
        _create_or_update_transaction(
            self.conn, {"transaction_id": "p2", "date": "2024-03-01", "amount": -100.00, "name": "Ingreso"}
        )
        self.assertEqual(BankTransaction.objects.get(plaid_transaction_id="p1").amount, Decimal("-25.50"))
        self.assertEqual(BankTransaction.objects.get(plaid_transaction_id="p2").amount, Decimal("100.00"))

    def _sync_with(self, *, added: list[dict[str, Any]], removed: list[dict[str, Any]]) -> dict[str, Any]:
        client = MagicMock()
        client.transactions_sync.return_value = {
            "added": added,
            "modified": [],
            "removed": removed,
            "has_more": False,
            "next_cursor": "c1",
        }
        with (
            patch("finance.services.plaid_service.get_plaid_client", return_value=client),
            patch("finance.services.plaid_service.time.sleep"),
        ):
            return sync_transactions_for_connection(self.conn.id)

    def test_removed_is_soft_deleted_keeping_invoice_match_and_scoped_by_connection(self) -> None:
        invoice = Invoice.objects.create(restaurant=self.restaurant, supplier="Prov", total_amount=Decimal("10"))
        tx = BankTransaction.objects.create(
            connection=self.conn,
            plaid_transaction_id="gone",
            date=datetime.date(2024, 3, 1),
            amount=Decimal("-10"),
            name="x",
            invoice_match=invoice,
        )
        _, other_restaurant = _make_owner("plaid_other@simbionte.net")
        other_conn = BankConnection.objects.create(
            restaurant=other_restaurant, institution_id="ins_2", institution_name="Otro"
        )
        other_tx = BankTransaction.objects.create(
            connection=other_conn,
            plaid_transaction_id="gone",
            date=datetime.date(2024, 3, 1),
            amount=Decimal("-10"),
            name="y",
        )
        result = self._sync_with(added=[], removed=[{"transaction_id": "gone"}])
        self.assertEqual(result["removed"], 1)
        tx.refresh_from_db()
        other_tx.refresh_from_db()
        self.assertTrue(tx.is_removed)
        self.assertEqual(tx.invoice_match_id, invoice.id)
        self.assertFalse(other_tx.is_removed)

    def test_removed_transaction_resent_by_plaid_is_reactivated(self) -> None:
        BankTransaction.objects.create(
            connection=self.conn,
            plaid_transaction_id="back",
            date=datetime.date(2024, 3, 1),
            amount=Decimal("-10"),
            name="x",
            is_removed=True,
        )
        self._sync_with(
            added=[{"transaction_id": "back", "date": "2024-03-01", "amount": 10, "name": "x"}], removed=[]
        )
        self.assertFalse(BankTransaction.objects.get(plaid_transaction_id="back").is_removed)

    def test_adapter_sync_maps_result(self) -> None:
        with patch(
            "finance.services.banking.plaid_adapter.sync_transactions_for_connection",
            return_value={"status": "success", "added": 2, "modified": 1, "removed": 3},
        ):
            result = PlaidAdapter().sync_transactions(self.conn)
        self.assertEqual((result.added, result.modified, result.removed), (2, 1, 3))
        with patch(
            "finance.services.banking.plaid_adapter.sync_transactions_for_connection",
            return_value={"status": "error", "message": "x"},
        ):
            with self.assertRaises(BankingError):
                PlaidAdapter().sync_transactions(self.conn)


# ===========================================================================
# [S1-F3-05] Norma 43
# ===========================================================================


def n43_l11(*, sign: str = "2", cents: int = 100000, ini: str = "240101", fin: str = "240131",
            account: str = "018200011234567890", currency: str = "978") -> str:
    banco, oficina, cuenta = account[:4], account[4:8], account[8:]
    line = f"11{banco}{oficina}{cuenta}{ini}{fin}{sign}{cents:014d}{currency}3{'RESTAURANTE TEST':<26}   "
    assert len(line) == 80, len(line)
    return line


def n43_l22(*, date: str, sign: str, cents: int, ref1: str = "", ref2: str = "") -> str:
    line = f"22    0001{date}{date}01000{sign}{cents:014d}{'':<10}{ref1:<12}{ref2:<16}"
    assert len(line) == 80, len(line)
    return line


def n43_l23(c1: str, c2: str = "", code: str = "01") -> str:
    line = f"23{code}{c1:<38}{c2:<38}"
    assert len(line) == 80
    return line


def n43_l33(*, debe_n: int, debe: int, haber_n: int, haber: int, sign: str, final: int,
            account: str = "018200011234567890", currency: str = "978") -> str:
    banco, oficina, cuenta = account[:4], account[4:8], account[8:]
    line = f"33{banco}{oficina}{cuenta}{debe_n:05d}{debe:014d}{haber_n:05d}{haber:014d}{sign}{final:014d}{currency}    "
    assert len(line) == 80, len(line)
    return line


def n43_l88() -> str:
    return "88" + "9" * 18 + "000007" + " " * 54


def build_n43(*, final_cents: int = 115050, final_sign: str = "2") -> str:
    lines = [
        n43_l11(),
        n43_l22(date="240105", sign="1", cents=10000),
        n43_l23("COMPRA TARJ. MAKRO", "MADRID CENTRO"),
        n43_l23("REF 998877", code="02"),
        n43_l22(date="240110", sign="2", cents=25050),
        n43_l23("ABONO LIQUIDACION TPV", "REDSYS COMERCIOS"),
        n43_l33(debe_n=1, debe=10000, haber_n=1, haber=25050, sign=final_sign, final=final_cents),
        n43_l88(),
    ]
    return "\r\n".join(lines) + "\r\n"


class Norma43ParserTests(TestCase):
    restaurant: Restaurant

    def setUp(self) -> None:
        _, self.restaurant = _make_owner("n43_owner@simbionte.net")

    def test_parses_movements_with_signs_and_concepts(self) -> None:
        result = Norma43Parser().parse(build_n43().encode("utf-8"))
        self.assertEqual(len(result.transactions), 2)
        expense, income = result.transactions
        self.assertEqual(expense.amount, Decimal("-100.00"))
        self.assertEqual(income.amount, Decimal("250.50"))
        self.assertEqual(expense.booking_date, datetime.date(2024, 1, 5))
        self.assertIn("COMPRA TARJ. MAKRO", expense.raw_remittance_info)
        self.assertIn("MADRID CENTRO", expense.raw_remittance_info)
        self.assertIn("REF 998877", expense.raw_remittance_info)
        self.assertEqual(income.tags, ("POS_SETTLEMENT", "REDSYS"))
        self.assertEqual(len(expense.source_hash), 64)
        self.assertNotEqual(expense.source_hash, income.source_hash)

    def test_supports_iso_8859_1(self) -> None:
        text = build_n43().replace("MADRID CENTRO", "MADRID Ñandú ")
        result = Norma43Parser().parse(text.encode("iso-8859-1"))
        self.assertIn("Ñandú", result.transactions[0].raw_remittance_info)

    def test_debit_opening_balance(self) -> None:
        lines = [
            n43_l11(sign="1", cents=5000),
            n43_l22(date="240105", sign="2", cents=10000),
            n43_l33(debe_n=0, debe=0, haber_n=1, haber=10000, sign="2", final=5000),
        ]
        result = Norma43Parser().parse("\n".join(lines).encode("utf-8"))
        self.assertEqual(result.transactions[0].amount, Decimal("100.00"))

    def test_unbalanced_statement_raises_and_persists_nothing(self) -> None:
        connection = BankConnection.objects.create(
            restaurant=self.restaurant, provider="NORMA43", institution_id="norma43", institution_name="N43"
        )
        bad = build_n43(final_cents=115051)
        with self.assertRaises(Norma43ValidationError) as ctx:
            import_norma43_file(connection, bad.encode("utf-8"))
        self.assertIn("cuadr", str(ctx.exception).lower())
        self.assertEqual(BankTransaction.objects.filter(connection=connection).count(), 0)

    def test_invalid_structure_raises(self) -> None:
        for content in (b"", b"hola mundo\n", b"\x00\x01\x02" * 40, ("11" + "X" * 10).encode()):
            with self.assertRaises(Norma43ValidationError):
                Norma43Parser().parse(content)

    def test_non_eur_currency_rejected(self) -> None:
        lines = [n43_l11(currency="840"), n43_l33(debe_n=0, debe=0, haber_n=0, haber=0, sign="2", final=100000, currency="840")]
        with self.assertRaises(Norma43ValidationError):
            Norma43Parser().parse("\n".join(lines).encode())

    def test_more_than_five_complementary_records_rejected(self) -> None:
        lines = [n43_l11(), n43_l22(date="240105", sign="1", cents=100)]
        lines += [n43_l23(f"C{i}") for i in range(6)]
        lines.append(n43_l33(debe_n=1, debe=100, haber_n=0, haber=0, sign="2", final=99900))
        with self.assertRaises(Norma43ValidationError):
            Norma43Parser().parse("\n".join(lines).encode())

    def test_reimport_is_idempotent_and_overlap_safe(self) -> None:
        connection = BankConnection.objects.create(
            restaurant=self.restaurant, provider="NORMA43", institution_id="norma43", institution_name="N43"
        )
        data = build_n43().encode("utf-8")
        first = import_norma43_file(connection, data)
        second = import_norma43_file(connection, data)
        self.assertEqual((first.created, first.duplicates), (2, 0))
        self.assertEqual((second.created, second.duplicates), (0, 2))
        self.assertEqual(BankTransaction.objects.filter(connection=connection).count(), 2)

        # Extracto solapado: sólo el primer movimiento, con otro saldo inicial y cuadre propio.
        overlap = "\n".join(
            [
                n43_l11(sign="2", cents=100000),
                n43_l22(date="240105", sign="1", cents=10000),
                n43_l23("COMPRA TARJ. MAKRO", "MADRID CENTRO"),
                n43_l23("REF 998877", code="02"),
                n43_l33(debe_n=1, debe=10000, haber_n=0, haber=0, sign="2", final=90000),
            ]
        )
        third = import_norma43_file(connection, overlap.encode("utf-8"))
        self.assertEqual((third.created, third.duplicates), (0, 1))

    def test_identical_movements_in_same_file_are_kept_distinct(self) -> None:
        lines = [
            n43_l11(),
            n43_l22(date="240105", sign="1", cents=500),
            n43_l23("CAFE"),
            n43_l22(date="240105", sign="1", cents=500),
            n43_l23("CAFE"),
            n43_l33(debe_n=2, debe=1000, haber_n=0, haber=0, sign="2", final=99000),
        ]
        result = Norma43Parser().parse("\n".join(lines).encode())
        self.assertEqual(len({t.source_hash for t in result.transactions}), 2)


# ===========================================================================
# [S1-F3-06] Endpoints, anti-IDOR, filtros y Celery
# ===========================================================================


@override_settings(**GC_SETTINGS)
class BankingEndpointTests(TestCase):
    owner: CustomUser
    restaurant: Restaurant
    owner_b: CustomUser
    restaurant_b: Restaurant

    def setUp(self) -> None:
        cache.clear()
        self.owner, self.restaurant = _make_owner("ep_owner_a@simbionte.net")
        self.owner_b, self.restaurant_b = _make_owner("ep_owner_b@simbionte.net")

    def _client(self, user: CustomUser) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_institutions_endpoint_is_cached_24h(self) -> None:
        fake = FakeGoCardless()
        client = self._client(self.owner)
        with _patch_http(fake):
            res1 = client.get("/api/v1/finance/banking/institutions/?country=ES&provider=GOCARDLESS")
            res2 = client.get("/api/v1/finance/banking/institutions/?country=ES&provider=GOCARDLESS")
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.json(), res1.json())
        self.assertEqual(res1.json()[0]["id"], "CAIXABANK_CAIXESBB")
        self.assertEqual(fake.count("GET", "/institutions/"), 1)

    def test_institutions_rejects_bad_country(self) -> None:
        res = self._client(self.owner).get("/api/v1/finance/banking/institutions/?country=../x")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_link_token_plaid_default_without_provider_in_body(self) -> None:
        plaid_client = MagicMock()
        mock_response = MagicMock()
        mock_response.to_dict.return_value = {
            "link_token": "link-sandbox-default-123",
            "expiration": "2026-12-01T00:00:00Z",
            "request_id": "req-plaid-1",
        }
        plaid_client.link_token_create.return_value = mock_response

        with patch("finance.services.banking.plaid_adapter.get_plaid_client", return_value=plaid_client):
            res = self._client(self.owner).post(
                "/api/v1/finance/banking/create-link-token/",
                {},
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.content)
        body = res.json()
        self.assertEqual(body["provider"], "PLAID")
        self.assertEqual(body["link_token"], "link-sandbox-default-123")
        req_sent = plaid_client.link_token_create.call_args.args[0]
        self.assertEqual(int(req_sent["transactions"]["days_requested"]), 180)

    def test_create_link_token_gocardless_explicit(self) -> None:
        fake = FakeGoCardless()
        with _patch_http(fake):
            res = self._client(self.owner).post(
                "/api/v1/finance/banking/create-link-token/",
                {
                    "provider": "GOCARDLESS",
                    "institution_id": "CAIXABANK_CAIXESBB",
                    "redirect_url": f"{settings.FRONTEND_URL}/finance/callback",
                },
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.content)
        self.assertEqual(res.json()["provider"], "GOCARDLESS")
        self.assertTrue(res.json()["link"].startswith("https://"))
        conn = BankConnection.objects.get(restaurant=self.restaurant, provider="GOCARDLESS")
        self.assertEqual(conn.status, "PENDING")

    def test_create_link_token_rejects_foreign_redirect(self) -> None:
        with _patch_http(FakeGoCardless()):
            res = self._client(self.owner).post(
                "/api/v1/finance/banking/create-link-token/",
                {
                    "provider": "GOCARDLESS",
                    "institution_id": "CAIXABANK_CAIXESBB",
                    "redirect_url": "https://evil.example/steal",
                },
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(BankConnection.objects.filter(restaurant=self.restaurant).exists())

    def test_create_link_token_rejects_invalid_institution_and_unsafe_redirect(self) -> None:
        from urllib.parse import urlparse

        client = self._client(self.owner)
        parsed_fe = urlparse(settings.FRONTEND_URL)
        valid_redirect = f"{settings.FRONTEND_URL}/finance/callback"
        with _patch_http(FakeGoCardless()):
            for bad_inst in ("../evil", "CAIXA$BANK", "A" * 129):
                res = client.post(
                    "/api/v1/finance/banking/create-link-token/",
                    {"provider": "GOCARDLESS", "institution_id": bad_inst, "redirect_url": valid_redirect},
                    format="json",
                )
                self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST, bad_inst)

            for bad_redirect in (
                f"{parsed_fe.scheme}://user:pass@{parsed_fe.netloc}/cb",
                f"{parsed_fe.scheme}://user@{parsed_fe.netloc}/cb",
                f"{settings.FRONTEND_URL}\\evil",
                f"{settings.FRONTEND_URL}/cb\r\n",
            ):
                res = client.post(
                    "/api/v1/finance/banking/create-link-token/",
                    {"provider": "GOCARDLESS", "institution_id": "CAIXABANK_CAIXESBB", "redirect_url": bad_redirect},
                    format="json",
                )
                self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST, bad_redirect)
        self.assertFalse(BankConnection.objects.filter(restaurant=self.restaurant).exists())

    def test_exchange_public_token_reactivates_disconnected_plaid_connection_and_triggers_sync(self) -> None:
        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_bbva",
            institution_name="BBVA Antiguo",
            external_connection_id="item-old",
            cursor="stale-cursor-old-item",
            last_sync=timezone.now() - datetime.timedelta(days=5),
            status=BankConnection.Status.DISCONNECTED,
            is_active=False,
        )
        plaid_client = MagicMock()
        plaid_client.item_public_token_exchange.return_value = {
            "access_token": "access-sandbox-reactivated",
            "item_id": "item-new-999",
        }
        with (
            patch("finance.services.banking.plaid_adapter.get_plaid_client", return_value=plaid_client),
            patch("utils.helpers.safe_celery_delay", return_value=(None, True)) as delay_mock,
        ):
            res = self._client(self.owner).post(
                "/api/v1/finance/banking/exchange-public-token/",
                {
                    "public_token": "public-sandbox-reactivate",
                    "institution_id": "ins_bbva",
                    "institution_name": "BBVA España",
                },
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.content)
        body = res.json()
        self.assertEqual(body["provider"], "PLAID")
        self.assertEqual(body["connection_id"], conn.id)
        self.assertEqual(body["item_id"], "item-new-999")
        self.assertEqual(body["status"], BankConnection.Status.LINKED)

        conn.refresh_from_db()
        self.assertTrue(conn.is_active)
        self.assertEqual(conn.status, BankConnection.Status.LINKED)
        self.assertEqual(conn.external_connection_id, "item-new-999")
        self.assertEqual(conn.institution_name, "BBVA España")
        self.assertEqual(conn.provider, BankConnection.Provider.PLAID)
        self.assertEqual(conn.access_token, "access-sandbox-reactivated")
        self.assertIsNone(conn.cursor)
        self.assertIsNone(conn.last_sync)
        self.assertEqual(delay_mock.call_count, 1)
        self.assertEqual(delay_mock.call_args.args[1], conn.id)

    def test_banking_connections_view_includes_provider_in_list_and_detail(self) -> None:
        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_santander",
            institution_name="Santander",
            external_connection_id="item-san-1",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        client = self._client(self.owner)
        list_res = client.get("/api/v1/finance/banking/connections/")
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.json()), 1)
        self.assertEqual(list_res.json()[0]["provider"], "PLAID")

        detail_res = client.get(f"/api/v1/finance/banking/connections/{conn.id}/")
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_res.json()["provider"], "PLAID")

    def test_create_link_token_plaid_rejects_user_without_restaurant_fail_closed(self) -> None:
        from finance.services.plaid_service import get_plaid_historical_days

        self.assertEqual(get_plaid_historical_days(None), 30)
        orphan_owner = CustomUser.objects.create_user(
            email="orphan_plaid_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        with patch("finance.services.banking.plaid_adapter.get_plaid_client") as mock_get_client:
            res = self._client(orphan_owner).post(
                "/api/v1/finance/banking/create-link-token/",
                {},
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        mock_get_client.assert_not_called()

    def test_sync_transactions_rejects_expired_or_inactive_plaid_connection(self) -> None:
        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_expired_plaid",
            institution_name="BBVA Plaid",
            external_connection_id="item-exp-1",
            status=BankConnection.Status.EXPIRED,
            is_active=True,
        )
        conn.access_token = "access-sandbox-still-present"
        conn.save()

        client = self._client(self.owner)
        with patch("utils.helpers.safe_celery_delay") as delay_mock:
            expired_res = client.post(
                "/api/v1/finance/banking/sync-transactions/",
                {"connection_id": conn.id},
                format="json",
            )
            self.assertEqual(expired_res.status_code, status.HTTP_400_BAD_REQUEST)
            delay_mock.assert_not_called()

            conn.status = BankConnection.Status.LINKED
            conn.is_active = False
            conn.save(update_fields=["status", "is_active"])
            inactive_res = client.post(
                "/api/v1/finance/banking/sync-transactions/",
                {"connection_id": conn.id},
                format="json",
            )
            self.assertEqual(inactive_res.status_code, status.HTTP_400_BAD_REQUEST)
            delay_mock.assert_not_called()

    def test_sync_transactions_client_ip_respects_num_proxies_and_rejects_inactive(self) -> None:
        conn = _make_gc_connection(self.restaurant)
        factory = APIRequestFactory()

        req_no_proxy = factory.post(
            "/api/v1/finance/banking/sync-transactions/",
            {"connection_id": conn.id},
            format="json",
            REMOTE_ADDR="198.51.100.10",
            HTTP_X_FORWARDED_FOR="203.0.113.99, 10.0.0.1",
        )
        force_authenticate(req_no_proxy, user=self.owner)
        with (
            patch.object(api_settings, "NUM_PROXIES", 0),
            patch("utils.helpers.safe_celery_delay", return_value=(None, True)) as delay_mock,
        ):
            self.assertEqual(_client_ip(req_no_proxy), "198.51.100.10")
            res = SyncTransactionsView.as_view()(req_no_proxy)
        self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(delay_mock.call_args.args[2], "198.51.100.10")

        req_one_proxy = factory.post(
            "/api/v1/finance/banking/sync-transactions/",
            {"connection_id": conn.id},
            format="json",
            REMOTE_ADDR="10.0.0.2",
            HTTP_X_FORWARDED_FOR="198.51.100.55, 203.0.113.7",
        )
        force_authenticate(req_one_proxy, user=self.owner)
        with (
            patch.object(api_settings, "NUM_PROXIES", 1),
            patch("utils.helpers.safe_celery_delay", return_value=(None, True)) as delay_mock_proxy,
        ):
            self.assertEqual(_client_ip(req_one_proxy), "203.0.113.7")
            res_proxy = SyncTransactionsView.as_view()(req_one_proxy)
        self.assertEqual(res_proxy.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(delay_mock_proxy.call_args.args[2], "203.0.113.7")

        conn.is_active = False
        conn.save(update_fields=["is_active"])
        inactive_res = self._client(self.owner).post(
            "/api/v1/finance/banking/sync-transactions/", {"connection_id": conn.id}, format="json"
        )
        self.assertEqual(inactive_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_callback_ref_anti_idor(self) -> None:
        mine = _make_gc_connection(
            self.restaurant, status="PENDING", is_active=False, oauth_reference="ref-mine", account_ids=[]
        )
        theirs = _make_gc_connection(
            self.restaurant_b, status="PENDING", is_active=False, oauth_reference="ref-theirs",
            external_connection_id="req-1", account_ids=[],
        )
        fake = FakeGoCardless()
        client = self._client(self.owner)
        with _patch_http(fake):
            cross = client.post("/api/v1/finance/banking/exchange-public-token/?ref=ref-theirs", {"provider": "GOCARDLESS"}, format="json")
            self.assertIn(cross.status_code, (status.HTTP_404_NOT_FOUND, status.HTTP_403_FORBIDDEN))
            theirs.refresh_from_db()
            self.assertEqual(theirs.status, "PENDING")
            self.assertEqual(theirs.oauth_reference, "ref-theirs")
            self.assertEqual(fake.count("GET", "/requisitions/req-1/"), 0)  # sin fuga ni llamada remota
            unknown = client.post("/api/v1/finance/banking/exchange-public-token/?ref=nope", {"provider": "GOCARDLESS"}, format="json")
            self.assertEqual(unknown.status_code, cross.status_code)
            self.assertEqual(unknown.json(), cross.json())

            ok = client.post("/api/v1/finance/banking/exchange-public-token/?ref=ref-mine", {"provider": "GOCARDLESS"}, format="json")
        self.assertEqual(ok.status_code, status.HTTP_200_OK, ok.content)
        mine.refresh_from_db()
        self.assertEqual(mine.status, "LINKED")
        self.assertTrue(mine.is_active)
        self.assertIsNone(mine.oauth_reference)  # un solo uso

    def test_callback_pending_authorization_is_rejected(self) -> None:
        conn = _make_gc_connection(self.restaurant, status="PENDING", is_active=False, oauth_reference="ref-p", account_ids=[])
        fake = FakeGoCardless()
        fake.requisition_status = "CR"
        with _patch_http(fake):
            res = self._client(self.owner).post(
                "/api/v1/finance/banking/exchange-public-token/", {"provider": "GOCARDLESS", "ref": "ref-p"}, format="json"
            )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        conn.refresh_from_db()
        self.assertEqual(conn.status, "PENDING")

    def test_removed_transactions_are_excluded_from_list_and_metrics(self) -> None:
        conn = _make_gc_connection(self.restaurant)
        for idx, (amount, removed) in enumerate(((Decimal("100.00"), False), (Decimal("900.00"), True))):
            BankTransaction.objects.create(
                connection=conn, plaid_transaction_id=f"t{idx}", date=timezone.localdate(),
                amount=amount, name="x", is_removed=removed,
            )
        client = self._client(self.owner)
        listing = client.get("/api/v1/finance/banking/transactions/").json()
        self.assertEqual(len(listing), 1)
        metrics = client.get("/api/v1/finance/metrics/").json()
        self.assertEqual(metrics["current_balance"], 100.0)

    # ---- Norma 43 ----------------------------------------------------------

    def _upload(self, client: APIClient, name: str, content: bytes, ctype: str = "text/plain") -> Any:
        return client.post(
            "/api/v1/finance/banking/import-norma43/",
            {"file": SimpleUploadedFile(name, content, content_type=ctype)},
            format="multipart",
        )

    def test_norma43_import_endpoint_creates_and_deduplicates(self) -> None:
        client = self._client(self.owner)
        res = self._upload(client, "extracto.n43", build_n43().encode("utf-8"))
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        self.assertEqual(res.json()["created"], 2)
        again = self._upload(client, "extracto.n43", build_n43().encode("utf-8"))
        self.assertEqual(again.json()["created"], 0)
        self.assertEqual(again.json()["duplicates"], 2)
        conns = BankConnection.objects.filter(restaurant=self.restaurant, provider="NORMA43")
        self.assertEqual(conns.count(), 1)
        self.assertEqual(BankTransaction.objects.filter(connection__in=conns).count(), 2)

    def test_norma43_import_validates_extension_content_size_and_plan(self) -> None:
        client = self._client(self.owner)
        self.assertEqual(self._upload(client, "extracto.exe", build_n43().encode()).status_code, 400)
        # Content-Type engañoso con contenido binario/no N43
        self.assertEqual(
            self._upload(client, "extracto.n43", b"MZ\x90\x00\x03", "text/plain").status_code, 400
        )
        unbalanced = build_n43(final_cents=1).encode()
        self.assertEqual(self._upload(client, "extracto.n43", unbalanced).status_code, 400)
        self.assertFalse(BankTransaction.objects.filter(connection__restaurant=self.restaurant).exists())
        with override_settings(BANKING_NORMA43_MAX_UPLOAD_BYTES=100):
            self.assertEqual(
                self._upload(client, "extracto.n43", build_n43().encode()).status_code,
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )
            from django.core.files.uploadhandler import MemoryFileUploadHandler

            orig_complete = MemoryFileUploadHandler.file_complete

            def _spoof_size(handler: MemoryFileUploadHandler, file_size: int) -> Any:
                uploaded = orig_complete(handler, file_size)
                if uploaded is not None:
                    uploaded.size = 10
                return uploaded

            with patch.object(MemoryFileUploadHandler, "file_complete", _spoof_size):
                spoofed_res = self._upload(client, "extracto.n43", build_n43().encode("utf-8"))
            self.assertEqual(spoofed_res.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        no_file = client.post("/api/v1/finance/banking/import-norma43/", {}, format="multipart")
        self.assertEqual(no_file.status_code, 400)

        free_owner, _ = _make_owner("ep_free@simbionte.net", pro=False)
        self.assertEqual(
            self._upload(self._client(free_owner), "e.n43", build_n43().encode()).status_code,
            status.HTTP_403_FORBIDDEN,
        )


class NightlySyncTaskTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        _, self.restaurant = _make_owner("task_owner@simbionte.net")

    def test_beat_schedule_registers_nightly_sync_at_0300(self) -> None:
        entry = settings.CELERY_BEAT_SCHEDULE["sync-all-active-bank-connections"]
        self.assertEqual(entry["task"], "finance.tasks.sync_all_active_bank_connections_task")
        schedule = entry["schedule"]
        self.assertEqual(schedule.hour, {3})
        self.assertEqual(schedule.minute, {0})

    def test_settings_have_no_real_defaults(self) -> None:
        self.assertEqual(settings.BANKING_DEFAULT_PROVIDER, "PLAID")
        self.assertTrue(hasattr(settings, "GOCARDLESS_SECRET_ID"))
        self.assertTrue(hasattr(settings, "GOCARDLESS_SECRET_KEY"))

    def test_plaid_trial_30_day_window_and_kill_switch_compatibility(self) -> None:
        from finance.tasks import revoke_expired_or_cancelled_trials_task

        trial_owner = CustomUser.objects.create_user(
            email="plaid_trial_kill@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            trial_ends_at=timezone.now() + datetime.timedelta(days=5),
            has_paid_subscription=False,
        )
        trial_rest = Restaurant.objects.create(name="Resto Plaid Trial", owner=trial_owner, is_pro=True)
        conn = BankConnection.objects.create(
            restaurant=trial_rest,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_trial",
            institution_name="CaixaBank Plaid",
            external_connection_id="item-trial-1",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        conn.access_token = "access-trial-secret"
        conn.save()

        today = timezone.localdate()
        recent_date = (today - datetime.timedelta(days=5)).isoformat()
        old_date = (today - datetime.timedelta(days=45)).isoformat()

        plaid_client = MagicMock()
        plaid_client.link_token_create.return_value = {"link_token": "link-trial-1"}
        plaid_client.transactions_sync.return_value = {
            "added": [
                {"transaction_id": "p-recent", "date": recent_date, "amount": 20.0, "name": "Makro"},
                {"transaction_id": "p-old-45d", "date": old_date, "amount": 90.0, "name": "Antiguo"},
            ],
            "modified": [],
            "removed": [],
            "has_more": False,
            "next_cursor": "cursor-trial-1",
        }
        with (
            patch("finance.services.banking.plaid_adapter.get_plaid_client", return_value=plaid_client),
            patch("finance.services.plaid_service.get_plaid_client", return_value=plaid_client),
            patch("finance.services.plaid_service.time.sleep"),
        ):
            PlaidAdapter().create_link_session(trial_rest, None, "https://app.simbionte.net/cb")
            req_sent = plaid_client.link_token_create.call_args.args[0]
            self.assertEqual(int(req_sent["transactions"]["days_requested"]), 30)

            sync_res = PlaidAdapter().sync_transactions(conn)
            self.assertEqual(sync_res.added, 1)
            self.assertEqual(sync_res.skipped, 1)
            self.assertTrue(BankTransaction.objects.filter(connection=conn, plaid_transaction_id="p-recent").exists())
            self.assertFalse(BankTransaction.objects.filter(connection=conn, plaid_transaction_id="p-old-45d").exists())

            inv = Invoice.objects.create(
                restaurant=trial_rest,
                supplier="Proveedor Inmutable",
                total_amount=Decimal("20.00"),
                status=Invoice.Status.PROCESSED,
            )
            tx = BankTransaction.objects.get(connection=conn, plaid_transaction_id="p-recent")
            tx.invoice_match = inv
            tx.save(update_fields=["invoice_match"])

            trial_owner.trial_ends_at = timezone.now() - datetime.timedelta(hours=30)
            trial_owner.save(update_fields=["trial_ends_at"])

            summary = cast(Callable[[], dict[str, int]], revoke_expired_or_cancelled_trials_task)()

        self.assertEqual(summary["users_processed"], 1)
        self.assertEqual(summary["connections_revoked"], 1)
        self.assertEqual(summary["transactions_purged"], 1)
        self.assertEqual(summary["errors"], 0)
        plaid_client.item_remove.assert_called_once()
        conn.refresh_from_db()
        self.assertFalse(conn.is_active)
        self.assertEqual(conn.status, BankConnection.Status.DISCONNECTED)
        self.assertIsNone(conn.encrypted_access_token)
        self.assertIsNone(conn.cursor)
        self.assertEqual(BankTransaction.objects.filter(connection=conn).count(), 0)
        self.assertTrue(Invoice.objects.filter(pk=inv.pk).exists())

    def test_task_skips_norma43_inactive_and_respects_daily_limit(self) -> None:
        gc = _make_gc_connection(self.restaurant)
        _make_gc_connection(self.restaurant, external_connection_id="req-off", is_active=False)
        BankConnection.objects.create(
            restaurant=self.restaurant, provider="NORMA43", institution_id="n43", institution_name="N43"
        )
        fake = FakeGoCardless()
        run_nightly_sync = cast(Callable[[], dict[str, int]], sync_all_active_bank_connections_task)
        with override_settings(**GC_SETTINGS), _patch_http(fake):
            first = run_nightly_sync()
            self.assertEqual(first["synced"], 1)
            for _ in range(3):
                run_nightly_sync()
            fifth = run_nightly_sync()
        self.assertEqual(fifth["synced"], 0)
        self.assertEqual(fifth["skipped_rate_limit"], 1)
        gc.refresh_from_db()
        self.assertEqual(gc.daily_sync_count, 4)
        self.assertEqual(fake.count("GET", "/accounts/acc-1/transactions/"), 4)

    def test_task_marks_expired_consents_without_syncing(self) -> None:
        conn = _make_gc_connection(self.restaurant, expires_at=timezone.now() - datetime.timedelta(days=1))
        run_nightly_sync = cast(Callable[[], dict[str, int]], sync_all_active_bank_connections_task)
        with patch("finance.tasks.get_bank_adapter") as factory:
            result = run_nightly_sync()
        factory.assert_not_called()
        conn.refresh_from_db()
        self.assertEqual(conn.status, "EXPIRED")
        self.assertEqual(result["expired"], 1)

    def test_task_does_not_swallow_crypto_configuration_errors(self) -> None:
        from utils.crypto import CryptoConfigurationError

        _make_gc_connection(self.restaurant)
        adapter = MagicMock()
        adapter.sync_transactions.side_effect = CryptoConfigurationError("sin clave")
        run_nightly_sync = cast(Callable[[], dict[str, int]], sync_all_active_bank_connections_task)
        with patch("finance.tasks.get_bank_adapter", return_value=adapter):
            with self.assertRaises(CryptoConfigurationError):
                run_nightly_sync()

    def test_plaid_sync_lost_update_abort_and_task_error_propagation(self) -> None:
        from finance.tasks import sync_transactions_task

        sync_task = cast(Any, sync_transactions_task)

        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_lost_upd",
            institution_name="BBVA",
            cursor="cursor_v1",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        conn.access_token = "access-plaid-lost-update"
        conn.save()

        client = MagicMock()

        def mutate_cursor_mid_sync(req):
            # Simula otro proceso o reset concurrente de cursor mientras Plaid responde
            BankConnection.objects.filter(pk=conn.pk).update(cursor="cursor_concurrent_v2")
            return {
                "added": [
                    {"transaction_id": "tx_lost", "date": "2024-03-01", "amount": 10.0, "name": "Test"}
                ],
                "modified": [],
                "removed": [],
                "has_more": False,
                "next_cursor": "cursor_stale_write",
            }

        client.transactions_sync.side_effect = mutate_cursor_mid_sync
        with (
            patch("finance.services.plaid_service.get_plaid_client", return_value=client),
            patch("finance.services.plaid_service.time.sleep"),
        ):
            res = sync_task.apply(args=[conn.id]).get()

        self.assertEqual(res["status"], "skipped")
        self.assertEqual(res["reason"], "aborted")
        conn.refresh_from_db()
        self.assertEqual(conn.cursor, "cursor_concurrent_v2")
        self.assertFalse(BankTransaction.objects.filter(plaid_transaction_id="tx_lost").exists())

        # Si sync_transactions_for_connection falla, sync_transactions_task NO devuelve "success"
        from celery.exceptions import Retry

        with patch(
            "finance.tasks.sync_transactions_for_connection",
            return_value={"status": "error", "message": "Plaid timeout"},
        ):
            with self.assertRaises((BankingError, Retry)):
                sync_task.apply(args=[conn.id], throw=True).get()

    def test_h26_create_or_update_transaction_handles_nulls_and_truncates_strings(self) -> None:
        long_id = "tx_" + ("x" * 300)
        _create_or_update_transaction(
            self.conn if hasattr(self, "conn") else _make_gc_connection(self.restaurant),
            {
                "transaction_id": long_id,
                "date": "2026-11-15",
                "amount": 12.34,
                "name": None,
                "merchant_name": "M" * 300,
                "pending": None,
                "iso_currency_code": "EUROPA",
            },
        )
        tx = BankTransaction.objects.get(plaid_transaction_id=long_id[:255])
        self.assertEqual(tx.name, "Transacción")
        self.assertFalse(tx.pending)
        self.assertEqual(tx.currency, "EUR")
        self.assertEqual(len(tx.merchant_name or ""), 255)

    def test_h24_h43_10_plaid_adapter_complete_link_resets_fields_and_sync_aborted_flag(self) -> None:
        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_reset",
            institution_name="BBVA",
            external_connection_id="item-old",
            cursor="cursor-stale",
            last_sync=timezone.now() - datetime.timedelta(days=2),
            expires_at=timezone.now() + datetime.timedelta(days=30),
            status=BankConnection.Status.EXPIRED,
            is_active=True,
        )
        plaid_client = MagicMock()
        plaid_client.item_public_token_exchange.return_value = {
            "access_token": "access-new-1",
            "item_id": "item-old",  # mismo item pero status != LINKED
        }
        with patch("finance.services.banking.plaid_adapter.get_plaid_client", return_value=plaid_client):
            updated = PlaidAdapter().complete_link_session(conn, {"public_token": "pub-1"})
        self.assertIsNone(updated.cursor)
        self.assertIsNone(updated.last_sync)
        self.assertIsNone(updated.expires_at)
        self.assertEqual(updated.status, BankConnection.Status.LINKED)

        with patch(
            "finance.services.banking.plaid_adapter.sync_transactions_for_connection",
            return_value={"status": "aborted", "message": "revoked"},
        ):
            dto = PlaidAdapter().sync_transactions(updated)
        self.assertTrue(dto.aborted)
        self.assertEqual((dto.added, dto.modified, dto.removed), (0, 0, 0))

    def test_h24_h43_11_banking_views_atomic_inactive_norma43_and_metrics(self) -> None:
        from django.db import connection as db_conn
        from pos_integrations.models import POSReceipt

        client = APIClient()
        owner = self.restaurant.owner
        assert owner is not None
        client.force_authenticate(user=owner)

        # 1) ExchangePublicTokenView ejecuta llamadas HTTP Plaid FUERA de transaction.atomic()
        atomic_depths_during_http: list[int] = []
        baseline_atomic_depth = len(db_conn.atomic_blocks)
        plaid_client = MagicMock()

        def _exchange_side_effect(_req):
            atomic_depths_during_http.append(len(db_conn.atomic_blocks))
            return {"access_token": "access-ext-1", "item_id": "item-ext-1"}

        plaid_client.item_public_token_exchange.side_effect = _exchange_side_effect

        with (
            patch("finance.services.banking.plaid_adapter.get_plaid_client", return_value=plaid_client),
            patch("utils.helpers.safe_celery_delay", return_value=(None, True)),
        ):
            ex_res = client.post(
                "/api/v1/finance/banking/exchange-public-token/",
                {"public_token": "pub-ext-1", "institution_id": "ins_ext", "institution_name": "Sabadell"},
                format="json",
            )
        self.assertEqual(ex_res.status_code, status.HTTP_200_OK)
        self.assertEqual(atomic_depths_during_http, [baseline_atomic_depth])

        # 2) SyncTransactionsView sin connection_id elige la conexión activa LINKED no-NORMA43
        inactive_conn = _make_gc_connection(
            self.restaurant, external_connection_id="req-inact", is_active=False
        )
        BankTransaction.objects.create(
            connection=inactive_conn,
            plaid_transaction_id="tx-inactive-hidden",
            date=timezone.localdate(),
            amount=Decimal("-50.00"),
            name="Tx Inactiva",
        )
        active_gc = _make_gc_connection(self.restaurant, external_connection_id="req-act", is_active=True)

        with patch("utils.helpers.safe_celery_delay", return_value=(None, True)) as delay_mock:
            sync_res = client.post("/api/v1/finance/banking/sync-transactions/", {}, format="json")
        self.assertEqual(sync_res.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(delay_mock.call_args.args[1], active_gc.id)

        # 3) BankTransactionListView excluye transacciones de conexiones inactivas
        list_res = client.get("/api/v1/finance/banking/transactions/")
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.json(), [])

        # 4) FinanceMetricsView: transacciones inactivas NO marcan has_audit_data, POSReceipt sin reconciliar SÍ
        metrics_no_pos = client.get("/api/v1/finance/metrics/").json()
        self.assertFalse(metrics_no_pos["has_audit_data"])

        POSReceipt.objects.create(
            tenant=self.restaurant,
            poster_transaction_id="PST-UNREC-1",
            total_amount=Decimal("25.00"),
            payment_method="CARD",
            closed_at=timezone.now(),
            raw_payload={},
            is_reconciled=False,
        )
        metrics_with_pos = client.get("/api/v1/finance/metrics/").json()
        self.assertTrue(metrics_with_pos["has_audit_data"])

        # 5) Norma43ImportView reactiva conexión NORMA43 si estaba inactiva/desconectada
        n43_conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.NORMA43,
            institution_id="norma43",
            institution_name="Norma 43",
            status=BankConnection.Status.DISCONNECTED,
            is_active=False,
        )
        n43_upload = SimpleUploadedFile("ok.n43", build_n43().encode("utf-8"), content_type="text/plain")
        n43_res = client.post(
            "/api/v1/finance/banking/import-norma43/",
            {"file": n43_upload},
            format="multipart",
        )
        self.assertEqual(n43_res.status_code, status.HTTP_201_CREATED)
        n43_conn.refresh_from_db()
        self.assertTrue(n43_conn.is_active)
        self.assertEqual(n43_conn.status, BankConnection.Status.LINKED)

    def test_h8_h43_10_h43_11_tasks_guards_autoretry_and_ocr_sanitization(self) -> None:
        import requests as req_lib

        from finance.services.banking.base import SyncResultDTO
        from finance.tasks import (
            process_invoice_ocr,
            send_baseline_skipped_webhook_task,
            send_critical_alert_whatsapp_task,
            sync_transactions_task,
        )

        # 1) sync_transactions_task omite conexiones inactivas o no-LINKED para cualquier proveedor
        gc_inactive = _make_gc_connection(
            self.restaurant, external_connection_id="req-task-off", is_active=False
        )
        plaid_expired = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_exp",
            institution_name="BBVA",
            status=BankConnection.Status.EXPIRED,
            is_active=True,
        )
        for conn_item in (gc_inactive, plaid_expired):
            res_skip = cast(Any, sync_transactions_task).run(conn_item.id)
            self.assertEqual(res_skip["status"], "skipped")
            self.assertEqual(res_skip["reason"], "inactive")

        # 2) sync_all_active_bank_connections_task salta trials expirados y no cuenta abortos como synced
        expired_owner, expired_rest = _make_owner("expired_nightly@simbionte.net", pro=True)
        expired_owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
        expired_owner.trial_ends_at = timezone.now() - datetime.timedelta(hours=2)
        expired_owner.save(update_fields=["subscription_status", "trial_ends_at"])
        _make_gc_connection(expired_rest, external_connection_id="req-exp-owner")

        active_plaid = BankConnection.objects.create(
            restaurant=self.restaurant,
            provider=BankConnection.Provider.PLAID,
            institution_id="ins_abort",
            institution_name="Santander",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        aborted_adapter = MagicMock()
        aborted_adapter.sync_transactions.return_value = SyncResultDTO(aborted=True)

        run_nightly = cast(Callable[[], dict[str, int]], sync_all_active_bank_connections_task)
        with patch("finance.tasks.get_bank_adapter", return_value=aborted_adapter) as adapter_factory:
            summary = run_nightly()
        self.assertEqual(adapter_factory.call_count, 1)
        self.assertEqual(adapter_factory.call_args.args[0], active_plaid.provider)
        self.assertEqual(summary["synced"], 0)

        # 3) Tareas con autoretry_for dejan propagar errores transitorios sin invocar self.retry() manual
        inv_net = Invoice.objects.create(restaurant=self.restaurant, status=Invoice.Status.PENDING_OCR)
        with (
            patch("finance.tasks.HybridLLMRouter.route_task", side_effect=req_lib.Timeout("net timeout")),
            patch.object(process_invoice_ocr, "retry", side_effect=AssertionError("No debe llamarse retry manual")),
            self.assertRaises(req_lib.Timeout),
        ):
            cast(Any, process_invoice_ocr)._orig_run(str(inv_net.id))

        gc_ok = _make_gc_connection(self.restaurant, external_connection_id="req-net-err")
        failing_adapter = MagicMock()
        failing_adapter.sync_transactions.side_effect = req_lib.ConnectionError("net down")
        with (
            patch("finance.tasks.get_bank_adapter", return_value=failing_adapter),
            patch.object(sync_transactions_task, "retry", side_effect=AssertionError("No debe llamarse retry manual")),
            self.assertRaises(req_lib.ConnectionError),
        ):
            cast(Any, sync_transactions_task)._orig_run(gc_ok.id)

        from ai_core.models import AIEngineConfig
        from finance.models import Alert

        self.restaurant.owner.phone = "+34611223344"  # type: ignore[union-attr]
        self.restaurant.owner.save(update_fields=["phone"])  # type: ignore[union-attr]
        AIEngineConfig.objects.create(restaurant=self.restaurant, notify_via_whatsapp=True)
        alert = Alert.objects.create(
            restaurant=self.restaurant,
            type=Alert.AlertType.PRICE_SPIKE,
            severity=Alert.Severity.CRITICAL,
            title="Test",
            description="Desc",
        )
        with (
            override_settings(
                N8N_BASELINE_SKIP_WEBHOOK_URL="https://n8n.simbionte.test/hook-skip",
                N8N_CRITICAL_ALERT_WEBHOOK_URL="https://n8n.simbionte.test/hook-alert",
                N8N_WEBHOOK_HMAC_SECRET="secret-test-2026",
            ),
            patch("finance.tasks.requests.post", side_effect=req_lib.Timeout("hook timeout")),
        ):
            with (
                patch.object(
                    send_baseline_skipped_webhook_task,
                    "retry",
                    side_effect=AssertionError("No debe llamarse retry manual"),
                ),
                self.assertRaises(req_lib.Timeout),
            ):
                cast(Any, send_baseline_skipped_webhook_task)._orig_run(
                    self.restaurant.id, timezone.now().isoformat()
                )
            with (
                patch.object(
                    send_critical_alert_whatsapp_task,
                    "retry",
                    side_effect=AssertionError("No debe llamarse retry manual"),
                ),
                self.assertRaises(req_lib.Timeout),
            ):
                cast(Any, send_critical_alert_whatsapp_task)._orig_run(alert.id)

        # 4) process_invoice_ocr trunca supplier/invoice_number y acota ocr_confidence_score finito [0, 100]
        ocr_task = cast(Any, process_invoice_ocr)
        inv_ocr = Invoice.objects.create(restaurant=self.restaurant, status=Invoice.Status.PENDING_OCR)
        with patch(
            "finance.tasks.HybridLLMRouter.route_task",
            return_value={
                "status": "success",
                "provider": "gemini",
                "extracted_data": {
                    "provider_name": "S" * 300,
                    "invoice_number": "N" * 150,
                    "date": timezone.localdate().isoformat(),
                    "total_amount": "10.00",
                    "ocr_confidence_score": float("nan"),
                    "line_items": [],
                },
            },
        ):
            res_nan = ocr_task.run(str(inv_ocr.id))
        self.assertEqual(res_nan["status"], "PROCESSED")
        inv_ocr.refresh_from_db()
        self.assertEqual(len(inv_ocr.supplier), 255)
        self.assertEqual(len(inv_ocr.invoice_number or ""), 100)
        self.assertEqual(inv_ocr.ocr_confidence_score, 90.0)

        inv_clamp = Invoice.objects.create(restaurant=self.restaurant, status=Invoice.Status.PENDING_OCR)
        with patch(
            "finance.tasks.HybridLLMRouter.route_task",
            return_value={
                "status": "success",
                "provider": "gemini",
                "extracted_data": {
                    "provider_name": "Clamp",
                    "invoice_number": "C-1",
                    "date": timezone.localdate().isoformat(),
                    "total_amount": "10.00",
                    "ocr_confidence_score": 145.5,
                    "line_items": [],
                },
            },
        ):
            ocr_task.run(str(inv_clamp.id))
        inv_clamp.refresh_from_db()
        self.assertEqual(inv_clamp.ocr_confidence_score, 100.0)
