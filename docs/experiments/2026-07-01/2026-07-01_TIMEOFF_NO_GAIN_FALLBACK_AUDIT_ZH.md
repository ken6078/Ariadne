# Timeoff No-Gain Planning Fallback 稽核與正式驗證

日期：2026-07-01

## 問題

最新 `aligned-planning` 正式 run 沒有改善 Timeoff：

- run：`results/20260630/timeoff/20260630_2301_timeoff_aligned-planning`
- final：`58.82%` line / `47.20%` branch
- 目標：`60.30%` line
- LLM tasks：2 generated / 2 executed
- targeted-window coverage delta：`0.000%` line / `0.000%` branch

雖然兩個 tasks 因 DOM/URL 改變被記為 productive，但它們沒有 coverage gain。系統仍將唯一 planning window 標為完成，因而沒有執行歷史成功 run 使用的 deterministic fallback。

## 與歷史成功 Run 的差異

歷史成功 run：

- run：`results/20260629/timeoff/20260629_0013_timeoff_role-value`
- final：`60.71%` line / `47.20%` branch
- 29:53：`56.86%` line
- planning tasks：0
- deterministic history rescue：注入 5 個 targets
- 39:30：到達 `60.71%` line

最新失敗 run 的 LLM tasks 沒有 coverage，卻阻止上述 deterministic rescue 路徑，這是明確的策略互斥回歸。

## 第一層修正：No-Gain Guard

修正內容：

1. `tasks_productive` 僅計算真正的 `coverage_gain`。
2. `meaningful_change` 改記為 `tasks_state_changed`。
3. 若整個 LLM task window 的 line/branch delta 都小於等於 `0.001`，即使 tasks 已生成或頁面有變化，也必須接 deterministic planning fallback。

### 單元與整合測試

- `tests/test_bfs_temac.py`：`259 passed, 5 subtests passed`
- 新增 no-coverage tasks 必須接 fallback 的回歸測試。
- 新增 meaningful state change 不得算 coverage-productive 的回歸測試。

### Live Smoke

run：`results/20260701/timeoff/20260701_0215_timeoff_aligned-planning`

- 5 tasks generated
- 4 tasks executed
- `tasks_productive=0`
- `tasks_state_changed=2`
- 2 unmatched
- targeted line/branch delta：`0.000 / 0.000`
- `fallback_reason=timed_targeted_logic:no_coverage_gain`
- fallback 注入 4 個 plateau workflow targets
- final short smoke：`41.55%` line / `31.18%` branch
- 正常 `shutdown_requested`
- 峰值 RSS 約 `233 MB`

這證明第一層 guard 已在 live run 正確觸發，但短跑不能證明 coverage 目標改善。

## 正式 30+30 驗證

run：`results/20260701/timeoff/20260701_0221_timeoff_aligned-planning`

條件：

- 單一 AUT
- 30 分鐘 rule/workflow exploration
- 30 分鐘 planning exploration
- `max_steps=3000`

結果：

| 時間 | Line | Branch | 說明 |
| --- | ---: | ---: | --- |
| 15:36 | 53.41 | 42.08 | LLM tasks 零 coverage，guard 注入 4 個 plateau targets |
| 20:47 | 54.23 | 42.76 | fallback 後持續增長 |
| 29:59 | 55.89 | 45.27 | rule 階段結束，低於成功 run 的 56.86 |
| 34:50 | 56.86 | 46.04 | 追到成功 run 的 30 分鐘位置 |
| 47:41 | 57.86 | 46.81 | 進入平台 |
| 59:58 | 58.90 | 48.36 | final，未達 60.30 目標 |

其他資訊：

- exit code：0
- termination：`shutdown_requested`
- final covered：1589/2698 lines、501/1036 branches
- 峰值 RSS 約 `785 MB`，發生於 run 末段
- 未觀察到 memory guard 或 persistent hang

## Route 差分

成功 run 額外觸達的重要 routes 包括：

- `/settings/company`
- `/users/edit/3/schedule`
- `/calendar/teamview?department=1`
- department-specific allowance report

本次 run 則在下列 routes 花費較多：

- `/users/import`
- department list/edit
- 少數 user edit/absence variants

成功 run 在 planning 階段使用 history rescue 注入 5 個 targets。本次 no-gain guard 先找到 4 個 plateau targets，舊邏輯因此提前返回，未再執行 history refresh。

## 第二層修正：Combined Fallback

已修改 no-gain fallback：

1. 先保留 plateau workflow targets。
2. 再執行 deterministic history rescue。
3. `fallback_injected` 記錄兩者總和。
4. 分別輸出 `fallback_plateau_injected` 與 `fallback_history_injected`。

此策略是通用的，不依賴 Timeoff route 名稱。它適用於任何「LLM 沒 coverage，但 deterministic memory 仍有候選」的 AUT。

驗證狀態：

- unit/integration：通過，`259 passed, 5 subtests passed`
- live：尚未驗證；新的 AUT run 因執行額度限制未能啟動

## 對其他 AUT 的結論

| AUT | 最新 aligned evidence | 結論 |
| --- | --- | --- |
| Realworld | `85.98%` line | 仍達標，但 LLM unavailable，不能歸因於 LLM planning |
| 4gaBoards | `39.02%` line | 仍達標，但使用 fallback，不能歸因於 LLM planning |
| Timeoff | `58.90%` line | 未達標；第一層 guard 必要但不足 |
| Gadael | 無 aligned 正式 run | 不確定是否有幫助 |
| Parabank | 無 aligned 正式 run | 不確定是否有幫助 |
| Agilefant | 無 aligned 正式 run | 不確定是否有幫助 |

因此目前不能宣稱 aligned planning 對落後 AUT 有效。它應維持為消融選項，不應取代 `role-value` 主設定。

## 結論

1. 使用者對最新結果的判斷正確：上一版沒有修好 Timeoff。
2. 已找出 LLM zero-gain task 阻斷 deterministic fallback 的因果路徑，並完成第一層修正與 live trigger 驗證。
3. 第一層修正正式 30+30 結果為 `58.90%`，仍未達標。
4. route 差分顯示成功 run 的 history rescue 路徑沒有被重現，因此完成第二層 combined fallback 修正。
5. 第二層修正尚需下一次單 AUT live run 驗證；在此之前不能宣稱 Timeoff 已修好，也不能宣稱對落後 AUT 有幫助。
