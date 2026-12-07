# Esto asegura que la app de Celery se cargue siempre que Django arranque,
# así las tareas @shared_task usarán esta app.

from .celery import app as celery_app

__all__ = ('celery_app',)
