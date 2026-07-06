# 2026-06-10 Gadael / TimeOff Stabilization

## Target

- `gadael`: recover toward roughly `36%` line coverage
- `timeoff`: stabilize around `61-63%` line coverage

## Latest Findings

### Gadael

- Recent `role-value` runs still spend too much time in low-yield admin/invitation families.
- Role switching is happening before enough dwell time accumulates.
- `stuck_virtual_role_window` has often been configured too late to help the plateau window.

### TimeOff

- The main late-run bottleneck is still identity-like form fields such as `#employee`.
- In productive runs, these fields use a real select option like `user_id=1`.
- In weak runs, the agent can still inject free-text values such as `johndoe123`, which are invalid for a native `<select>`.

## Changes Made

### 1. Honest select coercion for native selects

File: `strategies/form_ops.py`

- Added native-select value coercion.
- If a proposed value does not match any real `<select>` option, the agent now falls back to a meaningful live option.
- For identity-like selects (`employee`, `user`, `account`, etc.), numeric option ids are preferred.

Expected effect:

- `timeoff` should stop wasting cycles on invalid free-text values for `#employee`.
- Other AUTs with native select dependencies also become more stable.

### 2. Gadael role-value profile tuning

Files:

- `run_ablation.sh`
- `parallel_env.py`
- `launcher.py`

Applied stronger `gadael + role-value` defaults:

- `ROLE_BLOCKED_FRONTIER_SWITCH_MIN=5`
- `ROLE_CYCLE_MIN_ELAPSED_SECONDS=300`
- `ROLE_CYCLE_MIN_DWELL_STEPS=35`
- `BDD_WORKFLOW_NO_GAIN_COOLDOWN_STEPS=120`
- `WORKFLOW_OPPORTUNITY_NO_GAIN_COOLDOWN_STEPS=120`
- `STUCK_VIRTUAL_ROLE_WINDOW_MIN_ELAPSED_SECONDS=720`
- `STUCK_VIRTUAL_ROLE_WINDOW_MIN_STALL_STEPS=6`
- `STUCK_VIRTUAL_ROLE_WINDOW_BUDGET_SECONDS=180`
- `STUCK_VIRTUAL_ROLE_WINDOW_STOP_ON_NO_GAIN=1`

Expected effect:

- fewer low-value role flips
- earlier stuck-window intervention
- less invitation/admin loop grinding during plateau

## Verification

Ran:

```bash
/home/maple/ana/bin/python -m pytest \
  /home/maple/AgentOccam/aiguide_standalone/tests/test_flexible_form_fill.py \
  /home/maple/AgentOccam/aiguide_standalone/tests/test_parallel_launcher.py -q
```

Result: `28 passed`

## Next Run Recommendation

1. Re-run `timeoff` with the same `role-value` preset and confirm `#employee` resolves to real select ids.
2. Re-run `gadael` with `launcher` or `parallel_launcher.py` using `role-value` and compare:
   - first coverage gain after plateau
   - total role switches
   - whether `stuck_virtual_role_window_executed` becomes `true`
3. If `gadael` still stalls below target, the next layer should be family-level hard cooldown for `/login/forgot` and invitation-edit loops.
