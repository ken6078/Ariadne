# 2026-06-26 Agilefant Object Workflow 策略設計

## 背景

上一輪 `evidence-sensitive suppression` 對 Parabank 有小幅幫助，但對 Agilefant 沒有效果。

Agilefant 的結果：

- `20260626_0548_agilefant_role-value_8m_16.8-55.4`
- final coverage：`16.77 line / 55.37 branch`
- `ProductiveSuppression` 有觸發 4 次
- 但 coverage 完全沒有突破前一輪平台

因此目前判斷：

> Agilefant 的瓶頸不是找不到 productive family，也不是 cooldown 太硬，而是 action / form / object workflow 的成功判斷不夠準。

這份文件先規劃下一刀該做什麼，暫時不直接實作。

## 觀察到的 Agilefant 特性

### 1. 它有很多「看似 create，實際沒有 create object」的入口

log 中反覆出現：

```text
WorkflowOpportunity open_create -> editUser.action
WorkflowCRUD pending ...
WorkflowCRUD expired ... reason=no_created_object_observed
```

也就是 agent 覺得自己打開了一個 create workflow，但後面沒有觀察到新 business object。

這不是單純 Agilefant 問題。任何 AUT 只要有：

- create menu
- modal form
- dashboard widget
- edit page reuse create page

都可能有同樣問題。

### 2. dashboard / portfolio 有「成功訊號」，但不一定代表 object 被建立

Agilefant 經常看到：

```text
success: ['dashboard']
Post-submit success: state_changed=True
```

但這類 success 很弱：

- 它可能只是回到 dashboard
- 可能只是 URL 或 DOM 有變
- 不一定代表新增 project / iteration / story 成功

所以目前 agent 容易把「頁面跳轉成功」誤認成「workflow 成功」。

### 3. `#objectIdInput` 這類欄位會造成假 workflow

log 中有多次：

```text
field UNKNOWN: #objectIdInput
URL changed during input ... -> projectPortfolio.action
FieldDep New fields appeared after fill: {'#quickSearchInput'}
```

這像是 dashboard object selector / quick switcher，不像真正的 create form。

問題是：

- 它會造成 URL change
- 它會造成 DOM change
- 因此容易被當成 productive form action

但實際上它更接近：

```text
navigation selector / object lookup / quick search
```

不是：

```text
business object creation
```

### 4. 它會在 mutable object 周圍反覆打轉

已知熱點：

- `editUser.action`
- `editUser.action?userId=5`
- `projectPortfolio.action`
- `portlets.action?collectionId=*`
- `systemSettings.action`
- `databaseExport.action`

它們不是完全沒價值，但如果沒有新 object 或新 sub-workflow，很快就變成 edit/detail loop。

## 要抽象出的泛化問題

這不是「Agilefant 專用修補」，而是一種更通用的 web exploration 問題：

> The agent needs to distinguish navigation/form side effects from confirmed business-object progress.

換成中文：

> agent 需要分辨「畫面動了」和「業務物件真的被建立或推進了」。

這會影響很多 AUT：

- Agilefant：project / iteration / story / user edit loop
- 4gaboards：board / card / list 被建立後是否要吃 local follow-up
- Timeoff：user / absence / department edit 是否只是同一物件反覆修改
- Parabank：payee / account / loan workflow 是否真的建立前置條件
- Gadael：request / account role workflow 是否真的跨角色產生可用後續

## 建議策略：Object Workflow Sanity Check

### 核心概念

當 agent 執行一個 create/edit/workflow action 後，不要只問：

```text
有沒有 URL change？
有沒有 DOM change？
有沒有 success text？
```

而要再問：

```text
有沒有 new business object evidence？
有沒有 materialized target？
有沒有新 local follow-up？
有沒有 reusable object identity？
```

如果沒有，就不要把它當成高價值 workflow success。

## 設計分層

### Layer 1：Object-creation intent detection

先判斷目前 action 是否聲稱自己在做 create/edit workflow。

可用訊號：

- action kind 包含 `open_create`
- selector / text 包含 create/add/new/save
- form 有 submit control
- URL family 包含 edit/new/create/add
- `WorkflowCRUD pending` 已建立

這層目前已有很多基礎，可以重用：

