# 2026-06-10 4gaBoards Launcher Coverage Fix

## Symptom

- `4gaboards` runs sometimes ended as `0m_0-0`.
- Launcher showed no live coverage even though `4gaboards` is configured as a comparable white-box AUT.

## Root Cause

- The run was using the correct comparable metadata:
  - `AUT_COVERAGE_EXPERIMENTAL=0`
  - `AUT_BENCHMARK_COMPARABLE=1`
  - `ISTANBUL_COVERAGE_URL=http://localhost:3205`
- But the container was stuck in a restart loop, so `http://localhost:3205/coverage/object` was unavailable.
- Container logs showed the startup failure:
  - `/app/coverage/agentoccam_db_init.js` tried `require("knex")`
  - Node resolved modules relative to `/app/coverage`
  - `knex` actually lives under `/app/server/node_modules`

## Fix

1. `docker/4gaboards_db_init.js`
   - Resolve package imports from `/app/server/package.json` via `createRequire(...)`
   - Load `knex` from the server package root
   - Resolve the knexfile from the server tree explicitly

2. `launcher.py`
   - When no coverage data is available and a comparable AUT coverage endpoint is down, show `Unavailable [DOWN]` instead of a silent `— %`

3. `run_aiguide_python.sh`
   - Start candidate AUTs through `AUT_COMPOSE_FILE` instead of falling back to single-container `docker run`
   - Remove stale same-name app containers before `docker compose up` so failed old launches do not block recovery

4. `main.py`
   - Results directory suffix now keeps one decimal place for line/branch coverage
   - This avoids misleading names like `_1m_0-0` when coverage is actually non-zero but still below 0.5%

## Expected Result

- `4gaboards` container should stay up
- `POST /coverage/reset` and `GET /coverage/object` should respond on port `3205`
- Launcher should observe live coverage normally
- If the endpoint goes down again, launcher should surface that state clearly
