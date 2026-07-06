# Gadael False-Login Fix And Memory Validation

Date: 2026-06-29

## Summary

This round addressed two concrete Gadael failure modes:

1. role/auth drift between account/admin scopes
2. false `LOGIN_FORM` classification on business edit forms such as `#/admin/user-edit`

Result:

- The false-login classification was fixed.
- Role-aware re-auth now prefers the current role's vault credential.
- A new Gadael scope-drift escape guard was added.
- However, live validation still showed dangerous memory growth, so a full 1-hour verification was not safe to continue on this machine.

The honest conclusion is:

> The logic/pathology got better, but the freeze-risk is not yet solved.

## Code Changes

Files changed:

- `aiguide_standalone/main.py`
- `aiguide_standalone/tests/test_gadael_role_workflow_targets.py`

Main changes:

1. Added Gadael role-scope drift escape:
   - `_maybe_escape_gadael_role_scope_drift`
   - recovers when current role and route scope disagree
   - queues safe same-role recovery routes

2. Added role-preferred re-auth credential resolution:
   - `_preferred_reauth_credentials`
   - prefers current role vault secret before generic admin/stored fallback

3. Added false-login normalization:
   - `_normalize_aut_false_login_form`
   - converts Gadael business edit pages from `LOGIN_FORM` to `GENERIC_FORM`
   - currently targets routes such as:
     - `#/admin/user-edit`
     - `#/admin/department-edit`
     - `#/admin/invitation-edit`
     - `#/account/requests/absence-edit`

4. Applied the normalization in the main run loop and supervisor post-observe path.

## Unit Verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam:/home/maple/AgentOccam/aiguide_standalone \
pytest -q aiguide_standalone/tests/test_gadael_role_workflow_targets.py -q

PYTHONPATH=/home/maple/AgentOccam:/home/maple/AgentOccam/aiguide_standalone \
pytest -q aiguide_standalone/tests/test_bfs_temac.py -q -k "gadael_admin_user_guard or productive_target_activation_urgency_uses_gadael_role_seed"
```

Result:

- `test_gadael_role_workflow_targets.py`: pass
- targeted Gadael tests in `test_bfs_temac.py`: pass

## Live Validation A: 1-Hour Role-Value Attempt

Command:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
source /home/maple/AgentOccam/key.sh
/home/maple/AgentOccam/.venv/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 30 \
  --planning-min 30 \
  --deep-min 0 \
  --max-steps 3000 \
  --refresh-sec 30 \
  --group-id verify_gadael_role_value_fix_20260629 \
  gadael
```

Artifacts:

- Run dir: `results/20260629/gadael/20260629_0335_gadael_role-value`
- Monitor group: `parallel_runs/verify_gadael_role_value_fix_20260629`
- Memory log: `tmp_run_logs/verify_gadael_role_value_fix_20260629_gadael/memory_samples.log`

Observed before manual abort:

- Final observed coverage before stop: `38.07%` line, `20.40%` branch
- Elapsed: about `6m02s`
- Important live issue:
  - `#/admin/user-edit` was still repeatedly observed as `LOGIN_FORM`
  - run log showed repeated revisits around `/admin/users` <-> `/admin/user-edit`

Memory evidence near abort:

- `2026-06-29T03:41:42+08:00`
  - process A RSS: `1,395,584 KB`
  - process B RSS: `1,293,172 KB`

Interpretation:

- This was too close to the earlier freeze trajectory.
- The run was stopped to avoid machine lockup.

## Live Validation B: Short Smoke After False-Login Normalization

Command:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
source /home/maple/AgentOccam/key.sh
/home/maple/AgentOccam/.venv/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_false_login_fix_20260629 \
  gadael
```

Artifacts:

- Run dir: `results/20260629/gadael/20260629_0351_gadael_role-value`
- Monitor group: `parallel_runs/smoke_gadael_false_login_fix_20260629`
- Memory log: `tmp_run_logs/smoke_gadael_false_login_fix_20260629_gadael/memory_samples.log`
- Runtime log: `tmp_run_logs/smoke_gadael_false_login_fix_20260629_gadael/run_python.log`

Positive evidence:

1. `#/admin/user-edit` became `GENERIC_FORM` instead of `LOGIN_FORM`
   - see `results/20260629/gadael/20260629_0351_gadael_role-value/logs/structured_observer_history.jsonl`
   - step 2 and step 3 are both `GENERIC_FORM`

2. The run escaped the user-edit loop more structurally:
   - `GadaelAdminGuard` redirected to `#/admin/requests`
   - `P46` loop breaker fired on the normalized generic-form state instead of a fake login state

3. Coverage still moved:
   - around `3m30s`: `25.33%` line, `13.89%` branch
   - around `6m03s`: `25.55%` line, `14.10%` branch

Memory evidence remained concerning:

- `2026-06-29T03:57:56+08:00`
  - process A RSS: `1,457,708 KB`
  - process B RSS: `1,258,748 KB`

Interpretation:

- The false-login fix is real and visible in live data.
- But memory still climbs into the same danger zone within roughly 6 to 7 minutes.

## What Was Fixed vs Not Fixed

Fixed:

- Gadael admin business form no longer masquerades as a login page in the main run loop
- current-role credential preference for re-auth
- same-role recovery when route scope drifts

Not fixed:

- high memory growth during live Gadael exploration
- freeze-risk for a full 1-hour role-value run

## Decision

I did **not** continue to a fresh 1-hour validation after the second fix.

Reason:

- the smoke still climbed to about `2.7 GB` combined RSS within ~6.5 minutes
- this is too risky given the user's report that Gadael can freeze the whole machine

## Next Likely Cause

The remaining issue now looks less like role/auth logic and more like runtime/resource accumulation during heavy Gadael form exploration.

Most likely next investigation targets:

1. browser/page/context memory accumulation during repeated admin form interaction
2. screenshot / DOM snapshot / structured observer retention growth
3. repeated heavy live-DOM enrichment on the same Gadael families
4. request/runtime issue buffering that may grow without pruning

## Bottom Line

This round produced a real improvement:

- the false `LOGIN_FORM` pathology is fixed
- role-aware recovery is stronger

But the requested 1-hour `role-value` validation still cannot be honestly marked as passed, because the machine-freeze risk remains.

---

## Follow-up: Memory Safety Patch

After the findings above, a second mitigation round was added to reduce freeze risk before any new 1-hour attempt.

### New mitigations

1. Observe-state throttling in `infrastructure/browser_drivers.py`
   - added `CAPTURE_STEP_SCREENSHOTS`
   - added `STEP_SCREENSHOT_EVERY_N`
   - added `STEP_SCREENSHOT_ONLY_ON_URL_CHANGE`
   - added configurable observe wait budgets:
     - `OBSERVE_NETWORKIDLE_TIMEOUT_MS`
     - `OBSERVE_DOMCONTENTLOADED_TIMEOUT_MS`

