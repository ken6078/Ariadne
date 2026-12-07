# Automatic Page Object PoC

**Ordinary-crawler status:** the [natural integration acceptance](workflow_evidence/20261207-natural-integration/README.md)
passes the browser-observed profile with one live-model workflow and two independently
corroborated normal-planner reuses. DOM-only still fails. This remains experimental
and off by default, with evidence scoped to isolated 4gaBoards and supported JSON
creation flows; no general-site or performance claim is made. The earlier
[natural exploration failure](workflow_evidence/20261207-natural-crawler/README.md) is retained.

The new opt-in [automatic observation/readback path](AUTOMATIC_WORKFLOWS.md) learns supported creation evidence from ordinary driver commands and observed JSON traffic, without configuring a business adapter.

The optional [grounded workflow path](WORKFLOWS.md) adds LLM proposals with deterministic grounding and independent replay verification. It supports different linear functions through a shared contract and executor. `PO_GENERATOR_MODE=rules` remains the default; the component documentation below describes that existing path. The [real 4gaBoards + live-model results](workflow_evidence/20261207-real-aut/README.md) verify two workflow functions, persisted reuse and independent API/SQL results.

This additive implementation supports TypeAndCommit, scoped DatePicker tasks, observed ARIA-linked Dropdowns, and trace-derived owned multi-input forms.

The real 4gaBoards form experiment is documented in [form architecture](../experiments/form_po/ARCHITECTURE.md), [selection and rationale](../experiments/form_po/SELECTION.md), and [reproduction instructions](../../experiments/form_po/README.md). Its form-specific semantic contract reuses recording, generation dispatch, repository, lineage and failure infrastructure. Dropdown and ContextAwarePO-v2 matching remain unchanged. The supported form is a multi-operation popup, not a multi-page wizard.
The original **type-and-commit** interaction is learned from actual
validated execution: fill an input, press Enter, and observe the new value as a
visible line of text in its surrounding component. It rebinds the method to a
compatible observed input and accepts a new value after validating the actual interaction. The DatePicker extension is described below. Arbitrary widgets remain unsupported by the component generators; explicitly scoped linear business workflows use the separate workflow contract linked above.

See [architecture inspection](ARCHITECTURE.md), [results](../../RESULT.md), and
[the JSON Schema](../../resources/page_objects/po.schema.json).

## Multi-step DatePicker extension

Run the separate Chromium demonstration and tests:

```bash
.venv/bin/python -m examples.page_objects.evaluate_dates --trials 5 --output /tmp/calendar-po-demo
.venv/bin/python -m pytest tests/test_date_picker_objects.py tests/test_date_picker_objects_browser.py -q
```

Use an empty output directory. The fixture has two DatePickers discovered by the
existing structured observer, with different selectors and dates. Five paired
trials alternate baseline/PO order with fresh browser contexts and repositories.
Timing covers the two operations after navigation, including recording, binding,
validation and storage; browser startup/navigation are excluded. Each operation's
time is also saved. These are repeated trials of one fixture family, not evidence
of cross-library generalization. Actual artifacts are in
[date_picker_evidence](date_picker_evidence/metrics.json).

`core/date_picker_objects.py` provides the analyzer, generator and runtime used by
`PageObjectRuntime.date_picker`. The shared `TraceAnalyzer` and `POGenerator`
dispatch traces with `component_type: date-picker` to this extension. Existing
TypeAndCommit definitions, execution and quarantine remain supported.

The strategy adapter `_apply_date_picker_recipe(ctx, selector, date, explore)`
accepts an anchor chosen by the observer, a planner/resource-selected ISO date,
and the original exploration callback. It uses the current plan's goal ID (or
`ctx._po_task_id`) and passes it to `explore(task_id)`. For direct runtime use:

```python
runtime.date_picker.select_date(
    observed_selector, "2026-12-03", task_id,
    explore=lambda: original_exploration(task_id),
)
```

The callback must issue each actual interaction via `browser.execute(ActionCommand(...))`.
The adapter adds no calendar steps. The example's exploration routine is a
fixture-specific test task, separate from the application-independent generator.
No existing Angular model-fill or direct DOM date routines are changed or
silently instrumented. A production strategy must supply its actual exploration
routine at this adapter; broad autonomous calendar discovery is outside this PoC.

Supported semantics are an input with `aria-haspopup="dialog"` inside a fieldset
or `role=group`, one component-local `role=dialog`, native selects labelled
`Year` / `Month`, and date cells with `role=gridcell` and an ISO-date accessible
name. The input displays the committed ISO date. Portalled dialogs, localized
labels/formats, next/previous month navigation and custom selects are unsupported.
These are explicit widget-semantic limits, not application selectors or rules.

