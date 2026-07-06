# 2026-06-20 RealWorld 1-Minute Early Exit Fix

## Symptom

Latest failing run:

- `results/20260620/realworld/20260620_0242_realworld_role-value_2m_62.3-48.3`

Observed behavior:

- login bootstrap succeeded
- agent terminated around 70 seconds
- `termination_reason=blank_frontend_no_actionables`
- authenticated routes such as `/public/dashboard` and `/panel` rendered as blank pages
- browser runtime issues showed repeated `requestfailed:script net::ERR_INSUFFICIENT_RESOURCES`

This was not an auth failure and not a coverage-collection failure. Coverage was still reported honestly, but exploration was poisoned by a false "authenticated route is usable" judgment.

## Root Cause

`strategies/blackbox_login.py` accepted RealWorld browser-API login as successful if the page:

- was not obviously a login page
- was not obviously an error page

That was too weak. Blank SPA routes like `/public/dashboard` could still pass this check, so the agent treated a white screen as a valid authenticated landing page.

## Fix

1. Tightened RealWorld authenticated verify paths to known-good in-app routes:
   - `/`
   - `/personal`
   - `/contacts`
   - `/bankaccounts`
   - `/notifications`
   - `/user/settings`
   - `/transaction/new`
   - `/bankaccounts/new`
2. Removed legacy generic verify routes from the RealWorld path list:
   - `/public/dashboard`
   - `/panel`
3. Added a meaningful-surface guard so browser-API login only succeeds when the destination page has visible UI or real text content, not just a non-login blank shell.

## Verification

Focused tests passed:

- `tests/test_realworld_hidden_form_guard.py`
- `tests/test_parabank_login_and_jacoco.py`
- `tests/test_parallel_launcher.py -k realworld`

Short verification run:

- command:
  - `python parallel_launcher.py realworld --launch-mode sequential --profile role-value --rule-min 2 --planning-min 1 --deep-min 0 --max-steps 120 --refresh-sec 15`
- run:
  - `results/20260620/realworld/20260620_0306_realworld_role-value`
- outcome:
  - survived well past the previous 1-minute failure point
  - reached `84.96%` line / `72.24%` branch
  - exited normally with `exit=0`

## Takeaway

This was an auth-correctness / login-verification regression, not an exploration-policy regression. RealWorld should now stop treating blank authenticated routes as successful login landings.
