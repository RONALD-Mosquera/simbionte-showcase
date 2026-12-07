"""
users/apps.py
"""
from django.apps import AppConfig


class UsersConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "users"
    verbose_name = "Usuarios y Restaurantes"

    def ready(self) -> None:
        # Importar señales para que se registren al arrancar
        import users.signals  # noqa: F401
