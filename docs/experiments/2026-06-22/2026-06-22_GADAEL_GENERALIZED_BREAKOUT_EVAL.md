# 2026-06-22 Gadael Generalized Breakout Eval

## Goal

Evaluate whether the newer generalized Gadael breakout behavior is actually helping, instead of only "feeling better" from logs.

This check focused on:

1. Whether the current `role-value` path really runs with `LOCAL=1`
2. Whether the generalized `/#/home` breakout fires
3. Whether the run can escape the old admin-only loop and start cross-role movement
4. Whether the result is better than the weak `20260622_1824` baseline and how close it is to the stronger `20260622_2113` run

## Small runner fix made before evaluation

While trying to run the experiment, I found a runner mismatch:

- `run_ablation.sh` verified Gadael with `HEALTH_URL=http://localhost:3201`
- but `run_aiguide_python.sh` was not explicitly receiving that healthcheck URL
- so the reused-AUT path fell back to `AUT_ROOT_URL + login/`
- for current Gadael, `/login/` returns `404`, which caused a false startup failure before the agent really began

Fix applied:

- [run_ablation.sh](/home/maple/AgentOccam/aiguide_standalone/run_ablation.sh)
  - now exports `AUT_ROOT_URL`
  - now exports `AUT_HEALTHCHECK_URL="$HEALTH_URL"`

This is a generic runner fix, not a Gadael-only hardcode.

## Evaluation run

- Run: `aiguide_standalone/results/20260622/gadael/20260622_2224_gadael_role-value`
- Profile: `role-value`
- Timeout: `12 min`
- Max steps: `180`
- Confirmed at runtime:
  - `Family: LOCAL=1`
  - `WorkflowOpportunity: ON=1`
  - `RoleCycle: ON=1`
  - auth bootstrap and domain bootstrap both succeeded

## Coverage comparison

### Same-time comparison

| Run | 180s | 360s | 540s | 720s | Final |
| --- | --- | --- | --- | --- | --- |
| `20260622_1824` | 13.62 branch / 25.02 line | 14.08 / 25.52 | 14.14 / 25.57 | 14.14 / 25.57 | 15.26 / 26.91 |
| `20260622_2113` | 21.12 / 39.47 | 21.64 / 39.93 | 22.17 / 40.49 | 23.37 / 41.67 | 27.38 / 45.71 |
| `20260622_2224` | 21.10 / 39.45 | 21.46 / 39.75 | 22.98 / 41.14 | 23.09 / 41.24 | 23.21 / 41.36 |

## What improved

### 1. The generalized breakout did fire

From [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2224_gadael_role-value/logs/run_python.log):

- Step 7 hit `/#/home`
- then:
  - `Queued 4 /home breakout route(s) for role=admin`
  - `Navigated immediately to http://localhost:3201#/admin/users`

So the new generalized `/home` escape is active and not dead code.

### 2. The run is clearly better than the bad `1824` baseline

The new run is not falling back to the old low-start condition:

- `1824` at 720s: `14.14` branch
- `2224` at 720s: `23.09` branch

That is a large improvement and confirms the current path is using the stronger bootstrap + route breakout behavior.

### 3. Cross-role intent finally showed up in the logs

Near the end of the 12-minute run:

- `RoleCycle` switched to `account`
- reason included:
  - `cross_role_followups:4`
  - `workflow_todos:2`
  - `stall:5`
- Gadael REST browser login for account succeeded

This is important: the agent is no longer purely trapped in an admin-only mental model.

## What is still not good enough

### 1. It is still slightly weaker than `2113`

At 720 seconds:

- `2113`: `23.37` branch
- `2224`: `23.09` branch

Difference is small, but the newer generalized run is not yet strictly better.

### 2. The account switch came too late

The role switch happened at step 25, very close to timeout. The log shows:

- switch to `account` succeeded
- account landing was opened
- but the observed page immediately returned to `/#/home`

So the generalized logic is now finding the right idea, but too late to cash it in.

### 3. Main plateau is still the admin edit/request family

The run spent much of its budget in:

- `/#/admin/user-edit`
- `/#/admin/users/.../calendar`
- `/#/admin/requests`

This means the breakout exists, but route-value conversion is still a bit slow.

## Interpretation

Current conclusion:

1. The generalized breakout strategy is useful.
2. It is not a fake improvement caused only by startup luck.
3. It fixes a real failure mode around repeated `/#/home`.
4. It still needs earlier conversion from "admin workflow produced account follow-ups" into an actual role switch.

So the result is:

- definitely better than the weak branch
- roughly competitive with the stronger recent branch
- not yet the new best Gadael behavior

## Recommended next change

The next likely win is not another Gadael-specific hardcoded route.

It should be a more general rule:

1. if `workflow_todo_ledger` accumulates cross-role follow-ups
2. and current-family gain has flattened
3. and those follow-ups are route-verifiable
4. then promote role switch earlier, before the run burns another few minutes in the same edit/detail family

That keeps the logic generalized while directly targeting what this run still wasted time on.

## Artifacts

- Eval run:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2224_gadael_role-value/logs/coverage_history.json)
  - [coverage.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2224_gadael_role-value/logs/coverage.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2224_gadael_role-value/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2224_gadael_role-value/logs/run_python.log)

- Comparison runs:
  - [20260622_1824 coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_1824_gadael_role-value/logs/coverage_history.json)
  - [20260622_2113 coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2113_gadael_role-value/logs/coverage_history.json)
