# 2026-06-26 Object Budget v2 與 Workflow Prerequisite Reasoning

## 目標

這次先做兩個泛用改進：

1. `Agilefant` 類型的 mutable object workflow：避免同一個 business object 一直重複吃同一種 edit/detail action，讓後續 local follow-up 有機會被執行。
2. `Parabank` 類型的 prerequisite workflow：當交易流程失敗是因為前置條件未滿足時，能把探索導回建立前置資源的路徑，而不是繼續撞同一個 terminal action。

兩者都刻意避免寫成 AUT-specific hardcode。這次設計的核心不是「看到 Agilefant 就怎樣」或「看到 Parabank 就怎樣」，而是用 object/action label、錯誤訊息、resource noun、route verb、frontier/site map 這些一般訊號做判斷。

## 改動一：Object-local action label budget

### 問題

先前的 object-local follow-up 會把新物件附近的互動重新排進 frontier，但粒度還不夠細。

如果同一個物件附近反覆出現：

- `Edit Project`
- `Edit User`
- `Edit Iteration`
- 同一種 detail/edit 按鈕

系統可能會一直把它們當成仍值得嘗試的 local action。這對 `Agilefant` 這類 mutable object 很傷，因為 coverage 常常卡在「同一物件的 edit/detail surface」，而不是繼續往 task、iteration、assignment、member 這些下一層 workflow 走。

### 新策略

這次在 created object context 裡加入 action label 層級的 outcome memory：

- 每個 object context 會記住該物件附近已嘗試過的 action label。
- 成功、失敗、已排程過的 local follow-up 都會被記錄。
- 下一輪產生 object-local follow-up 時，會跳過同一個物件上已經嘗試過的同語意 action。
- 但匿名 icon/button 不會被直接砍掉，只會保留成低優先序候選，避免傷到 `4gaboards` 那種 object card 裡只有圖示按鈕的情境。

這個機制比較像「同一個物件附近的行為去重」，而不是單純 family cooling。它的好處是可以保留同 family 的其他 action，例如已經試過 `Edit Project` 後，仍然允許 `Add Task` 或 `Add Member` 被提升。

## 改動二：Workflow prerequisite reasoning

### 問題

`Parabank` 這類 AUT 常見的瓶頸不是 agent 不知道交易頁面在哪，而是交易本身需要前置資源。

例如：

- request loan 可能需要 account
- transfer funds 可能需要 source/target account
- bill pay 可能需要 payee/account

如果 agent 一直重試後續交易，但前置資源沒有建立，coverage 會看起來有一點點動，但 workflow 實際上沒有被完成。

### 新策略

這次加入 prerequisite reasoning：

1. 在 workflow outcome no-gain 或失敗時，掃描當前頁面的錯誤/提示訊息。
2. 判斷訊息是否同時包含：
   - prerequisite signal，例如 `must`、`need`、`required`、`before`、`first`
   - resource noun，例如 `account`、`customer`、`user`、`payee`
3. 從 site map、knowledge routes、既有 frontier 中找 create/open/new/setup 類路徑。
4. 將最可能滿足前置條件的 route 放回 high-priority frontier。
5. 同時建立 workflow todo，讓 agent 後面能用 workflow 機制接續。

這個設計不是綁 Parabank。只要某個 AUT 在流程失敗時提供「需要某資源」的訊號，並且 frontier/site map 裡存在建立該資源的候選 route，就能被套用。

## 驗證測試

### Static check

```bash
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/tests/test_bfs_temac.py
```

結果：通過。

### Focused tests

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_bfs_temac.py -k "created_object_local_followups_skip_attempted_action_label or workflow_prerequisite_failure_queues_create_like_route or workflow_crud_pending_expires_without_created_object or transferred_card_context_generates_card_local_followups"
```

結果：`4 passed`。

這裡確認了：

- 同一物件上已嘗試過的 `Edit Project` 不會重複排入。
- 同一物件上未嘗試過的 `Add Task` 仍會留下。
- prerequisite 訊息能把 `/parabank/openaccount.htm` 這類 create/open route 排回 frontier。

### Broader workflow/object tests

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_bfs_temac.py -k "workflow_prerequisite or created_object or workflow_crud or workflow_widget or plateau_workflow_targets or productive_suppression"
```

結果：`26 passed`。

中途有兩個 regression 被修掉：

- 測試用 minimal context 缺少 `enable_plantree`。
- 匿名 object button 被過度過濾，會傷到 `4gaboards` 的 icon/menu 類互動。

修完後 broader tests 全部通過。

## 短跑驗證

### 指令

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode parallel \
  --profile role-value \
  --rule-min 8 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 180 \
  --group-id verify_prereq_object_v2_8m_20260626 \
  agilefant parabank
