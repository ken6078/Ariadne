# 2026-06-24 4gaboards Materialization 與 Widget 策略紀錄

## 背景

4gaboards 最近的短跑結果看起來已經能進入 project / board 類頁面，但 coverage 仍然在中段後變慢。從截圖與 log 觀察，問題不像是 agent 完全看不到新 route，而是進入 project / board 後，對動態 widget、modal、卡片建立、board 內部操作的延續能力仍不足。

這份紀錄整理上一輪已做的改動、實跑驗證結果，以及下一步我認為較合理的泛化改善方向。

## 上一輪已做改動

### 1. 加入 observer materialized target bridge

新增邏輯位置：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)
  - `_compact_structured_observer_snapshot`
  - `_observer_materialized_targets_after_action`
  - `_workflow_opportunity_evaluate_outcome`
  - `_workflow_success_reflection_targets`
  - `_record_workflow_success_reflection`

核心想法是：

1. workflow action 執行前先保存 structured observer snapshot
2. action 執行後再看新的 structured observer snapshot
3. 比較前後差異
4. 如果出現新的業務物件連結，例如 project、board、task、request、loan 等，就把它轉成 workflow reflection target
5. target 會回灌 BFS / frontier / workflow todo，讓 agent 不只停在原頁面

這是為了處理 SPA 常見情況：

- 按下 create / submit 後 URL 沒變
- coverage 可能沒有立刻上升
- 但畫面上多出一個可進入的新物件
- 這個新物件其實是後續高價值探索入口

### 2. 把 materialized target 納入 workflow outcome useful 判斷

原本 workflow outcome 主要看：

- coverage gain
- URL gain
- state gain
- frontier gain

但 frontier gain 容易只是重排舊 URL，state gain 也可能只是 modal 或 validation banner。因此目前 strict BDD outcome 被收斂成：

- 有 coverage gain
- 或有 real URL gain
- 或有 newly materialized business-object target

這樣可以避免「只是 modal 變動」被當作 workflow 成功，同時保留「同頁新增業務物件」這種有效進展。

### 3. 補 false-positive guard

第一版實跑時抓到了 `/settings/account`，因為文字裡有 account。這是不夠好的，因為它不是新業務物件，而是泛用帳號設定。

後續已補規則：

- `/settings/*` 若不是具體物件 route，不當作 materialized target
- `profile / preferences / authentication / help / terms / privacy / settings` 等泛用頁面會被排除

相關測試：

- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)
  - `test_workflow_outcome_promotes_new_materialized_business_link`
  - `test_observer_materialization_ignores_generic_profile_link`
  - `test_observer_materialization_ignores_generic_settings_account_link`

## 實跑結果

### 第一輪：bridge 有觸發，但太寬

Run:

- `results/20260624/4gaboards/20260624_1526_4gaboards_role-value`

結果：

- final line coverage: `32.92%`
- final branch coverage: `25.50%`
- `materialized_target_count = 1`

問題：

- materialized target 是 `/settings/account`
- 這代表機制有接上，但語意過濾太寬
- 因此不能把這輪當作有效改善證據

### 第二輪：false positive 已消失

Run:

- `results/20260624/4gaboards/20260624_1536_4gaboards_role-value`

結果：

- final line coverage: `32.73%`
- final branch coverage: `25.07%`
- `workflow_reflections.json` 沒再產生 `/settings/account`
- `workflow_todos.json` 沒再塞入 false-positive target

觀察：

- project / board route 其實已經很早被 BFS/frontier 探到
- 例如 `/projects/...`、`/boards/...`、`/projects/.../settings`
- 所以第二輪沒有觸發 materialized target 不一定是壞事，而是說這場 run 裡新物件 route 已被既有 frontier 處理

## 目前判斷

上一輪改動是有用的泛化 fallback，但它不是 4gaboards 目前 coverage plateau 的主要瓶頸。

4gaboards 現在比較像是：

1. agent 能進入 project / board
2. structured observer 也能看到一些按鈕，例如 Add Board、添加卡片
3. 但這些 widget action 沒有被穩定轉成一條可延續 workflow
4. modal 內的輸入、提交、關閉、再進入新物件的鏈條沒有被完整保存
5. 所以 coverage 很快到基本盤，但後面缺 deeper interaction

換句話說，問題不只是「沒看到動態物件」，而是「看到 widget 後，沒有把 widget 的局部變化提升成 workflow state machine」。

