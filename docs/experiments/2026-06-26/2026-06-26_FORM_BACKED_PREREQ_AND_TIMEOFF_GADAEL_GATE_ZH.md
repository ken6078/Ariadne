# 2026-06-26 Form-backed Object / Prereq 實作與 Timeoff/Gadael 1h Gate

## 目標

延續前一份 `Object Budget v2 與 Workflow Prerequisite Reasoning` 報告，這次把兩個下一步做完：

1. `form-backed object materialization`：當 create/edit/action 類頁面有表單、狀態或 coverage 證據，但沒有明確 created object URL 時，建立一個 provisional object context。
2. `silent prerequisite inference`：當 transaction/workflow family 反覆過期或低收益，而且看起來需要前置資源時，允許從 site map / frontier 裡找一次 create/open/setup 類前置路徑。

做完後要跑 `Timeoff` 與 `Gadael` 的 `role-value` 1 小時 gate：

- `rule-min=30`
- `planning-min=30`
- `max-steps=3000`

目標是確認它們仍能接近歷史高點：

- `Timeoff`：應穩定回到約 `60-63% line`
- `Gadael`：目標至少接近 `47% line`

## 本次實作摘要

### 1. Form-backed object materialization

新增一層保守的 provisional object context 推論。

觸發條件不是看 AUT 名稱，而是看一般化訊號：

- route 看起來像 create/edit/update/action/detail workflow
- action label 看起來像 submit/save/create/update
- outcome 有 coverage gain、state gain、form interaction、widget evidence 或 URL continuity
- route 不是明顯的 help/admin/news/settings/index 類殼層頁

如果分數足夠，系統會在 `created_object_contexts` 裡建立 `evidence=form_backed` 的暫時 object context，讓後續 object-local follow-up、action label budget、entity-chain cooling 有可以接上的物件。

這是為了解決 `Agilefant` 類 action route 的問題：有些 workflow 不會產生乾淨的新物件 URL，但表單與 coverage 已經證明互動是有意義的。

### 2. Silent prerequisite inference

原本 prerequisite reasoning 偏向依賴頁面上的錯誤文字，例如 `need account before loan`。

這次補上較泛用的 silent 推論：

- 同一 transaction family 反覆 pending / expired
- 沒有 created object
- 沒有明確 completion
- 當前 route 自身像 transaction source，例如 request loan / transfer / payment
- site map 或 frontier 裡存在 open/create/setup 類 resource route

符合時，會允許一次 controlled prerequisite queue。

這不是 `Parabank` hardcode。它只靠 route verb、resource noun 與 frontier/site map 候選來推論。

### 3. Guard 收緊

短跑時發現第一版 guard 太寬：

- `Agilefant` 的 `helpwithoutframes.action` 也被誤判成 form-backed object。
- `Parabank` 的 `admin.htm` / `news.htm` 也可能被誤拉進 prerequisite 推論。

因此後續收緊：

- form-backed object 排除明顯 help/admin/sitemap/news/index/settings 殼層 route。
- prerequisite inference 必須由 transaction-like source route 觸發。
- `openaccount` 本身不再拿來反推 account prerequisite，避免自我循環。

## 測試

### Static check

```bash
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/tests/test_bfs_temac.py
```

結果：通過。

### Focused tests

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_bfs_temac.py -k "form_backed_action_route_creates_provisional_object_context or crud_expiry_can_infer_silent_prerequisite_route_once or workflow_prerequisite_failure_queues_create_like_route or created_object_local_followups_skip_attempted_action_label"
```

結果：`4 passed`。

### Broader workflow/object tests

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_bfs_temac.py -k "workflow_prerequisite or form_backed or created_object or workflow_crud or workflow_widget or plateau_workflow_targets or productive_suppression"
```

結果：`27 passed`。

## 短跑驗證

在 guard 收緊前，先跑了 `Agilefant` 與 `Parabank` 8 分鐘短跑：

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode parallel \
  --profile role-value \
  --rule-min 8 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 180 \
  --group-id verify_form_prereq_v2_8m_20260626 \
  agilefant parabank
```

| AUT | Run | 結果 | 初步觀察 |
| --- | --- | --- | --- |
| Agilefant | `20260626_1608_agilefant_role-value_8m_16.8-55.4` | line `16.77%`, branch `55.37%` | form-backed 有觸發，但第一版 guard 對 help/action route 太寬 |
| Parabank | `20260626_1608_parabank_role-value_5m_18.8-58.4` | line `18.79%`, branch `58.45%` | prerequisite 在 requestloan 有正向觸發，但 admin/news 類頁面也有誤觸發 |

這場短跑的價值是找到 over-trigger，而不是證明 coverage breakthrough。

因此在進入長跑前已經把 guard 收緊。

## Timeoff / Gadael 1h Gate

### 指令

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode parallel \
  --profile role-value \
  --rule-min 30 \
  --planning-min 30 \
  --deep-min 0 \
  --max-steps 3000 \
  --group-id verify_timeoff_gadael_60m_20260626 \
  timeoff gadael
```

### 結果

