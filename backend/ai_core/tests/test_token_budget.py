"""
Tests del Ticket 2.1 corregido — Token Budget Manager.

Verifica las correcciones de diseño respecto al plan original:
  * El techo de tokens protege calidad/latencia, no coste (DeepSeek factura plano).
  * Los bloques estático y de tenant NUNCA se recortan.
  * El recorte es determinista: primero los dinámicos más antiguos.
  * Se emite warning cuando el recorte supera el umbral.
  * Un contexto imposible de recortar falla de forma explícita.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import SimpleTestCase, override_settings

from ai_core.services.token_budget import (
    ABSOLUTE_INPUT_CEILING_TOKENS,
    MONTHLY_BUDGET_EUR,
    RESERVED_OUTPUT_TOKENS,
    SAFE_INPUT_CEILING_TOKENS,
    TRUNCATION_WARN_RATIO,
    ContextSection,
    TokenBudgetExceeded,
    TokenBudgetManager,
)


def _big_section(name: str, tokens: int, priority: int = 0, kind: str = "dynamic") -> ContextSection:
    """Sección con al menos ``tokens`` tokens reales (compatible con tiktoken y heurística).

    Incluye el marcador del nombre (y ``xxxx`` para NoTruncationTests) sin colapsar
    bajo codificación BPE de caracteres repetidos.
    """
    from ai_core.services.token_engine import count_tokens_local

    text = f"[{name}] xxxx " + ("dato " * max(1, tokens))
    while count_tokens_local(text).tokens < tokens:
        text += "dato " * 32
    return ContextSection(name=name, content=text, kind=kind, priority=priority)


class TokenBudgetConstantsTests(SimpleTestCase):
    """Las constantes deben reflejar el hallazgo de la auditoría, no el plan original."""

    #: Huella de tokens medida de una recuperación RAG COMPLETA con la configuración
    #: por defecto (15 facturas con 8 líneas + 15 tickets TPV).
    #: Desglose: 1.652 reglas estáticas + 26 perfil + 3.959 contexto dinámico.
    #: Medida con ``python manage.py calibrate_token_budget`` y una prueba de carga real.
    MEASURED_FULL_RETRIEVAL_TOKENS = 7_320

    def test_ceiling_is_far_below_the_original_180k_constant(self):
        """180.000 tokens no protegían ningún coste: DeepSeek tiene 1M de ventana y
        precio plano, así que el techo del plan original solo habría dejado pasar
        contextos desbocados sin que nadie lo notara."""
        self.assertLess(SAFE_INPUT_CEILING_TOKENS, 180_000)

    def test_ceiling_leaves_headroom_above_a_real_retrieval(self):
        """El techo no debe truncar nunca una recuperación legítima completa."""
        self.assertGreater(SAFE_INPUT_CEILING_TOKENS, self.MEASURED_FULL_RETRIEVAL_TOKENS * 2)

    def test_ceiling_still_catches_a_runaway_context(self):
        """Pero sí debe dispararse ante un contexto anómalo (10x lo normal)."""
        self.assertLess(SAFE_INPUT_CEILING_TOKENS, self.MEASURED_FULL_RETRIEVAL_TOKENS * 10)

    def test_ceiling_leaves_room_for_output(self):
        self.assertLess(SAFE_INPUT_CEILING_TOKENS, ABSOLUTE_INPUT_CEILING_TOKENS)
        self.assertGreater(RESERVED_OUTPUT_TOKENS, 0)

    def test_monthly_budget_derives_from_business_model(self):
        """El presupuesto se expresa en euros (149 €/mes de plan PRO), no en tokens."""
        self.assertEqual(MONTHLY_BUDGET_EUR, Decimal("1.00"))


class NoTruncationTests(SimpleTestCase):
    def test_small_context_passes_through_untouched(self):
        manager = TokenBudgetManager(ceiling_tokens=10_000)
        result = manager.enforce_token_ceiling(
            system_prompt="Eres un CFO.",
            context=[_big_section("small", 100)],
            user_prompt="¿Cuánto gasté?",
            model="deepseek-flash",
        )

        self.assertFalse(result.was_truncated)
        self.assertEqual(result.truncated_tokens, 0)
        self.assertEqual(result.truncated_sections, [])
        self.assertIn("xxxx", result.context)

    def test_string_context_is_accepted_for_backward_compatibility(self):
        """La firma del plan original recibía ``context: str``. Se mantiene."""
        manager = TokenBudgetManager(ceiling_tokens=10_000)
        result = manager.enforce_token_ceiling(
            system_prompt="sys",
            context="contexto plano",
            user_prompt="pregunta",
            model="deepseek-flash",
        )

        self.assertIn("contexto plano", result.context)
        self.assertFalse(result.was_truncated)

    def test_fast_path_count_includes_context_consistently(self):
        from ai_core.services.token_engine import count_tokens_local

        manager = TokenBudgetManager(ceiling_tokens=10_000)
        section = ContextSection(name="inv", content="Factura Makro 123.45 EUR", kind="dynamic")
        result = manager.enforce_token_ceiling(
            system_prompt="sys",
            context=[section],
            user_prompt="q",
            model="deepseek-flash",
        )
        self.assertFalse(result.was_truncated)
        self.assertIsNotNone(result.count)
        expected = count_tokens_local("sys" + result.context + "q")
        self.assertEqual(result.count.tokens, expected.tokens)


class TruncationPolicyTests(SimpleTestCase):
    def _ceiling_for(self, sections, system_prompt="sys", user_prompt="q", drop_tokens=150):
        """Techo que fuerza el descarte de exactamente ``drop_tokens``.

        Se calcula a partir del conteo REAL en lugar de fijar un número a ojo:
        los tests de presupuesto deben fallar por lógica, no por aritmética.
        """
        manager = TokenBudgetManager(ceiling_tokens=10_000_000)
        total = manager.measure(sections, system_prompt, user_prompt)
        return TokenBudgetManager(ceiling_tokens=total - drop_tokens)

    def test_older_data_is_discarded_before_recent_data(self):
        """Política declarada: 'se conserva lo más reciente'.

        Con presupuesto para una sola sección, la que sobrevive debe ser la de
        MENOR prioridad de descarte (la más reciente). Descartar lo nuevo y
        conservar lo viejo dejaría al modelo analizando el pasado remoto.
        """
        sections = [
            _big_section("static_block", 100, kind="static"),
            _big_section("tenant_block", 100, kind="tenant"),
            _big_section("recent_invoice", 200, priority=1),
            _big_section("old_invoice", 200, priority=5),
        ]
        manager = self._ceiling_for(sections, drop_tokens=200)

        result = manager.enforce_token_ceiling(
            system_prompt="sys",
            context=sections,
            user_prompt="q",
            model="deepseek-flash",
        )

        self.assertTrue(result.was_truncated)
        # La más antigua se descarta; la reciente sobrevive.
        self.assertEqual(result.truncated_sections, ["old_invoice"])
        self.assertIn("[recent_invoice]", result.context)
        self.assertNotIn("[old_invoice]", result.context)

    def test_a_dropped_section_evicts_its_whole_priority_batch(self):
        """Si cae un elemento de una antigüedad, caen todos los de esa antigüedad.

        Evita un contexto con huecos: conservar facturas de marzo y descartar las
        de abril porque 'no cabían' produciría un análisis sin sentido.
        """
        sections = [
            _big_section("batch_old_a", 300, priority=9),
            _big_section("batch_old_b", 300, priority=9),
            _big_section("batch_second", 300, priority=5),
            _big_section("batch_recent", 300, priority=1),
        ]
        # Presupuesto para dos secciones de 300 (+ margen): caen las dos más antiguas.
        manager = self._ceiling_for(sections, drop_tokens=600)

        result = manager.enforce_token_ceiling("sys", sections, "q", model="deepseek-flash")

        # Se conservan las recientes; la antigüedad que no cabe cae COMPLETA.
        self.assertIn("[batch_recent]", result.context)
        self.assertIn("[batch_second]", result.context)
        self.assertEqual(sorted(result.truncated_sections), ["batch_old_a", "batch_old_b"])

    def test_static_and_tenant_blocks_are_never_truncated(self):
        """El bloque estático habilita la caché y el perfil es el escudo fiscal.
        Recortarlos sería sabotear el propio objetivo del ticket."""
        static_content = "S" * (400 * 4)
        tenant_content = "T" * (200 * 4)
        sections = [
            ContextSection(name="static_rules", content=static_content, kind="static", priority=0),
            ContextSection(name="tenant_profile", content=tenant_content, kind="tenant", priority=0),
            _big_section("invoices", 5_000, priority=1),
        ]
        manager = self._ceiling_for(sections, drop_tokens=5_000)

        result = manager.enforce_token_ceiling(
            system_prompt="sys",
            context=sections,
            user_prompt="q",
            model="deepseek-flash",
        )

        self.assertIn(static_content, result.context)
        self.assertIn(tenant_content, result.context)
        self.assertNotIn("[invoices]", result.context)
        self.assertEqual(result.truncated_sections, ["invoices"])

    def test_truncation_is_reported_in_the_result(self):
        sections = [_big_section(f"batch_{i}", 900, priority=i) for i in range(5)]
        manager = self._ceiling_for(sections, drop_tokens=2_000)

        result = manager.enforce_token_ceiling("sys", sections, "q", model="deepseek-flash")

        self.assertGreater(result.truncated_tokens, 0)
        self.assertLessEqual(result.final_tokens, manager.ceiling_tokens)
        self.assertGreater(len(result.truncated_sections), 0)

    def test_high_truncation_ratio_logs_a_warning(self):
        """El plan original avisaba con '>30 %'. Se conserva el umbral, pero medido
        sobre el contexto TOTAL y no solo sobre el dinámico."""
        sections = [_big_section(f"batch_{i}", 2_000, priority=i) for i in range(10)]
        manager = self._ceiling_for(sections, drop_tokens=10_000)

        with self.assertLogs("ai_core.tokens", level="WARNING") as captured:
            result = manager.enforce_token_ceiling("sys", sections, "q", model="deepseek-flash")

        self.assertGreater(result.truncation_ratio, TRUNCATION_WARN_RATIO)
        self.assertTrue(
            any("Contexto recortado" in message for message in captured.output),
            f"No se emitió el warning esperado: {captured.output}",
        )


class HardFailureTests(SimpleTestCase):
    def test_oversized_system_prompt_raises_instead_of_silently_proceeding(self):
        """Un system prompt que ya desborda el techo absoluto es un bug de
        composición, no una condición de negocio. Debe fallar de forma ruidosa."""
        manager = TokenBudgetManager(ceiling_tokens=500, absolute_ceiling=1_000)

        with self.assertRaises(TokenBudgetExceeded):
            manager.enforce_token_ceiling(
                system_prompt="dato " * 2_000,  # ~2.000 tokens reales
                context=[],
                user_prompt="q",
                model="deepseek-flash",
            )


class CostProjectionTests(SimpleTestCase):
    def test_projection_is_zero_for_unpriced_model_and_warns(self):
        """Un modelo sin tarifa no debe romper la telemetría, pero debe avisar."""
        manager = TokenBudgetManager()
        with self.assertLogs("ai_core.tokens", level="WARNING"):
            cost = manager.projected_cost_usd("modelo-inexistente", 1_000, 100)

        self.assertEqual(cost, Decimal("0"))

    def test_deepseek_projection_is_cheaper_than_gemini_pro(self):
        """Justifica la arquitectura híbrida frente a modelos reasoning pesados."""
        manager = TokenBudgetManager()
        deepseek = manager.projected_cost_usd("deepseek-flash", 50_000, 2_000)
        gemini_pro = manager.projected_cost_usd("gemini-3.1-pro-preview", 50_000, 2_000)

        self.assertLess(deepseek, gemini_pro)
        self.assertGreater(deepseek, Decimal("0"))


@override_settings(AI_INPUT_CEILING_TOKENS=8_000)
class SettingsIntegrationTests(SimpleTestCase):
    def test_manager_reads_ceiling_from_settings(self):
        manager = TokenBudgetManager()
        self.assertEqual(manager.ceiling_tokens, 8_000)

    def test_explicit_argument_overrides_settings(self):
        manager = TokenBudgetManager(ceiling_tokens=123)
        self.assertEqual(manager.ceiling_tokens, 123)
