"""
pos_integrations/apps.py
------------------------
Configuración de la aplicación Django para el módulo de integración de TPVs.
"""

from django.apps import AppConfig


class PosIntegrationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "pos_integrations"
    verbose_name = "Integraciones POS / TPV"
