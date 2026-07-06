# 2026-07-02 parabank / agilefant：規則式有效值填寫（打破 form-validation 天花板）

## 背景

轉向 parabank 和 agilefant。這兩個跟 Gadael 完全不同——**沒有記憶體問題**，都跑滿 60 分鐘（SIGTERM timeout）、breadth 也夠：

| AUT | runtime | steps | unique URLs | line cov | branch cov |
|---|---|---|---|---|---|
| parabank | 60 min | 882 | 133 | **24.5%** (997/4071) | 61.6% |
| agilefant | 60 min | 835 | 41 | **32.5%** (3812/11738) | 63.9% |

## 根因：交易/CRUD 表單被 server 驗證擋掉

parabank **有** 登入、也**有**走到 transfer.htm / billpay.htm / activity.htm / requestloan.htm / overview.htm——頁面都到得了。但 line coverage 只有 24.5%，因為**表單送出被伺服器驗證擋在業務邏輯之前**：

- **88×** `account_not_found`（填了不存在的帳號 ID）
- **74×** `"A minimum of $100.00 must be deposited"`（金額太小）
- **70×** `"is required" / "cannot be empty"`（必填下拉留空）
- transfer.htm 實測填成 `{NUMBER:1, USERNAME:13566}` → `"cannot be empty"`（from/to 帳號下拉沒選、金額沒填對）

agilefant 同一類：`form_test_cases` 38 筆裡 **22 筆 unverified_success**（送出了但物件沒真的建立）＋ validation error。

所以交易 POST handler / 物件持久化（未覆蓋程式碼的大宗）根本沒執行。**這是有效值填寫問題，不是 memory、不是 breadth、不是 discovery。**

## 定位到的兩個填值 bug（`strategies/form_ops.py`）

1. **number 欄位一律填 `"1"`**（`_fill_form_fields` 的 type_fallback / unknown_fallback）→ 金額類欄位一定低於最低金額。
2. **select 欄位取 `ff.options[0]`** → 第一個 option 常是空的 placeholder（`""` / `-- Select --`）→ 必填下拉留空。`_pick_meaningful_select_value` 本來能跳 placeholder，但**只有在 value 已非空時才被呼叫**，所以空 placeholder 直接漏過去。

## 修正（規則式、泛用、不花 LLM）

`strategies/form_ops.py`：

- 新增 `_rule_based_number_value(ff)`：欄位語意（name/label/placeholder/semantic_role）像金額（amount/deposit/balance/price/payment/transfer/fund…）→ 預設 `"100"`；否則維持 `"1"`（純數量欄位不受影響）。
- 新增 `_rule_based_select_value(ff)`：一律走 `_pick_meaningful_select_value(ff, "")`，**保證挑一個真實存在、非 placeholder 的 option**。
- 擴大 `_pick_meaningful_select_value` 的 placeholder 判定：多涵蓋 `""`、`--`、`none`、`n/a`、`any`、`0`、`-- …` 等。
- 4 個填值點（select/number × known/unknown 兩分支）全部改用上述 helper。

副帶好處：parabank transfer 的 from/to 帳號下拉，option 本身就是**真實帳號 ID**，改成挑真實 option 後也順帶緩解部分 `account_not_found`。

## 驗證

- `test_flexible_form_fill.py` 新增 2 測（number 金額語意→100、select 跳空/placeholder→真實 option），共 6 passed。
- 既有表單回歸：`test_flexible_form_fill.py` + `test_form_ops_page_wide_validation.py` + `test_realworld_hidden_form_guard.py` = 16 passed，無回歸。

## 下一輪手跑要看

`bash run_ablation.sh parabank <profile>`（以及 agilefant），跑完看：
- `form_test_cases.json` 的 success 比例是否上升、`account_not_found` / `is required` / `min $100` 錯誤是否大減；
- transfer / billpay / requestloan / openaccount 的 POST 是否真的成功（line coverage 是否從 24.5% 往上）；
- agilefant 的 `unverified_success` 是否轉成真正 success。

## 追加（parabank 更大的槓桿）：`;jsessionid=` 造成 session 崩潰迴圈

深入 parabank run 後發現一個比表單填值更大的問題：

- 一輪 882 步裡出現 **89× "Session expired" = 89× re-authenticating = 89× "Switching account" = 88× ERROR_PAGE/account_not_found**（計數完全一致 → 同一根事件），另有 **267 次 Re-Auth**。
- 換句話說，**近三分之一的步數耗在「session 掉 → 錯誤頁 → 重新登入 → 導覽回去」的迴圈**，而不是跑交易。`account_not_found` 其實是 session 掉了之後 parabank 丟的錯誤頁，是症狀不是原因。

根因：**parabank（JSP/Servlet）用 `;jsessionid=XXX` URL rewriting**。log 裡看到 `index.htm;jsessionid=EEA39407...`、`;jsessionid=A90201CB...`... 整張 graph 出現 **96 個不同 jsessionid**。agent 把每個 jsessionid URL 當成不同頁面存進 graph/frontier，之後**導覽到帶著過期 jsessionid 的舊 URL → 落在未認證 session → 看到登入表單 → "Session expired" → 重登**。index.htm 被重訪 150 次就是這樣來的。

### 修正（`core/classifiers.py::normalize_url`，泛用）

- 新增 `_SESSION_MATRIX_RE`，從 path 移除 matrix-parameter session token：`;jsessionid=`、`;sessionid=`、`;phpsessid=`、`;aspsessionid…=`、`;cfid=`、`;cftoken=`。
- 同時把這些 token 加進 `_NOISE_QUERY_PARAMS`（處理它們以 query param 形式出現的情況）。刻意**不**收 `sid`（太泛、可能是真的路由參數）。
- 結果：同一頁不論帶哪個 session id 都 collapse 成單一 node；agent 不會再導覽到 stale-session URL。

這對任何 Servlet/JSP 系 AUT 都通用（`;jsessionid` 是 Java 標準）。

驗證：`test_p39_fixes.py` 新增 `TestSessionTokenURLNormalization`（5 測），與既有 URL/表單測試合計 43 passed，無回歸。

### 預期

parabank 下一輪應該：session 不再頻繁崩潰、re-auth 迴圈大減、原本浪費在重登的 ~1/3 步數釋放給真正的交易；graph 的 unique URL 從「133（含大量 jsessionid 重複）」變成真實頁數。搭配前面的有效值填寫，line coverage 有機會從 24.5% 明顯往上。

