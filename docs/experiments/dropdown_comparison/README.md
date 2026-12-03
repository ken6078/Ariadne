# Controlled Dropdown comparison

Run from repository root with the project's Python environment, local Docker,
installed Playwright Chromium, and the existing 4gaBoards coverage image:

```sh
.venv/bin/python -m experiments.dropdown_comparison.evaluate \
  --trials 10 --seed 20261203 --port 3350 \
  --prefix covweb-dropdown-controlled \
  --output /tmp/new-dropdown-comparison
.venv/bin/python -m experiments.dropdown_comparison.analyze /tmp/new-dropdown-comparison
```

Use an empty output directory and an unused Docker resource prefix/port. The harness
creates disposable resources, snapshots its API-seeded Alpha/Beta data, restores the
snapshot before every group, restarts the application process, and removes only its
own resources on completion. Existing benchmark containers are left running.

Configurations are `experiments/dropdown_comparison/{A,B,C}.json`. Each paired trial
runs A/B/C in a reproducibly shuffled order. Groups share the task-conditioned
production `main.run`, structured Observer, TaskOrchestrator/PlanningNode, browser
Executor and semantic task file. Only reuse flags differ. Each group is a fresh
Python process/browser context with empty per-process ComponentInteractionMemory
and an empty per-run PO repository. The original task strategy discovers live
Dropdown targets; no evaluation script supplies click selectors or action plans.

All groups use rules-only task execution (no LLM calls), 20 agent steps, a five-minute
agent limit, and the same 180-second worker watchdog. Timing includes equal browser
tracing instrumentation. Database reset and verification queries are outside task
measurements. Authentication is the same snapshot-backed initial-state fixture.

Evidence in `raw/`:

- `manifest.json`: image ID, implementation hashes, snapshot hash, shuffled order,
  budget and configuration; `initial-database.sql.gz`, `seed.json`, `goals.json`.
- `trial-N/G/`: raw `agent.log`, production agent outputs, `events.jsonl`, Playwright
  `browser-trace.zip`, initial/final database states and Alpha/Beta database checks,
  task results, memory snapshots, repository snapshots and configuration.
- Group C additionally retains its PO action stream, source/replay traces and
  generated definitions, histories and validation results in `po/`.
- `per-trial.csv`, `per-trial.json`, `summary.json`, `paired-statistics.json`,
  `amortization.json`, `evidence-audit.json`: reproducible derived measurements.

Metrics distinguish public browser action attempts from JavaScript evaluations.
The existing memory executor uses direct browser calls and may fall back to JS;
its internal actions do not pass through `driver.execute`, so executor command
counts alone are not a fair interaction-cost measure. Task action counts include
one starting navigation and the interaction; process counts include startup and
finalization as well. Cold/warm operation time begins after navigation and includes
observation, selection, learning, validation and persistence. Task time includes
navigation. Process wall time includes Python startup and finalization. Repository
API durations include nested flush time; the separately reported I/O time is a
subset, never an additional summand. Trace I/O, generator and memory API durations
are separate categories within operation time. Generator time includes schema
validation; repository save includes another schema validation. Initial repository
construction/loading is included in process startup and is not separately isolated.

A reuse rate with no attempts is null/N/A, never success. Fallback rate uses actual
PO/memory attempts as its denominator. Pairwise statistics use within-trial C-minus-
baseline differences, exact two-sided sign-flip tests and a deterministic 10,000-
resample percentile paired bootstrap. Sample SD uses n-1. No outliers are removed.
Amortization is an extrapolation from mean cold and warm operation costs, not a
measurement of repeated third-and-later executions.

`excluded-failed-pilot/` preserves the original memory integration failure and
`excluded-preflight/` preserves the subsequent successful one-pair preflight. They
are excluded from all ten-pair estimates. Implementation changed during the failed
pilot, reflected in its manifest; production implementation is frozen throughout
the reported ten-pair run.

Regenerate the report after analysis:

```sh
.venv/bin/python -m experiments.dropdown_comparison.report /tmp/new-dropdown-comparison --output RESULT.md
```

The checked-in `checksums.sha256` covers the retained evidence tree. Verify from
`docs/experiments/dropdown_comparison` using `sha256sum -c checksums.sha256`.
