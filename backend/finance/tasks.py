from __future__ import annotations

import datetime
import json
import logging
import math
import re
import uuid
from dataclasses import asdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import requests
import requests.exceptions
from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from ai_core.models import AIEngineConfig
from ai_core.services import ai_cfo
from ai_core.services.llm_router import HybridLLMRouter
from ai_core.services.token_budget import AIBudgetExceededError
from billing.services import fair_use
from users.models import CustomUser, Restaurant
from users.permissions import is_active_pro_or_valid_trial
from utils.crypto import CryptoConfigurationError, CryptoDecryptionError
from utils.helpers import parse_safe_date as _parse_safe_date
from utils.helpers import safe_decimal as _safe_decimal
from utils.m2m_hmac import (
    build_m2m_hmac_headers,
    is_safe_n8n_webhook_url,
    normalize_e164_phone,
)

from .models import (
    Alert,
    BankConnection,
    BankTransaction,
    InventoryItem,
    Invoice,
    InvoiceLineItem,
)
from .services.banking.base import (
    BankingError,
    BankSyncRateLimitError,
)
from .services.banking.factory import get_bank_adapter
from .services.plaid_service import sync_transactions_for_connection

logger = logging.getLogger("finance.tasks")


def _sync_inventory_item_from_line(
    restaurant: Restaurant,
    prod_name: str,
    qty: Decimal,
    unit: str,
    unit_price: Decimal,
) -> InventoryItem:
    """
    Sincroniza o crea el `InventoryItem` correspondiente a una línea de factura OCR
    dentro de una transacción atómica, actualizando `standard_cost`, `unit` y sumando `current_stock`.
    """
    normalized_name = (prod_name or "Producto").strip()[:255] or "Producto"
    normalized_unit = (unit or "ud").strip()[:20] or "ud"
    qty_dec = max(Decimal("0.000"), Decimal(str(qty)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))
    unit_price_dec = Decimal(str(unit_price)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    with transaction.atomic():
        inv_item = (
            InventoryItem.objects.select_for_update()
            .filter(restaurant=restaurant, name__iexact=normalized_name)
            .first()
        )
        if inv_item is None:
            try:
                with transaction.atomic():
                    return InventoryItem.objects.create(
                        restaurant=restaurant,
                        name=normalized_name,
                        unit=normalized_unit,
                        current_stock=qty_dec,
                        standard_cost=unit_price_dec if unit_price_dec > Decimal("0") else None,
                    )
            except IntegrityError:
                inv_item = (
                    InventoryItem.objects.select_for_update()
                    .filter(restaurant=restaurant, name__iexact=normalized_name)
                    .first()
                )
                if inv_item is None:
                    raise

        inv_item.current_stock = (inv_item.current_stock + qty_dec).quantize(
            Decimal("0.001"), rounding=ROUND_HALF_UP
        )
        inv_item.unit = normalized_unit
        if unit_price_dec > Decimal("0"):
            inv_item.standard_cost = unit_price_dec
        inv_item.save(update_fields=["current_stock", "unit", "standard_cost", "updated_at"])
        return inv_item


@shared_task(
    bind=True,
    autoretry_for=(requests.exceptions.RequestException, ConnectionError, OSError, TimeoutError),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
    default_retry_delay=10,
)
def sync_transactions_task(self, connection_id, psu_ip: str | None = None):
    """
    Tarea asincrónica para delegar la sincronización bancaria de una conexión.
    Plaid conserva su flujo histórico; el resto de proveedores online usa el adapter.
    `psu_ip` sólo se informa cuando el usuario está en sesión (PSD2, SEC-04).
    """
    try:
        connection = BankConnection.objects.select_related("restaurant").filter(id=connection_id).first()
        if connection is None:
            logger.warning("[Sync Bank Task] Conexión %s no encontrada; se omite.", connection_id)
            return {"status": "skipped", "connection_id": connection_id, "reason": "not_found"}
        if not connection.is_active or connection.status != BankConnection.Status.LINKED:
            return {"status": "skipped", "connection_id": connection_id, "reason": "inactive"}
        if connection.provider == BankConnection.Provider.NORMA43:
            return {"status": "skipped", "connection_id": connection_id, "reason": "norma43_manual"}
        if connection.provider != BankConnection.Provider.PLAID:
            adapter = get_bank_adapter(connection.provider)
            result = adapter.sync_transactions(connection, psu_ip=psu_ip)
            if result.aborted is True:
                return {
                    "status": "skipped",
                    "connection_id": connection_id,
                    "reason": "aborted",
                    "result": {"status": "aborted", **asdict(result)},
                }
            if (result.added > 0 or result.modified > 0) and connection.restaurant is not None:
                try:
                    ai_cfo.reconcile_invoices_with_bank_transactions(connection.restaurant)
                except Exception as recon_err:
                    logger.error(
                        "[Sync Bank Task] Error conciliando facturas tras sync de conexión %s: %s",
                        connection_id,
                        recon_err,
                    )
            return {
                "status": "success",
                "connection_id": connection_id,
                "result": {"status": "success", **asdict(result)},
            }
        resultado = sync_transactions_for_connection(connection_id)
        sync_status = resultado.get("status") if isinstance(resultado, dict) else None
        if sync_status == "aborted":
            return {
                "status": "skipped",
                "connection_id": connection_id,
                "reason": "aborted",
                "result": resultado,
            }
        if sync_status != "success":
            err_msg = (
                str(resultado.get("message") or "Error sincronizando transacciones Plaid.")
                if isinstance(resultado, dict)
                else "Error sincronizando transacciones Plaid."
            )
            raise BankingError(err_msg)
        added_count = int(resultado.get("added", 0) or 0) if isinstance(resultado, dict) else 0
        modified_count = int(resultado.get("modified", 0) or 0) if isinstance(resultado, dict) else 0
        if (added_count > 0 or modified_count > 0) and connection.restaurant is not None:
            try:
                ai_cfo.reconcile_invoices_with_bank_transactions(connection.restaurant)
            except Exception as recon_err:
                logger.error(
                    "[Sync Bank Task] Error conciliando facturas tras sync Plaid conexión %s: %s",
                    connection_id,
                    recon_err,
                )
        return {"status": "success", "connection_id": connection_id, "result": resultado}
    except BankSyncRateLimitError as exc:
        logger.warning("[Sync Bank Task] Conexión %s omitida: %s", connection_id, exc)
        return {"status": "skipped", "connection_id": connection_id, "reason": "rate_limit"}
    except (CryptoConfigurationError, CryptoDecryptionError):
        raise
    except (requests.exceptions.RequestException, OSError) as exc:
        if self.request.retries >= self.max_retries:
            logger.error(
                "[Sync Bank Task] Fallo definitivo de red en conexión %s (retry %s/%s): %s",
                connection_id, self.request.retries, self.max_retries, exc,
            )
        else:
            logger.warning(
                "[Sync Bank Task] Error transitorio en conexión %s (retry %s/%s): %s",
                connection_id, self.request.retries, self.max_retries, exc,
            )
        raise
    except Exception as exc:
        logger.error(
            "[Sync Bank Task] Fallo en conexión %s: %s",
            connection_id, exc,
        )
        raise


@shared_task
def sync_all_active_bank_connections_task() -> dict[str, int]:
    """
    [S1-F3-06] Sync nocturna (03:00). Omite NORMA43/inactivas/sin plan activo,
    marca consentimientos caducados y respeta el límite PSD2 de 4 syncs en background/24h (SEC-04).
    `CryptoConfigurationError` se propaga siempre; `CryptoDecryptionError` se registra, se procesa
    el resto de conexiones y se relanza al final (nunca se silencia).
    """
    summary = {"synced": 0, "skipped_rate_limit": 0, "expired": 0, "errors": 0}
    decryption_error: CryptoDecryptionError | None = None
    now = timezone.now()
    connections = (
        BankConnection.objects.select_related("restaurant", "restaurant__owner")
        .filter(is_active=True, status=BankConnection.Status.LINKED)
        .exclude(provider=BankConnection.Provider.NORMA43)
        .order_by("id")
    )
    for connection in connections:
        owner = getattr(connection.restaurant, "owner", None) if connection.restaurant else None
        if owner is None or not is_active_pro_or_valid_trial(owner):
            continue
        if connection.expires_at and connection.expires_at <= now:
            connection.status = BankConnection.Status.EXPIRED
            connection.save(update_fields=["status"])
            summary["expired"] += 1
            continue
        try:
            sync_res = get_bank_adapter(connection.provider).sync_transactions(connection, psu_ip=None)
            if getattr(sync_res, "aborted", False) is True:
                continue
            summary["synced"] += 1
            if (sync_res.added > 0 or sync_res.modified > 0) and connection.restaurant is not None:
                try:
                    ai_cfo.reconcile_invoices_with_bank_transactions(connection.restaurant)
                except Exception as recon_err:
                    logger.error(
                        "[Nightly Bank Sync] Error conciliando facturas conexión %s: %s",
                        connection.id,
                        recon_err,
                    )
        except BankSyncRateLimitError:
            summary["skipped_rate_limit"] += 1
        except CryptoConfigurationError:
            raise
        except CryptoDecryptionError as exc:
            logger.error("[Nightly Bank Sync] Token indescifrable en conexión %s.", connection.id)
            summary["errors"] += 1
            decryption_error = decryption_error or exc
        except BankingError as exc:
            logger.error("[Nightly Bank Sync] Fallo en conexión %s: %s", connection.id, exc)
            summary["errors"] += 1
    if decryption_error is not None:
        raise decryption_error
    return summary


def _scrub_revoked_connection(conn: BankConnection) -> None:
    """Limpia credenciales y metadatos bancarios tras revocación (GDPR minimización)."""
    conn.is_active = False
    conn.status = BankConnection.Status.DISCONNECTED
    conn.encrypted_access_token = None
    conn.account_ids = []
    conn.oauth_reference = None
    conn.cursor = None
    conn.save(
        update_fields=[
            "is_active",
            "status",
            "encrypted_access_token",
            "account_ids",
            "oauth_reference",
            "cursor",
        ]
    )


def _expire_unpaid_user_access(locked_user: CustomUser, restaurant: Restaurant | None) -> None:
    """Revoca acceso PRO/Beta tras expirar periodo sin eliminar facturas ni alertas."""
    locked_user.is_pro = False
    locked_user.subscription_plan = "FREE"
    locked_user.subscription_status = CustomUser.SubscriptionStatus.EXPIRED
    locked_user.save(update_fields=["is_pro", "subscription_plan", "subscription_status"])
    if restaurant is not None and restaurant.is_pro:
        restaurant.is_pro = False
        restaurant.save(update_fields=["is_pro"])


@shared_task
def revoke_expired_or_cancelled_trials_task() -> dict[str, int]:
    """
    [S2-F3-03] Kill-Switch nocturno GDPR/PSD2 (02:30 AM) para cuentas trial y
    BETA_FOUNDER (`has_paid_subscription=False`) canceladas, expiradas, en mora o
    cuyo periodo venció.

    Revoca conexiones bancarias activas/pendientes y purga `BankTransaction`
    del periodo no pagado dentro de `transaction.atomic()` preservando `Invoice`.
    """
    summary = {
        "users_processed": 0,
        "connections_revoked": 0,
        "transactions_purged": 0,
        "errors": 0,
    }
    current_now = timezone.now()
    cutoff = current_now - datetime.timedelta(hours=24)
    active_conn_exists = Exists(
        BankConnection.objects.filter(restaurant__owner_id=OuterRef("pk")).filter(
            Q(is_active=True)
            | Q(
                status__in=[
                    BankConnection.Status.LINKED,
                    BankConnection.Status.PENDING,
                ]
            )
        )
    )
    bank_tx_exists = Exists(
        BankTransaction.objects.filter(connection__restaurant__owner_id=OuterRef("pk"))
    )
    target_users = (
        CustomUser.objects.filter(has_paid_subscription=False)
        .filter(
            Q(
                subscription_status__in=[
                    CustomUser.SubscriptionStatus.CANCELLED,
                    CustomUser.SubscriptionStatus.EXPIRED,
                    CustomUser.SubscriptionStatus.PAST_DUE,
                ]
            )
            | Q(
                subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL,
                trial_ends_at__isnull=False,
                trial_ends_at__lt=cutoff,
            )
            | Q(
                subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER,
                beta_expires_at__isnull=False,
                beta_expires_at__lt=current_now,
            )
        )
        .filter(
            Q(subscription_status=CustomUser.SubscriptionStatus.ON_TRIAL)
            | Q(subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER)
            | active_conn_exists
            | bank_tx_exists
        )
        .exclude(role=CustomUser.Role.ADMIN_SIMBIONTE)
        .order_by("id")
    )

    for user in target_users:
        try:
            with transaction.atomic():
                locked_user = CustomUser.objects.select_for_update().get(pk=user.pk)
                if (
                    locked_user.has_paid_subscription is not False
                    or locked_user.role == CustomUser.Role.ADMIN_SIMBIONTE
                ):
                    continue
                restaurant = Restaurant.objects.filter(owner=locked_user).first()
                if locked_user.subscription_status == CustomUser.SubscriptionStatus.ON_TRIAL:
                    if locked_user.trial_ends_at is None or locked_user.trial_ends_at >= cutoff:
                        continue
                    _expire_unpaid_user_access(locked_user, restaurant)
                elif locked_user.subscription_status == CustomUser.SubscriptionStatus.BETA_FOUNDER:
                    if locked_user.beta_expires_at is None or locked_user.beta_expires_at >= current_now:
                        continue
                    _expire_unpaid_user_access(locked_user, restaurant)
                elif locked_user.subscription_status not in (
                    CustomUser.SubscriptionStatus.CANCELLED,
                    CustomUser.SubscriptionStatus.EXPIRED,
                    CustomUser.SubscriptionStatus.PAST_DUE,
                ):
                    continue

            summary["users_processed"] += 1

            if restaurant is None:
                continue

            connections = list(
                BankConnection.objects.filter(restaurant=restaurant).filter(
                    Q(is_active=True)
                    | Q(
                        status__in=[
                            BankConnection.Status.LINKED,
                            BankConnection.Status.PENDING,
                        ]
                    )
                )
            )
            for conn in connections:
                if conn.provider == BankConnection.Provider.NORMA43:
                    _scrub_revoked_connection(conn)
                    summary["connections_revoked"] += 1
                    continue

                try:
                    remote_ok = get_bank_adapter(conn.provider).revoke_connection(conn)
                    if not remote_ok:
                        summary["errors"] += 1
                except Exception as exc:
                    logger.exception(
                        "[Trial Kill-Switch] Fallo revocando conexión %s (%s) para user_id=%s: %s",
                        conn.pk,
                        conn.provider,
                        user.pk,
                        exc,
                    )
                    summary["errors"] += 1
                _scrub_revoked_connection(conn)
                summary["connections_revoked"] += 1

            with transaction.atomic():
                locked_user_purge = CustomUser.objects.select_for_update().get(pk=user.pk)
                if locked_user_purge.has_paid_subscription is not False:
                    continue
                tx_qs = BankTransaction.objects.filter(connection__restaurant=restaurant)
                if tx_qs.exists():
                    tx_qs.filter(invoice_match__isnull=False).update(invoice_match=None)
                    deleted_count, _ = tx_qs.delete()
                    summary["transactions_purged"] += deleted_count
        except Exception as exc:
            logger.exception(
                "[Trial Kill-Switch] Error inesperado procesando user_id=%s: %s",
                user.pk,
                exc,
            )
            summary["errors"] += 1

    return summary


def _normalize_tax_id(raw: Any) -> str:
    """
    Normaliza un NIF/CIF eliminando separadores/espacios y pasando a mayúsculas.
    Si tiene prefijo país ISO 'ES' seguido de 9 caracteres alfanuméricos (11 chars), lo recorta.
    """
    if raw is None:
        return ""
    cleaned = re.sub(r"[^A-Z0-9]", "", str(raw).upper())
    if cleaned.startswith("ES") and len(cleaned) == 11:
        cleaned = cleaned[2:]
    return cleaned


def _resolve_document_type(raw_doc_type: Any, fallback: str) -> str:
    """Valida `document_type` contra `Invoice.DocumentType.values` con fallback determinista."""
    if raw_doc_type is None or str(raw_doc_type).strip() == "":
        return fallback if fallback in Invoice.DocumentType.values else Invoice.DocumentType.INVOICE
    candidate = str(raw_doc_type).strip().upper()
    if candidate in Invoice.DocumentType.values:
        return candidate
    return Invoice.DocumentType.OTHER


_OCR_ERROR_MESSAGES: dict[str, str] = {
    "budget_cap_exceeded": "Límite mensual de presupuesto IA alcanzado temporalmente. Contacta con soporte.",
    "documento_invalido": "El archivo no corresponde a una factura, ticket o albarán legible.",
    "document_rejected": "El documento no pudo reconocerse como factura válida.",
    "missing_file_bytes": "No se pudieron leer los bytes del documento en almacenamiento.",
    "provider_error": "Fallo temporal del servicio OCR. Puedes volver a intentarlo.",
    "ocr_timeout": "El análisis OCR superó el tiempo máximo permitido para este documento.",
    "json_parse_error": "La respuesta del motor OCR no tuvo un formato estructurado válido.",
    "invalid_json_schema": "No se pudieron extraer los campos obligatorios de la factura.",
    "extraction_failed": "No se pudieron extraer datos útiles de este documento.",
    "simulation_not_allowed": "Motor OCR sin credenciales activas en este entorno.",
}


def _sanitized_ocr_error(raw_error: str | None) -> tuple[str, str]:
    """Extrae código canónico (<=64) y detalle seguro sin filtrar trazas ni secretos."""
    raw = (raw_error or "").strip()
    canonical = raw.split(":", 1)[0].strip().lower()[:64] or "extraction_failed"
    detail = _OCR_ERROR_MESSAGES.get(
        canonical,
        "No se pudo completar la lectura OCR del documento.",
    )
    return canonical, detail[:255]


@shared_task(
    bind=True,
    autoretry_for=(requests.exceptions.RequestException, ConnectionError, OSError, TimeoutError),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
    default_retry_delay=5,
    soft_time_limit=90,
    time_limit=120,
)
def process_invoice_ocr(self, invoice_id: str):
    """
    Procesamiento asíncrono de OCR de facturas con HybridLLMRouter (Gemini Flash).
    Extrae metadatos fiscales, líneas de factura y ejecuta heurísticas de AI CFO.
    """
    logger.info(f"[OCR TASK] Iniciando extracción OCR para Factura {invoice_id}")
    with transaction.atomic():
        try:
            invoice = (
                Invoice.objects.select_related("restaurant")
                .select_for_update()
                .get(id=invoice_id)
            )
        except Invoice.DoesNotExist:
            logger.error(f"[OCR TASK] Factura {invoice_id} no encontrada.")
            return {"status": "error", "error": "invoice_not_found"}

        # Cierre R-02: inmutabilidad Anti-HERMES y anti-abuso de redelivery Celery
        if (
            invoice.status in (Invoice.Status.PROCESSED, Invoice.Status.DUPLICATE, Invoice.Status.ERROR)
            or invoice.is_merged
        ):
            logger.info(
                "[OCR TASK] Factura %s ya procesada/inmutable (status=%s, is_merged=%s); omitiendo redelivery.",
                invoice_id,
                invoice.status,
                invoice.is_merged,
            )
            return {
                "status": "skipped",
                "reason": "already_processed",
                "invoice_id": str(invoice.id),
            }

        invoice.status = Invoice.Status.PROCESSING
        invoice.save(update_fields=["status"])

    # Leer bytes del archivo si existe
    file_bytes = None
    file_mime = "application/pdf"
    if invoice.file:
        try:
            invoice.file.open("rb")
            file_bytes = invoice.file.read()
            invoice.file.close()
            fname = invoice.file.name.lower()
            if fname.endswith(".jpg") or fname.endswith(".jpeg"):
                file_mime = "image/jpeg"
            elif fname.endswith(".png"):
                file_mime = "image/png"
            elif fname.endswith(".webp"):
                file_mime = "image/webp"
        except Exception as file_err:
            logger.warning(f"[OCR TASK] Error leyendo archivo de factura: {file_err}")

    router = HybridLLMRouter()
    try:
        ocr_result = router.route_task(
            "fast_extraction",
            {"file_bytes": file_bytes, "file_mime": file_mime},
            restaurant_id=invoice.restaurant_id,  # type: ignore[attr-defined]
        )

        # ─────────────────────────────────────────────────────────────────────
        # FIX P0 (Ticket 2.1): SOLO `status == "success"` es una extracción real.
        #
        # Antes, cualquier cosa distinta de "success" caía en el `else` final y el
        # router devolvía datos demo con `status="success"`, de modo que este bloque
        # persistía facturas INVENTADAS ("Proveedor Demo S.L.", 181,50 €) en la BD.
        # Ahora el router nunca inventa datos: o extrae, o devuelve "error", o
        # devuelve "simulated" (solo en desarrollo, jamás persistible).
        # ─────────────────────────────────────────────────────────────────────
        if ocr_result.get("status") == "simulated":
            logger.warning(
                "[OCR TASK] Factura %s procesada en MODO SIMULACIÓN (%s). "
                "No se persisten datos: serían ficticios.",
                invoice_id, ocr_result.get("simulation_reason", "sin credenciales"),
            )
            # Fair Use (Ticket 2.2): no hubo trabajo real, así que la unidad de
            # cuota se devuelve. Se devuelve en los DOS caminos, también en
            # desarrollo: un consumo que no procesó nada no debe contar.
            fair_use.refund_invoice_processing(invoice, "simulated", force=True)
            if getattr(settings, "DEBUG", False):
                # En desarrollo sí se persiste, pero etiquetado de forma inequívoca
                # para que sea trivial purgar los registros de prueba.
                invoice.supplier = "[DEMO] Proveedor Simulado"
                invoice.ocr_provider = "simulation"
                invoice.status = Invoice.Status.PROCESSED
                invoice.save(update_fields=["supplier", "ocr_provider", "status"])
                return {
                    "status": "PROCESSED_SIMULATED",
                    "invoice_id": str(invoice.id),
                    "warning": "Datos de demostración. No usar en producción.",
                }

            invoice.status = Invoice.Status.ERROR
            err_code, err_detail = _sanitized_ocr_error("simulation_not_allowed")
            invoice.ocr_error_code = err_code
            invoice.ocr_error_detail = err_detail
            invoice.save(update_fields=["status", "ocr_error_code", "ocr_error_detail"])
            return {
                "status": "ERROR",
                "invoice_id": str(invoice.id),
                "error": "simulation_not_allowed",
            }

        data = ocr_result.get("extracted_data") if ocr_result.get("status") == "success" else None
        if not isinstance(data, dict):
            error_code = str(ocr_result.get("error") or "extraction_failed")
            err_code, err_detail = _sanitized_ocr_error(error_code)
            invoice.status = Invoice.Status.ERROR
            invoice.ocr_error_code = err_code
            invoice.ocr_error_detail = err_detail
            invoice.save(update_fields=["status", "ocr_error_code", "ocr_error_detail"])
            # Fair Use: la política de devolución decide si la unidad vuelve.
            # Un fallo del proveedor devuelve la cuota; un documento que no es
            # una factura, no (`billing/services/refund_policy.py`).
            fair_use.refund_invoice_processing(invoice, error_code)
            return {
                "status": "ERROR",
                "invoice_id": str(invoice.id),
                "error": error_code,
            }
        raw_supplier = data.get("provider_name") or invoice.supplier or "Proveedor Desconocido"
        invoice.supplier = str(raw_supplier).strip()[:255] or "Proveedor Desconocido"
        raw_tax_id = data.get("provider_tax_id")
        cleaned_tax_id = str(raw_tax_id).strip()[:50] if raw_tax_id is not None else ""
        fallback_tax_id = (invoice.supplier_tax_id or "").strip()[:50]
        invoice.supplier_tax_id = cleaned_tax_id or fallback_tax_id or None

        normalized_recipient = _normalize_tax_id(data.get("recipient_tax_id"))
        normalized_restaurant_tax = _normalize_tax_id(getattr(invoice.restaurant, "tax_id", ""))
        invoice.recipient_tax_id = normalized_recipient[:32]
        invoice.document_type = _resolve_document_type(
            data.get("document_type"),
            invoice.document_type,
        )
        if not normalized_recipient or not normalized_restaurant_tax:
            invoice.tax_match_status = Invoice.TaxMatchStatus.MISSING_RECIPIENT
        elif normalized_recipient == normalized_restaurant_tax:
            invoice.tax_match_status = Invoice.TaxMatchStatus.MATCH
        else:
            invoice.tax_match_status = Invoice.TaxMatchStatus.MISMATCH

        raw_invoice_num = data.get("invoice_number") or invoice.invoice_number
        invoice.invoice_number = (
            str(raw_invoice_num).strip()[:100] if raw_invoice_num is not None else None
        )
        parsed_date = _parse_safe_date(data.get("date"))
        if parsed_date:
            invoice.date = parsed_date

        parsed_due_date = _parse_safe_date(data.get("due_date"))
        if parsed_due_date:
            invoice.due_date = parsed_due_date

        subtotal_dec = _safe_decimal(data.get("subtotal_amount"))
        if subtotal_dec is not None:
            invoice.subtotal_amount = subtotal_dec

        tax_dec = _safe_decimal(data.get("tax_amount"))
        if tax_dec is not None:
            invoice.tax_amount = tax_dec

        total_dec = _safe_decimal(data.get("total_amount"))
        if total_dec is not None:
            invoice.total_amount = total_dec

        invoice.currency = str(data.get("currency") or "EUR").strip().upper()[:3] or "EUR"
        raw_score = data.get("ocr_confidence_score", 90.0)
        try:
            parsed_score = float(raw_score) if raw_score is not None else 90.0
        except (ValueError, TypeError):
            parsed_score = 90.0
        if not math.isfinite(parsed_score):
            parsed_score = 90.0
        invoice.ocr_confidence_score = max(0.0, min(100.0, parsed_score))

        # El modelo real viene del router (configurable). Antes estaba fijado a
        # "gemini-2.0-flash", un modelo retirado por Google.
        invoice.ocr_provider = str(ocr_result.get("provider") or "unknown")[:100]
        invoice.ocr_error_code = ""
        invoice.ocr_error_detail = ""
        invoice.status = Invoice.Status.PROCESSED

        line_items_data = data.get("line_items") or []
        with transaction.atomic():
            invoice.save()

            # Crear InvoiceLineItems y sincronizar InventoryItem (salvo CIF ajeno MISMATCH)
            if isinstance(line_items_data, list):
                for item in line_items_data:
                    if not isinstance(item, dict):
                        continue
                    prod_name = str(item.get("product_name") or "Producto").strip()[:255] or "Producto"
                    unit = str(item.get("unit") or "ud").strip()[:20] or "ud"
                    qty = _safe_decimal(item.get("quantity"), default=Decimal("1.0")) or Decimal("1.0")
                    total_price = _safe_decimal(item.get("total_price"), default=Decimal("0.00")) or Decimal("0.00")
                    unit_price = _safe_decimal(item.get("unit_price"))
                    if unit_price is None:
                        unit_price = (total_price / qty) if qty > Decimal("0") else total_price
                    InvoiceLineItem.objects.create(
                        invoice=invoice,
                        product_name=prod_name,
                        quantity=qty,
                        unit=unit,
                        unit_price=unit_price,
                        total_price=total_price,
                    )
                    if invoice.tax_match_status != Invoice.TaxMatchStatus.MISMATCH:
                        _sync_inventory_item_from_line(
                            restaurant=invoice.restaurant,
                            prod_name=prod_name,
                            qty=qty,
                            unit=unit,
                            unit_price=unit_price,
                        )

        if invoice.tax_match_status == Invoice.TaxMatchStatus.MISMATCH:
            try:
                ai_cfo._create_alert_and_notify(
                    restaurant=invoice.restaurant,
                    invoice=invoice,
                    alert_type=Alert.AlertType.FRAUD_DETECTED,
                    severity=Alert.Severity.CRITICAL,
                    title="Conflicto de CIF receptor (Regla 1 CIF por licencia)",
                    description=(
                        f"El documento presenta CIF receptor '{normalized_recipient}', distinto al CIF "
                        f"del restaurante ('{normalized_restaurant_tax}'). Excluido del cómputo fiscal "
                        f"Anti-HERMES y del P&L bajo la regla de 1 CIF por licencia."
                    ),
                )
            except Exception as alert_err:
                logger.error(
                    "[OCR TASK] Error creando alerta MISMATCH post-commit para factura %s: %s",
                    invoice_id,
                    alert_err,
                )

        # Ejecutar heurísticas de AI CFO y conciliación automática post-OCR
        try:
            ai_cfo.analyze_invoice(invoice.id)
        except Exception as ai_err:
            logger.error(f"[OCR TASK] Error en análisis heurístico AI CFO: {ai_err}")

        try:
            ai_cfo.reconcile_invoices_with_bank_transactions(invoice.restaurant)
        except Exception as recon_err:
            logger.error(f"[OCR TASK] Error en conciliación automática post-OCR: {recon_err}")

        return {
            "status": "PROCESSED",
            "invoice_id": str(invoice.id),
            "supplier": invoice.supplier,
            "total_amount": str(invoice.total_amount),
            "tax_match_status": invoice.tax_match_status,
            "document_type": invoice.document_type,
        }

    except AIBudgetExceededError as exc:
        logger.critical(
            "[OCR TASK] Circuit breaker de presupuesto IA impidió OCR de factura %s (%s). Sin reintento y con devolución de cuota.",
            invoice_id,
            exc.scope,
        )
        err_code, err_detail = _sanitized_ocr_error("budget_cap_exceeded")
        invoice.status = Invoice.Status.ERROR
        invoice.ocr_error_code = err_code
        invoice.ocr_error_detail = err_detail
        invoice.save(update_fields=["status", "ocr_error_code", "ocr_error_detail"])
        fair_use.refund_invoice_processing(invoice, "budget_cap_exceeded")
        return {
            "status": "ERROR",
            "invoice_id": str(invoice.id),
            "error": "budget_cap_exceeded",
        }
    except SoftTimeLimitExceeded:
        logger.error("[OCR TASK] SoftTimeLimitExceeded procesando OCR de factura %s.", invoice_id)
        err_code, err_detail = _sanitized_ocr_error("ocr_timeout")
        invoice.status = Invoice.Status.ERROR
        invoice.ocr_error_code = err_code
        invoice.ocr_error_detail = err_detail
        invoice.save(update_fields=["status", "ocr_error_code", "ocr_error_detail"])
        fair_use.refund_invoice_processing(invoice, "provider_error", force=True)
        return {"status": "ERROR", "invoice_id": str(invoice.id), "error": "ocr_timeout"}
    except (requests.exceptions.RequestException, OSError) as exc:
        if self.request.retries >= self.max_retries:
            logger.error(
                "[OCR TASK] Error de red definitivo procesando OCR de factura %s (retry %s/%s): %s",
                invoice_id, self.request.retries, self.max_retries, exc,
            )
            err_code, err_detail = _sanitized_ocr_error("provider_error")
            invoice.status = Invoice.Status.ERROR
            invoice.ocr_error_code = err_code
            invoice.ocr_error_detail = err_detail
            invoice.save(update_fields=["status", "ocr_error_code", "ocr_error_detail"])
            fair_use.refund_invoice_processing(invoice, "provider_error", force=True)
        else:
            logger.warning(
                "[OCR TASK] Error de red transitorio procesando OCR de factura %s: %s (retry %s/%s)",
                invoice_id, exc, self.request.retries, self.max_retries,
            )
        raise
    except Exception as exc:
        logger.error(
            "[OCR TASK] Error fatal e irrecuperable en factura %s: %s",
            invoice_id, exc, exc_info=True,
        )
        err_code, err_detail = _sanitized_ocr_error("provider_error")
        invoice.status = Invoice.Status.ERROR
        invoice.ocr_error_code = err_code
        invoice.ocr_error_detail = err_detail
        invoice.save(update_fields=["status", "ocr_error_code", "ocr_error_detail"])
        fair_use.refund_invoice_processing(invoice, "provider_error", force=True)
        return {"status": "ERROR", "invoice_id": str(invoice.id), "error": err_code}


@shared_task(
    bind=True,
    autoretry_for=(requests.exceptions.RequestException, ConnectionError, OSError, TimeoutError),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
    default_retry_delay=10,
)
def send_baseline_skipped_webhook_task(self, restaurant_id: int, skipped_at_iso: str) -> dict:
    """
    Envía un webhook saliente firmado con HMAC-SHA256 hacia n8n cuando el propietario
    omite temporalmente la carga histórica 3M (`baseline.skipped`), para activar la
    secuencia de recuperación asistencial (2h / 24h) si el restaurante no tiene datos.
    """
    webhook_url = (getattr(settings, "N8N_BASELINE_SKIP_WEBHOOK_URL", "") or "").strip()
    if not webhook_url:
        logger.info("[Baseline Skip Webhook] N8N_BASELINE_SKIP_WEBHOOK_URL no configurado; omitiendo envío.")
        return {"status": "skipped_unconfigured"}

    is_safe, scheme, hostname = is_safe_n8n_webhook_url(webhook_url)
    if not is_safe:
        logger.error(
            "[Baseline Skip Webhook] URL de webhook rechazada por política anti-SSRF (scheme=%s, host=%s).",
            scheme or "<empty>",
            hostname or "<empty>",
        )
        return {"status": "aborted_invalid_webhook_url"}

    hmac_secret = (getattr(settings, "N8N_WEBHOOK_HMAC_SECRET", "") or "").strip()
    if not hmac_secret:
        logger.error("[Baseline Skip Webhook] N8N_WEBHOOK_HMAC_SECRET vacío; abortado (fail-closed).")
        return {"status": "aborted_missing_hmac_secret"}

    restaurant = Restaurant.objects.select_related("owner").filter(pk=restaurant_id).first()
    if restaurant is None:
        logger.warning("[Baseline Skip Webhook] Restaurante %s no encontrado.", restaurant_id)
        return {"status": "restaurant_not_found"}

    ai_cfg = AIEngineConfig.objects.filter(restaurant=restaurant).first()
    notify_whatsapp = ai_cfg.notify_via_whatsapp if ai_cfg is not None else False
    owner = getattr(restaurant, "owner", None)
    raw_phone = (getattr(owner, "phone", "") or "").strip() if owner is not None else ""

    if not notify_whatsapp or not raw_phone:
        logger.info(
            "[Baseline Skip Webhook] Restaurante %s sin opt-in WhatsApp o teléfono; omitiendo envío.",
            restaurant_id,
        )
        return {"status": "skipped_opt_out"}

    try:
        owner_e164 = normalize_e164_phone(raw_phone)
    except ValueError:
        logger.warning(
            "[Baseline Skip Webhook] Teléfono no normalizable a E.164 para restaurante %s.",
            restaurant_id,
        )
        return {"status": "skipped_invalid_phone"}

    frontend_url = (getattr(settings, "FRONTEND_APP_URL", "http://localhost:3000") or "http://localhost:3000").rstrip("/")
    owner_first_name = (getattr(owner, "first_name", "") or "").strip() or "Hostelero"

    payload = {
        "event_id": str(uuid.uuid4()),
        "event": "baseline.skipped",
        "timestamp": timezone.now().isoformat(),
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "owner_first_name": owner_first_name,
        "whatsapp": owner_e164,
        "baseline_url": f"{frontend_url}/finance/baseline",
        "advisor_invite_url": f"{frontend_url}/finance/baseline?tab=advisor",
        "skipped_at": skipped_at_iso,
    }

    raw_body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    headers = build_m2m_hmac_headers(raw_body, hmac_secret, event_id=payload["event_id"])

    try:
        response = requests.post(
            webhook_url,
            data=raw_body,
            headers=headers,
            timeout=(2, 4),
            allow_redirects=False,
        )
        response.raise_for_status()
        logger.info(
            "[Baseline Skip Webhook] Webhook enviado para restaurante %s (status=%s, event_id=%s)",
            restaurant_id,
            response.status_code,
            payload["event_id"],
        )
        return {
            "status": "sent",
            "event_id": payload["event_id"],
            "http_status": response.status_code,
        }
    except (requests.exceptions.RequestException, OSError) as exc:
        if self.request.retries >= self.max_retries:
            logger.error(
                "[Baseline Skip Webhook] Error de red definitivo enviando webhook para restaurante %s: %s (retry %s/%s)",
                restaurant_id,
                exc,
                self.request.retries,
                self.max_retries,
            )
        else:
            logger.warning(
                "[Baseline Skip Webhook] Error de red enviando webhook para restaurante %s: %s (retry %s/%s)",
                restaurant_id,
                exc,
                self.request.retries,
                self.max_retries,
            )
        raise


@shared_task(
    bind=True,
    autoretry_for=(requests.exceptions.RequestException, OSError),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
    default_retry_delay=10,
)
def send_critical_alert_whatsapp_task(self, alert_id: int) -> dict:
    """
    Envía una alerta CRITICAL saliente hacia n8n (WF-04) firmada con HMAC-SHA256
    y validada contra SSRF, respetando `AIEngineConfig.notify_via_whatsapp` y el
    teléfono E.164 del propietario.
    """
    webhook_url = (getattr(settings, "N8N_CRITICAL_ALERT_WEBHOOK_URL", "") or "").strip()
    if not webhook_url:
        logger.info("[Critical Alert Webhook] N8N_CRITICAL_ALERT_WEBHOOK_URL no configurado; omitiendo envío.")
        return {"status": "skipped_unconfigured"}

    is_safe, scheme, hostname = is_safe_n8n_webhook_url(webhook_url)
    if not is_safe:
        logger.error(
            "[Critical Alert Webhook] URL rechazada por política anti-SSRF (scheme=%s, host=%s).",
            scheme or "<empty>",
            hostname or "<empty>",
        )
        return {"status": "aborted_invalid_webhook_url"}

    hmac_secret = (getattr(settings, "N8N_WEBHOOK_HMAC_SECRET", "") or "").strip()
    if not hmac_secret:
        logger.error("[Critical Alert Webhook] N8N_WEBHOOK_HMAC_SECRET vacío; abortado (fail-closed).")
        return {"status": "aborted_missing_hmac_secret"}

    alert = (
        Alert.objects.select_related("restaurant", "restaurant__owner", "invoice")
        .filter(pk=alert_id)
        .first()
    )
    if alert is None:
        logger.warning("[Critical Alert Webhook] Alerta %s no encontrada.", alert_id)
        return {"status": "alert_not_found"}

    if alert.severity != Alert.Severity.CRITICAL or alert.is_dismissed:
        return {"status": "skipped_not_critical"}

    restaurant = alert.restaurant
    ai_cfg = AIEngineConfig.objects.filter(restaurant=restaurant).first()
    notify_whatsapp = ai_cfg.notify_via_whatsapp if ai_cfg is not None else False
    owner = getattr(restaurant, "owner", None)
    raw_phone = (getattr(owner, "phone", "") or "").strip() if owner is not None else ""

    if not notify_whatsapp or not raw_phone:
        logger.info(
            "[Critical Alert Webhook] Restaurante %s sin opt-in explícito WhatsApp o teléfono; omitiendo envío.",
            restaurant.id,
        )
        return {"status": "skipped_opt_out"}

    try:
        owner_e164 = normalize_e164_phone(raw_phone)
    except ValueError:
        logger.warning(
            "[Critical Alert Webhook] Teléfono no normalizable a E.164 para restaurante %s.",
            restaurant.id,
        )
        return {"status": "skipped_invalid_phone"}

    frontend_url = (
        getattr(settings, "FRONTEND_APP_URL", "")
        or getattr(settings, "FRONTEND_URL", "https://app.simbionte.net")
        or "https://app.simbionte.net"
    ).rstrip("/")
    event_id = str(uuid.uuid4())

    payload = {
        "event_id": event_id,
        "event": "alert.critical",
        "timestamp": timezone.now().isoformat(),
        "alert_id": alert.id,
        "alert_type": alert.type,
        "severity": alert.severity,
        "title": alert.title or alert.get_type_display(),
        "description": alert.description,
        "action_suggestion": alert.action_suggestion,
        "invoice_id": str(alert.invoice_id) if alert.invoice_id else None,
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "whatsapp": owner_e164,
        "notify_via_whatsapp": True,
        "alerts_url": f"{frontend_url}/alerts",
    }

    raw_body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    headers = build_m2m_hmac_headers(raw_body, hmac_secret, event_id=event_id)

    try:
        response = requests.post(
            webhook_url,
            data=raw_body,
            headers=headers,
            timeout=(2, 4),
            allow_redirects=False,
        )
        response.raise_for_status()
        logger.info(
            "[Critical Alert Webhook] Alerta %s enviada para restaurante %s (status=%s, event_id=%s)",
            alert.id,
            restaurant.id,
            response.status_code,
            event_id,
        )
        return {
            "status": "sent",
            "event_id": event_id,
            "alert_id": alert.id,
            "http_status": response.status_code,
        }
    except (requests.exceptions.RequestException, OSError) as exc:
        if self.request.retries >= self.max_retries:
            logger.error(
                "[Critical Alert Webhook] Error de red definitivo enviando alerta %s (restaurante %s): %s (retry %s/%s)",
                alert.id,
                restaurant.id,
                exc,
                self.request.retries,
                self.max_retries,
            )
        else:
            logger.warning(
                "[Critical Alert Webhook] Error de red enviando alerta %s (restaurante %s): %s (retry %s/%s)",
                alert.id,
                restaurant.id,
                exc,
                self.request.retries,
                self.max_retries,
            )
        raise

