# 2026-06-29 Parabank / Agilefant 修補與單 AUT 驗證

日期：2026-06-29  
目的：針對目前最後兩個明顯落後覆蓋律的 AUT，先做一輪實際修補，再做單 AUT live 驗證，確認目前瓶頸是否有被推進。

---

## 1. 這輪想解的問題

### Parabank

近期 Parabank 的主要症狀不是完全沒看到高價值 workflow，而是：

1. `requestloan.htm` 已經會推回 `openaccount.htm` 這類 prerequisite；
2. 但 prerequisite target 常常還帶著舊的 visited / cooldown / low-yield demotion；
3. 後段又容易漂去 `api-docs`、`wsdl` 或 service endpoint 這類低價值路線。

### Agilefant

近期 Agilefant 的核心問題是：

1. 有價值 target 其實會出現；
2. 但 productive activation 太慢；
3. created-object fallback target 沒有真正被 urgent activation 路徑吃進去；
4. 後面又容易被 `portlets.action` family 拉回低收益循環。

---

## 2. 本輪實作修補

### 2.1 Parabank：prerequisite reinjection 真的重新打開 target

在 [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:8920) 新增：

- `_reopen_workflow_prerequisite_target(ctx, url)`

這個 helper 會在 prerequisite 被重新排回 frontier 前，主動清掉：

- `_visited_links`
- actionability cooldown
- similarity cooldown
- workflow demotion
- low-yield 類 page / family blacklist

但會保留 auth / unsafe 類 block，不會把安全邏輯一起洗掉。

然後在：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:8984)
- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:9113)

讓 prerequisite queueing 在 reinject 前先呼叫 reopen。

### 2.2 Parabank：修正 compound route 名稱辨識

在：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:9017)
- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:9023)

擴大 workflow route regex，讓這些黏在一起的 route 名稱能正確被 prerequisite logic 看見：

- `requestloan`
- `billpay`
- `openaccount`
- `findtrans`
- `updateprofile`

這是因為原本 `requestloan` 這種 compound token 不一定會被舊 regex 穩定命中。

### 2.3 Parabank：把 docs / wsdl / service endpoint 視為低價值 target

在 [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:14962) 附近，擴大 plateau low-value filtering：

- `api-docs`
- `docs`
- `openapi`
- `redoc`
- `swagger`
- `swagger-ui`
- `wsdl`

另外在 [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:15006) 加入：

- raw `?wsdl` 判定
- `/services/` 且不是 `.htm/.html/.action/.do` 的 generic service endpoint 過濾

這是為了避免又被：

- `/parabank/api-docs`
- `/parabank/services/store-01V2?wsdl`

這類路徑吸走後段預算。

### 2.4 Agilefant：讓 created-object fallback target 真的進 urgent activation

在 [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:15220) 起，把：

- `ctx._created_object_context_fallback_targets`

納入 plateau / productive target derivation。

同時更新：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:14884)
- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:15385)
- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:15945)

讓 `created_object_fallback_target` 成為可信的 productive activation source。

這一刀的目的是讓已經有 object / workflow evidence 的 target，不要只是存在 log 裡，而是真的能被 urgent 路徑抬高。

### 2.5 測試穩定性：memory guard 測試匯入口徑修正

在 [test_browser_error_recovery.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_browser_error_recovery.py:228) 起，統一改成 patch / import：

- `aiguide_standalone.main`

避免測試 patch 到另一個 module instance。

---

## 3. 單元測試驗證

### 新增 / 強化的關鍵測試

在 [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py:1053)：

- `test_productive_target_activation_urgency_uses_created_object_fallback_target`

在 [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py:3970)：

- `test_workflow_prerequisite_retry_reopens_low_yield_target`

在 [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py:4158)：

- `test_plateau_workflow_targets_filter_api_docs_and_wsdl_targets`

### 測試結果

以 workspace root + `PYTHONPATH=/home/maple/AgentOccam` 口徑執行：

1. `aiguide_standalone/tests/test_bfs_temac.py`
   - `244 passed, 5 subtests passed`

2. `test_browser_error_recovery.py`
   `test_parallel_launcher.py`
   `test_parabank_login_and_jacoco.py`
   `test_agilefant_adapter.py`
   `test_auth_bootstrap_scripts.py`
   - `66 passed, 13 subtests passed`

---

