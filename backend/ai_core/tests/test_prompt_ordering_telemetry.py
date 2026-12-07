"""
Tests del orden contractual de prefijos y de la telemetría de tokens.

POR QUÉ ESTOS TESTS IMPORTAN
----------------------------
La caché de DeepSeek se activa por **coincidencia de prefijo desde el token 0**:

    "only requests with identical prefixes (starting from the 0th token) will be
     considered duplicates."
    — https://api-docs.deepseek.com/news/news0802/

El plan original construía la clave como ``sha256(f"{restaurant_id}_{rules_version}")``,
anteponiendo el tenant al bloque estático. Consecuencia: dos restaurantes con las
mismas reglas **no compartirían un solo token de caché**, y el diseño anulaba su
propio objetivo. El test ``test_static_prefix_is_identical_across_tenants`` es la
red de seguridad contra esa regresión.
"""

from __future__ import annotations

from decimal import Decimal

from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from ai_core.services.prompt_builder import (
    TAG_STATIC_RULES,
    TAG_TENANT_PROFILE,
    PromptBuilder,
    TenantProfile,
    wrap_xml,
)
from ai_core.services.telemetry import UsageRecord, monthly_cost_summary, record_usage
from ai_core.services.token_budget import ContextSection
from ai_core.services.token_engine import (
    PRICING,
    cache_savings_usd,
    compute_cost_eur,
    compute_cost_usd,
    count_tokens_local,
    provider_for_model,
)
from users.models import CustomUser, Restaurant

STATIC_RULES = "Manual Anti-HERMES: reglas fiscales compartidas."


def _profile(restaurant_id: int, name: str) -> TenantProfile:
    return TenantProfile(restaurant_id=restaurant_id, name=name, tax_id="B12345678")


class PrefixOrderingTests(SimpleTestCase):
    """El orden [estático | tenant | dinámico] es un contrato, no un detalle."""

    def setUp(self):
        self.builder = PromptBuilder(STATIC_RULES)

    def test_static_block_comes_first(self):
        built = self.builder.build(_profile(1, "Alfa"), [])
        self.assertTrue(built.full_context.startswith(f"<{TAG_STATIC_RULES}>"))

    def test_tenant_block_comes_after_static_and_before_dynamic(self):
        built = self.builder.build(
            _profile(1, "Alfa"),
            [ContextSection(name="invoices", content="<relevant_invoices>datos</relevant_invoices>")],
        )
        context = built.full_context

        static_pos = context.index(TAG_STATIC_RULES)
        tenant_pos = context.index(TAG_TENANT_PROFILE)
        dynamic_pos = context.index("relevant_invoices")

        self.assertLess(static_pos, tenant_pos)
        self.assertLess(tenant_pos, dynamic_pos)

    def test_static_prefix_is_identical_across_tenants(self):
        """LA CORRECCIÓN CENTRAL. Si el prefijo estático difiere entre tenants,
        la caché compartida es imposible y el ahorro del ticket se evapora."""
        built_a = self.builder.build(_profile(1, "Taberna Alfa"), [])
        built_b = self.builder.build(_profile(2, "Mesón Beta"), [])

        self.assertEqual(built_a.cacheable_prefix, built_b.cacheable_prefix)

    def test_tenant_prefix_differs_between_tenants(self):
        built_a = self.builder.build(_profile(1, "Taberna Alfa"), [])
        built_b = self.builder.build(_profile(2, "Mesón Beta"), [])

        self.assertNotEqual(built_a.cacheable_prefix_with_tenant, built_b.cacheable_prefix_with_tenant)

    def test_empty_static_rules_are_rejected(self):
        """Sin bloque estático no hay caché ni escudo Anti-HERMES."""
        with self.assertRaises(ValueError):
            PromptBuilder("   ")

    def test_static_block_contains_no_tenant_data(self):
        """Invariante de seguridad: un dato de tenant en el bloque estático
        rompería el prefijo compartido de TODOS los locales."""
        built = self.builder.build(_profile(7, "Local Siete"), [])
        self.assertNotIn("Local Siete", built.static_prefix)
        self.assertNotIn("B12345678", built.static_prefix)

    def test_build_sections_marks_static_and_tenant_as_untruncatable(self):
        sections = self.builder.build_sections(_profile(1, "Alfa"), [])

        kinds = {s.name: s.kind for s in sections}
        self.assertEqual(kinds["static_rules"], "static")
        self.assertEqual(kinds["tenant_profile"], "tenant")
        self.assertFalse(sections[0].is_truncatable)
        self.assertFalse(sections[1].is_truncatable)