- `WorkflowOpportunity`
- `WorkflowCRUD`
- `WorkflowChain`
- `WorkflowWidgetTODO`

### Layer 2：Object evidence verification

對 create-like workflow，要求至少一種較強證據：

- 新 URL family 出現，而且不是 login/help/settings/export 這種 noise
- list/table/card 裡出現新的 label 或 row
- materialized target 出現
- materialized widget 出現
- created object context 建立
- local follow-up 被成功排入 queue
- dependent page coverage 有新 gain

這層可以重用現有：

- `_observer_materialized_targets_after_action`
- `_observer_materialized_widgets_after_action`
- `_workflow_created_object_context_update`
- `_created_object_local_followups_from_contexts`
- `_workflow_crud_update_from_outcome`

### Layer 3：Weak-success demotion

如果 action 只有弱成功：

- URL changed
- state changed
- generic success word
- dashboard text

但沒有 object evidence，則結果應該標記成：

```text
weak_success_no_object
```

效果：

- 不立刻 blacklist
- 不立刻當 hard failure
- 但降低該 action / family 的 workflow value
- 不啟動長 chain
- 不建立 created-object context
- 不讓它一直主導 frontier

### Layer 4：Mutable object budget

對同一個 object neighborhood 給預算。

例如：

```text
editUser.action
editUser.action?userId=5
projectPortfolio.action
portlets.action?collectionId=5
```

如果它們一直產生：

- weak success
- no created object
- no materialized target
- no branch gain

則把這一整個 neighborhood 降權，而不是只降單一 URL。

這可以視為既有 `entity-chain cooling` 的延伸版：

```text
same mutable object budget
```

## 為什麼不應該影響其他 AUT？

### 1. 它只作用在 create-like / workflow-like action 後

普通 navigation 不受影響。

例如一般 read-only link：

- documents
- dashboard
- static details
- list page

不會被要求一定要 create object。

### 2. 它不否定 coverage gain

如果某 action 帶來明顯 coverage gain，即使沒有 object evidence，也不應被當成失敗。

也就是：

```text
coverage gain > object evidence requirement
```

這可以保護 Parabank / Realworld 這種有些 workflow 是 server-side branch gain，但不一定有明顯 DOM object。

### 3. 它只降低 workflow value，不直接硬封鎖

策略應該是：

- weak success -> demote / lower priority
- repeated weak success -> cooling
- strong failure -> cooldown

不是：

- 一次沒 create object 就 blacklist

這能避免傷到 Timeoff 這種 edit/save 類 workflow。

### 4. 它會對 4gaboards 有正向幫助

4gaboards 的 card/list workflow 正好需要確認：

- 新 card 是否出現
- 新 local widget 是否出現
- 是否應該優先吃新 card 的 local follow-up

Object evidence verification 可以讓 4gaboards 更穩定知道：

```text
這次是真的建立了新 card，而不是只是 modal 開關。
```

### 5. 它會對 Parabank 有正向幫助

Parabank 的問題是 prerequisite workflow。

例如：

- open account 是否真的建立 account
- bill pay 是否真的建立 payee / transaction
- request loan 是否真的提交成功

Object evidence 可以區分：

- 表單被填了
- 頁面跳了
- 錯誤訊息消失了
- 真的建立了可用前置條件

這比單純放鬆 suppression 更準。

### 6. 它會對 Timeoff 有保護效果

Timeoff 常會在：

- `/users/edit/:id`
- schedule
- absences

附近打轉。

Object workflow sanity check 可以讓 agent 知道：

- 這是在修改既有 user，不是新 object
- 如果沒有新 dependent target 或 branch gain，就不要一直深挖

這等於強化 same-entity cooling。

## 為什麼它對 Agilefant 特別需要？

Agilefant 的頁面特性讓它很容易騙過目前 agent：

1. dashboard text 很常出現，因此 success signal 太便宜
2. edit/create 共用 URL 或 menu，讓 open_create 誤判變多
3. `objectIdInput` 造成 URL change，但不是 create
4. system/settings/export 頁有大量 form-like control，但不一定是核心 workflow
5. create workflow 常需要選對 object type / parent / backlog，否則只是跳轉或空轉

