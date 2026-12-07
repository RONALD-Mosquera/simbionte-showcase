"""
users/permissions.py
---------------------
Permisos personalizados de DRF para Simbionte v1.0.

Actualizado para usar CustomUser con roles directos en lugar de UserProfile.
Ahora el campo 'is_pro' vive en el CustomUser y en el Restaurant.
"""

from __future__ import annotations

from typing import Any

from django.utils import timezone
from rest_framework import permissions

from .models import CustomUser


def _get_request_user(request):
    user = getattr(request, "user", None)
    if user is None:
        user = getattr(request, "_force_auth_user", None)
    return user


def _resolve_effective_restaurant_and_owner(user: Any) -> tuple[Any, Any]:
    """Devuelve `(restaurant, effective_owner)` según el rol del usuario."""
    role = str(getattr(user, "role", "") or "").strip().upper()
    rest = getattr(user, "get_restaurant", None)
    if role == CustomUser.Role.STAFF:
        owner = getattr(rest, "owner", None) if rest is not None else None
        return rest, owner
    return rest, user


class IsOwnerRole(permissions.BasePermission):
    """
    Permite acceso solo a usuarios con rol OWNER.
    Usado para proteger operaciones del restaurant (subir facturas, etc.).
    """
    message = "Solo los propietarios del restaurante pueden realizar esta acción."

    def has_permission(self, request, view) -> bool:
        user = _get_request_user(request)
        if not user or not user.is_authenticated:
            return False
        return user.role == CustomUser.Role.OWNER


class IsAdminSimbionteRole(permissions.BasePermission):
    """
    Permite acceso solo a usuarios con rol ADMIN_SIMBIONTE.
    Para endpoints del /frontend-admin.
    """
    message = "Solo el equipo interno de Simbionte tiene acceso a este recurso."

    def has_permission(self, request, view) -> bool:
        user = _get_request_user(request)
        if not user or not user.is_authenticated:
            return False
        return user.role == CustomUser.Role.ADMIN_SIMBIONTE


class IsSalesRepRole(permissions.BasePermission):
    """
    Permite acceso exclusivamente a usuarios con rol comercial SALES_REP.
    No otorga privilegios ADMIN_SIMBIONTE ni de restaurante.
    """
    message = "Solo los representantes comerciales autorizados tienen acceso a este recurso."

    def has_permission(self, request, view) -> bool:
        user = _get_request_user(request)
        if not user or not user.is_authenticated:
            return False
        return user.role == CustomUser.Role.SALES_REP


class IsNotSalesRep(permissions.BasePermission):
    """
    Bloquea explícitamente a cuentas comerciales externas (`SALES_REP`)
    sobre recursos operativos de restaurante, facturación y TPV (`HTTP 403`).
    """
    message = "Las cuentas comerciales no tienen acceso a recursos operativos del restaurante."

    def has_permission(self, request, view) -> bool:
        user = _get_request_user(request)
        if not user or not user.is_authenticated:
            return False
        return getattr(user, "role", None) != CustomUser.Role.SALES_REP


def is_beta_founder_active(owner: Any, *, now: Any = None) -> bool:
    """Devuelve True si el propietario tiene modalidad BETA_FOUNDER activa y no expirada."""
    if owner is None:
        return False
    if getattr(owner, "subscription_status", None) != CustomUser.SubscriptionStatus.BETA_FOUNDER:
        return False
    beta_expires_at = getattr(owner, "beta_expires_at", None)
    if not getattr(owner, "is_pro", False) or beta_expires_at is None:
        return False
    current_now = now or timezone.now()
    return current_now < beta_expires_at


