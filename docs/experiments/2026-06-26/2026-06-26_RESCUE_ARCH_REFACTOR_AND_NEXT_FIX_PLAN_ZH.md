# 2026-06-26 Rescue 架構小重構與下一步修補計畫

## 背景

前一輪 1 小時 gate 顯示：

- `Timeoff` 能跑滿，但只到 `57.97% line / 45.95% branch`，沒有回到歷史 `60-63%`。
- `Gadael` 在約 28 分鐘因 `stuck_virtual_role_no_gain` 提早停止，只到 `30.32% line / 18.40% branch`。

這說明目前問題不只是探索策略本身，而是 rescue / planning / termination 的責任邊界不夠乾淨。

使用者提出的方向是正確的：

> 補救應該先用 deterministic / history-guided redirect，不應預設用 LLM。LLM 更適合分析為什麼沒過，以及產生 planning，而不是每次 stuck 都直接救火。

因此這次先做一個小型重構，讓後續修復可以放在正確位置。

## 架構原則

### 1. Rescue policy 先 deterministic

當 run 卡住時，第一層應該使用可重現的訊號：

- coverage history
- productive family
- created object context
- workflow todo
- role-blocked frontier
- structured observer frontier
- historical productive route

這層的責任是把 agent 導回「曾經有收益或可驗證的目標」。

### 2. LLM 不當 immediate rescue executor

LLM 應該負責：

- 分析 workflow 為什麼沒過
- 找 prerequisite / role / auth / form constraint
- 產生高階計畫
- 把計畫轉成可檢查的 todo / frontier

不應該每次 stuck 都讓 LLM 臨場猜 selector 或直接亂按。

### 3. Hard stop 必須晚於 soft-block

單一 rescue tactic 沒有收益，不代表整場 run 應該結束。

例如 `Gadael` 這次的失敗：

```text
termination_reason = stuck_virtual_role_no_gain
termination_detail = ready=1 executed=1 line_delta=0.024 branch_delta=0.009
```

這其實只表示「virtual-role task window 這招暫時沒產生 coverage」，不表示：

- role frontier 用完了
- historical productive route 用完了
- structured observer 重建不出 frontier
- LLM planning 沒有可分析內容

所以它應該是 soft-block，而不是 hard termination。

## 本次小重構

### 新增 stuck virtual role outcome policy

新增 helper：

```python
_stuck_virtual_role_window_outcome_policy(...)
```

它把原本散在主迴圈裡的判斷收斂成一個 policy decision：

- `resume_improved`
- `resume_no_ready_tasks`
- `soft_block`
- `terminate`

這讓主迴圈不需要直接知道所有 rescue 細節，也讓後續可以在 `soft_block` 後接 deterministic history rescue。

### 預設 no-gain 改成 soft-block

新增設定：

```text
STUCK_VIRTUAL_ROLE_NO_GAIN_POLICY=soft_block
```

預設是 `soft_block`。

如果真的要舊行為，可以明確設：

```text
STUCK_VIRTUAL_ROLE_NO_GAIN_POLICY=hard_stop
```

這樣舊實驗仍可重現，但新的 role-value 預設不會因單次 virtual-role rescue 低收益就提前結束。

### telemetry

`agent_status.json` 的 `role_cycle` 區塊新增：

- `stuck_virtual_role_no_gain_policy`
- `stuck_virtual_role_window_policy_last`
- `deterministic_history_rescue_last`
- `deterministic_history_rescue_history`

之後看 run 時可以直接知道：

- virtual-role window 有沒有跑
- no-gain 後是 soft-block 還是 hard-stop
- 當時 ready/executed/gain 是多少
- soft-block 後有沒有接到 deterministic history/frontier rescue

### soft-block 後接 deterministic history rescue

完成第一版 helper：

```python
_run_deterministic_history_rescue(...)
```

它刻意只做 orchestration，不重新發明救援策略：

1. 先嘗試 role-blocked frontier activation。
2. 再跑既有 workflow cycle refresh。
3. workflow cycle refresh 內部會依序復用：
   - plateau / productive-family targets
   - self-bootstrap routes
   - runtime graph frontier
   - structured observer frontier
   - structured observer widget source history
   - cold storage wakeup

這代表 `stuck_virtual_role` 低收益後，run 不會直接把控制權丟給 LLM，也不會直接死亡，而是先用可重現的歷史訊號重建下一批 frontier。

目前接點：

```text
stuck_virtual_role_window -> soft_block -> deterministic_history_rescue -> resume main loop
```