```

兩個 AUT 都正常結束，沒有 runner crash。

## 結果

| AUT | Run | 結果 | 終止原因 | 初步判讀 |
| --- | --- | --- | --- | --- |
| Agilefant | `20260626_1549_agilefant_role-value_8m_16.8-55.4` | line `16.77%`, branch `55.37%` | `shutdown_requested` | 沒有明顯提升，接近近期短跑水準 |
| Parabank | `20260626_1549_parabank_role-value_5m_19.2-58.7` | line `19.16%`, branch `58.75%` | `max_steps_exhausted` | 比近期低點略好，但低於先前短跑 best `19.77% / 58.95%` |

這次短跑不能說已經帶來明確 coverage breakthrough。

比較合理的說法是：

- 新機制在 unit / focused tests 中可證明有效。
- live run 沒有壞掉，也沒有明顯 regression。
- 但兩個新機制在短跑中自然觸發不足，所以 coverage 改善有限。

## 觸發分析

### Agilefant

log 顯示仍有大量：

- `WorkflowCRUD pending`
- `WorkflowCRUD expired`
- `navigation_selector_no_object`
- `workflow_widget_without_object`
- `coverage_gain_without_object`

這表示目前最大問題不是「created object context 裡 action 重複太多」，而是更上游：很多 Agilefant 的互動沒有被 materialize 成穩定 object context。

換句話說，這次新增的 action label budget 是有用的防重複機制，但它需要先有 created object context 才能發揮。這次 live run 裡 object evidence 不夠，所以它沒有太多舞台。

### Parabank

prerequisite reasoning 在測試中可以正確把 prerequisite failure 導回 open account，但這次 live run 沒有看到自然的 `WorkflowPrereq` 觸發。

可能原因：

- 當下頁面沒有掃到明確的 prerequisite/error message。
- workflow outcome 被 coverage/frontier transition 吃掉，沒有進入 prerequisite no-gain 分支。
- Parabank 的失敗有時不是文字錯誤，而是 silent no-op 或頁面回到既有表單。

所以 Parabank 這次略好，主要仍是既有 `ProductiveSuppression` / `PlateauWorkflow` 類機制在撐，不應該過度歸功於新 prerequisite reasoning。

## 結論

這次兩個泛用改進是安全的、可測的，而且沒有明顯傷到既有 workflow/object 測試。

但短跑結果也很清楚：

1. `Agilefant` 的下一個瓶頸不是 local action 去重，而是 object materialization 不足。
2. `Parabank` 的下一個瓶頸不是只有 visible error prerequisite，而是 silent prerequisite / repeated transaction failure 也要能被推論。

因此目前離目標還有距離：

- `Agilefant` 目標約 `38.7% line`，目前短跑約 `16.77% line`。
- `Parabank` 目標約 `33% line`，目前短跑約 `19.16% line`。

## 下一步建議

### 1. Agilefant：form-backed object materialization

當 create/edit/action 類 workflow 帶來 coverage gain 或 state gain，但沒有明確新 URL 時，應該用 route、form fields、button label、success/transition evidence 建立一個 provisional object context。

例如：

- `editUser.action?userId=...`
- `projectPortfolio.action`
- `editProject.action`
- collection/portlet 頁面上的 newly visible row/card

這可以讓 object-local follow-up 和這次的 action label budget 真正接上。

## 2026-06-26 補充實作：entity action route 也能建立 provisional context

後續檢查發現，第一版 `form-backed object materialization` 還是太依賴 action/text 內出現 `create / save / edit / open` 這類動詞。

這對 Agilefant 不夠，因為它常見的頁面像：

- `projectPortfolio.action`
- `editUser.action?userId=...`
- `portlets.action`

其中有些 route 明顯是 business entity surface，但 URL 或 selector 不一定帶 `save/create/edit` 動詞。

### 這次改動

修改 `_workflow_form_backed_object_contexts`：

1. 先確認 route / query / label 有 business entity 訊號。
2. 保留原本 create/save/edit/open 動詞判斷。
3. 另外允許一種新情況：
   - route 是 `.action`
   - route 像 entity surface
   - 且至少有一種強 evidence：
     - coverage gain
     - state gain
     - new widget
     - new form field
     - new submit control
     - entity id query
4. 通過後給 `action_route_signal` 小幅 evidence bonus。

同時修改 `_workflow_crud_update_from_outcome`：

- 即使 outcome 本身不是傳統 create-like action
- 只要 provisional form-backed context 已經通過 guard
- 也可以建立 `create_confirmed` ledger entry 與 `created_object_context`

這樣 `projectPortfolio.action` 類頁面才會真正進入 object-local follow-up pipeline。

### 為什麼不是 Agilefant hardcode

這個規則沒有檢查 `aut_name == agilefant`。

它用的是一般訊號：

- `.action` route
- entity route token
- coverage/state/form/widget evidence
- noise route negative guard

所以同類型舊式 Java/Struts/action-based Web AUT 也能受益。

### Guard

保留並測試負向案例：

- `helpwithoutframes.action` 即使有 coverage/state gain，也不會建立 form-backed context。
- `admin/news/help/settings/login/logout` 類 route 仍會被排除。

### 新增測試

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_bfs_temac.py -k "form_backed or workflow_prerequisite or workflow_crud"
```

