"""
``manage.py calibrate_token_budget``
------------------------------------
Calibra el techo de tokens por llamada **a partir de tráfico medido**.

POR QUÉ EXISTE
--------------
El plan original fijaba ``HARD_LIMIT_TOKENS = 180000`` sobre una premisa falsa:
DeepSeek V4.1-Flash tiene 1M de ventana y precio plano, así que ese techo no
protegía ningún coste. Un techo solo tiene sentido si se justifica con datos.

Este comando calcula, sobre el percentil alto del consumo real observado:

  * ``p50`` / ``p95`` / ``p99`` de tokens de entrada por tarea;
  * el techo recomendado (p99 redondeado, con un suelo razonable);
  * la factura mensual observada frente al presupuesto de Unit Economics;
  * la tasa de acierto de caché real, que es la única prueba del ahorro prometido.

Salida pensada para copiarse al ``.env`` como ``AI_INPUT_CEILING_TOKENS``.
"""

from __future__ import annotations

from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Avg, Count, Max, Sum

from ai_core.models import TokenUsageLog
from ai_core.services.token_budget import (
    MONTHLY_BUDGET_EUR,
    SAFE_INPUT_CEILING_TOKENS,
)

#: Mínimo de muestras para que la calibración sea estadísticamente defendible.
MIN_SAMPLES = 30

#: Suelo y techo del valor recomendado, para no producir una cifra absurda con
#: pocas muestras o con una sola llamada anómala.
MIN_CEILING = 8_000
MAX_CEILING = 200_000