---

## Follow-up: Productive Memory Recovery Refund

Date: 2026-06-30

After the conservative memory patch, Gadael no longer froze immediately, but it still had a bad habit:

- it could recover from memory pressure,
- still make real coverage progress,
- and then get terminated anyway because the fixed browser-rebuild budget was exhausted.

That meant the runtime guard had become safer, but still too rigid.

### New logic

This round added a small generic policy in `main.py`:

1. when `memory_guard` triggers a browser rebuild, record the current coverage as a baseline;
2. open a short refund window for the next few steps;
3. if the run shows real weighted coverage gain inside that window, refund one rebuild credit.

This is intentionally conservative:

- it does not disable memory guard;
- it does not raise the hard limit;
- it only extends runs that are still proving they are productive.

### Unit verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_error_recovery.py -q

PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_driver_navigation.py -q
```

Result:

- `test_browser_error_recovery.py`: `25 passed`
- `test_browser_driver_navigation.py`: `4 passed`

### Live validation C: first refund-enabled smoke

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_productive_refund_r2_20260629 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0001_gadael_role-value_9m_40.1-21.8`

Observed:

- final coverage reached `40.10%` line / `21.80%` branch
- run moved past the earlier `~40%` stop region
- log showed the refund firing:
  - `Refunded one rebuild credit after productive recovery at step 7`
- however the run still ended by `memory_guard` after later rebuild credits were consumed

Interpretation:

- the refund policy was real and live-triggered
- but the threshold was still too conservative for smaller later gains

### Live validation D: lower refund threshold, normal completion

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_productive_refund_r3_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0012_gadael_role-value`

Observed:

- final coverage: `39.87%` line / `21.55%` branch
- run lasted the full 10-minute window and ended with `shutdown_requested`
- it did **not** terminate by `memory_guard`
- the log showed multiple productive refunds:
  - step 6 refund: `progress Δ+0.157`
  - step 23 refund: `progress Δ+0.118`

Interpretation:

- this round successfully changed the failure mode:
  - from **premature memory_guard termination**
  - to **normal timeout / late-stage plateau**
- in other words, Gadael can now keep exploring under pressure without immediately killing the run

### Honest conclusion of this round

What improved:

- memory recovery is now productivity-aware instead of purely quota-based
- Gadael no longer has to stop early just because one productive rebuild happened "too many times"
- the run can now survive to normal timeout on this machine

What did not improve yet:

- line coverage is still below the historical `45%+` region
- this round fixed **runtime survivability**, not **late-stage target quality**

### Next bottleneck

Now that the machine-freeze / early-stop problem is softer, the main remaining issue looks like:

1. late-stage target quality decays into low-yield `Link Exploration`
2. after recovery, the run is alive but not urgent enough about high-value role/workflow follow-ups
3. coverage plateau starts before the historical target band

So the next improvement should target:

- stronger post-recovery frontier activation
- better preserved high-value follow-up queues after rebuild
- conservative urgency for productive role/workflow targets

---

## Follow-up: Post-Recovery Productive Target Activation

Date: 2026-06-30

After the rebuild-refund change, the next weakness became clearer:

- Gadael no longer died early from `memory_guard`,
- but many rebuilds still landed on `#/home`,
- and the run then spent too long climbing back toward high-value admin workflow targets.

So this round added a small generic post-recovery re-activation policy.

### New logic

When a `memory_guard` rebuild succeeds:

1. inspect preserved productive/workflow targets;
2. inject only a tiny high-score slice (`limit=1`) from trusted productive sources;
3. immediately navigate to that target if one exists;
4. if no generic productive target is good enough and the AUT is Gadael on `#/home`, fall back to the existing safe role-aware home breakout.

This keeps the change conservative:

- no memory limit was raised;
- no broad queue explosion was introduced;
- only one immediate post-recovery jump is allowed at a time.

### Code changes

Main file:

- `aiguide_standalone/main.py`

Key additions:

1. new post-recovery state in `AgentContext`
2. `_maybe_activate_post_recovery_target(...)`
3. call post-recovery activation immediately after successful `memory_guard` rebuild

### Unit verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_error_recovery.py -q

PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_driver_navigation.py -q
```

Result:

- `test_browser_error_recovery.py`: `27 passed`
- `test_browser_driver_navigation.py`: `4 passed`

### Live validation E: post-recovery activation smoke

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_post_recovery_activation_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0055_gadael_role-value`

### Observed result

- final coverage: `40.57%` line / `22.52%` branch
- termination: `shutdown_requested`
- the run completed the full 10-minute window
- it did **not** terminate by `memory_guard`

### Important live evidence

The runtime log showed the new generic re-activation firing directly after rebuild:

- step 4:
  - `PlateauWorkflow Injected 1 workflow target(s) (memory_guard:post_recovery_activation, role=admin)`
  - `RecoveryFollowup ... immediately re-activated productive target http://localhost:3201#/admin/requests`
- step 10:
  - immediate re-activation to `#/admin/users`
- step 20:
  - immediate re-activation to `#/admin/user-edit`
- step 25:
  - immediate re-activation to `#/admin/user-edit`

There was also a safe fallback case:

- step 15:
  - no strong generic target was taken
  - Gadael used the existing role-aware `/home` breakout queue instead

### Coverage effect

Compared with the previous normal-timeout smoke:

- previous normal-timeout smoke: `39.87%` line / `21.55%` branch
- this round: `40.57%` line / `22.52%` branch

This is still below the historical `45%+` region, but it is a real upward move under the same short single-AUT safety protocol.

### Memory / safety interpretation

Most importantly for machine safety:

- repeated memory pressure still happened,
- rebuilds still occurred,
- but the run kept recovering and finished by timeout instead of early guard termination.

So the current conclusion is:

> The system is now materially safer to iterate on: Gadael can stay alive under memory pressure, keep re-entering productive routes, and finish a short validation window without freezing the machine.

### Remaining bottleneck

The next limitation is no longer "memory guard stops too early."

It now looks more like:

1. post-recovery target selection is better, but still somewhat coarse;
2. the run still revisits admin CRUD families with mixed yield;
3. late-stage `Link Exploration` / low-yield continuation still dilutes the final climb.

### Next likely move

The next conservative step should be one of:

1. refine post-recovery target precision so `admin/requests` and `admin/users` outrank weaker CRUD revisits more consistently;
2. preserve a tiny "recently productive after rebuild" shortlist and reuse it before falling back to broader frontier ranking;
3. penalize repeated low-object `admin/user-edit` re-entry after a rebuild unless a new coverage or object signal appears.

---