如果 deterministic rescue 找到目標，`action` 會是：

- `queued_history`
- `switched_role`
- `switched_and_queued`

如果完全找不到，才會留下：

- `no_target`

這時後續才適合讓 LLM 做 diagnosis / planning，而不是 immediate selector rescue。

## 測試

### Static check

```bash
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/tests/test_gadael_role_workflow_targets.py aiguide_standalone/strategies/targeted_planning.py
```

結果：通過。

### Stuck virtual role tests

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_gadael_role_workflow_targets.py -k "stuck_virtual_role"
```

結果：`13 passed`。

新增測試確認：

- no-gain 預設會走 `soft_block`
- 只有明確設成 `hard_stop` 才會回到 termination 行為
- soft-block 後會呼叫 deterministic history rescue，並記錄 injected / role-switch telemetry

### Broader focused tests

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_gadael_role_workflow_targets.py aiguide_standalone/tests/test_bfs_temac.py -k "stuck_virtual_role or deterministic_history_rescue or role_cycle or role_blocked or workflow_prerequisite or form_backed or workflow_refresh"
```

結果：`20 passed`。

## 順手修正：targeted planning import

`test_gadael_role_workflow_targets.py` 原本從 `strategies.temac` 匯入私有 helper。

但目前 `strategies.temac` 已經是 compatibility shim，新的實作位置是：

```python
aiguide_standalone.strategies.targeted_planning
```

因此測試 import 改成直接引用 `targeted_planning`。

這也符合後續命名方向：方法可以參考 baseline，但 runtime 模組不應繼續用 baseline 名稱當主要抽象。

## 後續改進順序

### P0：Gadael / run-level rescue policy

第一段已完成：soft-block 後會接 deterministic recovery。

目前行為：

1. virtual-role no-gain 後，不結束。
2. 把該 virtual-role window 視為本輪低收益。
3. 優先嘗試：
   - role-blocked frontier
   - historical productive route
   - structured observer frontier rebuild
   - cold storage wakeup
4. 仍無候選時，才應讓 LLM 做 diagnosis / plan，不直接救火。

這是泛用 run-level 策略，不是 Gadael hardcode。

下一個細化點：

- 如果 deterministic rescue 是 `no_target`，把原因分類成：
  - no graph/frontier history
  - all candidates blocked by role
  - all candidates cooled / blacklisted
  - structured observer empty
- 這些分類再交給 LLM 做「為什麼沒過」的 planning context。

### P1：Timeoff / quota-aware planning fallback

Timeoff 1 小時 run 裡 `429` 出現很多次，代表 LLM planning half 被污染。

下一步：

- 偵測 429 或 LLM unavailable
- 暫停 LLM-heavy rescue
- 啟用 deterministic history-guided continuation
- 在 result 裡標記 `LLM quota contaminated`

這樣 run 不會因 quota 問題失去可比性。

### P2：Agilefant / severe target gap

Agilefant 仍是最大缺口。

目前已知：

- productive family 找得到
- plateau rebuild 有觸發
- 但 object/workflow success 判斷不準
- 常卡在 `editUser.action`、`projectPortfolio.action`、`databaseExport.action`

下一步應接：

- weak success 分類
- mutable object neighborhood budget
- create menu to object-type plan

### P3：Parabank / prerequisite workflow

Parabank line coverage 仍嚴重落後，但 branch coverage 不低。

下一步應接：

- transaction outcome evidence
- prerequisite source/target chain
- account/payee/loan 類 workflow 的 controlled prerequisite retry

### P4：4gaboards / regression guard

4gaboards 已接近目標，不應大改。

後續主要確保：

- child context transfer 不被破壞
- 12 分鐘仍能回到約 `37%+`

## 結論

這次不是大重構，而是把一個造成 Gadael 提早死亡的 hard-stop 決策抽出成 policy。

這個小切口有三個好處：

1. 預設避免 `stuck_virtual_role_no_gain` 直接終止 1 小時 run。
2. 為 deterministic history-guided rescue 留出清楚入口。
3. 讓 LLM 回到它比較擅長的角色：分析與 planning，而不是 immediate rescue executor。

`soft_block` 後的 deterministic redirect 已補上第一版。

下一步應進入嚴重落後 AUT 修補：

1. Agilefant：form-backed object materialization / object workflow success 分類。
2. Parabank：silent prerequisite / repeated transaction failure 推論。
3. Gadael / Timeoff：用 1 小時 gate 確認 refactor 沒有破壞歷史高點。
