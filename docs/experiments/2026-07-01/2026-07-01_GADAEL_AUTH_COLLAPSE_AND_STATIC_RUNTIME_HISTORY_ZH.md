# 2026-07-01 Gadael Auth Collapse 與 Static Runtime History 修正

## 背景

最新一輪 Gadael `online-attention` 測試出現約 9 分鐘內卡死，最後由 `memory_guard` 終止。  
從 run log 觀察到的主要症狀不是單純 role switching，而是：

1. agent 已經在 `account` 或 `admin` scope 內；
2. 畫面反覆掉進同 scope 的 `LOGIN_FORM`；
3. `ProductiveLoginWall` 會持續把它 handoff 到另一個同 scope route；
4. 同時 browser runtime 有 `/rest/account/...` 或 `/rest/admin/...` 的 `401`；
5. 結果形成 same-scope login wall bounce，持續累積 state / browser memory。

## 這次修改

### 1. Same-scope auth collapse guard

在 `_maybe_handoff_productive_login_wall(...)` 中加入保守防護：

- 若目前 login wall 的 `route_scope == current_scope`
- 且 scope 屬於 `admin` 或 `account`
- 並且近期已出現同 scope repeated login wall 或 `/rest/<scope>/... 401`

則：

- **不再做 productive handoff**
- 改為讓後續正常 re-auth / recovery 分支接手

目的不是讓 agent 更激進，而是避免它在同一個權限域裡反覆跳轉，造成 Gadael 特別明顯的 memory growth。

### 2. Auth collapse scope circuit breaker

在後續新的 run 中，我們確認上一刀其實已經生效：

- `ProductiveLoginWall` 會 suppress same-scope handoff
- `AuthCollapse` 與 `Re-Auth` 也有正常觸發

但新的失敗型態變成：

1. 在 `admin` 或 `account` scope 內撞到 protected route login wall
2. re-auth 成功
3. 重新回到同 scope 的低收益 / 受保護 family
4. tree RSS 繼續上升，最後被 `memory_guard` 終止

因此這次再補一層更上位的保守控制：

- 記錄 repeated same-scope auth collapse 的次數
- 若在短窗口內重複發生，且已有 memory pressure，將它升級成 `escalated`
- `escalated` 後不只是 suppress handoff，而是在 **reauth 成功後直接跳往 stable hub route**
- 同時對剛剛撞到的 route / family 做 temporary quarantine

目前 escape target 的選法是：

1. 優先找同 scope、近期有價值、且不是同 family 的 productive target
2. 若沒有，對 Gadael fallback 到 role-safe recovery route  
   例如：
   - `admin` 優先 `/admin/requests`
   - `account` 優先 `/account/requests`

這樣做的目的不是 hardcode 某一頁，而是把「登入恢復後先回穩定 hub，再繼續延展」明確化，避免一恢復就重新跌回剛剛那個會放大記憶體的 protected child route。

### 3. Runtime history 改為靜態落盤

將下列高頻紀錄改成「jsonl 串流落盤 + 動態只留短尾」：

- `online_attention_audit_history`
- `workflow_reflections`
- `role_switch_value_history`
- `role_blocked_frontier_history`

具體行為：

- run 中每次新事件先 append 到 `logs/*.jsonl`
- 動態記憶體只保留短尾（預設 24，且至少 8）
- `agent_status.json` 內的計數改看累積 total count，不再受短尾長度影響

### 4. Run 結束後主動釋放動態紀錄

在 final cleanup 階段加入：

- 將 `jsonl` materialize 成最終 `json`
- 清空對應的動態 list
- 刪除中間 `jsonl`

這樣保留最終結果檔，同時避免 run 尾段還帶著大量動態 history。

## 驗證

本次先做小範圍驗證，避免再開大型 AUT run：

1. `python -m py_compile aiguide_standalone/main.py aiguide_standalone/tests/test_gadael_role_workflow_targets.py`
2. `PYTHONPATH=/home/maple/AgentOccam pytest -q aiguide_standalone/tests/test_gadael_role_workflow_targets.py -k "auth_collapse or streamed_runtime_history or productive_login_wall_handoff or role_blocked_frontier"`

