# 4gaBoards application exploration assessment

This runner uses production `main.run`. It adds passive evidence capture and
supplies initial authentication and route entry points. It does not provide
component interaction scripts or modify production PO generation/matching.
The source and browser inventories are in
`docs/experiments/application_exploration/`.

Use the repository `.venv`, local Docker, Playwright Chromium, and the existing
`agentoccam/4gaboards:3.1.9-coverage` / `postgres:16-alpine` images. All application
writes are confined to an independently named disposable stack. Existing
containers, including the application's port-3200 stack, are never adopted.
External browser requests are blocked. Google OAuth and remote integrations
are consequently outside functional validation.

```sh
.venv/bin/python -m experiments.application_exploration.prepare \
  --output /tmp/4ga-assessment --port 3310 --prefix assessment-reproduction
.venv/bin/python -m experiments.application_exploration.run \
  --output /tmp/4ga-assessment --phase natural-context --minutes 3 --steps 80 --po
.venv/bin/python -m experiments.application_exploration.matrix \
  --output /tmp/4ga-assessment --steps 8
```

For an exact retained SQL fixture, pass `--restore-fixture
/path/to/docs/experiments/application_exploration/raw` to `prepare`, and choose
an unused output directory, resource prefix and port. The port plus five must
also be free. Each phase restores the initial database and creates an empty
browser context, component memory, knowledge directory and PO repository.
Record `seed.json` IDs when entering a board/card directly:

```sh
.venv/bin/python -m experiments.application_exploration.run \
  --output /tmp/4ga-assessment --phase manager-card --role manager \
  --path /cards/REPLACE_WITH_SEED_CARD_ID --minutes 2 --steps 30 --po
.venv/bin/python -m experiments.application_exploration.run \
  --output /tmp/4ga-assessment --phase manager-board --role manager \
  --path /boards/REPLACE_WITH_SEED_BOARD_ID --minutes 2 --steps 30 --po
.venv/bin/python -m experiments.application_exploration.run \
  --output /tmp/4ga-assessment --phase baseline-root --minutes 1 --steps 8
.venv/bin/python -m experiments.application_exploration.analyze /tmp/4ga-assessment
.venv/bin/python -m experiments.application_exploration.workflows /tmp/4ga-assessment
.venv/bin/python -m experiments.application_exploration.candidates /tmp/4ga-assessment
.venv/bin/python -m experiments.application_exploration.report /tmp/4ga-assessment
.venv/bin/python -m experiments.application_exploration.check_sources /tmp/4ga-assessment
.venv/bin/python -m experiments.application_exploration.audit /tmp/4ga-assessment
.venv/bin/python -m experiments.application_exploration.cleanup /tmp/4ga-assessment
```

`--po` explicitly enables the existing `PO_TRACE_ENABLED`,
`PO_GENERATION_ENABLED`, `PO_REUSE_ENABLED`, and `PO_RUNTIME_POLICY=context`.
Without it, all PO flags are off. Production defaults and policy selection are
unchanged. Manager phases demote only the disposable fixture account; its project
manager and board editor memberships remain. Anonymous phases omit initial auth.
The fixture login is `po-evaluation@selab.test` / `Evaluation!234`.

The matrix covers all 15 source UI route patterns and the catch-all. These are
**route-seeded exploration runs**, reported separately from natural discovery.
The `/settings` route redirects to profile, so there are 14 independently
renderable main pages. The Google callback constant is not an explicit React
route. Each phase runs at most the requested main-loop step/time budget; an
in-progress strategy or normal teardown can exceed that time. The outer runner
records timeout termination rather than claiming completion.

Evidence includes native browser trace ZIPs, screenshot states, complete visible
control inventories, executor goals/parameters, public browser API attempts,
HTTP results, Socket.IO requests and acknowledgements, production Sitemap,
PlanTree, workflow feedback, memory events, browser/server source coverage and
independent SQL reads. Direct JavaScript strategy actions are present in native
traces, not silently treated as clicks. Raw evidence contains disposable test
input values and stays locally ignored by Git.

`analyze`, `workflows`, `candidates`, and `report` rebuild the inventories and report from retained evidence. `analyze` deterministically rebuilds `PAGE_INVENTORY.md`,
`COMPONENT_INVENTORY.md`, and machine-readable inventories/metrics. Curated
workflow, PO candidate and assessment reports require evidence review; they must
be refreshed after any new run. `audit` checks trace ZIP integrity, snapshot
references, required production artifacts, phase exits and production source
hashes. It retains a SHA-256 manifest of local artifacts.

Coverage definitions:

- Page coverage: rendered source pages / 14; aliases excluded.
- Route coverage: source routes requested or rendered / 15; requesting does not
  prove correct rendering. The page inventory distinguishes these states.
- Interactive component coverage: explicit UI-postcondition validations / observed
  semantic component identities. Total application denominator is unknown.
- Action coverage: the same conservative primary-interaction proxy; API attempt
  success is reported separately. Exhaustive action-space coverage is unknown.
- Navigation coverage: traversed visible internal-link edges / discovered visible
  internal-link edges. Buttons and hidden states make the full denominator unknown.
- Workflow completion: observed multi-step traces passing their declared UI and
  persistence criteria / all observed mutation and submit workflow groups, with unknown outcomes withheld from completion credit. Intermediate server ACKs
  alone do not establish final durable completion.
- PO count: accepted generated definitions. Replay success/fallback rates require
  actual replay attempts; zero attempts produces N/A, never 100% or 0%.

Fixture, code hashes, configuration and budgets are reproducible. Exact action
order and generated strings are not promised: the unchanged production agent
uses time/UUID-based values and state-dependent policies. This is a bounded
assessment benchmark, not a confirmatory randomized effectiveness experiment.
