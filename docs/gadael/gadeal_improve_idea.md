# Gadael 覆蓋率：修了什麼、硬編碼問題、以及如何防止再犯

> 2026-08-14 起草；2026-08-16 以去硬編碼 n=3 改寫；2026-08-24 補上導覽修法的 n=3 結論。
> **本文件依時間倒序**：最新結論在最前面，往下是更早的分析與被推翻的假設，全部保留。
> 檔名沿用需求方指定的 `gadeal_improve_idea`；AUT 正式拼法是 **gadael**。

---

## 最終結果（2026-08-24，n=3，可引用）

導覽修法之後，gadael 在同時長同組態下重測：

| | server-source | 範圍 | spread |
|---|---|---|---|
| 修法前 n=3 | 50.18 | 49.91–50.77 | 0.90 |
| **修法後 n=3** | **53.97** | 53.77–54.19 | **0.42** |

**修法後的最低值仍高於修法前的最高值 3.0pp**，兩個分布不重疊。三輪聯集 55.80%。

### 五層修法，依發現順序

| 層 | 缺陷 | 證據 |
|---|---|---|
| 1 | `_is_navigable_href` 拒絕所有 `#` 開頭的 href | gadael 每個站內連結都是 `#/...`，`perception.links` 全應用恆為空 |
| 2 | 選單根在點開前不存在於 DOM | `<a href="" bs-dropdown="menu.admin">`，12 個項目點開才渲染；規則比對 `dropdown-toggle` 卻找的是 selector 與可見文字，而觀察器不輸出 class |
| 3 | 揭露後的連結沒有入列 | `_harvest_revealed_links` 讀 `candidate["href"]`，但 viewport 從不輸出 href。**234 個 run log 有 `P44-Tabs`，`revealed N new link` 是 0** —— 分頁處理器整個專案生命週期都在丟棄揭露的內容 |
| 4 | 同一個選單根被開兩次 | `[bs-dropdown]` 與 `a.dropdown-toggle` 命中同一元素，once-per-route key 含 selector；4 次預算只開到 2 個選單 |
| 5 | export 控制項餵給 SUBMIT 匹配器 | 這類候選對不上任何 SUBMIT hint，又多為 `<a>`（扣 2 分），總分 ≤ 0 必回 None。實測 15 次 fallback、0 次點擊 |

### 三輪穩定的是總分，不是路徑

| | r1 | r2 | r3 |
|---|---|---|---|
| server-source | 53.96 | 54.19 | 53.77 |
| 開啟的選單根 | 9 | 35 | 26 |
| Admin 選單命中 | 4/12 | 12/12 | 5/12 |

r1 只開 9 個選單根、只碰到 4/12，卻與全中 12/12 的 r2 只差 0.23pp。拆開看：
r2 走通主管審批（`waitingrequests/save.js` +47、`requestaccepted.js` +20），
r3 改去做深權限/額度（`rights/save.js` +21、`Right_Renewal.js` +21）。
**可達區域變多之後，每輪選一組不同的區域做深，而各區域收穫量級相近** —— 穩定性來自
選擇變多，不是行為變一致。

### 仍未解

- **匯出端點三輪全數未動**（`requests.js` 0%、`lunchs.js` 0%、`balance.js` 2%）。
  到得了 `/#/admin/exports`，但該頁只有兩個文字是「Continue」的連結，要再點進去填設定
  才會打到後端，三輪都沒走完。**這是最明確的下一個目標。**
- **主管審批線 2/3 輪成立**。`list.js` 三輪都 97%，但 `save.js` 在 r3 退回 5%
  —— 那輪沒建出待審單。這條線本身受 bootstrap 的 `require_approval=False` 影響。
- **其餘五個 AUT 尚未在修法後重跑**，六應用平均不能只換 gadael 那一格。

---

## 前一階段：去硬編碼 n=3（2026-08-16）

> 以下是導覽修法**之前**的結論，仍然正確，是那一階段的紀錄。
> gadael 當時的 server-source 是 50.18；現在是 53.97（見上一節）。

**主結果：移除全部 AUT 專屬硬編碼，六應用平均不但沒有代價，還小幅上升。**

