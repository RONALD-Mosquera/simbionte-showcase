"""
finance/views.py
----------------
Views del módulo de Finanzas de Simbionte.

InvoiceViewSet incluye la acción `upload` para ingesta asíncrona de facturas.
El endpoint POST /api/v1/finance/invoices/upload/ devuelve 202 Accepted
INMEDIATAMENTE y despacha el OCR a Celery en background.
"""
import base64
import binascii
import csv
import hashlib
import io
import logging
import os
import re
from typing import Any, ClassVar

import requests
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from billing.exceptions import QuotaExceeded
from billing.models import QuotaNudge
from billing.periods import current_period
from billing.services import fair_use
from users.models import CustomUser, GuaranteeRefundRegistry, Restaurant, TrialRegistry
from users.permissions import (
    IsActivePaidPlan,
    IsAdminSimbionteRole,
    IsNotSalesRep,
    IsOwnerRole,
    IsProPlan,
    IsRestaurantOwnerOrReadOnly,
    is_active_pro_or_valid_trial,
)
from users.throttling import (
    InvoiceUploadRateThrottle,
    N8NInternalRateThrottle,
    ResilientUserRateThrottle,
)
from users.validators import validate_spanish_tax_id
from utils.helpers import CSVExportRenderer, safe_celery_delay, sanitize_csv_cell
from utils.m2m_hmac import (
    normalize_e164_phone,
    resolve_owner_and_restaurant_by_phone,
    verify_m2m_hmac_request,
)

from .models import (
    InventoryItem,
    Invoice,
    InvoiceImmutabilityError,
    LaborCost,
    ManualCashBalance,
    ManualZClose,
)
from .serializers import (
    InventoryItemSerializer,
    InvoiceSerializer,
    InvoiceUploadSerializer,
    LaborCostSerializer,
    ManualCashBalanceSerializer,
    ManualZCloseSerializer,
)
from .services.lemonsqueezy_client import (
    VALID_CHECKOUT_CYCLES,
    LemonSqueezyConfigurationError,
    LemonSqueezyGatewayError,
    create_checkout_session,
    resolve_checkout_variant_key,
    validate_lemon_squeezy_url,
    validate_sales_rep_code,
)
from .tasks import process_invoice_ocr

logger = logging.getLogger("finance")


def _record_exhausted_nudge(restaurant: Restaurant, exc: QuotaExceeded) -> None:
    """
    Registra `QuotaNudge(EXHAUSTED)` fuera del `transaction.atomic()` revertido por
    `QuotaExceeded` para no perder la telemetría de agotamiento de cuota.
    """
    record_fn = getattr(fair_use, "record_exhausted_nudge", None)
    if callable(record_fn):
        record_fn(restaurant)
        return
    usage = (exc.payload or {}).get("usage") or {}
    period = str(usage.get("period") or current_period())
    used_raw = usage.get("used")
    used = int(used_raw) if used_raw is not None else fair_use.used_invoices(restaurant, period)
    limit_raw = usage.get("limit") if "limit" in usage else fair_use.invoice_limit_for(restaurant)
    if limit_raw is None:
        return
    try:
        QuotaNudge.objects.get_or_create(
            restaurant_id=restaurant.pk,
            period=period,
            threshold=QuotaNudge.Threshold.EXHAUSTED,
            defaults={"used_at_trigger": used, "limit_at_trigger": int(limit_raw)},
        )
    except Exception:
        logger.warning(
            "[FairUse] No se pudo registrar QuotaNudge(EXHAUSTED) post-rollback para restaurant_id=%s.",
            restaurant.pk,
            exc_info=True,
        )


def _compute_uploaded_file_sha256(uploaded_file: Any) -> str:
    """
    Calcula el hash SHA-256 hexadecimal del contenido binario de un archivo subido
    leyendo por chunks (OOM-Safe) y restaura el puntero al inicio (`seek(0)`).
    """
    hasher = hashlib.sha256()
    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)
    try:
        if hasattr(uploaded_file, "chunks"):
            for chunk in uploaded_file.chunks():
                hasher.update(chunk)
        else:
            while True:
                chunk = uploaded_file.read(65536)
                if not chunk:
                    break
                hasher.update(chunk)
    finally:
        if hasattr(uploaded_file, "seek"):
            uploaded_file.seek(0)
    return hasher.hexdigest()


def _find_duplicate_invoice(restaurant: Restaurant, file_sha256: str) -> Invoice | None:
    """
    Busca una factura ya existente para el restaurante con la misma huella binaria
    SHA-256, excluyendo estados `ERROR` para permitir reintentos tras fallo de OCR.
    """
    if not file_sha256:
        return None
    return (
        Invoice.objects.filter(restaurant=restaurant, file_sha256=file_sha256)
        .exclude(status=Invoice.Status.ERROR)
        .order_by("created_at")
        .first()
    )


