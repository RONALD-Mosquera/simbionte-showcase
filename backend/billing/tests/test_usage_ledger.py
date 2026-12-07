"""
Tests del libro de consumo (`billing.ProcessingUsage`) — Tramo A del Ticket 2.2.

El hallazgo que originó este trabajo: `Restaurant.current_invoice_count` existía
desde el primer día y **nunca se incrementó ni una vez**. Había 1 factura real en
la base de datos y el contador del restaurante marcaba 0.

Estos tests cierran ese agujero y, sobre todo, fijan las tres propiedades que
hacen que un medidor sirva para facturar:
  1. Idempotencia: un reintento de Celery no consume dos unidades.
  2. Supervivencia al borrado: borrar la factura no devuelve la cuota.
  3. Auditabilidad: una devolución deja rastro de por qué se hizo.
"""

from __future__ import annotations

from django.test import TestCase, override_settings

from billing.models import ProcessingUsage
from billing.periods import current_period, next_period
from billing.services import fair_use
from billing.tests.factories import make_ocr_invoice, make_restaurant
from finance.models import Invoice


class UsageLedgerTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()

    def test_accepted_invoice_consumes_one_unit(self):
        """La regresión del cable cortado: subir una factura debe contar."""
        invoice = make_ocr_invoice(self.restaurant)

        entry, created = fair_use.reserve_invoice_processing(invoice)

        self.assertTrue(created)
        self.assertEqual(entry.period, current_period())
        self.assertTrue(entry.is_billable)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 1)

    def test_reserving_twice_does_not_double_count(self):
        """Un reintento de Celery (hasta 3 intentos) no puede consumir 4 unidades."""
        invoice = make_ocr_invoice(self.restaurant)

        first, created_first = fair_use.reserve_invoice_processing(invoice)
        second, created_second = fair_use.reserve_invoice_processing(invoice)

        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(ProcessingUsage.objects.filter(invoice_uuid=invoice.pk).count(), 1)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 1)

    def test_projection_follows_the_ledger(self):
        """El espejo se mantiene fiel mientras todo pase por el motor."""
        make_ocr_invoice(self.restaurant, supplier="A")
        make_ocr_invoice(self.restaurant, supplier="B")

        for invoice in Invoice.objects.filter(restaurant=self.restaurant):
            fair_use.reserve_invoice_processing(invoice)

        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.current_invoice_count, 2)
        self.assertEqual(self.restaurant.usage_period, current_period())

    def test_deleting_the_invoice_does_not_refund_the_quota(self):
        """El bypass 'subir → borrar → subir' tiene que estar cerrado.

        Si el libro colgara de la factura con un CASCADE, borrar 10 facturas
        devolvería 10 unidades de cuota y el límite sería decorativo.
        """
        invoice = make_ocr_invoice(self.restaurant)
        fair_use.reserve_invoice_processing(invoice)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 1)

        invoice.delete()

        self.assertEqual(fair_use.used_invoices(self.restaurant), 1)
        entry = ProcessingUsage.objects.get()
        self.assertIsNone(entry.invoice)  # SET_NULL: se conserva el consumo
        self.assertTrue(entry.is_billable)

    def test_usage_is_scoped_to_the_period(self):
        """Dos meses distintos son dos cuotas distintas, sin ningún reset que falle."""
        invoice = make_ocr_invoice(self.restaurant)
        fair_use.reserve_invoice_processing(invoice)
        entry = ProcessingUsage.objects.get()
        entry.period = "2020-01"  # mes anterior simulado
        entry.save(update_fields=["period"])

        self.assertEqual(fair_use.used_invoices(self.restaurant, current_period()), 0)
        self.assertEqual(fair_use.used_invoices(self.restaurant, "2020-01"), 1)

    def test_usage_is_isolated_between_tenants(self):
        other = make_restaurant(email="otro@simbionte.test", name="Otro Local")
        fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant))

        self.assertEqual(fair_use.used_invoices(self.restaurant), 1)
        self.assertEqual(fair_use.used_invoices(other), 0)

    def test_stale_period_does_not_stamp_the_projection(self):
        """Una devolución que llega tarde no debe reescribir el contador del mes nuevo.

        Si una tarea termina después del cambio de mes, estampar su periodo
        dejaría al tenant viendo el contador de un mes que ya no es el suyo.
        """
        invoice = make_ocr_invoice(self.restaurant)
        fair_use.reserve_invoice_processing(invoice)
        entry = ProcessingUsage.objects.get()
        entry.period = next_period(current_period())
        entry.save(update_fields=["period"])

        fair_use.refund_invoice_processing(invoice, "provider_error")

        self.restaurant.refresh_from_db()
        # El espejo sigue apuntando al mes en curso, no al periodo de la entrada.
        self.assertEqual(self.restaurant.usage_period, current_period())


class RefundTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()
        self.invoice = make_ocr_invoice(self.restaurant)
        fair_use.reserve_invoice_processing(self.invoice)

    def test_platform_fault_returns_the_unit_and_keeps_the_trace(self):
        refunded = fair_use.refund_invoice_processing(self.invoice, "provider_error: TimeoutError")

        self.assertTrue(refunded)
        entry = ProcessingUsage.objects.get()
        self.assertFalse(entry.is_billable)
        self.assertEqual(entry.refunded_reason, "provider_error")
        self.assertEqual(entry.refund_policy_version, "1")
        self.assertIsNotNone(entry.refunded_at)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 0)

    def test_customer_fault_consumes_the_unit(self):
        refunded = fair_use.refund_invoice_processing(self.invoice, "documento_invalido")

        self.assertFalse(refunded)
        self.assertTrue(ProcessingUsage.objects.get().is_billable)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 1)

    def test_unclassified_error_does_not_refund(self):
        refunded = fair_use.refund_invoice_processing(self.invoice, "error_jamas_visto")

        self.assertFalse(refunded)
        self.assertTrue(ProcessingUsage.objects.get().is_billable)

    def test_refund_is_idempotent(self):
        self.assertTrue(fair_use.refund_invoice_processing(self.invoice, "provider_error"))
        self.assertFalse(fair_use.refund_invoice_processing(self.invoice, "provider_error"))
        self.assertEqual(fair_use.used_invoices(self.restaurant), 0)

    def test_refund_without_entry_is_a_no_op(self):
        """Una factura manual (sin OCR) no tiene entrada: devolverla no debe fallar."""
        manual = Invoice.objects.create(restaurant=self.restaurant, supplier="Manual")

        self.assertFalse(fair_use.refund_invoice_processing(manual, "provider_error"))

    def test_refund_updates_the_projection(self):
        fair_use.refund_invoice_processing(self.invoice, "provider_error")

        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.current_invoice_count, 0)

    @override_settings(FAIR_USE_ENFORCEMENT="off")
    def test_forced_refund_applies_without_an_error_code(self):
        """Modo simulación: no hubo trabajo real, así que no hay código que clasificar."""
        refunded = fair_use.refund_invoice_processing(self.invoice, None, force=True)

        self.assertTrue(refunded)
        self.assertEqual(ProcessingUsage.objects.get().refunded_reason, "simulated")
