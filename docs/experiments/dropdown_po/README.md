# Real custom Dropdown learning and reuse

The production entry is `main.run`. Supply `DROPDOWN_TASK_FILE` containing a JSON
array of semantic goals, or call `submit_dropdown_goal(runtime, **goal)` through
the planning interface. For example:

```json
[{
  "goal": "Move the Alpha seed card to Done",
  "start_url": "http://localhost:3340/cards/<observed-card-id>",
  "component_label": "Move Card To List",
  "option": "Done"
}]
```

The starting URL is task context. It does not describe a click workflow or contain
an option locator. The strategy registers ordinary `PlanningNode`s and calls
`TaskOrchestrator.plan`, then consumes pending goals from `_reason_and_act`.
It discovers targets using the original structured Observer plus the supplemental
Dropdown probe, dispatches actions through the original Browser Executor, updates
PlanTree status and notifies the existing orchestrator/coverage observers.
This is deterministic task-conditioned planning, not free-text LLM plan synthesis.
The file mode ends when its supplied goals reach terminal status; without that
file the original exploration lifecycle remains available.

## Supported evidence and bindings

Only a visible custom trigger containing a titled value and a titled SVG is
eligible for discovery. Opening must expose an ARIA owner with `aria-controls`
pointing to a dialog/menu/listbox whose direct named children have matching text.
This matches the inspected real 4gaBoards implementation without using its CSS
classes, numeric IDs or routes in the generator. See `inspected-dom.json` for
unaltered component fragments captured during the pre-schema inspection pilot.

The runtime remembers the current observed root and trigger selectors only for
the current operation. The generated definition's `locators` are **semantic
binding descriptors**, not CSS strings to execute. Features retain the observed
trigger tags/shape/semantic label and portal option structure. Reuse matches the
closed structure and semantic label first, opens through Executor, then checks
the actual portal structure and uniquely binds its exact named/text option.
Temporary Executor selectors are removed after each replay action. Concrete
source selectors stay in the trace; they are never copied into the generated PO.

Accepted traces contain exactly two consecutive successful clicks: closed to
open with one observed matching option, then option selection to closed with a
matching selected title. Task, component and page identities must agree; the
middle states must be continuous. The Recorder saves actual dispatched commands,
validation booleans, before/after projections and captured HTTP status evidence.
No HTTP mutation was captured for the measured moves. Empty HTTP evidence is
not a server-success assertion; per-phase PostgreSQL queries prove persistence.

The generator copies observed action order and binding kinds. Only the observed
option selection becomes `{{option}}`; it adds no action, locator or Save step.
Rejected attempts are retained and cannot generate a definition. Replay is never
used as generation evidence. Failure persists quarantine and calls the original
observer-guided exploration, which resumes from current open/closed state.
Partial fallback may complete without providing a new complete learning trace.

`PO_TRACE_ENABLED`, `PO_GENERATION_ENABLED` and `PO_REUSE_ENABLED` remain separately
configurable; all default off. Generation implies the recording needed to justify
it. Reuse-only can load an existing repository. ComponentInteractionMemory stays
separate and unchanged. Forms now retain and dispatch its learned steps; inline
edit/create probes consult its suggestions before their original generic plans.

## Reproduce and audit

```bash
.venv/bin/python -m experiments.dropdown_po.evaluate --trials 5 --output /tmp/dropdown-new-run
.venv/bin/python -m experiments.dropdown_po.analyze /tmp/dropdown-new-run
.venv/bin/python -m pytest tests/test_dropdown_objects_browser.py tests/test_component_interaction_memory.py tests/test_component_step_plan.py -q
```

Requires the existing Docker images and installed Playwright Chromium. The
harness reuses the previous disposable Environment setup and Alpha/Beta seed
factory. It creates its own named resources, freezes one database snapshot and
restores it before each trial. Each trial starts a new Python process, authenticated
browser/context and empty PO directory. Measured tasks use only Dropdown goals;
seed-factory metadata about date/form tasks does not schedule those operations.
Existing benchmark containers are left alone. Disposable resources are removed.

The saved `raw/goals.json`, agent logs, events, atomic action stream, source/replay
traces, phase repository snapshots and phase DB states support the results.
The analyzer checks component/page separation, original action-stream equality,
source provenance, cold/warm boundaries, repository counters and both DB moves.
Generation attempts count generator invocations after analyzer acceptance.
Timings include process startup and normal main finalization; task timers include
navigation, observation, recording, generation/replay and phase validation in the
strategy. DB query timing is outside those task timers. Full-process browser
counts include navigation/finalization; each measured dropdown uses two clicks.

The trial order is always Alpha cold then Beta warm. This demonstrates acquisition
and reuse; it is not a randomized performance comparison. Five repetitions on
one widget family do not establish broader generalization or LLM/token savings.
