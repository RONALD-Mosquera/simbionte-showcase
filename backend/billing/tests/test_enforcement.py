"""
Tests del motor de aplicación de la cuota — Tramo A del Ticket 2.2.

El Tramo A es "medir sin bloquear": el motor se despliega en modo `off`, que
registra el consumo y los umbrales pero **no rechaza ni una subida**. La razón no
es prudencia genérica: el contador anterior nunca contó nada, así que hoy no
existe ni un dato sobre cuántos clientes reales superan las 500 facturas al mes.
Bloquear sin observar sería bloquear a ciegas.

Estos tests fijan las tres cosas que deben cumplirse antes de encender el
interruptor:
  * que `off` de verdad no bloquee,
  * que `enforce` bloquee con una oferta de upsell y no consuma cuota al hacerlo,
  * y que un error de tecleo en la variable de entorno no pueda bloquear a nadie.
"""

from __future__ import annotations

from django.test import TestCase, override_settings

from billing.exceptions import QuotaExceeded
from billing.models import ProcessingUsage, QuotaNudge
from billing.periods import current_period
from billing.services import fair_use
from billing.tests.factories import make_ocr_invoice, make_owner, make_restaurant
from users.models import CustomUser, Restaurant


def pro_limit(limit: int | None) -> dict:
    """`PLAN_LIMITS` completo para PRO: `override_settings` reemplaza, no fusiona."""
    return {"PRO": {"max_locals": 1, "max_invoices_per_month": limit}}


class EnforcementModeTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()

    def _upload(self, supplier="Proveedor"):
        return fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant, supplier=supplier))

    @override_settings(FAIR_USE_ENFORCEMENT="off", PLAN_LIMITS=pro_limit(1))
    def test_off_mode_measures_without_blocking(self):
        self._upload("A")

        # La segunda subida supera el límite de 1 y AUN ASÍ se admite.
        _entry, created = self._upload("B")

        self.assertTrue(created)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 2)

    @override_settings(FAIR_USE_ENFORCEMENT="warn", PLAN_LIMITS=pro_limit(1))
    def test_warn_mode_logs_without_blocking(self):
        self._upload("A")

        with self.assertLogs("billing.fair_use", level="WARNING") as captured:
            _entry, created = self._upload("B")

        self.assertTrue(created)
        self.assertEqual(fair_use.used_invoices(self.restaurant), 2)
        self.assertTrue(
            any("MODO WARN" in message for message in captured.output),
            "El modo warn debe dejar constancia de que habría bloqueado.",
        )

    @override_settings(FAIR_USE_ENFORCEMENT="enforce", PLAN_LIMITS=pro_limit(1))
    def test_enforce_mode_blocks_and_does_not_consume_the_unit(self):
        self._upload("A")

        with self.assertRaises(QuotaExceeded):
            self._upload("B")

        # Un rechazo no consume: la cuota sigue en 1, no en 2.
        self.assertEqual(fair_use.used_invoices(self.restaurant), 1)
        self.assertEqual(ProcessingUsage.objects.count(), 1)

    @override_settings(FAIR_USE_ENFORCEMENT="enforce", PLAN_LIMITS=pro_limit(1))
    def test_blocked_payload_carries_the_enterprise_offer(self):
        self._upload("A")

        with self.assertRaises(QuotaExceeded) as ctx:
            self._upload("B")

        payload = ctx.exception.payload
        self.assertEqual(payload["code"], "fair_use_exceeded")
        self.assertEqual(payload["usage"]["used"], 1)
        self.assertEqual(payload["usage"]["limit"], 1)
        self.assertEqual(payload["usage"]["period"], current_period())
        self.assertEqual(payload["upgrade"]["target_plan"], "ENTERPRISE")
        self.assertTrue(payload["upgrade"]["cta_url"])
        self.assertIn("enterprise", payload["upgrade"]["cta_url"].lower())

    @override_settings(FAIR_USE_ENFORCEMENT="ENFORCE ")  # con espacio y mayúsculas
    def test_mode_is_normalized(self):
        self.assertEqual(fair_use.get_enforcement_mode(), "enforce")

    @override_settings(FAIR_USE_ENFORCEMENT="encender")
    def test_unrecognized_mode_falls_back_to_off(self):
        """Un error de tecleo no puede bloquear la ingesta de un cliente que paga."""
        with self.assertLogs("billing.fair_use", level="ERROR"):
            self.assertEqual(fair_use.get_enforcement_mode(), "off")

    @override_settings(FAIR_USE_ENFORCEMENT="enforce", PLAN_LIMITS=pro_limit(None))
    def test_a_plan_without_ceiling_never_blocks(self):
        for index in range(5):
            self._upload(f"Proveedor {index}")

        self.assertEqual(fair_use.used_invoices(self.restaurant), 5)


