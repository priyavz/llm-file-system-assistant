#!/bin/bash
# Runs on a fresh volume, or explicitly via bash to recover an interrupted
# first initialization. Existing users/databases and passwords are preserved.
(
set -eu
export KC_INIT_DB_PASSWORD="$(cat /run/security/kc-db-password)"
psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-postgres}" --dbname postgres <<'SQL'
\getenv kc_pwd KC_INIT_DB_PASSWORD
SELECT format('CREATE ROLE keycloak LOGIN PASSWORD %L NOSUPERUSER NOCREATEROLE NOCREATEDB', :'kc_pwd')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'keycloak')\gexec
SELECT 'CREATE DATABASE keycloak OWNER keycloak'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'keycloak')\gexec
SQL
)
