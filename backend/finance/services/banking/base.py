"""
finance/services/banking/base.py
--------------------------------
Contrato canónico Open Banking (Sprint 1 · Fase 1.3 · [S1-F3-01]).

Convención contable inquebrantable (SEC-01) para todo proveedor:
    * ``amount < 0``  → Gasto / Cargo   (sale dinero).
    * ``amount > 0``  → Ingreso / Abono (entra dinero).
Los importes son siempre ``Decimal``; ``float`` está prohibido.
"""

from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from django.db import transaction

from finance.models import BankConnection, BankTransaction

if TYPE_CHECKING:
    from users.models import Restaurant

logger = logging.getLogger(__name__)

MAX_NAME_LENGTH = 255


# ---------------------------------------------------------------------------
# Excepciones
# ---------------------------------------------------------------------------


class BankingError(Exception):
    """Error base de la capa Open Banking."""


class BankingConfigurationError(BankingError):
    """Faltan credenciales/ajustes del proveedor (fail-closed, nunca se silencia)."""


class BankingProviderError(BankingError):
    """El proveedor devolvió un error o fue inalcanzable."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class BankSyncRateLimitError(BankingError):
    """Se alcanzó el límite PSD2 de sincronizaciones en background (SEC-04)."""


class UnsupportedProviderError(BankingError, ValueError):
    """Proveedor inexistente o que no es un adapter online (p. ej. NORMA43)."""


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InstitutionDTO:
    id: str
    name: str
    country: str = "ES"
    logo_url: str = ""
    bic: str = ""


@dataclass(frozen=True)
class LinkSessionDTO:
    provider: str
    link: str = ""
    reference: str = ""
    connection_id: int | None = None
    link_token: str = ""


@dataclass(frozen=True)
class SyncResultDTO:
    added: int = 0
    modified: int = 0
    removed: int = 0
    skipped: int = 0
    aborted: bool = False


@dataclass(frozen=True)
class NormalizedTransactionDTO:
    """Movimiento normalizado. SEC-01: ``amount<0`` gasto, ``amount>0`` ingreso."""

    external_id: str
    booking_date: datetime.date
    amount: Decimal
    currency: str = "EUR"
    description: str = ""
    raw_remittance_info: str = ""
    merchant_name: str | None = None
    tags: tuple[str, ...] = ()
    source_hash: str = ""

    def __post_init__(self) -> None:
        if isinstance(self.amount, bool) or not isinstance(self.amount, Decimal):
            raise TypeError("NormalizedTransactionDTO.amount debe ser Decimal (float prohibido).")
        if not self.amount.is_finite():
            raise ValueError("NormalizedTransactionDTO.amount debe ser finito.")
        if not self.external_id:
            raise ValueError("NormalizedTransactionDTO.external_id es obligatorio.")

    @property
    def is_expense(self) -> bool:
        return self.amount < 0

    @property
    def is_income(self) -> bool:
        return self.amount > 0


# ---------------------------------------------------------------------------
# Protocolo
# ---------------------------------------------------------------------------


@runtime_checkable
class BankProviderAdapter(Protocol):
    def list_institutions(self, country: str = "ES") -> list[InstitutionDTO]: ...

    def create_link_session(
        self, restaurant: Restaurant, institution_id: str | None, redirect_url: str
    ) -> LinkSessionDTO: ...

    def complete_link_session(
        self, connection: BankConnection, payload: dict[str, Any]
    ) -> BankConnection: ...

    def sync_transactions(
        self, connection: BankConnection, psu_ip: str | None = None
    ) -> SyncResultDTO: ...

    def revoke_connection(self, connection: BankConnection) -> bool: ...


# ---------------------------------------------------------------------------
# Persistencia compartida (idempotente, acotada por conexión)
# ---------------------------------------------------------------------------


def persist_normalized_transactions(
    connection: BankConnection,
    transactions: list[NormalizedTransactionDTO],
    *,
    update_existing: bool,
) -> tuple[int, int]:
    """
    Guarda movimientos de forma idempotente respetando
    ``UniqueConstraint(connection, plaid_transaction_id)``.

    Nunca toca ``is_removed`` ni ``invoice_match`` de filas existentes.
    Devuelve ``(creados, existentes)``.
    """
    created_count = 0
    existing_count = 0
    with transaction.atomic():
        for dto in transactions:
            defaults: dict[str, Any] = {
                "date": dto.booking_date,
                "amount": dto.amount,
                "currency": dto.currency,
                "name": (dto.description or dto.merchant_name or "Movimiento")[:MAX_NAME_LENGTH],
                "raw_remittance_info": dto.raw_remittance_info,
                "merchant_name": (dto.merchant_name or "")[:MAX_NAME_LENGTH] or None,
                "category": list(dto.tags) or None,
                "pending": False,
                "source_hash": dto.source_hash,
            }
            if update_existing:
                _, created = BankTransaction.objects.update_or_create(
                    connection=connection,
                    plaid_transaction_id=dto.external_id,
                    defaults=defaults,
                )
            else:
                _, created = BankTransaction.objects.get_or_create(
                    connection=connection,
                    plaid_transaction_id=dto.external_id,
                    defaults=defaults,
                )
            if created:
                created_count += 1
            else:
                existing_count += 1
    return created_count, existing_count
