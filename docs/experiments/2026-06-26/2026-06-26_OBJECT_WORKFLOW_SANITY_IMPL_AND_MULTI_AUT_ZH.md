# 2026-06-26 Object Workflow Sanity Check 實作與多 AUT 驗證

## 目標

這次目標是把「create / workflow action 是否真的產生可追蹤的新物件」判斷得更細。

之前系統已經有 `WorkflowCRUD` pending ledger，但判斷仍偏粗：

- action 後 URL 或 state 有變化時，容易被當成 workflow 成功
- 但某些 AUT 其實只是切到既有 object selector、help page、settings page 或 workflow shell
- 這會讓 agent 誤以為「已經 create 成功」，後面繼續沿著錯的 chain 探索

所以這次不是新增 AUT-specific hardcode，而是把 workflow outcome 的成功證據分級。

## 實作內容

### 1. `success_strength` 分類

在 `WorkflowOpportunity` outcome 裡新增成功強度分類：

- `coverage_success`：line / branch coverage 有實際成長，這永遠是強證據
- `object_success`：structured observer 看到新的 entity route 或 DOM object delta
- `workflow_widget_success`：沒有新物件，但出現可延續 workflow 的 widget
- `navigation_selector_no_object`：像是 object id / selector / search / choose / switch 類動作，但沒有新物件證據
- `weak_success_no_object`：create-like action 只有 URL/state 變化，沒有 coverage/object/widget 證據
- `coverage_gain_without_object`：CRUD pending 過期時，有 coverage gain 但沒有新物件
- `workflow_widget_without_object`：有 workflow widget，但 CRUD create object 沒被確認

這樣我們不再把所有「看起來有變化」都塞進同一個 useful bucket。

### 2. create-like 弱成功降級

如果 action 是 create-like，但只得到 URL/state change：

- 不直接當成強 workflow success
- outcome 會標成 `weak_success_no_object`
- pending CRUD 到期時寫入明確原因
- 對應 cooldown reason 會變成 `crud_weak_success_no_object`

這避免 Agilefant 這種「切頁 / selector / help route 看似進展」被誤當成新物件建立。

### 3. navigation selector 偵測

加入泛化 selector 偵測，不綁特定 AUT：

- object id / objectId
- quick search / search / filter / lookup
- choose / select / selection / switch
- user/project/board/account/customer/iteration/story/task id
- 中文的查詢、搜尋、篩選、切換、選擇、跳轉

這類 action 可以是有效 navigation，但不應該被當成「create object 成功」。

### 4. CRUD 過期原因細分

`WorkflowCRUD` pending 過期時，現在會記錄較細原因：

- `weak_success_no_object`
- `navigation_selector_no_object`
- `coverage_gain_without_object`
- `workflow_widget_without_object`
- `no_created_object_observed`

這讓後續分析能知道瓶頸是：

- object detection 太弱
- action 本來就只是 selector / navigation
- workflow widget 有出現但沒有 materialized object
- 還是真的 create 沒成功

## 命名整理

這次也把 runtime 內部一些直接叫 `temac` 的命名整理成中性名稱。

已改：

- `strategies/temac.py` 的主要實作移到 `strategies/targeted_planning.py`
- `strategies/targeted_tasks.py` 改 import `targeted_planning`
- `AgentContext` 內部狀態由 `_temac_*` 改成 `_targeted_*`
- launcher registry 主名稱改為 `BENCHMARK_EVALUATION_AUTS`
- launcher helper 主名稱改為 `benchmark_*`
- CLI 新增 `--targeted-*` 參數
- 測試名稱改成 benchmark / targeted planning

保留：

- `strategies/temac.py` compatibility shim
- `TEMAC_EVALUATION_AUTS` / `temac_*` alias
- `--temac-*` 舊 CLI alias
- `docker/temac_candidates/*` 舊 compose 路徑

保留原因是避免舊實驗命令、舊 artifact、舊 notebook 直接壞掉。新程式路徑應該使用 targeted / benchmark 命名。

## 單元測試

通過：

```text
pytest aiguide_standalone/tests/test_bfs_temac.py -k "WorkflowObjectEvidence or Targeted or pre_deep_logic_runs_once or plateau_workflow_targets or workflow_cycle_refresh_rebuilds_frontier or runtime_graph_reprime"
45 passed
```

```text
pytest aiguide_standalone/tests/test_parallel_launcher.py
29 passed
```

```text
py_compile main.py targeted_planning.py targeted_tasks.py temac.py launcher.py parallel_launcher.py
passed
```

另外修正了 launcher 測試中舊期待：

- 目前預設 `ENABLE_KNOWLEDGE_PERSISTENCE=0`
- 這符合「沒有開 KB 時，不應該用外部 seed / KB」的方向
- 所以測試期待從 `1` 改成 `0`

## 多 AUT 短跑驗證

命令：

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 140 \
  --refresh-sec 30 \
  --group-id verify_object_workflow_sanity_5m_20260626 \
  timeoff realworld 4gaboards gadael parabank agilefant
