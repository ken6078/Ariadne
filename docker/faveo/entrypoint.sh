#!/bin/bash
# Entrypoint: start coverage adapter + original Faveo Apache
# Removed set -e to prevent premature exit on minor failures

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

echo "[coverage] Starting Faveo (Apache)..."

# Re-run Faveo init if needed (from original compose command)
if [ ! -f /var/www/html/.env ]; then
  cp /var/www/html/.env.example /var/www/html/.env
  sed -i 's/^DB_HOST=.*/DB_HOST=faveo_mysql/' /var/www/html/.env
  sed -i 's/^DB_DATABASE=.*/DB_DATABASE=faveo/' /var/www/html/.env
  sed -i 's/^DB_USERNAME=.*/DB_USERNAME=root/' /var/www/html/.env
  sed -i 's/^DB_PASSWORD=.*/DB_PASSWORD=secret/' /var/www/html/.env
  cd /var/www/html && php artisan key:generate --force
fi
chown -R www-data:www-data /var/www/html/storage /var/www/html/bootstrap/cache 2>/dev/null || true
chmod -R 775 /var/www/html/storage /var/www/html/bootstrap/cache 2>/dev/null || true

# Seed admin user if not exists (admin@faveo.com / password123)
echo "[seed] Checking for admin user..."
php /usr/local/bin/seed_admin.php || echo "[seed] Seeding failed (DB not ready?)"

exec apache2-foreground
