#!/bin/bash
# One-key launch for the online-attention-broad variant (form-focus off).
# Sources key.sh so the LLM key is live (avoids the 401 contamination), then runs
# via parallel_launcher. Usage:  ./run_broad.sh [aut ...]   (default: parabank)
set -e
cd "$(dirname "$0")"

# Live API key (model-specific key survives; see parallel_env _env_or_value fix)
[ -f /home/maple/AgentOccam/key.sh ] && source /home/maple/AgentOccam/key.sh

AUTS="${*:-parabank}"
echo "launching online-attention-broad for: $AUTS  (60-min budget)"

exec python3 parallel_launcher.py \
    --launch-mode sequential \
    --profile online-attention-broad \
    --rule-min 60 --planning-min 0 --deep-min 0 \
    $AUTS