| AUT | r1 | r2 | r3 | mean | spread | baseline | Δ |
|---|---:|---:|---:|---:|---:|---:|---:|
| realworld | 86.10 | 84.75 | 86.01 | **85.62** | 1.35 | 84.31 | **+1.31** |
| timeoff | 63.42 | 66.20 | 66.38 | **65.33** | 2.96 | 64.95 | +0.38 |
| **gadael** | 46.90 | 46.14 | 47.05 | **46.70** | **0.91** | 43.82 | **+2.88** |
| 4gaboards | 42.80 | 43.12 | 42.71 | **42.88** | 0.41 | 41.84 | **+1.04** |
| agilefant | 40.41 | 39.03 | 39.36 | **39.60** | 1.38 | 39.50 | +0.10 |
| parabank | 41.93 | 37.51 | 38.07 | **39.17** | 4.42 | 39.82 | −0.65 |
| **平均** | | | | **53.22** | | 52.37 | **+0.84** |

組態 `ENABLE_AUT_SPECIFIC_RECIPES=0`（零 AUT 專屬行為），三輪排程方式相同。
唯一下降的 parabank（−0.65）其 spread 是 4.42，本身變異就大於該差距。

### gadael 以 server-source 為比較基準（full-app 僅供背景參考）

| gadael n=3 | r1 | r2 | r3 | mean |
|---|---:|---:|---:|---:|
| **server-source（比較基準）** | 49.91 | 50.77 | 49.87 | **50.18** |
| full-app（背景參考） | 46.90 | 46.14 | 47.05 | 46.70 |
| 請假單是否建立 | ✅ | (raw 損毀) | ✅ | |

- **50.18 vs 目標 48 → +2.18**
- vs 手寫 recipe 的 51.84 僅差 1.66pp，而且是**零 AUT 專屬程式碼**
- **最大的改善是穩定性**：先前七次零硬編碼只有 1 次進到 50+（其餘 42–46），
  這三輪全部落在 49.9–50.8，full-app 的 spread 從 3.58 收斂到 **0.91**

（r2 的 `coverage_raw_istanbul.json` 在磁碟寫滿時被截斷，無法做檔案層確認；其
server-source 50.77 落在「有建立」的區間 —— 歷來 50+ 都對應有建立，42–46 都對應沒有。）

**⚠️ 本文件早期版本宣稱「修後 51.84%，+6.36pp 歷史新高」，那是 n=1 的手寫 recipe 結果，不可引用。**

**病因見第 0 節** —— 本文件最重要的一節：覆蓋率導向的探索會提早放棄回報延遲的多步驟
工作流，而 **gadael 是六個 AUT 中受害最深的一個**。第 1–4 節修的都是症狀。

---

## 0. 病因：覆蓋率導向的探索會提早放棄「回報延遲」的工作流

> 這一節是本文件最重要的部分。第 1–4 節修的都是症狀，這裡才是病因。
> 它不是 gadael 的個案，是覆蓋率導向探索策略的一般性缺陷。

### 結構性矛盾

- agent 平均在一條路由只停留 **~2 步**就換地方（120 步分給 14–21 條路由）
- 請假精靈**最少需要連續 4 步**：填日期 → 點時間軸 → Continue → Save
- 反停滯機制（`stall` 計數、相似度 cooldown）的設計目的，正是把 agent 從「沒產出覆蓋率的頁面」推走
- 而**精靈的前 3 步本來就不產生覆蓋率** —— 覆蓋率要到最後 Save 成功才跳

於是這套機制**專門懲罰多步驟工作流所必需的模式**：它把「還沒到收成的那一步」誤判成「這裡沒價值」。
用一句話說：**以即時覆蓋率增量當價值訊號的策略，對回報延遲的流程有系統性偏誤。**

### gadael 為何是六個 AUT 中受害最深的

其他五個 AUT 的主要業務動作多半是**單頁表單**：填完按送出，一步就有寫入、覆蓋率立刻跳。
gadael 的核心業務（請假申請）卻是**五步精靈**，而且前四步對覆蓋率而言完全「無回報」。

