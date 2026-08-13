# Ariadne：以資源依賴為導向、工作流感知的自主 Web GUI 測試探索框架

> **中文初稿 v0.1** — 論文結構參考 Liu et al., *TEMAC: Multi-Agent Collaboration for Automated Web GUI Testing*（arXiv:2506.00520），並以 TEMAC 為主要比較對象。標記 `[PENDING]` 的數字為待補實驗佔位；標記 `[待查]` 者為已知但尚需釐清的異常。所有覆蓋率均可回溯至各 run 的 `coverage.json`，未經美化。

---

## 摘要（Abstract）

現代 Web 應用的自動化 GUI 測試，真正的難點不在於「走過多少頁面」，而在於是否能完成深層**工作流（workflow）**——那些多步、有前置條件的互動（建立 → 編輯 → 送出 → 驗證），因為伺服器端的大部分邏輯只有在工作流被完整執行時才會被觸發。近期以 LLM 代理為基礎的方法（如 TEMAC）顯示：在廣泛探索後、**當覆蓋率停滯時**，切換到 LLM 代理把蒐集資訊摘要成知識庫、**推斷並執行「未覆蓋的功能」**，能提升覆蓋率；但這類方法把深度任務當成昂貴的第二階段，且對兩種反覆出現的失效型態著墨有限：（i）探索**塌縮**成圍繞同一頁面族（family）或同一業務物件（entity）的低收益迴圈；（ii）**工作流前置條件未滿足**——代理反覆攻擊某個下游功能，但該功能所需的資源（憑證、帳號 ID、已建立的紀錄）從未被產生。

本文提出 **Ariadne**：一個以顯式**資源依賴模型（resource-dependency model）**為核心——即「穿越迷宮的線」——的結構接地、工作流感知探索框架。Ariadne 同時維護一個 producer/consumer 資源池、一張 Web 狀態圖（Sitemap）與一棵任務規劃樹（PlanTree），並用它們來：（1）以穩定的**結構化觀察器（structured observer）**接地動作，而非只靠原始 DOM 或截圖；（2）僅在**工作流機會（workflow opportunity）**出現時才觸發 LLM 深度規劃，而非對每個導覽連結都規劃；（3）套用一組**通用停滯控制策略（generalized stagnation-control policies）**——族層級低收益降權、entity-chain 冷卻、modal/shell 假進展辨識、blocked-frontier 啟動、前置條件敏感的續行——把預算持續留在高收益工作流上。此外，我們提出一個關鍵、且經驗上收益最高的**線上注意力稽核（online attention audit）**機制：一個週期性、由證據觸發的 LLM「注意力規劃器」，它**不產生任何動作**，只重新加權 frontier/family 的探索優先序，並以「mutation-aware revisit」把已訪問過的路由在有 create/update/prerequisite 訊號時重新視為高價值。我們亦建置一條**可比的全棧（瀏覽器＋伺服器）覆蓋率蒐集管線**，避免跨 AUT 比較被量測假象污染。我們在 TEMAC/WebRLED 所用的六個開源 AUT 上評估，並以五個研究問題（RQ）組織全文。

---

## 1. 緒論（Introduction）

以覆蓋率為目標的 Web 應用自動探索，從隨機與 BFS 爬蟲（Crawljax）、模型／片段導引爬取（FragGen、WebExplor），演進到強化學習與近期的 LLM 代理系統（WebRLED、TEMAC）。核心困難始終未變：**廣度便宜，深度昂貴**。爬蟲可以在數秒內列舉一個 dashboard 上的所有連結，但真正實作某個功能的程式碼，只有在代理完成一條**工作流**時才會被執行——例如在一個請假系統中，開啟「申請請假」表單、填入合法值、送出、通過伺服器驗證。

LLM 代理透過**推理**下一步該做什麼來處理深度問題。TEMAC 作為近期最強的基線，以多代理協作達成此目標：先用既有方法廣泛探索應用狀態；**當測試覆蓋率停滯時**，由 LLM 代理把蒐集到的資訊**摘要成知識庫、推斷未覆蓋的功能（not-covered functionalities）**，再由專門的 GPT-4o 代理（搭配 UI-TARS 作為動作接地 actor）去執行這些未覆蓋功能，在六個開源 Web 應用上以一小時預算評估。（註：TEMAC 以覆蓋率**停滯**為階段切換的觸發訊號，並由 LLM 於功能層級推斷未覆蓋項目；它並非把實際 code-coverage 缺口資料直接餵入任務生成——後者是本文與其區隔之處。）這比既有方法提升了覆蓋率，但留下我們在異質 AUT 上反覆觀察到的失效型態——兩種屬於探索**策略**，第三種屬於表單**接地**：

1. **探索塌縮（Exploration collapse）。** 代理一旦找到可互動區域，就傾向在該處**打轉**。在我們的 run 中，它以 AUT 特定的表面形式出現：TimeOff 在某個使用者物件的 edit/detail/schedule/absences 頁之間反覆循環；4gaBoards 被 modal 與空殼畫面（看似有進展、實則未推進任何工作流）誤導；Agilefant 把步數耗在反覆編輯同一個可變物件上。

2. **工作流前置條件未滿足（Unmet workflow prerequisites）。** 下游功能在其輸入從未被產生時會靜默失敗。在 Parabank，交易工作流被反覆嘗試，卻沒有先完成開戶；真正的槓桿是**跨表單重用已產生的帳號 ID**——一種代理必須「建模」而非「猜測」的 producer/consumer 資源依賴。

3. **表單接地不完整（Incomplete form grounding）。** 即使在前置條件已滿足下抵達正確功能，一個**頁面無關、規則式**的填值——正是讓 Ariadne 保持低成本、可泛化到未見過應用的設計選擇——仍可能把多欄位表單填不齊：當帶命名空間的欄位 id（`customer.address.city`）塌縮到共用選擇器、或感知階段漏掉某欄時，一個必填控制項被留空。送出因而被「is required」牆擋下，而逐欄式的錯誤修復無法清除它，該功能的伺服器邏輯——其 controller，尤其是**驗證通過分支**——始終未被覆蓋。與（1）（2）不同，此型態不是探索**策略**的問題，而是動作**接地**的問題：代理意圖正確卻無法組出一份完整、合法的送出。這是廉價規則式互動層的代價，而 TEMAC 只是靠對每個深度步驟付出 per-task LLM 接地成本來迴避它。

這些並非需要逐一 AUT 修補的獨立 bug，而是一組**通用失效型態**的實例。Ariadne 正是圍繞這個觀察設計。與其「把 LLM 接到爬蟲上」，Ariadne 讓**資源依賴之線**成為一等公民：追蹤哪些資源存在、哪些動作**產生（produce）**或**消耗（consume）**它們，並用這條線——連同 Web 狀態圖與規劃樹——決定何時深度規劃、何時續行一條半完成的工作流、以及何時某區域已塌縮成低收益迴圈而該被冷卻。

**貢獻（Contributions）。**

- **C1 — 結構接地、工作流感知的探索框架。** Ariadne 透過結構化觀察器、工作流機會偵測、把 producer 與 consumer 動作跨頁面／跨表單連結起來的資源依賴模型，以及在頁面無關填值填不齊時恢復合法送出的**表單完整性**接地步驟，將局部 DOM 互動轉為**可續行的工作流探索**（§3.2–§3.4）。
- **C2 — 一組通用停滯控制策略。** 以 *family*、*entity-chain*、*role-/auth-blocked frontier*、*modal/shell state*、*workflow-prerequisite gap* 等可重用狀態抽象為單位，Ariadne 抑制低收益迴圈，並在無 per-AUT 硬編下跨 AUT 泛化（§3.5）。
- **C3 — 可比的全棧覆蓋率蒐集管線。** 我們合併瀏覽器與伺服器覆蓋率、正規化各 AUT harness、固定量測分母，並為每筆量測標註可比性層級（comparability tier），使實證結論不被量測假象污染（§3.6、§4.2）。

---

## 2. 背景與動機（Background and Motivation）

### 2.1 以覆蓋率為導向的 Web GUI 測試

傳統爬蟲以最大化**狀態**發現為目標：Crawljax 由 DOM 變異建立 state-flow graph；後續工作加入片段／模型導引與 RL 式動作選擇。它們能抵達許多狀態，卻低度執行深層伺服器邏輯，因為缺少**任務（task）**——一個連貫、多步的使用者意圖——的概念。以覆蓋率缺口為導向的任務生成（TEMAC）重新框定問題：用已發現的頁面、轉移與**覆蓋率缺口**生成較高層次的任務，並將任務**規劃**與**執行**分離。

### 2.2 TEMAC 基線與我們的差異

我們以 TEMAC 為主要比較對象，並刻意沿用其評測受測應用。表 1 摘要對齊與差異之處。

**表 1. Ariadne vs. TEMAC（概念對照）。**

| 面向 | TEMAC | Ariadne |
| --- | --- | --- |
| 主要驅動 | 先廣泛探索，再多代理深度任務 | BFS/frontier ＋ family 優先**持續**運行；深度規劃**條件式**觸發 |
| 何時深挖 | coverage 停滯後建知識庫 → 切換至 LLM 代理 | 線上 opportunity score ＋ workflow gate；probe/supervisor 驗證 |
| 規劃輸入 | 已發現狀態、轉移、**LLM 推斷之未覆蓋功能**、domain knowledge | Sitemap/PlanTree/GraphPlan、structured widgets、低覆蓋檔案、**資源池** |
| 任務執行 | 專門 LLM 代理（4× GPT-4o）＋ UI-TARS actor | targeted planner（GPT-4o）＋ 結構化觀察器 widget 接地 ＋ 線上 micro-repair |
| 停滯處理 | 隱含於代理協作 | **顯式**通用停滯控制策略（§3.5）＋ 線上注意力稽核（§3.4.1） |
| 前置條件處理 | domain-knowledge 驅動 | 顯式 producer/consumer **資源依賴鏈** |
| 評估 | 六 AUT 平均覆蓋率、一小時預算 | 同六 AUT；覆蓋率標可比性層級；嚴格 30 分鐘 run 另行報告 |

