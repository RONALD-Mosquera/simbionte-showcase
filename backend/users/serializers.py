"""
users/serializers.py
---------------------
Serializadores de la app users para Simbionte v1.0.

Incluye:
  - CustomTokenObtainPairSerializer: JWT con claim 'role' y 'restaurant_id'.
  - UserSerializer: Datos públicos del usuario autenticado.
  - RegisterSerializer: Registro de nuevo OWNER con Restaurant.
  - RestaurantSerializer: Datos del Tenant.
  - AdminRestaurantSerializer: Gestión desde /frontend-admin.
  - BetaLeadSerializer / BetaFeedbackSerializer: Captura desde /frontend-sandbox.
"""

from __future__ import annotations

import datetime
import logging
import math
import secrets
import string
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from utils.m2m_hmac import normalize_e164_phone

from .models import BetaFeedback, BetaLead, CustomUser, Restaurant, UserFeedback
from .validators import normalize_spanish_tax_id, validate_spanish_tax_id

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# JWT Personalizado — Incluye rol y restaurant_id en el token
# ---------------------------------------------------------------------------

class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """
    Extiende el JWT para incluir el rol y el restaurant_id del usuario.

    El frontend (/frontend, /frontend-admin) usa estos claims para:
      - Hacer routing condicional sin llamadas adicionales a la API.
      - Detectar si el usuario es OWNER, STAFF o ADMIN_SIMBIONTE.
      - Saber si el usuario tiene un restaurant asociado.

    Claim personalizado añadido al ACCESS token:
      { role: "OWNER", restaurant_id: 42, is_pro: true, email: "..." }
    """

    @classmethod
    def get_token(cls, user: CustomUser):
        token = super().get_token(user)
        # Claims personalizados en el payload del JWT
        token["role"] = user.role
        token["email"] = user.email
        token["is_pro"] = user.is_pro
        token["full_name"] = user.full_name
        # Añadir restaurant_id tanto para OWNER como para STAFF (vía workplaces)
        restaurant = getattr(user, "get_restaurant", None)
        token["restaurant_id"] = restaurant.id if restaurant else None
        return token


# ---------------------------------------------------------------------------
# Serializers de Usuario y Restaurante Resumido
# ---------------------------------------------------------------------------

class RestaurantSummarySerializer(serializers.ModelSerializer):
    """
    Resumen del Restaurant embebido en la respuesta de /me/, /profile/ y /onboarding/.
    Solo-lectura: campos esenciales para el routing del frontend.
    """

    subscription_plan = serializers.CharField(source="owner.subscription_plan", read_only=True)

    class Meta:
        model = Restaurant
        fields = (
            "id",
            "name",
            "tax_id",
            "city",
            "country",
            "is_pro",
            "subscription_plan",
            "current_invoice_count",
            "is_over_invoice_limit",
            "historical_onboarding_status",
            "created_at",
        )
        read_only_fields = fields


_GENERIC_REGISTER_COLLISION_MSG = (
    "No se pudo completar el registro con los datos proporcionados."
)