以下截圖是同一次成功流程的逐步紀錄（`docs/gadael/figures/`，由
`scripts/diagnose_gadael_*.py` 產生），括號內是**該步結束時累計的應用層寫入請求數**：

| 步驟 | 累計寫入 | 覆蓋率增量 | 畫面 |
|---|---:|---|---|
| 1. 進入空白表單 | 1 | 無 | [wizard1](figures/wizard1_step1_empty.png) |
| 2. 填入起訖日期 → 時間軸才渲染出來 | 1 | **無** | [wizard2](figures/wizard2_step2_dates_filled_timeline_appears.png) |
| 3. 在時間軸上點兩格選定期間 | 1 | **無** | [wizard3](figures/wizard3_step3_periods_selected_on_timeline.png) |
| 4. 按 Continue → 進入額度分配頁 | 2 | 少量 | [wizard4](figures/wizard4_step4_distribution_prefilled_by_app.png) |
| 5. 按 Save → `POST /rest/account/requests` | **3** | **大量** | [wizard5](figures/wizard5_step5_committed.png) |

（累計數的 1 是登入本身；**第 2、3 步完全沒有新增任何應用層寫入**。）

**步驟 1 — 空白表單，四個日期欄與一個空的時間軸容器：**

![步驟1 空白表單](figures/wizard1_step1_empty.png)

**步驟 2 — 填完起訖日期，時間軸才被渲染出來。零寫入請求：**

![步驟2 時間軸出現](figures/wizard2_step2_dates_filled_timeline_appears.png)

**步驟 3 — 在時間軸上點兩格，右側顯示 `Selected duration: 1.5 days or 12.00 hours`。仍然零寫入請求：**

![步驟3 時間軸已選期間](figures/wizard3_step3_periods_selected_on_timeline.png)

第 3 步這張最能說明問題：畫面上期間已經選好、應用自己算出了時數 ——
**對人類而言這是明確的進展，但對「覆蓋率有沒有漲」這個訊號而言，它和什麼都沒做完全相同。**

**步驟 4 — Continue 後進入額度分配頁，數量是應用算好的（不可覆寫，這正是
`_preserve_prefilled_on_route` 要保護的欄位）：**

![步驟4 額度分配](figures/wizard4_step4_distribution_prefilled_by_app.png)

**步驟 5 — Save 成功，離開精靈，覆蓋率此時才一次跳起來：**

![步驟5 送出成功](figures/wizard5_step5_committed.png)

於是 agent 在第 2、3 步各累積一次 stall，通常在第 3 步前後就被判定「這裡沒價值」而離開 ——
距離真正的回報只差兩步。這就是**修病因前** gadael 的請假流程十一輪只完成 1 次的機制原因，
也是為什麼它的 server-source 會呈現雙峰分布（走完 → 50+，沒走完 → 42–46），中間沒有過渡值。

### 量化證據（11 輪，完美分離，無例外）

| run | absence-edit 最長連續停留 | `graphic_region_select` 觸發 |
|---|---:|---:|
| dhg7 | 16 | 21 |
| n3 r1 | 11 | 24 |
| n3 r2 | 10 | 18 |
| dhg2 | 9 | 18 |
| n3 r3 | 9 | 12 |
| dhg4 | 3 | 8 |
| dhg / dhg5 / dhg8 | 2 | 0 |
| dhg9 | 1 | 0 |
| dhg3 | 0 | 0 |

**連續停留 ≥4 步的輪次：機制平均觸發 18.6 次（n=5）。<4 步：平均 1.3 次（n=6）。**

閾值正好落在 4 步 —— 等於該精靈的最短長度。

### 這解釋了先前六次修正為何全部無效

每一次修正（時間軸偵測、格線排序、commit 前進、區段逃脫、搶先權、silent-noop 接線）
在該輪的紀錄裡都是 `graphic_region_select=0` / `section_cool=0` / `commit-after-widget=0`
—— **修的東西根本沒被執行**。因為它們全都只在 agent 願意停留的輪次才有機會執行，
而停留長度由更上層的預算分配決定，六次修正沒有一次動到那一層。

方法論教訓：**先確認「你要修的東西在失敗輪次裡有沒有被執行」，再談它對不對。**

### 建議的修法

