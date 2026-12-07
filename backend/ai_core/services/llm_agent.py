"""
ai_core/services/llm_agent.py
------------------------------
Agente CFO conversacional de Simbionte — el consumidor real del motor IA.

POR QUÉ ESTE MÓDULO SE IMPLEMENTA EN EL TICKET 2.1
--------------------------------------------------
La auditoría del plan original detectó que las FASES 1–3 (presupuesto de tokens,
RAG y caché) se acoplaban a ``_call_system_2``, que **no tenía ni un solo llamante
en producción**. Optimizar una ruta que nadie ejecuta no genera ningún ahorro.

``CFOLLMAgent.chat`` es el consumidor que faltaba: el endpoint conversacional que
recibe preguntas del hostelero, recupera su contexto financiero y responde. Es lo
que da sentido a todo lo demás y lo que produce el tráfico real que la telemetría
mide.

ARQUITECTURA DEL FLUJO
----------------------
    pregunta del usuario
        ↓
    RestaurantRAGService   → contexto del tenant (aislado y verificado)
        ↓
    PromptBuilder          → [estático | tenant | dinámico] (orden contractual)
        ↓
    TokenBudgetManager     → recorte determinista si excede el presupuesto
        ↓
    CacheRouter            → política de caché del proveedor
        ↓
    DeepSeekClient         → llamada real
        ↓
    telemetry.record_usage → fila en TokenUsageLog (Unit Economics medible)
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from django.conf import settings

from .caching_service import CacheRouter
from .context_orchestrator import BusinessContextOrchestrator, PIIScrubber
from .grounding_verifier import PostGenerationGroundingVerifier
from .llm_client import DeepSeekClient, LLMProviderError
from .prompt_builder import PromptBuilder, sanitize_untrusted_for_prompt
from .rag_service import RestaurantRAGService
from .telemetry import UsageRecord, record_usage
from .token_budget import ContextSection, TokenBudgetManager, check_monthly_ai_budget

logger = logging.getLogger("ai_core.agent")


# ---------------------------------------------------------------------------
# Enumeraciones y configuración
# ---------------------------------------------------------------------------

class LLMProvider(str, Enum):
    """Proveedores de LLM soportados por el agente."""

    DEEPSEEK = "deepseek"
    GEMINI = "gemini"
    SIMULATION = "simulation"  # sin credenciales, solo desarrollo


class MessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class SimulationNotAllowed(RuntimeError):
    """El agente no puede responder: faltan credenciales y la simulación está prohibida."""


# ---------------------------------------------------------------------------
# Data Transfer Objects
# ---------------------------------------------------------------------------

@dataclass
class ChatMessage:
    """Mensaje individual en una conversación con el CFO IA."""

    role: MessageRole
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class CFOResponse:
    """Respuesta estructurada del CFO IA al gerente."""

    message: str
    nudges: list[str] = field(default_factory=list)
    data_references: list[dict[str, Any]] = field(default_factory=list)
    confidence: float = 0.0
    requires_action: bool = False
    action_type: str | None = None
    provider_used: str = "unknown"
    tokens_used: int = 0
    cached_tokens: int = 0
    cost_eur: float = 0.0
    truncated_tokens: int = 0
    simulated: bool = False
    citations: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    abstained: bool = False
    is_fiscal_auditable: bool = False
    grounding_violation: bool = False
    latency_ms: int = 0


# ---------------------------------------------------------------------------
# Agente CFO
# ---------------------------------------------------------------------------

class CFOLLMAgent:
    """El "CFO con IA" de Simbionte.

    Responsabilidades:
      1. Responder preguntas financieras en lenguaje natural del gerente.
      2. Generar nudges prescriptivos basados en el análisis financiero.
      3. Redactar narrativas de alertas.
      4. Ejecutar flujos de onboarding guiado.

    El contexto financiero **no se recibe del llamante**: se recupera del tenant
    mediante el RAG. Esto elimina la posibilidad de que un llamante olvide el
    filtro de tenant e inyecte datos de otro cliente.
    """

    def __init__(
        self,
        provider: LLMProvider = LLMProvider.DEEPSEEK,
        model: str | None = None,
        rag_service: RestaurantRAGService | None = None,
        budget_manager: TokenBudgetManager | None = None,
        cache_router: CacheRouter | None = None,
        deepseek_client: DeepSeekClient | None = None,
        orchestrator: BusinessContextOrchestrator | None = None,
    ) -> None:
        ai_settings = getattr(settings, "AI_ENGINE_SETTINGS", {})
        self.provider = provider
        self.model = (
            model
            or ai_settings.get("DEEPSEEK_MODEL")
            or getattr(settings, "DEEPSEEK_MODEL", None)
            or "deepseek-flash"
        )

        self.rag = rag_service or RestaurantRAGService()
        self.orchestrator = orchestrator or BusinessContextOrchestrator(rag_service=self.rag)
        self.budget = budget_manager or TokenBudgetManager()
        self.cache = cache_router or CacheRouter()
        self._client = deepseek_client or DeepSeekClient()
        self.allow_simulation = bool(getattr(settings, "AI_ALLOW_SIMULATION", False))

        logger.info("CFOLLMAgent inicializado | proveedor=%s | modelo=%s", provider.value, self.model)

    # ─────────────────────────────────────────────────────────────────────
    # API principal
    # ─────────────────────────────────────────────────────────────────────

    def chat(
        self,
        user_message: str,
        context: int,
        conversation_history: list[ChatMessage] | None = None,
        *,
        actor_role: str = "OWNER",
        thinking: bool = False,
        strict_abstention: bool = True,
    ) -> CFOResponse:
        """Procesa un mensaje del gerente y devuelve la respuesta verificada del CFO IA.

        Args:
            user_message: Pregunta del gerente en lenguaje natural.
            context: ``restaurant_id`` del tenant propietario. El contexto
                financiero siempre se **recupera del tenant**.
            conversation_history: Turnos previos. Se envían **después** del bloque
                estático para no romper el prefijo cacheable.
            actor_role: Rol del usuario autenticado (``OWNER``, ``ADMIN_SIMBIONTE``, ``STAFF``).
            thinking: Modo razonamiento (``False`` por defecto en chat interactivo ``<3s``).
            strict_abstention: Si ``True``, abstiene de forma determinista cuando el
                dominio específico consultado no tiene datos en el tenant.

        Returns:
            :class:`CFOResponse`.

        Raises:
            SimulationNotAllowed: Sin credenciales y con simulación prohibida.
            TenantIsolationError: Si el tenant no existe o la verificación falla.
        """
        started = time.monotonic()
        restaurant_id = self._resolve_restaurant_id(context)
        logger.info(
            "CFOLLMAgent.chat | restaurant=%s | role=%s | msg_len=%d",
            restaurant_id, actor_role, len(user_message or ""),
        )

        # 1. Orquestación omnisciente (Disponibilidad + RBAC + 8 Tools + PII Scrubber)
        orch = self.orchestrator.orchestrate(
            restaurant_id=restaurant_id,
            user_message=user_message,
            actor_role=actor_role,
            strict_abstention=strict_abstention,
        )

        if orch.abstained:
            latency_ms = int((time.monotonic() - started) * 1000)
            return CFOResponse(
                message=orch.abstention_message,
                nudges=[],
                data_references=[],
                citations=[],
                metadata=orch.abstention_metadata,
                confidence=1.0,
                requires_action=orch.abstention_action_type == "missing_data_cta",
                action_type=orch.abstention_action_type,
                provider_used="deterministic_abstention",
                tokens_used=0,
                cached_tokens=0,
                cost_eur=0.0,
                truncated_tokens=0,
                simulated=False,
                abstained=True,
                is_fiscal_auditable=False,
                grounding_violation=False,
                latency_ms=latency_ms,
            )

        # 2. Prompts con orden contractual [1] estático -> [2] perfil -> [3] dinámico
        from ..static_rules import current_version, load_static_rules

        builder = PromptBuilder(load_static_rules())
        built = builder.build(orch.profile, orch.sections)
        system_prompt = f"{built.static_prefix}\n\n{built.tenant_prefix}"

        history_block = self._render_history(conversation_history, scrubber=orch.scrubber)
        budget_sections = list(orch.sections)
        if history_block:
            budget_sections.append(
                ContextSection(
                    name="conversation_history",
                    content=history_block,
                    kind="dynamic",
                    priority=80,
                )
            )

        scrubbed_user_prompt = orch.scrubber.scrub(
            sanitize_untrusted_for_prompt(user_message, max_length=1200)
        )

        # 3. Presupuesto granular por sección
        budgeted = self.budget.enforce_token_ceiling(
            system_prompt=system_prompt,
            context=budget_sections,
            user_prompt=scrubbed_user_prompt,
            model=self.model,
        )

        # 4. Caché
        handle = self.cache.prepare(
            model=self.model,
            prefix=built.cacheable_prefix_with_tenant,
            scope="tenant_profile",
            restaurant_id=restaurant_id,
            rules_version=current_version(),
        )

        # 5. Circuit breaker financiero y verificación de credenciales
        check_monthly_ai_budget(restaurant_id=restaurant_id)

        if not self._client.configured:
            return self._simulated_response(
                user_message, budgeted, reason="DEEPSEEK_API_KEY no configurada"
            )

        # 6. Llamada al LLM (thinking=False y temperature=0.1 para <3s en chat vivo)
        llm_started = time.monotonic()
        try:
            response = self._client.complete(
                model=self.model,
                system_prompt=budgeted.system_prompt,
                context=budgeted.context,
                user_prompt=budgeted.user_prompt,
                temperature=0.1,
                max_tokens=1024,
                thinking=thinking,
            )
        except LLMProviderError as exc:
            logger.error("CFOLLMAgent.chat falló | restaurant=%s | %s", restaurant_id, exc)
            record_usage(
                task_type="cfo_chat",
                model=self.model,
                restaurant_id=restaurant_id,
                usage=UsageRecord(
                    model=self.model,
                    latency_ms=int((time.monotonic() - llm_started) * 1000),
                    outcome="error",
                    error_message=str(exc),
                ),
            )
            raise

        # 7. Telemetría
        response.usage.tokens_truncated = budgeted.truncated_tokens
        log_entry = record_usage(
            task_type="cfo_chat",
            model=self.model,
            usage=response.usage,
            restaurant_id=restaurant_id,
        )

        # 8. Verificación determinista post-generación + rehidratación PII antes de _hydrate_schedule_proposal
        verified = PostGenerationGroundingVerifier.verify(
            text=response.text,
            allowed_refs=orch.allowed_refs,
            raw_shifts=orch.raw_shifts,
            user_query=user_message,
            actor_role=orch.actor_role,
            rehydrate_fn=lambda txt: orch.scrubber.rehydrate(txt, actor_role=orch.actor_role),
        )
        final_message = verified.text
        total_latency_ms = max(
            int((time.monotonic() - started) * 1000),
            getattr(response.usage, "latency_ms", 0) or 0,
        )

        logger.debug(
            "CFOLLMAgent.chat OK | caché=%s | hit_tokens=%d | prefijo=%s | violation=%s",
            handle.mode,
            response.usage.cached_tokens,
            built.fingerprint()[:12],
            verified.grounding_violation,
        )

        return CFOResponse(
            message=final_message,
            nudges=[],
            data_references=verified.data_references,
            citations=verified.citations,
            metadata=verified.metadata,
            confidence=0.85 if not verified.grounding_violation else 0.5,
            requires_action=verified.requires_action,
            action_type=verified.action_type,
            provider_used=self.model,
            tokens_used=response.usage.input_tokens + response.usage.output_tokens,
            cached_tokens=response.usage.cached_tokens,
            cost_eur=float(log_entry.cost_eur) if log_entry else 0.0,
            truncated_tokens=budgeted.truncated_tokens,
            simulated=False,
            abstained=False,
            is_fiscal_auditable=orch.is_fiscal_auditable,
            grounding_violation=verified.grounding_violation,
            latency_ms=total_latency_ms,
        )

    # ─────────────────────────────────────────────────────────────────────
    # Auxiliares
    # ─────────────────────────────────────────────────────────────────────

    @staticmethod
    def _resolve_restaurant_id(context: int) -> int:
        if isinstance(context, int) and not isinstance(context, bool):
            return context
        raise TypeError(
            f"context debe ser int (restaurant_id), no {type(context).__name__}."
        )

    @staticmethod
    def _render_history(
        history: list[ChatMessage] | None,
        scrubber: PIIScrubber | None = None,
    ) -> str:
        """Renderiza los turnos previos.

        Va en el bloque **dinámico**, nunca en el system prompt: el historial cambia
        en cada turno y colocarlo antes del contexto dinámico invalidaría la caché
        de todos los tenants en cada mensaje.
        """
        if not history:
            return ""
        lines: list[str] = []
        for msg in history:
            if not msg.content:
                continue
            cleaned = sanitize_untrusted_for_prompt(msg.content, max_length=1500)
            if scrubber is not None:
                cleaned = scrubber.scrub(cleaned)
            if cleaned:
                lines.append(f"{msg.role.value}: {cleaned}")
        if not lines:
            return ""
        return "<conversation_history>\n" + "\n".join(lines) + "\n</conversation_history>"

    def _simulated_response(self, user_message: str, budgeted, reason: str) -> CFOResponse:
        """Respuesta degradada sin credenciales.

        Igual que en el router: se marca explícitamente como simulada. Nunca se
        presenta como un análisis real.
        """
        if not self.allow_simulation:
            raise SimulationNotAllowed(
                f"{reason} y AI_ALLOW_SIMULATION está desactivado. "
                "El agente CFO no puede responder en producción sin credenciales."
            )

        logger.warning("[CFOLLMAgent] Respuesta SIMULADA: %s", reason)
        return CFOResponse(
            message=(
                "[SIMULACIÓN] El agente CFO no tiene credenciales configuradas. "
                "Esta no es una respuesta real. Configura DEEPSEEK_API_KEY para activarlo."
            ),
            provider_used=LLMProvider.SIMULATION.value,
            tokens_used=budgeted.final_tokens,
            truncated_tokens=budgeted.truncated_tokens,
            simulated=True,
        )


__all__ = [
    "CFOLLMAgent",
    "CFOResponse",
    "ChatMessage",
    "LLMProvider",
    "MessageRole",
    "SimulationNotAllowed",
]