## Follow-up: Recently Productive After Rebuild Shortlist

Date: 2026-06-30

The previous round showed a real improvement, but there was still a repeatable weakness:

- after one productive post-recovery target was found,
- later rebuilds often had to rediscover that same good target from the broader frontier again.

That made the agent safer, but still wasteful.

### New logic

This round added a tiny generic shortlist:

1. if a post-recovery target actually produces enough coverage gain to earn a rebuild refund,
2. remember that target in a short-lived productive shortlist;
3. on the next recovery, try the shortlist first before re-deriving a broader productive target set.

Guardrails:

- short TTL
- low max entries
- low max uses per remembered target
- still respects role/navigation safety
- still falls back to existing generic productive activation and safe Gadael home breakout

### Code changes

Main file:

- `aiguide_standalone/main.py`

Key additions:

1. post-recovery productive shortlist state in `AgentContext`
2. `_remember_post_recovery_productive_target(...)`
3. `_best_post_recovery_productive_target(...)`
4. post-recovery activation now tries shortlist targets before broader productive target derivation
5. productive refund now remembers the target that actually proved useful

### Unit verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_error_recovery.py -q

PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_driver_navigation.py -q
```

Result:

- `test_browser_error_recovery.py`: `28 passed`
- `test_browser_driver_navigation.py`: `4 passed`

### Live validation F: shortlist-enabled smoke

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_post_recovery_shortlist_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0114_gadael_role-value_10m_42.0-23.2`

### Observed result

- final coverage: `41.97%` line / `23.22%` branch
- termination: `shutdown_requested`
- the run completed the full 10-minute safety window
- it did **not** stop by `memory_guard`

### Important live evidence

This is the key new proof:

1. first productive recovery target was remembered:
   - `Remembered productive post-recovery target http://localhost:3201#/admin/requests`

2. later recovery reused that remembered target directly:
   - `immediately re-activated shortlist target http://localhost:3201#/admin/requests`

3. later another productive target was learned and reused:
   - remembered `#/account/requests/absence-edit`
   - then later `immediately re-activated shortlist target http://localhost:3201#/account/requests/absence-edit`

This means the new behavior is not just "recover and hope."
It is now:

- recover,
- remember what just worked,
- and spend the next rebuild on that remembered high-value route first.

### Coverage effect

Compared with the previous rounds:

| Run | Final line | Final branch | End reason |
| --- | ---: | ---: | --- |
| Post-recovery activation | `40.57%` | `22.52%` | normal timeout |
| Shortlist-enabled | `41.97%` | `23.22%` | normal timeout |

This is a meaningful short-run improvement:

- `+1.40` line
- `+0.70` branch

under the same single-AUT memory-safe protocol.

### Memory / safety interpretation

The memory story remained acceptable:

- multiple memory-guard rebuilds still happened
- the run kept recovering
- the machine-safe behavior was preserved
- the run still ended normally by timeout rather than an early guard kill

So this round improved **both**:

1. post-recovery target reuse quality
2. short-run coverage under the same safe runtime envelope

### Updated interpretation

At this point the main bottleneck is no longer "Gadael dies too early" and not merely "recovery returns to home."

It is now more specifically:

1. the shortlist helps a lot, but some remembered targets still pull the run into mixed-yield admin/account CRUD surfaces;
2. after the big jump to `41.97%`, the last few minutes plateau again;
3. the next missing ingredient is likely better discrimination between:
   - remembered targets that still have unfinished business
   - remembered targets that already paid out and should cool quickly

### Next likely move

The next conservative follow-up should be:

1. add a short "post-recovery target decay" when a remembered target is reused but does not produce a second strong gain;
2. prefer remembered targets with:
   - stronger latest gain
   - lower reuse count
   - unfinished workflow/todo evidence
3. demote remembered targets that repeatedly lead to low-object CRUD revisits.

---

## Follow-up: Shortlist Reuse Decay

Date: 2026-06-30

After the shortlist itself proved useful, the next question was:

> How do we stop remembered targets from being replayed too long after their value drops?

This round explored that question in two sub-iterations:

1. an overly aggressive first decay
2. a corrected softer decay

### Decay idea

The intended policy is:

- if a remembered shortlist target is reused,
- but fails to produce enough gain inside the refund window,
- then it should be demoted.

However, demotion must be careful:

- too weak: remembered junk lingers too long
- too strong: truly valuable targets get discarded after only one mixed attempt

### First decay attempt: too aggressive

Initial implementation:

- when a reused shortlist target missed the refund window,
- it could be removed immediately if its decayed score dropped below the shortlist floor.

#### Live validation G: aggressive decay

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_shortlist_decay_r2_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0143_gadael_role-value_10m_39.9-21.6`

Observed:

- final coverage: `39.89%` line / `21.62%` branch
- termination: `memory_guard`
- this was worse than the shortlist-only run

Important evidence:

- `Removed shortlist target http://localhost:3201#/admin/requests after weak reuse`
- after that removal, the run fell back to weaker routes and never recovered the earlier climb

Interpretation:

- the decay concept was valid,
- but this version cut too aggressively on the **first** weak reuse
- that harmed both coverage and stability

### Corrected decay: demote first, remove later

The fixed policy became:

1. first weak reuse:
   - reduce score
   - shorten lifetime
   - keep the target
2. second weak reuse:
   - remove the target

This matches the live pattern much better for Gadael:

- some remembered targets are still worth one more chance,
- but repeated low-yield replay should still be retired.

### Unit verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_error_recovery.py -q

PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_driver_navigation.py -q
```

Result:

- `test_browser_error_recovery.py`: `32 passed`
- `test_browser_driver_navigation.py`: `4 passed`

### Live validation H: softened decay

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_shortlist_decay_r3_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0155_gadael_role-value`

Observed:

- final coverage: `42.26%` line / `23.44%` branch
- termination: `shutdown_requested`
- run completed the full 10-minute safety window

### Important live evidence

The runtime log now shows the intended behavior:

1. remembered shortlist target reused:
   - `immediately re-activated shortlist target http://localhost:3201#/account/requests/absence-edit`

2. first weak reuse:
   - `Decayed shortlist target ... decay_count=1`
   - target remained available

3. second weak reuse:
   - `Removed shortlist target ... decay_count=2`

4. after that retirement:
   - the run shifted to a new productive route
   - `Remembered productive post-recovery target http://localhost:3201#/account/calendar`
   - and still gained at step 29

### Coverage effect

Comparison across the recent Gadael short-run sequence:

| Variant | Final line | Final branch | End reason |
| --- | ---: | ---: | --- |
| Shortlist only | `41.97%` | `23.22%` | timeout |
| Aggressive decay | `39.89%` | `21.62%` | memory_guard |
| Softened decay | `42.26%` | `23.44%` | timeout |