因此，本文的研究框定**不是**「我們能否生成任務？」，而是**「我們能否把預算持續留在高收益工作流上，並挑出深度規劃勝過廉價 BFS 的那少數時機？」**

### 2.3 失效型態的抽象化（關鍵：這不是 per-AUT 修補）

我們在 run 中觀察到的、看似異質且 AUT 特定的症狀，其實是一組**小而固定**的失效型態的表面顯現（表 2）。有兩個性質對「如何構建、如何解讀」至關重要，也正是「泛化主張」與「per-AUT 調參」的分野：

1. **單一控制層、全體一致套用。** 表 2 中每一條策略在**每一個** AUT 的**每一次** run 都是開啟的——不存在為某個應用挑選補救手段的 per-AUT 開關、門檻表或程式分支。某個 AUT 出現在「見證者」欄，只是因為該型態在那裡最為顯著；此映射是**解讀結果的分析視角，而非構建配方**。多數型態由不只一個 AUT 見證，且數種在同一 run 內同時發生。
2. **策略內不含 AUT 特定識別字。** 策略只吃**通用** Web 慣例——`Id` 後綴參數在幾乎任何伺服器渲染應用中都代表一個資源 id；route family 由結構推導；shell／空白畫面由行為偵測——絕不吃手工建的 domain-noun 表（`story`、`payee`、`absence`）。per-AUT 的設定僅限於環境建置與覆蓋率 harness（§3.1、§3.6），那屬於評測基建，與探索方法正交。這正是讓 RQ3 成為真正的**遷移檢定**，而非「調參的換句話說」。

我們區分兩**類**失效。前四列是**探索策略**失效——低收益迴圈或錯置的 frontier——由 §3.5 的恆常停滯控制與 §3.4.1 的線上注意力稽核處理。最後一列是**接地**失效，由頁面無關表單處理器本身（§3.4）處理；接地不足的送出與錯置的探索是本質不同的問題，需要不同的修法。

**表 2. 通用失效型態與其 app-agnostic 控制策略。** *每條策略在所有 AUT 上恆常運行；見證者欄標示該型態最顯著之處，而非 per-AUT 設定。*

| 通用失效型態 | app-agnostic 控制策略（恆常開啟） | 見證 AUT（最顯著處） |
| --- | --- | --- |
| 同一物件低收益鏈（在某物件的 edit/detail/sibling 頁打轉） | entity-chain 冷卻 ＋ mutable-object 預算 | TimeOff（user edit/schedule/absences）、Agilefant（project/iteration edit） |
| 無工作流進展的殼層畫面（modal／spinner／空白「假進展」） | modal／shell 感知 | 4gaBoards；任何 SPA 型應用 |
| frontier 被 role／auth 阻擋 | pre-switch 保存 ＋ blocked-frontier 啟動 | Gadael（跨角色）；任何多角色應用 |
| 工作流前置條件未滿足（consumer 早於 producer 被嘗試） | producer→consumer 資源依賴推理 ＋ mutation-aware revisit（§3.4.1） | Parabank（帳號→交易）、Agilefant（建立→明細） |
| 多欄位表單接地不完整（「is required」牆；逐欄修復迴圈） | pre-submit 完整性掃描（§3.4） | Parabank／Agilefant；任何帶命名空間欄位的表單 |

---

## 3. Ariadne 方法（The Ariadne Framework）

### 3.1 架構總覽

Ariadne 是一個封閉的 **感知 → 決策 → 執行 → 評估** 迴圈，分為四層：

1. **初始化層** — 執行設定、runtime 參數化、AUT 環境建置（compose、覆蓋率 harness、健康檢查、bootstrap 憑證）。
2. **感知與分析層** — 頁面觀測、結構化解讀、語義資源過濾、DOM/表單/連結分析，產出穩定的**狀態表示**（§3.2）。
3. **決策與執行層** — 一個決策狀態控制器，在規則式策略路徑與 LLM 診斷／修復路徑間路由，再進行動作選擇與瀏覽器執行（§3.4）。
4. **回饋與評估層** — 結果診斷、圖／規劃記憶更新、覆蓋率／trace 評估、log／快照匯出、歷史回放／恢復回饋（§3.6）。

回饋層的記憶與覆蓋率增量會回流到感知層與決策層，形成閉環（圖 3.1）。

```mermaid
flowchart LR
    subgraph INIT["初始化層 §3.1"]
        A0["環境建置<br/>compose · harness · 憑證"]
    end
    subgraph PER["感知與分析層 §3.2"]
        P0["結構化觀察器<br/>widgets · roles · form fingerprint"]
    end
    subgraph DEC["決策與執行層 §3.4"]
        D0{"決策狀態控制器"}
        D1["規則式策略"]
        D2["LLM 診斷／修復"]
        D0 -->|"正常路徑"| D1
        D0 -->|"接地失敗/卡關"| D2
    end
    subgraph FB["回饋與評估層 §3.6"]
        F0["結果診斷"]
        F1["覆蓋率／trace 評估"]
    end
    subgraph MEM["共用記憶 §3.3"]
        M0[("Sitemap")]
        M1[("PlanTree")]
        M2[("ResourcePool")]
    end
    A0 -->|"就緒環境+種子帳號"| P0
    P0 -->|"結構化觀察"| D0
    D1 -->|"動作指令"| EX["瀏覽器執行"]
    D2 -->|"修復動作"| EX
    EX -->|"執行結果/DOM"| F0
    F0 -->|"診斷結果"| F1
    F1 -. "覆蓋率增量" .-> D0
    F0 -- "寫入更新" --> MEM
    MEM -. "工作記憶(現況/計畫/前置)" .-> D0
    MEM -. "接地提示" .-> P0
```

**圖 3.1** Ariadne 四層閉環：感知→決策→執行→評估，並由三種共用記憶（§3.3）作為橫向工作記憶回饋前兩層。

一個貫穿全系統的設計約束是**頁面無關性（page-agnosticism）**：沒有 `if goal == LOGIN` 分支，也沒有頁面型別推斷。任何帶表單欄位的頁面都由**單一**通用表單處理器處理；專門化來自**記憶與資源**，而非硬編的 per-page 邏輯。重訪某個 UI 狀態時，代理先在狀態圖中查詢歷史成功的動作 payload 並重用；否則從資源池加合成資料產生器填值。送出成功一律以**狀態轉移**（新 UI hash ≠ 舊）或明確成功訊號判定。

### 3.2 感知：結構化觀察器與狀態表示

Ariadne 偏好**結構化的 DOM/role/text/selector 訊號，而非只靠截圖**。感知層：

- 觀測即時頁面（URL、title、DOM、可互動元素）；
- 抽取**結構化觀察器**摘要——widgets、sections、roles、form fingerprints、input affordances——比原始 DOM 在重繪間更穩定；
- 偵測表單、連結、錯誤訊息、成功訊號、頁面型別；
- 進行**語義資源過濾**：只保留與當前節點所需資源相關的可互動元素，捨棄導覽雜訊；
- 產出以 UI hash 為鍵的**狀態節點**，附帶 `captured_resources` 提示。

結構化觀察器是下游一切的接地基底：工作流機會評分、widget 層級動作選擇、UI 轉移後的即時 re-grounding，全都讀它而非感知選擇器（我們發現後者會誤中錯誤元素，如泛用的 `button[type="button"]` navbar toggle，污染訊號）。

### 3.3 記憶：Web 狀態圖、規劃樹與資源池

Ariadne 維護三種互補記憶：

- **Sitemap（WebGraph）** — 有向 Web 狀態圖。節點是觀測到的 UI 狀態（`ui_hash`、`url`、`captured_resources`）；邊是帶 `action_type` 與目標定位器的轉移，加上 success/dead-end 標記與導覽失敗權重。回答「我去過哪、哪些轉移可行、哪裡是死胡同」。
- **PlanTree** — 任務規劃樹，把高層目標拆成有前/後條件與狀態的有序子任務，並含用於重試／恢復的**替代**分支。回答「我要達成什麼、某步失敗時如何修」。
- **資源池（Resource Pool）** — 具區辨性的記憶。一組帶型別的 `Resource(type, value, status)`（如 `CREDENTIAL`、`ACCOUNT_ID`）。每個觀測／執行的動作都被分類為某資源型別的 **producer** 或 **consumer**（語義角色分類）。這讓工作流前置條件變得顯式：一個 consumer 節點在其所需資源存在前**尚未就緒**；當資源缺失時，Ariadne 可在重試前插入對應的 **producer** 節點——這正是 Parabank 式跨表單帳號 ID 重用背後的機制。

Sitemap 回答**世界狀態**；PlanTree 回答**任務計畫**；資源池回答**什麼必須先存在**。三者合起來，把「找下一個可點元素」變成「找下一個**資源就緒**、依賴滿足的步驟」（圖 3.4）。

#### 3.3.1 Sitemap：Web 狀態圖及其更新規則

