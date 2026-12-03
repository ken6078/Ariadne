# Protocol and task selection

## Target and estimand

Use the real 4gaBoards 3.1.9 coverage image already used by the research benchmark.
The user identified `parallel_runs/parallel_20261202_175730` as provenance. Its
historical run is **not** a control: it used different data, time budget and
configuration. The study starts disposable app/PostgreSQL containers from the
same installed images; existing benchmark containers are never reset or stopped.

The primary estimand is the incremental benefit of enabling the unchanged PO
layer on the unchanged exploration loop, C minus B. A/B/C are executed serially
in a cyclic Latin order ABC, BCA, CAB across three paired trials. This balances
position with three trials; it does not remove all machine/time effects.

The measured configuration is the original **rules-only exploration mode**.
LLM classify/fill/diagnostics are disabled equally. Provider-reported token usage
is collected, but zero tokens in this setting cannot support an LLM savings claim.
An LLM-enabled replication is required for that research question.

## Tasks and rationale

Setup creates two projects with different boards (Alpha/Beta), each with Todo and
Done lists and a seeded card. All IDs are frozen in `raw/tasks.json`, not invented
by a synthetic HTML fixture. The widgets and persistence are the real application.

Six independently scored completion criteria:

1. Alpha card receives a persisted non-null due date.
2. Beta card receives a persisted non-null due date.
3. Alpha card is moved to its Done list.
4. Beta card is moved to its Done list.
5. A new card with a nonempty description is persisted on Alpha.
6. A new card with a nonempty description is persisted on Beta.

These expose the same due-date calendar, project/board/list dropdown sequence,
and creation/edit form sequence on different real pages. They cover calendar,
dropdown and multi-step-form patterns without tailoring the AUT to PO semantics.
`DueDateEditStep` uses inline `react-datepicker`, localized date text and a Save
operation. `CardMoveStep` uses custom Dropdown components. These differ from the
PO generator's supported ARIA calendar and TypeAndCommit contracts. This is an
external-validity test, not a supported-widget microbenchmark.

The agent receives its normal generic exploration goals. The six criteria are
**passive task oracles**, never route scripts or new planner instructions. Their
completion rate measures outcomes reached by the exploration policy, not success
at following six natural-language requests. A run that never reaches these
widgets cannot measure their conditional reuse efficiency. Reachability, generation
opportunities and actual replay counts must accompany any completion-rate claim.
Persisted effects are necessary evidence; clicking Save or lack of an exception
is insufficient. The final-state oracles do not count transient effects later
deleted/reverted, nor prove the dropdown UI was used for a persisted move.

## Controls

- Pin image IDs and implementation hashes in the manifest, browser version in
  run events, and the Python executable used by the coordinator.
- Freeze a single seeded PostgreSQL dump; restore it and restart the app before
  every arm. Reset server coverage after readiness and authentication setup.
- Fresh process, browser context, credentials store, component memory, graph,
  knowledge directory and PO repository for every run. No POs cross trial boundaries.
- Start with an equivalent authenticated browser context. Credentials/tokens are
  setup, not part of the widget tasks. Tokens are passed in process environment,
  omitted from manifests/events, and never displayed.
- Identical generic goals, task criteria, time/step limits, browser settings,
  feature overrides and per-trial random/Python hash seed. The implementation's
  wall clock, UUIDs and non-Python randomness are not virtualized.
- An external wall deadline sends SIGTERM, allowing a fixed 20-second cleanup
  grace before killing the process group. Record deadline hits, actual elapsed
  time and exit status. Finalization can exceed admission budget; elapsed time is
  not necessarily time-to-task-success. No network-idle shortcuts are installed.
- Local script overrides only interaction-memory methods in A and enables the
  production PO flags in C. Probe, generation and replay algorithms are unchanged.
- The shipped legacy seed fails against the image's migrated schema. Evaluation
  setup restarts once after migrations, uses the public registration API, and
  grants the disposable test account admin rights before snapshotting. Record
  this setup issue separately; it is not an arm failure or a production fix.