This is the most important conclusion of the round:

- the **first decay attempt was harmful**
- the **corrected softer decay was beneficial**

### Updated interpretation

The method is now doing something more mature:

1. remember what worked after recovery
2. reuse it when appropriate
3. demote it if the next reuse is weak
4. retire it if weakness repeats
5. move on to the next productive remembered target

That is a much more realistic generic stagnation-control pattern than either:

- "always keep reusing the same remembered target"
- or
- "remove it immediately after one imperfect replay"

### Current status after this round

Under the current 10-minute single-AUT safety protocol, Gadael has now reached:

- `42.26%` line
- `23.44%` branch

with:

- normal timeout completion
- no machine-freeze behavior observed in this validation

### Remaining gap

This is still below the historical `45%+` region, so the problem is not finished.

But the remaining gap now feels more like:

1. late role/workflow choice quality
2. insufficient activation of the next best productive family after one family cools
3. not a raw memory-collapse problem anymore

---

## Follow-up: Family Handoff Urgency Window

Date: 2026-06-30

After confirming that productive-family handoff could trigger live, the next
question was:

> after handoff happens, can we keep the agent locally focused long enough to
> actually cash in that transfer?

The new change stayed conservative:

1. when a weak shortlist reuse queues a family handoff,
2. and the next recovery hands off into a different productive family,
3. arm a short family-local focus window,
4. and temporarily suppress the just-retired family.

The goal was not to invent a new planner, only to stop immediate drift.

### Code changes

Files changed in this pass:

- `aiguide_standalone/main.py`
- `aiguide_standalone/tests/test_browser_error_recovery.py`

Main additions:

1. `post_recovery_family_handoff_focus_steps`
2. `post_recovery_family_handoff_suppress_old_family_steps`
3. `_arm_post_recovery_family_urgency_focus(...)`

The urgency helper:

- sets `_family_local_focus` to the handed-off family for a short window
- suppresses the retired family for a few steps
- reuses the existing family-local exploration mechanism rather than creating a second policy stack

### Unit verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_error_recovery.py -q

PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_driver_navigation.py -q
```

Result:

- `test_browser_error_recovery.py`: `34 passed`
- `test_browser_driver_navigation.py`: `4 passed`

### Live validation I: urgency-window handoff

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_family_handoff_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0257_gadael_role-value`

Observed:

- final coverage: `41.97%` line / `23.21%` branch
- termination: `shutdown_requested`
- no machine-freeze behavior observed

### Important live evidence

This round matters because the **new urgency focus really did trigger live**.

The runtime log shows:

1. weak shortlist reuse detected:
   - `Queued productive family handoff ...`
   - `Decayed shortlist target ...`

2. handoff performed:
   - `memory_guard: handed off to productive family target http://localhost:3201#/account/calendar`

3. new urgency policy armed:
   - `Armed post-recovery urgency focus on /account/calendar via http://localhost:3201#/account/calendar`

So the new mechanism is no longer just unit-level; it now has live trigger evidence.

### Coverage effect

Comparison against the previous two Gadael short-run rounds:

| Variant | Final line | Final branch | End reason |
| --- | ---: | ---: | --- |
| Softened decay | `42.26%` | `23.44%` | timeout |
| Family handoff only | `41.97%` | `23.22%` | shutdown_requested |
| Family handoff + urgency window | `41.97%` | `23.21%` | shutdown_requested |

### Updated interpretation

This round gives a mixed but useful result:

1. the urgency-window mechanism is **implemented correctly**
2. it has **live evidence of activation**
3. but it did **not** improve final short-run coverage in this validation

The likely reason is not that the focus window is wrong in principle.  
It is that by the time handoff fires, Gadael is already very close to its short-run plateau.

So the next bottleneck now looks more like:

1. making the handoff happen earlier
2. handing off to a more concrete instance before the plateau fully forms
3. reducing the amount of broad frontier re-entry before the weak-reuse verdict

This is still a meaningful result, because it narrows the real problem:

- the issue is now less about "can we hold focus after handoff?"
- and more about "can we detect and execute the handoff early enough to matter?"

---

## Follow-up: Early Weak-Reuse Verdict

Date: 2026-06-30

After proving that post-recovery handoff and urgency focus both trigger live,
the next idea was:

> do not wait for the next rebuild or refund-window expiry if a shortlist reuse
> already shows immediate same-target no-gain.

This pass added a narrow early-exit rule:

- only for `recent_post_recovery_shortlist`
- only when the reused target immediately returns to the same target/family
- only when coverage gain is still zero

### Code changes

Files changed in this pass:

- `aiguide_standalone/main.py`
- `aiguide_standalone/tests/test_browser_error_recovery.py`

Main addition:

- `_maybe_preempt_weak_post_recovery_shortlist_reuse(...)`

This helper:

1. inspects the active memory-guard refund window
2. checks whether the reused shortlist target has already shown no-gain
3. settles the weak-reuse verdict early
4. immediately reuses the existing handoff path

### Unit verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_error_recovery.py -q

PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_driver_navigation.py -q
```

Result:

- `test_browser_error_recovery.py`: `36 passed`
- `test_browser_driver_navigation.py`: `4 passed`

### Live validation J: early verdict

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_family_handoff_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0313_gadael_role-value`

Observed:

- final coverage: `41.78%` line / `23.19%` branch
- termination: `shutdown_requested`
- no machine-freeze behavior observed

### Important live evidence

This round did achieve the intended trigger:

- `Early weak-reuse verdict for http://localhost:3201#/admin/requests at step 11`
- followed by:
  - `Queued productive family handoff ...`
  - `Decayed shortlist target ...`

So the new policy is not hypothetical; it fired live.

### Coverage effect

Comparison across the last few Gadael short runs:

| Variant | Final line | Final branch | End reason |
| --- | ---: | ---: | --- |
| Softened decay | `42.26%` | `23.44%` | timeout |
| Family handoff only | `41.97%` | `23.22%` | shutdown_requested |
| Family handoff + urgency window | `41.97%` | `23.21%` | shutdown_requested |
| Early weak-reuse verdict | `41.78%` | `23.19%` | shutdown_requested |

### Updated interpretation

This round should be judged as **harmful** for short-run coverage.

The most likely reason is that the verdict became early in the wrong place:

- it fired on `/admin/requests`
- before that family had exhausted its remaining useful follow-up
- so the system cut away from a still-valuable path

That means the principle is not entirely wrong, but the current generic trigger
is too broad.

The lesson is important:

1. "earlier" is not automatically "better"
2. early weak-reuse verdicts probably need stronger gating
3. the next version should likely require a more specific failure shape
   - for example, exact known false-login-like form reuse
   - or repeated exact-target no-gain after a productive account-side recovery