## 驗證結果（2026-07-02 parabank run，jsessionid 修正後）

`20260702_1211`（跑滿 60 分、1086 步）對照修正前 `0443`：

| 指標 | 修正前 | 修正後 |
|---|---|---|
| Session expired | 89 | **15**（−83%）|
| Re-Auth | 267 | **45**（−83%）|
| account_not_found | 88 | **21**（−76%）|
| distinct jsessionid | 96 | **15**（−84%）|
| unique URLs | 133（灌水）| **29**（真實頁數）|
| line coverage | 24.49% | 25.5%（另一輪 26.5%）|

→ **jsessionid session-collapse 迴圈確實止血了**（re-auth 浪費大減、URL 去重）。但 **line coverage 只微升 ~1–2%**。

原因（誠實記錄）：釋放出來的步數沒轉成覆蓋，因為**驗證錯誤反而變多**（is required 70→248、min $100 74→197）。查 fill source 發現 **1249 個填值來自 `source=strategy`**，只有 181 來自我的 select_option、8 vault——也就是我上一刀的有效值邏輯放在**最後的 fallback 分支**，而 strategy 幾乎每次都先給值，所以**我的修正根本沒被執行到**。amount 欄位是 strategy 填的、低於 $100。

### 修正 v2：把約束檢查改成 source-agnostic（`strategies/form_ops.py`）

原本只有 select 有一段「不論 source 都 coerce」的邏輯，但條件是 `if value and ...`（空值跳過），也沒有數值約束。改成：

- **select**：只要有 options，一律走 `_pick_meaningful_select_value`（含空值 → 挑真實 option），不再讓空的必填下拉漏過。
- **number**：一律套 `_rule_based_number_value` 當下限——金額語意欄位 floor=100、其他 floor=1；值為空或小於 floor 才覆蓋。valid amount（如 500）不動、純數量（3）不動。

這樣不管值來自 strategy / injector / LLM / fallback，最終送出前都會滿足「必填下拉非空、金額達最低」。

驗證：新增 2 個 integration test（LLM 給 amount="5" → 被 floor 成 100；valid 500 與 quantity 3 不動），`test_flexible_form_fill.py` 共 8 passed；表單回歸 18 passed。

### 下一輪預期

is required / min $100 錯誤應該大減，transfer/billpay/openaccount 的 POST 真正成功，line coverage 才會從 25–26% 往上。

## 趨勢診斷（`20260702_1410`）：仍卡太久 → 修 no-gain cooldown

看 coverage_history：早期衝很快（step 1→126：6.5%→19%），之後**長時間平台**：
step 293→373 卡 22.18%（~80 步）、step 389→514 卡 24.02→24.12%（~125 步）。

原因（source-agnostic 表單修正已生效：98 次 DynNumber/DynSelect coercion）但平台期 agent 一直重打飽和 workflow：`open_new_account` **71 次**、`loan_ul_li` 24、`update_contact_info` 16。因為 **workflow no-gain cooldown 是平坦 40 步**——飽和動作每 40 步就被放回來一次。

### 修正：escalating / saturating no-gain cooldown（`main.py`）

- `_workflow_opportunity_set_cooldown` 改為**依 `repeat_no_gain` 遞增**：span = base × repeat，重複達門檻（預設 4）後**飽和到 base × max_mult（預設 8）**。以 base=40 為例：40 → 80 → 120 → 320（飽和）→ 320…，880 步內只會被重試 ~5 次（原本 ~22 次）。
- `_workflow_opportunity_cooldown_reason` **不再刪除過期 entry**，讓 `repeat_no_gain` streak 跨過期保留、持續累加。
- 新增 `_workflow_opportunity_reset_cooldown`，在 outcome useful 時清掉該 key 的 streak（重新開始賺分的 workflow 不會被永久壓住）。
- 兩個旋鈕 env 可調：`WORKFLOW_OPPORTUNITY_COOLDOWN_MAX_MULTIPLIER`(8)、`..._SATURATE_REPEATS`(4)。泛用、對所有 AUT 生效（也治 Gadael 的 user 循環、agilefant 的 administrator/create 重打）。

驗證：新增 `test_workflow_opportunity_cooldown_escalates_and_saturates`（遞增→飽和→仍阻擋→useful 重置），相關套件 52 passed，無回歸。

> 注意：`20260702_1410` 那輪**沒有**這刀（cooldown 修正是該 run 之後才加的），需要新跑一輪才會生效。

## Phase 1：confirm/verify 鏡射 + 類資料庫欄位值 store（`strategies/form_ops.py`）

使用者需求：(1) confirm/verify 欄位鏡射；(2) 類資料庫的靜態欄位值儲存，遇到相似欄位時重用。（Phase 2「送出失敗時用 LLM 分類該填 store 哪個值/是否新建」先延後，等 Phase 1 成功再做。）

實作（單輪 in-run store + 落盤 log；key = 語意 + 正規化名稱概念）：

- `_field_concept(ff, strip_confirm=)`：從 name/label/placeholder/selector 抽出概念 token（去除 generic 停用詞、排序），confirm 版會把 confirm/verify/repeat… token 拿掉。→ `verifyAccount`(strip) == `account`、`confirmPassword`(strip) == `password`。
- `_is_confirm_field(ff)`：偵測 confirm/verify/repeat/re-enter/again。
- **confirm 鏡射**（Priority -1，最高）：confirm 欄位直接取「同 form 已填的 base 概念值」，沒有再退回 store。→ billpay 的 Verify Account == Account、register 的 Confirm Password == Password，通過 server 的 match 檢查。
- **欄位值 store**（`ctx._field_value_store`，concept → {value, source, semantic_role}）：每個欄位定值後記錄（依 source 信心排名保留最佳）；當新欄位值為空/低信心且 store 有更高信心值時重用（cross-form/page 一致性，也是 Phase 2 的基礎）。
- 落盤 `logs/field_value_store.json`（隨 `_persist_workflow_todos` 一起寫，能撐過 SIGTERM）。

信心排名：vault / confirm_mirror / select_option = 高；strategy / llm = 中；各 fallback / number_floor / synthetic = 低。

驗證：
- 新增測試：confirm 鏡射（account/verifyAccount、password/confirmPassword）、store 記錄、amount floor、valid 值不動 → `test_flexible_form_fill.py` 11 passed；相關套件合計 65 passed，無回歸。
- 小型端到端：真正的 `_build_context()` 建出的 ctx 有 `_field_value_store`；`_persist_field_value_store` 正確落盤 `field_value_store.json`。全在消融按鈕執行路徑內生效。

