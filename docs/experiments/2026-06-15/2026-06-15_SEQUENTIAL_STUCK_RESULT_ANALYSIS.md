# 2026-06-15 Sequential Stuck Result Analysis

## Context

This note summarizes the latest sequential launcher sanity run and explains why
some AUTs still "get stuck" even though coverage collection is now generally
working.

Primary evidence:

- `parallel_runs/sequential_20260615_145654/summary.json`
- latest `run_python.log` files under `results/20260615/*`
- current DONE / rescue logic in `main.py` and `strategies/exploration.py`


## Latest sequential snapshot

Run group:

- `parallel_runs/sequential_20260615_145654`

High-level snapshot:

| AUT | Step | Elapsed | Line | Branch | Stage | Termination | Notes |
| --- | ---: | --- | ---: | ---: | --- | --- | --- |
| 4gaboards | 2 | 0h00m02s | 9.41% | 8.45% | Idle Strategy | `exploration_complete` | exits almost immediately |
| realworld | 17 | 0h02m40s | 74.93% | 62.15% | Idle Strategy | `exploration_complete` | healthy baseline run |
| gadael | 18 | 0h07m41s | 39.08% | 21.37% | Form Fill | `shutdown_requested` | progressed into admin pages |
| parabank | 62 | 0h07m52s | 9.31% | 54.37% | Form Fill | `shutdown_requested` | alive but plateaued |
| agilefant | 120 | 0h06m02s | 14.32% | 56.04% | Workflow Opportunity | `max_steps_exhausted` | repeated workflow cycling |


## Main finding

This is not one generic "stuck" problem.

There are at least two distinct failure modes:

1. **premature DONE / false completion**
2. **surviving but looping in workflow opportunities**

That distinction matters because the fixes should be different.


## 2026-06-15 Follow-up Update

Additional investigation on the latest 4gaboards runs showed that the graph was
not merely "missing selectors". Two separate issues were present:

1. revisiting the same `ui_hash` could overwrite previously registered graph
   elements
2. current 4gaboards candidate runs are often landing on a **blank frontend
   shell** with zero actionable DOM

### What was fixed in code

- `main.py`
  - `_update_site_map(...)` now preserves existing `StateNode` metadata when
    the same `ui_hash` is revisited, instead of overwriting graph-enriched
    fields like `elements`
  - added blank-frontend detection that records repeated authenticated
    same-origin pages exposing:
    - zero graph elements
    - zero structured-observer elements
    - SPA shell markers such as `#root` / `#app`
  - if that signal repeats across multiple URLs, the run now terminates with
    `blank_frontend_no_actionables` instead of misleading
    `exploration_complete`

- `strategies/exploration.py`
  - `_register_page_elements(...)` already includes live-DOM fallback so normal
    SPAs can still populate the graph even when `STRUCTURED=OFF`

### Validation

Short sequential validation:

- result dir:
  - `results/20260615/4gaboards/20260615_1708_4gaboards_role-value_0m_9.4-8.4`
- launcher status:
  - termination shown as `blank_frontend...`
- `agent_status.json`:
  - `termination_reason = "blank_frontend_no_actionables"`
  - `termination_detail = "count=3 urls=2 reason=step_2_zero_actionables"`
- `run_python.log` now shows:
  - authenticated bootstrap succeeded
  - repeated `BlankRender` diagnostics
  - early stop due repeated zero-actionable blank frontend

This means the current 4gaboards issue is now reported honestly:

- not a selector-grounding bug alone
- not a normal exploration-complete outcome
- most likely a frontend render / asset / runtime problem in the candidate AUT


## AUT-by-AUT reading

### 4gaboards

This is the clearest broken case right now.

Observed behavior:

- only `2` steps
- only `2` pages / `2` raw states
- current page still under `/projects/:id`
- `structured_observer.element_count = 0`
- `graph_plan_context.pending_plan_count = 1`
- termination is still `exploration_complete`

The latest log shows:

- `BFS: All reachable links have been visited — exploration complete`
- `LLM returned no result — accepting DONE`
- run exits at step `2`

So the current issue is **not coverage collection failure**. Coverage is being
collected. The issue is that the agent is too willing to believe it is done.

### realworld

This one looks basically healthy.

- `74.93 / 62.15` is a reasonable short-run sanity result
- it does revisit `/signin` late in the run
- but the sign-in loop happens after already getting substantial coverage

So realworld is not the urgent blocker for this round.

### gadael

This run is not showing the same symptom as 4gaboards.

- it reached multiple admin pages
- it ended because the launcher stopped the AUT, not because the agent claimed
  `DONE` at step 2

There is still auth/bootstrap noise, but this is a different class of problem.

### parabank

This is a "live but plateaued" case.

- 62 steps means the run did not die immediately
- branch coverage moves, but line coverage stays low
- plan tree shows repeated form/workflow style behavior

This is not solved by tightening the DONE gate alone.

### agilefant

This is the strongest example of workflow cycling.

The plan tree repeatedly alternates between:

- `frontier_priority_explore`
- `workflow_opportunity_action`

and the workflow opportunity motivation keeps coming back as:

- `open_create: create/add/request affordance`
- `bdd_logic_frontier: Generic lifecycle template found an unfinished create/edit frontier`

So the run is staying alive, but the same generic workflow heuristics keep
re-arming themselves without enough outcome-based penalty.


## Why previous fixes did not fully solve this

### 1. Current false-DONE recovery is aimed at the wrong shape

`main.py` already has `_should_reject_early_exploration_done(...)`, but the
current policy mainly catches:

- early elapsed time
- low coverage
- **graph already rich enough** (`states >= 10` or `pages >= 12`)

That means it helps with:

- "I explored a lot, coverage is still low, do not quit yet"

But it does **not** help with:

- "I explored almost nothing, but I still said DONE"

Latest 4gaboards is exactly that second shape:

- `pages=2`
- `states=2`
- `step=2`

So the guard never even fires.

### 2. LLM empty-result handling is still too optimistic

In the LLM exploration rescue path, an empty LLM result can still end with:

- `LLM returned no result — accepting DONE`

That is acceptable when the run has already built a meaningful graph.
It is not acceptable when the run is still tiny and obviously under-explored.

### 3. Workflow opportunity actions do not share enough outcome penalties

The current workflow-opportunity path has:

- target cooldown
- BDD cooldown
- pending action bookkeeping

But it still lacks a strong shared penalty model tied to:

- no URL transition
- no state transition
- no coverage delta
- repeated re-entry into the same workflow family

So `workflow_opportunity_action` can keep coming back even after it has already
proven low-yield.


## Proposed repair plan

### Repair A: tiny-graph false-DONE gate

Do not add a third independent recovery subsystem.
Instead, widen the existing early-DONE rejection logic so it also catches
**tiny-graph premature completion**.

New rejection signals should include a case like:

- `step <= small_threshold`
- `pages <= 3`
- `states <= 3`
- low coverage
- and at least one suspicion signal:
  - `structured_observer.element_count == 0`
  - `pending_plan_count > 0`
  - current stage is still `Idle Strategy`
  - current URL family looks like a mid-workflow/detail page

Expected effect:

- 4gaboards step-2 `DONE` gets rejected
- recovery reuses the existing `_recover_from_early_exploration_done(...)`
- we avoid inventing another parallel mechanism

### Repair B: stricter empty-result DONE policy

When LLM rescue returns no result:

- allow `DONE` only if the run has enough evidence of genuine exhaustion
- otherwise fall back to recovery / refresh instead of immediate acceptance

In practice:

- empty LLM response should not be treated as proof of completeness
- especially when graph size is tiny

### Repair C: generalized no-outcome penalty for workflow opportunity

`workflow_opportunity_action` should consume the same honesty signals we already
care about elsewhere:

- no URL transition
- no state transition
- no line/branch delta
- repeated same-family retry

If the same workflow family keeps producing no real outcome:

- demote the exact target first
- then demote the concrete page
- then add soft family drag

This should be shared with:

- idle rescue
- LLM rescue
- workflow opportunity
- frontier revisit logic

### Repair D: define "workflow success" more strictly

A workflow opportunity should count as successful only when at least one of
these happens:

- page/state transition
- new actionable state appears
- real form progression occurs
- measurable coverage delta occurs

A click that merely executes is not enough.


## Recommended implementation order

1. **Fix 4gaboards first**
   - widen early-DONE rejection to catch tiny-graph exits
   - stop accepting empty LLM result as proof of completion in this case

2. **Then fix workflow loops**
   - add outcome-based penalties to workflow opportunity actions
   - verify on parabank and agilefant

3. **Leave realworld for later**
   - its sign-in tail loop is real, but not the main regression right now


## Practical expectation

If we apply the plan above, the expected behavior change is:

- `4gaboards` stops exiting at `step=2`
- launcher no longer sees the misleading "normal exit 0 but basically no run"
- `parabank` and `agilefant` still may plateau, but they should plateau later
  and more honestly, with fewer repeated generic workflow loops


## Bottom line

The next fix should not be "more rescue."

It should be:

1. **reject obviously suspicious early DONE**
2. **treat empty LLM rescue as inconclusive, not successful**
3. **make workflow opportunity pay the same no-outcome cost as every other loop source**

That is the smallest change set that directly matches the latest evidence.

## 2026-06-15 Late Follow-up: 4gaboards blank frontend root cause

After the earlier graph/runtime instrumentation work, a direct browser probe on
the rebuilt 4gaboards image showed the real root cause of the white-screen
startup:

- `/loading.css` returned `404`
- `/static/css/main.c75163cf.css` returned `404`
- `/coverage-browser-reporter.js` returned `404`
- `/static/js/main.a847a38c.js` returned `404`

So the issue was not "empty ZIP content" and not an AUT login problem. The
frontend HTML rendered, but the built React assets were copied into the wrong
place inside the image:

- assets existed under `server/public/build/...`
- the page requested them from `server/public/...`

### Fixes applied

1. `docker/4gaboards/Dockerfile`
   - copy `client/build/.` into `server/public/` root instead of
     `server/public/build/`
   - clear stale root-level asset files before copying

2. launcher/runtime cleanup hardening
   - `run_aiguide_python.sh` now force-runs compose teardown before compose AUT
     startup
   - launcher/parallel pre-start commands now also clean compose state first
   - this removes stale fixed-name DB containers that were causing intermittent
     `Conflict. The container name ... is already in use` failures

3. crash diagnosis
   - `crash_meta.json` now records Python thread stacks on SIGTERM
   - browser runtime observation now records HTTP 4xx/5xx asset failures with
     URLs

### Validation

- Direct Playwright probe after rebuild:
  - title: `Login | 4ga Boards`
  - url: `http://localhost:3200/login`
  - body text present: login form in Chinese
- Screenshot `results/20260615/4gaboards/20260615_2137_4gaboards_role-value/screenshot/step_0001.png`
  shows the real login page, not a blank white screen.
- Short sequential launcher rerun:
  - advanced beyond init into real steps
  - reached at least:
    - step 1: line `12.96%`, branch `3.57%`
    - step 2: line `13.42%`, branch `4.20%`

### Conclusion

For 4gaboards, the primary blocker was a packaging/serving bug in the Docker
image, not an exploration-policy failure.
