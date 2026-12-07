"""
Utilidades criptográficas simétricas (Fernet / AES-128-CBC + HMAC-SHA256)
con política estricta fail-closed para credenciales sensibles (Open Banking, TPVs).

Reglas SEC-05:
  1. Con `settings.DEBUG is False`: `settings.CRYPTOGRAPHY_KEY` es obligatoria.
     Si está ausente o vacía, lanza `CryptoConfigurationError` (subclase de
     `ImproperlyConfigured`) sin fallback silencioso a `SECRET_KEY`.
  2. Con `settings.DEBUG is True`: se permite fallback controlado únicamente
     en desarrollo local con advertencia en log.
  3. `decrypt_value()` nunca devuelve texto cifrado crudo ni texto corrupto ante
     un fallo de descifrado: lanza `CryptoDecryptionError`.
"""

from __future__ import annotations

import base64
import hashlib
import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)


class CryptoConfigurationError(ImproperlyConfigured):
    """Error fail-closed cuando falta la clave criptográfica obligatoria en producción."""


class CryptoDecryptionError(Exception):
    """Error fail-closed cuando falla el descifrado de un valor protegido con Fernet."""


@lru_cache(maxsize=1)
def _build_fernet(key_material: str) -> Fernet:
    """
    Construye y cachea una instancia Fernet derivada determinísticamente del material
    de clave (SHA-256 -> 32 bytes URL-safe base64). Cacheada por valor de clave para
    respetar rotaciones y `@override_settings` en tests.
    """
    derived_key = base64.urlsafe_b64encode(hashlib.sha256(key_material.encode()).digest())
    return Fernet(derived_key)


def _resolve_key_material() -> str:
    """Resuelve el material de clave aplicando fail-closed estricto cuando `DEBUG=False`."""
    raw_key = str(getattr(settings, "CRYPTOGRAPHY_KEY", "") or "").strip()
    if raw_key:
        return raw_key

    debug_mode = getattr(settings, "DEBUG", False) is True
    if not debug_mode:
        raise CryptoConfigurationError(
            "CRYPTOGRAPHY_KEY es obligatoria cuando DEBUG=False (política fail-closed SEC-05)."
        )

    plaid_dev_key = str(getattr(settings, "PLAID_ENCRYPTION_KEY", "") or "").strip()
    secret_dev_key = str(getattr(settings, "SECRET_KEY", "") or "").strip()
    dev_fallback = plaid_dev_key or secret_dev_key
    if not dev_fallback:
        raise CryptoConfigurationError(
            "No se encontró CRYPTOGRAPHY_KEY ni clave de desarrollo local en settings."
        )

    logger.warning(
        "[Crypto] CRYPTOGRAPHY_KEY no configurada en entorno DEBUG=True; "
        "usando fallback controlado solo para desarrollo local."
    )
    return dev_fallback


def _get_fernet() -> Fernet:
    """Devuelve la instancia Fernet para la configuración activa de `settings`."""
    return _build_fernet(_resolve_key_material())


def encrypt_value(value: str) -> str:
    """Cifra una cadena UTF-8 usando Fernet. Devuelve '' si la entrada está vacía."""
    if not value:
        return ""
    fernet = _get_fernet()
    return fernet.encrypt(value.encode()).decode()


def decrypt_value(value: str) -> str:
    """
    Descifra una cadena cifrada con Fernet.
    Devuelve '' si la entrada está vacía.
    Lanza `CryptoDecryptionError` si el token es inválido, corrupto o usa otra clave.
    """
    if not isinstance(value, str):
        raise CryptoDecryptionError("El valor cifrado debe ser una cadena de texto.")
    if not value:
        return ""
    fernet = _get_fernet()
    try:
        return fernet.decrypt(value.encode()).decode()
    except (InvalidToken, ValueError, TypeError) as exc:
        logger.error(
            "[Crypto] Fallo al descifrar valor protegido (token inválido o clave incorrecta)."
        )
        raise CryptoDecryptionError(
            "No se pudo descifrar el valor criptográfico: token inválido, corrupto o clave incorrecta."
        ) from exc