## 我認為下一步應該怎麼改

## 方向一：Widget Materialization，不只看 href

目前 materialization bridge 主要看新出現的 `href`。但 4gaboards 這類 SPA 很多有價值入口不是連結，而是：

- button
- modal trigger
- menu item
- board card
- add card control
- editable title
- tab / panel

下一步應該讓 observer diff 不只產生 URL target，也能產生 widget target。

建議資料格式：

```json
{
  "kind": "observer_materialized_widget",
  "selector": "button:has-text('添加卡片')",
  "text": "添加卡片",
  "source_url": "http://localhost:3200/boards/...",
  "reason": "new_actionable_widget_after_workflow",
  "expected_next": "modal_or_form_or_new_object"
}
```

這樣 frontier 裡不只會有 URL，也會有「在目前頁面可重放的 widget target」。

## 方向二：Modal Continuation Chain

對 modal-heavy AUT，單次 click 不應該被視為完整 workflow。更合理的是把它拆成短鏈：

1. click modal trigger
2. detect modal opened
3. fill modal fields
4. submit modal
5. detect new object / new widget / new URL
6. promote continuation target

這套不應該寫死 4gaboards，而是用通用條件：

- action 後出現 dialog / modal / overlay
- modal 裡有 input 或 submit button
- submit 後同頁出現新可操作元素或新物件 route
- 若 modal close 後沒有 gain，降低同類 modal trigger 權重

## 方向三：Observer Delta 轉成 Mini Workflow Memory

現在 observer diff 只在 workflow outcome 評估時短暫使用。下一步應該把它保存成 mini workflow memory：

- before widgets
- action
- after widgets
- modal opened?
- form appeared?
- submit appeared?
- new object appeared?
- coverage / URL / state gain

之後遇到類似 widget，可以優先走曾經成功的短鏈，而不是每次都重新猜。

這對其他 AUT 也有用：

- Agilefant：edit project / edit iteration / mutable object loop
- Parabank：open account / request loan 前置流程
- Gadael：home bounce 後可用功能面變化
- Timeoff：user detail / edit / absence / schedule 之間的同物件鏈

## 方向四：Widget Low-Yield Cooling

如果同一類 widget 反覆打開 modal 但沒有後續收益，應該降權。

不是只看 URL family，而是看：

- selector family
- button text family
- modal title
- form field signature
- resulting observer delta

例如：

- 連續點 Add Board，但 modal 沒填成功，降權 Add Board family
- 連續點 edit，但只在同一物件內打轉，降權 same-entity edit chain
- 連續打開 settings / account / profile，且沒有 coverage gain，降權 generic account/settings family

這是目前 route-family cooling 的下一層細化。

## 建議實作順序

### Step 1：先做 widget target 資料結構

目的：

- 不改太大探索策略
- 先讓系統能表示「下一步要點哪個新 widget」

最小改動：

- observer diff 裡加入 newly visible actionable element
- 過濾 generic nav / settings / logout / profile
- 只保留 button、role=button、menuitem、tab、可互動 card
- 寫入 workflow todo / reflection，但標記為 widget target

### Step 2：讓 BFS / rescue 能消化 widget target

目的：

- widget target 不只是 log，而是真的能被執行

做法：

- target 若是 URL，走原本 navigate
- target 若是 selector/text/observer_id，回到 source URL 後點擊
- 點擊後若出現 modal，交給現有 fill / submit 流程

### Step 3：加入 modal continuation outcome

目的：

- 不讓 modal 開啟本身被當成成功
- 成功條件要看 submit 後有沒有新增物件、coverage、URL 或 meaningful widget

### Step 4：加入 widget-family cooling

目的：

- 防止 4gaboards 一直打開同類 modal
- 也能泛化到 Agilefant / Timeoff 的 edit loop

## 為什麼這是泛化策略

這不是 4gaboards hardcode，因為抽象的是 Web AUT 的共通失效模式：

- SPA action 後 URL 不變
- 新物件以 DOM element 形式出現
- 高價值入口是 button / modal / card，不一定是 href
- modal 開啟不等於 workflow 成功
- 同類 widget 反覆操作但沒有收益時應該 cooling

這些 pattern 在 4gaboards、Agilefant、Parabank、Timeoff 都會出現。

4gaboards 只是目前最明顯暴露這個問題的 AUT。

## 短期判斷

目前不建議再把 materialized URL filter 放寬。

