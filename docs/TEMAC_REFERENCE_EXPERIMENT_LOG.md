# TEMAC Reference Experiment Log

Last updated: 2026-05-26

This note tracks how we borrow ideas from TEMAC, where our implementation is different, and what the latest runs suggest. Keep appending new dated sections instead of replacing old observations.

See also:

- [experiments/2026-05-26/2026-05-26_METHOD_VS_TEMAC_README.md](experiments/2026-05-26/2026-05-26_METHOD_VS_TEMAC_README.md) for the consolidated method comparison and ablation framing.
- [TEMAC_AUT_ONBOARDING.md](TEMAC_AUT_ONBOARDING.md) for the target-AUT compose/coverage onboarding status.

## Why TEMAC Is Relevant

TEMAC is useful to us mainly because it treats GUI testing as coverage-guided task generation instead of pure random or pure BFS crawling. The parts worth borrowing are:

- Use observed pages, actions, and coverage gaps to generate higher-level test tasks.
- Separate task planning from execution, so the system can ask "what workflow should I try?" before clicking.
- Use execution feedback to revise or discard low-value tasks.
- Spend deeper reasoning only when a page looks like it has workflow potential.

## Our Current Difference

Our system is not a direct TEMAC clone. The current design is closer to a tool-based explorer:

- BFS/frontier exploration remains the default driver.
- `Targeted Opportunity Trigger` calls the task planner only when live page/context signals look promising.
- WebGraph/PlanTree/GraphPlan context acts as working memory for frontier, productive family, loop, and pending workflow.
- Structured Observer is the grounding layer. We prefer DOM/role/text/selector signals over screenshots alone.
- Verified Probe and Supervisor are separate tools that can validate or recover suspicious states.
- The 30-minute setting is stricter than a long task-planning benchmark, so any LLM-heavy tool must prove it gives coverage per second.

This means the key question is not "can we generate tasks?", but "can we choose the rare moments where task generation beats BFS?"

## Implementation Notes So Far

- Added opportunity-triggered targeted task windows, replacing fixed timed deep-task fallback by default.
- Added local opportunity scope so targeted tasks stay near the current useful family instead of jumping globally.
- Added structured visible-link filtering for verified probe link candidates.
- Exposed the main opportunity switch in the launcher as `Opportunity Task Trigger`.
- Current relevant env knobs:
  - `ENABLE_TARGETED_OPPORTUNITY_TRIGGER`
  - `TARGETED_OPPORTUNITY_MIN_SCORE`
  - `TARGETED_OPPORTUNITY_MIN_ELAPSED_SECONDS`
  - `TARGETED_OPPORTUNITY_BUDGET_SECONDS`
  - `TARGETED_OPPORTUNITY_LOCAL_SCOPE`
  - `ENABLE_STRUCTURED_OBSERVER`
  - `ENABLE_GRAPH_PLAN_CONTEXT`
  - `ENABLE_FRONTIER_PRIORITY_POLICY`

## Latest Run: 20260521_2346

Settings summary:

- 30 minutes, `MAX_STEPS=900`
- `LLM_MODEL=gpt-4o-mini`
- `PLAYWRIGHT_SLOW_MO=0`
- Structured Observer ON
- Graph Plan Context ON
- Frontier Priority ON
- Verified Probe ON
- Supervisor Tool ON
- Targeted Opportunity Trigger ON
- Opportunity local scope ON

Results:

| AUT | Run | Final line | Final branch | Targeted task impact | Notes |
| --- | --- | ---: | ---: | --- | --- |
| TimeOff | `20260521_2346_timeoff` | 47.85 | 34.56 | +0.148 line / +0 branch | Triggered on `/users`, one task unmatched, one tiny gain |
| NodeBB | `20260521_2346_nodebb` | 52.40 | 27.46 | +0.028 line / +0.093 branch | Triggered on `/`, produced nav tasks only |

Same-day reference runs:

| AUT | Stronger run | Final line | Final branch | Takeaway |
| --- | --- | ---: | ---: | --- |
| TimeOff | `20260521_2210_timeoff` | 60.30 | 48.07 | The system can still reach the target, but the new task trigger did not reproduce that path |
| NodeBB | `20260521_2307_nodebb` | 52.45 | 27.68 | Latest is roughly flat/slightly worse |

