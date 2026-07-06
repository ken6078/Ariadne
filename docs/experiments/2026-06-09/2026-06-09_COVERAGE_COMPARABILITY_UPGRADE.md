# 2026-06-09 Coverage Comparability Upgrade

## Goal

Upgrade the TEMAC AUT coverage pipeline so every target uses an honest, benchmark-facing notion of code coverage instead of mixing:

- backend-only payloads
- synthetic V8 ranges
- server-only source metrics
- whole-app browser + server metrics

## What Changed

### 1. Raw Istanbul merge became the system baseline

The coverage tracker no longer relies only on flattened bool vectors for whitebox union.

Updated:

- `agent_framework/line_branch_coverage.py`
- `agent_framework/blackbox_coverage.py`
- `main.py`

Key effects:

- wrapped payloads like `{"coverage": {...}}` are normalized
- raw Istanbul file-maps can be merged safely
- browser `window.__coverage__` can be merged with server HTTP coverage without index drift

### 2. Realworld is now treated as comparable

`realworld` was previously capped at `backend-only`.

After browser coverage merge support, a short validation run showed:

- AUT live backend coverage: about `54.1% / 42.9%`
- final agent merged coverage: `74.93% / 62.15%`

This demonstrated that browser-side coverage was actually being captured and merged into the final result.

Updated metadata:

- `launcher.py`
- `docs/TEMAC_AUT_ONBOARDING.md`

New status:

- `realworld`: `comparable`

### 3. 4gaBoards source-based harness was implemented

The old 4gaBoards setup was intentionally disabled from benchmark comparison because it depended on synthetic V8 range coverage.

Implemented a replacement path:

- source-built Docker image: `docker/4gaboards/Dockerfile`
- start script: `docker/4gaboards/start.sh`
- source-based server preload: `docker/4gaboards_source_coverage_register.js`
- browser-side reporter: `AUTZIPS/extracted/4gaBoards/4gaBoards/client/public/coverage-browser-reporter.js`
- browser babel instrumentation gate:
  `AUTZIPS/extracted/4gaBoards/4gaBoards/client/config/webpack.config.js`
- compose updated:
  `docker/temac_candidates/4gaboards_candidate_3200.yml`

Design:

- server source is instrumented before runtime
- client bundle is instrumented at build time via `babel-plugin-istanbul`
- browser coverage is posted back to `/coverage/browser`
- `/coverage/object` returns merged browser + server coverage

Intended new status:

- `4gaboards`: `comparable`

### 4. Gadael full-app instrumentation path was implemented

The old Gadael setup only measured Node server source and explicitly excluded Angular/browser code.

Extended:

- `docker/gadael_source_coverage_register.js`

New behavior:

- server source still uses fixed-denominator preload instrumentation
- browser-side `public/js/*.js` assets are instrumented in place at container startup
- a browser reporter script is injected into `public/index.html` and `public/index-dev.html`
- browser coverage is posted to `/coverage/browser`
- `/coverage/object` now merges server coverage with browser coverage and browser baselines

Intended new status:

- `gadael`: `comparable`

## Metadata Status After This Change

Updated in `launcher.py`:

- `realworld`: `comparable`
- `4gaboards`: `comparable`
- `timeoff`: `comparable`
- `gadael`: `comparable`
- `parabank`: `comparable`
- `agilefant`: `comparable`

This also updates launcher trust-tier outputs and batch grouping expectations.

## Local Validation Completed

Passed locally:

- `pytest -q aiguide_standalone/tests/test_parallel_launcher.py aiguide_standalone/tests/test_realworld_adapter.py aiguide_standalone/tests/test_blackbox_coverage_tracker.py aiguide_standalone/tests/test_istanbul_payload_normalization.py`
- result: `36 passed`

Also passed:

- `python -m py_compile` for the modified Python modules
- `bash -n docker/4gaboards/start.sh`

## External Validation Status

`realworld` was externally re-validated successfully and is the strongest confirmed upgrade in this batch.

However, final Docker smoke validation for the new:

- `4gaboards` source-built comparable harness
- `gadael` browser-merged comparable harness

was blocked by the current platform escalation/usage limit while attempting additional `parallel_launcher.py` runs.

So the current state is:

- implementation: done
- local tests: green
- external smoke confirmation:
  - `realworld`: confirmed
  - `4gaboards`: pending one external smoke run
  - `gadael`: pending one external smoke run after the browser merge upgrade

## Recommended Next Verification

Once escalated Docker execution is available again, run:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
/home/maple/ana/bin/python parallel_launcher.py 4gaboards --profile role-value --rule-min 1 --planning-min 0 --deep-min 0 --max-steps 20
/home/maple/ana/bin/python parallel_launcher.py gadael --profile role-value --rule-min 1 --planning-min 0 --deep-min 0 --max-steps 20
```

Expected confirmation signal:

- trust tier should stay `COMP`
- final agent coverage should exceed pure server-only live endpoint values for browser-merged targets
- `coverage.json` should report `coverage_trust.tier = "comparable"`

## Files Touched

- `agent_framework/line_branch_coverage.py`
- `agent_framework/blackbox_coverage.py`
- `main.py`
- `launcher.py`
- `docker/gadael_source_coverage_register.js`
- `docker/4gaboards_source_coverage_register.js`
- `docker/4gaboards/Dockerfile`
- `docker/4gaboards/start.sh`
- `docker/4gaboards_db_init.js`
- `docker/temac_candidates/4gaboards_candidate_3200.yml`
- `AUTZIPS/extracted/4gaBoards/4gaBoards/client/config/webpack.config.js`
- `AUTZIPS/extracted/4gaBoards/4gaBoards/client/public/index.html`
- `AUTZIPS/extracted/4gaBoards/4gaBoards/client/public/coverage-browser-reporter.js`
- `docs/TEMAC_AUT_ONBOARDING.md`
- `tests/test_parallel_launcher.py`