核心原則：**停滯訊號應該量「有沒有在推進」，而不是「有沒有漲覆蓋率」。**

1. **進行中的工作流不受驅離** ✅ **已實作並驗證**
   （`main._workflow_in_flight_grace`，上限 `WORKFLOW_INFLIGHT_GRACE_STEPS` 預設 6 步，
   kill switch `DISABLE_WORKFLOW_INFLIGHT_GRACE`；測試 `test_workflow_inflight_grace.py`）
   當前路由若處於「已 `filled`／`widget`，但尚未 `committed`」，即視為工作流進行中，
   在一個**有上限的停留預算**內（例如 6 步）暫停 `stall` 累加與相似度 cooldown。
   預算用盡仍未 commit 才驅離並冷卻 —— 這樣真的卡死的精靈不會吃掉整輪。

   這個狀態 `core/workflow_funnel.py` 已經在記錄，判斷函式也已存在
   （`main._route_submits_without_writing` 就是同一份資料的另一種查詢），
   所以是接線問題，不需要新的基礎建設。

2. **把「結構性進展」也算成非停滯**
   除了覆蓋率增量，以下都應該重置 stall：出現了新的表單步驟、
   首次成功操作某個 widget、頁面狀態雜湊變化且非回訪。
   這比第 1 點更通用，但也更容易誤判，建議在第 1 點驗證後再做。

3. **應用算好的欄位不要覆寫** ✅ **已實作並驗證**
   `form_ops._preserve_prefilled_on_route` —— 只在「已送出但沒寫入」的路由上生效，
   避免把精靈第 4 步的分配數量覆蓋掉（測試 `test_preserve_computed_values.py`）。
   刻意**不是**「一律不覆寫預填值」：placeholder、預設日期、邊界值都還是該覆寫。

4. **不要做的**：把 `stall` 閾值全域調大。那會讓所有「真的沒價值」的頁面也被多給預算，
   代價由每個 AUT 平均承擔。問題不在閾值大小，在**訊號的語意**。

**三項修正的實測結果見 TL;DR**：gadael server-source 從 1/7 進 50+ 變成 3/3
落在 49.9–50.8，六應用平均 +0.84 —— 這是修病因、不是修 gadael。

### ⚠️ 驗證這個修法需要的設計

單輪 n=1 **無法驗證**：主導變異（該輪願意在該頁停留多久）跨兩個數量級（1–154 次造訪）。
需要 n≥5，並且**把「最長連續停留」當共變項**來控制，否則分不出
「修正有效」和「這輪剛好停久了」。這也是本文件其餘各節的數據為何只能作回歸判斷。

---

## 1. 修了什麼（三個獨立的修正，A/B/C 性質不同）

### 修正 A：seeded right 缺 `type` — 屬於「環境設定」

`scripts/gadael_domain_bootstrap.py` 建的 `Research Annual Leave` 沒設 `type`，而 gadael 內建的六個 right 每一個都有。前端 `public/js/services/absence-edit.js`：

```js
var type = ar[i].type;                      // undefined
if (undefined === typesIndex[type._id]) {   // ← TypeError: reading '_id'
```

後果鏈：額度表格渲染 0 列 → `distribution.completed` 永遠 false → Save 是真的 `disabled=True` → **零 POST**。

**這個 bug 會擋住任何 UI 驅動的工具，包括真人。** 它不是 agent 能力問題，是我們把測試環境建錯了。

修法：`_resolve_type_id()` 動態查 `/rest/admin/types`，建立時帶 `type`，並對既有沒 type 的 right 用 PUT 修補（idempotent）。

### 修正 B：期間選擇是 D3 SVG 時間軸 — 屬於「agent 行為」

`saveAbsence()` 讀 `$scope.selection.periods`，它只由 `request.events` 而來，後者**只能**由 `<tp-period-picker>`（`public/bower_components/teleperiod`）產生。

四個日期／時間 input 只設 `selection.begin/end`，那是時間軸的**觀看範圍**，不是請假期間。真正的期間要在 SVG 上點：

```js
// teleperiod.js — 每個 rect.workingtime-item 綁的是 click
click: function() { telep.selection.setDate(telep.getPointerDate(this)); }
```