結果：`10 passed`。

新增覆蓋：

- `projectPortfolio.action` 這類沒有 create/save 動詞的 entity action route，可以在 coverage/state evidence 下建立 context。
- `helpwithoutframes.action` 這類 noise action route 不會誤建 context。

### Broader focused regression

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_gadael_role_workflow_targets.py aiguide_standalone/tests/test_bfs_temac.py -k "stuck_virtual_role or deterministic_history_rescue or form_backed or workflow_prerequisite or workflow_crud or created_object or workflow_refresh or productive_suppression"
```

結果：`31 passed`。

### 預期效果

這一刀主要針對 Agilefant 的「找得到 productive family，但沒有建立 object context」問題。

預期在 live run 中應看到：

- `created_object_contexts.json` 開始出現 Agilefant action route context
- `WorkflowCRUD create_confirmed ... form_backed=1`
- 後續 `created_object_local_followup` 有機會觸發

短跑 coverage 不一定立刻大跳，但如果這些內部訊號沒有出現，就代表瓶頸仍在更前面的 observer/action selection。

## 2026-06-26 Live 短跑驗證：Agilefant 8 分鐘

執行：

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 8 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 180 \
  agilefant
```

Run：

- [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_1748_agilefant_role-value_8m_16.8-55.4/logs/coverage_history.json)
- [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_1748_agilefant_role-value_8m_16.8-55.4/logs/run_python.log)
- [created_object_contexts.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_1748_agilefant_role-value_8m_16.8-55.4/logs/created_object_contexts.json)

結果：

| AUT | Time | Steps | Final line | Final branch | Termination |
| --- | ---: | ---: | ---: | ---: | --- |
| Agilefant | 8m | 101 | 16.77 | 55.37 | shutdown_requested |

### 有效的部分

新規則在 live run 有實際觸發。

log：

```text
CreatedObject created 1 context(s) source=/agilefant/edituser.action route_targets=0 dom_objects=0 form_backed=1
WorkflowCRUD create_confirmed id=crud-35-10 targets=0 dom_objects=0 form_backed=1 queued=0 contexts=1 immediate=1
```

`created_object_contexts.json` 也出現：

```json
{
  "id": "cobj-35-1",
  "object_url": "http://localhost:3204/agilefant/editUser.action?userId=5",
  "evidence": "form_backed",
  "evidence_score": 5.95,
  "object_kind": "user",
  "local_followups_created": 0,
  "expire_reason": "created_object_context_window_elapsed"
}
```

這表示這次改動真的把 Agilefant 的 action/form route 接進 created-object pipeline。

### 沒改善的部分

coverage 仍停在近期平台：

- final line：`16.77`
- final branch：`55.37`

關鍵不是 context 沒建，而是：

```text
local_followups_created = 0
```

也就是 object context 建立後，系統沒有從該 object surface 生成可執行的 local follow-up。

### 新定位出的瓶頸

目前瓶頸下移成：

> created object context 已建立，但同頁 widget/local action scoring 沒能找到下一個應該吃的 object-local target。

具體表現：

- `editUser.action?userId=5` 建成 user context
- 但沒有產生 `created_object_local_followup`
- 後面繼續在 `editUser.action`、`projectPortfolio.action`、`portlets.action`、`databaseExport.action` 打轉
- `WorkflowCRUD` 多數過期原因仍是：
  - `navigation_selector_no_object`
  - `coverage_gain_without_object`
  - `workflow_widget_without_object`

### 下一刀建議

不要再放寬 form-backed materialization。它已經會觸發。

下一刀應該做：

1. `Object-context fallback frontier`
   - 如果 context 建立後同頁 local widgets 為 0，不要直接等過期。
   - 從 graph/site-map/structured observer history 找同 object_kind 的 sibling workflow。
   - 例如 user context 可優先試：
     - teams
     - access rights
     - roles / permissions
     - user list/detail siblings

2. `Context creation immediate follow-up attempt`
   - context 剛建立時，立刻嘗試生成一次 local follow-up。
   - 不只等 `_try_workflow_widget_continuation` 入口自然觸發。

3. `Noise family budget`
   - `databaseExport.action`、`systemSettings.action` 這類可以有 coverage，但不應持續消耗 object workflow budget。
   - 它們要被分類為 system/settings workflow，而不是 business object workflow。

這三個仍然可以做成泛化策略，因為核心不是 Agilefant 名稱，而是：

- context exists
- no local follow-up
- repeated same object/action family
- graph has sibling business workflows

### 2. Parabank：repeated transaction prerequisite inference

如果同一個 transaction family 重複失敗或過期，而且沒有 created object、沒有明確 workflow completion，就算沒有錯誤文字，也應該允許一次 controlled prerequisite inference。

