"""
Tests de integración del endpoint de subida con la cuota Fair Use.

Antes de este trabajo, `POST /finance/invoices/upload/` creaba la factura y
despachaba el OCR sin comprobar nada: era una de las dos puertas abiertas por
las que entraba trabajo ilimitado.

Aquí se verifica el comportamiento completo por HTTP, incluido lo que más
importa de un rechazo: **que no deje rastro**. Un bloqueo que crea la factura y
luego devuelve error dejaría archivos huérfanos en `PENDING_OCR` que nadie va a
procesar ni a borrar.
"""

from __future__ import annotations

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from billing.models import ProcessingUsage, QuotaNudge
from billing.periods import current_period
from billing.tests.factories import (
    MediaIsolatedTestCase,
    make_ocr_invoice,
    make_restaurant,
    uploaded_pdf,
)
from finance.models import Invoice

UPLOAD_URL = "/api/v1/finance/invoices/upload/"
INVOICES_URL = "/api/v1/finance/invoices/"

#: El broker no está disponible en tests; se simula el despacho para no esperar
#: a los reintentos de conexión de Redis (≈7 s por subida).
NO_DISPATCH = patch("finance.views.safe_celery_delay", return_value=(None, False))


class UploadCreatesUsageTests(MediaIsolatedTestCase):
    def setUp(self):
        self.restaurant = make_restaurant(email="subida@simbionte.test")
        self.client = APIClient()
        self.client.force_authenticate(user=self.restaurant.owner)

    @NO_DISPATCH
    def test_upload_consumes_one_unit(self, _dispatch):
        response = self.client.post(
            UPLOAD_URL, {"file": uploaded_pdf(), "supplier": "Proveedor"}, format="multipart"
        )

        self.assertEqual(response.status_code, 202)
        invoice = Invoice.objects.get(id=response.json()["invoice_id"])
        entry = ProcessingUsage.objects.get(invoice_uuid=invoice.pk)
        self.assertEqual(entry.period, current_period())
        self.assertIsNotNone(entry.restaurant)
        self.assertEqual(entry.restaurant.pk, self.restaurant.pk)

        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.current_invoice_count, 1)
        self.assertEqual(self.restaurant.usage_period, current_period())

    @NO_DISPATCH
    def test_a_rejected_file_does_not_consume_quota(self, _dispatch):
        """Si el serializer rechaza el archivo, no hay procesamiento que cobrar."""
        response = self.client.post(
            UPLOAD_URL,
            {"file": uploaded_pdf("factura.txt")},  # extensión no soportada
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(ProcessingUsage.objects.count(), 0)

    @override_settings(FAIR_USE_ENFORCEMENT="off", PLAN_LIMITS={"PRO": {"max_locals": 1, "max_invoices_per_month": 1}})
    @NO_DISPATCH
    def test_off_mode_does_not_block_the_second_upload(self, _dispatch):
        """Tramo A: el límite se mide, no se aplica (dos facturas binariamente distintas)."""
        self.client.post(UPLOAD_URL, {"file": uploaded_pdf("a.pdf")}, format="multipart")

        second_pdf = SimpleUploadedFile(
            "b.pdf",
            b"%PDF-1.4 segunda factura distinta para probar modo off",
            content_type="application/pdf",
        )
        response = self.client.post(UPLOAD_URL, {"file": second_pdf}, format="multipart")

        self.assertEqual(response.status_code, 202)
        self.assertEqual(Invoice.objects.count(), 2)
        self.assertEqual(ProcessingUsage.objects.count(), 2)

    @NO_DISPATCH
    def test_dispatch_failure_still_counts_the_unit(self, _dispatch):
        """La unidad se consume al ACEPTAR (decisión Q1).

        Un fallo del broker no es terminal: la factura queda en `PENDING_OCR` y
        puede reprocesarse. Devolver la cuota aquí dejaría el consumo sin
        registrar para un trabajo que sigue pendiente.
        """
        response = self.client.post(
            UPLOAD_URL, {"file": uploaded_pdf()}, format="multipart"
        )

        self.assertEqual(response.status_code, 202)
        self.assertIsNone(response.json()["task_id"])
        self.assertEqual(ProcessingUsage.objects.count(), 1)


class UploadBlockedTests(MediaIsolatedTestCase):
    """Comportamiento del bloqueo, ya implementado y probado aunque el Tramo A
    lo despliegue con el interruptor en `off`."""

    def setUp(self):
        self.restaurant = make_restaurant(email="bloqueo@simbionte.test")
        self.client = APIClient()
        self.client.force_authenticate(user=self.restaurant.owner)

    def _settings(self, limit: int):
        return override_settings(
            FAIR_USE_ENFORCEMENT="enforce",
            PLAN_LIMITS={"PRO": {"max_locals": 1, "max_invoices_per_month": limit}},
        )

    def _exhaust_quota(self, limit: int):
        for index in range(limit):
            make_ocr_invoice(self.restaurant, supplier=f"Previa {index}")

    @NO_DISPATCH
    def test_upload_returns_402_when_the_quota_is_exhausted(self, _dispatch):
        with self._settings(1):
            self._exhaust_quota(1)
            from billing.services import fair_use

            for invoice in Invoice.objects.filter(restaurant=self.restaurant):
                fair_use.reserve_invoice_processing(invoice)

            response = self.client.post(
                UPLOAD_URL, {"file": uploaded_pdf()}, format="multipart"
            )

        self.assertEqual(response.status_code, 402)

    @NO_DISPATCH
    def test_a_blocked_upload_leaves_no_invoice_behind(self, _dispatch):
        with self._settings(1):
            self._exhaust_quota(1)
            from billing.services import fair_use

            for invoice in Invoice.objects.filter(restaurant=self.restaurant):
                fair_use.reserve_invoice_processing(invoice)
            invoices_before = Invoice.objects.count()

            response = self.client.post(
                UPLOAD_URL, {"file": uploaded_pdf()}, format="multipart"
            )

        self.assertEqual(response.status_code, 402)
        self.assertEqual(
            Invoice.objects.count(),
            invoices_before,
            "Un rechazo no debe dejar una factura huérfana en PENDING_OCR.",
        )

    @NO_DISPATCH
    def test_the_402_payload_is_machine_readable_and_sells_enterprise(self, _dispatch):
        with self._settings(1):
            self._exhaust_quota(1)
            from billing.services import fair_use

            for invoice in Invoice.objects.filter(restaurant=self.restaurant):
                fair_use.reserve_invoice_processing(invoice)

            payload = self.client.post(
                UPLOAD_URL, {"file": uploaded_pdf()}, format="multipart"
            ).json()

        self.assertEqual(payload["code"], "fair_use_exceeded")
        self.assertEqual(payload["usage"]["limit"], 1)
        self.assertEqual(payload["usage"]["used"], 1)
        self.assertEqual(payload["upgrade"]["target_plan"], "ENTERPRISE")
        self.assertTrue(payload["upgrade"]["cta_url"])
        self.assertTrue(payload["upgrade"]["cta_label"])
        self.assertIn("detail", payload)

    @NO_DISPATCH
    def test_a_blocked_attempt_does_not_record_extra_consumption(self, _dispatch):
        with self._settings(1):
            self._exhaust_quota(1)
            from billing.services import fair_use

            for invoice in Invoice.objects.filter(restaurant=self.restaurant):
                fair_use.reserve_invoice_processing(invoice)

            self.client.post(UPLOAD_URL, {"file": uploaded_pdf()}, format="multipart")

            self.assertEqual(ProcessingUsage.objects.filter(is_billable=True).count(), 1)

    @NO_DISPATCH
    def test_manual_invoice_entry_still_works_when_the_quota_is_exhausted(self, _dispatch):
        """Decisión Q2: se bloquea el OCR (que cuesta dinero), no la entrada manual.

        Romper la contabilidad del cliente sería castigarle por haber llegado al
        límite; lo que se pausa es el procesamiento, no el acceso a sus datos.
        """
        with self._settings(1):
            self._exhaust_quota(1)
            from billing.services import fair_use

            for invoice in Invoice.objects.filter(restaurant=self.restaurant):
                fair_use.reserve_invoice_processing(invoice)

            response = self.client.post(
                INVOICES_URL,
                {"supplier": "Compra manual", "total_amount": "25.00"},
                format="json",
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(ProcessingUsage.objects.filter(is_billable=True).count(), 1)

    @NO_DISPATCH
    def test_the_nudge_is_recorded_when_the_quota_is_exhausted(self, _dispatch):
        with self._settings(1):
            self._exhaust_quota(1)
            from billing.services import fair_use

            for invoice in Invoice.objects.filter(restaurant=self.restaurant):
                fair_use.reserve_invoice_processing(invoice)
            self.client.post(UPLOAD_URL, {"file": uploaded_pdf()}, format="multipart")

        self.assertTrue(
            QuotaNudge.objects.filter(
                restaurant=self.restaurant, threshold=QuotaNudge.Threshold.EXHAUSTED
            ).exists()
        )
