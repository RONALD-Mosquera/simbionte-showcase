"""
ai_core/services/llm_router.py
-------------------------------
Router Híbrido del Motor IA (Simbionte CFO).

ARQUITECTURA
------------
  Sistema 1 (volumen)   → Gemini flash-lite  → OCR y extracción de facturas
  Sistema 2 (razonamiento) → DeepSeek V4.1-Flash → Auditorías causales y CFO IA

CAMBIOS RESPECTO A LA VERSIÓN ANTERIOR (Ticket 2.1 corregido)
-------------------------------------------------------------
1. **FIX P0 — modelo OCR caído.** El modelo estaba fijado a ``"gemini-2.0-flash"``,
   que figura como **"Shut down"** en el catálogo oficial de Google. El OCR estaba
   caído en producción. Ahora el modelo sale de ``settings.GEMINI_OCR_MODEL`` con
   alias ``-latest``, de modo que una retirada de versión no vuelve a romperlo.

   Ref: https://ai.google.dev/gemini-api/docs/models

2. **FIX P0 — fallback silencioso a datos demo.** Ante un fallo, el router devolvía
   ``_simulate_extraction()`` con ``status="success"``, proveedor
   ``"gemini-2.0-flash_contingency_fallback"`` y una factura inventada
   ("Proveedor Demo S.L.", 181,50 €). El llamante solo comprobaba ``status``, así
   que **persistía facturas falsas en la base de datos**. Ahora:
     - Sin ``AI_ALLOW_SIMULATION`` (default False en producción): se devuelve
       ``status="error"`` y NO se inventan datos.
     - Con simulación activa (solo desarrollo): el resultado se marca con
       ``simulated=True`` y ``status="simulated"``, que el llamante DEBE tratar
       como no persistible.

3. **FASE 1/5 — presupuesto de tokens.** ``TokenBudgetManager`` se aplica antes de
   cada llamada. El techo protege calidad y latencia; el control de coste real es
   la telemetría en euros.

4. **FASE 2/3 — RAG y caché.** El contexto se compone con ``PromptBuilder``
   (estático → tenant → dinámico) y la caché se resuelve con ``CacheRouter``,
   que usa políticas distintas para DeepSeek (automática) y Gemini (explícita).

5. **FASE 1 — telemetría.** Cada llamada real persiste una fila en
   ``TokenUsageLog``. Sin esto no hay Unit Economics verificable.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, cast

from django.conf import settings

from .caching_service import CacheRouter
from .context_orchestrator import PIIScrubber
from .llm_client import DeepSeekClient, LLMProviderError, _redact
from .prompt_builder import PromptBuilder, sanitize_untrusted_for_prompt
from .rag_service import RestaurantRAGService, TenantIsolationError
from .telemetry import UsageRecord, record_usage
from .token_budget import (
    AIBudgetExceededError,
    BudgetResult,
    ContextSection,
    TokenBudgetManager,
    check_monthly_ai_budget,
)
from .token_engine import count_tokens_local

logger = logging.getLogger("ai_core")


#: Conjunto CERRADO de códigos de error que el Sistema 1 (OCR) puede emitir.
#:
#: Ticket 2.2: la política de devolución de la cuota Fair Use se define sobre
#: este conjunto (`billing/services/refund_policy.py`), porque un fallo de la
#: plataforma debe devolver la cuota y un documento inválido del cliente no.
#:
#: Si se añade un código nuevo al router, hay que clasificarlo allí: la suite
#: (`billing/tests/test_refund_policy.py`) recorre esta tupla y falla si alguno
#: se queda sin decisión. Los códigos viajan con sufijo de diagnóstico
#: (``provider_error: TimeoutError``); el prefijo antes de ``:`` es el canónico.
OCR_ERROR_CODES: tuple[str, ...] = (
    "missing_file_bytes",       # el payload llegó sin bytes de archivo
    "documento_invalido",       # el modelo dictaminó que no es una factura
    "document_rejected",        # el modelo rechazó el documento con campo 'error' vacío
    "invalid_json_schema",      # la respuesta JSON no es un objeto válido
    "json_parse_error",         # la respuesta del modelo no es JSON válido
    "provider_error",           # fallo del proveedor (timeout, 5xx, red)
    "context_retrieval_failed",  # fallo al recuperar el contexto del tenant (RAG)
)


class SimulationDisabledError(RuntimeError):
    """Se intentó simular sin que la simulación esté autorizada.

    Ocurre cuando falta una API key en un entorno donde ``AI_ALLOW_SIMULATION``
    es ``False`` (producción). Es un error de configuración, no un fallo de
    negocio, y debe ser ruidoso.
    """


class TenantContextRequired(ValueError):
    """La tarea requiere contexto de un restaurante y no se ha proporcionado."""


class HybridLLMRouter:
    """Enrutador híbrido de modelos del motor IA."""

    # ─────────────────────────────────────────────────────────────
    # PROMPT DE OCR — contrato anti-alucinación
    #
    # Este prompt exige JSON crudo sin texto adicional. Es la razón por la que el
    # bloque estático Anti-HERMES NO se inyecta en el Sistema 1: hacerlo
    # contradiría el contrato y degradaría la extracción (ver §H15 de la auditoría).
    # El Sistema 1 extrae; el Sistema 2 interpreta con criterio fiscal.
    # ─────────────────────────────────────────────────────────────
    _OCR_PROMPT = """Eres un motor de extracción de datos fiscales de precisión absoluta para el software Simbionte (España/Europa).