第一次點設起點、第二次點設終點，y 座標決定時刻。**沒有任何表單控制項** —— 這是純 DOM 感知的 agent 完全無從下手的原因。

修法（`strategies/testing.py`）：在 `rect.workingtime.workingtime-item` 上點兩次。

### 修正 C：recipe 的假陽性成功回報 — 屬於「系統性缺陷」

舊碼點完 Save 就 `return True`，零驗證：

```python
btn.click()
_log("GadaelRecipe", f"Committed absence request via {selector}")
page.wait_for_timeout(800)
return True          # ← 只要按鈕點得下去就算成功
```

**這是三個問題裡最嚴重的。** 因為 recipe 回報成功，`stall` 保持 0，WidgetTeacher／LLM-Rescue／Supervisor **全部不會介入**。系統以為一切正常，於是這個 bug 活了好幾個月，而 `absence-edit` 被造訪了 150+ 次／輪。

修法：驗證 `location.hash` 真的離開 `absence-edit`，否則 `return False`。

---

## 2. 證據

Recipe 日誌（60 分鐘輪，兩次觸發、兩次成功，且都通過新的驗證）：

```
2  Completing account absence request form
2  timeline periods selected: 5
2  Committed absence request (verified: left the wizard)
```

寫入路徑覆蓋率：

| 檔案 | 修前(120min) | 修後(60min) |
|---|---:|---:|
| `modules/emails/pendingapproval.js` | **0%** | **95%** |
| `api/services/user/requests/get.js` | **0%** | **84%** |
| `api/services/user/requests/saveAbsence.js` | 6% | **77%** |
| `api/services/user/requests/save.js` | 5% | **66%** |
| `schema/Request_AbsenceElem.js` | 16% | **57%** |
| `schema/Request.js` | 14% | **34%** |
| `api/services/manager/waitingrequests/save.js` | 5% | 5% ← 未動 |

完全沒執行的檔案：43 → 40 個。手動驗證時看到 `POST /rest/account/requests -> 200`，這是本專案第一次真的建立出一張 gadael 請假單。

---

## 3. ⚠️ 硬編碼問題（誠實評估）

### 3.1 現況盤點

全專案以 `aut_name` 分支的硬編碼共 **53 處**：

| AUT | 處數 |
|---|---:|
| **gadael** | **36** |
| 4gaboards | 6 |
| parabank | 5 |
| realworld | 4 |
| agilefant | 1 |
| keystonejs | 1 |

**gadael 是被手工調校最多的 AUT，超過其他五個加起來的兩倍。** 這在我這次修改之前就是如此；我的修正 B 又往上加了一層（現在還內建了 teleperiod 的 SVG 選擇器知識）。

### 3.2 我的修正 B 有哪些硬編碼

```python
if getattr(ctx, "aut_name", "") != "gadael":        # AUT 名稱
    return False
if "#/account/requests/absence-edit" not in url:    # 路由
    return False
...
'rect.workingtime.workingtime-item'                 # teleperiod 專屬 CSS class
items[0], items[min(2, len(items) - 1)]             # 寫死點第 1 格與第 3 格
first["y"] + 4, last["y"] + last["h"] - 4           # 寫死 4px 偏移
```

這**完全不可泛化**。換一個用 SVG 時間軸的應用，這段程式碼一行都用不上。

### 3.3 三個修正的「公平性」不一樣，必須分開看

| 修正 | 性質 | 拿去比較公平嗎 |
|---|---|---|
| **A**（bootstrap 補 type） | 環境設定 | **公平。** 這是把 AUT 建對，等同於給 baseline 同樣的 fixture。錯誤的 fixture 會讓任何工具都拿不到那些程式碼 |
| **C**（驗證成功） | 通用缺陷修正 | **公平，而且應該推廣。** 見第 4 節 |
| **B**（時間軸點選） | AUT 專屬 recipe | **不公平，或至少要標註。** 這是人工寫死的領域知識，不是 agent 的能力 |

### 3.4 這對論文的威脅

如果 gadael 的 51.84% 主要來自修正 B，那它證明的是「**我知道怎麼操作 gadael**」，不是「**agent 有能力探索未知應用**」。用它去對比 TEMAC 會被審查者攻擊，而且攻擊是成立的。

