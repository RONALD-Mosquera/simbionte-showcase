import os

from celery import Celery
from celery.signals import worker_ready

# Establece el módulo de configuración de Django predeterminado para 'celery'
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

app = Celery('simbionte')

# Usa una cadena para que el worker de Celery no tenga que serializar
# el objeto de configuración en los procesos hijos.
# - namespace='CELERY' significa que todas las claves de configuración
#   relacionadas con Celery deben tener el prefijo `CELERY_`.
app.config_from_object('django.conf:settings', namespace='CELERY')

# Carga módulos de tareas (tasks.py) de todas las aplicaciones registradas en Django.
app.autodiscover_tasks()


@worker_ready.connect(weak=False)
def _log_celery_startup_status(**_kwargs) -> None:
    from config.settings import emit_startup_infrastructure_log

    emit_startup_infrastructure_log(source="celery")
