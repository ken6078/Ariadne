# 2026-06-23 Short Validation of Role-Value Fixes

## Goal

Run short real AUT validations for the three recent changes:

1. `4gaboards` modal/shell conversion guard
2. `timeoff` stronger same-entity edit/detail demotion
3. `gadael` pre-switch frontier preservation

The point was to separate "the code path exists" from "the behavior actually improved".

## Runs

| AUT | Run | Budget | Result |
| --- | --- | --- | --- |
| Timeoff | [20260623_0219_timeoff_role-value_8m_39.1-27.0](/home/maple/AgentOccam/aiguide_standalone/results/20260623/timeoff/20260623_0219_timeoff_role-value_8m_39.1-27.0) | 8 min / 140 steps | 39.1 line / 27.0 branch |
| Gadael | [20260623_0228_gadael_role-value](/home/maple/AgentOccam/aiguide_standalone/results/20260623/gadael/20260623_0228_gadael_role-value) | 10 min / 180 steps | 27.46 line / 15.81 branch |
| 4gaboards | [20260623_0238_4gaboards_role-value_8m_14.1-5.2](/home/maple/AgentOccam/aiguide_standalone/results/20260623/4gaboards/20260623_0238_4gaboards_role-value_8m_14.1-5.2) | 8 min / 140 steps | 14.11 line / 5.16 branch |

## What actually worked

### 1. Gadael frontier preservation is real

This was the clearest success.

From [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260623/gadael/20260623_0228_gadael_role-value/logs/run_python.log):

- `WorkflowReflection` produced `cross_role=2`
- `RoleBlocked` recorded `workflow_reflection: 2 pending URL(s) blocked under role=admin`
- `RoleCycle` then used `cross-role backlog override`
- switch reason included `role_blocked_frontier:2`

So the new preservation path is not dead code. It materially influenced the switch decision.

### 2. 4gaboards shell guard also fired for real

From [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260623/4gaboards/20260623_0238_4gaboards_role-value_8m_14.1-5.2/logs/run_python.log):

- `WorkflowOpportunity` ended with `Cooldown 5 key(s) until_step=93 reason=shell_no_gain_after_4_steps`

So the new shell/modal no-gain cooldown is active in a real run.

### 3. Timeoff demotion pressure is stronger than before

From [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260623/timeoff/20260623_0219_timeoff_role-value_8m_39.1-27.0/logs/run_python.log):

- repeated `WorkflowDemote` on `/users`
- repeated `WorkflowDemote` on `/users/add`
- repeated `WorkflowDemote` on `/calendar/teamview`
- late-run `WorkflowDemote` on `/users/edit/1`

So the engine is now willing to push back much harder on low-yield workflow families.

## What did not improve enough

### 1. Timeoff still burns budget inside same-user chains

The new behavior demoted `/users/edit/1`, but the run still immediately flowed into:

- `/users/edit/1/`
- then `/users/edit/1/schedule/`

That means the stronger demotion exists, but it is still too page-local.

The remaining issue is that the planner can treat a sibling route like `/schedule/` as a fresh detail opportunity even after the parent edit page is already known to be low-yield.

### 2. Gadael switched earlier, but still too late to cash in

The role switch now happened because of preserved cross-role frontier, which is good.

But the switch still landed very late:

- switch triggered around step `20`
- only `1` account TODO was completed before timeout

So the improvement is meaningful, but not enough by itself to recover strong coverage.

### 3. 4gaboards is currently blocked by auth correctness, not shell weighting

This was the most important finding.

The run claimed success:

- `Login succeeded`
- `4gaboards browser session authenticated before seed exploration`

But the resulting page was:

- `http://localhost:3200/public/dashboard`

and the page repeatedly logged runtime auth failures:

- `401 (Unauthorized)`
- later `409 (Conflict)`

with:

- zero graph elements
- zero structured observer elements
- repeated `BlankRender`

So the new shell guard did fire, but it was acting after a false-positive auth success. The real blocker is earlier.

## Interpretation

## Useful now

- `Gadael` pre-switch frontier preservation: yes
- `4gaboards` shell no-gain cooldown: yes
- `Timeoff` stronger workflow demotion: partially

## Still missing

- chain-level suppression for same-entity sibling pages
- earlier conversion of preserved cross-role work into actual post-switch frontier execution
- auth verification that distinguishes "public landing page" from "authenticated working session"

## Better generalized fixes

### 1. Entity-chain cooling should happen before candidate promotion

Current problem:

- a low-yield parent page can be demoted
- but a sibling route for the same entity can still be reintroduced as a "new detail opportunity"

General fix:

1. compute a normalized entity-chain key for edit/detail siblings
2. maintain chain-level yield stats and cooldown
3. reject or sharply down-rank new `open_detail` / `bdd_open_detail` candidates inside that cooled chain
4. only reopen the chain after real gain or clear route novelty

This is more general than hardcoding Timeoff URLs.

### 2. Preserved cross-role frontier should become immediate post-switch work

Current problem:

- Gadael now preserves blocked cross-role frontier
- but after switching, the agent still loses time on landing normalization and dwell protection

General fix:

1. when a role switch is justified by preserved blocked frontier
2. inject those preserved targets as first-class post-switch frontier
3. allow verified preserved targets to bypass ordinary dwell hesitation for the first one or two steps

That stays generic and should help any multi-role AUT.

### 3. Auth success must require protected-resource evidence

Current problem:

- 4gaboards login was marked successful by landing on `/public/dashboard`
- but the page immediately emitted protected-resource failures

General fix:

1. do not accept "auth success" from a route that is obviously public
2. if the post-login landing has repeated auth-related runtime failures or blank authenticated widgets
3. downgrade that session to `auth_unverified`
4. retry deterministic auth bootstrap or probe a protected route/API before normal exploration continues

This is a much better generalization than adding more 4ga-specific route patches.

## Recommended next order

1. Fix generalized auth verification first, because it is gating `4gaboards`.
2. Add entity-chain candidate suppression, because `timeoff` is still reopening same-user sibling routes.
3. Tighten post-switch preserved-frontier execution, because `gadael` is now finding the right switch reason but still monetizing it too slowly.

## Artifacts

- Timeoff:
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260623/timeoff/20260623_0219_timeoff_role-value_8m_39.1-27.0/logs/run_python.log)
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260623/timeoff/20260623_0219_timeoff_role-value_8m_39.1-27.0/logs/coverage_history.json)

- Gadael:
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260623/gadael/20260623_0228_gadael_role-value/logs/run_python.log)
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260623/gadael/20260623_0228_gadael_role-value/logs/coverage_history.json)

- 4gaboards:
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260623/4gaboards/20260623_0238_4gaboards_role-value_8m_14.1-5.2/logs/run_python.log)
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260623/4gaboards/20260623_0238_4gaboards_role-value_8m_14.1-5.2/logs/coverage_history.json)