比較值得做的是：

1. 保留上一輪 URL materialization bridge 作為安全 fallback
2. 新增 widget materialization
3. 把 modal 視為中間狀態，而不是終點
4. 對低收益 widget family 做 cooling

這樣才會真正改善 4gaboards 後半段的 deeper interaction，而不是只提高前幾步已經能達到的基本 coverage。

---

## 實作紀錄：Widget Materialization + Immediate Continuation

### 實作內容

本次已把上面的 Step 1 與一部分 Step 2 做成可執行版本。

主要改動：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)
  - 新增 `_observer_materialized_widgets_after_action`
  - 新增 `_workflow_widget_todos`
  - 新增 `workflow_widget_todos.json`
  - 新增 `_workflow_widget_todo_candidates`
  - 新增 `_try_workflow_widget_continuation`
  - workflow opportunity outcome 現在會記錄：
    - `materialized_widget_count`
    - `materialized_widgets`

- [strategies/exploration.py](/home/maple/AgentOccam/aiguide_standalone/strategies/exploration.py)
  - workflow opportunity 會優先吃可見的 widget continuation candidate
  - 若 candidate 來自 widget todo，會記錄 `widget_todo_id`

- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)
  - 新增 materialized widget positive test
  - 新增 settings widget negative test

### 設計重點

這次不是把 4gaboards 的某個 selector 寫死，而是做一個通用橋接：

1. action 前保存 structured observer snapshot
2. action 後再抓 observer snapshot
3. 若同一頁出現新的 workflow-like widget，建立 widget todo
4. 下一步在 frontier priority 之前先嘗試同頁 widget continuation
5. outcome 還是交給原本 workflow opportunity guard 評估

也就是說，widget continuation 不是無條件成功，而是仍需要後續 coverage / URL / materialized target / materialized widget 等證據。

## 驗證

### 單元測試

指令：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py aiguide_standalone/tests/test_bfs_temac.py -k "frontier_growth_alone or state_growth_alone or structured_observer_when_graph_empty or materialized_business_link or materialized_widget or materialization_ignores_generic"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `11 passed`
- `main.py` / `strategies/exploration.py` compile OK

### 4gaboards 短跑驗證

#### 對照 run：URL materialization only

Run:

- `results/20260624/4gaboards/20260624_1559_4gaboards_role-value`

結果：

- final line coverage: `32.73%`
- final branch coverage: `25.07%`
- step: `16`

這輪已經會建立 widget todo，但沒有 immediate continuation，所以 todo 後來多數變成 `needs_source_url`。

代表問題是：

- widget target 有被看到
- 但 frontier priority 很快把 agent 帶去其他 URL
- 因此 widget continuation 沒有及時被吃掉

#### 修正後 run：Widget immediate continuation

Run:

- `results/20260624/4gaboards/20260624_1613_4gaboards_role-value`

結果：

- final line coverage: `33.00%`
- final branch coverage: `25.68%`
- step: `21`
- exit code: `0`

相對前一輪：

- line: `32.73 -> 33.00`，提升 `+0.27`
- branch: `25.07 -> 25.68`，提升 `+0.61`

### 重要 log 證據

這輪真的有建立並執行 widget continuation。

例子：

```text
WorkflowWidgetTODO Created 1 widget continuation TODO(s)
WorkflowWidgetTODO Immediate continuation observer_widget_continue ... text='Add Project'
WorkflowOpportunity Outcome useful kind=observer_widget_continue ... line=+0.071 branch=+0.067
```

後面也有幾個 continuation 帶來更明顯 gain：

```text
Outcome useful kind=observer_widget_continue ... line=+0.480 branch=+0.335 urls=1 mat_widgets=2
Outcome useful kind=observer_widget_continue ... line=+0.195 branch=+0.313 urls=1 mat_widgets=1
```

`workflow_widget_todos.json` 顯示：

- 建立 `6` 個 widget TODO
- 多個 todo 最終 `completed`
- 有些 todo 的 `attempts` 到 `3`
- widget continuation 確實從「只記錄」變成「可執行」

## 目前結論

這次改動是有效的，但不是大幅突破。

有效的部分：

- 解決「action 後新 widget 被看到但沒有被立即消化」的問題
- 4gaboards 短跑從 `32.73 / 25.07` 上升到 `33.00 / 25.68`
- 證明 widget materialization 能補 URL frontier 之外的探索盲點

