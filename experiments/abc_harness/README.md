# Method-independent A/B/C harness

Run from the repository root with the project virtualenv:

```bash
.venv/bin/python -m experiments.abc_harness.run --output RAW_RESULTS/abc_new_run --port 3400
```

The output directory must not exist. Docker needs the existing
`agentoccam/4gaboards:3.1.9-coverage` and `postgres:16-alpine` images. The runner
creates disposable containers and removes only those containers on exit. It
never resets the existing benchmark application. The run stops at its first
failed smoke condition. A stopped run is immutable; repairs require a new output
directory. Historical evidence is not input to this runner.

`protocol.py` is the single source of shared task definitions and independent
API/PostgreSQL evaluation. `METHODS` and `COMMON` are executable configurations.
`shared-tasks.json` freezes each cold/warm task before any arm executes. Each
method's `tasks.json`, task hash, and database snapshot hash can be checked against
that record. Cold and warm values differ; the task for a given phase is byte-for-
byte identical across methods. Add List's warm task uses a different parent board.
The shared Add List opener is exactly `Add list`, its accessible name. The
`Add List` title is not a binding fallback. The semantic adapter remains unchanged.

Before full collection, run the real persistent-open and PostgreSQL-rejection
preflight in another new directory:

```bash
ABC_LIVE_OUTPUT=RAW_RESULTS/add_list_preflight_new .venv/bin/python -m pytest -x -vv tests/test_add_list_persistence_live.py
```

This exercises each A/B/C task adapter against a disposable AUT, preserving DOM,
accessibility, browser traces and independent API/SQL evidence. Negative cases
install a PostgreSQL insert-rejection trigger and require a server error, no new
List and no reported completion. This focused adapter test omits unrelated
fingerprinting; the full smoke subsequently runs the complete `main.run` path.

Every execution uses `main.run`, its production Observer, PlanTree, orchestrator,
Executor and feedback path. The semantic goal adapter resolves labels from live
forms and sends `ActionCommand`s through the production driver. It does not feed
an application action script to the browser. These are rules-only, explicitly
specified creation tasks, not a study of unconstrained application discovery.

A disables all component-memory reads/writes and every PO flag. B enables the
existing component memory and transfers serialized recipes between distinct
processes/browser contexts. Its warm `interaction_steps` command invokes the
existing step executor; a suggestion alone never counts as reuse. C disables
component memory and enables recording, generation and contextual replay. The
existing post-exploration observation analyzer/generator learns definitions from
actual observed actions plus API/SQL evidence. Only those definitions transfer
through `PORepository.save`; reliability history and browser state do not.
Neither PO generation nor matching algorithms are changed.

For every method the runtime task oracle is application API state readback;
external functional evaluation separately reads the API and PostgreSQL and
checks a new resource's ID, name and parent. It ignores the PO completion result,
form closure, and browser action return status. C still uses its own lifecycle
validation to decide whether PO *reuse* succeeded. A/B have no PO matching or
validation path. A constructor guard fails immediately if a baseline creates PO
Runtime. `runtime.json` records constructions and effective memory enablement.

A workflow has one cold snapshot and one canonical post-learning snapshot. All
methods restore the former before learning and the latter before warm execution.
The canonical warm snapshot is captured from the first completed cold execution
in the randomized order; its database state is shared by all three warm methods.
Artifacts remain method-specific, and each workflow/trial gets a new directory
and seeded topology. All failures and zero-definition generations remain saved.
No fallback counts as successful reuse, even if functional completion succeeds.

Evidence includes browser trace archives, observer snapshots, action/network
JSONL, PlanTree feedback, transferred memory, generated definitions, runtime
outcomes, full PostgreSQL initial/final snapshots, independent API rows and
per-phase metrics. Provider usage is measured, not estimated; the configured
rules-only runs should report zero LLM tokens. Browser actions and JavaScript
evaluations are counted separately. Process time includes common startup and
finalization; post-run generation time is reported separately.

Smoke data are qualification data and cannot support inferential superiority
claims. Confirmatory collection is prohibited until all nine workflow/method
cells pass cold/warm completion, identity/isolation checks, B's actual memory
execution, C's actual replay, PostgreSQL verification and persistent-open Add
List. Pilot-based planning must then determine whether the initial target of at
least 20 paired trials per workflow is sufficient. Historical experiments and
smoke failures are never pooled into confirmatory estimates.

Task boundaries are captured synchronously at the terminal PlanTree notification,
after SUCCESS/FAILED is assigned and before the adapter returns to exploration.
`task-boundaries.jsonl` contains full snapshots plus trial path, method, workflow,
task goal ID, completion timestamp, page URL and snapshot ID. `task.json` links
the terminal record. Original `snapshots.jsonl` is preserved; browser-close evidence
is also written to `final-browser-snapshot.json`. Missing, duplicate or mismatched
boundaries are evaluation errors; final snapshots are never substitutes.

All phases use `boundary.evaluate_boundary`. Add List additionally requires the
correct Board URL, visible unambiguous inline form and expected field set,
cleared input, and a successful owned submit click for that task preceding its
boundary. SUCCESS and independent exact-one API/PostgreSQL creation are required
alongside the lifecycle evidence. Cold and Warm use identical rules across A/B/C.
The offline audit recomputes these checks from preserved evidence.
