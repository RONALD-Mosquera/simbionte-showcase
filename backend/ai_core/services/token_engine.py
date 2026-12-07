"""
ai_core/services/token_engine.py
---------------------------------
Contador de tokens y calculadora de coste por proveedor.

POR QUÉ EXISTE ESTE MÓDULO
--------------------------
La versión original del Ticket 2.1 fijaba un ``HARD_LIMIT_TOKENS = 180000``
"para proteger el Unit Economics" **sin una sola medición**. Este módulo es el
prerrequisito que faltaba: sin saber cuántos tokens y cuántos euros cuesta una
llamada, cualquier presupuesto es una cifra inventada.

ESTRATEGIA DE CONTEO
--------------------
- **Gemini**: se usa el contador nativo del proveedor (``models.count_tokens``),
  que es la única fuente exacta. Tiene coste de red, por lo que se cachea.
- **DeepSeek**: no expone endpoint de conteo. Se usa ``tiktoken`` (``cl100k_base``)
  como aproximación local. Es una estimación: se etiqueta como tal en ``TokenCount``.
- **Fallback**: si no hay red ni ``tiktoken``, heurística de 1 token ≈ 4 caracteres.
  Grosera pero determinista, y siempre marcada con ``exact=False``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

logger = logging.getLogger("ai_core.tokens")

# ---------------------------------------------------------------------------
# Tarifario — USD por 1M de tokens
#
# FUENTE: https://api-docs.deepseek.com/quick_start/pricing (verificado 2026-09)
#         https://ai.google.dev/gemini-api/docs/pricing
#
# IMPORTANTE: DeepSeek V4.1-Flash tiene **ventana de 1M de tokens y precio plano**.
# NO existe tramo "long-context premium". Esta tabla es la razón por la que el
# techo de 180k tokens del plan original no protegía ningún coste.
# ---------------------------------------------------------------------------

#: Precios en USD por 1.000.000 de tokens.
PRICING: dict[str, dict[str, Decimal]] = {
    # --- DeepSeek (off-peak; en horario punta se duplica) ---
    "deepseek-flash": {
        "input_cache_hit": Decimal("0.003"),
        "input_cache_miss": Decimal("0.15"),
        "output": Decimal("0.60"),
    },
    "deepseek-chat": {
        "input_cache_hit": Decimal("0.028"),
        "input_cache_miss": Decimal("0.28"),
        "output": Decimal("0.42"),
    },
    "deepseek-reasoner": {
        "input_cache_hit": Decimal("0.028"),
        "input_cache_miss": Decimal("0.28"),
        "output": Decimal("0.42"),
    },
    "deepseek-v4-pro": {
        "input_cache_hit": Decimal("0.022"),
        "input_cache_miss": Decimal("0.66"),
        "output": Decimal("1.98"),
    },
    # --- Google Gemini ---
    "gemini-flash-lite-latest": {
        "input_cache_hit": Decimal("0.01"),
        "input_cache_miss": Decimal("0.10"),
        "output": Decimal("0.40"),
    },
    "gemini-3.1-flash-lite": {
        "input_cache_hit": Decimal("0.01"),
        "input_cache_miss": Decimal("0.10"),
        "output": Decimal("0.40"),
    },
    "gemini-3.8-flash": {
        "input_cache_hit": Decimal("0.03"),
        "input_cache_miss": Decimal("0.30"),
        "output": Decimal("2.50"),
    },
    "gemini-3.1-pro-preview": {
        "input_cache_hit": Decimal("0.125"),
        "input_cache_miss": Decimal("1.25"),
        "output": Decimal("10.00"),
    },
}

#: Proveedor por defecto de cada modelo, por prefijo del nombre.
_PROVIDER_PREFIXES: tuple[tuple[str, str], ...] = (
    ("deepseek", "deepseek"),
    ("gemini", "google"),
)

#: Tipo de cambio USD→EUR de referencia para el reporting de Unit Economics.
#: Aproximación conservadora; ajustar si el tipo se mueve más de un 10 %.
USD_TO_EUR = Decimal("0.92")

_MILLION = Decimal("1000000")


def provider_for_model(model: str) -> str:
    """Infiere el proveedor a partir del nombre del modelo."""
    lowered = (model or "").lower()
    for prefix, provider in _PROVIDER_PREFIXES:
        if lowered.startswith(prefix):
            return provider
    return "unknown"


@dataclass(frozen=True)
class TokenCount:
    """Resultado de un conteo de tokens.

    ``exact`` distingue el conteo nativo del proveedor de una estimación local.
    Nunca presentar una estimación como un hecho medido.
    """

    tokens: int
    method: str  # 'provider' | 'tiktoken' | 'heuristic'
    exact: bool

    def __str__(self) -> str:  # pragma: no cover - conveniencia de logging
        flag = "exacto" if self.exact else "estimado"
        return f"{self.tokens} tokens ({self.method}, {flag})"


# ---------------------------------------------------------------------------
# Conteo local
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _tiktoken_encoding():
    """Carga ``cl100k_base`` una sola vez. ``None`` si tiktoken no está instalado."""
    try:
        import tiktoken  # type: ignore
    except ImportError:
        logger.info(
            "[TokenEngine] tiktoken no instalado; se usará heurística por caracteres. "
            "Añádelo a requirements.txt para estimaciones más ajustadas."
        )
        return None
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception as exc:  # pragma: no cover - depende del entorno
        logger.warning("[TokenEngine] No se pudo cargar cl100k_base: %s", exc)
        return None


def count_tokens_local(text: str) -> TokenCount:
    """Conteo local, sin red. Usa tiktoken si está disponible."""
    if not text:
        return TokenCount(tokens=0, method="tiktoken", exact=False)

    encoding = _tiktoken_encoding()
    if encoding is not None:
        return TokenCount(tokens=len(encoding.encode(text)), method="tiktoken", exact=False)

    # Heurística de respaldo: ~4 caracteres por token en texto español.
    return TokenCount(tokens=max(1, len(text) // 4), method="heuristic", exact=False)


# ---------------------------------------------------------------------------
# Coste
# ---------------------------------------------------------------------------

def compute_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> Decimal:
    """Coste en USD de una llamada.

    Args:
        model: Nombre del modelo facturado.
        input_tokens: Tokens de entrada **totales** (incluye los cacheados).
        output_tokens: Tokens generados.
        cached_tokens: Subconjunto de ``input_tokens`` servido desde caché.

    Returns:
        Coste en USD. Si el modelo no está en el tarifario, devuelve ``Decimal("0")``
        y lo registra: un modelo desconocido no debe romper la telemetría, pero
        tampoco debe pasar desapercibido.
    """
    prices = PRICING.get(model)
    if prices is None:
        logger.warning(
            "[TokenEngine] Modelo %r sin tarifa registrada en PRICING. "
            "El coste no se contabilizará. Añádelo para no perder trazabilidad de Unit Economics.",
            model,
        )
        return Decimal("0")

    cached = max(0, min(cached_tokens, input_tokens))
    uncached = max(0, input_tokens - cached)

    cost = (
        Decimal(cached) * prices["input_cache_hit"]
        + Decimal(uncached) * prices["input_cache_miss"]
        + Decimal(max(0, output_tokens)) * prices["output"]
    ) / _MILLION

    return cost.quantize(Decimal("0.000001"))


def compute_cost_eur(model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> Decimal:
    """Igual que :func:`compute_cost_usd` pero convertido a euros."""
    return (compute_cost_usd(model, input_tokens, output_tokens, cached_tokens) * USD_TO_EUR).quantize(
        Decimal("0.000001")
    )


def cache_savings_usd(model: str, cached_tokens: int) -> Decimal:
    """Ahorro frente a no tener caché, para los tokens servidos desde caché."""
    prices = PRICING.get(model)
    if prices is None or cached_tokens <= 0:
        return Decimal("0")
    delta = prices["input_cache_miss"] - prices["input_cache_hit"]
    return (Decimal(cached_tokens) * delta / _MILLION).quantize(Decimal("0.000001"))


__all__ = [
    "PRICING",
    "USD_TO_EUR",
    "TokenCount",
    "cache_savings_usd",
    "compute_cost_eur",
    "compute_cost_usd",
    "count_tokens_local",
    "provider_for_model",
]