Sitemap 是一張逐步建立的有向圖 $G=(S,E)$。每觀測到一個新頁面狀態即新增一個節點 $s\in S$，以 `ui_hash`（結構化觀察器摘要的雜湊）為鍵——因此**視覺上不同但結構相同**的頁面會塌縮為同一節點，避免重複探索。每執行一個動作並造成狀態轉移，即新增一條邊 $e\in E$，攜帶 `action_type`、目標定位器與結果標記。更新規則如下：

- **節點**：`new ui_hash` → 新增 `StateNode(ui_hash, url, captured_resources)`；`captured_resources` 記錄此頁抽取到的資源提示（如出現 `ACCOUNT_ID` 的 `<select>`）。
- **成功邊**：送出後 `新 ui_hash ≠ 舊` 或出現成功訊號 → 標記 `success`，並把成功的動作 payload 存於邊上供**重訪重用**。
- **失敗／死胡同**：無狀態轉移或出現錯誤 → `nav_fail_weight++`；權重過高的邊在 frontier 評分中被降權，反覆無收益的節點標為 `dead-end`。

圖 3.2 以登入流程為例（貫穿本節的 worked example）。

```mermaid
flowchart TD
    START(("初始")) -- "進入 AUT" --> S0
    S0["s0 · /login<br/>widgets: email, password, LoginBtn<br/>captured: —"]
    S1["s1 · /dashboard<br/>captured: SESSION ✔<br/>(success)"]
    S2["s2 · /login?error<br/>nav_fail_weight+1<br/>(dead-end)"]
    S3["s3 · /absences/new<br/>widgets: 表單<br/>captured: —"]
    S0 -- "fill+submit(合法)<br/>action=form_submit · success" --> S1
    S0 -- "fill+submit(非法)<br/>action=form_submit · fail" --> S2
    S1 -- "click『New Absence』<br/>action=click" --> S3
```

**圖 3.2** Sitemap worked example：節點以 `ui_hash` 為鍵、記錄 `captured_resources`；成功邊保存可重用 payload，失敗邊累加 `nav_fail_weight` 並標記 dead-end。

#### 3.3.2 PlanTree：任務規劃樹與失敗恢復

PlanTree 不記錄頁面，而記錄**一個高層目標如何被拆解並推進**。每個 `PlanningNode` 帶 `goal`、`pre_conditions`、`post_conditions`、`status`（`PENDING`/`ACTIVE`/`SUCCESS`/`FAILED`）與子節點；並含**替代分支**用於重試／恢復。子任務只有在其 `pre_conditions` 滿足時才可被啟動——這與資源池（§3.3.3）耦合：若前置為某資源，該資源不存在時此子任務即 blocked。圖 3.3 續用登入後「申請請假」的目標。

```mermaid
flowchart TD
    G(["Goal: 申請請假<br/>status=ACTIVE"])
    T1["T1 · 開啟 /absences/new<br/>pre: SESSION · status=SUCCESS"]
    T2["T2 · 填寫請假表單<br/>pre: 表單欄位 · status=ACTIVE"]
    T3["T3 · 送出<br/>post: 狀態轉移"]
    T4(["T4 · 驗證成功訊號"])
    A1["alt · 欄位接地失敗<br/>→ live micro-repair (§3.4)"]
    G -->|"展開子任務"| T1
    T1 -->|"SESSION 就緒"| T2
    T2 -->|"欄位已填"| T3
    T3 -->|"狀態轉移成功"| T4
    T3 -. "grounding fail" .-> A1
    A1 -. "repair 後重試" .-> T3
```

**圖 3.3** PlanTree worked example：目標拆成有前/後條件的有序子任務；`T3` 送出失敗時走替代分支 `A1`（micro-repair）再回接，而非直接放棄整棵樹。

#### 3.3.3 資源運用：跨表單真實 ID 的收割與重用

**資源池（Resource Pool）** 是具區辨性的記憶：一組帶型別的 `Resource(type, value, status)`（如 `CREDENTIAL`、`ACCOUNT_ID`、`STORY`）。每個觀測／執行的動作都被分類為某資源型別的 **producer** 或 **consumer**，使工作流前置條件變得顯式——一個 consumer 在其所需資源存在前**尚未就緒**。Ariadne 以**三個層次**運用資源依賴，本文明確區分「實際運行」與「設計／消融」以避免誇大（見表 3.3.a）：

**表 3.3.a 資源運用的三個層次與其運行狀態。**

| 層次 | 機制 | 旗標／狀態 | 是否用於最佳結果 |
| --- | --- | --- | --- |
| (a) 填值層 | 跨表單**真實 ID** 收割與重用 | `RESOURCE_ID_REUSE`（**預設 ON**） | ✔ 是（Parabank 突破主因） |
| (b) 線上層 | producer→consumer **mutation-aware revisit** | `ENABLE_ONLINE_ATTENTION_AUDIT`（ON，§3.4.1） | ✔ 是 |
| (c) 規劃層 | 把資源變更展開為跨頁／跨角色**依賴鏈** | `ENABLE_RESOURCE_DEPENDENCY_CHAINS`（**預設 OFF**；`resource-chain` profile） | ✘ 否（設計／消融因子） |

**(a) 填值層——實際帶來 Parabank 突破的機制。** 這是規則式、預設開啟的核心。運作分三步（實作於 `strategies/form_ops.py`）：

1. **收割（rule-based）** — `_harvest_real_ids_from_page` 從頁面 URL、`href`／`action` 連結與 `<select>` options 掃出真實 ID，依型別分桶：辨識依據是**通用的 `Id` 後綴慣例**（`storyId=42`→`STORY`、`fromAccountId`→`ACCOUNT`），**不使用**任何 domain-noun 對照表——這是它能跨 AUT 泛化的關鍵。收割結果寫入 per-run `_resource_id_pool` 並落地為 `logs/resource_id_pool.json`。
2. **配對（rule + LLM）** — 後續表單欲填某識別欄位時，`_identity_role_key` 以欄位名的**終端 token** 為鍵取池中同角色的真實值（`fromAccountId`→`account`、`payee.account`→`account`）；當目標是泛化 reference 欄位（如 Agilefant 的 `#objectIdInput`）時，改由既有 Phase 2 escalation 的 **LLM** 完成 id→欄位配對（池已餵給它）。
3. **守門** — `_is_real_resource_id` 要求值含數字且無空白，擋掉 `Springfield`／`John` 之類非 ID 混入池中。

*Worked example（Parabank）*：開戶頁的 `fromAccountId` `<select>` 提供真實帳號 ID → 收割入 `ACCOUNT` 桶 → 之後 billpay 的 `payeeAccount` **text** 欄位以同角色鍵取回該真實 ID 填入，而非合成的 `"test"`。這打通了先前因「無既有帳號」而永遠被擋的交易工作流（圖 3.5）。

> **設計 lesson（thesis 值得記述）**：`_identity_role_key` 最初以「字串任意位置含 marker」配對，導致把 parabank `customer.firstName`／`city`／`username` 都誤判為 reference 並全填同一個帳號 ID，反而破壞註冊（首次上線 28→25.4 退步）。改為**只認終端 token** 後修復。這也是 §2.3「策略只吃通用慣例、不吃 domain-noun 表」原則的具體案例。

**(b) 線上層。** 由 §3.4.1 的 mutation-aware revisit 實現：一旦某 producer 動作建立了物件，注意力被導回原本被前置條件擋住的 consumer 路由。與 (a) 互補——(a) 讓 consumer 表單「填得對」，(b) 讓探索「回得去」那個 consumer。

**(c) 規劃層（設計／消融）。** `ENABLE_RESOURCE_DEPENDENCY_CHAINS` 把單一資源變更展開為跨頁／跨角色的依賴鏈規劃。此路徑**預設關閉**，僅由 `resource-chain` profile 啟用，作為 RQ2 的消融因子（§4.4 B12）；本文**不**將最佳結果歸因於它。

三記憶的分工與回饋見圖 3.4：Sitemap 提供「現在在哪／去過哪」，PlanTree 提供「要完成什麼／失敗如何修」，資源池提供「什麼必須先存在」；決策層取三者交集，選出**資源就緒且依賴滿足**的下一步，執行後三種記憶同步更新，形成記憶驅動的探索閉環。

```mermaid
flowchart LR
    SM[("Sitemap<br/>世界狀態")] -->|"現在在哪/去過哪"| D{"決策：<br/>下一步"}
    PT[("PlanTree<br/>任務計畫")] -->|"要做什麼"| D
    RP[("ResourcePool<br/>前置條件")] -->|"資源是否就緒"| D
    D -->|"選定步驟"| NA["resource-ready 且<br/>依賴滿足的步驟"]
    NA -->|"動作指令"| EX["執行"]
    EX -->|"執行結果"| UP["更新記憶"]
    UP -->|"新狀態/邊"| SM
    UP -->|"任務進度"| PT
    UP -->|"新資源 ID"| RP
    RP -. "缺資源時" .-> PR["插入 producer 節點<br/>(§3.4.1 mutation-aware revisit)"]
    PR -->|"補上前置任務"| PT
```

**圖 3.4** 三記憶協同：決策取 Sitemap／PlanTree／ResourcePool 交集選下一步；當 consumer 缺前置資源時，插入 producer 節點並（經 §3.4.1 的 mutation-aware revisit）在資源產生後導回原本被擋住的下游路由。

圖 3.5 細化填值層 (a) 的收割→配對→重用流程。