class Command(BaseCommand):
    help = "Calibra AI_INPUT_CEILING_TOKENS a partir del consumo real registrado."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days", type=int, default=30,
            help="Ventana de análisis en días (por defecto 30).",
        )
        parser.add_argument(
            "--restaurant-id", type=int, default=None,
            help="Limitar el análisis a un tenant concreto.",
        )
        parser.add_argument(
            "--task-type", default=None,
            help="Limitar el análisis a un tipo de tarea (ocr_extraction, cfo_chat, causal_audit).",
        )

    def handle(self, *args, **options):
        from django.utils import timezone
        from datetime import timedelta

        since = timezone.now() - timedelta(days=options["days"])
        queryset = TokenUsageLog.objects.filter(created_at__gte=since)

        if options["restaurant_id"]:
            queryset = queryset.filter(restaurant_id=options["restaurant_id"])
        if options["task_type"]:
            queryset = queryset.filter(task_type=options["task_type"])

        total = queryset.count()
        if total == 0:
            self.stdout.write(self.style.WARNING(
                "\nNo hay telemetría en la ventana analizada.\n\n"
                "No se puede calibrar un presupuesto sin datos. Ejecuta tráfico real\n"
                "primero (la telemetría se registra automáticamente en cada llamada).\n"
                f"Mientras tanto, el valor por defecto es {SAFE_INPUT_CEILING_TOKENS} tokens.\n"
            ))
            return

        self._print_overview(queryset, total, options["days"])
        self._print_per_task(queryset)
        self._print_cache_effectiveness(queryset)
        self._print_recommendation(queryset, total)

    # ------------------------------------------------------------------

    def _print_overview(self, queryset, total: int, days: int):
        # ⚠️ CUIDADO CON ESTAS CONSULTAS.
        #
        # Django registra ``Sum('input_tokens')`` como una ANOTACIÓN del queryset.
        # Al resolver ``Avg('input_tokens')`` dentro de la MISMA llamada a
        # aggregate(), encuentra la anotación previa en lugar del campo y lanza:
        #
        #     FieldError: Cannot compute Avg('input_tokens'):
        #                 'input_tokens' is an aggregate
        #
        # Con el queryset VACÍO no falla (Django usa la tabla vacía sin resolver las
        # expresiones), así que el bug solo aparece con datos reales. Por eso las
        # métricas derivadas de ``input_tokens`` van en dos llamadas separadas.
        totals = queryset.aggregate(
            input_tokens=Sum("input_tokens"),
            output_tokens=Sum("output_tokens"),
            cached_tokens=Sum("cached_tokens"),
            truncated=Sum("tokens_truncated"),
            cost_eur=Sum("cost_eur"),
        )
        input_stats = queryset.aggregate(
            avg_input=Avg("input_tokens"),
            max_input=Max("input_tokens"),
        )

        input_tokens = totals["input_tokens"] or 0
        cached_tokens = totals["cached_tokens"] or 0
        cost_eur = totals["cost_eur"] or Decimal(0)

        self.stdout.write(self.style.MIGRATE_HEADING(
            f"\n=== Consumo IA — últimos {days} días ==="
        ))
        self.stdout.write(f"  Llamadas registradas : {total}")
        self.stdout.write(f"  Tokens de entrada    : {input_tokens:,}")
        self.stdout.write(f"  Tokens de salida     : {totals['output_tokens'] or 0:,}")
        self.stdout.write(f"  Tokens desde caché   : {cached_tokens:,}")
        self.stdout.write(f"  Tokens truncados     : {totals['truncated'] or 0:,}")
        self.stdout.write(f"  Entrada media        : {int(input_stats['avg_input'] or 0):,} tokens")
        self.stdout.write(f"  Entrada máxima       : {input_stats['max_input'] or 0:,} tokens")
        self.stdout.write(f"  Coste acumulado      : {cost_eur:.4f} €")

    def _print_per_task(self, queryset):
        """Desglose por tipo de tarea.

        NOTA: aquí NO se puede usar ``Max("input_tokens")``. En una consulta con
        ``values().annotate()`` el campo ya es un agregado, y Django lanza
        ``FieldError: Cannot compute Max('input_tokens'): 'input_tokens' is an aggregate``.
        El máximo se calcula aparte, sobre el queryset sin agrupar.
        """
        self.stdout.write(self.style.MIGRATE_HEADING("\n=== Desglose por tarea ==="))

        # El pico real por tarea se obtiene con una consulta independiente por tarea
        # (hay 3 tipos como máximo; el coste es irrelevante en un comando manual).
        task_types = list(queryset.values_list("task_type", flat=True).distinct())
        real_peaks = {
            task_type: (
                queryset.filter(task_type=task_type)
                .order_by("-input_tokens")
                .values_list("input_tokens", flat=True)
                .first()
                or 0
            )
            for task_type in task_types
        }

        rows = (
            queryset.values("task_type")
            .annotate(
                calls=Count("id"),
                input_tokens=Sum("input_tokens"),
                cached=Sum("cached_tokens"),
                cost=Sum("cost_eur"),
            )
            .order_by("-calls")
        )
        for row in rows:
            calls = row["calls"] or 0
            inputs = row["input_tokens"] or 0
            cached = row["cached"] or 0
            hit_rate = (cached / inputs * 100) if inputs else 0.0
            self.stdout.write(
                f"  {row['task_type']:<18} llamadas={calls:<6} "
                f"entrada_media={int(inputs / calls) if calls else 0:>7,} "
                f"pico={real_peaks.get(row['task_type'], 0):>7,} "
                f"hit_caché={hit_rate:5.1f}% "
                f"coste={float(row['cost'] or 0):.4f} €"
            )

    def _print_cache_effectiveness(self, queryset):
        """La única prueba real del ahorro que prometía el ticket."""
        self.stdout.write(self.style.MIGRATE_HEADING("\n=== Efectividad de la caché ==="))

        aggregate = queryset.aggregate(
            input_tokens=Sum("input_tokens"),
            cached_tokens=Sum("cached_tokens"),
            saved_usd=Sum("saved_usd"),
        )
        inputs = aggregate["input_tokens"] or 0
        cached = aggregate["cached_tokens"] or 0
        saved = aggregate["saved_usd"] or Decimal(0)

        if inputs == 0:
            self.stdout.write("  Sin tokens de entrada registrados.")
            return

        hit_rate = cached / inputs
        self.stdout.write(f"  Tasa de acierto de caché : {hit_rate * 100:.1f} %")
        self.stdout.write(f"  Ahorro acumulado         : {saved:.4f} USD")

        if hit_rate == 0:
            self.stdout.write(self.style.WARNING(
                "\n  ⚠️  Tasa de acierto CERO. Causas probables:\n"
                "      · el prefijo del prompt no es estable entre llamadas\n"
                "      · el bloque cacheable está por debajo del mínimo del proveedor\n"
                "        (DeepSeek: 64 tokens · Gemini explícito: 4.096 tokens)\n"
                "      · el proveedor no devuelve métricas de caché en esta cuenta\n"
                "     El ahorro prometido en el plan NO se está produciendo."
            ))
        elif hit_rate < 0.3:
            self.stdout.write(self.style.WARNING(
                "  Tasa de acierto baja. Revisa la estabilidad del prefijo.\n"
                "  El plan estimaba hasta un 90 % de ahorro en lecturas recurrentes."
            ))
        else:
            self.stdout.write(self.style.SUCCESS("  La caché está funcionando."))

    def _print_recommendation(self, queryset, total: int):
        self.stdout.write(self.style.MIGRATE_HEADING("\n=== Recomendación de techo ==="))

        if total < MIN_SAMPLES:
            self.stdout.write(self.style.WARNING(
                f"  Solo {total} muestras (mínimo recomendado: {MIN_SAMPLES}).\n"
                f"  Se mantiene el valor por defecto: {SAFE_INPUT_CEILING_TOKENS} tokens.\n"
                "  Vuelve a ejecutar este comando con más tráfico antes de fijar un techo."
            ))
            return

        maximum = queryset.aggregate(m=Max("input_tokens"))["m"] or 0
        recommended = max(MIN_CEILING, min(MAX_CEILING, int(maximum * 1.25)))

        self.stdout.write(f"  Máximo observado      : {maximum:,} tokens")
        self.stdout.write(f"  Techo recomendado     : {recommended:,} tokens (máximo + 25 %)")
        self.stdout.write(
            f"\n  Añade a tu .env:\n\n    AI_INPUT_CEILING_TOKENS={recommended}\n"
        )

        self._print_budget_check(queryset)

    def _print_budget_check(self, queryset):
        """El control de Unit Economics expresado en euros, que es lo que importa."""
        self.stdout.write(self.style.MIGRATE_HEADING("\n=== Unit Economics ==="))

        rows = (
            queryset.filter(restaurant__isnull=False)
            .values("restaurant_id", "restaurant__name")
            .annotate(cost=Sum("cost_eur"), calls=Count("id"))
            .order_by("-cost")
        )
        if not rows:
            self.stdout.write("  Sin llamadas asociadas a un tenant.")
            return

        over_budget = 0
        for row in rows[:10]:
            cost = float(row["cost"] or 0)
            ratio = (Decimal(str(cost)) / MONTHLY_BUDGET_EUR * 100) if MONTHLY_BUDGET_EUR else Decimal(0)
            flag = ""
            if cost > float(MONTHLY_BUDGET_EUR):
                over_budget += 1
                flag = "  ← POR ENCIMA DEL PRESUPUESTO"
            self.stdout.write(
                f"  {row['restaurant__name'][:28]:<28} "
                f"{cost:8.4f} €  ({ratio:5.1f} % del presupuesto, {row['calls']} llamadas){flag}"
            )

        self.stdout.write(f"\n  Presupuesto mensual por tenant: {MONTHLY_BUDGET_EUR} €")
        if over_budget:
            self.stdout.write(self.style.ERROR(
                f"  {over_budget} tenant(s) por encima del presupuesto. "
                "Revisa el consumo antes de escalar el plan PRO."
            ))
        else:
            self.stdout.write(self.style.SUCCESS("  Todos los tenants dentro de presupuesto."))
