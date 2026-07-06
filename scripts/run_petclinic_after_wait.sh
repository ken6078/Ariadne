#!/bin/bash
# =========================================================================
# PetClinic Full Test — Waits for 6h run to finish, then runs
# =========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WAIT_PID="${1:-}"

if [[ -n "$WAIT_PID" ]]; then
  echo "[$(date '+%H:%M:%S')] Waiting for PID $WAIT_PID to finish..."
  while kill -0 "$WAIT_PID" 2>/dev/null; do
    sleep 30
  done
  echo "[$(date '+%H:%M:%S')] PID $WAIT_PID finished. Cooling down 15s..."
  sleep 15
fi

echo ""
echo "==========================================="
echo " PetClinic Full Test (full+audit)"
echo " Started: $(date)"
echo "==========================================="

# ---- Stop any conflicting containers ----
echo "[$(date '+%H:%M:%S')] Stopping other AUT containers..."
docker compose -f "$SCRIPT_DIR/docker/timeoff_management_with_coverage_3001.yml" down -v 2>/dev/null || true
docker compose -f "$SCRIPT_DIR/docker/nodebb_with_coverage_4567.yml" down -v 2>/dev/null || true

# ---- Run PetClinic with 3 hours ----
echo "[$(date '+%H:%M:%S')] Starting PetClinic run (180 min, full+audit)..."
TIMEOUT_MIN=180 bash "$SCRIPT_DIR/run_ablation.sh" petclinic full+audit
PETCLINIC_EXIT=$?

echo ""
echo "==========================================="
echo " PetClinic Test Complete: $(date)"
echo " Exit code: $PETCLINIC_EXIT"
echo "==========================================="