## 15:53 run 的 livelock 與 anti-starvation 修正（`strategies/exploration.py`）

第一個帶齊全部修正的 parabank run（`1553`）先進步到 **25.77%**（>baseline 24.5%，jsessionid=0/Session expired=0，DynNumber/DynSelect 112、escalating cooldown 84），但 **step ~461 後 livelock**：

- `_filter_idle_elements` 把每個 idle 導覽目標都因「低於 idle score floor」而 `continue` 跳過（log 出現 **20,318 行** `Skipping low-score idle`），最後 filtered 清單為空 → agent 在 index.htm 空轉到 timeout，coverage 凍在 25.77%。
- 成因：escalating cooldown（正確地壓住飽和 workflow）+ 既有 no-gain penalty 把**所有** route 分數都壓成負的（transfer -3.4、billpay -5.99…），而 idle scorer 沒有 fallback → starvation。`confirm_mirror` 這輪 0 次 = 根本沒再回到 billpay/register，新修正沒機會發揮。

修正：`_filter_idle_elements` 加 **anti-starvation fallback**——當所有目標都低於 floor 時，不再全部跳過，而是**重新納入分數最不差的一個**，讓 agent 繼續動、並有機會重試 billpay/transfer（新的 confirm 鏡射/有效值會讓它們這次過）。env `IDLE_ANTI_STARVATION`（預設開）。

驗證：新增 `test_idle_filter_anti_starvation_readmits_least_bad_when_all_below_floor`（全低於 floor → 重新納入最不差的一個；env 關閉 → 回到舊行為 0 個）。A/B stash 確認既有那個 WIP-broken 的 `test_idle_filter_skips_low_score...` 與本次改動無關。

> 建議：`1553` run 不會自己恢復（會空轉到 timeout），直接 kill 重跑，才會拿到「全套修正 + 不 livelock」的乾淨數字。

## Phase 1.5 + Phase 2：填值的「規則→LLM」兩層 escalation（對齊既有架構）

使用者確認架構：LLM 用於**任務導向依賴鏈規劃**（`_live_task_planner_backend`）＋**條件式救援**（logic-sensing template→`_bdd_llm_escalation`、supervisor escalation）。填值原本是唯一沒有「規則→LLM 條件救援」兩層的子系統。本次補齊：

### Phase 1.5（規則層，永遠開、無需 backend）— coverage-guided 輸入 fuzzing / 邊界值

- `_number_equivalence_classes(ff)`：金額類欄位給有序等價類 `[valid(100), excessive(1000000), tiny(1)]`。
- 每個 form 用 `_form_fill_attempts[form_sig]` 計數；**attempt 0 用 valid（先打 happy path＝大 coverage）**，re-attempt 時輪替到其他等價類去撞不同 validation branch（那 20 個「同頁新覆蓋」案例的來源）。
- 定位：這是 input fuzzing / boundary-value 的規則式版本，不是 mutation testing（改的是輸入不是程式碼）。

### Phase 2（LLM 救援層，flag-gated、對齊 `_bdd_llm_escalation` 模式）

- 觸發條件：`enable_llm_value_escalation` 開 + LLM backend 實際可用 + **（頁面有 error_signals 或等價類輪替已用盡 attempt≥2）**。
- 動作：呼叫既有 `generate_form_values(..., force=True)`，並把 **field-value store 的 known-good 值**與**實際 submit 錯誤訊息**塞進 `error_constraints` → 讓 LLM「分類該用 store 哪個值 / 或生一個新值」。
- `force=True` 讓它在 `LLM_FILL=OFF` 時也能救援（對齊 planning/logic-sensing 只看 backend 在不在、不看 LLM_FILL 的設計）；新增 `LLMFormService.backend_available`。
- 預設 **OFF**（`ENABLE_LLM_VALUE_ESCALATION=0`）＝ 乾淨的 LLM ablation arm；無 backend 時自動 no-op。

層級：**LLM escalation（Phase 2）> 等價類輪替（Phase 1.5）> 基礎 valid 值**。

### 驗證

- 新增測試：等價類輪替（attempt0=100→attempt1=1000000）、Phase 2 在 `LLM_FILL=OFF`+error 時 force 觸發且帶入 store/error 到 constraints、flag 關/無 backend 時不觸發 → `test_flexible_form_fill.py` 14 passed；相關套件 23 passed，無回歸。
- 真正的 `_build_context()`：`enable_llm_value_escalation` 預設 False、env=1→True、`_field_value_store`/`_form_fill_attempts` 皆在、`backend_available` property 存在 → 全在消融路徑內。

### 現況與如何啟用

- **Phase 1.5 現在就生效**（online-attention 無 backend 也會做等價類輪替）。
- **Phase 2 已預設開給 online-attention**（`run_ablation.sh` 的 online-attention 分支 `ENABLE_LLM_VALUE_ESCALATION=${...:-1}`），因為它本來就是「規則式 + 條件式 LLM 救援」的 profile。該分支已有 `LLM_PLANNING=1`，所以**只要有 API key，backend 就會初始化 → `backend_available=True` → Phase 2 會在 submit 失敗時觸發**；沒 key 時 backend 不在 → 自動 no-op，Phase 1.5 規則輪替照常。直接跑 `run_ablation.sh` 與 GUI 消融按鈕（會呼叫它）都吃得到這個預設。

## 跨表單真實 ID 重用（已實作，`strategies/form_ops.py`）— 打 `account_not_found`

上面 `20260702_1811`（28.0%）誠實診斷：曲線幾乎全在前 15 分鐘賺完，之後平台；`account_not_found`=78、`min $100`=217、`is required`=214 全都回到高點。挖 log 發現 `min $100` 錯誤其實掛在 `#fromAccountId`（"choose an existing account"）——**parabank open-account 沒有 `type="number"` 金額框**（$100 自動轉），所以先前的 number-floor / 等價類（DynNumber/EqRotate=0 次）在 parabank 根本沒觸發。真正瓶頸是**表單要一個「真實存在」的帳號 ID，而 agent 給的是合成假值**。

「類資料庫」`_field_value_store` 的 gap：(1) 第 933 行 `ff.field_type != "select"` **把 select 排除**，所以 `fromAccountId` select option 裡的**真實帳號 ID 從沒被記下來**給後面的 text 欄位；(2) 用精確 concept 字串比對，沒有「語意資源角色」橋接 select↔text。