## Diagnosis

The latest changes made targeted planning safer but not stronger.

Local scope helped prevent global task drift, but the opportunity score is still too willing to fire on navigation-heavy pages. In NodeBB, the targeted window spent its budget on "Categories" and "Recent", which BFS/frontier can already do cheaply. In TimeOff, the trigger fired on `/users` with `form_widgets=0`, then generated one useful-but-small employee task and one unmatched absence task.

The current opportunity score overvalues:

- visible workflow-looking controls without checking whether they are true form/workflow controls;
- navigation links that BFS can cover cheaply;
- root or list pages that have many widgets but little deep task value.

Verified Probe is also only partially grounded. Link candidates are now filtered by visible structured links, but control candidates can still come from generic selectors. A previous TimeOff failure showed `button[type="button"]` matching the wrong navbar toggle. That can waste time and pollute the signal.

## Next Improvement Priority

1. Add structured-observer grounding for verified probe controls, not only links.
   Reject or demote generic selectors like `button[type="button"]` when they match multiple elements.

2. Split opportunity scoring into two classes:
   - workflow/form opportunity: eligible for targeted task planning;
   - navigation/frontier opportunity: leave to BFS/frontier priority.

3. Add a nav-task filter for targeted tasks.
   A one-click task to "navigate to Categories/Recent/Tags/Users" should be considered BFS work unless it opens a form or high-value workflow state.

4. Add an early abort for low-value targeted windows.
   If generated tasks are only navigation tasks, or if the planner cannot produce a local workflow task, skip execution and return control to BFS.

5. Tighten verified probe wall-clock use.
   Verified micro-deep can be useful, but in a 30-minute comparison it must stop quickly after no coverage/frontier signal.

## Recommended Next Experiment

After implementing the first two fixes above, rerun the A setting with:

- `ENABLE_TARGETED_OPPORTUNITY_TRIGGER=1`
- `TARGETED_OPPORTUNITY_LOCAL_SCOPE=1`
- Structured Observer ON
- Graph Plan Context ON
- Frontier Priority ON
- Verified Probe ON, but with tighter control grounding

Compare against the same setup with `ENABLE_TARGETED_OPPORTUNITY_TRIGGER=0`. The expected improvement is not necessarily higher NodeBB coverage immediately; the first success criterion is that targeted task windows no longer spend budget on cheap navigation tasks.

## Update: 2026-05-23 Workflow Gate Patch

Implemented the first guardrail pass for the next launcher run.

Changes:

- Added `TARGETED_OPPORTUNITY_WORKFLOW_GATE`, default ON.
  Opportunity scoring now records `workflow_ready` and refuses to trigger targeted task planning when a page only has navigation/frontier context but no form or non-navigation workflow control.

- Added `TARGETED_REJECT_NAV_TASKS`, default ON.
  Targeted task filtering now rejects one-click navigation tasks such as "go to Categories" or "open Recent". Those remain BFS/frontier work.

- Strengthened Verified Probe control grounding.
  Probe candidates now prefer Structured Observer controls and skip generic perception selectors such as `button[type="button"]` when structured controls are available.

- Exposed the two new knobs in the launcher under Task Planning:
  - `Opportunity Workflow Gate`
  - `Reject Nav-only Tasks`

Expected effect:

- NodeBB should no longer spend targeted-task budget on `Categories` / `Recent` style tasks.
- TimeOff should still allow real form/workflow opportunities, but should be less likely to trigger on navigation-heavy list pages.
- The first success metric is reduced wasted targeted windows. Coverage may improve only if the saved time returns to productive BFS/frontier or real workflow pages.

Validation:

- `python -m unittest aiguide_standalone.tests.test_bfs_temac aiguide_standalone.tests.test_parallel_launcher`
- `python -m unittest aiguide_standalone.tests.test_frontier_priority`
- `python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/temac.py aiguide_standalone/launcher.py aiguide_standalone/tests/test_bfs_temac.py aiguide_standalone/parallel_env.py`
- `bash -n aiguide_standalone/run_aiguide_python.sh`

## Update: 2026-05-23 1806 Run Follow-up

Latest test after the first gate patch still did not improve coverage.

Results:

| AUT | Run | Final line | Final branch | Targeted task impact | Diagnosis |
| --- | --- | ---: | ---: | --- | --- |
| TimeOff | `20260523_1806_timeoff` | 42.96 | 30.98 | 0.0 / 0.0 | Task planner still allowed a nav-like "team view" task and one absence task failed after click-to-form grounding |
| NodeBB | `20260523_1806_nodebb` | 52.36 | 27.74 | 0.0 / 0.0 | Local scope filtered all generated admin privileges tasks because `/admin/manage` and `/admin/manage/privileges` were treated as different |

Fixes added after this run:

- Local opportunity scope now allows parent/child family matching. Example: `/admin/manage` and `/admin/manage/privileges` are treated as compatible for targeted task filtering.
- Navigation task detection now catches words such as `navigating`, `view`, `tab`, and `section`, so TimeOff-style "navigating to team view" is filtered as BFS/frontier work.
- Opportunity scoring now penalizes nav-dominant pages with no visible form. This should prevent pages like Calendar with many navigation links and one create button from barely crossing the targeted-task threshold.

Updated expectation:

- NodeBB should no longer lose all generated targeted tasks due to parent/child family mismatch.
- TimeOff should spend less targeted-task budget on tab/view navigation.
- If coverage is still flat after this patch, the remaining issue is likely not the gate but click-to-form task execution: the planner clicks a create button, then the next fill action cannot ground against the newly opened UI. That would require live re-observation and task-step replanning after each action.

## Goal Gap: Average 60% Line Coverage

Updated: 2026-05-24

Target: average 60% line coverage across TimeOff and NodeBB in a 30-minute comparison.

Latest useful run:

| AUT | Run | Line | Branch | Targeted task delta | Notes |
| --- | --- | ---: | ---: | ---: | --- |
| TimeOff | `20260523_1857_timeoff` | 54.63 | 40.73 | +5.56 line / +5.60 branch | Targeted task finally found a useful absence workflow |
| NodeBB | `20260523_1857_nodebb` | 52.48 | 28.11 | +0.068 line / +0.216 branch | Targeted task reached admin privileges but barely moved coverage |

Current average line coverage from final `coverage.json`: `(54.63 + 52.48) / 2 = 53.55`.

Gap to average 60: `+6.45` average points, or `+12.89` total line-coverage points across both apps.

Important correction: use `coverage.json` for final numbers. `agent_status.json` can lag behind the final coverage collector snapshot; for this run it reported TimeOff `54.08`, while final coverage is `54.63`.

Best same-day observed reference:

| AUT | Run | Line | Branch |
| --- | --- | ---: | ---: |
| TimeOff | `20260521_2210_timeoff` | 60.30 | 48.07 |
| NodeBB | `20260521_1654_nodebb` | 52.88 | 28.66 |

Best observed combined average so far: `(60.30 + 52.88) / 2 = 56.59`.

This means the latest result is not a collapse: TimeOff recovered meaningfully after the workflow-gate patches. However, even combining our best observed TimeOff and best observed NodeBB does not reach average 60. The remaining lift is mostly NodeBB plateau breaking plus making TimeOff's 60% path reproducible.

## What We Still Lack

### 1. Stable TimeOff Reproduction

TimeOff can cross 60, but it is not stable. The current strong signal is `book_time_off_btn` and absence workflow exploration.

Missing:

- reliable click-to-form re-observation;
- after clicking a create/new button, immediately refresh the structured observer and re-plan the next fill step;
- replay or prioritize productive within-run workflow families such as absence creation, user add/edit, settings forms, and audit filters;
- avoid wasting targeted budget on tab/view navigation.

Success criterion:

- TimeOff should land in the 58-62 range repeatedly, not occasionally.

### 2. NodeBB Plateau Breaker

NodeBB is the main blocker for average 60. It has stayed around 52-53 line coverage across many runs. The latest targeted planner found `/admin/manage/privileges`, but the actual gain was only `+0.068`.

This suggests the system is reaching many pages but not executing enough meaningful backend-affecting workflows.

Missing:

- a control-mutation engine for admin tables, privilege checkboxes, toggles, and save/apply buttons;
- page-type recipes for NodeBB admin pages, not just free-form LLM tasks;
- stronger post-action verification that distinguishes "changed UI" from "covered new code";
- follow-through after toggling: toggle -> save/apply -> observe toast/error -> recover or continue;
- topic/post workflows: compose title/body/tags/category -> submit -> verify topic/post route;
- user/account workflows: profile/settings/email/password-style forms with safe dummy values.

Success criterion:

- NodeBB must gain roughly +7 line points from the current 52-53 plateau, or TimeOff would need an unrealistic 67+ to compensate.

### 3. Coverage-Aware Scheduling, Not Just Opportunity Scoring

The current opportunity trigger asks "does this page look interesting?" but not "is this the best remaining page for coverage per minute?"

Missing:

- rank frontiers by expected coverage yield using page family, form/control density, past gains, and uncovered-route novelty;
- suppress repeated low-yield admin/list pages after one no-gain targeted window;
- promote families that produced branch/line gain within the current run;
- feed targeted-task outcomes back into BFS/frontier priority immediately.

Success criterion:

- after a targeted task gains 0, the system should not keep giving similar pages deep attention;
- after a targeted task gains coverage, nearby sibling forms should be explored before returning to generic links.

### 4. Live Step Replanning

The task executor still behaves too much like a static script. TimeOff failures show the pattern:

1. click "New absence";
2. UI changes;
3. next fill action is grounded against the wrong or stale widget set.

Missing:

- re-observe after every task action;
- re-ground the next semantic action against the latest Structured Observer snapshot;
- if the expected field is absent, ask the micro planner for one repair step instead of marking the task unmatched;
- record whether the failure was wrong action type, stale observer, missing precondition, or genuinely impossible.

Success criterion:

- multi-step tasks should fail because the app rejects input, not because we filled a non-fill widget after a UI transition.

### 5. Use WebGraph / PlanTree As Active Memory

WebGraph and PlanTree are useful, but currently they are more diagnostic than directive.

Missing:

- store productive action sequences, not just pages;
- replay productive prefixes inside the same run when a family has high potential;
- use graph siblings: if `/admin/manage/privileges` has low gain after one task, try sibling admin manage pages with distinct controls, not the same style again;
- use PlanTree to prevent attention drift: targeted window should return to the best pending frontier after finishing.

Success criterion:

- memory should change the next action, not just appear in logs.

## Current Priority Order

1. Implement live re-observe/re-ground inside targeted task execution.
   Status: partially implemented. The executor already re-observes before each live micro-planned action. The next fix adds widget-level allowed actions and a repair loop when the planner selects an incompatible observer/action pair.

2. Add NodeBB-oriented generic control recipes.
   Not hardcoded to NodeBB names, but page-type driven: checkbox table, admin setting form, compose form, user/account form.

3. Add coverage-aware family scheduler.
   Convert recent coverage deltas into priority updates for frontier and targeted windows.

4. Add no-gain suppression for targeted pages.
   If a family gets a targeted window with no gain, cool it down unless new widgets appear.

5. Keep stronger models as an ablation, not the main fix.
   A stronger LLM may generate better plans, but the biggest current losses are grounding, follow-through, and scheduling.

## 2026-05-24 Update: Repair Loop and Low-Gain Probe Cooling

Implemented changes:

- Live task widget inventory now exposes `allowed_actions` for each observed widget.
- Live micro planner prompt now tells the model to choose an action from the selected widget's `allowed_actions`.
- If live grounding fails because the widget/action pair is incompatible or stale, the executor records that failed grounding and gives the live micro planner a bounded repair attempt instead of immediately marking the task unmatched.
- Launcher exposes `Live Task Repair Loop` as an ablation switch.
- Verified Probe now treats tiny micro-deep gains as weak success rather than historical gain. Default thresholds:
  - `VERIFIED_PROBE_PATTERN_GAIN_MIN=0.25`
  - `VERIFIED_PROBE_MIN_USEFUL_GAIN=0.25`
- Launcher exposes `Probe Low-Gain Cooldown` as an ablation switch.

Why this matters:

- TimeOff's useful targeted task gains came from real workflow entry points, but failures often happened because a post-click UI state made the next semantic action stale.
- Verified Probe spent nearly 10 minutes across two TimeOff probes; the second probe had very low gain. Low-gain cooldown should preserve the useful first probe behavior while avoiding repeat attention on similar low-ROI probes.

