"""
finance/services/lemonsqueezy_client.py
--------------------------------------
Cliente server-side de Lemon Squeezy (Merchant of Record) para generación
dinámica de sesiones de checkout y validación estricta de URLs de pasarela.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlparse

import requests
from django.conf import settings

logger = logging.getLogger("finance")

LEMON_SQUEEZY_CHECKOUTS_URL = "https://api.lemonsqueezy.com/v1/checkouts"
VALID_CHECKOUT_CYCLES = frozenset({"monthly", "semiannual", "annual"})
SALES_REP_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_LS_RESOURCE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_FORBIDDEN_TRIAL_VARIANT_KEYS = frozenset({"CFO_PRO_ANNUAL_TRIAL"})


class LemonSqueezyConfigurationError(Exception):
    """Error lanzado cuando falta configuración obligatoria de Lemon Squeezy."""


class LemonSqueezyGatewayError(Exception):
    """Error lanzado ante fallos de red, HTTP o URL inválida de Lemon Squeezy."""


def validate_lemon_squeezy_url(raw_url: str | None) -> str:
    """
    Valida estrictamente que una URL devuelta por Lemon Squeezy use HTTPS,
    pertenezca a `lemonsqueezy.com` o `*.lemonsqueezy.com` y no contenga
    credenciales embebidas ni caracteres de control.
    """
    if not isinstance(raw_url, str):
        raise LemonSqueezyGatewayError("La pasarela no devolvió una URL válida.")

    cleaned = raw_url.strip()
    if not cleaned or any(ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in cleaned):
        raise LemonSqueezyGatewayError("La URL devuelta por la pasarela contiene caracteres no válidos.")

    try:
        parsed = urlparse(cleaned)
    except ValueError as exc:
        raise LemonSqueezyGatewayError("La URL devuelta por la pasarela no es válida.") from exc

    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme.lower() != "https"
        or not parsed.netloc
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or not (host == "lemonsqueezy.com" or host.endswith(".lemonsqueezy.com"))
    ):
        raise LemonSqueezyGatewayError("La pasarela no devolvió una URL HTTPS autorizada.")

    return cleaned


def validate_sales_rep_code(raw_code: Any) -> str | None:
    """Valida el código comercial contra `^[A-Za-z0-9_-]{1,64}$` o devuelve None si vacío."""
    if raw_code is None:
        return None
    if not isinstance(raw_code, str):
        raise TypeError("El código comercial debe ser una cadena de texto válida.")
    cleaned = raw_code.strip()
    if not cleaned:
        return None
    if not SALES_REP_CODE_RE.fullmatch(cleaned):
        raise ValueError("El código comercial contiene caracteres no permitidos.")
    return cleaned


def resolve_checkout_variant_key(
    cycle: str,
    *,
    has_used_trial: bool,
    skip_trial: bool = False,
) -> tuple[str, bool]:
    """
    Resuelve la clave de variante de Lemon Squeezy y si aplica trial de 7 días.

    Invariante de negocio (Opción B Diferenciada):
      - `annual`: SIEMPRE `("CFO_PRO_ANNUAL_DIRECT", False)` (cobro Día 1, sin trial).
      - `monthly` / `semiannual`: `*_DIRECT` (`False`) si `has_used_trial` o `skip_trial`;
        `*_TRIAL` (`True`) únicamente en primer uso sin omisión explícita.
    """
    if not isinstance(cycle, str):
        raise TypeError("El ciclo de facturación debe ser una cadena de texto.")

    normalized_cycle = cycle.strip().lower()
    if normalized_cycle not in VALID_CHECKOUT_CYCLES:
        raise ValueError("Ciclo de facturación no soportado. Usa monthly, semiannual o annual.")

    if normalized_cycle == "annual":
        return "CFO_PRO_ANNUAL_DIRECT", False

    prefix = "CFO_PRO_MONTHLY" if normalized_cycle == "monthly" else "CFO_PRO_SEMIANNUAL"
    if has_used_trial or skip_trial:
        return f"{prefix}_DIRECT", False
    return f"{prefix}_TRIAL", True


def _build_default_redirect_url() -> str:
    base_url = str(
        getattr(settings, "FRONTEND_APP_URL", "")
        or getattr(settings, "FRONTEND_URL", "https://app.simbionte.net")
        or "https://app.simbionte.net"
    ).strip().rstrip("/")
    return f"{base_url}/?checkout=success"


def create_checkout_session(
    *,
    user_id: int,
    email: str,
    restaurant_id: int,
    variant_key: str,
    sales_rep_code: str | None = None,
    redirect_url: str | None = None,
    timeout: int = 10,
) -> str:
    """
    Crea una sesión de checkout dinámica en Lemon Squeezy (POST /v1/checkouts)
    con `custom_data` server-side y valida la URL devuelta antes de retornarla.
    """
    normalized_key = (variant_key or "").strip().upper()
    if not normalized_key or normalized_key in _FORBIDDEN_TRIAL_VARIANT_KEYS:
        raise LemonSqueezyConfigurationError("Variante de checkout no permitida.")

    api_key = str(getattr(settings, "LEMON_SQUEEZY_API_KEY", "") or "").strip()
    store_id = str(getattr(settings, "LEMON_SQUEEZY_STORE_ID", "") or "").strip()
    variant_map = getattr(settings, "LEMON_SQUEEZY_VARIANT_MAP", {}) or {}
    raw_variant_id = variant_map.get(normalized_key)
    variant_id = str(raw_variant_id or "").strip() if raw_variant_id is not None else ""

    if not api_key or not store_id or not variant_id:
        raise LemonSqueezyConfigurationError(
            "La pasarela de facturación no está configurada completamente en el servidor."
        )

    if not _LS_RESOURCE_ID_RE.fullmatch(store_id) or not _LS_RESOURCE_ID_RE.fullmatch(variant_id):
        raise LemonSqueezyConfigurationError("Identificadores de tienda o variante inválidos.")

    validated_rep_code = validate_sales_rep_code(sales_rep_code)
    custom_payload: dict[str, str] = {
        "user_id": str(user_id),
        "restaurant_id": str(restaurant_id),
    }
    if validated_rep_code:
        custom_payload["sales_rep_code"] = validated_rep_code

    checkout_data: dict[str, Any] = {
        "custom": custom_payload,
    }
    cleaned_email = (email or "").strip()
    if cleaned_email:
        checkout_data["email"] = cleaned_email

    resolved_redirect = (redirect_url or "").strip() or _build_default_redirect_url()

    payload = {
        "data": {
            "type": "checkouts",
            "attributes": {
                "checkout_data": checkout_data,
                "product_options": {
                    "redirect_url": resolved_redirect,
                },
            },
            "relationships": {
                "store": {
                    "data": {
                        "type": "stores",
                        "id": store_id,
                    }
                },
                "variant": {
                    "data": {
                        "type": "variants",
                        "id": variant_id,
                    }
                },
            },
        }
    }

    try:
        resp = requests.post(
            LEMON_SQUEEZY_CHECKOUTS_URL,
            json=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/vnd.api+json",
                "Content-Type": "application/vnd.api+json",
            },
            timeout=timeout,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        logger.warning(
            "[Billing] Error de red creando sesión de checkout en Lemon Squeezy (user_id=%s variant=%s).",
            user_id,
            normalized_key,
        )
        raise LemonSqueezyGatewayError("No se pudo conectar con la pasarela de facturación.") from exc

    if resp.status_code not in (200, 201):
        logger.warning(
            "[Billing] Lemon Squeezy devolvió HTTP %s al crear checkout (user_id=%s variant=%s).",
            resp.status_code,
            user_id,
            normalized_key,
        )
        raise LemonSqueezyGatewayError("Error generando la sesión de pago en la pasarela.")

    try:
        resp_json = resp.json()
    except ValueError as exc:
        raise LemonSqueezyGatewayError("Respuesta JSON inválida de la pasarela.") from exc

    raw_checkout_url = ((resp_json.get("data") or {}).get("attributes") or {}).get("url")
    return validate_lemon_squeezy_url(raw_checkout_url)
