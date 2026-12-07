"""
pos_integrations/views.py
--------------------------
Vistas DRF para el módulo de integración de TPVs.

Endpoints:
  - GET  /api/v1/pos/connections/         → Lista conexiones del usuario autenticado.
  - POST /api/v1/pos/connect/             → Alta de nueva conexión + dispara Celery (202).
  - GET  /api/v1/pos/connections/<id>/    → Detalle de una conexión (polling de sync_status).
  - DELETE /api/v1/pos/disconnect/<id>/   → Desconecta un TPV.
  - POST /api/v1/pos/webhooks/<provider>/ → Endpoint público (rate-limitado) para
                                            recibir tickets en tiempo real.

Garantías de Seguridad:
  - WebhookRateThrottle: Rate limiting específico para el endpoint público,
    previniendo ataques DDoS antes de que lleguen a la lógica de negocio.
  - Validación HMAC: El webhook verifica la firma del proveedor antes de persistir.
  - merchant_id lookup: Enruta el webhook al restaurante correcto sin JWT.
  - Tokens NUNCA expuestos: Los serializers usan write_only para todos los tokens.
"""

import hashlib
import hmac
import ipaddress
import logging
import time
from typing import Any

from django.conf import settings
from django.core.cache import cache
from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.permissions import IsNotSalesRep, IsOwnerRole, IsProPlan
from users.throttling import ResilientAnonRateThrottle
from utils.crypto import CryptoDecryptionError
from utils.helpers import safe_celery_delay

from .models import POSConnection, PosterIntegration
from .serializers import (
    POSConnectionSerializer,
    POSConnectSerializer,
)
from .services import POSClientFactory
from .tasks import sync_historical_pos_data

logger = logging.getLogger(__name__)


