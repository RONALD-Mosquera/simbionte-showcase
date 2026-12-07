"""
finance/services/banking/normalizer_es.py
-----------------------------------------
Normalizador bancario español ISO 20022 / Redsys / AEAT ([S1-F3-02]).

Unifica los campos de texto libre que cada banco rellena de forma distinta
(CaixaBank, BBVA, Sabadell, Ruralvía…), limpia prefijos ruidosos, clasifica
conceptos fiscales y detecta liquidaciones de datáfono para no duplicar
ingresos frente a ``POSSaleRecord``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

POS_SETTLEMENT_TAGS: tuple[str, ...] = ("POS_SETTLEMENT", "REDSYS")

_NOISY_PREFIX = re.compile(
    r"^\s*(?:RECIBO\s+SEPA\s+DE|ADEUDO\s+DE|COMPRA\s+TARJ\.?)(?![A-Z0-9])\s*[:\-]?\s*",
    re.IGNORECASE,
)
_POS_PATTERN = re.compile(
    r"\b(?:REDSYS|COMERCIA\s+GLOBAL\s+PAYMENTS|GETNET|LIQUIDACION\s+(?:DE\s+)?TPV)\b"
)
_AEAT_PATTERN = re.compile(r"\b(?:AEAT|AGENCIA\s+TRIBUTARIA)\b")
_MODELO_PATTERN = re.compile(r"\bMOD(?:ELO|\.)?\s*(303|111|115|200)\b")
_TGSS_PATTERN = re.compile(r"\b(?:TGSS|TESORERIA\s+GENERAL\s+(?:DE\s+LA\s+)?SEGURIDAD\s+SOCIAL)\b")
_PAYROLL_PATTERN = re.compile(r"\bNOMINA\b")


@dataclass(frozen=True)
class NormalizationResult:
    description: str
    counterparty: str | None
    raw_remittance_info: str
    tags: tuple[str, ...]


def _strip_accents_upper(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).upper()


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _clean_prefix(text: str) -> str:
    cleaned = _collapse(text)
    while True:
        stripped = _NOISY_PREFIX.sub("", cleaned, count=1)
        if stripped == cleaned:
            return cleaned
        cleaned = stripped


def _as_text_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, Iterable):
        return [str(item) for item in value if item is not None]
    return [str(value)]


class SpanishBankTransactionNormalizer:
    """Normaliza texto bancario español y lo etiqueta (sin I/O ni estado)."""

    def normalize(self, raw: Mapping[str, Any], amount: Decimal) -> NormalizationResult:
        """Normaliza un movimiento con forma GoCardless/ISO 20022."""
        creditor = str(raw.get("creditorName") or "").strip()
        debtor = str(raw.get("debtorName") or "").strip()
        counterparty = (creditor or debtor) if amount < 0 else (debtor or creditor)
        remittance = [
            *_as_text_list(raw.get("remittanceInformationUnstructuredArray")),
            *_as_text_list(raw.get("remittanceInformationUnstructured")),
        ]
        return self.normalize_text(counterparty or None, remittance, amount)

    def normalize_text(
        self,
        counterparty: str | None,
        remittance_parts: Sequence[str],
        amount: Decimal,
    ) -> NormalizationResult:
        raw_parts = [_collapse(p) for p in remittance_parts if p and p.strip()]
        raw_remittance = " ".join(dict.fromkeys(raw_parts))

        clean_counterparty = _clean_prefix(counterparty) if counterparty else ""
        description_parts: list[str] = []
        seen: set[str] = set()
        for part in [clean_counterparty, *(_clean_prefix(p) for p in raw_parts)]:
            key = part.upper()
            if part and key not in seen:
                seen.add(key)
                description_parts.append(part)

        searchable = _strip_accents_upper(" ".join([counterparty or "", *raw_parts]))
        return NormalizationResult(
            description=" | ".join(description_parts),
            counterparty=clean_counterparty or None,
            raw_remittance_info=raw_remittance,
            tags=self._classify(searchable, amount),
        )

    @staticmethod
    def _classify(searchable: str, amount: Decimal) -> tuple[str, ...]:
        # Liquidación de datáfono: un abono; excluye comisiones (cargos) de Redsys.
        if amount > 0 and _POS_PATTERN.search(searchable):
            return POS_SETTLEMENT_TAGS

        tags: list[str] = []
        if _AEAT_PATTERN.search(searchable):
            tags.append("AEAT")
        model = _MODELO_PATTERN.search(searchable)
        if model:
            tags.append(f"MODELO_{model.group(1)}")
        if _TGSS_PATTERN.search(searchable):
            tags.append("TGSS")
        if _PAYROLL_PATTERN.search(searchable):
            tags.append("NOMINA")
        return tuple(tags)
