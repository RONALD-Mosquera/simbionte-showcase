FROM python:3.12-slim

# Evitar escritura de bytecodes (.pyc) y no bufferizar el stdout/stderr
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Definir el directorio de trabajo
WORKDIR /app

# Instalar dependencias del sistema para compilar paquetes de Python
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Copiar el requirements e instalar
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

# Copiar el rastro del proyecto al contenedor
COPY . /app/

# Precompilar archivos estáticos en build time (WhiteNoise CompressedManifestStaticFilesStorage)
# para evitar repetir collectstatic en cada arranque en frío en Railway.
RUN DEBUG=False SECRET_KEY=build-only-collectstatic-placeholder-0123456789abcdef0123456789 python manage.py collectstatic --noinput

# Exponer el puerto por convención para el VPS de Vultr / Railway
EXPOSE 8000

# Dar permisos de ejecución al entrypoint y scripts de arranque auxiliares,
# crear usuario sin privilegios y asignar propiedad de /app
RUN chmod +x /app/entrypoint.sh /app/start.sh /app/start-celery.sh \
    && groupadd --system appuser \
    && useradd --system --gid appuser --create-home appuser \
    && chown -R appuser:appuser /app

USER appuser

# Punto de entrada maestro (resuelve BD) que cede el control al CMD
ENTRYPOINT ["/app/entrypoint.sh"]

# Comando de arranque para Producción con Gunicorn (preparado para Railway):
# - `exec` reemplaza al shell para que Gunicorn sea PID 1 y reciba SIGTERM limpiamente
# - `--access-logfile - --error-logfile -` expone tráfico HTTP y errores en Railway Logs
# - `gthread` multi-worker/multi-thread evita bloqueo de I/O en llamadas a IA/TPVs/OAuth
CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --worker-class gthread --workers ${GUNICORN_WORKERS:-${WEB_CONCURRENCY:-2}} --threads ${GUNICORN_THREADS:-4} --timeout ${GUNICORN_TIMEOUT:-60} --access-logfile - --error-logfile - --log-level ${GUNICORN_LOG_LEVEL:-info}"]
