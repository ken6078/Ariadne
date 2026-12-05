# ContextAwarePO-v2 selector-drift experiment

This is an opt-in experimental implementation. Nothing in `core/`, `strategies/`,
`infrastructure/`, or `main.py` imports it. The experimental worker installs it only
for D, inside a fresh worker process. A/B/C use the existing implementations.

`runtime.py` retains the original Dropdown operation recorder, generation,
execution validation, causal handling and persistence gate. Its matching/binding
changes are local. The cold trace's complete observed option inventory is stored
in `po/v2-semantic-contracts.json`, keyed by source trace. This additional evidence
is separate from the unchanged generated PO schema and definitions.

Stage A first compares closed component identity using the existing policy. A
validated opening action exposes its portal. The semantic gate then requires the
cold option inventory, compatible single-select option roles, an equivalent
portal container role, and one owner. Stage B enumerates options only inside that
owner's live `aria-controls` portal and requires one target. The existing executor
checks opening, selection, closing, component continuity, errors and page identity.
The application adapter must verify persistence. PostgreSQL is read only by the
evaluation instrumentation; its results do not reach the matching runtime.

Prerequisites are the project's `.venv`, Playwright Chromium, Docker and the
`agentoccam/4gaboards:3.1.9-coverage` / `postgres:16-alpine` images.

```sh
.venv/bin/python -m experiments.selector_drift.inspect_previous \
  --output docs/experiments/selector_drift/previous-analysis.json
.venv/bin/python -m experiments.selector_drift.evaluate \
  --output /tmp/selector-drift --trials 10 --port 3380 \
  --prefix covweb-selector-drift \
  --shared-fixture docs/experiments/full_agent_context_po/raw
.venv/bin/python -m experiments.selector_drift.report /tmp/selector-drift --report RESULT.md
```

`--pilot --trials 1` is diagnostic and cannot enter confirmatory results. Use
unique output directories, resource prefixes and port/port+5 pairs for concurrent
processes. `--scenarios` creates disjoint condition shards; `combine` audits SQL,
source, configuration and run identity before merging them. Each shard must use
the same shared fixture, trial count and seed. Every arm restores identical SQL
bytes and starts an empty process/browser/memory/PO repository. Alpha learns the
real component; Beta sees the controlled variation. Native browser traces, socket
routes, observed components, PO traces, API readbacks, primary-boundary SQL and
final SQL remain under each scenario/trial/group directory.

The primary boundary is captured before fallback. No fallback outcome counts as
reuse. Semantic incompatibility and SQL incorrectness are reported separately:
changing an option to a checkbox violates the interaction contract even if its
unchanged application handler happens to perform the requested write. Task
completion is the independent SQL outcome plus agent completion after fallback;
it does not certify fallback's semantic safety.

The fixed twelve-condition matrix comprises a control, five harmless drift
conditions, and six incompatible/failing conditions. `changed_role` intentionally
changes ARIA semantics without replacing React's click handler. `different_behavior`
retains option semantics but intercepts its click without a write. The latter
cannot be predicted from DOM compatibility; the state-transition gate must catch
it. `persistence_failure` reuses the original real Socket.IO acknowledgement fault.
No result should be generalized beyond this single Dropdown workflow.

The completed collection is split across six two-condition shards. Recreate it
using one command above per shard, with conditions paired as control/attributes,
selector/portal-role, wrapper/name-formatting, changed-role/ambiguous-owner,
missing/duplicate-option, and no-op/persistence. Then merge:

```sh
.venv/bin/python -m experiments.selector_drift.combine --output /tmp/drift-combined \
  /tmp/shard-0 /tmp/shard-1 /tmp/shard-2 /tmp/shard-3 /tmp/shard-4 /tmp/shard-5
.venv/bin/python -m experiments.selector_drift.report /tmp/drift-combined --report RESULT.md
```

`analysis-plan.json` records hypotheses, denominators and multiplicity families
before confirmatory collection. The manifest freezes execution sources; report
and evidence-extraction code can be refined without changing the executed policy.
`ablation.py` performs offline shadow semantic decisions only. Its outputs cannot
be interpreted as additional end-to-end treatment arms. Production regression
and experimental gate tests are in `tests/test_selector_drift_v2.py`,
`tests/test_po_context.py`, `tests/test_full_agent_context_po.py`, and
`tests/test_dropdown_objects_browser.py`.