Tu única misión es analizar el documento adjunto (factura o recibo) y devolver un JSON ESTRICTAMENTE con este esquema exacto.
No incluyas texto adicional, markdown, ni bloques de código. Solo el JSON crudo.

ESQUEMA OBLIGATORIO:
{
  "provider_name": "string (nombre del proveedor/comercio, vacío si no se encuentra)",
  "provider_tax_id": "string (CIF/NIF del proveedor, vacío si no se encuentra)",
  "recipient_tax_id": "string | null (NIF/CIF del restaurante destinatario/cliente si aparece en el documento; null si no figura)",
  "document_type": "string ('INVOICE' | 'SIMPLIFIED_INVOICE' | 'DELIVERY_NOTE' | 'OTHER')",
  "invoice_number": "string (número de factura, vacío si no se encuentra)",
  "date": "string (fecha en formato ISO 8601 YYYY-MM-DD, null si no se encuentra)",
  "due_date": "string (fecha de vencimiento YYYY-MM-DD, null si no aplica)",
  "subtotal_amount": "number (importe sin IVA, null si no se distingue)",
  "tax_amount": "number (importe del IVA/IGIC total, 0 si no hay)",
  "total_amount": "number (importe total con IVA, null si no se encuentra)",
  "currency": "string (código ISO 4217, por defecto 'EUR')",
  "ocr_confidence_score": "number (tu estimación de confianza del 0 al 100)",
  "line_items": [
    {
      "product_name": "string (nombre del producto o servicio)",
      "quantity": "number (cantidad, 1.0 si no se especifica)",
      "unit": "string (unidad de medida: kg, ud, l, h... 'ud' por defecto)",
      "unit_price": "number (precio por unidad, null si no se puede calcular)",
      "total_price": "number (precio total de esta línea)"
    }
  ]
}

REGLAS CRÍTICAS:
- Si el documento NO es una factura o recibo, devuelve: {"error": "documento_invalido"}
- Todos los importes deben ser números float, NO strings.
- Si un campo no está en el documento, usa null (no uses 0 salvo para tax_amount cuando IVA=0%).
- Los line_items deben ser un array aunque solo haya un ítem.
- El campo ocr_confidence_score es obligatorio: estima qué tan precisa es tu extracción (0-100).

