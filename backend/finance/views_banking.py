"""
finance/views_banking.py
------------------------
Endpoints vitales para integración Plaid:
1. create-link-token: Inicializa la sesión de Plaid Link
2. exchange-public-token: Cifra el access_token y vincula la conexión
3. sync-transactions: Prepara la bajada incremental con cursor
"""

import ipaddress
import logging
import os
import re
from dataclasses import asdict
from datetime import timedelta
from typing import Any
from urllib.parse import urlparse

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Sum
from django.db.models.functions import TruncDay
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import APIView

from pos_integrations.models import POSReceipt, POSSaleRecord
from users.models import Restaurant
from users.permissions import IsAdminSimbionteRole, IsOwnerRole, IsProPlan
from utils.crypto import CryptoConfigurationError, CryptoDecryptionError

from .models import Alert, BankConnection, BankTransaction, FiscalConfig, Invoice, ManualCashBalance
from .serializers import BankTransactionSerializer, FiscalConfigSerializer
from .services.banking.base import BankingError, persist_normalized_transactions
from .services.banking.factory import get_bank_adapter
from .services.banking.norma43_parser import Norma43Parser, Norma43ValidationError
from .services.banking.plaid_adapter import PlaidAdapter
from .services.fiscal_service import build_fiscal_projection, compute_fiscal_health_score

logger = logging.getLogger(__name__)

INSTITUTIONS_CACHE_SECONDS = 24 * 60 * 60
NORMA43_ALLOWED_EXTENSIONS = frozenset({".n43", ".c43", ".txt"})
_DEFAULT_NORMA43_MAX_BYTES = 5 * 1024 * 1024
_MAX_REF_LENGTH = 128
_INSTITUTION_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def _resolve_provider(request, *, has_ref: bool = False, has_public_token: bool = False) -> str:
    """
    Proveedor explícito (`provider`) > inferencia retrocompatible (`ref` → GOCARDLESS,
    `public_token` → PLAID) > `settings.BANKING_DEFAULT_PROVIDER` (PLAID).
    """
    explicit = request.data.get("provider") or request.query_params.get("provider")
    if explicit:
        return str(explicit).strip().upper()
    if has_ref:
        return "GOCARDLESS"
    if has_public_token:
        return "PLAID"
    return str(getattr(settings, "BANKING_DEFAULT_PROVIDER", "PLAID")).strip().upper()


def _unsupported_provider_response() -> Response:
    return Response({"error": "Proveedor bancario no soportado."}, status=status.HTTP_400_BAD_REQUEST)


def _allowed_redirect_origins() -> set[str]:
    candidates = (
        str(getattr(settings, "FRONTEND_URL", "")),
        str(getattr(settings, "FRONTEND_APP_URL", "")),
        *(str(o) for o in getattr(settings, "CORS_ALLOWED_ORIGINS", [])),
    )
    allowed: set[str] = set()
    for origin in candidates:
        parsed = urlparse(origin.strip())
        if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
            allowed.add(f"{parsed.scheme}://{parsed.netloc}".lower())
    return allowed


def _is_allowed_redirect(url: str) -> bool:
    if not url or any(ch in url for ch in ("\\", "\r", "\n", "\t")):
        return False
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    return f"{parsed.scheme}://{parsed.netloc}".lower() in _allowed_redirect_origins()


