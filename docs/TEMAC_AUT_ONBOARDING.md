# TEMAC AUT Onboarding Notes

Last updated: 2026-05-25

This note tracks which TEMAC/WebRLED subjects we can run, which compose files we found, and what remains before the runs are fair coverage experiments.

## Current Target Status

| AUT | Domain | Source found | Local compose candidate | Coverage status | Launcher status |
| --- | --- | --- | --- | --- | --- |
| Realworld | Blog | local `realworld.tar` image (`cypress-realworld-app`) | `docker/temac_candidates/realworld_candidate_3203.yml` | browser `window.__coverage__` merged with backend Istanbul proxy on `3210` | comparable runnable |
| 4gaBoards | Collaboration | `https://github.com/RARgames/4gaBoards` | `docker/temac_candidates/4gaboards_candidate_3200.yml` | experimental V8 Inspector adapter on `3205`; final Istanbul/c8 harness pending | experimental runnable |
| TimeOff | Attendance | already packaged locally | `docker/timeoff_management_with_coverage_3001.yml` | Istanbul endpoint ready | runnable |
| Gadael | Management | npm `gadael@0.1.4` over runnable upstream image | `docker/temac_candidates/gadael_candidate_3201.yml` | fixed-denominator Istanbul source instrumentation for Node server on `3206`; local SMTP sink; browser Angular source excluded | version-aligned runnable, scoped metric |
| ParaBank | Finance | `https://hub.docker.com/r/parasoft/parabank` | `docker/temac_candidates/parabank_candidate_3202.yml` | JaCoCo tcpserver exposed through HTTP adapter on `3209` with fixed class denominator | comparable runnable |
| Agilefant | Management | local `agilefant-3.5.4.zip` WAR package | `docker/temac_candidates/agilefant_candidate_3204.yml` | JaCoCo tcpserver exposed through HTTP adapter on `3211` with fixed class denominator | comparable runnable |

4gaBoards remains an experimental V8 coverage target. Gadael is selectable with a fixed-denominator Istanbul endpoint for its Node server source and remains scoped to `server-source-only`; its browser-side Angular source is still outside the collected scope.

Realworld now merges browser and backend Istanbul coverage into a single fixed run-time payload, which removed the earlier false `backend-only` ceiling. ParaBank and Agilefant both expose fixed-denominator JaCoCo coverage across their deployed Java webapp classes and are treated as comparable server-rendered targets.

## Coverage Collector Feasibility

Our existing collector can be reused if each AUT exposes a compatible endpoint.

Current collector contract:

- `GET /coverage/object` returns an Istanbul-shaped object keyed by filename.
- Statement counters live under `s`.
- Branch counters live under `b`.
- Optional `GET /coverage/reset` resets counters before a run.

What that means per stack:

- JavaScript/TypeScript apps can use the current collector directly after adding `nyc`/`c8` instrumentation and a small HTTP endpoint that returns `global.__coverage__`.
- Java/Tomcat apps need the same pattern as PetClinic: JaCoCo agent plus an adapter that emits Istanbul-shaped statement/branch vectors.
- PHP apps can follow the Faveo/phpMyAdmin adapter pattern: Xdebug payload converted into Istanbul-shaped coverage.

So the blocker is not the collector. The blocker is per-AUT instrumentation and a resettable coverage endpoint.

## Reusable Collection Paths

### Experimental In-Process V8 Coverage

Added shared Node preload:

- `docker/node_v8_coverage_register.js`

Compose integration:

- 4gaBoards app gets `NODE_OPTIONS=--require /app/coverage/node_v8_coverage_register.js`.
- 4gaBoards exposes coverage on host port `3205`.

Endpoint behavior:

- The preload runs inside the Node app process and starts V8 precise coverage before the application handles requests.
- `GET /coverage/reset` restarts V8 precise coverage counters.
- `GET /coverage/object` calls `Profiler.takePreciseCoverage`, converts V8 function/range counters into Istanbul-shaped `s` and `b` maps, then returns that to the existing collector.
- `GET /health` verifies that the in-process endpoint is alive.
- Candidate compose files set `V8_COVERAGE_INCLUDE=app/` to keep Node runtime internals out of the denominator.

Fallback adapter kept for later:

- `docker/v8_coverage_adapter.py`
- This external Inspector adapter is useful when preloading is impossible, but the in-process preload is preferred because it starts coverage before app code runs and avoids multi-target inspector drift.

Limitations:

- This is range/function coverage mapped into Istanbul shape, not full source-level Istanbul instrumentation.
- Files that are never loaded by Node will not appear in the denominator.
- These runs are useful for development and trend checks, but should not be reported as TEMAC-equivalent line coverage.

### Gadael Fixed Server-Source Instrumentation - 2026-05-25

Gadael no longer uses the V8 range adapter. Its image includes `istanbul@0.4.5`, so the compose mounts:

- `docker/gadael_source_coverage_register.js`

Behavior:

- `NODE_OPTIONS=--require /app/coverage/gadael_source_coverage_register.js` installs an Istanbul require hook before `app.js` loads.
- The preload instruments the production Node source universe under `app.js`, `config.js`, `models.js`, `api/`, `modules/`, `rest/`, and `schema/`.
- It creates zero-count coverage records for every source file before exploration and exposes them at `GET /coverage/object`.
- `GET /coverage/reset` clears counters in place, preserving references held by already-loaded instrumented modules.
- `GET /health` reports the denominator and scope.

Validation on the image and real compose startup:

| Metric | Old V8 run (`20260525_1622`) | Source instrumentation |
| --- | ---: | ---: |
| Files | execution-dependent | `250` |
| Statements/line-vector entries | `49` | `8981` |
| Branch outcomes | `21` | `2762` |
| Skipped instrumentable files | unknown | `0` |

The denominator stayed exactly `250 / 8981 / 2762` before and after HTTP interactions in the running compose. After `/coverage/reset`, a read-only request to `/rest/anonymous/createfirstadmin` increased covered statements from `0` to `70` without changing that denominator. This fixes the false `100%` problem for the server-side metric.

### 4gaBoards

Final benchmark-grade path:

1. Build a coverage image from the upstream image or source tree.
2. Start the Node process under `nyc` or `c8`.
3. Add a tiny endpoint that returns `global.__coverage__` as `/coverage/object`.
4. Add `/coverage/reset` that clears counters without restarting the container.
5. Set `coverage_port` in `AUTS` only after that endpoint is stable.

Why this should fit:

- The current `IstanbulHttpCoverageCollector` already consumes Istanbul-shaped JS coverage.
- TimeOff, NodeBB, KeystoneJS, and MERN already use this shape.

Risk:

- If the public image is minified/bundled or does not ship source maps, coverage may be technically collectable but less meaningful.
- If the app is mostly client-rendered, server-side Istanbul alone may undercount real UI behavior. In that case we need browser-side coverage collection or a combined adapter.

### Gadael

Current path:

1. The Node server source is instrumented with a fixed Istanbul denominator.
2. The minimal bootstrap login can exercise authenticated routes without adding application business fixtures.
3. Results must be labelled `server-source-only`.
4. Before a TEMAC-equivalent claim, confirm the paper's Gadael coverage scope or add a browser-side Angular collector and define the combined denominator.

Immediate launcher behavior:

- Both `4gaboards` and `gadael` are selectable targets.
- 4gaBoards sets `ISTANBUL_COVERAGE_URL` to its experimental V8 adapter port.
- Gadael sets it to a source-instrumented server endpoint with a fixed denominator.
- `run_aiguide_python.sh` consumes both through the existing Istanbul collector contract, while launcher metadata exposes their different metric scopes.

Validation notes:

- 4gaBoards: preload endpoint starts and responds. After `/coverage/reset`, the payload can be `{}` until the agent performs app interactions, because startup coverage is intentionally cleared.
- Gadael: Mongo env must use `DB_HOST=mongodb:27017/` and `DB_NAME=gadael`; `mongodb.uri` was not recognized by this image. The source-instrumented endpoint now returns a stable server payload.

## TEMAC Experiment Method Summary

TEMAC evaluates on six WebRLED subjects: Realworld, 4gaBoards, TimeOff, Gadael, ParaBank, and Agilefant.

Key setup details to mirror or report as a difference:

- One-hour total budget.
- First 30 minutes are broad AWGT exploration.
- TEMAC switches to LLM agents after the 30-minute mark when coverage has typically stagnated.
- Baselines use a fixed 2000 ms interval between actions and the same login scripts.
- Each experiment is repeated three times and reported as an average.
- The metric is line coverage.
- TEMAC repackages the WebRLED Docker images to provide coverage reports.
- The knowledge base contains state descriptions, state transitions, per-file coverage, and app-specific knowledge.
- Their coverage-report component uses the 50 lowest-coverage files to guide task generation.
- Their task execution uses a Navigator to pick a key state/path, then a planner/actor split to execute the task.

Important comparison caveat for us:

- Our 30-minute runs are stricter than TEMAC's one-hour protocol.
- Our current system interleaves BFS/frontier exploration and tool calls online, while TEMAC has a clearer offline phase boundary: 30-minute exploration, knowledge-base construction, then task execution.
- TEMAC excludes knowledge-base construction time from evaluation, while our online planning/tool time is currently counted unless we explicitly separate it.

## Onboarding Plan

1. Keep coverage-pending targets marked as smoke-only in `AUTS`.
2. For each smoke target, verify the app boots and login/seed data exists.
3. Add a coverage endpoint that satisfies the current collector contract.
4. Mark `coverage_ready=true` only after both health and coverage checks pass.
5. Add a 10-minute smoke profile before any 30-minute comparison.
6. Record whether the run follows TEMAC's one-hour method or our stricter 30-minute method.

## Next Concrete Targets

1. 4gaBoards first.
   It is JS-based and already has an official compose. This is the closest fit for our Istanbul collector.

2. ParaBank second.
   Official image exists, and our PetClinic adapter gives us a clear Java coverage template.

3. Gadael server metric is now available.
   The remaining work is browser-source collection or an explicit scope match to the benchmark.

4. Realworld and Agilefant are now both runnable locally.
   Remaining work is strategy quality, not packaging.
