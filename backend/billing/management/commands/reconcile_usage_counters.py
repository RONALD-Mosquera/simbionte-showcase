"""
billing/management/commands/reconcile_usage_counters.py
-------------------------------------------------------
Recalcula la proyección `Restaurant.current_invoice_count` desde el libro.

El espejo existe solo para pintar listados sin una consulta de conteo por fila.
La regla que hace que no pueda hacer daño es asimétrica:

    la proyección NUNCA decide; el libro SIEMPRE manda.

Por eso este comando puede ejecutarse a diario sin miedo: si el espejo se
desviara (una devolución tardía, un backfill, un borrado manual en la BD), la
aplicación del límite seguiría siendo correcta y este comando solo pondría el
espejo en su sitio. Es observabilidad, no corrección.

Se ejecuta también en Celery Beat (03:30). Pensado como red de seguridad, no
como camino crítico.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from billing.periods import current_period
from billing.services.projection import apply_projection, reconcile_projection


class Command(BaseCommand):
    help = "Recalcula el espejo Restaurant.current_invoice_count desde el libro de consumo."

    def add_arguments(self, parser):
        parser.add_argument("--period", default=None, help="Periodo 'YYYY-MM' (por defecto, el actual).")
        parser.add_argument("--restaurant-id", type=int, default=None)
        parser.add_argument("--dry-run", action="store_true", help="Solo informa de las divergencias.")

    def handle(self, *args, **options):
        period = options["period"] or current_period()
        divergences = reconcile_projection(period=period, restaurant_id=options["restaurant_id"])

        if not divergences:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Periodo {period}: 0 divergencias entre el espejo y el libro. "
                    f"El contador visible es fiel."
                )
            )
            return

        prefix = "[DRY-RUN] " if options["dry_run"] else ""
        self.stdout.write(
            self.style.WARNING(
                f"{prefix}Periodo {period}: {len(divergences)} restaurante(s) "
                f"requieren sincronización del espejo."
            )
        )
        for row in divergences:
            if row["reason"] == "count":
                detail = f"contador desviado: espejo={row['projected']} → libro={row['ledger']}"
            elif row["reason"] == "period":
                detail = (
                    f"contador correcto ({row['ledger']}), periodo sin sellar "
                    f"({row['projected_period'] or '—'} → {period})"
                )
            else:
                detail = (
                    f"contador desviado: espejo={row['projected']} (periodo "
                    f"{row['projected_period'] or '—'}) → libro={row['ledger']} ({period})"
                )
            self.stdout.write(f"  · [{row['restaurant_id']}] {row['name']}: {detail}")

        if options["dry_run"]:
            return

        fixed = apply_projection(divergences, period=period)
        self.stdout.write(self.style.SUCCESS(f"Espejo sincronizado en {fixed} restaurante(s)."))
