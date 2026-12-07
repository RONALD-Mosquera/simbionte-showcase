"""
utils/m2m_hmac.py
-----------------
Seguridad M2M compartida (HMAC-SHA256, ventana temporal, anti-replay, anti-SSRF)
y resolución unívoca de propietario/restaurante mediante teléfono canónico E.164
para la integración bidireccional WhatsApp <-> n8n <-> Django.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import re
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from django.conf import settings
from django.core.cache import InvalidCacheBackendError, cache, caches
from django.core.cache.backends.base import BaseCache
from django.core.cache.backends.locmem import LocMemCache
from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.response import Response

if TYPE_CHECKING:
    from users.models import CustomUser, Restaurant

logger = logging.getLogger("utils.m2m_hmac")

M2M_MAX_TIMESTAMP_SKEW_SECONDS = 300
M2M_REPLAY_TTL_SECONDS = 360

_EVENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_INT_TIMESTAMP_RE = re.compile(r"^\d{1,15}$")
_E164_CLEANUP_RE = re.compile(r"[\s\-().]+")
_ES_LOCAL_9_RE = re.compile(r"^[6789][0-9]{8}$")
_E164_CANONICAL_RE = re.compile(r"^\+[1-9][0-9]{6,14}$")

_local_replay_fallback = LocMemCache("simbionte-m2m-replay-fallback", {})


def _add_replay_key(cache_key: str) -> bool:
    """Registra una clave anti-replay en caché (`cache.add`). Devuelve False si ya existe."""
    try:
        return cache.add(cache_key, "1", timeout=M2M_REPLAY_TTL_SECONDS)
    except (RedisError, OSError) as exc:
        logger.warning(
            "[M2M HMAC] Error en caché primaria al registrar nonce (%s). Usando fallback local.",
            exc,
        )
        try:
            fallback: BaseCache = caches["throttle_fallback"]
        except (InvalidCacheBackendError, KeyError, RedisError, OSError):
            fallback = _local_replay_fallback
        return fallback.add(cache_key, "1", timeout=M2M_REPLAY_TTL_SECONDS)


def verify_m2m_hmac_request(request: Any) -> tuple[bytes, Response | None]:
    """
    Valida una petición M2M entrante firmada con HMAC-SHA256.

    IMPORTANTE: Lee `request.body` ANTES de acceder a `request.data` o
    `request.FILES` para evitar `RawPostDataException` en multipart/form-data.

    Headers obligatorios:
      - X-Simbionte-Timestamp: entero UNIX dentro de ±300s.
      - X-Simbionte-Event-Id: identificador único [A-Za-z0-9_-]{8,128}.
      - X-Simbionte-Signature: sha256=<hexdigest> sobre f"{ts}.".encode("utf-8") + raw_body.
    """
    raw_body: bytes = request.body or b""

    hmac_secret = (getattr(settings, "N8N_WEBHOOK_HMAC_SECRET", "") or "").strip()
    if not hmac_secret:
        logger.error("[M2M HMAC] N8N_WEBHOOK_HMAC_SECRET vacío; petición rechazada (fail-closed).")
        return b"", Response(
            {"error": "Unauthorized M2M request.", "code": "hmac_not_configured"},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    raw_ts = (request.headers.get("X-Simbionte-Timestamp") or "").strip()
    if not _INT_TIMESTAMP_RE.fullmatch(raw_ts):
        return b"", Response(
            {"error": "Missing or invalid X-Simbionte-Timestamp.", "code": "invalid_timestamp"},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    ts = int(raw_ts)
    if abs(time.time() - ts) > M2M_MAX_TIMESTAMP_SKEW_SECONDS:
        return b"", Response(
            {"error": "Expired X-Simbionte-Timestamp.", "code": "expired_timestamp"},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    event_id = (request.headers.get("X-Simbionte-Event-Id") or "").strip()
    if not _EVENT_ID_RE.fullmatch(event_id):
        return b"", Response(
            {"error": "Missing or invalid X-Simbionte-Event-Id.", "code": "invalid_event_id"},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    sig_header = (request.headers.get("X-Simbionte-Signature") or "").strip()
    if not sig_header.startswith("sha256="):
        return b"", Response(
            {"error": "Missing or malformed X-Simbionte-Signature.", "code": "invalid_signature"},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    provided_hex = sig_header[len("sha256="):].strip()
    if not _SHA256_HEX_RE.fullmatch(provided_hex):
        return b"", Response(
            {"error": "Malformed HMAC hex digest.", "code": "invalid_signature"},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    signing_input = f"{ts}.".encode("utf-8") + raw_body
    expected_hex = hmac.new(
        hmac_secret.encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_hex, provided_hex.lower()):
        return b"", Response(
            {"error": "Invalid HMAC signature.", "code": "invalid_signature"},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    # Si el payload es JSON con "event_id", vincularlo criptográficamente al header
    if raw_body.lstrip().startswith(b"{"):
        try:
            parsed_json = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed_json = None
        if isinstance(parsed_json, dict) and "event_id" in parsed_json:
            body_event_id = str(parsed_json["event_id"])
            if not hmac.compare_digest(body_event_id, event_id):
                return b"", Response(
                    {"error": "X-Simbionte-Event-Id mismatch with payload event_id.", "code": "event_id_mismatch"},
                    status=status.HTTP_401_UNAUTHORIZED,
                )

    # Anti-replay vinculado tanto al event_id como al digest de signing_input
    sig_digest = hashlib.sha256(signing_input).hexdigest()
    added_evt = _add_replay_key(f"m2m_replay:{event_id}")
    added_sig = _add_replay_key(f"m2m_replay_sig:{sig_digest}")
    if not added_evt or not added_sig:
        logger.warning("[M2M HMAC] Replay detectado para event_id=%s.", event_id)
        return b"", Response(
            {"error": "Duplicate event id or signed payload (replay detected).", "code": "replay_detected"},
            status=status.HTTP_409_CONFLICT,
        )

    return raw_body, None


def normalize_e164_phone(raw_phone: str) -> str:
    """
    Normaliza un teléfono al formato canónico E.164 (`+[1-9][0-9]{6,14}`).
    - Limpia espacios, guiones, paréntesis y puntos.
    - Convierte prefijo internacional `00` a `+`.
    - Normaliza números españoles de 9 dígitos empezando por 6/7/8/9 a `+34...`.
    """
    if not isinstance(raw_phone, str):
        raise ValueError("El teléfono debe ser una cadena de texto.")

    cleaned = _E164_CLEANUP_RE.sub("", raw_phone.strip())
    if not cleaned:
        raise ValueError("El teléfono no puede estar vacío.")

    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    elif _ES_LOCAL_9_RE.fullmatch(cleaned):
        cleaned = f"+34{cleaned}"

    if not _E164_CANONICAL_RE.fullmatch(cleaned):
        raise ValueError(f"Formato de teléfono E.164 inválido: {raw_phone!r}")

    return cleaned


def resolve_owner_and_restaurant_by_phone(
    raw_phone: str,
) -> tuple[CustomUser | None, Restaurant | None, str, Response | None]:
    """
    Resuelve de forma unívoca un propietario activo (`OWNER`) y su `Restaurant`
    mediante comparación canónica E.164. Falla en cerrado ante 0 o >1 coincidencias.
    """
    from users.models import CustomUser, Restaurant

    if not raw_phone or not isinstance(raw_phone, str) or not raw_phone.strip():
        return (
            None,
            None,
            "",
            Response(
                {"error": "El campo 'phone' es obligatorio.", "code": "missing_phone"},
                status=status.HTTP_400_BAD_REQUEST,
            ),
        )

    try:
        target_e164 = normalize_e164_phone(raw_phone)
    except ValueError:
        return (
            None,
            None,
            "",
            Response(
                {
                    "error": "Formato de teléfono inválido. Se requiere E.164 válido.",
                    "code": "invalid_phone",
                },
                status=status.HTTP_400_BAD_REQUEST,
            ),
        )

    matched_owner_ids = list(
        CustomUser.objects.filter(
            is_active=True,
            role=CustomUser.Role.OWNER,
            phone=target_e164,
        ).values_list("id", flat=True)
    )

    if not matched_owner_ids:
        owner_phone_rows = (
            CustomUser.objects.filter(is_active=True, role=CustomUser.Role.OWNER)
            .exclude(phone__isnull=True)
            .exclude(phone="")
            .values_list("id", "phone")
        )

        for owner_id, raw_owner_phone in owner_phone_rows:
            try:
                owner_e164 = normalize_e164_phone(raw_owner_phone)
            except ValueError:
                continue
            if owner_e164 == target_e164:
                matched_owner_ids.append(owner_id)

    if len(matched_owner_ids) == 0:
        return (
            None,
            None,
            target_e164,
            Response(
                {
                    "error": "No existe ningún propietario activo asociado a este número de WhatsApp.",
                    "code": "owner_not_found",
                },
                status=status.HTTP_404_NOT_FOUND,
            ),
        )

    if len(matched_owner_ids) > 1:
        logger.warning(
            "[M2M Auth] Teléfono ambiguo (*%s): %d propietarios activos coinciden (fail-closed).",
            target_e164[-4:],
            len(matched_owner_ids),
        )
        return (
            None,
            None,
            target_e164,
            Response(
                {
                    "error": "Teléfono ambiguo: existen múltiples propietarios con este número.",
                    "code": "ambiguous_phone",
                },
                status=status.HTTP_403_FORBIDDEN,
            ),
        )

    matched_owner = CustomUser.objects.only(
        "id",
        "email",
        "first_name",
        "last_name",
        "phone",
        "role",
        "is_pro",
        "is_active",
        "subscription_status",
        "trial_ends_at",
        "subscription_plan",
        "has_paid_subscription",
    ).get(pk=matched_owner_ids[0])
    restaurant = Restaurant.objects.filter(owner=matched_owner).first()
    if restaurant is None:
        return (
            None,
            None,
            target_e164,
            Response(
                {
                    "error": "El propietario no tiene un restaurante asociado.",
                    "code": "restaurant_not_found",
                },
                status=status.HTTP_404_NOT_FOUND,
            ),
        )

    return matched_owner, restaurant, target_e164, None


def is_safe_n8n_webhook_url(webhook_url: str) -> tuple[bool, str, str]:
    """Valida URL de webhook saliente hacia n8n según la política anti-SSRF."""
    parsed_url = urlparse(webhook_url)
    scheme = (parsed_url.scheme or "").lower()
    hostname = (parsed_url.hostname or "").lower()
    allowed_http_hosts = {
        str(h).strip().lower()
        for h in getattr(
            settings,
            "N8N_WEBHOOK_ALLOWED_HTTP_HOSTS",
            {"n8n", "simbionte-n8n", "localhost", "127.0.0.1"},
        )
        if str(h).strip()
    }
    is_debug = bool(getattr(settings, "DEBUG", False))
    if not is_debug and hostname:
        try:
            ip_obj = ipaddress.ip_address(hostname)
        except ValueError:
            ip_obj = None
        if ip_obj is not None and hostname not in allowed_http_hosts:
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_reserved
                or ip_obj.is_multicast
            ):
                return False, scheme, hostname

    is_https = scheme == "https" and bool(parsed_url.netloc) and bool(hostname)
    is_allowed_http = (
        scheme == "http"
        and bool(parsed_url.netloc)
        and bool(hostname)
        and (is_debug or hostname in allowed_http_hosts)
    )
    return (is_https or is_allowed_http), scheme, hostname


def build_m2m_hmac_headers(
    raw_body: bytes,
    hmac_secret: str,
    *,
    event_id: str | None = None,
) -> dict[str, str]:
    """Construye cabeceras HMAC-SHA256 canónicas para webhooks salientes hacia n8n."""
    ts = str(int(time.time()))
    signing_input = f"{ts}.".encode("utf-8") + raw_body
    signature = hmac.new(
        hmac_secret.encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Simbionte-Timestamp": ts,
        "X-Simbionte-Signature": f"sha256={signature}",
    }
    if event_id:
        headers["X-Simbionte-Event-Id"] = event_id
    return headers