def is_active_pro_or_valid_trial(user: Any) -> bool:
    """
    Valida si el usuario (OWNER, STAFF o ADMIN_SIMBIONTE) dispone de acceso PRO
    activo, modalidad BETA_FOUNDER vigente o trial vigente (fail-closed si la
    fecha de fin falta o ya venció). SALES_REP queda explícitamente excluido.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    role = str(getattr(user, "role", "") or "").strip().upper()
    if role == CustomUser.Role.SALES_REP:
        return False
    if role == CustomUser.Role.ADMIN_SIMBIONTE:
        return True

    rest, owner = _resolve_effective_restaurant_and_owner(user)
    if role == CustomUser.Role.STAFF:
        if rest is None:
            has_pro = bool(getattr(user, "is_pro", False))
        else:
            has_pro = bool(rest.is_pro and owner is not None and owner.is_pro)
    else:
        has_pro = bool(getattr(user, "is_pro", False))

    if not has_pro:
        return False

    owner_status = getattr(owner, "subscription_status", None) if owner is not None else None
    if owner_status == CustomUser.SubscriptionStatus.ON_TRIAL:
        trial_ends_at = getattr(owner, "trial_ends_at", None)
        if trial_ends_at is None or timezone.now() >= trial_ends_at:
            return False
    elif owner_status == CustomUser.SubscriptionStatus.BETA_FOUNDER:
        return is_beta_founder_active(owner)

    return True


class IsProPlan(permissions.BasePermission):
    """
    Permite acceso solo a usuarios con plan PRO activo (pago confirmado o trial vigente).
    Para STAFF, valida el estado del restaurante y de su propietario.
    """
    message = "Esta función requiere el plan Simbionte PRO."

    def has_permission(self, request, view) -> bool:
        user = _get_request_user(request)
        return is_active_pro_or_valid_trial(user)


class IsActivePaidPlan(permissions.BasePermission):
    """
    Permite acceso únicamente a cuentas con suscripción de pago confirmada (ACTIVE).
    Bloquea funcionalidades restringidas durante el trial inicial de 7 días.
    """

    code = "active_paid_plan_required"
    message: Any = (
        "Esta función requiere suscripción de pago confirmada "
        "(no disponible durante los 7 días de despliegue inicial)."
    )

    def _set_trial_locked(self) -> None:
        self.code = "trial_export_locked"
        self.message = {
            "code": "trial_export_locked",
            "detail": (
                "Las exportaciones y descargas están bloqueadas durante los 7 días de despliegue inicial."
            ),
            "cta_label": "Activar Plan Completo y Desbloquear Exportaciones Ahora",
            "cta_url": "/pricing",
        }

    def _reset_default_denial(self) -> None:
        self.code = type(self).code
        self.message = type(self).message

    def has_permission(self, request, view) -> bool:
        self._reset_default_denial()
        user = _get_request_user(request)
        if not user or not user.is_authenticated:
            return False
        role = str(getattr(user, "role", "") or "").strip().upper()
        if role == CustomUser.Role.SALES_REP:
            return False
        if role == CustomUser.Role.ADMIN_SIMBIONTE:
            return True

        rest, owner = _resolve_effective_restaurant_and_owner(user)
        owner_status = getattr(owner, "subscription_status", None) if owner is not None else None
        if owner_status == CustomUser.SubscriptionStatus.ON_TRIAL:
            self._set_trial_locked()
            return False

        is_beta_valid = is_beta_founder_active(owner)
        if role == CustomUser.Role.STAFF:
            return bool(
                rest is not None
                and rest.is_pro is True
                and owner is not None
                and owner.is_pro is True
                and (
                    owner_status == CustomUser.SubscriptionStatus.ACTIVE
                    or is_beta_valid
                )
            )

        if role == CustomUser.Role.OWNER:
            return bool(
                user.is_pro is True
                and (
                    user.subscription_status == CustomUser.SubscriptionStatus.ACTIVE
                    or is_beta_valid
                )
            )

        return False


class IsEnterprisePlan(permissions.BasePermission):
    """
    Permite acceso solo a usuarios con plan ENTERPRISE.
    """
    message = "Esta función requiere el plan Enterprise."

    def has_permission(self, request, view) -> bool:
        user = _get_request_user(request)
        if not user or not user.is_authenticated:
            return False
        if user.role == CustomUser.Role.SALES_REP:
            return False
        if user.role == CustomUser.Role.ADMIN_SIMBIONTE:
            return True
        return user.subscription_plan == "ENTERPRISE"


class IsRestaurantOwnerOrReadOnly(permissions.BasePermission):
    """
    Permisos a nivel de vista y de objeto: solo el OWNER del restaurante puede modificarlo.
    Permite lectura a STAFF asociado o al OWNER.
    """
    message = "Solo los propietarios del restaurante pueden realizar esta acción."

    def has_permission(self, request, view) -> bool:
        user = _get_request_user(request)
        if not user or not user.is_authenticated:
            return False
        if getattr(user, "role", None) == CustomUser.Role.SALES_REP:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return user.role in (CustomUser.Role.OWNER, CustomUser.Role.ADMIN_SIMBIONTE)

    def has_object_permission(self, request, view, obj) -> bool:
        user = _get_request_user(request)
        if not user or not user.is_authenticated:
            return False
        if getattr(user, "role", None) == CustomUser.Role.SALES_REP:
            return False

        if user.role == CustomUser.Role.ADMIN_SIMBIONTE:
            return True

        if hasattr(obj, "owner") and hasattr(obj, "staff_members"):
            restaurant = obj
        else:
            restaurant = getattr(obj, "restaurant", None)

        if restaurant is None:
            return False

        is_owner = restaurant.owner_id == user.id
        is_staff = restaurant.staff_members.filter(id=user.id).exists()
        if not (is_owner or is_staff):
            return False

        if request.method in permissions.SAFE_METHODS:
            return True

        # Escritura solo al propietario del restaurante
        return restaurant.owner_id == user.id
