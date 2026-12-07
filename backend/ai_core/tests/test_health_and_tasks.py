"""
Tests del endpoint de diagnóstico del motor IA y de las tareas Celery.

POR QUÉ ESTE ENDPOINT EXISTE
----------------------------
El fallo P0 de la auditoría pasó desapercibido porque **nada comprobaba la salud
del motor**: Google retiró ``gemini-2.0-flash`` y, como el router devolvía facturas
de ejemplo con ``status="success"``, el sistema siguió "funcionando" en apariencia.
Este test fija el contrato de diagnóstico que hace visible ese tipo de fallo.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from django.test import override_settings, TestCase
from rest_framework.test import APITestCase

from ai_core.services.caching_service import GeminiCachePolicy
from ai_core.static_rules import StaticRulesNotFound
from ai_core.tasks import audit_ai_token_budget, purge_expired_ai_caches
from users.models import CustomUser, Restaurant


class AIEngineHealthViewTests(APITestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email="admin_health@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.ADMIN_SIMBIONTE,
            is_staff=True,
        )
        self.regular = CustomUser.objects.create_user(
            email="staff_health@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.STAFF,
        )
        self.url = "/api/v1/dashboard/ai-health/"

    def test_requires_admin(self):
        self.client.force_authenticate(user=self.regular)
        response: Any = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)

    def test_reports_ok_when_everything_is_configured(self):
        self.client.force_authenticate(user=self.admin)

        with override_settings(
            AI_ALLOW_SIMULATION=False,
            AI_ENGINE_SETTINGS={
                "GOOGLE_API_KEY": "clave-google",
                "DEEPSEEK_API_KEY": "clave-deepseek",
                "GEMINI_OCR_MODEL": "gemini-flash-lite-latest",
                "DEEPSEEK_MODEL": "deepseek-flash",
            },
        ):
            response: Any = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "ok")
        self.assertTrue(all(response.data["checks"].values()))

    def test_reports_degraded_when_credentials_are_missing(self):
        self.client.force_authenticate(user=self.admin)

        with override_settings(
            AI_ENGINE_SETTINGS={
                "GOOGLE_API_KEY": "",
                "DEEPSEEK_API_KEY": "",
                "GEMINI_OCR_MODEL": "gemini-flash-lite-latest",
                "DEEPSEEK_MODEL": "deepseek-flash",
            }
        ):
            response: Any = self.client.get(self.url)

        self.assertEqual(response.data["status"], "degraded")
        self.assertFalse(response.data["checks"]["google_credentials"])
        self.assertFalse(response.data["checks"]["deepseek_credentials"])

    def test_warns_when_simulation_is_enabled(self):
        """El aviso que habría hecho visible el fallo P0 de las facturas demo."""
        self.client.force_authenticate(user=self.admin)

        with override_settings(
            AI_ALLOW_SIMULATION=True,
            AI_ENGINE_SETTINGS={
                "GOOGLE_API_KEY": "k", "DEEPSEEK_API_KEY": "k",
                "GEMINI_OCR_MODEL": "m", "DEEPSEEK_MODEL": "m",
            },
        ):
            response: Any = self.client.get(self.url)

        self.assertFalse(response.data["checks"]["simulation_disabled"])
        self.assertTrue(any("AI_ALLOW_SIMULATION" in w for w in response.data["warnings"]))

    def test_reports_degraded_when_static_rules_are_missing(self):
        """Sin bloque estático no hay caché compartida ni escudo Anti-HERMES."""
        self.client.force_authenticate(user=self.admin)

        with patch("ai_core.static_rules.load_static_rules", side_effect=StaticRulesNotFound("ausente")):
            response: Any = self.client.get(self.url)

        self.assertFalse(response.data["checks"]["static_rules_loaded"])
        self.assertEqual(response.data["status"], "degraded")

    def test_exposes_configured_models_and_pricing(self):
        self.client.force_authenticate(user=self.admin)
        response: Any = self.client.get(self.url)

        self.assertIn("ocr_model", response.data["config"])
        self.assertIn("reasoning_model", response.data["config"])
        self.assertIn("deepseek-flash", response.data["priced_models"])


class CeleryTaskTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email="tasks_owner@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant = Restaurant.objects.create(name="Tasks SL", owner=self.user)

    def test_purge_task_is_idempotent_without_caches(self):
        result = purge_expired_ai_caches()

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["caches_purged"], 0)

    def test_purge_task_swallows_provider_errors(self):
        """Un fallo del proveedor no debe marcar la tarea como perdida."""
        with patch.object(GeminiCachePolicy, "cleanup_expired", side_effect=RuntimeError("boom")):
            result = purge_expired_ai_caches()

        self.assertEqual(result["status"], "error")

    def test_budget_audit_reports_no_alerts_without_traffic(self):
        result = audit_ai_token_budget()

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["tenants_over_budget"], 0)

    def test_budget_audit_detects_a_tenant_over_budget(self):
        """El control de coste REAL, expresado en euros y sobre datos medidos."""
        from ai_core.services.telemetry import UsageRecord, record_usage

        # ~2 € de entrada sin caché en deepseek-flash ≈ 13M tokens.
        # Se usan varias llamadas para no depender de un único registro enorme.
        for _ in range(5):
            record_usage(
                task_type="cfo_chat",
                model="deepseek-flash",
                restaurant_id=self.restaurant.pk,
                usage=UsageRecord(
                    model="deepseek-flash",
                    input_tokens=3_000_000,
                    output_tokens=0,
                    is_estimate=False,
                ),
            )

        with self.assertLogs("ai_core.tasks", level="ERROR") as captured:
            result = audit_ai_token_budget()

        self.assertEqual(result["tenants_over_budget"], 1)
        self.assertTrue(any("PRESUPUESTO IA SUPERADO" in m for m in captured.output))


class BeatScheduleTests(TestCase):
    """Verifica que la configuración de tareas periódicas es coherente.

    El plan original especificaba una tarea de warmup que NUNCA se habría
    ejecutado, porque el proyecto no tenía Celery Beat configurado.
    """

    def test_beat_schedule_is_defined(self):
        from django.conf import settings

        schedule = getattr(settings, "CELERY_BEAT_SCHEDULE", {})
        self.assertIn("purge-expired-ai-caches", schedule)
        self.assertIn("audit-ai-token-budget", schedule)

    def test_scheduled_tasks_are_importable(self):
        """Una entrada de beat que apunta a una tarea inexistente falla en silencio
        hasta que el worker intenta ejecutarla.

        NOTA (Ticket 2.2): este test asumía que TODAS las tareas programadas
        vivían en `ai_core.tasks`. Al añadirse la reconciliación de la cuota Fair
        Use (`billing.tasks`), ese supuesto dejó de ser cierto. Se resuelve la
        ruta real de cada entrada en lugar de fijar el módulo: sigue verificando
        lo mismo (que la tarea existe y es invocable) y ahora también cubre
        cualquier app futura.
        """
        from django.conf import settings
        from django.utils.module_loading import import_string

        for entry in settings.CELERY_BEAT_SCHEDULE.values():
            task_path = entry["task"]
            with self.subTest(task=task_path):
                try:
                    task = import_string(task_path)
                    self.assertTrue(
                        callable(task),
                        f"La tarea programada {task_path!r} no es invocable.",
                    )
                except ImportError as exc:
                    self.fail(f"La tarea programada {task_path!r} no se puede importar: {exc}")

    def test_scheduled_tasks_are_registered_in_celery(self):
        """Celery resuelve las entradas de beat por NOMBRE de tarea, no por ruta
        de importación. Si el nombre registrado y la ruta del módulo divergen, el
        worker falla en silencio al llegar la hora."""
        from django.conf import settings

        from config.celery import app

        registered = set(app.tasks)
        for entry in settings.CELERY_BEAT_SCHEDULE.values():
            with self.subTest(task=entry["task"]):
                self.assertIn(
                    entry["task"],
                    registered,
                    f"La tarea programada {entry['task']!r} no está registrada en Celery.",
                )

    def test_there_is_no_cache_warmup_task(self):
        """Documenta la decisión: el warmup se descartó por innecesario.

        La caché de DeepSeek es automática y se autolimpia; la de Gemini se crea
        bajo demanda. Precalentar por cron no aportaría ningún ahorro.
        """
        from django.conf import settings

        task_names = [entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()]
        self.assertFalse(
            any("warmup" in name for name in task_names),
            "Se reintrodujo una tarea de warmup de caché, que se había descartado "
            "por no aportar ahorro con la caché automática de DeepSeek.",
        )


class CalibrateTokenBudgetCommandTests(TestCase):
    """El comando que sustituye a la constante inventada de 180k tokens.

    Un bug real se escapó aquí: ``Max("input_tokens")`` sobre un queryset ya
    agrupado con ``values().annotate()`` lanza ``FieldError`` en Django, porque el
    campo es un agregado. La ruta sin datos no lo detectaba.
    """

    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email="calibrate@simbionte.net",
            password="StrongPassword123!",
            role=CustomUser.Role.OWNER,
        )
        self.restaurant = Restaurant.objects.create(name="Calibración SL", owner=self.user)

    def _seed(self, count: int = 40, cached: bool = False):
        from ai_core.services.telemetry import UsageRecord, record_usage

        for index in range(count):
            tokens = 1_000 + index * 100
            record_usage(
                task_type="cfo_chat" if index % 2 == 0 else "ocr_extraction",
                model="deepseek-flash",
                restaurant_id=self.restaurant.pk,
                usage=UsageRecord(
                    model="deepseek-flash",
                    input_tokens=tokens,
                    output_tokens=50,
                    cached_tokens=tokens if cached else 0,
                    count_method="provider",
                    is_estimate=False,
                ),
            )

    def _run(self, *args):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command("calibrate_token_budget", *args, stdout=out)
        return out.getvalue()

    def test_command_runs_without_data(self):
        self.assertIn("No hay telemetría", self._run())

    def test_command_runs_with_telemetry(self):
        """Regresión: la ruta con datos era la que fallaba."""
        self._seed()

        output = self._run("--days", "1")

        self.assertIn("Desglose por tarea", output)
        self.assertIn("cfo_chat", output)
        self.assertIn("ocr_extraction", output)
        self.assertIn("pico=", output)

    def test_command_reports_zero_cache_hit_rate_as_a_problem(self):
        """Sin caché, el comando debe decir explícitamente que el ahorro no existe."""
        self._seed(cached=False)

        output = self._run("--days", "1")

        self.assertIn("Tasa de acierto de caché : 0.0 %", output)
        self.assertIn("El ahorro prometido en el plan NO se está produciendo", output)

    def test_command_recognises_a_working_cache(self):
        self._seed(cached=True)

        self.assertIn("La caché está funcionando", self._run("--days", "1"))

    def test_command_recommends_a_ceiling_and_an_env_line(self):
        self._seed()

        output = self._run("--days", "1")

        self.assertIn("AI_INPUT_CEILING_TOKENS=", output)
        self.assertIn("Presupuesto mensual por tenant", output)

    def test_command_filters_by_task_type(self):
        self._seed()

        output = self._run("--days", "1", "--task-type", "ocr_extraction")

        self.assertIn("ocr_extraction", output)
        self.assertNotIn("cfo_chat", output)

    def test_command_can_be_scoped_to_a_tenant(self):
        self._seed()

        self.assertIn("Calibración SL", self._run("--days", "1", "--restaurant-id", str(self.restaurant.pk)))

    def test_command_with_empty_tenant_scope_reports_no_data(self):
        self.assertIn("No hay telemetría", self._run("--days", "1", "--restaurant-id", "999999"))
