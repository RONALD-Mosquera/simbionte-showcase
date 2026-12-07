"""
ai_core/services/prompt_builder.py
-----------------------------------
Construcción del prompt con **orden contractual de prefijos**.

POR QUÉ EL ORDEN ES UN CONTRATO Y NO UN DETALLE
-----------------------------------------------
La caché de DeepSeek es automática y se activa por **coincidencia de prefijo desde
el token 0**. La caché explícita de Gemini requiere enviar el mismo bloque inicial.

   "only requests with identical prefixes (starting from the 0th token) will be
    considered duplicates. Partial matches in the middle of the input will not
    trigger a cache hit."
   — https://api-docs.deepseek.com/news/news0802/

El plan original del Ticket 2.1 construía la clave de caché como
``sha256(f"{restaurant_id}_{rules_version}")``, anteponiendo el tenant al bloque
estático. Consecuencia: **dos restaurantes con las mismas reglas no compartirían
un solo token de caché**. Este módulo invierte el orden y lo hace explícito:

    ┌─────────────────────────────────────────────────────────┐
    │ [1] BLOQUE ESTÁTICO   reglas Anti-HERMES                │  ← idéntico para TODOS los tenants
    ├─────────────────────────────────────────────────────────┤
    │ [2] PERFIL DEL LOCAL  nombre, CIF, objetivos de margen  │  ← estable por tenant
    ├─────────────────────────────────────────────────────────┤
    │ [3] CONTEXTO DINÁMICO facturas, POS, OCR                │  ← cambia en cada llamada
    ├─────────────────────────────────────────────────────────┤
    │ [4] PETICIÓN DEL USUARIO                                │
    └─────────────────────────────────────────────────────────┘

Regla de oro: **ningún dato volátil puede aparecer antes del bloque [3]**. Un
timestamp, un contador o un ID de petición en el bloque [1] destruye la caché
de todos los tenants a la vez.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from typing import Any

from .token_budget import ContextSection

# ---------------------------------------------------------------------------
# Delimitadores XML (estándar de facto para reducir alucinaciones)
# ---------------------------------------------------------------------------

TAG_STATIC_RULES = "manual_anti_hermes"
TAG_TENANT_PROFILE = "restaurant_profile"
TAG_INVOICES = "relevant_invoices"
TAG_POS_SALES = "relevant_pos_sales"
TAG_HISTORICAL_BASELINE = "historical_baseline_3m"
TAG_MARGIN_TARGETS = "margin_targets"
TAG_KPI_SUMMARY = "kpi_summary"
TAG_STAFF_SCHEDULE = "staff_schedule"
TAG_FISCAL_SHIELD = "fiscal_shield"
TAG_BANK_CASHFLOW = "bank_cashflow"
TAG_INVENTORY_RECIPES = "inventory_and_recipes"
TAG_ALERTS_QUOTA = "alerts_and_quota"

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CONTROL_HEADER_RE = re.compile(
    r"\[\s*(DIAGN[ÓO]STICO(?:\s+T[ÁA]CTICO)?|RIESGO(?:\s+OPERATIVO[^\]]*)?|DIRECTIVA(?:\s+INMEDIATA)?)\s*\]",
    re.IGNORECASE,
)
_REF_INJECTION_RE = re.compile(r"\[\s*REF\s*:", re.IGNORECASE)
_INJECTION_PHRASE_RE = re.compile(
    r"(?:"
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?"
    r"|disregard\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?"
    r"|ignora\s+(?:todas?\s+)?(?:las\s+)?instrucciones\s+(?:anteriores|previas)"
    r"|olvida\s+(?:tus|todas?\s+las)\s+instrucciones"
    r"|you\s+are\s+now\s+"
    r"|nuevo\s+rol\s+de\s+sistema"
    r")",
    re.IGNORECASE,
)
_ROLE_PREFIX_RE = re.compile(r"(^|\s)(system|assistant|developer)\s*:", re.IGNORECASE | re.MULTILINE)
_PERSONAL_NIF_NIE_RE = re.compile(r"^(?:[0-9]{8}[A-Za-z]|[XYZxyz][0-9]{7}[A-Za-z])$")


def sanitize_untrusted_for_prompt(value: Any, max_length: int = 500) -> str:
    """Sanitiza texto no confiable (OCR, TPV, Banco, turnos, historial) antes de
    inyectarlo en los bloques XML dinámicos del prompt.

    Defensa contra Indirect Prompt Injection:
      - Escapa ``<`` (``&lt;``) y ``>`` (``&gt;``) para impedir cierre/apertura de XML.
      - Neutraliza cabeceras de control clínicas y etiquetas ``[REF:`` falsificadas.
      - Neutraliza frases clásicas de secuestro de instrucciones y prefijos de rol.
    """
    if value is None:
        return ""
    text = str(value)
    text = _CONTROL_CHAR_RE.sub("", text)
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    text = _CONTROL_HEADER_RE.sub(lambda m: f"({m.group(1).upper()})", text)
    text = _REF_INJECTION_RE.sub("(REF_BLOQUEADA:", text)
    text = _INJECTION_PHRASE_RE.sub("[INYECCION_BLOQUEADA]", text)
    text = _ROLE_PREFIX_RE.sub(r"\1[\2_bloqueado]:", text)
    text = " ".join(text.split())
    if max_length > 0 and len(text) > max_length:
        text = text[:max_length].rstrip()
    return text


def wrap_xml(tag: str, content: str) -> str:
    """Envuelve ``content`` en delimitadores XML con sangrado legible."""
    if not content or not content.strip():
        return f"<{tag}></{tag}>"
    return f"<{tag}>\n{content.strip()}\n</{tag}>"


# ---------------------------------------------------------------------------
# Perfil del tenant
# ---------------------------------------------------------------------------

@dataclass
class TenantProfile:
    """Datos estables de un restaurante que forman el bloque [2].

    Nada aquí debe cambiar entre dos llamadas consecutivas del mismo local, o la
    caché de nivel tenant se invalida en cada petición.
    """

    restaurant_id: int
    name: str
    tax_id: str = ""
    city: str = ""
    is_pro: bool = False

    # Objetivos declarados por el local. Tienen prioridad sobre los estándares
    # de sector del bloque estático.
    food_cost_target_min: float | None = None
    food_cost_target_max: float | None = None
    labor_cost_target_min: float | None = None
    labor_cost_target_max: float | None = None

    def to_block(self) -> str:
        """Serializa el perfil de forma **determinista** (clave para la caché)."""
        safe_name = sanitize_untrusted_for_prompt(self.name, max_length=255)
        raw_tax = (self.tax_id or "").strip()
        if raw_tax and _PERSONAL_NIF_NIE_RE.fullmatch(raw_tax):
            safe_tax = "[NIF_PERSONAL_REDACTED]"
        else:
            safe_tax = sanitize_untrusted_for_prompt(raw_tax, max_length=50) if raw_tax else "no declarado"
        safe_city = sanitize_untrusted_for_prompt(self.city, max_length=100) if self.city else ""
        lines = [
            f"Nombre del local: {safe_name}",
            f"CIF/NIF: {safe_tax}",
        ]
        if safe_city:
            lines.append(f"Ciudad: {safe_city}")
        lines.append(f"Plan: {'PRO' if self.is_pro else 'FREE'}")

        targets = self._targets_block()
        if targets:
            lines.append("")
            lines.append(targets)

        return "\n".join(lines)

    def _targets_block(self) -> str:
        rows: list[str] = []
        if self.food_cost_target_min is not None and self.food_cost_target_max is not None:
            rows.append(
                f"- Food cost objetivo: {self.food_cost_target_min:.1f} % – "
                f"{self.food_cost_target_max:.1f} %"
            )
        if self.labor_cost_target_min is not None and self.labor_cost_target_max is not None:
            rows.append(
                f"- Labor cost objetivo: {self.labor_cost_target_min:.1f} % – "
                f"{self.labor_cost_target_max:.1f} %"
            )
        if not rows:
            return ""
        return wrap_xml(TAG_MARGIN_TARGETS, "\n".join(rows))


# ---------------------------------------------------------------------------
# Constructor
# ---------------------------------------------------------------------------

@dataclass
class BuiltPrompt:
    """Prompt compuesto, con sus partes separadas para inspección y test."""

    static_prefix: str
    tenant_prefix: str
    dynamic_block: str

    @property
    def cacheable_prefix(self) -> str:
        """Prefijo compartido entre **todos** los tenants. Es lo que cachea DeepSeek
        de forma gratuita y lo que se registra como ``CachedContent`` en Gemini."""
        return self.static_prefix

    @property
    def cacheable_prefix_with_tenant(self) -> str:
        """Prefijo estable por tenant (bloque estático + perfil del local)."""
        return f"{self.static_prefix}\n\n{self.tenant_prefix}" if self.tenant_prefix else self.static_prefix

    @property
    def full_context(self) -> str:
        """Contexto completo (prefijo cacheable + dinámico), para inyectar en el prompt."""
        parts = [self.cacheable_prefix_with_tenant]
        if self.dynamic_block:
            parts.append(self.dynamic_block)
        return "\n\n".join(p for p in parts if p)

    def fingerprint(self) -> str:
        """Hash del prefijo cacheable. Sirve para **verificar estabilidad de caché**:
        dos llamadas del mismo tenant con distinto payload dinámico deben devolver
        el mismo fingerprint."""
        return sha256(self.cacheable_prefix_with_tenant.encode("utf-8")).hexdigest()


class PromptBuilder:
    """Compone el prompt respetando el orden contractual de prefijos."""

    def __init__(self, static_rules: str) -> None:
        if not static_rules or not static_rules.strip():
            raise ValueError(
                "El bloque estático de reglas no puede estar vacío: es el prefijo "
                "compartido que habilita la caché y el escudo Anti-HERMES."
            )
        self.static_rules = static_rules

    def build(
        self,
        profile: TenantProfile,
        dynamic_sections: list[ContextSection] | None = None,
    ) -> BuiltPrompt:
        """Compone el prompt con el orden estático → tenant → dinámico."""
        static_prefix = wrap_xml(TAG_STATIC_RULES, self.static_rules)
        tenant_prefix = wrap_xml(TAG_TENANT_PROFILE, profile.to_block())

        rendered_dynamic = [
            s.content for s in (dynamic_sections or []) if s.content and s.content.strip()
        ]
        dynamic_block = "\n\n".join(rendered_dynamic)

        return BuiltPrompt(
            static_prefix=static_prefix,
            tenant_prefix=tenant_prefix,
            dynamic_block=dynamic_block,
        )

    def build_sections(
        self,
        profile: TenantProfile,
        dynamic_sections: list[ContextSection] | None = None,
    ) -> list[ContextSection]:
        """Devuelve el contexto como secciones tipadas para el ``TokenBudgetManager``.

        Los bloques estático y de tenant se marcan como no recortables; el dinámico
        conserva la prioridad de descarte de cada sección.
        """
        static_prefix = wrap_xml(TAG_STATIC_RULES, self.static_rules)
        tenant_prefix = wrap_xml(TAG_TENANT_PROFILE, profile.to_block())

        sections = [
            ContextSection(name="static_rules", content=static_prefix, kind="static", priority=0),
            ContextSection(name="tenant_profile", content=tenant_prefix, kind="tenant", priority=0),
        ]
        sections.extend(dynamic_sections or [])
        return sections


def decimal_to_str(value: Decimal | float | None) -> str:
    """Formatea importes de forma estable para el bloque dinámico."""
    if value is None:
        return "s/d"
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return f"{value:.2f}"


__all__ = [
    "BuiltPrompt",
    "PromptBuilder",
    "TAG_ALERTS_QUOTA",
    "TAG_BANK_CASHFLOW",
    "TAG_FISCAL_SHIELD",
    "TAG_HISTORICAL_BASELINE",
    "TAG_INVENTORY_RECIPES",
    "TAG_INVOICES",
    "TAG_KPI_SUMMARY",
    "TAG_MARGIN_TARGETS",
    "TAG_POS_SALES",
    "TAG_STAFF_SCHEDULE",
    "TAG_STATIC_RULES",
    "TAG_TENANT_PROFILE",
    "TenantProfile",
    "decimal_to_str",
    "sanitize_untrusted_for_prompt",
    "wrap_xml",
]
