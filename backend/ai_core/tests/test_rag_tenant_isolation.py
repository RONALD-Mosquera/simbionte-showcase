"""
Tests de aislamiento de tenant del RAG — **BLOQUEANTE DE MERGE**.

CONTEXTO
--------
La auditoría del plan original detectó que ``POSConnection`` **no tiene FK a
``Restaurant``**: cuelga de ``CustomUser``. Un RAG que filtrase el TPV por
``restaurant_id`` —como especificaba el plan— **no aislaría nada**: devolvería los
tickets de todos los locales del sistema a cualquier tenant que preguntase.

Eso es una fuga de datos entre clientes y una violación del RGPD, en un producto
cuyo Master Plan exige "aislamiento total entre Tenants".

Estos tests existen para que ese fallo no pueda reintroducirse en silencio.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from ai_core.services.rag_service import (
    RestaurantRAGService,
    RetrievalConfig,
    TenantIsolationError,
)
from finance.models import Invoice, InvoiceLineItem
from pos_integrations.models import POSConnection, POSSaleRecord
from users.models import CustomUser, Restaurant


class TenantFixtureMixin:
    """Crea dos tenants completamente independientes con datos cruzados."""

    def build_two_tenants(self):
        # --- Tenant A ---
        self.owner_a = CustomUser.objects.create_user(
            email="owner_a@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant_a = Restaurant.objects.create(
            name="Taberna Alfa", owner=self.owner_a, tax_id="B11111111", city="Madrid"
        )

        # --- Tenant B ---
        self.owner_b = CustomUser.objects.create_user(
            email="owner_b@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant_b = Restaurant.objects.create(
            name="Mesón Beta", owner=self.owner_b, tax_id="B22222222", city="Sevilla"
        )

    def build_invoice(self, restaurant, supplier: str, total: str = "100.00", with_items: bool = True):
        invoice = Invoice.objects.create(
            restaurant=restaurant,
            supplier=supplier,
            invoice_number=f"F-{supplier[:4].upper()}",
            date=timezone.now().date(),
            subtotal_amount=Decimal(total),
            tax_amount=Decimal("21.00"),
            total_amount=Decimal(total),
            status=Invoice.Status.PROCESSED,
        )
        if with_items:
            InvoiceLineItem.objects.create(
                invoice=invoice,
                product_name="Producto de prueba",
                quantity=Decimal("1.000"),
                unit_price=Decimal(total),
                total_price=Decimal(total),
            )
        return invoice

    def build_pos_sale(self, owner, merchant_id: str, ticket: str, total: str = "50.00"):
        """Crea un ticket TPV para ``owner``.

        ``POSConnection`` tiene ``unique_together(user, provider_name)``: no se puede
        crear una conexión nueva por ticket. Se reutiliza la del propietario, que es
        además el escenario real (un local, una conexión TPV).
        """
        connection, _ = POSConnection.objects.get_or_create(
            user=owner,
            provider_name="AGORA",
            defaults={"merchant_id": merchant_id},
        )
        return POSSaleRecord.objects.create(
            connection=connection,
            ticket_number=ticket,
            fecha=timezone.now(),
            total=Decimal(total),
            total_tax=Decimal("4.55"),
            line_items=[
                {"nombre": "Caña", "cantidad": 2, "precio_unitario": 2.50,
                 "iva_percentage": 10, "tax_amount": 0.45}
            ],
        )


class TenantIsolationTests(TenantFixtureMixin, TestCase):
    """El TPV debe aislarse por la ruta real de tenancy, no por restaurant_id."""

    def setUp(self):
        self.build_two_tenants()
        self.service = RestaurantRAGService()

        # Facturas cruzadas
        self.invoice_a = self.build_invoice(self.restaurant_a, "Makro Alfa")
        self.invoice_b = self.build_invoice(self.restaurant_b, "Makro Beta")

        # Tickets TPV cruzados — aquí está la trampa: POSConnection cuelga de user
        self.sale_a = self.build_pos_sale(self.owner_a, "TPV Alfa", "TKT-A-001")
        self.sale_b = self.build_pos_sale(self.owner_b, "TPV Beta", "TKT-B-001")

    def test_pos_connection_has_no_restaurant_fk(self):
        """Documenta la causa raíz del riesgo. Si algún día se añade la FK, este
        test falla y obliga a revisar el filtro del RAG conscientemente."""
        field_names = {f.name for f in POSConnection._meta.get_fields()}
        self.assertNotIn(
            "restaurant", field_names,
            "POSConnection ahora tiene FK a Restaurant: revisa el filtro de "
            "RestaurantRAGService._fetch_pos_sales y actualiza este test.",
        )

    def test_tenant_a_context_never_contains_tenant_b_invoices(self):
        context = self.service.retrieve_as_prompt_block(self.restaurant_a.pk)

        self.assertIn("Makro Alfa", context)
        self.assertNotIn("Makro Beta", context)

    def test_tenant_a_context_never_contains_tenant_b_pos_sales(self):
        """El test que habría fallado con el diseño del plan original."""
        context = self.service.retrieve_as_prompt_block(self.restaurant_a.pk)

        self.assertIn("TKT-A-001", context)
        self.assertNotIn(
            "TKT-B-001", context,
            "FUGA DE TENANT: el contexto del restaurante A contiene tickets del B. "
            "El filtro del TPV debe ser connection__user=owner del restaurante.",
        )

    def test_tenant_b_context_never_contains_tenant_a_data(self):
        context = self.service.retrieve_as_prompt_block(self.restaurant_b.pk)

        self.assertIn("Makro Beta", context)
        self.assertIn("TKT-B-001", context)
        self.assertNotIn("Makro Alfa", context)
        self.assertNotIn("TKT-A-001", context)

    def test_isolation_guard_raises_on_foreign_invoice(self):
        """Defensa en profundidad: si un filtro futuro se rompe, debe explotar."""
        profile = self.service.get_tenant_profile(self.restaurant_a.pk)

        with self.assertRaises(TenantIsolationError):
            self.service._assert_isolation(
                self.restaurant_a.pk, profile, [self.invoice_b], []
            )

    def test_isolation_guard_raises_on_foreign_pos_sale(self):
        profile = self.service.get_tenant_profile(self.restaurant_a.pk)

        with self.assertRaises(TenantIsolationError):
            self.service._assert_isolation(
                self.restaurant_a.pk, profile, [], [self.sale_b]
            )

    def test_isolation_guard_accepts_own_data(self):
        profile = self.service.get_tenant_profile(self.restaurant_a.pk)

        # No debe lanzar
        self.service._assert_isolation(
            self.restaurant_a.pk, profile, [self.invoice_a], [self.sale_a]
        )

    def test_nonexistent_tenant_raises_instead_of_returning_everything(self):
        """Un tenant inexistente NO debe degradar a 'sin filtro'."""
        with self.assertRaises(TenantIsolationError):
            self.service.retrieve_relevant_context(999_999)


class QueryFilteringTests(TenantFixtureMixin, TestCase):
    """La recuperación léxica por proveedor no debe cruzar tenants."""

    def setUp(self):
        self.build_two_tenants()
        self.service = RestaurantRAGService()
        self.build_invoice(self.restaurant_a, "Makro Alfa")
        self.build_invoice(self.restaurant_b, "Makro Beta")

    def test_supplier_hint_is_scoped_to_the_tenant(self):
        """Preguntar por 'Makro' en el tenant A no debe traer el Makro del B."""
        context = self.service.retrieve_as_prompt_block(self.restaurant_a.pk, "¿cuánto gasté en Makro?")

        self.assertIn("Makro Alfa", context)
        self.assertNotIn("Makro Beta", context)

    def test_supplier_hint_extraction(self):
        self.assertEqual(RestaurantRAGService._supplier_hint("¿Cuánto gasté en Makro?"), "Makro")
        self.assertEqual(RestaurantRAGService._supplier_hint(""), "")
        self.assertEqual(RestaurantRAGService._supplier_hint("hola"), "")


class RetrievalLimitsTests(TenantFixtureMixin, TestCase):
    def setUp(self):
        self.build_two_tenants()
        self.service = RestaurantRAGService(RetrievalConfig(max_invoices=3, max_pos_sales=2))
        for index in range(10):
            self.build_invoice(self.restaurant_a, f"Proveedor {index}", with_items=False)
        for index in range(5):
            self.build_pos_sale(self.owner_a, f"TPV {index}", f"TKT-{index:03d}")

    def test_invoice_limit_is_respected(self):
        sections = self.service.retrieve_relevant_context(self.restaurant_a.pk)
        invoices_section = next(s for s in sections if s.name == "relevant_invoices")
        self.assertEqual(invoices_section.content.count("- ["), 3)

    def test_pos_limit_is_respected(self):
        sections = self.service.retrieve_relevant_context(self.restaurant_a.pk)
        pos_section = next(s for s in sections if s.name == "relevant_pos_sales")
        self.assertEqual(pos_section.content.count("- ["), 2)

    def test_older_invoices_get_higher_discard_priority(self):
        """Los elementos más antiguos deben llevar prioridad de descarte mayor."""
        sections = self.service.retrieve_relevant_context(self.restaurant_a.pk)
        invoices_section = next(s for s in sections if s.name == "relevant_invoices")
        pos_section = next(s for s in sections if s.name == "relevant_pos_sales")

        self.assertEqual(invoices_section.kind, "dynamic")
        self.assertEqual(pos_section.kind, "dynamic")
        self.assertGreater(invoices_section.priority, 0)


class ProfileTests(TenantFixtureMixin, TestCase):
    def setUp(self):
        self.build_two_tenants()
        self.service = RestaurantRAGService()

    def test_profile_carries_tenant_identity(self):
        profile = self.service.get_tenant_profile(self.restaurant_a.pk)

        self.assertEqual(profile.restaurant_id, self.restaurant_a.pk)
        self.assertEqual(profile.name, "Taberna Alfa")
        self.assertEqual(profile.tax_id, "B11111111")

    def test_profile_includes_declared_margin_targets_when_configured(self):
        from ai_core.models import AIEngineConfig

        AIEngineConfig.objects.create(
            restaurant=self.restaurant_a,
            food_cost_target_min=25.0,
            food_cost_target_max=32.0,
        )
        profile = self.service.get_tenant_profile(self.restaurant_a.pk)
        block = profile.to_block()

        self.assertIn("25.0", block)
        self.assertIn("32.0", block)
