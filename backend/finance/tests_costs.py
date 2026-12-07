"""
finance/tests_costs.py
----------------------
Suite TDD para Escandallos (Recipe / RecipeIngredient), Inventario OCR,
Ingeniería de Menú (Matriz BCG) y Mermas (WasteLog) en /api/v1/finance/.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Any
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from finance.models import (
    InventoryItem,
    Invoice,
    Recipe,
    RecipeIngredient,
    WasteLog,
)
from finance.tasks import process_invoice_ocr
from pos_integrations.models import POSConnection, POSReceipt, POSSaleRecord
from pos_integrations.services import build_line_item
from users.models import CustomUser, Restaurant


class CostsAndMenuEngineeringTests(TestCase):
    client: Any

    def setUp(self) -> None:
        self.owner_a = CustomUser.objects.create_user(
            email="owner_costs_a@simbionte.test",
            password="StrongPassword123!",
            first_name="Laura",
            last_name="Chef",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_a = Restaurant.objects.create(
            owner=self.owner_a,
            name="Bistró Costes A",
            tax_id="B11111111",
            is_pro=True,
        )

        self.staff_a = CustomUser.objects.create_user(
            email="staff_costs_a@simbionte.test",
            password="StrongPassword123!",
            first_name="Mateo",
            last_name="Cocina",
            role=CustomUser.Role.STAFF,
        )
        self.restaurant_a.staff_members.add(self.staff_a)

        self.owner_b = CustomUser.objects.create_user(
            email="owner_costs_b@simbionte.test",
            password="StrongPassword123!",
            first_name="Carlos",
            last_name="Beta",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_b = Restaurant.objects.create(
            owner=self.owner_b,
            name="Tasca Costes B",
            tax_id="B22222222",
            is_pro=True,
        )

        self.client = APIClient()

    def _auth(self, user: CustomUser) -> None:
        self.client.force_authenticate(user=user)

    def test_recipe_decimal_calculations_with_waste_pct(self) -> None:
        beef = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Solomillo Vacuno",
            unit="kg",
            current_stock=Decimal("10.000"),
            standard_cost=Decimal("20.0000"),
        )
        truffle_butter = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Mantequilla Trufada",
            unit="kg",
            current_stock=Decimal("2.000"),
            standard_cost=Decimal("30.0000"),
        )

        recipe = Recipe.objects.create(
            restaurant=self.restaurant_a,
            name="Solomillo Trufado",
            category="Carnes",
            sale_price=Decimal("24.00"),
        )
        # net=0.2000 kg con 20% merma -> gross_efectivo = 0.2000 / 0.80 = 0.2500 kg * 20€ = 5.00€
        RecipeIngredient.objects.create(
            recipe=recipe,
            inventory_item=beef,
            gross_quantity=Decimal("0.2500"),
            net_quantity=Decimal("0.2000"),
            waste_pct=Decimal("20.00"),
            unit="kg",
        )
        # 0.0500 kg * 30€ = 1.50€
        RecipeIngredient.objects.create(
            recipe=recipe,
            inventory_item=truffle_butter,
            gross_quantity=Decimal("0.0500"),
            net_quantity=Decimal("0.0500"),
            waste_pct=Decimal("0.00"),
            unit="kg",
        )

        self.assertEqual(recipe.theoretical_food_cost, Decimal("6.50"))
        self.assertEqual(recipe.gross_margin, Decimal("17.50"))
        # 6.50 / 24.00 * 100 = 27.0833... -> 27.08
        self.assertEqual(recipe.food_cost_pct, Decimal("27.08"))

    def test_empty_menu_engineering_returns_has_data_false_and_no_hardcoded_insight(self) -> None:
        self._auth(self.owner_a)
        res = self.client.get("/api/v1/finance/menu-engineering/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        self.assertEqual(data["recipes"], [])
        self.assertEqual(data["food_cost_metric"]["value"], 0.0)
        self.assertEqual(data["food_cost_metric"]["target"], 30.0)
        self.assertFalse(data["food_cost_metric"]["has_data"])
        self.assertEqual(data["waste_summary"]["total_cost_eur"], 0.0)
        self.assertNotIn("1.2%", data["insight"])
        self.assertNotIn("aceite", data["insight"].lower())

    def test_menu_engineering_bcg_matrix_and_pos_cross_reference(self) -> None:
        # Materias primas
        meat = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Carne Burger",
            unit="kg",
            standard_cost=Decimal("10.0000"),
        )
        potato = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Patata Agria",
            unit="kg",
            standard_cost=Decimal("2.0000"),
        )
        entrecot_item = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Lomo Alto",
            unit="kg",
            standard_cost=Decimal("25.0000"),
        )
        lettuce = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Lechuga Mix",
            unit="kg",
            standard_cost=Decimal("5.0000"),
        )

        # 1) Star: margen alto (13.00€), volumen alto (100)
        r_star = Recipe.objects.create(
            restaurant=self.restaurant_a,
            name="Burger Trufada",
            category="Principales",
            sale_price=Decimal("16.00"),
            pos_product_name="Hamburguesa Trufada TPV",
        )
        RecipeIngredient.objects.create(
            recipe=r_star,
            inventory_item=meat,
            gross_quantity=Decimal("0.3000"),
            net_quantity=Decimal("0.3000"),
            waste_pct=Decimal("0.00"),
            unit="kg",
        )

        # 2) Plowhorse: margen bajo (5.00€), volumen alto (120)
        r_plow = Recipe.objects.create(
            restaurant=self.restaurant_a,
            name="Patatas Bravas",
            category="Entrantes",
            sale_price=Decimal("6.00"),
        )
        RecipeIngredient.objects.create(
            recipe=r_plow,
            inventory_item=potato,
            gross_quantity=Decimal("0.5000"),
            net_quantity=Decimal("0.5000"),
            waste_pct=Decimal("0.00"),
            unit="kg",
        )

        # 3) Puzzle: margen alto (15.00€), volumen bajo (10)
        r_puzzle = Recipe.objects.create(
            restaurant=self.restaurant_a,
            name="Entrecot Madurado",
            category="Carnes",
            sale_price=Decimal("25.00"),
        )
        RecipeIngredient.objects.create(
            recipe=r_puzzle,
            inventory_item=entrecot_item,
            gross_quantity=Decimal("0.4000"),
            net_quantity=Decimal("0.4000"),
            waste_pct=Decimal("0.00"),
            unit="kg",
        )

        # 4) Dog: margen bajo (4.00€), volumen bajo (10)
        r_dog = Recipe.objects.create(
            restaurant=self.restaurant_a,
            name="Ensalada Simple",
            category="Entrantes",
            sale_price=Decimal("6.50"),
        )
        RecipeIngredient.objects.create(
            recipe=r_dog,
            inventory_item=lettuce,
            gross_quantity=Decimal("0.5000"),
            net_quantity=Decimal("0.5000"),
            waste_pct=Decimal("0.00"),
            unit="kg",
        )

        # Ventas TPV: POSSaleRecord + POSReceipt (Poster) en últimos 30 días
        conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.AGORA,
            is_active=True,
        )
        now = timezone.now()
        POSSaleRecord.objects.create(
            connection=conn,
            ticket_number="TKT-1001",
            fecha=now - datetime.timedelta(days=2),
            total=Decimal("2320.00"),
            total_tax=Decimal("210.91"),
            line_items=[
                build_line_item("Hamburguesa Trufada TPV", 100, 14.55),
                build_line_item("Patatas Bravas", 120, 5.45),
                build_line_item("Entrecot Madurado", 10, 22.73),
            ],
        )
        POSReceipt.objects.create(
            tenant=self.restaurant_a,
            poster_transaction_id="POSTER-991",
            total_amount=Decimal("65.00"),
            payment_method="CARD",
            closed_at=now - datetime.timedelta(days=1),
            raw_payload={
                "transaction_id": "POSTER-991",
                "sum": 6500,
                "products": [
                    {"product_name": "Ensalada Simple", "num": 10, "payed_sum": 6500},
                ],
            },
        )

        # Receta del restaurante B (no debe filtrarse ni contaminar medias)
        other_item = InventoryItem.objects.create(
            restaurant=self.restaurant_b,
            name="Item Ajeno",
            unit="kg",
            standard_cost=Decimal("100.0000"),
        )
        other_recipe = Recipe.objects.create(
            restaurant=self.restaurant_b,
            name="Receta Restaurante B",
            category="Otros",
            sale_price=Decimal("200.00"),
        )
        RecipeIngredient.objects.create(
            recipe=other_recipe,
            inventory_item=other_item,
            gross_quantity=Decimal("1.0000"),
            net_quantity=Decimal("1.0000"),
            waste_pct=Decimal("0.00"),
            unit="kg",
        )

        self._auth(self.owner_a)
        res = self.client.get("/api/v1/finance/menu-engineering/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()

        by_name = {item["name"]: item for item in data["recipes"]}
        self.assertEqual(set(by_name.keys()), {"Burger Trufada", "Patatas Bravas", "Entrecot Madurado", "Ensalada Simple"})
        self.assertNotIn("Receta Restaurante B", by_name)

        self.assertEqual(by_name["Burger Trufada"]["bcg_category"], "star")
        self.assertEqual(by_name["Burger Trufada"]["sales_volume"], 100.0)
        self.assertEqual(by_name["Burger Trufada"]["margin"], 13.0)

        self.assertEqual(by_name["Patatas Bravas"]["bcg_category"], "plowhorse")
        self.assertEqual(by_name["Patatas Bravas"]["sales_volume"], 120.0)

        self.assertEqual(by_name["Entrecot Madurado"]["bcg_category"], "puzzle")
        self.assertEqual(by_name["Ensalada Simple"]["bcg_category"], "dog")
        self.assertEqual(by_name["Ensalada Simple"]["sales_volume"], 10.0)

        self.assertTrue(data["food_cost_metric"]["has_data"])
        self.assertGreater(data["food_cost_metric"]["value"], 0.0)

    def test_create_recipe_endpoint_rbac_and_cross_tenant_isolation(self) -> None:
        item_a = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Harina 00",
            unit="kg",
            standard_cost=Decimal("1.8000"),
        )
        item_b = InventoryItem.objects.create(
            restaurant=self.restaurant_b,
            name="Trufa Negra B",
            unit="kg",
            standard_cost=Decimal("800.0000"),
        )

        # STAFF no puede crear escandallos (403)
        self._auth(self.staff_a)
        staff_res = self.client.post(
            "/api/v1/finance/menu-engineering/",
            {
                "name": "Pizza Margarita",
                "category": "Pizzas",
                "sale_price": "12.00",
                "ingredients": [{"inventory_item_id": item_a.pk, "net_quantity": "0.25", "waste_pct": "0"}],
            },
            format="json",
        )
        self.assertEqual(staff_res.status_code, status.HTTP_403_FORBIDDEN)

        # OWNER intenta usar inventory_item de restaurante B -> bloqueado (400) y 0 registros creados
        self._auth(self.owner_a)
        cross_res = self.client.post(
            "/api/v1/finance/menu-engineering/",
            {
                "name": "Pizza Robo",
                "category": "Pizzas",
                "sale_price": "20.00",
                "restaurant": self.restaurant_b.pk,  # debe ignorarse
                "ingredients": [{"inventory_item_id": item_b.pk, "net_quantity": "0.10", "waste_pct": "0"}],
            },
            format="json",
        )
        self.assertEqual(cross_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Recipe.objects.filter(name="Pizza Robo").exists())

        # OWNER crea receta válida calculando gross_quantity desde net_quantity y waste_pct
        ok_res = self.client.post(
            "/api/v1/finance/menu-engineering/",
            {
                "name": "Pizza Artesana",
                "category": "Pizzas",
                "sale_price": "12.00",
                "restaurant": self.restaurant_b.pk,  # debe quedar asociada a restaurant_a
                "ingredients": [
                    {
                        "inventory_item_id": item_a.pk,
                        "net_quantity": "0.4000",
                        "waste_pct": "20.00",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(ok_res.status_code, status.HTTP_201_CREATED)
        created = Recipe.objects.get(name="Pizza Artesana")
        self.assertEqual(created.restaurant_id, self.restaurant_a.pk)
        # 0.4000 / 0.80 = 0.5000 kg * 1.80 = 0.90 €
        self.assertEqual(created.theoretical_food_cost, Decimal("0.90"))
        self.assertEqual(ok_res.json()["food_cost"], 0.9)

        # STAFF sí puede leer GET
        self._auth(self.staff_a)
        staff_get = self.client.get("/api/v1/finance/menu-engineering/")
        self.assertEqual(staff_get.status_code, status.HTTP_200_OK)
        self.assertEqual(len(staff_get.json()["recipes"]), 1)

    @patch("ai_core.services.llm_router.HybridLLMRouter.route_task")
    def test_ocr_processed_updates_inventory_standard_cost_and_stock(self, mock_route) -> None:
        existing_oil = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Aceite Oliva Virgen",
            unit="ud",
            current_stock=Decimal("5.000"),
            standard_cost=Decimal("6.0000"),
        )
        # Mismo nombre en restaurante B no debe verse afectado
        other_oil = InventoryItem.objects.create(
            restaurant=self.restaurant_b,
            name="Aceite Oliva Virgen",
            unit="l",
            current_stock=Decimal("9.000"),
            standard_cost=Decimal("5.0000"),
        )

        mock_route.return_value = {
            "status": "success",
            "provider": "gemini-flash-lite-latest",
            "extracted_data": {
                "provider_name": "Oleícola Sur",
                "provider_tax_id": "B99887766",
                "invoice_number": "FAC-2026-44",
                "date": "2026-11-10",
                "total_amount": "140.00",
                "line_items": [
                    {
                        "product_name": "aceite oliva virgen",
                        "quantity": "10",
                        "unit": "l",
                        "unit_price": "8.50",
                        "total_price": "85.00",
                    },
                    {
                        "product_name": "Tomate Pera",
                        "quantity": "25",
                        "unit": "kg",
                        "unit_price": "2.20",
                        "total_price": "55.00",
                    },
                ],
            },
        }

        invoice = Invoice.objects.create(
            restaurant=self.restaurant_a,
            status=Invoice.Status.PENDING_OCR,
        )
        res = process_invoice_ocr(str(invoice.id))
        self.assertEqual(res["status"], "PROCESSED")

        existing_oil.refresh_from_db()
        self.assertEqual(existing_oil.standard_cost, Decimal("8.5000"))
        self.assertEqual(existing_oil.current_stock, Decimal("15.000"))
        self.assertEqual(existing_oil.unit, "l")

        tomato = InventoryItem.objects.get(restaurant=self.restaurant_a, name="Tomate Pera")
        self.assertEqual(tomato.standard_cost, Decimal("2.2000"))
        self.assertEqual(tomato.current_stock, Decimal("25.000"))
        self.assertEqual(tomato.unit, "kg")

        other_oil.refresh_from_db()
        self.assertEqual(other_oil.standard_cost, Decimal("5.0000"))
        self.assertEqual(other_oil.current_stock, Decimal("9.000"))

    def test_waste_log_atomic_stock_and_total_waste_and_cross_tenant_isolation(self) -> None:
        item_a = InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Salmón Fresco",
            unit="kg",
            current_stock=Decimal("4.000"),
            standard_cost=Decimal("18.0000"),
            total_waste=Decimal("1.000"),
        )
        item_b = InventoryItem.objects.create(
            restaurant=self.restaurant_b,
            name="Atún Rojo B",
            unit="kg",
            current_stock=Decimal("10.000"),
            standard_cost=Decimal("30.0000"),
        )

        self._auth(self.owner_a)

        # 1) Intento cross-tenant en API
        cross_res = self.client.post(
            "/api/v1/finance/waste-logs/",
            {
                "inventory_item_id": item_b.pk,
                "quantity": "2.000",
                "reason": "SPOILAGE",
            },
            format="json",
        )
        self.assertEqual(cross_res.status_code, status.HTTP_400_BAD_REQUEST)
        item_b.refresh_from_db()
        self.assertEqual(item_b.current_stock, Decimal("10.000"))
        self.assertEqual(item_b.total_waste, Decimal("0.000"))

        # 2) Validación de modelo cross-tenant
        with self.assertRaises(ValidationError):
            WasteLog.objects.create(
                restaurant=self.restaurant_a,
                inventory_item=item_b,
                quantity=Decimal("1.000"),
                reason=WasteLog.Reason.SPOILAGE,
            )

        # 3) Registro válido (2.500 kg * 18.00€ = 45.00€)
        res1 = self.client.post(
            "/api/v1/finance/waste-logs/",
            {
                "inventory_item_id": item_a.pk,
                "date": timezone.localdate().isoformat(),
                "quantity": "2.500",
                "reason": "SPOILAGE",
                "notes": "Cámara 2 subida temp",
            },
            format="json",
        )
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        payload1 = res1.json()
        self.assertEqual(payload1["estimated_cost"], 45.0)
        item_a.refresh_from_db()
        self.assertEqual(item_a.total_waste, Decimal("3.500"))
        self.assertEqual(item_a.current_stock, Decimal("1.500"))

        # 4) Registro que supera current_stock restante (3.000 > 1.500) -> stock queda en 0.000
        res2 = self.client.post(
            "/api/v1/finance/waste-logs/",
            {
                "inventory_item_id": item_a.pk,
                "date": timezone.localdate().isoformat(),
                "quantity": "3.000",
                "reason": "PREP_ERROR",
            },
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        item_a.refresh_from_db()
        self.assertEqual(item_a.total_waste, Decimal("6.500"))
        self.assertEqual(item_a.current_stock, Decimal("0.000"))

        # 5) GET waste-logs aislado al tenant A
        list_res = self.client.get("/api/v1/finance/waste-logs/")
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.json()), 2)

        # Tenant B ve 0 mermas
        self._auth(self.owner_b)
        list_b = self.client.get("/api/v1/finance/waste-logs/")
        self.assertEqual(list_b.status_code, status.HTTP_200_OK)
        self.assertEqual(list_b.json(), [])

    def test_sync_inventory_item_from_line_case_insensitive_constraint_and_race_recovery(self) -> None:
        from django.db import IntegrityError, transaction

        from finance.tasks import _sync_inventory_item_from_line

        # 1. Constraint DB impide duplicado case-insensitive en mismo restaurante
        InventoryItem.objects.create(
            restaurant=self.restaurant_a,
            name="Harina Panadera",
            unit="kg",
            current_stock=Decimal("10.000"),
            standard_cost=Decimal("1.5000"),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                InventoryItem.objects.create(
                    restaurant=self.restaurant_a,
                    name="harina panadera",
                    unit="kg",
                    current_stock=Decimal("2.000"),
                )

        # 2. Simular race condition READ COMMITTED: primera lectura devuelve None,
        # create() lanza IntegrityError porque otra transacción insertó entre tanto,
        # y el fallback re-consulta con select_for_update() y suma el stock sin duplicar.
        original_filter = InventoryItem.objects.filter
        calls = {"count": 0}

        def simulated_race_filter(*args, **kwargs):
            qs = original_filter(*args, **kwargs)
            if kwargs.get("name__iexact") == "harina panadera":
                calls["count"] += 1
                if calls["count"] == 1:
                    return InventoryItem.objects.none()
            return qs

        with patch.object(InventoryItem.objects, "filter", side_effect=simulated_race_filter):
            synced = _sync_inventory_item_from_line(
                restaurant=self.restaurant_a,
                prod_name="  harina panadera  ",
                qty=Decimal("5.000"),
                unit="kg",
                unit_price=Decimal("1.7500"),
            )

        self.assertEqual(
            InventoryItem.objects.filter(restaurant=self.restaurant_a, name__iexact="harina panadera").count(),
            1,
        )
        self.assertEqual(synced.current_stock, Decimal("15.000"))
        self.assertEqual(synced.standard_cost, Decimal("1.7500"))

    def test_h25_food_cost_excludes_mismatch_and_uses_net_purchases_without_vat(self) -> None:
        from finance.services.costs_service import build_menu_engineering_overview

        today = timezone.localdate()
        # 1) Factura válida MATCH con subtotal_amount explícito (100 neto, 121 bruto)
        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Proveedor Neto",
            date=today,
            subtotal_amount=Decimal("100.00"),
            tax_amount=Decimal("21.00"),
            total_amount=Decimal("121.00"),
            status=Invoice.Status.PROCESSED,
            tax_match_status=Invoice.TaxMatchStatus.MATCH,
        )
        # 2) Factura válida sin subtotal_amount (200 neto = 220 total - 20 tax)
        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Proveedor Fallback Neto",
            date=today,
            subtotal_amount=None,
            tax_amount=Decimal("20.00"),
            total_amount=Decimal("220.00"),
            status=Invoice.Status.PROCESSED,
            tax_match_status=Invoice.TaxMatchStatus.MISSING_RECIPIENT,
        )
        # 3) Factura MISMATCH (CIF ajeno) -> DEBE excluirse de compras e invoices_count
        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Proveedor CIF Ajeno",
            date=today,
            subtotal_amount=Decimal("500.00"),
            tax_amount=Decimal("105.00"),
            total_amount=Decimal("605.00"),
            status=Invoice.Status.PROCESSED,
            tax_match_status=Invoice.TaxMatchStatus.MISMATCH,
        )

        # Ventas TPV netas = 1000.00 € (1100 bruto - 100 IVA)
        conn = POSConnection.objects.create(
            user=self.owner_a,
            provider_name=POSConnection.Provider.AGORA,
            is_active=True,
        )
        POSSaleRecord.objects.create(
            connection=conn,
            ticket_number="TKT-NET-1",
            fecha=timezone.now(),
            total=Decimal("1100.00"),
            total_tax=Decimal("100.00"),
        )

        overview = build_menu_engineering_overview(self.restaurant_a)
        # Compras netas = 100 + 200 = 300 € -> 300 / 1000 * 100 = 30.0%
        self.assertEqual(overview["invoices_count"], 2)
        self.assertTrue(overview["food_cost_metric"]["has_data"])
        self.assertEqual(overview["food_cost_metric"]["value"], 30.0)

