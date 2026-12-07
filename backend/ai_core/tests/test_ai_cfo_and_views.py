from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from ai_core.services import ai_cfo
from ai_core.services.llm_router import HybridLLMRouter
from ai_core.services.metrics_service import MetricsService
from finance.models import Alert, Invoice, InvoiceLineItem
from users.models import CustomUser, Restaurant


class AICFOServiceTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email="cfo_tester@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant = Restaurant.objects.create(name="Restaurante CFO", owner=self.user)

    @override_settings(USE_SANDBOX_MOCKS=True)
    def test_simulate_ocr_and_enrichment(self):
        invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.MANUAL,
        )
        result = ai_cfo.analyze_invoice(invoice.id)
        self.assertTrue(result)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PROCESSED)
        self.assertIsNotNone(invoice.supplier)
        total = invoice.total_amount
        assert total is not None
        self.assertGreater(total, Decimal("0.00"))
        self.assertGreater(invoice.line_items.count(), 0)

    @override_settings(USE_SANDBOX_MOCKS=False)
    def test_analyze_invoice_pending_ocr_returns_false_without_sandbox_mocks(self):
        invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            status=Invoice.Status.PENDING_OCR,
            source=Invoice.Source.MANUAL,
        )
        result = ai_cfo.analyze_invoice(invoice.id)
        self.assertFalse(result)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PENDING_OCR)

    def test_hybrid_deduplication_fusion(self):
        today = timezone.now().date()
        tpv_invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="TPV POS",
            total_amount=Decimal("150.00"),
            date=today,
            source=Invoice.Source.TPV,
            status=Invoice.Status.PROCESSED,
        )
        manual_invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Frutas y Verduras Hermanos",
            total_amount=Decimal("150.00"),
            date=today,
            source=Invoice.Source.MANUAL,
            status=Invoice.Status.PROCESSED,
        )
        duplicate_merged = ai_cfo.check_and_handle_duplicates(manual_invoice)
        self.assertTrue(duplicate_merged)

        tpv_invoice.refresh_from_db()
        manual_invoice.refresh_from_db()
        self.assertEqual(tpv_invoice.source, Invoice.Source.HYBRID)
        self.assertTrue(tpv_invoice.is_merged)
        self.assertEqual(manual_invoice.status, Invoice.Status.DUPLICATE)

    def test_fraud_heuristic_round_amount(self):
        invoice = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Distribuidora X",
            total_amount=Decimal("500.00"),
            date=timezone.now().date(),
            source=Invoice.Source.MANUAL,
            status=Invoice.Status.PROCESSED,
        )
        ai_cfo.check_fraud(invoice)
        alerts = Alert.objects.filter(invoice=invoice, type=Alert.AlertType.FRAUD_DETECTED)
        self.assertTrue(alerts.exists())

    @override_settings(N8N_CRITICAL_ALERT_WEBHOOK_URL="https://n8n.simbionte.test/webhook/critical-alert")
    @patch("utils.helpers.safe_celery_delay")
    def test_price_spikes_uses_real_history_no_toy_rules_and_dispatches_critical(self, mock_delay):
        from finance.tasks import send_critical_alert_whatsapp_task

        # Sin histórico real: aceite caro NO genera regla toy de "Cash & Carry" / "32€"
        oil_inv = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Oleícola Real",
            total_amount=Decimal("90.00"),
            date=timezone.now().date(),
            source=Invoice.Source.MANUAL,
            status=Invoice.Status.PROCESSED,
        )
        InvoiceLineItem.objects.create(
            invoice=oil_inv,
            product_name="Aceite Girasol 25L",
            quantity=Decimal("2.00"),
            unit="ud",
            unit_price=Decimal("45.00"),
            total_price=Decimal("90.00"),
        )
        ai_cfo.check_price_spikes(oil_inv)
        self.assertFalse(Alert.objects.filter(invoice=oil_inv, description__icontains="Cash & Carry").exists())

        # Con histórico real de 10.00€ -> subida a 18.00€ (+80% >= +50%) -> CRITICAL + WhatsApp dispatch
        hist_inv = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Huerta Real",
            total_amount=Decimal("10.00"),
            date=timezone.now().date() - timezone.timedelta(days=10),
            source=Invoice.Source.MANUAL,
            status=Invoice.Status.PROCESSED,
        )
        InvoiceLineItem.objects.create(
            invoice=hist_inv,
            product_name="Tomate Pera",
            quantity=Decimal("1.00"),
            unit="kg",
            unit_price=Decimal("10.00"),
            total_price=Decimal("10.00"),
        )
        spike_inv = Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Huerta Real",
            total_amount=Decimal("18.00"),
            date=timezone.now().date(),
            source=Invoice.Source.MANUAL,
            status=Invoice.Status.PROCESSED,
        )
        InvoiceLineItem.objects.create(
            invoice=spike_inv,
            product_name="Tomate Pera",
            quantity=Decimal("1.00"),
            unit="kg",
            unit_price=Decimal("18.00"),
            total_price=Decimal("18.00"),
        )
        ai_cfo.check_price_spikes(spike_inv)
        alert = Alert.objects.filter(
            invoice=spike_inv,
            type=Alert.AlertType.PRICE_SPIKE,
            severity=Alert.Severity.CRITICAL,
        ).first()
        self.assertIsNotNone(alert)
        assert alert is not None
        mock_delay.assert_called_once_with(send_critical_alert_whatsapp_task, alert.id)

    def test_metrics_service_kpis(self):
        from pos_integrations.models import POSConnection, POSSaleRecord

        Invoice.objects.create(
            restaurant=self.restaurant,
            supplier="Makro",
            total_amount=Decimal("2500.00"),
            date=timezone.now().date(),
            status=Invoice.Status.PROCESSED,
        )
        # Sin ingresos TPV ni LaborCost, no debe inventar 10000.00 ni 68.5
        metrics_no_rev = MetricsService.get_dashboard_metrics(self.restaurant)
        self.assertEqual(metrics_no_rev["food_cost"], 0.0)
        self.assertEqual(metrics_no_rev["gross_margin"], 0.0)
        self.assertEqual(metrics_no_rev["data_source"], "verified_live")

        # Con ingresos TPV netos reales de 10000.00 -> food_cost 25.0%, gross_margin 75.0%
        conn = POSConnection.objects.create(
            user=self.user,
            provider_name="AGORA",
            merchant_id="M-KPI-TEST",
        )
        POSSaleRecord.objects.create(
            connection=conn,
            ticket_number="TKT-KPI-001",
            fecha=timezone.now(),
            total=Decimal("11000.00"),
            total_tax=Decimal("1000.00"),
        )
        metrics = MetricsService.get_dashboard_metrics(self.restaurant)
        self.assertIn("food_cost", metrics)
        self.assertIn("gross_margin", metrics)
        self.assertEqual(metrics["food_cost"], 25.0)
        self.assertEqual(metrics["gross_margin"], 75.0)
        self.assertEqual(metrics["data_origin"], "VERIFIED")


