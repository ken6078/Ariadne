# 2026-06-24 Modal Chain Completion 設計草案

## 背景

最近 4gaboards 的短跑結果已經把問題切得比較清楚。

目前 agent 不再是完全看不到動態 widget：

- observer materialization 可以偵測 workflow action 後新出現的 same-page widget
- widget continuation 可以立刻接續剛出現的 button
- visible modal/form defer 可以避免 modal 還沒填完時又亂點下一個 widget
- observer-history widget-source fallback 可以在 BFS exhausted 後回到曾經看過高價值 widget 的頁面

最新短跑：

| Run | Final line | Final branch | 重點 |
| --- | ---: | ---: | --- |
| `20260624_1920` | 32.84 | 25.25 | modal/form guard 有效，但尾端沒突破 |
| `20260624_1951` | 32.84 | 25.25 | source fallback 有觸發，但沒有轉成收益 |
| `20260624_2003` | 33.17 | 25.72 | fallback 後成功吃到 `Add Board` chain |
| `20260624_2015` | 33.17 | 25.72 | semantic label demotion 沒退步，但短跑未證明額外收益 |

這代表目前真正瓶頸已經從「找不到 widget」變成：

> agent 找得到 `Add Board / Add Card / Add List` 類動態入口，但打開 modal/form 後，沒有穩定把同一條 business workflow chain 做完。

所以如果目標是 1 小時跑到 40% 左右，下一步不應該只是增加 widget 偵測數量，而應該設計一個泛化的 modal chain completion 策略。

---

## 目前機制哪裡不夠

### 1. Widget continuation 是單步接續，不是 chain 接續

現在的 widget continuation 做的是：

1. workflow action 後看到新 widget
2. 建立 widget todo
3. 如果同頁還看得到該 widget，就點一次

這能解決「剛打開的按鈕被 BFS 忽略」的問題。

但它不是一條完整 chain。

例如 4gaboards：

```text
Add Board
  -> modal/form 出現
  -> fill form
  -> submit
  -> board/list/card widget 出現
  -> 應該繼續 Add Card / Add List
```

目前 agent 會在這些步驟中間回到一般策略順序：

- frontier priority
- workflow opportunity
- form fill
- link exploration
- idle strategy

所以 chain 很容易被其他 route 或 settings/profile 類頁面打斷。

### 2. visible modal/form defer 只會「停手」，不會「鎖定完成」

目前 guard 看到 visible form/modal 時會讓 widget continuation 先停下來：

```text
Deferring widget continuation because a visible form/modal needs completion
```

這是對的，因為它避免 agent 在 modal 還沒填完時繼續亂點。

但這個 guard 的語意只是：

> 先不要點下一個 widget。

它還不是：

> 現在進入一條 modal chain，直到 fill + submit + post-submit observation 完成前，都不要被一般 frontier 打斷。

### 3. post-submit 後沒有 chain-local priority

表單送出後，agent 會做 post-submit check，然後回到一般探索流程。

問題是，modal chain 的價值通常就在 submit 後才出現：

- 新建 project 後出現 board 入口
- 新建 board 後出現 card/list 入口
- 新建 card 後出現 comment/label/member/description 入口

如果 post-submit 後沒有把「同一條 chain 的新 widget」排在最高優先序，就會浪費時間在其他已知低收益 route。

---

## 設計目標

Modal Chain Completion 的目標不是寫 4gaboards hardcode。

它要處理的是一個泛化模式：

> 當某個 workflow/widget action 打開 modal 或 form，agent 應該暫時把探索模式切成 chain-local completion，直到這條 chain 明確完成、失敗或低收益。

這個策略應該同時適用：

- 4gaboards：project -> board -> list/card
- Agilefant：project -> iteration -> story/task
- Parabank：open account/request loan prerequisite chain
- Timeoff：create/edit user -> absence/schedule follow-up，但要搭配 same-entity cooling 避免打轉
- Gadael：跨 role 前後的 form/request chain

---

## 核心概念

### 0. Element Feedback

Coverage feedback 是結果訊號：

> 這一步做完後，程式碼覆蓋率有沒有增加？

但 modal / form-heavy workflow 裡，很多重要進展發生在 coverage 大幅增加之前。

例如：

```text
Add Board
  -> 出現 board name input
  -> 出現 submit Add Board
  -> submit 後出現 Add Card / Add List
```

這些中間狀態不一定立刻帶來 coverage gain，但它們代表 workflow 還活著，而且下一步已經浮出來。

所以 chain completion 不能只看 coverage，也應該看 element feedback：

| Element feedback | 意義 |
| --- | --- |
| `new_interactive_element_count` | action 後畫面多了新的可互動元素 |
| `new_business_widget_count` | action 後多了 add/create/request/card/list 等業務 widget |
| `new_form_field_count` | action 後多了新的 input/select/textarea |
| `new_submit_control_count` | action 後多了新的 submit/save/add 類控制 |
| `element_semantic_gain` | 新元素是否帶有業務語意，而不是 settings/profile/noise |
| `chain_continuity_score` | 這些新元素是否像同一條 workflow 的下一步 |

這層可以用在三個地方：

1. **啟動 chain**
   - 點完 widget 後，若出現新 form 或 high-value widget，即使 coverage 沒立刻變，也可以建立 chain claim。

2. **維持 chain**
   - 如果 coverage 暫時沒有增加，但 element feedback 顯示出現新的下一步，chain 不應該太早 expire。

3. **排序 follow-up**
   - 同一 chain 裡，新出現且語意不同的 widget 應該優先於舊的重複 widget。

但 element feedback 不能太寬，否則 settings/profile/account、spinner、空白 shell 也會被誤認成進展。

因此它必須搭配：

- generic account/settings filter
- blank shell guard
- semantic label repeat demotion
- chain budget / no-gain cooling

簡單說：

> coverage feedback 告訴我們最後有沒有賺到；element feedback 告訴我們這條 workflow 是否仍有可完成的下一步。

### 1. Chain Claim

當 agent 做出一個 high-value workflow action，且後續出現 modal/form/widget，就建立一個 `active_chain_claim`。

可能欄位：

```json
{
  "id": "chain-STEP-N",
  "source_url": "http://localhost:3200/projects/123",
  "source_kind": "bdd_commit",
  "source_target": "button.add-board",
  "label_key": "add_board",
  "family": "/projects/:id",
  "created_step": 19,
  "last_step": 20,
  "phase": "modal_opened",
  "chain_budget_steps": 4,
  "chain_budget_seconds": 90,
  "evidence": {
    "opened_form": true,
    "submitted": false,
    "post_submit_observed": false,
    "materialized_widgets": 3,
    "coverage_gain": 0.284
  }
}
```

這個 claim 的意思是：

> 接下來幾步內，優先把這條 chain 做完。

不是永遠鎖死，也不是全局模式，只是一個短期局部承諾。

### 2. Chain Phase

chain 可以用簡單 phase 表示目前狀態：

| Phase | 意義 | 下一步 |
| --- | --- | --- |
| `widget_clicked` | 剛點了 high-value widget | 等待 modal/form/new widget |
| `modal_opened` | 出現 modal 或 form | fill/submit |
| `form_submitted` | 已送出 form | post-submit observation |
| `followup_widgets_seen` | 送出後看到新 widget | 優先接續同 chain widget |
| `completed` | 有 coverage/url/materialized widget 收益，且沒有立即可接續表單 | 釋放 claim |
| `expired` | 超過步數/時間/低收益 | 釋放並 cooling |

這樣可以避免現在的「點一下 widget 就回一般探索」。

### 3. Chain-Local Priority

當 active chain 存在時，策略順序應短暫改成：

1. 如果現在有 visible form/modal：
   - fill form
   - submit

2. 如果剛 submit 完：
   - post-submit check
   - capture structured observer
   - materialize follow-up widgets

3. 如果同 source family 有 chain follow-up widget：
   - 優先點 chain-local widget

4. 如果 chain 沒收益或卡住：
   - expire claim
   - 對該 chain label/family 做 cooldown
   - 回一般 BFS/frontier

也就是說，不是永久壓過所有策略，而是「chain 有明確未完成證據時先完成」。

---

## 觸發條件

不應該所有 button 都啟動 modal chain。

建議觸發條件：

### 必要條件

至少符合一個：

- workflow opportunity outcome 有 `materialized_widget_count > 0`
- action 後 structured observer 出現新 form/modal
- action 後 coverage 有小幅收益，且畫面出現可提交 form
- action label 屬於 high-value workflow verb/noun

### high-value label hint

泛化詞彙可以包括：

- create/add/new/open/request/apply/invite
- board/card/list/project/task/story/iteration/account/loan/request/user
- 中文：新增、添加、建立、申請、開戶、卡片、列表、看板、專案

