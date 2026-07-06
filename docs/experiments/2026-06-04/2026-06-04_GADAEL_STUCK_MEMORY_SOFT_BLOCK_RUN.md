# 2026-06-04 Gadael Stuck Memory Soft Block Run

## 目的

這次要驗證 Gadael 在前期探索卡住時，是否能把已記錄的 admin stuck workflow 轉成第二階段任務，並且不要被一般探索的 cooldown 擋掉。

## 本次修正

| 修正 | 目的 | 結果 |
| --- | --- | --- |
| Stuck-memory target reachability ordering | 優先選目前圖上可達、同 URL、帶有效 fill value 的 stuck workflow | 已完成 |
| Exact-state graph navigation | 任務有 `target_state_hash` 時先找 site map exact state path | 已完成 |
| Soft block override | stuck-memory 任務可忽略 `actionability_cooldown` / `workflow_demoted` / `similarity_cooldown` | 已完成並驗證生效 |
| No-gain stop guard | task window 有 ready tasks 但無 coverage gain 時停止，避免空轉 | 已完成並驗證生效 |
| Optional toggle filter | checkbox/radio 預設不放入 stuck-memory task，避免不穩定 selector 造成 grounding 失敗 | 已完成，待下一輪 run 驗證 |

## 驗證指令

```bash
TIMEOUT_MIN=35 \
STUCK_VIRTUAL_ROLE_WINDOW_MIN_ELAPSED_SECONDS=900 \
STUCK_VIRTUAL_ROLE_WINDOW_MIN_STALL_STEPS=6 \
STUCK_VIRTUAL_ROLE_WINDOW_BUDGET_SECONDS=180 \
STUCK_VIRTUAL_ROLE_WINDOW_STOP_ON_NO_GAIN=1 \
bash run_ablation.sh gadael role-value
```

## 已跑結果

結果目錄：

`aiguide_standalone/results/20260604/gadael/20260604_0051_gadael_role-value_15m_14-13`

| 指標 | 數值 |
| --- | ---: |
| elapsed | 15m15s |
| final line coverage | 14.24% |
| final branch coverage | 13.45% |
| explored pages | 117 |
| stuck-memory queued tasks | 9 |
| stuck window executed | yes |
| stuck tasks generated | 8 |
| stuck tasks executed | 2 |
| productive stuck tasks | 0 |
| stuck window coverage delta | 0.00% |

## 觀察

這次證明 soft block override 有效。log 中出現：

```text
TaskNavigator Ignoring soft block (actionability_cooldown) for targeted memory -> /admin/invitation-edit
TaskNavigator Direct navigation -> /admin/invitation-edit
TaskExecutor Executing task #stuck-1
```

也就是說，之前「任務明明生成但全部被 cooldown 擋掉」的問題已修掉。

新的失敗點是 grounding：兩個 invitation 任務都先嘗試點 `input:nth-of-type(1)`，但該 selector 在當下不可見，因此 task 在填入主要 email 前就被判定 `unmatched`。

```text
Grounding failed: selector hint 'input:nth-of-type(1)' is not visible
```

因此後續修正為：stuck-memory 任務預設不帶 optional checkbox/radio，只保留有值的 fill/select 與 commit action。這個修正已通過單元測試，但因執行額度限制，尚未完成第二輪 docker run 驗證。

## 測試

```text
31 passed
```

涵蓋：

- Gadael role workflow targets
- stuck virtual role task ordering
- unstable optional toggle skip
- teacher outcome repeat guard

## 下一輪判斷標準

下一輪如果看到 stuck window 產生的 task actions 類似：

```json
[
  {"type": "fill", "selector_hint": "#emails"},
  {"type": "click", "target_description": "Send invitations"}
]
```

而不是先點 `input:nth-of-type(1)`，就代表 optional toggle filter 成功套用。

若仍無 coverage gain，下一個瓶頸可能不是 navigation 或 grounding，而是 Gadael invitation / department / right 表單本身的資料依賴，例如 duplicate email、approval manager、calendar / collection dependency。

## 2026-06-07 最新 run 追蹤

最新一批結果位於：

- `results/20260607/gadael/20260607_2149_gadael_role-value`
- `results/20260607/timeoff/20260607_2149_timeoff_role-value`

兩個 run 都在 `TIMEOUT_MIN=63` 由 watchdog 送出 `SIGTERM`，agent 成功 flush coverage / graph / recorder，exit code 為 `0`。`agent_status.json` 的 `termination_reason` 仍為空，實際結束原因需從 `crash_meta.json` 與 `run_python.log` 判讀。

| AUT | Run | Final line / branch | Pages / raw states | Steps | 主要判讀 |
| --- | --- | ---: | ---: | ---: | --- |
| Gadael | `20260607_1953_gadael_role-value_36m_13-13` | `13.01 / 13.07` | `140 / 140` | `232` | 中途停止，尚未啟動 role-cycle |
| Gadael | `20260607_2149_gadael_role-value` | `15.88 / 14.59` | `28 / 104` | `760` | 有改善，但後段被 role switching 與 `/login/forgot` 低增益表單消耗 |
| TimeOff | `20260607_1952_timeoff_role-value` | `63.16 / 48.36` | `316 / 316` | `526` | 目前同日最佳；可穩定跨 `60%` |
| TimeOff | `20260607_2149_timeoff_role-value` | `62.49 / 46.81` | `300 / 143` | `559` | 接近最佳，但最後卡在 `New absence` modal / employee field dependency |

