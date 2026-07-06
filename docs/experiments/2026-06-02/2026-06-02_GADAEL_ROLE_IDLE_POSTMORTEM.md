# 2026-06-02 Gadael Role/Idle Postmortem

## Run

- AUT: `gadael`
- Profile: `guided-lite`
- Run group: `sample_20260602_035859_gadael_1h_plateau`
- Result dir: `results/20260602/gadael/20260602_0359_gadael`
- Settings of interest:
  - `ENABLE_PLATEAU_WORKFLOW_TARGETS=1`
  - `BDD_WORKFLOW_STRICT_OUTCOME=1`
  - `ROLE_CYCLE_MODE=admin_first`
  - `ROLE_CYCLE_ROLES=account`

## Coverage Curve

| Time | Step | Line | Branch | Notes |
| --- | ---: | ---: | ---: | --- |
| 15 min | 175 | 11.31% | 10.75% | Account phase already active |
| 30 min | 235 | 11.35% | 10.82% | Almost flat after role switch |
| 45 min | 296 | 11.35% | 10.82% | No gain |
| 60 min | 503 | 11.35% | 10.82% | No gain after 30 min |

## What Improved

| Change | Evidence | Result |
| --- | --- | --- |
| Role-aware BFS/workflow routing | Account role no longer consumes admin BFS/BDD navigation candidates | Prevents some wrong-role navigation |
| Plateau workflow target injection | `PlateauWorkflow` injected 5 admin workflow targets before role switch | Helped early exploration avoid immediate false DONE |
| BDD strict outcome guard | `bdd_workflow_planner.strict_outcome=true` | Prevents state-only movement from being counted as useful |

## Main Failure

The run still leaked across roles through idle/history-state interaction.

After switching to account, the BFS and workflow queues were mostly role-aware, but the idle strategy continued to select old `site_map` states from admin routes. The log shows account phase actions such as:

- navigate to `/admin/department-edit/...` for idle interaction
- click admin department/user/invitation controls while `role_cycle.current_role=account`
- later drift to `/login/forgot` and interact with login/reset fields

This makes the run spend most of the second half on wrong-context or low-yield states.

## Why This Matters

Gadael is role-sensitive. A route can be visible in the historical graph but invalid for the current browser session. Treating the site map as globally reusable causes:

- false frontier exhaustion on `/home`
- wrong-role redirects
- repeated interaction with login/reset pages
- repeated clicks on date/time picker controls under `/account/requests/absence-edit`
- no meaningful coverage gain after about 30 minutes

## Diagnosis

This is not primarily a permissions problem. The bootstrap created and verified both privileged and seed account access. The issue is planning and candidate hygiene:

1. Route-level role gates were added to BFS/workflow paths.
2. Idle/shadow/history candidates still bypassed the role gates.
3. Once account role is active, old admin states remain eligible for idle interaction.
4. The agent therefore oscillates among `/home`, `/account/requests/absence-edit`, old admin forms, and login pages.

## Fix Direction

| Fix | Purpose | Status |
| --- | --- | --- |
| Filter idle candidate states by current role | Prevent account phase from consuming admin history states | Done |
| Filter shadow-observed candidates by current role | Prevent shadow force from crossing role boundary | Done |
| Filter batch idle actions after navigation drift | Stop same-batch clicks if current URL becomes role-invalid | Done |
| Mark role-blocked candidate skips in logs | Make future diagnosis obvious | Done |

## Success Criteria For Next Run

For a short validation run, the fix is considered useful if:

- account phase no longer navigates to `/admin/*` through idle strategy;
- login/forgot pages do not dominate the final log;
- line coverage improves by at least `+0.5%` after the role switch, or the run reaches a clearly new account workflow state.

If the run is flat for 15 minutes after the role switch, stop it and write a follow-up analysis instead of spending the full hour.

## Follow-up Validation

See [2026-06-02 Gadael Idle Role Gate Validation](2026-06-02_GADAEL_IDLE_ROLE_GATE_VALIDATION.md).