class CacheStabilityTests(SimpleTestCase):
    """El fingerprint debe ser estable frente al payload dinámico."""

    def setUp(self):
        self.builder = PromptBuilder(STATIC_RULES)
        self.profile = _profile(1, "Taberna Alfa")

    def test_fingerprint_is_stable_across_different_dynamic_payloads(self):
        """Dos llamadas del mismo tenant con datos distintos DEBEN compartir prefijo.
        Es la única verificación posible de que la caché de DeepSeek funciona."""
        first = self.builder.build(
            self.profile,
            [ContextSection(name="invoices", content="<relevant_invoices>factura 1</relevant_invoices>")],
        )
        second = self.builder.build(
            self.profile,
            [ContextSection(name="invoices", content="<relevant_invoices>factura 2 distinta</relevant_invoices>")],
        )

        self.assertEqual(first.fingerprint(), second.fingerprint())

    def test_fingerprint_changes_when_tenant_changes(self):
        other = self.builder.build(_profile(2, "Mesón Beta"), [])
        mine = self.builder.build(self.profile, [])

        self.assertNotEqual(mine.fingerprint(), other.fingerprint())

    def test_fingerprint_changes_when_static_rules_change(self):
        """Es lo que justifica el bump de AI_STATIC_RULES_VERSION."""
        original = PromptBuilder(STATIC_RULES).build(self.profile, [])
        modified = PromptBuilder(STATIC_RULES + " Regla nueva.").build(self.profile, [])

        self.assertNotEqual(original.fingerprint(), modified.fingerprint())

    def test_profile_serialization_is_deterministic(self):
        """Un perfil que serializa distinto en cada llamada invalidaría la caché."""
        first = self.builder.build(self.profile, []).tenant_prefix
        second = self.builder.build(self.profile, []).tenant_prefix

        self.assertEqual(first, second)


class XmlWrappingTests(SimpleTestCase):
    def test_empty_content_renders_empty_tag(self):
        self.assertEqual(wrap_xml("foo", ""), "<foo></foo>")
        self.assertEqual(wrap_xml("foo", "   "), "<foo></foo>")

    def test_content_is_trimmed_and_wrapped(self):
        self.assertEqual(wrap_xml("foo", "  bar  "), "<foo>\nbar\n</foo>")


class TokenEngineTests(SimpleTestCase):
    def test_provider_inference(self):
        self.assertEqual(provider_for_model("deepseek-flash"), "deepseek")
        self.assertEqual(provider_for_model("gemini-flash-lite-latest"), "google")
        self.assertEqual(provider_for_model("gemini-3.1-flash-lite"), "google")
        self.assertEqual(provider_for_model("gpt-4o"), "unknown")

    def test_local_count_is_estimated_not_exact(self):
        result = count_tokens_local("Hola mundo, esto es una prueba de conteo.")
        self.assertFalse(result.exact)
        self.assertGreater(result.tokens, 0)

    def test_empty_text_counts_zero(self):
        self.assertEqual(count_tokens_local("").tokens, 0)

    def test_deepseek_cache_hit_is_two_orders_magnitude_cheaper(self):
        """Es la razón por la que la caché importa y el techo de tokens no."""
        prices = PRICING["deepseek-flash"]
        self.assertLess(prices["input_cache_hit"], prices["input_cache_miss"] / 10)

    def test_cost_math(self):
        # 1M tokens de entrada sin caché a $0.15 → $0.15
        cost = compute_cost_usd("deepseek-flash", 1_000_000, 0)
        self.assertEqual(cost, Decimal("0.150000"))

    def test_cached_tokens_are_billed_at_the_cheap_rate(self):
        all_cached = compute_cost_usd("deepseek-flash", 1_000_000, 0, cached_tokens=1_000_000)
        none_cached = compute_cost_usd("deepseek-flash", 1_000_000, 0, cached_tokens=0)

        self.assertLess(all_cached, none_cached)

    def test_cached_tokens_cannot_exceed_input_tokens(self):
        """Robustez: un proveedor que reporte datos inconsistentes no debe producir
        un coste negativo."""
        cost = compute_cost_usd("deepseek-flash", 100, 0, cached_tokens=999_999)
        self.assertGreaterEqual(cost, Decimal("0"))

    def test_savings_are_positive_only_with_cache(self):
        self.assertEqual(cache_savings_usd("deepseek-flash", 0), Decimal("0"))
        self.assertGreater(cache_savings_usd("deepseek-flash", 1_000_000), Decimal("0"))

    def test_eur_conversion_is_applied(self):
        usd = compute_cost_usd("deepseek-flash", 1_000_000, 0)
        eur = compute_cost_eur("deepseek-flash", 1_000_000, 0)
        self.assertLess(eur, usd)  # USD→EUR < 1

    def test_unpriced_model_warns_and_returns_zero(self):
        with self.assertLogs("ai_core.tokens", level="WARNING"):
            self.assertEqual(compute_cost_usd("modelo-nuevo-sin-tarifa", 1_000, 100), Decimal("0"))


class TelemetryPersistenceTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email="telemetry@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant = Restaurant.objects.create(name="Telemetría SL", owner=self.user)

    def test_usage_is_persisted_with_cost_and_cache_metrics(self):
        entry = record_usage(
            task_type="ocr_extraction",
            model="gemini-3.1-flash-lite",
            restaurant_id=self.restaurant.pk,
            usage=UsageRecord(
                model="gemini-3.1-flash-lite",
                input_tokens=5_000,
                output_tokens=300,
                cached_tokens=4_000,
                count_method="provider",
                is_estimate=False,
                latency_ms=850,
            ),
        )

        self.assertIsNotNone(entry)
        self.assertEqual(entry.input_tokens, 5_000)
        self.assertEqual(entry.cached_tokens, 4_000)
        self.assertGreater(entry.cost_usd, Decimal("0"))
        self.assertGreater(entry.saved_usd, Decimal("0"))
        self.assertEqual(entry.provider, "google")
        self.assertFalse(entry.is_estimate)
        self.assertAlmostEqual(entry.cache_hit_rate, 0.8)

    def test_cached_tokens_are_clamped_to_input_tokens(self):
        entry = record_usage(
            task_type="cfo_chat",
            model="deepseek-flash",
            restaurant_id=self.restaurant.pk,
            usage=UsageRecord(model="deepseek-flash", input_tokens=100, cached_tokens=5_000),
        )
        assert entry is not None
        self.assertEqual(entry.cached_tokens, 100)

    def test_telemetry_failure_does_not_raise(self):
        """Un fallo al registrar métricas no debe tumbar una extracción ya pagada."""
        with patch(
            "ai_core.models.TokenUsageLog.objects.create",
            side_effect=RuntimeError("base de datos no disponible"),
        ):
            with self.assertLogs("ai_core.telemetry", level="ERROR") as captured:
                entry = record_usage(
                    task_type="cfo_chat",
                    model="deepseek-flash",
                    restaurant_id=self.restaurant.pk,
                    usage=UsageRecord(model="deepseek-flash", input_tokens=10),
                )

        self.assertIsNone(entry)
        self.assertTrue(any("No se pudo registrar el consumo" in m for m in captured.output))

    def test_monthly_summary_aggregates_cost_and_cache_rate(self):
        from django.utils import timezone

        now = timezone.now()
        for _ in range(3):
            record_usage(
                task_type="cfo_chat",
                model="deepseek-flash",
                restaurant_id=self.restaurant.pk,
                usage=UsageRecord(
                    model="deepseek-flash",
                    input_tokens=1_000,
                    output_tokens=100,
                    cached_tokens=800,
                    is_estimate=False,
                ),
            )

        summary = monthly_cost_summary(self.restaurant.pk, now.year, now.month)

        self.assertEqual(summary["calls"], 3)
        self.assertEqual(summary["input_tokens"], 3_000)
        self.assertEqual(summary["cached_tokens"], 2_400)
        self.assertAlmostEqual(summary["cache_hit_rate"], 0.8)
        self.assertGreater(summary["cost_eur"], 0)

    def test_summary_is_empty_for_a_tenant_without_traffic(self):
        from django.utils import timezone

        now = timezone.now()
        summary = monthly_cost_summary(999_999, now.year, now.month)

        self.assertEqual(summary["calls"], 0)
        self.assertEqual(summary["cost_eur"], 0.0)
        self.assertEqual(summary["cache_hit_rate"], 0.0)


class AIEngineHealthViewRegressionTests(TestCase):
    def test_admin_simbionte_can_inspect_ai_health_and_pricing_checks(self):
        from rest_framework.test import APIClient
        from users.models import CustomUser

        admin_role = CustomUser.objects.create_user(
            email="health_admin_role@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
        )
        client = APIClient()
        client.force_authenticate(user=admin_role)
        res = client.get("/api/v1/dashboard/ai-health/")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["checks"]["ocr_model_priced"])
        self.assertTrue(data["checks"]["reasoning_model_priced"])
        self.assertIn("gemini-flash-lite-latest", data["priced_models"])
        self.assertFalse(any(m.startswith("claude") for m in data["priced_models"]))
