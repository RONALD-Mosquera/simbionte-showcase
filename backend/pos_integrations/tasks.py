"""
pos_integrations/tasks.py
--------------------------
Tareas asíncronas de Celery para el módulo de integración de TPVs.

Garantías de Robustez:
  - autoretry_for: Captura tanto errores genéricos de Python como todos los
    errores de red de requests (Timeout, ConnectionError, HTTPError, etc.)
    a través de la clase base requests.exceptions.RequestException.
    Esto garantiza que si el TPV no responde (caída, DNS, timeout),
    Celery aplica el retroceso exponencial correctamente.
  - retry_backoff=True: Retroceso exponencial para no saturar la API del TPV
    y evitar que nos baneen la IP si nos devuelven un 429 Too Many Requests.
  - max_retries=5: Máximo de 5 intentos antes de marcar como FAILED.
  - sync_status: Actualizado a lo largo de la tarea para feedback al frontend.
"""

import logging

import requests.exceptions
from celery import shared_task
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

_RETRYABLE_POS_EXCEPTIONS = (
    requests.exceptions.RequestException,
    ConnectionError,
    OSError,
)


@shared_task(
    bind=True,
    autoretry_for=_RETRYABLE_POS_EXCEPTIONS,
    retry_backoff=True,          # Retroceso exponencial automático
    retry_backoff_max=60,        # Máximo 60 segundos de espera entre reintentos
    retry_jitter=True,           # Añade aleatoriedad para evitar thundering herd
    max_retries=5,
    default_retry_delay=5,
)
def sync_historical_pos_data(self, connection_id: int) -> dict:
    """
    Sincroniza el histórico de ventas de un TPV en segundo plano.

    Esta tarea se dispara desde la vista POST /api/v1/pos/connect/ después
    de devolver el 202 Accepted al cliente. El frontend puede hacer polling
    sobre GET /api/v1/pos/connections/ para ver el sync_status actualizado.

    El Feature Flag (settings.USE_MOCK_POS_DATA) es transparente para esta
    tarea: simplemente delega la decisión mock/real a los métodos del cliente
    instanciado por POSClientFactory.

    Flujo:
      1. Carga la POSConnection y cambia sync_status → SYNCING.
      2. Instancia el cliente via POSClientFactory.
      3. Autentica contra el TPV (mock o real).
      4. Descarga el histórico de ventas (con retry_backoff si hay red/HTTP error).
      5. Persiste los registros normalizados (atómicamente via services.py).
      6. Actualiza sync_status → COMPLETED y last_sync = now().
      En caso de error: sync_status → FAILED.

    Args:
        connection_id: ID del modelo POSConnection a sincronizar.

    Returns:
        dict con el resultado de la sincronización.
    """
    from .models import POSConnection
    from .services import POSClientFactory

    try:
        connection = POSConnection.objects.select_related("user").get(id=connection_id)
    except POSConnection.DoesNotExist:
        logger.error("[POS Task] POSConnection id=%s no encontrada. Abortando.", connection_id)
        return {"status": "error", "reason": "connection_not_found", "connection_id": connection_id}

    if not connection.is_active:
        logger.info("[POS Task] POSConnection id=%s inactiva. Abortando.", connection_id)
        return {"status": "skipped", "reason": "connection_inactive", "connection_id": connection_id}

    # --- Paso 1: Marcar como SYNCING ---
    connection.sync_status = POSConnection.SyncStatus.SYNCING
    connection.save(update_fields=["sync_status"])
    logger.info(
        "[POS Task] Iniciando sincronización histórica. connection=%s provider=%s user=%s",
        connection_id, connection.provider_name, connection.user.email,
    )

    try:
        # --- Paso 2: Instanciar el cliente correcto (Mock o Real según settings) ---
        client = POSClientFactory.get_client(connection)

        # --- Paso 3: Autenticar (Mock: solo valida campo no vacío; Real: HTTP GET) ---
        client.authenticate()

        # --- Paso 4: Descargar histórico ---
        # En producción real: itera sobre un rango de fechas (ej. últimos 12 meses).
        # Por ahora, consulta el día actual como prueba de conectividad y normalización.
        # Si la llamada HTTP falla: requests.exceptions.RequestException →
        # autoretry_for activa el backoff exponencial.
        sales_data = client.fetch_daily_sales(date=timezone.now())

        # --- Paso 5: Persistir atómicamente (transaction.atomic dentro de persist_sales) ---
        created_count = client.persist_sales(sales_data, source="SYNC")

        # --- Paso 6: Bloquear con select_for_update y marcar como COMPLETED ---
        synced_at = timezone.now()
        with transaction.atomic():
            locked_conn = (
                POSConnection.objects.select_for_update()
                .filter(id=connection_id)
                .first()
            )
            if locked_conn is None or not locked_conn.is_active:
                logger.info(
                    "[POS Task] POSConnection id=%s desactivada durante sync; omitiendo COMPLETED.",
                    connection_id,
                )
                return {
                    "status": "skipped",
                    "reason": "connection_inactive",
                    "connection_id": connection_id,
                }
            locked_conn.sync_status = POSConnection.SyncStatus.COMPLETED
            locked_conn.last_sync = synced_at
            locked_conn.save(update_fields=["sync_status", "last_sync"])

        result = {
            "status":         "completed",
            "connection_id":  connection_id,
            "provider":       connection.provider_name,
            "records_synced": created_count,
            "synced_at":      synced_at.isoformat(),
        }
        logger.info("[POS Task] Sincronización completada: %s", result)
        return result

    except Exception as exc:
        # --- Marcar como FAILED si no es reintentable o se agotaron reintentos ---
        logger.error(
            "[POS Task] Error en sincronización. connection=%s error=%s tipo=%s (retry %s/%s)",
            connection_id, exc, type(exc).__name__,
            self.request.retries, self.max_retries,
        )

        is_retryable = isinstance(exc, _RETRYABLE_POS_EXCEPTIONS)
        if not is_retryable or self.request.retries >= self.max_retries:
            try:
                connection.sync_status = POSConnection.SyncStatus.FAILED
                connection.save(update_fields=["sync_status"])
                logger.error(
                    "[POS Task] Marcando connection=%s provider=%s como FAILED (retryable=%s).",
                    connection_id, connection.provider_name, is_retryable,
                )
            except Exception as status_exc:
                logger.warning(
                    "[POS Task] No se pudo persistir el estado FAILED para connection=%s: %s",
                    connection_id, status_exc,
                )

        raise  # Re-raise para que Celery gestione el reintento con backoff o registre fallo


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=5,
    retry_backoff_max=60,
    default_retry_delay=5,
)
def process_poster_webhook_task(self, tenant_id: int, payload: dict):
    """
    Procesa un webhook recibido de Poster POS de manera asíncrona.
    Extrae la información principal y guarda el payload crudo en POSReceipt
    para garantizar la inmutabilidad de los datos y posibilitar la auditoría fiscal.
    """
    from .models import POSReceipt
    import traceback

    try:
        object_id = payload.get("object_id")
        action = payload.get("action")

        if action != "closed":
            logger.info(f"[Poster Webhook Task] Ignorando evento action={action} para object_id={object_id}")
            return

        logger.info(f"[Poster Webhook Task] Procesando ticket {object_id} para tenant_id={tenant_id}")

        receipt, created = POSReceipt.objects.get_or_create(
            tenant_id=tenant_id,
            poster_transaction_id=str(object_id),
            defaults={
                "total_amount": payload.get("sum", 0.0),
                "payment_method": payload.get("payed_type", "Unknown"),
                "closed_at": timezone.now(), # En prod: parsear payload.get("time") o "date_close"
                "raw_payload": payload,
                "is_reconciled": False
            }
        )

        if not created:
            logger.info(f"[Poster Webhook Task] Ticket {object_id} ya existía. Ignorado.")
        else:
            logger.info(f"[Poster Webhook Task] Ticket {object_id} persistido exitosamente.")

    except Exception:
        logger.error(
            f"[Poster Webhook Task] Error procesando ticket. tenant={tenant_id} payload={payload}\n{traceback.format_exc()}"
        )
        raise

@shared_task(bind=True, autoretry_for=(Exception,), max_retries=3, default_retry_delay=60)
def sync_poster_catalog_and_wastes(self):
    """
    Tarea programada (Celery Beat) para el PULL nocturno de mermas (storage.getWastes)
    y actualización de catálogo/escandallos desde Poster POS.
    """
    from .models import PosterIntegration

    active_count = PosterIntegration.objects.filter(is_active=True).count()
    logger.warning(
        "[Poster Beat] Pull nocturno de mermas (storage.getWastes) y catálogo no está "
        "implementado en PosterClient; omitiendo %d integración(es) activa(s).",
        active_count,
    )
    return {
        "status": "not_implemented",
        "tenants_processed": 0,
        "active_tenants": active_count,
    }

