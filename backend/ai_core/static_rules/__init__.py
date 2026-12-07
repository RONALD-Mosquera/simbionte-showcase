"""
ai_core/static_rules/__init__.py
---------------------------------
Bloque estático cacheable del motor IA.

Contrato de este paquete (leer antes de modificar):

  1. El contenido de ``anti_hermes_v<X>.md`` es **byte-idéntico para todos los tenants**.
     Es el prefijo compartido que habilita la caché de DeepSeek (gratuita y automática)
     y la caché explícita de Gemini.

  2. **Nunca** se interpola aquí información de un tenant. Cualquier dato por local
     (nombre, CIF, objetivos de margen) va en el bloque de tenant, SIEMPRE después.

  3. Al cambiar el contenido se **sube la versión** y se actualiza
     ``settings.AI_STATIC_RULES_VERSION``. Ese valor es la clave de invalidación de la
     caché explícita de Gemini: sin bump se sirve contenido obsoleto.

  4. El bloque se sirve con ``lru_cache`` — se lee de disco una vez por proceso.
     No mutar el valor devuelto.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from django.conf import settings

STATIC_RULES_DIR = Path(__file__).resolve().parent

#: Versión por defecto. Debe coincidir con ``AI_STATIC_RULES_VERSION`` en settings.
DEFAULT_VERSION = "1.1.1"


class StaticRulesNotFound(RuntimeError):
    """El fichero de reglas estáticas no existe o está vacío.

    Es un error de configuración irrecuperable: sin bloque estático no hay
    caché de prefijo y el motor operaría sin el escudo Anti-HERMES.
    """


def _rules_filename(version: str) -> str:
    """``"1.0.0"`` → ``"anti_hermes_v1.md"`` (major version en el nombre del fichero)."""
    major = version.split(".", 1)[0]
    return f"anti_hermes_v{major}.md"


@lru_cache(maxsize=4)
def load_static_rules(version: str | None = None) -> str:
    """Devuelve el bloque estático Anti-HERMES para ``version``.

    Args:
        version: Versión lógica (``"1.0.0"``). Si es ``None`` usa
            ``settings.AI_STATIC_RULES_VERSION``.

    Returns:
        El contenido markdown completo, sin normalizar.

    Raises:
        StaticRulesNotFound: Si el fichero no existe o está vacío.
    """
    resolved = str(
        version or getattr(settings, "AI_STATIC_RULES_VERSION", DEFAULT_VERSION) or DEFAULT_VERSION
    )
    path = STATIC_RULES_DIR / _rules_filename(resolved)

    if not path.is_file():
        raise StaticRulesNotFound(
            f"Bloque estático no encontrado para la versión {resolved!r}: {path}. "
            "El motor IA no puede operar sin el escudo Anti-HERMES."
        )

    content = path.read_text(encoding="utf-8")
    if not content.strip():
        raise StaticRulesNotFound(f"El fichero de reglas estáticas está vacío: {path}")

    return content


def current_version() -> str:
    """Versión activa del bloque estático (clave de invalidación de caché)."""
    return str(getattr(settings, "AI_STATIC_RULES_VERSION", DEFAULT_VERSION) or DEFAULT_VERSION)


def reset_cache() -> None:
    """Limpia la caché en memoria. Solo para tests."""
    load_static_rules.cache_clear()


__all__ = [
    "DEFAULT_VERSION",
    "StaticRulesNotFound",
    "current_version",
    "load_static_rules",
    "reset_cache",
]
