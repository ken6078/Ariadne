# 2026-06-19 Role-Value Launcher and Alias Fix

## Summary

This session fixed two different sources of misleading interpretation in TEMAC candidate runs:

1. `parallel_launcher.py --profile role-value` did not fully apply the comparison preset for non-`run_ablation.sh` AUTs.
2. `results/latest_*` aliases could still point to older runs until the alias refresh helper was invoked again.

The first issue affected the trustworthiness of recent `role-value` runs for generic launcher AUTs such as `realworld`, `parabank`, `agilefant`, and `4gaboards`.
The second issue affected result reading in the IDE because stale `latest_*` symlinks could hide newer corrected runs.

## Root Causes

### 1. Generic launcher preset leakage

For AUTs that go through the generic `parallel_launcher.py` path instead of `run_ablation.sh`, the CLI accepted `--profile role-value`, but:

- comparison preset feature flags were not fully injected into `common_env`
- module-level preset knobs were only partially applied
- the final per-AUT `build_gui_parallel_env()` call still received several old default values

This meant a run could be named `role-value` while still behaving like a weaker default profile.

### 2. Stale `latest_*` aliases

The alias refresh helper already existed in `launcher.py`, but the on-disk `latest_*` links had not been refreshed after the corrected runs.
As a result, `latest_realworld` still pointed at an older `2026-06-18 18:25` run even though the corrected `18:27` run already existed.

## Fixes Applied

### A. Generic role-value preset fix

Updated:

- [parallel_launcher.py](/home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py)

Changes:

- added `_feature_flags_for_profile()` so CLI runs inherit `GUI_PRESETS[profile]`
- added `_apply_cli_profile_modules()` so comparison presets also set module-level knobs consistently
- ensured the adjusted preset values are passed into `build_gui_parallel_env()`
- wrote preset feature flags back into `common_env` so `make_common_env()` defaults do not silently overwrite them

### B. RealWorld startup fix from previous session retained

Updated:

- [realworld_candidate_3203.yml](/home/maple/AgentOccam/aiguide_standalone/docker/temac_candidates/realworld_candidate_3203.yml)

This keeps `realworld` on the corrected frontend/backend port wiring (`3203` / `3217`) and avoids the prior fake-auth/fake-coverage interpretation problem.

### C. Alias refresh executed

Executed the existing helper from:

- [launcher.py](/home/maple/AgentOccam/aiguide_standalone/launcher.py)

Current alias state after refresh:

- `latest_realworld` -> `results/20260618/realworld/20260618_1827_realworld_role-value`
- `latest_parabank` -> `results/20260619/parabank/20260619_2342_parabank_role-value`
- `latest_agilefant` -> `results/20260616/agilefant/20260616_0630_agilefant_role-value_6m_25.6-60.0`
- `latest_4gaboards` -> `results/20260617/4gaboards/20260617_2324_4gaboards_role-value`

## Validation

### 1. Targeted tests

Ran:

```bash
PYTHONPATH=/home/maple/AgentOccam:/home/maple/AgentOccam/aiguide_standalone pytest -q \
  /home/maple/AgentOccam/aiguide_standalone/tests/test_realworld_adapter.py \
  /home/maple/AgentOccam/aiguide_standalone/tests/test_realworld_hidden_form_guard.py \
  /home/maple/AgentOccam/aiguide_standalone/tests/test_auth_bootstrap_scripts.py \
  /home/maple/AgentOccam/aiguide_standalone/tests/test_parallel_launcher_cli_presets.py
```

Result:

- `15 passed`

### 2. RealWorld short launcher validation

Validated corrected `realworld` run:

- [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260618/realworld/20260618_1827_realworld_role-value/logs/agent_status.json)

Confirmed:

- URL reached authenticated app state instead of getting trapped on `/signin`
- `role_cycle.enabled: true`
- `role_cycle.mode: "stall"`
- `role_cycle.value_switching: true`
- `workflow_opportunity.enabled: true`
- `bdd_workflow_planner.enabled: true`

### 3. ParaBank short generic-path validation

Ran a short generic launcher validation:

- run dir: [20260619_2342_parabank_role-value](/home/maple/AgentOccam/aiguide_standalone/results/20260619/parabank/20260619_2342_parabank_role-value)
- env snapshot: [run_python.log](/home/maple/AgentOccam/aiguide_standalone/tmp_run_logs/sequential_20260619_234152_parabank/run_python.log)
- runtime status: [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260619/parabank/20260619_2342_parabank_role-value/logs/agent_status.json)

Confirmed from the env snapshot:

- `ENABLE_AUTH_BOOTSTRAP=1`
- `ENABLE_FRONTIER_PRIORITY_POLICY=1`
- `ENABLE_WORKFLOW_OPPORTUNITY_ACTIONS=1`
- `FRONTIER_PRIORITY_EARLY_SECONDS=1800`
- `FRONTIER_PRIORITY_EARLY_STEPS=240`
- `WORKFLOW_OPPORTUNITY_MIN_STALL_STEPS=1`
- `WORKFLOW_OPPORTUNITY_MIN_ELAPSED_SECONDS=0`

Confirmed from `agent_status.json`:

- `role_cycle.enabled: true`
- `role_cycle.mode: "stall"`
- `configured_roles: ["account", "admin"]`
- `value_switching: true`
- `workflow_opportunity.enabled: true`
- `bdd_workflow_planner.enabled: true`

This shows the generic launcher preset fix is not only working for `realworld`.

## Interpretation

### What is now fixed

- `role-value` runs launched through `parallel_launcher.py` are now materially closer to the GUI preset behavior
- `realworld` no longer suffers from the earlier frontend/backend port mismatch that polluted auth and coverage interpretation
- `latest_realworld` and `latest_parabank` now point to corrected runs

### What is not fixed by this change

- `4gaboards` still appears to have a genuine exploration/workflow plateau problem rather than a fake preset problem
- `agilefant` and `parabank` still need domain-specific exploration improvements around their hot edit/detail families
- some older historical runs named `role-value` remain weak comparison points if they were produced before this launcher fix

## Recommendation

For new comparisons, prefer runs produced after:

- `2026-06-18 18:27` for `realworld`
- `2026-06-19 23:42` for `parabank`

When comparing historical `role-value` results on generic launcher AUTs, treat older runs with caution unless their `run_python.log` env snapshot shows the expected preset signals.
