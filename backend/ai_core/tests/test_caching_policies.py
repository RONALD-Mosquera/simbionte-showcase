"""
Tests de las políticas de caché — FASE 6 del plan corregido.

VERIFICA LAS CORRECCIONES CLAVE
-------------------------------
1. DeepSeek usa caché **automática**: ``prepare()`` NO debe llamar a ninguna API
   de creación de caché, ni gestionar TTL, ni hashear claves de tenant.

2. Gemini usa caché **explícita** y solo por encima de 4.096 tokens. Por debajo,
   se delega en la caché implícita en lugar de intentar crear un objeto que la API
   rechazaría.

3. El método del SDK es ``client.caches.create``, **no** ``client.cached_contents.create``
   (que no existe en google-genai 0.3.0 y era el que especificaba el plan original).

4. La invalidación se dispara al cambiar la versión de reglas: un TTL no es una
   política de invalidación.
"""

from __future__ import annotations

import itertools
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.utils import timezone

from ai_core.models import CachedContentRecord
from ai_core.services.caching_service import (
    DEEPSEEK_MIN_CACHE_TOKENS,
    GEMINI_MIN_CACHE_TOKENS,
    CacheRouter,
    DeepSeekCachePolicy,
    GeminiCachePolicy,
)
from users.models import CustomUser, Restaurant


def _token_prefix(min_tokens: int) -> str:
    """Texto con al menos ``min_tokens`` reales tanto bajo tiktoken como bajo heurística."""
    from ai_core.services.token_engine import count_tokens_local

    text = "dato " * min_tokens
    while count_tokens_local(text).tokens < min_tokens:
        text += "dato " * 128
    return text


class DeepSeekAutomaticCachingTests(TestCase):
    """DeepSeek no tiene API de caché: la política no debe inventarse una."""

    def setUp(self):
        self.policy = DeepSeekCachePolicy()

    def test_prepare_never_creates_a_cache_object(self):
        handle = self.policy.prepare(
            model="deepseek-flash",
            prefix=_token_prefix(5_000),
            scope="tenant_profile",
            restaurant_id=1,
            rules_version="1.0.0",
        )

        self.assertIsNone(handle.cache_name, "DeepSeek no usa objetos de caché explícitos.")
        self.assertEqual(handle.mode, "automatic")
        self.assertEqual(CachedContentRecord.objects.count(), 0)

    def test_prepare_makes_no_network_call(self):
        with patch("requests.Session.post") as mock_post, patch("requests.request") as mock_request:
            self.policy.prepare("deepseek-flash", _token_prefix(1_000), restaurant_id=1, rules_version="1.0.0")

        mock_post.assert_not_called()
        mock_request.assert_not_called()

    def test_cleanup_is_a_noop(self):
        """El ciclo de vida lo gestiona DeepSeek: se autolimpia en horas o días."""
        self.assertEqual(self.policy.cleanup_expired(), 0)

    def test_small_prefix_is_reported_as_not_cacheable(self):
        with self.assertLogs("ai_core.cache", level="DEBUG"):
            handle = self.policy.prepare(
                "deepseek-flash", "x", restaurant_id=1, rules_version="1.0.0"
            )
        self.assertLess(handle.token_count, DEEPSEEK_MIN_CACHE_TOKENS)

    def test_extract_usage_reads_cache_hit_tokens(self):
        """Sin leer estos campos no hay forma de demostrar el ahorro."""
        usage = {
            "prompt_tokens": 10_000,
            "completion_tokens": 200,
            "prompt_cache_hit_tokens": 9_000,
            "prompt_cache_miss_tokens": 1_000,
        }
        input_tokens, cached_tokens = DeepSeekCachePolicy.extract_usage(usage)

        self.assertEqual(input_tokens, 10_000)
        self.assertEqual(cached_tokens, 9_000)

    def test_extract_usage_tolerates_missing_fields(self):
        self.assertEqual(DeepSeekCachePolicy.extract_usage(None), (0, 0))
        self.assertEqual(DeepSeekCachePolicy.extract_usage({}), (0, 0))

    def test_extract_usage_handles_object_responses(self):
        usage = MagicMock(
            prompt_cache_hit_tokens=500,
            prompt_cache_miss_tokens=1_500,
            prompt_tokens=2_000,
        )
        self.assertEqual(DeepSeekCachePolicy.extract_usage(usage), (2_000, 500))