例如：

- request loan 反覆 no-gain，可以嘗試 open account。
- transfer funds 反覆 no-gain，可以嘗試建立或確認 account。

但這需要很嚴格的 budget：

- 同 family 一次 probation。
- 需要 route/resource term 支撐。
- 成功才保留，失敗就加重冷卻。

### 3. 實驗策略

下一輪不要只看 5-8 分鐘 coverage 終點。

更該看：

- 是否產生 `created_object_contexts.json`
- object context 是否帶有 action outcome memory
- prerequisite reasoning 是否自然觸發
- workflow todo 是否真的從 prerequisite route 回到原 transaction
- 是否減少 `navigation_selector_no_object` 與 `workflow_widget_without_object`

如果這些內部訊號沒有改善，就算 coverage 短期小漲也不代表方向真正對。

## Artifacts

- Agilefant run:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_1549_agilefant_role-value_8m_16.8-55.4/logs/coverage_history.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_1549_agilefant_role-value_8m_16.8-55.4/logs/run_python.log)

- Parabank run:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_1549_parabank_role-value_5m_19.2-58.7/logs/coverage_history.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_1549_parabank_role-value_5m_19.2-58.7/logs/run_python.log)

---

## 2026-06-26 晚間迭代：Object-context fallback frontier

### 背景

前一輪已經確認 Agilefant 會建立 `form_backed` object context，但 context 建立後沒有產生 local follow-up：

```text
CreatedObject created 1 context(s) source=/agilefant/edituser.action route_targets=0 dom_objects=0 form_backed=1
WorkflowCRUD create_confirmed id=crud-35-10 targets=0 dom_objects=0 form_backed=1 queued=0 contexts=1 immediate=1
```

問題下移成：

> context 存在，但同頁面沒有可用 object-local widget，所以 context 等到 window 結束後過期。

### 實作

新增 `Object-context fallback frontier`：

- 當 created-object context active 且同頁 local widget candidate 為 0 時，不直接等過期。
- 從已觀測資料重建 sibling route 候選：
  - site-map states
  - graph frontier hints
  - workflow page stats
  - unfinished workflow ledger
  - structured observer recent snapshots
- 只選 business-related route，不引入 AUT-specific hardcode。
- 對 camelCase / `.action` route 先切詞，避免 `teamList.action`、`accessRights.action` 這類 Java action route 被當成無語意字串。
- 排除明顯噪音：
  - help / login / logout
  - settings / preferences
  - database export / export
  - 同一 workflow family
  - role 不允許的 target
  - 已 blacklist family

### 單元測試

新增測試：

- `test_created_object_context_without_widgets_queues_related_fallback_routes`
  - user context 沒有 local widget 時，應 queue `teamList.action`、`accessRights.action`
  - 不應 queue `databaseExport.action`
- 既有 created-object local follow-up 測試仍通過，代表正常 local widget 邏輯沒有被 fallback 搶走。

驗證：

```text
13 focused tests passed
33 broader selected tests passed
```

### 8 分鐘 Agilefant 回驗

Run：

```text
/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_1809_agilefant_role-value
```

結果：

```text
final line   = 16.77
final branch = 55.37
exit         = 0
```

重要訊號：

```text
CreatedObject Queued 3 fallback frontier route(s) for context=cobj-35-1 kind=user
CreatedObject Queued 3 fallback frontier route(s) for context=cobj-55-2 kind=project
```

`created_object_contexts.json`：

```json
{
  "id": "cobj-35-1",
  "object_kind": "user",
  "evidence": "form_backed",
  "fallback_frontier_created": 3,
  "local_followups_created": 0,
  "expire_reason": "created_object_context_window_elapsed"
}
```

結論：

- 新 fallback 機制確實觸發，不是死碼。
- 但 coverage 沒突破，代表瓶頸不再是「找不到 sibling route」。
- 新瓶頸是 fallback route 回到 frontier 後，仍會被一般 cooldown / dead-end / stuck-form policy 消耗。

具體 log：

```text
BFS Skip dequeue blocked navigation (actionability_cooldown) -> projectPortfolio.action
BFS Skip dequeue blocked navigation (actionability_cooldown) -> listTeams.action
FrontierPolicy stall_escape -> editBacklog.action?backlogId=undefined
```

也就是說，fallback 產生了合理 target，但冷卻系統把它們擋住後，agent 反而吃到 `undefined` 類低品質 route。

---

## 2026-06-26 晚間迭代 2：Productive fallback cooldown bypass

### 背景

既然 fallback target 是由 productive object context 產生，它和一般低收益 route 不完全一樣。

因此新增一個受控規則：

> fallback frontier target 若來自 created-object context，可以在遇到 actionability/similarity cooldown 時 bypass 一次。若失敗，原本 cooldown 仍然有效，不永久放行。

這不是全域放寬 cooling，而是 context-scoped probation retry。

### 實作

新增 telemetry/state：