### 不觸發條件

以下不應該啟動 chain：

- settings/profile/account/preferences/about
- cancel/close/back/delete/logout
- search/filter/sort/pagination
- 已經在 same-entity cooling 的 edit/detail route
- blank shell / spinner / public shell suspect

---

## 退出條件

Chain 不能無限霸佔探索。

建議退出條件：

### 成功退出

符合任一：

- coverage gain 超過 threshold
- URL/materialized target 增加
- materialized widgets 增加，且已建立 follow-up todos
- form submit 後沒有 visible form，且沒有高價值 follow-up widget

### 失敗退出

符合任一：

- chain budget steps 用完，例如 4 到 6 步
- chain budget seconds 用完，例如 90 到 120 秒
- 連續兩次 action 無 coverage/url/widget gain
- submit 被 blocked 且 retry limit 到
- modal 無法關閉或只剩 cancel/close
- auth/session 失效

### 失敗後 cooling

失敗 chain 不應該馬上重試同樣模式。

可以 cooling：

- `chain_label|family|label_key`
- `chain_source|source_url|source_target`
- `chain_modal_signature|form_fingerprint`

---

## 與現有機制如何整合

### 1. 與 widget todo 整合

現有 `_workflow_widget_todos` 可以保留。

新增欄位：

```json
{
  "chain_id": "chain-19-1",
  "chain_phase": "followup_widgets_seen",
  "chain_priority": 1.0
}
```

chain-local widgets 在排序時加分。

### 2. 與 form fill 整合

不需要重寫 `_handle_generic_form`。

只需要在主策略順序中，在 active chain 存在且 visible form/modal 時，確保：

- form fill 優先於 frontier/link exploration
- form submit 後不要立刻被 settings/profile route 帶走

### 3. 與 post-submit check 整合

post-submit 後如果 active chain 存在，立即做：

1. structured observer capture
2. materialized widgets detection
3. chain follow-up todo promotion

這是最關鍵的一步。

### 4. 與 family-local / entity-chain cooling 整合

如果 chain 成功：

- family value +1
- widget label value +1

如果 chain 失敗：

- chain label cooling
- same-entity low-yield evidence +1

這能避免 Timeoff/Agilefant 這種 edit/detail 頁被 chain mode 反而放大打轉。

---

## 預期效果

### 對 4gaboards

希望從：

```text
Add Board -> modal -> submit -> timeout 前只接一小段
```

變成：

```text
Add Board -> fill/submit -> Add List/Add Card -> fill/submit -> follow-up widget
```

短跑不一定大幅提升，但 30 到 60 分鐘應該更有機會突破 33% 平台。

### 對 Agilefant

希望減少：

```text
editProject / editIteration / editUser repeat
```

改成：

```text
create/open project -> iteration/story/task chain completion
```

### 對 Parabank

希望 chain 能理解：

```text
open account -> account exists -> transfer/request loan/bill pay
```

也就是 prerequisite 完成後，優先接續依賴該資源的 workflow。

### 對 Timeoff

要小心。

Timeoff 之前已經有 same-entity edit/detail loop 問題，所以 chain mode 必須搭配：

- chain budget
- same-entity cooling
- useful evidence threshold

不然可能把 `/users/edit/:id` 附近的 loop 放大。

---

## 風險

### 1. 過度鎖定 chain

如果 chain claim 太強，agent 可能忽略其他更有價值 frontier。

解法：

- chain budget 小一點
- 只在有 modal/form/materialized widget 證據時啟動
- 沒有收益就快速 expire

### 2. 把 settings/profile 誤認成 chain follow-up

4gaboards 已經出現過 settings/profile 污染。

解法：

- 沿用 generic account/settings filter
- chain-local widgets 也要套同樣 filter

### 3. 對不同 AUT 的 form 行為太樂觀

有些 AUT 的 form submit 不會關 modal，或 submit 後只顯示 toast。

解法：

- post-submit success 不只看 URL change
- 也看 coverage、DOM change、new widget、toast/error signals

### 4. LLM quota 不穩

不能把 chain completion 依賴 LLM。

解法：

- chain completion 第一版應該 deterministic
- LLM 只在「field unknown 且 chain 高價值」時做輔助分類

---

## 建議實作順序

### Step 1：只加 telemetry，不改決策

先記錄：

- action 是否打開 modal/form
- form submit 後是否有 follow-up widgets
- chain 內每一步的 coverage gain
- chain 因什麼中斷
- element feedback：
  - new interactive elements
  - new business widgets
  - new form fields
  - new submit controls
  - semantic gain / chain continuity score

這一步風險最低，可以先確認假設。

### Step 2：加入 active chain claim

新增：

- `ctx._active_workflow_chain`
- `_start_workflow_chain_claim`
- `_update_workflow_chain_from_outcome`
- `_expire_workflow_chain`

先只處理 widget -> modal/form -> submit。

### Step 3：chain-local widget priority

讓 `_workflow_widget_todo_candidates` 對同 chain widget 加分。

限制：

- 只取 top 1 或 top 2
- 仍套 generic filter
- 仍套 history/cooling

### Step 4：post-submit immediate continuation

form submit 後，如果 active chain 仍有效：

- 立即 capture observer
- 建立 chain follow-up widgets
- 下一步優先吃 chain-local widget

### Step 5：跨 AUT 短跑驗證

先跑：

- 4gaboards 8 到 12 分鐘
- Agilefant 8 到 12 分鐘
- Parabank 8 到 12 分鐘
- Timeoff 8 到 12 分鐘，確認沒有把 51% 問題放大

---

## 驗證指標

### 主要指標

- final line / branch coverage
- 30 分鐘與 60 分鐘 coverage-over-time
- 是否突破 4gaboards 33% 平台

### 行為指標

要在 log 中看到：

```text
WorkflowChain start ...
WorkflowChain phase=modal_opened
WorkflowChain phase=form_submitted
WorkflowChain promoted N follow-up widget(s)
WorkflowChain completed gain=...
```

### 失敗指標

如果出現以下現象，要回退或收緊：

- chain mode 連續多步無收益
- settings/profile 被 chain priority 拉高
- Timeoff edit/detail loop 變嚴重
- Agilefant editProject/editIteration 更常重複

---

## 我目前的判斷

這個策略值得做，但應該分階段。

我不建議一開始就大改整個策略順序，因為目前 4gaboards 已經從 0/低覆蓋修到 33% 左右，基礎變穩了；大改可能引入新不穩定。

比較安全的路線是：

1. 先做 chain telemetry
2. 再做 active chain claim
3. 最後才讓 chain-local priority 影響實際決策

如果這條路是對的，理想結果不是只讓 4gaboards 多一點 coverage，而是形成一個可寫進論文的泛化策略：

> 從 action-level exploration 前進到 workflow-chain completion，讓 agent 不只會找到互動入口，也能在 modal/form-heavy web apps 中完成一段有業務語意的互動鏈。

---

## 2026-06-24 實作：Element Feedback Telemetry

### 這次先做什麼

這次先實作 Step 1：只加 telemetry，不改決策。

也就是說：

- 不改 workflow candidate 排序
- 不改 chain priority
- 不讓 element feedback 直接影響 `useful`
- 只在 workflow outcome 評估時，把 action 前後 structured observer 的元素差異記錄下來

這樣做的好處是安全：

> 先確認 element feedback 在真實 run 中是否能抓到 modal/form chain 訊號，再決定要不要讓它控制策略。

### 實作位置

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)
  - `_observer_element_is_form_field`
  - `_observer_element_is_submit_control`
  - `_workflow_element_feedback_after_action`
  - `_workflow_opportunity_evaluate_outcome` 會把 `element_feedback` 寫入 outcome
  - 若 `chain_continuity_score > 0`，會輸出 `WorkflowElementFeedback` log

- [tests/test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)
  - `test_workflow_element_feedback_detects_modal_chain_elements`

### Element Feedback 欄位

目前記錄：

```json
{
  "new_interactive_element_count": 4,
  "new_business_widget_count": 3,
  "new_form_field_count": 3,
  "new_submit_control_count": 1,
  "element_semantic_gain": 9.5,
  "chain_continuity_score": 9.5,
  "new_business_widgets": [],
  "new_form_fields": [],
  "new_submit_controls": []
}
```

其中：

- `new_interactive_element_count`：action 後新增的可互動元素
- `new_business_widget_count`：新增的 add/create/request/card/list 等業務 widget
- `new_form_field_count`：新增 input/select/textarea 類欄位
- `new_submit_control_count`：新增明確 submit/save/confirm/continue 類控制
- `element_semantic_gain`：元素層的語意收益
- `chain_continuity_score`：這些元素是否像同一條 workflow 的後續步驟