### 實作：real resource-ID pool（規則式、泛用、無 LLM、無 per-AUT hardcode）

- `_identity_role_key(ff)`：把 identity-reference 欄位（semantic_role ACCOUNT/USERNAME/EMAIL，或 selector/name/label 含 account/employee/owner/payee… marker）分桶成穩定的資源角色鍵。select 與 text **同桶**（parabank `fromAccountId` select ↔ billpay `payeeAccount` text 都 → `ACCOUNT`）。
- `_is_real_resource_id`：非合成（排除 test/空/1/0…）且像 id（含數字 / email / 長度≥4）。
- **採集**：填值後，若 source 屬 `_TRUSTED_REAL_SOURCES`（vault/llm/select_option/confirm_mirror/resource_reuse）且值為真實 id → `_resource_pool_add(ctx, role_key, value)`（依角色分桶、最近優先、去重、每桶上限 8）。這是 select 值唯一的採集路徑（concept store 排除 select）。
- **重用**：填 identity-reference **text/search/tel** 欄位時，若當前值來自「非可信真實來源」或是合成佔位 → 用 pool 裡的真實 id 覆蓋（`source=resource_reuse`）；**不覆蓋** vault/llm/select_option/confirm_mirror（可信真實值）。
- 落盤 `logs/resource_id_pool.json`（隨 field_value_store 一起寫）。ctx 新增 `_resource_id_pool`。
- **預設開**，kill switch `RESOURCE_ID_REUSE=0`（與 rule-based 的 DynSelect/number-floor 一致；非 planner 那個 `ENABLE_RESOURCE_DEPENDENCY_CHAINS`，那個是 TODO 依賴鏈規劃、與填值無關）。

### 驗證

- `test_flexible_form_fill.py` 新增 6 測（role-key 分桶、is_real 判定、pool 去重/最近序、select→text 跨表單重用、kill switch、不覆蓋可信 llm 值）→ 20 passed。
- 回歸：`test_form_ops_page_wide_validation.py`+`test_p40_p41_p42.py`=52 passed；`test_realworld_hidden_form_guard.py`+`test_p39_fixes.py`+`test_flexible_form_fill.py`=65 passed，無回歸。

### 下一輪手跑要看

`bash run_ablation.sh parabank online-attention` 跑完看：`account_not_found` 是否大減、`logs/resource_id_pool.json` 有沒有採到真實帳號 ID、billpay/transfer 的 to/from account POST 是否真的成功、line coverage 是否從 28% 往上。

### 首輪驗證（`20260702_2139`，29 分被砍）→ 反而掉到 25.4%：pool 污染 regression

第一輪帶 resource-reuse 的 parabank run **不升反降**（25.4% vs 28.0 baseline）。查 `resource_id_pool.json` 發現 pool 被污染：`CUSTOMER` 桶裝了 `Springfield`、`123 Elm St`、`John`（地址/城市/名字）；log 出現 9 次 `ResourceReuse` 把註冊表單填爛：

```
#customer.firstName:   reuse real CUSTOMER id 'agiuoo'      -> '0971576702'
#customer.address.city: reuse real CUSTOMER id 'ag2s2a4hj4uj5' -> '0971576702'
#customer.username:    reuse real USERNAME id 'ag4res7r'    -> '13677'
```

**根因**（我這刀的 bug）：`"customer"` / `"user"` 是**物件命名空間前綴**，不是「參照既有資源」的外鍵標記。舊 `_identity_role_key` 在**整個字串**找 marker，於是 `customer.firstName`/`customer.address.city`/`customer.username` 全被當成 CUSTOMER/USERNAME 參照 → 互相覆蓋成同一個電話/帳號；`_is_real_resource_id` 用 `len>=4` 太鬆，讓自由文字（Springfield/John）進了 pool。等於把註冊/開戶表單填爛。

**修正**：
- `_identity_role_key` 改成**只認末端 token**（last path segment）：`fromAccountId`→`account`✓、`payee.account`→`account`✓、`task.assignee`→`assignee`✓；但 `customer.firstName`→`firstName`✗、`customer.username`→`username`✗ → 回傳 None，物件屬性永不進 pool / 永不被重用。移除 customer/user/member/client/employee 這些**命名空間**詞，只留真正的外鍵 terminal（account/acct/payee/owner/assignee/recipient）。
- `_is_real_resource_id` 收緊：非合成 + **含數字 + 無空白** + len≥3（接受 `13455`/`ACC-1023`，擋掉 `Springfield`/`John`/`123 Elm St`/`agiuoo`）。
- 測試：新增 3 個 regression 測（customer.* 全 None、free-text 不被當 id、有 pool 也不碰 firstName）→ `test_flexible_form_fill.py` 23 passed；回歸 45+2 passed。

> `2139` run 的數字作廢（帶 bug）。需重跑一輪乾淨的才算數。

### Phase 2 缺口：LLM 救援看不到 real-ID pool（已補）

`2139` run 裡 `LLMValueEscalation` 觸發 **74 次**（回路是活的：submit 失敗 → 把錯誤訊息＋類資料庫 known-good 值餵給 LLM → 回修正值 → 以 `source=llm` 填入 → 回寫 `_value_store`）。但 `account_not_found` 沒降，因為**餵給 LLM 的類資料庫只有 concept-store（多為合成假值），沒有把新採集的 real resource-ID pool（真實帳號 id）傳進去** → LLM 被告知「account not found」卻手上沒有真實 id 可選，只能再猜一個。

修正（`strategies/form_ops.py` escalation constraint 區）：把 `ctx._resource_id_pool` 的真實 id 也塞進 constraints——`"Real existing ACCOUNT ids you may reuse (pick one that exists; do NOT invent): 13455, 13456"`。閉環：LLM 挑真實 id → 同時回寫 `_value_store` 與 resource pool → 下一張表單規則式重用、不再花 LLM。新增測試 `test_llm_escalation_supplies_real_resource_pool_ids`，共 24 passed。

## 28% 之上的天花板：`min $100` storm = SubmitBlock 對 `<select>` 的假 TOO_SHORT 迴圈（已修）

`2229` run（28.49% @30m，目前最佳、pool 乾淨、account_not_found 78→12）驗證了前面三刀。之後查殘餘 storm：`minimum of $100`=199、`is required`=189。定位：

