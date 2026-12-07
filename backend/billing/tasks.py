"""
billing/tasks.py
----------------
Tareas asíncronas de la cuota Fair Use.

Hoy solo hay una, y es de mantenimiento: sincronizar el espejo del contador con
el libro de consumo. **No hay ninguna tarea de "reset mensual"**, y es
deliberado: el periodo es una clave (`"2026-09"`), no un estado. Al cambiar el
mes, la consulta cuenta filas de otra clave y la cuota vuelve sola. Un reset que
pueda fallar es un reset que algún día dejará a un cliente bloqueado para
siempre.
"""

from __future__ import annotations

import logging

from celery import shared_task

logger = logging.getLogger("billing.tasks")


@shared_task(name="billing.tasks.reconcile_usage_counters")
def reconcile_usage_counters() -> dict:
    """Sincroniza el espejo `current_invoice_count` con el libro de consumo.

    Es idempotente y barato. Si detecta divergencias, las corrige y las registra:
    una divergencia no es un fallo del límite (el límite lee el libro), es una
    señal de que algo escribió el contador por fuera del motor.
    """
    from .periods import current_period
    from .services.projection import apply_projection, reconcile_projection

    period = current_period()
    try:
        divergences = reconcile_projection(period=period)
    except Exception:  # pragma: no cover - salvaguarda operativa
        logger.exception("[Billing] Fallo reconciliando contadores de cuota.")
        return {"status": "error", "error": "reconcile_failed"}

    if not divergences:
        logger.info("[Billing] Reconciliación de cuota %s: sin divergencias.", period)
        return {"status": "success", "period": period, "divergences": 0, "fixed": 0}

    fixed = apply_projection(divergences, period=period)
    logger.warning(
        "[Billing] Reconciliación de cuota %s: %d divergencia(s) corregida(s). %s",
        period, fixed, [row["restaurant_id"] for row in divergences],
    )
    return {"status": "success", "period": period, "divergences": len(divergences), "fixed": fixed}