class PlanResolutionTests(TestCase):
    @override_settings(PLAN_LIMITS=pro_limit(500))
    def test_is_pro_governs_over_the_text_field(self):
        """Hay restaurantes creados desde el panel interno con is_pro=True y
        subscription_plan='FREE'. Su plan real es PRO: el booleano es el que
        gobierna el acceso a la aplicación."""
        restaurant = make_restaurant(email="interno@simbionte.test", is_pro=True, plan="FREE")

        self.assertEqual(fair_use.resolve_plan(restaurant), "PRO")

    def test_tenant_without_active_plan_is_free(self):
        restaurant = make_restaurant(email="free@simbionte.test", is_pro=False, plan="FREE")

        self.assertEqual(fair_use.resolve_plan(restaurant), "FREE")

    def test_enterprise_is_recognized(self):
        restaurant = make_restaurant(email="grupo@simbionte.test", is_pro=True, plan="ENTERPRISE")

        self.assertEqual(fair_use.resolve_plan(restaurant), "ENTERPRISE")

    @override_settings(
        FAIR_USE_ENFORCEMENT="enforce",
        PLAN_LIMITS={"ENTERPRISE": {"max_locals": None, "max_invoices_per_month": 5000}},
    )
    def test_enterprise_plan_is_metered_but_not_blocked_at_the_free_limit(self):
        restaurant = make_restaurant(email="grupo2@simbionte.test", is_pro=True, plan="ENTERPRISE")

        for index in range(3):
            fair_use.reserve_invoice_processing(make_ocr_invoice(restaurant, supplier=f"P{index}"))

        self.assertEqual(fair_use.used_invoices(restaurant), 3)
        self.assertEqual(fair_use.invoice_limit_for(restaurant), 5000)

    def test_internal_team_is_never_limited(self):
        """Un ADMIN_SIMBIONTE crea restaurantes de demostración: no se autolimita."""
        admin = make_owner(email="admin@simbionte.test", role=CustomUser.Role.ADMIN_SIMBIONTE)
        restaurant = Restaurant.objects.create(owner=admin, name="Demo Interno", is_pro=False)

        self.assertEqual(fair_use.resolve_plan(restaurant), "ENTERPRISE")
        self.assertIsNone(fair_use.locals_limit_for(restaurant))

    @override_settings(PLAN_LIMITS={"FREE": {"max_locals": 1, "max_invoices_per_month": 0}})
    def test_free_plan_has_no_ocr_quota(self):
        restaurant = make_restaurant(email="sandbox@simbionte.test", is_pro=False, plan="FREE")

        self.assertEqual(fair_use.invoice_limit_for(restaurant), 0)
        status = fair_use.get_quota_status(restaurant)
        self.assertTrue(status.is_exhausted)
        self.assertEqual(status.remaining, 0)

    @override_settings(PLAN_LIMITS=pro_limit(500))
    def test_the_limit_comes_from_settings_and_is_not_a_literal(self):
        """Debe existir UNA sola fuente para el límite: el copy comercial y el
        código no pueden volver a contradecirse (la landing decía 500 y la app
        decía '>500')."""
        restaurant = make_restaurant(email="limite@simbionte.test")
        self.assertEqual(fair_use.invoice_limit_for(restaurant), 500)

        with override_settings(PLAN_LIMITS=pro_limit(1234)):
            self.assertEqual(fair_use.invoice_limit_for(restaurant), 1234)

    @override_settings(PLAN_LIMITS=pro_limit(500))
    def test_restaurant_property_delegates_to_the_engine(self):
        restaurant = make_restaurant(email="prop@simbionte.test")
        restaurant.current_invoice_count = 499
        self.assertFalse(restaurant.is_over_invoice_limit)
        restaurant.current_invoice_count = 500
        self.assertTrue(restaurant.is_over_invoice_limit)


