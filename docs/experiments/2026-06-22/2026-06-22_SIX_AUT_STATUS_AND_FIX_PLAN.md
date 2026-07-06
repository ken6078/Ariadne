# 2026-06-22 Six AUT Status And Fix Plan

## Scope

This note tries to confirm the newest status of the six benchmark AUTs discussed most often in the recent comparison set:

1. Timeoff
2. 4gaboards
3. Realworld
4. Gadael
5. Parabank
6. Agilefant

Because older result folders were cleaned earlier, only four of these currently have inspectable newest artifacts on disk.

## Artifact availability

### Confirmed newest artifacts present

- Timeoff:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/timeoff/20260622_1724_timeoff_role-value/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/timeoff/20260622_1724_timeoff_role-value/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260622/timeoff/20260622_1724_timeoff_role-value/logs/run_python.log)
- 4gaboards:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/4gaboards/20260622_0617_4gaboards_role-value/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/4gaboards/20260622_0617_4gaboards_role-value/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260622/4gaboards/20260622_0617_4gaboards_role-value/logs/run_python.log)
- Realworld:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/realworld/20260622_0718_realworld_role-value_46m_85.3-73.0/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/realworld/20260622_0718_realworld_role-value_46m_85.3-73.0/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260622/realworld/20260622_0718_realworld_role-value_46m_85.3-73.0/logs/run_python.log)
- Gadael:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2244_gadael_role-value/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2244_gadael_role-value/logs/agent_status.json)

### Not currently confirmable from on-disk latest artifacts

- Parabank
- Agilefant

Reason:

- `aiguide_standalone/results/latest_parabank`
- `aiguide_standalone/results/latest_agilefant`

still point to older relative paths, but those target folders are no longer present after result cleanup. So the current workspace cannot honestly verify their newest runs today, on June 22, 2026.

That is itself a tooling issue: `latest_*` links are now stale after retention cleanup.

## Snapshot summary

| AUT | Artifact Date | Start line/branch | Final line/branch | Last observed family | Main status |
| --- | --- | --- | --- | --- | --- |
| Timeoff | 2026-06-22 | 22.91 / 13.80 | 58.75 / 44.50 | `/users/edit/:id` | strong mid-run coverage, late edit/detail sink |
| 4gaboards | 2026-06-22 | 25.00 / 15.90 | 34.10 / 26.86 | `/projects/:id` | reaches app, but frontier collapses into project shell/settings loop |
| Realworld | 2026-06-22 | 81.93 / 69.52 | 85.26 / 73.03 | `/bankaccounts` | healthy overall, but late repetition still wastes budget |
| Gadael | 2026-06-22 | 21.89 / 11.36 | 27.72 / 16.00 | `/account/requests` | generalized breakout helps, but run branch still unstable |
| Parabank | unavailable | unknown | unknown | unknown | latest artifact missing |
| Agilefant | unavailable | unknown | unknown | unknown | latest artifact missing |

## AUT-by-AUT analysis

## 1. Timeoff

Artifacts:

- [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/timeoff/20260622_1724_timeoff_role-value/logs/coverage_history.json)
- [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/timeoff/20260622_1724_timeoff_role-value/logs/agent_status.json)
- [feature_coverage_matrix.md](/home/maple/AgentOccam/aiguide_standalone/results/20260622/timeoff/20260622_1724_timeoff_role-value/logs/feature_coverage_matrix.md)

Observed:

- auth is working:
  - `Vault admin login succeeded`
  - authenticated landing reopened to `/calendar`
- final coverage is decent:
  - `58.75` line
  - `44.50` branch
- the last hour still ends inside `/users/edit/1/`
- `family_local_reason` is `disabled`
- log tail shows repeated cooling on:
  - `/audit/email`
  - `/users/edit/1`
  - nearby edit/detail subroutes like `/users/edit/1/schedule/` and `/users/edit/1/absences/`

Interpretation:

- Timeoff is not failing because of login.
- It is failing because workflow cycling keeps rediscovering a valid but low-yield user-management cluster.
- The BDD planner still keeps generating locally plausible edit/detail follow-ups, so the run remains busy instead of obviously stuck.

Suggested fixes:

1. Strengthen low-yield demotion for repeated edit/detail chains that stay inside the same entity:
   - `/users/edit/:id`
   - `/users/edit/:id/schedule`
   - `/users/edit/:id/absences`
