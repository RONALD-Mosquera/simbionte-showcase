"""
ai_core/services/grounding_verifier.py
--------------------------------------
Verificador determinista post-generación (``PostGenerationGroundingVerifier``).

Responsabilidades:
  1. Extraer con regex todas las etiquetas ``[REF: Tipo#ID]`` generadas por el LLM.
  2. Validar que cada ``(Tipo, ID)`` exista en ``allowed_refs`` recuperado por
     ``CFOToolRegistry`` en ese mismo turno para ese ``restaurant_id``.
  3. Neutralizar cualquier referencia inventada o ajena con
     ``[REF_NO_VERIFICADA_BLOQUEADA]``, activando ``grounding_violation=True``.
  4. Hidratar ``metadata`` para ``schedule_proposal`` (``shiftId``, ``employee``,
     ``original``, ``new``, ``saving``) exclusivamente desde los objetos reales
     devueltos por ``build_efficiency_overview(restaurant)`` (jamás IDs inventados
     ni fallbacks hardcodeados como ``4``).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from .cfo_tools import normalize_actor_role

_ENTITY_CANONICAL_MAP: dict[str, str] = {
    "invoice": "Invoice",
    "ticket": "Ticket",
    "shift": "Shift",
    "alert": "Alert",
    "banktx": "BankTx",
    "bank_tx": "BankTx",
    "recipe": "Recipe",
    "inventory": "Inventory",
    "waste": "Waste",
    "baseline": "Baseline",
}

_KNOWN_ENTITIES_RE = "|".join(sorted(_ENTITY_CANONICAL_MAP.keys(), key=len, reverse=True))
_TRAILING_PUNCT = ".,;:)?!"
_ANY_REF_RE = re.compile(
    rf"\[\s*REF\b(?::|\s|(?=\]))([^\]]*)\]"
    rf"|\[\s*((?:{_KNOWN_ENTITIES_RE})\s*#\s*[^\s\],;]+(?:[\s,;]+[A-Za-z0-9_]+\s*#\s*[^\s\],;]+)*)\s*\]"
    rf"|(?<!\[)\bREF(?:\s*:\s*|\s+)([A-Za-z0-9_]+\s*#\s*[^\s\],;]+(?:\s*,\s*[A-Za-z0-9_]+\s*#\s*[^\s\],;]+)*)",
    re.IGNORECASE,
)
_SINGLE_REF_RE = re.compile(r"([A-Za-z0-9_]+)\s*#\s*([^\s\],;]+)")

_SCHEDULE_INTENT_RE = re.compile(
    r"\b(?:"
    r"reajust\w*|ajust\w*|optimiz\w*|recort\w*|sobrecoste|sobredimension\w*|ahorr\w*|reorganiz\w*"
    r"|(?:reduc\w*|cambi\w*|modific\w*)\s+(?:\w+\s+){0,2}(?:turno|turnos|horario|horarios|cuadrante|plantilla|coste|costes|sobrecoste)"
    r")\b",
    re.IGNORECASE,
)


@dataclass
class VerificationResult:
    """Resultado de la verificación post-generación sobre la salida del LLM."""

    text: str
    data_references: list[dict[str, Any]] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    grounding_violation: bool = False
    blocked_refs: list[str] = field(default_factory=list)
    action_type: str | None = None
    requires_action: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


class PostGenerationGroundingVerifier:
    """Comprueba que todas las citas y propuestas horarias estén ancladas en BD."""

    BLOCKED_PLACEHOLDER = "[REF_NO_VERIFICADA_BLOQUEADA]"

    @classmethod
    def canonicalize_entity(cls, raw_entity: str) -> str:
        key = (raw_entity or "").strip().lower()
        return _ENTITY_CANONICAL_MAP.get(key, (raw_entity or "").strip())

    @classmethod
    def verify(
        cls,
        *,
        text: str,
        allowed_refs: set[tuple[str, str]],
        raw_shifts: list[dict[str, Any]] | None = None,
        user_query: str = "",
        actor_role: str | None = "STAFF",
        rehydrate_fn: Callable[[str], str] | None = None,
    ) -> VerificationResult:
        """Verifica citas ``[REF: Tipo#ID]`` e hidrata ``schedule_proposal`` real."""
        if not text:
            return VerificationResult(text="")

        normalized_allowed = {
            (cls.canonicalize_entity(ent), ref_id.strip())
            for ent, ref_id in (allowed_refs or set())
        }

        verified_refs: list[dict[str, Any]] = []
        seen_verified: set[tuple[str, str]] = set()
        blocked_refs: list[str] = []
        grounding_violation = False

        def _replace_match(match: re.Match[str]) -> str:
            nonlocal grounding_violation
            bracket_ref_inner = match.group(1)
            bracket_bare_inner = match.group(2)
            unbracketed_inner = match.group(3)
            is_bracketed = bracket_ref_inner is not None or bracket_bare_inner is not None
            inner = (
                bracket_ref_inner
                if bracket_ref_inner is not None
                else (bracket_bare_inner if bracket_bare_inner is not None else unbracketed_inner)
            )
            pairs = _SINGLE_REF_RE.findall(inner or "")
            if not pairs:
                grounding_violation = True
                blocked_refs.append((inner or "").strip())
                return cls.BLOCKED_PLACEHOLDER

            rendered_parts: list[str] = []
            for raw_ent, raw_id_val in pairs:
                raw_id = raw_id_val.strip()
                cleaned_id = raw_id.rstrip(_TRAILING_PUNCT)
                canonical_ent = cls.canonicalize_entity(raw_ent)
                if (canonical_ent, raw_id) in normalized_allowed:
                    resolved_id = raw_id
                    trailing = ""
                else:
                    resolved_id = cleaned_id
                    trailing = "" if is_bracketed else raw_id[len(cleaned_id) :]

                key = (canonical_ent, resolved_id)
                if resolved_id and key in normalized_allowed:
                    if key not in seen_verified:
                        seen_verified.add(key)
                        verified_refs.append(
                            {
                                "entity": canonical_ent,
                                "id": resolved_id,
                                "ref": f"{canonical_ent}#{resolved_id}",
                            }
                        )
                    rendered_parts.append(f"[REF: {canonical_ent}#{resolved_id}]{trailing}")
                else:
                    grounding_violation = True
                    blocked_id = resolved_id or raw_id
                    blocked_refs.append(f"{canonical_ent}#{blocked_id}")
                    rendered_parts.append(f"{cls.BLOCKED_PLACEHOLDER}{trailing}")

            return ", ".join(rendered_parts)

        verified_text = _ANY_REF_RE.sub(_replace_match, text)
        if rehydrate_fn is not None:
            verified_text = rehydrate_fn(verified_text)

        action_type, requires_action, metadata = cls._hydrate_schedule_proposal(
            verified_text=verified_text,
            user_query=user_query,
            verified_refs=verified_refs,
            blocked_refs=blocked_refs,
            raw_shifts=raw_shifts or [],
            actor_role=actor_role,
        )

        return VerificationResult(
            text=verified_text,
            data_references=verified_refs,
            citations=list(verified_refs),
            grounding_violation=grounding_violation,
            blocked_refs=blocked_refs,
            action_type=action_type,
            requires_action=requires_action,
            metadata=metadata,
        )

    @classmethod
    def _hydrate_schedule_proposal(
        cls,
        *,
        verified_text: str,
        user_query: str,
        verified_refs: list[dict[str, Any]],
        blocked_refs: list[str] | None = None,
        raw_shifts: list[dict[str, Any]],
        actor_role: str | None = "STAFF",
    ) -> tuple[str | None, bool, dict[str, Any]]:
        role_norm = normalize_actor_role(actor_role)
        if role_norm not in {"OWNER", "ADMIN_SIMBIONTE"}:
            return None, False, {}
        if not raw_shifts:
            return None, False, {}

        shifts_by_id: dict[str, dict[str, Any]] = {
            str(s["id"]): s for s in raw_shifts if s.get("id") is not None
        }

        cited_shift_ids = [
            ref["id"] for ref in verified_refs if ref["entity"] == "Shift" and ref["id"] in shifts_by_id
        ]
        has_blocked_shift_ref = any(
            ref.startswith("Shift#") for ref in (blocked_refs or [])
        )
        if not cited_shift_ids and has_blocked_shift_ref:
            return None, False, {}

        selected_shift: dict[str, Any] | None = None
        if cited_shift_ids:
            # Priorizar el turno citado que además tenga optimización de ahorro.
            for sid in cited_shift_ids:
                candidate = shifts_by_id[sid]
                if candidate.get("status") == "optimized" or float(candidate.get("saving_eur") or 0) > 0:
                    selected_shift = candidate
                    break
            if selected_shift is None:
                selected_shift = shifts_by_id[cited_shift_ids[0]]
        else:
            wants_schedule = bool(
                _SCHEDULE_INTENT_RE.search(user_query or "")
                or _SCHEDULE_INTENT_RE.search(verified_text or "")
            )
            if wants_schedule:
                optimized = [
                    s
                    for s in raw_shifts
                    if s.get("status") == "optimized" or float(s.get("saving_eur") or 0) > 0
                ]
                if optimized:
                    # Si el texto menciona algún staff_label concreto, priorizarlo.
                    lowered_text = verified_text.lower()
                    matched_by_name = [
                        s
                        for s in optimized
                        if str(s.get("staff_label", "")).strip().lower() in lowered_text
                    ]
                    pool = matched_by_name or optimized
                    selected_shift = max(pool, key=lambda s: float(s.get("saving_eur") or 0))

        if selected_shift is None:
            return None, False, {}

        is_optimized = (
            selected_shift.get("status") == "optimized"
            or float(selected_shift.get("saving_eur") or 0) > 0
        )
        if not is_optimized and not cited_shift_ids:
            return None, False, {}

        saving_dec = Decimal(str(selected_shift.get("saving_eur") or "0.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        original_label = str(
            selected_shift.get("original_hours_label")
            or f"{selected_shift.get('start_time', '')} - {selected_shift.get('end_time', '')}"
        )
        new_label = str(
            selected_shift.get("optimized_hours_label")
            or f"{selected_shift.get('optimized_start', '')} - {selected_shift.get('optimized_end', '')}"
        )
        employee_display = str(selected_shift.get("staff_label") or "Empleado")

        metadata: dict[str, Any] = {
            "shiftId": int(selected_shift["id"]),
            "employee": employee_display,
            "original": original_label,
            "new": new_label,
            "saving": f"{saving_dec}€",
        }
        return "schedule_proposal", True, metadata


__all__ = [
    "PostGenerationGroundingVerifier",
    "VerificationResult",
]