- **`min $100` 全打在 openaccount 的 `#type`（帳號類型下拉）+ `#fromAccountId`（來源帳號下拉），標成 `type=TOO_SHORT`**。42 次 `Blocking submit` **全部**由這兩個 select 造成。
- 根因：parabank 那句業務訊息「A minimum of $100.00 must be deposited… **choose an existing account to transfer funds into**」含 `"minimum"` → [input_strategy.py:143](../../core/input_strategy.py) `classify_failure` 判成 TOO_SHORT → 透過 fill-diff / scoped-diff 的 `on_input_error` **綁到 `#type` 這個下拉**。下拉不可能「變長」→ 約束永遠無法滿足 → SubmitBlock 每次都擋 → openaccount 永遠送不出去（POST handler 一行沒跑）。

### 修正（`strategies/form_ops.py`，泛用）

1. **不把 live-validation error 綁到 `<select>` 欄位**（兩條綁定路徑：全域 fill-diff loop、per-field scoped-diff loop 都加 `p_item.get("type")=="select"` 守衛）。select 從 server 給的 options 選值，沒有 length/format 失敗模式，靠近它的錯誤必是別的欄位的業務規則。
2. **`_is_page_wide_validation_message` 加跨欄位依賴片語**：`choose an existing` / `select an existing` / `transfer funds into` → 這類「要求另一個資源」的訊息不綁任何欄位。刻意**不**收裸的 `minimum`/`deposited`（真的金額下限欄位仍應綁 field-level）。
3. 全域 fill-diff 路徑也加 page-wide 判定（原本只有 scoped-diff 有）。

驗證：`test_form_ops_page_wide_validation.py` 新增跨欄位依賴測（含 parabank 原句、`select an existing`；`Amount must be at least $100` 仍 field-level）3 passed；`test_flexible_form_fill.py`+realworld+p39+p40_42 = 119 passed，無回歸。

### 預期

openaccount 不再被假 TOO_SHORT 擋 → 真的送出（fromAccountId 已由 DynSelect 選到真實帳號）→ openaccount POST handler 執行 → 42 次浪費的 block 步數釋放。`min $100` storm 應大減。line coverage 有機會從 28.5% 往上。

> `is required`（#name/#phone/payee.* 各僅 1 次）是次要、且與此不同源（疑似部分欄位提交時為空），暫不盲修，留待下輪觀察。

### 更深一層：`TOO_SHORT` 分類本身不泛化（已修，`core/input_strategy.py`）

前一刀（select/page-wide 守衛）只擋住 parabank 症狀，沒治根。根在 `classify_failure`：`minimum` / `at least` 是**語意重載**的，同時命中三種「小」，但只看錯誤文字、不看欄位型別，且 TOO_SHORT 唯一的 remediation 是 `_gen_medium_string`（變長字串）：

| 訊息 | 真意 | 舊分類→remediation |
|---|---|---|
| "at least 8 **characters**" | 字串太短 | TOO_SHORT→變長字串 ✅ |
| "**minimum** of **$100**" | 數值太小 | TOO_SHORT→變長字串 ❌ 要更大**數字** |
| "select **at least** one" | 選太少 | TOO_SHORT→變長字串 ❌ |

修正（泛用、backward-compatible）：
- 新增 `FailureType.TOO_SMALL`（數值量級太小），與 `TOO_SHORT`（字串長度）分開。
- `classify_failure(error_text, html_type="")` 加欄位型別參數，用「長度線索」(`character/length/min length`) vs「數值線索」(`$/amount/deposit/at least \d/html_type==number`) 消歧義：長度→TOO_SHORT、數值→TOO_SMALL、**兩者皆無的裸 minimum/at least→GENERIC**（不再瞎猜「變長字串」）。數值 maximum 也不再誤判成 TOO_LONG。
- remediation：`TOO_SMALL`→給更大的數字（`"1000"`），不是變長字串。
- `record_failure` / `on_input_error` 加 optional `html_type`；form_ops 兩個綁定點傳入欄位型別。
- 測試：新增 `test_failure_classification.py`（length→TOO_SHORT、currency/number→TOO_SMALL、裸 at-least→GENERIC、numeric max→GENERIC、其餘型別不變）；順修一個既有 stale test（`test_p38` 的 `_NOISE_QUERY_PARAMS` 精確集合沒同步 jsessionid 那刀）。全套 185 passed。

## agilefant 平台期 → 通用 domain-id 採集（規則採集 + LLM 配對，`strategies/form_ops.py`）

agilefant `0026` run 卡在 **32.3% line / 63.6% branch**（step 172/13min 到頂後 15 分零成長）。診斷：**`frontier=0`（探索前緣耗盡）**＋飽和 workflow 重打（Administrator 1077、Create 644）；**非**表單 storm（無 is required / submit block）。真正天花板是**物件生命週期卡在「真實物件 ID」**——`#objectIdInput` 被 `source=strategy`（合成值）填，8 個 created object 的 id 是內部追蹤碼（`cobj-*`）不是真實 domain id，所以 edit/view/transition 那些引用既有物件的程式碼到不了。

使用者關鍵洞見：**這個泛化沒有 LLM 無法做**——`objectIdInput` 這種泛欄位名不告訴你它要 storyId 還是 projectId，「哪個真實 id 配哪個參照欄位」是語意判斷；硬列 `story/epic/iteration…` marker 表會重演 `customer.*` 污染。

界線畫在「**採集 vs 配對**」：

| 步驟 | 誰做 | 為何泛化 |
|---|---|---|
| **採集**真實 id | **規則**（本次做）：`<noun>Id[:=]<val>` / `/noun/<id>`，"Id" 後綴是跨 app 的識別碼慣例，不是 domain marker | 不需知道消費端，純 regex |
| **配對** id→欄位 | **LLM**（沿用既有 Phase 2 escalation） | 需頁面語境，規則做不了 |

實作（規則採集半）：
- `_harvest_real_ids_from_page(ctx, url, html)`：從 **page URL + 導覽連結（href/action/src/query string）** 掃 `<noun>Id=<val>`，依 noun 入池（storyId=42 → pool["STORY"]）。刻意**只掃導覽語境**（不掃整頁 CSS/JS，避免 `…id:` 噪音）。
- `_looks_like_id_value`：接受小整數 id（story 42，`_is_real_resource_id` 的 len≥3 對 domain id 太嚴）；`_resource_pool_add(..., validate=False)` 讓 harvester 用自己的驗證。
- stoplist 濾掉 session/UI/framework noun（session/jsession/csrf/tab/row/grid/div/widget…）。
- 呼叫點：fill 開始（當前頁）＋ post-fill 導覽後（create 成功常 redirect 到 `?storyId=42`，抓新物件真實 id）。
- **配對零改動**：Phase 2 escalation 早已把整個 `_resource_id_pool` 餵給 LLM（"Real existing STORY ids: 42…"），typed bucket 自動被吃。rule-based text 重用（`_identity_role_key`）只認 account/payee/owner/assignee，不會誤用 STORY/PROJECT bucket（配對仍純 LLM）。

