#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BOARDS_BASE_URL:-http://${AUT_HOST:-localhost}:${AUT_PORT:-3200}}"
EMAIL="${AUTH_BOOTSTRAP_USERNAME:-agent.4ga@selab.test}"
PASSWORD="${AUTH_BOOTSTRAP_PASSWORD:-OrbitCedar!9482}"
NAME="${FOURGABOARDS_BOOTSTRAP_NAME:-Agent Occam}"
PYTHON="${PYTHON_BIN:-python3}"
STATE_FILE="${AUTH_BOOTSTRAP_STATE_FILE:-}"
MAX_ATTEMPTS="${AUTH_BOOTSTRAP_MAX_ATTEMPTS:-6}"

if [ -n "$STATE_FILE" ] && [ -f "$STATE_FILE" ]; then
  rm -f "$STATE_FILE"
fi

extract_token() {
  printf '%s' "${1:-}" | "$PYTHON" -c '
import json, sys
body = (sys.stdin.read() or "").strip()
if not body:
    print("")
    raise SystemExit(0)
try:
    data = json.loads(body)
except Exception:
    print("")
    raise SystemExit(0)
print((data.get("item") or "").strip())
' 2>/dev/null
}

verify_token() {
  local token="$1"
  local verify_resp

  verify_resp="$(curl -sS -H "Authorization: Bearer ${token}" "${BASE_URL}/api/users/me")"
  printf '%s' "$verify_resp" | "$PYTHON" -c '
import json, sys
data = json.load(sys.stdin)
item = data.get("item") or {}
assert item.get("email")
' 2>/dev/null
}

write_state() {
  local effective_email="$1"
  local effective_password="$2"

  if [ -z "$STATE_FILE" ]; then
    return 0
  fi

  umask 077
  {
    printf "AUTH_BOOTSTRAP_USERNAME=%q\n" "$effective_email"
    printf "AUTH_BOOTSTRAP_PASSWORD=%q\n" "$effective_password"
  } > "$STATE_FILE"
}

try_account() {
  local candidate_email="$1"
  local candidate_password="$2"
  local register_resp=""
  local login_resp=""
  local token=""

  register_resp="$(curl -sS -X POST "${BASE_URL}/api/register" \
    -F "email=${candidate_email}" \
    -F "password=${candidate_password}" \
    -F "name=${NAME}" \
    -F "policy=true" || true)"

  token="$(extract_token "$register_resp")"
  if [ -n "$token" ]; then
    echo "[AuthBootstrap] Created 4gaboards account: ${candidate_email}"
  else
    echo "[AuthBootstrap] 4gaboards account ${candidate_email} may already exist; verifying login"
    login_resp="$(curl -sS -X POST "${BASE_URL}/api/access-tokens" \
      -F "emailOrUsername=${candidate_email}" \
      -F "password=${candidate_password}" || true)"
    token="$(extract_token "$login_resp")"
  fi

  if [ -z "$token" ]; then
    return 1
  fi

  if ! verify_token "$token"; then
    return 1
  fi

  export AUTH_BOOTSTRAP_USERNAME="$candidate_email"
  export AUTH_BOOTSTRAP_PASSWORD="$candidate_password"
  write_state "$candidate_email" "$candidate_password"
  echo "[AuthBootstrap] Verified 4gaboards login: ${candidate_email}"
  return 0
}

local_part="${EMAIL%@*}"
domain_part="${EMAIL#*@}"
candidate_emails=(
  "$EMAIL"
  "${local_part}+bootstrap@${domain_part}"
  "${local_part}+run@${domain_part}"
  "${local_part}+$(date +%s)@${domain_part}"
)

for attempt in $(seq 1 "$MAX_ATTEMPTS"); do
  for candidate_email in "${candidate_emails[@]}"; do
    if try_account "$candidate_email" "$PASSWORD"; then
      exit 0
    fi
  done
  if [ "$attempt" -lt "$MAX_ATTEMPTS" ]; then
    echo "[AuthBootstrap] 4gaboards auth not ready yet; retrying (${attempt}/${MAX_ATTEMPTS})"
    sleep 2
  fi
done

echo "[AuthBootstrap] 4gaboards login bootstrap failed for all candidate accounts" >&2
exit 1