## Metrics and denominators

| Metric | Definition / boundary |
|---|---|
| Task completion | Completed final-state criteria / 6 for each run; report by family too |
| PO generation accuracy | Manually correct generated definitions / reviewed generated definitions; undefined if no generated definitions. Report trace eligibility precision/recall separately only with positive/negative ground truth |
| Reuse success | Validated PO replays / actual PO replay attempts; lookup misses are not failed replays. Memory suggestions are recorded separately and cannot be equated to successful effect-gated reuse |
| Execution time | Coordinator child-process wall time including browser/agent startup, recording, generation, reuse and cleanup; worker time also retained. Does not include container restore/readiness |
| Generation cost | Timed unchanged generator calls; does not include all exploration/recording cost. First-use acquisition is total work up to a learned definition, not just this function duration |
| Reuse cost | Timed PO lookup/replay entry calls; only meaningful conditional on a learned definition and actual replay. If none, subsequent-reuse cost is **unobserved**, not zero-cost reuse |
| LLM tokens | Actual OpenAI response usage (nonstreaming chat hook); missing usage remains null. Zero calls in rules-only mode yields zero tokens |
| Browser actions | Public sync Playwright input/navigation API attempts across Page, Locator, ElementHandle, Keyboard and Mouse, including failed attempts. Does not count DOM mutations hidden inside JS as physical clicks/fills; JS evaluations are separately counted. Executor-command count is also retained and is not the same denominator |
| Coverage | Raw Istanbul server and browser counters, statements, coalesced statement-start lines, branch arms and functions. Server fixed source denominator and browser captured bundle denominator are reported separately. Neither V8 ranges nor DOM states are called source coverage |
| Failures/fallbacks | Browser and executor failures, PO replay outcomes and fallback-expected events, process failures and all raw agent logs. Failed replay count identifies fallback eligibility; logs establish whether fallback actually executed |

Agent logs retain original caught failures; compact instrumentation does not
attempt to intercept every internal exception. Browser action counts are a
documented lower bound on all interaction work because existing JS recipes are
outside their boundary. No aggregate should silently treat missing worker,
browser coverage, generation or reuse measurements as zero.
An executor failure and its underlying browser API failure can produce two
failure event records; these are reported by stage, not added as unique incidents.

## Ground truth and analysis

Inspect a deterministic sample of real C action sequences plus every generated
definition, recording evidence references, task/component continuity, successful
effects, eligibility and reasons. Annotate without using the analyzer's `validated`
flag as ground truth. Unsupported commands and unchanged input text are negative
examples. Keep unlabeled traces pending; never fill labels by calling the same
analyzer being evaluated. A single analyst review is weaker than independent
double annotation and does not establish inter-rater reliability.

Report raw paired observations and C-B/B-A differences. With three trials and
possibly no active reuse, avoid significance or causal efficiency claims. Zero
replay opportunities cannot distinguish faster/slower successful reuse. Keep
fixture tests as implementation regression checks, separate from this real-AUT
comparison. An LLM-enabled longer run and a real supported widget deployment are
follow-up experiments, not evidence obtained here.

## Reproduction

From the repository root:

```bash
.venv/bin/python -m pytest experiments/po_reuse/test_evaluation.py -q
.venv/bin/python -m experiments.po_reuse.evaluate \
  --output docs/experiments/po_reuse/raw --trials 3 --budget 60
.venv/bin/python -m experiments.po_reuse.analyze \
  --input docs/experiments/po_reuse/raw
```

Use an empty output directory. The default ports are 3320/3325; Docker resources
use a unique evaluation prefix and are removed in `finally`. On Linux pass
`--docker docker`. On this WSL machine the native `docker.exe` path is required.
The image must already exist locally; the harness does not rebuild it or silently
substitute another version. Retain failed setup and pilot records separately.
