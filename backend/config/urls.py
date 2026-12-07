"""
config/urls.py
--------------
Router central de Simbionte Backend v1.0.

Toda la API vive bajo /api/v1/ para versionado explícito.
El panel de administración Django está protegido bajo /simbiadmin/.
"""

import logging
import uuid

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.core.cache import cache
from django.db import connection
from django.urls import include, path
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


class HealthzView(APIView):
    """
    GET /api/v1/healthz/
    Endpoint ligero de observabilidad para Railway / uptime monitors.
    Verifica BD y Redis sin exponer trazas, versiones ni credenciales.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        db_status = "error"
        redis_status = "error"

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            db_status = "ok"
        except Exception:
            logger.warning("[healthz] Database connectivity check failed")

        try:
            probe_key = f"healthz:probe:{uuid.uuid4().hex}"
            cache.set(probe_key, "1", timeout=5)
            probe_val = cache.get(probe_key)
            cache.delete(probe_key)
            if probe_val == "1":
                redis_status = "ok"
        except Exception:
            logger.warning("[healthz] Redis/cache connectivity check failed")

        all_ok = db_status == "ok" and redis_status == "ok"
        payload = {
            "status": "ok" if all_ok else "degraded",
            "db": db_status,
            "redis": redis_status,
        }
        return Response(
            payload,
            status=status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        )


urlpatterns = [
    # ─── Admin interno Django ────────────────────────────────────────────────
    path("simbiadmin/", admin.site.urls),

    # ─── API v1 ──────────────────────────────────────────────────────────────
    path("api/v1/healthz/",   HealthzView.as_view(),             name="api_healthz"),
    path("api/v1/auth/",      include("users.urls")),          # Auth, perfil, webhooks
    path("api/v1/finance/",   include("finance.urls")),        # Facturas, labor, inventario
    path("api/v1/dashboard/", include("ai_core.urls")),        # KPIs, alertas, gamificación
    path("api/v1/pos/",       include("pos_integrations.urls")), # Integraciones POS / TPV

] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT) \
  + static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
