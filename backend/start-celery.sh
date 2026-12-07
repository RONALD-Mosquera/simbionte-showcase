#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=== Arrancando Simbionte Celery Worker ==="

export SKIP_DB_PREFLIGHT="${SKIP_DB_PREFLIGHT:-1}"

if [ "${SIMBIONTE_ENTRYPOINT_DONE:-0}" = "1" ]; then
    exec celery -A config worker \
        --loglevel="${CELERY_LOG_LEVEL:-info}" \
        --concurrency="${CELERY_CONCURRENCY:-1}" \
        --max-tasks-per-child="${CELERY_MAX_TASKS_PER_CHILD:-100}" \
        "$@"
fi

exec "$SCRIPT_DIR/entrypoint.sh" celery -A config worker \
    --loglevel="${CELERY_LOG_LEVEL:-info}" \
    --concurrency="${CELERY_CONCURRENCY:-1}" \
    --max-tasks-per-child="${CELERY_MAX_TASKS_PER_CHILD:-100}" \
    "$@"