### 測試

第一次測試時發現一個分類問題：

- `Add Card` 被誤算成 submit control
- 原因是 submit 判斷把 `add` 也當成 submit

修正後：

- `type=submit` 一定算 submit
- 文字只接受 `submit/save/send/apply/confirm/continue/next` 這類明確提交/繼續語意
- `Add Card` 只算 business widget，不算 submit control

已跑：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py aiguide_standalone/tests/test_bfs_temac.py -k "frontier_growth_alone or state_growth_alone or structured_observer_when_graph_empty or materialized_business_link or materialized_widget or materialization_ignores_generic or workflow_widget_immediate or workflow_widget_defers or structured_observer_widget_sources or workflow_candidate_ranking or workflow_element_feedback"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `20 passed`
- compile OK

### 4gaboards 實跑驗證

Run：

- `aiguide_standalone/results/20260624/4gaboards/20260624_2135_4gaboards_role-value`
- profile: `role-value`
- rule: `8 min`
- planning/deep: `0 min`
- max steps: `180`

Coverage：

| Run | Final line | Final branch | 判讀 |
| --- | ---: | ---: | --- |
| `20260624_2015` | 33.17 | 25.72 | semantic label telemetry 前 |
| `20260624_2135` | 33.17 | 25.72 | element feedback telemetry 後，coverage 持平，沒有退步 |

這符合預期，因為這次 telemetry 不改決策。

### 是否有觸發

有，且訊號很清楚。

早期 `Add Project` chain：

```text
WorkflowElementFeedback kind=open_create ... interactive=1 business_widgets=1 form_fields=1 submit_controls=1 semantic_gain=4.45 continuity=4.45
```

中段 widget continuation：

```text
WorkflowElementFeedback kind=observer_widget_continue ... interactive=4 business_widgets=2 form_fields=1 submit_controls=0 semantic_gain=5.4 continuity=5.4
```

後段最重要的 `Add Board` chain：

```text
WorkflowElementFeedback kind=bdd_commit ... interactive=4 business_widgets=3 form_fields=3 submit_controls=1 semantic_gain=9.5 continuity=9.5
WorkflowOpportunity Outcome useful kind=bdd_commit ... line=+0.284 branch=+0.447 ... mat_widgets=3
```

這段非常重要，因為它證明 element feedback 能抓到 coverage 以外的 chain 訊號：

- 不只知道 coverage 有增加
- 還知道這一步打開了 3 個 business widgets
- 同時出現 3 個 form fields
- 還有 1 個 submit control
- chain continuity score 很高

### Outcome JSON 也已記錄

`workflow_opportunity_outcomes.json` 裡已經有：

```json
"element_feedback": {
  "new_interactive_element_count": 4,
  "new_business_widget_count": 3,
  "new_form_field_count": 3,
  "new_submit_control_count": 1,
  "element_semantic_gain": 9.5,
  "chain_continuity_score": 9.5
}
```

### 目前結論

Element feedback 這個想法是有效的，至少 telemetry 層已經證明能在 4gaboards 真實 run 中觸發，而且抓到的就是我們想要的 modal/form workflow 中間訊號。

但目前它還沒有提高 coverage，因為這一版沒有讓它參與決策。

下一步若要做，可以很自然地進入 Step 2：

1. 如果 `chain_continuity_score` 高於門檻，例如 `>= 4`
2. 且 action 來自 workflow/widget/bdd
3. 且不是 settings/profile/account noise
4. 就建立 `active_workflow_chain`
5. 接下來幾步優先完成 visible form/modal 或 chain-local widget

這樣才會從「觀測到 chain 還活著」前進到「真的把 chain 做完」。

---

## 2026-06-24 追加觀察：12 分鐘短跑

### Run

- `aiguide_standalone/results/20260624/4gaboards/20260624_2215_4gaboards_role-value_12m_33.2-25.7`
- profile: `role-value`
- rule: `12 min`
- planning/deep: `0 min`
- max steps: `260`

### Coverage 結果

| 時間/步數 | Line | Branch | 判讀 |
| --- | ---: | ---: | --- |
| step 20 / 466s | 33.17 | 25.72 | 到達 8 分鐘短跑平台 |
| step 31 / 712s | 33.17 | 25.72 | 後續 4 分鐘完全沒有新 coverage |

也就是說，多跑 4 分鐘沒有自然改善。

這很重要，因為它證明：

> 目前 element feedback 只是觀測到 chain 還活著；如果沒有 active chain claim，agent 不會自己穩定把 chain 做完。

### 過程觀察

後段仍然有很強的 chain 訊號。

`Add Board` 第一次成功段：

```text
WorkflowElementFeedback kind=bdd_commit ... interactive=4 business_widgets=3 form_fields=3 submit_controls=1 semantic_gain=9.5 continuity=9.5
WorkflowOpportunity Outcome useful kind=bdd_commit ... line=+0.284 branch=+0.447 ... mat_widgets=3
```

之後又多次看到高 continuity，但沒有 coverage gain：

```text
WorkflowElementFeedback kind=bdd_commit ... interactive=4 business_widgets=3 form_fields=3 submit_controls=1 semantic_gain=9.5 continuity=9.5
WorkflowOpportunity Outcome useful kind=bdd_commit ... line=+0.000 branch=+0.000 ... mat_widgets=3
```

最後一段：

```text
WorkflowElementFeedback kind=observer_widget_continue ... interactive=8 business_widgets=2 form_fields=2 submit_controls=0 semantic_gain=6.5 continuity=6.5
WorkflowOpportunity Outcome useful kind=observer_widget_continue ... line=+0.000 branch=+0.000 ... mat_widgets=2
```

這代表：

- element feedback 有持續偵測到新元素
- chain continuity 分數不低
- 但是這些中間訊號沒有被用來強制完成 chain
- 所以 coverage 沒有繼續增加

### 具體失效點

12 分鐘 run 的後段出現兩個問題。

#### 1. Chain 沒有被鎖住

step 20 後，agent 仍然在：

- Workflow Opportunity
- Workflow Widget Continuation
- Frontier Priority
- Dead-End Recovery
- Link Exploration

之間切換。

這代表 high continuity 的 chain 沒有得到暫時優先權。

#### 2. Settings/preferences 污染仍然存在

後段 widget todo 出現：

```json
"source_url": "http://localhost:3200/settings/preferences"
```

而且 element feedback 也看到：

```json
"new_form_fields": [
  {"text": "Board"},
  {"text": "Detect automatically"}
]
```

這些不是我們最想要的 board/card/list business chain，而是 settings/preferences 類配置頁。

所以 Step 2 若要做 active chain claim，必須同時加：

- chain source family guard
- settings/profile/preferences filter
- only business-object route continuation

否則 chain priority 可能把 settings 頁放大。

### 判斷

這次 12 分鐘 run 的結論不是「流程變好了」。

比較準確地說：

1. telemetry 有效
2. 過程可觀測性變好了
3. coverage 沒有比 8 分鐘好
4. 多出來的時間沒有被有效轉成 card/list 探索
5. 下一步必須讓 element feedback 參與 active chain claim，否則它只是紀錄，不會改善行為

### 對下一步的啟示

下一步不是再加更多偵測。

應該實作：

1. `active_workflow_chain`
   - 當 `chain_continuity_score >= 4` 且 route 不是 settings/profile/preferences 時啟動

2. chain-local priority
   - active chain 存在時，優先處理同 source family 的 form/modal/follow-up widget

3. settings/preferences hard guard
   - chain follow-up 不應該從 settings/preferences 建立

4. no-coverage but high-element-gain handling
   - 如果 high element feedback 但 coverage 沒增加，可以保留 chain 1 到 2 步
   - 若仍無 coverage/url/business object gain，再 expire 並 cooling

目前證據已足夠支持 Step 2，但 Step 2 應該小心做，尤其要防止 settings/preferences 被 chain mode 放大。

---

## 2026-06-24 Step 2 實作與驗證紀錄

### 實作內容

這次把前面設計裡的 `active_workflow_chain` 做成第一版可執行策略。

主要改動：

1. **Element feedback 轉成 chain claim**
   - workflow outcome 若帶有 high continuity element feedback，就可以建立 active chain。
   - 判斷訊號包含：
     - 新 business widget
     - 新 form field
     - 新 submit control
     - materialized widget count
     - `chain_continuity_score`

2. **Active chain history**
   - 新增 `workflow_chain_history.json`，記錄每次 chain 啟動、來源 route、family、continuity、收益與有效期限。
   - 這讓我們可以回頭判斷 chain 是否真的在正確時間啟動。

3. **Chain-local form completion**
   - active chain 存在時，如果當前頁面有 visible form/modal，就暫時優先完成表單。
   - 這讓 agent 不會只點開 modal，卻馬上回到一般 frontier。