```

全部 AUT 都正常 exit 0。

| AUT | Run | Step | Line | Branch | Termination |
| --- | --- | ---: | ---: | ---: | --- |
| Timeoff | `20260626_0631_timeoff_role-value_5m_38.0-25.3` | 53 | 38.03 | 25.29 | shutdown_requested |
| Realworld | `20260626_0637_realworld_role-value` | 51 | 85.26 | 72.93 | shutdown_requested |
| 4gaboards | `20260626_0642_4gaboards_role-value_5m_31.9-24.3` | 11 | 31.88 | 24.29 | shutdown_requested |
| Gadael | `20260626_0648_gadael_role-value` | 10 | 25.32 | 13.95 | shutdown_requested |
| Parabank | `20260626_0654_parabank_role-value_4m_19.4-58.6` | 140 | 19.41 | 58.65 | max_steps_exhausted |
| Agilefant | `20260626_0700_agilefant_role-value` | 64 | 16.77 | 55.37 | shutdown_requested |

## 觸發情況

### Timeoff

`success_strength`：

- `coverage_success`: 7
- `object_success`: 8
- `workflow_widget_success`: 4

CRUD reason：

- `coverage_gain_without_object`: 1
- `navigation_selector_no_object`: 1

觀察：

- Timeoff 仍然有真 object evidence
- log 中有 `CreatedObject created 1 context`
- 也有 `WorkflowCRUD create_confirmed`
- 這代表新規則沒有把 Timeoff 的有效 create/object path 誤殺

### Realworld

`success_strength`：

- `coverage_success`: 6
- `workflow_widget_success`: 13

CRUD reason：

- `coverage_gain_without_object`: 3
- `navigation_selector_no_object`: 7
- `workflow_widget_without_object`: 3

觀察：

- Realworld 這次完整跑滿短段，不再是 1 分鐘死亡
- 但它大量停在 workflow widget / selector 型路徑
- 這表示下一步可以針對「workflow widget 沒轉成 object 或 commit」做更精準的 continuation

### 4gaboards

`success_strength`：

- `coverage_success`: 5
- `workflow_widget_success`: 1

CRUD reason：

- `coverage_gain_without_object`: 3

觀察：

- 5 分鐘達到 line 31.88 / branch 24.29
- 沒有早期 0.x coverage 停止
- 但這次沒有 `object_success`，表示它有 coverage 與 widget progress，但 materialized object evidence 還是不夠
- 這支持後續要加強 modal/card 產物辨識，而不是再盲目放寬 exploration

### Gadael

`success_strength`：

- `coverage_success`: 4

CRUD reason：

- `coverage_gain_without_object`: 1
- `navigation_selector_no_object`: 1

觀察：

- launcher / agent 沒有閃退
- 短跑 coverage 偏保守，但 run 完整切到下一個 AUT
- 新分類有抓到 navigation-selector 型失敗，不是單純卡死

### Parabank

`success_strength`：

- `coverage_success`: 11
- `workflow_widget_success`: 8

CRUD reason：

- `coverage_gain_without_object`: 2
- `navigation_selector_no_object`: 9
- `no_created_object_observed`: 5

觀察：

- Parabank 沒被新規則傷到，短跑 branch 到 58.65
- 但 openaccount / requestloan 類 workflow 很多是 navigation selector 或 prerequisite 未完成
- 後續更像要做 prerequisite-aware workflow completion，而不是 object evidence 本身

### Agilefant

`success_strength`：

- `coverage_success`: 7
- `workflow_widget_success`: 8
- `weak_success_no_object`: 1

CRUD reason：

- `coverage_gain_without_object`: 4
- `navigation_selector_no_object`: 8
- `weak_success_no_object`: 1
- `workflow_widget_without_object`: 2

關鍵 log：

```text
Outcome useful kind=bdd_logic_frontier target=http://agilefant.com/creating-stuff/... strength=weak_success_no_object object_evidence=0
WorkflowCRUD expired id=crud-5-1 reason=weak_success_no_object family=/agilefant/helpwithoutframes.action label=creating_new_products
```

觀察：

- 新機制確實抓到 Agilefant 的假 create success
- 但短跑 coverage 仍只有 line 16.77 / branch 55.37
- 這表示目前改善主要是「診斷與避免錯誤延伸」，還沒有把 agent 推向真正 create/edit commit completion

## 結論

這次改動有用，但更像第一階段基礎設施，不是最終 coverage 提升刀。

確認有用的地方：

1. 不是死碼：6 個 AUT 都出現 `success_strength` 分類
2. Timeoff 沒被誤傷：仍有 `object_success` / `create_confirmed`
3. Agilefant 的假成功被抓到：`weak_success_no_object` 有實際觸發
4. Realworld / Parabank / Gadael 的 selector/no-object failure mode 被記錄得更清楚
5. sequential launcher 完整跑完 6 AUT，沒有中途閃退

尚未解決：

1. Agilefant 還沒有因此明顯突破 coverage
2. 4gaboards 仍缺 materialized object evidence
3. Realworld / Parabank 很多 workflow widget 沒有轉成 commit/object
4. `coverage_gain_without_object` 目前只記錄，不會主動決定下一個 recovery strategy

## 下一步建議

我建議下一步不要再只加 cooldown。

比較泛化的一刀是：

### Verified workflow completion retry

當一條 workflow 有：

- `workflow_widget_success`
- 或 `coverage_gain_without_object`
- 但 CRUD object 沒確認

系統不應該馬上放棄，也不應該無限重試。

可以給它一次 bounded completion retry：

1. 從 structured observer 找同一 modal/form/container 內的 submit/save/confirm/next
2. 如果已經按過 submit，找 detail/list/object link
3. retry 只給 1 次或 2 次
4. retry 後仍沒有 coverage/object/widget gain，就加重 cooldown

這比單純放寬 frontier 更合理，因為它只針對「已經有中間證據但還沒完成」的 workflow。

對 AUT 的預期：

- Timeoff：應該不太傷，因為它已有 object_success
- 4gaboards：可能幫 card/modal completion
- Realworld：可能幫 transaction form commit
- Parabank：可能幫 requestloan/openaccount 前置與提交
- Agilefant：可能幫 edit/create menu 走到真正 save
- Gadael：可能幫 admin edit/request form 完成

