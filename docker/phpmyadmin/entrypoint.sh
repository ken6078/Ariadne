#!/bin/bash
# Entrypoint: start coverage adapter + original phpMyAdmin Apache
set -e

# Ensure coverage directory exists with proper permissions
mkdir -p /tmp/php_coverage
chmod 777 /tmp/php_coverage
touch /tmp/php_coverage/cumulative.json
touch /tmp/php_coverage/cumulative.lock
chmod 666 /tmp/php_coverage/cumulative.json /tmp/php_coverage/cumulative.lock
chown -R www-data:www-data /tmp/php_coverage 2>/dev/null || true
echo "[coverage] Coverage directory ready: /tmp/php_coverage"

echo "[coverage] Starting coverage adapter on port 8081..."
python3 /usr/local/bin/coverage_adapter.py &

echo "[coverage] Starting phpMyAdmin (Apache)..."
exec /docker-entrypoint.sh apache2-foreground
