#!/bin/bash
# Full-on ablation run: all switches ON + LLM enabled, 2 hours, TimeOff
export TIMEOUT_MIN=120
export MAX_STEPS=1000

# All ablation switches ON (these are already defaults, but explicit)
export ENABLE_ISP=1
export ENABLE_GRAPH_MEMORY=1
export ENABLE_ERROR_CORRECTION=1
export ENABLE_COVERAGE_STALL=1
export ENABLE_INPUT_AWARENESS=1
export ENABLE_MULTI_SECTION=1
export ENABLE_CONTROL_TESTING=1
export ENABLE_PLANTREE=1
export CAUSAL_RECOVERY_MODE=1

# LLM ON
export LLM_CLASSIFY=1
export LLM_FILL=1
export LLM_PROVIDER=openai
export LLM_MODEL=gpt-4o-mini
export OPENAI_API_KEY="***REMOVED-OPENAI-KEY-1***"

# P-Diag features ON
export ENABLE_LLM_DIAGNOSTIC=1
export ENABLE_SCOPED_DIFF=1
export ENABLE_ERROR_SCAN=1

# 3-State Machine (reactive RULE → LLM_DIAGNOSIS → ABANDON)
export TWO_PHASE=1
export EARLY_TERMINATION_STALL_STEPS=50

# Knowledge Persistence (Layer 5) — reuse prior knowledge across runs
export ENABLE_KNOWLEDGE_PERSISTENCE=1

# InteractionTree + CoT Mutations + Delete Commander (4-Part Feature)
export ENABLE_INTERACTION_TREE=1
export ENABLE_COT_MUTATIONS=1
export ENABLE_DELETE_COMMANDER=1

exec bash "$(dirname "$0")/run_aiguide_python.sh"
