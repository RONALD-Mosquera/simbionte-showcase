"""
ai_core/services/caching_service.py
------------------------------------
Prompt caching por proveedor.

POR QUÉ HAY DOS POLÍTICAS Y NO UNA ABSTRACCIÓN UNIFICADA
--------------------------------------------------------
El plan original del Ticket 2.1 especificaba un único método
``create_or_get_cached_content(restaurant_id, static_context, ttl_minutes=60)``
para DeepSeek y Google. Es un error de diseño: **los dos proveedores implementan
mecanismos incompatibles**.

┌────────────┬──────────────────────────────────┬─────────────────────────────────────┐
│            │ DeepSeek                         │ Google Gemini                       │
├────────────┼──────────────────────────────────┼─────────────────────────────────────┤
│ Mecanismo  │ Automático (disco, por prefijo)  │ Explícito (recurso CachedContent)   │
│ API        │ NINGUNA                          │ client.caches.create(...)           │
│ Mínimo     │ 64 tokens                        │ 4.096 tokens (Gemini 3.x)           │
│ TTL        │ No controlable; se autolimpia    │ Configurable (defecto 1 h), FACTURADO│
│ Coste      │ Hit ≈ 1/50 del miss. Almacenaje gratis │ Almacenaje facturado por token-hora │
└────────────┴──────────────────────────────────┴─────────────────────────────────────┘

Fuentes:
  * https://api-docs.deepseek.com/news/news0802/
  * https://ai.google.dev/gemini-api/docs/generate-content/caching

Forzar una interfaz común obligaría a que la rama DeepSeek tuviese un método
``create_cache`` que no hace nada y una gestión de TTL sin sentido. Por eso hay
dos clases con la misma **intención** y distinta **implementación**.

CORRECCIÓN ADICIONAL RESPECTO AL PLAN ORIGINAL
-----------------------------------------------
El plan usaba ``client.cached_contents.create``. Ese atributo **no existe** en
``google-genai==0.3.0`` (el SDK instalado). El correcto es ``client.caches.create``.
Verificado en runtime:

    >>> hasattr(genai.Client(api_key='x'), 'cached_contents')
    False

Y la "tarea Celery de warmup a las 4:00 AM" del plan queda **eliminada**: la caché
de DeepSeek no se puede precalentar de forma fiable porque se autolimpia en horas
o días. Lo que importa es que el prefijo sea byte-idéntico en cada petición, y eso
lo garantiza ``PromptBuilder``, no un cron.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from typing import Any, Protocol

from django.utils import timezone

from .token_engine import provider_for_model

logger = logging.getLogger("ai_core.cache")

#: Mínimo de tokens para que Gemini acepte una caché **explícita** (modelos 3.x).
GEMINI_MIN_CACHE_TOKENS = 4_096

#: Mínimo de tokens para que DeepSeek cachee (unidad de almacenamiento de 64 tokens).
DEEPSEEK_MIN_CACHE_TOKENS = 64

#: TTL por defecto para la caché explícita de Gemini.
DEFAULT_TTL_MINUTES = 60


@dataclass
class CacheHandle:
    """Referencia a una caché utilizable.

    Attributes:
        cache_name: Identificador remoto (``cachedContents/...``) o ``None`` si el
            proveedor no usa caché explícita.
        mode: ``'automatic'`` (DeepSeek) o ``'explicit'`` (Gemini).
        token_count: Tokens cubiertos por la caché.
        reusable: Si la caché ya existía y se ha reutilizado.
    """

    cache_name: str | None
    mode: str
    token_count: int = 0
    reusable: bool = False


class CacheBackend(Protocol):
    """Contrato mínimo de una política de caché."""

    def prepare(
        self, model: str, prefix: str, scope: str, restaurant_id: int | None, rules_version: str
    ) -> CacheHandle: ...

    def cleanup_expired(self) -> int: ...


# ---------------------------------------------------------------------------
# DeepSeek — caché automática
# ---------------------------------------------------------------------------

class DeepSeekCachePolicy:
    """DeepSeek cachea solo. Aquí no se llama a ninguna API de caché.

    La única obligación del llamante es **mantener estable el prefijo**. Este
    objeto existe para hacer explícito ese contrato y para poder afirmar en los
    tests que no se realizó ninguna llamada de gestión de caché.
    """

    mode = "automatic"

    def prepare(
        self,
        model: str,
        prefix: str,
        scope: str = "global_rules",
        restaurant_id: int | None = None,
        rules_version: str = "",
    ) -> CacheHandle:
        tokens = _estimate_tokens(prefix)

        if tokens < DEEPSEEK_MIN_CACHE_TOKENS:
            logger.debug(
                "[Cache:DeepSeek] Prefijo de %d tokens por debajo del mínimo cacheable (%d). "
                "No habrá hit de caché.",
                tokens, DEEPSEEK_MIN_CACHE_TOKENS,
            )

        logger.debug(
            "[Cache:DeepSeek] Caché automática por prefijo (%d tokens, scope=%s). "
            "Sin llamada de API: solo importa la estabilidad del prefijo.",
            tokens, scope,
        )
        return CacheHandle(cache_name=None, mode=self.mode, token_count=tokens)

    def cleanup_expired(self) -> int:
        """No-op: DeepSeek gestiona el ciclo de vida de su caché de disco."""
        return 0

    @staticmethod
    def extract_usage(usage: Any) -> tuple[int, int]:
        """Extrae ``(tokens_entrada, tokens_cacheados)`` de la respuesta de DeepSeek.

        DeepSeek devuelve ``prompt_cache_hit_tokens`` y ``prompt_cache_miss_tokens``
        en el bloque ``usage``. Sin leerlos no hay forma de demostrar el ahorro.
        """
        if usage is None:
            return 0, 0

        def _get(obj: Any, key: str) -> int:
            if isinstance(obj, dict):
                return int(obj.get(key) or 0)
            return int(getattr(obj, key, 0) or 0)

        hit = _get(usage, "prompt_cache_hit_tokens")
        miss = _get(usage, "prompt_cache_miss_tokens")

        if hit or miss:
            return hit + miss, hit

        prompt_tokens = _get(usage, "prompt_tokens")
        details = usage.get("prompt_tokens_details") if isinstance(usage, dict) else getattr(
            usage, "prompt_tokens_details", None
        )
        cached = _get(details, "cached_tokens") if details is not None else 0
        return prompt_tokens, cached


# ---------------------------------------------------------------------------
# Google Gemini — caché explícita
# ---------------------------------------------------------------------------

class GeminiCachePolicy:
    """Caché explícita de Gemini, con ciclo de vida persistido.

    Gestiona creación, reutilización, invalidación por versión de reglas y
    limpieza de objetos expirados (que se facturan mientras existen).
    """

    mode = "explicit"

    def __init__(self, client_factory=None) -> None:
        # Inyectable para tests: permite verificar la lógica sin llamar a Google.
        self._client_factory = client_factory

    # -- API pública ----------------------------------------------------------

    def prepare(
        self,
        model: str,
        prefix: str,
        scope: str = "global_rules",
        restaurant_id: int | None = None,
        rules_version: str = "",
    ) -> CacheHandle:
        from ai_core.models import CachedContentRecord

        if scope == CachedContentRecord.Scope.TENANT_PROFILE and (
            restaurant_id is None or restaurant_id <= 0
        ):
            raise ValueError(
                "restaurant_id positivo es obligatorio cuando scope='tenant_profile' para evitar mezcla de cachés entre tenants."
            )

        tokens = _estimate_tokens(prefix)
        content_hash = sha256(prefix.encode("utf-8")).hexdigest()

        if tokens < GEMINI_MIN_CACHE_TOKENS:
            # Gemini 3.x rechaza la caché explícita por debajo del mínimo.
            # La caché implícita sigue disponible sin hacer nada: es el fallback correcto.
            logger.debug(
                "[Cache:Gemini] Prefijo de %d tokens < mínimo explícito (%d). "
                "Se delega en la caché IMPLÍCITA (automática en Gemini 2.5+).",
                tokens, GEMINI_MIN_CACHE_TOKENS,
            )
            return CacheHandle(cache_name=None, mode="implicit", token_count=tokens)

        # 1. Reutilizar si hay una caché viva, de la misma versión y mismo contenido.
        existing = (
            CachedContentRecord.objects.filter(
                scope=scope,
                restaurant_id=restaurant_id,
                model=model,
                rules_version=rules_version,
                content_hash=content_hash,
                is_active=True,
            )
            .order_by("-created_at")
            .first()
        )
        if existing and existing.is_usable:
            logger.debug("[Cache:Gemini] Reutilizando caché %s.", existing.cache_name)
            return CacheHandle(
                cache_name=existing.cache_name,
                mode=self.mode,
                token_count=existing.token_count,
                reusable=True,
            )

        # 2. Invalidar cachés obsoletas del mismo ámbito (versión o contenido distinto).
        self._invalidate_stale(scope, restaurant_id, model, rules_version, content_hash)

        # 3. Crear una nueva.
        return self._create(model, prefix, scope, restaurant_id, rules_version, content_hash, tokens)

    def cleanup_expired(self) -> int:
        """Marca como inactivas las cachés expiradas y las borra en el proveedor.

        Devuelve cuántas se limpiaron. Se invoca desde una tarea Celery periódica
        **no** para "precalentar" nada, sino para **dejar de pagar almacenamiento**
        por objetos que ya no sirven.
        """
        from ai_core.models import CachedContentRecord

        stale = CachedContentRecord.objects.filter(is_active=True, expires_at__lt=timezone.now())
        count = 0
        for record in stale:
            self._delete_remote(record.cache_name)
            record.is_active = False
            record.deleted_at = timezone.now()
            record.save(update_fields=["is_active", "deleted_at"])
            count += 1

        if count:
            logger.info("[Cache:Gemini] Limpiadas %d cachés expiradas.", count)
        return count

    # -- Internos -------------------------------------------------------------

    def _invalidate_stale(
        self, scope: str, restaurant_id: int | None, model: str, rules_version: str, content_hash: str
    ) -> None:
        """Un TTL no es una política de invalidación. Al cambiar la versión de reglas
        hay que BORRAR el objeto anterior o se acumula coste de almacenamiento."""
        from ai_core.models import CachedContentRecord

        stale = CachedContentRecord.objects.filter(
            scope=scope, restaurant_id=restaurant_id, model=model, is_active=True
        ).exclude(rules_version=rules_version, content_hash=content_hash)

        for record in stale:
            logger.info(
                "[Cache:Gemini] Invalidando caché %s: versión %s→%s, hash %s→%s.",
                record.cache_name, record.rules_version, rules_version,
                record.content_hash[:8], content_hash[:8],
            )
            self._delete_remote(record.cache_name)
            record.is_active = False
            record.deleted_at = timezone.now()
            record.save(update_fields=["is_active", "deleted_at"])

    def _create(
        self,
        model: str,
        prefix: str,
        scope: str,
        restaurant_id: int | None,
        rules_version: str,
        content_hash: str,
        tokens: int,
    ) -> CacheHandle:
        from ai_core.models import CachedContentRecord

        client = self._build_client()
        if client is None:
            logger.warning(
                "[Cache:Gemini] Sin GOOGLE_API_KEY: no se puede crear caché explícita. "
                "Se opera sin caché (la implícita sigue activa en el proveedor)."
            )
            return CacheHandle(cache_name=None, mode="implicit", token_count=tokens)

        try:
            from google.genai import types

            cache = client.caches.create(
                model=model,
                config=types.CreateCachedContentConfig(
                    display_name=f"simbionte-{scope}-{rules_version}"[:128],
                    system_instruction=prefix,
                    ttl=f"{DEFAULT_TTL_MINUTES * 60}s",
                ),
            )
        except Exception as exc:
            logger.error(
                "[Cache:Gemini] Fallo creando caché explícita (%s). Se degrada a caché implícita.",
                _redact_exc(exc),
            )
            return CacheHandle(cache_name=None, mode="implicit", token_count=tokens)

        now = timezone.now()
        record = CachedContentRecord.objects.create(
            scope=scope,
            restaurant_id=restaurant_id,
            provider="google",
            model=model,
            cache_name=cache.name,
            rules_version=rules_version,
            content_hash=content_hash,
            token_count=tokens,
            expires_at=now + timedelta(minutes=DEFAULT_TTL_MINUTES),
        )
        logger.info(
            "[Cache:Gemini] Creada caché %s (%d tokens, TTL %d min, expira %s).",
            record.cache_name, tokens, DEFAULT_TTL_MINUTES, record.expires_at.isoformat(),
        )
        return CacheHandle(cache_name=cache.name, mode=self.mode, token_count=tokens)

    def _delete_remote(self, cache_name: str) -> None:
        client = self._build_client()
        if client is None:
            return
        try:
            client.caches.delete(name=cache_name)
        except Exception as exc:
            # Un fallo al borrar no debe romper el flujo: el objeto expirará solo.
            logger.warning("[Cache:Gemini] No se pudo borrar la caché %s: %s", cache_name, _redact_exc(exc))

    def _build_client(self):
        if self._client_factory is not None:
            return self._client_factory()

        from django.conf import settings

        ai_settings = getattr(settings, "AI_ENGINE_SETTINGS", {})
        key = ai_settings.get("GOOGLE_API_KEY") or getattr(settings, "GOOGLE_API_KEY", None)
        if not key:
            return None

        try:
            from google import genai

            return genai.Client(api_key=key)
        except Exception as exc:
            logger.error("[Cache:Gemini] No se pudo instanciar el cliente: %s", _redact_exc(exc))
            return None


# ---------------------------------------------------------------------------
# Selección de política
# ---------------------------------------------------------------------------

class CacheRouter:
    """Selecciona la política de caché correcta según el modelo destino."""

    def __init__(self, gemini_policy: GeminiCachePolicy | None = None) -> None:
        self._deepseek = DeepSeekCachePolicy()
        self._gemini = gemini_policy or GeminiCachePolicy()

    def for_model(self, model: str) -> CacheBackend:
        provider = provider_for_model(model)
        if provider == "deepseek":
            return self._deepseek
        if provider == "google":
            return self._gemini

        logger.debug(
            "[CacheRouter] Modelo %r sin política de caché específica; se usa la automática.", model
        )
        return self._deepseek

    def prepare(
        self, model: str, prefix: str, scope: str = "global_rules",
        restaurant_id: int | None = None, rules_version: str = "",
    ) -> CacheHandle:
        """Atajo: resuelve la política y prepara la caché en una llamada."""
        return self.for_model(model).prepare(
            model=model,
            prefix=prefix,
            scope=scope,
            restaurant_id=restaurant_id,
            rules_version=rules_version,
        )

    def cleanup_expired(self) -> int:
        """Limpia cachés expiradas en todos los proveedores que las gestionan."""
        return self._gemini.cleanup_expired()


def _estimate_tokens(text: str) -> int:
    from .token_engine import count_tokens_local

    return count_tokens_local(text or "").tokens


def _redact_exc(exc: Exception) -> str:
    """Enmascara posibles claves API filtradas en excepciones del SDK sin importación circular."""
    from .llm_client import _redact

    return _redact(str(exc))


__all__ = [
    "CacheBackend",
    "CacheHandle",
    "CacheRouter",
    "DEEPSEEK_MIN_CACHE_TOKENS",
    "DEFAULT_TTL_MINUTES",
    "DeepSeekCachePolicy",
    "GEMINI_MIN_CACHE_TOKENS",
    "GeminiCachePolicy",
]