A task scope supplies grouping; the analyzer verifies the DOM sequence boundaries:
closed calendar with a differing date → opening click → observed year/month
select operations → date-cell click → closed calendar with the selected date.
It requires 3–32 consecutive steps, a consistent task/component/page, matching
before/after state continuity, successful executor/API evidence and semantic
postconditions at every step. Unsupported actions, incomplete scopes and failed
attempts are retained with `accepted: false` and cannot generate definitions.
The requested date is checked against actual observed year/month values and cell
labels before those values become parameter placeholders. No steps are added.

Definitions contain semantic tags, ordered observed steps, a `date` parameter,
preconditions, postconditions and source trace ID. Year/month values are derived
from the new ISO date at replay time. Definitions contain no source instance IDs,
CSS classes, concrete dates or application selectors. Structural matching ignores
calendar options/cells whose number changes by month; it retains the component
shell and observed calendar controls. Matching now permits bounded passive shape changes while preserving the control contract.
Each action binds a unique live element by its current semantic role/label,
assigns a transient selector for the existing executor, then removes that binding.
The same definition can therefore bind another component's current DOM.

Replay stops on execution or validation failure, persists a failed reuse result,
temporarily excludes the affected context, and invokes the original callback.
An uncertain mutation withholds success without repeating the operation.
It invents no reset/close/rollback operations; recovery from a partially open
calendar belongs to the original routine. Successful
replay is recorded without generating another PO. `last_outcome` reports replay,
fallback and final completion. Record-only, generation-only and reuse-only modes
use the same existing flags. Sensitive components retain redacted action records
and cannot generate or replay POs.

## Run the demonstration

From the repository root, with runtime and development dependencies installed and
Playwright Chromium available:

```bash
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m examples.page_objects.evaluate --trials 5 --output /tmp/my-po-experiment
.venv/bin/python -m pytest tests/test_page_objects.py tests/test_page_objects_browser.py -q
```

Use a fresh output directory. The evaluator refuses a nonempty destination to
avoid contaminating a trial with previously learned POs. It uses the existing
`PlaywrightDriver`, structured observer, and `_apply_type_enter_recipes` strategy.
The local HTML fixture commits values in JavaScript; browser execution is real.
The recipe itself is the existing exploration choice, not an LLM-generated plan.

## Enable in existing exploration

Set variables before your usual launcher command:

```bash
export PO_TRACE_ENABLED=1
export PO_GENERATION_ENABLED=1
export PO_REUSE_ENABLED=1
export PO_DIRECTORY=output/my-po-run
```

All three flags default off. Generation and reuse each imply recording of the
executor actions needed for their evidence. Recording alone does not generate
POs. Generation alone never replays. Reuse alone loads existing definitions and
never generates new ones. The original mode performs no PO DOM probes or writes.

PO reuse is consulted in the existing type-and-Enter form recipe after the normal
observer, planner and value/resource selection have done their work. The strategy
continues to own the choice of interaction and its input value. This does not
bypass the form supervisor, sitemap or coverage feedback.

## Components and artifacts

`core/page_objects.py` contains:

- `TraceRecorder`: one privacy-limited record per `PlaywrightDriver.execute`
  command, persisted to `actions.jsonl`; successful qualifying operations also
  become individual `traces/<id>.json` files.
- `TraceAnalyzer`: requires consecutive fill/Enter actions, matching task, page,
  component identity and source selector; rejects failed, unvalidated, redundant
  or sensitive actions. It also checks the recorded DOM evidence itself.
- `POGenerator`: produces the schema's supported method only after the analyzer
  accepts a trace. It never adds an unobserved action or a new DOM selector.
- `PORepository`: `repository.json`, tag/type lookup, structural matching,
  generation history, replay history, successes, failures and quarantine state.
- `PageObjectRuntime`: unique-locator DOM probes, before/after evidence, command
  execution through the existing driver, validation and parameter binding.

The PO's `anchor: :scope` locator means the **current observed input**, uniquely
resolved by the runtime. Source selectors are retained in traces. Input type,
role, component root tag/role and ordered child-tag shape must match exactly;
instance IDs and names are not matching requirements. The TypeAndCommit schema branch permits only
fill and Enter, with a `value` placeholder. The source fill's extra-event policy
is preserved in `fill_commit_events`, so replay does not add input/change events
that were absent from the original recipe.

