#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${AGILEFANT_BASE_URL:-http://${AUT_HOST:-localhost}:${AUT_PORT:-3204}/agilefant}"
USERNAME="${AUTH_BOOTSTRAP_USERNAME:-admin}"
PASSWORD="${AUTH_BOOTSTRAP_PASSWORD:-secret}"
COOKIE_FILE="$(mktemp /tmp/agilefant_auth_bootstrap.XXXXXX.cookies)"
LOGIN_BODY="$(mktemp /tmp/agilefant_auth_bootstrap.XXXXXX.login.html)"
VERIFY_BODY="$(mktemp /tmp/agilefant_auth_bootstrap.XXXXXX.verify.html)"
trap 'rm -f "$COOKIE_FILE" "$LOGIN_BODY" "$VERIFY_BODY"' EXIT

for _ in $(seq 1 60); do
  if curl -sf -c "$COOKIE_FILE" "${BASE_URL}/login.jsp" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

curl -sS -L -b "$COOKIE_FILE" -c "$COOKIE_FILE" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  -o "$LOGIN_BODY" \
  -X POST "${BASE_URL}/j_spring_security_check" \
  --data-urlencode "j_username=${USERNAME}" \
  --data-urlencode "j_password=${PASSWORD}" \
  --data-urlencode "_spring_security_remember_me=on"

curl -sS -L -b "$COOKIE_FILE" -c "$COOKIE_FILE" \
  -o "$VERIFY_BODY" \
  "${BASE_URL}/projectPortfolio.action"

if grep -qiE 'Invalid username or password|Agilefant login|name="j_username"|name="j_password"' "$VERIFY_BODY"; then
  echo "[AuthBootstrap] Agilefant login verification failed" >&2
  head -n 80 "$VERIFY_BODY" >&2 || true
  exit 1
fi

if grep -qiE 'Example product|Story tree|Leaf stories|Project planning|Actions' "$VERIFY_BODY"; then
  echo "[AuthBootstrap] Verified Agilefant login"
  exit 0
fi

echo "[AuthBootstrap] Agilefant login response was unexpected" >&2
head -n 80 "$VERIFY_BODY" >&2 || true
exit 1
