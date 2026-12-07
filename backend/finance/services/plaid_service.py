import datetime
import logging
import time
from decimal import Decimal, InvalidOperation
from typing import Any

import plaid
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from plaid.api import plaid_api
from plaid.model.transactions_sync_request import TransactionsSyncRequest

from finance.models import BankConnection, BankTransaction
from utils.helpers import parse_safe_date

logger = logging.getLogger(__name__)

TRIAL_HISTORICAL_DAYS = 30
ACTIVE_HISTORICAL_DAYS = 180


def is_trial_restaurant(restaurant: Any) -> bool:
    """Determina si el restaurante opera en estado de trial (ON_TRIAL). Fail-closed si falta restaurante."""
    if restaurant is None:
        return True
    from users.models import CustomUser

    owner = getattr(restaurant, "owner", None)
    return bool(
        owner is not None
        and getattr(owner, "role", None) != CustomUser.Role.ADMIN_SIMBIONTE
        and getattr(owner, "subscription_status", None) == CustomUser.SubscriptionStatus.ON_TRIAL
    )


def get_plaid_historical_days(restaurant: Any) -> int:
    """Ventana histórica permitida en Plaid Link según el estado del plan."""
    return TRIAL_HISTORICAL_DAYS if is_trial_restaurant(restaurant) else ACTIVE_HISTORICAL_DAYS


def _is_within_trial_window(raw_date: object, trial_cutoff: datetime.date) -> bool:
    parsed = parse_safe_date(raw_date)
    return parsed is not None and parsed >= trial_cutoff

def get_plaid_client() -> plaid_api.PlaidApi:
    """
    Factory function que retorna una instancia de PlaidApi configurada
    según las settings actuales del entorno.
    """
    plaid_env = getattr(settings, "PLAID_ENV", "sandbox")
    if plaid_env == "sandbox":
        host = plaid.Environment.Sandbox
    elif plaid_env == "development":
        host = getattr(plaid.Environment, "Development", plaid.Environment.Sandbox)
    elif plaid_env == "production":
        host = getattr(plaid.Environment, "Production", plaid.Environment.Sandbox)
    else:
        host = plaid.Environment.Sandbox

    configuration = plaid.Configuration(
        host=host,
        api_key={
            "clientId": getattr(settings, "PLAID_CLIENT_ID", ""),
            "secret": getattr(settings, "PLAID_SECRET", ""),
        },
    )
    api_client = plaid.ApiClient(configuration)
    return plaid_api.PlaidApi(api_client)