### Gadael 觀察

`20260607_2149` 相比 19:53 的同日 run，coverage 從 `13.01 / 13.07` 提升到 `15.88 / 14.59`。這代表 role-value 與新 workflow routing 仍有效，但後半段效率很低：

- 最後一次 line coverage gain 在 step `442`，最後一次 branch 小增在 step `621`。
- 結束前停在 `http://localhost:3201/#/login/forgot`，同一 forgot form state revisited `33x`。
- log 顯示錯誤訊息：`no user found with email agent_...@test.local`。
- role-cycle 共切換 `39` 次；後段反覆因 `llm_rescue_rate_limit` / `idle_all_filtered` 在 `account` 與 `admin` 間切換。
- `stuck_virtual_role_window_executed=false`，也就是 06-04 驗證的 stuck-memory window 這輪根本沒有被觸發。
- feature matrix 顯示 `/admin/department-edit`、`/admin/departments`、`/home` 等已有 success，但 `/admin/requests`、`/admin/rights`、`/admin/user-edit`、`/login/forgot` 仍多為 validation error。

### TimeOff 觀察

TimeOff 已經很接近 05-25/06-07 的高水位。`20260607_2149` 最後一次 line gain 在 step `423`，最後一次 branch gain 在 step `448`；之後約 11 分鐘幾乎 plateau。

最後 timeout 前的主要行為是從 `/admin` 點 `New absence`，開 modal 後填 `START_DATE`、`END_DATE`、`REASON`、`USERNAME` 等欄位，但 log 顯示 `FieldDep Error after fill: 'not found' (type=account_not_found)`。這不是探索廣度不足，而是資料依賴與欄位語義填值不穩。

## 改善方向

### 1. Plateau 後強制切出低增益表單

Gadael 在 `/login/forgot` 已明確出現 repeated error message 與 no branch gain，但 BDD workflow 仍把它視為「Complete visible form dependencies」。建議新增 form-level hard cooldown：

- 同一 form family 出現 repeated error message 且 `line_delta=0`、`branch_delta=0` 達到 `N` 次後，禁止 BDD planner 再生成該 form 的 fill/submit。
- 對 `/login/forgot` 這類 password reset，只允許使用已知存在的 account email；若 vault 沒有可用 email，直接標記 data_dependency_blocked。

### 2. Role-cycle 需用 coverage gain 節流

目前 role-cycle value score 會因 `role_blocked_frontier` 和 `cross_role_followups` 持續觸發，即使最近多次切換沒有 coverage gain。建議加入 role switch outcome guard：

- 每次 role switch 後記錄 `line_delta`、`branch_delta`、new route count。
- 同一 role 連續 `K` 次 switch 後無 coverage gain，降低 `role_blocked_frontier` 權重或延長 dwell。
- 將 `llm_rescue_rate_limit` 觸發的 role switch 改成先嘗試 queued blocked frontier 中最高 actionability target，而不是立即再進 login / home loop。

### 3. 讓 stuck-memory window 更早接管 Gadael admin dead-end

06-04 的 stuck-memory soft block 修正已證明能進 task executor，但 06-07 最新 run 沒觸發 window。建議調整觸發條件：

- 當 coverage plateau 超過 `10-12` 分鐘且存在 `role_blocked_frontier_count > 0` 時，允許 stuck-memory window 執行。
- 觸發條件不要只看 stall steps，也納入 `last_coverage_gain_step` 與 high-visit productive family。
- 優先對 `/admin/users/:token/calendar`、`/admin/rights`、`/admin/requests` 這類已出現在 graph frontier 但未成功的 family 建 task。

### 4. Targeted logic 不應產生 0 task 後就算完成

兩個最新 run 的 `targeted_logic.executed=true`，但 `tasks_generated=0`、`tasks_executed=0`、delta 也為 0。這會讓狀態看起來「已執行 targeted logic」，實際上沒有任何深挖。

建議把 summary 分成：

- `targeted_logic_window_opened`
- `targeted_tasks_generated`
- `targeted_tasks_executed`
- `targeted_tasks_productive`

並在 `tasks_generated=0` 時回饋 planner：改用 graph frontier / failed feature matrix 生成 fallback tasks。

### 5. TimeOff 的下一個瓶頸是欄位依賴，不是 route 探索

TimeOff 已達 `62-63%` line coverage，最後卡在 `New absence` modal 的 employee/account dependency。建議：

- 對 `#employee` / user select 使用現有 employee option，而不是自由填 agent name。
- 若欄位為 typeahead，填入後要等 dropdown 並選中實際 option。
- 對 leave modal 記錄成功 seed：employee id、leave type、date range，下一次 workflow replay 直接使用可成功組合。

### 6. 結束原因寫入要補強

目前 watchdog timeout 後，`run_python.log` 有 `Stopped early at step 709: shutdown_requested`，但 `agent_status.json` 最終仍是空 termination reason。建議在 SIGTERM handler 或 final status flush 時把 `termination_reason=timeout_budget` / `shutdown_requested` 寫回，避免 monitor 與後處理誤判。