ANALIZA EL DOCUMENTO Y DEVUELVE SOLO EL JSON:"""

    def __init__(
        self,
        rag_service: RestaurantRAGService | None = None,
        budget_manager: TokenBudgetManager | None = None,
        cache_router: CacheRouter | None = None,
        deepseek_client: DeepSeekClient | None = None,
    ) -> None:
        ai_settings = getattr(settings, "AI_ENGINE_SETTINGS", {})
        self.google_key = ai_settings.get("GOOGLE_API_KEY") or getattr(settings, "GOOGLE_API_KEY", None)
        self.deepseek_key = ai_settings.get("DEEPSEEK_API_KEY") or getattr(settings, "DEEPSEEK_API_KEY", None)

        # Modelos configurables. Los alias "-latest" evitan el fallo P0 recurrente.
        self.system_1_model = (
            ai_settings.get("GEMINI_OCR_MODEL")
            or getattr(settings, "GEMINI_OCR_MODEL", None)
            or "gemini-flash-lite-latest"
        )
        self.system_2_model = (
            ai_settings.get("DEEPSEEK_MODEL")
            or getattr(settings, "DEEPSEEK_MODEL", None)
            or "deepseek-flash"
        )

        # Dependencias inyectables (facilita test sin red).
        self.rag = rag_service or RestaurantRAGService()
        self.budget = budget_manager or TokenBudgetManager()
        self.cache = cache_router or CacheRouter()
        self._deepseek = deepseek_client or DeepSeekClient(api_key=self.deepseek_key or "")

        self.allow_simulation = bool(getattr(settings, "AI_ALLOW_SIMULATION", False))

        if not self.google_key or not self.deepseek_key:
            level = logging.WARNING if self.allow_simulation else logging.ERROR
            logger.log(
                level,
                "[HybridLLMRouter] Faltan credenciales (GOOGLE_API_KEY=%s, DEEPSEEK_API_KEY=%s). "
                "Simulación %s.",
                bool(self.google_key), bool(self.deepseek_key),
                "PERMITIDA (entorno de desarrollo)" if self.allow_simulation else "PROHIBIDA",
            )

    # ─────────────────────────────────────────────────────────────
    # ROUTER PRINCIPAL
    # ─────────────────────────────────────────────────────────────

    def route_task(
        self,
        task_type: str,
        payload: dict | None = None,
        restaurant_id: int | None = None,
    ) -> dict:
        """Enruta la tarea al sistema correspondiente.

        Args:
            task_type: ``'fast_extraction'`` (Sistema 1) o ``'causal_audit'`` (Sistema 2).
            payload: Datos de la tarea. Para OCR: ``file_bytes``/``file_mime``.
                Para auditoría: ``query`` o ``prompt``.
            restaurant_id: Tenant. **Obligatorio para ``causal_audit``** — el RAG
                no puede recuperar contexto sin tenant, y recuperarlo sin filtro
                sería una fuga de datos entre clientes.

        Returns:
            Diccionario con ``status`` ∈ {``success``, ``error``, ``simulated``}.

        Raises:
            ValueError: ``task_type`` desconocido.
            TenantContextRequired: ``causal_audit`` sin ``restaurant_id``.
            SimulationDisabledError: falta credencial y la simulación está prohibida.
        """
        payload = payload or {}

        if task_type == "fast_extraction":
            logger.info(
                "[HybridLLMRouter] → Sistema 1 (OCR, modelo=%s, tenant=%s)",
                self.system_1_model, restaurant_id,
            )
            return self._call_system_1(payload, restaurant_id=restaurant_id)

        if task_type == "causal_audit":
            if restaurant_id is None:
                raise TenantContextRequired(
                    "causal_audit requiere restaurant_id: el contexto financiero se "
                    "recupera por tenant y sin filtro se produciría una fuga de datos "
                    "entre restaurantes."
                )
            logger.info(
                "[HybridLLMRouter] → Sistema 2 (modelo=%s, tenant=%s)",
                self.system_2_model, restaurant_id,
            )
            return self._call_system_2(payload, restaurant_id=restaurant_id)

        raise ValueError(f"Task type '{task_type}' desconocido por el router.")

    # ─────────────────────────────────────────────────────────────
    # SISTEMA 1: OCR
    # ─────────────────────────────────────────────────────────────

    def _call_system_1(self, payload: dict, restaurant_id: int | None = None) -> dict:
        """Extracción OCR con Gemini.

        Devuelve ``status="error"`` si no hay credencial y la simulación está
        prohibida. **Nunca** devuelve datos inventados con ``status="success"``.
        """
        logger.info("[Sistema 1] Ejecución OCR con modelo %s", self.system_1_model)

        file_bytes = payload.get("file_bytes")
        if not file_bytes:
            logger.warning("[Sistema 1] Payload sin 'file_bytes'.")
            return {"status": "error", "provider": self.system_1_model, "error": "missing_file_bytes"}

        file_mime = payload.get("file_mime", "application/pdf")

        # Circuit breaker de presupuesto IA ANTES de consumir cuota del proveedor
        check_monthly_ai_budget(restaurant_id=restaurant_id)

        if not self.google_key:
            return self._handle_simulation(
                reason="GOOGLE_API_KEY no configurada",
                task_type="ocr_extraction",
                restaurant_id=restaurant_id,
            )

        try:
            from google import genai
            from google.genai import types

            timeout_seconds = max(
                1.0,
                float(getattr(settings, "GEMINI_REQUEST_TIMEOUT_SECONDS", 60.0) or 60.0),
            )
            client = genai.Client(
                api_key=self.google_key,
                http_options=cast(Any, {"timeout": int(timeout_seconds * 1000)}),
            )
            parts = [
                types.Part.from_text(text=self._OCR_PROMPT),
                types.Part.from_bytes(data=file_bytes, mime_type=file_mime),
            ]

            started = time.monotonic()
            response = client.models.generate_content(
                model=self.system_1_model,
                contents=[types.Content(role="user", parts=parts)],
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    max_output_tokens=2048,
                    response_mime_type="application/json",
                ),
            )
            latency_ms = int((time.monotonic() - started) * 1000)

            raw_text = (response.text or "").strip()
            self._record_gemini_usage(
                response=response,
                model=self.system_1_model,
                system_prompt=self._OCR_PROMPT,
                user_prompt=f"[documento {file_mime}, {len(file_bytes)} bytes]",
                latency_ms=latency_ms,
                restaurant_id=restaurant_id,
                task_type="ocr_extraction",
            )

            cleaned = re.sub(r"```(?:json)?\n?(.*?)```", r"\1", raw_text, flags=re.DOTALL).strip()
            extracted = json.loads(cleaned)
            if not isinstance(extracted, dict):
                logger.warning("[Sistema 1] Respuesta JSON no es objeto: %s", type(extracted).__name__)
                return {
                    "status": "error",
                    "provider": self.system_1_model,
                    "error": "invalid_json_schema",
                }

            if "error" in extracted:
                err_val = extracted.get("error") or "document_rejected"
                logger.warning("[Sistema 1] Documento rechazado por el modelo: %s", extracted)
                return {
                    "status": "error",
                    "provider": self.system_1_model,
                    "error": str(err_val),
                }

            logger.info(
                "[Sistema 1] Extracción correcta. Confianza: %s%%",
                extracted.get("ocr_confidence_score", "?"),
            )
            return {"status": "success", "provider": self.system_1_model, "extracted_data": extracted}

        except AIBudgetExceededError:
            raise
        except json.JSONDecodeError as exc:
            logger.error("[Sistema 1] JSON inválido del modelo: %s", exc)
            return {
                "status": "error",
                "provider": self.system_1_model,
                "error": f"json_parse_error: {exc}",
            }
        except Exception as exc:
            logger.error("[Sistema 1] Fallo llamando a Gemini: %s", _redact(str(exc)))
            return {
                "status": "error",
                "provider": self.system_1_model,
                "error": f"provider_error: {type(exc).__name__}",
            }

    # ─────────────────────────────────────────────────────────────
    # SISTEMA 2: Auditoría causal (DeepSeek + RAG + caché)
    # ─────────────────────────────────────────────────────────────

    def _call_system_2(self, payload: dict, restaurant_id: int, query: str = "") -> dict:
        """Auditoría con contexto del tenant, presupuesto aplicado y caché de prefijo."""
        user_query = query or payload.get("query") or payload.get("prompt") or str(payload)

        # Circuit breaker de presupuesto IA ANTES de consumir tokens de DeepSeek
        check_monthly_ai_budget(restaurant_id=restaurant_id)

        if not self.deepseek_key and not self._deepseek.configured:
            return self._handle_simulation(
                reason="DEEPSEEK_API_KEY no configurada",
                task_type="causal_audit",
                restaurant_id=restaurant_id,
            )

        # 1. Contexto del tenant (aislado y verificado)
        try:
            sections = self.rag.retrieve_relevant_context(restaurant_id, user_query)
            profile = self.rag.get_tenant_profile(restaurant_id)
        except TenantIsolationError:
            raise
        except Exception as exc:
            logger.error("[Sistema 2] Fallo recuperando contexto: %s", exc)
            return {
                "status": "error",
                "provider": self.system_2_model,
                "error": f"context_retrieval_failed: {type(exc).__name__}",
            }

        # 2. Sanitización anti-inyección + PII scrubbing + orden contractual de prefijos
        from ..static_rules import current_version, load_static_rules

        scrubber = PIIScrubber()
        scrubbed_sections = [
            ContextSection(
                name=sec.name,
                content=scrubber.scrub(sec.content),
                kind=sec.kind,
                priority=sec.priority,
            )
            for sec in sections
        ]
        sanitized_query = scrubber.scrub(
            sanitize_untrusted_for_prompt(user_query, max_length=1200)
        )

        builder = PromptBuilder(load_static_rules())
        built = builder.build(profile, scrubbed_sections)

        # 3. Presupuesto de tokens granular por sección
        budgeted = self.budget.enforce_token_ceiling(
            system_prompt=self._static_prefix_with(built),
            context=scrubbed_sections,
            user_prompt=sanitized_query,
            model=self.system_2_model,
        )

        # 4. Política de caché del proveedor
        handle = self.cache.prepare(
            model=self.system_2_model,
            prefix=built.cacheable_prefix_with_tenant,
            scope="tenant_profile",
            restaurant_id=restaurant_id,
            rules_version=current_version(),
        )
        logger.debug(
            "[Sistema 2] Caché %s (modo=%s, tokens=%d, reutilizada=%s). Prefijo=%s",
            handle.cache_name or "n/a", handle.mode, handle.token_count,
            handle.reusable, built.fingerprint()[:12],
        )

        # 5. Llamada
        try:
            response = self._deepseek.complete(
                model=self.system_2_model,
                system_prompt=budgeted.system_prompt,
                context=budgeted.context,
                user_prompt=budgeted.user_prompt,
                temperature=0.2,
                max_tokens=2048,
                thinking=True,  # la auditoría causal SÍ se beneficia del razonamiento
            )
        except LLMProviderError as exc:
            logger.error("[Sistema 2] Fallo del proveedor: %s", exc)
            record_usage(
                task_type="causal_audit",
                model=self.system_2_model,
                restaurant_id=restaurant_id,
                usage=UsageRecord(
                    model=self.system_2_model,
                    outcome="error",
                    error_message=str(exc),
                ),
            )
            return {"status": "error", "provider": self.system_2_model, "error": "provider_error"}

        # 6. Telemetría (con los tokens descartados por el presupuesto)
        response.usage.tokens_truncated = budgeted.truncated_tokens
        record_usage(
            task_type="causal_audit",
            model=self.system_2_model,
            usage=response.usage,
            restaurant_id=restaurant_id,
        )

        return {
            "status": "success",
            "provider": self.system_2_model,
            "analysis": response.text,
            "cache": {
                "mode": handle.mode,
                "hit_tokens": response.usage.cached_tokens,
                "prefix_fingerprint": built.fingerprint()[:12],
            },
            "budget": _budget_metadata(budgeted),
        }

    # ─────────────────────────────────────────────────────────────
    # AUXILIARES
    # ─────────────────────────────────────────────────────────────

    @staticmethod
    def _static_prefix_with(built) -> str:
        """System prompt = bloque estático + perfil del tenant.

        Se separa del contexto dinámico porque es exactamente la frontera de la
        caché: todo lo anterior es estable, lo posterior cambia en cada llamada.
        """
        return f"{built.static_prefix}\n\n{built.tenant_prefix}"

    def _handle_simulation(self, reason: str, task_type: str, restaurant_id: int | None) -> dict:
        """Decide entre simular (desarrollo) o fallar de forma explícita (producción).

        Este método es la corrección del fallo P0 más grave encontrado en la
        auditoría: el comportamiento anterior era inventar una factura y devolverla
        con ``status="success"``.
        """
        if not self.allow_simulation:
            logger.error(
                "[HybridLLMRouter] %s y la simulación está PROHIBIDA (AI_ALLOW_SIMULATION=False). "
                "Se devuelve error explícito en lugar de datos inventados.",
                reason,
            )
            raise SimulationDisabledError(
                f"{reason} y AI_ALLOW_SIMULATION está desactivado. "
                "Configura las credenciales del proveedor antes de procesar datos reales."
            )

        logger.warning(
            "[HybridLLMRouter] %s. Devolviendo SIMULACIÓN marcada como tal "
            "(status='simulated', simulated=True). El llamante NO debe persistir este resultado.",
            reason,
        )
        simulated = self._simulate_extraction()
        simulated["status"] = "simulated"
        simulated["simulated"] = True
        simulated["simulation_reason"] = reason
        return simulated

    def _record_gemini_usage(
        self,
        *,
        response,
        model: str,
        system_prompt: str,
        user_prompt: str,
        latency_ms: int,
        restaurant_id: int | None,
        task_type: str,
    ) -> None:
        """Registra el consumo de una llamada a Gemini.

        El SDK de Gemini devuelve ``usage_metadata.prompt_token_count`` y
        ``cached_content_token_count``, que es el equivalente funcional de
        ``prompt_cache_hit_tokens`` de DeepSeek.
        """
        meta = getattr(response, "usage_metadata", None)
        prompt_tokens = int(getattr(meta, "prompt_token_count", 0) or 0) if meta else 0
        output_tokens = int(getattr(meta, "candidates_token_count", 0) or 0) if meta else 0
        cached_tokens = int(getattr(meta, "cached_content_token_count", 0) or 0) if meta else 0

        is_estimate = prompt_tokens == 0
        if is_estimate:
            prompt_tokens = count_tokens_local(system_prompt + user_prompt).tokens

        record_usage(
            task_type=task_type,
            model=model,
            restaurant_id=restaurant_id,
            usage=UsageRecord(
                model=model,
                input_tokens=prompt_tokens,
                output_tokens=output_tokens,
                cached_tokens=cached_tokens,
                count_method="heuristic" if is_estimate else "provider",
                is_estimate=is_estimate,
                latency_ms=latency_ms,
                outcome="success",
            ),
        )

    @staticmethod
    def _simulate_extraction() -> dict:
        """Datos de ejemplo para desarrollo. Nunca se marcan como ``success``."""
        return {
            "provider": "simulation",
            "extracted_data": {
                "provider_name": "Proveedor Demo S.L.",
                "provider_tax_id": "B12345678",
                "invoice_number": "FAC-2026-001",
                "date": "2026-04-03",
                "due_date": None,
                "subtotal_amount": 150.00,
                "tax_amount": 31.50,
                "total_amount": 181.50,
                "currency": "EUR",
                "ocr_confidence_score": 95.0,
                "line_items": [
                    {
                        "product_name": "Aceite de Oliva AOVE 5L",
                        "quantity": 10.0,
                        "unit": "ud",
                        "unit_price": 15.00,
                        "total_price": 150.00,
                    }
                ],
            },
        }


def _budget_metadata(budgeted: BudgetResult) -> dict:
    return {
        "original_tokens": budgeted.original_tokens,
        "final_tokens": budgeted.final_tokens,
        "truncated_tokens": budgeted.truncated_tokens,
        "truncated_sections": budgeted.truncated_sections,
    }


__all__ = [
    "AIBudgetExceededError",
    "HybridLLMRouter",
    "SimulationDisabledError",
    "TenantContextRequired",
]