### 3.5 消融實驗（已完成，2026-08-16，n=3）

全部 AUT 專屬行為改為 `ENABLE_AUT_SPECIFIC_RECIPES=0` 預設關閉後量測：

| 條件 | gadael server-source | 六應用平均 |
|---|---|---:|
| 手寫 recipe 全開（n=1） | 51.84 | — |
| 零 AUT 專屬行為（n=3，**修病因前**） | 44.19（範圍 42.2–46.1） | 52.70 |
| **零 AUT 專屬行為（n=3，修病因後）** | **50.18**（範圍 49.9–50.8） | **53.22** |
| baseline（RQ_RESULTS） | — | 52.37 |

**可引用的結論：**

1. **六應用層級：移除硬編碼沒有代價，反而小幅提升**（53.22 vs baseline 52.37，+0.84）。
   agilefant +0.10 而其手寫 chain focus 已關閉；4gaboards +1.04 而其專屬分支
   （用來抵銷 Faveo 路徑猜測）也已移除 —— 兩者都證明那些硬編碼並未帶來貢獻。

2. **gadael 個案：手寫 recipe 買到的是「穩定性」，而那個穩定性現在由通用機制提供。**
   修病因前，零硬編碼組七次跑只有 1 次走完請假流程（1/7），server-source 在 42–50.5 間跳動；
   修病因後三輪全部落在 49.9–50.8，與手寫版的 51.84 僅差 1.66pp，spread 從 3.58 收斂到 0.91。

3. **baseline 的 gadael 43.82 同樣沒有完成請假流程**（其 server-source 也在 42–46 區間），
   所以第 1 點的比較是公平的 —— 兩邊都是「請假流程未完成」的狀態。

**不要引用任何 gadael 的單次結果。** 它的變異幾乎完全由「請假流程有沒有走完」這個二元事件決定。

## 4. 如何確保未來不會再發生

按「能擋掉多少類似問題」排序：

### 4.1 recipe 成功判準必須是可觀察的狀態變化（已實作）

假陽性是這次真正的元兇：它讓失敗**隱形**。任何 recipe 只要「點了按鈕沒拋例外就回報成功」，就會癱瘓整個修復堆疊。

**規則**：recipe 回傳 `True` 前，必須驗證一個外部可觀察的變化 —— URL 改變、出現成功訊息、清單多一筆、或攔截到寫入請求。

已加回歸測試 `tests/test_gadael_absence_recipe.py`（6 項），把這個契約鎖死：

- `test_reports_failure_when_save_does_not_commit` ← **舊碼會 fail 這項**
- `test_reports_failure_when_timeline_yields_no_periods`
- `test_reports_failure_when_save_is_disabled`
- `test_reports_failure_when_timeline_is_absent`
- `test_commits_when_the_wizard_navigates_away`
- `test_does_not_run_for_other_auts`

### 4.2 「宣稱寫入但沒有寫入」的通用偵測（建議，未實作）

這是把 4.1 從「靠人自律」變成「系統自動抓」的關鍵，而且**與 AUT 無關**：

> 如果 agent 判定某次表單提交成功，但該步驟期間沒有任何非 GET 的應用層請求，就記為可疑並讓 stall 累積。

實作位置：`core/browser_driver.py` 已經在攔截網路（日誌有 `[Network]` 行），加一個每步的非 GET 計數器即可。這一條就能自動抓出這次的 bug，而且對所有 AUT 生效。

**建議把它做成硬指標**：每輪結束時輸出「宣稱成功的提交次數 vs 實際非 GET 請求數」，兩者差距過大就是紅旗。這次的 120 分鐘輪如果有這個指標，會直接顯示「宣稱 5 次成功、實際 0 次寫入」。

### 4.3 把 B 泛化成 widget 類別（建議，未實作）

目前 WidgetTeacher 的 recipe 庫只認：

```
select / combobox            -> select_alternative
checkbox / radio             -> toggle_control
chooser-like button          -> open_chooser
react-select/select2/chosen  -> open_chooser（結構偵測）
```

