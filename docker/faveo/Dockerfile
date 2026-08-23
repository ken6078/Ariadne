FROM ntutselab/faveo_helpdesk_with_coverage

# Install Xdebug for code coverage
RUN pecl install xdebug && docker-php-ext-enable xdebug

# Xdebug configuration: coverage mode only (no debug overhead)
RUN echo "\n\
[xdebug]\n\
xdebug.mode=coverage\n\
xdebug.start_with_request=yes\n\
" >> /usr/local/etc/php/conf.d/docker-php-ext-xdebug.ini

# Install Python3 for coverage adapter
RUN apt-get update && apt-get install -y --no-install-recommends python3 && \
    rm -rf /var/lib/apt/lists/*

# PHP coverage collection script — called by the adapter
COPY coverage_collector.php /var/www/html/_coverage/collector.php
COPY coverage_prepend.php /usr/local/etc/php/coverage_prepend.php
COPY coverage_append.php /usr/local/etc/php/coverage_append.php

# Configure PHP auto_prepend/append files for coverage collection
# memory_limit=1024M: Xdebug coverage data for a full Laravel app needs >256MB
RUN echo "\n\
auto_prepend_file=/usr/local/etc/php/coverage_prepend.php\n\
auto_append_file=/usr/local/etc/php/coverage_append.php\n\
memory_limit=1024M\n\
" >> /usr/local/etc/php/conf.d/zzz-coverage.ini

# Create coverage data directory (writable by www-data)
RUN mkdir -p /tmp/php_coverage && chmod 777 /tmp/php_coverage && \
    touch /tmp/php_coverage/cumulative.lock && chmod 666 /tmp/php_coverage/cumulative.lock

# Coverage adapter (Python HTTP server → Istanbul-compatible API)
COPY coverage_adapter.py /usr/local/bin/coverage_adapter.py
RUN chmod +x /usr/local/bin/coverage_adapter.py

# Entrypoint: start coverage adapter alongside Apache
COPY entrypoint.sh /usr/local/bin/coverage_entrypoint.sh
RUN chmod +x /usr/local/bin/coverage_entrypoint.sh

# Admin user seed script for testing
COPY seed_admin.php /usr/local/bin/seed_admin.php

# Fix: Faveo forces HTTPS by default, but we serve HTTP in Docker
# Use regex to handle any quoting style (single/double/smart quotes)
RUN sed -i "s/forceScheme.*https.*/forceScheme('http');/" /var/www/html/app/Providers/AppServiceProvider.php && \
    grep -q "forceScheme('http')" /var/www/html/app/Providers/AppServiceProvider.php && \
    echo "HTTPS→HTTP fix applied successfully" || echo "WARNING: HTTPS fix may not have applied"

EXPOSE 80 8081

ENTRYPOINT ["/usr/local/bin/coverage_entrypoint.sh"]
