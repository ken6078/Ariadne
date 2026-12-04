# Architecture inspection and integration plan (before implementation)

The working tree was clean when inspected. This repository has a large original
`main.py` loop plus extracted helpers; it is not organized around modules named
Observer/Executor/PlanTree.

| Responsibility | Existing implementation | Evidence / extension point |
|---|---|---|
| Observation | `core/structured_observer.py`, `agent_framework/page_perception.py`, semantic viewport | Structured actionable elements, selectors, semantic attributes and bounds; observation remains read-only. |
| Sitemap | `agent_framework/core.py:DirectedGraph`, `core/sitemap.py:GraphManager`; `main.py:_update_site_map` | Page states, fingerprint deduplication, element interaction records and transition edges. |
| PlanTree | `agent_framework/core.py:PlanningNode`, `TaskGraph`; `main.py:_log_plan`, `_save_plan_tree` | Preconditions, postconditions, status transitions; incremental JSON plan history. `ActionCommand.goal_id` associates an execution with its task/goal (not a globally unique node identifier). |
| Resource Pool | `agent_framework/core.py:ResourcePool`; `agent_framework/resource_injector.py`; `strategies/form_ops.py` | Resources, producer/consumer dependencies, semantic injection and real-ID reuse. Preserve values and scheduling here; optional trace references identify resources without copying their contents. |
| Execution | `infrastructure/browser_drivers.py:PlaywrightDriver.execute`, `execute_interaction_steps` | Existing sync Playwright browser interface. The latter runs learned step plans, with best-effort steps and API effect gating by callers. |
| Validation / feedback | `core/browser_driver.py:BrowserSnapshotDriver`, `core/agent_logic.py:route_diff_result`; main supervisor, form effect gates, coverage trackers | Snapshot diff verdicts, inline errors, network effects, graph updates and coverage feedback. These continue unchanged. |
| Existing reuse | `core/component_memory.py:ComponentInteractionMemory`, `strategies/form_ops.py:_fill_form_fields`, `_apply_type_enter_recipes` | Structural component signatures, native/type-enter/editor recipes, executable step plans, confidence and failure counts. This memory is session-local and does not establish validated per-action trace provenance. |
| Recorded success | `core/data_recorder.py:DataRecorder`, main `_record_action_success`, PlanTree history | Form/logic outcomes and workflow progress are recorded, but not a complete reusable trace of each low-level action with before/after evidence. |

## Proposed additive PoC

Add `core/page_objects.py`: privacy-limited recorder, conservative trace analyzer,
schema-validated generator, JSON repository and matcher/replayer. Driver commands
are observed only when enabled. Consecutive actions must share task, component and
page; failures and unrelated actions break a sequence. The first automatic
integration uses the existing type-and-Enter recipe: observed input value change
followed by a committed value in the surrounding component. A generated method
is replayed through `PlaywrightDriver.execute`, never by generated arbitrary code.

Keep the candidate vocabulary narrow (fill / press and parameter-bound DOM
postconditions) for reproducibility. Require two meaningful successful actions,
observed locators and an actual committed-value postcondition. No LLM is necessary
for this unambiguous pattern; ambiguous semantic abstraction is deferred rather
than guessed. Do not treat exception-free execution as successful validation.

Use separate generation/reuse environment flags, both default off. A recording-only
flag supports stage 1. Store traces and POs in a configurable local directory.
Never persist raw HTML, input values, URL query strings, cookies or authentication
secrets. POs contain parameter placeholders. Replay failure is recorded and disables
that PO until manually reviewed; the existing recipe executes as fallback. Existing
PlanTree, sitemap, resource injection, coverage and original strategy retain their
responsibilities. Direct `page.*` calls outside the opted-in recipe are a documented
instrumentation boundary, not claimed as fully recorded.

## Evaluation plan

Use a local deterministic HTML component with JavaScript commit behavior, driven by
the real existing PlaywrightDriver. Discover its input with the structured observer,
execute the original recipe, generate from the actual trace, then discover a second
similar component with a different selector and replay with a different value.
Run repeated paired baseline/PO trials with fresh initial state and identical task
limits. Save raw timings, validation results and artifacts. Report unavailable full
AUT/LLM/server coverage metrics explicitly; fixture behavior is not evidence of
whole-application coverage improvement. Unit tests exercise rejection, privacy,
repository persistence, matching, failure suppression and baseline configuration.

## Current context-aware implementation

The plan above is retained as the historical inspection. Its exact matching and
single-failure global quarantine policy has been superseded by `core/po_context.py`
and scoped repository exclusions. See [current runtime documentation](README.md#replay-validation-and-fallback)
and [the context-aware evaluation](../experiments/context_po/README.md). Generator
and analyzer algorithms remain unchanged; the strict runtime is preserved under
`experiments/context_po/baseline` for comparison.