仍要小心的部分：

- immediate continuation 太積極時，前半段會多花步數在同頁 widget
- 有些 account/settings 類 widget 仍可能被視為 continuation
- 這輪它們有 coverage gain，所以沒有直接傷害結果，但語意上仍偏寬

## 下一步建議

下一步不應該再單純提高 widget continuation 權重。

比較合理的是補 guard：

1. 每個 widget todo immediate continuation 最多連續嘗試一次
2. 若嘗試後沒有 coverage / URL / materialized target / materialized widget，就立刻 cooling
3. 對 settings/account/profile 類 widget 加更強語意降權
4. widget continuation 若卡在同一 source URL 超過 2 次，讓 frontier priority 重新接管

這樣可以保留這次看到的正收益，同時避免 widget continuation 在其他 AUT 或長跑裡變成新的 loop source。

---

## Guard 版實作紀錄

### 為什麼要再收緊

`20260624_1613` 證明 immediate widget continuation 有用，但 log 也顯示它可能變成新的長跑風險：

- 前段多次停在 `Workflow Widget Continuation`
- 有些 continuation 來自 settings/account 類 surface
- 雖然該輪仍有 coverage gain，但 1 小時長跑時可能把時間花在低價值 widget family

因此 guard 版的目標不是追求 8 分鐘最高分，而是讓策略比較適合 30 分探索 / 30 分 LLM 規劃的長跑配置。

### Guard 版改動

新增/收緊的規則：

1. **Generic account/settings widget filter**
   - 單純 `account / profile / preferences / settings / authentication / about`
   - 或中文 `账号 / 帳號 / 個人 / 設定 / 偏好`
   - 若沒有 `open / add / create / submit / save / request` 這類強 workflow 字眼，就不當作 materialized widget

2. **Immediate continuation 只吃新鮮 todo**
   - immediate path 只接受 `attempts == 0`
   - 且 todo 不能離建立時間太久
   - 避免 stale widget todo 在後面反覆搶 frontier priority

3. **同頁 widget 連續嘗試上限**
   - 若最近動作裡已連續出現 widget continuation，就暫停 immediate continuation
   - 讓 frontier priority / BFS 有機會重新接管

4. **低收益 widget outcome 直接 expired**
   - widget todo 嘗試後若沒有：
     - coverage gain
     - URL gain
     - materialized URL target
     - materialized widget target
   - 就標成 `expired`
   - 同時加 workflow cooldown

### Guard 版測試

已跑：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py aiguide_standalone/tests/test_bfs_temac.py -k "frontier_growth_alone or state_growth_alone or structured_observer_when_graph_empty or materialized_business_link or materialized_widget or materialization_ignores_generic or workflow_widget_immediate"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `13 passed`
- `main.py` compile OK
- `strategies/exploration.py` compile OK

新增測試覆蓋：

- materialized widget positive path
- generic profile/settings/account negative path
- attempted widget todo 不會再被 immediate continuation 連續吃

### Guard 版實跑狀態

我嘗試再跑一輪 4gaboards 8 分鐘短驗證，但本次工具環境的 usage limit 擋住 Docker/local AUT launcher 執行，因此 guard 版目前還沒有新的 4gaboards 實跑數字。

這一點要誠實標記：

- `20260624_1613` 證明 immediate continuation 有用：`33.00 / 25.68`
- guard 版已通過單元測試與 compile
- guard 版仍需要下一輪 4gaboards 實跑確認

## 對 1 小時目標的判斷

目前 4gaboards 的經驗門檻大約是：

- `31%` 左右：代表登入、project/board 基本探索、coverage collection 都正常
- `33%` 左右：代表短跑已能吃到一些 widget/modal continuation
- `40%` 左右：比較像 1 小時配置應該追的目標

若要在 `30 分探索 + 30 分 LLM 規劃` 達到 `40%` 左右，單靠目前 widget continuation 還不夠。

下一個真正可能推高的方向應該是：

1. **Modal form completion chain**
   - widget continuation 點開 modal 後，要把 fill / submit / verify 連成短鏈

---

## 迭代：Modal/Form 優先於下一個 Widget

### 問題

前一版已經能把新出現的 widget 轉成 todo，並且在同頁立刻嘗試 continuation。這對 4gaboards 有幫助，但也暴露一個新的風險：