驗證：新增 4 測（URL+href 採集分型別、session token 不採、小 id 驗證、end-to-end：harvest storyId → 進 pool → Phase 2 constraint 帶 "STORY…42" 給 LLM）。`test_flexible_form_fill.py` 28 passed；全套 189 passed，無回歸。

### 現況與如何啟用
- 採集：`RESOURCE_ID_REUSE`（預設開）即生效，`logs/resource_id_pool.json` 會多出 STORY/PROJECT 等 bucket、log 有 `ResourceHarvest`。
- 配對：需 `ENABLE_LLM_VALUE_ESCALATION=1` + backend（online-attention 分支預設開）。無 backend 時只採集不配對（乾淨 ablation）。

## agilefant self-logout 迴圈：query-param logout 導覽守衛（已修，泛用）

agilefant `0152` run（帶前面所有改動）跑到 **31.99%** 後 livelock：`login.jsp` 被重訪 115 次、`Re-Auth via vault:admin` 一直重跑、coverage 從 step 435 起 14 分鐘零成長。**非** hang（process 活著 15% CPU）。

根因：agent 把 agilefant 的登出連結 **`login.jsp?logout=1` 當可探索目標**去導覽 → 自我登出 → error page（account_not_found）→ 復原回 login → 重登 → 又去點 → 迴圈。**這不是本次改動造成**：`#username` 一直 `source=vault`、`ResourceReuse=0`、harvester 唯讀；對照組 `0026`（無本次改動）這迴圈**更嚴重**（login 訪 319 次、account_not_found 103 vs 我 115/38）。是 agilefant 既有問題，且「別的 AUT 也會」（任何有登出連結的 authed AUT）。

現有 logout 過濾的 gap：`_SKIP_ELEMENT_PATTERNS`（含 "logout"）在 **idle filter 是比對元素 text/selector、不是目標 URL**；agilefant 登出連結文字是「Log out」（空格、不含 "logout" 子字串），目標 `?logout=1` 從沒被檢查。`main.py` 的 `_UNVISITED_FAMILY_DENY_RE` 也只認 `/logout/` **路徑段**，不認 query param。

修正（泛用）：
- `core/classifiers.py` 新增 `is_logout_url(url)` + `_LOGOUT_URL_RE`：認**路徑段 / query param / 框架端點**（`/logout`、`?logout=1`、`?action=logout`、`j_spring_security_logout`、`log-off`…），但**不**誤判 `login`（`/catalogout`、`/blog/out-there` 也不誤傷）。
- `strategies/exploration.py`：idle-element filter（`_filter_idle_elements`）加 `is_logout_url(sn.url)` 守衛（迴圈確認來源）；link filter 對 resolved `full_url` 也加一道（"Log out" 空格文字 + `?logout=` href 的漏網）。
- 測試：`test_logout_url_guard.py`（query-param / path / framework 命中；login 及近似字串不誤傷）。全套 144 passed，無回歸。

預期：agent 不再自我登出 → agilefant 那些浪費在 re-auth 的步數釋放給探索，line coverage 有機會突破 ~32%。

## form-context submit：認 JS/onclick commit 按鈕（`strategies/form_ops.py`）

`1623` run 到 **30.02% / 64.71%**（歷來最佳，前面所有刀生效：min$100 217→0、Blocking submit 42→2、account_not_found 78→6、無 session/logout 迴圈）。

**誠實校準**：一開始把 `submit=False:41` 讀成「送出全失敗」是錯的——那是 `_page_has_submit_intent`（頁面有無送出意圖），**不是送出成敗**。實際上 submit 有在發生：`click form-context SUBMIT`=42、`click SUBMIT`=77。

但 **`no visible submit button inside` 70 次是真缺陷**：`_submit_form` 的 **form-context 路徑（P40-Auto，精準鎖定當前 form 的首選）** 只找 `button[type=submit]/input[type=submit]/button:not([type])`，碰到 **parabank 的 `<input type="button" onclick value="Send Payment">`** 找不到 → 掉到全頁 matcher fallback（可能點到別的 form 的鈕或搜尋鈕，送錯表單）。

修正：新增 `_pick_form_commit_button(form)`——在 form 內找 JS/onclick commit 鈕（`input[type=button]`、`button[type=button]`、`input[type=image]`、`a.button`、`[role=button]`），用 commit 字詞（submit/save/send/open/transfer/pay/apply/find…）篩、排除 cancel/reset/clear/logout/nav；多個未標示鈕時不亂猜（只在單一候選時才取）。接在 form-context 標準 submit 選擇器失敗之後、`no visible submit button` log 之前。泛用於任何用 onclick 按鈕的 app。

價值定位：**不是「從零到有」**（submit 本來就會透過 fallback 發生），而是讓**對的 form 可靠地被首選路徑送出**、少 70 次掉到可能送錯表單的 fallback。覆蓋增幅預期溫和。

驗證：新增 3 測（commit 動詞命中、排除 negative/invisible、單一未標示鈕才取）。`test_flexible_form_fill.py` 31 passed；全套 138 passed，無回歸。

> 更大的 idea（使用者提）：把 `ComponentInteractionMemory` 從「填值 enum recipe」擴成「含 commit 的可執行 step-plan、LLM 對沒看過的 widget 合成、effect-gated remember」——是對的方向，當較大專案，submit 這種通用 pattern 先用規則解。

## billpay `is required` / `confirm_mirror=0` 根因：confirm 概念精確比對太脆（已修）

`1623` run 查殘餘 `is required`=153 + `confirm_mirror` 整輪 0 次。根因（實測驗證）：

```
verifyAccount  is_confirm=True  base_concept(strip)='account'
payee.accountNumber concept    ='accountnumber.payee'   MATCH? False
```

billpay 的 `verifyAccount`（confirm）本該鏡射 `payee.accountNumber`，但 confirm-mirror 用**精確 concept 相等**：`verifyAccount`→`account`，base `payee.accountNumber`→`accountnumber.payee`（camelCase 沒拆＋多 `payee` token）→ 不等 → 鏡射不觸發 → LLM 各填各的 → verify≠account → billpay 被拒。對照 `confirmPassword`→`password`==`password` 完美命中，所以 register 沒事。