class QuotaStatusTests(TestCase):
    @override_settings(FAIR_USE_ENFORCEMENT="off", PLAN_LIMITS=pro_limit(10))
    def test_status_reports_progress_and_reset(self):
        restaurant = make_restaurant(email="status@simbionte.test")
        for index in range(8):
            fair_use.reserve_invoice_processing(make_ocr_invoice(restaurant, supplier=f"P{index}"))

        status = fair_use.get_quota_status(restaurant)

        self.assertEqual(status.used, 8)
        self.assertEqual(status.limit, 10)
        self.assertEqual(status.remaining, 2)
        self.assertEqual(status.percent, 80.0)
        self.assertTrue(status.is_warning)
        self.assertFalse(status.is_exhausted)
        self.assertEqual(status.mode, "off")

    @override_settings(FAIR_USE_ENFORCEMENT="off", PLAN_LIMITS=pro_limit(10))
    def test_status_dict_is_the_public_contract(self):
        restaurant = make_restaurant(email="contrato@simbionte.test")

        payload = fair_use.get_quota_status(restaurant).as_dict()

        for key in (
            "plan", "period", "used", "limit", "remaining", "percent",
            "is_exhausted", "is_warning", "enforcement", "resets_at",
            "locals", "upgrade_offer",
        ):
            self.assertIn(key, payload)
        self.assertEqual(payload["plan"], "PRO")
        self.assertEqual(payload["upgrade_offer"]["target_plan"], "ENTERPRISE")

    @override_settings(PLAN_LIMITS=pro_limit(500))
    def test_locals_are_reported_for_the_upsell_story(self):
        restaurant = make_restaurant(email="locales@simbionte.test")

        status = fair_use.get_quota_status(restaurant)

        self.assertEqual(status.locals_used, 1)
        self.assertEqual(status.locals_limit, 1)


