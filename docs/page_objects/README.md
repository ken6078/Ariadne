# Automatic Page Object PoC

This additive PoC learns a **type-and-commit** component interaction from actual
validated execution: fill an input, press Enter, and observe the new value as a
visible line of text in its surrounding component. It rebinds the method to a
structurally identical observed input and accepts a new value. It does not learn
arbitrary widgets or combine business workflows.

See [architecture inspection](ARCHITECTURE.md), [results](../../RESULT.md), and
[the JSON Schema](../../resources/page_objects/po.schema.json).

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
instance IDs and names are not matching requirements. The schema permits only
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

Failure is persisted, the PO is marked `unreliable`, and the caller executes the
original recipe. Quarantined definitions are excluded from future matches,
including after reload or regeneration. Review and explicitly clear the repository
flag to re-enable one. Replay traces do not recursively generate more POs.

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

Only the type-and-Enter strategy automatically consults the repository. All
commands through `execute` are recorded, but unsupported actions are unvalidated
and cannot generate a PO. `fill_many` remains one command; its constituent fills
are not individual traces. Existing direct `page.*` calls elsewhere and internal
`execute_interaction_steps` operations are not instrumented. Broadening this
boundary is future work, not an implemented claim.

Matching is structural and strict. There is no semantic LLM abstraction, fuzzy
locator repair, nested-widget inference, datepicker learning, parameter type
inference, cross-page composition or automatic database dependency planning.
The recognized input pattern needs no semantic LLM call; unsupported traces are
rejected rather than passed to a model to guess missing behavior.

Storage is intended for one browser/worker per directory and is not concurrently
locked. Browser/page shutdown or filesystem failures can still interrupt an
opted-in run. A failed replay can have partial effects; fallback has no transaction
rollback and should be used for locally repeatable component operations. No
full-AUT workflow improvement, LLM cost reduction or server coverage gain has
been established by the fixture experiment.