## 4. Live 驗證方式

遵守目前硬體限制：

- 一次只跑一個 AUT
- `role-value` profile
- sequential
- 先做短驗證確認方向，不直接同時堆多個 AUT

### Parabank 驗證 run

結果目錄：

- [20260629_0610_parabank_role-value_6m_18.8-58.4](/home/maple/AgentOccam/aiguide_standalone/results/20260629/parabank/20260629_0610_parabank_role-value_6m_18.8-58.4)

### Agilefant 驗證 run

結果目錄：

- [20260629_0617_agilefant_role-value](/home/maple/AgentOccam/aiguide_standalone/results/20260629/agilefant/20260629_0617_agilefant_role-value)

---

## 5. Live 驗證結果

## 5.1 Parabank

### 觀察到的正向變化

從 [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/parabank/20260629_0610_parabank_role-value_6m_18.8-58.4/logs/agent_status.json:1) 可見：

- 約 `0h06m25s`
- `132` steps
- `18.79%` line
- `58.45%` branch

且 log 顯示這次 run 的主要注意力確實落在：

- `openaccount.htm`
- `requestloan.htm`

而不是晚段亂飄去 docs / wsdl。

另外在 [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/parabank/20260629_0610_parabank_role-value_6m_18.8-58.4/logs/agent_status.json:126) 附近可看到：

- `prerequisite_reasoning = true`
- `mode = "crud_expiry_inference"`
- `source_url = requestloan.htm`
- target 重新指向 `openaccount.htm`

這代表 prerequisite 推理鏈本身是活的，而且 reinjection 也真的回到高價值 route。

### 仍然沒解掉的問題

這次 Parabank 沒有被 docs / wsdl 吸走，但仍卡在：

1. `openaccount` / `requestloan` 之間的 form-loop
2. repeated bad submit / cooldown
3. 最後瀏覽器或 AUT 進入不可恢復狀態

從同一份 [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/parabank/20260629_0610_parabank_role-value_6m_18.8-58.4/logs/agent_status.json:1) 可見：

- `stage = "Error Recovery"`
- 當前 family 仍是 `/parabank/openaccount.htm`
- runtime issue 裡有大量 `requestLoan` HTTP 400

### 目前判讀

Parabank 這輪修補是有效的，但效果是：

- **把注意力拉回正確 workflow**
- **把真正剩下的瓶頸暴露得更清楚**

不能說 Parabank 已解掉。  
現在最主要的剩餘問題是：

- prerequisite completion evidence 不夠穩
- form submission retry 邏輯還會把 agent 困在 `openaccount/requestloan` family
- 後段 error recovery 還不夠強

## 5.2 Agilefant

### 觀察到的正向變化

從 [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/agilefant/20260629_0617_agilefant_role-value/logs/agent_status.json:1) 可見：

- 約 `0h07m51s`
- `103` steps
- `21.10%` line
- `58.51%` branch

這次重要的是，log 裡有明確看到：

- `projectPortfolio.action`
- `editBacklog.action?backlogId=5`
- `created_object_fallback_activation`

例如：

- [workflow_todos.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/agilefant/20260629_0617_agilefant_role-value/logs/workflow_todos.json:48)
- [workflow_widget_todos.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/agilefant/20260629_0617_agilefant_role-value/logs/workflow_widget_todos.json:56)
- [created_object_fallback_activation_outcomes.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/agilefant/20260629_0617_agilefant_role-value/logs/created_object_fallback_activation_outcomes.json:1)

這代表 created-object fallback target 已經不是只有被記錄，而是真的進入 activation 流程。

### 仍然沒解掉的問題

雖然有更早吃到高價值 target，但後面還是持續被：

- `/agilefant/portlets.action?collectionId=2`
- `/agilefant/portlets.action?collectionId=3`

拉回去。

相關證據可見：

- [graph_plan_context_latest.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/agilefant/20260629_0617_agilefant_role-value/logs/graph_plan_context_latest.json:36)
- [bdd_workflow_outcomes.json](/home/maple/AgentOccam/aiguide_standalone/results/20260629/agilefant/20260629_0617_agilefant_role-value/logs/bdd_workflow_outcomes.json:470)

### 目前判讀

Agilefant 這輪修補也是方向正確，但效果是：

- **高價值 target 出現得更早**
- **created-object fallback activation 有 live 證據**