class HybridLLMRouterTests(TestCase):
    """Tests del contrato del router.

    NOTA (Ticket 2.1 corregido): los dos tests que había aquí verificaban el
    comportamiento DEFECTUOSO anterior. ``test_router_fast_extraction_fallback``
    afirmaba que sin API key el router devolvía ``status="success"`` con una factura
    inventada, y ``test_router_complex_audit_fallback`` llamaba a ``causal_audit``
    sin ``restaurant_id``. Ambos comportamientos se han eliminado conscientemente:

      * sin credenciales y sin simulación autorizada → error explícito, nunca datos demo;
      * sin tenant → error, porque el RAG no puede filtrar y habría fuga entre clientes.

    La cobertura de estos casos vive ahora en ``ai_core/tests/test_router_integration.py``.
    """

    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email="router_tests@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant = Restaurant.objects.create(name="Router Tests", owner=self.user)

    def test_unknown_task_type_is_rejected(self):
        router = HybridLLMRouter()
        with self.assertRaises(ValueError):
            router.route_task("tarea_inexistente", {})

    def test_causal_audit_requires_tenant_context(self):
        from ai_core.services.llm_router import TenantContextRequired

        router = HybridLLMRouter()
        with self.assertRaises(TenantContextRequired):
            router.route_task("causal_audit", {"query": "analizar costos"})

    def test_ocr_without_file_returns_explicit_error(self):
        router = HybridLLMRouter()
        result = router.route_task("fast_extraction", {}, restaurant_id=self.restaurant.pk)

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"], "missing_file_bytes")


class AICoreViewsTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIRequestFactory
        self.factory = APIRequestFactory()
        self.user_no_rest = CustomUser.objects.create_user(
            email="no_restaurant@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
            is_pro=True,
            subscription_plan="PRO",
        )

    def test_alert_viewset_user_without_restaurant_returns_empty(self):
        from rest_framework import status
        from rest_framework.test import force_authenticate

        from ai_core.views import AlertViewSet

        view = AlertViewSet.as_view({"get": "list"})
        req = self.factory.get("/api/v1/dashboard/alerts/")
        force_authenticate(req, user=self.user_no_rest)
        res = view(req)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data, [])

    def test_dashboard_metrics_user_without_restaurant(self):
        from rest_framework import status
        from rest_framework.test import force_authenticate

        from ai_core.views import DashboardMetricsView

        view = DashboardMetricsView.as_view()
        req = self.factory.get("/api/v1/dashboard/dashboard/")
        force_authenticate(req, user=self.user_no_rest)
        res = view(req)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["gross_margin"], 0.0)

    def test_gamification_metrics_user_without_restaurant(self):
        from rest_framework import status
        from rest_framework.test import force_authenticate

        from ai_core.views import GamificationMetricsView

        view = GamificationMetricsView.as_view()
        req = self.factory.get("/api/v1/dashboard/gamification/")
        force_authenticate(req, user=self.user_no_rest)
        res = view(req)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["streak"]["current"], 0)

    def test_alert_viewset_is_readonly_with_dismiss_action(self):
        from rest_framework import status
        from rest_framework.test import APIClient

        from ai_core.serializers import AlertSerializer

        owner = CustomUser.objects.create_user(
            email="alert_ro_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        rest = Restaurant.objects.create(name="Alert RO", owner=owner, is_pro=True)
        alert = Alert.objects.create(
            restaurant=rest,
            type=Alert.AlertType.STOCK_ALERT,
            severity=Alert.Severity.MEDIUM,
            title="Alerta original",
            description="Descripción forense",
        )

        # Los campos forenses son read-only en AlertSerializer
        ser = AlertSerializer(
            instance=alert,
            data={"title": "Manipulada", "severity": "CRITICAL", "is_dismissed": True},
            partial=True,
        )
        self.assertTrue(ser.is_valid(), msg=ser.errors)
        self.assertNotIn("title", ser.validated_data)
        self.assertNotIn("severity", ser.validated_data)

        api = APIClient()
        api.force_authenticate(user=owner)

        self.assertEqual(api.get("/api/v1/dashboard/alerts/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            api.post("/api/v1/dashboard/alerts/", {"title": "Nueva"}, format="json").status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            api.patch(
                f"/api/v1/dashboard/alerts/{alert.id}/", {"title": "Hack"}, format="json"
            ).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            api.delete(f"/api/v1/dashboard/alerts/{alert.id}/").status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        res_dismiss = api.post(f"/api/v1/dashboard/alerts/{alert.id}/dismiss/")
        self.assertEqual(res_dismiss.status_code, status.HTTP_200_OK)
        alert.refresh_from_db()
        self.assertTrue(alert.is_dismissed)

    def test_dashboard_kpi_view_uses_subtotal_coalesce_ai_config_and_break_even(self):
        from rest_framework import status
        from rest_framework.test import APIClient

        from ai_core.models import AIEngineConfig
        from finance.models import LaborCost
        from pos_integrations.models import POSConnection, POSSaleRecord

        owner = CustomUser.objects.create_user(
            email="kpi_coalesce@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
            is_pro=True,
            subscription_plan="PRO",
        )
        rest = Restaurant.objects.create(name="KPI Coalesce", owner=owner, is_pro=True)
        AIEngineConfig.objects.create(
            restaurant=rest,
            food_cost_target_max=28.0,
            labor_cost_target_max=32.0,
        )
        conn = POSConnection.objects.create(
            user=owner, provider_name=POSConnection.Provider.AGORA, merchant_id="KPI-COAL-1"
        )
        POSSaleRecord.objects.create(
            connection=conn,
            ticket_number="TKT-COAL-1",
            fecha=timezone.now(),
            total=Decimal("11000.00"),
            total_tax=Decimal("1000.00"),  # 10000 neto
        )
        # Factura con base imponible 2000 y total con IVA 2200 -> debe usar 2000 (20.0%)
        Invoice.objects.create(
            restaurant=rest,
            supplier="Prov Neto",
            date=timezone.localdate(),
            subtotal_amount=Decimal("2000.00"),
            tax_amount=Decimal("200.00"),
            total_amount=Decimal("2200.00"),
            status=Invoice.Status.PROCESSED,
        )
        LaborCost.objects.create(
            restaurant=rest,
            period_start=timezone.localdate(),
            period_end=timezone.localdate(),
            gross_salary=Decimal("2400.00"),
        )

        api = APIClient()
        api.force_authenticate(user=owner)
        res = api.get("/api/v1/dashboard/kpis/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["total_purchases"], 2000.0)
        self.assertEqual(res.data["food_cost"]["percentage"], 20.0)
        self.assertEqual(res.data["food_cost"]["target"], 28.0)
        self.assertEqual(res.data["labor_cost"]["target"], 32.0)
        self.assertGreater(res.data["break_even_daily"], 0.0)

