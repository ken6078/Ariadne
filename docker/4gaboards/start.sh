#!/usr/bin/env bash
set -euo pipefail

cd /app/server

node /app/coverage/agentoccam_db_init.js

export NODE_OPTIONS="${NODE_OPTIONS:-} --require /app/coverage/4gaboards_source_coverage_register.js"

exec node app.js --prod