- `_created_object_context_fallback_targets`
- `_created_object_context_fallback_bypass_last`
- `_created_object_context_fallback_bypass_history`

在 `_planned_navigation_block_reason` 中：

- 若 target 被 `actionability_cooldown` 擋住
- 且 target 是 created-object fallback target
- 且未超過一次 retry budget
- 則回傳 allow，並記錄 bypass event

同樣套用於 `similarity_cooldown`，但每個 target 仍只有一次 budget。

### 單元測試

新增：

- `test_created_object_fallback_route_bypasses_actionability_cooldown_once`

驗證內容：

- 第一次遇到 actionability cooldown：允許通過
- 第二次同 target：仍回到 `actionability_cooldown`
- telemetry 會記錄 `created_object_fallback_cooldown_bypass`

驗證：

```text
13 focused tests passed
33 broader selected tests passed
```

### 6 分鐘 Agilefant 回驗

Run：

```text
/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_1820_agilefant_role-value
```

結果：

```text
final line   = 16.75
final branch = 55.37
exit         = 0
```

重要訊號：

```text
CreatedObject Queued 3 fallback frontier route(s) for context=cobj-35-1 kind=user
CreatedObject Queued 3 fallback frontier route(s) for context=cobj-55-2 kind=project
CreatedObject Bypassing actionability_cooldown once for fallback route http://localhost:3204/agilefant/projectPortfolio.action context=cobj-55-2
CreatedObject Bypassing actionability_cooldown once for fallback route http://localhost:3204/agilefant/listTeams.action context=cobj-55-2
CreatedObject Bypassing actionability_cooldown once for fallback route http://localhost:3204/agilefant/listUsers.action context=cobj-35-1
```

`agent_status.json` 也能看到：

```text
created_object_fallback_history = 2
created_object_fallback_targets = 3
created_object_fallback_bypass_history = 3
```

### 結論

這次兩個機制都被實跑觸發：

1. object context 沒有 local widget 時，會生成 fallback frontier。
2. fallback frontier 若被 cooldown 擋住，會有一次 controlled bypass。

但短跑 coverage 仍停在 `55.37 branch`，所以目前不是「fallback 沒進 frontier」或「cooldown 擋死」。

下一個更清楚的瓶頸是：

> fallback route 被放行後，後續仍沒有形成高品質 continuation；agent 會回到 Dead-End Recovery / Stuck Form Submit / generic Workflow Opportunity，而不是沿著 fallback context 做一段有 budget 的 productive chain。

下一步若要繼續，應該不是再擴大 route source，而是做：

- `fallback-context activation window`
  - fallback route 被放行後，給它 2-3 step 的小 window。
  - window 內優先吃該 route 上的 business widgets / form completion。
  - 若無 coverage / object / semantic gain，再關閉 window 並加重冷卻。

這比無限制 retry 更安全，也更像泛化策略。

---

## 2026-06-26 晚間迭代 3：Fallback-context activation window

### 背景

前一輪已經證明：

1. created-object context 可以產生 fallback frontier。
2. fallback frontier 可以受控繞過一次 cooldown。

但 Agilefant 短跑仍卡在 `55.37 branch`，代表問題已經不是「target 沒被丟進 frontier」，而是：

> fallback route 被放行後，agent 沒有把該 route 當成一段剛被證明有潛力的 context 來吃，而是很快被一般 frontier / rescue / form policy 拉走。

所以這次改動不是繼續加 route source，而是加入一個短時間、低風險的 activation window。

### 設計

規則：

1. fallback target 只有在它來自 created-object context 時才有資格。
2. target route 被實際開到後，啟動一個很短的 active workflow chain。
3. window 內從 structured observer 重新挑選目前頁面的 business widgets。
4. 只 seed 少量 widget TODO，避免變成無限制重試。
5. 同一個 fallback target 只 activation 一次，失敗後交給既有 cooling。

直覺上，它是在做：

> 如果一個新物件剛被 create，且系統推論某些 sibling route 可能有後續操作，那到達 sibling route 後先給它一小段本地探索機會；如果沒有效果，就承認這條鏈低收益。

這比單純「看到 cooldown 就 bypass」更有結構，因為它要求 context、route、observer widget 三者同時對上。

### 實作

新增 state / telemetry：

- `_created_object_context_fallback_activation_last`
- `_created_object_context_fallback_activation_history`

新增 helper：

- `_created_object_fallback_widget_score`
- `_activate_created_object_fallback_context`

主要行為：

- 若目前 URL 命中 `_created_object_context_fallback_targets`
- 且 target 尚未 activation
- 且 context 沒過期
- 則建立短 active chain：

```text
phase = fallback_context_activation
source_kind = created_object_fallback_frontier
until_step = current_step + 2~4
```

並從 structured observer 中挑出最多 3 個 business widgets，寫入 `_workflow_widget_todos`：

```text
reason = created_object_fallback_activation
```

