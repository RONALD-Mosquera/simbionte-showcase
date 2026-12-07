"""
finance/services/costs_service.py
---------------------------------
Servicios deterministas en `Decimal` para Ingeniería de Menú (Matriz BCG),
escandallos (`Recipe` / `RecipeIngredient`), Food Cost real/teórico y mermas (`WasteLog`).
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.db import transaction
from django.db.models import Case, Count, DecimalField, F, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from finance.models import InventoryItem, Invoice, Recipe, WasteLog
from pos_integrations.services import UnifiedPOSQueryService
from utils.helpers import safe_decimal


def _extract_ticket_product_volumes(tickets: list[dict[str, Any]]) -> dict[str, Decimal]:
    """Agrega unidades vendidas por nombre de producto normalizado (lowercase)."""
    volumes: dict[str, Decimal] = {}
    for ticket in tickets:
        line_items = ticket.get("line_items") or []
        if not isinstance(line_items, list):
            continue
        for line in line_items:
            if not isinstance(line, dict):
                continue
            raw_name = line.get("nombre") or line.get("name") or line.get("product_name") or ""
            prod_key = str(raw_name).strip().lower()
            if not prod_key:
                continue
            raw_qty = line["cantidad"] if "cantidad" in line else line.get("quantity", 0)
            qty = safe_decimal(raw_qty, default=Decimal("0")) or Decimal("0")
            if qty > Decimal("0"):
                volumes[prod_key] = volumes.get(prod_key, Decimal("0")) + qty
    return volumes


def _classify_bcg(popularity: str, profitability: str) -> str:
    if popularity == "high" and profitability == "high":
        return "star"
    if popularity == "high" and profitability == "low":
        return "plowhorse"
    if popularity == "low" and profitability == "high":
        return "puzzle"
    return "dog"


def _build_deterministic_insight(
    *,
    recipes_payload: list[dict[str, Any]],
    food_cost_metric: dict[str, Any],
    waste_summary: dict[str, Any],
    inventory_count: int,
    invoices_count: int,
) -> str:
    if not recipes_payload and invoices_count == 0 and waste_summary["entries_count"] == 0:
        if inventory_count > 0:
            return (
                f"Tienes {inventory_count} materias primas en inventario, pero aún no has creado escandallos. "
                "Crea tu primera receta para calcular el Food Cost teórico y la Matriz BCG."
            )
        return (
            "Aún no hay escandallos ni facturas procesadas en tu cuenta. "
            "Sube una factura en el Escáner OCR o crea tu primer escandallo para activar el control de costes."
        )

    if not recipes_payload:
        return (
            f"Has registrado {invoices_count} factura(s) verificada(s) y {inventory_count} materia(s) prima(s). "
            "Crea tus escandallos para cruzar márgenes reales con tus ventas TPV en la Matriz BCG."
        )

    dogs = [r for r in recipes_payload if r["bcg_category"] == "dog"]
    stars = [r for r in recipes_payload if r["bcg_category"] == "star"]
    puzzles = [r for r in recipes_payload if r["bcg_category"] == "puzzle"]

    fc_val = Decimal(str(food_cost_metric["value"]))
    fc_target = Decimal(str(food_cost_metric["target"]))
    waste_eur = Decimal(str(waste_summary["total_cost_eur"]))

    parts: list[str] = []
    if food_cost_metric["has_data"]:
        if fc_val > fc_target:
            diff = (fc_val - fc_target).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            parts.append(
                f"Tu Food Cost actual ({fc_val}%) supera el objetivo del {fc_target}% en {diff} puntos."
            )
        else:
            parts.append(
                f"Tu Food Cost actual ({fc_val}%) se mantiene dentro del objetivo saludable (≤ {fc_target}%)."
            )

    if dogs:
        top_dog = min(dogs, key=lambda r: Decimal(str(r["margin"])))
        parts.append(
            f"Detectado(s) {len(dogs)} plato(s) en categoría Perro (destaca '{top_dog['name']}' con margen de {top_dog['margin']:.2f} €): "
            "revisa gramajes o precio de venta."
        )
    elif puzzles:
        top_puzzle = max(puzzles, key=lambda r: Decimal(str(r["margin"])))
        parts.append(
            f"'{top_puzzle['name']}' aporta un margen alto ({top_puzzle['margin']:.2f} €) pero baja rotación (Puzzle): "
            "impúlsalo en sala."
        )
    elif stars:
        top_star = max(stars, key=lambda r: Decimal(str(r["margin"])))
        parts.append(
            f"Tu plato Estrella líder es '{top_star['name']}' (margen {top_star['margin']:.2f} €, coste {top_star['food_cost']:.2f} €)."
        )

    if waste_eur > Decimal("0.00"):
        parts.append(
            f"Mermas acumuladas últimos 30 días: {waste_eur:.2f} € ({waste_summary['entries_count']} registro(s))."
        )

    return " ".join(parts)


def build_menu_engineering_overview(restaurant: Any) -> dict[str, Any]:
    """
    Calcula en `Decimal` (`ROUND_HALF_UP`) el estado completo de Escandallos,
    Matriz BCG, Food Cost Global y Resumen de Mermas para un restaurante.
    """
    now = timezone.now()
    today = timezone.localdate()
    last_30_days_dt = now - timedelta(days=30)
    last_30_days_date = today - timedelta(days=30)
    prev_60_days_dt = now - timedelta(days=60)
    prev_60_days_date = today - timedelta(days=60)

    recipes = list(
        Recipe.objects.filter(restaurant=restaurant, is_active=True)
        .prefetch_related("ingredients__inventory_item")
        .order_by("category", "name", "id")
    )

    tickets_30d = UnifiedPOSQueryService.get_unified_tickets(
        restaurant,
        start_dt=last_30_days_dt,
        limit=5000,
    )
    sales_by_product = _extract_ticket_product_volumes(tickets_30d)

    raw_rows: list[dict[str, Any]] = []
    for recipe in recipes:
        match_key = (recipe.pos_product_name or "").strip().lower() or recipe.name.strip().lower()
        sales_vol = sales_by_product.get(match_key, Decimal("0"))
        food_cost_dec = recipe.theoretical_food_cost
        price_dec = Decimal(str(recipe.sale_price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        margin_dec = recipe.gross_margin
        food_cost_pct_dec = recipe.food_cost_pct

        ingredients_list = [
            {
                "id": ing.pk,
                "inventory_item_id": ing.inventory_item_id,
                "inventory_item_name": ing.inventory_item.name,
                "gross_quantity": float(ing.gross_quantity),
                "net_quantity": float(ing.net_quantity),
                "waste_pct": float(ing.waste_pct),
                "unit": ing.unit,
                "unit_cost": float(ing.inventory_item.standard_cost or Decimal("0.00")),
                "ingredient_cost": float(
                    ing.ingredient_cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                ),
            }
            for ing in recipe.ingredients.all()
        ]

        raw_rows.append(
            {
                "id": recipe.pk,
                "name": recipe.name,
                "category": recipe.category,
                "pos_product_name": recipe.pos_product_name,
                "is_active": recipe.is_active,
                "food_cost_dec": food_cost_dec,
                "price_dec": price_dec,
                "margin_dec": margin_dec,
                "food_cost_pct_dec": food_cost_pct_dec,
                "sales_volume_dec": sales_vol,
                "ingredients": ingredients_list,
            }
        )

    recipes_payload: list[dict[str, Any]] = []
    if raw_rows:
        n = Decimal(len(raw_rows))
        total_volume = sum((row["sales_volume_dec"] for row in raw_rows), Decimal("0"))
        avg_sales = total_volume / n
        avg_margin = sum((row["margin_dec"] for row in raw_rows), Decimal("0")) / n

        for row in raw_rows:
            popularity = (
                "high"
                if (total_volume > Decimal("0") and row["sales_volume_dec"] >= avg_sales)
                else "low"
            )
            profitability = (
                "high"
                if (row["margin_dec"] >= avg_margin and row["margin_dec"] > Decimal("0.00"))
                else "low"
            )
            bcg_category = _classify_bcg(popularity, profitability)
            recipes_payload.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "category": row["category"],
                    "pos_product_name": row["pos_product_name"],
                    "is_active": row["is_active"],
                    "food_cost": float(row["food_cost_dec"]),
                    "price": float(row["price_dec"]),
                    "margin": float(row["margin_dec"]),
                    "food_cost_pct": float(row["food_cost_pct_dec"]),
                    "sales_volume": float(row["sales_volume_dec"]),
                    "popularity": popularity,
                    "profitability": profitability,
                    "bcg_category": bcg_category,
                    "ingredients": row["ingredients"],
                }
            )

    net_purchase_expr = Coalesce(
        "subtotal_amount",
        F("total_amount") - Coalesce("tax_amount", Value(Decimal("0.00"))),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )

    # Food Cost Global real vs teórico (excluye facturas MISMATCH y usa importes netos sin IVA)
    base_invoices_qs = Invoice.objects.filter(
        restaurant=restaurant,
        status=Invoice.Status.PROCESSED,
    ).exclude(tax_match_status=Invoice.TaxMatchStatus.MISMATCH)

    invoices_30d_qs = base_invoices_qs.filter(
        date__gte=last_30_days_date,
    )
    invoices_30d_total = invoices_30d_qs.aggregate(total=Sum(net_purchase_expr))["total"] or Decimal("0.00")
    total_processed_invoices = base_invoices_qs.count()

    pos_30d_summary = UnifiedPOSQueryService.get_sales_summary(restaurant, start_dt=last_30_days_dt)
    pos_30d_net = pos_30d_summary["net_total"]

    invoices_prev_total = (
        base_invoices_qs.filter(
            date__gte=prev_60_days_date,
            date__lt=last_30_days_date,
        ).aggregate(total=Sum(net_purchase_expr))["total"]
        or Decimal("0.00")
    )
    pos_prev_summary = UnifiedPOSQueryService.get_sales_summary(
        restaurant,
        start_dt=prev_60_days_dt,
        end_dt=last_30_days_dt - timedelta(microseconds=1),
    )
    pos_prev_net = pos_prev_summary["net_total"]

    matched_recipe_revenue = sum(
        (r["price_dec"] * r["sales_volume_dec"] for r in raw_rows), Decimal("0.00")
    )
    matched_recipe_cost = sum(
        (r["food_cost_dec"] * r["sales_volume_dec"] for r in raw_rows), Decimal("0.00")
    )
    all_recipes_cost = sum((r["food_cost_dec"] for r in raw_rows), Decimal("0.00"))
    all_recipes_price = sum((r["price_dec"] for r in raw_rows), Decimal("0.00"))

    fc_trend = Decimal("0.0")
    fc_period = "últimos 30 días"
    if pos_30d_net > Decimal("0.00") and invoices_30d_total > Decimal("0.00"):
        fc_value = ((invoices_30d_total / pos_30d_net) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        has_data = True
        if pos_prev_net > Decimal("0.00") and invoices_prev_total > Decimal("0.00"):
            prev_fc = ((invoices_prev_total / pos_prev_net) * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            fc_trend = (fc_value - prev_fc).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            fc_period = "vs 30 días anteriores"
    elif matched_recipe_revenue > Decimal("0.00"):
        fc_value = ((matched_recipe_cost / matched_recipe_revenue) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        has_data = True
        fc_period = "teórico ponderado TPV (30d)"
    elif all_recipes_price > Decimal("0.00") and all_recipes_cost > Decimal("0.00"):
        fc_value = ((all_recipes_cost / all_recipes_price) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        has_data = True
        fc_period = "teórico sobre carta"
    else:
        fc_value = Decimal("0.0")
        has_data = False

    food_cost_metric = {
        "id": "food-cost",
        "label": "Food Cost Global",
        "value": float(fc_value),
        "target": 30.0,
        "unit": "%",
        "trend": float(fc_trend),
        "period": fc_period,
        "has_data": has_data,
    }

    # Resumen de mermas últimos 30 días
    waste_agg = WasteLog.objects.filter(
        restaurant=restaurant,
        date__gte=last_30_days_date,
    ).aggregate(
        total_cost=Sum("estimated_cost"),
        total_qty=Sum("quantity"),
        entries_count=Count("id"),
    )
    waste_cost_dec = (waste_agg["total_cost"] or Decimal("0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    waste_qty_dec = (waste_agg["total_qty"] or Decimal("0.000")).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    waste_summary = {
        "total_cost_eur": float(waste_cost_dec),
        "total_quantity": float(waste_qty_dec),
        "entries_count": int(waste_agg["entries_count"] or 0),
        "period_days": 30,
    }

    inventory_count = InventoryItem.objects.filter(restaurant=restaurant).count()

    insight = _build_deterministic_insight(
        recipes_payload=recipes_payload,
        food_cost_metric=food_cost_metric,
        waste_summary=waste_summary,
        inventory_count=inventory_count,
        invoices_count=total_processed_invoices,
    )

    return {
        "recipes": recipes_payload,
        "food_cost_metric": food_cost_metric,
        "waste_summary": waste_summary,
        "insight": insight,
        "inventory_count": inventory_count,
        "recipes_count": len(recipes_payload),
        "invoices_count": total_processed_invoices,
    }


@transaction.atomic
def create_waste_log_atomic(
    *,
    restaurant: Any,
    inventory_item_id: int,
    logged_by: Any,
    date: Any,
    quantity: Decimal,
    reason: str,
    notes: str = "",
) -> WasteLog:
    """
    Registra un `WasteLog` y actualiza atómicamente `total_waste` y `current_stock`
    (sin bajar de `Decimal("0.000")`) sobre el `InventoryItem` del restaurante.
    """
    qty_dec = Decimal(str(quantity)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    item = InventoryItem.objects.select_for_update().get(
        pk=inventory_item_id,
        restaurant=restaurant,
    )

    waste_log = WasteLog.objects.create(
        restaurant=restaurant,
        inventory_item=item,
        logged_by=logged_by,
        date=date,
        quantity=qty_dec,
        reason=reason,
        notes=notes,
    )

    InventoryItem.objects.filter(pk=item.pk, restaurant=restaurant).update(
        total_waste=F("total_waste") + qty_dec,
        current_stock=Case(
            When(current_stock__gte=qty_dec, then=F("current_stock") - qty_dec),
            default=Value(Decimal("0.000")),
            output_field=DecimalField(max_digits=12, decimal_places=3),
        ),
        updated_at=timezone.now(),
    )
    waste_log.refresh_from_db()
    return waste_log