def _normalize_phone_or_none(value: str | None) -> str | None:
    """Normaliza un teléfono a formato estricto E.164 o devuelve None si vacío."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise serializers.ValidationError(
            "Formato de teléfono inválido. Debe ser un número válido en formato E.164."
        )
    stripped = value.strip()
    if not stripped:
        return None
    try:
        return normalize_e164_phone(stripped)
    except ValueError as exc:
        raise serializers.ValidationError(
            "Formato de teléfono inválido. Debe ser un número válido en formato E.164."
        ) from exc


def _normalize_and_validate_unique_phone(
    value: str | None,
    *,
    exclude_user_id: Any = None,
) -> str | None:
    """Normaliza un teléfono a E.164 (o None si vacío) y valida unicidad en CustomUser."""
    normalized = _normalize_phone_or_none(value)
    if normalized is None:
        return None
    qs = CustomUser.objects.filter(phone=normalized)
    if exclude_user_id is not None:
        qs = qs.exclude(pk=exclude_user_id)
    if qs.exists():
        raise serializers.ValidationError(
            "Ya existe una cuenta registrada con ese número de teléfono."
        )
    return normalized


class _UserRestaurantSerializationMixin:
    """Comparte la resolución read-only de restaurante y normalización de salida."""

    def to_representation(self, instance: CustomUser) -> dict:
        ret = super().to_representation(instance)  # type: ignore[misc]
        ret["phone"] = ret.get("phone") or ""
        return ret

    def get_restaurant_id(self, obj: CustomUser) -> int | None:
        restaurant = getattr(obj, "get_restaurant", None)
        return restaurant.id if restaurant else None

    def get_restaurant(self, obj: CustomUser) -> dict | None:
        try:
            restaurant = getattr(obj, "get_restaurant", None)
            return RestaurantSummarySerializer(restaurant).data if restaurant else None
        except Exception as exc:
            logger.warning(
                "[%s] No se pudo serializar el restaurante para user_id=%s: %s",
                self.__class__.__name__,
                obj.id,
                exc,
            )
            return None

    def get_features(self, obj: CustomUser) -> dict[str, bool]:
        return {
            "open_banking": bool(getattr(settings, "FEATURE_OPEN_BANKING_ENABLED", False)),
            "pos_integration": bool(getattr(settings, "FEATURE_POS_INTEGRATION_ENABLED", False)),
            "billing_checkout": bool(getattr(settings, "FEATURE_BILLING_CHECKOUT_ENABLED", False)),
            "cfo_chat": bool(getattr(settings, "FEATURE_CFO_CHAT_ENABLED", False)),
        }

    def get_legal_accepted(self, obj: CustomUser) -> bool:
        return obj.has_accepted_legal_terms


class UserSerializer(_UserRestaurantSerializationMixin, serializers.ModelSerializer):
    """
    Representación pública del CustomUser autenticado.
    Usada en GET / PUT / PATCH /api/v1/auth/profile/ para actualizar datos básicos.
    """

    full_name = serializers.CharField(read_only=True)
    restaurant_id = serializers.SerializerMethodField()
    restaurant = serializers.SerializerMethodField()
    features = serializers.SerializerMethodField()
    legal_accepted = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = (
            "id",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "role",
            "is_pro",
            "is_staff",
            "is_superuser",
            "subscription_plan",
            "subscription_status",
            "trial_ends_at",
            "beta_expires_at",
            "beta_monthly_invoice_limit",
            "subscription_renews_at",
            "assigned_sales_rep_code",
            "phone",
            "access_source",
            "date_joined",
            "legal_accepted",
            "legal_terms_version",
            "restaurant_id",
            "restaurant",
            "features",
        )
        read_only_fields = (
            "id",
            "email",
            "role",
            "is_pro",
            "is_staff",
            "is_superuser",
            "subscription_plan",
            "subscription_status",
            "trial_ends_at",
            "beta_expires_at",
            "beta_monthly_invoice_limit",
            "subscription_renews_at",
            "assigned_sales_rep_code",
            "access_source",
            "date_joined",
            "legal_accepted",
            "legal_terms_version",
            "restaurant_id",
            "restaurant",
            "features",
        )

    def validate_phone(self, value: str | None) -> str | None:
        exclude_id = self.instance.pk if self.instance is not None else None
        return _normalize_and_validate_unique_phone(value, exclude_user_id=exclude_id)

    def update(self, instance: CustomUser, validated_data: dict) -> CustomUser:
        try:
            with transaction.atomic():
                return super().update(instance, validated_data)
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {"phone": ["Ya existe una cuenta registrada con ese número de teléfono."]}
            ) from exc


class MeSerializer(_UserRestaurantSerializationMixin, serializers.ModelSerializer):
    """
    Serializer completo para GET /api/v1/auth/me/.

    Devuelve todos los datos del usuario + el restaurant anidado.
    El frontend usa esta respuesta para:
      - Mostrar el nombre del restaurante en el header.
      - Saber si el usuario está en plan PRO (para mostrar/ocultar features).
      - Conocer los límites de facturas del mes actual.
    """

    full_name = serializers.CharField(read_only=True)
    restaurant_id = serializers.SerializerMethodField()
    restaurant = serializers.SerializerMethodField()
    features = serializers.SerializerMethodField()
    legal_accepted = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = (
            "id",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "role",
            "is_pro",
            "is_staff",
            "is_superuser",
            "subscription_plan",
            "subscription_status",
            "trial_ends_at",
            "beta_expires_at",
            "beta_monthly_invoice_limit",
            "subscription_renews_at",
            "assigned_sales_rep_code",
            "phone",
            "access_source",
            "date_joined",
            "legal_accepted",
            "legal_terms_version",
            "restaurant_id",
            "restaurant",
            "features",
        )
        read_only_fields = fields


class AcceptLegalTermsSerializer(serializers.Serializer):
    """Valida aceptación explícita e independiente de DPA+Términos Beta y deslinde Anti-HERMES."""

    accept_beta_terms_and_dpa = serializers.BooleanField(required=True)
    accept_anti_hermes_disclaimer = serializers.BooleanField(required=True)
    version = serializers.CharField(required=False, allow_blank=True, default="", max_length=32)

    def validate_accept_beta_terms_and_dpa(self, value: bool) -> bool:
        if value is not True:
            raise serializers.ValidationError(
                "Debes aceptar los Términos de la Beta Cerrada y el Encargo de Tratamiento (RGPD)."
            )
        return value

    def validate_accept_anti_hermes_disclaimer(self, value: bool) -> bool:
        if value is not True:
            raise serializers.ValidationError(
                "Debes confirmar que entiendes el alcance informativo del Motor Anti-HERMES."
            )
        return value


# ---------------------------------------------------------------------------
# Serializer de Registro de Propietario
# ---------------------------------------------------------------------------

class RegisterSerializer(serializers.ModelSerializer):
    """
    Registro de nuevo usuario OWNER desde /frontend.

    Crea en una sola transacción atómica:
      1. CustomUser con rol OWNER.
      2. Restaurant asociado al owner.
    """

    restaurant_name = serializers.CharField(write_only=True, required=True)
    phone = serializers.CharField(
        write_only=True,
        required=False,
        default="",
        allow_blank=True,
        max_length=30,
    )
    password = serializers.CharField(write_only=True, min_length=8)
    accept_beta_terms_and_dpa = serializers.BooleanField(write_only=True, required=False, default=False)
    accept_anti_hermes_disclaimer = serializers.BooleanField(write_only=True, required=False, default=False)
    legal_terms_version = serializers.CharField(write_only=True, required=False, allow_blank=True, default="", max_length=32)

    class Meta:
        model = CustomUser
        fields = (
            "id",
            "email",
            "password",
            "first_name",
            "last_name",
            "phone",
            "restaurant_name",
            "accept_beta_terms_and_dpa",
            "accept_anti_hermes_disclaimer",
            "legal_terms_version",
        )
        extra_kwargs = {
            "first_name": {"required": True},
            "last_name": {"required": True},
            "email": {"validators": []},
        }

    def validate_password(self, value: str) -> str:
        initial = self.initial_data if isinstance(self.initial_data, dict) else {}
        candidate_user = CustomUser(
            email=str(initial.get("email", "") or ""),
            first_name=str(initial.get("first_name", "") or ""),
            last_name=str(initial.get("last_name", "") or ""),
        )
        try:
            validate_password(value, user=candidate_user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages)) from exc
        return value

    def validate_phone(self, value: str | None) -> str | None:
        return _normalize_phone_or_none(value)

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        normalized_email = CustomUser.objects.normalize_email(attrs["email"])
        attrs["email"] = normalized_email
        phone = attrs.get("phone")
        email_exists = CustomUser.objects.filter(email__iexact=normalized_email).exists()
        phone_exists = bool(phone and CustomUser.objects.filter(phone=phone).exists())
        if email_exists or phone_exists:
            raise serializers.ValidationError(_GENERIC_REGISTER_COLLISION_MSG)
        return attrs

    def create(self, validated_data: dict) -> CustomUser:
        restaurant_name = validated_data.pop("restaurant_name")
        phone = validated_data.pop("phone", None)
        accepted_terms = bool(validated_data.pop("accept_beta_terms_and_dpa", False))
        accepted_hermes = bool(validated_data.pop("accept_anti_hermes_disclaimer", False))
        terms_version = validated_data.pop("legal_terms_version", "")

        try:
            with transaction.atomic():
                user = CustomUser.objects.create_user(
                    email=validated_data["email"],
                    password=validated_data["password"],
                    first_name=validated_data.get("first_name", ""),
                    last_name=validated_data.get("last_name", ""),
                    phone=phone,
                    role=CustomUser.Role.OWNER,
                    access_source=CustomUser.AccessSource.FRONTEND,
                )
                if accepted_terms and accepted_hermes:
                    user.mark_legal_terms_accepted(version=terms_version)

                Restaurant.objects.create(owner=user, name=restaurant_name)
                return user
        except IntegrityError as exc:
            err_text = str(exc).lower()
            collision_field = "phone" if "phone" in err_text else "email"
            logger.info(
                "[RegisterSerializer] Colisión concurrente en registro público (%s).",
                collision_field,
            )
            raise serializers.ValidationError(
                {"non_field_errors": [_GENERIC_REGISTER_COLLISION_MSG]}
            ) from exc


# ---------------------------------------------------------------------------
# Serializer del Restaurante (Tenant)
# ---------------------------------------------------------------------------

class _RestaurantTaxIdValidationMixin:
    """Comparte normalización, validación AEAT e inmutabilidad de CIF en serializers."""

    def to_internal_value(self, data):
        if isinstance(data, dict) and "tax_id" in data and isinstance(data["tax_id"], str):
            data = data.copy()
            data["tax_id"] = data["tax_id"].strip() or None
        return super().to_internal_value(data)  # type: ignore[misc]

    def validate_tax_id(self, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return validate_spanish_tax_id(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages)) from exc

    @staticmethod
    def _assert_tax_id_mutable(instance: Restaurant, incoming_tax_id: str | None) -> None:
        current_raw = (instance.tax_id or "").strip()
        current_normalized = (
            normalize_spanish_tax_id(current_raw) if current_raw else None
        )
        if incoming_tax_id != current_normalized:
            lock_reason = instance.get_tax_id_lock_reason()
            if lock_reason is not None:
                raise serializers.ValidationError({"tax_id": lock_reason})

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)  # type: ignore[misc]
        instance = getattr(self, "instance", None)
        if instance is not None and "tax_id" in attrs:
            self._assert_tax_id_mutable(instance, attrs.get("tax_id"))
        return attrs

    def update(self, instance: Restaurant, validated_data: dict) -> Restaurant:
        try:
            with transaction.atomic():
                locked = (
                    Restaurant.objects.select_for_update()
                    .select_related("owner")
                    .get(pk=instance.pk)
                )
                if "tax_id" in validated_data:
                    self._assert_tax_id_mutable(locked, validated_data.get("tax_id"))
                return super().update(locked, validated_data)  # type: ignore[misc]
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {"tax_id": ["Ya existe un restaurante registrado con ese CIF/NIF."]}
            ) from exc


class RestaurantSerializer(_RestaurantTaxIdValidationMixin, serializers.ModelSerializer):
    """Datos del Restaurante para el usuario autenticado."""

    owner_email = serializers.EmailField(source="owner.email", read_only=True)
    owner_name = serializers.CharField(source="owner.full_name", read_only=True)
    subscription_plan = serializers.CharField(source="owner.subscription_plan", read_only=True)

    class Meta:
        model = Restaurant
        fields = [
            "id",
            "name",
            "address",
            "city",
            "country",
            "phone",
            "tax_id",
            "is_pro",
            "subscription_plan",
            "current_invoice_count",
            "is_over_invoice_limit",
            "created_at",
            "owner_email",
            "owner_name",
        ]
        read_only_fields = [
            "id",
            "is_pro",
            "subscription_plan",
            "current_invoice_count",
            "created_at",
            "owner_email",
            "owner_name",
        ]


# ---------------------------------------------------------------------------
# Serializer de Admin — Gestión desde /frontend-admin
# ---------------------------------------------------------------------------

_TEMP_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"


def fetch_admin_restaurant_metrics(restaurants: list[Restaurant]) -> dict[int, dict[str, Any]]:
    """
    Calcula por lote (cero N+1) las métricas operativas del mes por restaurante:
    uso OCR, errores OCR últimos 30 días, gasto IA mensual (EUR) y última factura.
    """
    rest_ids = [r.id for r in restaurants if r.id is not None]
    if not rest_ids:
        return {}

    from ai_core.models import TokenUsageLog
    from billing.models import ProcessingUsage
    from billing.periods import current_period
    from finance.models import Invoice

    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    thirty_days_ago = now - datetime.timedelta(days=30)
    period = current_period()

    usage_rows = {
        row["restaurant_id"]: int(row["cnt"] or 0)
        for row in ProcessingUsage.objects.filter(
            restaurant_id__in=rest_ids,
            period=period,
            is_billable=True,
        )
        .values("restaurant_id")
        .annotate(cnt=Count("id"))
    }
    error_rows = {
        row["restaurant_id"]: int(row["cnt"] or 0)
        for row in Invoice.objects.filter(
            restaurant_id__in=rest_ids,
            status=Invoice.Status.ERROR,
            created_at__gte=thirty_days_ago,
        )
        .values("restaurant_id")
        .annotate(cnt=Count("id"))
    }
    last_invoice_rows = {
        row["restaurant_id"]: row["last_at"]
        for row in Invoice.objects.filter(restaurant_id__in=rest_ids)
        .values("restaurant_id")
        .annotate(last_at=Max("created_at"))
    }
    ai_cost_rows = {
        row["restaurant_id"]: row["total_eur"]
        for row in TokenUsageLog.objects.filter(
            restaurant_id__in=rest_ids,
            created_at__gte=month_start,
        )
        .values("restaurant_id")
        .annotate(total_eur=Coalesce(Sum("cost_eur"), Decimal("0.000000")))
    }

    metrics: dict[int, dict[str, Any]] = {}
    for rest in restaurants:
        rid = rest.id
        last_at = last_invoice_rows.get(rid)
        metrics[rid] = {
            "ocr_used_month": usage_rows.get(rid, rest.current_invoice_count or 0),
            "ocr_errors_count": error_rows.get(rid, 0),
            "ai_cost_eur_month": round(float(ai_cost_rows.get(rid, Decimal("0.000000")) or 0), 4),
            "last_invoice_at": last_at.isoformat() if last_at else None,
        }
    return metrics


class AdminRestaurantSerializer(_RestaurantTaxIdValidationMixin, serializers.ModelSerializer):
    """
    Serializer para gestión de restaurantes desde el panel interno (/frontend-admin).
    Soporta alta asistida `BETA_FOUNDER` con contraseña temporal CSPRNG de un solo uso
    y métricas agregadas por restaurante sin consultas N+1.
    """

    restaurant_name = serializers.CharField(source="name")
    owner_full_name = serializers.CharField(source="owner.full_name", read_only=True)
    owner_email = serializers.EmailField(source="owner.email", read_only=True)
    owner_phone = serializers.SerializerMethodField()
    plan_name = serializers.SerializerMethodField()
    subscription_plan = serializers.SerializerMethodField()
    subscription_status = serializers.SerializerMethodField()
    has_paid_subscription = serializers.SerializerMethodField()
    beta_expires_at = serializers.DateTimeField(source="owner.beta_expires_at", read_only=True)
    beta_monthly_invoice_limit = serializers.IntegerField(
        source="owner.beta_monthly_invoice_limit", read_only=True
    )
    beta_days_remaining = serializers.SerializerMethodField()
    legal_accepted = serializers.SerializerMethodField()
    ocr_used_month = serializers.SerializerMethodField()
    ocr_limit_month = serializers.SerializerMethodField()
    ocr_errors_count = serializers.SerializerMethodField()
    ai_cost_eur_month = serializers.SerializerMethodField()
    last_invoice_at = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = Restaurant
        fields = [
            "id",
            "restaurant_name",
            "owner_full_name",
            "owner_email",
            "owner_phone",
            "tax_id",
            "is_pro",
            "current_invoice_count",
            "plan_name",
            "subscription_plan",
            "subscription_status",
            "has_paid_subscription",
            "beta_expires_at",
            "beta_monthly_invoice_limit",
            "beta_days_remaining",
            "legal_accepted",
            "ocr_used_month",
            "ocr_limit_month",
            "ocr_errors_count",
            "ai_cost_eur_month",
            "last_invoice_at",
            "status",
            "created_at",
        ]

    def to_internal_value(self, data: Any) -> Any:
        if isinstance(data, dict) and "restaurant_name" not in data and "name" in data:
            data = {**data, "restaurant_name": data.get("name")}
        return super().to_internal_value(data)

    def to_representation(self, instance: Restaurant) -> dict[str, Any]:
        rep = super().to_representation(instance)
        temp_password = getattr(instance, "_temporary_password", None)
        if temp_password:
            rep["temporary_password"] = temp_password
            rep["login_email"] = instance.owner.email if instance.owner else ""
            rep["app_url"] = (
                str(
                    getattr(settings, "FRONTEND_APP_URL", "")
                    or getattr(settings, "FRONTEND_URL", "https://app.simbionte.net")
                    or "https://app.simbionte.net"
                ).rstrip("/")
            )
        return rep

    def _get_restaurant_metrics(self, obj: Restaurant) -> dict[str, Any]:
        cached_map = self.context.get("metrics_by_restaurant_id")
        if isinstance(cached_map, dict) and obj.id in cached_map:
            return cached_map[obj.id]
        return fetch_admin_restaurant_metrics([obj]).get(obj.id, {})

    def get_owner_phone(self, obj: Restaurant) -> str:
        return (obj.owner.phone or "") if obj.owner else ""

    def get_plan_name(self, obj: Restaurant) -> str:
        owner = getattr(obj, "owner", None)
        if owner and owner.subscription_status == CustomUser.SubscriptionStatus.BETA_FOUNDER:
            return "Beta Fundadores"
        if owner and owner.subscription_plan == "ENTERPRISE":
            return "Operaciones / Grupos"
        return "Simbionte PRO" if obj.is_pro else "Sandbox"

    def get_subscription_plan(self, obj: Restaurant) -> str:
        owner = getattr(obj, "owner", None)
        return (owner.subscription_plan or "FREE") if owner else "FREE"

    def get_subscription_status(self, obj: Restaurant) -> str:
        owner = getattr(obj, "owner", None)
        return (
            (owner.subscription_status or CustomUser.SubscriptionStatus.FREE)
            if owner
            else CustomUser.SubscriptionStatus.FREE
        )

    def get_has_paid_subscription(self, obj: Restaurant) -> bool:
        owner = getattr(obj, "owner", None)
        return bool(owner.has_paid_subscription) if owner else False

    def get_beta_days_remaining(self, obj: Restaurant) -> int | None:
        owner = getattr(obj, "owner", None)
        if not owner or owner.subscription_status != CustomUser.SubscriptionStatus.BETA_FOUNDER:
            return None
        if not owner.beta_expires_at:
            return 0
        delta_secs = (owner.beta_expires_at - timezone.now()).total_seconds()
        if delta_secs <= 0:
            return 0
        return max(1, math.ceil(delta_secs / 86400))

    def get_legal_accepted(self, obj: Restaurant) -> bool:
        owner = getattr(obj, "owner", None)
        return bool(owner and getattr(owner, "has_accepted_legal_terms", False))

    def get_ocr_used_month(self, obj: Restaurant) -> int:
        return int(self._get_restaurant_metrics(obj).get("ocr_used_month", obj.current_invoice_count or 0))

    def get_ocr_limit_month(self, obj: Restaurant) -> int | None:
        from billing.services import fair_use

        return fair_use.invoice_limit_for(obj)

    def get_ocr_errors_count(self, obj: Restaurant) -> int:
        return int(self._get_restaurant_metrics(obj).get("ocr_errors_count", 0))

    def get_ai_cost_eur_month(self, obj: Restaurant) -> float:
        return float(self._get_restaurant_metrics(obj).get("ai_cost_eur_month", 0.0))

    def get_last_invoice_at(self, obj: Restaurant) -> str | None:
        return self._get_restaurant_metrics(obj).get("last_invoice_at")

    def get_status(self, obj: Restaurant) -> str:
        owner = getattr(obj, "owner", None)
        sub_status = getattr(owner, "subscription_status", None) if owner else None
        if sub_status == CustomUser.SubscriptionStatus.BETA_FOUNDER:
            return "BETA_FOUNDER"
        if sub_status == CustomUser.SubscriptionStatus.ON_TRIAL:
            return "TRIAL"
        if sub_status == CustomUser.SubscriptionStatus.EXPIRED:
            return "EXPIRED"
        if sub_status in (
            CustomUser.SubscriptionStatus.CANCELLED,
            CustomUser.SubscriptionStatus.PAST_DUE,
        ):
            return "CANCELED"
        if obj.is_pro and (sub_status == CustomUser.SubscriptionStatus.ACTIVE or not sub_status):
            return "ACTIVE"
        if sub_status == CustomUser.SubscriptionStatus.FREE and not obj.is_pro:
            return "FREE"
        return "ACTIVE" if obj.is_pro else "FREE"

    def update(self, instance: Restaurant, validated_data: dict) -> Restaurant:
        # Evita desincronizar Restaurant.is_pro frente a CustomUser.is_pro en PATCH directo
        validated_data.pop("is_pro", None)
        return super().update(instance, validated_data)

    def create(self, validated_data: dict) -> Restaurant:
        """
        Crea un restaurante con un usuario OWNER pre-provisionado desde /frontend-admin.
        Soporta alta asistida `BETA_FOUNDER` (60 días, cupo 150 docs/mes, password CSPRNG 12 chars).
        """
        restaurant_name = validated_data.get("name", "Nuevo Restaurante")
        request = self.context.get("request")
        req_data: dict[str, Any] = {}
        if isinstance(self.initial_data, dict):
            req_data.update(self.initial_data)
        if request is not None and isinstance(getattr(request, "data", None), dict):
            req_data.update(request.data)

        raw_contact_name = req_data.get("contact_name", "Propietario")
        contact_name = str(raw_contact_name or "Propietario").strip() or "Propietario"

        has_phone_key = "phone" in req_data and req_data.get("phone") not in (None, "")
        phone_error_field = "phone" if has_phone_key and "whatsapp" not in req_data else "whatsapp"
        raw_whatsapp = (
            req_data.get("phone")
            if has_phone_key
            else req_data.get("whatsapp", None)
        )
        try:
            whatsapp = _normalize_and_validate_unique_phone(raw_whatsapp)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({phone_error_field: exc.detail}) from exc

        requested_status = str(
            req_data.get("subscription_status") or req_data.get("status") or ""
        ).strip().upper()
        is_beta_founder = requested_status == CustomUser.SubscriptionStatus.BETA_FOUNDER

        raw_email = req_data.get("email")
        if raw_email is not None and str(raw_email).strip() != "":
            email = CustomUser.objects.normalize_email(str(raw_email).strip()).lower()
            try:
                validate_email(email)
            except DjangoValidationError as exc:
                raise serializers.ValidationError(
                    {"email": ["Introduce un email válido para el propietario."]}
                ) from exc
            if CustomUser.objects.filter(email__iexact=email).exists():
                raise serializers.ValidationError(
                    {"email": ["Ya existe una cuenta registrada con ese correo electrónico."]}
                )
        elif is_beta_founder:
            raise serializers.ValidationError(
                {"email": ["El email es obligatorio para el alta Beta Fundadores."]}
            )
        else:
            alphabet = string.ascii_lowercase + string.digits
            suffix = "".join(secrets.choice(alphabet) for _ in range(6))
            email = f"owner_{suffix}@simbionte-internal.net"

        beta_days = 60
        beta_limit: int | None = None
        if is_beta_founder:
            raw_days = req_data.get("beta_days", 60)
            try:
                beta_days = int(raw_days if raw_days not in (None, "") else 60)
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError(
                    {"beta_days": ["Los días de Beta deben ser un número entero entre 1 y 365."]}
                ) from exc
            if beta_days < 1 or beta_days > 365:
                raise serializers.ValidationError(
                    {"beta_days": ["El periodo Beta debe estar entre 1 y 365 días."]}
                )

            default_beta_limit = int(
                getattr(settings, "FAIR_USE_BETA_INVOICE_LIMIT", 150) or 150
            )
            raw_limit = req_data.get("beta_monthly_invoice_limit", default_beta_limit)
            try:
                beta_limit = int(raw_limit if raw_limit not in (None, "") else default_beta_limit)
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError(
                    {"beta_monthly_invoice_limit": ["El cupo OCR mensual debe ser un entero positivo."]}
                ) from exc
            if beta_limit < 1:
                raise serializers.ValidationError(
                    {"beta_monthly_invoice_limit": ["El cupo OCR mensual debe ser mayor o igual a 1."]}
                )

        temp_password = "".join(secrets.choice(_TEMP_PASSWORD_ALPHABET) for _ in range(12))
        is_pro = True if is_beta_founder else bool(validated_data.get("is_pro", False))

        try:
            with transaction.atomic():
                user_kwargs: dict[str, Any] = {
                    "email": email,
                    "password": temp_password,
                    "first_name": contact_name.split(" ")[0],
                    "last_name": " ".join(contact_name.split(" ")[1:]) if " " in contact_name else "",
                    "phone": whatsapp,
                    "role": CustomUser.Role.OWNER,
                    "access_source": CustomUser.AccessSource.ADMIN,
                    "has_paid_subscription": False,
                }
                if is_beta_founder:
                    user_kwargs["is_pro"] = True
                    user_kwargs["subscription_plan"] = "PRO"
                    user_kwargs["subscription_status"] = CustomUser.SubscriptionStatus.BETA_FOUNDER
                    user_kwargs["beta_expires_at"] = timezone.now() + datetime.timedelta(days=beta_days)
                    user_kwargs["beta_monthly_invoice_limit"] = beta_limit
                    user_kwargs["trial_ends_at"] = None
                    user_kwargs["legal_terms_accepted_at"] = None
                    user_kwargs["dpa_accepted_at"] = None
                    user_kwargs["anti_hermes_disclaimed_at"] = None
                elif is_pro:
                    user_kwargs["is_pro"] = True
                    user_kwargs["subscription_plan"] = "PRO"
                    user_kwargs["subscription_status"] = CustomUser.SubscriptionStatus.ACTIVE

                user = CustomUser.objects.create_user(**user_kwargs)

                restaurant = Restaurant.objects.create(
                    owner=user,
                    name=restaurant_name,
                    tax_id=validated_data.get("tax_id"),
                    is_pro=is_pro,
                )
                restaurant._temporary_password = temp_password  # type: ignore[attr-defined]
                return restaurant
        except IntegrityError as exc:
            err_text = str(exc).lower()
            if "email" in err_text:
                raise serializers.ValidationError(
                    {"email": ["Ya existe una cuenta registrada con ese correo electrónico."]}
                ) from exc
            if "tax_id" in err_text:
                raise serializers.ValidationError(
                    {"tax_id": ["Ya existe un restaurante registrado con ese CIF/NIF."]}
                ) from exc
            raise serializers.ValidationError(
                {phone_error_field: ["Ya existe una cuenta registrada con ese número de teléfono."]}
            ) from exc


# ---------------------------------------------------------------------------
# Serializers para /frontend-sandbox (Leads y Feedback)
# ---------------------------------------------------------------------------

class BetaLeadSerializer(serializers.ModelSerializer):
    """Captura de leads desde el simulador /demo de /frontend-sandbox."""

    class Meta:
        model = BetaLead
        fields = [
            "id",
            "name",
            "restaurant_name",
            "whatsapp",
            "email",
            "utm_source",
            "utm_campaign",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class BetaFeedbackSerializer(serializers.ModelSerializer):
    class Meta:
        model = BetaFeedback
        fields = ["id", "rating", "feedback_text", "whatsapp", "created_at"]
        read_only_fields = ["id", "created_at"]


class UserFeedbackSerializer(serializers.ModelSerializer):
    """Serializer para el feedback de usuarios autenticados."""

    page_path = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
    )

    class Meta:
        model = UserFeedback
        fields = ["id", "rating", "message", "whatsapp", "page_path", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_page_path(self, value: str) -> str:
        return (value or "").strip()[:255]


class AdminUserFeedbackSerializer(serializers.ModelSerializer):
    """Serializer de lectura admin para feedback recogido desde la app Beta."""

    user_email = serializers.SerializerMethodField()
    restaurant_name = serializers.SerializerMethodField()

    class Meta:
        model = UserFeedback
        fields = [
            "id",
            "user_email",
            "restaurant_name",
            "rating",
            "message",
            "whatsapp",
            "page_path",
            "created_at",
        ]
        read_only_fields = fields

    def get_user_email(self, obj: UserFeedback) -> str:
        user = getattr(obj, "user", None)
        return str(getattr(user, "email", "") or "")

    def get_restaurant_name(self, obj: UserFeedback) -> str:
        user = getattr(obj, "user", None)
        if user is None:
            return ""
        rest = getattr(user, "get_restaurant", None)
        return str(getattr(rest, "name", "") or "")


class SalesRepConversionItemSerializer(serializers.Serializer):
    """Serializer anónimo y sin PII para conversiones comerciales (SALES_REP)."""

    restaurant_ref = serializers.CharField(read_only=True)
    subscription_status = serializers.CharField(read_only=True)
    has_paid_subscription = serializers.BooleanField(read_only=True)
    subscription_plan = serializers.CharField(read_only=True)
    sales_rep_code = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
