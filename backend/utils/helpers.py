"""
utils/helpers.py
----------------
Utilidades transversales para el backend de Simbionte.

Consolida la conversión numérica defensiva, el parseo de fechas y el despacho
resiliente de tareas asíncronas de Celery previniendo excepciones no controladas.
"""

from __future__ import annotations

import datetime
import ipaddress
import logging
from decimal import Decimal, InvalidOperation
from typing import Any, overload

from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.settings import api_settings

logger = logging.getLogger(__name__)


class CSVExportRenderer(BaseRenderer):
    """Permite negociación `?format=csv` en endpoints DRF que devuelven HttpResponse CSV o JSON en errores."""

    media_type = "text/csv"
    format = "csv"
    charset = "utf-8"

    def render(self, data: Any, accepted_media_type: str | None = None, renderer_context: Any = None) -> bytes:
        if isinstance(data, bytes):
            return data
        if isinstance(data, str):
            return data.encode("utf-8")
        if renderer_context is not None and renderer_context.get("response") is not None:
            renderer_context["response"]["Content-Type"] = "application/json; charset=utf-8"
        return JSONRenderer().render(
            data,
            accepted_media_type="application/json",
            renderer_context=renderer_context,
        )


def _parse_valid_ip(raw_ip: Any) -> str | None:
    """Valida una dirección IPv4/IPv6 y devuelve su representación canónica."""
    if not isinstance(raw_ip, str):
        return None
    candidate = raw_ip.strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def get_client_ip(request: Any) -> str | None:
    """
    Extrae de forma segura la IP real del cliente respetando `api_settings.NUM_PROXIES`
    desde la derecha de `X-Forwarded-For` y validando con `ipaddress.ip_address`.
    """
    meta = getattr(request, "META", None)
    if not isinstance(meta, dict):
        return None

    try:
        raw_proxies: Any = getattr(api_settings, "NUM_PROXIES", 0) or 0
        num_proxies = int(raw_proxies)
    except (TypeError, ValueError):
        num_proxies = 0

    xff = meta.get("HTTP_X_FORWARDED_FOR")
    if num_proxies > 0 and isinstance(xff, str) and xff.strip():
        addrs = [part.strip() for part in xff.split(",") if part.strip()]
        if addrs:
            candidate = addrs[-min(num_proxies, len(addrs))]
            parsed_xff = _parse_valid_ip(candidate)
            if parsed_xff is not None:
                return parsed_xff

    return _parse_valid_ip(meta.get("REMOTE_ADDR"))


@overload
def safe_decimal(
    val: Any,
    default: Decimal,
    field_name: str = "amount",
) -> Decimal: ...


@overload
def safe_decimal(
    val: Any,
    default: None = None,
    field_name: str = "amount",
) -> Decimal | None: ...


def safe_decimal(
    val: Any,
    default: Decimal | None = None,
    field_name: str = "amount",
) -> Decimal | None:
    """
    Convierte de forma defensiva cualquier entrada a Decimal.
    Si el valor es None, string vacío, no finito (NaN/Inf) o inválido, devuelve
    el valor default y emite un log de advertencia controlado sin interrumpir la ejecución.
    """
    if val is None or val == "":
        return default
    try:
        dec = Decimal(str(val))
    except (InvalidOperation, TypeError, ValueError) as err:
        logger.warning(
            "[safe_decimal] Valor inválido para %s: %r. Usando default %s. Error: %s",
            field_name, val, default, err,
        )
        return default
    if not dec.is_finite():
        logger.warning(
            "[safe_decimal] Valor no finito para %s: %r. Usando default %s.",
            field_name, val, default,
        )
        return default
    return dec


def parse_safe_date(val: Any) -> datetime.date | None:
    """
    Parsea de forma defensiva strings o fechas ISO/estándar.
    Soporta datetime.date, datetime.datetime y formatos ISO ('YYYY-MM-DD', 'DD/MM/YYYY', 'DD-MM-YYYY', 'YYYY/MM/DD').
    """
    if not val:
        return None
    if isinstance(val, datetime.date) and not isinstance(val, datetime.datetime):
        return val
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, str):
        val_clean = val.strip()
        try:
            return datetime.date.fromisoformat(val_clean[:10])
        except (ValueError, TypeError):
            for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
                try:
                    return datetime.datetime.strptime(val_clean[:10], fmt).date()
                except (ValueError, TypeError):
                    continue
            logger.debug("[parse_safe_date] Formato no reconocido para valor fecha: %r", val)
    return None


def sanitize_csv_cell(value: Any) -> str:
    """
    Sanitiza valores de celda CSV frente a Formula Injection (CWE-1236).
    Preserva ceros numéricos (`0`, `Decimal("0.00")`) y neutraliza espacios/NBSP
    iniciales o prefijos susceptibles de interpretarse como fórmula.
    """
    if value is None:
        return ""
    text = str(value)
    stripped = text.lstrip(" \t\r\n\u00a0")
    if (stripped and stripped[0] in ("=", "+", "-", "@")) or (
        text and text[0] in ("\t", "\r", "\n")
    ):
        return f"'{text}"
    return text


def safe_celery_delay(task: Any, *args: Any, **kwargs: Any) -> tuple[Any | None, bool]:
    """
    Ejecuta task.delay(*args, **kwargs) con contención ante fallos del broker Redis.

    Si Redis está caído o inaccesible, captura la excepción, emite un log estructurado
    y devuelve (None, False), evitando que la vista HTTP lance un error 500 fatal.

    Returns:
        (async_result, True) si fue encolada exitosamente.
        (None, False) si el broker rechazó o no pudo recibir la tarea.
    """
    try:
        async_result = task.delay(*args, **kwargs)
        logger.info("[Celery Dispatch] Tarea %s despachada con task_id=%s", getattr(task, "name", str(task)), async_result.id)
        return async_result, True
    except Exception as exc:
        logger.error(
            "[Celery Dispatch] Error al despachar tarea %s al broker: %s. Operando en modo degradado.",
            getattr(task, "name", str(task)), exc,
        )
        return None, False
