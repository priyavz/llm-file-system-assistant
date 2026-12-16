#!/bin/bash
set -eu
# This runs only on a fresh volume. Dedicated non-superuser database principal.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres --set=kc_pwd="$(cat /run/security/kc-db-password)" <<'SQL'
CREATE ROLE keycloak LOGIN PASSWORD :'kc_pwd' NOSUPERUSER NOCREATEROLE NOCREATEDB;
CREATE DATABASE keycloak OWNER keycloak;
SQL
