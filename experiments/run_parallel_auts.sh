#!/bin/bash
# ============================================================================
# run_parallel_auts.sh — Run multiple DIFFERENT AUTs in parallel safely
#
# Usage:
#   bash run_parallel_auts.sh <profile> <aut1> <aut2> [aut3 ...]
#
# Example:
#   bash run_parallel_auts.sh full timeoff nodebb
#   TIMEOUT_MIN=90 bash run_parallel_auts.sh full+audit nodebb petclinic
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROFILE="${1:-}"
shift || true
AUTS=("$@")

if [[ -z "${PROFILE}" || "${#AUTS[@]}" -eq 0 ]]; then
  echo "Usage: bash run_parallel_auts.sh <profile> <aut1> <aut2> [aut3 ...]"
  echo "Example: bash run_parallel_auts.sh full timeoff nodebb"
  exit 1
fi

declare -A _seen=()
for aut in "${AUTS[@]}"; do
  if [[ -n "${_seen[$aut]:-}" ]]; then
    echo "ERROR: duplicate AUT '${aut}' is not supported in parallel mode"
    exit 1
  fi
  _seen[$aut]=1
done

RUN_GROUP_ID="${RUN_GROUP_ID:-parallel_$(date +%Y%m%d_%H%M%S)}"
RUN_LOG_DIR="${SCRIPT_DIR}/parallel_runs/${RUN_GROUP_ID}"
mkdir -p "${RUN_LOG_DIR}"

echo "======================================================"
echo " Parallel AUT Run"
echo " Group ID: ${RUN_GROUP_ID}"
echo " Profile:  ${PROFILE}"
echo " AUTs:     ${AUTS[*]}"
echo " Logs:     ${RUN_LOG_DIR}"
echo "======================================================"

declare -A PIDS=()
declare -A LOGS=()
declare -A EXIT_CODES=()

for aut in "${AUTS[@]}"; do
  run_tag="${RUN_GROUP_ID}_${aut}"
  aut_log="${RUN_LOG_DIR}/${aut}.log"
  LOGS["$aut"]="${aut_log}"

  echo "[$(date '+%H:%M:%S')] Launching ${aut} -> ${aut_log}"
  (
    export PARALLEL_SAFE=1
    export RUN_TAG="${run_tag}"
    export RESULTS_ALIAS_SCOPE="${RESULTS_ALIAS_SCOPE:-aut}"
    export OUTPUT_DIR="${SCRIPT_DIR}/output_runs/${run_tag}"
    if [[ -n "${COVERAGE_BASELINE_RUN_GROUP:-}" ]]; then
      export COVERAGE_BASELINE_PATH="${SCRIPT_DIR}/output_runs/${COVERAGE_BASELINE_RUN_GROUP}_${aut}/coverage.json"
    else
      unset COVERAGE_BASELINE_PATH
    fi
    bash "${SCRIPT_DIR}/run_ablation.sh" "${aut}" "${PROFILE}"
  ) > "${aut_log}" 2>&1 &
  PIDS["$aut"]=$!
done

overall=0
for aut in "${AUTS[@]}"; do
  pid="${PIDS[$aut]}"
  if wait "${pid}"; then
    EXIT_CODES["$aut"]=0
  else
    EXIT_CODES["$aut"]=$?
    overall=1
  fi
done

echo
echo "================ Parallel Summary ================"
for aut in "${AUTS[@]}"; do
  echo "${aut}: exit=${EXIT_CODES[$aut]} log=${LOGS[$aut]}"
done
echo "=================================================="

exit "${overall}"