**沒有任何一條處理「有 click handler 但沒有表單語意的圖形元素」**（SVG/canvas 時間軸、日曆、地圖、圖表選取）。而且它明確跳過 save/submit 按鈕，又以 `min_stall=3` 為閘門 —— 被假陽性掩蓋後根本不觸發（整輪 120 分鐘只觸發 20 次，全在 admin 搜尋下拉）。

建議新增一個 AUT 無關的 recipe：**`graphic_region_select`** —— 偵測 `svg rect/path/g` 帶有 click/mousedown 監聽、且表單內找不到對應控制項時，嘗試「點兩個區域」的探索式互動。這樣 gadael 就不需要專屬程式碼，其他有圖形選取 UI 的應用也一併受惠。

### 4.4 硬編碼預算（建議）

把第 3.1 節那張表變成 CI 檢查：統計 `aut_name` 分支數，超過門檻就要求說明。至少讓「又加一處」變成有意識的決定，而不是默默累積到 53 處。

配套：每個 AUT 專屬分支都應該標註它是「環境設定」還是「agent 行為」，後者在報告數字時必須揭露。

### 4.5 fixture 正確性檢查（建議）

修正 A 那類問題（seeded 資料缺欄位）完全靜默 —— bootstrap 印「Gadael domain fixture ready」，但實際上是壞的。

建議 bootstrap 結尾加**端到端自我驗證**：用 REST 實際走一次核心業務流程（建立→查詢→刪除一張請假單），失敗就 exit 非 0。這樣環境壞掉會在跑實驗前就爆，而不是浪費 120 分鐘之後才從覆蓋率反推。

---

## 5. 量測口徑注意事項

gadael 有兩個分母：

| scope | 行數 | 說明 |
|---|---:|---|
| `full-app` | 33,361 | 伺服器 + `public/` 前端 JS，**72% 是前端** |
| `server-source` | 9,305 | 只算伺服器端（排除 istanbul key `^js/`），與 TEMAC 同口徑 |

**2026-08-12 的 55.53% 不可引用**：那是 `gdf_r1`+`r2` 連續兩輪（`--no-stop-existing`，容器沒重啟），r2 的 step 1 就繼承成 44.29%。full-app +10.34pp 全來自前端 JS（+3,494 行），同期 server-source 反而 −0.46pp。

**60 分鐘的平台曾經是假的**（修正前）：120 分鐘輪的 60–90 分只 +0.26pp，但 90–120 分又 +1.03pp，結束前 4 分鐘仍在升。**修正後不一樣了** —— 60 分鐘輪的 30–45 分 +1.05pp、45–60 分 +0.52pp，最後一次上升在結束前 8 分鐘，是真的在減速。增益集中在前 30 分鐘（+26.9pp）。

圖：`docs/figures/gadael_two_rounds_coverage.png`、`gadael_120min_still_climbing.png`

---

## 6. 工具

| 腳本 | 用途 |
|---|---|
| `scripts/diagnose_gadael_absence.py` | 逐步複製 recipe，每步 dump Angular 表單狀態、按鈕 disabled、錯誤、網路請求 |
| `scripts/diagnose_gadael_step2.py` | 只做「填日期 → Continue」，dump wizard 第二步全部控制項與 `distribution` |
| `scripts/diagnose_gadael_realclick.py` | 真實點擊 datepicker 的對照組 |
| `scripts/poll_gadael_scope_coverage.py` | 每 N 秒打 `/coverage/object`，輸出雙 scope 時間序列（`coverage_history.json` 只記 full-app） |

```bash
cd aiguide_standalone
docker compose -p agentoccam_parallel_gadael -f docker/temac_candidates/gadael_candidate_3201.yml up -d --build
export AUTH_BOOTSTRAP_USERNAME=vector@selab.com AUTH_BOOTSTRAP_PASSWORD=selab1623 GADAEL_BASE_URL=http://localhost:3201
bash scripts/gadael_auth_bootstrap.sh && python scripts/gadael_domain_bootstrap.py
python scripts/diagnose_gadael_absence.py     # --headed 可看畫面
```

帳號：管理員 `vector@selab.com` / `selab1623`；seed `seed.user@example.invalid` / `SeedPass123!`