4. **Settings/profile 類噪音防護**
   - settings/profile/preferences/auth/about 類 route 不會作為 active chain source。
   - widget todo 也會跳過明顯 global settings source。

5. **Early breadth guard**
   - 第一版測試後發現 active chain 太早接管，會拖慢早期高收益廣度探索。
   - 因此補上泛化 gate：
     - `current_step >= 10`，或
     - `elapsed >= 300s`，或
     - `coverage_stall >= 2`
   - 在三者都不成立時，只記錄 element feedback，不啟動 active chain。

這個 gate 不是 4gaboards hardcode，而是保護所有 AUT 的早期廣度探索期。它的意思是：

> workflow chain completion 應該是 plateau/stall 後的局部接管，而不是一開始就蓋掉正常探索。

### 測試

已跑 targeted unit tests：

```text
23 passed, 167 deselected
```

涵蓋：

- element feedback 是否能偵測 modal chain 元素
- active workflow chain 是否能從 high element feedback 啟動
- early breadth window 是否會阻止過早啟動
- settings/preferences source 是否被忽略
- active chain candidate 是否能提高同 chain widget 優先權

也跑過 compile check：

```text
py_compile main.py strategies/exploration.py OK
```

### 4gaboards 12 分鐘驗證 A：未加 early breadth guard

Run：

```text
results/20260624/4gaboards/20260624_2313_4gaboards_role-value_12m_33.3-26.0
```

結果：

| Step / Time | Line | Branch | Stage |
| --- | ---: | ---: | --- |
| step 5 / 199s | 26.42 | 17.88 | Link Exploration |
| step 8 / 347s | 26.46 | 17.97 | Workflow Chain Form |
| step 9 / 388s | 31.82 | 24.22 | Link Exploration |
| step 18 / 711s | 33.26 | 25.99 | shutdown |

觀察：

- `WorkflowChain` 在 step 3 就啟動：

```text
WorkflowChain start id=chain-3-1 family=/projects/:id kind=open_create continuity=4.45 widgets=1 until=8
WorkflowChain form_completion id=chain-3-1 ...
```

- 這讓早期探索被 form completion 拖慢。
- 但是後段仍然有小幅收益，最後到 `33.26 / 25.99`，略高於 telemetry-only run 的 `33.17 / 25.72`。

判斷：

> active chain 有用，但第一版太早接管。它不是無效，而是時機不對。

### 4gaboards 12 分鐘驗證 B：加入 early breadth guard

Run：

```text
results/20260624/4gaboards/20260624_2327_4gaboards_role-value
```

結果：

| Step / Time | Line | Branch | Stage |
| --- | ---: | ---: | --- |
| step 5 / 108s | 31.15 | 23.60 | Frontier Priority |
| step 10 / 216s | 31.70 | 24.07 | Workflow Widget Continuation |
| step 12 / 319s | 32.49 | 25.05 | Workflow Opportunity |
| step 21 / 628s | 32.70 | 25.43 | Workflow Widget Continuation |
| step 24 / 726s | 32.90 | 25.74 | shutdown |

觀察：

- early guard 成功保護早期廣度探索：
  - step 5 就回到 `31.15 / 23.60`
  - 未加 guard 時 step 5 只有 `26.42 / 17.88`
- active chain 延後到 step 10 後才開始：

```json
{
  "id": "chain-12-2",
  "source_family": "/projects/:id/settings",
  "source_kind": "bdd_commit",
  "label_key": "add_board_add",
  "continuity": 10.0,
  "line_gain": 0.6039,
  "branch_gain": 0.7591,
  "materialized_widget_count": 4
}
```

- 後段有成功進入 board/card chain：

```json
{
  "id": "chain-20-5",
  "source_family": "/boards/:id",
  "label_key": "添加卡片_add_card",
  "line_gain": 0.0533,
  "branch_gain": 0.2009,
  "materialized_widget_count": 1
}
```

但最終結果 `32.90 / 25.74` 低於未加 guard 的 `33.26 / 25.99`，也沒有明顯突破 33% 平台。

### 結論

這次結果不是單純成功，也不是失敗。

比較準確的結論是：

1. **element feedback 有用**
   - 它能看見 coverage feedback 看不到的中間 workflow 訊號。
   - 例如 form field、submit control、Add Board/Add Card 類 widget。

2. **active chain claim 有用，但不能太早接管**
   - 未加 guard 時，chain 在 step 3 啟動，拖慢早期探索。
   - 加 guard 後，早期 coverage 恢復正常。

3. **目前 chain completion 還沒有突破平台**
   - 它會完成更多 form，但不一定把 post-submit 的新 business object 轉成更深探索。
   - 後段仍會在相似 Add Project/Add Board/Add Card form 間消耗步數。

4. **要到 40% 左右，下一步不能只是多填表**
   - 需要把 post-submit 後出現的新 object route/widget 直接升成 highest-priority target。
   - 同時對零收益的同 chain form 做更快 cooling。

### 下一步

我建議下一輪不要再擴大 active chain form completion，而是做三個泛化收斂：

1. **Post-submit object activation**
   - 如果 submit 後 materialized target 是新的 business object route，例如 `/boards/:id`，立刻把它放到 frontier 最高優先級。
   - 目的：不要只完成 modal，要吃進新物件頁。

2. **Chain no-gain cooling**
   - 同一 active chain 若連續 2 次 form completion 沒有 coverage/url/business object gain，就 expire chain。
   - 對該 `label_key + source_family` 做短 cooldown。
   - 目的：避免一直填相似 Add Project/Add Board/Add Card。

3. **Chain source de-noising 再收緊**
   - `/projects/:id/settings` 這類 route 雖然不是 global settings，但仍可能是低收益配置面。
   - 可以把 `*/settings` source 降權，除非它 materialize 出新的 business object route。

目前版本值得保留的是：

- element feedback telemetry
- workflow chain history
- early breadth guard

但若要達到 1 小時 `40%` 的目標，還需要讓 chain 從「完成表單」升級成「完成表單後立即吃新物件」。這才比較可能把 4gaboards 從 31-33% 平台推到下一段。

---

## 2026-06-24 Step 3：CRUD pending ledger 實測

### 動機

前一輪只做 chain no-gain cooling 會有風險：

> 如果 create action 真的新增了物件，但 coverage 沒有立刻大幅增加，太早 cooling 會誤殺有效 chain。

所以這次改成 CRUD-aware cooling：

1. create-like action 先放入暫存 ledger
2. 後續幾步觀察是否真的有新物件
3. 有新物件就 `create_confirmed`，重新升權該 object route
4. 沒新物件才 `expired` 並 cooling

這比較符合我們想要的語意：

> cooling 不是懲罰低 coverage，而是懲罰「沒有觀測到 CRUD effect」。

### 實作內容

新增：

- `workflow_crud_pending.json`
- `_workflow_crud_pending_ledger`
- `_workflow_crud_update_from_outcome`

目前第一版 object evidence 主要看：

- workflow outcome 裡的 `materialized_targets`
- route 是否像 business object route
- route 是否帶有具體 id

若確認新物件：

- pending entry 變成 `create_confirmed`
- object target 重新放回 BFS tier1
- active chain phase 標成 `crud_object_created`

若超過 window 還沒有 object target：

- pending entry 變成 `expired`
- 對 `crud_no_object|family|label` 做 cooldown

### 測試

新增 targeted tests 後結果：

```text
25 passed, 167 deselected
py_compile main.py strategies/exploration.py OK
```

新增測試涵蓋：

- create-like outcome 若有 materialized object route，會 `create_confirmed`
- confirmed object route 會重新放入 BFS tier1
- pending create 超過 window 且沒有 object route，才會 expired 並 cooldown

### 4gaboards 12 分鐘驗證 C：CRUD pending ledger

Run：

```text
results/20260624/4gaboards/20260624_2349_4gaboards_role-value
```

結果：

| Step / Time | Line | Branch | Stage |
| --- | ---: | ---: | --- |
| step 5 / 108s | 31.15 | 23.60 | Frontier Priority |
| step 10 / 217s | 31.70 | 24.07 | Workflow Widget Continuation |
| step 12 / 319s | 32.49 | 25.05 | Workflow Opportunity |
| step 21 / 629s | 32.70 | 25.43 | Workflow Widget Continuation |
| step 24 / 727s | 32.90 | 25.74 | shutdown |

這個結果和上一輪 gated active-chain 幾乎一樣：

| Run | Final line | Final branch |
| --- | ---: | ---: |
| gated active-chain | 32.90 | 25.74 |
| CRUD pending ledger | 32.90 | 25.74 |

所以結論是：