```mermaid
flowchart TD
    SRC(["來源頁面<br/>URL / href / action / &lt;select&gt; options"])
    SRC -->|"頁面原始文字/屬性"| HARV["收割 (rule)<br/>_harvest_real_ids_from_page<br/>依通用 Id 後綴慣例分桶"]
    HARV -->|"候選 ID"| GATE{"守門<br/>_is_real_resource_id<br/>(含數字·無空白)"}
    GATE -- "否(假值)" --> DROP(["丟棄 (Springfield/John…)"])
    GATE -- "是(真實 ID)" --> POOL[("_resource_id_pool<br/>ACCOUNT: [12345,…]<br/>STORY: [42,…]<br/>→ logs/resource_id_pool.json")]
    POOL -->|"依型別取用"| MATCH{"配對目標欄位"}
    MATCH -- "同名識別欄位<br/>(rule: 終端 token)" --> R1(["填入真實 ID<br/>fromAccountId→payeeAccount"])
    MATCH -- "泛化 reference 欄位<br/>(LLM: Phase 2 escalation)" --> R2(["填入真實 ID<br/>#objectIdInput"])
```

**圖 3.5** 填值層跨表單真實 ID 收割與重用：規則式收割（通用 `Id` 慣例）＋守門入池，再以終端-token 規則或 LLM escalation 配對到後續表單的識別欄位，取代合成假值。

### 3.4 工作流感知探索

預設驅動器是**帶 family 優先的 BFS/frontier 探索**——便宜，且仍是主要覆蓋率來源。在其之上，深度 LLM 規劃**條件式**觸發：

- **Targeted opportunity trigger。** 一個線上 opportunity score 決定何時開一個有界的 targeted-task window。關鍵是它被 gate 住：**workflow gate** 在頁面只有導覽脈絡而無真正表單／工作流控制項時拒絕觸發；**nav-task rejection** 過濾器把「去 Categories/Recent/Users」這類一鍵導覽任務丟回 BFS。（旗標：`ENABLE_TARGETED_OPPORTUNITY_TRIGGER`、`TARGETED_REJECT_NAV_TASKS` 等。）
- **Local opportunity scope。** targeted 任務留在當前高收益 family 附近（含 parent/child family 匹配，使 `/admin/manage` 與 `/admin/manage/privileges` 視為相容），而非全域跳躍。
- **Targeted planner ＋ 即時接地。** 規劃器發出*意圖*；結構化觀察器把它接地到具體 widget，每個 widget 暴露 `allowed_actions`，規劃器只能從中選。
- **Live micro-repair。** 因為「點擊開啟表單」會改變 UI，Ariadne **每個任務動作後重新觀測**，並把下一步語義動作對*最新*的結構化觀察器快照重新接地；接地失敗時，向 live micro-planner 請求一個有界的**修復**步驟，而非立即放棄任務。

#### 3.4.1 線上注意力稽核（Online attention audit）— LLM 導引的 frontier 重新分配

上述 targeted trigger 負責*執行*工作流；**線上注意力稽核**則是互補、且經驗上收益最高的 LLM 掛鉤（§5 的最佳結果來自它）。關鍵在於**它不產生動作**——其 system prompt 明確規定，它唯一的工作是決定*哪些候選 URL 與頁面 family 下一步值得更多注意力*。執行權完全留給規則式 BFS/frontier 驅動器；稽核只重新加權該驅動器的優先序。這使深度 LLM 推理既**便宜**（每次稽核一個有界呼叫）又**安全**（永遠不會吐出壞動作），卻能修正 §1 的兩種失效型態。

- **何時觸發。** 稽核是週期性且*證據 gated*，非每步：任一條件成立即觸發——時間間隔（約 90–120 秒）、足量的**狀態／URL 成長**（自上次稽核起 ≥40 新狀態或 ≥8 新 URL）、**coverage 停滯**（≥20–25 步無增益），或**mutation 證據**（近期 create/update/prerequisite 訊號加上活躍的 mutation 脈絡）。最小起始步數與最小稽核間隔限制其頻率。
- **可選範圍。** 候選集是封閉的、取自記憶，故模型無法憑空捏造目標：被忽略的可見連結、Sitemap 未訪問邊，加上 mutation 衍生候選——*created-object contexts*、*workflow todos*（`state_transition_revisit`／`prerequisite_route_reached`）、*prerequisite-followup windows*（皆取自 §3.3 的資源／規劃記憶）。
- **它看到什麼。** 當前 URL/family、觸發原因、即時覆蓋率（line/branch/stall）、精簡結構化觀察器快照（頁型別＋至多 10 個元素）、圖脈絡（productive vs. dead-end families、attention notes），以及*近期注意力統計*——已被 boost 過的歷史，以避免重複 boost 同一目標。
- **它回傳什麼**（受限 JSON、temperature 0）：至多 **3 個 `boost_urls`**、**2 個 `boost_families`**、**2 個 `deprioritize_families`**，各附理由。這些映射為有界、限時的 frontier 分數調整：被 boost 的 URL 獲得會衰減的加分（約 1.25–4.0）持續約 24 步、清除其 cooldown/route-pressure、並排入 *family-breakthrough* 佇列；被 boost 的 family 獲較小加分並可設短期 local focus；被降權的 family 獲輕度扣分（約 1.0–2.0）持續約 20 步。**repeat-boost 衰減**防止固著於同一 family/URL，除非有新的 mutation 證據再現。
- **Mutation-aware revisit — 關鍵構想。** 平常「已訪問路由」是低優先。當 create/update/prerequisite 訊號存在時，稽核**反轉**此判斷：重訪已見路由變得有價值，因為其底層狀態可能已改變。這正是打破 Parabank 與 Agilefant 平台的機制（§5）：一旦某個 **producer** 動作建立了物件（一個帳號、一個 story），注意力就被導*回*先前被前置條件擋住的 **consumer** 路由——這是 §3.3 資源依賴之線的**線上實現**，也是 §3.5 離線停滯控制的**線上對應物**。

圖 3.6 摘要整個稽核迴圈：由證據 gate 觸發 → 從記憶蒐集封閉候選集 → 一次有界 LLM 呼叫產出受限的 boost/deprioritize → 映射為有時限、會衰減的 frontier 分數調整 → 回饋給規則式驅動器（稽核本身**不執行任何瀏覽器動作**）。

```mermaid
flowchart TD
    T{"證據 gate<br/>時間 / 狀態成長 / coverage 停滯 / mutation 訊號"}
    T -- "皆不成立" --> SKIP(["跳過（續行 BFS）"])
    T -- "任一成立" --> C["蒐集封閉候選集<br/>未訪問邊 · 被忽略連結<br/>created-object / workflow-todo / prereq-window"]
    C -->|"候選集+覆蓋率快照"| LLM["一次有界 LLM 呼叫 (temp=0)<br/>輸入: 覆蓋率 · 結構化快照 · 近期注意力"]
    LLM -->|"受限 JSON"| OUT["受限輸出<br/>≤3 boost_urls · ≤2 boost_families<br/>≤2 deprioritize_families"]
    OUT -->|"權重調整指令"| ADJ["有時限·會衰減的 frontier 調整<br/>boost≈1.25–4.0/24步 · penalty≈1–2/20步<br/>repeat-boost 衰減"]
    ADJ -->|"重排後前沿佇列"| FR["規則式 BFS/frontier 驅動器<br/>(唯一實際執行動作者)"]
    FR -. "產出新 mutation 訊號" .-> T
```

**圖 3.6** 線上注意力稽核迴圈。它只在證據 gate 觸發時以**單次有界 LLM 呼叫**重新加權 frontier 優先序；執行權完全留給規則式驅動器，故深度推理既便宜又永不吐出壞動作。

稽核由 `ENABLE_ONLINE_ATTENTION_AUDIT` 開啟；*online-attention* run profile 把它與 `LLM_PLANNING`、`ENABLE_LLM_VALUE_ESCALATION` 組合（§4.3）。每個決策都記錄於 `logs/online_attention_audit_history.json` 供事後歸因。

此外，兩個可消融的工具驗證並恢復可疑狀態：**Verified Probe**（對候選連結／控制項做 micro-deep 探測，接地於結構化觀察器候選，微小增益視為弱成功並冷卻）與 **Supervisor**（對卡住／假完成狀態的獨立恢復機制，採「先確定性救援、再 LLM 救援」策略，於 LLM 額度耗盡時亦能保存進度）。

#### 3.4.2 狀態變更重放與 graceful context refresh

§3.4.1 的 mutation-aware revisit 在**執行層**由 state-change replay（`STATE_CHANGE_REPLAY`，由 *online-attention* profile 開啟）實現：當一次資源 create／edit（表單或 widget）改變世界狀態後，重訪先前已見、但其渲染狀態可能已演化的頁面。然而**單純重訪不夠**——hot-session 重訪會命中瀏覽器快取、且沿用同一 session，伺服器不會重新渲染，於是重訪覆蓋 0 新行。

為此，Ariadne 加入 **graceful context refresh**（`STATE_CHANGE_CONTEXT_REFRESH`）：每累積 N 次**已提交的寫入**，刻意丟棄 cookie ＋ HTTP 快取並重新進入 AUT，強制伺服器對演化後的世界狀態**重新渲染每個重訪頁面**；登入不還原（由 auth guard 於下一步重登）。這是先前「意外 browser-rebuild 覆蓋增益」的**刻意、無崩潰版本**——實測曾在單次刷新後一次帶入 +383 行。圖 3.7 對比兩種重訪。

