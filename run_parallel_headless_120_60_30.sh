#!/bin/bash
# ============================================================================
# Headless parallel runner with explicit 120/60/30 stage budgets
#
# Stages:
#   - Rule exploration:      120 min
#   - Planning task stage:    60 min
#   - Deep audit:             30 min
#
# Total timeout: 210 min
#
# Usage:
#   bash run_parallel_headless_120_60_30.sh
#   bash run_parallel_headless_120_60_30.sh timeoff nodebb
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

AUTS=("$@")
if [[ "${#AUTS[@]}" -eq 0 ]]; then
  AUTS=(timeoff nodebb petclinic keystonejs faveo mern phpmyadmin)
fi

export TIMEOUT_MIN=210
export PRE_DEEP_LOGIC_SECONDS=3600
export DEEP_AUDIT_SECONDS=1800
export ENABLE_PRE_DEEP_LOGIC=1
export ENABLE_DEEP_AUDIT=1
export HEADED_MODE=0
export PLAYWRIGHT_HEADLESS=1
export PLAYWRIGHT_SLOW_MO=0
export MAX_STEPS="${MAX_STEPS:-3000}"

echo "======================================================"
echo " Headless 120/60/30 Parallel Run"
echo " AUTs: ${AUTS[*]}"
echo " Rule/Planning/Deep: 120m / 60m / 30m"
echo "======================================================"

exec bash "${SCRIPT_DIR}/run_parallel_auts.sh" full+audit "${AUTS[@]}"
