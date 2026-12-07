"""
billing/management/commands/backfill_processing_usage.py
--------------------------------------------------------
Reconstruye el libro de consumo Fair Use desde las facturas ya existentes.

POR QUÉ ES OBLIGATORIO ANTES DE ACTIVAR EL LÍMITE
-------------------------------------------------
El libro nace vacío. Si se activa el bloqueo sin rellenarlo, **todos los
clientes empiezan el mes en curso con la cuota entera otra vez**: un tenant que
lleva 480 facturas subidas aparecería con 0 y dispondría de 500 más. El
backfill cierra esa ventana.

Qué cuenta como consumo: una factura que entró por el pipeline de OCR, es
decir, la que tiene archivo. Las facturas creadas a mano por la API (sin
archivo) no pasaron por OCR y no consumen — coherente con la decisión Q2 del
Ticket 2.2 (se bloquea el procesamiento, no la entrada manual).

Las facturas en estado ERROR se cuentan: `Invoice` no almacena el código de
error del OCR, así que no se puede reconstruir si la devolución procedía. Se
prefiere contar de más (conservador para la plataforma) y decirlo en el
resumen antes que inventar una devolución histórica.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from billing.models import ProcessingUsage
from billing.periods import current_period, period_bounds
from finance.models import Invoice


class Command(BaseCommand):
    help = "Reconstruye el libro de consumo Fair Use (billing.ProcessingUsage) desde las facturas existentes."

    def add_arguments(self, parser):
        parser.add_argument(
            "--period",
            default=None,
            help="Periodo a reconstruir en formato 'YYYY-MM'. Por defecto, el mes en curso.",
        )
        parser.add_argument(
            "--restaurant-id",
            type=int,
            default=None,
            help="Limita el backfill a un único restaurante.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Muestra qué se haría sin escribir nada.",
        )

    def handle(self, *args, **options):
        period = options["period"] or current_period()
        restaurant_id = options["restaurant_id"]
        dry_run = options["dry_run"]

        try:
            start, end = period_bounds(period)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        qs = (
            Invoice.objects.filter(created_at__gte=start, created_at__lt=end)
            .filter(
                (Q(file__isnull=False) & ~Q(file=""))
                | (Q(image_file__isnull=False) & ~Q(image_file=""))
            )
            .exclude(usage_entries__isnull=False)  # idempotencia: ya tiene entrada
            .select_related("restaurant")
            .order_by("created_at")
        )
        if restaurant_id is not None:
            qs = qs.filter(restaurant_id=restaurant_id)

        pending = list(qs)
        if not pending:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Periodo {period}: nada que reconstruir. El libro ya refleja "
                    f"todas las facturas procesadas."
                )
            )
            return

        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f"[DRY-RUN] Periodo {period}: se crearían {len(pending)} entradas "
                    f"de consumo. No se ha escrito nada."
                )
            )
            self._print_breakdown(pending)
            return

        created = 0
        with transaction.atomic():
            for invoice in pending:
                entry = ProcessingUsage.objects.create(
                    restaurant=invoice.restaurant,
                    period=period,
                    kind=ProcessingUsage.Kind.INVOICE_OCR,
                    invoice_uuid=invoice.pk,
                    invoice=invoice,
                )
                # `created_at` es auto_now_add, así que la fila nace con la fecha
                # de hoy. Se corrige al momento real de la factura: si no, todas
                # las entradas del backfill parecerían del día del despliegue y
                # la auditoría del consumo sería inútil.
                ProcessingUsage.objects.filter(pk=entry.pk).update(
                    created_at=invoice.created_at
                )
                created += 1

        errors = sum(1 for inv in pending if inv.status == Invoice.Status.ERROR)
        self.stdout.write(
            self.style.SUCCESS(
                f"Periodo {period}: {created} entradas de consumo creadas."
            )
        )
        if errors:
            self.stdout.write(
                self.style.WARNING(
                    f"  · {errors} de ellas están en estado ERROR. Se cuentan como "
                    f"consumo porque el código de error histórico no es "
                    f"reconstruible (si procedía devolución, es manual)."
                )
            )
        self._print_breakdown(pending)

    def _print_breakdown(self, invoices: list[Invoice]) -> None:
        """Desglose por restaurante: es la cifra que se mira antes de activar."""
        by_restaurant: dict[int, int] = {}
        names: dict[int, str] = {}
        for invoice in invoices:
            r_id = int(invoice.restaurant.pk)
            by_restaurant[r_id] = by_restaurant.get(r_id, 0) + 1
            names[r_id] = invoice.restaurant.name
        for restaurant_id, count in sorted(by_restaurant.items(), key=lambda kv: -kv[1]):
            self.stdout.write(f"  · [{restaurant_id}] {names[restaurant_id]}: {count} facturas")
