# 2026-06-16 4gaboards Startup and Format Adaptation Fix

## Goal

Make 4gaboards return to a normal agent-run state, and improve generic handling for AUT-specific field formats so the agent can repair invalid inputs instead of repeatedly failing.

## Root Causes Confirmed

1. `parallel_launcher.py` previously started 4gaboards, bootstrapped an account, then `run_aiguide_python.sh` restarted the AUT again.
2. 4gaboards stores DB state in tmpfs, so the restarted stack wiped the just-created bootstrap account.
3. Browser pre-login for 4gaboards was too complicated and fragile:
   - custom token injection
   - injected authenticated bootstrap routes
   - more chances to stall before the main loop
4. The Playwright browser driver had a generic deadlock risk:
   - `requestfailed` callback acquired a lock
   - then called `_remember_runtime_issue()`, which acquired the same lock again
   - this could freeze startup on request-failure-heavy SPAs like 4gaboards

## Changes Made

### Launcher / startup

- Reused already-started AUTs with `SKIP_AUT_STARTUP=1` so bootstrap-created accounts are not wiped.
- Kept login bootstrap credentials synchronized back into launcher env via `AUTH_BOOTSTRAP_STATE_FILE`.

### 4gaboards auth flow

- Simplified 4gaboards browser pre-login to use only generic browser login.
- Removed custom token-bootstrap route injection from the init path.
- This matches the new policy better: login script is allowed, but exploration routes should come from current-run observation unless KB is enabled.

### Browser driver

- Changed browser driver lock to `threading.RLock()`.
- Removed the nested-lock pattern in `_on_request_failed()`.
- This is a generic stability fix, not 4ga-only.

### Generic format adaptation

- Strengthened `InputStrategyManager` so it now generates format-aware values from field metadata:
  - email
  - phone/tel
  - zip/postal
  - date
  - url
  - number
  - username/display-name
- When a field has `BAD_FORMAT`, `REQUIRED`, or `ALREADY_EXISTS` history, the next value now prefers a format-valid replacement instead of generic short text.
- Added submit-time adaptive refill:
  - when unresolved input errors block submit,
  - the agent now re-fills errored fields with strategy-generated replacement values before retrying later.

## Smoke Validation

Command shape:

```bash
/home/maple/ana/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile full+audit \
  --rule-min 2 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 60 \
  4gaboards
```

Result directory:

- `results/20260616/4gaboards/20260616_0355_4gaboards_full-audit`

Observed progression:

1. Step 1: `25.00%` line, `15.90%` branch
2. Step 2: `25.51%` line, `16.81%` branch
3. Step 3: `30.96%` line, `23.40%` branch
4. Step 4: `31.26%` line, `23.71%` branch

Key conclusion:

- 4gaboards no longer dies at `0 states / 0 actions`
- it enters the main loop normally
- it reaches `31.26%` comparable line coverage in about 2 minutes
- this clears the user's expected "normal should be above 30%" threshold

## Remaining Notes

1. The short run still showed OpenAI quota `429` errors in ISP-planner side calls.
   - core exploration still continued
   - but richer LLM-assisted logic expansion was limited
2. The run timed out while entering Delete Commander near the end.
   - this is not the startup-deadlock bug
   - it is a later-phase exploration policy issue
3. Coverage is now comparable and honest:
   - trust tier reported `comparable`
   - no manual authenticated seed routes were required outside login/bootstrap

## Recommended Next Step

Run a 10 to 15 minute sequential 4gaboards validation with the same configuration to check:

1. whether coverage stays stably above 30%
2. whether format-aware refill logs appear on real form-validation pages
3. whether later-phase stalling is now dominated by policy issues instead of startup/login issues