修正：`_confirm_mirror_lookup(base_concept, filled_by_concept)`——精確相等優先，失敗改用**前綴比對**（confirm 核心 token 是 base token 的前綴）。用**前綴而非子字串**是關鍵，才不會鏡射到錯的帳號：`accountnumber` startswith `account` ✓、但 `fromaccountid` ✗（billpay 同頁有 fromAccountId）。多個 base 同分（ambiguous）時不猜、回 None（維持舊行為）。core token 需 len≥4。

驗證：4 個單元測（前綴命中 payee.accountNumber 而非 fromAccountId、exact 仍可、ambiguous→None、無配對→None）。`test_flexible_form_fill.py` 35 passed；全套 142 passed，無回歸。

預期：billpay 的 verifyAccount 對上 payee.accountNumber → 通過 server match 檢查 → billpay POST 真正成功。

## agilefant dynamics-button 存檔零 POST：fill 後缺 change/blur 事件（已修，泛用）

驗證互動記憶時發現 agilefant 天花板（三輪死平 32.3%）的主嫌：自訂 `button.dynamics-button`（Save/Create）點 26 次、**19 次靜默失效（content delta=0、23/23 失敗全零 POST）**。

逐層排除：
- 不是 click 沒落地（點擊有執行）。
- 不是沒偵測到欄位（`form_completion fields=True`）。
- 不是 false-negative verdict（**23/23 失敗全無 POST**，是真的沒送）。

根因：`infrastructure/browser_drivers.py` 的 `fill`/`fill_many` 只用 `page.fill()`——Playwright 的 `fill()` **只發 `input` 事件，不發 `change`/`blur`**。而 agilefant 的 **ExtJS（React/Vue/Angular 同理）在 `change`/`blur` 才更新資料模型**。所以填了值 → 框架模型沒更新 → 點 Save 讀到「沒改動」→ no-op → 零 POST → 物件沒建立 → 生命週期程式碼永遠覆蓋不到。

修正：新增 `PlaywrightDriver._commit_field_events(page, selector)`，在每次 `fill`/`fill_many`（含 select）**之後、networkidle 等待之前**補發 `input`/`change`/`blur`（等待前發，好捕捉 change 觸發的 ajax）。泛用於任何框架管理的 input，等同真實使用者「打字後 tab 離開」。

> 注意：這推翻了先前「activate-then-fill」與「robust click」兩個假設——問題不在啟用編輯、也不在點擊，而在**填值沒被框架收下**。一行等級的通用修正。

驗證：`test_browser_driver_navigation.py` 新增 2 測（fill / fill_many 後每欄位都 dispatch change+blur）；相關套件 178 passed，無回歸。

預期：agilefant 的 edit/create 存檔真正發出 POST → 物件真的建立/更新 → 打開物件生命週期程式碼，有機會突破 32.3%。（parabank 也順帶受惠：任何框架管理欄位的送出更可靠。）

## agilefant 空表單送出的真根因：ExtJS 欄位非同步渲染（已修 B + A′）

深查 `1948` run 的 editProject 失敗序列（決定性）：
```
form_completion editProject fields=True → Plan fill_form/submit
[P40-Auto] Could not find element: #changeToSelection   ← 追上一頁的 stale selector
click SUBMIT -> dynamics-button → FAILED
[DOMEnrich] Live DOM discovered 1 additional form field   ← 欄位「送出後」才出現
Step 46: field UNKNOWN: input:nth-of-type(1)             ← 才被 perceive 到
```

真根因 = **ExtJS 編輯欄位非同步 render**：agent 偵測表單時欄位還不在 DOM → 送空表單（no-op）→ 欄位才姍姍來遲。**推翻了先前所有假設**（roles_present 排除 UNKNOWN 只是 log；`_fill_form_fields` 本來就會填 UNKNOWN；change/blur 對「沒填」無效）。

修正：
- **B（stale selector，`strategies/form_ops.py`）**：`_fill_form_fields` 空 fill 時 `ctx._last_filled_selector = None`（原本只在 `if pairs:` 設 → 空 fill 保留舊值 → P40-Auto 追上一頁的 `#changeToSelection`/`#objectIdInput`，本 run 誤追 9 次）。
- **A′（wait+re-perceive，`strategies/testing.py::_handle_generic_form`）**：`_fill_form_fields` 產出空 payload 但頁面有 submit intent 時 → `wait_for_timeout(600)` + `observe_state()` 重新 perceive + 再填一次；接到晚 render 的欄位就用新 payload+state 送出，接不到則退回原行為（低風險）。log tag `DynForm`。

驗證：`test_flexible_form_fill.py` 新增「空 fill 清 stale anchor」測（36 passed）；相關套件 188 passed。（`test_bfs_temac.py` 的 6 個 `TestBFSExploration` 低分過濾失敗是**既有 WIP-broken**，先前 anti-starvation 那刀造成、與本次無關。）

預期：agilefant edit/create 等 ExtJS 欄位 render 後才填+送 → 真的發 POST → 物件建立/更新 → 打開生命週期程式碼。**下一輪需觀察 `DynForm` 有沒有接到晚 render 欄位**；若接不到（欄位需點擊才 render，非計時器），再升級成「點 edit 觸發」。

## ComponentInteractionMemory step-plan 擴充（Phase 1 完成、live 驗證）

live instrumentation（探針 v1-6，admin/secret、editProject.action?projectId=6）確認 agilefant 編輯是 **ExtJS dynamictable inline edit**：欄位是唯讀 `div.dynamictable-cell`、`button.dynamics-button 'Save'` **隱藏且沒用**、真正 recipe = 點值 cell → 生出 `input.dynamics-editor-element` → 打字 → blur → AJAX 存。agent 一直點隱藏 Save、填游離 input → 0 POST。

這是現有「填 form input + 點 Save」模型結構上做不到的——用架構版解：把它學進 `ComponentInteractionMemory` 當 **step-plan**。