```mermaid
flowchart TD
    W(["資源寫入提交<br/>(create/edit 改變世界狀態)"])
    W -->|"世界狀態已變"| R["重訪先前頁面"]
    R -->|"帶當前 session/cache"| H{"session／快取狀態？"}
    H -- "hot-session 重訪<br/>(cache hit·同 session)" --> Z(["伺服器不重渲染<br/>→ 覆蓋 0 新行 ✗"])
    H -- "每 N 次提交：<br/>graceful context refresh<br/>(丟 cookie+cache·重進)" --> S(["伺服器對演化狀態重渲染<br/>auth guard 重登<br/>→ +N 新行 ✔ (實測 +383/hop)"])
```

**圖 3.7** 狀態變更重放：hot-session 重訪因快取／同 session 覆蓋 0 新行；graceful context refresh 每 N 次提交丟 cookie＋cache 重進，逼伺服器重渲染演化後狀態，是意外 rebuild 增益的刻意版本。

#### 3.4.3 輸入多樣性戰役（分支覆蓋的正向終局策略）

當**廣度耗盡**——frontier 已空、可寫表單皆已提交過——agent 原本會 dead-end。Ariadne 改以**輸入多樣性戰役（input diversity campaign）**作為正向終局策略：回訪一個**已成功提交過寫入**的表單並重新填值；填值迴圈的**等價類輪替（equivalence-class rotation）**每輪推進到下一類輸入——`valid → excessive → zero → negative → boundary`——因而觸發 happy path 從未走到的伺服器驗證分支（圖 3.8）。此機制解釋了 form-heavy AUT（如 Parabank）為何 **branch coverage（~60–65%）遠高於 line coverage**：agent 在少數交易端點上以多樣輸入窮盡其分支，而非展開更多頁面。

```mermaid
flowchart TD
    START(["已提交寫入的表單"])
    START -->|"取下一等價類重填"| ROT{"等價類輪替"}
    ROT -- "valid" --> B1["happy path<br/>→ 分支: 驗證通過"]
    ROT -- "excessive(超上限)" --> B2["→ 分支: 超額拒絕"]
    ROT -- "zero" --> B3["→ 分支: 零值檢查"]
    ROT -- "negative" --> B4["→ 分支: 負值拒絕"]
    ROT -- "boundary" --> B5["→ 分支: 邊界條件"]
    B1 -->|"覆蓋新驗證行"| DONE(["涵蓋各驗證分支"])
    B2 --> DONE
    B3 --> DONE
    B4 --> DONE
    B5 --> DONE
```

**圖 3.8** 輸入多樣性戰役：對已提交表單以等價類輪替重填，逐輪打到 happy path 未達的驗證分支——form-heavy AUT 高 branch／低 line 的來源。

**送出後 write-effect awareness。** 上述所有寫入機制都依賴一個誠實的成功判定：每次送出後，Ariadne 以 `_is_save_request` 過濾驅動器攔截到的 XHR／fetch，判定是否有**真實寫入**（create／save／update POST）提交，藉此區分「真實 commit」與 **silent no-op**（送出但伺服器端什麼都沒改）。silent no-op **不計為進展**，避免把假成功餵給停滯控制與 §3.4.3 的飽和判定。表單填值本身另有兩個通用（無 per-AUT 名）的完整性保險：**pre-submit 完整性掃描**（`_sweep_required_empty_fields`；伺服器表單不設 HTML `required`，故送出前填滿所有可見空欄）與 **confirm 欄位鏡射**（`_sync_confirm_fields`；把 confirm／verify／repeat 欄位同步為其 base 欄位的當前值）。

### 3.5 通用停滯控制（Generalized stagnation control）

這是研究份量最重、也是表 2 所驅動的元件。這些策略構成一個**單一、恆常開啟的控制層**：全部在所有 AUT 上運行，無一被 per-app 挑選，無一含 AUT 特定識別字（§2.3）。與其逐一 AUT 修補，Ariadne 在可重用的*狀態抽象*上偵測並控制低收益迴圈：

- **族層級低收益降權。** 某*頁面 family* 被反覆造訪卻無新覆蓋時，整個 family 降權，而非單一 URL。
- **Entity-chain 冷卻。** 同一*業務物件*的 sibling 頁（某使用者的 edit/detail/schedule/absences）空轉無收益時，整條鏈冷卻。
- **Modal／shell 感知。** 只有殼層、彈窗、spinner 或空白的畫面被辨識為*假進展*，不計為工作流推進。
- **Blocked-frontier 啟動 ＋ pre-switch 保存。** 當前 role/auth 到不了的高價值目標會被*保存*；當 role 切換或 auth 改變解除阻擋時，優先*啟動*而非遺失。
- **Auth evidence scoring。** 登入成功以多種正反訊號判定，而非單一線索，避免假登入被當真、也避免誤殺有效 session。
- **前置條件敏感的續行。** 由資源池（§3.3）支撐：缺輸入的 consumer 工作流觸發 producer 插入，而非反覆失敗嘗試。

### 3.6 可比的全棧覆蓋率

覆蓋率可比性被視為一等實驗前提，而非註腳：

- **瀏覽器＋伺服器合併。** 前端互動覆蓋率與後端邏輯覆蓋率合併（Istanbul 相容 collector）。
- **固定分母插樁。** 探索前先對所有生產伺服器原始碼插樁，固定一個零計數宇宙，避免漂移分母假象（曾有動態 V8 adapter 只報已執行範圍：49 statements / 21 branches，經 source 插樁修正為 8,981 / 2,762）。
- **各 AUT harness 正規化與版本對齊**（如建置確切的 `gadael@0.1.4` 受測版本）。
- **可比性層級標註。** 每筆量測標為：*paper-comparable*（如 TimeOff 全應用）、*server-source-only*（如 Gadael，尚非全應用可比）、或 *internal-only*（如 NodeBB，僅供機制開發、排除於六 AUT 平均）。

---

## 4. 實驗設計（Experimental Setup）

### 4.1 受測應用（AUT）

我們沿用 TEMAC/WebRLED 的六個開源 AUT——**Realworld**（部落格）、**4gaBoards**（協作）、**TimeOff**（請假）、**Gadael**（請假管理）、**Parabank**（金融）、**Agilefant**（專案管理）——涵蓋多角色、表單密集、工作流密集、殼層密集等型態。NodeBB **僅**用於內部機制開發，排除於論文平均之外。

> 透明度：六個 AUT 目前皆能產出覆蓋率，但可比性層級不同、且 run 間變異顯著。TimeOff 與 Realworld 有穩定全應用 harness；Gadael 目前為 *server-source-only*（固定分母 9,305 statements / 2,893 branches）；4gaBoards、Parabank、Agilefant 能產出覆蓋率但最佳 run 尚不穩定／可重現。所有最終宣稱僅在標明層級下作出。`[PENDING：鎖定各 AUT 可比性層級並補足重複次數。]`

### 4.2 度量與可比性規則

主度量：固定分母下的**行（line）與分支（branch）覆蓋率**，加上**覆蓋率-時間曲線**。**與 TEMAC 對齊的協定**：TEMAC 論文（Table III）以 **line coverage** 為主度量、**每個 AUT 一小時預算、重複三次取平均**；因此 RQ1 主表（表 3）的 Ariadne 欄必須以相同的 line-coverage／1 小時／三次平均產生，方可逐 AUT 對比。可比性規則：(1) 同 AUT、同 scope、固定分母——server-only 與 whole-app 數字不得平均在一起；(2) 對 TEMAC 報告值作宣稱須重現其一小時預算與重複次數——我們的評測 run **多數已採約 1 小時預算**（與 TEMAC 一致），故主要待補的是「同一鎖定設定重複三次取平均」而非預算對齊；任何嚴格 30 分鐘之診斷 run 仍**另行**報告、不與 TEMAC 的 1 小時平均並列；(3) 每次 run 記錄 feature flags、LLM model/quota 狀態、bootstrap 憑證流程與 coverage checkpoint；(4) 若 targeted planning／probe／supervisor 實際未觸發（如被 LLM quota 擋住），結果僅歸因於結構驅動器。

### 4.3 模型與 run profile

為與 TEMAC 的四個 GPT-4o 規劃代理公平比較，預設比較模型為 **GPT-4o**（`gpt-4o-mini` 僅供低成本 smoke run）。我們明確指出：Ariadne 以結構化觀察器與 widget 接地執行動作，**不重現** TEMAC 的 UI-TARS actor，故不宣稱完整重現 TEMAC 的代理堆疊。

實驗以命名 profile 啟動，固定 LLM 掛鉤與能力層級（旗標對應見附錄 A）。**設計上，這些 profile 不是一條單線階梯，而是一個以 `role-value` 為共同基底的 2×2 因子設計**：Ariadne 在規則式基底之上有**兩個彼此正交的 LLM 決策掛鉤**——(i) **targeted 任務窗**（`aligned-planning` 開啟：opportunity trigger ＋ workflow gate ＋ live micro-planner／repair，§3.4）與 (ii) **線上注意力稽核**（`online-attention` 開啟：`ENABLE_ONLINE_ATTENTION_AUDIT`，§3.4.1）。四種組合對應四個 profile，另加 `dom-baseline` 作為「無任何導引」的下限。

**基底與下限：**

| Profile | 意義 | 對應論文模組 |
| --- | --- | --- |
| `dom-baseline` | 純高吞吐 DOM 廣度爬取；結構化／LLM／probe 全關——結構化前的**絕對下限** | — |
| `role-value` | ＋結構化觀察器、graph memory、frontier 優先、workflow-opportunity、family-local、role cycling（**全規則式、無 LLM 決策掛鉤**）——2×2 的**共同基底** | §3.2、§3.3、§3.4（規則層）、§3.5 |

**2×2 因子（皆建構於 `role-value` 之上）：**