def _legal_consent_required_response(user: CustomUser | None) -> Response | None:
    """Exige consentimiento Beta + DPA + Anti-HERMES antes de subir documentos."""
    if not bool(getattr(settings, "ENFORCE_LEGAL_CONSENT_ON_UPLOAD", True)):
        return None
    if user is not None and getattr(user, "has_accepted_legal_terms", False):
        return None
    return Response(
        {
            "code": "legal_consent_required",
            "error": (
                "Debes aceptar las condiciones de la Beta Cerrada, el Encargo de Tratamiento (RGPD) "
                "y el deslinde Anti-HERMES antes de subir facturas."
            ),
        },
        status=status.HTTP_403_FORBIDDEN,
    )


def _create_invoice_with_dedup_and_quota(
    *,
    restaurant: Restaurant,
    file_obj: Any,
    file_sha256: str,
    supplier: str,
    source: str,
) -> tuple[Invoice, bool]:
    """
    Serializa subidas concurrentes por tenant (`select_for_update`), aplica
    deduplicación binaria `file_sha256`, reserva cuota Fair Use antes de escribir
    el archivo en storage y limpia cualquier binario huérfano si la transacción
    se revierte tras `invoice.file.save(...)`. Retorna `(invoice, is_duplicate)`.
    """
    invoice: Invoice | None = None
    try:
        with transaction.atomic():
            Restaurant.objects.select_for_update().get(pk=restaurant.pk)
            existing = _find_duplicate_invoice(restaurant, file_sha256)
            if existing is not None:
                return existing, True

            invoice = Invoice.objects.create(
                restaurant=restaurant,
                supplier=supplier,
                status=Invoice.Status.PENDING_OCR,
                source=source,
                file_sha256=file_sha256,
            )
            fair_use.reserve_invoice_processing(invoice)
            file_field = invoice.file
            if file_field is not None:
                file_field.save(file_obj.name, file_obj, save=True)
            return invoice, False
    except BaseException:
        if invoice is not None and invoice.file and invoice.file.name:
            try:
                invoice.file.storage.delete(invoice.file.name)
            except Exception:
                logger.warning(
                    "[Upload] Error limpiando archivo huérfano en storage tras rollback (invoice_id=%s).",
                    invoice.pk,
                    exc_info=True,
                )
        raise


def _build_duplicate_upload_response(
    existing: Invoice,
    file_sha256: str,
    *,
    extra: dict[str, Any] | None = None,
) -> Response:
    """Construye la respuesta HTTP 200 idempotente para archivos duplicados."""
    existing_id = str(existing.id)
    payload: dict[str, Any] = {
        "status": "duplicate",
        "duplicate": True,
        "duplicate_of_id": existing_id,
        "id": existing_id,
        "invoice_id": existing_id,
        "existing_status": existing.status,
        "file_sha256": file_sha256,
        "message": (
            "Este archivo ya fue subido previamente para tu restaurante. "
            "No se ha consumido cuota adicional ni reprocesado el OCR."
        ),
    }
    if extra:
        payload.update(extra)
    return Response(payload, status=status.HTTP_200_OK)