Next validation:

- Run the same A-profile settings with `Live Task Repair Loop` and `Probe Low-Gain Cooldown` enabled.
- Check `targeted_task_artifacts*.json` for `failed_groundings` and `live_replans`.
- Check `verified_probe_reports.json` for `low_gain_verified` and cooldown reason `verified_low_gain`.

## TEMAC Evaluation AUTs

The TEMAC paper evaluates on six open-source web applications inherited from WebRLED:

| AUT | Domain | Notes for Our Comparison |
| --- | --- | --- |
| Realworld | Blog | Not currently in our main launcher set. |
| 4gaBoards | Collaboration | Not currently in our main launcher set. |
| Timeoff | Attendance | Directly comparable to our TimeOff target. |
| Gadael | Management | Runnable with fixed-denominator Node server source instrumentation; browser scope pending. |
| Parabank | Finance | Not currently in our main launcher set. |
| Agilefant | Management | Not currently in our main launcher set. |

Important evaluation detail: TEMAC uses a one-hour budget and switches to LLM-assisted agents around the 30-minute mark. This means our TimeOff/NodeBB numbers are useful for mechanism debugging, but NodeBB is not part of the paper's six-AUT benchmark set.

Launcher integration:

- Added these six apps to the explicit TEMAC/WebRLED target registry in `launcher.py`.
- `timeoff` and `gadael` have stable scoped coverage harnesses; `gadael` is server-source-only.
- `4gaboards` is runnable experimentally with V8 coverage; `realworld`, `parabank`, and `agilefant` still require final harness work.
- This keeps the comparison target set visible while avoiding broken launches before compose files, coverage adapters, health checks, and credentials are added.

## Update: 2026-05-25 Gadael Denominator Repair

The first Gadael runs could authenticate and reach admin workflows, but their coverage score was invalid for comparison: the V8 adapter reported only executed script ranges, producing a denominator of `49` statement entries and `21` branch outcomes and a false `100%` line result.

Implemented correction:

- Replaced Gadael's V8 preload with `docker/gadael_source_coverage_register.js`.
- Reused the `istanbul@0.4.5` already present in the Gadael image.
- Pre-instrumented all Node production server source before exploration, creating a zero-count fixed universe.
- Preserved counters in place on reset so already loaded modules continue incrementing the reported records.
- Marked launcher coverage as fixed `server-source-only`, explicitly not whole-app benchmark comparable yet.

Verification:

| Measurement | Files | Statements | Branch outcomes | Meaning |
| --- | ---: | ---: | ---: | --- |
| Previous V8 run | dynamic | `49` | `21` | Invalid drifting denominator |
| Source-instrumented compose | `250` | `8981` | `2762` | Stable Node server source universe |

The fixed denominator is the immediate improvement borrowed from TEMAC's fair-comparison requirement. The remaining difference is metric scope: we still need confirmation of TEMAC's Gadael instrumentation layer or a browser-side Angular collection channel before treating Gadael scores as directly paper-comparable.

## Rewind Test Tool

Added `aiguide_standalone/rewind_test.py`.

Purpose:

- extract replayable sequences from `logic_test_cases.json` and `verified_probe_reports.json`;
- keep productive entries by default, with `--include-unproductive` for diagnosis;
- write a deterministic `rewind_plan.json`;
- optionally execute the plan against an already-running AUT and write `rewind_report.json`.

Common usage:

```bash
python aiguide_standalone/rewind_test.py aiguide_standalone/results/20260523/timeoff/20260523_1857_timeoff
python aiguide_standalone/rewind_test.py aiguide_standalone/results/20260523/timeoff/20260523_1857_timeoff --include-unproductive
python aiguide_standalone/rewind_test.py aiguide_standalone/results/20260523/timeoff/20260523_1857_timeoff --execute --reset-before-each
```

How to read it:

- `rewind_plan.json` answers "what would we replay?";
- `rewind_report.json` answers "does that sequence still gain coverage from a fresh reset?";
- if a sequence gained during the original run but not during rewind, the mechanism may depend on run context or prior state;
- if rewind gains reliably, we should promote that sequence/pattern into active scheduling or task recipes.
