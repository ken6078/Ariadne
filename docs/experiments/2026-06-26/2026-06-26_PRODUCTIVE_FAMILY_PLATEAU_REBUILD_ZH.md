# 2026-06-26 Productive Family Plateau Rebuild 驗證

## 背景

4gaboards 的 card context 已經接近目前短跑目標，因此這次不再繼續針對 4gaboards 做局部優化，而是轉向其他 AUT 的共通瓶頸。

前一輪 cross-AUT smoke 顯示：

- Parabank 與 Agilefant 都會出現 `bfs_exhausted`
- 但 plateau / frontier rebuild 常常 `injected=0`
- 這表示系統不是完全沒有探索過 productive page，而是「知道某些 family 曾經有收益」後，沒有在 frontier 用盡時把它們重新轉成可探索目標

因此這次實作目標是：

1. 讓 plateau rebuild 可以從 runtime graph 的 `productive_families` 取候選
2. 讓 `injected=0` 時留下可診斷原因，而不是只看到失敗
3. 用 Parabank / Agilefant 短跑確認是否改善

## 實作內容

### 1. productive family 進入 plateau candidate

修改 `_derive_plateau_workflow_targets`：

- 原本主要依靠 URL regex 與 site map / knowledge routes
- 現在會讀取 `ctx._graph_plan_context_latest["productive_families"]`
- 曾經帶來 coverage 或互動收益的 family，可以成為 plateau workflow target

這個設計是泛化的，沒有寫死 Parabank 或 Agilefant。

### 2. plateau rebuild 診斷

新增 `_plateau_workflow_derive_last`，並寫入 `agent_status.json` 的 `plateau_workflow_targets.last.derive`。

會記錄：

- `candidate_count`
- `source_counts`
- `top_candidates`
- `rejected.cooldown`
- `rejected.family_seen`
- `rejected.blacklisted`
- `rejected.low_score`
- `top_rejected`
- `selected`

這讓 `injected=0` 不再是黑盒子。

### 3. 測試

新增 focused tests：

- productive family 可以被 plateau workflow rebuild 注入
- low-score productive family 會留下 rejected diagnostics
- 原本 structured observer / runtime graph rebuild 測試仍通過

驗證命令：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_bfs_temac.py -k "plateau_workflow_targets or workflow_cycle_refresh_rebuilds_frontier or runtime_graph_reprime"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `5 passed`
- compile passed

## 短跑驗證

命令：

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 8 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 180 \
  --refresh-sec 30 \
  --group-id verify_productive_plateau_rebuild_8m_20260626 \
  parabank agilefant