class GeminiExplicitCachingTests(TestCase):
    def _next_cache(self, **_kwargs):
        handle = MagicMock()
        handle.name = f"cachedContents/test{next(self._cache_counter)}"
        return handle

    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email="cache_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant = Restaurant.objects.create(name="Cache Test", owner=self.user)
        self.fake_client = MagicMock()
        # El nombre debe ser único por creación: `cache_name` es UNIQUE en la BD y
        # un mock que devuelve siempre el mismo valor enmascara colisiones reales.
        self._cache_counter = itertools.count(1)
        self.fake_client.caches.create.side_effect = self._next_cache
        self.policy = GeminiCachePolicy(client_factory=lambda: self.fake_client)

    def test_small_prefix_falls_back_to_implicit_cache(self):
        """Por debajo de 4.096 tokens la API rechaza la caché explícita."""
        handle = self.policy.prepare(
            model="gemini-3.1-pro-preview",
            prefix="x" * 100,
            restaurant_id=self.restaurant.pk,
            rules_version="1.0.0",
        )

        self.assertEqual(handle.mode, "implicit")
        self.assertIsNone(handle.cache_name)
        self.fake_client.caches.create.assert_not_called()

    def test_large_prefix_creates_a_cache_with_the_correct_sdk_method(self):
        prefix = _token_prefix(GEMINI_MIN_CACHE_TOKENS + 500)

        handle = self.policy.prepare(
            model="gemini-3.1-pro-preview",
            prefix=prefix,
            restaurant_id=self.restaurant.pk,
            rules_version="1.0.0",
        )

        self.assertEqual(handle.mode, "explicit")
        self.fake_client.caches.create.assert_called_once()
        self.assertEqual(CachedContentRecord.objects.count(), 1)

    def test_uses_caches_attribute_not_cached_contents(self):
        """El plan original especificaba ``client.cached_contents.create``, que NO
        existe en google-genai 0.3.0. Debe usarse ``client.caches.create``."""
        prefix = _token_prefix(GEMINI_MIN_CACHE_TOKENS + 500)
        self.policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="1.0.0")

        self.fake_client.caches.create.assert_called_once()

    def test_the_installed_sdk_exposes_caches_and_not_cached_contents(self):
        """Verificación directa contra el SDK instalado, no contra un mock.

        Es la comprobación que faltó al redactar el plan original. Si google-genai
        cambiase el nombre del recurso, este test lo detecta antes que producción.
        """
        from google import genai

        client = genai.Client(api_key="clave-de-prueba")

        self.assertTrue(hasattr(client, "caches"), "El SDK debe exponer client.caches.")
        self.assertFalse(
            hasattr(client, "cached_contents"),
            "El SDK ahora expone 'cached_contents': revisa caching_service.py.",
        )
        self.assertTrue(hasattr(client.caches, "create"))

    def test_existing_valid_cache_is_reused(self):
        prefix = _token_prefix(GEMINI_MIN_CACHE_TOKENS + 500)

        first = self.policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="1.0.0")
        second = self.policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="1.0.0")

        self.assertTrue(second.reusable)
        self.assertEqual(first.cache_name, second.cache_name)
        self.assertEqual(self.fake_client.caches.create.call_count, 1)

    def test_changing_rules_version_invalidates_the_previous_cache(self):
        """Un TTL no es una política de invalidación: al cambiar la versión hay que
        borrar el objeto anterior o se sirve contenido obsoleto y se paga almacenamiento."""
        prefix = _token_prefix(GEMINI_MIN_CACHE_TOKENS + 500)

        self.policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="1.0.0")
        self.policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="2.0.0")

        self.fake_client.caches.delete.assert_called_once()
        active_qs = CachedContentRecord.objects.filter(is_active=True)
        self.assertEqual(active_qs.count(), 1)
        first_active = active_qs.first()
        assert first_active is not None
        self.assertEqual(first_active.rules_version, "2.0.0")

    def test_cleanup_deletes_and_deactivates_expired_caches(self):
        """Las cachés expiradas se siguen facturando hasta que se borran."""
        record = CachedContentRecord.objects.create(
            scope=CachedContentRecord.Scope.TENANT_PROFILE,
            restaurant=self.restaurant,
            model="gemini-3.1-pro-preview",
            cache_name="cachedContents/expired",
            rules_version="1.0.0",
            content_hash="deadbeef",
            token_count=5_000,
            expires_at=timezone.now() - timedelta(minutes=10),
        )

        cleaned = self.policy.cleanup_expired()

        self.assertEqual(cleaned, 1)
        record.refresh_from_db()
        self.assertFalse(record.is_active)
        self.assertIsNotNone(record.deleted_at)
        self.fake_client.caches.delete.assert_called_once()

    def test_expired_cache_is_not_reused(self):
        prefix = _token_prefix(GEMINI_MIN_CACHE_TOKENS + 500)
        self.policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="1.0.0")
        CachedContentRecord.objects.update(expires_at=timezone.now() - timedelta(minutes=1))

        self.policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="1.0.0")

        self.assertEqual(self.fake_client.caches.create.call_count, 2)

    def test_provider_failure_degrades_to_implicit_without_raising(self):
        self.fake_client.caches.create.side_effect = RuntimeError("cuota agotada")
        prefix = _token_prefix(GEMINI_MIN_CACHE_TOKENS + 500)

        handle = self.policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="1.0.0")

        self.assertEqual(handle.mode, "implicit")
        self.assertEqual(CachedContentRecord.objects.count(), 0)

    def test_missing_api_key_degrades_to_implicit(self):
        policy = GeminiCachePolicy(client_factory=lambda: None)
        prefix = _token_prefix(GEMINI_MIN_CACHE_TOKENS + 500)

        handle = policy.prepare("gemini-3.1-pro-preview", prefix, restaurant_id=self.restaurant.pk, rules_version="1.0.0")

        self.assertEqual(handle.mode, "implicit")


class CacheRouterTests(TestCase):
    def setUp(self):
        self.router = CacheRouter(gemini_policy=GeminiCachePolicy(client_factory=lambda: None))

    def test_routes_deepseek_to_automatic_policy(self):
        self.assertIsInstance(self.router.for_model("deepseek-flash"), DeepSeekCachePolicy)
        self.assertIsInstance(self.router.for_model("deepseek-v4-pro"), DeepSeekCachePolicy)

    def test_routes_gemini_to_explicit_policy(self):
        self.assertIsInstance(self.router.for_model("gemini-3.1-pro-preview"), GeminiCachePolicy)

    def test_unknown_model_falls_back_to_automatic(self):
        self.assertIsInstance(self.router.for_model("modelo-desconocido"), DeepSeekCachePolicy)

    def test_two_policies_are_not_the_same_object(self):
        """La corrección central: NO existe una abstracción única de caché."""
        self.assertIsNot(
            type(self.router.for_model("deepseek-flash")),
            type(self.router.for_model("gemini-3.1-pro-preview")),
        )
