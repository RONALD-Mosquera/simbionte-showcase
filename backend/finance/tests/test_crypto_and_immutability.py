# ruff: noqa: S105, S106
"""
Tests TDD para Sprint 1 — Fase 1.2:
  - [S1-F2-01] Endurecimiento criptográfico fail-closed (SEC-05) en `utils.crypto`.
  - [S1-F2-02] Evolución de modelos `finance` (multi-proveedor, Anti-HERMES, deduplicación).
  - [S1-F2-03] Deduplicación binaria pre-OCR por `file_sha256` en Web y WhatsApp.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import os
import shutil
import tempfile
import time
import uuid
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from ai_core.services.cfo_tools import CFOToolRegistry
from ai_core.services.context_orchestrator import DataAvailabilityManifest
from ai_core.services.metrics_service import MetricsService
from billing.models import ProcessingUsage
from finance.models import (
    BankConnection,
    BankTransaction,
    Invoice,
    InvoiceImmutabilityError,
)
from finance.services.plaid_service import sync_transactions_for_connection
from finance.tasks import process_invoice_ocr
from finance.views import InvoiceViewSet, _create_invoice_with_dedup_and_quota
from users.models import CustomUser, Restaurant
from utils.crypto import (
    CryptoConfigurationError,
    CryptoDecryptionError,
    decrypt_value,
    encrypt_value,
)


class CryptoFailClosedTests(TestCase):
    """[S1-F2-01] Endurecimiento criptográfico fail-closed (SEC-05)."""

    def test_exceptions_inherit_expected_bases(self):
        self.assertTrue(issubclass(CryptoConfigurationError, ImproperlyConfigured))
        self.assertTrue(issubclass(CryptoDecryptionError, Exception))

    @override_settings(
        DEBUG=False,
        CRYPTOGRAPHY_KEY="",
        PLAID_ENCRYPTION_KEY="legacy-plaid-key-must-not-be-used-in-prod",
        SECRET_KEY="django-secret-key-must-not-be-used-in-prod",
    )
    def test_debug_false_without_cryptography_key_raises_configuration_error(self):
        with self.assertRaises(CryptoConfigurationError):
            encrypt_value("sensitive-bank-token")

        with self.assertRaises(ImproperlyConfigured):
            decrypt_value("gAAAAABfake-token-payload")

    @override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="   \t\n  ")
    def test_debug_false_with_whitespace_key_raises_configuration_error(self):
        with self.assertRaises(CryptoConfigurationError):
            encrypt_value("sensitive-bank-token")

    @override_settings(
        DEBUG="false",
        CRYPTOGRAPHY_KEY="",
        SECRET_KEY="must-not-use-when-debug-is-string",
    )
    def test_debug_non_bool_truthy_string_does_not_enable_dev_fallback(self):
        with self.assertRaises(CryptoConfigurationError):
            encrypt_value("sensitive-bank-token")

    @override_settings(
        DEBUG=True,
        CRYPTOGRAPHY_KEY="",
        PLAID_ENCRYPTION_KEY="",
        SECRET_KEY="local-dev-only-secret-key",
    )
    def test_debug_true_allows_controlled_dev_fallback(self):
        token = "dev-local-access-token"
        encrypted = encrypt_value(token)
        self.assertNotEqual(encrypted, token)
        self.assertEqual(decrypt_value(encrypted), token)

    @override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="prod-key-strict-001")
    def test_decrypt_empty_string_returns_empty_string(self):
        self.assertEqual(encrypt_value(""), "")
        self.assertEqual(decrypt_value(""), "")

    @override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="prod-key-strict-001")
    def test_decrypt_corrupted_or_plaintext_raises_decryption_error_never_returns_raw(self):
        for bad_value in ("plain-text-token", "gAAAAABcorrupted_ciphertext", "not-base64!!!"):
            with self.assertRaises(CryptoDecryptionError):
                decrypt_value(bad_value)

    def test_decrypt_with_different_key_raises_error_and_respects_override_settings(self):
        with override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="key-rotation-alpha"):
            ciphertext = encrypt_value("bank-secret-alpha")
            self.assertEqual(decrypt_value(ciphertext), "bank-secret-alpha")

        with (
            override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="key-rotation-beta"),
            self.assertRaises(CryptoDecryptionError),
        ):
            decrypt_value(ciphertext)

    @override_settings(
        DEBUG=True,
        CRYPTOGRAPHY_KEY="",
        PLAID_ENCRYPTION_KEY="   \t  ",
        SECRET_KEY="local-dev-secret-fallback-after-whitespace",
    )
    def test_debug_true_whitespace_plaid_key_falls_back_to_secret_key(self):
        token = "dev-token-after-whitespace-plaid-key"
        encrypted = encrypt_value(token)
        self.assertEqual(decrypt_value(encrypted), token)

    @override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="prod-key-strict-001")
    def test_decrypt_non_string_raises_crypto_decryption_error(self):
        for non_str in (None, 12345, b"gAAAAABbytes", ["list"]):
            with self.assertRaises(CryptoDecryptionError):
                decrypt_value(non_str)  # type: ignore[arg-type]

    @override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="prod-key-strict-001")
    def test_bank_connection_corrupted_binary_token_raises_decryption_error(self):
        owner = CustomUser.objects.create_user(
            email="crypto_failclosed@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        restaurant = Restaurant.objects.create(name="Resto Crypto Strict", owner=owner)
        conn = BankConnection.objects.create(
            restaurant=restaurant,
            institution_id="ins_strict",
            institution_name="BBVA Strict",
            encrypted_access_token=b"gAAAAABcorrupted_token_bytes",
        )
        with self.assertRaises(CryptoDecryptionError):
            _ = conn.access_token

        conn.encrypted_access_token = b"\xff\xfe\xfd"
        conn.save(update_fields=["encrypted_access_token"])
        with self.assertRaises(CryptoDecryptionError):
            _ = conn.access_token

    @override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="prod-key-strict-001")
    @patch("finance.services.banking.plaid_adapter.get_plaid_client")
    def test_delete_bank_connection_with_corrupted_token_returns_204_without_calling_plaid(
        self,
        mock_plaid_client,
    ):
        owner = CustomUser.objects.create_user(
            email="bank_corrupt_del@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        restaurant = Restaurant.objects.create(
            name="Resto Corrupt Delete", owner=owner, is_pro=True
        )
        conn = BankConnection.objects.create(
            restaurant=restaurant,
            institution_id="ins_corrupt_del",
            institution_name="BBVA Corrupt",
            encrypted_access_token=b"gAAAAABcorrupted_token_never_send_to_plaid",
        )
        client = APIClient()
        client.force_authenticate(user=owner)

        resp = client.delete(f"/api/v1/finance/banking/connections/{conn.id}/")

        self.assertEqual(resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(BankConnection.objects.filter(id=conn.id).exists())
        mock_plaid_client.assert_not_called()

    @override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="prod-key-strict-001")
    @patch("finance.services.plaid_service.get_plaid_client")
    def test_sync_transactions_with_corrupted_token_propagates_decryption_error(
        self,
        mock_plaid_client,
    ):
        owner = CustomUser.objects.create_user(
            email="bank_corrupt_sync@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        restaurant = Restaurant.objects.create(name="Resto Corrupt Sync", owner=owner)
        conn = BankConnection.objects.create(
            restaurant=restaurant,
            institution_id="ins_corrupt_sync",
            institution_name="Santander Corrupt",
            encrypted_access_token=b"gAAAAABcorrupted_sync_token",
        )

        # SEC-05 fail-closed: CryptoDecryptionError debe propagarse y nunca llamar a Plaid
        with self.assertRaises(CryptoDecryptionError):
            sync_transactions_for_connection(conn.id)
        mock_plaid_client.assert_not_called()

        # CryptoConfigurationError NO debe ser silenciada por sync_transactions_for_connection
        with (
            override_settings(DEBUG=False, CRYPTOGRAPHY_KEY=""),
            self.assertRaises(CryptoConfigurationError),
        ):
            sync_transactions_for_connection(conn.id)

    @override_settings(DEBUG=False, CRYPTOGRAPHY_KEY="prod-key-strict-001")
    def test_banking_views_handle_decryption_error_and_propagate_config_error(self):
        owner = CustomUser.objects.create_user(
            email="bank_cfg_prop@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        restaurant = Restaurant.objects.create(
            name="Resto Banking Hardening", owner=owner, is_pro=True
        )
        conn = BankConnection.objects.create(
            restaurant=restaurant,
            institution_id="ins_hardening",
            institution_name="BBVA Hardening",
            encrypted_access_token=b"gAAAAABcorrupted_token_sync_view",
        )
        client = APIClient()
        client.force_authenticate(user=owner)

        # 1) Token corrupto en SyncTransactionsView -> 400 limpio sin filtrar ciphertext
        res_sync_corrupt = client.post(
            "/api/v1/finance/banking/sync-transactions/",
            data={"connection_id": conn.id},
            format="json",
        )
        self.assertEqual(res_sync_corrupt.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn("gAAAAABcorrupted", res_sync_corrupt.content.decode())

        # 2) CryptoConfigurationError (DEBUG=False sin clave) NO debe silenciarse como 400
        with override_settings(DEBUG=False, CRYPTOGRAPHY_KEY=""):
            res_sync_cfg = client.post(
                "/api/v1/finance/banking/sync-transactions/",
                data={"connection_id": conn.id},
                format="json",
            )
            self.assertEqual(res_sync_cfg.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)

            res_del_cfg = client.delete(f"/api/v1/finance/banking/connections/{conn.id}/")
            self.assertEqual(res_del_cfg.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)

            # Verificación directa sin custom_exception_handler: la vista relanza CryptoConfigurationError
            from finance.views_banking import (
                BankingConnectionsView,
                SyncTransactionsView,
            )

            fake_req = MagicMock(user=owner, data={"connection_id": conn.id})
            with self.assertRaises(CryptoConfigurationError):
                SyncTransactionsView().post(fake_req)
            with self.assertRaises(CryptoConfigurationError):
                BankingConnectionsView().delete(fake_req, pk=conn.id)


class FinanceModelsEvolutionAndImmutabilityTests(TestCase):
    """[S1-F2-02] Multi-proveedor Open Banking, constraints y guardia Anti-HERMES en ORM."""

    def setUp(self):
        self.owner = CustomUser.objects.create_user(
            email="models_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant = Restaurant.objects.create(
            name="Resto Modelos",
            owner=self.owner,
            tax_id="B12345678",
            is_pro=True,
        )

    def test_bank_connection_multiprovider_and_psd2_fields(self):
        default_conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_id="ins_plaid_legacy",
            institution_name="Banco Legacy",
        )
        self.assertEqual(default_conn.provider, "PLAID")
        self.assertEqual(default_conn.external_connection_id, "")
        self.assertEqual(default_conn.agreement_id, "")
        self.assertEqual(default_conn.account_ids, [])
        self.assertIsNone(default_conn.oauth_reference)
        self.assertEqual(default_conn.daily_sync_count, 0)
        self.assertIsNone(default_conn.daily_sync_date)
        self.assertIsNone(default_conn.expires_at)

        # Múltiples conexiones con oauth_reference=None deben coexistir sin conflicto
        norma43_conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_id="aeb_norma43",
            institution_name="Cajamar Norma 43",
            provider=BankConnection.Provider.NORMA43,
        )
        self.assertEqual(norma43_conn.provider, "NORMA43")
        self.assertIsNone(norma43_conn.oauth_reference)

        expires = timezone.now() + datetime.timedelta(days=180)
        today = timezone.localdate()
        gc_conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_id="BBVA_BBVAESMM",
            institution_name="BBVA Empresas",
            provider=BankConnection.Provider.GOCARDLESS,
            external_connection_id="req-gc-999",
            agreement_id="eua-gc-123",
            account_ids=["acc-1", "acc-2"],
            oauth_reference="oauth-ref-unique-001",
            daily_sync_count=3,
            daily_sync_date=today,
            expires_at=expires,
        )
        gc_conn.refresh_from_db()
        self.assertEqual(gc_conn.provider, "GOCARDLESS")
        self.assertEqual(gc_conn.external_connection_id, "req-gc-999")
        self.assertEqual(gc_conn.agreement_id, "eua-gc-123")
        self.assertEqual(gc_conn.account_ids, ["acc-1", "acc-2"])
        self.assertEqual(gc_conn.oauth_reference, "oauth-ref-unique-001")
        self.assertEqual(gc_conn.daily_sync_count, 3)
        self.assertEqual(gc_conn.daily_sync_date, today)
        self.assertEqual(gc_conn.expires_at, expires)

        # oauth_reference duplicado no nulo debe fallar por unicidad
        with self.assertRaises(IntegrityError), transaction.atomic():
            BankConnection.objects.create(
                restaurant=self.restaurant,
                institution_id="SANTANDER_BSCHESMM",
                institution_name="Santander",
                provider=BankConnection.Provider.GOCARDLESS,
                oauth_reference="oauth-ref-unique-001",
            )

    def test_bank_transaction_new_fields_and_scoped_unique_constraint(self):
        conn_a = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_id="ins_a",
            institution_name="Banco A",
            provider=BankConnection.Provider.GOCARDLESS,
        )
        conn_b = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_id="ins_b",
            institution_name="Banco B",
            provider=BankConnection.Provider.NORMA43,
        )

        tx_a = BankTransaction.objects.create(
            connection=conn_a,
            plaid_transaction_id="shared-bank-ref-001",
            date=datetime.date(2026, 11, 15),
            amount=Decimal("-125.40"),
            name="Pago Makro",
            raw_remittance_info="FACTURA MAKRO 2026/9912 REF SEPA",
            source_hash="a" * 64,
        )
        self.assertFalse(tx_a.is_removed)
        self.assertEqual(tx_a.raw_remittance_info, "FACTURA MAKRO 2026/9912 REF SEPA")
        self.assertEqual(tx_a.source_hash, "a" * 64)

        tx_a.is_removed = True
        tx_a.save(update_fields=["is_removed"])
        tx_a.refresh_from_db()
        self.assertTrue(tx_a.is_removed)

        # Dos conexiones distintas SÍ pueden tener el mismo plaid_transaction_id
        tx_b = BankTransaction.objects.create(
            connection=conn_b,
            plaid_transaction_id="shared-bank-ref-001",
            date=datetime.date(2026, 11, 15),
            amount=Decimal("-80.00"),
            name="Pago Cafés",
        )
        self.assertEqual(tx_b.connection_id, conn_b.id)

        # Misma conexión + mismo plaid_transaction_id -> IntegrityError
        with self.assertRaises(IntegrityError), transaction.atomic():
            BankTransaction.objects.create(
                connection=conn_a,
                plaid_transaction_id="shared-bank-ref-001",
                date=datetime.date(2026, 11, 16),
                amount=Decimal("-10.00"),
                name="Duplicado misma conexión",
            )

    def test_invoice_new_dedup_and_fiscal_fields(self):
        inv = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Proveedor Nuevo",
        )
        self.assertEqual(inv.file_sha256, "")
        self.assertEqual(inv.recipient_tax_id, "")
        self.assertEqual(inv.tax_match_status, "MISSING_RECIPIENT")
        self.assertEqual(inv.document_type, "INVOICE")

        inv.file_sha256 = "f" * 64
        inv.recipient_tax_id = "B12345678"
        inv.tax_match_status = Invoice.TaxMatchStatus.MATCH
        inv.document_type = Invoice.DocumentType.DELIVERY_NOTE
        inv.save()
        inv.refresh_from_db()
        self.assertEqual(inv.file_sha256, "f" * 64)
        self.assertEqual(inv.recipient_tax_id, "B12345678")
        self.assertEqual(inv.tax_match_status, "MATCH")
        self.assertEqual(inv.document_type, "DELIVERY_NOTE")

    def test_invoice_immutability_error_inherits_validation_error(self):
        self.assertTrue(issubclass(InvoiceImmutabilityError, ValidationError))

    def test_invoice_instance_delete_blocks_processed_and_merged(self):
        processed = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Procesada",
            status=Invoice.Status.PROCESSED,
            is_merged=False,
        )
        merged = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Fusionada",
            status=Invoice.Status.PENDING_OCR,
            is_merged=True,
        )

        with self.assertRaises(InvoiceImmutabilityError):
            processed.delete()
        self.assertTrue(Invoice.objects.filter(pk=processed.pk).exists())

        with self.assertRaises(InvoiceImmutabilityError):
            merged.delete()
        self.assertTrue(Invoice.objects.filter(pk=merged.pk).exists())

        # Intento de bypass mutando el estado solo en memoria antes de .delete()
        processed.status = Invoice.Status.ERROR
        with self.assertRaises(InvoiceImmutabilityError):
            processed.delete()
        self.assertTrue(Invoice.objects.filter(pk=processed.pk).exists())

    def test_invoice_instance_and_queryset_delete_allow_pending_and_error_unmerged(self):
        pending = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Pendiente",
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )
        errored = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Error OCR",
            status=Invoice.Status.ERROR,
            is_merged=False,
        )

        pending.delete()
        self.assertFalse(Invoice.objects.filter(pk=pending.pk).exists())

        Invoice.objects.filter(pk=errored.pk).delete()
        self.assertFalse(Invoice.objects.filter(pk=errored.pk).exists())

    def test_invoice_queryset_delete_blocks_bulk_deletion_with_processed_or_merged(self):
        pending = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Pendiente en lote",
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )
        processed = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Procesada en lote",
            status=Invoice.Status.PROCESSED,
            is_merged=False,
        )
        merged = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Fusionada en lote",
            status=Invoice.Status.PENDING_OCR,
            is_merged=True,
        )

        # Un queryset mixto (pendiente + procesada) debe abortar completamente sin borrar ninguna
        with self.assertRaises(InvoiceImmutabilityError):
            Invoice.objects.filter(pk__in=[pending.pk, processed.pk]).delete()
        self.assertTrue(Invoice.objects.filter(pk=pending.pk).exists())
        self.assertTrue(Invoice.objects.filter(pk=processed.pk).exists())

        # QuerySet con factura is_merged=True bloqueado
        with self.assertRaises(InvoiceImmutabilityError):
            Invoice.objects.filter(pk=merged.pk).delete()
        self.assertTrue(Invoice.objects.filter(pk=merged.pk).exists())

        # Relación inversa restaurant.invoices también hereda InvoiceQuerySet
        with self.assertRaises(InvoiceImmutabilityError):
            invoices_rel: Any = getattr(self.restaurant, "invoices")  # noqa: B009
            invoices_rel.all().delete()
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant).count(), 3)

    def test_invoice_delete_and_pre_delete_lock_row_by_pk_without_filtering_status_in_where(self):
        pending = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Pendiente Lock PK",
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )
        with CaptureQueriesContext(connection) as ctx:
            pending.delete()

        # La consulta de bloqueo debe seleccionar status/is_merged filtrando SOLO por PK
        # (sin filtrar status='PROCESSED' en WHERE, para que Postgres adquiera el row-lock)
        select_queries = [
            q["sql"]
            for q in ctx.captured_queries
            if "finance_invoice" in q["sql"] and q["sql"].lstrip().upper().startswith("SELECT")
        ]
        self.assertTrue(select_queries, msg="Debe ejecutarse una consulta SELECT de verificación por PK.")
        pk_lock_queries = [
            sql
            for sql in select_queries
            if "status" in sql and "is_merged" in sql and "PROCESSED" not in sql
        ]
        self.assertTrue(
            pk_lock_queries,
            msg=f"La consulta de bloqueo no debe filtrar status='PROCESSED' en WHERE: {select_queries}",
        )

        # Verificar que el helper único existe y bloquea snapshots obsoletos
        from finance.models import _assert_invoice_mutable_locked

        processed = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Procesada Helper",
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )
        stale = Invoice.objects.get(pk=processed.pk)
        Invoice.objects.filter(pk=processed.pk).update(status=Invoice.Status.PROCESSED)
        with self.assertRaises(InvoiceImmutabilityError), transaction.atomic():
            _assert_invoice_mutable_locked(Invoice, stale, "default")

    def test_vuln01_cascade_and_base_manager_delete_blocked_for_immutable_invoices(self):
        processed = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Proveedor Cascade Procesada",
            status=Invoice.Status.PROCESSED,
            is_merged=False,
        )

        # 1) restaurant.delete() (CASCADE) bloqueado con factura PROCESSED
        with self.assertRaises(InvoiceImmutabilityError), transaction.atomic():
            self.restaurant.delete()
        self.assertTrue(Restaurant.objects.filter(pk=self.restaurant.pk).exists())
        self.assertTrue(Invoice.objects.filter(pk=processed.pk).exists())

        # 2) Invoice._base_manager.filter(...).delete() bloqueado
        with self.assertRaises(InvoiceImmutabilityError), transaction.atomic():
            Invoice._base_manager.filter(pk=processed.pk).delete()
        self.assertTrue(Invoice.objects.filter(pk=processed.pk).exists())

        # 3) Mismo bloqueo para restaurante con factura is_merged=True (aún PENDING_OCR)
        owner_m = CustomUser.objects.create_user(
            email="cascade_merged@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        resto_m = Restaurant.objects.create(name="Resto Merged Cascade", owner=owner_m, is_pro=True)
        merged = Invoice.objects.create(
            restaurant=resto_m,
            supplier="Proveedor Merged",
            status=Invoice.Status.PENDING_OCR,
            is_merged=True,
        )
        with self.assertRaises(InvoiceImmutabilityError), transaction.atomic():
            resto_m.delete()
        self.assertTrue(Restaurant.objects.filter(pk=resto_m.pk).exists())
        self.assertTrue(Invoice.objects.filter(pk=merged.pk).exists())

        with self.assertRaises(InvoiceImmutabilityError), transaction.atomic():
            Invoice._base_manager.filter(pk=merged.pk).delete()
        self.assertTrue(Invoice.objects.filter(pk=merged.pk).exists())

        # 4) Restaurante SIN facturas inmutables (solo PENDING_OCR no fusionada) SÍ puede borrarse
        owner_clean = CustomUser.objects.create_user(
            email="cascade_clean@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        resto_clean = Restaurant.objects.create(
            name="Resto Clean Cascade", owner=owner_clean, is_pro=True
        )
        pending_clean = Invoice.objects.create(
            restaurant=resto_clean,
            supplier="Pendiente Editable",
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )
        resto_clean.delete()
        self.assertFalse(Restaurant.objects.filter(pk=resto_clean.pk).exists())
        self.assertFalse(Invoice.objects.filter(pk=pending_clean.pk).exists())

    def test_vuln01_delete_restaurant_endpoint_returns_403_anti_hermes(self):
        processed = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Proveedor API Cascade",
            status=Invoice.Status.PROCESSED,
            is_merged=False,
        )
        client = APIClient()
        client.force_authenticate(user=self.owner)

        resp = client.delete(f"/api/v1/auth/restaurant/{self.restaurant.id}/")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(resp.json().get("code"), "anti_hermes_immutable")
        self.assertIn("error", resp.json())
        self.assertTrue(Restaurant.objects.filter(pk=self.restaurant.pk).exists())
        self.assertTrue(Invoice.objects.filter(pk=processed.pk).exists())

        # AdminRestaurantViewSet tampoco puede borrar restaurante con factura inmutable
        admin = CustomUser.objects.create_user(
            email="admin_cascade@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
            is_staff=True,
            is_superuser=True,
        )
        client.force_authenticate(user=admin)
        admin_resp = client.delete(f"/api/v1/auth/admin/users/{self.restaurant.id}/")
        self.assertEqual(admin_resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(admin_resp.json().get("code"), "anti_hermes_immutable")
        self.assertTrue(Restaurant.objects.filter(pk=self.restaurant.pk).exists())
        self.assertTrue(CustomUser.objects.filter(pk=self.owner.pk).exists())
        self.assertTrue(Invoice.objects.filter(pk=processed.pk).exists())

        # Restaurante sin facturas inmutables SÍ se elimina por API (204)
        owner_ok = CustomUser.objects.create_user(
            email="resto_del_ok@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        resto_ok = Restaurant.objects.create(name="Resto Deletable", owner=owner_ok, is_pro=True)
        client.force_authenticate(user=owner_ok)
        ok_resp = client.delete(f"/api/v1/auth/restaurant/{resto_ok.id}/")
        self.assertEqual(ok_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Restaurant.objects.filter(pk=resto_ok.pk).exists())

    def test_vuln03_banking_transactions_and_metrics_exclude_is_removed_rows(self):
        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_id="ins_soft_del",
            institution_name="BBVA SoftDelete",
            is_active=True,
            status=BankConnection.Status.LINKED,
        )
        today = timezone.localdate()
        active_tx = BankTransaction.objects.create(
            connection=conn,
            plaid_transaction_id="tx_visible_1",
            date=today,
            amount=Decimal("200.00"),
            currency="EUR",
            name="Ingreso Real",
            is_removed=False,
        )
        BankTransaction.objects.create(
            connection=conn,
            plaid_transaction_id="tx_removed_1",
            date=today,
            amount=Decimal("999.00"),
            currency="EUR",
            name="Movimiento Eliminado Lógicamente",
            is_removed=True,
        )

        client = APIClient()
        client.force_authenticate(user=self.owner)

        tx_resp = client.get("/api/v1/finance/banking/transactions/")
        self.assertEqual(tx_resp.status_code, status.HTTP_200_OK)
        tx_ids = [item["plaid_transaction_id"] for item in tx_resp.json()]
        self.assertEqual(tx_ids, ["tx_visible_1"])

        metrics_resp = client.get("/api/v1/finance/metrics/")
        self.assertEqual(metrics_resp.status_code, status.HTTP_200_OK)
        metrics_data = metrics_resp.json()
        self.assertTrue(metrics_data["has_bank_data"])
        self.assertEqual(metrics_data["current_balance"], 200.0)

        # Si TODAS las transacciones están marcadas is_removed=True, tampoco cuentan como datos bancarios
        active_tx.is_removed = True
        active_tx.save(update_fields=["is_removed"])

        tx_empty = client.get("/api/v1/finance/banking/transactions/")
        self.assertEqual(tx_empty.status_code, status.HTTP_200_OK)
        self.assertEqual(tx_empty.json(), [])

        metrics_empty = client.get("/api/v1/finance/metrics/")
        self.assertEqual(metrics_empty.status_code, status.HTTP_200_OK)
        empty_data = metrics_empty.json()
        self.assertFalse(empty_data["has_bank_data"])
        self.assertFalse(empty_data["has_audit_data"])
        self.assertEqual(empty_data["current_balance"], 0.0)
        self.assertIsNone(empty_data["fiscal_health_score"])

    def test_ai_core_services_exclude_is_removed_bank_transactions(self):
        conn = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_id="ins_ai_core_soft",
            institution_name="Santander AI Core",
            is_active=True,
            status=BankConnection.Status.LINKED,
        )
        today = timezone.localdate()
        active_tx = BankTransaction.objects.create(
            connection=conn,
            plaid_transaction_id="tx_ai_visible",
            date=today,
            amount=Decimal("200.00"),
            currency="EUR",
            name="Ingreso Real AI",
            is_removed=False,
        )
        BankTransaction.objects.create(
            connection=conn,
            plaid_transaction_id="tx_ai_removed",
            date=today,
            amount=Decimal("999.00"),
            currency="EUR",
            name="Ingreso Eliminado Lógicamente AI",
            is_removed=True,
        )

        # 1) MetricsService._compute_cash_balance excluye is_removed=True
        cash_balance = MetricsService._compute_cash_balance(self.restaurant, [])
        self.assertEqual(cash_balance, 200.0)

        # 2) CFOToolRegistry.query_bank_cashflow_and_reconciliation excluye is_removed=True
        cfo_bank = CFOToolRegistry.query_bank_cashflow_and_reconciliation(
            self.restaurant, days=30, actor_role="OWNER"
        )
        self.assertEqual(cfo_bank["total_transactions"], 1)
        self.assertEqual(cfo_bank["net_balance"], "200.00")

        # 3) DataAvailabilityManifest excluye is_removed=True
        manifest = DataAvailabilityManifest.for_restaurant(self.restaurant, actor_role="OWNER")
        self.assertEqual(manifest.bank_tx_count, 1)

        # Si TODAS se marcan is_removed=True -> 0 transacciones y saldo 0.0
        active_tx.is_removed = True
        active_tx.save(update_fields=["is_removed"])
        self.assertEqual(MetricsService._compute_cash_balance(self.restaurant, []), 0.0)
        cfo_empty = CFOToolRegistry.query_bank_cashflow_and_reconciliation(
            self.restaurant, days=30, actor_role="OWNER"
        )
        self.assertEqual(cfo_empty["total_transactions"], 0)
        self.assertEqual(cfo_empty["net_balance"], "0.00")
        manifest_empty = DataAvailabilityManifest.for_restaurant(
            self.restaurant, actor_role="OWNER"
        )
        self.assertEqual(manifest_empty.bank_tx_count, 0)


class InvoiceBinaryDeduplicationTests(APITestCase):
    """[S1-F2-03] Deduplicación binaria `file_sha256` pre-OCR en Web y WhatsApp."""

    WEB_UPLOAD_URL = "/api/v1/finance/invoices/upload/"
    WA_UPLOAD_URL = "/api/v1/finance/invoices/whatsapp-upload/"
    HMAC_SECRET = "dedup-whatsapp-hmac-secret-2026"

    @classmethod
    def setUpClass(cls):
        cls._media_root = tempfile.mkdtemp(prefix="simbionte-dedup-media-")
        cls._media_override = override_settings(MEDIA_ROOT=cls._media_root)
        cls._media_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._media_override.disable()
        shutil.rmtree(cls._media_root, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.api_client: Any = APIClient()
        self.client: Any = self.api_client
        self.owner_a = CustomUser.objects.create_user(
            email="dedup_a@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34 611 223 344",
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_a = Restaurant.objects.create(
            name="Resto Dedup A",
            owner=self.owner_a,
            tax_id="B11111111",
            is_pro=True,
        )
        self.owner_b = CustomUser.objects.create_user(
            email="dedup_b@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            phone="+34 699 887 766",
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_b = Restaurant.objects.create(
            name="Resto Dedup B",
            owner=self.owner_b,
            tax_id="B22222222",
            is_pro=True,
        )

    @staticmethod
    def _signed_headers(
        raw_body: bytes,
        secret: str,
        *,
        ts: int | None = None,
    ) -> dict[str, str]:
        ts_val = str(int(time.time()) if ts is None else ts)
        evt_val = f"evt-dedup-{uuid.uuid4().hex[:16]}"
        sig = hmac.new(
            secret.encode(),
            f"{ts_val}.".encode() + raw_body,
            hashlib.sha256,
        ).hexdigest()
        return {
            "HTTP_X_SIMBIONTE_TIMESTAMP": ts_val,
            "HTTP_X_SIMBIONTE_EVENT_ID": evt_val,
            "HTTP_X_SIMBIONTE_SIGNATURE": f"sha256={sig}",
        }

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-1"), True))
    def test_web_upload_persists_sha256_and_full_file_content(self, mock_delay):
        pdf_bytes = b"%PDF-1.4\nFactura original completa con contenido binario 12345"
        expected_sha = hashlib.sha256(pdf_bytes).hexdigest()

        self.api_client.force_authenticate(user=self.owner_a)
        resp = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("factura_01.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )

        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED, msg=resp.data)
        invoice = Invoice.objects.get(id=resp.data["invoice_id"])
        self.assertEqual(invoice.file_sha256, expected_sha)

        # Verificar que seek(0) se ejecutó tras calcular SHA-256 y Django guardó el fichero íntegro
        self.assertIsNotNone(invoice.file)
        stored_file_a = invoice.file
        if stored_file_a is not None:
            with stored_file_a.open("rb") as stored_file:
                self.assertEqual(stored_file.read(), pdf_bytes)

        mock_delay.assert_called_once_with(process_invoice_ocr, str(invoice.id))

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-dup"), True))
    def test_web_upload_duplicate_returns_200_without_consuming_quota_or_enqueuing_ocr(
        self,
        mock_delay,
    ):
        pdf_bytes = b"%PDF-1.4\nFactura repetida misma huella binaria"
        self.api_client.force_authenticate(user=self.owner_a)

        first = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("orig.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(first.status_code, status.HTTP_202_ACCEPTED)
        first_id = first.data["invoice_id"]
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.assertEqual(ProcessingUsage.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.assertEqual(mock_delay.call_count, 1)

        # Subida duplicada con distinto nombre de archivo pero mismos bytes exactos
        second = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("copia_otra.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(second.status_code, status.HTTP_200_OK, msg=second.data)
        self.assertEqual(second.data["status"], "duplicate")
        self.assertTrue(second.data["duplicate"])
        self.assertEqual(second.data["duplicate_of_id"], first_id)
        self.assertEqual(second.data["id"], first_id)
        self.assertEqual(second.data["invoice_id"], first_id)

        # Sin nuevo Invoice, sin cuota adicional, sin nueva tarea Celery
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.assertEqual(ProcessingUsage.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.restaurant_a.refresh_from_db()
        self.assertEqual(self.restaurant_a.current_invoice_count, 1)
        self.assertEqual(mock_delay.call_count, 1)

    @override_settings(
        FAIR_USE_ENFORCEMENT="enforce",
        PLAN_LIMITS={"PRO": {"max_locals": 1, "max_invoices_per_month": 1}},
    )
    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-quota"), True))
    def test_web_upload_duplicate_checked_before_fair_use_quota_enforcement(self, mock_delay):
        pdf_bytes = b"%PDF-1.4\nFactura que agota cuota 1/1"
        other_bytes = b"%PDF-1.4\nFactura nueva distinta tras agotar cuota"
        self.api_client.force_authenticate(user=self.owner_a)

        first = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("f1.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(first.status_code, status.HTTP_202_ACCEPTED)

        # Re-subir el MISMO archivo con cuota agotada devuelve 200 duplicate (antes de fair_use)
        dup_resp = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("f1_dup.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(dup_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(dup_resp.data["duplicate"])
        self.assertEqual(mock_delay.call_count, 1)

        # Subir un archivo DISTINTO sí choca con cuota Fair Use -> 402
        over_quota = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("f2.pdf", other_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(over_quota.status_code, status.HTTP_402_PAYMENT_REQUIRED)

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-retry"), True))
    def test_web_upload_allows_retry_when_previous_invoice_failed_with_error(self, mock_delay):
        pdf_bytes = b"%PDF-1.4\nFactura con fallo previo reintentable"
        self.api_client.force_authenticate(user=self.owner_a)

        first = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("err.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(first.status_code, status.HTTP_202_ACCEPTED)
        inv1 = Invoice.objects.get(id=first.data["invoice_id"])
        inv1.status = Invoice.Status.ERROR
        inv1.save(update_fields=["status"])

        retry = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("err_retry.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(retry.status_code, status.HTTP_202_ACCEPTED)
        self.assertNotEqual(retry.data["invoice_id"], str(inv1.id))
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant_a).count(), 2)
        self.assertEqual(mock_delay.call_count, 2)

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-mt"), True))
    def test_web_upload_deduplication_is_strictly_isolated_per_restaurant(self, mock_delay):
        shared_pdf = b"%PDF-1.4\nMismo PDF subido por dos restaurantes distintos"

        self.api_client.force_authenticate(user=self.owner_a)
        resp_a = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("a.pdf", shared_pdf, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(resp_a.status_code, status.HTTP_202_ACCEPTED)

        self.api_client.force_authenticate(user=self.owner_b)
        resp_b = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("b.pdf", shared_pdf, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(resp_b.status_code, status.HTTP_202_ACCEPTED)
        self.assertNotEqual(resp_a.data["invoice_id"], resp_b.data["invoice_id"])
        self.assertEqual(mock_delay.call_count, 2)

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-wa"), True))
    def test_whatsapp_upload_deduplicates_across_json_multipart_and_web(self, mock_delay):
        pdf_bytes = b"%PDF-1.4\nFactura omnicanal WhatsApp + Web"
        expected_sha = hashlib.sha256(pdf_bytes).hexdigest()

        # 1) Primera subida vía WhatsApp JSON base64 -> 202
        payload_json = json.dumps(
            {
                "phone": "+34611223344",
                "filename": "wa_orig.pdf",
                "file_base64": base64.b64encode(pdf_bytes).decode("ascii"),
                "content_type": "application/pdf",
            }
        ).encode("utf-8")
        headers_1 = self._signed_headers(payload_json, self.HMAC_SECRET)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp_1 = self.api_client.post(
                self.WA_UPLOAD_URL,
                data=payload_json,
                content_type="application/json",
                **headers_1,
            )
        self.assertEqual(resp_1.status_code, status.HTTP_202_ACCEPTED, msg=resp_1.data)
        inv_id = resp_1.data["invoice_id"]
        inv = Invoice.objects.get(id=inv_id)
        self.assertEqual(inv.file_sha256, expected_sha)
        self.assertIsNotNone(inv.file)
        stored_file_b = inv.file
        if stored_file_b is not None:
            with stored_file_b.open("rb") as stored:
                self.assertEqual(stored.read(), pdf_bytes)
        self.assertEqual(ProcessingUsage.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.assertEqual(mock_delay.call_count, 1)

        # 2) Segunda subida idéntica vía WhatsApp multipart (nuevo event_id) -> 200 duplicate
        raw_mp = encode_multipart(
            BOUNDARY,
            {
                "phone": "+34611223344",
                "file": SimpleUploadedFile("wa_dup.pdf", pdf_bytes, content_type="application/pdf"),
            },
        )
        headers_2 = self._signed_headers(raw_mp, self.HMAC_SECRET)
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            resp_2 = self.api_client.post(
                self.WA_UPLOAD_URL,
                data=raw_mp,
                content_type=MULTIPART_CONTENT,
                **headers_2,
            )
        self.assertEqual(resp_2.status_code, status.HTTP_200_OK, msg=resp_2.data)
        self.assertEqual(resp_2.data["status"], "duplicate")
        self.assertTrue(resp_2.data["duplicate"])
        self.assertEqual(resp_2.data["duplicate_of_id"], inv_id)
        self.assertEqual(resp_2.data["invoice_id"], inv_id)
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.assertEqual(ProcessingUsage.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.assertEqual(mock_delay.call_count, 1)

        # 3) Tercera subida idéntica vía Web -> también detecta duplicado (cross-channel)
        self.api_client.force_authenticate(user=self.owner_a)
        resp_3 = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("web_dup.pdf", pdf_bytes, content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(resp_3.status_code, status.HTTP_200_OK)
        self.assertTrue(resp_3.data["duplicate"])
        self.assertEqual(resp_3.data["duplicate_of_id"], inv_id)
        self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.assertEqual(ProcessingUsage.objects.filter(restaurant=self.restaurant_a).count(), 1)
        self.assertEqual(mock_delay.call_count, 1)

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-wa-retry"), True))
    def test_whatsapp_upload_allows_retry_when_previous_invoice_is_error(self, mock_delay):
        pdf_bytes = b"%PDF-1.4\nFactura WhatsApp reintentable tras ERROR"
        payload = json.dumps(
            {
                "phone": "+34611223344",
                "filename": "wa_err.pdf",
                "file_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            }
        ).encode("utf-8")

        now_ts = int(time.time())
        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            r1 = self.api_client.post(
                self.WA_UPLOAD_URL,
                data=payload,
                content_type="application/json",
                **self._signed_headers(payload, self.HMAC_SECRET, ts=now_ts - 5),
            )
        self.assertEqual(r1.status_code, status.HTTP_202_ACCEPTED)
        inv1 = Invoice.objects.get(id=r1.data["invoice_id"])
        inv1.status = Invoice.Status.ERROR
        inv1.save(update_fields=["status"])

        with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
            r2 = self.api_client.post(
                self.WA_UPLOAD_URL,
                data=payload,
                content_type="application/json",
                **self._signed_headers(payload, self.HMAC_SECRET, ts=now_ts),
            )
        self.assertEqual(r2.status_code, status.HTTP_202_ACCEPTED)
        self.assertNotEqual(r2.data["invoice_id"], str(inv1.id))
        self.assertEqual(mock_delay.call_count, 2)

    @staticmethod
    def _list_media_files(root: str) -> list[str]:
        found: list[str] = []
        for dirpath, _dirnames, filenames in os.walk(root):
            for filename in filenames:
                found.append(os.path.join(dirpath, filename))
        return found

    @override_settings(
        FAIR_USE_ENFORCEMENT="enforce",
        PLAN_LIMITS={"PRO": {"max_locals": 1, "max_invoices_per_month": 0}},
    )
    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-402"), True))
    def test_402_quota_exceeded_leaves_zero_orphan_files_in_media_root_web_and_whatsapp(
        self,
        mock_delay,
    ):
        with tempfile.TemporaryDirectory(prefix="simbionte-402-media-") as isolated_media:
            with override_settings(MEDIA_ROOT=isolated_media):
                # 1) Web upload -> 402 y 0 ficheros escritos en MEDIA_ROOT
                self.api_client.force_authenticate(user=self.owner_a)
                web_pdf = SimpleUploadedFile(
                    "blocked_web.pdf",
                    b"%PDF-1.4\nFactura bloqueada por cuota web",
                    content_type="application/pdf",
                )
                r_web = self.api_client.post(
                    self.WEB_UPLOAD_URL, {"file": web_pdf}, format="multipart"
                )
                self.assertEqual(r_web.status_code, status.HTTP_402_PAYMENT_REQUIRED)
                self.assertEqual(self._list_media_files(isolated_media), [])
                self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant_a).count(), 0)

                # 2) WhatsApp upload -> 402 y 0 ficheros escritos en MEDIA_ROOT
                wa_bytes = b"%PDF-1.4\nFactura bloqueada por cuota whatsapp"
                raw_wa = json.dumps(
                    {
                        "phone": "+34611223344",
                        "filename": "blocked_wa.pdf",
                        "file_base64": base64.b64encode(wa_bytes).decode("ascii"),
                    }
                ).encode()
                with override_settings(N8N_WEBHOOK_HMAC_SECRET=self.HMAC_SECRET):
                    r_wa = self.api_client.post(
                        self.WA_UPLOAD_URL,
                        data=raw_wa,
                        content_type="application/json",
                        **self._signed_headers(raw_wa, self.HMAC_SECRET),
                    )
                self.assertEqual(r_wa.status_code, status.HTTP_402_PAYMENT_REQUIRED)
                self.assertEqual(self._list_media_files(isolated_media), [])
                self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant_a).count(), 0)
                mock_delay.assert_not_called()

    def test_storage_file_cleaned_up_when_transaction_fails_after_file_save(self):
        with tempfile.TemporaryDirectory(prefix="simbionte-rollback-media-") as isolated_media:
            with override_settings(MEDIA_ROOT=isolated_media):
                pdf_bytes = b"%PDF-1.4\nFactura que falla al hacer commit tras file.save"
                uploaded = SimpleUploadedFile(
                    "rollback_me.pdf", pdf_bytes, content_type="application/pdf"
                )
                expected_sha = hashlib.sha256(pdf_bytes).hexdigest()

                original_save = Invoice.save
                call_count = 0

                def failing_second_save(instance_self, *args, **kwargs):
                    nonlocal call_count
                    call_count += 1
                    # 1.ª llamada: Invoice.objects.create(...) sin file -> éxito
                    # 2.ª llamada: dentro de invoice.file.save(..., save=True) tras escribir a disco -> falla
                    if call_count >= 2:
                        raise DatabaseError("Simulated DB commit failure after storage write")
                    return original_save(instance_self, *args, **kwargs)

                with (
                    patch.object(Invoice, "save", autospec=True, side_effect=failing_second_save),
                    self.assertRaises(DatabaseError),
                ):
                    _create_invoice_with_dedup_and_quota(
                        restaurant=self.restaurant_a,
                        file_obj=uploaded,
                        file_sha256=expected_sha,
                        supplier="Proveedor Rollback",
                        source=Invoice.Source.MANUAL,
                    )

                self.assertEqual(call_count, 2)
                self.assertEqual(Invoice.objects.filter(restaurant=self.restaurant_a).count(), 0)
                self.assertEqual(
                    ProcessingUsage.objects.filter(restaurant=self.restaurant_a).count(), 0
                )
                self.assertEqual(self._list_media_files(isolated_media), [])

    @patch("finance.views.safe_celery_delay", return_value=(MagicMock(id="task-big"), True))
    def test_multichunk_upload_over_128kb_preserves_sha256_and_full_bytes(self, mock_delay):
        # > 128 KB para garantizar múltiples chunks (default chunk_size=64 KB en Django)
        large_pdf = b"%PDF-1.4\n" + (b"SIMBIONTE-CHUNK-DATA-" * 8000)
        self.assertGreater(len(large_pdf), 128 * 1024)
        expected_sha = hashlib.sha256(large_pdf).hexdigest()

        self.api_client.force_authenticate(user=self.owner_a)
        resp = self.api_client.post(
            self.WEB_UPLOAD_URL,
            {"file": SimpleUploadedFile("multichunk.pdf", large_pdf, content_type="application/pdf")},
            format="multipart",
        )

        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED, msg=resp.data)
        invoice = Invoice.objects.get(id=resp.data["invoice_id"])
        self.assertEqual(invoice.file_sha256, expected_sha)
        stored_file_c = invoice.file
        self.assertIsNotNone(stored_file_c)
        if stored_file_c is None:
            self.fail("invoice.file no debe ser None")
        with stored_file_c.open("rb") as stored_file:
            stored_bytes = stored_file.read()
        self.assertEqual(len(stored_bytes), len(large_pdf))
        self.assertEqual(stored_bytes, large_pdf)
        mock_delay.assert_called_once()

    def test_destroy_race_condition_returns_403_anti_hermes_instead_of_500(self):
        invoice = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Carrera OCR",
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )
        # Snapshot en memoria todavía PENDING_OCR mientras otro worker marca PROCESSED en BD
        stale_snapshot = Invoice.objects.get(pk=invoice.pk)
        Invoice.objects.filter(pk=invoice.pk).update(status=Invoice.Status.PROCESSED)

        self.api_client.force_authenticate(user=self.owner_a)
        # 1) Camino normal con bloqueo select_for_update -> 403
        resp_locked = self.api_client.delete(f"/api/v1/finance/invoices/{invoice.id}/")
        self.assertEqual(resp_locked.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(resp_locked.json().get("code"), "anti_hermes_immutable")
        self.assertTrue(Invoice.objects.filter(pk=invoice.pk).exists())

        # 2) Red de seguridad si un snapshot obsoleto alcanza perform_destroy -> Invoice.delete() -> 403
        with patch.object(InvoiceViewSet, "_get_locked_object", return_value=stale_snapshot):
            resp_fallback = self.api_client.delete(f"/api/v1/finance/invoices/{invoice.id}/")
        self.assertEqual(resp_fallback.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(resp_fallback.json().get("code"), "anti_hermes_immutable")
        self.assertTrue(Invoice.objects.filter(pk=invoice.pk).exists())

    def test_vuln02_patch_and_put_reject_newly_processed_or_merged_and_preserve_fields(self):
        inv_processed = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Proveedor Original A",
            total_amount=Decimal("120.00"),
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )
        inv_merged = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Proveedor Original B",
            total_amount=Decimal("85.50"),
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )

        # Transición concurrente en BD antes de ejecutar PATCH / PUT
        Invoice.objects.filter(pk=inv_processed.pk).update(status=Invoice.Status.PROCESSED)
        Invoice.objects.filter(pk=inv_merged.pk).update(is_merged=True)

        self.api_client.force_authenticate(user=self.owner_a)
        for inv, expected_status, expected_supplier, expected_total in (
            (inv_processed, Invoice.Status.PROCESSED, "Proveedor Original A", Decimal("120.00")),
            (inv_merged, Invoice.Status.PENDING_OCR, "Proveedor Original B", Decimal("85.50")),
        ):
            patch_resp = self.api_client.patch(
                f"/api/v1/finance/invoices/{inv.id}/",
                data={"supplier": "Manipulado PATCH", "total_amount": "1.00"},
                format="json",
            )
            self.assertEqual(patch_resp.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(patch_resp.json().get("code"), "anti_hermes_immutable")

            put_resp = self.api_client.put(
                f"/api/v1/finance/invoices/{inv.id}/",
                data={"supplier": "Manipulado PUT", "total_amount": "2.00"},
                format="json",
            )
            self.assertEqual(put_resp.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(put_resp.json().get("code"), "anti_hermes_immutable")

            inv.refresh_from_db()
            self.assertEqual(inv.status, expected_status)
            self.assertEqual(inv.supplier, expected_supplier)
            self.assertEqual(inv.total_amount, expected_total)

    def test_h17_queryset_update_and_model_save_enforce_anti_hermes_immutability(self):
        pending = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Pendiente Update",
            total_amount=Decimal("50.00"),
            status=Invoice.Status.PENDING_OCR,
            is_merged=False,
        )
        processed = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Procesada Inmutable",
            supplier_tax_id="B11111111",
            invoice_number="F-100",
            date=datetime.date(2026, 11, 10),
            subtotal_amount=Decimal("100.00"),
            tax_amount=Decimal("10.00"),
            total_amount=Decimal("110.00"),
            currency="EUR",
            status=Invoice.Status.PROCESSED,
            source=Invoice.Source.MANUAL,
            is_merged=False,
        )
        merged = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Fusionada Inmutable",
            total_amount=Decimal("75.00"),
            status=Invoice.Status.PENDING_OCR,
            is_merged=True,
        )

        # 1) QuerySet.update() bloqueado en PROCESSED y en is_merged=True
        with self.assertRaises(InvoiceImmutabilityError):
            Invoice.objects.filter(pk=processed.pk).update(supplier="Hack")
        with self.assertRaises(InvoiceImmutabilityError):
            Invoice.objects.filter(pk=merged.pk).update(total_amount=Decimal("1.00"))
        with self.assertRaises(InvoiceImmutabilityError):
            Invoice.objects.filter(pk__in=[pending.pk, processed.pk]).update(supplier="Lote")
        with self.assertRaises(InvoiceImmutabilityError):
            Invoice._base_manager.filter(pk=processed.pk).update(status=Invoice.Status.ERROR)

        # QuerySet.update() permitido en filas pendientes no fusionadas
        Invoice.objects.filter(pk=pending.pk).update(supplier="Pendiente Editada")
        pending.refresh_from_db()
        self.assertEqual(pending.supplier, "Pendiente Editada")

        # 2) Invoice.save() bloquea mutación de campos fiscales/identidad en PROCESSED e is_merged=True
        for field_name, new_val in (
            ("supplier", "Alterado"),
            ("supplier_tax_id", "B99999999"),
            ("invoice_number", "F-HACK"),
            ("date", datetime.date(2026, 1, 1)),
            ("subtotal_amount", Decimal("1.00")),
            ("tax_amount", Decimal("0.00")),
            ("total_amount", Decimal("1.00")),
            ("currency", "USD"),
            ("file_sha256", "a" * 64),
            ("status", Invoice.Status.ERROR),
            ("source", Invoice.Source.TPV),
            ("restaurant_id", self.restaurant_b.pk),
            ("document_type", Invoice.DocumentType.OTHER),
            ("recipient_tax_id", "B00000000"),
            ("tax_match_status", Invoice.TaxMatchStatus.MISMATCH),
        ):
            fresh = Invoice.objects.get(pk=processed.pk)
            setattr(fresh, field_name, new_val)
            with self.assertRaises(InvoiceImmutabilityError, msg=f"Debió bloquear save() en {field_name}"):
                fresh.save()

        # También impide deshacer is_merged=True -> False
        merged_fresh = Invoice.objects.get(pk=merged.pk)
        merged_fresh.is_merged = False
        with self.assertRaises(InvoiceImmutabilityError):
            merged_fresh.save()

        # 3) Permite actualización controlada de metadato de conciliación (is_merged=False -> True)
        processed_reconcile = Invoice.objects.get(pk=processed.pk)
        processed_reconcile.is_merged = True
        processed_reconcile.save(update_fields=["is_merged"])
        processed.refresh_from_db()
        self.assertTrue(processed.is_merged)

        # 4) QuerySet.update() permite únicamente conciliación no fiscal (is_merged=True) sobre PROCESSED,
        # pero bloquea is_merged=False o cualquier campo fiscal/identidad o kwargs vacío
        processed_qs = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Procesada QS Conciliación",
            total_amount=Decimal("60.00"),
            status=Invoice.Status.PROCESSED,
            is_merged=False,
        )
        Invoice.objects.filter(pk=processed_qs.pk).update(is_merged=True)
        processed_qs.refresh_from_db()
        self.assertTrue(processed_qs.is_merged)
        with self.assertRaises(InvoiceImmutabilityError):
            Invoice.objects.filter(pk=processed_qs.pk).update(is_merged=False)
        with self.assertRaises(InvoiceImmutabilityError):
            Invoice.objects.filter(pk=processed_qs.pk).update()

        # 5) Fusión híbrida permitida (TPV PROCESSED -> HYBRID + is_merged=True + supplier),
        # manteniendo bloqueados los campos fiscales y supplier cuando origen no es TPV
        tpv_inv = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="TPV POS",
            total_amount=Decimal("90.00"),
            status=Invoice.Status.PROCESSED,
            source=Invoice.Source.TPV,
            is_merged=False,
        )
        tpv_bad_fiscal = Invoice.objects.get(pk=tpv_inv.pk)
        tpv_bad_fiscal.source = Invoice.Source.HYBRID
        tpv_bad_fiscal.is_merged = True
        tpv_bad_fiscal.supplier = "Proveedor Real S.L."
        tpv_bad_fiscal.total_amount = Decimal("1.00")
        with self.assertRaises(InvoiceImmutabilityError):
            tpv_bad_fiscal.save()

        tpv_ok = Invoice.objects.get(pk=tpv_inv.pk)
        tpv_ok.source = Invoice.Source.HYBRID
        tpv_ok.is_merged = True
        tpv_ok.supplier = "Proveedor Real S.L."
        tpv_ok.save()
        tpv_inv.refresh_from_db()
        self.assertTrue(tpv_inv.is_merged)
        self.assertEqual(tpv_inv.source, Invoice.Source.HYBRID)
        self.assertEqual(tpv_inv.supplier, "Proveedor Real S.L.")

        manual_inv = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Manual Original",
            total_amount=Decimal("90.00"),
            status=Invoice.Status.PROCESSED,
            source=Invoice.Source.MANUAL,
            is_merged=False,
        )
        manual_bad_supplier = Invoice.objects.get(pk=manual_inv.pk)
        manual_bad_supplier.source = Invoice.Source.HYBRID
        manual_bad_supplier.is_merged = True
        manual_bad_supplier.supplier = "Otro Proveedor"
        with self.assertRaises(InvoiceImmutabilityError):
            manual_bad_supplier.save()

        manual_ok = Invoice.objects.get(pk=manual_inv.pk)
        manual_ok.source = Invoice.Source.HYBRID
        manual_ok.is_merged = True
        manual_ok.save()
        manual_inv.refresh_from_db()
        self.assertTrue(manual_inv.is_merged)
        self.assertEqual(manual_inv.source, Invoice.Source.HYBRID)

    def test_h17_invoice_viewset_blocks_processing_status_with_409(self):
        processing_inv = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="En OCR",
            status=Invoice.Status.PROCESSING,
            is_merged=False,
        )
        self.api_client.force_authenticate(user=self.owner_a)

        patch_res = self.api_client.patch(
            f"/api/v1/finance/invoices/{processing_inv.id}/",
            data={"supplier": "Cambio durante OCR"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(patch_res.json().get("code"), "invoice_processing")

        del_res = self.api_client.delete(f"/api/v1/finance/invoices/{processing_inv.id}/")
        self.assertEqual(del_res.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(del_res.json().get("code"), "invoice_processing")
        self.assertTrue(Invoice.objects.filter(pk=processing_inv.pk).exists())