同時在 `_try_workflow_widget_continuation` 中允許這類 TODO 繞過最近 widget cap，避免剛 seed 進去就被「近期已試過類似 widget」擋掉。

### 單元測試

新增：

- `test_created_object_fallback_route_activates_short_widget_window`

驗證內容：

- fallback route 命中時會啟動短 window
- 只會 activation 一次
- 會 seed `created_object_fallback_activation` widget TODO
- seeded widget 能被 workflow widget continuation 立即取用
- telemetry 會寫入 `created_object_fallback_activation`

驗證：

```text
14 focused tests passed
34 broader selected tests passed
```

### Agilefant 6 分鐘回驗

Run：

```text
/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_1834_agilefant_role-value_6m_16.7-55.4
```

結果：

```text
final line   = 16.75
final branch = 55.37
exit         = 0
```

重要觸發訊號：

```text
CreatedObject Queued 3 fallback frontier route(s) for context=cobj-35-1 kind=user
CreatedObject Activated fallback context window url=http://localhost:3204/agilefant/projectPortfolio.action context=cobj-35-1 widgets=1 until=39
WorkflowOpportunity observer_widget_continue: created_object_fallback_activation -> ... text='Create new dashboard'
```

後續也看到：

```text
created_object_fallback_history = 2
created_object_fallback_bypass_history = 3
created_object_fallback_activation_history = 6
```

所以這次不是沒有觸發。activation window 有實際開啟，而且至少一次成功把 `Create new dashboard` 這類 local widget 拉回 workflow continuation。

### Agilefant 結論

這輪改善了控制流程，但沒有直接拉升 coverage。

目前可判斷：

- fallback frontier 有產生。
- cooldown bypass 有生效。
- activation window 有生效。
- observer widget continuation 有吃到 activation widget。
- 但該 continuation 後沒有帶來新的 coverage / object evidence。

也就是說，Agilefant 的下一個瓶頸已經更細：

> 不是「沒有回到新物件 context」，而是「回到 context 後，哪些 widget 值得完成、哪些 route 是假 sibling，還需要更嚴格的 outcome accounting」。

這裡有一個明顯例子：

```text
Activated fallback context window url=http://localhost:3204/agilefant/editBacklog.action?backlogId=undefined context=cobj-55-2 widgets=0
```

`backlogId=undefined` 應該被視為低品質 fallback target。下一步不應再擴大 retry，而應該：

- 過濾 `undefined/null/NaN` 類 route。
- 對 activation window 做 outcome ledger。
- 若 activation 後沒有 coverage、object、widget completion gain，該 context-chain 要加重 cooling。

### 回頭驗證：Timeoff

Run：

```text
/home/maple/AgentOccam/aiguide_standalone/results/20260626/timeoff/20260626_1841_timeoff_role-value_6m_43.3-28.5
```

`coverage.json` final：

```text
final line   = 43.29
final branch = 28.47
tier         = comparable
exit         = 0
```

`agent_status.json` 最後輪詢停在 `40.36 / 26.16`，比 `coverage.json` final 低，應該只是 status refresh 落後一輪；報告採用 `coverage.json` 的 final merge 數字。

重要訊號：

```text
CreatedObject created 3 context(s) source=/calendar/teamview route_targets=2 dom_objects=0 form_backed=1
CreatedObject Created 1 object-local widget follow-up TODO(s) for http://localhost:3001/users/edit/1
CreatedObject Queued 2 fallback frontier route(s) for context=cobj-4-3 kind=user
CreatedObject Activated fallback context window url=http://localhost:3001/calendar context=cobj-4-3 widgets=1 until=9
CreatedObject Activated fallback context window url=http://localhost:3001/calendar/teamview context=cobj-4-3 widgets=1 until=15
```

並且 activation widget 是 Timeoff 的核心流程入口：

```text
#book_time_off_btn text='New absence'
```

Timeoff 結論：

- 新機制有觸發。
- 觸發方向合理，沒有被導到雜訊頁。
- 短跑不代表 1 小時歷史最高，但目前沒有看到破壞 Timeoff 的跡象。

這個回驗很重要，因為 Timeoff 是 same-entity edit/detail cooling 最敏感的 AUT；如果這套 fallback activation 太寬，最容易先傷到 Timeoff。目前 6 分鐘訊號看起來是正向或至少安全。

### 回頭驗證：Gadael

Run：

```text
/home/maple/AgentOccam/aiguide_standalone/results/20260626/gadael/20260626_1847_gadael_role-value_6m_25.5-14.0
```

結果：

```text
final line   = 25.46
final branch = 14.04
exit         = 0
```

重要訊號：

```text
created_object_fallback_history = 0
created_object_fallback_bypass_history = 0
created_object_fallback_activation_history = 0
```

Gadael 結論：