So this pass reduced uncertainty, but it should not be kept as-is.

---

## Follow-up: Rollback of Early Weak-Reuse Verdict

Date: 2026-06-30

Because the early weak-reuse verdict reduced short-run Gadael coverage, the
next pass simply removed that rule and re-ran the same short validation shape.

The goal here was narrow:

> verify whether the verdict itself was the regression, without also changing
> the softened decay, family handoff, or urgency-focus logic.

### Code changes

Files changed in this pass:

- `aiguide_standalone/main.py`
- `aiguide_standalone/tests/test_browser_error_recovery.py`

Main rollback:

1. removed `_maybe_preempt_weak_post_recovery_shortlist_reuse(...)`
2. removed its invocation from the coverage-stall path
3. removed the two unit tests that only existed for that early verdict

Everything else from the previous Gadael iterations was kept:

- softened shortlist decay
- productive family handoff
- post-recovery urgency focus

### Unit verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_error_recovery.py -q

PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest aiguide_standalone/tests/test_browser_driver_navigation.py -q
```

Result:

- `test_browser_error_recovery.py`: `34 passed`
- `test_browser_driver_navigation.py`: `4 passed`

### Live validation K: rollback confirmation

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_family_handoff_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0328_gadael_role-value_10m_42.0-23.2`

Observed:

- final coverage: `42.00%` line / `23.24%` branch
- termination: `shutdown_requeue`
- no machine-freeze behavior observed

### Important live evidence

This rollback run gives three useful signals.

First, the harmful trigger disappeared:

- no `Early weak-reuse verdict ...` log was observed in the rollback run

Second, the existing recovery stack still worked live:

- repeated `MemoryGuard` rebuilds fired at steps `4`, `9`, `13`, `18`, `23`,
  and `28`
- productive post-recovery targets were immediately re-activated, for example:
  - `http://localhost:3201#/admin/requests`
  - `http://localhost:3201#/account/requests/absence-edit`
- cross-role continuation still worked:
  - `Role switch succeeded for 'account'`

Third, the run exposed the next bottleneck more clearly:

- `FrontierPolicy` repeatedly chose `early_breadth`
- this happened even right after productive follow-up activation, including:
  - `http://localhost:3201/#/home`
  - `http://localhost:3201/#/account/requests`
  - `http://localhost:3201/#/account/calendar`

So the new generic pain point is no longer "the early verdict is too eager".
It is now more specifically:

> after a productive recovery or cross-role activation, broad frontier control
> can still steal the agent away too early.

### Coverage effect

Comparison across the recent Gadael short runs:

| Variant | Final line | Final branch | End reason |
| --- | ---: | ---: | --- |
| Softened decay | `42.26%` | `23.44%` | timeout |
| Family handoff only | `41.97%` | `23.22%` | shutdown_requested |
| Family handoff + urgency window | `41.97%` | `23.21%` | shutdown_requested |
| Early weak-reuse verdict | `41.78%` | `23.19%` | shutdown_requested |
| Rollback of early verdict | `42.00%` | `23.24%` | shutdown_requeue |

### Updated interpretation

This is a useful but modest recovery.

What we can say confidently:

1. removing the early weak-reuse verdict was the right call
2. the rollback improved over the harmful `41.78% / 23.19%` run
3. it also slightly recovered over the handoff-only and urgency-window runs

What we still cannot claim:

1. it did not beat the best recent softened-decay run (`42.26% / 23.44%`)
2. it did not solve the remaining Gadael plateau

So the rollback should stay, but it is not the final answer.

The next generic direction should likely be:

1. preserve a short local-follow-up window after productive recovery
2. delay `early_breadth` while that local momentum is still alive
3. keep the change generic rather than adding another Gadael-specific rule

---

## Follow-up: Local Follow-up Window Against Early Breadth

Date: 2026-06-30

The next pass implemented exactly the conservative generic idea suggested by
the rollback analysis:

> when the agent has just re-activated a productive target, do not let
> `early_breadth` immediately steal control away from that same local workflow.

This was intentionally designed as a **generic frontier guard**, not a
Gadael-specific rule.

### Code changes

Files changed in this pass:

- `aiguide_standalone/main.py`
- `aiguide_standalone/tests/test_frontier_priority.py`
- `aiguide_standalone/tests/test_browser_error_recovery.py`
- `aiguide_standalone/tests/test_gadael_role_workflow_targets.py`

Main addition:

1. added a short `_frontier_followup_window`
2. armed that window after:
   - productive target activation urgency
   - post-recovery productive target navigation
   - role-cycle preserved target activation
3. updated `_frontier_priority_reason(...)` so `early_breadth` is skipped
   while the agent is still on that same target/family

### Unit verification

Executed:

```bash
PYTHONPATH=/home/maple/AgentOccam \
pytest aiguide_standalone/tests/test_frontier_priority.py -q

PYTHONPATH=/home/maple/AgentOccam \
pytest aiguide_standalone/tests/test_browser_error_recovery.py -q

PYTHONPATH=/home/maple/AgentOccam \
pytest aiguide_standalone/tests/test_gadael_role_workflow_targets.py -q
```

Result:

- `test_frontier_priority.py`: `8 passed`
- `test_browser_error_recovery.py`: `34 passed`
- `test_gadael_role_workflow_targets.py`: `43 passed`

### Live validation L1: Gadael

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_family_handoff_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0350_gadael_role-value_8m_40.3-21.9`

Observed:

- final coverage: `40.30%` line / `21.93%` branch
- termination: `memory_guard`
- no machine-freeze behavior observed

### Important Gadael live evidence

This run produced one very important positive signal:

- after role switch, the preserved target was activated:
  - `Immediately activating preserved target after switch -> http://localhost:3201#/account/requests`
- the new guard armed:
  - `Armed local follow-up window for /account/requests until step 26`
- the agent then stayed on `/account/requests` for the next step instead of
  immediately taking an `early_breadth` hop

That means the guard **did succeed** at the exact behavior it was meant to
change.

It also produced a new, honest downside:

- Gadael still hit `memory_guard`
- this happened while the agent was now spending more real work inside the
  account-side request/modal flow

So the guard improved local continuity, but it did not improve this short-run
Gadael coverage result.

### Live validation L2: Agilefant

Command:

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id generalize_smoke_agilefant_20260629 \
  agilefant
