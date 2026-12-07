"""
finance/services/banking/gocardless_adapter.py
----------------------------------------------
Adapter GoCardless Bank Account Data v2 (PSD2 España) — [S1-F3-03].

* SEC-03: ``oauth_reference`` aleatorio (anti-CSRF/IDOR) generado al crear la Requisition.
* SEC-04: guardia PSD2 Art. 36(5)(b) RTS — máx. 4 sincronizaciones no atendidas (``psu_ip is None``)
  por día; con usuario en sesión se envía ``Psu-Ip-Address`` y no se cuenta.
* Kill-Switch (reembolsos/GDPR): ``revoke_connection`` borra la Requisition y desactiva localmente
  siempre, incluso si GoCardless falla.
"""

from __future__ import annotations

import datetime
import hashlib
import ipaddress
import logging
import re
import secrets
from decimal import Decimal, InvalidOperation
from typing import Any

import requests
from django.conf import settings
from django.core.cache import caches
from django.db import transaction
from django.utils import timezone

from finance.models import BankConnection

from .base import (
    BankingConfigurationError,
    BankingProviderError,
    BankSyncRateLimitError,
    InstitutionDTO,
    LinkSessionDTO,
    NormalizedTransactionDTO,
    SyncResultDTO,
    persist_normalized_transactions,
)
from .normalizer_es import SpanishBankTransactionNormalizer

logger = logging.getLogger(__name__)

API_BASE_URL = "https://bankaccountdata.gocardless.com/api/v2"
TOKEN_CACHE_KEY = "banking:gocardless:access_token"
TOKEN_SAFETY_MARGIN_SECONDS = 120
REQUEST_TIMEOUT_SECONDS = 20
MAX_BACKGROUND_SYNCS_PER_DAY = 4
CONSENT_DAYS = 180
TRIAL_HISTORICAL_DAYS = 30
RESYNC_OVERLAP_DAYS = 3
_CACHE_ALIASES = ("redis", "default")
_INSTITUTION_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def _is_trial_restaurant(restaurant: Any) -> bool:
    """Determina si el restaurante opera en estado de trial (ON_TRIAL)."""
    from users.models import CustomUser

    owner = getattr(restaurant, "owner", None)
    return bool(
        owner is not None
        and getattr(owner, "role", None) != CustomUser.Role.ADMIN_SIMBIONTE
        and getattr(owner, "subscription_status", None) == CustomUser.SubscriptionStatus.ON_TRIAL
    )