- 這次新增的 created-object fallback activation 沒有在 Gadael 觸發。
- 因此 Gadael 的短跑低 coverage 不是這輪改動造成的直接副作用。
- 6 分鐘也太短，無法驗證它是否能回到 `20260622_2113` / `20260622_2224` 那種 12 分鐘後的強勢狀態。
- 至少目前沒有看到 launcher crash、agent death 或 role-value 設定錯誤。

後續若要回頭驗證 Gadael，應該跑 12-30 分鐘，而不是 6 分鐘。

### 總結

這輪結論比較清楚：

1. 新 activation window 是活的。
2. 它在 Agilefant 與 Timeoff 都能觸發。
3. Timeoff 觸發方向合理，沒有明顯 regression。
4. Gadael 沒吃到這條路，所以沒有被新策略污染。
5. Agilefant 沒升分，表示瓶頸已經往「activation 後的 outcome 品質」移動。

下一個泛化改進建議：

1. **invalid dynamic-id route filtering**
   - 過濾 `undefined/null/NaN/[object Object]` 這種由動態 route 產生但不可操作的 target。
   - 這對 Agilefant 直接有用，也能避免其他 AUT 的假 detail route 污染 frontier。

2. **activation outcome ledger**
   - 每次 activation window 結束時記錄是否有 coverage gain、object evidence、widget completion 或 URL/state gain。
   - 沒有 gain 時，不是全域 blacklist，而是對該 context-chain 加重 cooling。

3. **completion-quality guard**
   - activation widget 被點擊後，如果只是打開表單但沒有完成 submit / save / next，應轉入 form completion。
   - 如果完成後仍無 object/coverage evidence，再判定為低收益。

這三個比繼續加更多 fallback route 更值得做，因為它們是在收斂「哪種 continuation 真的有用」，不是再把 frontier 撐大。

---

## 2026-06-26 晚間迭代 4：Evidence-grounded route quality guard

### 背景

上一輪已經把 created-object fallback route 接到 activation window，但 Agilefant 仍暴露出兩個問題：

1. 明顯壞的 dynamic route 會進入候選，例如：

```text
editBacklog.action?backlogId=undefined
```

2. activation window 可能真的點到 business widget，但只產生 widget/state 變化，沒有 coverage 或 object evidence。

這次目標不是用 LLM 即時判斷每個 route，而是做 deterministic-first 的泛化品質控制：

- 明確壞 route 直接擋。
- 灰色 route 用 graph/outcome memory 影響排序。
- activation 後沒有 strong gain 時，只冷卻該 context-chain。

LLM 仍適合放在批次診斷與 planning，不放在 hot path。

### 實作

#### 1. Invalid dynamic route hard guard

新增：

- `_invalid_dynamic_route_reason`

會擋掉非常明確的壞資料：

- `undefined`
- `null`
- `NaN`
- `[object Object]`
- `:id` / `{id}` / `<id>` 這種 template 沒替換
- id-like query key 的空值

接入位置：

- `_created_object_context_related_route_score`
- `_frontier_url_rank`
- `_planned_navigation_block_reason`

也就是說：

- fallback frontier 生成時不會收壞 route。
- 已經在 queue 或 graph memory 裡的壞 route，dequeue / planning 時也會被擋。

#### 2. Frontier quality memory score

新增：

- `_frontier_route_quality_memory_score`

它會讀既有 graph/outcome memory，而不是問 LLM：

- `_workflow_page_stats`
- `_workflow_opportunity_outcomes`
- `_created_object_context_fallback_activation_outcomes`

判斷方式：

- 同 family 最近有 coverage / object / materialized target gain：加分。
- 同 family 最近多次 no-gain：降分。
- fallback activation strong gain：加分。
- fallback activation 只有 widget/state 變化但沒有 strong gain：降分。

這層只影響 frontier rank，不直接封殺灰色 route。

#### 3. Fallback activation outcome ledger

新增：

- `_created_object_context_fallback_activation_outcomes`
- `_created_object_fallback_record_activation_outcome`
- `created_object_fallback_activation_outcomes.json`

判定：

- strong gain：
  - coverage gain
  - object evidence
  - materialized target
  - DOM object delta
- weak/useful：
  - 只有 widget 或 state 變化
- no gain：
  - 沒有上述證據

若 activation 沒有 strong gain：

- 不做全域 blacklist。
- 只 suppress 該 fallback target / context family。
- 寫入 `_workflow_entity_chain_cooldowns`，讓後續排序知道這條 context-chain 暫時低收益。

### 單元測試

新增：

- `test_created_object_fallback_rejects_invalid_dynamic_route`
- `test_frontier_quality_memory_prefers_productive_family`
- `test_created_object_fallback_activation_no_strong_gain_suppresses_chain`

驗證：

```text
5 focused tests passed
29 broader selected tests passed
40 selected regression tests passed
```

### 4 分鐘多 AUT 短驗證

Command：

```text
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py --launch-mode sequential --profile role-value --rule-min 4 --planning-min 0 --deep-min 0 --max-steps 120 agilefant timeoff gadael
```