```

Artifact:

- `results/20260630/agilefant/20260630_0400_agilefant_role-value_10m_30.4-62.7`

Observed:

- final coverage: `30.40%` line / `62.68%` branch
- termination: `shutdown_requeue`

### Important Agilefant live evidence

This is the key cross-AUT confirmation.

The runtime log shows:

1. productive target activation fired
2. the new local follow-up window armed on:
   - `/agilefant/edituser.action`
3. the agent then stayed within that same family for several steps:
   - `Step 5: ... editUser.action`
   - `Step 6: ... editUser.action?userId=5`
   - `Step 7: ... editUser.action?userId=5`
   - `Step 8: ... editUser.action`
4. only after that window matured did `early_breadth` resume

So this pass finally gives live evidence that the mechanism is **not only a
Gadael patch**. Agilefant also consumed the same generic behavior.

### Updated interpretation

This pass should be judged as a **generic behavioral success**, but not yet a
coverage win.

What is now supported by live evidence:

1. the local follow-up window really does delay premature `early_breadth`
2. it works after productive target activation
3. it works after role-switch preserved target activation
4. it works in more than one AUT (`Gadael`, `Agilefant`)

What is still not supported:

1. improved Gadael short-run coverage
2. improved memory safety during the now-longer local workflow continuation

The practical lesson is:

> the old problem "we leave too early" is now partially repaired, which exposes
> the next problem more clearly: some of the preserved local workflows are still
> too expensive or too modal-heavy once we actually stay with them.

So the next iteration should probably target:

1. modal-aware commit/focus continuation after local follow-up activation
2. cheaper handling of request/dialog flows under Gadael
3. keeping this logic generic enough to remain useful for Agilefant-style flows

---

## Follow-up: Conservative Memory Guardrail Pass

The next round focused on a narrower goal:

> make Gadael fail safely before it can freeze the whole machine.

This pass did not try to claim a coverage breakthrough. It only tried to turn
"hard machine death" into "controlled stop or rebuild".

### Additional code changes

Files changed in this pass:

- `aiguide_standalone/main.py`
- `aiguide_standalone/launcher.py`
- `aiguide_standalone/parallel_env.py`
- `aiguide_standalone/run_ablation.sh`
- `aiguide_standalone/run_aiguide_python.sh`
- `aiguide_standalone/tests/test_browser_error_recovery.py`

Main changes:

1. Added `_apply_aut_runtime_guardrails(ctx)` in `main.py`
   - for `gadael`, auto-applies conservative runtime safety defaults unless the caller explicitly overrides them
   - target values:
     - `MEMORY_GUARD_TREE_RSS_MB=2200`
     - `MEMORY_GUARD_HARD_TREE_RSS_MB=2600`
     - `MEMORY_GUARD_MIN_ELAPSED_SECONDS=45`
     - `MEMORY_GUARD_CHECK_EVERY_STEPS=1`
     - `MEMORY_GUARD_REBUILD_COOLDOWN_STEPS=4`
     - `MEMORY_GUARD_MAX_REBUILDS=4`
     - `HISTORY_TRIM_EVERY_STEPS=1`
     - `STRUCTURED_OBSERVER_MAX_ELEMENTS=60`

2. Updated Gadael `role-value` launcher defaults in both:
   - `launcher.py`
   - `parallel_env.py`

3. Updated `run_ablation.sh`
   - Gadael `role-value` now exports the same conservative defaults

4. Updated `run_aiguide_python.sh`
   - pre-run env snapshot now logs memory-guard-related vars directly

### Unit verification

Executed:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone \
pytest tests/test_browser_error_recovery.py -q
```

Result:

- `23 passed`

The new tests specifically verify:

1. Gadael guardrails lower unsafe defaults when no explicit env override exists
2. Explicit caller env values are still respected

### Live validation C: first conservative smoke

Command:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
source /home/maple/AgentOccam/key.sh
/home/maple/AgentOccam/.venv/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_memory_guard_conservative_20260629 \
  gadael
```

Artifacts:

- Run dir:
  - `results/20260629/gadael/20260629_2308_gadael_role-value_6m_40.1-21.8`
- Monitor group:
  - `parallel_runs/smoke_gadael_memory_guard_conservative_20260629`
- Runtime log:
  - `results/20260629/gadael/20260629_2308_gadael_role-value_6m_40.1-21.8/logs/run_python.log`

Observed:

- final coverage before controlled stop:
  - `40.09%` line
  - `21.77%` branch
- termination:
  - `termination_reason = memory_guard`
  - `termination_detail = tree_rss_mb=2655.4 limit_mb=2600`

Important live evidence:

1. The run passed the previously reported "about 40% then machine trouble" region.
2. Memory guard actually intervened instead of letting the machine drift upward unchecked.
3. A browser rebuild happened before final stop:
   - step `14`: `tree RSS 3193.0 MB >= 2600 MB`, rebuild triggered
   - browser recovery succeeded
4. The run later stopped in a controlled way at step `18`:
   - `tree RSS 2655.4 MB >= 2600 MB`

Interpretation:

- This is a meaningful safety improvement.
- It changed the failure mode from likely freeze-risk to controlled termination.
- But it did **not** yet make Gadael stable for a full-length validation window.

### Follow-up diagnosis: launcher override mismatch

After the first conservative smoke, the logs still showed old effective values:

- `MEMORY_GUARD_TREE_RSS_MB=2600`
- `MEMORY_GUARD_HARD_TREE_RSS_MB=3200`
- `MEMORY_GUARD_MIN_ELAPSED_SECONDS=300`

Root cause:

- `launcher.py` had been patched, but `parallel_env.py` still injected the old Gadael defaults for parallel launcher runs.

That meant the first conservative smoke only partially reflected the intended settings.

### Static verification after fixing the parallel launcher path

Because a further live rerun was blocked by the environment's usage limit, the final verification here is static but direct: it inspects the actual env built by the parallel-launch path after the fix.

Executed:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone python - <<'PY'
from parallel_launcher import _feature_flags_for_profile
from parallel_env import build_gui_parallel_env

feature_flags = _feature_flags_for_profile('role-value')
env = build_gui_parallel_env(
    aut_name='gadael',
    feature_flags=feature_flags,
    rule_min=5,
    planning_min=5,
    deep_min=0,
    max_steps=1200,
    slow_mo=0,
    llm_model='gpt-4o',
)

for key in [
    'ENABLE_MEMORY_GUARD',
    'MEMORY_GUARD_TREE_RSS_MB',
    'MEMORY_GUARD_HARD_TREE_RSS_MB',
    'MEMORY_GUARD_MIN_ELAPSED_SECONDS',
    'MEMORY_GUARD_CHECK_EVERY_STEPS',
    'MEMORY_GUARD_REBUILD_COOLDOWN_STEPS',
    'MEMORY_GUARD_MAX_REBUILDS',
    'HISTORY_TRIM_EVERY_STEPS',
    'STRUCTURED_OBSERVER_MAX_ELEMENTS',
]:
    print(f'{key}={env.get(key)}')
PY
```

Result:

- `ENABLE_MEMORY_GUARD=1`
- `MEMORY_GUARD_TREE_RSS_MB=2200`
- `MEMORY_GUARD_HARD_TREE_RSS_MB=2600`
- `MEMORY_GUARD_MIN_ELAPSED_SECONDS=45`
- `MEMORY_GUARD_CHECK_EVERY_STEPS=1`
- `MEMORY_GUARD_REBUILD_COOLDOWN_STEPS=4`
- `MEMORY_GUARD_MAX_REBUILDS=4`
- `HISTORY_TRIM_EVERY_STEPS=1`
- `STRUCTURED_OBSERVER_MAX_ELEMENTS=60`

### Updated conclusion

What is now supported:

1. Gadael no longer has to fail via the old freeze-prone pattern.
2. Memory guard and rebuild intervention are live-triggered and visible.
3. The effective parallel-launch defaults are now aligned to the intended conservative values.

What is still not supported:

1. A claim that Gadael is now stable for a full 1-hour `role-value` run.
2. A claim that Gadael coverage improved; this pass was about safety, not score.

### Honest bottom line

This pass solved the most urgent operational problem better than before:

- we can now force Gadael toward controlled stop/rebuild behavior
- we no longer need to rely on the machine surviving uncontrolled growth

But this is still a safety patch, not a coverage solution.

2. Runtime memory trimming in `main.py`
   - trims long in-memory history buffers periodically
   - targets history-like lists and large diagnostic maps that are not required to stay unbounded for online control

3. Hard memory guard in `main.py`
   - periodically sums the Python process tree RSS
   - terminates the run early with `termination_reason=memory_guard` before the machine reaches the previous freeze zone

4. Gadael role-value launcher defaults
   - wired into both `parallel_env.py` and `launcher.py`
   - current Gadael role-value defaults now include:
     - `CAPTURE_STEP_SCREENSHOTS=0`
     - `STEP_SCREENSHOT_EVERY_N=8`
     - `OBSERVE_NETWORKIDLE_TIMEOUT_MS=1200`
     - `OBSERVE_DOMCONTENTLOADED_TIMEOUT_MS=1200`
     - `ENABLE_MEMORY_GUARD=1`
     - `MEMORY_GUARD_TREE_RSS_MB=2200`
     - `MEMORY_GUARD_CHECK_EVERY_STEPS=2`
     - `HISTORY_TRIM_EVERY_STEPS=2`

### Verification status

Unit-level verification passed:

```bash
PYTHONPATH=/home/maple/AgentOccam:/home/maple/AgentOccam/aiguide_standalone \
pytest -q \
  aiguide_standalone/tests/test_browser_driver_navigation.py \
  aiguide_standalone/tests/test_parallel_launcher.py \
  aiguide_standalone/tests/test_gadael_role_workflow_targets.py
```

Result:

- `76 passed`

### Live smoke attempt status

Tried:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
source /home/maple/AgentOccam/key.sh
/home/maple/AgentOccam/.venv/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_memory_guard_20260629 \
  gadael
```

Observed blocker in this Codex session:

- `parallel_runs/smoke_gadael_memory_guard_20260629/gadael.log`
- Docker socket access was denied in the sandboxed validation environment:
  - `permission denied while trying to connect to the docker API`

Interpretation:

- the new memory mitigations are implemented and unit-tested
- this session could not complete a fresh live Gadael smoke because the local Docker AUT could not be started from the restricted validation environment
- therefore, the new memory patch is **ready for live rerun**, but its 1-hour effectiveness is **not yet claimed here without a successful fresh AUT run**

## Follow-up: Workflow Overlay Continuation Validation (2026-06-30)

### Goal

After the local follow-up window fix, the next generic gap was clearer:

- on Gadael `/account/requests`, the agent could open the request-type modal
- but once the overlay appeared, workflow-opportunity candidates could still keep retrying the background trigger in the same step
- that wasted browser time and often prevented the agent from continuing into the overlay choices

This follow-up added a conservative **modal-aware continuation bridge**:

- when a workflow-opportunity click fails with overlay-style interception evidence
- and a visible overlay is already present
- stop retrying the same background trigger in the same step
- arm a short local follow-up window
- let the next step continue from the visible overlay state

This is intended as a **generic workflow continuation policy**, not a Gadael-specific hardcode.

### Code change

Implemented in:

- `aiguide_standalone/strategies/exploration.py`

Main behavior:

1. detect overlay/modal/dialog interception on failed workflow-opportunity execution
2. apply a narrow cooldown with reason `overlay_modal_bridge`
3. arm the existing frontier follow-up window for the current page family
4. return control so the next step can perceive and act on the overlay contents

### Unit verification

Added focused test:

- `tests/test_bfs_temac.py::test_workflow_opportunity_bridges_overlay_intercepted_modal`

Supporting regressions rerun:

- `tests/test_browser_error_recovery.py`
- `tests/test_frontier_priority.py`
- `tests/test_gadael_role_workflow_targets.py`

Observed status:

- focused modal bridge test passed
- browser recovery tests passed
- frontier priority tests passed
- Gadael role/workflow target tests passed

### Live validation

Command:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
source /home/maple/AgentOccam/key.sh
/home/maple/AgentOccam/.venv/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_family_handoff_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0422_gadael_role-value`

Final result:

- final line coverage: `42.14%`
- final branch coverage: `23.44%`
- final recorded step: `28`
- launcher end state: normal group shutdown at time limit

### What was actually validated live

The important live evidence is not just the final number.

From:

- `logs/workflow_opportunity_outcomes.json`
- `logs/workflow_widget_todos.json`
- `logs/structured_observer_latest.json`

we can now support the following claims:

1. `Add a request...` on `/account/requests` no longer only behaves like a dead-end trigger.
2. The corresponding workflow-opportunity outcome at step `12` produced positive coverage:
   - line gain `+0.2908`
   - branch gain `+0.2248`
3. That same step materialized the next overlay widget:
   - `Absence request`
4. The follow-up widget todo for that overlay choice was preserved:
   - `wfw-12-2`
   - source kind `bdd_commit`
   - source URL `http://localhost:3201#/account/requests`
5. The structured observer later captured the visible modal contents directly:
   - `Add a request...`
   - `Absence request`
   - `Overtime declaration`

This is the strongest evidence so far that the workflow no longer stalls purely at the background modal trigger.

### Coverage-over-time snapshot

Selected checkpoints:

| Step | Elapsed | Line | Branch | Note |
| --- | ---: | ---: | ---: | --- |
| 3 | 59.3s | 37.35 | 19.64 | early admin workflow |
| 6 | 137.8s | 39.74 | 21.42 | post-submit growth |
| 12 | 265.8s | 40.21 | 21.87 | `Add a request...` -> modal choice materialized |
| 15 | 338.9s | 41.58 | 22.64 | deeper account-side workflow |
| 19 | 412.0s | 42.14 | 23.44 | best observed point |
| 28 | 590.8s | 42.14 | 23.44 | final plateau |

