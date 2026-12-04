# Context-aware Generated PO evaluation

Run from the repository root with the installed Python environment and Playwright Chromium:

```sh
.venv/bin/python -m experiments.context_po.evaluate \
  --output docs/experiments/context_po/new-run --trials 10 --seed 20261204
.venv/bin/python -m experiments.context_po.analyze docs/experiments/context_po/new-run
```

Use a nonexistent output directory. Each trial learns once through actual browser actions. All three groups receive the same source definition, source trace lineage and memory plan derived from those actions. Every group resets the application's SQLite selection to Todo and reloads the page. Scenario order and A/B/C order are shuffled with a seeded PRNG. There are no LLM calls, generated synthetic execution traces, excluded observations or manual database writes during an operation.

Groups are **A: existing ComponentInteractionMemory**, **B: frozen strict Generated PO**, **C: context-aware Generated PO**. These labels differ from the previous report's B/C labels. The baseline lives in `experiments/context_po/baseline`; only relative imports and the schema path were adjusted. Generator and analyzer class AST equality is audited against production. The existing memory executor is unchanged.

This extends the previous failure framework: it imports `experiments.dropdown_failures.worker.MUTATE` for structure, option removal, event suppression and equivalent portal-role injection, and rejects Playwright click APIs plus memory JavaScript retries using the same fault lifecycle. It uses a deterministic local component application with a real HTTP persistence endpoint and SQLite, rather than rerunning the previous Docker/PostgreSQL 4gaBoards experiment. Results apply to this fixture. The experiment invokes real component runtimes and the real memory executor, not the full agent task planner. Original runtime-specific fallback validation is retained; fallback is the supplied live exploration callback, without the previous task harness's extra memory-before-exploration layer.

Conditions: control; empty trigger span; option `name` replaced by `aria-label` with role/text retained; equivalent dialog→menu and name formatting change; persistent missing Done; replay-wide click rejection; selection-only click rejection; selection event suppressed; optimistic UI plus HTTP 200 without database commit. Transient faults release only after the primary replay's database and DOM snapshot. The persistent faults remain active. No UI reset or synthetic close occurs during fallback.

The runtime cannot access the database. A fixture application adapter recognizes the correlated `X-Commit-Ack: Done` response header, sent after the server transaction commits. Optimistic failure returns 200 with a success body but no commit acknowledgement; the runtime abstains as uncertain. That is detection of insufficient persistence evidence, not proof of a backend defect. Without an adapter, the production default also treats observed mutation requests as uncertain. An application that falsely acknowledges a commit cannot be diagnosed from that acknowledgement alone.

`raw/` contains all 270 runs, initial DOM, browser trace ZIPs, action JSONL, PO traces, source definitions, primary-boundary and final database values, response metadata, fault effects, exclusions and full repository histories. The SQLite file is the final database artifact; phase oracle reads are retained in each run JSON. `collection.log` retains stdout. `analyze` checks every injection's effect and all source hashes, then derives CSV, rate denominators, Wilson intervals and paired tests from raw records. A structural rejection on a valid UI is a false rejection, even when fallback recovers. Replay success requires a reported success and correct database state before fallback. Task completion requires both reported completion and final database correctness.

Failure-detection rates include uncertainty abstention in the persistence condition. Quarantine precision concerns **global definition quarantine**: every learned source is healthy, so each global quarantine is a false positive. C has no global quarantines and therefore an undefined precision denominator; zero quarantines cannot demonstrate sensitivity to defective definitions. Scoped exclusions are reported separately. Timing includes instrumentation, browser work, replay and fallback; it excludes initial learning, database reset and browser navigation.