> CRUD pending ledger 有成功觸發，但這一版沒有帶來 coverage 改善。

### 有效觸發證據

這輪確實有產生 pending、confirmed、expired 三種狀態。

早期沒有觀測到 object route 的 action 被 expire：

```json
{
  "id": "crud-3-1",
  "status": "expired",
  "source_family": "/projects/:id",
  "label_key": "add_project_add",
  "expire_reason": "no_created_object_observed"
}
```

後續 `Add Board` 相關 action 成功確認新 object route：

```json
{
  "id": "crud-12-6",
  "status": "create_confirmed",
  "chain_id": "chain-12-2",
  "source_family": "/projects/:id/settings",
  "label_key": "add_board_add",
  "object_targets": [
    {
      "url": "http://localhost:3200/boards/1804595790518158343",
      "reason": "observer_materialized_target_after_action"
    }
  ]
}
```

active chain 也有收到 CRUD confirmation：

```json
{
  "id": "chain-12-2",
  "phase": "crud_object_created",
  "source_family": "/projects/:id/settings",
  "label_key": "add_board_add"
}
```

這代表機制不是死 code，它確實能把 create action 和新 object route 連起來。

### 為什麼沒有改善

目前第一版 CRUD evidence 還太窄。

它主要看「新 object URL」，但 4gaboards 後段很多 create-like progress 可能是同 route 內的 DOM object 增加，例如：

- board 內新增 card
- list/column 內新增 item
- card form submit 後同頁多一張卡片

這些不一定產生新的 URL。

所以目前 ledger 會把一些其實可能有物件變化的 action 判成：

```json
{
  "status": "expired",
  "expire_reason": "no_created_object_observed"
}
```

尤其後段：

```json
{
  "id": "crud-20-9",
  "status": "pending",
  "source_family": "/boards/:id",
  "label_key": "添加卡片_add_card",
  "materialized_target_count": 0,
  "materialized_widget_count": 1
}
```

這種 `Add Card` 很可能需要看同頁 card/list signature，而不是只看 URL。

### 判斷

CRUD pending ledger 方向是對的，但第一版 object detector 還不夠。

目前它解決了：

- 能不能先暫存 create action
- 能不能等到新物件再 confirmed
- 能不能沒有新物件才 cooling

但它還沒有解決：

- 同 route 新增物件如何辨識
- 新增物件後如何優先探索該物件附近的 action
- `*/settings` source 如何避免污染 create chain

### 下一步

下一輪應該補 **DOM object signature**，而不是再調 coverage threshold。

建議做法：

1. **Object signature snapshot**
   - 在 create pending 時記錄 before snapshot 的 object-like elements。
   - 例如含有 card/list/board/project/task/comment 等語意的 container、link、button、row。

2. **Same-route object delta**
   - submit 後若 URL 沒變，但 object-like signature 增加，也算 `create_confirmed`。
   - 這能捕捉 4gaboards 的 Add Card / Add List 類 workflow。

3. **Object-local follow-up**
   - confirmed 的新 DOM object 附近如果有 edit/comment/member/detail/delete 等 action，應該升成 high-priority follow-up。
   - 這才可能把 board/card/list chain 推深，而不是只反覆按 Add。

4. **Settings source 降權**
   - `*/settings` 可以確認 object，但不應該長期當 create source。
   - 若 confirmed target 已經是 `/boards/:id`，下一步應該立即轉到 `/boards/:id`，而不是留在 `/projects/:id/settings`。

短結論：

> 這次 CRUD-aware cooling 原型有觸發，但沒有改善 coverage。原因不是想法錯，而是 object evidence 只看 URL，不足以處理 4gaboards 的同頁新增物件。下一步要把 CRUD evidence 從 route-level 擴到 DOM object-level。

## 2026-06-25：DOM object signature delta 實作與短跑驗證

### 這次實作

這次把 CRUD evidence 從「只看新 URL」擴成「也看同頁 DOM 物件變化」。

新增的邏輯是：

1. 在 workflow action 前後各取 structured observer snapshot。
2. 從 snapshot 中抽出 object-like element。
   - 例如 board、card、list、task、project、comment、iteration 等語意。
   - 同時排除 Add、Create、Save、Submit、Settings、Delete、Cancel 這類純 control。
3. 比較 before / after 的 object signature。
4. 如果 URL 沒有產生新 object route，但 DOM object signature 增加，也把 CRUD pending ledger 轉成 `create_confirmed`。

也就是說，現在 create confirmation 有兩種證據：

- route evidence：新出現 `/boards/:id` 這類 object URL。
- DOM evidence：同 route 中出現新的 object-like element。

### 測試

已補兩個單元測試：

- `test_dom_object_delta_detects_same_route_card_count_change`
  - 驗證 `Getting Started 0 of 4 cards` 變成 `Getting Started 1 of 4 cards` 會被視為 object delta。
  - 同時確認 `Add Card` button 不會被誤認成新物件。

- `test_workflow_crud_confirmed_by_dom_object_delta_without_new_route`
  - 驗證沒有新 URL 時，只靠 `dom_object_delta_count=1` 也能把 pending CRUD entry 轉成 `create_confirmed`。

測試結果：

```text
27 passed, 167 deselected in 0.32s
py_compile main.py / strategies.exploration.py OK
```

### 實跑設定

Run：

```text
aiguide_standalone/results/20260625/4gaboards/20260625_1525_4gaboards_role-value
```

設定：

- AUT：`4gaboards`
- profile：`role-value`
- sequential launcher
- rule：12 minutes
- planning：0 minutes
- max steps：260

### Coverage 結果

| Run | Time | Final line | Final branch | 備註 |
| --- | --- | ---: | ---: | --- |
| 2026-06-24 route-level CRUD ledger | 12m | 32.90 | 25.74 | 前一版短跑 |
| 2026-06-25 DOM object delta | 12m | 32.90 | 25.74 | 本次短跑 |

本次 coverage 曲線重點：

```text
step 12: 32.49 line / 25.05 branch
step 16: 32.59 line / 25.21 branch
step 20: 32.65 line / 25.41 branch
step 24: 32.90 line / 25.74 branch
```

結論：短跑 coverage 沒有比 route-level CRUD ledger 版本更好。

### 有觸發的證據

雖然 coverage 沒漲，但 DOM object delta 不是死 code。

`workflow_opportunity_outcomes.json` 有出現：

```json
{
  "dom_object_delta_count": 2,
  "dom_object_deltas": [
    {
      "kind": "observer_dom_object_delta",
      "text": "Learn 4ga Boards",
      "reason": "same_route_object_delta_after_crud"
    }
  ]
}
```

`workflow_crud_pending.json` 也把 Add Board 相關 entry 轉成：

```json
{
  "status": "create_confirmed",
  "source_family": "/projects/:id/settings",
  "label_key": "add_board_add",
  "dom_object_delta_count": 2,
  "confirmed_step": 12
}
```

`workflow_todos.json` 顯示新 board target 有被完成：

```json
{
  "status": "completed",
  "completed_step": 15,
  "completed_url": "http://localhost:3200/boards/1805066784651346951"
}
```

所以這次確認了三件事：

1. DOM object delta 有被觀測到。
2. CRUD pending ledger 會接受 DOM object evidence。
3. 新 board route 有被回灌並實際訪問。

### 為什麼沒有轉成 coverage 改善

目前瓶頸已經往後移，不是在「看不到 create」。

真正問題變成：

1. **只確認 object created 還不夠**
   - 系統知道 board 被建立了，也進去了。
   - 但進入 board 後，沒有足夠強的 object-local follow-up 去完成 card/list/menu/comment 之類的後續鏈。

2. **DOM delta 目前只當 evidence，沒有當 frontier**
   - DOM delta 可以讓 CRUD ledger confirmed。
   - 但如果 delta 本身沒有 URL，系統還沒有把「新增物件附近的互動」轉成高優先級 frontier。

3. **後段 create-like action 仍然 expired**
   - `/boards/:id` 內後續幾個 pending entry 仍出現 `no_created_object_observed`。
   - 代表 Add Card / Add List 這類同頁 workflow 仍沒有被穩定完成或辨識。

4. **本次 12 分鐘仍停在 33% 左右**
   - 這表示 CRUD confirmation 解決的是必要條件，不是充分條件。
   - 要到 40% 左右，需要讓新 object 產生後的局部 action chain 真的被吃下去。

### 判斷

這次改動「有效但不夠」。

有效的部分：

- 新增 object evidence 不再只依賴 URL。
- 可以在同頁 DOM 變化時確認 create。
- CRUD ledger 的狀態轉移是正確的。

不夠的部分：

- 沒有把 DOM object delta 轉成下一批可執行 action。
- 沒有針對新 board / card / list 的局部操作做 follow-up ranking。
- 因此 coverage 沒有突破既有 32.90 / 25.74 短跑結果。