1. agent 點開某個 widget
2. 畫面出現 modal 或 inline form
3. 但下一輪 `_try_workflow_widget_continuation` 在一般 form fill 之前執行
4. 因此有機會又去點另一個 widget，而不是先把已經打開的表單填完

這會讓 4gaboards 這類 modal-heavy AUT 看起來一直有互動，但 workflow 沒有真正完成。

### 泛化修正

新增規則：

- 如果最近動作是 `WorkflowWidget:*`
- 且目前頁面已有可填欄位或 submit intent
- 則 widget continuation 先退讓
- 讓既有 `_handle_generic_form` / submit / outcome verify pipeline 接手

這不是 4gaboards hardcode，因為它只依賴通用訊號：

- recent action type
- visible form fields
- submit button / submit field

適用情境包括：

- 4gaboards：Add card / Add board modal
- Agilefant：create/edit project 或 iteration dialog
- Parabank：開戶/貸款流程中出現的下一步表單
- Timeoff：edit/detail 頁面中的 inline form

### 實作位置

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)
  - 新增 `_workflow_widget_should_defer_to_visible_form`
  - `_try_workflow_widget_continuation` 在挑 candidate 前先檢查這個 guard

### 測試

新增測試：

- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)
  - `test_workflow_widget_defers_when_modal_form_is_visible`

測試內容：

- 模擬剛執行過 `WorkflowWidget`
- 目前頁面有 text input 與 Save submit
- 同頁仍有 queued widget todo
- 預期 `_try_workflow_widget_continuation` 不會再點下一個 widget
- todo attempts 不增加，browser execute 不被呼叫

已跑：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py aiguide_standalone/tests/test_bfs_temac.py -k "frontier_growth_alone or state_growth_alone or structured_observer_when_graph_empty or materialized_business_link or materialized_widget or materialization_ignores_generic or workflow_widget_immediate or workflow_widget_defers"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `14 passed`
- `main.py` compile OK
- `strategies/exploration.py` compile OK

### 目前判斷

這一步解決的是「widget continuation 太早搶走 modal form completion」的控制問題。

它不一定會讓 8 分鐘短跑立刻大幅提高，但對 30 分探索 / 30 分 LLM 規劃更重要，因為長跑中如果不先完成 modal/form，後面很容易把步數消耗在一堆未完成的局部互動上。

下一步仍需要實跑確認：

- 是否讓 4gaboards 在 board/project modal 後更常完成 fill/submit
- 是否降低 `Workflow Widget Continuation` 連續出現但沒有後續 outcome 的比例
- 是否讓 coverage 從目前 `33%` 基本盤往 `40%` 長跑目標靠近

### Guard 版短跑驗證

Run:

- `results/20260624/4gaboards/20260624_1920_4gaboards_role-value`

設定：

- `role-value`
- `8 min`
- `180 steps`

結果：

- final line coverage: `32.84%`
- final branch coverage: `25.25%`
- step: `18`
- exit code: `0`
- coverage trust: `comparable`

與前一個 immediate continuation run 對比：

| Run | Line | Branch | 說明 |
| --- | ---: | ---: | --- |
| `20260624_1613` | `33.00` | `25.68` | immediate widget continuation，較積極 |
| `20260624_1920` | `32.84` | `25.25` | modal/form guard 版 |

單看最終數字，guard 版略低，所以不能說它已經改善短跑分數。

但 log 顯示 guard 本身有發揮作用：

```text
WorkflowWidgetTODO Deferring widget continuation because a visible form/modal needs completion
```

而且後續確實進入 `Form Fill`，並帶來一段 coverage gain：

- step 12: `31.93 / 24.40`
- step 13: `32.54 / 24.96`
- gain: `+0.61 line / +0.56 branch`

所以目前判斷是：

- guard 沒有壞掉
- guard 有讓 modal/form completion 取得一次實際收益
- 但它還不足以突破 33% 左右的平台

### 這輪沒突破的原因

真正的後段瓶頸出現在 run 尾端。

log 顯示：

```text
BFS: All reachable links have been visited — exploration complete
PlateauWorkflow injected=0
Idle strategy: interact with <button> 'Add Project'
Idle strategy: interact with <button> 'Add Board'
Idle strategy: interact with <button> '添加卡片'
```

也就是說：

1. BFS / plateau refresh 認為沒有可走 frontier
2. 但 idle strategy 還能在歷史頁面找到高價值 widget
3. 這些 widget 太晚才被拿出來，接近 timeout 才出現

