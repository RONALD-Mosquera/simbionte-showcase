"""
Tests de la ventana temporal de la cuota (`billing.periods`).

El plan original hablaba de "un contador que se resetea cada mes". Un contador
que se resetea necesita un trabajo que lo resetee, y si ese trabajo falla el
cliente queda bloqueado para siempre. Aquí el periodo es una CLAVE: al cambiar
el mes, la consulta cuenta filas de otra clave y la cuota vuelve sola.

Estos tests fijan esa propiedad y los bordes de fecha que la romperían
(diciembre → enero, y el cambio de mes en hora local en vez de UTC).
"""

from __future__ import annotations

from datetime import date, datetime
from datetime import timezone as dt_timezone

from django.test import SimpleTestCase
from django.utils import timezone

from billing.periods import (
    current_period,
    next_period,
    parse_period,
    period_bounds,
    period_of,
    resets_at,
)


class PeriodArithmeticTests(SimpleTestCase):
    def test_period_format_is_sortable(self):
        """'2026-09' ordena lexicográficamente igual que cronológicamente."""
        periods = ["2026-01", "2026-09", "2026-10", "2027-02"]
        self.assertEqual(sorted(periods), periods)

    def test_current_period_uses_local_date(self):
        self.assertEqual(current_period(date(2026, 9, 10)), "2026-09")
        self.assertEqual(current_period(date(2026, 12, 31)), "2026-12")

    def test_next_period_rolls_over_the_year(self):
        self.assertEqual(next_period("2026-12"), "2027-01")

    def test_next_period_handles_february(self):
        self.assertEqual(next_period("2026-02"), "2026-03")
        self.assertEqual(next_period("2024-02"), "2024-03")  # año bisiesto

    def test_parse_period_rejects_garbage(self):
        for invalid in ("2026", "2026-13", "septiembre", "", None, "2026-09-10"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_period(invalid)  # type: ignore[arg-type]

    def test_bounds_are_half_open(self):
        start, end = period_bounds("2026-09")
        self.assertEqual(timezone.localtime(start).date(), date(2026, 9, 1))
        self.assertEqual(timezone.localtime(end).date(), date(2026, 10, 1))
        self.assertLess(start, end)

    def test_resets_at_is_the_first_instant_of_next_month(self):
        reset = resets_at("2026-09")
        local = timezone.localtime(reset)
        self.assertEqual((local.year, local.month, local.day), (2026, 10, 1))
        self.assertEqual((local.hour, local.minute, local.second), (0, 0, 0))

    def test_period_of_a_moment_uses_local_time(self):
        """23:30 del día 31 en Madrid sigue siendo el mes que el cliente ve.

        Si el periodo se calculara en UTC, esa factura se contaría en el mes
        siguiente y el cliente perdería una unidad de cuota de un mes que para
        él todavía no ha terminado.
        """
        moment = timezone.make_aware(datetime(2026, 9, 30, 23, 30))
        self.assertEqual(period_of(moment), "2026-09")

    def test_period_of_accepts_utc_datetimes(self):
        moment = datetime(2026, 10, 1, 0, 30, tzinfo=dt_timezone.utc)
        # 00:30 UTC del 1 de octubre son las 02:30 en Madrid: mismo mes.
        self.assertEqual(period_of(moment), "2026-10")
