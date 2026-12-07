"""
finance/views_costs.py
----------------------
Endpoints API REST para Escandallos, Ingeniería de Menú (Matriz BCG)
y Registro de Mermas (/costs).
"""

from __future__ import annotations

from typing import Any

from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from finance.models import Recipe, WasteLog
from finance.serializers import (
    RecipeCreateSerializer,
    RecipeDetailSerializer,
    WasteLogCreateSerializer,
    WasteLogSerializer,
)
from finance.services.costs_service import (
    build_menu_engineering_overview,
    create_waste_log_atomic,
)
from users.permissions import IsProPlan, IsRestaurantOwnerOrReadOnly


def _get_restaurant(request: Any) -> Any:
    return getattr(request.user, "get_restaurant", None)


class MenuEngineeringView(APIView):
    """
    GET  /api/v1/finance/menu-engineering/  → Matriz BCG, Food Cost real/teórico, mermas e insight
    POST /api/v1/finance/menu-engineering/  → Crear escandallo (Recipe + RecipeIngredient[])
    """

    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def get(self, request):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)
        return Response(build_menu_engineering_overview(restaurant), status=status.HTTP_200_OK)

    def post(self, request):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)

        serializer = RecipeCreateSerializer(data=request.data, context={"restaurant": restaurant})
        serializer.is_valid(raise_exception=True)
        recipe = serializer.save()
        recipe = (
            Recipe.objects.prefetch_related("ingredients__inventory_item")
            .get(pk=recipe.pk, restaurant=restaurant)
        )
        return Response(RecipeDetailSerializer(recipe).data, status=status.HTTP_201_CREATED)


class RecipeDetailView(APIView):
    """DELETE /api/v1/finance/menu-engineering/<int:pk>/"""

    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def delete(self, request, pk: int):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        recipe = get_object_or_404(Recipe, pk=pk, restaurant=restaurant)
        self.check_object_permissions(request, recipe)
        recipe.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class WasteLogListCreateView(APIView):
    """
    GET  /api/v1/finance/waste-logs/  → Listar mermas del restaurante
    POST /api/v1/finance/waste-logs/  → Registrar merma y actualizar inventario atómicamente
    """

    permission_classes = [permissions.IsAuthenticated, IsRestaurantOwnerOrReadOnly, IsProPlan]

    def get(self, request):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)

        logs = (
            WasteLog.objects.filter(restaurant=restaurant)
            .select_related("inventory_item")
            .order_by("-date", "-created_at")[:100]
        )
        return Response(WasteLogSerializer(logs, many=True).data, status=status.HTTP_200_OK)

    def post(self, request):
        restaurant = _get_restaurant(request)
        if not restaurant:
            return Response(
                {"error": "Tu cuenta no tiene un restaurante asociado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        self.check_object_permissions(request, restaurant)

        serializer = WasteLogCreateSerializer(data=request.data, context={"restaurant": restaurant})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        waste_log = create_waste_log_atomic(
            restaurant=restaurant,
            inventory_item_id=validated["inventory_item_id"],
            logged_by=request.user if getattr(request.user, "is_authenticated", False) else None,
            date=validated["date"],
            quantity=validated["quantity"],
            reason=validated["reason"],
            notes=validated.get("notes", ""),
        )
        return Response(WasteLogSerializer(waste_log).data, status=status.HTTP_201_CREATED)