| AUT | Run | 結果 | 終止 | 判定 |
| --- | --- | --- | --- | --- |
| Timeoff | `20260626_1618_timeoff_role-value` | line `57.97%`, branch `45.95%` | `shutdown_requested` at 1h | 未回到歷史高點 `60-63%` |
| Gadael | `20260626_1618_gadael_role-value_28m_30.3-18.4` | line `30.32%`, branch `18.40%` | `stuck_virtual_role_no_gain` at ~28m | 明確未達標，且提早終止 |

### Timeoff 判讀

Timeoff 沒有崩掉，也不是 coverage adapter 壞掉。

它在 1 小時內仍有少量 late recovery：

- 約 41-42 分鐘附近從 `57.23%` 漲到 `57.60%`
- 約 54 分鐘附近漲到 `57.97%`

但後半場大多時間都在：

- `Dead-End Recovery`
- `Idle Strategy`
- `Link Exploration`
- `Workflow Opportunity`
- 最後停在 `Stuck Form Submit`

log 摘要：

- `run_python.log` 中 `429` 出現 `75` 次
- token consumed 約 `4,614,868`
- `form_backed` 有觸發紀錄
- `CreatedObject` 也有觸發紀錄
- `bdd_workflow_outcomes` 裡大量 `frontier_gain=0`，只有少數正收益

因此這次 Timeoff 的問題不是「完全不能探索」，而是：

1. LLM / planning half 被 quota 429 嚴重污染。
2. workflow opportunity 有跑，但轉成高 coverage 行為的效率不足。
3. late recovery 來得太晚，沒有把最後 30 分鐘有效轉換成接近歷史高點。

### Gadael 判讀

Gadael 是更明確的 failure。

它不是跑滿 1 小時後 coverage 低，而是在約 28 分鐘就被 hard termination 停掉。

`agent_status.json` 顯示：

```text
termination_reason = stuck_virtual_role_no_gain
termination_detail = ready=1 executed=1 line_delta=0.024 branch_delta=0.009
```

這代表：

- stuck virtual role rescue 有啟動。
- rescue 執行後 coverage gain 太小。
- 目前策略把這件事當成終止條件。

這和 1 小時 gate 的設計衝突。因為在還有大量時間與 role/frontier 未充分消化前，`stuck_virtual_role_no_gain` 不應該直接 hard stop 整場 run。

更合理的泛用策略應該是：

- 把 virtual-role no-gain 降級成 soft block。
- 保存該 virtual-role tasks 與 frontier。
- 觸發 role switch / frontier rebuild / deterministic rescue。
- 只有在整體 budget、frontier、role backlog 都真的耗盡時才終止。

## 結論

這次新增的兩個泛用機制是可測的，也有在 live run 裡留下觸發痕跡。

但 Timeoff / Gadael 的 1 小時 gate 沒有通過：

- `Timeoff`：可跑滿，但只到 `57.97%`，低於歷史高點。
- `Gadael`：沒有跑滿，28 分鐘因 `stuck_virtual_role_no_gain` 提早結束。

所以目前不能說「已確認它們依然可以到歷史最高」。

比較誠實的結論是：

1. form-backed object 與 silent prerequisite 推論是安全的基礎能力。
2. 但它們不是 Timeoff/Gadael 現在最大的瓶頸。
3. 目前最需要修的是 run-level control policy：quota-aware planning 與 virtual-role no-gain 的 hard stop。

## 下一步

### 1. Gadael：stuck virtual role no-gain 改 soft-block

這是最清楚的下一刀。

規則應該是：

- 如果還沒到 timeout，且還有 role/backlog/frontier/BDD task，就不要因為單次 virtual-role rescue 低收益而結束。
- 將該 virtual role 標記成 cooling。
- 把未消化 tasks 放回 deferred frontier。
- 轉向 role switch、home breakout、structured observer frontier rebuild 或 deterministic rescue。

這是泛用策略，不是 Gadael hardcode。

### 2. Timeoff：quota-aware planning fallback

Timeoff 的 1h run 中 `429` 太多，導致後半場的 LLM planning 不可信。

建議：

- 當 429 超過閾值時，暫停 LLM-heavy rescue。
- 自動切換 deterministic workflow continuation。
- 在報告裡把該 run 標為 `LLM quota contaminated`，避免拿它和正常 quota run 直接比較。

### 3. Late recovery acceleration

Timeoff 54 分鐘才又跳 coverage，表示 late recovery 是有效但太慢。

可以做一個泛用規則：

- workflow opportunity 或 local follow-up 在後半場帶來 coverage/state gain 後
- 短時間內提高同一 productive context 的 urgency
- 暫時壓低 generic link exploration
- 如果連續無收益，再交給 cooling

這比再加更多偵測器更合理，因為問題不是看不到路，而是有收益的路沒有被快速吃完。

## Artifacts

- Timeoff run:
  - `/home/maple/AgentOccam/aiguide_standalone/results/20260626/timeoff/20260626_1618_timeoff_role-value`
- Gadael run:
  - `/home/maple/AgentOccam/aiguide_standalone/results/20260626/gadael/20260626_1618_gadael_role-value_28m_30.3-18.4`
- 前置設計報告:
  - `/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-26/2026-06-26_OBJECT_BUDGET_V2_AND_PREREQ_REASONING_ZH.md`