#### Agilefant

Run：

```text
/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_2350_agilefant_role-value_4m_26.9-60.8
```

結果：

```text
final line   = 26.85
final branch = 60.81
tier         = comparable
exit         = 0
```

重要訊號：

```text
BFS Skip enqueue blocked navigation (invalid_dynamic_route:bad_query_value:backlogid)
-> http://localhost:3204/agilefant/editBacklog.action?backlogId=undefined
```

這證明 invalid dynamic route guard 有在 runtime 擋住之前看到的壞 route。

同時 activation ledger 有記到弱收益：

```text
Fallback activation outcome url=http://localhost:3204/agilefant/projectPortfolio.action
strong=False useful=True widgets=2 objects=0
```

`created_object_fallback_activation_outcomes.json`：

```text
url         = projectPortfolio.action
strong_gain = false
line_gain   = 0.0
branch_gain = 0.0
widgets     = 2
objects     = 0
```

解讀：

- 這次短跑分數非常好，4 分鐘到 `60.81 branch`。
- 但不能只靠一次短跑宣布穩定突破，仍需要 30/60 分鐘確認。
- 機制層面可以確定：壞 dynamic route 被擋；activation outcome ledger 有生效。
- `projectPortfolio.action` 的 activation 被標成 weak，這符合我們要的泛化行為：不是因為它看起來像 business widget 就無限制放行。

#### Timeoff

Run：

```text
/home/maple/AgentOccam/aiguide_standalone/results/20260626/timeoff/20260626_2354_timeoff_role-value
```

結果：

```text
final line   = 41.48
final branch = 31.47
tier         = comparable
exit         = 0
```

重要訊號：

```text
CreatedObject Activated fallback context window url=http://localhost:3001/calendar/teamview context=cobj-4-3 widgets=1
WorkflowOpportunity observer_widget_continue: created_object_fallback_activation -> #book_time_off_btn text='New absence'
Fallback activation outcome url=http://localhost:3001/calendar/teamview strong=True useful=True
```

後續也有：

```text
Fallback activation outcome url=http://localhost:3001/users/edit/1/schedule strong=True useful=True
Fallback activation outcome url=http://localhost:3001/calendar strong=True useful=True
```

`agent_status.json`：

```text
created_object_fallback_history = 3
created_object_fallback_bypass_history = 2
created_object_fallback_activation_history = 5
created_object_fallback_activation_outcomes = 3
```

解讀：

- Timeoff 沒有被新 guard 傷到。
- 同一套 outcome ledger 能把 Timeoff 的 `New absence` / schedule follow-up 判成 strong。
- 這是很重要的對照：Agilefant 的 dashboard activation 是 weak，Timeoff 的 absence activation 是 strong，表示規則不是一律打壓 fallback activation。

#### Gadael

Run：

```text
/home/maple/AgentOccam/aiguide_standalone/results/20260626/gadael/20260626_2358_gadael_role-value
```

結果：

```text
final line   = 25.23
final branch = 13.88
tier         = comparable
exit         = 0
```

`agent_status.json`：

```text
created_object_fallback_history = 0
created_object_fallback_activation_history = 0
created_object_fallback_activation_outcomes = 0
```

解讀：

- Gadael 這次短跑沒有吃到 created-object fallback route。
- 因此它的短跑低分不是這輪 route quality guard 的直接副作用。
- Gadael 仍然需要 12-30 分鐘回驗 role switch / home breakout，4 分鐘只能證明沒有 crash 或設定錯誤。

### 本輪結論

這一刀比前一輪更像泛化策略：

1. 壞 dynamic route 是資料品質問題，不是 AUT-specific path。
2. graph/outcome memory 可以輔助 frontier 排序，不需要 LLM 每步判斷。
3. activation outcome ledger 能區分 weak vs strong，不會把所有 created-object fallback 都當成好東西。
4. Timeoff/Gadael 短驗證沒有看到直接 regression。
5. Agilefant 短跑分數非常亮眼，但仍需長跑確認穩定性。

### 下一步

建議下一輪不要再增加新策略，而是做確認與收斂：

1. 跑 Agilefant 30 分鐘，確認 `60.81 branch` 不是短跑偶然。
2. 跑 Timeoff / Gadael 12-30 分鐘，確認歷史高點仍可回到。
3. 檢查是否還有 workflow opportunity 在 activation weak 後重複打同一 URL。
   - 這次 Agilefant 在 weak activation 後，後面仍有一般 `open_create` 再碰 `projectPortfolio.action`。
   - 如果長跑顯示它仍打轉，就要把 activation suppression 接到 workflow-opportunity candidate guard，而不是只接 frontier/navigation guard。

目前不建議讓 LLM 介入 hot path route filtering；LLM 比較適合看這些 ledger 後做 batch diagnosis，例如「為什麼 projectPortfolio.action 只有 widget gain 沒有 object/coverage gain」。