結果：

- `14 passed, 41 deselected`

## 新增/強化的測試重點

### `test_productive_login_wall_suppresses_same_scope_auth_collapse`

驗證在：

- 已 authenticated
- 同 scope login wall
- 近期 browser runtime 有 `/rest/account/... 401`

的條件下，`_maybe_handoff_productive_login_wall(...)` 會返回 `None`，也就是不再做 same-scope handoff。

### `test_auth_collapse_scope_state_escalates_under_memory_pressure`

驗證 repeated auth collapse 在：

- 同 scope
- 已 authenticated
- RSS 已接近 memory guard limit

時，會從單純 suppress 升級成 `escalated`，並準備 stable escape target。

### `test_auth_collapse_scope_escape_after_reauth_quarantines_current_family`

驗證 reauth 成功後：

- 會把當前 protected family 加入 quarantine
- 會直接 navigate 到 stable scope hub
- 會留下 `escape_count`，避免之後又回到同一個回圈

### `test_auth_collapse_scope_pressure_escapes_risky_child_route_before_workflow`

驗證在：

- 已進入 same-scope auth collapse
- RSS 已接近 memory guard
- 目前又落在 `-edit` / child-form 類 risky route

時，系統會在 workflow / BDD commit 前先退回 stable hub，而不是再花一輪成本進 child form。

### 2026-07-01 晚間回歸修正：不要把 stable hub 也當成 risky child route

後續 live run 顯示，第一版 pressure-escape 太寬：

- 只要是 login wall 幾乎都可能被視為 risky
- 連 `/admin/users`、`/admin/requests` 這類 stable hub 都會被提早彈走

這會造成 coverage 退步，因為 agent 還沒在 hub 做完下一步選擇，就又被 pressure-escape 搶走控制。

因此本次再收窄成：

- **只有真正的 child route**（例如 `-edit`、`/calendar`、深層 detail）才觸發 pressure-escape
- pressure-escape 的 target **只能退回 stable hub**
- 不再允許 high-pressure escape 再跳到另一個 child route

### 2026-07-01 深夜補強：把「沒新頁面 + 沒 coverage 成長」升級成 role-switch 主訊號

後續觀察顯示，Gadael 很常不是因為完全沒有 target，而是：

- coverage 已經連續停滯
- site map 的 unique URL / raw state 也沒有再增加
- 但系統仍在等待更強的 cross-role backlog 證據才願意切角色

這不符合目前的研究目標。  
因此本次再把 role switch 條件改成：

- 若 `coverage stall` 已達門檻
- 且 **一段時間都沒有新頁面 / 新 state**

則這兩者的組合本身就足以推動 role switch，即使尚未先發現明確的 cross-role TODO。

這樣做的目的，是讓切角色更像「探索飽和後的策略切換」，而不是只能當成 backlog cash-in 的副產品。

### `test_streamed_runtime_history_materializes_to_static_log_and_clears_dynamic`

驗證：

- run 中只保留動態短尾
- 最後能 materialize 成完整 `workflow_reflections.json`
- 中間 `workflow_reflections.jsonl` 會被移除
- 動態 list 會被清空

## 對下一次手動驗證的建議觀察點

下次你自己跑 Gadael 時，建議優先看：

1. `run_python.log`
   - 是否還反覆出現 `ProductiveLoginWall` same-scope handoff
2. `agent_status.json`
   - `browser_runtime.recent`
   - `role_cycle.value_history`
   - `workflow_opportunity.reflections`
3. `memory_samples.log`
   - RSS 是否仍在前 10 分鐘持續單向上升

## 預期效果

這一刀的目標不是直接把 coverage 拉高，而是先把 Gadael 最傷的兩件事壓住：

1. same-scope auth collapse 造成的無效跳轉
2. 高頻歷史紀錄長時間留在動態記憶體
3. reauth 成功後又立刻掉回同 family 的反覆回圈

如果這三個點壓住了，下一輪才比較值得繼續追 coverage 是否能從 40% 往上推。
