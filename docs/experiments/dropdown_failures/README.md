# Dropdown failure injection

Run from the repository root with Docker, the existing coverage image and installed
Playwright Chromium. Use empty output paths and an unused resource prefix and port.

```sh
.venv/bin/python -m experiments.dropdown_failures.evaluate \
  --trials 10 --seed 20261203 --port 3360 \
  --prefix covweb-dropdown-failures \
  --output docs/experiments/dropdown_failures/raw
.venv/bin/python -m experiments.dropdown_failures.analyze docs/experiments/dropdown_failures/raw
.venv/bin/python -m experiments.dropdown_failures.verify docs/experiments/dropdown_failures/raw
.venv/bin/python -m experiments.dropdown_failures.report docs/experiments/dropdown_failures/raw --output RESULT.md
```

The runner restores the same PostgreSQL snapshot and restarts its disposable
application before each group. Each worker learns on Alpha, applies its fault only
on Beta, and executes the production task strategy. B/C order is seeded and
shuffled within each pair. No production implementation is modified. The generator,
PO runtime, existing memory and original fallback remain frozen. C retains its
existing memory-then-exploration fallback chain.

`worker.py` contains the controlled faults. DOM shape and portal-role changes and
option removal persist. Browser click rejection covers both trusted click APIs and
the existing memory executor's JavaScript click retry. Action and selection rejection
last for the entire primary replay, not just one browser API retry. The postcondition
fault delivers a browser click but intercepts the selection event before the app
handler; it does not simulate optimistic UI success with failed database persistence.
Transient faults release after the PostgreSQL replay-boundary snapshot, before
fallback. There is no synthetic UI reset or database write during recovery.

`raw/` retains native browser traces, full agent events/logs, source and replay PO
traces, initial/phase/final PostgreSQL states, memory and repository snapshots,
pre-fault DOM/screenshots and fault events. Fault events contain primary replay
start and boundary PostgreSQL state, live probes, injection counts, and raw errors.
The independent database queries are passive; their answers never affect routing.
Fault screenshots, querying and Python hooks add instrumentation cost to measured
operation time. Timings describe this instrumented evaluation, not isolated
validation overhead. All runs, including expected failures, remain in the data.

Replay correctness requires the mechanism to report success AND Beta to be in Done
in PostgreSQL at the replay boundary. Final completion uses the separate final
PostgreSQL state. Successful fallback never counts as replay success. A structural
lookup decline counts as fallback if C continues through its normal callback even
though the production `last_outcome.fallback` flag only labels attempted replays.
Acceptance means the mechanism committed to a primary replay; it does not imply
final functional acceptance. Successful browser actions alone do not establish it.

Normal, shape-only and role-only changes remain semantically valid. False rejection
in these strata means declining/failing their valid reuse. Missing option and the
three transient faults require failure detection. A portal-role change also tests
incompatibility detection and rebinding, reported separately. Fault detection is
reported by stage, avoiding a claim that an anchor failing its open/option-count
validation proves final-postcondition checking. Quarantine after an actual failed
replay is reported separately from whether the definition itself was globally bad:
all source definitions were healthy before an environmental fault was injected.

Proportions include Wilson 95% intervals. Binary comparisons use exact paired
McNemar/binomial tests; operation times use exact paired sign-flip tests. Paired
percentile bootstrap intervals use 10,000 seeded resamples. Holm correction spans
all scenario/metric comparisons. Ten repetitions of deterministic faults are not ten
independent fault families and do not establish general reliability.

`pilot/` is an excluded one-pair-per-scenario preflight. The final manifest records
hashes and verifies a frozen implementation. Checksums cover the complete retained
artifact tree. `PREVIOUS_RESULT.md` preserves the prior fault-free comparison.

Regression checks:

```sh
.venv/bin/python -m pytest tests/test_page_objects.py tests/test_page_objects_browser.py \
  tests/test_component_interaction_memory.py tests/test_dropdown_objects_browser.py -q
```

`verify.py` recomputes expected fault effects from raw PostgreSQL states and live
probes, checks the exact rejected/blocked click evidence, verifies cold learning,
checks initial/final quarantine history, and checks every native trace ZIP. It
writes `fault-effect-audit.json`, `fault-effect-summary.json` and the compact
`fault-review.csv` used for the recorded evidence review.

The runner retains the prior harness’s `successful` and `mechanism_valid`
diagnostics: these require completion and successful primary reuse respectively,
so intentional rejection/fallback and unavailable-option outcomes make them false.
They are not experiment-validity criteria. `expected_task_outcome`, the raw fault
audit and the derived mechanism-specific metrics determine the intended outcomes.
