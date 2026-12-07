"""
billing/services/projection.py
-----------------------------
Espejo del consumo para listados: `Restaurant.current_invoice_count`.

REGLA ASIMÉTRICA QUE HACE SEGURO ESTE MÓDULO
--------------------------------------------
    la proyección NUNCA decide; el libro SIEMPRE manda.

El espejo existe para pintar listados (el panel interno lista restaurantes y no
puede permitirse una consulta de conteo por fila). Ninguna decisión de bloqueo
se apoya en él: si divergiera, el límite seguiría aplicándose bien y lo único
que ocurriría es que un listado mostraría una cifra antigua hasta la siguiente
reconciliación.

Mantener esa asimetría es lo que permite tener un contador rápido sin volver a
caer en el problema original: un número que nadie sabe si es cierto.
"""

from __future__ import annotations

import logging
from typing import Any

from billing.periods import current_period

logger = logging.getLogger("billing.projection")


def sync_projection(restaurant: Any, period: str, count: int | None = None) -> None:
    """Actualiza el espejo del periodo en curso para un restaurante.

    Solo sincroniza el periodo actual: si una devolución llega tarde (una tarea
    que termina después del cambio de mes), estampar el periodo antiguo dejaría
    al tenant viendo el contador de un mes que ya no es el suyo.

    Se usa `update()` a propósito: no debe tocar `updated_at`, porque un cambio
    de consumo no es una edición del perfil del restaurante.
    """
    from billing.services.fair_use import used_invoices
    from users.models import Restaurant

    if period != current_period():
        return
    if count is None:
        count = used_invoices(restaurant, period)
    Restaurant.objects.filter(pk=restaurant.pk).update(
        current_invoice_count=count, usage_period=period
    )


def reconcile_projection(
    period: str | None = None, restaurant_id: int | None = None
) -> list[dict[str, Any]]:
    """Compara espejo y libro; devuelve las divergencias encontradas.

    Con `period=None` usa el mes en curso y **no escribe nada**: informar y
    corregir son responsabilidad del llamante, para que un dry-run sea
    trivialmente seguro.
    """
    from django.db.models import Count, Q

    from users.models import Restaurant

    period = period or current_period()
    filters = {"pk": restaurant_id} if restaurant_id else {}
    rows = (
        Restaurant.objects.filter(**filters)
        .annotate(
            ledger_count=Count(
                "processing_usage",
                filter=Q(
                    processing_usage__period=period,
                    processing_usage__is_billable=True,
                ),
            )
        )
        .values_list("pk", "name", "current_invoice_count", "usage_period", "ledger_count")
    )

    divergences: list[dict[str, Any]] = []
    for pk, name, projected, projected_period, ledger_count in rows:
        count_differs = projected != ledger_count
        period_unstamped = projected_period != period
        if not (count_differs or period_unstamped):
            continue

        # Distinguir "el contador miente" de "falta el sello del periodo" no es
        # cosmético: un restaurante que nunca ha consumido nada tiene 0 en el
        # espejo y 0 en el libro, y llamarlo "desviado" haría ruido todos los
        # días en el informe. Lo que le falta es la fecha, no el número.
        if count_differs and period_unstamped:
            reason = "count_and_period"
        elif count_differs:
            reason = "count"
        else:
            reason = "period"

        divergences.append(
            {
                "restaurant_id": pk,
                "name": name,
                "projected": projected,
                "projected_period": projected_period,
                "ledger": ledger_count,
                "reason": reason,
            }
        )
    return divergences


def apply_projection(divergences: list[dict[str, Any]], period: str | None = None) -> int:
    """Escribe el valor del libro en el espejo. Devuelve cuántos corrigió."""
    from users.models import Restaurant

    period = period or current_period()
    for row in divergences:
        Restaurant.objects.filter(pk=row["restaurant_id"]).update(
            current_invoice_count=row["ledger"], usage_period=period
        )
        logger.info(
            "[Proyección] Restaurante %s: espejo %s → libro %s (periodo %s).",
            row["restaurant_id"], row["projected"], row["ledger"], period,
        )
    return len(divergences)
