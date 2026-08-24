#!/bin/bash
# Quick coverage + progress snapshot for the current run
# Usage: bash monitor.sh [results_dir]
set -euo pipefail

RESULTS_DIR="${1:-$(ls -td results/2026_04_02_* 2>/dev/null | head -1)}"
if [ -z "$RESULTS_DIR" ]; then echo "No results dir found"; exit 1; fi

echo "=== Monitor: $RESULTS_DIR ==="
echo "Time: $(date '+%H:%M:%S')"

# Steps count
STEPS=$(ls "$RESULTS_DIR/screenshot/" 2>/dev/null | grep -c 'step_' || echo 0)
echo "Steps: $STEPS"

# Coverage from Istanbul endpoint (if container running)
for PORT in 3001 4567; do
  COV=$(curl -sf "http://localhost:$PORT/coverage/object" 2>/dev/null | head -c 100 || true)
  if [ -n "$COV" ]; then
    echo "--- Coverage from :$PORT ---"
    python3 -c "
import json, sys
try:
    data = json.load(sys.stdin)
    total_s, covered_s = 0, 0
    total_b, covered_b = 0, 0
    for f, info in data.items():
        for sid, cnt in info.get('s', {}).items():
            total_s += 1
            if cnt > 0: covered_s += 1
        for bid, cnt in info.get('b', {}).items():
            for v in cnt:
                total_b += 1
                if v > 0: covered_b += 1
    line_pct = covered_s / total_s * 100 if total_s else 0
    branch_pct = covered_b / total_b * 100 if total_b else 0
    print(f'  Line:   {covered_s}/{total_s} = {line_pct:.2f}%')
    print(f'  Branch: {covered_b}/{total_b} = {branch_pct:.2f}%')
except Exception as e:
    print(f'  Parse error: {e}')
" < <(curl -sf "http://localhost:$PORT/coverage/object" 2>/dev/null)
  fi
done

# WebGraph states
LATEST_WG=$(ls -t "$RESULTS_DIR/webgraph/webgraph_step_"*.json 2>/dev/null | head -1)
if [ -n "$LATEST_WG" ]; then
  STATES=$(python3 -c "import json; d=json.load(open('$LATEST_WG')); print(len(d.get('states',{})))" 2>/dev/null || echo "?")
  echo "WebGraph states: $STATES"
fi

echo "==========================="