### 下一步建議

下一步不應該再只加 object detector，而要做 **object-local follow-up activation**。

更泛化的設計可以是：

1. 當 CRUD entry 變成 `create_confirmed`：
   - 找到新 URL object 或新 DOM object。
   - 建立一個 `created_object_context`。

2. 在 `created_object_context` 附近找 action：
   - detail/open
   - edit
   - add child object
   - comment
   - member/assign
   - menu/more/settings 內的次級 action

3. 這些 action 不直接丟進一般 BFS，而是短期升權：
   - 比一般 frontier 更高。
   - 但有 budget，避免一直卡在同一個 object。

4. 如果新 object 的 follow-up 沒有 coverage / element / state gain：
   - 再把該 object chain cooling。
   - cooling 的理由就會更可信，因為已經確認「真的有新物件，但後續互動低收益」。

短結論：

> DOM object signature delta 證明可以補上「同頁新增物件」這個觀測缺口，但目前只做到 confirmation，還沒有做到 exploitation。下一步要把 confirmed object 轉成 object-local frontier，否則 4gaboards 仍會卡在 33% 左右。

## 2026-06-25：created-object local follow-up 實作與驗證

### 這次要解的問題

上一版已經能確認「新增物件真的出現」，但只把它當成 CRUD confirmation。

這次的目標是往後推一層：

> 當系統確認新 board / card / list 之類的 object 被建立後，不要立刻回到一般 BFS，而是短時間內優先嘗試該 object 附近的後續互動。

這比較接近人類測試 4gaboards 的方式：

1. 建立 board。
2. 進入 board。
3. 點 board 內的 list / card / menu / add child object。
4. 如果真的沒有新收益，再讓該 object chain cooling。

也就是說，cooling 不應該太早發生。它應該先確認「新物件附近真的沒有值得吃的互動」。

### 實作內容

這次加了 `created_object_context` 這個中間層。

流程是：

1. `WorkflowCRUD` 偵測到 `create_confirmed`。
2. 如果新 URL 或 DOM delta 指向某個 object，就建立 `created_object_context`。
3. context 會記錄：
   - 建立來源 URL
   - 建立來源 selector
   - 新 object URL
   - object text / selector
   - chain id
   - local follow-up 次數
4. 當目前頁面 URL 命中該 created object，structured observer 會掃描當前頁面的 action。
5. 符合 object-local 語意的 action 會轉成 `workflow_widget_todos`。
6. 這些 todo 的 reason 是 `created_object_local_followup`，短期比一般 widget 更優先。

另外也修了幾個 gating 問題：

- DOM delta 現在會保留 element `href`，避免把新 board 誤掛回 `/projects/:id/settings`。
- created object context 用 `object_url` 去重，避免 route evidence 與 DOM evidence 重複建立同一個 context。
- `created_object_local_followup` 可以繞過最近 widget cap，避免「剛做過 WorkflowWidget」就把真正的新 object follow-up 擋掉。
- active created object URL 上，widget continuation 會先於 generic form completion。
  - 這避免 board filter/search form 偷走優先權。
- active created object URL 上，visible-form defer 不會擋掉 object-local follow-up。
  - 因為 4gaboards 的 board 頁上常有 filter/search 這類 form-like surface，但它不是此刻最該完成的 workflow。

### 單元測試

新增或更新的測試覆蓋這幾個點：

- `test_dom_object_delta_href_becomes_created_object_context_url`
  - 確認 DOM delta 的 `href` 會變成 created object context 的 object URL。
- `test_created_object_context_generates_local_widget_followup`
  - 確認進入新 object URL 後，會產生 `created_object_local_followup`。
- `test_created_object_local_followup_bypasses_recent_widget_cap`
  - 確認 recent widget cap 不會擋住 created object follow-up。
  - 同時確認 active created object context 可以繞過可見 form defer。

測試結果：

```text
29 passed, 168 deselected in 0.29s
py_compile main.py / strategies.exploration.py OK
```

### 中間迭代紀錄

這次不是一次成功，中間有三個很有用的失敗訊號。

#### 第一次：context URL 錯掛

Run：

```text
aiguide_standalone/results/20260625/4gaboards/20260625_1547_4gaboards_role-value
```

問題：

- `created_object_context` 有建立。
- 但 DOM delta 沒有使用新 object 的 `href`。
- 結果 context 被掛在 source page `/projects/:id/settings`，不是新 board `/boards/:id`。

修正：

- structured observer DOM delta 保留 `href`。
- 建立 context 時優先用 `href / url` 當 `object_url`。

#### 第二次：recent widget cap 擋掉 follow-up

Run：

```text
aiguide_standalone/results/20260625/4gaboards/20260625_1555_4gaboards_role-value
```

問題：

- context 已經正確掛到 `/boards/:id`。
- 但進入 board 後，因為最近剛執行過 widget workflow，新的 object-local follow-up 被 cap 擋掉。

修正：

- `created_object_local_followup` 不套用一般 recent widget cap。
- 它仍然有 attempts / window，不是無限重試。

#### 第三次：visible form / active chain 搶走優先權

Run：

```text
aiguide_standalone/results/20260625/4gaboards/20260625_1613_4gaboards_role-value
```

問題：

- context 正確。
- board target 也完成。
- 但 board 頁面的 filter/search form 被 generic form completion 視為當前 workflow。
- 真正該做的 object-local action 被往後推。

修正：

- 若目前 URL 是 active created object context，先跑 widget continuation。
- active created object context 上的 visible-form defer 不阻擋 object-local follow-up。

### 最終驗證 run

Run：

```text
aiguide_standalone/results/20260625/4gaboards/20260625_1623_4gaboards_role-value
```

設定：

- AUT：`4gaboards`
- profile：`role-value`
- sequential launcher
- rule：12 minutes
- planning：0 minutes
- max steps：260

最後結果：

```text
exit=0
steps=23
termination_reason=shutdown_requested
final line coverage=35.83
final branch coverage=29.58
```

coverage 曲線重點：

```text
step 12: 32.59 line / 25.18 branch
step 16: 32.63 line / 25.21 branch
step 17: 35.39 line / 28.96 branch
step 18: 35.51 line / 29.11 branch
step 21: 35.60 line / 29.25 branch
step 22: 35.79 line / 29.56 branch
step 23: 35.83 line / 29.58 branch
```

和上一版短跑相比：

| Run | Time | Final line | Final branch | 備註 |
| --- | --- | ---: | ---: | --- |
| 2026-06-24 route-level CRUD ledger | 12m | 32.90 | 25.74 | 前一版短跑 |
| 2026-06-25 DOM object delta | 12m | 32.90 | 25.74 | 只做到 confirmation |
| 2026-06-25 created-object local follow-up | 12m | 35.83 | 29.58 | 本次短跑 |

這次有明顯突破原本 33% line / 26% branch 左右的短跑平台。

### 有效證據

`created_object_contexts.json` 顯示系統真的建立了新 board context：

```json
{
  "id": "cobj-12-1",
  "source_url": "http://localhost:3200/projects/1805095816877048836/settings",
  "object_url": "http://localhost:3200/boards/1805095816927380487",
  "text": "Learn 4ga Boards",
  "reason": "observer_materialized_target_after_action",
  "local_followups_created": 4
}
```

`workflow_todos.json` 顯示新 board target 有被完成：

```json
{
  "status": "completed",
  "completed_step": 15,
  "completed_url": "http://localhost:3200/boards/1805095816927380487"
}
```

`workflow_widget_todos.json` 顯示 object-local follow-up 有產生並成功：

```json
{
  "id": "wfwc-15-14",
  "source_url": "http://localhost:3200/boards/1805095816927380487",
  "text": "Collapsed list 1 card",
  "reason": "created_object_local_followup",
  "status": "completed",
  "last_line_gain": 2.762,
  "last_branch_gain": 3.7508,
  "last_url_gain": 1,
  "last_materialized_widget_count": 8
}
```

`graph_plan_context_history.jsonl` 也顯示 step 17 進入了 card detail：

```text
step 17 current_url=http://localhost:3200/cards/1805095817304867867
pending_plan=workflow_widget_continuation
motivation=observer_widget_continue: created_object_local_followup
```

因此這次 coverage jump 不是一般 BFS 偶然撿到，而是：

1. 新 board 建立。
2. 新 board context 建立。
3. 進入新 board。
4. object-local follow-up 點到 board 內的 list/card。
5. 進入 `/cards/:id`。
6. coverage 大幅上升。

### 仍然存在的問題

這次雖然有效，但還沒有到 40%。

目前看到的下一個瓶頸是：