class GoCardlessAdapter:
    provider = BankConnection.Provider.GOCARDLESS.value

    def __init__(self, normalizer: SpanishBankTransactionNormalizer | None = None) -> None:
        self._normalizer = normalizer or SpanishBankTransactionNormalizer()

    # ------------------------------------------------------------------ auth/cache

    @staticmethod
    def _cache_aliases() -> list[str]:
        return [alias for alias in _CACHE_ALIASES if alias in settings.CACHES]

    def _cache_get_token(self) -> str | None:
        for alias in self._cache_aliases():
            try:
                token = caches[alias].get(TOKEN_CACHE_KEY)
            except Exception:  # Redis caído → siguiente caché  # noqa: BLE001
                logger.warning("[GoCardless] Caché '%s' no disponible al leer el JWT.", alias)
                continue
            if isinstance(token, str) and token:
                return token
        return None

    def _cache_set_token(self, token: str, ttl: int) -> None:
        for alias in self._cache_aliases():
            try:
                caches[alias].set(TOKEN_CACHE_KEY, token, ttl)
                return
            except Exception:  # noqa: BLE001
                logger.warning("[GoCardless] Caché '%s' no disponible al guardar el JWT.", alias)

    def _cache_delete_token(self) -> None:
        for alias in self._cache_aliases():
            try:
                caches[alias].delete(TOKEN_CACHE_KEY)
            except Exception:  # noqa: BLE001
                logger.warning("[GoCardless] Caché '%s' no disponible al invalidar el JWT.", alias)

    def _get_access_token(self) -> str:
        cached = self._cache_get_token()
        if cached:
            return cached
        secret_id = str(getattr(settings, "GOCARDLESS_SECRET_ID", "") or "")
        secret_key = str(getattr(settings, "GOCARDLESS_SECRET_KEY", "") or "")
        if not secret_id or not secret_key:
            raise BankingConfigurationError("GOCARDLESS_SECRET_ID/GOCARDLESS_SECRET_KEY no configuradas.")
        payload = self._send(
            "POST",
            "/token/new/",
            json_body={"secret_id": secret_id, "secret_key": secret_key},
            authenticated=False,
        )
        token = payload.get("access") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise BankingProviderError("GoCardless no devolvió un token de acceso.")
        expires_in = payload.get("access_expires", 0)
        ttl = int(expires_in) - TOKEN_SAFETY_MARGIN_SECONDS if isinstance(expires_in, int | str) else 0
        if ttl > 0:
            self._cache_set_token(token, ttl)
        return token

    # ------------------------------------------------------------------ HTTP

    def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        authenticated: bool = True,
        _retry_auth: bool = True,
    ) -> Any:
        headers: dict[str, str] = {"Accept": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {self._get_access_token()}"
        if extra_headers:
            headers.update(extra_headers)
        try:
            response = requests.request(
                method,
                f"{API_BASE_URL}{path}",
                params=params,
                json=json_body,
                headers=headers,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        except requests.RequestException as exc:
            raise BankingProviderError(f"GoCardless inalcanzable: {type(exc).__name__}") from exc

        if response.status_code == 401 and authenticated and _retry_auth:
            self._cache_delete_token()
            return self._send(
                method,
                path,
                params=params,
                json_body=json_body,
                extra_headers=extra_headers,
                authenticated=True,
                _retry_auth=False,
            )
        if response.status_code >= 400:
            raise BankingProviderError(
                f"GoCardless respondió HTTP {response.status_code} en {method} {path.split('?')[0]}",
                status_code=response.status_code,
            )
        try:
            return response.json()
        except ValueError:
            return {}

    # ------------------------------------------------------------------ contrato

    def list_institutions(self, country: str = "ES") -> list[InstitutionDTO]:
        payload = self._send("GET", "/institutions/", params={"country": country.upper()})
        items = payload if isinstance(payload, list) else []
        return [
            InstitutionDTO(
                id=str(item["id"]),
                name=str(item.get("name", item["id"])),
                country=country.upper(),
                logo_url=str(item.get("logo") or ""),
                bic=str(item.get("bic") or ""),
            )
            for item in items
            if isinstance(item, dict) and item.get("id")
        ]

    def create_link_session(
        self, restaurant: Any, institution_id: str | None, redirect_url: str
    ) -> LinkSessionDTO:
        if not institution_id or not _INSTITUTION_ID_RE.fullmatch(institution_id):
            raise BankingProviderError("GoCardless requiere un institution_id válido.")
        max_historical_days = (
            TRIAL_HISTORICAL_DAYS if _is_trial_restaurant(restaurant) else CONSENT_DAYS
        )
        agreement = self._send(
            "POST",
            "/agreements/enduser/",
            json_body={
                "institution_id": institution_id,
                "max_historical_days": max_historical_days,
                "access_valid_for_days": CONSENT_DAYS,
                "access_scope": ["balances", "details", "transactions"],
            },
        )
        agreement_id = str(agreement.get("id") or "")
        if not agreement_id:
            raise BankingProviderError("GoCardless no devolvió el EndUserAgreement.")

        oauth_reference = secrets.token_urlsafe(32)
        requisition = self._send(
            "POST",
            "/requisitions/",
            json_body={
                "redirect": redirect_url,
                "institution_id": institution_id,
                "reference": oauth_reference,
                "agreement": agreement_id,
                "user_language": "ES",
            },
        )
        requisition_id = str(requisition.get("id") or "")
        link = str(requisition.get("link") or "")
        if not requisition_id or not link:
            raise BankingProviderError("GoCardless no devolvió la Requisition.")

        connection = BankConnection.objects.create(
            restaurant=restaurant,
            provider=self.provider,
            institution_id=institution_id,
            institution_name=self._institution_name(institution_id),
            external_connection_id=requisition_id,
            agreement_id=agreement_id,
            oauth_reference=oauth_reference,
            status=BankConnection.Status.PENDING,
            is_active=False,
            expires_at=timezone.now() + datetime.timedelta(days=CONSENT_DAYS),
        )
        return LinkSessionDTO(
            provider=self.provider,
            link=link,
            reference=oauth_reference,
            connection_id=connection.id,
        )

    def _institution_name(self, institution_id: str) -> str:
        try:
            payload = self._send("GET", f"/institutions/{institution_id}/")
        except BankingProviderError:
            return institution_id
        name = payload.get("name") if isinstance(payload, dict) else None
        return str(name) if name else institution_id

    def complete_link_session(self, connection: BankConnection, payload: dict[str, Any]) -> BankConnection:
        self._assert_provider(connection)
        requisition = self._send("GET", f"/requisitions/{connection.external_connection_id}/")
        if requisition.get("status") != "LN":
            raise BankingProviderError(
                f"La autorización bancaria no está completada (estado {requisition.get('status')!r})."
            )
        accounts = requisition.get("accounts") or []
        connection.account_ids = [str(a) for a in accounts]
        connection.status = BankConnection.Status.LINKED
        connection.is_active = True
        connection.oauth_reference = None  # un solo uso: anula repeticiones del callback
        connection.save(update_fields=["account_ids", "status", "is_active", "oauth_reference"])
        return connection

    # ------------------------------------------------------------------ sync

    def _reserve_background_slot(self, connection: BankConnection) -> None:
        with transaction.atomic():
            locked = BankConnection.objects.select_for_update().get(pk=connection.pk)
            today = timezone.localdate()
            if locked.daily_sync_date != today:
                locked.daily_sync_count = 0
                locked.daily_sync_date = today
            if locked.daily_sync_count >= MAX_BACKGROUND_SYNCS_PER_DAY:
                raise BankSyncRateLimitError(
                    f"Límite PSD2 de {MAX_BACKGROUND_SYNCS_PER_DAY} sincronizaciones en background/24h alcanzado."
                )
            locked.daily_sync_count += 1
            locked.save(update_fields=["daily_sync_count", "daily_sync_date"])
        connection.daily_sync_count = locked.daily_sync_count
        connection.daily_sync_date = locked.daily_sync_date

    def sync_transactions(
        self,
        connection: BankConnection,
        psu_ip: str | None = None,
        full_resync: bool = False,
    ) -> SyncResultDTO:
        self._assert_provider(connection)
        if not connection.is_active or connection.status != BankConnection.Status.LINKED or not connection.account_ids:
            raise BankingProviderError("La conexión GoCardless no está vinculada.")

        normalized_ip: str | None = None
        if psu_ip is not None:
            stripped_ip = psu_ip.strip()
            if stripped_ip:
                try:
                    normalized_ip = str(ipaddress.ip_address(stripped_ip))
                except ValueError as exc:
                    raise BankingProviderError("psu_ip inválido.") from exc

        if normalized_ip is None:
            self._reserve_background_slot(connection)

        headers = {"Psu-Ip-Address": normalized_ip} if normalized_ip else None
        is_trial = _is_trial_restaurant(connection.restaurant)
        today = timezone.localdate()
        trial_cutoff = today - datetime.timedelta(days=TRIAL_HISTORICAL_DAYS)

        params: dict[str, Any] = {}
        if is_trial:
            if connection.last_sync:
                resync_from = connection.last_sync.date() - datetime.timedelta(days=RESYNC_OVERLAP_DAYS)
                date_from = max(resync_from, trial_cutoff)
            else:
                date_from = trial_cutoff
            params["date_from"] = date_from.isoformat()
        elif full_resync:
            params["date_from"] = (today - datetime.timedelta(days=CONSENT_DAYS)).isoformat()
        elif connection.last_sync:
            params["date_from"] = (
                connection.last_sync.date() - datetime.timedelta(days=RESYNC_OVERLAP_DAYS)
            ).isoformat()

        dtos: list[NormalizedTransactionDTO] = []
        skipped = 0
        for account_id in connection.account_ids:
            payload = self._send(
                "GET",
                f"/accounts/{account_id}/transactions/",
                params=params or None,
                extra_headers=headers,
            )
            booked = (payload.get("transactions") or {}).get("booked") or []
            occurrences: dict[str, int] = {}
            for raw in booked:
                dto = self._to_dto(connection, account_id, raw, occurrences)
                if dto is None or (is_trial and dto.booking_date < trial_cutoff):
                    skipped += 1
                else:
                    dtos.append(dto)

        existing_ids = set(
            connection.transactions.filter(plaid_transaction_id__in=[d.external_id for d in dtos]).values_list(
                "plaid_transaction_id", flat=True
            )
        )
        created, _ = persist_normalized_transactions(connection, dtos, update_existing=True)
        modified = len(existing_ids)

        connection.last_sync = timezone.now()
        connection.save(update_fields=["last_sync"])
        return SyncResultDTO(added=created, modified=modified, skipped=skipped)

    def _to_dto(
        self,
        connection: BankConnection,
        account_id: str,
        raw: Any,
        occurrences: dict[str, int],
    ) -> NormalizedTransactionDTO | None:
        if not isinstance(raw, dict):
            return None
        try:
            amount = Decimal(str(raw["transactionAmount"]["amount"]))
            booking_date = datetime.date.fromisoformat(str(raw.get("bookingDate") or raw["valueDate"]))
        except (KeyError, TypeError, ValueError, InvalidOperation):
            logger.warning("[GoCardless] Movimiento inválido ignorado (connection=%s).", connection.id)
            return None
        if not amount.is_finite():
            return None

        # SEC-01: GoCardless ya entrega el importe con signo contable (negativo = cargo).
        normalized = self._normalizer.normalize(raw, amount)
        raw_id = str(raw.get("transactionId") or raw.get("internalTransactionId") or "")
        key = f"{account_id}|{booking_date.isoformat()}|{amount}|{normalized.raw_remittance_info}|{normalized.counterparty}"
        digest = hashlib.sha256(key.encode()).hexdigest()
        if raw_id:
            external_id = raw_id
        else:
            seq = occurrences.get(digest, 0)
            occurrences[digest] = seq + 1
            external_id = f"gc-{hashlib.sha256(f'{digest}|{seq}'.encode()).hexdigest()}"
        currency = str((raw.get("transactionAmount") or {}).get("currency") or "EUR")[:3]
        return NormalizedTransactionDTO(
            external_id=external_id,
            booking_date=booking_date,
            amount=amount,
            currency=currency,
            description=normalized.description,
            raw_remittance_info=normalized.raw_remittance_info,
            merchant_name=normalized.counterparty,
            tags=normalized.tags,
            source_hash=digest,
        )

    # ------------------------------------------------------------------ revoke

    def revoke_connection(self, connection: BankConnection) -> bool:
        """
        Kill-Switch: ``DELETE /requisitions/{id}/``. Devuelve ``True`` si el consentimiento
        quedó revocado en remoto (404 = ya inexistente). Localmente SIEMPRE se desactiva.
        """
        self._assert_provider(connection)
        remote_ok = True
        if connection.external_connection_id:
            try:
                self._send("DELETE", f"/requisitions/{connection.external_connection_id}/")
            except BankingProviderError as exc:
                remote_ok = exc.status_code == 404
                if not remote_ok:
                    logger.error("[GoCardless] Revocación remota fallida (connection=%s): %s", connection.id, exc)
            except BankingConfigurationError:
                remote_ok = False
                logger.error("[GoCardless] Revocación remota imposible: credenciales ausentes.")

        connection.status = BankConnection.Status.DISCONNECTED
        connection.is_active = False
        connection.oauth_reference = None
        connection.save(update_fields=["status", "is_active", "oauth_reference"])
        return remote_ok

    def _assert_provider(self, connection: BankConnection) -> None:
        if connection.provider != self.provider:
            raise BankingProviderError("La conexión no pertenece a GoCardless.")
