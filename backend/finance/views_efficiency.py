"""
finance/views_efficiency.py
---------------------------
Endpoints API REST para Control de Horarios y Eficiencia Operativa (/efficiency).
"""

from __future__ import annotations

import datetime
import logging
from typing import Any

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import permissions, status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from ai_core.services.cfo_tools import normalize_actor_role
from finance.models import StaffingConfig, StaffShift, StaffShiftAuditLog
from finance.serializers import (
    ApplyShiftOptimizationSerializer,
    StaffingConfigSerializer,
    StaffShiftSerializer,
)
from finance.services.efficiency_service import (
    build_efficiency_overview,
    import_shifts_from_file,
)
from users.permissions import IsProPlan, IsRestaurantOwnerOrReadOnly

logger = logging.getLogger(__name__)


def _get_restaurant(request: Any) -> Any:
    return getattr(request.user, "get_restaurant", None)


class EfficiencyOverviewView(APIView):
    """GET /api/v1/finance/efficiency/"""

    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def get(self, request):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)

        raw_dow = request.query_params.get("day_of_week")
        day_of_week: int | None = None
        if raw_dow is not None and str(raw_dow).strip() != "":
            try:
                day_of_week = int(str(raw_dow).strip())
            except ValueError as err:
                raise DRFValidationError({"day_of_week": "day_of_week debe ser un entero entre 0 y 6."}) from err
            if not (0 <= day_of_week <= 6):
                raise DRFValidationError({"day_of_week": "day_of_week debe estar entre 0 y 6."})

        overview = build_efficiency_overview(restaurant, day_of_week=day_of_week)
        if normalize_actor_role(getattr(request.user, "role", None)) == "STAFF":
            for shift_item in overview.get("shifts", []):
                if isinstance(shift_item, dict):
                    shift_item["hourly_cost"] = None
                    shift_item["saving_eur"] = None

        return Response(overview, status=status.HTTP_200_OK)


class EfficiencyConfigUpdateView(APIView):
    """PUT/PATCH /api/v1/finance/efficiency/config/"""

    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def _update(self, request, *, partial: bool):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)

        config, _ = StaffingConfig.objects.get_or_create(restaurant=restaurant)
        serializer = StaffingConfigSerializer(config, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(build_efficiency_overview(restaurant), status=status.HTTP_200_OK)

    def put(self, request):
        return self._update(request, partial=False)

    def patch(self, request):
        return self._update(request, partial=True)


class StaffShiftViewSet(viewsets.ModelViewSet):
    """CRUD /api/v1/finance/efficiency/shifts/"""

    serializer_class = StaffShiftSerializer
    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def get_queryset(self):
        restaurant = _get_restaurant(self.request)
        if not restaurant:
            return StaffShift.objects.none()
        return StaffShift.objects.filter(restaurant=restaurant).order_by("start_time", "id")

    def perform_create(self, serializer):
        restaurant = _get_restaurant(self.request)
        if not restaurant:
            raise PermissionDenied("Tu cuenta no tiene un restaurante asociado.")
        self.check_object_permissions(self.request, restaurant)
        serializer.save(restaurant=restaurant)


class EfficiencyImportView(APIView):
    """POST /api/v1/finance/efficiency/import/"""

    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)

        file_obj = request.FILES.get("file")
        if file_obj is None:
            raise DRFValidationError({"detail": "Debes adjuntar un archivo .csv o .xlsx en el campo 'file'."})

        replace_raw = str(request.data.get("replace_existing", "false")).strip().lower()
        replace_existing = replace_raw in ("true", "1", "yes", "on")

        result = import_shifts_from_file(restaurant, file_obj, replace_existing=replace_existing)
        return Response(result, status=status.HTTP_200_OK)


class ApplyShiftOptimizationView(APIView):
    """POST /api/v1/finance/efficiency/shifts/<int:pk>/apply-ai/"""

    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def post(self, request, pk: int):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        with transaction.atomic():
            shift = get_object_or_404(
                StaffShift.objects.select_for_update(),
                pk=pk,
                restaurant=restaurant,
            )
            self.check_object_permissions(request, shift)

            serializer = ApplyShiftOptimizationSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            validated = serializer.validated_data

            if "start_time" in validated and "end_time" in validated:
                new_start = validated["start_time"]
                new_end = validated["end_time"]
                audit_source = StaffShiftAuditLog.Source.MANUAL_EXPLICIT
            else:
                overview = build_efficiency_overview(restaurant, day_of_week=shift.day_of_week)
                match = next((item for item in overview["shifts"] if item["id"] == shift.pk), None)
                if not match:
                    raise DRFValidationError({"detail": "No se encontró una propuesta de optimización para este turno."})
                new_start = datetime.time.fromisoformat(match["optimized_start"])
                new_end = datetime.time.fromisoformat(match["optimized_end"])
                audit_source = StaffShiftAuditLog.Source.AI_OPTIMIZATION

            previous_start = shift.start_time
            previous_end = shift.end_time

            shift.start_time = new_start
            shift.end_time = new_end
            shift.save(update_fields=["start_time", "end_time", "updated_at"])

            audit_log = StaffShiftAuditLog.objects.create(
                restaurant=restaurant,
                shift=shift,
                changed_by=request.user if getattr(request.user, "is_authenticated", False) else None,
                previous_start_time=previous_start,
                previous_end_time=previous_end,
                new_start_time=new_start,
                new_end_time=new_end,
                source=audit_source,
            )

        logger.info(
            "[Efficiency Audit] shift_id=%s restaurant_id=%s changed_by=%s source=%s prev=%s-%s new=%s-%s audit_id=%s",
            shift.pk,
            restaurant.pk,
            getattr(request.user, "pk", None),
            audit_source,
            previous_start.strftime("%H:%M"),
            previous_end.strftime("%H:%M"),
            new_start.strftime("%H:%M"),
            new_end.strftime("%H:%M"),
            audit_log.pk,
        )

        return Response(
            build_efficiency_overview(restaurant, day_of_week=shift.day_of_week),
            status=status.HTTP_200_OK,
        )
