# ruff: noqa: S105, S106
import io
from decimal import Decimal
from typing import Any, cast
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from finance.models import BankConnection, BankTransaction, Invoice
from finance.serializers import InvoiceUploadSerializer
from users.models import CustomUser, Restaurant
from utils.crypto import decrypt_value, encrypt_value


class CryptoUtilTests(TestCase):
    def test_encrypt_decrypt_cycle(self):
        plain = "access-sandbox-secret-token-123"
        encrypted = encrypt_value(plain)
        self.assertNotEqual(plain, encrypted)
        decrypted = decrypt_value(encrypted)
        self.assertEqual(plain, decrypted)

    def test_bank_connection_token_property_encryption(self):
        owner = CustomUser.objects.create_user(
            email="crypto_test@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        restaurant = Restaurant.objects.create(name="Resto Crypto", owner=owner)
        connection = BankConnection.objects.create(
            restaurant=restaurant,
            institution_id="ins_test",
            institution_name="BBVA Test",
        )
        connection.access_token = "plaid-secret-token-999"
        connection.save()

        # Re-fetch from DB
        fresh_conn = BankConnection.objects.get(id=connection.id)
        # Raw column is encrypted
        self.assertNotEqual(fresh_conn.encrypted_access_token, b"plaid-secret-token-999")
        # Property decrypts correctly
        self.assertEqual(fresh_conn.access_token, "plaid-secret-token-999")


class InvoiceUploadSerializerTests(TestCase):
    def test_reject_unsupported_file_extension(self):
        file = SimpleUploadedFile("malicious.exe", b"binary content", content_type="application/octet-stream")
        serializer = InvoiceUploadSerializer(data={"file": file})
        self.assertFalse(serializer.is_valid())
        self.assertIn("file", serializer.errors)

    def test_reject_oversized_file(self):
        big_bytes = b"0" * (16 * 1024 * 1024)  # 16 MB
        file = SimpleUploadedFile("huge.pdf", big_bytes, content_type="application/pdf")
        serializer = InvoiceUploadSerializer(data={"file": file})
        self.assertFalse(serializer.is_valid())
        self.assertIn("file", serializer.errors)

    def test_accept_valid_pdf(self):
        file = SimpleUploadedFile("factura.pdf", b"%PDF-1.4 test invoice", content_type="application/pdf")
        serializer = InvoiceUploadSerializer(data={"file": file})
        self.assertTrue(serializer.is_valid(), msg=serializer.errors)
        self.assertEqual(file.tell(), 0)

    def test_accept_valid_images_magic_bytes_and_reset_pointer(self):
        valid_files = [
            ("ticket.jpg", b"\xff\xd8\xff\xe0\x00\x10JFIF", "image/jpeg"),
            ("ticket.jpeg", b"\xff\xd8\xff\xe1\x00\x10Exif", "image/jpeg"),
            ("ticket.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "image/png"),
            ("ticket.webp", b"RIFF\x24\x00\x00\x00WEBPVP8 ", "image/webp"),
        ]
        for filename, content, content_type in valid_files:
            uploaded = SimpleUploadedFile(filename, content, content_type=content_type)
            serializer = InvoiceUploadSerializer(data={"file": uploaded})
            self.assertTrue(serializer.is_valid(), msg=f"{filename}: {serializer.errors}")
            self.assertEqual(uploaded.tell(), 0)

    def test_reject_spoofed_magic_bytes_for_allowed_extensions(self):
        spoofed_files = [
            ("fake.pdf", b"<html>not a pdf</html>", "application/pdf"),
            ("fake.pdf", b"\x89PNG\r\n\x1a\nPNG_AS_PDF", "application/pdf"),
            ("fake.jpg", b"%PDF-1.4 disguised as jpg", "image/jpeg"),
            ("fake.jpeg", b"MZ\x90\x00executable", "image/jpeg"),
            ("fake.png", b"\xff\xd8\xff\xe0jpeg_as_png", "image/png"),
            ("fake.webp", b"RIFF\x24\x00\x00\x00WAVEfmt ", "image/webp"),
            ("empty.pdf", b"", "application/pdf"),
        ]
        for filename, content, content_type in spoofed_files:
            uploaded = SimpleUploadedFile(filename, content, content_type=content_type)
            serializer = InvoiceUploadSerializer(data={"file": uploaded})
            self.assertFalse(serializer.is_valid(), msg=f"{filename} debería ser rechazado")
            self.assertIn("file", serializer.errors)
            self.assertEqual(uploaded.tell(), 0)


class SyncAllBanksCommandTests(TestCase):
    @patch("finance.services.plaid_service.sync_transactions_for_connection")
    def test_sync_all_banks_command(self, mock_sync):
        mock_sync.return_value = {"added": 2, "modified": 1, "removed": 0}
        owner = CustomUser.objects.create_user(
            email="bank_sync@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        restaurant = Restaurant.objects.create(name="Resto Sync", owner=owner)
        BankConnection.objects.create(
            restaurant=restaurant,
            institution_id="ins_1",
            institution_name="Santander",
            is_active=True,
        )
        out = io.StringIO()
        call_command("sync_all_banks", stdout=out)
        self.assertIn("REPORTE FINAL", out.getvalue())
        self.assertTrue(mock_sync.called)


class FinanceMetricsViewTests(TestCase):
    def test_finance_metrics_cashflow_history(self):
        from datetime import timedelta

        from rest_framework import status
        from rest_framework.test import APIRequestFactory, force_authenticate

        from finance.views_banking import FinanceMetricsView

        factory = APIRequestFactory()
        owner = CustomUser.objects.create_user(
            email="metrics_tester@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
        )
        restaurant = Restaurant.objects.create(name="Resto Metrics", owner=owner, is_pro=True)
        connection = BankConnection.objects.create(
            restaurant=restaurant,
            institution_id="ins_test_1",
            institution_name="BBVA Metrics",
            is_active=True,
            status=BankConnection.Status.LINKED,
        )

        today = timezone.now().date()
        BankTransaction.objects.create(
            connection=connection,
            plaid_transaction_id="tx_1",
            date=today - timedelta(days=2),
            amount=Decimal("-150.00"),
            currency="EUR",
            name="Proveedor Carnes",
        )
        BankTransaction.objects.create(
            connection=connection,
            plaid_transaction_id="tx_2",
            date=today - timedelta(days=1),
            amount=Decimal("350.00"),
            currency="EUR",
            name="Cierre TPV",
        )

        view = FinanceMetricsView.as_view()
        req = factory.get("/api/v1/finance/metrics/")
        force_authenticate(req, user=owner)
        res = view(req)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertIn("active_integrations", res.data)
        self.assertIn("current_balance", res.data)
        self.assertIn("cashflow_history", res.data)
        self.assertEqual(len(res.data["cashflow_history"]), 31)
        self.assertIn("fiscal_health_score", res.data)


class SafeDecimalAndBankingConnectionsTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIRequestFactory
        self.factory = APIRequestFactory()
        self.owner = CustomUser.objects.create_user(
            email="banking_user@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
            subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
        )
        self.restaurant = Restaurant.objects.create(name="Resto Banking", owner=self.owner, is_pro=True)
        self.connection = BankConnection.objects.create(
            restaurant=self.restaurant,
            institution_id="ins_test_bbva",
            institution_name="BBVA ES",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )

    def test_safe_decimal_function(self):
        from finance.tasks import _safe_decimal
        self.assertEqual(_safe_decimal(None), None)
        self.assertEqual(_safe_decimal("", default=Decimal("0.00")), Decimal("0.00"))
        self.assertEqual(_safe_decimal("invalid", default=Decimal("1.0")), Decimal("1.0"))
        self.assertEqual(_safe_decimal(12.5), Decimal("12.5"))
        self.assertEqual(_safe_decimal("45.67"), Decimal("45.67"))

    def test_banking_connections_view_list_and_detail(self):
        from rest_framework import status
        from rest_framework.test import force_authenticate

        from finance.views_banking import BankingConnectionsView

        view = BankingConnectionsView.as_view()

        # 1. Test List
        req_list = self.factory.get("/api/v1/finance/banking/connections/")
        force_authenticate(req_list, user=self.owner)
        res_list = view(req_list)
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_list.data), 1)
        self.assertEqual(res_list.data[0]["status"], "linked")

        # 2. Test Detail by PK
        req_detail = self.factory.get(f"/api/v1/finance/banking/connections/{self.connection.id}/")
        force_authenticate(req_detail, user=self.owner)
        res_detail = view(req_detail, pk=self.connection.id)
        self.assertEqual(res_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(res_detail.data["id"], str(self.connection.id))
        self.assertEqual(res_detail.data["institution_name"], "BBVA ES")
        self.assertEqual(res_detail.data["status"], "linked")

    @patch("ai_core.services.llm_router.HybridLLMRouter.route_task")
    def test_process_invoice_ocr_with_null_and_missing_fields(self, mock_route):
        from finance.tasks import process_invoice_ocr

        mock_route.return_value = {
            "status": "success",
            "provider": "gemini-flash-lite-latest",
            "extracted_data": {
                "provider_name": "Makro España",
                "provider_tax_id": "  A28015865  ",
                "invoice_number": "MAK-2026-999",
                "date": "2026-08-20",
                "subtotal_amount": None,
                "tax_amount": None,
                "total_amount": "150.00",
                "line_items": [
                    {
                        "product_name": "Aceite de Oliva 5L",
                        "quantity": None,
                        "unit": "l",
                        "unit_price": None,
                        "total_price": "75.00"
                    },
                    {
                        "product_name": "Harina Fuerza 25kg",
                        "quantity": "2",
                        "unit": "kg",
                        "unit_price": "37.50",
                        "total_price": "75.00"
                    }
                ]
            }
        }

        invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            status=Invoice.Status.PENDING_OCR,
        )

        res = process_invoice_ocr(str(invoice.id))
        self.assertEqual(res["status"], "PROCESSED")

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PROCESSED)
        self.assertEqual(invoice.supplier, "Makro España")
        self.assertEqual(invoice.supplier_tax_id, "A28015865")
        self.assertEqual(invoice.total_amount, Decimal("150.00"))
        self.assertEqual(invoice.line_items.count(), 2)

        item1 = invoice.line_items.filter(product_name="Aceite de Oliva 5L").first()
        self.assertIsNotNone(item1)
        assert item1 is not None
        self.assertEqual(item1.quantity, Decimal("1.0"))  # Default fallback
        self.assertEqual(item1.unit, "l")
        self.assertEqual(item1.unit_price, Decimal("75.00"))
        self.assertEqual(item1.total_price, Decimal("75.00"))

        item2 = invoice.line_items.filter(product_name="Harina Fuerza 25kg").first()
        assert item2 is not None
        self.assertEqual(item2.unit, "kg")

    def test_plaid_sync_normalizes_signs_and_enforces_cross_tenant_delete_isolation(self):
        from unittest.mock import MagicMock

        from ai_core.services.metrics_service import MetricsService
        from finance.services.plaid_service import sync_transactions_for_connection

        owner_b = CustomUser.objects.create_user(
            email="plaid_other_tenant@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        restaurant_b = Restaurant.objects.create(name="Resto Plaid B", owner=owner_b)
        conn_b = BankConnection.objects.create(
            restaurant=restaurant_b,
            institution_id="ins_b",
            institution_name="Caixa B",
            status=BankConnection.Status.LINKED,
            is_active=True,
        )
        conn_b.access_token = "access-sandbox-tenant-b"
        conn_b.save()

        self.connection.access_token = "access-sandbox-tenant-a"
        self.connection.save()

        # Transacción perteneciente al Tenant A
        BankTransaction.objects.create(
            connection=self.connection,
            plaid_transaction_id="tx_tenant_a_protected",
            date="2026-11-10",
            amount=Decimal("250.00"),
            currency="EUR",
            name="Ingreso Tenant A",
        )
        # Transacción propia del Tenant B que sí debe borrarse
        BankTransaction.objects.create(
            connection=conn_b,
            plaid_transaction_id="tx_tenant_b_removable",
            date="2026-11-10",
            amount=Decimal("-30.00"),
            currency="EUR",
            name="Cargo B",
        )

        # Tenant B intenta sincronizar `removed` con el ID de Tenant A y `added` con signos Plaid
        mock_client = MagicMock()
        mock_client.transactions_sync.return_value = {
            "added": [
                # En Plaid: positivo = gasto/cargo (debe almacenarse negativo -120.50)
                {
                    "transaction_id": "plaid_b_expense_1",
                    "amount": 120.50,
                    "date": "2026-11-12",
                    "name": "Proveedor Bebidas",
                    "merchant_name": "Distribuciones SL",
                    "pending": False,
                    "iso_currency_code": "EUR",
                    "category": ["Food and Drink"],
                },
                # En Plaid: negativo = ingreso/abono (debe almacenarse positivo +500.00)
                {
                    "transaction_id": "plaid_b_income_1",
                    "amount": -500.00,
                    "date": "2026-11-13",
                    "name": "Liquidación TPV",
                    "merchant_name": "TPV",
                    "pending": False,
                    "iso_currency_code": "EUR",
                    "category": ["Transfer"],
                },
            ],
            "modified": [
                # Intento de sobrescribir/robar tx de Tenant A
                {
                    "transaction_id": "tx_tenant_a_protected",
                    "amount": 9999.00,
                    "date": "2026-11-14",
                    "name": "Hijack",
                }
            ],
            "removed": [
                {"transaction_id": "tx_tenant_a_protected"},
                {"transaction_id": "tx_tenant_b_removable"},
            ],
            "has_more": False,
            "next_cursor": "cursor-b-1",
        }

        with patch("finance.services.plaid_service.get_plaid_client", return_value=mock_client):
            res = sync_transactions_for_connection(conn_b.id)

        self.assertEqual(res["status"], "success")

        # 1. Cross-tenant: la transacción de Tenant A sigue intacta
        tx_a = BankTransaction.objects.get(plaid_transaction_id="tx_tenant_a_protected")
        self.assertEqual(tx_a.connection_id, self.connection.id)
        self.assertEqual(tx_a.amount, Decimal("250.00"))

        # 2. La transacción propia de Tenant B fue marcada como eliminada lógicamente (soft-delete)
        tx_b_removed = BankTransaction.objects.get(connection=conn_b, plaid_transaction_id="tx_tenant_b_removable")
        self.assertTrue(tx_b_removed.is_removed)
        self.assertFalse(
            BankTransaction.objects.filter(
                connection=conn_b, plaid_transaction_id="tx_tenant_b_removable", is_removed=False
            ).exists()
        )

        # 3. Convención de signos contables: gasto (-120.50), ingreso (+500.00), neto = +379.50
        tx_exp = BankTransaction.objects.get(connection=conn_b, plaid_transaction_id="plaid_b_expense_1")
        tx_inc = BankTransaction.objects.get(connection=conn_b, plaid_transaction_id="plaid_b_income_1")
        self.assertEqual(tx_exp.amount, Decimal("-120.50"))
        self.assertEqual(tx_inc.amount, Decimal("500.00"))

        metrics_b = MetricsService.get_dashboard_metrics(restaurant_b)
        self.assertEqual(metrics_b["cash_balance"], 379.50)


class InvoiceAntiHermesAndRBACTests(TestCase):
    client: APIClient

    def setUp(self):
        self.client = APIClient()
        self.owner_pro = CustomUser.objects.create_user(
            email="inv_owner_pro@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.owner_free = CustomUser.objects.create_user(
            email="inv_owner_free@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_plan="FREE",
        )
        self.orphan_owner = CustomUser.objects.create_user(
            email="inv_orphan@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
        )
        self.restaurant = Restaurant.objects.create(
            name="Resto AntiHermes", owner=self.owner_pro, is_pro=True
        )
        self.restaurant_free = Restaurant.objects.create(
            name="Resto Free", owner=self.owner_free, is_pro=False
        )
        self.staff = CustomUser.objects.create_user(
            email="inv_staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            is_pro=True,
        )
        self.staff.workplaces.add(self.restaurant)

        self.pending_invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Proveedor Editable",
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.MANUAL,
            total_amount=Decimal("45.00"),
            is_merged=False,
        )
        self.processed_invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Proveedor Procesado",
            status=Invoice.Status.PROCESSED,
            source=Invoice.Source.MANUAL,
            total_amount=Decimal("100.00"),
            is_merged=False,
        )
        self.merged_invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Proveedor Fusionado",
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.HYBRID,
            total_amount=Decimal("80.00"),
            is_merged=True,
        )

    def test_anti_hermes_blocks_mutation_of_processed_or_merged_invoices(self):
        from rest_framework import status

        self.client.force_authenticate(user=self.owner_pro)

        for inv in (self.processed_invoice, self.merged_invoice):
            patch_res = self.client.patch(
                f"/api/v1/finance/invoices/{inv.id}/",
                data={"supplier": "Manipulado"},
                format="json",
            )
            self.assertEqual(patch_res.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(patch_res.json().get("code"), "anti_hermes_immutable")

            put_res = self.client.put(
                f"/api/v1/finance/invoices/{inv.id}/",
                data={"supplier": "Manipulado Full", "total_amount": "1.00"},
                format="json",
            )
            self.assertEqual(put_res.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(put_res.json().get("code"), "anti_hermes_immutable")

            del_res = self.client.delete(f"/api/v1/finance/invoices/{inv.id}/")
            self.assertEqual(del_res.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(del_res.json().get("code"), "anti_hermes_immutable")

        self.assertTrue(Invoice.objects.filter(id=self.processed_invoice.id).exists())
        self.assertTrue(Invoice.objects.filter(id=self.merged_invoice.id).exists())

    def test_pending_unmerged_invoice_allows_owner_edit_and_delete_but_blocks_staff(self):
        from rest_framework import status

        # STAFF puede leer (GET), pero bloqueado en POST, PATCH, DELETE
        self.client.force_authenticate(user=self.staff)
        get_list = self.client.get("/api/v1/finance/invoices/")
        self.assertEqual(get_list.status_code, status.HTTP_200_OK)

        get_detail = self.client.get(f"/api/v1/finance/invoices/{self.pending_invoice.id}/")
        self.assertEqual(get_detail.status_code, status.HTTP_200_OK)

        post_staff = self.client.post(
            "/api/v1/finance/invoices/",
            data={"supplier": "No Autorizado", "total_amount": "12.00"},
            format="json",
        )
        self.assertEqual(post_staff.status_code, status.HTTP_403_FORBIDDEN)

        patch_staff = self.client.patch(
            f"/api/v1/finance/invoices/{self.pending_invoice.id}/",
            data={"supplier": "Staff Hack"},
            format="json",
        )
        self.assertEqual(patch_staff.status_code, status.HTTP_403_FORBIDDEN)

        del_staff = self.client.delete(f"/api/v1/finance/invoices/{self.pending_invoice.id}/")
        self.assertEqual(del_staff.status_code, status.HTTP_403_FORBIDDEN)

        # OWNER sí puede editar y borrar factura PENDING_OCR sin fusionar
        self.client.force_authenticate(user=self.owner_pro)
        patch_owner = self.client.patch(
            f"/api/v1/finance/invoices/{self.pending_invoice.id}/",
            data={"supplier": "Proveedor Corregido"},
            format="json",
        )
        self.assertEqual(patch_owner.status_code, status.HTTP_200_OK)

        del_owner = self.client.delete(f"/api/v1/finance/invoices/{self.pending_invoice.id}/")
        self.assertEqual(del_owner.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Invoice.objects.filter(id=self.pending_invoice.id).exists())

    def test_create_invoice_without_restaurant_returns_403_not_500(self):
        from rest_framework import status

        self.client.force_authenticate(user=self.orphan_owner)
        res = self.client.post(
            "/api/v1/finance/invoices/",
            data={"supplier": "Orphan", "total_amount": "10.00"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_upload_invoice_requires_owner_role_and_pro_plan(self):
        from rest_framework import status

        pdf = SimpleUploadedFile("f.pdf", b"%PDF-1.4 demo", content_type="application/pdf")

        # STAFF -> 403
        self.client.force_authenticate(user=self.staff)
        res_staff = self.client.post(
            "/api/v1/finance/invoices/upload/",
            data={"file": pdf},
            format="multipart",
        )
        self.assertEqual(res_staff.status_code, status.HTTP_403_FORBIDDEN)

        # FREE OWNER -> 403
        self.client.force_authenticate(user=self.owner_free)
        res_free = self.client.post(
            "/api/v1/finance/invoices/upload/",
            data={"file": SimpleUploadedFile("f2.pdf", b"%PDF-1.4 demo", content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(res_free.status_code, status.HTTP_403_FORBIDDEN)


class BankingSecurityAndPermissionsTests(TestCase):
    client: APIClient

    def setUp(self):
        self.client = APIClient()
        self.owner_pro = CustomUser.objects.create_user(
            email="bank_pro@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.owner_free = CustomUser.objects.create_user(
            email="bank_free@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=False,
            subscription_plan="FREE",
        )
        self.restaurant_pro = Restaurant.objects.create(
            name="Resto Bank Pro", owner=self.owner_pro, is_pro=True
        )
        self.restaurant_free = Restaurant.objects.create(
            name="Resto Bank Free", owner=self.owner_free, is_pro=False
        )
        self.staff = CustomUser.objects.create_user(
            email="bank_staff@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            is_pro=True,
        )
        self.staff.workplaces.add(self.restaurant_pro)

        self.conn_pro = BankConnection.objects.create(
            restaurant=self.restaurant_pro,
            institution_id="ins_pro",
            institution_name="Santander PRO",
            is_active=True,
        )
        self.conn_free = BankConnection.objects.create(
            restaurant=self.restaurant_free,
            institution_id="ins_free",
            institution_name="BBVA Free",
            is_active=True,
        )

    def test_staff_and_free_owner_blocked_from_banking_endpoints(self):
        from rest_framework import status

        for actor, conn in ((self.staff, self.conn_pro), (self.owner_free, self.conn_free)):
            self.client.force_authenticate(user=actor)

            self.assertEqual(
                self.client.get("/api/v1/finance/banking/connections/").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                self.client.get("/api/v1/finance/metrics/").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                self.client.get("/api/v1/finance/fiscal-config/").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            if actor == self.owner_free:
                self.assertEqual(
                    self.client.get("/api/v1/finance/invoices/").status_code,
                    status.HTTP_403_FORBIDDEN,
                )
                self.assertEqual(
                    self.client.get("/api/v1/finance/inventory/").status_code,
                    status.HTTP_403_FORBIDDEN,
                )
            else:
                # STAFF asociado a un restaurante PRO conserva lectura operativa de facturas/inventario
                self.assertEqual(
                    self.client.get("/api/v1/finance/invoices/").status_code,
                    status.HTTP_200_OK,
                )
                self.assertEqual(
                    self.client.get("/api/v1/finance/inventory/").status_code,
                    status.HTTP_200_OK,
                )
            self.assertEqual(
                self.client.get("/api/v1/finance/labor/").status_code,
                status.HTTP_403_FORBIDDEN,
            )

            self.assertEqual(
                self.client.post("/api/v1/finance/banking/create-link-token/").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                self.client.post(
                    "/api/v1/finance/banking/exchange-public-token/",
                    data={"public_token": "pub-tok"},
                    format="json",
                ).status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                self.client.post("/api/v1/finance/banking/sync-transactions/").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                self.client.delete(f"/api/v1/finance/banking/connections/{conn.id}/").status_code,
                status.HTTP_403_FORBIDDEN,
            )

    def test_exchange_public_token_accepts_snake_and_camel_case_and_masks_errors(self):
        from unittest.mock import MagicMock

        from rest_framework import status

        mock_client = MagicMock()
        mock_client.item_public_token_exchange.return_value = {
            "access_token": "access-sandbox-123",
            "item_id": "item-123",
        }

        self.client.force_authenticate(user=self.owner_pro)
        with patch("finance.services.banking.plaid_adapter.get_plaid_client", return_value=mock_client):
            res_snake = self.client.post(
                "/api/v1/finance/banking/exchange-public-token/",
                data={"public_token": "public-snake-1", "institution_id": "ins_s1", "institution_name": "Bank 1"},
                format="json",
            )
            self.assertEqual(res_snake.status_code, status.HTTP_200_OK)

            res_camel = self.client.post(
                "/api/v1/finance/banking/exchange-public-token/",
                data={"publicToken": "public-camel-2", "institution_id": "ins_c2", "institution_name": "Bank 2"},
                format="json",
            )
            self.assertEqual(res_camel.status_code, status.HTTP_200_OK)

        with patch(
            "finance.services.banking.plaid_adapter.get_plaid_client",
            side_effect=RuntimeError("PLAID_INTERNAL_CREDENTIAL_LEAK"),
        ):
            res_err = self.client.post("/api/v1/finance/banking/create-link-token/")
            self.assertEqual(res_err.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertNotIn("PLAID_INTERNAL_CREDENTIAL_LEAK", res_err.content.decode())


class RealFinanceMetricsAndFiscalProjectionTests(TestCase):
    client: APIClient

    def setUp(self):
        self.client = APIClient()
        self.owner_a = CustomUser.objects.create_user(
            email="fiscal_owner_a@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_a = Restaurant.objects.create(
            name="Restaurante Fiscal A",
            owner=self.owner_a,
            is_pro=True,
        )
        self.staff_a = CustomUser.objects.create_user(
            email="fiscal_staff_a@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            is_pro=True,
        )
        self.staff_a.workplaces.add(self.restaurant_a)

        self.owner_b = CustomUser.objects.create_user(
            email="fiscal_owner_b@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_b = Restaurant.objects.create(
            name="Restaurante Fiscal B",
            owner=self.owner_b,
            is_pro=True,
        )

    def test_empty_user_receives_no_mock_data_and_neutral_health(self):
        from rest_framework import status

        self.client.force_authenticate(user=self.owner_a)
        res = self.client.get("/api/v1/finance/metrics/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        data = res.json()
        self.assertEqual(data["cashflow_history"], [])
        self.assertEqual(data["current_balance"], 0.0)
        self.assertFalse(data["has_bank_data"])
        self.assertFalse(data["has_audit_data"])
        self.assertIsNone(data["fiscal_health_score"])
        self.assertEqual(data["risky_movements"], [])

        proj = data["fiscal_projection"]
        self.assertEqual(
            proj["config"],
            {
                "irpf_rate": 15.0,
                "iva_rate": 21.0,
                "monthly_social_security": 0.0,
                "is_configured": False,
            },
        )
        for period_key in ("month", "quarter"):
            period = proj[period_key]
            self.assertFalse(period["has_data"])
            self.assertEqual(period["total_deuda"], 0.0)
            self.assertEqual(period["iva_cobrado"], 0.0)
            self.assertEqual(period["iva_pagado"], 0.0)
            self.assertEqual(period["iva_neto"], 0.0)
            self.assertEqual(period["irpf"], 0.0)
            self.assertEqual(period["seg_social"], 0.0)
            self.assertEqual(period["invoice_count"], 0)
            self.assertEqual(period["pos_count"], 0)
            self.assertEqual(period["labor_count"], 0)

    def test_real_fiscal_projection_monthly_quarterly_and_anti_hermes_isolation(self):
        import datetime
        from zoneinfo import ZoneInfo

        from rest_framework import status

        from finance.models import FiscalConfig, LaborCost, MonthlyFinancialBaseline
        from pos_integrations.models import POSConnection, POSSaleRecord

        madrid_tz = ZoneInfo("Europe/Madrid")
        fixed_now = datetime.datetime(2026, 11, 17, 12, 0, tzinfo=madrid_tz)

        FiscalConfig.objects.create(
            restaurant=self.restaurant_a,
            irpf_rate=Decimal("20.00"),
            iva_rate=Decimal("10.00"),
            monthly_social_security=Decimal("320.00"),
            is_configured=True,
        )

        pos_conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.AGORA,
            is_active=True,
        )
        # Venta TPV en noviembre (mes actual + trimestre) -> netas = 1000, iva = 100
        POSSaleRecord.objects.create(
            connection=pos_conn,
            ticket_number="TKT-NOV-1",
            fecha=datetime.datetime(2026, 11, 10, 14, 0, tzinfo=madrid_tz),
            total=Decimal("1100.00"),
            total_tax=Decimal("100.00"),
        )
        # Venta TPV en octubre (solo trimestre Q4) -> netas = 500, iva = 50
        POSSaleRecord.objects.create(
            connection=pos_conn,
            ticket_number="TKT-OCT-1",
            fecha=datetime.datetime(2026, 10, 15, 20, 0, tzinfo=madrid_tz),
            total=Decimal("550.00"),
            total_tax=Decimal("50.00"),
        )

        # Factura PROCESSED en noviembre -> subtotal 200, tax 42
        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Proveedor Real Nov",
            date=datetime.date(2026, 11, 5),
            subtotal_amount=Decimal("200.00"),
            tax_amount=Decimal("42.00"),
            total_amount=Decimal("242.00"),
            status=Invoice.Status.PROCESSED,
        )
        # Factura PROCESSED en octubre (solo trimestre Q4) -> subtotal 100, tax 21
        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Proveedor Real Oct",
            date=datetime.date(2026, 10, 20),
            subtotal_amount=Decimal("100.00"),
            tax_amount=Decimal("21.00"),
            total_amount=Decimal("121.00"),
            status=Invoice.Status.PROCESSED,
        )
        # Facturas PENDING_OCR y ERROR NO deben computarse
        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Pendiente OCR",
            date=datetime.date(2026, 11, 11),
            subtotal_amount=Decimal("500.00"),
            tax_amount=Decimal("105.00"),
            total_amount=Decimal("605.00"),
            status=Invoice.Status.PENDING_OCR,
        )
        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Error OCR",
            date=datetime.date(2026, 11, 12),
            subtotal_amount=Decimal("500.00"),
            tax_amount=Decimal("105.00"),
            total_amount=Decimal("605.00"),
            status=Invoice.Status.ERROR,
        )

        # Coste laboral en noviembre: bruto 300 + otros 50 + SS 100
        LaborCost.objects.create(
            restaurant=self.restaurant_a,
            period_type=LaborCost.Period.MONTHLY,
            period_start=datetime.date(2026, 11, 1),
            period_end=datetime.date(2026, 11, 30),
            gross_salary=Decimal("300.00"),
            social_security_cost=Decimal("100.00"),
            other_costs=Decimal("50.00"),
        )

        # MonthlyFinancialBaseline NO auditable NUNCA debe contaminar IVA ni ventas
        MonthlyFinancialBaseline.objects.create(
            restaurant=self.restaurant_a,
            period_year=2026,
            period_month=11,
            total_sales=Decimal("99999.00"),
            iva_repercutido=Decimal("9999.00"),
            status=MonthlyFinancialBaseline.Status.CONFIRMED,
            is_fiscal_auditable=False,
        )

        # Datos de otro tenant (Restaurante B) NO deben mezclarse
        Invoice.objects.create(
            restaurant=self.restaurant_b,
            supplier="Proveedor B",
            date=datetime.date(2026, 11, 5),
            subtotal_amount=Decimal("4000.00"),
            tax_amount=Decimal("840.00"),
            total_amount=Decimal("4840.00"),
            status=Invoice.Status.PROCESSED,
        )

        self.client.force_authenticate(user=self.owner_a)
        with patch("finance.services.fiscal_service.timezone.now", return_value=fixed_now):
            res = self.client.get("/api/v1/finance/metrics/")

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        self.assertTrue(data["has_audit_data"])
        self.assertEqual(data["fiscal_health_score"], 100)

        month = data["fiscal_projection"]["month"]
        # Mes: ventas_netas=1000, iva_cobrado=100, iva_pagado=42 -> iva_neto=58
        # gastos = 200 + 300 + 50 + 100 = 650 -> base = 350 -> irpf(20%) = 70
        # seg_social = 100 (de LaborCost > 0) -> total = 58 + 70 + 100 = 228
        self.assertTrue(month["has_data"])
        self.assertEqual(month["pos_count"], 1)
        self.assertEqual(month["invoice_count"], 1)
        self.assertEqual(month["labor_count"], 1)
        self.assertEqual(month["iva_cobrado"], 100.0)
        self.assertEqual(month["iva_pagado"], 42.0)
        self.assertEqual(month["iva_neto"], 58.0)
        self.assertEqual(month["ventas_netas"], 1000.0)
        self.assertEqual(month["gastos_deducibles"], 650.0)
        self.assertEqual(month["irpf"], 70.0)
        self.assertEqual(month["seg_social"], 100.0)
        self.assertEqual(month["total_deuda"], 228.0)

        quarter = data["fiscal_projection"]["quarter"]
        # Trimestre: ventas_netas=1500, iva_cobrado=150, iva_pagado=63 -> iva_neto=87
        # gastos = 300 + 300 + 50 + 100 = 750 -> base = 750 -> irpf(20%) = 150
        # seg_social = 100 -> total = 87 + 150 + 100 = 337
        self.assertTrue(quarter["has_data"])
        self.assertEqual(quarter["pos_count"], 2)
        self.assertEqual(quarter["invoice_count"], 2)
        self.assertEqual(quarter["labor_count"], 1)
        self.assertEqual(quarter["iva_cobrado"], 150.0)
        self.assertEqual(quarter["iva_pagado"], 63.0)
        self.assertEqual(quarter["iva_neto"], 87.0)
        self.assertEqual(quarter["ventas_netas"], 1500.0)
        self.assertEqual(quarter["gastos_deducibles"], 750.0)
        self.assertEqual(quarter["irpf"], 150.0)
        self.assertEqual(quarter["seg_social"], 100.0)
        self.assertEqual(quarter["total_deuda"], 337.0)

    def test_fiscal_config_endpoint_crud_validation_rbac_and_multitenant(self):
        from rest_framework import status

        from finance.models import FiscalConfig

        # 1. GET inicial sin fila en BD -> devuelve defaults sin crear registro
        self.client.force_authenticate(user=self.owner_a)
        res_get = self.client.get("/api/v1/finance/fiscal-config/")
        self.assertEqual(res_get.status_code, status.HTTP_200_OK)
        self.assertEqual(res_get.json()["irpf_rate"], 15.0)
        self.assertEqual(res_get.json()["iva_rate"], 21.0)
        self.assertEqual(res_get.json()["monthly_social_security"], 0.0)
        self.assertFalse(res_get.json()["is_configured"])
        self.assertEqual(FiscalConfig.objects.filter(restaurant=self.restaurant_a).count(), 0)

        # 2. Validación negativa / extrema -> 400 Bad Request
        for invalid_payload in (
            {"irpf_rate": -1},
            {"irpf_rate": 61},
            {"iva_rate": -0.5},
            {"iva_rate": 31},
            {"monthly_social_security": -100},
        ):
            res_bad = self.client.patch(
                "/api/v1/finance/fiscal-config/",
                data=invalid_payload,
                format="json",
            )
            self.assertEqual(res_bad.status_code, status.HTTP_400_BAD_REQUEST)

        # 3. PATCH válido por OWNER persiste y marca is_configured=True
        res_patch = self.client.patch(
            "/api/v1/finance/fiscal-config/",
            data={
                "irpf_rate": 18.5,
                "iva_rate": 10.0,
                "monthly_social_security": 340.0,
            },
            format="json",
        )
        self.assertEqual(res_patch.status_code, status.HTTP_200_OK)
        self.assertTrue(res_patch.json()["is_configured"])
        self.assertEqual(res_patch.json()["irpf_rate"], 18.5)
        self.assertEqual(res_patch.json()["iva_rate"], 10.0)
        self.assertEqual(res_patch.json()["monthly_social_security"], 340.0)

        # 4. STAFF queda bloqueado tanto en GET como en PATCH/PUT (403)
        self.client.force_authenticate(user=self.staff_a)
        res_staff_get = self.client.get("/api/v1/finance/fiscal-config/")
        self.assertEqual(res_staff_get.status_code, status.HTTP_403_FORBIDDEN)

        res_staff_patch = self.client.patch(
            "/api/v1/finance/fiscal-config/",
            data={"irpf_rate": 5.0},
            format="json",
        )
        self.assertEqual(res_staff_patch.status_code, status.HTTP_403_FORBIDDEN)

        # 5. Aislamiento Multi-Tenant: Restaurante B sigue con defaults sin verse afectado por A
        self.client.force_authenticate(user=self.owner_b)
        res_b = self.client.get("/api/v1/finance/fiscal-config/")
        self.assertEqual(res_b.status_code, status.HTTP_200_OK)
        self.assertEqual(res_b.json()["irpf_rate"], 15.0)
        self.assertEqual(res_b.json()["monthly_social_security"], 0.0)
        self.assertFalse(res_b.json()["is_configured"])

    def test_fiscal_projection_includes_unreconciled_poster_receipts_without_double_count(self):
        from finance.services.fiscal_service import build_fiscal_projection
        from pos_integrations.models import POSConnection, POSReceipt, POSSaleRecord

        now = timezone.now()
        poster_conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.POSTER,
            merchant_id="PST-FISC",
        )
        # Ticket ya presente en POSSaleRecord (110 bruto, 10 IVA, 100 neto)
        POSSaleRecord.objects.create(
            connection=poster_conn,
            ticket_number="PST-DUP-1",
            fecha=now,
            total=Decimal("110.00"),
            total_tax=Decimal("10.00"),
        )
        # POSReceipt duplicado con mismo poster_transaction_id (NO debe duplicarse)
        POSReceipt.objects.create(
            tenant=self.restaurant_a,
            poster_transaction_id="PST-DUP-1",
            total_amount=Decimal("110.00"),
            payment_method="Card",
            closed_at=now,
            raw_payload={},
            is_reconciled=False,
        )
        # POSReceipt nuevo sin reconciliar (55.00 bruto, fallback 10% IVA -> 50.00 neto, 5.00 IVA)
        POSReceipt.objects.create(
            tenant=self.restaurant_a,
            poster_transaction_id="PST-NEW-2",
            total_amount=Decimal("55.00"),
            payment_method="Cash",
            closed_at=now,
            raw_payload={},
            is_reconciled=False,
        )

        proj = build_fiscal_projection(self.restaurant_a)
        self.assertTrue(proj["month"]["has_data"])
        self.assertEqual(proj["month"]["pos_count"], 2)
        self.assertEqual(proj["month"]["iva_cobrado"], 15.0)
        self.assertEqual(proj["month"]["ventas_netas"], 150.0)

    @patch("ai_core.services.llm_router.HybridLLMRouter.route_task")
    def test_process_invoice_ocr_refunds_fair_use_on_fatal_exception_and_max_retries(self, mock_route):
        import requests.exceptions
        from celery.exceptions import MaxRetriesExceededError

        from billing.services import fair_use
        from finance.tasks import process_invoice_ocr

        # 1. Excepción fatal no transitoria -> marca ERROR y devuelve cuota Fair Use
        inv_fatal = Invoice.objects.create(
            restaurant=self.restaurant_a,
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.MANUAL,
        )
        fair_use.reserve_invoice_processing(inv_fatal)
        self.assertEqual(fair_use.used_invoices(self.restaurant_a), 1)

        mock_route.side_effect = RuntimeError("Fallo inesperado del motor OCR")
        res_fatal = process_invoice_ocr(str(inv_fatal.id))
        self.assertEqual(res_fatal["status"], "ERROR")
        inv_fatal.refresh_from_db()
        self.assertEqual(inv_fatal.status, Invoice.Status.ERROR)
        self.assertEqual(fair_use.used_invoices(self.restaurant_a), 0)

        # 2. Excepción de red en último reintento (retries >= max_retries) -> marca ERROR y devuelve cuota
        inv_retry = Invoice.objects.create(
            restaurant=self.restaurant_a,
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.MANUAL,
        )
        fair_use.reserve_invoice_processing(inv_retry)
        self.assertEqual(fair_use.used_invoices(self.restaurant_a), 1)

        mock_route.side_effect = requests.exceptions.Timeout("Read timed out")
        orig_max_retries = process_invoice_ocr.max_retries
        process_invoice_ocr.max_retries = 0
        try:
            with self.assertRaises((requests.exceptions.Timeout, MaxRetriesExceededError)):
                cast(Any, process_invoice_ocr).apply(args=[str(inv_retry.id)], throw=True)
        finally:
            process_invoice_ocr.max_retries = orig_max_retries

        inv_retry.refresh_from_db()
        self.assertEqual(inv_retry.status, Invoice.Status.ERROR)
        self.assertEqual(fair_use.used_invoices(self.restaurant_a), 0)

    @patch("ai_core.services.ai_cfo._create_alert_and_notify", side_effect=RuntimeError("Webhook timeout"))
    @patch("ai_core.services.llm_router.HybridLLMRouter.route_task")
    def test_process_invoice_ocr_mismatch_post_commit_alert_error_and_error_redelivery_guard(
        self, mock_route, mock_alert_notify
    ):
        from billing.services import fair_use
        from finance.tasks import process_invoice_ocr

        self.restaurant_a.tax_id = "B11111111"
        self.restaurant_a.save(update_fields=["tax_id"])

        inv_mismatch = Invoice.objects.create(
            restaurant=self.restaurant_a,
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.MANUAL,
        )
        fair_use.reserve_invoice_processing(inv_mismatch)
        self.assertEqual(fair_use.used_invoices(self.restaurant_a), 1)

        mock_route.return_value = {
            "status": "success",
            "provider": "gemini-flash-lite-latest",
            "extracted_data": {
                "provider_name": "Makro",
                "provider_tax_id": "A28015865",
                "recipient_tax_id": "B99999999",
                "document_type": "INVOICE",
                "invoice_number": "FAC-MISMATCH-POSTCOMMIT",
                "date": timezone.localdate().isoformat(),
                "subtotal_amount": 100.00,
                "tax_amount": 10.00,
                "total_amount": 110.00,
                "line_items": [],
            },
        }

        res = process_invoice_ocr(str(inv_mismatch.id))
        self.assertEqual(res["status"], "PROCESSED")
        mock_alert_notify.assert_called_once()
        inv_mismatch.refresh_from_db()
        self.assertEqual(inv_mismatch.status, Invoice.Status.PROCESSED)
        self.assertEqual(inv_mismatch.tax_match_status, Invoice.TaxMatchStatus.MISMATCH)
        # El fallo post-commit de notificación NO revierte a ERROR ni regala reembolso Fair Use
        self.assertEqual(fair_use.used_invoices(self.restaurant_a), 1)

        # Cierre R-02: redelivery sobre factura en ERROR queda bloqueado sin invocar OCR
        mock_route.reset_mock()
        inv_err = Invoice.objects.create(
            restaurant=self.restaurant_a,
            status=Invoice.Status.ERROR,
            source=Invoice.Source.MANUAL,
        )
        res_skip = process_invoice_ocr(str(inv_err.id))
        self.assertEqual(res_skip["status"], "skipped")
        self.assertEqual(res_skip["reason"], "already_processed")
        mock_route.assert_not_called()

    @patch("ai_core.services.ai_cfo.reconcile_invoices_with_bank_transactions")
    @patch("ai_core.services.llm_router.HybridLLMRouter.route_task")
    def test_ocr_null_currency_non_dict_and_post_ocr_reconciliation(
        self, mock_route, mock_reconcile
    ):
        from finance.tasks import process_invoice_ocr

        # 1. Currency=None y line_items=None en respuesta OCR -> fallback EUR + [] y llama conciliación
        inv_null = Invoice.objects.create(
            restaurant=self.restaurant_a,
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.MANUAL,
        )
        mock_route.return_value = {
            "status": "success",
            "provider": None,
            "extracted_data": {
                "provider_name": "Frutas Sur",
                "document_type": "INVOICE",
                "date": timezone.localdate().isoformat(),
                "subtotal_amount": 50.00,
                "tax_amount": 5.00,
                "total_amount": 55.00,
                "currency": None,
                "line_items": None,
            },
        }
        res_ok = process_invoice_ocr(str(inv_null.id))
        self.assertEqual(res_ok["status"], "PROCESSED")
        inv_null.refresh_from_db()
        self.assertEqual(inv_null.currency, "EUR")
        self.assertEqual(inv_null.ocr_provider, "unknown")
        mock_reconcile.assert_called_once_with(self.restaurant_a)

        # 2. extracted_data no es dict y error=None -> status ERROR seguro sin traceback
        inv_bad = Invoice.objects.create(
            restaurant=self.restaurant_a,
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.MANUAL,
        )
        mock_route.return_value = {"status": "success", "error": None, "extracted_data": ["bad"]}
        res_bad = process_invoice_ocr(str(inv_bad.id))
        self.assertEqual(res_bad["status"], "ERROR")
        self.assertEqual(res_bad["error"], "extraction_failed")

    def test_fiscal_health_score_parity_between_metrics_service_and_finance_metrics(self):
        from finance.models import Alert
        from ai_core.services.metrics_service import MetricsService

        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Prov Parity",
            date=timezone.localdate(),
            subtotal_amount=Decimal("100.00"),
            tax_amount=Decimal("10.00"),
            total_amount=Decimal("110.00"),
            status=Invoice.Status.PROCESSED,
        )
        Alert.objects.create(
            restaurant=self.restaurant_a,
            type=Alert.AlertType.FRAUD_DETECTED,
            severity=Alert.Severity.CRITICAL,
            title="Critica",
            description="Alerta critica",
        )
        conn = BankConnection.objects.create(
            restaurant=self.restaurant_a,
            institution_id="ins_par_1",
            institution_name="Santander",
            is_active=True,
            status=BankConnection.Status.LINKED,
        )
        BankTransaction.objects.create(
            connection=conn,
            plaid_transaction_id="tx_neg_par",
            date=timezone.localdate(),
            amount=Decimal("-50.00"),
            currency="EUR",
            name="Pago",
        )

        dashboard_metrics = MetricsService.get_dashboard_metrics(self.restaurant_a)
        self.client.force_authenticate(user=self.owner_a)
        res = self.client.get("/api/v1/finance/metrics/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.data["fiscal_health_score"],
            dashboard_metrics["fiscal_health_score"],
        )
        # Base 100 - 15 (CRITICAL) - 10 (balance < 0) = 75
        self.assertEqual(res.data["fiscal_health_score"], 75)

    def test_invoice_status_preserves_zero_amounts_as_strings(self):
        inv_zero = Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Factura Cero",
            status=Invoice.Status.PROCESSED,
            total_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"),
        )
        self.client.force_authenticate(user=self.owner_a)
        res = self.client.get(f"/api/v1/finance/invoices/{inv_zero.id}/status/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["total_amount"], "0.00")
        self.assertEqual(res.json()["tax_amount"], "0.00")

    def test_upload_402_persists_exhausted_quota_nudge_outside_rolled_back_tx(self):
        from django.test import override_settings

        from billing.models import QuotaNudge
        from billing.periods import current_period

        self.client.force_authenticate(user=self.owner_a)
        pdf = SimpleUploadedFile("quota.pdf", b"%PDF-1.4 quota test", content_type="application/pdf")
        with override_settings(
            FAIR_USE_ENFORCEMENT="enforce",
            PLAN_LIMITS={"PRO": {"max_locals": 1, "max_invoices_per_month": 0}},
        ):
            res = self.client.post("/api/v1/finance/invoices/upload/", {"file": pdf}, format="multipart")
        self.assertEqual(res.status_code, 402)
        self.assertTrue(
            QuotaNudge.objects.filter(
                restaurant=self.restaurant_a,
                period=current_period(),
                threshold=QuotaNudge.Threshold.EXHAUSTED,
            ).exists()
        )



