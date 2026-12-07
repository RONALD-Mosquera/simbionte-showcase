"""
Tests de los comandos de gestión del Tramo A: backfill y reconciliación.

El backfill no es un extra: sin él, activar el límite el día 20 del mes daría a
todos los clientes la cuota entera otra vez. Un tenant con 480 facturas subidas
aparecería con 0 y dispondría de 500 más.
"""

from __future__ import annotations

from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from billing.models import ProcessingUsage
from billing.periods import current_period
from billing.services import fair_use
from billing.services.projection import reconcile_projection
from billing.tests.factories import (
    make_manual_invoice,
    make_ocr_invoice,
    make_restaurant,
)
from finance.models import Invoice


class BackfillCommandTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant(email="backfill@simbionte.test")

    def _run(self, *args) -> str:
        out = StringIO()
        call_command("backfill_processing_usage", *args, stdout=out)
        return out.getvalue()

    def test_backfill_rebuilds_the_ledger_from_existing_invoices(self):
        make_ocr_invoice(self.restaurant, supplier="A")
        make_ocr_invoice(self.restaurant, supplier="B")

        output = self._run()

        self.assertEqual(ProcessingUsage.objects.count(), 2)
        self.assertIn("2 entradas de consumo creadas", output)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 2)

    def test_backfill_ignores_manual_invoices_without_a_file(self):
        """Una factura tecleada a mano no pasó por OCR: no consumió nada.

        Es la misma regla que la decisión Q2 (bloquear el OCR, no la entrada manual).
        """
        make_manual_invoice(self.restaurant)
        make_ocr_invoice(self.restaurant)

        self._run()

        self.assertEqual(ProcessingUsage.objects.count(), 1)

    def test_backfill_is_idempotent(self):
        make_ocr_invoice(self.restaurant)

        self._run()
        output = self._run()

        self.assertEqual(ProcessingUsage.objects.count(), 1)
        self.assertIn("nada que reconstruir", output)

    def test_backfill_does_not_touch_already_counted_invoices(self):
        invoice = make_ocr_invoice(self.restaurant)
        entry, _ = fair_use.reserve_invoice_processing(invoice)
        entry.period = "2020-01"
        entry.save(update_fields=["period"])

        self._run()

        # La entrada existente pertenece a otro periodo: el backfill del mes en
        # curso sí debe crear la suya, pero sin duplicar la identidad.
        self.assertEqual(ProcessingUsage.objects.filter(invoice_uuid=invoice.pk).count(), 1)

    def test_dry_run_writes_nothing(self):
        make_ocr_invoice(self.restaurant)

        output = self._run("--dry-run")

        self.assertIn("[DRY-RUN]", output)
        self.assertEqual(ProcessingUsage.objects.count(), 0)

    def test_backfill_preserves_the_original_invoice_timestamp(self):
        """`created_at` es auto_now_add: sin corregirlo, todas las entradas del
        backfill parecerían del día del despliegue y la auditoría sería inútil."""
        invoice = make_ocr_invoice(self.restaurant)
        original = invoice.created_at

        self._run()

        entry = ProcessingUsage.objects.get()
        self.assertAlmostEqual(
            entry.created_at.timestamp(), original.timestamp(), delta=1
        )

    def test_backfill_only_covers_the_requested_period(self):
        make_ocr_invoice(self.restaurant)
        old = make_ocr_invoice(self.restaurant, supplier="Antigua")
        Invoice.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=90)
        )

        self._run()

        self.assertEqual(ProcessingUsage.objects.count(), 1)
        self.assertNotEqual(ProcessingUsage.objects.get().invoice_uuid, old.pk)

    def test_backfill_can_be_limited_to_one_restaurant(self):
        other = make_restaurant(email="otro-backfill@simbionte.test", name="Otro")
        make_ocr_invoice(self.restaurant)
        make_ocr_invoice(other)

        self._run("--restaurant-id", str(self.restaurant.pk))

        self.assertEqual(ProcessingUsage.objects.count(), 1)
        self.assertEqual(ProcessingUsage.objects.get().restaurant.id, self.restaurant.pk)

    def test_backfill_reports_the_breakdown_by_restaurant(self):
        other = make_restaurant(email="otro-desglose@simbionte.test", name="Otro Local")
        make_ocr_invoice(self.restaurant)
        make_ocr_invoice(other)
        make_ocr_invoice(other)

        output = self._run()

        self.assertIn(self.restaurant.name, output)
        self.assertIn("Otro Local: 2 facturas", output)

    def test_backfill_warns_about_error_invoices(self):
        """`Invoice` no guarda el código de error del OCR, así que una devolución
        histórica no es reconstruible: se cuenta de más y se dice en el resumen."""
        make_ocr_invoice(self.restaurant, status=Invoice.Status.ERROR)

        output = self._run()

        self.assertIn("estado ERROR", output)


class ReconcileCommandTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant(email="reconcile@simbionte.test")

    def _run(self, *args) -> str:
        out = StringIO()
        call_command("reconcile_usage_counters", *args, stdout=out)
        return out.getvalue()

    def test_clean_state_reports_no_divergence(self):
        fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant))

        self.assertIn("0 divergencias", self._run())

    def test_detects_and_fixes_a_tampered_projection(self):
        """El espejo puede desviarse; el límite no depende de él.

        Este comando es observabilidad, no corrección: si divergen, la cuota se
        sigue aplicando bien porque se lee el libro.
        """
        fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant))
        from users.models import Restaurant

        Restaurant.objects.filter(pk=self.restaurant.pk).update(current_invoice_count=999)

        output = self._run()

        self.assertIn("espejo=999", output)
        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.current_invoice_count, 1)
        self.assertEqual(self.restaurant.usage_period, current_period())

    def test_dry_run_reports_without_fixing(self):
        fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant))
        from users.models import Restaurant

        Restaurant.objects.filter(pk=self.restaurant.pk).update(current_invoice_count=999)

        output = self._run("--dry-run")

        self.assertIn("[DRY-RUN]", output)
        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.current_invoice_count, 999)

    def test_divergence_never_blocks_a_tenant(self):
        """Un espejo inflado no debe poder bloquear a nadie: manda el libro."""
        from django.test import override_settings

        from users.models import Restaurant

        Restaurant.objects.filter(pk=self.restaurant.pk).update(current_invoice_count=5000)
        self.restaurant.refresh_from_db()

        with override_settings(
            FAIR_USE_ENFORCEMENT="enforce",
            PLAN_LIMITS={"PRO": {"max_locals": 1, "max_invoices_per_month": 3}},
        ):
            _entry, created = fair_use.reserve_invoice_processing(
                make_ocr_invoice(self.restaurant)
            )

        self.assertTrue(created)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 1)

    def test_reconcile_projection_returns_divergences_without_writing(self):
        from users.models import Restaurant

        Restaurant.objects.filter(pk=self.restaurant.pk).update(
            current_invoice_count=7, usage_period=current_period()
        )

        divergences = reconcile_projection()

        self.assertEqual(len(divergences), 1)
        self.assertEqual(divergences[0]["projected"], 7)
        self.assertEqual(divergences[0]["ledger"], 0)
        self.assertEqual(divergences[0]["reason"], "count")
        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.current_invoice_count, 7)

    def test_a_tampered_count_on_an_unstamped_period_reports_both_problems(self):
        from users.models import Restaurant

        Restaurant.objects.filter(pk=self.restaurant.pk).update(current_invoice_count=7)

        divergences = reconcile_projection()

        self.assertEqual(divergences[0]["reason"], "count_and_period")
        self.assertEqual(divergences[0]["projected_period"], "")

    def test_an_unstamped_period_is_not_reported_as_a_wrong_count(self):
        """Un restaurante que nunca consumió tiene 0 en el espejo y 0 en el libro.

        Lo que le falta es el sello del periodo, no el número: informar de un
        'contador desviado' sería ruido diario en el informe de reconciliación.
        """
        divergences = reconcile_projection()

        self.assertEqual(len(divergences), 1)
        self.assertEqual(divergences[0]["reason"], "period")
        self.assertEqual(divergences[0]["projected"], 0)
        self.assertEqual(divergences[0]["ledger"], 0)

    def test_reconcile_stamps_the_period_on_untouched_tenants(self):
        self._run()

        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.usage_period, current_period())
