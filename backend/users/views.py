"""
users/views.py
--------------
Vistas de la app users para Simbionte v1.0.

Actualizado para usar CustomUser en lugar del User de Django.
Las referencias a UserProfile han sido eliminadas (el teléfono
ahora vive directamente en CustomUser.phone).
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import logging
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar, cast

from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Client, OAuth2Error
from dj_rest_auth.registration.views import SocialLoginView
from django.conf import settings
from django.contrib.auth.models import update_last_login
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from redis.exceptions import RedisError
from rest_framework import generics, permissions, status, views, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.response import Response

from finance.models import Alert, BankConnection, Invoice, InvoiceImmutabilityError
from finance.services.lemonsqueezy_client import validate_sales_rep_code
from utils.helpers import safe_celery_delay
from utils.m2m_hmac import normalize_e164_phone

from .models import (
    BetaFeedback,
    BetaLead,
    CustomUser,
    GuaranteeRefundRegistry,
    Restaurant,
    TrialRegistry,
    UserFeedback,
)
from .permissions import (
    IsAdminSimbionteRole,
    IsNotSalesRep,
    IsRestaurantOwnerOrReadOnly,
    IsSalesRepRole,
    is_active_pro_or_valid_trial,
)
from .serializers import (
    AcceptLegalTermsSerializer,
    AdminRestaurantSerializer,
    BetaFeedbackSerializer,
    BetaLeadSerializer,
    MeSerializer,
    RegisterSerializer,
    RestaurantSerializer,
    RestaurantSummarySerializer,
    SalesRepConversionItemSerializer,
    UserSerializer,
    fetch_admin_restaurant_metrics,
)
from .throttling import (
    AuthMutationRateThrottle,
    AuthRegisterRateThrottle,
    PublicBurstRateThrottle,
    ResilientAnonRateThrottle,
)
from .validators import normalize_spanish_tax_id, validate_spanish_tax_id

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Autenticación y perfil de usuario
# ---------------------------------------------------------------------------

class RegisterView(generics.CreateAPIView):
    """
    POST /api/users/register/
    Registro de nuevo OWNER con creación atómica de Restaurant.
    """
    queryset = CustomUser.objects.all()
    permission_classes = (permissions.AllowAny,)
    serializer_class = RegisterSerializer

    def get_throttles(self):
        return [AuthRegisterRateThrottle()]


class CompleteRegistrationView(views.APIView):
    """
    POST /api/v1/auth/onboarding/
    Completa los datos del restaurante y contacto (teléfono) para usuarios
    registrados mediante Google SSO u otros proveedores passwordless.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get_throttles(self):
        return [AuthMutationRateThrottle()]

    def post(self, request):
        user: CustomUser = request.user
        if user.role not in (CustomUser.Role.OWNER, CustomUser.Role.ADMIN_SIMBIONTE):
            return Response(
                {"error": "Solo los propietarios pueden registrar o modificar un restaurante."},
                status=status.HTTP_403_FORBIDDEN,
            )

        raw_name = request.data.get("restaurant_name")
        raw_phone = request.data.get("phone")
        raw_tax_id = request.data.get("tax_id")
        raw_name = "" if raw_name is None else raw_name
        raw_phone = "" if raw_phone is None else raw_phone
        raw_tax_id = "" if raw_tax_id is None else raw_tax_id

        if not isinstance(raw_name, str) or not isinstance(raw_phone, str) or not isinstance(raw_tax_id, str):
            return Response({"error": "Formato de datos inválido."}, status=status.HTTP_400_BAD_REQUEST)

        restaurant_name = raw_name.strip()
        raw_phone_stripped = raw_phone.strip()
        raw_tax_id_stripped = raw_tax_id.strip()

        if not restaurant_name:
            return Response(
                {"error": "El nombre del restaurante es obligatorio."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not raw_phone_stripped:
            return Response(
                {"error": "El teléfono es obligatorio para las alertas y órdenes agénticas."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not raw_tax_id_stripped:
            return Response(
                {"error": "El CIF/NIF/NIE del restaurante es obligatorio."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if (
            len(restaurant_name) > 255
            or len(raw_phone_stripped) > 30
            or len(raw_tax_id_stripped) > 50
        ):
            return Response(
                {"error": "Longitud de campo excedida (nombre <= 255, teléfono <= 30, CIF/NIF <= 50)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            phone = normalize_e164_phone(raw_phone_stripped)
        except ValueError:
            return Response(
                {"error": "Formato de teléfono inválido. Debe ser E.164 válido (ej. +34612345678)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            tax_id = validate_spanish_tax_id(raw_tax_id_stripped)
        except ValidationError as exc:
            msg = exc.messages[0] if exc.messages else "CIF/NIF/NIE español inválido."
            return Response({"error": msg}, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                locked_user = CustomUser.objects.select_for_update().get(pk=user.pk)
                if locked_user.role not in (
                    CustomUser.Role.OWNER,
                    CustomUser.Role.ADMIN_SIMBIONTE,
                ):
                    return Response(
                        {"error": "Solo los propietarios pueden registrar o modificar un restaurante."},
                        status=status.HTTP_403_FORBIDDEN,
                    )

                if CustomUser.objects.filter(phone=phone).exclude(pk=locked_user.pk).exists():
                    return Response(
                        {"error": "Ya existe una cuenta registrada con ese número de teléfono."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                existing_restaurant = (
                    Restaurant.objects.select_for_update()
                    .filter(owner=locked_user)
                    .first()
                )
                if existing_restaurant is not None:
                    current_raw = (existing_restaurant.tax_id or "").strip()
                    current_normalized = (
                        normalize_spanish_tax_id(current_raw) if current_raw else None
                    )
                    if tax_id != current_normalized:
                        lock_reason = existing_restaurant.get_tax_id_lock_reason()
                        if lock_reason is not None:
                            return Response(
                                {"error": lock_reason},
                                status=status.HTTP_400_BAD_REQUEST,
                            )

                if Restaurant.objects.filter(tax_id=tax_id).exclude(owner=locked_user).exists():
                    return Response(
                        {"error": "Ya existe un restaurante registrado con ese CIF/NIF."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                locked_user.phone = phone
                locked_user.save(update_fields=["phone"])

                if (
                    request.data.get("accept_beta_terms_and_dpa") is True
                    and request.data.get("accept_anti_hermes_disclaimer") is True
                ):
                    raw_ver = str(request.data.get("legal_terms_version") or "").strip()[:32]
                    locked_user.mark_legal_terms_accepted(version=raw_ver)

                if existing_restaurant is None:
                    restaurant = Restaurant.objects.create(
                        owner=locked_user,
                        name=restaurant_name,
                        phone=phone,
                        tax_id=tax_id,
                        is_pro=locked_user.is_pro,
                    )
                else:
                    existing_restaurant.name = restaurant_name
                    existing_restaurant.phone = phone
                    existing_restaurant.tax_id = tax_id
                    existing_restaurant.is_pro = locked_user.is_pro
                    existing_restaurant.save(
                        update_fields=["name", "phone", "tax_id", "is_pro"]
                    )
                    restaurant = existing_restaurant
        except IntegrityError as exc:
            err_text = str(exc).lower()
            if (
                "phone" in err_text
                or CustomUser.objects.filter(phone=phone).exclude(pk=user.pk).exists()
            ):
                return Response(
                    {"error": "Ya existe una cuenta registrada con ese número de teléfono."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {"error": "Ya existe un restaurante registrado con ese CIF/NIF."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        locked_user.refresh_from_db()
        restaurant.refresh_from_db()

        return Response(
            {
                "status": "ok",
                "message": "Perfil de restaurante completado con éxito",
                "restaurant": RestaurantSummarySerializer(restaurant).data,
                "user": MeSerializer(locked_user).data,
            },
            status=status.HTTP_200_OK,
        )


class ChangePasswordView(views.APIView):
    """POST /api/users/change-password/"""
    permission_classes = [permissions.IsAuthenticated]

    def get_throttles(self):
        return [AuthMutationRateThrottle()]

    def post(self, request):
        user: CustomUser = request.user
        old_password = request.data.get("old_password")
        new_password = request.data.get("new_password")

        if not old_password or not new_password:
            return Response(
                {"error": "Se requieren 'old_password' y 'new_password'"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not user.check_password(old_password):
            return Response(
                {"error": "Contraseña antigua incorrecta"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            validate_password(new_password, user)
        except ValidationError as e:
            return Response(
                {"error": e.messages},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(new_password)
        user.save(update_fields=["password"])
        return Response({"status": "Contraseña actualizada correctamente"})


class MeView(generics.RetrieveAPIView):
    """GET /api/v1/auth/me/"""
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MeSerializer

    def get_object(self):
        return self.request.user


class AcceptLegalTermsView(views.APIView):
    """POST /api/v1/auth/accept-legal-terms/ → Persiste consentimiento Beta, DPA RGPD y Anti-HERMES."""

    permission_classes = [permissions.IsAuthenticated]

    def get_throttles(self):
        return [AuthMutationRateThrottle()]

    def post(self, request):
        serializer = AcceptLegalTermsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        user: CustomUser = request.user
        with transaction.atomic():
            locked_user = CustomUser.objects.select_for_update().get(pk=user.pk)
            locked_user.mark_legal_terms_accepted(version=validated.get("version") or "")
        return Response(MeSerializer(locked_user).data, status=status.HTTP_200_OK)


class UpdateProfileView(views.APIView):
    """GET | PATCH /api/users/me/"""
    permission_classes = [permissions.IsAuthenticated]

    def get_throttles(self):
        return [AuthMutationRateThrottle()]

    def get(self, request):
        serializer = UserSerializer(request.user)
        return Response(serializer.data)

    def patch(self, request):
        user: CustomUser = request.user
        serializer = UserSerializer(user, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def put(self, request):
        user: CustomUser = request.user
        serializer = UserSerializer(user, data=request.data, partial=False)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# ---------------------------------------------------------------------------
# Restaurante (Tenant)
# ---------------------------------------------------------------------------

def _anti_hermes_restaurant_delete_forbidden_response() -> Response:
    return Response(
        {
            "code": "anti_hermes_immutable",
            "error": (
                "Por cumplimiento normativo (Ley Anti-HERMES), no es posible eliminar "
                "un restaurante que contiene facturas procesadas o consolidadas."
            ),
        },
        status=status.HTTP_403_FORBIDDEN,
    )


class RestaurantViewSet(viewsets.ModelViewSet):
    """
    /api/users/restaurant/
    CRUD del restaurant del usuario autenticado (solo su propio tenant).
    """
    serializer_class = RestaurantSerializer
    permission_classes = [permissions.IsAuthenticated, IsNotSalesRep, IsRestaurantOwnerOrReadOnly]

    def get_queryset(self):
        user = cast(CustomUser, self.request.user)
        return Restaurant.objects.filter(
            Q(owner=user) | Q(staff_members=user)
        ).select_related("owner").distinct()

    def perform_create(self, serializer):
        user = cast(CustomUser, self.request.user)
        if user.role not in (CustomUser.Role.OWNER, CustomUser.Role.ADMIN_SIMBIONTE):
            raise PermissionDenied("Solo los propietarios pueden crear restaurantes.")
        if Restaurant.objects.filter(owner=user).exists():
            raise DRFValidationError({"detail": "Tu cuenta ya tiene un restaurante asociado."})
        try:
            serializer.save(owner=user)
        except IntegrityError as exc:
            raise DRFValidationError({"detail": "Ya existe un restaurante con ese CIF/NIF."}) from exc

    def perform_update(self, serializer):
        try:
            serializer.save()
        except IntegrityError as exc:
            raise DRFValidationError({"detail": "Ya existe un restaurante con ese CIF/NIF."}) from exc

    def destroy(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                return super().destroy(request, *args, **kwargs)
        except InvoiceImmutabilityError:
            return _anti_hermes_restaurant_delete_forbidden_response()


# ---------------------------------------------------------------------------
# Webhook de Lemon Squeezy (Merchant of Record)
# ---------------------------------------------------------------------------

_LS_ACTIVE_STATUSES = frozenset({"active", "on_trial"})
_LS_INACTIVE_STATUSES = frozenset({"past_due", "unpaid", "paused", "expired"})
_LS_WEBHOOK_IDEMPOTENCY_TTL = 86400


def _parse_ls_datetime(raw_value: Any) -> datetime.datetime | None:
    """Parsea un timestamp ISO de Lemon Squeezy y lo normaliza a UTC aware."""
    if isinstance(raw_value, datetime.datetime):
        dt = raw_value
    elif isinstance(raw_value, str) and raw_value.strip():
        dt = parse_datetime(raw_value.strip())
    else:
        return None
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, datetime.UTC)
    return dt


def _resolve_inactive_subscription_status(event_name: str, ls_status: str) -> str:
    """Mapea eventos o estados inactivos de Lemon Squeezy a SubscriptionStatus."""
    if event_name == "subscription_expired" or ls_status == "expired":
        return CustomUser.SubscriptionStatus.EXPIRED
    if ls_status in ("past_due", "unpaid"):
        return CustomUser.SubscriptionStatus.PAST_DUE
    return CustomUser.SubscriptionStatus.CANCELLED


def _extract_order_amount_cents(attributes: dict[str, Any]) -> Decimal | None:
    """Extrae el importe (`total` o `subtotal`) de un payload `order_created` de Lemon Squeezy."""
    raw_amount = attributes.get("total")
    if raw_amount is None:
        raw_amount = attributes.get("subtotal")
    if raw_amount is None or isinstance(raw_amount, bool):
        return None
    try:
        return Decimal(str(raw_amount).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _is_cancelled_still_active(attributes: dict[str, Any]) -> bool:
    """
    En Lemon Squeezy, una suscripción 'cancelled' conserva el periodo pagado
    únicamente si `ends_at` es una fecha futura respecto a `timezone.now()`.
    """
    parsed = _parse_ls_datetime(attributes.get("ends_at"))
    if parsed is None:
        return False
    return parsed > timezone.now()


def _register_ls_webhook_idempotency(keys: list[str]) -> bool:
    """Registra atómicamente claves de idempotencia; devuelve False si alguna ya existía."""
    added_keys: list[str] = []
    try:
        for key in keys:
            if not cache.add(key, True, timeout=_LS_WEBHOOK_IDEMPOTENCY_TTL):
                if added_keys:
                    cache.delete_many(added_keys)
                return False
            added_keys.append(key)
        return True
    except (RedisError, OSError) as exc:
        logger.warning("[LemonSqueezy Webhook] Error registrando idempotencia en caché: %s", exc)
        return True


def _release_ls_webhook_idempotency(keys: list[str]) -> None:
    """Libera claves de idempotencia cuando el webhook falla antes de completar la transacción."""
    try:
        cache.delete_many(keys)
    except (RedisError, OSError) as exc:
        logger.warning("[LemonSqueezy Webhook] Error liberando idempotencia en caché: %s", exc)


def _revoke_restaurant_bank_connections(restaurant: Restaurant) -> None:
    """
    Kill-Switch PSD2: revoca en GoCardless/Plaid todas las conexiones bancarias
    activas del restaurante y desactiva/limpia NORMA43 sin abortar ante fallos remotos.
    """
    from finance.services.banking.factory import get_bank_adapter
    from finance.tasks import _scrub_revoked_connection

    connections = list(
        BankConnection.objects.filter(restaurant=restaurant).filter(
            Q(is_active=True) | ~Q(status=BankConnection.Status.DISCONNECTED)
        )
    )
    for conn in connections:
        if conn.provider == BankConnection.Provider.NORMA43:
            _scrub_revoked_connection(conn)
            continue
        try:
            adapter = get_bank_adapter(conn.provider)
            adapter.revoke_connection(conn)
        except Exception:
            logger.exception(
                "[LemonSqueezy Kill-Switch] Fallo revocando conexión bancaria id=%s provider=%s",
                conn.pk,
                conn.provider,
            )
        finally:
            _scrub_revoked_connection(conn)


class LemonSqueezyWebhookView(views.APIView):
    """
    POST /api/v1/auth/webhooks/lemon-squeezy/

    Procesa eventos de Lemon Squeezy para activar/desactivar el plan PRO/ENTERPRISE
    bajo Opción A Blindada (SEC-06, idempotencia, anti-takeover, Kill-Switch PSD2).
    """

    permission_classes = [permissions.AllowAny]

    @staticmethod
    def _resolve_subscription_plan(custom_data: dict[str, Any], attrs: dict[str, Any]) -> str:
        candidates = (
            str(custom_data.get("plan") or ""),
            str(attrs.get("variant_name") or ""),
            str(attrs.get("product_name") or ""),
        )
        if any("enterprise" in val.lower() for val in candidates):
            return "ENTERPRISE"
        return "PRO"

    @staticmethod
    def _find_user(
        custom_data: dict[str, Any],
        attrs: dict[str, Any],
        subscription_id: str,
        customer_id: str,
    ) -> tuple[CustomUser | None, bool]:
        user_id = custom_data.get("user_id")
        restaurant_id = custom_data.get("restaurant_id")
        user_email = attrs.get("user_email")

        if user_id:
            try:
                user = CustomUser.objects.filter(id=int(user_id)).first()
                if user is not None:
                    return user, True
            except (ValueError, TypeError) as err:
                logger.debug("[LemonSqueezy Webhook] user_id no numérico (%r): %s", user_id, err)

        if restaurant_id:
            try:
                user = CustomUser.objects.filter(restaurant__id=int(restaurant_id)).first()
                if user is not None:
                    return user, False
            except (ValueError, TypeError) as err:
                logger.debug("[LemonSqueezy Webhook] restaurant_id no numérico (%r): %s", restaurant_id, err)

        if subscription_id:
            user = CustomUser.objects.filter(lemon_squeezy_subscription_id=subscription_id).first()
            if user is not None:
                return user, False

        if customer_id:
            user = CustomUser.objects.filter(lemon_squeezy_customer_id=customer_id).first()
            if user is not None:
                return user, False

        if user_email and isinstance(user_email, str):
            cleaned_email = user_email.strip()
            if cleaned_email:
                user = CustomUser.objects.filter(email__iexact=cleaned_email).first()
                if user is not None:
                    return user, False

        return None, False

    @classmethod
    def _can_deactivate_user(
        cls,
        user: CustomUser,
        *,
        matched_by_user_id: bool,
        subscription_id: str,
        customer_id: str = "",
    ) -> bool:
        """
        Anti-Takeover: si el usuario ya tiene `lemon_squeezy_subscription_id`
        o `lemon_squeezy_customer_id` asociados y no se resolvió por `custom_data.user_id`,
        rechaza conflictos o ausencia total de identificadores coincidentes; permite si
        al menos un identificador poblado coincide y no hay conflicto.
        """
        if matched_by_user_id:
            return True
        if cls._has_billing_identity_conflict(
            user,
            matched_by_user_id=matched_by_user_id,
            customer_id=customer_id,
            subscription_id=subscription_id,
        ):
            return False
        stored_sub_id = (user.lemon_squeezy_subscription_id or "").strip()
        stored_cust_id = (user.lemon_squeezy_customer_id or "").strip()
        if (stored_sub_id or stored_cust_id) and not subscription_id and not customer_id:
            return False
        return True

    @staticmethod
    def _has_billing_identity_conflict(
        user: CustomUser,
        *,
        matched_by_user_id: bool,
        customer_id: str,
        subscription_id: str,
    ) -> bool:
        """
        Anti-Takeover en activación sin `custom_data.user_id`:
        impide que un webhook resuelto por email/atributo active o modifique un
        usuario ya vinculado a otro `customer_id` o `subscription_id`.
        """
        if matched_by_user_id:
            return False
        stored_cust_id = (user.lemon_squeezy_customer_id or "").strip()
        if stored_cust_id and customer_id and stored_cust_id != customer_id:
            return True
        stored_sub_id = (user.lemon_squeezy_subscription_id or "").strip()
        if stored_sub_id and subscription_id and stored_sub_id != subscription_id:
            return True
        if stored_cust_id and not customer_id and (not stored_sub_id or subscription_id != stored_sub_id):
            return True
        if stored_sub_id and not subscription_id and (not stored_cust_id or customer_id != stored_cust_id):
            return True
        return False

    @staticmethod
    def _apply_billing_metadata(
        user: CustomUser,
        *,
        matched_by_user_id: bool,
        customer_id: str,
        subscription_id: str,
        sales_rep_code: str,
        renews_at: Any,
        update_fields: list[str],
    ) -> None:
        if renews_at:
            parsed_renews_at = _parse_ls_datetime(renews_at)
            if parsed_renews_at is not None:
                user.subscription_renews_at = parsed_renews_at
                update_fields.append("subscription_renews_at")

        stored_cust_id = (user.lemon_squeezy_customer_id or "").strip()
        if customer_id and stored_cust_id != customer_id:
            if not matched_by_user_id and stored_cust_id:
                logger.warning(
                    "[LemonSqueezy Webhook] Bloqueada sobrescritura de customer_id para user_id=%s.",
                    user.pk,
                )
            else:
                collision = (
                    CustomUser.objects.filter(lemon_squeezy_customer_id=customer_id)
                    .exclude(pk=user.pk)
                    .exists()
                )
                if collision:
                    logger.warning(
                        "[LemonSqueezy Webhook] Colisión de customer_id detectada; se omite para user_id=%s.",
                        user.pk,
                    )
                else:
                    user.lemon_squeezy_customer_id = customer_id
                    update_fields.append("lemon_squeezy_customer_id")

        stored_sub_id = (user.lemon_squeezy_subscription_id or "").strip()
        if subscription_id and stored_sub_id != subscription_id:
            if not matched_by_user_id and stored_sub_id:
                logger.warning(
                    "[LemonSqueezy Webhook] Bloqueada sobrescritura de subscription_id para user_id=%s.",
                    user.pk,
                )
            else:
                user.lemon_squeezy_subscription_id = subscription_id
                update_fields.append("lemon_squeezy_subscription_id")

        if sales_rep_code and user.sales_rep_code != sales_rep_code:
            user.sales_rep_code = sales_rep_code
            update_fields.append("sales_rep_code")

    @staticmethod
    def _sync_restaurant_pro(user: CustomUser, is_pro: bool) -> Restaurant | None:
        restaurant = getattr(user, "get_restaurant", None)
        if restaurant is not None and restaurant.is_pro != is_pro:
            restaurant.is_pro = is_pro
            restaurant.save(update_fields=["is_pro"])
        return restaurant

    def post(self, request):
        secret_str = str(getattr(settings, "LEMON_SQUEEZY_WEBHOOK_SECRET", "") or "").strip()
        if not secret_str:
            return Response(
                {"error": "Webhook secret no configurado en el servidor"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        secret = secret_str.encode("utf-8")
        signature = str(request.headers.get("X-Signature", "") or "").strip().lower()
        payload = request.body

        mac = hmac.new(secret, msg=payload, digestmod=hashlib.sha256).hexdigest()
        if not signature or not hmac.compare_digest(mac.encode("utf-8"), signature.encode("utf-8")):
            return Response({"error": "Firma inválida"}, status=status.HTTP_403_FORBIDDEN)

        data = request.data if isinstance(request.data, dict) else {}
        meta = data.get("meta", {}) if isinstance(data.get("meta"), dict) else {}
        event_name = str(meta.get("event_name") or request.headers.get("X-Event-Name") or "").strip()

        payload_sha256 = hashlib.sha256(payload).hexdigest()
        idempotency_keys = [f"ls_webhook:sha256:{payload_sha256}"]
        webhook_id = str(meta.get("webhook_id") or "").strip()
        if webhook_id:
            idempotency_keys.append(f"ls_webhook:wid:{webhook_id}")
        if not _register_ls_webhook_idempotency(idempotency_keys):
            return Response({"status": "duplicate"}, status=status.HTTP_200_OK)

        try:
            data_obj = data.get("data", {}) if isinstance(data.get("data"), dict) else {}
            data_type = str(data_obj.get("type") or "").strip().lower()
            data_id = str(data_obj.get("id") or "").strip()
            attributes = data_obj.get("attributes", {}) if isinstance(data_obj.get("attributes"), dict) else {}
            custom_data = meta.get("custom_data", {}) if isinstance(meta.get("custom_data"), dict) else {}

            ls_status = str(attributes.get("status") or "").strip().lower()
            customer_id = str(attributes.get("customer_id") or "").strip()
            if data_type == "subscriptions" or event_name.startswith("subscription_"):
                subscription_id = str(attributes.get("subscription_id") or data_id or "").strip()
            else:
                subscription_id = str(attributes.get("subscription_id") or "").strip()
            sales_rep_code = str(custom_data.get("sales_rep_code") or "").strip()[:64]

            user, matched_by_user_id = self._find_user(custom_data, attributes, subscription_id, customer_id)

            if event_name in ("subscription_created", "subscription_updated", "order_created"):
                if not user:
                    logger.warning(
                        "[LemonSqueezy Webhook] Usuario no encontrado para evento=%s data_id=%s",
                        event_name,
                        data_id or "N/A",
                    )
                    return Response({"status": "success"}, status=status.HTTP_200_OK)

                with transaction.atomic():
                    user = CustomUser.objects.select_for_update().get(pk=user.pk)
                    should_activate: bool | None
                    metadata_only_order = False
                    if event_name in ("subscription_created", "subscription_updated"):
                        if ls_status in _LS_ACTIVE_STATUSES:
                            should_activate = True
                        elif ls_status == "cancelled":
                            if user.subscription_status == CustomUser.SubscriptionStatus.ON_TRIAL:
                                should_activate = False
                            else:
                                should_activate = None if _is_cancelled_still_active(attributes) else False
                        else:
                            should_activate = False
                    else:
                        if ls_status in ("refunded", "failed", "void"):
                            should_activate = False
                        elif ls_status in ("", "paid", "active", "on_trial"):
                            order_amount = _extract_order_amount_cents(attributes)
                            if (
                                user.subscription_status == CustomUser.SubscriptionStatus.ON_TRIAL
                                or ls_status == "on_trial"
                                or order_amount is None
                                or order_amount <= 0
                            ):
                                should_activate = None
                                metadata_only_order = True
                            else:
                                should_activate = True
                        else:
                            should_activate = False

                    if should_activate is True:
                        if self._has_billing_identity_conflict(
                            user,
                            matched_by_user_id=matched_by_user_id,
                            customer_id=customer_id,
                            subscription_id=subscription_id,
                        ):
                            logger.warning(
                                "[LemonSqueezy Webhook] Bloqueada activación anti-takeover user_id=%s event=%s data_id=%s",
                                user.id,
                                event_name,
                                data_id or "N/A",
                            )
                            return Response({"status": "success"}, status=status.HTTP_200_OK)

                        target_plan = self._resolve_subscription_plan(custom_data, attributes)
                        is_trial_event = ls_status == "on_trial"
                        if (
                            is_trial_event
                            and user.has_paid_subscription
                            and user.subscription_status == CustomUser.SubscriptionStatus.ACTIVE
                        ):
                            logger.warning(
                                "[LemonSqueezy Webhook] Evento on_trial ignorado: usuario ya tiene suscripción activa de pago user_id=%s event=%s",
                                user.id,
                                event_name,
                            )
                            return Response({"status": "success"}, status=status.HTTP_200_OK)

                        was_on_trial = user.subscription_status == CustomUser.SubscriptionStatus.ON_TRIAL
                        user.is_pro = True
                        user.subscription_plan = target_plan
                        if is_trial_event:
                            user.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
                            user.trial_ends_at = (
                                _parse_ls_datetime(attributes.get("trial_ends_at"))
                                or _parse_ls_datetime(attributes.get("renews_at"))
                            )
                        else:
                            user.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
                            user.trial_ends_at = None
                            user.beta_expires_at = None
                            user.beta_monthly_invoice_limit = None
                            if not user.has_paid_subscription:
                                user.has_paid_subscription = True
                        update_fields = [
                            "is_pro",
                            "subscription_plan",
                            "subscription_status",
                            "trial_ends_at",
                            "beta_expires_at",
                            "beta_monthly_invoice_limit",
                        ]
                        if not is_trial_event and user.has_paid_subscription:
                            update_fields.append("has_paid_subscription")
                        self._apply_billing_metadata(
                            user,
                            matched_by_user_id=matched_by_user_id,
                            customer_id=customer_id,
                            subscription_id=subscription_id,
                            sales_rep_code=sales_rep_code,
                            renews_at=attributes.get("renews_at"),
                            update_fields=update_fields,
                        )
                        user.save(update_fields=update_fields)
                        restaurant = self._sync_restaurant_pro(user, True)
                        if is_trial_event:
                            TrialRegistry.record_trial(
                                tax_id=getattr(restaurant, "tax_id", None),
                                phone=(getattr(user, "phone", None) or "").strip()
                                or getattr(restaurant, "phone", None),
                                subscription_id=subscription_id,
                            )
                        elif was_on_trial and restaurant is not None:
                            active_plaid_ids = list(
                                BankConnection.objects.filter(
                                    restaurant=restaurant,
                                    provider=BankConnection.Provider.PLAID,
                                    is_active=True,
                                ).values_list("id", flat=True)
                            )
                            if active_plaid_ids:
                                BankConnection.objects.filter(id__in=active_plaid_ids).update(cursor=None)
                                from finance.tasks import sync_transactions_task

                                for conn_id in active_plaid_ids:
                                    transaction.on_commit(
                                        lambda cid=conn_id: safe_celery_delay(sync_transactions_task, cid)
                                    )
                        logger.info(
                            "[LemonSqueezy Webhook] Suscripción (%s, status=%s) activada para user_id=%s event=%s data_id=%s",
                            target_plan,
                            user.subscription_status,
                            user.id,
                            event_name,
                            data_id or "N/A",
                        )
                    elif should_activate is False:
                        if not self._can_deactivate_user(
                            user,
                            matched_by_user_id=matched_by_user_id,
                            subscription_id=subscription_id,
                            customer_id=customer_id,
                        ):
                            logger.warning(
                                "[LemonSqueezy Webhook] Bloqueada desactivación anti-takeover user_id=%s event=%s data_id=%s",
                                user.id,
                                event_name,
                                data_id or "N/A",
                            )
                            return Response({"status": "success"}, status=status.HTTP_200_OK)
                        user.is_pro = False
                        user.subscription_plan = "FREE"
                        user.subscription_status = _resolve_inactive_subscription_status(
                            event_name, ls_status
                        )
                        user.trial_ends_at = None
                        update_fields = [
                            "is_pro",
                            "subscription_plan",
                            "subscription_status",
                            "trial_ends_at",
                        ]
                        self._apply_billing_metadata(
                            user,
                            matched_by_user_id=matched_by_user_id,
                            customer_id=customer_id,
                            subscription_id=subscription_id,
                            sales_rep_code=sales_rep_code,
                            renews_at=None,
                            update_fields=update_fields,
                        )
                        user.save(update_fields=update_fields)
                        self._sync_restaurant_pro(user, False)
                        logger.info(
                            "[LemonSqueezy Webhook] Suscripción desactivada (status=%s) para user_id=%s event=%s data_id=%s",
                            ls_status or "empty",
                            user.id,
                            event_name,
                            data_id or "N/A",
                        )
                    else:
                        if not self._has_billing_identity_conflict(
                            user,
                            matched_by_user_id=matched_by_user_id,
                            customer_id=customer_id,
                            subscription_id=subscription_id,
                        ):
                            if metadata_only_order:
                                update_fields = []
                            else:
                                user.subscription_status = CustomUser.SubscriptionStatus.CANCELLED
                                user.trial_ends_at = None
                                update_fields = ["subscription_status", "trial_ends_at"]
                            self._apply_billing_metadata(
                                user,
                                matched_by_user_id=matched_by_user_id,
                                customer_id=customer_id,
                                subscription_id=subscription_id,
                                sales_rep_code=sales_rep_code,
                                renews_at=attributes.get("renews_at"),
                                update_fields=update_fields,
                            )
                            if update_fields:
                                user.save(update_fields=update_fields)

            elif event_name in ("subscription_cancelled", "subscription_expired"):
                if not user:
                    logger.warning(
                        "[LemonSqueezy Webhook] Usuario no encontrado para cancelación event=%s data_id=%s",
                        event_name,
                        data_id or "N/A",
                    )
                    return Response({"status": "success"}, status=status.HTTP_200_OK)

                restaurant_to_revoke: Restaurant | None = None
                with transaction.atomic():
                    user = CustomUser.objects.select_for_update().get(pk=user.pk)
                    if not self._can_deactivate_user(
                        user,
                        matched_by_user_id=matched_by_user_id,
                        subscription_id=subscription_id,
                        customer_id=customer_id,
                    ):
                        logger.warning(
                            "[LemonSqueezy Webhook] Bloqueada cancelación anti-takeover para user_id=%s event=%s data_id=%s",
                            user.id,
                            event_name,
                            data_id or "N/A",
                        )
                        return Response({"status": "success"}, status=status.HTTP_200_OK)

                    keep_grace = (
                        event_name == "subscription_cancelled"
                        and user.subscription_status != CustomUser.SubscriptionStatus.ON_TRIAL
                        and _is_cancelled_still_active(attributes)
                    )
                    if keep_grace:
                        user.subscription_status = CustomUser.SubscriptionStatus.CANCELLED
                        user.trial_ends_at = None
                        user.save(update_fields=["subscription_status", "trial_ends_at"])
                    else:
                        user.is_pro = False
                        user.subscription_plan = "FREE"
                        user.subscription_status = _resolve_inactive_subscription_status(
                            event_name, ls_status
                        )
                        user.trial_ends_at = None
                        user.save(
                            update_fields=[
                                "is_pro",
                                "subscription_plan",
                                "subscription_status",
                                "trial_ends_at",
                            ]
                        )
                        revoked_restaurant = self._sync_restaurant_pro(user, False)
                        if event_name == "subscription_expired" and revoked_restaurant is not None:
                            restaurant_to_revoke = revoked_restaurant

                if restaurant_to_revoke is not None:
                    _revoke_restaurant_bank_connections(restaurant_to_revoke)
                logger.info(
                    "[LemonSqueezy Webhook] Suscripción %s para user_id=%s event=%s data_id=%s",
                    "marcada en periodo de gracia" if keep_grace else "cancelada/expirada",
                    user.id,
                    event_name,
                    data_id or "N/A",
                )

            elif event_name in ("order_refunded", "subscription_payment_refunded"):
                if not user:
                    logger.warning(
                        "[LemonSqueezy Webhook] Usuario no encontrado para reembolso event=%s data_id=%s",
                        event_name,
                        data_id or "N/A",
                    )
                    return Response({"status": "success"}, status=status.HTTP_200_OK)

                if event_name == "subscription_payment_refunded" or data_type == "subscription-invoices":
                    raw_order_id = attributes.get("order_id") or attributes.get("identifier") or data_id
                else:
                    raw_order_id = data_id or attributes.get("order_id") or attributes.get("identifier")
                order_id = str(raw_order_id or "").strip()[:128]
                with transaction.atomic():
                    user = CustomUser.objects.select_for_update().get(pk=user.pk)
                    if not self._can_deactivate_user(
                        user,
                        matched_by_user_id=matched_by_user_id,
                        subscription_id=subscription_id,
                        customer_id=customer_id,
                    ):
                        logger.warning(
                            "[LemonSqueezy Webhook] Bloqueado reembolso anti-takeover para user_id=%s event=%s data_id=%s",
                            user.id,
                            event_name,
                            data_id or "N/A",
                        )
                        return Response({"status": "success"}, status=status.HTTP_200_OK)

                    user.is_pro = False
                    user.subscription_plan = "FREE"
                    user.subscription_status = CustomUser.SubscriptionStatus.CANCELLED
                    user.trial_ends_at = None
                    user.save(
                        update_fields=[
                            "is_pro",
                            "subscription_plan",
                            "subscription_status",
                            "trial_ends_at",
                        ]
                    )
                    restaurant = self._sync_restaurant_pro(user, False)

                    tax_hash = GuaranteeRefundRegistry.hash_tax_id(getattr(restaurant, "tax_id", None))
                    phone_hash = GuaranteeRefundRegistry.hash_phone(
                        (getattr(user, "phone", None) or "").strip()
                        or getattr(restaurant, "phone", None)
                    )
                    restaurant_id = restaurant.id if restaurant is not None else None
                    if order_id:
                        GuaranteeRefundRegistry.objects.get_or_create(
                            order_id=order_id,
                            defaults={
                                "tax_id_sha256": tax_hash,
                                "phone_sha256": phone_hash,
                                "restaurant_id": restaurant_id,
                                "user_id": user.id,
                            },
                        )
                    else:
                        GuaranteeRefundRegistry.objects.get_or_create(
                            user_id=user.id,
                            restaurant_id=restaurant_id,
                            order_id="",
                            defaults={
                                "tax_id_sha256": tax_hash,
                                "phone_sha256": phone_hash,
                            },
                        )

                if restaurant is not None:
                    _revoke_restaurant_bank_connections(restaurant)

                logger.info(
                    "[LemonSqueezy Webhook] Reembolso procesado (Kill-Switch PSD2) user_id=%s order_id=%s",
                    user.id,
                    order_id or "N/A",
                )

            return Response({"status": "success"}, status=status.HTTP_200_OK)
        except Exception:
            _release_ls_webhook_idempotency(idempotency_keys)
            raise


# ---------------------------------------------------------------------------
# Panel de administración interno (/frontend-admin)
# ---------------------------------------------------------------------------

class AdminRestaurantViewSet(viewsets.ModelViewSet):
    """
    /api/users/admin/users/
    Gestión de restaurantes desde el panel interno de Simbionte.
    """
    queryset = Restaurant.objects.select_related("owner").order_by("-created_at")
    permission_classes = [permissions.IsAdminUser | IsAdminSimbionteRole]
    serializer_class = AdminRestaurantSerializer

    @transaction.atomic
    def perform_destroy(self, instance: Any):
        if isinstance(instance, Restaurant):
            user = instance.owner
            instance.delete()
            if hasattr(user, "delete"):
                user.delete()
        else:
            super().perform_destroy(instance)

    def destroy(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                return super().destroy(request, *args, **kwargs)
        except InvoiceImmutabilityError:
            return _anti_hermes_restaurant_delete_forbidden_response()

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        items = list(page if page is not None else queryset)
        ctx = {
            **self.get_serializer_context(),
            "metrics_by_restaurant_id": fetch_admin_restaurant_metrics(items),
        }
        serializer = self.get_serializer(items, many=True, context=ctx)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        ctx = {
            **self.get_serializer_context(),
            "metrics_by_restaurant_id": fetch_admin_restaurant_metrics([instance]),
        }
        serializer = self.get_serializer(instance, context=ctx)
        return Response(serializer.data)

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        base_obj: Any = self.get_object()
        instance = (
            Restaurant.objects.select_for_update()
            .select_related("owner")
            .get(pk=base_obj.pk)
        )
        data = request.data if isinstance(request.data, dict) else {}
        raw_status = (
            data.get("status")
            if str(data.get("status") or "").strip() != ""
            else data.get("subscription_status")
        )
        has_status = str(raw_status or "").strip() != ""
        has_plan = (
            "subscription_plan" in data
            and str(data.get("subscription_plan") or "").strip() != ""
        )

        owner = (
            CustomUser.objects.select_for_update().get(pk=instance.owner_id)
            if instance.owner_id
            else None
        )

        has_beta_fields = any(
            k in data for k in ("beta_days", "beta_expires_at", "beta_monthly_invoice_limit")
        )

        if has_status or has_plan:
            new_status = str(raw_status or "").strip().upper() if has_status else ""
            new_plan = str(data.get("subscription_plan") or "").strip() if has_plan else ""
            new_plan_upper = new_plan.upper()

            if new_plan_upper in ("OPERACIONES", "ENTERPRISE"):
                explicit_plan: str | None = "ENTERPRISE"
            elif new_plan in ("Simbionte PRO",) or new_plan_upper == "PRO":
                explicit_plan = "PRO"
            elif new_plan in ("Beta Sandbox",) or new_plan_upper in ("SANDBOX", "FREE"):
                explicit_plan = "FREE"
            else:
                explicit_plan = None

            current_plan = getattr(owner, "subscription_plan", "FREE") if owner else "FREE"
            resolved_plan = explicit_plan if explicit_plan is not None else current_plan

            if new_status in ("CANCELED", "CANCELLED", "EXPIRED", "FREE") or (
                not new_status and explicit_plan == "FREE"
            ):
                instance.is_pro = False
                instance.save(update_fields=["is_pro"])
                if owner:
                    owner.is_pro = False
                    owner.subscription_plan = "FREE"
                    if new_status == "EXPIRED":
                        owner.subscription_status = CustomUser.SubscriptionStatus.EXPIRED
                    elif new_status == "FREE":
                        owner.subscription_status = CustomUser.SubscriptionStatus.FREE
                    else:
                        owner.subscription_status = CustomUser.SubscriptionStatus.CANCELLED
                    owner.trial_ends_at = None
                    owner.save(
                        update_fields=[
                            "is_pro",
                            "subscription_plan",
                            "subscription_status",
                            "trial_ends_at",
                        ]
                    )
            elif new_status == "TRIAL":
                instance.is_pro = True
                instance.save(update_fields=["is_pro"])
                if owner:
                    owner.is_pro = True
                    owner.subscription_plan = resolved_plan if resolved_plan != "FREE" else "PRO"
                    owner.subscription_status = CustomUser.SubscriptionStatus.ON_TRIAL
                    if owner.trial_ends_at is None:
                        owner.trial_ends_at = timezone.now() + datetime.timedelta(days=7)
                    owner.has_paid_subscription = False
                    owner.save(
                        update_fields=[
                            "is_pro",
                            "subscription_plan",
                            "subscription_status",
                            "trial_ends_at",
                            "has_paid_subscription",
                        ]
                    )
            elif new_status == "BETA_FOUNDER":
                instance.is_pro = True
                instance.save(update_fields=["is_pro"])
                if owner:
                    owner.is_pro = True
                    owner.subscription_plan = "PRO"
                    owner.subscription_status = CustomUser.SubscriptionStatus.BETA_FOUNDER
                    owner.trial_ends_at = None
                    owner.has_paid_subscription = False
                    raw_beta_days = data.get("beta_days")
                    raw_beta_expires = data.get("beta_expires_at")
                    if raw_beta_expires:
                        parsed_exp = _parse_ls_datetime(raw_beta_expires)
                        if parsed_exp is not None:
                            owner.beta_expires_at = parsed_exp
                    elif raw_beta_days is not None:
                        try:
                            days_int = max(1, min(365, int(raw_beta_days)))
                            owner.beta_expires_at = timezone.now() + datetime.timedelta(days=days_int)
                        except (TypeError, ValueError):
                            pass
                    elif owner.beta_expires_at is None or owner.beta_expires_at <= timezone.now():
                        owner.beta_expires_at = timezone.now() + datetime.timedelta(days=60)
                    if "beta_monthly_invoice_limit" in data:
                        raw_limit = data.get("beta_monthly_invoice_limit")
                        if raw_limit in (None, ""):
                            owner.beta_monthly_invoice_limit = None
                        else:
                            try:
                                owner.beta_monthly_invoice_limit = max(1, int(raw_limit))
                            except (TypeError, ValueError):
                                pass
                    owner.save(
                        update_fields=[
                            "is_pro",
                            "subscription_plan",
                            "subscription_status",
                            "trial_ends_at",
                            "has_paid_subscription",
                            "beta_expires_at",
                            "beta_monthly_invoice_limit",
                        ]
                    )
            elif new_status == "ACTIVE":
                instance.is_pro = True
                instance.save(update_fields=["is_pro"])
                if owner:
                    owner.is_pro = True
                    owner.subscription_plan = resolved_plan if resolved_plan != "FREE" else "PRO"
                    owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
                    owner.trial_ends_at = None
                    owner.beta_expires_at = None
                    owner.beta_monthly_invoice_limit = None
                    owner.has_paid_subscription = True
                    owner.save(
                        update_fields=[
                            "is_pro",
                            "subscription_plan",
                            "subscription_status",
                            "trial_ends_at",
                            "beta_expires_at",
                            "beta_monthly_invoice_limit",
                            "has_paid_subscription",
                        ]
                    )
            elif not new_status and explicit_plan in ("PRO", "ENTERPRISE"):
                instance.is_pro = True
                instance.save(update_fields=["is_pro"])
                if owner:
                    owner.is_pro = True
                    owner.subscription_plan = explicit_plan
                    if owner.subscription_status in (
                        CustomUser.SubscriptionStatus.ON_TRIAL,
                        CustomUser.SubscriptionStatus.BETA_FOUNDER,
                    ):
                        owner.save(update_fields=["is_pro", "subscription_plan"])
                    else:
                        owner.subscription_status = CustomUser.SubscriptionStatus.ACTIVE
                        owner.trial_ends_at = None
                        owner.beta_expires_at = None
                        owner.beta_monthly_invoice_limit = None
                        owner.has_paid_subscription = True
                        owner.save(
                            update_fields=[
                                "is_pro",
                                "subscription_plan",
                                "subscription_status",
                                "trial_ends_at",
                                "beta_expires_at",
                                "beta_monthly_invoice_limit",
                                "has_paid_subscription",
                            ]
                        )
        elif has_beta_fields and owner and owner.subscription_status == CustomUser.SubscriptionStatus.BETA_FOUNDER:
            updated_beta_fields: list[str] = ["has_paid_subscription"]
            owner.has_paid_subscription = False
            raw_beta_expires = data.get("beta_expires_at")
            raw_beta_days = data.get("beta_days")
            if raw_beta_expires:
                parsed_exp = _parse_ls_datetime(raw_beta_expires)
                if parsed_exp is not None:
                    owner.beta_expires_at = parsed_exp
                    updated_beta_fields.append("beta_expires_at")
            elif raw_beta_days is not None:
                try:
                    days_int = max(1, int(raw_beta_days))
                    owner.beta_expires_at = timezone.now() + datetime.timedelta(days=days_int)
                    updated_beta_fields.append("beta_expires_at")
                except (TypeError, ValueError):
                    pass
            if "beta_monthly_invoice_limit" in data:
                raw_limit = data.get("beta_monthly_invoice_limit")
                if raw_limit in (None, ""):
                    owner.beta_monthly_invoice_limit = None
                else:
                    try:
                        owner.beta_monthly_invoice_limit = max(1, int(raw_limit))
                    except (TypeError, ValueError):
                        pass
                updated_beta_fields.append("beta_monthly_invoice_limit")
            owner.save(update_fields=updated_beta_fields)

        return super().partial_update(request, *args, **kwargs)


class AdminStatsView(views.APIView):
    """GET /api/users/admin/stats/"""
    permission_classes = [permissions.IsAdminUser | IsAdminSimbionteRole]

    def get(self, request):
        active_rests = list(
            Restaurant.objects.filter(
                is_pro=True,
                owner__subscription_status=CustomUser.SubscriptionStatus.ACTIVE,
                owner__has_paid_subscription=True,
            ).select_related("owner")
        )
        usuarios_activos = len(active_rests)
        mrr_actual = sum(
            249 if (rest.owner and rest.owner.subscription_plan == "ENTERPRISE") else 149
            for rest in active_rests
        )

        total_restaurants = Restaurant.objects.count()
        canceled_subs = Restaurant.objects.filter(
            owner__subscription_status__in=[
                CustomUser.SubscriptionStatus.CANCELLED,
                CustomUser.SubscriptionStatus.EXPIRED,
            ]
        ).count()

        churn_rate = "0%"
        if total_restaurants > 0:
            churn_calc = (canceled_subs / total_restaurants) * 100
            churn_rate = f"{churn_calc:.1f}%"

        recent_restaurants = Restaurant.objects.select_related("owner").order_by("-created_at")[:5]
        recent_users_data = []
        for r in recent_restaurants:
            owner = r.owner
            sub_status = owner.subscription_status if owner else CustomUser.SubscriptionStatus.FREE
            if sub_status == CustomUser.SubscriptionStatus.BETA_FOUNDER:
                row_status = "BETA_FOUNDER"
            elif sub_status == CustomUser.SubscriptionStatus.ON_TRIAL:
                row_status = "TRIAL"
            elif sub_status == CustomUser.SubscriptionStatus.EXPIRED:
                row_status = "EXPIRED"
            elif sub_status in (
                CustomUser.SubscriptionStatus.CANCELLED,
                CustomUser.SubscriptionStatus.PAST_DUE,
            ):
                row_status = "CANCELED"
            else:
                row_status = "ACTIVE" if r.is_pro else "FREE"

            if sub_status == CustomUser.SubscriptionStatus.BETA_FOUNDER:
                plan_label = "Beta Fundadores"
            elif owner and owner.subscription_plan == "ENTERPRISE":
                plan_label = "Operaciones / Grupos"
            elif r.is_pro:
                plan_label = "Simbionte PRO"
            else:
                plan_label = "Sandbox"

            recent_users_data.append(
                {
                    "id": r.id,
                    "restaurant": r.name,
                    "plan": plan_label,
                    "owner_name": owner.full_name if owner else "Sin propietario",
                    "email": owner.email if owner else "N/A",
                    "phone": (owner.phone or "") if owner else "",
                    "status": row_status,
                    "created_at": r.created_at.isoformat() if hasattr(r, "created_at") and r.created_at else "",
                }
            )

        from ai_core.models import TokenUsageLog

        now = timezone.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        ai_agg = TokenUsageLog.objects.filter(created_at__gte=month_start).aggregate(
            ai_calls_month=Count("id"),
            ai_cost_eur_month=Coalesce(Sum("cost_eur"), Decimal("0.000000")),
            sum_input_tokens=Coalesce(Sum("input_tokens"), 0),
            sum_cached_tokens=Coalesce(Sum("cached_tokens"), 0),
            avg_latency_ms=Avg("latency_ms"),
        )
        ai_calls_month = int(ai_agg["ai_calls_month"] or 0)
        ai_cost_eur_month = round(float(ai_agg["ai_cost_eur_month"] or 0), 4)
        global_cap_eur = float(
            getattr(settings, "BETA_GLOBAL_MONTHLY_AI_CAP_EUR", Decimal("15.00")) or Decimal("15.00")
        )
        global_ai_cap_pct = (
            round((ai_cost_eur_month / global_cap_eur) * 100.0, 1) if global_cap_eur > 0 else 0.0
        )
        sum_input = int(ai_agg["sum_input_tokens"] or 0)
        sum_cached = int(ai_agg["sum_cached_tokens"] or 0)
        cache_hit_rate_pct = round((sum_cached / sum_input) * 100.0, 1) if sum_input > 0 else 0.0
        avg_latency = ai_agg["avg_latency_ms"]
        ocr_errors_7d = Invoice.objects.filter(
            status=Invoice.Status.ERROR,
            created_at__gte=now - datetime.timedelta(days=7),
        ).count()
        fiscal_risk_count = Alert.objects.filter(
            type=Alert.AlertType.FRAUD_DETECTED,
            is_dismissed=False,
        ).count()
        waste_detected_count = Alert.objects.filter(
            type=Alert.AlertType.MERMA_RISK,
            is_dismissed=False,
        ).count()

        beta_qs = Restaurant.objects.filter(
            owner__subscription_status=CustomUser.SubscriptionStatus.BETA_FOUNDER
        )
        beta_cohort_summary = {
            "total_beta_locals": beta_qs.count(),
            "active_beta_locals": beta_qs.filter(
                is_pro=True,
                owner__beta_expires_at__gt=now,
            ).count(),
            "expiring_soon_15d": beta_qs.filter(
                is_pro=True,
                owner__beta_expires_at__gt=now,
                owner__beta_expires_at__lte=now + datetime.timedelta(days=15),
            ).count(),
            "pending_legal_consent": beta_qs.filter(
                Q(owner__legal_terms_accepted_at__isnull=True)
                | Q(owner__dpa_accepted_at__isnull=True)
                | Q(owner__anti_hermes_disclaimed_at__isnull=True)
            ).count(),
        }

        return Response({
            "kpis": {
                "mrr_actual": mrr_actual,
                "usuarios_activos": usuarios_activos,
                "churn_rate": churn_rate,
                "ltv_promedio": "N/A",
            },
            "recent_users": recent_users_data,
            "telemetry": {
                "ai_calls_month": ai_calls_month,
                "ai_cost_eur_month": ai_cost_eur_month,
                "global_ai_cap_eur": global_cap_eur,
                "global_ai_cap_pct": global_ai_cap_pct,
                "cache_hit_rate_pct": cache_hit_rate_pct,
                "ocr_errors_7d": ocr_errors_7d,
                "fiscal_risk_count": fiscal_risk_count,
                "waste_detected_count": waste_detected_count,
                "ai_avg_response_time": (
                    f"{int(round(avg_latency))} ms" if avg_latency is not None else "0 ms"
                ),
            },
            "beta_cohort_summary": beta_cohort_summary,
        })


# ---------------------------------------------------------------------------
# Captura de Leads (/frontend-sandbox)
# ---------------------------------------------------------------------------

class _PublicBetaLeadSerializer(BetaLeadSerializer):
    """Evita UniqueValidator en el endpoint público para impedir enumeración de teléfonos."""

    class Meta(BetaLeadSerializer.Meta):
        extra_kwargs = {
            "whatsapp": {"validators": []},
        }


class BetaLeadCaptureView(views.APIView):
    """
    POST /api/users/leads/capture/
    Captura leads desde el simulador del /frontend-sandbox.
    """
    permission_classes = [permissions.AllowAny]

    def get_throttles(self):
        return [PublicBurstRateThrottle()]

    def post(self, request):
        serializer = _PublicBetaLeadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated = dict(serializer.validated_data)
        whatsapp = validated.pop("whatsapp")
        try:
            with transaction.atomic():
                BetaLead.objects.get_or_create(whatsapp=whatsapp, defaults=validated)
        except IntegrityError:
            pass
        return Response(
            {"status": "Lead capturado exitosamente"},
            status=status.HTTP_201_CREATED,
        )


class BetaLeadViewSet(viewsets.ModelViewSet):
    """
    /api/users/admin/leads/
    Listado y gestión de leads desde el panel interno.
    """
    queryset = BetaLead.objects.all().order_by("-created_at")
    serializer_class = BetaLeadSerializer
    permission_classes = [permissions.IsAdminUser | IsAdminSimbionteRole]


class BetaFeedbackViewSet(viewsets.ModelViewSet):
    """
    /api/users/feedback/
    Feedback del simulador.
    Permite creación pública (POST), pero restringe lectura/modificación/borrado a Staff/Admin.
    """
    queryset = BetaFeedback.objects.all().order_by("-created_at")
    serializer_class = BetaFeedbackSerializer

    def get_throttles(self):
        if self.action == "create":
            return [PublicBurstRateThrottle()]
        return super().get_throttles()

    def get_permissions(self):
        if self.action == "create":
            return [permissions.AllowAny()]
        return [(permissions.IsAdminUser | IsAdminSimbionteRole)()]


class UserFeedbackView(views.APIView):
    """
    POST /api/v1/auth/user-feedback/
    Registra el feedback del modal 'Danos tu opinión' del usuario autenticado
    y despacha un email a info@simbionte.net de forma asíncrona vía Celery.
    """
    permission_classes = [permissions.IsAuthenticated, IsNotSalesRep]

    def post(self, request):
        from .serializers import UserFeedbackSerializer
        from .tasks import send_feedback_email_task

        serializer = UserFeedbackSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        # Guardar en DB vinculado al usuario autenticado
        feedback = cast(UserFeedback, serializer.save(user=request.user))

        # Despachar email de notificación a Celery con resiliencia ante caídas del broker
        from utils.helpers import safe_celery_delay
        safe_celery_delay(send_feedback_email_task, feedback.id)

        return Response(
            {"status": "Feedback registrado. ¡Gracias por tu opinión!", "id": feedback.id},
            status=status.HTTP_201_CREATED,
        )


class AdminUserFeedbackView(views.APIView):
    """
    GET /api/v1/auth/admin/user-feedback/
    Lista para el panel admin todos los feedbacks enviados por clientes Beta autenticados.
    """

    permission_classes = [permissions.IsAdminUser | IsAdminSimbionteRole]

    def get(self, request):
        from .serializers import AdminUserFeedbackSerializer

        queryset = (
            UserFeedback.objects.select_related("user", "user__restaurant")
            .prefetch_related("user__workplaces")
            .order_by("-created_at")
        )
        serializer = AdminUserFeedbackSerializer(queryset, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

# ---------------------------------------------------------------------------
# Google Social Login via dj-rest-auth
# ---------------------------------------------------------------------------


class SimbionteGoogleOAuth2Adapter(GoogleOAuth2Adapter):
    """
    Adaptador Google OAuth2 endurecido para flujos API-only con dj-rest-auth:
    1. Marca `did_fetch_access_token = True` cuando el token proviene del canje
       directo de `code` por TLS contra Google (OIDC Core 1.0 §3.1.3.7).
    2. Si la decodificación de `id_token` falla pero existe `access_token`,
       hace fallback a `_fetch_user_info(token.token)` antes de abortar.
    3. Traduce cualquier `OAuth2Error` en `DRFValidationError` (HTTP 400) para
       evitar errores HTTP 500 no manejados en producción.
    """

    def complete_login(self, request, app, token, **kwargs):
        response = kwargs.get("response")
        req_data = getattr(request, "data", None)
        client_sent_tokens = bool(
            (isinstance(req_data, dict) and (req_data.get("access_token") or req_data.get("id_token")))
            or getattr(request, "POST", {}).get("access_token")
            or getattr(request, "POST", {}).get("id_token")
        )
        fetched_from_google_code_exchange = bool(
            not client_sent_tokens
            and isinstance(response, dict)
            and "access_token" in response
            and (
                getattr(request, "_simbionte_oauth_has_code", False)
                or (isinstance(req_data, dict) and str(req_data.get("code") or "").strip())
            )
        )
        self.did_fetch_access_token = fetched_from_google_code_exchange

        try:
            return super().complete_login(request, app, token, **kwargs)
        except (OAuth2Error, KeyError, ValueError, TypeError) as primary_exc:
            last_exc: Exception = primary_exc
            has_id_token = isinstance(response, dict) and bool(response.get("id_token"))
            access_token = getattr(token, "token", None)
            if has_id_token and access_token:
                try:
                    data = self._fetch_user_info(access_token)
                    return self.get_provider().sociallogin_from_response(request, data)
                except (OAuth2Error, KeyError, ValueError, TypeError) as fallback_exc:
                    last_exc = fallback_exc

            logger.warning(
                "[Google OAuth] Error validando credenciales de Google: %s",
                last_exc,
            )
            raise DRFValidationError(
                {
                    "detail": (
                        "No se pudo validar la credencial de Google OAuth. "
                        "Verifica la configuración de cliente o intenta de nuevo."
                    )
                }
            ) from last_exc


class GoogleLoginView(SocialLoginView):
    adapter_class = SimbionteGoogleOAuth2Adapter
    client_class = OAuth2Client
    _validated_callback_url: str | None = None

    def get_throttles(self):
        return [AuthMutationRateThrottle(), ResilientAnonRateThrottle()]

    @property
    def callback_url(self) -> str:
        if self._validated_callback_url:
            return self._validated_callback_url
        return getattr(
            settings,
            "GOOGLE_AUTH_CALLBACK_URL",
            "http://localhost:3000/api/auth/callback/google",
        ).strip().rstrip("/")

    def post(self, request, *args, **kwargs):
        data = request.data if isinstance(request.data, dict) else {}
        code_val = str(data.get("code") or "").strip()
        access_token_val = str(data.get("access_token") or "").strip()
        id_token_val = str(data.get("id_token") or "").strip()

        if code_val and (access_token_val or id_token_val):
            return Response(
                {"detail": "No se permite enviar code junto con access_token o id_token."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_req = getattr(request, "_request", request)
        raw_req._simbionte_oauth_has_code = bool(
            code_val and not access_token_val and not id_token_val
        )
        requested_cb = data.get("callback_url") if isinstance(request.data, dict) else None
        if requested_cb is not None:
            if not isinstance(requested_cb, str) or not requested_cb.strip():
                return Response(
                    {"callback_url": ["El callback_url indicado no es válido."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            raw_cb = requested_cb.strip()
            normalized_cb = raw_cb.rstrip("/")
            allowed_callbacks = {
                url.strip().rstrip("/")
                for url in getattr(settings, "GOOGLE_AUTH_ALLOWED_CALLBACKS", [])
                if isinstance(url, str) and url.strip()
            }
            default_cb = getattr(settings, "GOOGLE_AUTH_CALLBACK_URL", "").strip().rstrip("/")
            if default_cb:
                allowed_callbacks.add(default_cb)
            if normalized_cb not in allowed_callbacks:
                logger.warning("[Google OAuth] Callback no autorizado rechazado: %s", normalized_cb)
                return Response(
                    {"callback_url": ["Callback URL de Google OAuth no autorizado."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            self._validated_callback_url = raw_cb
        else:
            self._validated_callback_url = None
        return super().post(request, *args, **kwargs)

    def login(self):
        super().login()
        user_obj = getattr(self, "user", None)
        if user_obj is not None:
            update_last_login(CustomUser, user_obj)


# ---------------------------------------------------------------------------
# Webhook M2M WhatsApp <-> n8n (Fase 5: Omnicanalidad Bidireccional)
# ---------------------------------------------------------------------------

class N8NWhatsAppChatWebhookView(views.APIView):
    """
    POST /api/v1/auth/webhooks/n8n-whatsapp-chat/
    Endpoint M2M autenticado con HMAC-SHA256 + timestamp + nonce anti-replay
    y resolución unívoca por teléfono canónico E.164.
    """

    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get_throttles(self):
        from .throttling import N8NInternalRateThrottle

        return [N8NInternalRateThrottle()]

    def post(self, request):
        if not bool(getattr(settings, "FEATURE_CFO_CHAT_ENABLED", False)):
            return Response(
                {
                    "error": "El Chat CFO IA se habilitará próximamente.",
                    "code": "feature_cfo_chat_disabled",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        from ai_core.serializers import CFOChatRequestSerializer
        from ai_core.services.llm_agent import (
            CFOLLMAgent,
            ChatMessage,
            MessageRole,
            SimulationNotAllowed,
        )
        from ai_core.services.llm_client import LLMProviderError
        from ai_core.services.rag_service import TenantIsolationError
        from ai_core.services.token_budget import AIBudgetExceededError
        from utils.m2m_hmac import (
            resolve_owner_and_restaurant_by_phone,
            verify_m2m_hmac_request,
        )

        # Leer request.body ANTES de tocar request.data
        _, auth_error = verify_m2m_hmac_request(request)
        if auth_error is not None:
            return auth_error

        if not isinstance(request.data, dict):
            return Response(
                {"error": "El cuerpo JSON debe ser un objeto.", "code": "invalid_payload"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_phone = request.data.get("phone") or request.data.get("whatsapp") or ""
        owner, restaurant, _, phone_error = resolve_owner_and_restaurant_by_phone(
            raw_phone
        )
        if phone_error is not None or owner is None or restaurant is None:
            return phone_error

        if not is_active_pro_or_valid_trial(owner):
            return Response(
                {
                    "error": "Esta función requiere el plan Simbionte PRO.",
                    "code": "pro_plan_required",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        chat_payload = {
            "message": request.data.get("message", ""),
            "history": request.data.get("history") if request.data.get("history") is not None else [],
        }
        serializer = CFOChatRequestSerializer(data=chat_payload)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        history_turns = [
            ChatMessage(
                role=MessageRole.USER if turn["role"] == "user" else MessageRole.ASSISTANT,
                content=turn["content"],
            )
            for turn in validated.get("history", [])
        ]

        agent = CFOLLMAgent()
        try:
            cfo_resp = agent.chat(
                user_message=validated["message"],
                context=restaurant.id,
                conversation_history=history_turns,
                actor_role=owner.role,
                thinking=False,
                strict_abstention=True,
            )
        except TenantIsolationError as exc:
            return Response(
                {"error": "tenant_isolation_error", "detail": str(exc)},
                status=status.HTTP_403_FORBIDDEN,
            )
        except AIBudgetExceededError as exc:
            return Response(
                {
                    "error": "budget_cap_exceeded",
                    "code": "budget_cap_exceeded",
                    "detail": str(exc),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except SimulationNotAllowed as exc:
            return Response(
                {"error": "ai_unavailable", "detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except LLMProviderError:
            return Response(
                {
                    "error": "ai_provider_error",
                    "detail": "Error temporal comunicando con el proveedor de IA.",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        raw_cta = (
            cfo_resp.metadata.get("missing_data_cta")
            if isinstance(cfo_resp.metadata, dict)
            else None
        )
        missing_data_cta = None
        if isinstance(raw_cta, dict):
            frontend_url = (
                getattr(settings, "FRONTEND_APP_URL", "")
                or getattr(settings, "FRONTEND_URL", "https://app.simbionte.net")
                or "https://app.simbionte.net"
            ).rstrip("/")
            route = str(raw_cta.get("route") or "").strip()
            abs_url = f"{frontend_url}{route}" if route.startswith("/") else (route or frontend_url)
            missing_data_cta = {
                "label": raw_cta.get("label", ""),
                "route": route,
                "url": abs_url,
            }

        return Response(
            {
                "message": cfo_resp.message,
                "abstained": cfo_resp.abstained,
                "missing_data_cta": missing_data_cta,
                "citations": cfo_resp.citations,
                "is_fiscal_auditable": cfo_resp.is_fiscal_auditable,
                "grounding_violation": cfo_resp.grounding_violation,
                "latency_ms": cfo_resp.latency_ms,
                "restaurant_id": restaurant.id,
                "restaurant_name": restaurant.name,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Panel Comercial Externo (SALES_REP) — Sin PII (Zero Trust / GDPR)
# ---------------------------------------------------------------------------

class SalesRepConversionsView(views.APIView):
    """
    GET /api/v1/auth/sales-rep/conversions/
    Devuelve métricas agregadas y conversiones anonimizadas (sin PII) atribuidas
    al código comercial del representante autenticado.
    - SALES_REP: filtro estricto e inalterable por `request.user.assigned_sales_rep_code`.
    - ADMIN_SIMBIONTE: puede consultar todos los referidos o filtrar opcionalmente por `?rep=CODE`.
    """

    permission_classes: ClassVar[list[Any]] = [
        permissions.IsAuthenticated,
        IsSalesRepRole | IsAdminSimbionteRole,
    ]

    def get(self, request):
        user: CustomUser = request.user
        is_admin = user.role == CustomUser.Role.ADMIN_SIMBIONTE

        if is_admin:
            raw_rep = request.query_params.get("rep")
            try:
                validated_rep = validate_sales_rep_code(raw_rep)
            except (TypeError, ValueError) as exc:
                return Response(
                    {
                        "error": str(exc),
                        "code": "invalid_sales_rep_code",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            target_code = validated_rep or ""
            if target_code:
                owners_qs = CustomUser.objects.filter(
                    role=CustomUser.Role.OWNER,
                    sales_rep_code=target_code,
                )
            else:
                owners_qs = CustomUser.objects.filter(
                    role=CustomUser.Role.OWNER,
                    sales_rep_code__gt="",
                )
        else:
            # SALES_REP jamás puede anular su filtro vía query params
            target_code = (getattr(user, "assigned_sales_rep_code", "") or "").strip()
            if not target_code:
                return Response(
                    {
                        "sales_rep_code": "",
                        "total_referred": 0,
                        "on_trial_count": 0,
                        "active_paid_count": 0,
                        "cancelled_count": 0,
                        "conversions": [],
                    },
                    status=status.HTTP_200_OK,
                )
            owners_qs = CustomUser.objects.filter(
                role=CustomUser.Role.OWNER,
                sales_rep_code=target_code,
            )

        owners = list(owners_qs.select_related("restaurant").order_by("-date_joined"))

        on_trial_count = 0
        active_paid_count = 0
        cancelled_count = 0
        items: list[dict[str, Any]] = []

        for owner in owners:
            rest = getattr(owner, "restaurant", None)
            restaurant_ref = f"LOCAL-{rest.id:04d}" if rest is not None else f"LOCAL-U{owner.id:04d}"
            created_at = (
                rest.created_at
                if rest is not None and getattr(rest, "created_at", None) is not None
                else owner.date_joined
            )
            sub_status = owner.subscription_status
            has_paid = bool(owner.has_paid_subscription)

            if sub_status == CustomUser.SubscriptionStatus.ON_TRIAL:
                on_trial_count += 1
            elif sub_status == CustomUser.SubscriptionStatus.ACTIVE and has_paid:
                active_paid_count += 1
            elif sub_status in (
                CustomUser.SubscriptionStatus.CANCELLED,
                CustomUser.SubscriptionStatus.EXPIRED,
            ):
                cancelled_count += 1

            items.append(
                {
                    "restaurant_ref": restaurant_ref,
                    "subscription_status": sub_status,
                    "has_paid_subscription": has_paid,
                    "subscription_plan": owner.subscription_plan,
                    "sales_rep_code": owner.sales_rep_code,
                    "created_at": created_at,
                }
            )

        serialized_items = SalesRepConversionItemSerializer(items, many=True).data
        return Response(
            {
                "sales_rep_code": target_code,
                "total_referred": len(items),
                "on_trial_count": on_trial_count,
                "active_paid_count": active_paid_count,
                "cancelled_count": cancelled_count,
                "conversions": serialized_items,
            },
            status=status.HTTP_200_OK,
        )



