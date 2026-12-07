"""
ai_core/tasks.py
-----------------
Tareas asíncronas del motor IA.

Relación con el plan original del Ticket 2.1
--------------------------------------------
El plan pedía una tarea de "warmup de caché a las 4:00 AM". Se ha sustituido por
dos tareas con una justificación económica real:

  * ``purge_expired_ai_caches`` — un ``CachedContent`` de Gemini **se factura por
    almacenamiento mientras existe**. Sin limpieza, los objetos huérfanos de
    tenants inactivos acumulan coste invisible. La tarea de warmup no habría
    evitado ni un céntimo: la caché de DeepSeek es automática y la de Gemini se
    crea bajo demanda en el camino crítico.

  * ``audit_ai_token_budget`` — vigila el gasto por tenant frente al presupuesto
    de Unit Economics (1 €/mes, del plan PRO a 149 €/mes). Es el control de coste
    que el techo de tokens del plan original pretendía ser y no era.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from redis.exceptions import RedisError

logger = logging.getLogger("ai_core.tasks")

_MADRID_TZ = ZoneInfo("Europe/Madrid")
_LUNCH_PEAK_START_MINS = 13 * 60 + 30
_LUNCH_PEAK_END_MINS = 16 * 60
_DINNER_PEAK_START_MINS = 20 * 60 + 30
_DINNER_PEAK_END_MINS = 23 * 60 + 30


def _coerce_aware_datetime(value: datetime | str | None) -> datetime:
    if value is None:
        return timezone.now()
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
    else:
        parsed = value
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, _MADRID_TZ)
    return parsed


def is_hospitality_offpeak_window(now: datetime | str | None = None) -> bool:
    """Devuelve True si `now` (Europe/Madrid) está fuera de las horas pico de servicio.

    Ventanas prohibidas (servicio hostelería):
      - Comida: 13:30 <= t < 16:00
      - Cena:   20:30 <= t < 23:30
    """
    current_now = _coerce_aware_datetime(now)
    madrid_now = timezone.localtime(current_now, _MADRID_TZ)
    total_mins = madrid_now.hour * 60 + madrid_now.minute
    in_lunch_peak = _LUNCH_PEAK_START_MINS <= total_mins < _LUNCH_PEAK_END_MINS
    in_dinner_peak = _DINNER_PEAK_START_MINS <= total_mins < _DINNER_PEAK_END_MINS
    return not (in_lunch_peak or in_dinner_peak)


@shared_task(name="ai_core.tasks.purge_expired_ai_caches")
def purge_expired_ai_caches() -> dict:
    """Borra las cachés explícitas de Gemini que ya han expirado.

    Devuelve cuántas se limpiaron. Es idempotente y seguro de ejecutar en paralelo
    (la selección se hace por ``expires_at < now`` y el borrado es best-effort).
    """
    from .services.caching_service import CacheRouter

    try:
        cleaned = CacheRouter().cleanup_expired()
    except Exception as exc:
        logger.error("[AI Tasks] Fallo purgando cachés expiradas: %s", exc, exc_info=True)
        return {"status": "error", "error": str(exc)}

    logger.info("[AI Tasks] Purga de cachés completada: %d objetos liberados.", cleaned)
    return {"status": "success", "caches_purged": cleaned}


@shared_task(name="ai_core.tasks.audit_ai_token_budget")
def audit_ai_token_budget() -> dict:
    """Audita el gasto de IA del mes en curso frente al presupuesto por tenant.

    Emite un log de ERROR por cada tenant que supera el presupuesto. No envía
    notificaciones todavía: primero hay que observar el comportamiento real durante
    unas semanas antes de decidir el canal (email/WhatsApp) y el umbral de aviso.
    """
    from .services.telemetry import budget_alerts

    try:
        alerts = budget_alerts()
    except Exception as exc:
        logger.error("[AI Tasks] Fallo auditando presupuesto: %s", exc, exc_info=True)
        return {"status": "error", "error": str(exc)}

    for alert in alerts:
        logger.error(
            "[AI Tasks] PRESUPUESTO IA SUPERADO | tenant=%s (%s) | %.4f € de %.2f € "
            "| %d llamadas | %.0f %% del presupuesto",
            alert["restaurant_name"], alert["restaurant_id"], alert["cost_eur"],
            alert["budget_eur"], alert["calls"], alert["overage_ratio"] * 100,
        )

    if not alerts:
        logger.info("[AI Tasks] Auditoría de presupuesto: todos los tenants dentro de límite.")

    return {"status": "success", "tenants_over_budget": len(alerts), "alerts": alerts}


@shared_task(name="ai_core.tasks.dispatch_trial_retention_day5_task")
def dispatch_trial_retention_day5_task(
    now: datetime | str | None = None,
    respect_service_window: bool = True,
) -> dict:
    """[S2-F4-01] Despacha webhook WF-05 a n8n para usuarios en Día 5-6 de despliegue inicial.

    Evalúa la ventana de servicio de hostelería (Europe/Madrid), filtra usuarios `ON_TRIAL`
    con `is_pro=True` cuyo tiempo restante esté entre 1 y 3 días, aplica idempotencia
    por `(user_id, trial_ends_at.date())` y firma el payload con HMAC-SHA256.
    """
    from ai_core.models import AIEngineConfig
    from ai_core.services.metrics_service import MetricsService
    from finance.models import Invoice
    from users.models import CustomUser
    from utils.m2m_hmac import (
        build_m2m_hmac_headers,
        is_safe_n8n_webhook_url,
        normalize_e164_phone,
    )

    current_now = _coerce_aware_datetime(now)
    madrid_now = timezone.localtime(current_now, _MADRID_TZ)

    if respect_service_window and not is_hospitality_offpeak_window(current_now):
        logger.info(
            "[WF-05 Retention] Ejecución diferida por ventana pico de hostelería (%s Europe/Madrid).",
            madrid_now.isoformat(),
        )
        return {
            "status": "deferred_peak_service_window",
            "madrid_time": madrid_now.isoformat(),
            "sent": 0,
        }

    webhook_url = (getattr(settings, "N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL", "") or "").strip()
    if not webhook_url:
        logger.info("[WF-05 Retention] N8N_WF05_TRIAL_RETENTION_WEBHOOK_URL no configurado; omitiendo envío.")
        return {"status": "skipped_unconfigured", "sent": 0}

    is_safe, scheme, hostname = is_safe_n8n_webhook_url(webhook_url)
    if not is_safe:
        logger.error(
            "[WF-05 Retention] URL rechazada por política anti-SSRF (scheme=%s, host=%s).",
            scheme or "<empty>",
            hostname or "<empty>",
        )
        return {"status": "aborted_invalid_webhook_url", "sent": 0}

    hmac_secret = (getattr(settings, "N8N_WEBHOOK_HMAC_SECRET", "") or "").strip()
    if not hmac_secret:
        logger.error("[WF-05 Retention] N8N_WEBHOOK_HMAC_SECRET vacío; abortado (fail-closed).")
        return {"status": "aborted_missing_hmac_secret", "sent": 0}

    window_start = current_now + timedelta(days=1)
    window_end = current_now + timedelta(days=3)

    candidates = (
        CustomUser.objects.select_related("restaurant")
        .filter(
            role=CustomUser.Role.OWNER,
            is_active=True,
            subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
            is_pro=True,
            trial_ends_at__gt=current_now,
            trial_ends_at__gte=window_start,
            trial_ends_at__lte=window_end,
        )
        .exclude(subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER)
        .order_by("id")
    )

    frontend_url = (
        getattr(settings, "FRONTEND_APP_URL", "")
        or getattr(settings, "FRONTEND_URL", "https://app.simbionte.net")
        or "https://app.simbionte.net"
    ).rstrip("/")
    annual_upgrade_url = f"{frontend_url}/pricing?cycle=annual&upgrade=1"
    savings_since = current_now - timedelta(days=7)

    sent_count = 0
    skipped_duplicate = 0
    skipped_opt_out = 0
    failed_count = 0

    for user in candidates:
        restaurant = getattr(user, "restaurant", None)
        if restaurant is None or user.trial_ends_at is None:
            continue

        ai_cfg = AIEngineConfig.objects.filter(restaurant=restaurant).first()
        notify_whatsapp = ai_cfg.notify_via_whatsapp if ai_cfg is not None else False
        raw_phone = (getattr(user, "phone", "") or "").strip()
        if not notify_whatsapp or not raw_phone:
            skipped_opt_out += 1
            continue

        try:
            owner_e164 = normalize_e164_phone(raw_phone)
        except ValueError:
            logger.warning(
                "[WF-05 Retention] Teléfono no normalizable a E.164 para user_id=%s.",
                user.id,
            )
            skipped_opt_out += 1
            continue

        cache_key = f"wf05:retention:{user.id}:{user.trial_ends_at.date().isoformat()}"
        cache_acquired = False
        try:
            acquired = cache.add(cache_key, 1, timeout=7 * 86400)
            cache_acquired = acquired
        except (RedisError, OSError) as exc:
            logger.warning(
                "[WF-05 Retention] Error accediendo a caché idempotente (%s); omitiendo envío (fail-closed): %s",
                cache_key,
                exc,
            )
            failed_count += 1
            continue

        if not acquired:
            skipped_duplicate += 1
            continue

        detected_savings_eur = round(
            MetricsService._compute_weekly_savings(restaurant, savings_since),
            2,
        )
        processed_invoices_count = Invoice.objects.filter(
            restaurant=restaurant,
            status=Invoice.Status.PROCESSED,
        ).count()
        days_remaining = max(1, int((user.trial_ends_at - current_now).total_seconds() // 86400))
        if days_remaining == 1:
            activation_when = "Mañana"
        elif days_remaining == 2:
            activation_when = "Pasado mañana"
        else:
            activation_when = f"En {days_remaining} días"

        message = (
            f"En 5 días detectamos {detected_savings_eur:.2f} € en desviaciones sobre tus "
            f"{processed_invoices_count} facturas. {activation_when} se activa tu plan completo "
            f"de 500 docs y exportaciones."
        )
        event_id = str(uuid.uuid4())
        payload = {
            "event_id": event_id,
            "event": "trial.retention_day5",
            "timestamp": current_now.isoformat(),
            "user_id": user.id,
            "restaurant_id": restaurant.id,
            "restaurant_name": restaurant.name,
            "whatsapp": owner_e164,
            "notify_via_whatsapp": True,
            "trial_ends_at": user.trial_ends_at.isoformat(),
            "days_remaining": days_remaining,
            "detected_savings_eur": detected_savings_eur,
            "processed_invoices_count": processed_invoices_count,
            "annual_upgrade_url": annual_upgrade_url,
            "message": message,
        }

        raw_body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        headers = build_m2m_hmac_headers(raw_body, hmac_secret, event_id=event_id)

        try:
            response = requests.post(
                webhook_url,
                data=raw_body,
                headers=headers,
                timeout=(2, 4),
                allow_redirects=False,
            )
            response.raise_for_status()
            sent_count += 1
        except (requests.exceptions.RequestException, OSError) as exc:
            failed_count += 1
            if cache_acquired:
                try:
                    cache.delete(cache_key)
                except (RedisError, OSError) as cache_exc:
                    logger.debug(
                        "[WF-05 Retention] No se pudo limpiar clave idempotente %s: %s",
                        cache_key,
                        cache_exc,
                    )
            logger.warning(
                "[WF-05 Retention] Error enviando webhook WF-05 para user_id=%s: %s",
                user.id,
                exc,
            )

    return {
        "status": "completed",
        "madrid_time": madrid_now.isoformat(),
        "sent": sent_count,
        "skipped_duplicate": skipped_duplicate,
        "skipped_opt_out": skipped_opt_out,
        "failed": failed_count,
    }


__all__ = [
    "audit_ai_token_budget",
    "dispatch_trial_retention_day5_task",
    "is_hospitality_offpeak_window",
    "purge_expired_ai_caches",
]
