"""
Tests de la política de devolución de la cuota (decisión Q1 del Ticket 2.2).

La unidad de cuota se consume al ACEPTAR la factura (única forma de que el
límite sea correcto con subidas simultáneas). Si después el procesamiento falla
por causa nuestra, se devuelve; si falla por causa del cliente, no.

Estos tests fijan la lista y —lo que importa de verdad— obligan a clasificar
cualquier código de error NUEVO que se añada al router: si alguien agrega un
error a `OCR_ERROR_CODES` y no lo clasifica aquí, la suite falla en lugar de
regalar cuota en silencio.
"""

from __future__ import annotations

from django.test import SimpleTestCase

from ai_core.services.llm_router import OCR_ERROR_CODES
from billing.services.refund_policy import (
    NON_REFUNDABLE_CODES,
    REFUND_DECISIONS,
    REFUND_POLICY_VERSION,
    REFUNDABLE_CODES,
    canonical_error_code,
    is_classified,
    should_refund,
)


class CanonicalCodeTests(SimpleTestCase):
    def test_strips_the_diagnostic_suffix(self):
        self.assertEqual(canonical_error_code("provider_error: TimeoutError"), "provider_error")
        self.assertEqual(
            canonical_error_code("json_parse_error: Expecting value: line 1"), "json_parse_error"
        )
        self.assertEqual(
            canonical_error_code("context_retrieval_failed: OperationalError"),
            "context_retrieval_failed",
        )

    def test_is_case_and_space_insensitive(self):
        self.assertEqual(canonical_error_code("  Provider_Error : Boom"), "provider_error")

    def test_missing_or_empty_error_is_unknown(self):
        for value in (None, "", "   ", ":"):
            with self.subTest(value=value):
                self.assertEqual(canonical_error_code(value), "unknown")


class RefundDecisionTests(SimpleTestCase):
    def test_platform_faults_refund_the_quota(self):
        for code in (
            "missing_file_bytes",
            "provider_error: TimeoutError",
            "json_parse_error: Expecting value",
            "invalid_json_schema",
            "context_retrieval_failed: OperationalError",
            "simulation_not_allowed",
            "extraction_failed",
            "simulated",
        ):
            with self.subTest(code=code):
                self.assertTrue(should_refund(code), f"{code} debería devolver cuota")

    def test_customer_fault_does_not_refund_the_quota(self):
        """El documento no era una factura: el trabajo se hizo y lo eligió el cliente."""
        for code in ("documento_invalido", "document_rejected", "document_rejected: ticket"):
            with self.subTest(code=code):
                self.assertTrue(is_classified(code))
                self.assertFalse(should_refund(code))

    def test_unclassified_code_does_not_refund(self):
        """Fail-closed: un error nuevo no regala cuota mientras nadie lo clasifique."""
        self.assertFalse(should_refund("nuevo_error_desconocido"))
        self.assertFalse(should_refund(None))
        self.assertFalse(is_classified("nuevo_error_desconocido"))

    def test_every_router_error_code_has_a_refund_policy(self):
        """Un código nuevo en el router debe romper esta suite, no pasar inadvertido."""
        unclassified = [code for code in OCR_ERROR_CODES if not is_classified(code)]
        self.assertEqual(
            unclassified,
            [],
            "Estos códigos de error del router no tienen decisión de devolución en "
            "billing/services/refund_policy.py: " + ", ".join(unclassified),
        )

    def test_router_codes_with_suffix_are_still_classified(self):
        for code in OCR_ERROR_CODES:
            with self.subTest(code=code):
                self.assertTrue(is_classified(f"{code}: detalle de diagnóstico"))

    def test_the_two_sets_are_disjoint_and_total(self):
        self.assertEqual(REFUNDABLE_CODES & NON_REFUNDABLE_CODES, frozenset())
        self.assertEqual(
            REFUND_DECISIONS,
            {**{c: True for c in REFUNDABLE_CODES}, **{c: False for c in NON_REFUNDABLE_CODES}},
        )

    def test_policy_is_versioned(self):
        """Cada devolución se firma con la versión de la política que la decidió."""
        self.assertTrue(REFUND_POLICY_VERSION)