但還不能說已突破 coverage 缺口。  
目前真正卡住它的，是：

- local profitable chain 追打還不夠硬
- `portlets.action` family 的弱收益拖曳仍然太強

---

## 6. 這輪最重要的結論

1. **Parabank 修補有效，但目前改善的是 target 對準，不是最終 coverage。**
2. **Agilefant 修補有效，但目前改善的是 target 啟動時機，不是整條高價值鏈的完成率。**
3. **這兩個 AUT 都還沒有達到「已修好」的程度，但現在的失敗模式已經比之前清楚很多。**

---

## 7. 下一刀建議

### Parabank

優先順序：

1. `openaccount` / `requestloan` form-loop 抑制
2. prerequisite completion evidence persistence
3. browser / app collapse 後的更強 recovery guard

### Agilefant

優先順序：

1. 對 `projectPortfolio` / `editBacklog` 給更短窗但更硬的 local chase budget
2. 對 `portlets.action` 的 weak/no-gain 迴圈做更 aggressive demotion
3. 避免剛有 productive evidence 就又被 family-level broad exploration 稀釋

---

## 8. 保守研究結論用語

若要寫進論文或簡報，這輪最安全的說法是：

> Parabank 與 Agilefant 的新修補已在單 AUT live run 中展現方向性改善。Parabank 顯示 prerequisite workflow target 對準變好，Agilefant 顯示 created-object fallback target 已能更早進入 productive activation；然而兩者目前仍未形成足夠 coverage 提升，分別受限於 form-loop / recovery 問題與 portlets-family 拖曳問題。

---

## 9. 第二輪修補（待使用者 rerun 驗證）

在讀完後續 40 分鐘結果後，又補了兩個更直接的修正：

### 9.1 Parabank：封住 workflow TODO / reflection 的 low-value docs 注入

第一輪雖然已在 plateau target derivation 過濾：

- `api-docs`
- `swagger`
- `wsdl`
- service endpoint

但最新 40 分鐘 run 顯示，這些低價值 route 仍可能從：

- `workflow_reflection`
- `workflow_todo`
- `graph_frontier_after_success`

被重新灌回探索主線。

因此本輪改成：

1. `workflow_success_reflection_targets` 最終輸出前再次過濾 low-value follow-up
2. `record_workflow_success_reflection` 立刻排隊前也跳過 low-value target
3. `workflow_todo_update_from_reflection` 建立 ledger 時直接拒收 low-value target
4. `workflow_todo_requeue_pending` 若遇到低價值 follow-up，直接標記 `expired`

這一刀的目的很單純：**不要讓 Parabank 再從非 plateau 路徑漂回 Swagger UI。**

### 9.2 Agilefant：active chain focus guard

後續 40 分鐘 Agilefant run 顯示：

- `projectPortfolio.action`
- `editBacklog.action`
- `editProject.action`
- `editProduct.action`

這條高價值鏈雖然已經被看到，但 agent 仍會被：

- `listUsers.action`
- `listTeams.action`
- `contextView.action?contextName=backlog`
- `portlets.action`

這些 admin / hub 頁面稀釋。

因此本輪新增：

- `Agilefant chain focus guard`

當 active workflow chain 已經建立，而且目前又漂到上述 distractor route 時，系統會：

1. 從同 chain 的 `workflow_todos` 與 fallback targets 抽出高價值 follow-up
2. 直接導回 `editBacklog` / `editProject` / `projectPortfolio` 類 route
3. 同時延長 chain 的短窗壽命，避免剛回到高價值鏈又立刻過期

這一刀的核心目標是：**把「看到 target」升級成「真的沿著 profitable chain 多打幾步」。**

### 9.3 第二輪修補的單元測試

新增測試包括：

1. low-value `api-docs` follow-up 不應進入 workflow todo
2. Agilefant 在 active chain 且漂到 `listUsers.action` 時，應導回 `editBacklog.action`

目前測試結果：

- `test_bfs_temac.py`: `246 passed, 5 subtests passed`
- supporting suites: `66 passed, 13 subtests passed`

### 9.4 狀態

截至本文件更新時，**第二輪修補尚未做新的 live rerun**。  
因此目前能保守聲稱的是：

- code 已改
- unit / regression tests 已過
- 真正 coverage 是否進一步往目標推進，仍需下一次單 AUT rerun 驗證