| | 注意力稽核 OFF | 注意力稽核 ON |
| --- | --- | --- |
| **targeted 窗 OFF** | `role-value`（基底） | `online-attention`（僅稽核）**← 目前最佳** |
| **targeted 窗 ON** | `aligned-planning`（僅 targeted） | **`full-llm`（兩者皆開）** |

每個組合的意義與其所隔離的貢獻：

- **`role-value` → `aligned-planning`**：隔離 **targeted 任務窗**的淨貢獻（LLM 生成有界任務並即時接地／修復）。
- **`role-value` → `online-attention`**：隔離**線上注意力稽核**的淨貢獻——這才是稽核的**正確單因子對照**（兩者僅差 `ENABLE_ONLINE_ATTENTION_AUDIT`）。Ariadne 目前的最佳結果來自此格。
- **`aligned-planning`／`online-attention` → `full-llm`**：檢驗兩個 LLM 掛鉤是**可疊加（additive）**、**冗餘**、或**互相干擾**。`full-llm` 是先前缺漏的組合格，本文新增之，以完成 2×2；它直接回答「把兩套 LLM 機制同時開，會不會比單獨用注意力稽核更好」。（`full-llm` 讓兩掛鉤皆維持**線上／條件式**介入——關閉 targeted 窗的 timed fallback，以免引入「分階段」這個與 2×2 正交的第三變因。TEMAC 式分階段版本另作獨立 profile 探討。）

> **更正說明。** 早期草稿曾把此四者描述為單線累積階梯、並宣稱「`aligned-planning`→`online-attention` 隔離注意力稽核」——這是**錯的**：`aligned-planning` 與 `online-attention` 是 2×2 中**互斥的兩個單掛鉤格**（前者 targeted-only、後者 audit-only），並非累積關係；稽核的正確單因子對照是 `role-value`→`online-attention`。

### 4.4 消融實驗設計（明確、可執行）

所有 run 透過 `parallel_launcher.py` 啟動，預設 **30 分鐘**預算（樂觀時才 60 分鐘），每格 **≥3 次重複**，報告**中位數**（對單次崩潰穩健）與 range。

#### 消融 A — 2×2 LLM 掛鉤因子設計（回答 RQ2a：兩個 LLM 掛鉤各值多少、是否疊加？）

在六個 AUT 上各跑五個 profile（`dom-baseline`、`role-value`、`aligned-planning`、`online-attention`、`full-llm`），取每格中位數，畫成覆蓋率-時間曲線。四個關鍵對照：

| 比較 | Δ 回答的問題 |
| --- | --- |
| `dom-baseline` → `role-value` | 規則式結構接地、工作流感知探索本身的貢獻 |
| `role-value` → `aligned-planning` | **targeted 任務窗**的淨貢獻 |
| `role-value` → `online-attention` | **線上注意力稽核**的淨貢獻（稽核的正確單因子對照；＝打破 Parabank/Agilefant 平台的機制） |
| `{aligned-planning, online-attention}` → `full-llm` | 兩個 LLM 掛鉤**是否可疊加**（additive／冗餘／干擾） |

> **執行指令範例：** `python parallel_launcher.py --aut parabank --profile full-llm`（其餘 profile 同理）。六 AUT × 5 profile × 3 重複 = **90 runs**。`full-llm` 為本文為完成 2×2 而新增的組合格（GUI 按鈕與 `run_ablation.sh` 皆已提供）。

#### 消融 B — 單因子 leave-one-out（回答 RQ2b：從完整系統拿掉某模組掉幾分？）

以 `online-attention`（完整）為基準，每次只關掉一個旗標（或把預設關的打開），其餘不動。這隔離每個模組的邊際貢獻。

| # | 覆蓋更動 | 對應論文模組 | 預期最受影響的 AUT |
| --- | --- | --- | --- |
| B1 | `ENABLE_STRUCTURED_OBSERVER=0` | 結構化觀察器接地（§3.2） | 全部（接地基底） |
| B2 | `ENABLE_FRONTIER_PRIORITY_POLICY=0` | frontier 優先（§3.4） | 表單／工作流密集 |
| B3 | `ENABLE_FAMILY_LOCAL_EXPLORATION_MODE=0` | family-local／entity-chain 局部性（§3.5） | TimeOff、Agilefant |
| B4 | `ENABLE_ROLE_VALUE_SWITCHING=0` ＋ `ENABLE_ROLE_CYCLE_EXPLORATION=0` | role cycling／blocked-frontier（§3.5） | Gadael |
| B5 | `ENABLE_TARGETED_MICRO_REPAIR=0`（併 `ENABLE_TARGETED_LIVE_MICRO_PLANNER=0`） | live micro-repair（§3.4） | 表單密集 |
| B6 | `TARGETED_REJECT_NAV_TASKS=0` | workflow gate／nav 拒絕（§3.4） | 導覽密集（4gaBoards、Gadael） |
| B7 | `ENABLE_VERIFIED_PROBE=0` | Verified Probe（§3.4） | 需驗證的深挖 |
| B8 | `ENABLE_SUPERVISOR_TOOL=0` | Supervisor 恢復（§3.4／§3.5） | 殼層密集（4gaBoards） |
| B9 | `RESOURCE_ID_REUSE=0` | 跨表單 real-ID 重用／表單完整性（§3.3、C1） | **Parabank、Agilefant** |
| B10 | `INLINE_EDIT_WIDGET=0` | inline-edit／create step-plan recipe（§3.4） | **Agilefant** |
| B11 | `ENABLE_ONLINE_ATTENTION_AUDIT=0`（自 `online-attention` 關掉 ＝退回 `role-value`） | 線上注意力稽核（§3.4.1） | Parabank、Agilefant |
| B12 | `ENABLE_RESOURCE_DEPENDENCY_CHAINS=1`（**目前預設關，打開**；即 `resource-chain` profile） | planner 層資源依賴鏈規劃（§3.3） | Parabank（探索性） |
| B13 | `WRITE_SATURATION_GATE=1`（**目前預設關，打開**） | 寫入飽和 breadth gate（§3.4.3 相關） | Parabank（**誠實負面**：binary gate 曾造成 net regression，故預設關；列此以記錄「試過但不採用」） |

> B9–B12 是與 C1／資源依賴主張最相關的四個開關，優先在 Parabank/Agilefant 上跑。**B11 等同消融 A 的 `role-value`↔`online-attention` 對照**（稽核的單因子隔離），可與消融 A 共用資料、不必重跑。

#### 消融 C — policy × AUT 泛化交叉表（回答 RQ3：策略是否真的跨 AUT 遷移？）

不逐一 AUT 列「一個 fix」，而是把消融 B 的結果重排成 **policy × AUT** 交叉表：對每條策略，報告它在**幾個**異質 AUT 上被關掉後造成 ≥ 門檻的掉分。判準：**一條策略若在 ≥2 個異質 AUT 上（無 app 特定設定）都造成掉分，即為遷移證據**；只在其單一見證 AUT 上有效者，如實標為殘留 case-specificity。

| 策略 | TimeOff | 4gaBoards | Gadael | Parabank | Agilefant | 遷移？ |
| --- | :--: | :--: | :--: | :--: | :--: | :--: |
| entity-chain／mutable-object 冷卻（B3） | ✓ | | | | ✓ | `[PENDING]` |
| modal/shell 感知（B8） | | ✓ | | | | `[PENDING]` |
| role cycling／blocked-frontier（B4） | | | ✓ | | | `[PENDING]` |
| 資源依賴＋mutation revisit（B9/B11） | | | | ✓ | ✓ | `[PENDING]` |
| 表單完整性掃描（B9/B10） | | | | ✓ | ✓ | `[PENDING]` |

### 4.5 研究問題（RQ）

- **RQ1（整體有效性）。** Ariadne 的工作流感知探索，是否在異質 AUT 上、於最終覆蓋率與覆蓋率-時間上，都優於既有自動 Web 探索方法（Crawljax／FragGen／WebExplor／WebRLED／**TEMAC**）？
- **RQ2（模組貢獻）。** (a) 2×2 LLM 掛鉤因子設計中，targeted 任務窗與線上注意力稽核各值多少覆蓋率、兩者是否可疊加？(b) 從完整系統拿掉哪個模組掉最多？
- **RQ3（泛化）。** 單一恆常開啟、無 AUT 特定識別字的策略集，是否能跨其在各 AUT 的不同表現形式控制同一組通用失效型態，即每條策略是否遷移到 ≥2 個異質 AUT？
- **RQ4（可比性）。** 可比的全棧覆蓋率蒐集如何影響實證結論的效度？
- **RQ5（穩定性）。** 本方法是否降低過早終止、無效救援與假完成，使探索更穩定持續？

---

## 5. 結果（Results）

> 本節僅報告已 log 的量測，並依 §4.4 的**中位數（每 AUT 最近三次可比 run）**口徑，非單次最高。與 baseline 的比較格與完整消融格在配對 run 完成前為 `[PENDING]`。

### 5.1 RQ1 — 整體有效性（目前最佳系統 = online-attention）

**表 3. RQ1 主結果——各 AUT line coverage（%）：既有方法 vs Ariadne。** 既有方法數字取自 TEMAC 論文 Table III（**line coverage、一小時預算、三次重複平均**）；Ariadne 欄待以**對齊協定（1 小時 × 3 次平均）**重跑後填入，故此處為 `[PENDING]`——見表下「初步觀察」與可比性說明。