這不是 auth 問題，也不是 coverage collection 問題，而是 frontier rebuild 的資訊來源太窄：

- `_prime_structured_observer_frontier` 只從目前頁面的 `href` 重建 URL frontier
- 它不會從歷史 structured observer 裡的 button/widget 重建 source page
- 因此 agent 走到 `/settings/about` 後，無法主動回到曾看過 `Add Board / 添加卡片` 的頁面

---

## 迭代：BFS Exhausted 時從 Observer History 重建 Widget Source

### 泛化修正

新增一層 fallback：

- 每次 structured observer capture 時，保存 compact snapshot 到 bounded recent history
- 當 `bfs_exhausted` 且 graph/current structured URL 都無法注入時
- 掃最近 observer history
- 找出曾經出現過 high-value workflow widget 的 source page
- 把 source URL 重新塞回 BFS tier1
- 允許 deliberate revisit，因為這不是無腦重跑，而是回去完成未吃完的 widget surface

這補的是「歷史畫面上有重要 button，但目前頁面沒有 href frontier」的狀況。

### 實作位置

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)
  - `AgentContext._structured_observer_recent_snapshots`
  - `_maybe_capture_structured_observer` 保存 bounded recent snapshots
  - `_structured_observer_widget_source_score`
  - `_prime_structured_observer_widget_sources`
  - `_run_workflow_cycle_refresh` 在 `graph=0` 且 `structured=0` 時啟用這層 fallback

### 設計 guard

為避免把 settings/account 類頁面又拉回來，widget source scoring 會：

- 排除 generic account/profile/preferences/authentication/about/settings widget
- 排除 cancel/close/back/delete 類負面控制
- 偏好 add/create/new/open/submit/save/import 類 workflow 字眼
- 偏好 board/card/project/task/request/loan/iteration/story 類業務物件字眼
- settings route 即使有 widget 也會扣分

### 測試

新增測試：

- `test_structured_observer_widget_sources_requeue_high_value_page`
  - 歷史 observer 裡有 board 頁面的 `添加卡片`
  - 即使該 URL 已 visited，也會重新放入 BFS tier1

- `test_structured_observer_widget_sources_skip_generic_account_page`
  - settings/profile 裡只有 `账号`
  - 不會被注入

已跑：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py aiguide_standalone/tests/test_bfs_temac.py -k "frontier_growth_alone or state_growth_alone or structured_observer_when_graph_empty or materialized_business_link or materialized_widget or materialization_ignores_generic or workflow_widget_immediate or workflow_widget_defers or structured_observer_widget_sources"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `16 passed`
- `main.py` compile OK
- `strategies/exploration.py` compile OK

### 下一步驗證

這個修正是針對 `20260624_1920` 的明確失敗點，因此下一輪 4gaboards 短跑要看：

1. log 是否出現：
   - `Rebuilt N widget-source page(s) from structured observer history`
2. BFS exhausted 後是否會回到 board/project/root，而不是停在 settings/about
3. coverage 是否至少回到 `33.00 / 25.68` 以上
4. 更理想情況是短跑能突破 `33.5%` line 或 branch 明顯高於 `25.7%`

2. **Board/card semantic widget targeting**
   - 不只點 Add Board / 添加卡片
   - 要知道 card、list、board settings、member/permission 類 widget 哪些是高價值

3. **Long-run guard telemetry**
   - 每 5 到 10 分鐘記錄 widget continuation 的收益
   - 若某類 widget family 低收益，長跑中自動 cooling

4. **LLM 規劃只接手高價值未完成鏈**
   - 不讓 LLM 任意猜 selector
   - LLM 只看 structured observer + widget todo + workflow outcome，補「下一步該填什麼 / 哪個 modal chain 未完成」

因此目前 guard 版比較像是把 foundation 補穩。要往 40% 推，下一階段應該做 modal chain completion，而不是再放寬 widget 偵測。

---

## 實跑驗證：Observer History Fallback + Candidate History Ranking

### 為什麼再改一層 ranking

前一輪 `20260624_1935` / `20260624_1951` 已經證明：

- `bfs_exhausted` 時可以從 structured observer history 重建 widget source page
- log 會出現 `Rebuilt 6 widget-source page(s) from structured observer history`
- agent 也會回到 project/board 這類有動態 widget 的頁面

但 coverage 沒有改善，原因是回到正確頁面後，workflow / BDD candidate 仍容易選回已經成功過的舊動作，例如 `Add Project`。

