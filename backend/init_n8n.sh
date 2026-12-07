#!/bin/bash
set -euo pipefail

: "${N8N_DB_PASSWORD:?N8N_DB_PASSWORD debe estar definida para inicializar n8n_user}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v n8n_pass="$N8N_DB_PASSWORD" <<-'EOSQL'
    CREATE USER n8n_user WITH PASSWORD :'n8n_pass';
    CREATE DATABASE n8n_data OWNER n8n_user;
    GRANT ALL PRIVILEGES ON DATABASE n8n_data TO n8n_user;
EOSQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "n8n_data" <<-'EOSQL'
    GRANT ALL ON SCHEMA public TO n8n_user;
EOSQL