因此 Agilefant 需要的是：

```text
object-aware workflow validation
```

而不是：

```text
more retries
more frontier
weaker cooldown
```

## 建議實作順序

### Step 1：標記 weak success

在 workflow outcome 裡新增分類：

```text
success_strength:
  strong_object_success
  structural_success
  weak_success_no_object
  no_effect
```

判斷依據：

- coverage gain
- materialized target/widget
- created object context
- new route family
- generic URL/state change

### Step 2：把 `#objectIdInput` 類型歸為 navigator/selectors

不要寫死 selector，而是用特徵：

- label/name/selector 含 objectId / quickSearch / search / changeToSelection
- fill 後立刻 URL change
- field 本身不是 title/name/description/date/amount 類 business value

歸類為：

```text
navigation_selector
```

對這類欄位：

- 不當作 create form 的核心欄位
- 不把它的 URL change 當 strong object success
- 可以保留 navigation value

### Step 3：CRUD pending expiry 分級

目前常看到：

```text
WorkflowCRUD expired reason=no_created_object_observed
```

可以拆成：

- `expired_no_object_but_coverage_gain`
- `expired_no_object_but_materialized_widget`
- `expired_no_object_weak_success_only`
- `expired_no_object_no_effect`

這樣後續 cooling 不會太粗。

### Step 4：Mutable object budget

對同一 object neighborhood 累積：

- weak success count
- no object count
- low yield count
- branch gain
- local follow-up count

如果超過 budget，則：

- 降低 edit/detail family
- 優先回到 list/create parent
- 或從 structured observer 找 sibling family

### Step 5：多 AUT 驗證

建議實驗 AUT：

1. Agilefant：主目標
2. 4gaboards：確認 create-object chain 沒被破壞
3. Timeoff：確認 edit/detail cooling 更穩
4. Parabank：確認 prerequisite workflow 不被誤殺

先跑 8-12 分鐘 smoke，再跑較長實驗。

## 預期指標

### Agilefant

希望看到：

- `editUser` revisit 下降
- `databaseExport` revisit 下降
- weak success 被標記
- `WorkflowCRUD expired weak_success_only` 增加
- coverage 高於 `16.77 / 55.37`

### 其他 AUT

不應看到：

- 4gaboards card creation follow-up 消失
- Timeoff 掉到明顯低於近期短跑
- Parabank create/prerequisite workflow 被提早放棄

希望看到：

- repeated edit/detail loop 減少
- created-object local follow-up 更準
- false workflow success 減少

## 風險

### 1. 太保守，錯殺真 workflow

有些 AUT 的 workflow 成功不一定有 DOM object，例如 backend-only transaction。

緩解：

- coverage gain 可以覆蓋 object evidence requirement
- 不直接 blacklist，只降低 workflow value

### 2. 太依賴 DOM diff

如果 DOM diff 很 noisy，可能誤判 object evidence。

緩解：

- object evidence 要結合 URL family、materialized target、widget、coverage、created context
- 不用單一訊號決策

### 3. 把 navigation selector 誤判太多

像 select/dropdown 有時是 business form，有時是 navigator。

緩解：

- 只在 fill 後立刻 URL change 且 field text 符合 search/switch/object selector 特徵時標記
- 保留 navigation value，不當作 failure

## 結論

我建議下一刀不要再調 suppression。

目前更合理的方向是：

```text
Object Workflow Sanity Check
```

也就是把「畫面動了」和「業務物件真的推進了」分開。

這對 Agilefant 是必要的，因為它目前的失敗不是找不到路，而是被假 workflow success 牽著走。

它也不應傷到其他 AUT，因為：

- 只作用於 create/edit/workflow action
- coverage gain 仍然優先
- 不直接封鎖，只調整 workflow value
- 能反過來強化 4gaboards / Parabank / Timeoff 的 object-aware workflow 判斷

## 是否值得做

我認為值得做，但要小步做。

第一階段只做：

1. `success_strength` 分類
2. `navigation_selector` 標記
3. `WorkflowCRUD expired` 分級
4. diagnostics + smoke test

先不要直接大改 ranking。

等確認 Agilefant 的 weak success 診斷準確後，再把它接到 mutable object budget / cooling。