所以這次補的是泛化的候選排序規則：

- 如果同一個 source URL 上的同一個 target/selector 已經有 useful outcome
- 或同一個 widget todo 已經被 attempted/completed/expired
- 則在 workflow candidate ranking 時加入 history penalty
- 新的同頁候選，例如 `Add Board`、`Add Card`、`添加列表`，會比較容易排到前面

這不是 4gaboards 專用規則；它處理的是「同頁同 selector 已經有收益後，不要一直重複吃同一口」的共通失效型態。

### 實作位置

- [strategies/exploration.py](/home/maple/AgentOccam/aiguide_standalone/strategies/exploration.py)
  - `_workflow_candidate_target_key`
  - `_workflow_candidate_history_penalty`
  - `_rank_workflow_opportunity_candidates`
  - `_maybe_run_workflow_opportunity` 在真正執行前統一套用 ranking

- [tests/test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)
  - `test_workflow_candidate_ranking_demotes_same_source_repeat_success`

### 測試

已跑：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py aiguide_standalone/tests/test_bfs_temac.py -k "frontier_growth_alone or state_growth_alone or structured_observer_when_graph_empty or materialized_business_link or materialized_widget or materialization_ignores_generic or workflow_widget_immediate or workflow_widget_defers or structured_observer_widget_sources or workflow_candidate_ranking"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `18 passed`
- `main.py` compile OK
- `strategies/exploration.py` compile OK

### 4gaboards 短跑驗證

Run：

- `aiguide_standalone/results/20260624/4gaboards/20260624_2003_4gaboards_role-value`
- profile: `role-value`
- rule: `8 min`
- planning/deep: `0 min`
- max steps: `180`

結果：

| Run | Final line | Final branch | 備註 |
| --- | ---: | ---: | --- |
| `20260624_1920` | 32.84 | 25.25 | modal/form guard 有效，但尾端沒有突破 |
| `20260624_1951` | 32.84 | 25.25 | observer-history fallback 會觸發，但回來後仍重複舊 workflow |
| `20260624_2003` | 33.17 | 25.72 | fallback 後成功吃到 `Add Board` chain |

這次的改善不大，但方向是正的：

- step 16: `32.84 / 25.25`
- step 19: `33.13 / 25.70`
- step 20: `33.17 / 25.72`

log 關鍵段落：

```text
WorkflowCycle Rebuilt 6 widget-source page(s) from structured observer history
WorkflowOpportunity bdd_commit ... -> Add Board ... score=98/98 penalty=0
CovDiff Productive: WorkflowOpportunity:bdd_commit ... +0.284% line
WorkflowOpportunity Outcome useful kind=bdd_commit ... line=+0.284 branch=+0.447 ... mat_widgets=3
WorkflowWidgetTODO Immediate continuation ... text='Add Board'
WorkflowOpportunity Outcome useful kind=observer_widget_continue ... line=+0.044 branch=+0.022
```

### 判讀

這輪可以說「有幫助」，但要誠實拆開來看：

1. `observer history source fallback` 明確有用
   - 它讓 agent 在 BFS exhausted 後回到有高價值 widget 的頁面

2. `candidate history ranking` 已經接上並有單元測試
   - 但本輪實跑中被選到的 `Add Board` log 顯示 `penalty=0`
   - 代表這次收益主要來自 source fallback + BDD candidate 選到新按鈕
   - history penalty 更像是防止下一輪又回到已成功 selector 的保險

3. 平台仍在 33% 左右
   - 已經略高於先前 `33.00 / 25.68`
   - 但離 40% 還有距離

### 下一個瓶頸

目前問題已經不是「看不到動態 widget」，而是：

- 看得到 `Add Board / 添加卡片 / 添加列表`
- 也會打開 modal 或 form
- 但後續 modal chain completion 還不夠強

特別是 run 尾端仍留下 queued widget todos：

- project page 上還有未嘗試的 form button widgets
- board page 上已看到 `添加卡片` 與 `添加列表`
- 但 timeout 前只完成了 `Add Board` 的一小段 continuation

因此下一步要往 40% 推，應該做：

1. **modal chain completion**
   - 當 widget 打開 modal/form 後，不要立刻回到一般 frontier
   - 要在同一個 modal chain 內完成 fill + submit + post-submit observation

