"""
ai_core/tests/test_baseline_integration.py
------------------------------------------
Tests de integración entre el Baseline Histórico 3M (`MonthlyFinancialBaseline`)
y el motor analítico/IA (`MetricsService`, `DashboardKPIView`, `PromptBuilder`, `RestaurantRAGService`):
  - Precedencia sin doble conteo: verified_live -> manual_baseline -> none
  - Cero placeholders hardcoded (10000.00 / 68.5 / 1250.0 eliminados)
  - Invarianza de PromptBuilder.fingerprint() al añadir/editar baselines
  - Inyección segura en bloque [3] dinámico del RAG con etiqueta SELF_DECLARED_BASELINE
  - Aislamiento estricto entre tenants y guardia _assert_isolation
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from ai_core.services.metrics_service import MetricsService
from ai_core.services.prompt_builder import TAG_HISTORICAL_BASELINE, PromptBuilder
from ai_core.services.rag_service import RestaurantRAGService, TenantIsolationError
from finance.models import Invoice, LaborCost, MonthlyFinancialBaseline
from finance.services.baseline_service import get_target_three_months
from pos_integrations.models import POSConnection, POSSaleRecord
from users.models import CustomUser, Restaurant


class BaselineAnalyticsAndRAGIntegrationTests(TestCase):
    client: Any

    def setUp(self):
        self.client: Any = APIClient()
        self.owner_a = CustomUser.objects.create_user(
            email="ai_base_a@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_a = Restaurant.objects.create(
            name="Restaurante IA Alfa",
            owner=self.owner_a,
            tax_id="B33333333",
            is_pro=True,
        )

        self.owner_b = CustomUser.objects.create_user(
            email="ai_base_b@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        self.restaurant_b = Restaurant.objects.create(
            name="Restaurante IA Beta",
            owner=self.owner_b,
            tax_id="B44444444",
            is_pro=True,
        )

    def _create_confirmed_baseline(self, restaurant, sales="30000.00", fb="9000.00", labor="7500.00"):
        targets = get_target_three_months()
        created = []
        for meta in targets:
            obj, _ = MonthlyFinancialBaseline.objects.update_or_create(
                restaurant=restaurant,
                period_year=meta["period_year"],
                period_month=meta["period_month"],
                defaults={
                    "status": MonthlyFinancialBaseline.Status.CONFIRMED,
                    "source": MonthlyFinancialBaseline.Source.MANUAL_WEB,
                    "is_deleted": False,
                    "total_sales": Decimal(sales),
                    "fb_purchases": Decimal(fb),
                    "labor_gross_salaries": Decimal(labor),
                    "fixed_rent_costs": Decimal("3000.00"),
                    "opening_days": 26,
                },
            )
            created.append(obj)
        restaurant.historical_onboarding_status = Restaurant.HistoricalOnboardingStatus.COMPLETED
        restaurant.save(update_fields=["historical_onboarding_status"])
        return created

    def test_precedence_none_to_manual_baseline_to_verified_live_no_double_counting(self):
        self.client.force_authenticate(user=self.owner_a)

        # 1. Estado vacío ('none'): sin placeholders 10000.00 / 68.5 / 1250.0
        m_empty = MetricsService.get_dashboard_metrics(self.restaurant_a)
        self.assertEqual(m_empty["data_source"], "none")
        self.assertEqual(m_empty["data_origin"], "NONE")
        self.assertEqual(m_empty["gross_margin"], 0.0)
        self.assertEqual(m_empty["food_cost"], 0.0)
        self.assertEqual(m_empty["weekly_savings"], 0.0)
        self.assertEqual(m_empty["cash_balance"], 0.0)
        self.assertEqual(m_empty["pos_sales_today"], 0.0)
        self.assertIsNone(m_empty["fiscal_health_score"])

        kpi_empty = self.client.get("/api/v1/dashboard/kpis/")
        self.assertEqual(kpi_empty.status_code, status.HTTP_200_OK)
        self.assertEqual(kpi_empty.data["data_source"], "none")
        self.assertEqual(kpi_empty.data["total_revenue"], 0.0)

        # Un DRAFT no confirmado NO debe activar manual_baseline
        targets = get_target_three_months()
        draft = MonthlyFinancialBaseline.objects.create(
            restaurant=self.restaurant_a,
            period_year=targets[0]["period_year"],
            period_month=targets[0]["period_month"],
            status=MonthlyFinancialBaseline.Status.DRAFT,
            total_sales=Decimal("50000.00"),
            fb_purchases=Decimal("15000.00"),
        )
        self.assertEqual(MetricsService.get_dashboard_metrics(self.restaurant_a)["data_source"], "none")
        draft.is_deleted = True
        draft.save(update_fields=["is_deleted"])

        # 2. Baseline confirmado -> manual_baseline (30k ventas, 9k COGS = 30%, 7.5k labor = 25%, Prime 55%)
        self._create_confirmed_baseline(self.restaurant_a, sales="30000.00", fb="9000.00", labor="7500.00")
        m_base = MetricsService.get_dashboard_metrics(self.restaurant_a)
        self.assertEqual(m_base["data_source"], "manual_baseline")
        self.assertEqual(m_base["data_origin"], "SELF_DECLARED_BASELINE")
        self.assertEqual(m_base["food_cost"], 30.0)
        self.assertEqual(m_base["labor_cost"], 25.0)
        self.assertEqual(m_base["prime_cost"], 55.0)
        self.assertEqual(m_base["gross_margin"], 70.0)
        self.assertEqual(m_base["avg_monthly_sales"], 30000.0)

        kpi_base = self.client.get("/api/v1/dashboard/kpis/")
        self.assertEqual(kpi_base.status_code, status.HTTP_200_OK)
        self.assertEqual(kpi_base.data["data_source"], "manual_baseline")
        self.assertEqual(kpi_base.data["data_origin"], "SELF_DECLARED_BASELINE")
        self.assertEqual(kpi_base.data["historical_onboarding_status"], "COMPLETED")
        self.assertEqual(kpi_base.data["total_revenue"], 30000.0)
        self.assertEqual(kpi_base.data["food_cost"]["percentage"], 30.0)
        self.assertEqual(kpi_base.data["labor_cost"]["percentage"], 25.0)

        # 3. Datos live reales (TPV + Facturas + Labor) -> verified_live SIN sumar los 30k del baseline
        conn = POSConnection.objects.create(user=self.owner_a, provider_name="AGORA", merchant_id="LIVE-A")
        POSSaleRecord.objects.create(
            connection=conn,
            ticket_number="TKT-LIVE-1",
            fecha=timezone.now(),
            total=Decimal("11000.00"),
            total_tax=Decimal("1000.00"),  # 10.000 neto
        )
        Invoice.objects.create(
            restaurant=self.restaurant_a,
            supplier="Proveedor Live",
            total_amount=Decimal("2000.00"),
            date=timezone.now().date(),
            status=Invoice.Status.PROCESSED,
        )
        LaborCost.objects.create(
            restaurant=self.restaurant_a,
            period_start=timezone.now().date(),
            period_end=timezone.now().date(),
            gross_salary=Decimal("3000.00"),
        )

        m_live = MetricsService.get_dashboard_metrics(self.restaurant_a)
        self.assertEqual(m_live["data_source"], "verified_live")
        self.assertEqual(m_live["data_origin"], "VERIFIED")
        self.assertEqual(m_live["avg_monthly_sales"], 10000.0)
        self.assertEqual(m_live["food_cost"], 20.0)
        self.assertEqual(m_live["labor_cost"], 30.0)

        kpi_live = self.client.get("/api/v1/dashboard/kpis/")
        self.assertEqual(kpi_live.status_code, status.HTTP_200_OK)
        self.assertEqual(kpi_live.data["data_source"], "verified_live")
        self.assertEqual(kpi_live.data["total_revenue"], 10000.0)
        self.assertEqual(kpi_live.data["food_cost"]["percentage"], 20.0)
        self.assertEqual(kpi_live.data["labor_cost"]["percentage"], 30.0)

    def test_prompt_fingerprint_invariant_and_rag_injection_with_isolation(self):
        rag = RestaurantRAGService()
        builder = PromptBuilder("Reglas Anti-HERMES compartidas.")
        profile_a = rag.get_tenant_profile(self.restaurant_a.pk)

        # Fingerprint antes de existir baseline
        fp_before = builder.build(profile_a, rag.retrieve_relevant_context(self.restaurant_a.pk)).fingerprint()

        # Crear baselines confirmados para Tenant A y Tenant B
        self._create_confirmed_baseline(self.restaurant_a, sales="24000.00", fb="7200.00", labor="6000.00")
        b_list = self._create_confirmed_baseline(self.restaurant_b, sales="99999.00", fb="11111.00", labor="22222.00")

        sections_a = rag.retrieve_relevant_context(self.restaurant_a.pk)
        built_after = builder.build(profile_a, sections_a)
        fp_after = built_after.fingerprint()

        # El fingerprint del prefijo cacheable [1]+[2] debe ser 100% invariante
        self.assertEqual(fp_before, fp_after)

        # El bloque [3] dinámico debe contener <historical_baseline_3m> con disclaimer Anti-HERMES
        baseline_sections = [s for s in sections_a if s.name == "historical_baseline_3m"]
        self.assertEqual(len(baseline_sections), 1)
        sec = baseline_sections[0]
        self.assertEqual(sec.kind, "dynamic")
        self.assertEqual(sec.priority, 100)
        self.assertIn(f"<{TAG_HISTORICAL_BASELINE}>", sec.content)
        self.assertIn("SELF_DECLARED_BASELINE (no auditado fiscalmente)", sec.content)
        self.assertIn("24000.00", sec.content)

        # Aislamiento estricto: el contexto de A jamás contiene los datos de B
        self.assertNotIn("99999.00", built_after.full_context)

        # Defensa en profundidad: _assert_isolation explota si entra un baseline ajeno
        with self.assertRaises(TenantIsolationError):
            rag._assert_isolation(self.restaurant_a.pk, profile_a, [], [], baselines=[b_list[0]])