The source task is `ActionCommand.goal_id`. The strategy supplies the current
`ctx.plan[0].goal` when available, otherwise `fill_form`; a caller may supply
`ctx._po_task_id`. This repository's `PlanningNode` has no unique ID property, so
these are task/goal identifiers rather than invented globally unique node IDs.
`resource_refs` contains optional uppercase resource **types** supplied by the
existing value selector, never values or authentication resources.

No raw HTML, input values, cookies, result/error strings or raw page URLs are
saved by the PO runtime. Pages and components have hashed identities. DOM state
contains structural features, visibility/editability/validity, error flags and
boolean parameter-match evidence. Sensitive fields and components with sensitive
sibling fields are ineligible and have their selectors/states redacted. Ordinary
source CSS selectors and task identifiers remain in traces; do not supply secret
values as arbitrary metadata. This is a limited projection, not a general DLP
system. Existing application logging is outside this recorder's privacy boundary.

## Replay validation and fallback

A candidate must match the observed DOM and have confidence at least 0.9. The
confidence 0.95 is a fixed heuristic for this exact recognized pattern, not a
calibrated probability. The observed input must be unique, visible, editable,
non-sensitive and free of visible errors. Each replay action is recorded and
validated. The fill must change the input to the supplied value; Enter must make
that value newly visible as component text without changing the page or producing
visible errors or failed captured requests.

Failure is classified and persisted separately from definition validity. The
relevant hashed page/component/features/parameter context is excluded for 30
seconds, survives reload, and can be explicitly revalidated after an environment
change with `repository.revalidate_context(context, reason)`. Other contexts remain
eligible. History and source lineage survive regeneration. A global `unreliable`
flag requires explicit definition-invariant evidence reproduced in three distinct
contexts; ordinary replay failures never establish that defect. Legacy global
flags without that evidence are retained as history and allowed to revalidate.
Replay traces do not recursively generate more POs.

`core/po_context.py` distinguishes compatible, adaptable, temporarily failed and
incompatible outcomes. Dropdown adaptation supports passive DOM changes, formatted
semantic names, equivalent portal roles and a unique option role/accessibility
binding when its old name attribute changes. Unsupported semantic changes and
ambiguity still reject; actual action/postcondition validation remains mandatory.

Mutation HTTP 2xx alone does not establish persistence. An application adapter may
provide `driver.po_persistence_evidence(actions)` returning `verified`, `failed` or
`uncertain` using correlated application evidence. Without sufficient evidence,
observed mutations are uncertain and cannot count as application completion.
DOM-only operations retain an explicit `ui_only` contract. The independent database
oracle is confined to evaluation, never passed to runtime adapters. See the
[context experiment](../experiments/context_po/README.md) and [current results](../../RESULT.md)
for the 270-run A/B/C evidence and limitations.

## Evidence and evaluation

[evidence/metrics.json](evidence/metrics.json) contains five paired baseline/PO
trials with fresh browser state and a fresh repository per trial, alternating run
order, the same initial values, a two-task limit and a 30-second admission budget.
The budget is checked before starting each task; browser timeouts can extend a
run past that limit. Both modes disable network-idle waits because the local
fixture has no network requests. Normal exploration retains its existing waits.

Each trial saves raw V8 precise coverage for the fixture script only. The summary
reports covered/total JavaScript functions and V8 ranges; these ranges are not
claimed as source lines or Istanbul branch coverage. Existing full-application
coverage trackers are unchanged. The evaluator also runs a separate once-failing
component to record failed replay, fallback and subsequent failure suppression.
Generation accuracy is assessed separately in `evidence/manual-review.json`.

## Deliberate limits

The type-and-Enter strategy and explicit DatePicker adapter consult the repository. All
commands through `execute` are recorded, but unsupported actions are unvalidated
and cannot generate a PO. `fill_many` remains one command; its constituent fills
are not individual traces. Existing direct `page.*` calls elsewhere and internal
`execute_interaction_steps` operations are not instrumented. Broadening this
boundary is future work, not an implemented claim.

Component matching is structural. The rule path has no semantic LLM abstraction, fuzzy
locator repair, nested-widget inference, general widget parameter type
inference, cross-page composition or automatic database dependency planning.
The recognized input pattern needs no semantic LLM call; unsupported traces are
rejected rather than passed to a model to guess missing behavior.

Storage is intended for one browser/worker per directory and is not concurrently
locked. Browser/page shutdown or filesystem failures can still interrupt an
opted-in run. A failed replay can have partial effects; fallback has no transaction
rollback and should be used for locally repeatable component operations. No
full-AUT workflow improvement, LLM cost reduction or server coverage gain has
been established by the fixture experiment.