def pos_integration_disabled_response() -> Response | None:
    if bool(getattr(settings, "FEATURE_POS_INTEGRATION_ENABLED", False)):
        return None
    return Response(
        {
            "error": "La integración automática con TPV está temporalmente deshabilitada.",
            "code": "feature_pos_disabled",
        },
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


# ---------------------------------------------------------------------------
# Throttle personalizado para el endpoint público de webhooks
# ---------------------------------------------------------------------------

class WebhookRateThrottle(ResilientAnonRateThrottle):
    """
    Rate Throttle específico para los webhooks públicos de TPV.

    Aplica un límite de 100 peticiones/minuto por IP para proteger
    el endpoint público contra ataques DDoS. Este límite es generoso
    para TPVs legítimos (que raramente superan 10 req/min) pero efectivo
    contra floods maliciosos.

    La validación HMAC ocurre DESPUÉS de este throttle, por lo que
    el atacante ni siquiera llega a la lógica de negocio si supera el límite.
    """
    scope = "pos_webhook"
    # Configurado en settings.DEFAULT_THROTTLE_RATES como 'pos_webhook': '100/min'


# ---------------------------------------------------------------------------
# Vista: Lista de conexiones activas del usuario
# ---------------------------------------------------------------------------

class POSConnectionListView(APIView):
    """
    GET /api/v1/pos/connections/
    Lista todas las conexiones POS del usuario autenticado.
    El frontend hace polling aquí para leer el sync_status.
    """

    permission_classes = [IsAuthenticated, IsNotSalesRep]

    def get(self, request):
        disabled_resp = pos_integration_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        connections = POSConnection.objects.filter(user=request.user).order_by("-created_at")
        serializer = POSConnectionSerializer(connections, many=True)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# Vista: Alta de nueva conexión POS (dispara Celery)
# ---------------------------------------------------------------------------

class POSConnectView(APIView):
    """
    POST /api/v1/pos/connect/
    Da de alta una nueva conexión POS y dispara la sincronización histórica en background.

    Responde con 202 Accepted inmediatamente para no bloquear el hilo HTTP.
    El frontend debe consultar GET /api/v1/pos/connections/ para ver el progreso.
    """

    permission_classes = [IsAuthenticated, IsOwnerRole, IsProPlan]

    def post(self, request):
        disabled_resp = pos_integration_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        serializer = POSConnectSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        provider = data["provider_name"]
        merchant_id = str(data.get("merchant_id") or "").strip()

        from django.db import IntegrityError, transaction

        try:
            with transaction.atomic():
                if merchant_id and POSConnection.objects.filter(
                    provider_name=provider,
                    merchant_id=merchant_id,
                    is_active=True,
                ).exclude(user=request.user).exists():
                    return Response(
                        {"merchant_id": ["Este identificador de comercio ya está conectado a otra cuenta activa."]},
                        status=status.HTTP_409_CONFLICT,
                    )

                existing = POSConnection.objects.select_for_update().filter(
                    user=request.user,
                    provider_name=provider,
                ).first()

                if existing:
                    # Actualizar la conexión existente (ej. renovar token)
                    was_inactive = not existing.is_active
                    existing.api_key       = data.get("api_key", "")
                    existing.access_token  = data.get("access_token", "")
                    existing.refresh_token = data.get("refresh_token", "")
                    existing.merchant_id   = merchant_id or existing.merchant_id
                    if data.get("api_url"):
                        existing.api_url   = data["api_url"]
                    existing.is_active     = True
                    existing.sync_status   = POSConnection.SyncStatus.PENDING
                    if was_inactive:
                        existing.last_sync = None
                    existing.save()
                    connection = existing
                    logger.info("[POS Connect] Conexión actualizada: id=%s user_id=%s", connection.id, request.user.id)
                else:
                    # Crear nueva conexión
                    connection = POSConnection.objects.create(
                        user=request.user,
                        provider_name  = provider,
                        api_key        = data.get("api_key", ""),
                        access_token   = data.get("access_token", ""),
                        refresh_token  = data.get("refresh_token", ""),
                        merchant_id    = merchant_id,
                        api_url        = data.get("api_url"),
                        sync_status    = POSConnection.SyncStatus.PENDING,
                    )
                    logger.info(
                        "[POS Connect] Nueva conexión creada: id=%s user_id=%s provider=%s",
                        connection.id,
                        request.user.id,
                        provider,
                    )
        except IntegrityError:
            return Response(
                {"merchant_id": ["Este identificador de comercio ya está conectado a otra cuenta activa."]},
                status=status.HTTP_409_CONFLICT,
            )

        # --- Disparar la sincronización histórica en background con resiliencia ---
        _, dispatched = safe_celery_delay(sync_historical_pos_data, connection.id)
        if dispatched:
            logger.info("[POS Connect] Tarea Celery disparada para connection=%s", connection.id)
            message_text = (
                "Conexión registrada. La sincronización del histórico se ejecuta en segundo plano. "
                "Consulta sync_status en GET /api/v1/pos/connections/ para ver el progreso."
            )
        else:
            logger.warning("[POS Connect] Broker no disponible. Conexión guardada con sync_status PENDING.")
            message_text = (
                "Conexión registrada. La sincronización del histórico se ejecutará "
                "en segundo plano tan pronto el broker esté disponible."
            )

        response_data = POSConnectionSerializer(connection).data
        response_data["_message"] = message_text

        return Response(response_data, status=status.HTTP_202_ACCEPTED)


# ---------------------------------------------------------------------------
# Vista: Detalle de una conexión (para polling de sync_status)
# ---------------------------------------------------------------------------

class POSConnectionDetailView(APIView):
    """
    GET /api/v1/pos/connections/<id>/
    Devuelve el detalle de una conexión POS, incluyendo sync_status actualizado.
    El frontend hace polling a este endpoint mientras sync_status == 'SYNCING'.
    """

    permission_classes = [IsAuthenticated, IsNotSalesRep]

    def get(self, request, pk):
        disabled_resp = pos_integration_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        try:
            connection = POSConnection.objects.get(id=pk, user=request.user)
        except POSConnection.DoesNotExist:
            return Response(
                {"detail": "Conexión POS no encontrada o no tienes permisos sobre ella."},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = POSConnectionSerializer(connection)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# Vista: Desconectar un TPV
# ---------------------------------------------------------------------------

class POSDisconnectView(APIView):
    """
    DELETE /api/v1/pos/disconnect/<id>/
    Desactiva la conexión POS. No borra el histórico de ventas.
    """

    permission_classes = [IsAuthenticated, IsOwnerRole, IsProPlan]

    def delete(self, request, pk):
        disabled_resp = pos_integration_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        try:
            connection = POSConnection.objects.get(id=pk, user=request.user)
        except POSConnection.DoesNotExist:
            return Response(
                {"detail": "Conexión POS no encontrada."},
                status=status.HTTP_404_NOT_FOUND,
            )

        provider_name = connection.get_provider_name_display()
        connection.is_active = False
        connection._api_key = ""
        connection._access_token = ""
        connection._refresh_token = ""
        connection.save(
            update_fields=[
                "is_active",
                "_api_key",
                "_access_token",
                "_refresh_token",
                "updated_at",
            ]
        )

        if connection.provider_name == POSConnection.Provider.POSTER:
            restaurant = getattr(request.user, "get_restaurant", None)
            if restaurant is not None:
                PosterIntegration.objects.filter(tenant=restaurant).update(
                    is_active=False,
                    _access_token="",
                    _webhook_secret="",
                )

        logger.info(
            "[POS Disconnect] Conexión desactivada y credenciales depuradas: id=%s provider=%s user_id=%s",
            pk,
            provider_name,
            request.user.id,
        )

        return Response(
            {
                "detail": f"Conexión con {provider_name} desactivada correctamente. "
                          "El histórico de ventas se conserva en la base de datos."
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Vista: Webhook público de TPV (AllowAny + Rate Throttling + HMAC)
# ---------------------------------------------------------------------------

class POSWebhookView(APIView):
    """
    POST /api/v1/pos/webhooks/<provider>/

    Endpoint público para recibir tickets en tiempo real desde los TPVs.

    Seguridad (capas):
      1. WebhookRateThrottle: 100 req/min por IP (antes de cualquier lógica).
      2. Validación de merchant_id: Enruta al restaurante correcto.
      3. Validación HMAC fail-closed: Verifica la firma del proveedor antes de persistir.
      4. Idempotencia: El adaptador usa get_or_create para ignorar duplicados.
    """

    permission_classes = [AllowAny]
    authentication_classes = []  # Sin autenticación JWT en este endpoint
    throttle_classes = [WebhookRateThrottle]

    def post(self, request, provider: str):
        disabled_resp = pos_integration_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        provider = provider.upper()
        raw_body = request.body
        raw_payload = request.data

        logger.info("[POS Webhook] Recibido de provider=%s IP=%s", provider, self._get_client_ip(request))

        if not isinstance(raw_payload, dict):
            logger.warning("[POS Webhook] Formato de payload no soportado (esperado dict, recibido %s).", type(raw_payload).__name__)
            return Response(
                {"detail": "Formato de payload no válido. Se requiere un objeto JSON."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --- Paso 1: Encontrar la conexión via merchant_id ---
        merchant_id = self._extract_merchant_id(provider, raw_payload)
        if not merchant_id:
            logger.warning("[POS Webhook] No se encontró merchant_id en el payload de %s.", provider)
            return Response(
                {"detail": "merchant_id no encontrado en el payload."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            connection = POSConnection.objects.select_related("user").get(
                provider_name=provider,
                merchant_id=merchant_id,
                is_active=True,
            )
        except POSConnection.DoesNotExist:
            logger.warning(
                "[POS Webhook] merchant_id '%s' no encontrado para provider=%s. Ignorando.",
                merchant_id, provider,
            )
            # Devolvemos 200 para que el TPV no reintente indefinidamente
            return Response({"detail": "merchant_id no registrado. Ignorado."}, status=status.HTTP_200_OK)
        except POSConnection.MultipleObjectsReturned:
            logger.error(
                "[POS Webhook] Colisión crítica: múltiples conexiones activas para provider=%s merchant_id=%s.",
                provider,
                merchant_id,
            )
            return Response(
                {"detail": "Configuración ambigua de merchant_id."},
                status=status.HTTP_409_CONFLICT,
            )

        # --- Paso 2: Instanciar el cliente y normalizar el payload ---
        try:
            client = POSClientFactory.get_client(connection)
        except ValueError as exc:
            logger.error("[POS Webhook] Provider sin adaptador: %s", exc)
            return Response(
                {"detail": "Proveedor TPV no soportado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --- Paso 2b: Validación Criptográfica Perimetral Fail-Closed (HMAC) ---
        if not getattr(settings, "USE_SANDBOX_MOCKS", False):
            if not self._verify_webhook_hmac(request, provider, connection, client, raw_payload, raw_body):
                logger.warning(
                    "[POS Webhook] Firma HMAC inválida o secreto no configurado para provider=%s connection_id=%s.",
                    provider,
                    connection.id,
                )
                return Response(
                    {"detail": "Firma HMAC inválida o ausente."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        normalized = client.normalize_webhook_payload(raw_payload)
        if not normalized:
            logger.warning("[POS Webhook] Payload inválido o ignorado por el adaptador de %s.", provider)
            return Response({"detail": "Payload ignorado."}, status=status.HTTP_200_OK)

        # --- Paso 3: Persistir atómicamente (con idempotencia) ---
        try:
            created_count = client.persist_sales([normalized], source="WEBHOOK")
        except Exception as exc:
            logger.error("[POS Webhook] Error al persistir ticket: %s", exc)
            return Response(
                {"detail": "Error interno al procesar el ticket."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        action = "creado" if created_count > 0 else "ignorado (duplicado)"
        logger.info(
            "[POS Webhook] Ticket %s %s para connection_id=%s user_id=%s",
            normalized.get("ticket_number"),
            action,
            connection.id,
            connection.user_id,
        )

        return Response({"status": "ok", "ticket": action}, status=status.HTTP_200_OK)

    @staticmethod
    def _verify_webhook_hmac(
        request,
        provider: str,
        connection: POSConnection,
        client: Any,
        raw_payload: dict[str, Any],
        raw_body: bytes,
    ) -> bool:
        configured_secret = (
            getattr(settings, f"POS_{provider}_WEBHOOK_SECRET", "")
            or (getattr(settings, "REDSYS_WEBHOOK_SECRET", "") if provider == "REDSYS" else "")
        )
        secret_key: Any = configured_secret
        if not secret_key and provider == "POSTER":
            integration = PosterIntegration.objects.filter(
                tenant__owner_id=connection.user_id,
                is_active=True,
            ).first()
            if integration is not None:
                try:
                    secret_key = integration.webhook_secret
                except CryptoDecryptionError:
                    logger.error(
                        "[POS Webhook] Error descifrando webhook_secret de Poster para connection_id=%s.",
                        connection.id,
                    )
                    return False

        if not secret_key and provider != "POSTER":
            try:
                secret_key = connection.api_key
            except CryptoDecryptionError:
                logger.error(
                    "[POS Webhook] Error descifrando api_key para provider=%s connection_id=%s.",
                    provider,
                    connection.id,
                )
                return False

        if not isinstance(secret_key, str) or not secret_key:
            return False

        ts_header = (
            request.headers.get("X-Webhook-Timestamp")
            or request.headers.get("X-Simbionte-Timestamp")
        )
        if ts_header is not None:
            try:
                req_ts = int(str(ts_header).strip())
            except (TypeError, ValueError):
                return False
            if abs(int(time.time()) - req_ts) > 300:
                return False

        clean_event_id: str | None = None
        event_id_header = (
            request.headers.get("X-Webhook-Event-Id")
            or request.headers.get("X-Simbionte-Event-Id")
        )
        if event_id_header is not None:
            clean_event_id = str(event_id_header).strip()
            if not clean_event_id or len(clean_event_id) > 128:
                return False

        signature_valid = False
        if provider == "REDSYS":
            received_signature = raw_payload.get("Ds_Signature") or request.headers.get("X-Signature", "")
            if isinstance(received_signature, str) and received_signature and hasattr(client, "validate_hmac"):
                signature_valid = bool(client.validate_hmac(raw_payload, received_signature, secret_key))
        elif provider == "SQUARE":
            received_signature = request.headers.get("X-Square-Hmacsha256-Signature", "")
            notification_url = getattr(settings, "POS_SQUARE_NOTIFICATION_URL", "") or request.build_absolute_uri()
            if isinstance(received_signature, str) and received_signature and hasattr(client, "validate_hmac"):
                signature_valid = bool(client.validate_hmac(notification_url, raw_body, received_signature, secret_key))
        else:
            received_signature = (
                request.headers.get("X-Signature")
                or request.headers.get("X-Webhook-Signature")
                or (request.headers.get("X-Poster-Signature") if provider == "POSTER" else "")
                or ""
            )
            if isinstance(received_signature, str) and received_signature:
                expected = hmac.new(secret_key.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
                signature_valid = hmac.compare_digest(expected, received_signature)

        if not signature_valid:
            return False

        if clean_event_id is not None:
            try:
                if not cache.add(f"pos_wh_replay:{provider}:{connection.id}:{clean_event_id}", 1, timeout=360):
                    return False
            except (RedisError, OSError):
                logger.warning(
                    "[POS Webhook] Caché no disponible validando anti-replay para provider=%s.",
                    provider,
                )
                return False

        return True

    @staticmethod
    def _extract_merchant_id(provider: str, payload: Any) -> str | None:
        """
        Extrae el merchant_id del payload según el esquema del proveedor.
        Cada TPV usa un campo diferente para identificar el terminal.
        """
        if not isinstance(payload, dict):
            return None

        def _get_square_location(p: dict) -> str | None:
            data = p.get("data")
            if isinstance(data, dict):
                obj = data.get("object")
                if isinstance(obj, dict):
                    order = obj.get("order")
                    if isinstance(order, dict):
                        return order.get("location_id")
            return p.get("merchant_id")

        extractors = {
            "AGORA":   lambda p: p.get("merchant_id") or p.get("terminal_id"),
            "REDSYS":  lambda p: p.get("Ds_MerchantCode") or p.get("merchant_code"),
            "SQUARE":  _get_square_location,
            "POSTER":  lambda p: p.get("account"),
        }
        extractor = extractors.get(provider)
        try:
            return extractor(payload) if extractor else payload.get("merchant_id")
        except Exception as exc:
            logger.warning("[POS Webhook] Error extrayendo merchant_id para provider=%s: %s", provider, exc)
            return None

    @staticmethod
    def _get_client_ip(request) -> str:
        """Extrae la IP real del cliente respetando ``NUM_PROXIES`` y validando formato IP."""
        num_proxies = int(getattr(settings, "REST_FRAMEWORK", {}).get("NUM_PROXIES", 0) or 0)
        x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if x_forwarded_for and num_proxies > 0:
            candidates = [p.strip() for p in str(x_forwarded_for).split(",") if p.strip()]
            if candidates:
                idx = max(0, len(candidates) - num_proxies)
                try:
                    return str(ipaddress.ip_address(candidates[idx]))
                except ValueError:
                    pass
        remote_addr = str(request.META.get("REMOTE_ADDR") or "").strip()
        if remote_addr:
            try:
                return str(ipaddress.ip_address(remote_addr))
            except ValueError:
                return "unknown"
        return "unknown"