### What is still failing

This run did **not** reach the historical target zone.

The current bottleneck has shifted:

1. after the account-side modal continuation, the run later drifted into:
   - `/account/requests/absence-edit`
   - `/account/calendar`
2. both were ultimately perceived as `LOGIN_FORM`
3. the final structured observer snapshot at step `29` was:
   - URL: `http://localhost:3201/#/account/calendar`
   - page type: `LOGIN_FORM`

So the dominant remaining Gadael issue is now better described as:

- **account-side auth / role-scope drift after productive overlay continuation**

not:

- inability to continue after opening the request-type modal

### Updated conclusion

What this pass now supports:

1. the new modal-aware continuation policy is live-effective on Gadael
2. it improves real workflow continuity beyond the `Add a request...` trigger
3. it contributes measurable coverage growth up to `42.14%`
4. it does so without reproducing the earlier machine-freeze pattern

What this pass does **not** yet support:

1. a claim that Gadael is now stable near the `47.53%` target
2. a claim that auth/session drift is solved
3. a claim that the remaining plateau is caused by the old modal-trigger problem

### Next recommended generic iteration

The next conservative generic direction should target:

- productive follow-up routes that drift into `LOGIN_FORM` after role/account workflow advancement

In practice, that means prioritizing a generalized guard for:

1. role-scoped productive follow-up targets that suddenly render as login walls
2. preserving the productive family context
3. handing off to adjacent same-role targets instead of repeatedly re-entering the newly blocked route

For Gadael specifically, this now looks more promising than spending another round on the original modal trigger itself.

## Follow-up: Productive Login-Wall Handoff Validation (2026-06-30)

### Motivation

After the overlay continuation fix, the dominant residual Gadael failure changed again.

The new pattern was:

1. the run successfully progressed into productive admin/account workflows
2. a high-value follow-up route later rendered as `LOGIN_FORM`
3. the scope was sometimes still correct (`/admin/...` while role=`admin`, or `/account/...` while role=`account`)
4. existing role-scope drift protection did not always help, because it was strongest on **scope mismatch**, not **same-scope auth drift**

So the next conservative iteration targeted a more generic policy:

- when a scoped route unexpectedly becomes a login wall
- and there is recent productive workflow memory for the same role scope
- hand off to the nearest productive source surface instead of repeatedly re-entering the blocked route

### Code change

Implemented in:

- `aiguide_standalone/main.py`

New main pieces:

1. `_best_productive_login_wall_handoff_target(...)`
   - ranks recent workflow widget todo sources and workflow todo targets
   - restricts to same non-public role scope
   - prefers recent productive surfaces over arbitrary recovery

2. `_maybe_handoff_productive_login_wall(...)`
   - triggers only on scoped `LOGIN_FORM` pages
   - cools the currently blocked route
   - immediately navigates to the best productive same-scope source/target
   - arms local follow-up window and family-local urgency focus
   - falls back to Gadael same-scope recovery routes only when no productive target is available

This is still intentionally conservative:

- it does not invent new targets
- it only reuses routes already backed by workflow memory

### Unit verification

Added focused tests in:

- `tests/test_gadael_role_workflow_targets.py`

New cases:

1. `test_productive_login_wall_handoff_reuses_recent_widget_source`
2. `test_productive_login_wall_handoff_falls_back_to_scope_recovery_route`

Regression status:

- `test_gadael_role_workflow_targets.py`: passed
- `test_frontier_priority.py`: passed
- `test_browser_error_recovery.py`: passed

### Live validation

Command:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
source /home/maple/AgentOccam/key.sh
/home/maple/AgentOccam/.venv/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 1200 \
  --refresh-sec 30 \
  --group-id smoke_gadael_family_handoff_20260630 \
  gadael
```

Artifact:

- `results/20260630/gadael/20260630_0441_gadael_role-value`

Final result:

- line coverage: `42.14%`
- branch coverage: `23.45%`
- final recorded step: `29`
- launcher end state: normal shutdown at time limit

### What was validated live

This pass produced a stronger kind of evidence than the previous one:

1. the launcher stage at the end of the run explicitly showed:
   - `Productive Login-Wal...`
2. this means the new handoff path was not only implemented, but **actually triggered in live execution**
3. earlier in the same run, the admin-side login wall at:
   - `http://localhost:3201/#/admin/requests`
   was followed by recovery back to:
   - `http://localhost:3201/#/admin/users`
4. later in the run, the account-side continuation memory remained available:
   - `workflow_widget_todos.json`
   - todo `wfw-12-2`
   - source URL `http://localhost:3201#/account/requests`
   - text `Absence request`

So the new claim we can now support is:

> productive login-wall handoff is live-triggered on Gadael.

### What did *not* improve yet

Despite the live trigger evidence, this run did **not** produce a clear line-coverage breakthrough over the previous overlay-bridge run.

Comparison:

| Artifact | Line | Branch | Notes |
| --- | ---: | ---: | --- |
| `20260630_0422_gadael_role-value` | 42.14 | 23.44 | overlay continuation validated |
| `20260630_0441_gadael_role-value` | 42.14 | 23.45 | productive login-wall handoff live-triggered |

Interpretation:

1. line coverage stayed flat
2. branch coverage moved only marginally
3. therefore, this pass should be described as **live trigger confirmation**, not coverage breakthrough confirmation

### Updated bottleneck interpretation

The bottleneck now looks even more precise:

1. productive continuation can reach:
   - request modal choice surfaces
   - deeper admin/account workflow pages
2. login-wall handoff can fire live
3. but the run still revisits scoped login walls and does not yet cash that handoff into new sustained workflow depth

In other words:

- the system is now better at **not dying at the wall**
- but not yet good enough at **staying on the far side of the wall long enough to gain new line coverage**

### Honest conclusion

This pass is still useful, but the honest claim is narrower than "Gadael improved":

What is now supported:

1. overlay continuation is live-effective
2. productive login-wall handoff is live-triggered
3. both behaviors work without reintroducing the earlier freeze-style failure

What is not yet supported:

1. a claim that Gadael line coverage has moved past the current `42.14%` plateau
2. a claim that same-scope auth drift is fully neutralized
3. a claim that the handoff window is long enough or strong enough to convert into new workflow depth

### Next likely direction

The next conservative generic refinement should probably focus on:

- **post-handoff reentry suppression**

More specifically:

1. when a login-wall handoff fires
2. suppress fast re-entry into the just-blocked family for longer
3. keep the target family/source page under stronger local focus
4. prefer consuming pending widget/workflow continuations before frontier can drift back to the blocked route

That direction is more promising than changing the handoff trigger itself again.