1. **有些 local follow-up 缺 source URL**
   - 例如 `Empty collapsed list 0 cards`、某些 icon/button 類 action 被標成 `needs_source_url`。
   - 這代表系統知道它可能有價值，但沒有穩定的 replay source。

2. **object-local action 還不夠 spatial**
   - 目前主要靠文字與語意判斷 local action。
   - 下一步應該用 selector prefix / DOM container proximity，把 action 限定在新 object 或其直接 child container 附近。

3. **child object create 還沒有形成第二層 context**
   - 這次進到 card detail 後，`workflow_opportunity_outcomes.json` 又看到 `dom_object_delta_count=7`。
   - 但這些 delta 還沒有像 board 一樣自然形成 card/list child context chain。

4. **context window 會過期**
   - `created_object_context` 最後因 `created_object_context_window_elapsed` 過期。
   - 這是合理保護，但如果 child chain 仍有收益，應該延長或轉移到下一層 context。

### 結論

這次改動是有效的。

最重要的不是 coverage 多了幾個點，而是確認了這條泛化策略成立：

> create confirmation 之後，不應該立刻 cooling；應該先建立 created object context，短期探索該 object 附近的 local workflow。若 local workflow 仍低收益，再 cooling 該 chain。

對 4gaboards 來說，這剛好把「新增 board 之後不知道怎麼深入」改成「新增 board 後能接到 card/list detail」，所以 12 分鐘短跑從 `32.90 / 25.74` 提升到 `35.83 / 29.58`。

### 下一步

下一輪我會優先考慮更泛化的 **object-container scoped follow-up**：

1. created object context 不只存 object URL，也存 object selector / parent selector。
2. 在 structured observer 中優先找 selector prefix 相近的 action。
3. child-object action，例如 add card、add list、comment、member、checklist，要比 global menu / settings 更高。
4. 如果 child action 造成 DOM delta 或新 URL，再建立第二層 context。
5. 如果 scoped child chain 沒有 element / state / coverage gain，再讓該 object chain cooling。

這樣 cooling 的判斷會更合理：

- 不是「我看不懂，所以降權」
- 而是「我確認新物件出現，也試過它附近的局部 workflow，仍然低收益，所以降權」

## 2026-06-25：object-container / child-first follow-up 迭代

### 這輪為什麼要繼續改

上一輪證明 `created_object_local_followup` 是有效方向，但還有一個排序問題：

- 系統知道新 board 已經建立。
- 系統也知道 board 裡有很多 local action。
- 但它還沒有區分：
  - 既有 child object，例如 `Collapsed list 1 card`
  - 新增 child object 的控制，例如 `Add Card`
  - 全域或工具型 icon button，例如 edit / collapse / settings 類按鈕

這會影響 4gaboards 很多。

對人類來說，建立 board 之後，通常會先打開 board 裡已存在的 list/card/detail，因為那些已經有內容，coverage 收益很可能比較高。`Add Card` 也重要，但它通常會開表單，還需要下一步 submit，短跑裡如果太早連續吃這類 action，可能會消耗很多步數。

所以這一輪的目標是：

> created object 後，優先吃 existing child/detail，再吃 add-child create。

這仍然是泛化策略，不是 4gaboards hardcode。

### 實作內容

這次補了三組 scoring primitive：

1. **object kind inference**
   - 從 `object_url / label_key / text` 推出 object kind。
   - 例如：
     - `/boards/:id` 或 `add_board` -> `board`
     - `/cards/:id` -> `card`
     - `/projects/:id` -> `project`

2. **selector/container proximity**
   - 把 selector 拆成 `>` 分段。
   - 若 context selector 與 action selector 有共同 prefix、parent 相同、或其中一個包住另一個，就加 proximity score。
   - 目前 route-created object 的 selector 多半來自 source page，所以 `selector_scope=source` 時不亂套 proximity。
   - DOM-created object 若 selector 就在 object page 上，才會用 `selector_scope=object`。

3. **child-object first scoring**
   - `board` 後偏好 `card/list/task/member/comment/label`。
   - `card` 後偏好 `comment/checklist/label/member/attachment`。
   - `project` 後偏好 `board/task/iteration/member/story`。
   - 但如果 action 是 `Add/Create/New`，只給較低 child-create score。
   - 如果 action 看起來是已存在 child object，例如有 `Collapsed list 1 card`、`0 of 5 cards`、`Tasks 1/4`，給更高 existing-child score。

這個設計的直覺是：

- existing child detail：通常可以立刻打開新頁或新 detail state。
- add child create：有價值，但常需要表單接續，短跑中不應該壓過 existing detail。
- anonymous icon：除非有 proximity 或 title evidence，否則不要太早吃掉 budget。

### 單元測試

新增或更新：

- `test_created_object_local_followup_prefers_child_object_over_anonymous_button`
  - 確認 `Collapsed list 1 card` 會排在匿名 icon button 前面。
- `test_created_object_local_followup_prefers_existing_child_before_add_child`
  - 確認 existing child object 會排在 `Add Card` 前面。

測試結果：

```text
29 passed, 170 deselected in 0.28s
py_compile main.py / strategies.exploration.py OK
```

### 負面迭代：child-score 太貪 create

第一次實作後先跑：

```text
aiguide_standalone/results/20260625/4gaboards/20260625_1710_4gaboards_role-value
```

結果：

```text
final line coverage=34.29
final branch coverage=27.26
```

這比 DOM-only 版本好，但比上一輪 `35.83 / 29.58` 差。

原因很清楚：

```json
{
  "text": "添加卡片",
  "reason": "created_object_local_followup",
  "weight": 10.1,
  "child_score": 2.6,
  "object_kind": "board"
}
```

當時 `Add Card` 拿到太高分，四個 object-local budget 幾乎都被 Add Card / Edit List 類 action 吃掉。這讓 agent 花時間開表單與補表單，沒有像上一輪那樣先打開既有 card/list detail。

所以這個版本的結論是：

> child-object scoring 有用，但不能把 add-child create 和 existing-child detail 混成同一種高優先級。

### 修正版驗證：existing child first

修正後再跑：

```text
aiguide_standalone/results/20260625/4gaboards/20260625_1724_4gaboards_role-value
```

設定：

- AUT：`4gaboards`
- profile：`role-value`
- sequential launcher
- rule：12 minutes
- planning：0 minutes
- max steps：260

結果：

```text
exit=0
steps=23
termination_reason=shutdown_requested
final line coverage=36.01
final branch coverage=29.69
```

注意：

- `coverage_history.json` 最後一筆停在 step 22：`35.72 / 29.45`
- launcher final summary 與 `agent_status.json` 顯示 final：`36.01 / 29.69`
- 因此這裡採用 `agent_status.json` / launcher final 作為最終值。

coverage 曲線重點：

```text
step 12: 32.49 line / 25.05 branch
step 15: 32.49 line / 25.05 branch
step 16: 35.25 line / 28.80 branch
step 17: 35.36 line / 28.96 branch
step 20: 35.49 line / 29.11 branch
step 21: 35.68 line / 29.43 branch
step 22: 35.72 line / 29.45 branch
final:   36.01 line / 29.69 branch
```

### 證據：修正後吃到 existing child detail

`workflow_widget_todos.json` 顯示第一個高收益 local follow-up 是 existing child object：

```json
{
  "id": "wfwc-15-13",
  "text": "Collapsed list 1 card",
  "reason": "created_object_local_followup",
  "weight": 11.6,
  "child_score": 4.1,
  "object_kind": "board",
  "status": "completed",
  "last_line_gain": 2.762,
  "last_branch_gain": 3.7508,
  "last_url_gain": 1
}
```

`graph_plan_context_history.jsonl` 顯示 step 16 直接進入 card detail：

```text
step 16 current_url=http://localhost:3200/cards/1805126980044063771
pending_plan=workflow_widget_continuation
motivation=observer_widget_continue: created_object_local_followup
```

這和 coverage jump 對得上：

```text
step 15: 32.49 / 25.05
step 16: 35.25 / 28.80
```

### 對比

| Run | 策略 | 12m line | 12m branch | 判斷 |
| --- | --- | ---: | ---: | --- |
| `20260625_1525` | DOM object delta only | 32.90 | 25.74 | 只做到 confirmation |
| `20260625_1623` | created-object local follow-up | 35.83 | 29.58 | 有效 |
| `20260625_1710` | child-score 過度偏 create | 34.29 | 27.26 | 負面迭代 |
| `20260625_1724` | existing-child first | 36.01 | 29.69 | 本輪最佳 |

### 結論

這輪確認了更細的泛化原則：

> created object 後的 local follow-up 不能只問「是不是 child action」，還要分辨「existing child detail」和「add child create」。

