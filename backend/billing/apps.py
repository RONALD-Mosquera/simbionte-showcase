"""
billing/apps.py
---------------
"""
from django.apps import AppConfig


class BillingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "billing"
    verbose_name = "Cuota Fair Use y Facturación"
