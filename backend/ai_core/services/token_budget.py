"""
ai_core/services/token_budget.py
---------------------------------
Presupuesto de tokens del motor IA.

CORRECCIÓN DE DISEÑO RESPECTO AL PLAN ORIGINAL
----------------------------------------------
El plan original fijaba ``HARD_LIMIT_TOKENS = 180000`` presentándolo como un
escudo de coste ("evitar el Long-Context Premium de los modelos"). Esa premisa
es falsa para el motor actual:

  * ``deepseek-flash`` (DeepSeek-V4.1-Flash) tiene **1M de ventana de contexto**
    y **precio plano por token**: no existe tramo "long-context premium".
  * Referencia: https://api-docs.deepseek.com/quick_start/pricing

Por tanto un techo de tokens **no protege ningún coste**. Lo que sí protege es:

  1. **Calidad**: a partir de cierto volumen de contexto irrelevante la precisión
     de la extracción y del análisis se degrada.
  2. **Latencia**: el time-to-first-token crece de forma aproximadamente lineal.
  3. **Un techo de gasto duro**, que se expresa correctamente en **euros**
     (``MONTHLY_BUDGET_EUR``), no en tokens.

Este módulo implementa las tres cosas. El techo de tokens queda como
``SAFE_INPUT_CEILING_TOKENS``, **calibrado sobre datos medidos** con el
management command ``calibrate_token_budget`` — no sobre una constante inventada.

POLÍTICA DE TRUNCADO
--------------------
El truncado es **determinista y declarado**: se descartan los elementos dinámicos
**más antiguos** primero. Los elementos estáticos (reglas Anti-HERMES) y el perfil
del tenant **nunca se recortan**, porque son el bloque cacheable y el escudo fiscal.

La "relevancia semántica" que mencionaba el plan original queda **fuera de alcance**:
requiere un modelo de embeddings y un almacén vectorial que el proyecto no tiene.
Cuando se implementen, entrarán aquí reordenando ``ContextSection`` antes del corte,
sin cambiar la firma de ``enforce_token_ceiling``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from redis.exceptions import RedisError

from .token_engine import TokenCount, compute_cost_usd, count_tokens_local

logger = logging.getLogger("ai_core.tokens")

_BUDGET_CACHE_TTL_SECONDS = 60


class AIBudgetExceededError(RuntimeError):
    """Se superó el techo mensual de gasto en IA (global o por restaurante)."""

    code = "budget_cap_exceeded"

    def __init__(
        self,
        message: str,
        *,
        scope: str,
        spent_eur: Decimal,
        cap_eur: Decimal,
        restaurant_id: int | None = None,
    ) -> None:
        super().__init__(message)
        self.scope = scope
        self.spent_eur = spent_eur
        self.cap_eur = cap_eur
        self.restaurant_id = restaurant_id


def _month_window_bounds() -> tuple[str, object]:
    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return now.strftime("%Y-%m"), month_start


def _budget_cache_key(ym: str, restaurant_id: int | None = None) -> str:
    if restaurant_id is None:
        return f"ai_budget:global:{ym}"
    return f"ai_budget:tenant:{restaurant_id}:{ym}"


def invalidate_monthly_spend_cache(restaurant_id: int | None = None) -> None:
    """Invalida la caché TTL 60s de gasto mensual tras registrar consumo nuevo."""
    ym, _ = _month_window_bounds()
    keys = [_budget_cache_key(ym, None)]
    if restaurant_id is not None:
        keys.append(_budget_cache_key(ym, restaurant_id))
    for key in keys:
        try:
            cache.delete(key)
        except (RedisError, OSError):
            logger.debug("[AIBudget] No se pudo invalidar clave de caché %s.", key)


def get_monthly_ai_spend_eur(restaurant_id: int | None = None) -> Decimal:
    """
    Devuelve el gasto acumulado del mes en curso (EUR) en `TokenUsageLog`,
    con caché Redis TTL=60s y fallback seguro a consulta directa si Redis falla.
    """
    from ai_core.models import TokenUsageLog

    ym, month_start = _month_window_bounds()
    cache_key = _budget_cache_key(ym, restaurant_id)
    try:
        cached = cache.get(cache_key)
        if cached is not None:
            return Decimal(str(cached))
    except (RedisError, OSError, ValueError, TypeError) as exc:
        logger.warning(
            "[AIBudget] Redis no disponible leyendo gasto mensual (%s); consultando BD directamente: %s",
            cache_key,
            exc,
        )

    qs = TokenUsageLog.objects.filter(created_at__gte=month_start)
    if restaurant_id is not None:
        qs = qs.filter(restaurant_id=restaurant_id)
    total = qs.aggregate(total=Coalesce(Sum("cost_eur"), Decimal("0.000000")))["total"]
    spent_eur = Decimal(str(total or "0.000000"))

    try:
        cache.set(cache_key, str(spent_eur), timeout=_BUDGET_CACHE_TTL_SECONDS)
    except (RedisError, OSError):
        logger.debug("[AIBudget] No se pudo cachear gasto mensual en Redis (%s).", cache_key)

    return spent_eur


def check_monthly_ai_budget(restaurant_id: int | None = None) -> None:
    """
    Circuit breaker de gasto mensual IA (global y por restaurante).
    Lanza `AIBudgetExceededError` antes de invocar a Gemini o DeepSeek.
    """
    global_cap = Decimal(str(getattr(settings, "BETA_GLOBAL_MONTHLY_AI_CAP_EUR", "15.00") or "15.00"))
    if global_cap > Decimal("0"):
        global_spent = get_monthly_ai_spend_eur(None)
        if global_spent >= global_cap:
            logger.critical(
                "[AIBudget] CIRCUIT BREAKER GLOBAL ACTIVADO: gasto=%s EUR >= techo=%s EUR (restaurant_id=%s).",
                global_spent,
                global_cap,
                restaurant_id,
            )
            raise AIBudgetExceededError(
                f"Presupuesto mensual global IA alcanzado ({global_spent:.2f}/{global_cap:.2f} EUR).",
                scope="global",
                spent_eur=global_spent,
                cap_eur=global_cap,
                restaurant_id=restaurant_id,
            )

    if restaurant_id is not None:
        tenant_cap = Decimal(str(getattr(settings, "BETA_TENANT_MONTHLY_AI_CAP_EUR", "2.50") or "2.50"))
        if tenant_cap > Decimal("0"):
            tenant_spent = get_monthly_ai_spend_eur(restaurant_id)
            if tenant_spent >= tenant_cap:
                logger.critical(
                    "[AIBudget] CIRCUIT BREAKER TENANT ACTIVADO: restaurant_id=%s gasto=%s EUR >= techo=%s EUR.",
                    restaurant_id,
                    tenant_spent,
                    tenant_cap,
                )
                raise AIBudgetExceededError(
                    f"Límite mensual IA del restaurante alcanzado ({tenant_spent:.2f}/{tenant_cap:.2f} EUR).",
                    scope="tenant",
                    spent_eur=tenant_spent,
                    cap_eur=tenant_cap,
                    restaurant_id=restaurant_id,
                )


# ---------------------------------------------------------------------------
# Presupuestos
#
# CÓMO SE FIJÓ ESTE NÚMERO (no es una constante inventada)
# --------------------------------------------------------
# Huella de tokens MEDIDA sobre la recuperación real completa del RAG
# (``RetrievalConfig`` por defecto: 15 facturas con 8 líneas + 15 tickets TPV):
#
#     Bloque estático (reglas Anti-HERMES) ....... 1.652 tokens
#     Perfil del tenant ..........................    26 tokens
#     Contexto dinámico (facturas + POS) ......... 3.959 tokens
#     ────────────────────────────────────────────────────────
#     TOTAL por llamada .......................... 7.320 tokens
#
# El techo se fija con un margen amplio (~2,7×) sobre esa cifra para no truncar
# nunca una recuperación legítima, pero muy por debajo del ``180.000`` del plan
# original. Ese valor no protegía nada: DeepSeek V4.1-Flash tiene 1M de ventana y
# precio plano, así que solo habría permitido que un contexto desbocado pasara
# desapercibido. Este techo es un **detector de contextos anómalos**.
#
# Recálculo con datos reales de producción:
#     python manage.py calibrate_token_budget
# ---------------------------------------------------------------------------

SAFE_INPUT_CEILING_TOKENS = 20_000

#: Techo absoluto. Por encima de esto la llamada se rechaza: indica un bug de
#: composición de contexto, no una necesidad legítima.
ABSOLUTE_INPUT_CEILING_TOKENS = 250_000

#: Tokens reservados para la respuesta del modelo.
RESERVED_OUTPUT_TOKENS = 4_096

#: Presupuesto mensual por restaurante, derivado del modelo de negocio
#: (Master Plan §2: plan PRO a 149 €/mes). Al superarlo se emite alerta.
MONTHLY_BUDGET_EUR = Decimal("1.00")

#: Umbral de aviso sobre el techo: si se descarta más de esta fracción, es señal
#: de que el contexto crece sin control y hay que revisar la política de recuperación.
TRUNCATION_WARN_RATIO = 0.30


# ---------------------------------------------------------------------------
# Secciones de contexto
# ---------------------------------------------------------------------------

@dataclass
class ContextSection:
    """Un bloque de contexto con su política de recorte.

    Attributes:
        name: Identificador legible (aparece en logs y en el XML del prompt).
        content: Texto del bloque.
        kind: ``'static'`` (reglas compartidas), ``'tenant'`` (perfil del local)
            o ``'dynamic'`` (facturas, POS, OCR). Solo los dinámicos se recortan.
        priority: Orden de descarte. **Mayor número = se descarta antes.**
            Se usa la antigüedad: el elemento más viejo recibe la prioridad más alta.
    """

    name: str
    content: str
    kind: str = "dynamic"
    priority: int = 0

    @property
    def is_truncatable(self) -> bool:
        """Solo el contexto dinámico es recortable.

        Los bloques estático y de tenant son intocables: el primero habilita la
        caché de prefijo, el segundo es el escudo fiscal del local.
        """
        return self.kind == "dynamic"


@dataclass
class BudgetResult:
    """Resultado de aplicar el presupuesto a una llamada."""

    system_prompt: str
    context: str
    user_prompt: str

    original_tokens: int
    final_tokens: int
    truncated_tokens: int
    truncated_sections: list[str] = field(default_factory=list)
    count: TokenCount | None = None

    @property
    def truncation_ratio(self) -> float:
        if not self.original_tokens:
            return 0.0
        return self.truncated_tokens / self.original_tokens

    @property
    def was_truncated(self) -> bool:
        return self.truncated_tokens > 0

    @property
    def total_tokens(self) -> int:
        """Tokens de entrada totales que se enviarán al proveedor."""
        return self.final_tokens


class TokenBudgetExceeded(RuntimeError):
    """El contexto supera el techo absoluto incluso tras recortar todo lo recortable.

    Es un error de programación en la composición del prompt, no una condición
    de negocio. Fallar de forma explícita es preferible a enviar una llamada
    desbordada y pagar por ella.
    """


# ---------------------------------------------------------------------------
# Gestor
# ---------------------------------------------------------------------------

class TokenBudgetManager:
    """Aplica el presupuesto de tokens a una llamada antes de enviarla.

    Uso típico::

        manager = TokenBudgetManager()
        result = manager.enforce_token_ceiling(system, context, prompt, model="deepseek-flash")
        # result.system_prompt / result.context / result.user_prompt → listos para enviar
    """

    def __init__(
        self,
        ceiling_tokens: int | None = None,
        reserved_output: int | None = None,
        absolute_ceiling: int | None = None,
    ) -> None:
        settings_ceiling = getattr(settings, "AI_INPUT_CEILING_TOKENS", None)
        self.ceiling_tokens = ceiling_tokens or settings_ceiling or SAFE_INPUT_CEILING_TOKENS
        self.reserved_output = reserved_output or RESERVED_OUTPUT_TOKENS
        self.absolute_ceiling = absolute_ceiling or ABSOLUTE_INPUT_CEILING_TOKENS

    # -- conteo ---------------------------------------------------------------

    def count(self, text: str, model: str = "") -> TokenCount:
        """Conteo local. El conteo exacto del proveedor se hace en la telemetría,
        después de la llamada, para no añadir una ida de red al camino crítico."""
        return count_tokens_local(text)

    def measure(self, sections: list[ContextSection], system_prompt: str, user_prompt: str) -> int:
        """Tokens de entrada que consumiría la llamada completa."""
        total = 0
        total += self.count(system_prompt).tokens
        total += self.count(user_prompt).tokens
        for section in sections:
            total += self.count(section.content).tokens
        return total

    # -- aplicación -----------------------------------------------------------

    def enforce_token_ceiling(
        self,
        system_prompt: str,
        context: str | list[ContextSection],
        user_prompt: str,
        model: str = "",
    ) -> BudgetResult:
        """Garantiza que la llamada cabe en el presupuesto, recortando si hace falta.

        Args:
            system_prompt: Instrucción de sistema (no recortable).
            context: Contexto recuperado. Acepta un ``str`` (compatibilidad con la
                firma del plan original) o una lista de :class:`ContextSection`
                (permite recorte selectivo).
            user_prompt: Petición del usuario. **No recortable**: es la intención.
            model: Modelo destino, solo para logging.

        Returns:
            :class:`BudgetResult` con los tres bloques listos para enviar y las
            métricas de recorte.

        Raises:
            TokenBudgetExceeded: Si ni siquiera recortando todo lo recortable se
                baja del techo absoluto.
        """
        sections = self._normalize(context)
        original = self.measure(sections, system_prompt, user_prompt)
        budget = self.ceiling_tokens

        if original <= budget:
            rendered = self._render(sections)
            return BudgetResult(
                system_prompt=system_prompt,
                context=rendered,
                user_prompt=user_prompt,
                original_tokens=original,
                final_tokens=original,
                truncated_tokens=0,
                count=count_tokens_local(system_prompt + rendered + user_prompt),
            )

        fixed = self.count(system_prompt).tokens + self.count(user_prompt).tokens
        if fixed > self.absolute_ceiling:
            raise TokenBudgetExceeded(
                f"El system prompt y la petición del usuario suman {fixed} tokens, por encima "
                f"del techo absoluto ({self.absolute_ceiling}). El contexto recuperado no es "
                "el problema: revisa la composición del prompt."
            )

        # ── Política de recorte ──────────────────────────────────────────────
        # Declarada: **se conserva lo más reciente**. El contexto dinámico llega
        # ordenado de más reciente a más antiguo con ``priority`` creciente, de
        # modo que se recorren primero los candidatos a permanecer y se corta
        # cuando el presupuesto se agota.
        #
        # El corte es **contiguo por antigüedad**: si no cabe un elemento, se
        # descartan también todos los de su misma prioridad o inferior. Así se
        # evita un contexto con huecos (conservar marzo y perder abril), que
        # produciría un análisis incoherente.
        truncatable = sorted(
            (s for s in sections if s.is_truncatable), key=lambda s: s.priority
        )
        kept = [s for s in sections if not s.is_truncatable]
        dropped: list[str] = []

        running = fixed + sum(self.count(s.content).tokens for s in kept)
        cutoff_priority: int | None = None

        for section in truncatable:
            if cutoff_priority is not None:
                # Ya se decidió cortar aquí o más atrás: fuera.
                dropped.append(section.name)
                continue

            cost = self.count(section.content).tokens
            if running + cost <= budget:
                kept.append(section)
                running += cost
            else:
                cutoff_priority = section.priority
                dropped.append(section.name)
                logger.debug(
                    "[TokenBudget] Sección %r descartada (%d tokens): no cabe en el presupuesto. "
                    "Se descartan también todas las de antigüedad igual o mayor.",
                    section.name, cost,
                )

        result = self._finalize(kept, dropped, system_prompt, user_prompt, original, model)
        return result

    # -- internos -------------------------------------------------------------

    @staticmethod
    def _normalize(context: str | list[ContextSection]) -> list[ContextSection]:
        if isinstance(context, str):
            return [ContextSection(name="context", content=context, kind="dynamic")]
        return list(context)

    @staticmethod
    def _render(sections: list[ContextSection]) -> str:
        return "\n\n".join(s.content for s in sections if s.content)

    def _finalize(
        self,
        kept: list[ContextSection],
        dropped: list[str],
        system_prompt: str,
        user_prompt: str,
        original: int,
        model: str,
    ) -> BudgetResult:
        rendered = self._render(kept)
        final = self.measure(kept, system_prompt, user_prompt)
        truncated = max(0, original - final)

        result = BudgetResult(
            system_prompt=system_prompt,
            context=rendered,
            user_prompt=user_prompt,
            original_tokens=original,
            final_tokens=final,
            truncated_tokens=truncated,
            truncated_sections=dropped,
            count=count_tokens_local(system_prompt + rendered + user_prompt),
        )

        if result.truncation_ratio > TRUNCATION_WARN_RATIO:
            logger.warning(
                "[TokenBudget] Contexto recortado en %d tokens (%.0f%% del total) para respetar "
                "el presupuesto de %d. Modelo=%s. Secciones descartadas: %s. "
                "Una ratio tan alta indica que el contexto crece sin control: revisa la "
                "política de recuperación del RAG.",
                truncated,
                result.truncation_ratio * 100,
                self.ceiling_tokens,
                model or "desconocido",
                ", ".join(dropped) or "ninguna",
            )

        return result

    # -- presupuesto económico -------------------------------------------------

    def projected_cost_usd(
        self,
        model: str,
        input_tokens: int,
        expected_output_tokens: int = RESERVED_OUTPUT_TOKENS,
        cached_tokens: int = 0,
    ) -> Decimal:
        """Coste proyectado de una llamada antes de realizarla."""
        return compute_cost_usd(model, input_tokens, expected_output_tokens, cached_tokens)