---

## 7. 踩過的坑

**⚠️ 不要填數量欄位**：wizard 第二步 gadael 的 `initializeDistribution()` 已自動分配好。手動寫入會讓總量對不上，`distribution.completed` 翻回 false、Save 重新 disabled。實測：不碰 → 成功；填 "2" → Save disabled。

**容器名稱衝突**：launcher 清容器只 `rm -f` 主容器，不含 mongodb/mail sidecar。殘留 sidecar 屬 compose project `temac_candidates` 而非 `agentoccam_parallel_gadael`，永遠清不掉，導致下次啟動 5 秒內 `exit=1`。症狀是**完全沒有 run 目錄產生**，錯誤藏在 `parallel_runs/<group>/run001_*.log`：

```bash
docker rm -f agentoccam-gadael-candidate-3201 agentoccam-gadael-mongodb-3201 agentoccam-gadael-mail-3201
```

**長跑要放大 budget floor**：`EXPLORE_BUDGET_FLOOR_MINUTES` 要跟時長調（60 分用 55、120 分用 110），否則早停。

---

## 8. 現況與待辦

### 已完成

- ✅ **病因定位**（第 0 節）— 11 輪完美分離，覆蓋率導向對回報延遲工作流的系統性偏誤
- ✅ **三項針對病因的修正** — 工作流進行中寬限、圖形 widget 搶先權門檻、預算算好的欄位不覆寫
- ✅ **消融實驗**（3.5 節）— 零 AUT 專屬行為的 n=3 數據已取得
- ✅ **n=3 重複** — 六應用全部，平均 53.22（baseline 52.37）
- ✅ **gadael 通用路徑穩定** — server-source 50.18（3/3 落在 49.9–50.8，先前 1/7 才進 50+）
- ✅ **去硬編碼** 53 → 27 處（20 生效 / 7 已 gate），`identity.py`、`core/`、`infrastructure/` 歸零

### 未解決（誠實記錄）

1. **漏斗的路由分組會把精靈的步驟切開。** `absence-edit` 與 `absence-edit/:id`
   被當成兩條路由，因此 `commit` 被歸到後者，前者的 funnel 看起來永遠沒 commit。
   分析時要把兩者合併看，否則會誤判「都沒送出成功」。修法是在 `_route_of()`
   把尾端的 id 片段正規化掉。

2. **主管審批線** — `waitingrequests/save.js` 仍 5%。bootstrap 設
   `require_approval=False` 讓請假單自動核准，永不進待審佇列。
   要另建一個 `require_approval=True` 的 right。

3. **剩餘 20 處生效中的硬編碼** — 主要在 `main.py` 的 role/navigation 細節，
   以及 blackbox_login 的 3 處（4gaboards 登入判定門檻、parabank 註冊
   username≠email、註冊後回登入頁視為可疑）。後三者屬「登入/註冊 bootstrap」
   範疇，優先度低。

4. **r2 的 raw payload 在磁碟寫滿時被截斷**，該輪無法做檔案層的「請假單是否建立」確認。
   長跑前要先確認可用空間（`all_aut_n3.sh` 的 `MIN_FREE_GB` 門檻）。

5. **方法論教訓（保留）**：不要從單一 run 的 log 反推故事然後修那個故事。
   同樣的程式碼 absence-edit 造訪次數可從 1 次跳到 154 次，n=1 無法區分
   「修正有效」和「這次運氣好」。先前六次修正全部踩這個坑 ——
   每一次修的東西在失敗輪次裡根本沒有被執行。

### ⚠️ 觀測本身也會靜默失敗

第一次接上 funnel 的那輪整整 60 分鐘沒有產出檔案 —— dump 被接到「正常計時結束不會走」的
那條 run-end 分支上，而 `try/except` 把一切吞掉。修法有三：dump 移到 Emergency save
分支（計時跑完走這條）、空漏斗會明確 log `nothing to write`、加接線測試
`test_the_emergency_save_path_persists_the_funnel` 直接檢查 dump 在正確分支裡。

這與 4.1/4.2 的教訓是同一條：**任何「宣稱成功卻無法觀測」的機制，遲早會浪費一整輪實驗。**
