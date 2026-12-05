# Production Context-Aware PO evaluation

A = original memory, B = frozen strict PO, C = current Context-Aware PO. All arms
run `main.run` with the same task strategy, original memory fallback, live Observer,
TaskOrchestrator/PlanTree, resource pool, Sitemap, browser Executor and feedback.
The runtime policy is explicitly selected by `PO_RUNTIME_POLICY`; defaults remain
Context-Aware. The strict implementation is imported from the retained baseline,
without edits. The five policy/memory source hashes are checked against git HEAD.

Prerequisites: project Python environment, Docker daemon, installed Playwright
Chromium, and `agentoccam/4gaboards:3.1.9-coverage` and `postgres:16-alpine` images.
The runner creates disposable resources and never resets existing benchmark containers.

```sh
.venv/bin/python -m experiments.full_agent_context_po.evaluate \
  --output /tmp/full-context --trials 10 --seed 20261204
.venv/bin/python -m experiments.full_agent_context_po.analyze \
  /tmp/full-context --report RESULT.md
```

A diagnostic run uses `--pilot --trials 1`; pilot data is rejected by confirmatory
analysis. Use a unique `--prefix` and free `--port` for each concurrent process.
`--docker` accepts an explicit executable path, including Docker Desktop's CLI.

For faster collection, three processes may evaluate disjoint scenario subsets.
Give each `--shared-fixture PATH` pointing to the same previously retained directory
containing `seed.json` and `initial-database.sql.gz`. Each restores the identical
SQL bytes to its own disposable database before every group; the runner rewrites
only task starting origins to its local port. For example split conditions as:

- control, dom_structure, equivalent_role_name
- selector_change, missing_option, persistence_failure
- action_failure, partial_execution, postcondition_failure

Each shard uses `--trials 10`. Merge and audit before reporting:

```sh
.venv/bin/python -m experiments.full_agent_context_po.combine \
  --output /tmp/combined /tmp/shard1 /tmp/shard2 /tmp/shard3
.venv/bin/python -m experiments.full_agent_context_po.analyze \
  /tmp/combined --report RESULT.md
```

`primary-boundary.json` is captured before releasing transient faults or running
fallback. `Alpha/Beta-database.json` are independent PostgreSQL reads, not UI
inferences. The application persistence adapter reads the normal authenticated
server API; it cannot access the evaluation SQL oracle. `browser-trace.zip` contains
native Playwright traces. `po/` retains generated definitions, source traces,
replay validation, failures and scoped exclusions. Per-run events include actual
planner plans, browser/executor actions, observations, resources, Sitemap updates,
status feedback, sanitized Socket.IO routes and provider-reported token usage.

The equivalent-role condition changes the portal role only. Semantic title/name
formatting is retained in the previous component experiment, rather than quietly
changing the production observer's exact goal-discovery contract. The real option
attribute fault can also alter interactive shape and is allowed to reject under
the unchanged current policy. Optimistic persistence intercepts the real Sails
Socket.IO mutation and fabricates its acknowledgement without forwarding the write.

Metrics use primary reported success AND pre-fallback SQL correctness. A memory
reuse is never a PO reuse. Full-task completion requires both phases to report
success and both SQL checks to pass. Failed replay followed by recovery remains
failed PO reuse. Undefined denominators and zero global quarantines are N/A.
Audit failure stops the report; it never replaces real 4gaBoards with a local AUT.

The retained report adds metric/validation notes after generated tables. To reproduce
that final document, append the retained notes after running the analyzer:

```sh
cat docs/experiments/full_agent_context_po/report-notes.md >> RESULT.md
```

The final regression suite and evidence audit are recorded under
`docs/experiments/full_agent_context_po/validation.json` and `raw/evidence-audit.json`.
The stopped treatment-coupled fallback collection remains excluded under `pilots/`.
