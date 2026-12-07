"""
finance/services/banking/plaid_adapter.py
-----------------------------------------
Adapter Plaid que encapsula ``plaid_service`` y cumple ``BankProviderAdapter`` ([S1-F3-04]).

Se conservan ``_normalize_plaid_amount_to_accounting`` (SEC-01: Plaid positivo = cargo → se invierte)
y el aislamiento por ``connection`` en ``plaid_service``.
"""

from __future__ import annotations

import logging
from typing import Any

from plaid.model.country_code import CountryCode
from plaid.model.item_public_token_exchange_request import (
    ItemPublicTokenExchangeRequest,
)
from plaid.model.item_remove_request import ItemRemoveRequest
from plaid.model.link_token_create_request import LinkTokenCreateRequest
from plaid.model.link_token_create_request_user import LinkTokenCreateRequestUser
from plaid.model.link_token_transactions import LinkTokenTransactions
from plaid.model.products import Products

from finance.models import BankConnection
from finance.services.plaid_service import (
    get_plaid_client,
    get_plaid_historical_days,
    sync_transactions_for_connection,
)
from utils.crypto import CryptoDecryptionError

from .base import BankingProviderError, InstitutionDTO, LinkSessionDTO, SyncResultDTO

logger = logging.getLogger(__name__)


class PlaidAdapter:
    provider = BankConnection.Provider.PLAID.value

    def list_institutions(self, country: str = "ES") -> list[InstitutionDTO]:
        # Plaid Link presenta su propio selector de entidades; no hay catálogo propio.
        return []

    def create_link_session(
        self, restaurant: Any, institution_id: str | None, redirect_url: str
    ) -> LinkSessionDTO:
        request = LinkTokenCreateRequest(
            products=[Products("transactions")],
            client_name="Simbionte",
            country_codes=[CountryCode("ES")],
            language="es",
            user=LinkTokenCreateRequestUser(client_user_id=str(restaurant.id)),
            transactions=LinkTokenTransactions(
                days_requested=get_plaid_historical_days(restaurant)
            ),
        )
        try:
            response = get_plaid_client().link_token_create(request)
        except Exception as exc:
            raise BankingProviderError("Plaid no pudo crear el Link Token.") from exc
        if isinstance(response, dict):
            link_token_val = response["link_token"]
        elif hasattr(response, "to_dict"):
            raw_dict = response.to_dict()
            link_token_val = raw_dict["link_token"] if isinstance(raw_dict, dict) and "link_token" in raw_dict else response["link_token"]
        else:
            link_token_val = response["link_token"]
        return LinkSessionDTO(
            provider=self.provider,
            link_token=str(link_token_val),
            reference=str(restaurant.id),
        )

    def exchange_public_token(self, public_token: str) -> tuple[str, str]:
        """Intercambia un `public_token` por `(access_token, item_id)` vía API Plaid."""
        if not public_token:
            raise BankingProviderError("public_token obligatorio.")
        try:
            response = get_plaid_client().item_public_token_exchange(
                ItemPublicTokenExchangeRequest(public_token=public_token)
            )
        except Exception as exc:
            raise BankingProviderError("Plaid no pudo intercambiar el public_token.") from exc
        return str(response["access_token"]), str(response["item_id"])

    @staticmethod
    def revoke_access_token(access_token: str, *, connection_id: int | None = None) -> None:
        """Revoca un `access_token` previo en Plaid (best-effort sin bloquear flujo local)."""
        try:
            get_plaid_client().item_remove(ItemRemoveRequest(access_token=access_token))
        except Exception as exc:  # noqa: BLE001 — El token previo puede haber caducado ya en Plaid
            logger.warning(
                "[Plaid Adapter] No se pudo revocar token previo en reconexión id=%s: %s",
                connection_id,
                exc,
            )

    def apply_linked_credentials(
        self,
        connection: BankConnection,
        *,
        access_token: str,
        item_id: str,
        institution_name: str = "",
    ) -> BankConnection:
        """Aplica credenciales en BD, reiniciando cursor/last_sync si cambia item o estado."""
        previous_item_id = connection.external_connection_id
        if connection.status != BankConnection.Status.LINKED or previous_item_id != item_id:
            connection.cursor = None
            connection.last_sync = None

        inst_name = (institution_name or "").strip()
        if inst_name:
            connection.institution_name = inst_name

        connection.provider = self.provider
        connection.access_token = access_token
        connection.external_connection_id = item_id
        connection.status = BankConnection.Status.LINKED
        connection.is_active = True
        connection.expires_at = None
        connection.save()
        return connection

    def complete_link_session(self, connection: BankConnection, payload: dict[str, Any]) -> BankConnection:
        public_token = payload.get("public_token") or payload.get("publicToken")
        if not public_token:
            raise BankingProviderError("public_token obligatorio.")

        new_access_token, new_item_id = self.exchange_public_token(str(public_token))

        try:
            previous_access_token = connection.access_token
        except CryptoDecryptionError:
            previous_access_token = None
        if previous_access_token and previous_access_token != new_access_token:
            self.revoke_access_token(previous_access_token, connection_id=connection.id)

        return self.apply_linked_credentials(
            connection,
            access_token=new_access_token,
            item_id=new_item_id,
            institution_name=str(payload.get("institution_name") or ""),
        )

    def sync_transactions(self, connection: BankConnection, psu_ip: str | None = None) -> SyncResultDTO:
        result = sync_transactions_for_connection(connection.id)
        if result.get("status") == "aborted":
            return SyncResultDTO(added=0, modified=0, removed=0, skipped=0, aborted=True)
        if result.get("status") != "success":
            raise BankingProviderError(str(result.get("message") or "Error de sincronización Plaid."))
        return SyncResultDTO(
            added=int(result.get("added", 0)),
            modified=int(result.get("modified", 0)),
            removed=int(result.get("removed", 0)),
            skipped=int(result.get("skipped", 0)),
        )

    def revoke_connection(self, connection: BankConnection) -> bool:
        remote_ok = False
        try:
            access_token = connection.access_token
        except CryptoDecryptionError:
            logger.warning(
                "[Plaid Adapter] Token indescifrable al revocar connection=%s; se omite la revocación remota.",
                connection.id,
            )
            access_token = None
        if access_token:
            try:
                get_plaid_client().item_remove(ItemRemoveRequest(access_token=access_token))
                remote_ok = True
            except Exception as exc:  # noqa: BLE001 — Plaid puede haber invalidado ya el token
                logger.error("[Plaid Adapter] Error revocando token remoto: %s", exc)
        connection.status = BankConnection.Status.DISCONNECTED
        connection.is_active = False
        connection.encrypted_access_token = None
        connection.cursor = None
        connection.save(update_fields=["status", "is_active", "encrypted_access_token", "cursor"])
        return remote_ok