| AUT | Crawljax | FragGen | WebExplor | WebRLED | **TEMAC** | **Ariadne** |
| --- | ---: | ---: | ---: | ---: | ---: | :--: |
| Realworld | 62.95 | 62.95 | 72.38 | 73.82 | **80.21** | `[PENDING 1h×3]` |
| 4gaBoards | 24.70 | 24.02 | 30.31 | 35.60 | **38.53** | `[PENDING 1h×3]` |
| TimeOff | 19.96 | 19.96 | 17.89 | 52.77 | **60.30** | `[PENDING 1h×3]` |
| Gadael | 35.23 | 42.96 | 31.56 | 42.53 | **47.53** | `[PENDING 1h×3]` |
| Parabank | 18.20 | 18.00 | 20.80 | 24.33 | **33.00** | `[PENDING 1h×3]` |
| Agilefant | 25.00 | 32.60 | 32.20 | 36.00 | **38.67** | `[PENDING 1h×3]` |
| **平均** | 31.01 | 33.42 | 34.19 | 44.18 | **49.71** | `[PENDING]` |

TEMAC 為本文主要基線（其平均 49.71 已優於次強的 WebRLED 44.18）；Ariadne 的目標是在**相同協定**下逐 AUT 超越 TEMAC。為維持嚴謹，我們**不**把不同時長／單次最佳的既有 run 直接填入上表與 TEMAC 的 1 小時平均對比。

**初步觀察（非對齊協定，僅供內部參考）。** 以目前 online-attention 之穩定狀態（最近數次非實驗性 run）觀察：Realworld ≈86.2、TimeOff ≈62.2、4gaBoards ≈38.7、Gadael ≈45.2（*server-source-only* 層級）、Agilefant ≈35.9、Parabank ≈30。若逐 AUT 對照 TEMAC：Realworld（+6）、TimeOff（+2）已明顯較高，4gaBoards 約略持平（+0.2），而 **Gadael（−2.4）、Agilefant（−2.7）、Parabank（−3）** 仍小幅落後；六 AUT 平均約 **49.7，與 TEMAC 的 49.71 基本持平**。落後的三個 AUT 皆僅差 2–3 分。**時長方面已大致對齊 TEMAC**：以 `coverage_history` 的實際 elapsed 檢視，TimeOff、Agilefant、4gaBoards 的代表 run 皆為約 60 分鐘（與 TEMAC 相同預算），Realworld 於 ~35 分鐘即飽和至 86%，僅 Gadael 目前多為短 run——其代表 run 約 18 分鐘即中止，原因是**本次實驗主機的實體記憶體不足**以支撐較重的 Gadael 應用跑滿一小時（屬實驗基建限制，非方法或 runtime 缺陷，見第 7 節效度威脅）。因此 Gadael 現值（45.2）很可能是**受硬體截斷的低估**；在足量記憶體的主機上跑滿 1 小時，其覆蓋率有機會逼近或超過 TEMAC 的 47.53，該 −2.4 差距不宜解讀為方法上限。因此，此組數字仍**不作**對 TEMAC 的正式勝負宣稱之唯一理由是**尚未鎖定單一設定重複三次取平均**（而非預算差異）；另 Gadael 為 server-source-only 層級、量測範圍與 TEMAC 未必一致。

> **量測說明（Parabank）。** Parabank 的穩定 line coverage 約為 **30%**。需注意近期（2026-07-06）數次落至 21–28% 的 run 為**新功能開發中的實驗性 run**，非方法退步，不納入代表值；另一端 07-05 的單次 39.25% 則屬 +2.8σ 的不可重現離群。其「高 branch（~60–65）、低 line」型態反映代理抵達決策點卻未充分展開下游 line 表面。代表值採穩定狀態 **≈30%**，正式數字待以 1h×3 協定重跑後填入表 3。

### 5.2 RQ2 — 模組貢獻（消融）

依 §4.4 消融 A（2×2 LLM 掛鉤因子：`dom-baseline`／`role-value`／`aligned-planning`／`online-attention`／`full-llm`）與消融 B（單因子 leave-one-out）報告各 AUT 的中位數差。A 群另需檢驗 `full-llm` 相對兩個單掛鉤格是否有加成（additive）或干擾。B 群的成功判準：關掉 B9/B10/B11 應在 Parabank/Agilefant 造成可觀掉分（若成立，證實資源依賴＋注意力稽核是這兩個 AUT 突破的來源）。`[PENDING：消融格。]`

### 5.3 RQ3 — 跨失效型態的泛化

以 §4.4 消融 C 的 policy × AUT 交叉表呈現。泛化主張成立的條件是：**單一恆常開啟的策略集**（§2.3，無 AUT 特定識別字）在 ≥2 個異質 AUT 上控制同一失效型態。`[PENDING：交叉表填值。]`

### 5.4 RQ4 — 覆蓋率可比性的影響

對照 naive 與可比插樁下所得結論的差異。已觀察到的具體案例：漂移的 V8 分母在 Gadael 造成假 100%（49 stmt / 21 br），修正為固定 8,981 / 2,762 宇宙——這在質上改變了「此 AUT 有多難」的排名。§5.1 揭露的 Parabank 變異亦屬同類：若只報單次最高，會誤判方法強度。`[PENDING：兩種插樁下的並列排名。]`

### 5.5 RQ5 — 執行穩定性

報告過早終止率、hard-stop vs. soft-cooldown/resume 結果、確定性救援成功率、假完成恢復數。初步質性證據：以 soft cooldown/resume 取代 hard stop、加入 auth-context reset，消除了已認證 admin hub 的早期終止。一個屬於**方法／runtime** 的殘留穩定性問題是 **TimeOff 偶發單次崩潰**（一次 3 分鐘即終止、落至 27.2），需納入崩潰率統計。（另外 Gadael 的短 run 起因於實驗主機記憶體不足，屬**基建限制**而非方法問題，於第 7 節討論。）`[PENDING：量化穩定性指標。]`

---

## 6. 相關工作（Related Work）

**爬取與模型式探索。** Crawljax（DOM 變異的 state-flow graph）、片段／模型導引爬取（FragGen）、搜尋／RL 式探索（WebExplor）最大化狀態發現，但缺少顯式的任務／工作流抽象與資源依賴推理。

**RL 與 LLM 代理式 Web 測試（主要比較對象）。** WebRLED 以 RL 探索；**TEMAC**（本文主要基線）先廣泛探索，**當覆蓋率停滯時**切換到多代理 LLM，將蒐集資訊摘要成知識庫、**推斷並執行未覆蓋的功能**（功能層級、非直接餵 code-coverage 缺口資料），採廣度-深度兩階段結構。Ariadne 共享其「規劃／執行分離」哲學，但差異在於：(i) 讓 producer/consumer **資源依賴顯式化**並落到填值層的真實 ID 重用；(ii) 以**線上、條件式**的注意力稽核觸發深度重加權，而非固定的停滯後階段切換；(iii) 加入通用停滯控制作為獨立穩健性層。

**LLM Web 代理（任務完成）。** **AgentOccam**〔Yang et al., 2024〕證明：把 LLM 代理的**觀察／動作空間對齊模型能力**（精簡而非堆疊 prompt／多代理）即可在 WebArena 上成為強基線——這直接啟發本文的**結構化觀察器**（§3.2，把頁面壓成穩定的結構化摘要）與**受限動作空間**（§3.4，每個 widget 只暴露 `allowed_actions`）。WebArena〔Zhou et al., 2023〕、Mind2Web〔Deng et al., 2023〕等則針對給定指令的任務*成功*，而非受測應用的*覆蓋率*；其接地與記憶構想影響我們的結構化觀察器與圖記憶，但我們的目標（時間預算下最大化**可比覆蓋率**）與資源依賴規劃有本質差異。

---

## 7. 效度威脅（Threats to Validity）

- **建構效度。** 覆蓋率是測試品質的代理；我們以 branch 與 line 並報、全棧合併緩解。
- **內部效度。** LLM 非決定性與 quota 耗盡可能混淆歸因；我們逐 run 記錄 model/quota，並將 quota-blocked run 僅歸因於結構驅動器。**§5.1 的高變異（Parabank、TimeOff 崩潰 run）是主要內部效度威脅**，以中位數＋n＋變異揭露而非單次最高值報告。
- **外部效度。** 六 AUT 加一內部應用；harness 成熟度不一，故部分 AUT 以較低可比性層級報告。
- **實驗基建限制。** 本次評測主機的實體記憶體不足以支撐較重的 Gadael 應用跑滿一小時，致其代表 run 於約 18 分鐘中止；此為**硬體限制、非方法或 runtime 缺陷**。Gadael 現值因而可能低估，需於足量記憶體之主機重跑完整 1 小時方可作正式對比。
- **比較可重現性。** TEMAC 用一小時預算與階段切換；我們的嚴格 30 分鐘 run 另行報告，不與論文數字直接互換。

---

## 8. 結論（Conclusion）

Ariadne 把自主 Web GUI 測試從「更聰明地選下一個點擊」重新框定為**把探索預算持續留在高收益工作流上、並在低收益迴圈出現時以通用控制及時修正**——以 producer/consumer 的*資源依賴之線*為組織核心。本框架貢獻一個結構接地、工作流感知的探索迴圈，一組建立在可重用狀態抽象上的可遷移停滯控制策略（其線上實現為注意力稽核），以及一條保護實證效度的可比全棧覆蓋率管線。評估以五個 RQ、六個 TEMAC/WebRLED AUT 組織；在 §4.4 的可比規則下完成配對消融、並釐清 Parabank 退步，是把本稿 `[PENDING]` 格轉為結果的下一步。

---

## 參考文獻