class InvoiceViewSet(viewsets.ModelViewSet):
    """
    ViewSet CRUD estándar para Facturas + acción personalizada de subida OCR.

    Endpoints disponibles:
        GET    /api/v1/finance/invoices/              → listar facturas del restaurante
        POST   /api/v1/finance/invoices/              → crear factura manual
        GET    /api/v1/finance/invoices/{id}/         → detalle de factura
        PUT    /api/v1/finance/invoices/{id}/         → actualizar factura
        DELETE /api/v1/finance/invoices/{id}/         → eliminar factura
        POST   /api/v1/finance/invoices/upload/       → ⭐ SUBIDA OCR ASÍNCRONA
        GET    /api/v1/finance/invoices/{id}/status/  → consultar estado OCR
    """
    serializer_class = InvoiceSerializer
    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def get_queryset(self):
        """Aislamiento por tenant: solo ve sus propias facturas."""
        restaurant = getattr(self.request.user, "get_restaurant", None)
        if not restaurant:
            return Invoice.objects.none()
        return Invoice.objects.filter(
            restaurant=restaurant
        ).prefetch_related("line_items").order_by("-created_at")

    def perform_create(self, serializer):
        restaurant = getattr(self.request.user, "get_restaurant", None)
        if not restaurant:
            raise PermissionDenied("Tu cuenta no tiene un restaurante asociado.")
        serializer.save(restaurant=restaurant)

    @staticmethod
    def _anti_hermes_forbidden_response() -> Response:
        return Response(
            {
                "code": "anti_hermes_immutable",
                "detail": (
                    "Por cumplimiento normativo (Ley Anti-HERMES), las facturas procesadas "
                    "o consolidadas son inmutables y no pueden modificarse ni eliminarse."
                ),
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    @classmethod
    def _anti_hermes_guard(cls, instance: Invoice) -> Response | None:
        if instance.status == Invoice.Status.PROCESSED or instance.is_merged:
            return cls._anti_hermes_forbidden_response()
        if instance.status == Invoice.Status.PROCESSING:
            return Response(
                {
                    "code": "invoice_processing",
                    "detail": (
                        "La factura está siendo procesada por OCR y no puede modificarse ni eliminarse."
                    ),
                },
                status=status.HTTP_409_CONFLICT,
            )
        return None

    def _get_locked_object(self) -> Invoice:
        """
        Obtiene la factura con bloqueo pesimista `SELECT ... FOR UPDATE` dentro de la
        transacción activa para eliminar ventanas TOCTOU entre la verificación
        Anti-HERMES y la mutación/eliminación.
        """
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        lookup_value = self.kwargs.get(lookup_url_kwarg)
        queryset = self.filter_queryset(self.get_queryset())
        try:
            instance = (
                queryset.select_for_update()
                .filter(**{self.lookup_field: lookup_value})
                .first()
            )
        except (TypeError, ValueError, DjangoValidationError):
            instance = None
        if instance is None:
            return self.get_object()
        self.check_object_permissions(self.request, instance)
        return instance

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        try:
            with transaction.atomic():
                instance = self._get_locked_object()
                blocked = self._anti_hermes_guard(instance)
                if blocked is not None:
                    return blocked
                serializer = self.get_serializer(instance, data=request.data, partial=partial)
                serializer.is_valid(raise_exception=True)
                self.perform_update(serializer)
                if getattr(instance, "_prefetched_objects_cache", None):
                    setattr(instance, "_prefetched_objects_cache", {})  # noqa: B010
                return Response(serializer.data)
        except InvoiceImmutabilityError:
            return self._anti_hermes_forbidden_response()

    def destroy(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                instance = self._get_locked_object()
                blocked = self._anti_hermes_guard(instance)
                if blocked is not None:
                    return blocked
                self.perform_destroy(instance)
        except InvoiceImmutabilityError:
            return self._anti_hermes_forbidden_response()
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ──────────────────────────────────────────────────────────────────
    # ACCIÓN ESTRELLA: POST /api/v1/finance/invoices/upload/
    # ──────────────────────────────────────────────────────────────────

    @action(
        detail=False,
        methods=["post"],
        url_path="upload",
        parser_classes=[MultiPartParser, FormParser],
        serializer_class=InvoiceUploadSerializer,
        permission_classes=[permissions.IsAuthenticated, IsOwnerRole, IsProPlan],
        throttle_classes=[InvoiceUploadRateThrottle],
    )
    def upload(self, request):
        """
        Sube un archivo de factura (PDF, JPG, PNG) y despacha el OCR a Celery.

        - Acepta: multipart/form-data con campo `file`
        - Devuelve: 202 Accepted con el `invoice_id` para polling de estado
        - El OCR se procesa en BACKGROUND (no bloquea esta petición HTTP)

        Body (form-data):
            file     → archivo de la factura (requerido)
            supplier → nombre del proveedor (opcional, Gemini lo extraerá)

        Response 202:
            {
                "invoice_id": "uuid",
                "status": "PENDING_OCR",
                "message": "Factura en cola. Consulta /invoices/{id}/status/ para ver el progreso."
            }

        Response 402 (solo con FAIR_USE_ENFORCEMENT=enforce y cuota agotada):
            {
                "code": "fair_use_exceeded",
                "detail": "Has alcanzado el límite de 500 facturas de tu plan PRO...",
                "usage": {"used": 500, "limit": 500, "period": "2026-09", "resets_at": "..."},
                "upgrade": {"target_plan": "ENTERPRISE", "cta_label": "Hablar con ventas", ...}
            }

        Nota: 402 y no 403 porque es una cuota, no un permiso. El frontend debe
        ramificar por `code`, nunca por el texto de `detail`.
        """
        consent_error = _legal_consent_required_response(request.user)
        if consent_error is not None:
            return consent_error

        serializer = InvoiceUploadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        file_obj = serializer.validated_data["file"]
        supplier = serializer.validated_data.get("supplier", "")

        # Verificar que el usuario tiene restaurante asociado
        restaurant = request.user.get_restaurant
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado. Contacta con soporte."},
                status=status.HTTP_403_FORBIDDEN
            )

        # ── Deduplicación binaria SHA-256 pre-OCR + reserva Fair Use ──
        # El hash se calcula en chunks (con seek(0) garantizado) antes de abrir
        # la transacción; dentro de atomic() se serializa por tenant, se rechaza
        # cualquier binario repetido sin consumir cuota ni guardar fichero, y si
        # es nuevo se crea la factura y reserva la cuota atómicamente.
        file_sha256 = _compute_uploaded_file_sha256(file_obj)
        try:
            invoice, is_duplicate = _create_invoice_with_dedup_and_quota(
                restaurant=restaurant,
                file_obj=file_obj,
                file_sha256=file_sha256,
                supplier=supplier,
                source=Invoice.Source.MANUAL,
            )
        except QuotaExceeded as exc:
            _record_exhausted_nudge(restaurant, exc)
            logger.warning(
                "[Upload] Subida rechazada por cuota Fair Use. Restaurante '%s' "
                "(id=%s). Modo=%s.",
                restaurant.name, restaurant.pk, fair_use.get_enforcement_mode(restaurant),
            )
            return Response(exc.payload, status=status.HTTP_402_PAYMENT_REQUIRED)

        if is_duplicate:
            logger.info(
                "[Upload] Factura duplicada detectada por file_sha256=%s para restaurante id=%s "
                "(duplicate_of_id=%s). Sin consumo Fair Use ni despacho OCR.",
                file_sha256[:12],
                restaurant.pk,
                invoice.id,
            )
            return _build_duplicate_upload_response(invoice, file_sha256)

        logger.info(
            f"[Upload] Factura {invoice.id} creada para restaurante '{restaurant.name}'. "
            f"Archivo: {file_obj.name}. Despachando a Celery."
        )

        # ── Despachar tarea OCR a Celery (resiliente ante caídas del broker) ──
        task, dispatched = safe_celery_delay(process_invoice_ocr, str(invoice.id))
        task_id = task.id if dispatched and task else None

        if dispatched:
            logger.info(f"[Upload] Tarea Celery despachada. Task ID: {task_id}")
            message = (
                f"Factura recibida y en cola de procesamiento OCR. "
                f"Consulta GET /api/v1/finance/invoices/{invoice.id}/status/ "
                f"para ver el progreso en tiempo real."
            )
        else:
            logger.warning(f"[Upload] Broker no disponible al crear factura {invoice.id}. Guardada en PENDING_OCR.")
            message = (
                "Factura guardada correctamente. El procesamiento en segundo plano "
                "se ejecutará automáticamente cuando el servicio esté disponible."
            )

        # ── Devolver 202 Accepted inmediatamente ──────────────────────
        return Response(
            {
                "invoice_id": str(invoice.id),
                "task_id": task_id,
                "status": invoice.status,
                "message": message,
            },
            status=status.HTTP_202_ACCEPTED,
        )

    # ──────────────────────────────────────────────────────────────────
    # ACCIÓN DE POLLING: GET /api/v1/finance/invoices/{id}/status/
    # ──────────────────────────────────────────────────────────────────

    @action(detail=True, methods=["get"], url_path="status")
    def invoice_status(self, request, pk=None):
        """
        Consulta el estado actual de procesamiento de una factura.
        El Frontend puede hacer polling cada 2-3 segundos sobre este endpoint.

        Response:
            {
                "invoice_id": "uuid",
                "status": "PENDING_OCR | PROCESSING | PROCESSED | ERROR",
                "supplier": "...",
                "total_amount": "...",
                "ocr_confidence_score": 95.0,
                "ocr_provider": "gemini-flash-lite-latest",
                "line_items_count": 5
            }
        """
        invoice = self.get_object()
        payload = {
            "invoice_id": str(invoice.id),
            "status": invoice.status,
            "supplier": invoice.supplier,
            "invoice_number": invoice.invoice_number,
            "date": invoice.date,
            "total_amount": str(invoice.total_amount) if invoice.total_amount is not None else None,
            "tax_amount": str(invoice.tax_amount) if invoice.tax_amount is not None else None,
            "ocr_confidence_score": invoice.ocr_confidence_score,
            "ocr_provider": invoice.ocr_provider,
            "ocr_error_code": invoice.ocr_error_code,
            "ocr_error_detail": invoice.ocr_error_detail,
            "line_items_count": invoice.line_items.count(),
        }
        if invoice.status == Invoice.Status.ERROR:
            from .tasks import _sanitized_ocr_error

            detail = str(invoice.ocr_error_detail or "").strip()
            if not detail:
                _, detail = _sanitized_ocr_error(invoice.ocr_error_code)
            payload["error"] = detail
        return Response(payload)

    @action(
        detail=False,
        methods=["get"],
        url_path="export",
        permission_classes=[permissions.IsAuthenticated, IsProPlan, IsActivePaidPlan, IsOwnerRole],
        renderer_classes=[JSONRenderer, CSVExportRenderer],
    )
    def export(self, request):
        """
        GET /api/v1/finance/invoices/export/
        Exporta exclusivamente en CSV UTF-8 las facturas PROCESSED y fiscalmente
        conciliables del restaurante. Rechaza explícitamente formatos distintos
        de `csv` (ej. `?format=json`) con HTTP 406.
        Bloqueado durante el periodo de trial (HTTP 403 `trial_export_locked`).
        """
        requested_format = str(
            request.query_params.get("export_format")
            or request.query_params.get("format")
            or "csv"
        ).strip().lower()
        if requested_format != "csv":
            return Response(
                {
                    "code": "unsupported_export_format",
                    "detail": "Este endpoint solo soporta exportación en formato CSV (?format=csv).",
                },
                status=status.HTTP_406_NOT_ACCEPTABLE,
            )

        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        invoices = (
            Invoice.objects.filter(
                restaurant=restaurant,
                status=Invoice.Status.PROCESSED,
                tax_match_status__in=[
                    Invoice.TaxMatchStatus.MATCH,
                    Invoice.TaxMatchStatus.MISSING_RECIPIENT,
                ],
            )
            .order_by("-date", "-created_at")
        )

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow([
            "id",
            "date",
            "supplier",
            "supplier_tax_id",
            "invoice_number",
            "document_type",
            "tax_match_status",
            "subtotal_amount",
            "tax_amount",
            "total_amount",
            "currency",
            "status",
        ])
        for inv in invoices:
            writer.writerow([
                sanitize_csv_cell(inv.id),
                sanitize_csv_cell(inv.date.isoformat() if inv.date else ""),
                sanitize_csv_cell(inv.supplier),
                sanitize_csv_cell(inv.supplier_tax_id),
                sanitize_csv_cell(inv.invoice_number),
                sanitize_csv_cell(inv.document_type),
                sanitize_csv_cell(inv.tax_match_status),
                sanitize_csv_cell(inv.subtotal_amount),
                sanitize_csv_cell(inv.tax_amount),
                sanitize_csv_cell(inv.total_amount),
                sanitize_csv_cell(inv.currency),
                sanitize_csv_cell(inv.status),
            ])

        response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="facturas_conciliadas.csv"'
        return response


# ──────────────────────────────────────────────────────────────────────────────
# ViewSets secundarios (sin cambios)
# ──────────────────────────────────────────────────────────────────────────────

class InventoryItemViewSet(viewsets.ModelViewSet):
    serializer_class = InventoryItemSerializer
    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def get_queryset(self):
        restaurant = getattr(self.request.user, "get_restaurant", None)
        if not restaurant:
            return InventoryItem.objects.none()
        return InventoryItem.objects.filter(restaurant=restaurant)

    def perform_create(self, serializer):
        restaurant = getattr(self.request.user, "get_restaurant", None)
        if not restaurant:
            raise PermissionDenied("Tu cuenta no tiene un restaurante asociado.")
        serializer.save(restaurant=restaurant)


class LaborCostViewSet(viewsets.ModelViewSet):
    serializer_class = LaborCostSerializer
    permission_classes = [permissions.IsAuthenticated, IsOwnerRole | IsAdminSimbionteRole, IsProPlan]

    def get_queryset(self):
        restaurant = getattr(self.request.user, "get_restaurant", None)
        if not restaurant:
            return LaborCost.objects.none()
        return LaborCost.objects.filter(restaurant=restaurant)

    def perform_create(self, serializer):
        restaurant = getattr(self.request.user, "get_restaurant", None)
        if not restaurant:
            raise PermissionDenied("Tu cuenta no tiene un restaurante asociado.")
        serializer.save(restaurant=restaurant)


class WhatsAppInvoiceUploadView(APIView):
    """
    POST /api/v1/finance/invoices/whatsapp-upload/
    Ingesta M2M de facturas enviadas por WhatsApp (vía n8n) con firma HMAC-SHA256,
    validación anti-replay, resolución unívoca E.164, validación de Magic Bytes,
    reserva atómica Fair Use y despacho asíncrono a Celery OCR.

    Soporta:
      - multipart/form-data: `file` + `phone` (+ `supplier` opcional)
      - application/json: `file_base64` + `filename` + `phone` (+ `supplier` opcional)
    """

    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [N8NInternalRateThrottle]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    _MAX_B64_CHARS = 22 * 1024 * 1024  # ~15 MB decodificados en Base64

    @staticmethod
    def _extract_json_uploaded_file(data: dict) -> tuple[SimpleUploadedFile | None, Response | None]:
        raw_b64 = data.get("file_base64")
        raw_filename = data.get("filename")
        if not isinstance(raw_filename, str) or not raw_filename.strip():
            return None, Response(
                {
                    "code": "missing_filename",
                    "file": ["El campo 'filename' es obligatorio cuando se envía 'file_base64'."],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        safe_filename = os.path.basename(raw_filename.strip().replace("\\", "/"))
        if safe_filename in ("", ".", ".."):
            return None, Response(
                {"code": "invalid_filename", "file": ["Nombre de archivo no válido."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(raw_b64, str) or not raw_b64.strip():
            return None, Response(
                {"code": "missing_file_base64", "file": ["El campo 'file_base64' no puede estar vacío."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        b64_clean = raw_b64.strip()
        if b64_clean.startswith("data:") and ";base64," in b64_clean[:128]:
            b64_clean = b64_clean.split(";base64,", 1)[1].strip()

        if len(b64_clean) > WhatsAppInvoiceUploadView._MAX_B64_CHARS:
            return None, Response(
                {
                    "code": "file_too_large",
                    "file": ["El archivo supera el tamaño máximo permitido de 15 MB."],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            decoded_bytes = base64.b64decode(b64_clean, validate=True)
        except (binascii.Error, ValueError):
            return None, Response(
                {
                    "code": "invalid_base64",
                    "file": ["El campo 'file_base64' no contiene Base64 válido."],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        content_type = str(
            data.get("content_type") or data.get("mime_type") or "application/octet-stream"
        ).strip()
        return SimpleUploadedFile(safe_filename, decoded_bytes, content_type=content_type), None

    def post(self, request):
        # Leer request.body ANTES de tocar request.data o request.FILES (RawPostDataException)
        _, auth_error = verify_m2m_hmac_request(request)
        if auth_error is not None:
            return auth_error

        data = request.data if hasattr(request, "data") else {}
        if not isinstance(data, dict) and not hasattr(data, "get"):
            return Response(
                {"code": "invalid_payload", "detail": "Payload no válido."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_phone = data.get("phone") or data.get("whatsapp") or ""
        owner, restaurant, _, phone_error = resolve_owner_and_restaurant_by_phone(
            raw_phone
        )
        if phone_error is not None or owner is None or restaurant is None:
            return phone_error

        if not is_active_pro_or_valid_trial(owner):
            return Response(
                {
                    "error": "Tu suscripción requiere plan PRO para subir facturas por WhatsApp.",
                    "code": "pro_plan_required",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        consent_error = _legal_consent_required_response(owner)
        if consent_error is not None:
            return consent_error

        file_obj = request.FILES.get("file")
        if file_obj is None and "file_base64" in data:
            file_obj, b64_err = self._extract_json_uploaded_file(data)
            if b64_err is not None:
                return b64_err

        if file_obj is None:
            return Response(
                {
                    "code": "missing_file",
                    "file": ["Debes adjuntar 'file' (multipart) o 'file_base64' + 'filename' (JSON)."],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        supplier = str(data.get("supplier") or "").strip()[:255]
        serializer = InvoiceUploadSerializer(data={"file": file_obj, "supplier": supplier})
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated_file = serializer.validated_data["file"]
        validated_supplier = serializer.validated_data.get("supplier", "")
        file_sha256 = _compute_uploaded_file_sha256(validated_file)

        try:
            invoice, is_duplicate = _create_invoice_with_dedup_and_quota(
                restaurant=restaurant,
                file_obj=validated_file,
                file_sha256=file_sha256,
                supplier=validated_supplier,
                source=Invoice.Source.WHATSAPP,
            )
        except QuotaExceeded as exc:
            _record_exhausted_nudge(restaurant, exc)
            logger.warning(
                "[WhatsApp Upload] Subida rechazada por cuota Fair Use. restaurant_id=%s.",
                restaurant.pk,
            )
            return Response(exc.payload, status=status.HTTP_402_PAYMENT_REQUIRED)

        if is_duplicate:
            logger.info(
                "[WhatsApp Upload] Factura duplicada por file_sha256=%s para restaurant_id=%s "
                "(duplicate_of_id=%s). Sin consumo Fair Use ni despacho OCR.",
                file_sha256[:12],
                restaurant.pk,
                invoice.id,
            )
            return _build_duplicate_upload_response(
                invoice,
                file_sha256,
                extra={
                    "source": invoice.source,
                    "quota": fair_use.get_quota_status(restaurant).as_dict(),
                    "restaurant_id": restaurant.id,
                    "restaurant_name": restaurant.name,
                },
            )

        task, dispatched = safe_celery_delay(process_invoice_ocr, str(invoice.id))
        task_id = task.id if dispatched and task else None
        quota_status = fair_use.get_quota_status(restaurant).as_dict()

        return Response(
            {
                "invoice_id": str(invoice.id),
                "task_id": task_id,
                "status": invoice.status,
                "source": invoice.source,
                "quota": quota_status,
                "restaurant_id": restaurant.id,
                "restaurant_name": restaurant.name,
                "message": (
                    "Factura recibida por WhatsApp y en cola de procesamiento OCR. "
                    "Te notificaremos en cuanto finalice la auditoría."
                ),
            },
            status=status.HTTP_202_ACCEPTED,
        )


# ──────────────────────────────────────────────────────────────────────────────
# Billing / Fair Use y Portal de Cliente (Lemon Squeezy)
# ──────────────────────────────────────────────────────────────────────────────

_LS_CUSTOMER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BillingUsageView(APIView):
    """
    GET /api/v1/finance/billing/usage/
    Devuelve la cuota Fair Use del restaurante autenticado (500 docs/mes en PRO).
    """

    permission_classes: ClassVar[list[Any]] = [permissions.IsAuthenticated, IsNotSalesRep]

    def get(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return Response(
                {
                    "error": "Tu cuenta no tiene un restaurante asociado.",
                    "code": "restaurant_not_found",
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(fair_use.get_quota_status(restaurant).as_dict(), status=status.HTTP_200_OK)


class BillingCustomerPortalView(APIView):
    """
    POST /api/v1/finance/billing/customer-portal/
    Solicita a Lemon Squeezy la URL firmada del portal de facturación del cliente.
    """

    permission_classes = [permissions.IsAuthenticated, IsOwnerRole]

    def post(self, request):
        if not bool(getattr(settings, "FEATURE_BILLING_CHECKOUT_ENABLED", False)):
            return Response(
                {
                    "error": "El portal de facturación está deshabilitado durante la Beta Cerrada.",
                    "code": "feature_billing_disabled",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        customer_id = str(getattr(request.user, "lemon_squeezy_customer_id", "") or "").strip()
        if not customer_id or not _LS_CUSTOMER_ID_RE.fullmatch(customer_id):
            return Response(
                {
                    "error": "No existe un perfil de facturación en Lemon Squeezy asociado a esta cuenta.",
                    "code": "missing_customer_id",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        api_key = str(getattr(settings, "LEMON_SQUEEZY_API_KEY", "") or "").strip()
        if not api_key:
            return Response(
                {
                    "error": "La pasarela de facturación no está configurada en el servidor.",
                    "code": "billing_not_configured",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        endpoint = f"https://api.lemonsqueezy.com/v1/customers/{customer_id}"
        try:
            resp = requests.get(
                endpoint,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Accept": "application/vnd.api+json",
                },
                timeout=10,
                allow_redirects=False,
            )
        except requests.RequestException:
            logger.warning(
                "[Billing] Error de red consultando Lemon Squeezy customer portal (user_id=%s).",
                request.user.id,
            )
            return Response(
                {
                    "error": "No se pudo conectar con la pasarela de facturación.",
                    "code": "billing_gateway_error",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        if resp.status_code != 200:
            logger.warning(
                "[Billing] Lemon Squeezy devolvió HTTP %s al consultar portal (user_id=%s).",
                resp.status_code,
                request.user.id,
            )
            return Response(
                {
                    "error": "Error obteniendo el portal de facturación desde la pasarela.",
                    "code": "billing_gateway_error",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        try:
            payload = resp.json()
        except ValueError:
            payload = {}

        raw_portal_url = (
            ((payload.get("data") or {}).get("attributes") or {}).get("urls") or {}
        ).get("customer_portal")
        try:
            portal_url = validate_lemon_squeezy_url(raw_portal_url)
        except LemonSqueezyGatewayError:
            return Response(
                {
                    "error": "La pasarela no devolvió una URL HTTPS válida para el portal.",
                    "code": "invalid_portal_url",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response({"url": portal_url}, status=status.HTTP_200_OK)


class BillingCheckoutRateThrottle(ResilientUserRateThrottle):
    """Rate limit por usuario para creación de sesiones de checkout (20/min)."""

    scope = "billing_checkout"


class BillingCheckoutSessionView(APIView):
    """
    POST /api/v1/finance/billing/checkout-session/
    Genera dinámicamente una sesión de checkout en Lemon Squeezy diferenciando
    el trial de 7 días (mensual/semestral en primer uso) del cobro Día 1 (anual).
    """

    permission_classes: ClassVar[list[Any]] = [permissions.IsAuthenticated, IsOwnerRole]
    throttle_classes: ClassVar[list[Any]] = [BillingCheckoutRateThrottle]

    def post(self, request):
        if not bool(getattr(settings, "FEATURE_BILLING_CHECKOUT_ENABLED", False)):
            return Response(
                {
                    "error": "La pasarela de pagos está deshabilitada durante la Beta Cerrada.",
                    "code": "feature_billing_disabled",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        data = request.data if isinstance(request.data, dict) else None
        if data is None:
            return Response(
                {
                    "error": "El cuerpo de la petición debe ser un objeto JSON válido.",
                    "code": "invalid_payload",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_cycle = data.get("cycle")
        if not isinstance(raw_cycle, str) or raw_cycle.strip().lower() not in VALID_CHECKOUT_CYCLES:
            return Response(
                {
                    "error": "Ciclo de facturación no soportado. Usa monthly, semiannual o annual.",
                    "code": "invalid_billing_cycle",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_skip_trial = data.get("skip_trial", False)
        if raw_skip_trial is None:
            skip_trial = False
        elif isinstance(raw_skip_trial, bool):
            skip_trial = raw_skip_trial
        else:
            return Response(
                {
                    "error": "El parámetro 'skip_trial' debe ser booleano.",
                    "code": "invalid_skip_trial",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            sales_rep_code = validate_sales_rep_code(data.get("sales_rep_code"))
        except (TypeError, ValueError) as exc:
            return Response(
                {
                    "error": str(exc),
                    "code": "invalid_sales_rep_code",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        restaurant = getattr(request.user, "get_restaurant", None)
        raw_tax_id = getattr(restaurant, "tax_id", None) if restaurant is not None else None
        raw_phone = getattr(request.user, "phone", None)

        normalized_tax_id: str | None = None
        if isinstance(raw_tax_id, str) and raw_tax_id.strip():
            try:
                normalized_tax_id = validate_spanish_tax_id(raw_tax_id)
            except DjangoValidationError:
                normalized_tax_id = None

        normalized_phone: str | None = None
        if isinstance(raw_phone, str) and raw_phone.strip():
            try:
                normalized_phone = normalize_e164_phone(raw_phone)
            except ValueError:
                normalized_phone = None

        if restaurant is None or not normalized_tax_id or not normalized_phone:
            return Response(
                {
                    "error": (
                        "Debes completar el CIF/NIF de tu restaurante y tu número de "
                        "WhatsApp antes de activar tu suscripción."
                    ),
                    "code": "onboarding_incomplete",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        used_trial_registry = TrialRegistry.has_used_trial(
            tax_id=normalized_tax_id,
            phone=normalized_phone,
        )
        tax_hash = GuaranteeRefundRegistry.hash_tax_id(normalized_tax_id)
        phone_hash = GuaranteeRefundRegistry.hash_phone(normalized_phone)
        refund_query = Q()
        if tax_hash:
            refund_query |= Q(tax_id_sha256=tax_hash)
        if phone_hash:
            refund_query |= Q(phone_sha256=phone_hash)
        used_guarantee_refund = bool(
            refund_query and GuaranteeRefundRegistry.objects.filter(refund_query).exists()
        )
        has_used_trial = (
            used_trial_registry
            or used_guarantee_refund
            or bool(getattr(request.user, "has_paid_subscription", False))
        )

        is_beta_founder = (
            getattr(request.user, "subscription_status", None)
            == CustomUser.SubscriptionStatus.BETA_FOUNDER
        )
        effective_skip_trial = skip_trial or is_beta_founder

        variant_key, is_trial = resolve_checkout_variant_key(
            raw_cycle,
            has_used_trial=has_used_trial,
            skip_trial=effective_skip_trial,
        )

        try:
            checkout_url = create_checkout_session(
                user_id=request.user.id,
                email=getattr(request.user, "email", "") or "",
                restaurant_id=restaurant.id,
                variant_key=variant_key,
                sales_rep_code=sales_rep_code,
            )
        except LemonSqueezyConfigurationError:
            logger.warning(
                "[Billing] Checkout abortado por configuración incompleta (user_id=%s variant=%s).",
                request.user.id,
                variant_key,
            )
            return Response(
                {
                    "error": "La pasarela de facturación no está configurada en el servidor.",
                    "code": "billing_not_configured",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except LemonSqueezyGatewayError:
            return Response(
                {
                    "error": "No se pudo generar la sesión de pago en la pasarela.",
                    "code": "billing_gateway_error",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(
            {
                "checkout_url": checkout_url,
                "variant_key": variant_key,
                "trial_applied": is_trial,
            },
            status=status.HTTP_200_OK,
        )


# ──────────────────────────────────────────────────────────────────────────────
# Operativa Manual Lean — Cierres Z y Saldos declarados (Anti-HERMES)
# ──────────────────────────────────────────────────────────────────────────────

class _ManualFinanceEntryBaseView(APIView):
    """Base común multi-tenant para registros manuales no auditables fiscalmente."""

    permission_classes: ClassVar[list[Any]] = [permissions.IsAuthenticated, IsOwnerRole, IsProPlan]
    model_class: ClassVar[Any] = None
    serializer_class: ClassVar[Any] = None

    def _get_restaurant_or_403(self, request):
        restaurant = getattr(request.user, "get_restaurant", None)
        if not restaurant:
            return None, Response(
                {"error": "Tu cuenta no tiene un restaurante asociado.", "code": "restaurant_required"},
                status=status.HTTP_403_FORBIDDEN,
            )
        return restaurant, None

    def get(self, request):
        restaurant, err_resp = self._get_restaurant_or_403(request)
        if err_resp is not None:
            return err_resp
        entries = self.model_class.objects.filter(restaurant=restaurant)[:50]
        serializer = self.serializer_class(entries, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        restaurant, err_resp = self._get_restaurant_or_403(request)
        if err_resp is not None:
            return err_resp
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save(restaurant=restaurant, logged_by=request.user)
        return Response(self.serializer_class(instance).data, status=status.HTTP_201_CREATED)


class ManualZCloseListCreateView(_ManualFinanceEntryBaseView):
    """GET / POST /api/v1/finance/manual-z-closes/"""

    model_class = ManualZClose
    serializer_class = ManualZCloseSerializer


class ManualCashBalanceListCreateView(_ManualFinanceEntryBaseView):
    """GET / POST /api/v1/finance/manual-balances/"""

    model_class = ManualCashBalance
    serializer_class = ManualCashBalanceSerializer