2. **semantic widget continuation**
   - 對 `Add Card / Add List / Add Board / Add Project` 這類 business widget 建立 chain priority
   - 同一條 chain 裡的新 widget 應該優先於其他同頁 generic button

3. **long-run telemetry**
   - 1 小時目標下，需要記錄每 5 到 10 分鐘的 chain gain
   - 如果某類 widget chain 低收益，再做 cooling

目前結論：

- 短跑已可穩定站回 33% 左右
- 這次改動有小幅正收益
- 但 40% 目標需要 modal chain completion，而不是再單純增加 frontier 或 widget 偵測數量

---

## 再迭代：Semantic Label Repeat Demotion

### 為什麼需要這層

上一層 history penalty 主要看 exact `source_url + selector`。

但 4gaboards 這類動態 UI 有一個麻煩點：

- 同一個語意動作，例如 `Add Project`
- 可能在不同 modal / 新建物件 / generated route 中換 selector
- 如果只看 selector，就會以為它是新動作

所以再補一層比較泛化的 label-based demotion：

- 優先從可見文字建立 `label_key`
- 同一 route family 附近，如果某個 label 已經有 useful outcome
- 下一次同 label candidate 會被降權
- 不同 label，例如 `Add Board`、`Add Card`，比較容易上來

這層仍然避免全站封殺：

- 它不是看到一次 `Add Project` 後全站禁用
- 而是在相近 route family 裡抑制重複語意

### 實作位置

- [strategies/exploration.py](/home/maple/AgentOccam/aiguide_standalone/strategies/exploration.py)
  - `_workflow_candidate_label_key`
  - `_workflow_source_family_key`
  - `_workflow_candidate_history_penalty` 增加 same-family/same-label penalty
  - workflow pending 會記錄 `text` 與 `label_key`

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)
  - workflow outcome 會保存 `text` 與 `label_key`

- [tests/test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)
  - `test_workflow_candidate_ranking_demotes_same_family_repeat_label`

### 測試

第一次測試失敗，原因是 label normalize 把 `open_create` 裡的 `open` 混進 key，導致 `Add Project` 對不到 `add_project`。

修正後改為：

- 優先只看可見文字
- 沒有可見文字才 fallback 到 reason / kind

重跑結果：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py aiguide_standalone/tests/test_bfs_temac.py -k "frontier_growth_alone or state_growth_alone or structured_observer_when_graph_empty or materialized_business_link or materialized_widget or materialization_ignores_generic or workflow_widget_immediate or workflow_widget_defers or structured_observer_widget_sources or workflow_candidate_ranking"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `19 passed`
- compile OK

### 第二輪 4gaboards 驗證

Run：

- `aiguide_standalone/results/20260624/4gaboards/20260624_2015_4gaboards_role-value`
- profile: `role-value`
- rule: `8 min`
- planning/deep: `0 min`
- max steps: `180`

結果：

| Run | Final line | Final branch | 判讀 |
| --- | ---: | ---: | --- |
| `20260624_2003` | 33.17 | 25.72 | source fallback + Add Board chain 有效 |
| `20260624_2015` | 33.17 | 25.72 | semantic label demotion 沒退步，但短跑未證明額外收益 |

log 仍顯示同一個關鍵收益：

```text
WorkflowCycle Rebuilt 6 widget-source page(s) from structured observer history
WorkflowOpportunity bdd_commit ... -> Add Board ... score=98/98 penalty=0
WorkflowOpportunity Outcome useful kind=bdd_commit ... line=+0.284 branch=+0.447 ... mat_widgets=3
WorkflowWidgetTODO Immediate continuation ... text='Add Board'
```

### 誠實結論

這一層 semantic label demotion 在單元測試上是合理的，也保護了未來長跑中「selector 換了但語意重複」的情況。

但在這次 8 分鐘短跑裡：

- final coverage 沒有比 `2003` 更高
- 實際被執行的 Add Board candidate 顯示 `penalty=0`
- 所以不能把這輪 coverage 改善歸因於 semantic label demotion

目前可確認的有效部分仍是：

1. observer materialization
2. widget continuation
3. visible modal/form defer
4. observer-history widget-source fallback
5. Add Board chain 被成功吃到

下一個真正值得做的泛化策略仍然是：

- modal chain completion
- chain-local priority
- post-submit 後立即接續同一條 business widget chain

也就是從「找到正確 widget」前進到「把 widget 打開後的整條 modal/form workflow 做完」。
