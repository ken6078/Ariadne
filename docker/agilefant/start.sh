#!/bin/bash
set -euo pipefail

DB_HOST="${DB_HOST:-agilefant-db}"
DB_PORT="${DB_PORT:-3306}"
DB_WAIT_SECONDS="${DB_WAIT_SECONDS:-60}"

echo "[agilefant] Waiting for MySQL at ${DB_HOST}:${DB_PORT}..."
for _ in $(seq 1 "${DB_WAIT_SECONDS}"); do
  if (echo >"/dev/tcp/${DB_HOST}/${DB_PORT}") >/dev/null 2>&1; then
    echo "[agilefant] MySQL port is reachable"
    break
  fi
  sleep 1
done

# Give the init scripts a short head start after the port opens.
sleep 8

python3 /usr/local/CoverageServer/app.py &
exec catalina.sh run