對 4gaboards 來說，existing child detail 明顯比較快帶來高 coverage。`Add Card` 不是不重要，但它應該在 existing child detail 之後，或在 context window 內作為第二波嘗試。

這讓 12 分鐘短跑從上一輪 `35.83 / 29.58` 小幅提升到 `36.01 / 29.69`，也比錯誤 child-score 版本穩定很多。

### 下一步

下一個可泛化的問題不是「再加分」，而是 **child context transfer**：

1. board local follow-up 打開 `/cards/:id` 後，應該建立第二層 context。
2. 第二層 context 的 object kind 是 `card`。
3. card context 內應該優先吃 comment / checklist / label / member / attachment。
4. 如果 card local workflow 低收益，再 cooling card chain。
5. 如果 card local workflow 有收益，延長 context window，而不是回到 settings/profile 這類泛用 frontier。

目前 `20260625_1724` 後段曾跑到 `/settings/profile`，這表示 card context 還沒有被完整接住。這會是下一輪最值得做的地方。

## 2026-06-26：child context transfer 實作與驗證

### 這輪要解的問題

上一輪做到：

1. 建立 board 後，可以偵測到新 board。
2. board context 會產生 local follow-up。
3. local follow-up 能打開既有 card detail。

但問題是：agent 打開 `/cards/:id` 後，這個 card 沒有被當成新的暫存 object context。

也就是說，系統知道「剛剛從 board 進到 card」，但沒有把探索焦點從 board 轉移到 card。結果後段容易又被一般 frontier 拉走，例如 `/settings/profile`，而不是繼續吃 card 內部的 comment / label / checklist / attachment 等後續互動。

### 泛化設計

這次不是寫死 4gaboards 的 card route，而是做一個通用的 transfer rule：

> 如果一個 `created_object_local_followup` 成功，而且 action 後目前 URL 變成新的 entity-detail URL，則把這個 URL 建成下一層 created-object context。

具體條件：

1. todo 必須來自 `created_object_local_followup`。
2. outcome 必須是 useful。
3. action 後的 `current_url` 必須和 source URL 不同。
4. `current_url` 不能是 root、settings、profile 這類 noise route。
5. `current_url` 必須是 entity-detail 形狀，例如 `/cards/:id`。
6. 不能已經存在相同 `object_url` 的 context。

這樣可以泛化到：

- board -> card
- project -> task
- account -> transaction
- customer -> order
- issue list -> issue detail

同時避免把 `/cards`、`/settings/profile`、`/dashboard` 這種 collection/shell route 誤當成新物件。

### 實作內容

修改位置：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)
- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)

新增的核心行為：

1. workflow opportunity outcome 會記錄 action 後的 `current_url`。
2. `_workflow_widget_todo_mark_outcome()` 在 local follow-up 成功時，嘗試建立 child context。
3. child context 會保留：
   - `parent_context_id`
   - `depth`
   - `chain_id`
   - `source_kind = created_object_local_followup`
   - `reason = transferred_from_local_followup`
   - `evidence = url_gain`
4. transfer guard 收緊成只接受 `entity_detail` route，避免 collection route 污染。

### 單元測試

跑過：

```text
.venv/bin/python -m pytest aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py aiguide_standalone/tests/test_bfs_temac.py -k "frontier_growth_alone or state_growth_alone or structured_observer_when_graph_empty or materialized_business_link or materialized_widget or materialization_ignores_generic or workflow_widget_immediate or workflow_widget_defers or structured_observer_widget_sources or workflow_candidate_ranking or workflow_element_feedback or active_workflow_chain or workflow_crud or dom_object_delta or created_object_context"
```

結果：

```text
29 passed, 173 deselected
```

也跑過 compile：

```text
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

### 驗證一：child transfer 是否真的有效

Run：

```text
aiguide_standalone/results/20260626/4gaboards/20260626_0008_4gaboards_role-value
```

設定：

- AUT：`4gaboards`
- profile：`role-value`
- sequential launcher
- rule：12 minutes
- planning：0 minutes
- max steps：260

結果：

```text
exit=0
steps=26
final line coverage=37.61
final branch coverage=31.41
```

coverage 重要節點：

```text
step 16: 35.44 / 28.89
step 20: 36.82 / 30.54
step 22: 37.14 / 31.01
step 26: 37.61 / 31.41
```

證據：

```json
{
  "id": "cobj-16-2",
  "source_url": "http://localhost:3200/boards/1805329983694963719",
  "source_kind": "created_object_local_followup",
  "object_url": "http://localhost:3200/cards/1805329984215057435",
  "reason": "transferred_from_local_followup",
  "evidence": "url_gain",
  "object_kind": "card",
  "parent_context_id": "cobj-12-1",
  "depth": 1,
  "local_followups_created": 4
}
```

這代表 board context 成功轉成 card context，而且 card context 又產生自己的 local follow-up。

但這輪也暴露一個問題：後續有一次 card local follow-up 把 `/cards` 這種 collection route 建成 context。這不該發生，因為 `/cards` 是列表/collection，不是新物件 detail。

### 修正：transfer 只接受 entity-detail URL

因此補上一個 guard：

```text
只有 route trait 包含 entity_detail 時，才允許 child context transfer。
```

這是泛化修正，不是 4gaboards-specific hardcode。

它的語意是：

- `/cards/:id` 可以是新物件 context。
- `/boards/:id` 可以是新物件 context。
- `/cards` 不可以。
- `/settings/profile` 不可以。
- `/dashboard` 不可以。

新增測試：

```text
test_created_object_followup_does_not_transfer_collection_route
```

用途是鎖住：

> useful local follow-up 即使跳到 `/cards`，也不能建立新的 child context。

### 驗證二：guard 後是否仍然有效

Run：

```text
aiguide_standalone/results/20260626/4gaboards/20260626_0021_4gaboards_role-value
```

結果：

```text
exit=0
steps=26
final line coverage=37.61
final branch coverage=31.41
```

也就是說，收緊 guard 後沒有退步。

最終 `created_object_contexts.json` 只剩兩層乾淨 context：

```json
[
  {
    "id": "cobj-12-1",
    "object_url": "http://localhost:3200/boards/1805336804203693063",
    "object_kind": "board",
    "local_followups_created": 4
  },
  {
    "id": "cobj-16-2",
    "source_url": "http://localhost:3200/boards/1805336804203693063",
    "object_url": "http://localhost:3200/cards/1805336804799284251",
    "object_kind": "card",
    "parent_context_id": "cobj-12-1",
    "depth": 1,
    "local_followups_created": 4
  }
]
```

沒有再出現 `/cards` collection context。

`graph_plan_context_history.jsonl` 也顯示：

```text
step 16-20: current_url=/cards/:id
step 20: Workflow Chain Form on /cards/:id
step 22: moved to /settings/profile
```

所以這輪確認：

1. child context transfer 有效。
2. card context 會被建立。
3. card local follow-up 會被產生。
4. collection route 污染已被擋掉。
5. 12 分鐘短跑已跨過 31% branch。

### 對比

| Run | 策略 | 12m line | 12m branch | 判斷 |
| --- | --- | ---: | ---: | --- |
| `20260625_1724` | existing-child first | 36.01 | 29.69 | 前一輪最佳 |
| `20260626_0008` | child context transfer | 37.61 | 31.41 | 明顯提升，但有 `/cards` collection context 污染 |
| `20260626_0021` | child transfer + entity-detail guard | 37.61 | 31.41 | 同樣有效，且 context 較乾淨 |

### 結論

這輪是有效改善。

最重要的不是最後多了約 1.7 branch，而是機制上終於做到：

> CRUD / object creation 後，agent 可以把新出現或新打開的 business object 接成下一層探索 context。

這比單純 coverage feedback 更重要，因為它讓「新增物件 -> 打開物件 -> 探索物件內部 action」成為一條可延續的鏈。

### 下一個問題

雖然這輪有效，但還沒到 40%。

目前觀察到的瓶頸是：

> card context 已經被證明 productive，但 context window 內仍會被一般 frontier 拉到 `/settings/profile`。

這表示下一刀不應該再擴張 object detector，而應該做 **productive context activation urgency**。

設計方向：

1. 如果 created-object context 的 parent follow-up 帶來明顯 coverage gain，提升該 context 的短期優先級。
2. 在 context window 內，若該 object family 還有未完成 local follow-up，暫時壓低 unrelated shell/profile/settings frontier。
3. 如果 local follow-up 連續低收益，再讓 cooling 接手，而不是一開始就被 frontier 搶走。
4. 這仍然是泛化策略：任何 AUT 只要呈現「新 object detail 有收益」，都應該先完成該 object 的局部 action 鏈。

這會直接對應 4gaboards 目前的缺口，也可能幫 Agilefant / Parabank 這類 create-then-detail workflow。