```

## 結果摘要

| AUT | Run | Stop reason | Steps | Final line | Final branch | 結論 |
| --- | --- | --- | ---: | ---: | ---: | --- |
| Parabank | `20260626_0300_parabank_role-value_5m_18.8-58.4` | `max_steps_exhausted` | 180 | 18.79 | 58.45 | 沒有 coverage 提升 |
| Agilefant | `20260626_0307_agilefant_role-value_8m_16.8-55.4` | `shutdown_requested` | 118 | 16.77 | 55.37 | 沒有 coverage 提升 |

和前一輪相比：

- Parabank 幾乎維持在 `18.8 / 58.4`
- Agilefant 幾乎維持在 `16.8 / 55.4`

所以這次不能說 coverage 有改善。

## 觀察 1：Agilefant 的 rebuild 有成功觸發

Agilefant log 顯示：

```text
PlateauWorkflow Injected 3 workflow target(s) (bfs_exhausted:plateau, role=admin)
WorkflowCycle Refreshed 7 path(s) (bfs_exhausted) [plateau=3, bootstrap=0, graph=0, structured=0, widget_sources=4, awaken=0]
```

後面也有：

```text
PlateauWorkflow Injected 1 workflow target(s) (bfs_exhausted:plateau, role=admin)
WorkflowCycle Refreshed 2 path(s) (bfs_exhausted) [plateau=1, bootstrap=0, graph=1, structured=0, widget_sources=0, awaken=0]
```

這表示 productive-family plateau rebuild 不是死碼。

但它沒有轉成 coverage gain，原因是後面又回到：

- `editUser.action`
- `projectPortfolio.action`
- `databaseExport.action`
- `systemSettings.action`

這些 family 有互動，但後續多半被 actionability cooldown、stuck form submit 或 low-yield policy 擋住。

## 觀察 2：Parabank 找得到 productive family，但被 blacklist 全部擋住

Parabank 最後一次 plateau 診斷：

```json
{
  "candidate_count": 4,
  "source_counts": {
    "productive_family": 4
  },
  "rejected": {
    "cooldown": 0,
    "family_seen": 0,
    "blacklisted": 4,
    "low_score": 0
  }
}
```

top candidates 是：

- `openaccount.htm`
- `billpay.htm`
- `contact.htm`
- `updateprofile.htm`

但全部被 `blacklisted` 擋掉。

這代表 Parabank 的瓶頸不是「不知道該去哪」，而是：

1. 這些頁面曾經反覆低收益，所以被黑名單化
2. 但 runtime graph 又認為它們仍是 productive family
3. 目前 policy 中 blacklist 比 productive signal 更硬

## 觀察 3：Agilefant 找得到 productive family，但被 cooldown 全部擋住

Agilefant 最後一次 plateau 診斷：

```json
{
  "candidate_count": 5,
  "source_counts": {
    "productive_family": 5
  },
  "rejected": {
    "cooldown": 5,
    "family_seen": 0,
    "blacklisted": 0,
    "low_score": 0
  }
}
```

top candidates 是：

- `systemSettings.action`
- `projectPortfolio.action`
- `portlets.action?collectionId=10`
- `editUser.action?userId=5`
- `login.jsp`

全部被 cooldown 擋掉。

這代表 Agilefant 的瓶頸也不是「找不到候選」，而是 productive signal 和 cooldown 之間缺少仲裁。

## 結論

這次修改有兩個有效成果：

1. plateau rebuild 已經能讀取 productive family
2. `injected=0` 的原因變得可觀測

但對 coverage 沒有直接幫助。

新的清楚瓶頸是：

- Parabank：productive family 被 blacklist 一刀切掉
- Agilefant：productive family 被 cooldown 一刀切掉

因此下一個泛化策略不應該繼續加更多 frontier 來源，而應該做：

## 下一步建議：productive signal arbitration

設計方向：

1. blacklist / cooldown 不應該永久壓過 productive evidence
2. 如果某 family 最近曾有 coverage gain、state transition、successful form payload、或 workflow todo completion，應該允許一次 controlled retry
3. retry 不能無限制，必須有 budget
4. retry 後若仍無 gain，再把 blacklist/cooldown 加強

可命名為：

```text
productive-family probation retry
```

或：

```text
evidence-weighted cooldown override
```

核心規則：

- `productive_family score 高`
- 且 `blacklist/cooldown reason 是 low-yield 類`
- 且 `最近 N steps 沒重試過`
- 則允許重新進 frontier 一次
- 若重試後仍沒有 coverage / new state / created object / useful widget，才恢復更長 cooldown

這比直接移除 blacklist/cooldown 安全，因為它只對有證據的 family 開小窗口。

## 目前判斷

我建議下一刀做這個，而不是再追 4gaboards 的 local card urgency。

理由：

- 4gaboards 已經接近短跑目標
- Parabank / Agilefant 的 failure mode 現在被診斷清楚
- 這個策略是跨 AUT 的，不是頁面 hardcode
- 論文敘事上也更像 generalized stagnation control

## Artifacts

- Parabank:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_0300_parabank_role-value_5m_18.8-58.4/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_0300_parabank_role-value_5m_18.8-58.4/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_0300_parabank_role-value_5m_18.8-58.4/logs/run_python.log)

- Agilefant:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_0307_agilefant_role-value_8m_16.8-55.4/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_0307_agilefant_role-value_8m_16.8-55.4/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_0307_agilefant_role-value_8m_16.8-55.4/logs/run_python.log)
