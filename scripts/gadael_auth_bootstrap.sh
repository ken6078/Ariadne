#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${GADAEL_BASE_URL:-http://${AUT_HOST:-localhost}:${AUT_PORT:-3201}}"
USERNAME="${AUTH_BOOTSTRAP_USERNAME:-vector@selab.com}"
PASSWORD="${AUTH_BOOTSTRAP_PASSWORD:-selab1623}"
PYTHON="${PYTHON_BIN:-python3}"
COOKIE_FILE="$(mktemp /tmp/gadael_auth_bootstrap.XXXXXX.cookies)"
trap 'rm -f "$COOKIE_FILE"' EXIT

create_allowed="$(
  curl -sf "${BASE_URL}/rest/anonymous/createfirstadmin" |
    "$PYTHON" -c 'import json,sys; print("1" if json.load(sys.stdin).get("allowed") else "0")'
)"

if [ "$create_allowed" = "1" ]; then
  create_payload="$(
    GADAEL_USER="$USERNAME" GADAEL_PASSWORD="$PASSWORD" "$PYTHON" -c \
      'import json, os; print(json.dumps({"firstname": "Agent", "lastname": "Occam", "email": os.environ["GADAEL_USER"], "newpassword": os.environ["GADAEL_PASSWORD"], "newpassword2": os.environ["GADAEL_PASSWORD"]}))'
  )"
  curl -sf -c "$COOKIE_FILE" -H 'Content-Type: application/json' \
    -X POST "${BASE_URL}/rest/anonymous/createfirstadmin" \
    -d "$create_payload" >/dev/null
  echo "[AuthBootstrap] Created Gadael minimal admin account"
else
  echo "[AuthBootstrap] Gadael admin account already exists; verifying configured login"
fi

login_payload="$(
  GADAEL_USER="$USERNAME" GADAEL_PASSWORD="$PASSWORD" "$PYTHON" -c \
    'import json, os; print(json.dumps({"username": os.environ["GADAEL_USER"], "password": os.environ["GADAEL_PASSWORD"]}))'
)"
login_response="$(
  curl -sf -c "$COOKIE_FILE" -H 'Content-Type: application/json' \
    -X POST "${BASE_URL}/rest/anonymous/formlogin" \
    -d "$login_payload"
)"
printf '%s' "$login_response" | "$PYTHON" -c \
  'import json, sys; body=json.load(sys.stdin); assert (body.get("$outcome") or {}).get("success") is True'
echo "[AuthBootstrap] Verified Gadael admin login"
