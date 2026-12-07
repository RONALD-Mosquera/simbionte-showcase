#!/bin/bash
set -e

# ============================================================
# ENTRYPOINT OFICIAL PARA PRODUCCIÓN (Railway / Docker)
# Detecta errores silenciosos y fuerza migraciones de DB antes de levantar
# ============================================================

echo "[ENTRYPOINT] Ejecutando inspección pre-vuelo..."

# 1. Verificar archivos estáticos (precompilados en build Docker; fallback para bind-mounts locales):
if [ ! -f "staticfiles/staticfiles.json" ] || [ "${RUN_COLLECTSTATIC:-0}" = "1" ]; then
    echo "[ENTRYPOINT] Manifiesto de estáticos ausente; ejecutando collectstatic..."
    python manage.py collectstatic --noinput || true
else
    echo "[ENTRYPOINT] Estáticos precompilados listos (staticfiles/staticfiles.json)."
fi

# 2. Aplicar migraciones a la Base de Datos conectada (omitible en workers dedicados con SKIP_DB_PREFLIGHT=1):
if [ "${SKIP_DB_PREFLIGHT:-0}" != "1" ]; then
    echo "[ENTRYPOINT] Aplicando migraciones pendientes en PostgreSQL..."

    MAX_MIGRATE_RETRIES=5
    MIGRATE_ATTEMPT=1
    until python manage.py migrate --noinput; do
        if [ "$MIGRATE_ATTEMPT" -ge "$MAX_MIGRATE_RETRIES" ]; then
            echo "[ENTRYPOINT] ERROR: Fallaron las migraciones tras $MAX_MIGRATE_RETRIES intentos."
            exit 1
        fi
        echo "[ENTRYPOINT] PostgreSQL no disponible aún (intento $MIGRATE_ATTEMPT/$MAX_MIGRATE_RETRIES). Reintentando en 3s..."
        MIGRATE_ATTEMPT=$((MIGRATE_ATTEMPT + 1))
        sleep 3
    done

    python manage.py create_admin || true

    echo "[ENTRYPOINT] ¡Migraciones aplicadas exitosamente! Database vinculada."
else
    echo "[ENTRYPOINT] Pre-vuelo de PostgreSQL omitido (SKIP_DB_PREFLIGHT=1)."
fi

# 3. Entregar control al comando invocado en CMD (Gunicorn o Celery worker):
echo "[ENTRYPOINT] Cediendo control maestro al proceso web / asíncrono..."
export SIMBIONTE_ENTRYPOINT_DONE=1
exec "$@"
