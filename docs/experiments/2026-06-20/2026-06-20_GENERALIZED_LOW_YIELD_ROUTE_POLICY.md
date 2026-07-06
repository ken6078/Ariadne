# 2026-06-20 Generalized Low-Yield Route Policy

## Goal

Replace AUT-specific low-yield hotspot handling with a comparable, route-shape-based policy that works across AUTs.

## Problem

We previously had hardcoded exceptions such as:

- `timeoff:/users/edit`
- `4gaboards:/`
- `parabank:/requestloan.htm`, `/openaccount.htm`
- `agilefant:/editUser.action`, `/editProject.action`, `/editIteration.action`

These patches helped locally, but they were not a fair exploration policy because:

1. The behavior depended on AUT name.
2. The same low-yield pattern in another AUT would not be handled.
3. Workflow opportunity / rescue paths could still re-enter the same low-value route family.

## What changed

### 1. Shared route-family traits

Added generic route-shape detection in `main.py`:

- `edit_detail`
- `document_stream`
- `query_refine`
- `root`

These are inferred from path/query structure, not AUT identity.

### 2. Generic hotspot cooldown

`_actionability_hotspot_policy()` now uses route-family traits instead of `aut_name`.

Current generic policy:

- `document_stream` -> immediate cooldown, longer
- `edit_detail` -> immediate cooldown
- `query_refine` -> immediate cooldown
- `root` -> immediate cooldown when repeatedly low-yield

This keeps the old intent, but makes it portable.

### 3. Shared frontier penalty

Added `_route_family_low_yield_trait_penalty()` and applied it in `_frontier_url_rank()`.

This means the same generic low-yield signal now affects:

- BFS frontier selection
- LLM navigation rescue (because it already consults weighted route score)
- idle navigation target filtering
- supervisor / recovery flows that later compete through frontier ranking

The penalty is not purely static. It grows when recent observations show:

- low yield
- no business targets
- page stalls
- low positive workflow evidence

So the policy stays generic but still answers to real run data.

### 4. Workflow opportunity now obeys shared route ranking

`_workflow_opportunity_candidates()` now consults:

- `_frontier_url_rank()`
- `_workflow_refresh_score_floor()`

for navigation candidates.

Effect:

- low-ranked `open_detail` targets are skipped
- `open_create` remains more permissive
- workflow opportunity no longer bypasses the global low-yield policy

## Why this is more comparable

The new behavior is based on:

1. route shape
2. observed productivity
3. shared ranking/cooldown infrastructure

not on which AUT is currently running.

That makes cross-AUT comparisons more honest:

- the same edit/detail loop receives the same kind of skepticism everywhere
- the same productive create/submit path can still survive if it has evidence
- rescue mechanisms and normal frontier ranking are aligned

## Validation

Focused tests:

- `test_low_yield_form_family_cools_even_when_form_is_real`
- `test_hotspot_low_yield_route_shapes_cool_immediately`
- `test_generic_route_trait_penalty_prefers_create_over_stale_edit_detail`
- `test_workflow_opportunity_skips_low_rank_detail_navigation_generically`

Result: `4 passed`

Broader regression slice:

- workflow/actionability/family-local/frontier-related tests in `test_bfs_temac.py`
- `test_teacher_outcome_repeat_guard.py`

Result:

- `24 passed` in the broader BFS/workflow slice
- `5 passed` in teacher outcome guard

## Expected impact

This should help with the recurring pattern where the agent burns time in:

- edit/detail pages
- report/feed/history/export style pages
- search/filter/tab refinement loops
- root/dashboard loops with no follow-through

without baking in AUT-specific hacks.

## Next suggested verification

Run `role-value + 300 steps` on:

1. `timeoff`
2. `4gaboards`
3. `parabank`
4. `realworld`

and compare:

- time spent in edit/detail families
- workflow opportunity target distribution
- rescue target distribution
- coverage at 3 min / 6 min / end