> 兩大主要來源（TEMAC、AgentOccam）之書目已核對至 arXiv；標 `[待查]` 者為作者印象中讀過、待補正確書目。請依系所慣用格式（APA／IEEE）最終定稿。

**主要來源**

1. Chenxu Liu, et al. *TEMAC: Multi-Agent Collaboration for Automated Web GUI Testing.* arXiv:2506.00520, 2025.（本文主要基線）
2. Ke Yang, Yao Liu, Sapana Chaudhary, Rasool Fakoor, Pratik Chaudhari, George Karypis, Huzefa Rangwala. *AgentOccam: A Simple Yet Strong Baseline for LLM-Based Web Agents.* arXiv:2410.13825, 2024（ICLR 2025）.（觀察／動作空間對齊，啟發結構化觀察器與受限動作空間）

**LLM Web 代理與基準**

3. Shuyan Zhou, et al. *WebArena: A Realistic Web Environment for Building Autonomous Agents.* arXiv:2307.13854, 2023.
4. Xiang Deng, et al. *Mind2Web: Towards a Generalist Agent for the Web.* NeurIPS 2023, arXiv:2306.06070.
5. *UI-TARS: Pioneering Automated GUI Interaction with Native Agents.* arXiv:2501.12326, 2025.（TEMAC 之 executor actor）

**Web 探索與 GUI 測試**（表 3 的 baseline；其 line-coverage 數值引自 TEMAC 論文 Table III）

6. Ali Mesbah, Arie van Deursen, Stefan Lenselink. *Crawling Ajax-based Web Applications through Dynamic Analysis of User Interface State Changes.* ACM TWEB, 2012.（Crawljax）
7. WebRLED — 以 RL 為基礎的 Web 探索（TEMAC 之次強 baseline，平均 44.18）。`[待查：正確作者／出處]`
8. FragGen — 片段導引 Web 測試生成。`[待查]`
9. WebExplor — 搜尋／RL 式 Web 探索。`[待查]`

---

## 附錄 A. Run profile → 旗標對應（供作者對稿，投稿前移除）

| Profile | 關鍵旗標（相對前一階新增／不同） |
| --- | --- |
| `dom-baseline` | 全部關：`ENABLE_STRUCTURED_OBSERVER=0`、`ENABLE_GRAPH_PLAN_CONTEXT=0`、`ENABLE_FRONTIER_PRIORITY_POLICY=0`、`ENABLE_TARGETED_OPPORTUNITY_TRIGGER=0`、`ENABLE_VERIFIED_PROBE=0`、`ENABLE_SUPERVISOR_TOOL=0`、LLM 全關 |
| `role-value` | `ENABLE_STRUCTURED_OBSERVER=1`、`ENABLE_GRAPH_PLAN_CONTEXT=1`、`ENABLE_FRONTIER_PRIORITY_POLICY=1`、`ENABLE_FAMILY_LOCAL_EXPLORATION_MODE=1`、`ENABLE_BDD_WORKFLOW_PLANNER=1`、`ENABLE_ROLE_VALUE_SWITCHING=1`、`ENABLE_ROLE_CYCLE_EXPLORATION=1`；LLM 規劃**關** |
| `aligned-planning` | ＝role-value ＋ `LLM_PLANNING=1`、`ENABLE_LLM_VALUE_ESCALATION=1`、**targeted 窗**（`ENABLE_TARGETED_OPPORTUNITY_TRIGGER=1`、`TARGETED_OPPORTUNITY_WORKFLOW_GATE=1`、`ENABLE_TARGETED_LIVE_MICRO_PLANNER=1`、`ENABLE_TARGETED_MICRO_REPAIR=1`）；稽核**關** |
| `online-attention` | ＝role-value ＋ `LLM_PLANNING=1`、`ENABLE_LLM_VALUE_ESCALATION=1`、**稽核**（`ENABLE_ONLINE_ATTENTION_AUDIT=1`）；targeted 窗**關** |
| `full-llm`（本文新增） | ＝role-value ＋ **targeted 窗 ＋ 稽核兩者皆開**（＝`aligned-planning` ∪ `online-attention`）；2×2 的組合格 |

（`aligned-planning`、`online-attention`、`full-llm` 共享同一 `role-value` base，僅在兩個正交 LLM 掛鉤上不同；`ENABLE_RESOURCE_DEPENDENCY_CHAINS` 全部預設為 0，故 B12 為「打開」測試、亦即 `resource-chain` profile。）

## 附錄 B. 論文概念 → 程式碼錨點（供作者對稿）

| 論文概念 | 實作錨點 |
| --- | --- |
| 四層迴圈 | `ARCHITECTURE_FLOW.md`、`main.py` |
| 結構化觀察器 | 感知層；`ENABLE_STRUCTURED_OBSERVER` |
| Sitemap／PlanTree／GraphPlan | `ENABLE_GRAPH_PLAN_CONTEXT`；`SITEMAP_PLANTREE_FLOW.md` |
| 資源池（producer/consumer） | domain `Resource`/`ResourcePool`；`RESOURCE_ID_REUSE`；`ENABLE_RESOURCE_DEPENDENCY_CHAINS`（planner 層，預設關） |
| Targeted planner ＋ gate | `strategies/targeted_planning.py`（相容 shim：`strategies/temac.py`） |
| 線上注意力稽核（§3.4.1） | `main.py` `_maybe_run_online_attention_audit`／`_online_attention_audit_trigger`／`_apply_online_attention_adjustments`；`ENABLE_ONLINE_ATTENTION_AUDIT`；log `logs/online_attention_audit_history.json` |
| Verified Probe／Supervisor | `ENABLE_VERIFIED_PROBE`、`ENABLE_SUPERVISOR_TOOL` |
| 停滯控制 | `ENABLE_FAMILY_LOCAL_EXPLORATION_MODE`、entity-chain 冷卻、role cycling、auth evidence |
| inline-edit／create recipe | `INLINE_EDIT_WIDGET`；`strategies/form_ops.py` |
| 覆蓋率可比性 | Istanbul 合併；固定分母 source 插樁 |

---

## 附錄 C. LLM Prompt 清單（供對稿；完整內容見 `AGENT_PROMPTS_INVENTORY_BY_STAGES.md`）

Ariadne 的 LLM 呼叫依三階段組織，皆為**受限、低溫**呼叫以確保可重現。表 C.1 為各呼叫點的角色與溫度；C.2、C.3 附兩個與本文核心機制對應的 system prompt 原文。

**表 C.1 LLM 呼叫點總覽（溫度策略）。**

| 階段 | 呼叫點 | 溫度 | 目的 | 位置 |
| --- | --- | ---: | --- | --- |
| 感知 P1.1 | 表單成功判定 | 0.1 | 確定性判定送出結果 | `strategies/form_success_detector.py` |
| 感知 P1.2 | 頁面狀態自然語言描述 | 0.2–0.3 | 頁面理解摘要 | `core/prompts.py` |
| 感知 P1.3 | 未知欄位語義分類 | 0.2–0.3 | 推論欄位型別 | `core/llm_field_classifier.py` |
| 感知 P1.4 | 深度審計（API/角色/DOM 變更） | 0.2–0.3 | 深挖頁面 | `core/deep_audit.py` |
| 決策 D2.1 | 覆蓋率導向任務生成 | 0.4 | 生成高影響測試任務 | `strategies/targeted_planning.py` |
| 決策 D2.2 | GUI 邏輯動作決策 | 0.1–0.2 | 穩健動作選擇 | `core/prompts.py` |
| 決策 D2.3 | 動態任務執行者（live micro-planner） | 0.1–0.2 | 執行/修復步驟 | `main.py` |
| 決策 D2.4 | 恢復策略（登陸替代方案） | 0.1–0.2 | Supervisor 救援 | `main.py` |
| 決策（線上） | **線上注意力稽核**（§3.4.1） | 0.0 | 重新加權 frontier | `main.py` |
| 回饋 F3.1 | 卡住路徑故障根因分析 | 0.3 | 多面向診斷 | `core/stuck_path_analyzer.py` |

**表 C.2 線上注意力稽核 system prompt（§3.4.1，本文 headline 機制，溫度 0）。**

```
You are an online attention planner for a rule-based web GUI testing agent.
Your job is NOT to generate actions. Pick which candidate URLs and page
families deserve more attention next. Prefer overlooked visible links,
unvisited edges, and current-family local follow-up when the page still
exposes action controls. Also pay attention to mutation-aware revisits:
when a create/update/prerequisite signal exists, revisiting an already-seen
route can be valuable because the page state may have changed. Avoid
repeatedly boosting the same family or URL unless there is fresh mutation
evidence. Only select from the provided candidates. Return JSON only.
```

（輸出受限為 `≤3 boost_urls`、`≤2 boost_families`、`≤2 deprioritize_families`；候選集封閉、不得捏造 URL——見 §3.4.1。）

**表 C.3 覆蓋率導向任務生成 system prompt（D2.1.1，溫度 0.4）。**

```
You are a coverage-directed web test task generator.
Your goal: generate specific test tasks that will maximise code coverage
in areas the automated agent has NOT yet explored.
You will receive:
1. State descriptions — what each visited page does
2. State transition graph — how pages are connected
3. Coverage report — bottom 50 least-covered source files
4. Visited URLs — pages the agent has already explored
Use Chain-of-Thought reasoning:
Step 1: What functionality does this web application provide? ...
```

（此為 §3.4 targeted planner 的規劃輸入；注意 Ariadne 於此**確有**將「bottom-50 低覆蓋檔案」餵入，但其成效仍待 §4.4 消融證實，且非最佳 online-attention 結果的主要來源。）