def sync_transactions_for_connection(connection_id: int | str):
    """
    Servicio de Sincronización oficial de Plaid (Transactions Sync).
    Extrae incrementalmente nuevas transacciones (added), actualizaciones (modified)
    y borrados (removed) basándose en un cursor guardado.
    """
    try:
        connection = BankConnection.objects.get(id=connection_id)
    except BankConnection.DoesNotExist:
        return {"status": "error", "message": "BankConnection no existe."}

    if not connection.is_active or connection.status != BankConnection.Status.LINKED:
        return {"status": "aborted", "message": "La conexión bancaria está inactiva o revocada."}

    access_token = connection.access_token
    if not access_token:
        # Esto significa que Plaid no nos devolverá datos; el token fallará.
        return {"status": "error", "message": "La conexión no tiene un token de acceso válido (o error descifrándolo)."}

    is_trial = is_trial_restaurant(connection.restaurant)
    trial_cutoff = timezone.localdate() - datetime.timedelta(days=TRIAL_HISTORICAL_DAYS)

    if getattr(settings, "TESTNET_MODE", False):
        import json
        import os
        logger.info("[PLAID TESTNET] MODO TESTNET ACTIVADO. Interceptando sync bancario...")
        fixture_path = os.path.join(settings.BASE_DIR, "ai_core", "tests", "fixtures", "mock_bank_data.json")
        try:
            with open(fixture_path) as f:
                mock_data = json.load(f)
                added = mock_data.get("transactions", [])

            synced_added = 0
            skipped = 0
            with transaction.atomic():
                locked_conn = (
                    BankConnection.objects.select_for_update()
                    .filter(
                        pk=connection.pk,
                        is_active=True,
                        status=BankConnection.Status.LINKED,
                    )
                    .first()
                )
                if locked_conn is None:
                    return {
                        "status": "aborted",
                        "message": "Conexión bancaria revocada durante la sincronización.",
                    }

                for txn in added:
                    if is_trial and not _is_within_trial_window(txn.get("date"), trial_cutoff):
                        skipped += 1
                        continue
                    raw_val = abs(Decimal(str(txn.get("amount", 0))))
                    plaid_signed = raw_val if txn.get("type") == "expense" else -raw_val
                    txn_data = {
                        "transaction_id": txn.get("id"),
                        "amount": plaid_signed,
                        "date": txn.get("date"),
                        "name": txn.get("description", "Mocked Txn"),
                        "merchant_name": txn.get("description"),
                        "pending": False,
                        "iso_currency_code": "EUR",
                        "category": [txn.get("category")] if txn.get("category") else [],
                    }
                    _create_or_update_transaction(locked_conn, txn_data)
                    synced_added += 1

                locked_conn.last_sync = datetime.datetime.now(datetime.UTC)
                locked_conn.save(update_fields=["last_sync"])

            return {
                "status": "success",
                "added": synced_added,
                "modified": 0,
                "removed": 0,
                "skipped": skipped,
                "next_cursor": "testnet_cursor"
            }
        except Exception as e:
            logger.error(f"[PLAID TESTNET] Error inyectando mocks: {e}")
            return {"status": "error", "message": str(e)}

    # Obtenemos el cursor guardado. Si no existe, usamos string vacío.
    initial_cursor = connection.cursor
    cursor = initial_cursor if initial_cursor else ""

    # Usamos paginación según los docs de Plaid Transactions Sync
    added = []
    modified = []
    removed = []
    has_more = True

    client = get_plaid_client()
    try:
        while has_more:
            request = TransactionsSyncRequest(
                access_token=access_token,
                cursor=cursor,
            )
            response = client.transactions_sync(request)

            # Agregamos los resultados
            added.extend(response['added'])
            modified.extend(response['modified'])
            removed.extend(response['removed'])

            # Actualizamos condiciones de bucle
            has_more = response['has_more']
            cursor = response['next_cursor']

            # Evitar rate limits severos en iteraciones infinitas hipotéticas
            time.sleep(0.1)

    except plaid.ApiException as e:
        logger.error(f"[PLAID SYNC ERROR] {e}")
        return {"status": "error", "message": str(e)}

    synced_added = 0
    synced_modified = 0
    skipped = 0

    with transaction.atomic():
        locked_conn = (
            BankConnection.objects.select_for_update()
            .filter(
                pk=connection.pk,
                is_active=True,
                status=BankConnection.Status.LINKED,
            )
            .first()
        )
        if locked_conn is None or locked_conn.cursor != initial_cursor:
            return {
                "status": "aborted",
                "message": "La conexión fue revocada o su cursor cambió durante la sincronización.",
            }

        # --- Procesar ADDED ---
        for txn in added:
            if is_trial and not _is_within_trial_window(txn.get("date"), trial_cutoff):
                skipped += 1
                continue
            _create_or_update_transaction(locked_conn, txn)
            synced_added += 1

        # --- Procesar MODIFIED ---
        for txn in modified:
            if is_trial and not _is_within_trial_window(txn.get("date"), trial_cutoff):
                skipped += 1
                continue
            _create_or_update_transaction(locked_conn, txn)
            synced_modified += 1

        # --- Procesar REMOVED (soft-delete aislado estrictamente a la connection) ---
        # Se conserva la fila y su `invoice_match` (trazabilidad Anti-HERMES); las lecturas
        # filtran `is_removed=False`.
        removed_ids = [t.get("transaction_id") for t in removed if t.get("transaction_id")]
        if removed_ids:
            BankTransaction.objects.filter(
                connection=locked_conn,
                plaid_transaction_id__in=removed_ids,
            ).update(is_removed=True)

        # --- Actualizar cursor y timestamp ---
        locked_conn.cursor = cursor
        locked_conn.last_sync = datetime.datetime.now(datetime.UTC)
        locked_conn.save(update_fields=["cursor", "last_sync"])

    return {
        "status": "success",
        "added": synced_added,
        "modified": synced_modified,
        "removed": len(removed),
        "skipped": skipped,
        "next_cursor": cursor
    }