def _client_ip(request) -> str | None:
    raw_proxies: Any = getattr(api_settings, "NUM_PROXIES", None)
    num_proxies = raw_proxies if isinstance(raw_proxies, int) else (int(raw_proxies) if raw_proxies else 0)
    candidate = ""
    if num_proxies > 0:
        forwarded = str(request.META.get("HTTP_X_FORWARDED_FOR", "") or "")
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            candidate = parts[-min(num_proxies, len(parts))]
    if not candidate:
        candidate = str(request.META.get("REMOTE_ADDR", "") or "").strip()
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _open_banking_disabled_response() -> Response | None:
    if bool(getattr(settings, "FEATURE_OPEN_BANKING_ENABLED", False)):
        return None
    return Response(
        {
            "error": "La integración de Open Banking está temporalmente deshabilitada.",
            "code": "feature_open_banking_disabled",
        },
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


class CreateLinkTokenView(APIView):
    """
    Ruta: POST /api/v1/banking/create-link-token/
    Prepara la sesión de Plaid Link para el UI del usuario conectando a España.
    """
    permission_classes = [IsAuthenticated, IsOwnerRole, IsProPlan]

    def post(self, request):
        disabled_resp = _open_banking_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        provider = _resolve_provider(request)
        if provider == "GOCARDLESS":
            return self._create_gocardless_session(request)
        if provider != "PLAID":
            return _unsupported_provider_response()
        return self._create_plaid_link_token(request)

    def _create_gocardless_session(self, request):
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response({"error": "No se encontró un restaurante asociado."}, status=status.HTTP_400_BAD_REQUEST)
        institution_id = str(request.data.get("institution_id") or "").strip()
        default_redirect = f"{getattr(settings, 'FRONTEND_APP_URL', '')}/finance/banking/callback"
        raw_redirect = request.data.get("redirect_url")
        if raw_redirect is not None and not isinstance(raw_redirect, str):
            return Response({"error": "redirect_url inválido."}, status=status.HTTP_400_BAD_REQUEST)
        redirect_url = (raw_redirect.strip(" ") if raw_redirect and raw_redirect.strip(" ") else default_redirect)
        if not institution_id:
            return Response({"error": "institution_id es obligatorio."}, status=status.HTTP_400_BAD_REQUEST)
        if not _INSTITUTION_ID_RE.fullmatch(institution_id):
            return Response({"error": "institution_id inválido."}, status=status.HTTP_400_BAD_REQUEST)
        if not _is_allowed_redirect(redirect_url):
            return Response({"error": "redirect_url no permitido."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            session = get_bank_adapter("GOCARDLESS").create_link_session(restaurant, institution_id, redirect_url)
        except BankingError as e:
            logger.error("[GoCardless View] Error creando sesión para restaurante %s: %s", restaurant.id, e)
            return Response(
                {"error": "No se pudo inicializar la conexión bancaria. Inténtalo de nuevo más tarde."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Descarta intentos PENDING abandonados del mismo local (1 Usuario = 1 Local).
        BankConnection.objects.filter(
            restaurant=restaurant,
            provider=BankConnection.Provider.GOCARDLESS,
            status=BankConnection.Status.PENDING,
        ).exclude(id=session.connection_id).delete()
        return Response(
            {"provider": session.provider, "link": session.link, "connection_id": session.connection_id},
            status=status.HTTP_200_OK,
        )

    def _create_plaid_link_token(self, request):
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response(
                {"error": "No se encontró un restaurante asociado."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        restaurant_id = str(restaurant.id)
        try:
            session = get_bank_adapter("PLAID").create_link_session(restaurant, None, "")
            return Response(
                {
                    "link_token": session.link_token,
                    "provider": session.provider,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.error("[Plaid View] Error al crear Link Token para restaurante %s: %s", restaurant_id, e, exc_info=True)
            return Response(
                {"error": "No se pudo inicializar la conexión bancaria. Inténtalo de nuevo más tarde."},
                status=status.HTTP_400_BAD_REQUEST,
            )


class ExchangePublicTokenView(APIView):
    """
    Ruta: POST /api/v1/banking/exchange-public-token/
    Recibe el public_token lanzado por React, extrae el access_token perenne
    y lo almacena de forma crfito-segura en BankConnection.
    """
    permission_classes = [IsAuthenticated, IsOwnerRole, IsProPlan]

    def post(self, request):
        disabled_resp = _open_banking_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        ref = request.query_params.get("ref") or request.data.get("ref")
        public_token = request.data.get("public_token") or request.data.get("publicToken")
        provider = _resolve_provider(request, has_ref=bool(ref), has_public_token=bool(public_token))
        if provider == "GOCARDLESS":
            return self._complete_gocardless(request, ref)
        if provider != "PLAID":
            return _unsupported_provider_response()

        institution_name = str(request.data.get("institution_name") or "").strip() or "Banca Desconocida"
        institution_id = str(request.data.get("institution_id") or "").strip() or "ins_unknown"

        if not public_token:
            return Response({"error": "El public_token es obligatorio."}, status=status.HTTP_400_BAD_REQUEST)

        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response({"error": "No se encontró un restaurante asociado."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            adapter = get_bank_adapter("PLAID")
            previous_access_token: str | None = None
            if isinstance(adapter, PlaidAdapter):
                new_access_token, new_item_id = adapter.exchange_public_token(str(public_token))
                with transaction.atomic():
                    Restaurant.objects.select_for_update().get(pk=restaurant.pk)
                    connection = (
                        BankConnection.objects.select_for_update()
                        .filter(
                            restaurant=restaurant,
                            provider=BankConnection.Provider.PLAID,
                            institution_id=institution_id,
                        )
                        .order_by("-id")
                        .first()
                    )
                    if connection is None:
                        connection = BankConnection(
                            restaurant=restaurant,
                            provider=BankConnection.Provider.PLAID,
                            institution_id=institution_id,
                            institution_name=institution_name,
                            status=BankConnection.Status.PENDING,
                            is_active=False,
                        )
                    else:
                        try:
                            previous_access_token = connection.access_token
                        except CryptoDecryptionError:
                            previous_access_token = None
                    connection = adapter.apply_linked_credentials(
                        connection,
                        access_token=new_access_token,
                        item_id=new_item_id,
                        institution_name=institution_name,
                    )
                if previous_access_token and previous_access_token != new_access_token:
                    adapter.revoke_access_token(previous_access_token, connection_id=connection.id)
            else:
                with transaction.atomic():
                    Restaurant.objects.select_for_update().get(pk=restaurant.pk)
                    connection = (
                        BankConnection.objects.select_for_update()
                        .filter(
                            restaurant=restaurant,
                            provider=BankConnection.Provider.PLAID,
                            institution_id=institution_id,
                        )
                        .order_by("-id")
                        .first()
                    )
                    if connection is None:
                        connection = BankConnection.objects.create(
                            restaurant=restaurant,
                            provider=BankConnection.Provider.PLAID,
                            institution_id=institution_id,
                            institution_name=institution_name,
                            status=BankConnection.Status.PENDING,
                            is_active=False,
                        )
                    connection = adapter.complete_link_session(
                        connection,
                        {
                            "public_token": public_token,
                            "institution_name": institution_name,
                        },
                    )

            from utils.helpers import safe_celery_delay

            from .tasks import sync_transactions_task

            safe_celery_delay(sync_transactions_task, connection.id)

            return Response(
                {
                    "provider": BankConnection.Provider.PLAID,
                    "connection_id": connection.id,
                    "message": "Token público transformado y access_token cifrado exitosamente.",
                    "item_id": connection.external_connection_id,
                    "status": connection.status,
                },
                status=status.HTTP_200_OK,
            )

        except CryptoConfigurationError:
            raise
        except Exception as e:
            logger.error(
                "[Plaid View] Error intercambiando public token para restaurante %s: %s",
                getattr(restaurant, "id", "N/A"),
                e,
                exc_info=True,
            )
            return Response(
                {"error": "No se pudo completar la vinculación bancaria."},
                status=status.HTTP_400_BAD_REQUEST,
            )


    def _complete_gocardless(self, request, ref):
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response({"error": "No se encontró un restaurante asociado."}, status=status.HTTP_400_BAD_REQUEST)
        not_found = Response({"error": "Referencia de vinculación no válida."}, status=status.HTTP_404_NOT_FOUND)
        if not isinstance(ref, str) or not ref or len(ref) > _MAX_REF_LENGTH:
            return not_found
        try:
            with transaction.atomic():
                # Anti-IDOR: la referencia debe pertenecer al restaurante autenticado.
                connection = (
                    BankConnection.objects.select_for_update()
                    .filter(
                        oauth_reference=ref,
                        restaurant=restaurant,
                        provider=BankConnection.Provider.GOCARDLESS,
                    )
                    .first()
                )
                if connection is None:
                    return not_found
                get_bank_adapter("GOCARDLESS").complete_link_session(connection, {"ref": ref})
        except BankingError as e:
            logger.error("[GoCardless View] Error completando vinculación (restaurante %s): %s", restaurant.id, e)
            return Response(
                {"error": "No se pudo completar la vinculación bancaria."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {"message": "Conexión bancaria vinculada.", "connection_id": connection.id, "status": connection.status},
            status=status.HTTP_200_OK,
        )


class SyncTransactionsView(APIView):
    """
    Ruta: POST /api/v1/banking/force-sync/  (Temporal, también manejaba sync-transactions)
    Baja al vuelo vía cursor las transacciones y las concilia en BankTransaction.
    """
    permission_classes = [IsAuthenticated, IsOwnerRole, IsProPlan]

    def post(self, request):
        disabled_resp = _open_banking_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        try:
            restaurant = request.user.get_restaurant
            if not restaurant:
                return Response({"error": "No se detectó un restaurante principal."}, status=status.HTTP_400_BAD_REQUEST)

            # Para que el Director pueda forzar sync, podemos recibir connection_id o buscar la primera activa
            connection_id = request.data.get("connection_id")
            if connection_id:
                connection = BankConnection.objects.filter(id=connection_id, restaurant=restaurant).first()
            else:
                connection = (
                    BankConnection.objects.filter(
                        restaurant=restaurant,
                        is_active=True,
                        status=BankConnection.Status.LINKED,
                    )
                    .exclude(provider=BankConnection.Provider.NORMA43)
                    .order_by("-id")
                    .first()
                )

            if not connection or connection.provider == BankConnection.Provider.NORMA43:
                return Response({"error": "No hay una conexión válida."}, status=status.HTTP_400_BAD_REQUEST)

            if not connection.is_active or connection.status != BankConnection.Status.LINKED:
                return Response({"error": "No hay una conexión válida."}, status=status.HTTP_400_BAD_REQUEST)

            if connection.provider != BankConnection.Provider.PLAID:
                from utils.helpers import safe_celery_delay

                from .tasks import sync_transactions_task

                safe_celery_delay(sync_transactions_task, connection.id, _client_ip(request))
                return Response(
                    {"message": "Sincronización bancaria en progreso."}, status=status.HTTP_202_ACCEPTED
                )

            try:
                access_token = connection.access_token
            except CryptoDecryptionError:
                logger.error(
                    "[Plaid View] Token indescifrable al forzar sincronización bancaria "
                    "(connection_id=%s, restaurant_id=%s).",
                    connection.id,
                    restaurant.id,
                )
                return Response(
                    {"error": "Las credenciales de la conexión bancaria son inválidas. Revincula tu banco."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not access_token:
                return Response({"error": "No hay una conexión válida."}, status=status.HTTP_400_BAD_REQUEST)

            from utils.helpers import safe_celery_delay

            from .tasks import sync_transactions_task

            _, dispatched = safe_celery_delay(sync_transactions_task, connection.id)
            if dispatched:
                msg = "Sincronización bancaria ejecutada exitosamente (En progreso asíncrono)."
            else:
                msg = "Conexión registrada. La sincronización se ejecutará en segundo plano cuando el broker esté disponible."

            return Response({"message": msg}, status=status.HTTP_202_ACCEPTED)

        except CryptoConfigurationError:
            raise
        except Exception as e:
            logger.error("[Plaid View] Error al forzar sincronización bancaria: %s", e, exc_info=True)
            return Response(
                {"error": "No se pudo iniciar la sincronización bancaria."},
                status=status.HTTP_400_BAD_REQUEST,
            )


class BankingConnectionsView(APIView):
    """
    Ruta: GET /api/v1/finance/banking/connections/
          GET /api/v1/finance/banking/connections/<pk>/
          DELETE /api/v1/finance/banking/connections/<pk>/
    """
    permission_classes = [IsAuthenticated, IsOwnerRole | IsAdminSimbionteRole, IsProPlan]

    def get(self, request, pk=None):
        disabled_resp = _open_banking_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response(
                [] if not pk else {"error": "Restaurante no encontrado."},
                status=status.HTTP_200_OK if not pk else status.HTTP_404_NOT_FOUND,
            )

        if pk is not None:
            connection = BankConnection.objects.filter(id=pk, restaurant=restaurant).first()
            if not connection:
                return Response({"error": "Conexión no encontrada."}, status=status.HTTP_404_NOT_FOUND)
            return Response(
                {
                    "id": str(connection.id),
                    "provider": connection.provider,
                    "institution_name": connection.institution_name,
                    "institution_id": connection.institution_id,
                    "status": connection.status.lower() if connection.status else "active",
                    "is_active": connection.is_active,
                    "last_sync": connection.last_sync,
                },
                status=status.HTTP_200_OK,
            )

        connections = BankConnection.objects.filter(restaurant=restaurant).order_by("-id")
        data = [
            {
                "id": str(c.id),
                "provider": c.provider,
                "institution_name": c.institution_name,
                "institution_id": c.institution_id,
                "status": c.status.lower() if c.status else "active",
                "is_active": c.is_active,
                "last_sync": c.last_sync,
            }
            for c in connections
        ]

        return Response(data, status=status.HTTP_200_OK)

    def delete(self, request, pk=None):
        disabled_resp = _open_banking_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        perm = IsOwnerRole()
        if not perm.has_permission(request, self):
            self.permission_denied(request, message=perm.message)

        if not pk:
            return Response({"error": "ID no proporcionado."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            restaurant = request.user.get_restaurant
            if not restaurant:
                return Response({"error": "Restaurante no encontrado."}, status=status.HTTP_400_BAD_REQUEST)

            connection = BankConnection.objects.get(id=pk, restaurant=restaurant)
            if connection.provider != BankConnection.Provider.NORMA43:
                try:
                    get_bank_adapter(connection.provider).revoke_connection(connection)
                except CryptoConfigurationError:
                    raise
                except BankingError as revoke_error:
                    logger.error(
                        "[Banking View] Revocación remota omitida (%s): %s",
                        connection.provider,
                        revoke_error,
                    )
            connection.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        except BankConnection.DoesNotExist:
            return Response({"error": "Conexión no encontrada o ya revocada."}, status=status.HTTP_404_NOT_FOUND)
        except CryptoConfigurationError:
            raise
        except Exception as e:
            logger.error("[Plaid View] Error al revocar conexión bancaria id=%s: %s", pk, e, exc_info=True)
            return Response(
                {"error": "No se pudo revocar la conexión bancaria."},
                status=status.HTTP_400_BAD_REQUEST,
            )

class SpanishInstitutionsListView(APIView):
    """
    Ruta: GET /api/v1/finance/banking/institutions/?country=ES
    Catálogo de bancos del proveedor activo, cacheado 24 h.
    """

    permission_classes = [IsAuthenticated, IsOwnerRole, IsProPlan]

    def get(self, request):
        disabled_resp = _open_banking_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        country = str(request.query_params.get("country", "ES")).strip().upper()
        if len(country) != 2 or not country.isalpha():
            return Response({"error": "country inválido."}, status=status.HTTP_400_BAD_REQUEST)
        provider = _resolve_provider(request)
        if provider not in {"GOCARDLESS", "PLAID"}:
            return _unsupported_provider_response()

        cache_key = f"banking:institutions:{provider}:{country}"
        cached = cache.get(cache_key)
        if cached is not None:
            return Response(cached, status=status.HTTP_200_OK)
        try:
            institutions = get_bank_adapter(provider).list_institutions(country)
        except BankingError as e:
            logger.error("[Banking View] Error listando instituciones (%s): %s", provider, e)
            return Response(
                {"error": "No se pudo obtener el listado de bancos."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        data = [asdict(i) for i in institutions]
        cache.set(cache_key, data, INSTITUTIONS_CACHE_SECONDS)
        return Response(data, status=status.HTTP_200_OK)


class Norma43ImportView(APIView):
    """
    Ruta: POST /api/v1/finance/banking/import-norma43/  (multipart, campo `file`)
    Importa un Cuaderno 43 AEB de forma atómica e idempotente.
    """

    permission_classes = [IsAuthenticated, IsOwnerRole, IsProPlan]
    parser_classes = [MultiPartParser]

    def post(self, request):
        disabled_resp = _open_banking_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response({"error": "No se encontró un restaurante asociado."}, status=status.HTTP_400_BAD_REQUEST)
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"error": "El fichero Norma 43 es obligatorio."}, status=status.HTTP_400_BAD_REQUEST)
        extension = os.path.splitext(upload.name or "")[1].lower()
        if extension not in NORMA43_ALLOWED_EXTENSIONS:
            return Response({"error": "Extensión no permitida (usa .n43)."}, status=status.HTTP_400_BAD_REQUEST)
        max_bytes = int(getattr(settings, "BANKING_NORMA43_MAX_UPLOAD_BYTES", _DEFAULT_NORMA43_MAX_BYTES))
        if upload.size is not None and upload.size > max_bytes:
            return Response(
                {"error": "El fichero supera el tamaño máximo permitido."},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        raw_bytes = upload.read(max_bytes + 1)
        if len(raw_bytes) > max_bytes:
            return Response(
                {"error": "El fichero supera el tamaño máximo permitido."},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        # No se confía en Content-Type ni en upload.size: la validez se decide por el contenido real.
        try:
            parsed = Norma43Parser().parse(raw_bytes)
        except Norma43ValidationError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            Restaurant.objects.select_for_update().get(pk=restaurant.pk)
            connection = (
                BankConnection.objects.select_for_update()
                .filter(restaurant=restaurant, provider=BankConnection.Provider.NORMA43)
                .order_by("id")
                .first()
            )
            if connection is None:
                connection = BankConnection.objects.create(
                    restaurant=restaurant,
                    provider=BankConnection.Provider.NORMA43,
                    institution_id="norma43",
                    institution_name="Norma 43 (importación manual)",
                    status=BankConnection.Status.LINKED,
                    is_active=True,
                )
            elif not connection.is_active or connection.status != BankConnection.Status.LINKED:
                connection.is_active = True
                connection.status = BankConnection.Status.LINKED
                connection.save(update_fields=["is_active", "status"])
            created, duplicates = persist_normalized_transactions(
                connection, list(parsed.transactions), update_existing=False
            )
        return Response(
            {"created": created, "duplicates": duplicates, "accounts": len(parsed.accounts)},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class BankTransactionListView(APIView):
    """
    Ruta: GET /api/v1/banking/transactions/
    Devuelve los movimientos bancarios unificados de todas las conexiones activas.
    """
    permission_classes = [IsAuthenticated, IsOwnerRole | IsAdminSimbionteRole, IsProPlan]

    def get(self, request):
        disabled_resp = _open_banking_disabled_response()
        if disabled_resp is not None:
            return disabled_resp
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response([], status=status.HTTP_200_OK)

        transactions = BankTransaction.objects.filter(
            connection__restaurant=restaurant,
            connection__is_active=True,
            is_removed=False,
        ).order_by("-date", "-created_at")

        serializer = BankTransactionSerializer(transactions, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class FinanceMetricsView(APIView):
    """
    Ruta: GET /api/v1/finance/metrics/
    Provee el dashboard financiero central, consumiendo de PostgreSQL/Django
    los movimientos bancarios reales, salud fiscal Anti-HERMES y proyección fiscal.
    """
    permission_classes = [IsAuthenticated, IsOwnerRole | IsAdminSimbionteRole, IsProPlan]

    def get(self, request):
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response({"error": "No restaurant context"}, status=status.HTTP_400_BAD_REQUEST)

        connections = BankConnection.objects.filter(restaurant=restaurant, is_active=True)
        transactions = BankTransaction.objects.filter(
            connection__in=connections,
            is_removed=False,
        ).order_by("date")
        has_bank_data = transactions.exists()

        # Integrations format for ActiveIntegrations UI
        integrations = [
            {
                "id": str(c.id),
                "name": c.institution_name,
                "logo": c.logo_url or "",
                "type": "BANK",
                "status": "active" if c.status == BankConnection.Status.LINKED else "error",
                "status_text": (
                    "Conectado · Sincronizado"
                    if c.status == BankConnection.Status.LINKED
                    else "Error de sincronización"
                ),
                "last_sync": c.last_sync.isoformat() if c.last_sync else None,
            }
            for c in connections
        ]

        if has_bank_data:
            # Calcular sumatoria base con ORM (Agrupamiento nativo de BD en vez de memoria iterable)
            agg_total = transactions.aggregate(total=Sum("amount"))["total"]
            total_balance = float(agg_total) if agg_total else 0.0

            now = timezone.localdate()
            thirty_days_ago = now - timedelta(days=30)
            recent_txs_qs = transactions.filter(date__gte=thirty_days_ago)

            agg_recent = recent_txs_qs.aggregate(total=Sum("amount"))["total"]
            recent_total = float(agg_recent) if agg_recent else 0.0

            cashflow_history = []
            old_balance = total_balance - recent_total
            accumulated_balance = float(old_balance)

            # TruncDay permite agrupar las transacciones por día dentro de SQL Postgres
            daily_sums = (
                recent_txs_qs.annotate(day=TruncDay("date"))
                .values("day")
                .annotate(daily_sum=Sum("amount"))
                .order_by("day")
            )

            from utils.helpers import parse_safe_date

            daily_dict = {
                parse_safe_date(item["day"]): float(item["daily_sum"] or 0)
                for item in daily_sums
                if item["day"]
            }

            # Generar los últimos 30 días (31 puntos incluyendo hoy)
            for day_offset in range(31):
                target_day = thirty_days_ago + timedelta(days=day_offset)
                daily_total = daily_dict.get(target_day, 0.0)
                accumulated_balance += daily_total
                cashflow_history.append(
                    {
                        "date": target_day.strftime("%d/%m"),
                        "balance": round(accumulated_balance, 2),
                    }
                )
        else:
            manual_balances = list(
                ManualCashBalance.objects.filter(restaurant=restaurant)
                .order_by("recorded_at", "id")[:31]
            )
            if manual_balances:
                total_balance = float(manual_balances[-1].total_balance)
                cashflow_history = [
                    {
                        "date": timezone.localtime(entry.recorded_at).strftime("%d/%m"),
                        "balance": round(float(entry.total_balance), 2),
                    }
                    for entry in manual_balances
                ]
            else:
                total_balance = 0.0
                cashflow_history = []

        # Alertas de riesgo para Anti-Hermes (movimientos anómalos o sospechosos)
        risky_alerts = Alert.objects.filter(
            restaurant=restaurant,
            is_dismissed=False,
            severity__in=[Alert.Severity.HIGH, Alert.Severity.CRITICAL],
        ).select_related("invoice")[:10]

        risky_movements = [
            {
                "id": a.id,
                "description": a.description,
                "severity": a.severity,
                "type": a.type,
                "date": a.created_at.strftime("%d/%m/%Y") if a.created_at else "",
                "amount": float(a.invoice.total_amount) if a.invoice and a.invoice.total_amount else 0.0,
            }
            for a in risky_alerts
        ]

        has_invoices = Invoice.objects.filter(restaurant=restaurant).exists()
        has_any_bank_tx = has_bank_data
        has_pos_sales = bool(
            (restaurant.owner_id and POSSaleRecord.objects.filter(connection__user_id=restaurant.owner_id).exists())
            or POSReceipt.objects.filter(tenant=restaurant, is_reconciled=False).exists()
        )
        has_open_alerts = Alert.objects.filter(restaurant=restaurant, is_dismissed=False).exists()
        has_audit_data = has_invoices or has_any_bank_tx or has_pos_sales or has_open_alerts

        if has_audit_data:
            fiscal_health_score: int | None = compute_fiscal_health_score(
                restaurant,
                total_balance=total_balance,
            )
        else:
            fiscal_health_score = None

        fiscal_projection = build_fiscal_projection(restaurant)

        return Response(
            {
                "active_integrations": integrations,
                "current_balance": round(total_balance, 2),
                "cashflow_history": cashflow_history,
                "fiscal_health_score": fiscal_health_score,
                "risky_movements": risky_movements,
                "has_bank_data": has_bank_data,
                "has_audit_data": has_audit_data,
                "fiscal_projection": fiscal_projection,
            },
            status=status.HTTP_200_OK,
        )


class FiscalConfigView(APIView):
    """
    Ruta: GET / PUT / PATCH /api/v1/finance/fiscal-config/
    Permite consultar y configurar (solo OWNER / ADMIN_SIMBIONTE) los parámetros fiscales del restaurante.
    """

    permission_classes = [IsAuthenticated, IsOwnerRole | IsAdminSimbionteRole, IsProPlan]

    def get(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)

        cfg = FiscalConfig.objects.filter(restaurant=restaurant).first()
        if cfg is None:
            return Response(
                {
                    "irpf_rate": 15.0,
                    "iva_rate": 21.0,
                    "monthly_social_security": 0.0,
                    "is_configured": False,
                    "updated_at": None,
                },
                status=status.HTTP_200_OK,
            )
        return Response(FiscalConfigSerializer(cfg).data, status=status.HTTP_200_OK)

    def _update(self, request, *, partial: bool):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)

        cfg = FiscalConfig.objects.filter(restaurant=restaurant).first()
        serializer = FiscalConfigSerializer(cfg, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        saved = serializer.save(restaurant=restaurant, is_configured=True)
        return Response(FiscalConfigSerializer(saved).data, status=status.HTTP_200_OK)

    def put(self, request):
        return self._update(request, partial=False)

    def patch(self, request):
        return self._update(request, partial=True)
