#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${REALWORLD_BASE_URL:-http://${AUT_HOST:-localhost}:${AUT_PORT:-3203}}"
BACKEND_URL="${REALWORLD_BACKEND_URL:-http://${AUT_HOST:-localhost}:${REALWORLD_BACKEND_PORT:-3217}}"
USERNAME="${AUTH_BOOTSTRAP_USERNAME:-agentoccam_rw}"
PASSWORD="${AUTH_BOOTSTRAP_PASSWORD:-RwaPass!482}"
FIRST_NAME="${REALWORLD_BOOTSTRAP_FIRST_NAME:-Agent}"
LAST_NAME="${REALWORLD_BOOTSTRAP_LAST_NAME:-Occam}"
PYTHON="${PYTHON_BIN:-python3}"
STATE_FILE="${AUTH_BOOTSTRAP_STATE_FILE:-}"
COOKIE_FILE="$(mktemp /tmp/realworld_auth_bootstrap.XXXXXX.cookies)"
LOGIN_BODY="$(mktemp /tmp/realworld_auth_bootstrap.XXXXXX.login.json)"
VERIFY_BODY="$(mktemp /tmp/realworld_auth_bootstrap.XXXXXX.verify.json)"
CREATE_BODY="$(mktemp /tmp/realworld_auth_bootstrap.XXXXXX.create.json)"
trap 'rm -f "$COOKIE_FILE" "$LOGIN_BODY" "$VERIFY_BODY" "$CREATE_BODY"' EXIT

write_state_file() {
  if [ -z "${STATE_FILE}" ]; then
    return 0
  fi
  {
    printf "AUTH_BOOTSTRAP_USERNAME=%q\n" "$USERNAME"
    printf "AUTH_BOOTSTRAP_PASSWORD=%q\n" "$PASSWORD"
  } > "${STATE_FILE}"
}

for _ in $(seq 1 40); do
  if curl -sf "${BASE_URL}/signin" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

for _ in $(seq 1 60); do
  if curl -sS -o /dev/null "${BACKEND_URL}/checkAuth" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

login_with_configured_account() {
  : >"$LOGIN_BODY"
  : >"$VERIFY_BODY"

  local login_status
  if ! login_status="$(
    curl -sS -L -b "$COOKIE_FILE" -c "$COOKIE_FILE" \
      -H 'Content-Type: application/json' \
      -o "$LOGIN_BODY" \
      -w '%{http_code}' \
      -X POST "${BACKEND_URL}/login" \
      -d "{\"username\":\"${USERNAME}\",\"password\":\"${PASSWORD}\",\"remember\":false}"
  )"; then
    return 1
  fi
  if [ "${login_status}" != "200" ]; then
    return 1
  fi

  local verify_status
  if ! verify_status="$(
    curl -sS -L -b "$COOKIE_FILE" -c "$COOKIE_FILE" \
      -o "$VERIFY_BODY" \
      -w '%{http_code}' \
      "${BACKEND_URL}/checkAuth"
  )"; then
    return 1
  fi
  if [ "${verify_status}" != "200" ]; then
    return 1
  fi

  "${PYTHON}" - "$VERIFY_BODY" "$USERNAME" <<'PY'
import json
import sys

payload_path, expected_username = sys.argv[1], sys.argv[2]
with open(payload_path, "r", encoding="utf-8") as fh:
    payload = json.load(fh)
user = payload.get("user") or {}
if str(user.get("username") or "").strip() != expected_username:
    raise SystemExit(1)
PY
}

if login_with_configured_account; then
  write_state_file
  echo "[AuthBootstrap] Verified RealWorld login"
  exit 0
fi

if ! create_status="$(
  curl -sS -L \
    -H 'Content-Type: application/json' \
    -o "$CREATE_BODY" \
    -w '%{http_code}' \
    -X POST "${BACKEND_URL}/users" \
    -d "{\"firstName\":\"${FIRST_NAME}\",\"lastName\":\"${LAST_NAME}\",\"username\":\"${USERNAME}\",\"password\":\"${PASSWORD}\"}"
)"; then
  echo "[AuthBootstrap] RealWorld account creation request failed" >&2
  exit 1
fi

if [ "${create_status}" = "200" ] || [ "${create_status}" = "201" ]; then
  echo "[AuthBootstrap] Created RealWorld account"
else
  echo "[AuthBootstrap] RealWorld account creation failed" >&2
  head -n 40 "$CREATE_BODY" >&2 || true
  exit 1
fi

if login_with_configured_account; then
  write_state_file
  echo "[AuthBootstrap] Verified RealWorld login"
  exit 0
fi

echo "[AuthBootstrap] RealWorld login verification failed" >&2
head -n 40 "$LOGIN_BODY" >&2 || true
head -n 40 "$VERIFY_BODY" >&2 || true
exit 1