def _normalize_plaid_amount_to_accounting(raw_amount: object, plaid_id: object) -> Decimal:
    """
    Normaliza el importe de Plaid al estándar contable de Simbionte.

    Convención de Plaid `/transactions/sync`:
      - `amount > 0`: salida de dinero (cargo / gasto / débito).
      - `amount < 0`: entrada de dinero (abono / ingreso / crédito).

    Convención contable almacenada en `BankTransaction.amount`:
      - `amount > 0`: abono / ingreso (+).
      - `amount < 0`: cargo / gasto (-).

    Al invertir explícitamente (`-plaid_amount`), `Sum("amount")` en
    `FinanceMetricsView` y `MetricsService._compute_cash_balance` refleja
    directamente el flujo neto de caja (`ingresos - gastos`).
    """
    try:
        plaid_amount = Decimal(str(raw_amount)) if raw_amount is not None else Decimal("0.00")
    except (InvalidOperation, TypeError, ValueError) as exc:
        logger.warning(
            "[Plaid Service] Valor de importe anómalo en transacción %s (raw=%r): %s. Fallback a 0.00€.",
            plaid_id, raw_amount, exc,
        )
        return Decimal("0.00")

    normalized = -plaid_amount
    if normalized == Decimal("0"):
        return Decimal("0.00")
    return normalized


def _create_or_update_transaction(connection: BankConnection, txn_data: dict):
    """
    Crea o actualiza un `BankTransaction` desde el payload de Plaid `/transactions/sync`,
    aplicando normalización de signo contable y aislamiento estricto por conexión/tenant.
    """
    raw_plaid_id = txn_data.get("transaction_id")
    date_str = txn_data.get("date")  # Formato YYYY-MM-DD
    if not raw_plaid_id or not date_str:
        return
    plaid_id = str(raw_plaid_id)[:255]

    # Defensa cross-tenant: evitar reasignar una transacción ya perteneciente a otra conexión.
    if BankTransaction.objects.filter(plaid_transaction_id=plaid_id).exclude(connection=connection).exists():
        logger.error(
            "[Plaid Service] Bloqueada sobrescritura cross-tenant para plaid_transaction_id=%s (connection=%s).",
            plaid_id,
            connection.id,
        )
        return

    amount = _normalize_plaid_amount_to_accounting(txn_data.get("amount"), plaid_id)
    name = (str(txn_data.get("name") or "Transacción")[:255]) or "Transacción"
    raw_merchant = txn_data.get("merchant_name")
    merchant_name = (str(raw_merchant)[:255] or None) if raw_merchant is not None else None
    pending = bool(txn_data.get("pending") if txn_data.get("pending") is not None else False)
    iso_currency_code = (str(txn_data.get("iso_currency_code") or "EUR").strip().upper()[:3]) or "EUR"
    category = txn_data.get("category")

    # Usamos update_or_create para manejar both ADDED and MODIFIED dentro de la misma conexión
    BankTransaction.objects.update_or_create(
        connection=connection,
        plaid_transaction_id=plaid_id,
        defaults={
            "date": date_str,
            "amount": amount,
            "currency": iso_currency_code,
            "name": name,
            "merchant_name": merchant_name,
            "category": category,
            "pending": pending,
            # Decisión: si Plaid vuelve a enviar (added/modified) una transacción antes marcada
            # como `removed`, Plaid es la fuente de verdad → se reactiva.
            "is_removed": False,
        },
    )