2. Penalize “detail re-entry after soft success” more aggressively when:
   - branch gain is near zero
   - state gain is local-only
   - the same entity id keeps recurring
3. Make `workflow_cycle` prefer sibling breadth over same-entity detail when a family already produced multiple validation-only outcomes.
4. Investigate why `family_local_reason` ended as `disabled` in this run even though the run name is `role-value`.

Priority:

- high, because Timeoff is already coverage-productive and the remaining waste looks very fixable.

## 2. 4gaboards

Artifacts:

- [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/4gaboards/20260622_0617_4gaboards_role-value/logs/coverage_history.json)
- [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/4gaboards/20260622_0617_4gaboards_role-value/logs/agent_status.json)
- [feature_coverage_matrix.md](/home/maple/AgentOccam/aiguide_standalone/results/20260622/4gaboards/20260622_0617_4gaboards_role-value/logs/feature_coverage_matrix.md)

Observed:

- auth is working:
  - `4gaboards browser session authenticated before seed exploration`
- coverage rises from `25.00 / 15.90` to `34.10 / 26.86`
- only `12` pages and `12` unique URLs were observed by the end
- final family:
  - `/projects/:id`
- loop risk:
  - `high`
- frontier count:
  - `0`
- workflow todo ledger:
  - empty
- logs show repeated recycling across:
  - `/projects/:id`
  - `/projects/:id/settings`
  - `/settings/profile`
  - `/settings/account`
  - `/settings/authentication`
- plans heavily favor repeated `bdd_commit` actions like:
  - `Add Project`
  - `Add Board`

Interpretation:

- 4ga is not mainly blocked by login anymore.
- The agent can enter the app and trigger some useful commits.
- The main problem is conversion: modal/create surfaces are recognized, but successful or partially successful interactions are not turning into durable frontier.
- After that, the run collapses into project-shell and settings-shell replay.

Suggested fixes:

1. Tighten workflow-opportunity outcome guards for modal-heavy shells:
   - do not keep treating the same visible `Add Project` / `Add Board` buttons as fresh opportunity unless modal state changed
2. After a create/commit click on `/projects/:id` or `/`, require one of these before re-scoring the same control highly:
   - URL change
   - modal open/close state change
   - DOM subtree hash change near the control
   - coverage gain above a minimum threshold
3. When `frontier_count=0` and loop risk is high, rebuild frontier from structured observer groups instead of replaying the same shell buttons.
4. Add entity-shell drag when the same project id remains current across repeated no-frontier cycles.

Priority:

- highest, because 4ga still underperforms relative to its expected normal range and wastes almost the entire late budget in shell repetition.

## 3. Realworld

Artifacts:

- [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/realworld/20260622_0718_realworld_role-value_46m_85.3-73.0/logs/coverage_history.json)
- [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/realworld/20260622_0718_realworld_role-value_46m_85.3-73.0/logs/agent_status.json)
- [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260622/realworld/20260622_0718_realworld_role-value_46m_85.3-73.0/logs/run_python.log)

Observed:

- auth is working:
  - RealWorld account created
  - RealWorld login verified
- final coverage is strong and comparable:
  - `85.26` line
  - `73.03` branch
- late run still shows high repetition:
  - repeated `P50-Similarity`
  - late demotions on `/contacts` and `/bankaccounts`
- `loop_risk` ends `high`
- `frontier_count` ends `0`
- repeated LLM failures appear:
  - `429 insufficient_quota`

Interpretation:

- Realworld is the healthiest AUT in the current set.
- It is still a useful warning sign because it shows the generalized repetition pattern without collapsing total coverage.
- The biggest remaining waste is late-budget churn after most high-value coverage has already been harvested.

Suggested fixes:

1. Keep the new repeat-sensitive demotion logic, but be careful not to over-penalize useful create/detail paths too early here.
2. Improve deterministic rescue when quota is exhausted:
   - use structured observer grouping
   - use previously successful create/list alternation
   - avoid depending on LLM rescue for late-run path selection
3. Add “already saturated family” downweighting once a family has produced many zero-gain revisits after a recent positive burst.

Priority:

- medium, because Realworld is already strong; this is optimization rather than emergency repair.

## 4. Gadael

Artifacts:

- [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2244_gadael_role-value/logs/coverage_history.json)
- [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2244_gadael_role-value/logs/agent_status.json)
- related stronger eval note:
  - [2026-06-22_GADAEL_GENERALIZED_BREAKOUT_EVAL.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-22/2026-06-22_GADAEL_GENERALIZED_BREAKOUT_EVAL.md)

