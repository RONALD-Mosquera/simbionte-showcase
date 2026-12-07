"""
ai_core/services/llm_client.py
-------------------------------
Cliente HTTP de bajo nivel para los proveedores LLM.

DECISIÓN DE DEPENDENCIAS (explícita, para que no quede implícita)
-----------------------------------------------------------------
DeepSeek expone una API **compatible con el formato OpenAI** en
``https://api.deepseek.com``. Hay dos formas de integrarla:

  A) SDK ``openai`` + ``base_url``  → dependencia nueva (pesada), pero maneja
     reintentos, streaming y tipos.
  B) ``requests``                    → **ya está en requirements.txt** (2.32.3),
     cero dependencias nuevas, control total sobre el payload.

Se elige **(B)** porque las llamadas de este proyecto son no-streaming, de payload
sencillo, y la telemetría de caché exige leer campos concretos del ``usage`` que
el SDK abstrae. Añadir ``openai`` solo para esto sería una dependencia injustificada.

SEGURIDAD
---------
Ningún mensaje de error de este módulo incluye la API key. ``_redact`` se aplica a
todo texto que se propague a logs o a la base de datos.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

import requests
from django.conf import settings

from .caching_service import DeepSeekCachePolicy
from .telemetry import UsageRecord

logger = logging.getLogger("ai_core.llm")

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_CHAT_ENDPOINT = f"{DEEPSEEK_BASE_URL}/chat/completions"

#: Timeout (conexión, lectura) en segundos. Generoso en lectura: las llamadas con
#: contexto largo y modo thinking pueden tardar, pero nunca infinito.
DEFAULT_TIMEOUT = (10, 120)


class LLMProviderError(RuntimeError):
    """Fallo al llamar a un proveedor LLM. El mensaje NUNCA contiene la API key."""


@dataclass
class LLMResponse:
    """Respuesta normalizada de cualquier proveedor."""

    text: str
    model: str
    provider: str
    usage: UsageRecord
    raw: dict[str, Any] = field(default_factory=dict)


def _redact(text: str) -> str:
    """Elimina cualquier clave que se haya podido colar en un mensaje de error.

    Las APIs a veces devuelven la URL de la petición en el cuerpo del error, y esa
    URL puede llevar la key como query param. Se redacta por defecto.
    """
    if not text:
        return ""
    redacted = re.sub(r"(sk-[A-Za-z0-9_\-]{6,})", "sk-***REDACTED***", text)
    redacted = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "AIza***REDACTED***", redacted)
    redacted = re.sub(r"(api[_-]?key=)[^&\s\"']+", r"\1***REDACTED***", redacted, flags=re.IGNORECASE)
    redacted = re.sub(r"(Bearer\s+)[A-Za-z0-9_\-\.]{8,}", r"\1***REDACTED***", redacted)
    return redacted


# ---------------------------------------------------------------------------
# DeepSeek
# ---------------------------------------------------------------------------

class DeepSeekClient:
    """Cliente de DeepSeek Chat Completions.

    La caché de contexto es **automática**: no se envía ningún parámetro para
    activarla. Lo único que importa es que el prefijo de los mensajes sea
    byte-idéntico entre llamadas. El ahorro se verifica leyendo
    ``usage.prompt_cache_hit_tokens`` de la respuesta.
    """

    provider = "deepseek"

    def __init__(self, api_key: str | None = None, session: requests.Session | None = None) -> None:
        self.api_key = api_key if api_key is not None else _get_deepseek_key()
        self._session = session or requests.Session()

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def complete(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        context: str = "",
        temperature: float = 0.0,
        max_tokens: int = 2048,
        json_mode: bool = False,
        thinking: bool = False,
    ) -> LLMResponse:
        """Ejecuta una completion.

        Orden de los mensajes: ``system`` = [BLOQUE ESTÁTICO → PERFIL TENANT →
        CONTEXTO DINÁMICO], ``user`` = petición. El bloque estático va primero
        porque la caché de DeepSeek se activa por prefijo desde el token 0.

        Args:
            json_mode: Fuerza ``response_format={"type": "json_object"}``.
            thinking: Modo razonamiento. **Por defecto desactivado**: está activo
                por defecto en DeepSeek-V4 y consume tokens de salida que rompen
                los flujos de extracción determinista.
        """
        if not self.configured:
            raise LLMProviderError(
                "DEEPSEEK_API_KEY no configurada. Añádela al .env y a AI_ENGINE_SETTINGS."
            )

        system_content = system_prompt
        if context:
            system_content = f"{system_prompt}\n\n{context}"

        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_content},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if not thinking:
            # La API acepta el bloque `thinking`; se desactiva explícitamente para
            # los flujos deterministas (OCR, extracción JSON).
            payload["thinking"] = {"type": "disabled"}

        started = time.monotonic()
        try:
            response = self._session.post(
                DEEPSEEK_CHAT_ENDPOINT,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=DEFAULT_TIMEOUT,
            )
        except requests.exceptions.RequestException as exc:
            raise LLMProviderError(
                f"Error de red llamando a DeepSeek: {_redact(str(exc))}"
            ) from exc

        latency_ms = int((time.monotonic() - started) * 1000)

        if response.status_code != 200:
            body = _redact(response.text[:500])
            # Un 400 por `thinking` no soportado no debe tumbar el OCR: se reintenta
            # una vez sin el bloque, porque el parámetro es opcional y varía por modelo.
            if not thinking and response.status_code == 400 and "thinking" in body.lower():
                logger.warning("[DeepSeek] El modelo rechazó el bloque 'thinking'. Reintentando sin él.")
                return self.complete(
                    model=model, system_prompt=system_prompt, user_prompt=user_prompt,
                    context=context, temperature=temperature, max_tokens=max_tokens,
                    json_mode=json_mode, thinking=True,
                )
            raise LLMProviderError(
                f"DeepSeek devolvió HTTP {response.status_code}: {body}"
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise LLMProviderError(f"Respuesta de DeepSeek no es JSON válido: {_redact(str(exc))}") from exc

        text = self._extract_text(data)
        usage = self._parse_usage(data, model, latency_ms)

        return LLMResponse(text=text, model=model, provider=self.provider, usage=usage, raw=data)

    # -- internos -------------------------------------------------------------

    @staticmethod
    def _extract_text(data: dict[str, Any]) -> str:
        choices = data.get("choices") or []
        if not choices:
            raise LLMProviderError("Respuesta de DeepSeek sin 'choices'.")
        message = choices[0].get("message") or {}
        content = message.get("content") or ""
        if not content and message.get("reasoning_content"):
            # Modo thinking sin contenido final: no sirve para extracción estructurada.
            raise LLMProviderError(
                "DeepSeek devolvió solo 'reasoning_content' sin contenido final. "
                "El modo thinking debe estar desactivado para tareas de extracción."
            )
        return content.strip()

    @staticmethod
    def _parse_usage(data: dict[str, Any], model: str, latency_ms: int) -> UsageRecord:
        raw_usage = data.get("usage") or {}
        input_tokens, cached_tokens = DeepSeekCachePolicy.extract_usage(raw_usage)
        output_tokens = int(raw_usage.get("completion_tokens") or 0)

        return UsageRecord(
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            count_method="provider",
            is_estimate=False,
            latency_ms=latency_ms,
            outcome="success",
        )


def _get_deepseek_key() -> str:

    ai_settings = getattr(settings, "AI_ENGINE_SETTINGS", {})
    return ai_settings.get("DEEPSEEK_API_KEY") or getattr(settings, "DEEPSEEK_API_KEY", "") or ""


__all__ = [
    "DEEPSEEK_BASE_URL",
    "DEEPSEEK_CHAT_ENDPOINT",
    "DeepSeekClient",
    "LLMProviderError",
    "LLMResponse",
]
