# 2026-06-02 Gadael Idle Role Gate Validation

## Summary

這輪修正針對 Gadael role cycle 後的主要錯誤：切到 `account` role 之後，idle/history strategy 仍會拿前半段 admin phase 累積的狀態繼續互動，導致探索注意力回流到 `/admin/*`。

修正後跑 30 分鐘驗證，結果有明顯增益，因此沒有強行停止。新的瓶頸已經轉移：現在 admin idle leakage 被擋住了，但 account workflow 仍會卡在表單欄位順序、登入頁漂移、以及跨 role 記憶污染。

## Runs

| Run | 設定 | Duration | Final line | Final branch | 結論 |
| --- | --- | ---: | ---: | ---: | --- |
| `20260602_0359_gadael` | pre-fix, 1h | 60m | `11.35%` | `10.82%` | 30m 後幾乎停滯 |
| `20260602_0502_gadael` | post-fix idle role gate, 30m | 30m | `14.21%` | `13.38%` | 30m 比 pre-fix 提升 `+2.86` line pct |

## Coverage Samples

| Time | Pre-fix line | Pre-fix branch | Post-fix line | Post-fix branch |
| ---: | ---: | ---: | ---: | ---: |
| 5m | `6.95%` | `6.88%` | `6.92%` | `6.81%` |
| 10m | `10.98%` | `10.51%` | `8.16%` | `8.05%` |
| 15m | `11.31%` | `10.75%` | `13.37%` | `12.93%` |
| 20m | `11.31%` | `10.75%` | `13.39%` | `12.96%` |
| 25m | `11.35%` | `10.82%` | `13.86%` | `13.10%` |
| 30m | `11.35%` | `10.82%` | `14.21%` | `13.38%` |
| 45m | `11.35%` | `10.82%` | n/a | n/a |
| 60m | `11.35%` | `10.82%` | n/a | n/a |

## What Changed

| Fix | File | Effect |
| --- | --- | --- |
| Role-aware idle candidate filtering | `strategies/exploration.py` | `account` phase skips `/admin/*` idle states |
| Role-aware shadow candidate filtering | `strategies/exploration.py` | Shadow-observed candidates cannot pull the run back to a blocked role scope |
| Role-aware reveal/save guards | `strategies/exploration.py` | If a reveal/save chain drifts into a blocked route, idle work stops |
| Role-aware selected-state guard | `strategies/exploration.py` | The final selected idle target is checked before navigation |
| Regression test | `tests/test_gadael_role_workflow_targets.py` | Confirms `account` keeps `/account/requests/absence-edit` and rejects `/admin/department-edit` |

Validation:

```text
125 passed in 0.24s
```

## Evidence

The post-fix runtime log contains many `IdleRole` skips, for example:

```text
Skip role-blocked idle state -> http://localhost:3201#/admin/users
Skip role-blocked idle state -> http://localhost:3201#/admin/department-edit/...
```

This confirms the specific failure from the pre-fix run is now guarded: `account` mode no longer blindly consumes admin idle states.

## Remaining Problems

| Problem | Evidence | Likely Cause | Next Fix |
| --- | --- | --- | --- |
| Account form still loops | Run spends time on `/account/requests/absence-edit` and repeatedly clicks fields / `Continue` | Idle treats each widget independently; no workflow ordering | Add account form workflow policy: fill start/end date and hour before submit/continue |
| Public/login route drift | Late graph states include `/login` and `/login/forgot` | Authenticated role phase does not treat login pages as session drift | Add authenticated-role auth-drift recovery to return to role landing |
| Plan context still polluted | Graph/status still contains many admin states after role switch | Execution is role-gated, but planning memory is not role-scoped | Filter graph/PlanTree/BDD context by current role before candidate selection |
| Repeated skip overhead | Large number of `IdleRole` skip lines | Same blocked candidates are rescanned | Add per-role blocked candidate cache/cooldown |

## Interpretation

This was a real improvement, not a regression: 30-minute line coverage improved from `11.35%` to `14.21%`, and branch coverage from `10.82%` to `13.38%`.

But it is not enough for the Gadael target. The current bottleneck is no longer just "wrong role route"; it is "wrong role memory and weak workflow execution." The next generalizable step should be role-scoped planning memory plus small deterministic workflow policies for common form progression.

## Proposed Next Experiment

Run another 30-minute Gadael validation after these changes:

1. Role-scope graph/PlanTree/BDD candidate context before planning.
2. Treat `/login` and `/login/forgot` during authenticated role phases as auth drift.
3. Add a minimal form-order policy for account absence/workperiod request forms.
4. Add role-blocked candidate cooldown to reduce repeated `IdleRole` scans.

Success criteria:

| Metric | Target |
| --- | ---: |
| 15m line coverage | `>= 14%` |
| 30m line coverage | `>= 16%` |
| `IdleRole` repeated skip volume | lower than this run |
| Account phase | reaches request form fields without frequent login drift |