Observed:

- the newest on-disk run ends at:
  - `27.72` line
  - `16.00` branch
- current family at snapshot time:
  - `/account/requests`
- this branch is much weaker than the stronger `20260622_2113` and `20260622_2224` runs
- browser runtime still contains:
  - admin-side `401` requests
  - admin calendar `500` xhr failures
- the BDD planner now clearly sees cross-family opportunities from `/account/requests`
- useful outcomes continue after the role switch, so the generalized breakout is not dead

Interpretation:

- The generalized breakout and earlier role-switch work are useful.
- But Gadael still has run-branch instability:
  - some runs become strong and cross-role productive
  - some runs still enter a weaker path with much lower branch growth
- So the remaining bottleneck is earlier than the current role-switch fix.

Suggested fixes:

1. Keep the generalized earlier role switch.
2. Improve pre-switch frontier formation:
   - when admin pages discover account-follow-up surfaces, preserve them as durable frontier instead of letting later local admin churn crowd them out
3. Add stronger penalty for repeated admin edit/request loop before the backlog disappears.
4. Inspect whether cross-role auth/session material is being partially invalidated after switch, because the runtime still records admin `401` fetches after account movement.

Priority:

- high, because Gadael still has high variance and weak branches remain far below target.

## 5. Parabank

Observed:

- current workspace cannot verify a newest run on June 22, 2026
- `latest_parabank` points to a removed result path

Interpretation:

- no honest current diagnosis is possible from artifacts alone

Suggested fixes:

1. repair `latest_parabank` generation after cleanup
2. rerun Parabank under the current `role-value` configuration
3. only after that, compare:
   - auth correctness
   - repeated `requestloan` / `openaccount` family drag
   - deterministic rescue behavior under quota exhaustion

Priority:

- blocking data issue first, then strategy work

## 6. Agilefant

Observed:

- current workspace cannot verify a newest run on June 22, 2026
- `latest_agilefant` also points to a removed result path

Interpretation:

- no honest current diagnosis is possible from artifacts alone

Suggested fixes:

1. repair `latest_agilefant` generation after cleanup
2. rerun Agilefant with the same current launcher/preset path
3. then specifically inspect whether old edit-family sinks still dominate:
   - `editUser`
   - `editProject`
   - `editIteration`

Priority:

- blocking data issue first, then strategy work

## Cross-AUT patterns

Across the four confirmable newest runs, three generalized issues stand out.

### 1. Repeat-sensitive detail shells still absorb too much budget

Seen in:

- Timeoff: `/users/edit/:id`
- 4gaboards: `/projects/:id`
- Gadael: admin edit/request families
- Realworld: `/bankaccounts` and neighboring create/detail loops

Recommendation:

- continue strengthening family-local drag and workflow-page demotion for edit/detail/entity shells
- especially after small or zero-gain repeated returns to the same entity

### 2. Workflow detection is often better than workflow conversion

Seen in:

- 4gaboards most clearly
- Gadael partially
- Timeoff late in run

Recommendation:

- require stronger evidence that a workflow action actually changed local state before letting the same opportunity keep high score
- rebuild frontier from structured observer when todo/frontier stays empty after repeated commit attempts

### 3. Quota-free deterministic rescue still matters

Seen in:

- Realworld clearly
- Timeoff and earlier runs elsewhere also showed `llm_rescue_rate_limit`

Recommendation:

- make deterministic rescue path good enough that `429` does not collapse recovery quality

## Immediate fix order

If only a few things should be done next, the highest-value order is:

1. repair stale `latest_*` link generation after retention cleanup
2. improve 4gaboards modal/shell conversion logic
3. strengthen Timeoff same-entity edit/detail demotion
4. improve Gadael pre-switch frontier preservation
5. harden deterministic non-LLM rescue so `429` is less damaging
6. rerun Parabank and Agilefant before making any new claims about them

## Bottom line

As of June 22, 2026:

- Realworld is healthy but still has late-run waste.
- Timeoff is decent but spends too much late budget in user edit/detail replay.
- 4gaboards is the clearest current strategy problem: it reaches the app but cannot convert modal/shell interactions into durable frontier.
- Gadael is improved, but still has unstable weak branches.
- Parabank and Agilefant cannot be honestly assessed until their `latest_*` artifact pointers are repaired and new runs are regenerated.
