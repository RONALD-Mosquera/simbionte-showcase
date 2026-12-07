"""
pos_integrations/urls.py
-------------------------
Enrutamiento del módulo de integración de TPVs.

Se incluye en config/urls.py bajo el prefijo /api/v1/pos/
"""

from django.urls import path

from .views import (
    POSConnectView,
    POSConnectionDetailView,
    POSConnectionListView,
    POSDisconnectView,
    POSWebhookView,
)
from .poster_views import PosterOAuthInitView, PosterOAuthCallbackView


app_name = "pos_integrations"

urlpatterns = [
    # --- Endpoints autenticados (JWT requerido) ---
    path("connections/",               POSConnectionListView.as_view(),   name="connection-list"),
    path("connections/<int:pk>/",      POSConnectionDetailView.as_view(), name="connection-detail"),
    path("connect/",                   POSConnectView.as_view(),          name="connect"),
    path("disconnect/<int:pk>/",       POSDisconnectView.as_view(),       name="disconnect"),

    # --- Endpoint público de webhooks (AllowAny + Rate Throttle) ---
    # Recibe tickets en tiempo real de los TPVs soportados.
    # La URL incluye el provider para poder instanciar el adaptador correcto.
    path("webhooks/<str:provider>/",   POSWebhookView.as_view(),          name="webhook"),

    # --- Endpoints Poster POS ---
    path("poster/auth/", PosterOAuthInitView.as_view(), name="poster-auth-init"),
    path("poster/callback/", PosterOAuthCallbackView.as_view(), name="poster-auth-callback"),
]

