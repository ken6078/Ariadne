# Real form generalization

See [selection](../../docs/experiments/form_po/SELECTION.md) written before
implementation and [architecture](../../docs/experiments/form_po/ARCHITECTURE.md).

```sh
.venv/bin/python -m experiments.form_po.evaluate \
  --output /tmp/forms --trials 10 --seed 20261205
```

Docker and local images `agentoccam/4gaboards:3.1.9-coverage` and
`postgres:16-alpine`, the project environment and Playwright Chromium are required.
Only disposable containers created by this runner are reset/removed. Never point
it at a preexisting application database. `--pilot --trials 1` excludes diagnostics.
Shards can use disjoint `--scenarios`, different `--port` and `--prefix`, and a
shared `--shared-fixture` containing seed.json and initial-database.sql.gz.
Combine/audit before drawing conclusions; each condition needs all A/B/C/D arms
and at least ten matched trial IDs. Every shard must share execution source hashes
and SQL snapshot hash. Record all analysis changes separately from frozen workers.

Every arm runs `main.run`. No Playwright exploration script replaces the agent.
Native browser traces, raw trace windows, actions.jsonl, generated definitions,
reuse history, planner/observer/executor/feedback events, API readbacks and SQL
boundaries are retained. Credentials are not serialized in run configuration.
Timing excludes database restoration; task timing and browser actions are captured
separately for cold and warm. Browser API calls do not include JavaScript evaluations.
Provider usage is instrumented; rules-only runs should have zero LLM usage.