**Phase 1（`core/component_memory.py` + `infrastructure/browser_drivers.py`）：**
- `ComponentRecipe` 新增 `steps: List[dict]`（JSON-able 可執行 step-plan，LLM 之後能合成/落盤）；`remember_success(..., steps=)` 存成 `recipe_type="step_plan"`；`validate_step_plan` 擋掉未知 op。
- `suggest` 回傳 steps；**step-plan 是「widget 種類」層級知識**（同 kind 所有實例互動相同）→ 同 kind 強配對（score≥0.9），跨 cell 共用；native_fill 仍 token-specific。
- `PlaywrightDriver.execute_interaction_steps(anchor, value, steps)`：op = click_anchor/click/await/type/press/blur/wait，`{anchor}`/`{value}` 代換；**每步 best-effort**（blur 打在已 commit-detach 的 editor 上不 abort），成敗交給 caller 用 captured POST 判。
- step ops：`click_anchor, click, await, type, press, blur, wait`。

**驗證：**
- 單元：`test_component_step_plan.py`（validate、存/suggest step_plan、malformed 擋掉、跨 cell 同 kind 共用、driver 依序執行）＋既有 = 134 passed。
- **live 端到端**（真 `PlaywrightDriver.execute_interaction_steps` + dynamictable recipe 打真容器）：`success=True`、捕到 **`POST /ajax/storeProject.action`**（agilefant 真存檔端點）、reload 後值持久化。**這正是 agent 從來做不到的存檔。**

**泛化（關鍵，避免 per-AUT selector）：** 執行器加 **behavior-based ops** `await_new_input`（DOM-diff 等「點擊後新冒出的可編輯元素」，不認 class）＋ `type_spawned`（填進那個新編輯器）。於是 recipe **零框架專屬 selector**，通用於任何 inline-edit widget（agilefant dynamictable / x-editable / contenteditable / React inline-edit）：
```json
[{"op":"click_anchor"},
 {"op":"await_new_input","ms":1500},
 {"op":"type_spawned","val":"{value}"},
 {"op":"blur"}]
```
**泛化版 live 驗證**：同樣 `success=True`、發 `POST /ajax/storeProject.action`、持久化——證明不靠 `.dynamics-editor-element` 也能動。

（原始 class-specific recipe 也仍支援：`await`/`type` 帶 sel。）

**Phase 2（已做、component-level 驗證，agent-loop 覆蓋效果待手跑驗）：**
- `strategies/form_ops._scan_inline_edit_widget(driver, memory)`：**behaviour-based 探測**——候選為 leaf 資料格（class 含 cell/field/value/property/editable 或 td/dd、有文字、無互動子節點），對每格跑泛化 step-plan；**只保留「真的發 POST commit」的格**（read-only 格自然被濾掉），並學進 ComponentInteractionMemory（kind=`inline_edit_cell`、recipe=step_plan）。early-bail：前 3 格都沒 commit 就放棄（非 inline-edit 頁不浪費）。無 per-app class 清單。
- 掛進 `strategies/testing._handle_generic_form`：當 `_fill_form_fields` 產出**空 payload**（沒有可填 `<input>`）時 → 跑 inline-edit 掃描 → commit 到就 `return CONTINUE`（**跳過會去點隱藏 Save 的 form submit**）。kill switch `INLINE_EDIT_WIDGET=0`，預設開。
- **live 驗證**：對真 agilefant editProject → 探到 `#dynamictable-cell-1/2`、各發 `POST /ajax/storeProject.action`、學 2 個 step_plan、reload 後值持久化。
- 單元：`test_component_step_plan.py` 加「commit 才學/read-only 濾掉」「非 widget early-bail」= 7 passed；回歸 144 passed。
- **設計框架（表單邏輯）**：inline-edit widget = form、可編輯格 = 欄位（fill recipe 是 step_plan）、逐格 blur auto-commit → 全 auto-commit 時跳過 form submit。收斂進既有 per-field-recipe 分派，非平行子系統。

> agent-loop 端的覆蓋效果需手跑一輪 agilefant 驗證（使用者驗）。容器 `agilefant_candidate_3204`（admin/secret）留著、demo project#6 已被探針改成測試值。

## 突破：CREATE（通往 38%）—— real-click + create step-plan

使用者指出對手 agilefant 有 **38%**，所以 ~31% 不是天花板。live 探針破解 create：

- agilefant 的建立在 **iteration 檢視**（`editIteration.action?iterationId=N`），非 project 檢視。「Create story / Create task」是 `li.dynamictable-captionaction`。
- **real-click** 該 caption → dynamictable **新增一行**（含可填 inputs）→ type → **Enter** → `POST /ajax/createStory.action`（真的建了物件）。
- **agent 400+ 次 create 全失敗的根因找到**：`execute_interaction_steps` 的 `click_anchor` 用 JS `eval("e=>e.click()")`，但 **ExtJS caption-action 只吃 trusted（真實滑鼠）click**，JS click 沒反應。
- **修正**：`click_anchor`/`click` 改成**先試 `page.click()`（真實）、被攔截才退回 JS click**（inline-edit cell 因格子重疊需要 JS click）——兩者都涵蓋。
- **新增 `_scan_create_actions`**：探「Create/New/Add X」affordance → real-click → 新行 → type → Enter，effect-gate（create*/store* POST）、學 step_plan（create recipe = `[click_anchor, await_new_input, type_spawned, press Enter]`）。掛進 `_handle_generic_form`**在 edit 之前**（create 價值更高：新物件 → 新頁 → 新 frontier）。
- **live 驗證**：建了 story + task（`createStory.action` + `createTask.action`）。單元測 61 passed。

> 使用者驗證：重跑一輪 agilefant，看 create 是否讓 frontier 動起來、coverage 是否往 38% 走。log 看 `InlineEdit created object via 'Create story' (save: createStory.action)`。

## 尚未做（可當下一步）

- **從觀察頁面內容採集真實 ID**（select option 已做、URL/href 已做）：response body JSON（`"storyId":42`）、表格列 data-attr 尚未採（目前 `="` 引號會斷開 data-attr）。：overview.htm 表格裡的帳號號碼目前沒進 pool；可加一個 guarded 的 page-content harvester（`<label>` 附近文字目前也只吃 aria-label，沒吃 `<label for>`）。
- **pool 跨欄位型別/角色的近似匹配**：目前是精確角色鍵；owner↔assignee 之類近義角色還不共享。
- **workflow-opportunity no-gain cooldown 目前是「平坦 40 步」**，導致 parabank `open_new_account` 整輪被重試 **118 次**、agilefant `administrator` 38 次。改成「隨重複 no-gain 遞增/飽和」可省下大量浪費步數（泛用，惠及所有 AUT，含 Gadael 的 user 循環）。
