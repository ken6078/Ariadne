#!/bin/bash
# =========================================================================
# 6-Hour Full Run: TimeOff (3h) → NodeBB (3h)
# =========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="/tmp/6h_run_$(date '+%Y%m%d_%H%M%S')"
mkdir -p "$LOG_DIR"

echo "==========================================="
echo " 6-Hour Full Run: TimeOff → NodeBB"
echo " Started: $(date)"
echo " Logs:    $LOG_DIR"
echo "==========================================="

# ---- Phase 1: TimeOff (3 hours = 180 min) ----
echo ""
echo "[$(date '+%H:%M:%S')] ===== PHASE 1: TimeOff (180 min) ====="
TIMEOUT_MIN=180 bash "$SCRIPT_DIR/run_ablation.sh" timeoff full+audit \
  2>&1 | tee "$LOG_DIR/timeoff.log"
TIMEOFF_EXIT=$?
echo "[$(date '+%H:%M:%S')] TimeOff finished with exit code: $TIMEOFF_EXIT"

# Save timeoff output before it gets cleared by nodebb run
if [[ -d "$SCRIPT_DIR/output" ]]; then
  cp -r "$SCRIPT_DIR/output" "$LOG_DIR/timeoff_output"
  echo "[$(date '+%H:%M:%S')] Saved timeoff output to $LOG_DIR/timeoff_output"
fi

echo ""
echo "[$(date '+%H:%M:%S')] Cooling down 10s before NodeBB..."
sleep 10

# ---- Phase 2: NodeBB (3 hours = 180 min) ----
echo ""
echo "[$(date '+%H:%M:%S')] ===== PHASE 2: NodeBB (180 min) ====="
TIMEOUT_MIN=180 bash "$SCRIPT_DIR/run_ablation.sh" nodebb full+audit \
  2>&1 | tee "$LOG_DIR/nodebb.log"
NODEBB_EXIT=$?
echo "[$(date '+%H:%M:%S')] NodeBB finished with exit code: $NODEBB_EXIT"

# Save nodebb output
if [[ -d "$SCRIPT_DIR/output" ]]; then
  cp -r "$SCRIPT_DIR/output" "$LOG_DIR/nodebb_output"
  echo "[$(date '+%H:%M:%S')] Saved nodebb output to $LOG_DIR/nodebb_output"
fi

echo ""
echo "==========================================="
echo " 6-Hour Run Complete: $(date)"
echo " TimeOff exit: $TIMEOFF_EXIT"
echo " NodeBB exit:  $NODEBB_EXIT"
echo " All logs:     $LOG_DIR"
echo "==========================================="
