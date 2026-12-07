"""
ai_core/services/telemetry.py
------------------------------
Persistencia de la telemetría de consumo IA.

POR QUÉ ESTE MÓDULO ES LO PRIMERO QUE SE IMPLEMENTA
---------------------------------------------------
El plan original del Ticket 2.1 prometía en su FASE 3 "reducir costes de lectura
recurrente hasta en un 90 %" y en la FASE 5 "verificar el cortafuegos con mocks".
Ninguna de las dos cosas es verificable sin telemetría: no había una sola línea
en el proyecto que leyese ``usage_metadata`` o ``prompt_cache_hit_tokens``.

Sin estas filas:
  * No se puede afirmar ni refutar un ahorro.
  * No se puede calibrar un presupuesto de tokens con datos.
  * No se puede detectar un tenant cuyo coste se dispara.

Por eso la telemetría es la FASE 1 del plan corregido y no la FASE 5.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from .token_engine import compute_cost_eur, compute_cost_usd, provider_for_model

if TYPE_CHECKING:  # pragma: no cover - solo para anotaciones de tipo
    from ai_core.models import TokenUsageLog

logger = logging.getLogger("ai_core.telemetry")


@dataclass
class UsageRecord:
    """Consumo medido de una llamada, antes de persistirlo."""

    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    tokens_truncated: int = 0
    count_method: str = "tiktoken"
    is_estimate: bool = True
    latency_ms: int = 0
    outcome: str = "success"
    error_message: str = ""


def record_usage(
    *,
    task_type: str,
    model: str,
    usage: UsageRecord,
    restaurant_id: int | None = None,
) -> "TokenUsageLog | None":
    """Persiste una fila de telemetría.

    Nunca lanza: un fallo al registrar métricas no debe tumbar una extracción de
    factura que ya se ha pagado. El fallo se registra en el log.

    Args:
        task_type: ``TokenUsageLog.TaskType`` value.
        model: Modelo facturado.
        usage: Consumo medido.
        restaurant_id: Tenant, si aplica.

    Returns:
        La instancia creada, o ``None`` si la persistencia falló.
    """
    from ai_core.models import TokenUsageLog

    try:
        cost_usd = compute_cost_usd(
            model, usage.input_tokens, usage.output_tokens, usage.cached_tokens
        )
        cost_eur = compute_cost_eur(
            model, usage.input_tokens, usage.output_tokens, usage.cached_tokens
        )
        saved = _savings_usd(model, usage.cached_tokens)

        log = TokenUsageLog.objects.create(
            restaurant_id=restaurant_id,
            task_type=task_type,
            provider=provider_for_model(model),
            model=model,
            input_tokens=max(0, usage.input_tokens),
            output_tokens=max(0, usage.output_tokens),
            cached_tokens=max(0, min(usage.cached_tokens, usage.input_tokens)),
            tokens_truncated=max(0, usage.tokens_truncated),
            cost_usd=cost_usd,
            cost_eur=cost_eur,
            saved_usd=saved,
            count_method=usage.count_method,
            is_estimate=usage.is_estimate,
            outcome=usage.outcome,
            latency_ms=usage.latency_ms,
            error_message=(usage.error_message or "")[:2000],
        )
        from .token_budget import invalidate_monthly_spend_cache

        invalidate_monthly_spend_cache(restaurant_id=restaurant_id)
        return log
    except Exception as exc:  # pragma: no cover - defensivo por diseño
        logger.error(
            "[Telemetry] No se pudo registrar el consumo (modelo=%s, tarea=%s): %s. "
            "La llamada NO se ve afectada, pero se pierde trazabilidad de coste.",
            model, task_type, exc,
        )
        return None


def _savings_usd(model: str, cached_tokens: int) -> Decimal:
    from .token_engine import cache_savings_usd

    return cache_savings_usd(model, cached_tokens)


# ---------------------------------------------------------------------------
# Agregaciones para reporting de Unit Economics
# ---------------------------------------------------------------------------

def monthly_cost_summary(restaurant_id: int, year: int, month: int) -> dict:
    """Resumen de coste de un tenant en un mes. Base del control de Unit Economics."""
    from django.db.models import Avg, Count, Sum

    from ai_core.models import TokenUsageLog

    aggregate = TokenUsageLog.objects.filter(
        restaurant_id=restaurant_id,
        created_at__year=year,
        created_at__month=month,
    ).aggregate(
        calls=Count("id"),
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        cached_tokens=Sum("cached_tokens"),
        truncated_tokens=Sum("tokens_truncated"),
        cost_eur=Sum("cost_eur"),
        saved_usd=Sum("saved_usd"),
        avg_latency=Avg("latency_ms"),
    )

    input_tokens = aggregate["input_tokens"] or 0
    cached_tokens = aggregate["cached_tokens"] or 0

    return {
        "restaurant_id": restaurant_id,
        "period": f"{year}-{month:02d}",
        "calls": aggregate["calls"] or 0,
        "input_tokens": input_tokens,
        "output_tokens": aggregate["output_tokens"] or 0,
        "cached_tokens": cached_tokens,
        "truncated_tokens": aggregate["truncated_tokens"] or 0,
        "cache_hit_rate": round(cached_tokens / input_tokens, 4) if input_tokens else 0.0,
        "cost_eur": float(aggregate["cost_eur"] or 0),
        "saved_usd": float(aggregate["saved_usd"] or 0),
        "avg_latency_ms": int(aggregate["avg_latency"] or 0),
    }


def budget_alerts(monthly_budget_eur: Decimal | None = None) -> list[dict]:
    """Tenants que han superado el presupuesto mensual de IA.

    Esta es la métrica que el plan original intentaba proteger con un techo de
    tokens. Expresada en euros sobre datos medidos, sí protege el margen.
    """
    from django.db.models import Count, Sum
    from django.utils import timezone

    from ai_core.models import TokenUsageLog
    from .token_budget import MONTHLY_BUDGET_EUR

    budget = monthly_budget_eur or MONTHLY_BUDGET_EUR
    now = timezone.now()

    rows = (
        TokenUsageLog.objects.filter(
            created_at__year=now.year,
            created_at__month=now.month,
            restaurant__isnull=False,
        )
        .values("restaurant_id", "restaurant__name")
        .annotate(cost_eur=Sum("cost_eur"), calls=Count("id"))
        .filter(cost_eur__gt=budget)
        .order_by("-cost_eur")
    )

    return [
        {
            "restaurant_id": row["restaurant_id"],
            "restaurant_name": row["restaurant__name"],
            "cost_eur": float(row["cost_eur"] or 0),
            "budget_eur": float(budget),
            "calls": row["calls"] or 0,
            "overage_ratio": round(float(row["cost_eur"] or 0) / float(budget), 2) if budget else 0.0,
        }
        for row in rows
    ]


__all__ = ["UsageRecord", "budget_alerts", "monthly_cost_summary", "record_usage"]