class NudgeRecordingTests(TestCase):
    """En el Tramo A los avisos se REGISTRAN pero no se ENTREGAN: primero se mide."""

    def setUp(self):
        self.restaurant = make_restaurant(email="nudge@simbionte.test")

    @override_settings(FAIR_USE_ENFORCEMENT="off", PLAN_LIMITS=pro_limit(10))
    def test_warning_is_recorded_once_when_crossing_the_threshold(self):
        for index in range(8):
            fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant, supplier=f"P{index}"))
        for index in range(8, 10):
            fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant, supplier=f"Q{index}"))

        nudges = QuotaNudge.objects.filter(restaurant=self.restaurant)
        self.assertEqual(nudges.filter(threshold=QuotaNudge.Threshold.WARNING).count(), 1)
        self.assertEqual(nudges.filter(threshold=QuotaNudge.Threshold.EXHAUSTED).count(), 1)

    @override_settings(FAIR_USE_ENFORCEMENT="off", PLAN_LIMITS=pro_limit(10))
    def test_nudge_records_the_context_of_the_moment(self):
        for index in range(8):
            fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant, supplier=f"P{index}"))

        nudge = QuotaNudge.objects.get(threshold=QuotaNudge.Threshold.WARNING)

        self.assertEqual(nudge.used_at_trigger, 8)
        self.assertEqual(nudge.limit_at_trigger, 10)
        self.assertEqual(nudge.period, current_period())

    @override_settings(FAIR_USE_ENFORCEMENT="enforce", PLAN_LIMITS=pro_limit(2))
    def test_blocked_attempts_do_not_spam_nudges(self):
        """40 intentos bloqueados deben producir 2 avisos, no 40 correos."""
        fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant, supplier="A"))
        fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant, supplier="B"))

        for index in range(5):
            with self.assertRaises(QuotaExceeded):
                fair_use.reserve_invoice_processing(
                    make_ocr_invoice(self.restaurant, supplier=f"Bloqueada {index}")
                )

        self.assertEqual(QuotaNudge.objects.filter(restaurant=self.restaurant).count(), 2)

    @override_settings(FAIR_USE_ENFORCEMENT="off", PLAN_LIMITS=pro_limit(10))
    def test_nudges_are_not_delivered_while_delivery_is_disabled(self):
        """Tramo A: medir sin avisar. La entrega llega en el Tramo C."""
        for index in range(10):
            fair_use.reserve_invoice_processing(make_ocr_invoice(self.restaurant, supplier=f"P{index}"))

        self.assertFalse(
            QuotaNudge.objects.filter(delivered_to_customer=True).exists()
        )
        self.assertFalse(QuotaNudge.objects.filter(delivered_to_team=True).exists())

    @override_settings(FAIR_USE_ENFORCEMENT="off", PLAN_LIMITS={"FREE": {"max_locals": 1, "max_invoices_per_month": 0}})
    def test_a_plan_without_quota_does_not_generate_a_preventive_warning(self):
        """Un aviso 'te queda poco' a quien tiene 0 de cuota sería ruido puro."""
        restaurant = make_restaurant(email="sinquota@simbionte.test", is_pro=False, plan="FREE")

        fair_use.reserve_invoice_processing(make_ocr_invoice(restaurant))

        self.assertFalse(
            QuotaNudge.objects.filter(
                restaurant=restaurant, threshold=QuotaNudge.Threshold.WARNING
            ).exists()
        )
        self.assertTrue(
            QuotaNudge.objects.filter(
                restaurant=restaurant, threshold=QuotaNudge.Threshold.EXHAUSTED
            ).exists()
        )

    @override_settings(
        FAIR_USE_ENFORCEMENT="enforce",
        PLAN_LIMITS={"FREE": {"max_locals": 1, "max_invoices_per_month": 0}},
    )
    def test_record_exhausted_nudge_persists_after_rollback_and_is_idempotent(self):
        from django.db import transaction

        free_restaurant = make_restaurant(
            email="nudge_rollback@simbionte.test",
            is_pro=False,
            plan="FREE",
        )
        with self.assertRaises(QuotaExceeded):
            with transaction.atomic():
                fair_use.reserve_invoice_processing(make_ocr_invoice(free_restaurant))

        # El rollback revirtió el nudge creado dentro de reserve_invoice_processing
        self.assertFalse(
            QuotaNudge.objects.filter(
                restaurant=free_restaurant,
                threshold=QuotaNudge.Threshold.EXHAUSTED,
            ).exists()
        )

        fired_first = fair_use.record_exhausted_nudge(free_restaurant)
        fired_second = fair_use.record_exhausted_nudge(free_restaurant)

        self.assertEqual(fired_first, [QuotaNudge.Threshold.EXHAUSTED])
        self.assertEqual(fired_second, [])
        self.assertEqual(
            QuotaNudge.objects.filter(
                restaurant=free_restaurant,
                threshold=QuotaNudge.Threshold.EXHAUSTED,
            ).count(),
            1,
        )

    @override_settings(FAIR_USE_ENFORCEMENT="enforce", PLAN_LIMITS=pro_limit(5))
    def test_record_exhausted_nudge_is_noop_when_quota_not_exhausted(self):
        self.assertEqual(fair_use.record_exhausted_nudge(self.restaurant), [])
        self.assertFalse(QuotaNudge.objects.filter(restaurant=self.restaurant).exists())
