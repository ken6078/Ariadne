# 2026-06-29 Role-Value Preset UI Simplification

## Goal

Make the launcher match the current single-AUT validation workflow more closely:

- `role-value` should apply the current experiment setup directly.
- The preset bar should be reduced to five key ablation buttons.
- Older preset clutter should be removed from the main launcher surfaces.

## Changes

Updated preset presentation in both launcher UIs to keep only these five buttons:

1. `dom-baseline`
2. `guided-lite`
3. `logic-template`
4. `reflective-workflow`
5. `role-value`

Updated the parallel launcher so these key ablation buttons now apply the current GUI run setup:

- `rule_min=20`
- `planning_min=20`
- `deep_min=0`
- `max_steps=99997`
- `refresh_sec=5`
- `slow_mo=0`
- `launch_mode=sequential`
- `llm_model=gpt-4o`
- `stop_existing=true`

This means clicking `role-value` now restores the current comparison-ready run shape instead of only flipping feature flags.

## Verification

Validated with:

```bash
PYTHONPATH=/home/maple/AgentOccam /home/maple/AgentOccam/.venv/bin/python -m pytest \
  aiguide_standalone/tests/test_parallel_launcher.py \
  aiguide_standalone/tests/test_parallel_launcher_cli_presets.py
```
