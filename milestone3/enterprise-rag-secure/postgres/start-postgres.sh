#!/bin/bash
set -eu
install -o postgres -g postgres -m 600 /run/security/postgres.key /tmp/postgres.key
install -o postgres -g postgres -m 644 /run/security/postgres.crt /tmp/postgres.crt
# Copy the read-only host bind mount into the container. Docker Desktop may
# mark mounted files executable yet prohibit interpreter execution (noexec).
# The official entrypoint sources a non-executable .sh file instead.
install -o postgres -g postgres -m 644 /run/security/init-keycloak.sh /docker-entrypoint-initdb.d/01-keycloak.sh
exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tmp/postgres.crt -c ssl_key_file=/tmp/postgres.key -c ssl_min_protocol_version=TLSv1.2 -c hba_file=/run/security/pg_hba.conf
