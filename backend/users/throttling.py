import logging
from typing import Any

from django.core.cache import InvalidCacheBackendError, caches
from django.core.cache.backends.base import BaseCache
from django.core.cache.backends.locmem import LocMemCache
from redis.exceptions import RedisError
from rest_framework.throttling import (
    AnonRateThrottle,
    SimpleRateThrottle,
    UserRateThrottle,
)

logger = logging.getLogger(__name__)

_FALLBACK_CACHE_ALIAS = "throttle_fallback"
_local_emergency_cache = LocMemCache("simbionte-throttle-emergency", {})


def _get_fallback_cache() -> BaseCache:
    try:
        return caches[_FALLBACK_CACHE_ALIAS]
    except (InvalidCacheBackendError, KeyError, RedisError, OSError):
        return _local_emergency_cache


class _ResilientCacheThrottleMixin(SimpleRateThrottle):
    """
    Mixin para clases de Rate Throttle de DRF que degrada limpiamente a
    LocMemCache ('throttle_fallback') cuando Redis sufre errores de conexión
    o timeout, manteniendo el rate-limiting por worker sin derribar los
    endpoints con HTTP 500.
    """

    def allow_request(self, request: Any, view: Any) -> bool:
        try:
            return super().allow_request(request, view)
        except (RedisError, OSError) as exc:
            logger.warning(
                "[Throttle] Fallo de conexión a caché primaria en %s (%s). "
                "Conmutando a '%s' para preservar disponibilidad y rate-limiting.",
                self.__class__.__name__,
                exc,
                _FALLBACK_CACHE_ALIAS,
            )
            self.cache = _get_fallback_cache()
            try:
                return super().allow_request(request, view)
            except (RedisError, OSError):
                self.cache = _local_emergency_cache
                return super().allow_request(request, view)

    def wait(self) -> float | None:
        if not hasattr(self, "history"):
            self.history = []
        if not hasattr(self, "now"):
            self.now = self.timer()
        if (
            self.rate is None
            or getattr(self, "duration", None) is None
            or getattr(self, "num_requests", None) is None
        ):
            return None
        try:
            return super().wait()
        except (RedisError, OSError) as exc:
            logger.warning(
                "[Throttle] Fallo de conexión a caché en %s.wait() (%s). "
                "Conmutando a '%s'.",
                self.__class__.__name__,
                exc,
                _FALLBACK_CACHE_ALIAS,
            )
            self.cache = _get_fallback_cache()
            try:
                return super().wait()
            except (RedisError, OSError):
                self.cache = _local_emergency_cache
                try:
                    return super().wait()
                except (RedisError, OSError):
                    return None


class ResilientAnonRateThrottle(_ResilientCacheThrottleMixin, AnonRateThrottle):
    """AnonRateThrottle con fallback automático a LocMemCache si Redis cae."""


class ResilientUserRateThrottle(_ResilientCacheThrottleMixin, UserRateThrottle):
    """UserRateThrottle con fallback automático a LocMemCache si Redis cae."""


class AdvisorMagicLinkThrottle(ResilientAnonRateThrottle):
    """Rate limit por IP para el portal público temporal de gestoría (10/min)."""

    scope = "advisor_magic_link"


class N8NInternalRateThrottle(ResilientAnonRateThrottle):
    """Rate limit para consultas internas M2M desde n8n (120/min)."""

    scope = "n8n_internal"


class CFOChatRateThrottle(ResilientUserRateThrottle):
    """Rate limit por usuario autenticado para el chat del CFO IA (15/min)."""

    scope = "cfo_chat"


class AuthRegisterRateThrottle(ResilientAnonRateThrottle):
    """Rate limit estricto por IP para registro público de cuentas (5/min)."""

    scope = "auth_register"


class AuthMutationRateThrottle(ResilientUserRateThrottle):
    """Rate limit estricto por usuario para onboarding y edición de perfil (5/min)."""

    scope = "auth_mutation"


class PublicBurstRateThrottle(ResilientAnonRateThrottle):
    """Rate limit por IP para endpoints públicos de leads/feedback (15/min)."""

    scope = "public_burst"


class InvoiceUploadRateThrottle(ResilientUserRateThrottle):
    """Rate limit por usuario para subidas OCR de facturas (20/hour en producción)."""

    scope = "invoice_upload"

