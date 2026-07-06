#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${PARABANK_BASE_URL:-http://${AUT_HOST:-localhost}:${AUT_PORT:-3202}/parabank}"
USERNAME="${AUTH_BOOTSTRAP_USERNAME:-agentoccam_pb}"
PASSWORD="${AUTH_BOOTSTRAP_PASSWORD:-Passw0rd!42}"
CONTAINER="${CONTAINER_NAME:-agentoccam-parabank-candidate-3202}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
JAVA_SRC="${ROOT_DIR}/docker/parabank_init_schema.java"
CLASS_DIR="$(mktemp -d /tmp/parabank_auth_bootstrap.XXXXXX.classes)"
COOKIE_FILE="$(mktemp /tmp/parabank_auth_bootstrap.XXXXXX.cookies)"
trap 'rm -f "$COOKIE_FILE"; rm -rf "$CLASS_DIR"' EXIT

for _ in $(seq 1 20); do
  if curl -sf -c "$COOKIE_FILE" "${BASE_URL}/register.htm" >/dev/null; then
    break
  fi
  sleep 1
done

javac -d "${CLASS_DIR}" "${JAVA_SRC}"
docker cp "${CLASS_DIR}/parabank_init_schema.class" "${CONTAINER}:/usr/local/CoverageServer/parabank_init_schema.class"
docker exec "${CONTAINER}" sh -lc '
  java -cp /usr/local/tomcat/webapps/parabank/WEB-INF/lib/hsqldb-2.7.2.jar:/usr/local/CoverageServer \
    parabank_init_schema
'

register_body="$(curl -sS -L -b "$COOKIE_FILE" -c "$COOKIE_FILE" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  -X POST "${BASE_URL}/register.htm" \
  --data-urlencode "customer.firstName=Agent" \
  --data-urlencode "customer.lastName=Occam" \
  --data-urlencode "customer.address.street=123 Bootstrap St" \
  --data-urlencode "customer.address.city=Taipei" \
  --data-urlencode "customer.address.state=TW" \
  --data-urlencode "customer.address.zipCode=100" \
  --data-urlencode "customer.phoneNumber=5551234567" \
  --data-urlencode "customer.ssn=123456789" \
  --data-urlencode "customer.username=${USERNAME}" \
  --data-urlencode "customer.password=${PASSWORD}" \
  --data-urlencode "repeatedPassword=${PASSWORD}")"

if printf '%s' "$register_body" | grep -qiE 'welcome|your account was created|log out|open new account'; then
  echo "[AuthBootstrap] Created ParaBank account"
elif printf '%s' "$register_body" | grep -qiE 'This username already exists|Username already exists|Customer Created'; then
  echo "[AuthBootstrap] ParaBank account already exists; verifying configured login"
else
  echo "[AuthBootstrap] ParaBank registration response was unexpected" >&2
  printf '%s\n' "$register_body" | head -n 40 >&2
fi

login_body="$(curl -sS -L -b "$COOKIE_FILE" -c "$COOKIE_FILE" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  -X POST "${BASE_URL}/login.htm" \
  --data-urlencode "username=${USERNAME}" \
  --data-urlencode "password=${PASSWORD}")"

if printf '%s' "$login_body" | grep -qiE 'Accounts Overview|open new account|Bill Pay|Find Transactions|Update Contact Info'; then
  echo "[AuthBootstrap] Verified ParaBank login"
  exit 0
fi

echo "[AuthBootstrap] ParaBank login verification failed" >&2
printf '%s\n' "$login_body" | head -n 60 >&2
exit 1
