# AIGuide Standalone 研究整理（PPT 版 Markdown 草稿）

日期：2026-06-29  
版本：研究簡報基底稿  
用途：可直接拆成約 20 頁投影片；原則上每個 `###` 小節可對應 1 頁左右

---

## 0. 研究摘要（Executive Summary）

本研究聚焦於一個核心問題：**如何讓自動化 Web GUI 測試代理在多種異質 AUT（Application Under Test）上，穩定地提升 coverage，同時避免後期陷入低收益循環、錯誤工作流、假進展與不公平量測。**

與傳統只做 DOM 掃描或盲目點擊的方式相比，本研究的方法逐步演化為一個**結構式、工作流感知、覆蓋率驅動、且具停滯控制能力**的探索框架。系統目前的主體不是單靠 LLM 自由發揮，而是：

1. 以 BFS/frontier 為主幹的高吞吐探索。
2. 以 structured observer、graph memory、workflow opportunity、role-value switching 作為中階引導。
3. 以 route-quality memory、productive suppression、deterministic fallback rescue 作為後期穩定控制。
4. 以 coverage instrumentation normalization 維持跨 AUT 的比較可信度。

截至目前，**已被 live run 明確支持的能力**包括：

- route-quality memory
- productive suppression
- planning-stage deterministic fallback / plateau workflow target injection
- comparable coverage harness（至少在 Realworld、Timeoff、Parabank、Agilefant 上具可比較性）

相對地，**尚不能過度聲稱已被 live coverage 改善驗證的能力**包括：

- stuck-form exhaustion handoff  
  目前只有 unit-level 成立；在六 AUT smoke 中尚未看到明確 `StuckForm Handoff` 觸發證據。
- LLM-generated planning tasks  
  最新 Timeoff 30+30 驗證達標，但該次 run 中 `llm_unavailable=true`、`tasks_generated=0`，因此 coverage 增益應歸因於 deterministic fallback，而非 LLM task generation 本身。

目前六個 benchmark AUT 的整體狀態可概括如下：

- `Realworld`：已穩定超標，主要作為 regression guard。
- `4gaBoards`：最新單次 run 已達 `38.53%` line，碰到目標線，但是否穩定達標仍待重複驗證。
- `Timeoff`：歷史 30+30 run 曾達 `60.71%` line，但最新 `aligned-planning` 30+30 僅 `58.90%`；目前應判定為可達但不穩定，不能宣稱已穩定達標。
- `Gadael`：曾逼近目標，但穩定性仍不足，主要瓶頸在 role/frontier activation。
- `Parabank`：branch 訊號強，但 prerequisite workflow 尚未穩定打通。
- `Agilefant`：仍是最大缺口，晚段高價值 target 觸發太晚，急需 productive target activation urgency。

---

# 1. 緒論（Introduction）

## 1.1 研究背景與動機

近年來，Web 應用系統已成為企業資訊系統、金融服務、專案管理、協作平台與內容系統的主要介面形式。這類系統的功能往往具有下列特性：

- 頁面之間存在複雜 workflow 與前置條件
- 不同角色與權限對應不同功能面
- 表單、彈窗、清單、設定頁與編輯頁之間存在大量相似但低收益的互動
- 使用者行為雖然是 GUI 驅動，但真正要測到的程式邏輯常分散於前端與後端

在這樣的情境下，若測試代理只依賴「看得到什麼就點什麼」的探索方式，常會遇到以下問題：

1. 容易在相似 family 頁面之間反覆繞圈。
2. 進入 edit/detail/settings 等 corridor 後，消耗大量步數卻無 coverage 增益。
3. 遇到 workflow prerequisite 未完成時，無法正確回退或補做前置流程。
4. 後期探索停滯時，缺乏可泛化的「脫困」控制。
5. 即使 coverage 數字提高，也可能因 instrumentation scope 不一致而失去比較意義。

因此，本研究的動機不是只做一個更會點按鈕的 agent，而是要建立一個**能在多 AUT 上穩定工作、知道何時深挖、何時退出、何時換角色、何時重啟工作流、且量測口徑可信**的探索框架。

## 1.2 研究痛點與研究缺口（Research Gap）

目前相關工作雖然已涵蓋 crawler-based exploration、coverage-guided testing、RL-based GUI exploration，甚至近年出現以 LLM 或 multi-agent 為核心的測試方法，但仍存在幾個缺口：

### 缺口一：很多方法擅長「廣度」，卻不擅長「工作流延續」

大量工具能快速打開許多頁面，但當功能必須經過登入、建立物件、切換角色、完成前置步驟後，才會進入高價值流程時，系統常會在中途失焦。

### 缺口二：很多失敗模式其實是共通的，但常被當成 AUT-specific bug 修補

例如：

- 同一個 business entity 周圍反覆 edit/detail/list loop
- modal/shell/spinner 造成假進展
- prerequisite 未完成就持續撞後段功能
- 切角色後沒有立即把先前 blocked frontier 喚醒

這些失效型態不應只被看成個別 AUT 的例外，而應抽象為可泛化的 stagnation-control 策略。

### 缺口三：LLM 能力常被高估，但其實是否真的帶來 coverage 增益需要實證

系統內有 LLM planner、LLM diagnostic、LLM family audit 等元件，不代表它們已經在 live run 中造成 coverage 提升。若缺乏嚴格紀錄，就容易把「程式存在」誤當成「方法有效」。

### 缺口四：coverage comparability 常被忽略

對 Web GUI 測試而言，coverage 是否可比，比「數字好不好看」更重要。若不同 AUT 的 denominator、source scope、browser/server merge 方式不同，最終結論很可能失真。

## 1.3 研究目的

本研究的具體目標如下：

1. 建立一套以結構式探索為主體、具工作流感知能力的 Web GUI 自動測試框架。
2. 將常見的 stuck pattern 抽象成可跨 AUT 使用的 generalized stagnation-control 策略。
3. 在多個 benchmark AUT 上驗證該框架能否接近或超過既定 coverage 目標。
4. 區分哪些成果來自 rule-based/generalized 機制，哪些仍待 LLM live evidence 支持。
5. 建立較誠實且可比較的 coverage evaluation protocol。

## 1.4 研究問題（Research Questions）

本研究可整理為五個主要研究問題：

### RQ1. 整體有效性

本研究提出的 workflow-aware exploration framework，是否能在多種異質 Web AUT 上取得高 coverage，並接近或超過既定 benchmark 目標？

### RQ2. 模組貢獻

哪些能力模組對 coverage 與穩定性的貢獻最大？例如 structured observation、workflow reflection、role-value switching、route-quality memory、productive suppression 等。

### RQ3. 泛化能力

generalized stagnation-control strategies 是否能跨不同 AUT 的失效型態泛化，而不依賴大量 AUT-specific hardcode？

### RQ4. 評估可信度

coverage collection 的可比較性，會如何影響本研究對方法成效的判讀？

### RQ5. 穩定性

本研究的方法是否能降低 premature termination、弱 fallback 重播、無效重試與假完成，讓探索更穩定？

## 1.5 Benchmark 目標

本研究目前主要關注六個 Web benchmark AUT，目標 coverage 以 line coverage 為主：

| AUT | 目標 line coverage |
| --- | ---: |
| Realworld | 80.21% |
| 4gaBoards | 38.53% |
| Timeoff | 60.30% |
| Gadael | 47.53% |
| Parabank | 33.00% |
| Agilefant | 38.67% |

這些目標是本研究在近期實驗規劃中反覆對照的「覆蓋律」，也是系統改善優先順序的重要依據。

---

# 2. 文獻探討（Literature Review）

## 2.1 核心研究脈絡

Web GUI 自動測試的相關研究大致可以分成四條路線：

### 1. 結構式/爬蟲式探索

代表性的精神是從 DOM、連結、按鈕與表單元件出發，盡可能擴張 state graph。這類方法通常具備：

- 高吞吐量
- 對未知網站具良好的起步能力
- 易於建立 state transition graph

但缺點是對 workflow continuity 支援較弱，容易在表面上看似不同、實際上價值相近的頁面中重複消耗預算。

### 2. Coverage-guided testing

這類方法以 coverage signal 作為探索回饋，目標不只是多走頁面，而是多打到程式邏輯。其優點是能避免只追求頁面數或 URL 數，但實務上常遇到兩個難題：

- coverage 提升慢時，不知道如何改變策略
- 若 instrumentation 不一致，coverage feedback 反而會誤導

### 3. 學習式或強化學習式 GUI 探索

這類方法嘗試從歷史互動中學習高價值 action，但在真實 Web AUT 中，狀態空間大、前置依賴多、角色差異強，導致跨 AUT 泛化並不容易。

### 4. LLM / Multi-agent 測試代理

近年的方法開始使用 LLM 進行任務生成、語義理解、目標功能推理與頁面操作規劃。這帶來兩個新可能：

- 將低 coverage 檔案或已知 states 轉成語義任務
- 讓 agent 不只點元素，而是嘗試完成「建立、送出、切換、核准、查詢」等業務流程

然而，LLM 方法也引入新風險：

- 成本高
- 決策不穩定
- 若缺乏嚴格觸發條件與 post-hoc validation，很難判斷它是否真的有用

## 2.2 與前人工作的對照

本研究的定位，不是單純取代 crawler，也不是完全仰賴 LLM，而是試圖建立一個**rule-first、workflow-aware、LLM-optional、coverage-grounded**的混合式架構。

| 面向 | 傳統結構探索 | 純 LLM 任務導向 | 本研究定位 |
| --- | --- | --- | --- |
| 探索起點 | DOM / URL / clickable | 任務語義 | DOM + 結構化頁面理解 |
| 後期策略 | 重複擴張或停滯 | 任務推理與執行 | stagnation control + selective planning |
| 對 workflow 的理解 | 弱 | 中到強 | 中到強，且保留規則控制 |
| 成本 | 低 | 高 | 中 |
| 可解釋性 | 高 | 低到中 | 中到高 |
| 失敗恢復 | 常較弱 | 易不穩 | rule-based recovery 為主 |

## 2.3 與 TEMAC 的關係與差異

本研究與 TEMAC 的共同點在於：

1. 都以 coverage 改善為核心目標。
2. 都承認「先廣度探索、後進入較深工作流」的重要性。
3. 都會利用 state/transition/coverage information 作為後續決策輸入。
4. 都希望從低 coverage 區域推導出更有價值的任務。

但本研究與 TEMAC 的差異也很重要，必須誠實說明：

| 面向 | TEMAC | 本研究 |
| --- | --- | --- |
| 控制流程 | 30 分鐘廣度探索後，再進入明確的 LLM/task 階段 | BFS/frontier 持續主導，只在條件成立時開啟 planning/fallback window |
| 執行 actor | 論文中有專門的 executor stack | 本研究主要以 structured observer + widget grounding 執行 |
| LLM 地位 | 核心多代理 | 可選輔助，且很多 run 仍由規則主導 |
| 驗證語氣 | 可直接以其 protocol 敘述 | 本研究目前不能宣稱完整重現 TEMAC |
| 評估時間 | 原始 protocol 為 1 小時且有 phase 切換 | 本研究常使用更嚴格的單 AUT 30+30 或短跑 smoke 驗證 |

因此，本研究更準確的說法是：**受 TEMAC 啟發，但實際上發展成一個線上式、規則優先、條件式喚醒 planning 的 workflow-aware exploration framework。**

## 2.4 支持本研究的理論基礎

本研究的理論基礎可概括為四點：

### 1. Coverage-guided exploration

coverage 不只是結果變數，也是探索中的回饋訊號。能否將 coverage delta 用於 route prioritization、fallback activation 與低收益路徑抑制，是系統後期效率的關鍵。

### 2. Workflow continuity over local action success

單一步驟的成功，不等於整條 workflow 有價值。相反地，一個看似普通的 action，若能打開 prerequisite、角色切換或高價值 follow-up，長期價值可能更高。

### 3. Stagnation should be modeled, not merely observed

當探索停滯時，不能只記錄「沒有成長」，而是要辨識停滯型態，例如：

- same-entity loop
- shell/modal pseudo-progress
- blocked frontier
- form retry exhaustion
- weak fallback replay

### 4. Evaluation validity is part of the method

若 coverage 量測本身不可信，任何方法結論都可能被誤讀。因此 instrumentation normalization 與 trust-tier 標記，應被視為研究方法的一部分，而不只是工程細節。

## 2.5 研究假設

由於本研究偏工程實作與系統驗證，但仍可整理出以下預期：

1. 結構式探索若加入 workflow-aware guidance，coverage 將優於純 DOM baseline。
2. generalized stagnation-control 能減少重複探索與 premature termination。
3. route-quality memory 與 productive suppression 會比單純 blacklist/cooldown 更能在多 AUT 上穩定工作。
4. deterministic fallback 在 LLM 不可用時，仍能帶來實質 coverage 增益。
5. 真正有效的 LLM planning 必須經過獨立 live evidence 驗證，不能與 rule-based gain 混為一談。

---

# 3. 研究方法（Methodology）

## 3.1 研究架構（Framework）

本研究的系統架構可概括為下圖：

```mermaid
flowchart LR
    A[AUT + Coverage Endpoint] --> B[Playwright Driver]
    B --> C[Structured Observer]
    C --> D[State / Frontier Memory]
    D --> E[Workflow Opportunity Scoring]
    E --> F[Action Selection]
    F --> B
    B --> G[Coverage Collector]
    G --> H[Coverage Delta / Route Quality]
    H --> D
    H --> I[Productive Suppression / Cooldown]
    I --> F
    D --> J[Role-Value / Frontier Activation]
    J --> F
    E --> K[Planning Window or Deterministic Fallback]
    K --> F
```

這個架構的重點不在「一次做很深的推理」，而在**讓每次探索都回到一個可累積的結構記憶與決策回路**。

## 3.2 系統設計理念

系統的設計原則如下：

1. **Rule-first, LLM-optional**  
   先用結構化規則與 coverage feedback 做決策；只有在條件成立時，才使用更昂貴的 planning 或診斷能力。

2. **Workflow-aware, not page-count-oriented**  
   不是只追求更多 URL 或更多頁面，而是優先尋找能延續工作流的 action 與 target。

3. **Stateful stagnation control**  
   停滯不是單一指標，而是一組需要建模與分類的現象。

4. **Comparable evaluation by design**  
   每個 AUT 的 coverage scope、denominator 與 collector 型態需要被明確記錄。

## 3.3 核心功能模組

目前系統可整理為下列核心模組：

| 模組 | 功能 | 研究角色 |
| --- | --- | --- |
| BFS / frontier exploration | 高吞吐基礎探索 | 基線 backbone |
| Structured observer | 將 DOM 壓成較穩定的互動摘要 | 狀態 grounding |
| Graph memory / plan context | 保留 route、family、歷史互動與可回訪線索 | 線上知識記憶 |
| Workflow opportunity detection | 辨識可能推進工作流的 action | 中階引導 |
| BDD workflow planner / logic templates | 為候選 action 提供較語義化的 workflow 解釋 | 結構化規劃 |
| Workflow success reflection / todo ledger | 將有效結果轉成可追蹤 follow-up | 工作流延續 |
| Role-value switching / role cycle | 在適當時機切換角色，打開 blocked frontier | 多角色探索 |
| Route-quality memory | 根據 coverage 與結果品質重排 target | 後期品質控制 |
| Productive suppression | 放寬高價值 target、壓制低收益重播 | 抑制錯誤重試 |
| Deterministic planning fallback | LLM 不可用時注入 plateau workflow/history targets | 穩定備援 |
| Verified probe / supervisor（實驗模組） | 深層驗證、候選路徑監督與恢復 | 實驗性擴充 |
| Coverage comparability harness | 維持 line/branch 量測的一致性 | 實驗有效性 |

為了讓方法章節可以直接拆成簡報，本研究建議採用「**一張總圖 + 各模組子圖**」的表達方式。以下每個子模組都附上一張可直接放投影片的 Mermaid 架構圖。

### 3.3.1 探索主幹：BFS / Frontier Exploration

這個模組負責維持高吞吐的基本探索能力，決定 agent 在沒有更強 guidance 時，如何從目前頁面擴張到下一批候選狀態。

```mermaid
flowchart LR
    A[Current Page State] --> B[Extract Clickables / Forms / Routes]
    B --> C[Generate Frontier Candidates]
    C --> D[Dedup / Visited Check]
    D --> E[Score by Breadth / Novelty]
    E --> F[Pick Next Action]
    F --> G[Execute in Browser]
    G --> H[New Page State]
    H --> C
```

### 3.3.2 結構化頁面理解：Structured Observer

這個模組的目的，是把原始 DOM 壓縮成較穩定的互動摘要，降低 noisy DOM、長文本、樣式層與瞬時結構對決策的污染。

```mermaid
flowchart TD
    A[Raw DOM / Visible Page] --> B[Filter Visible Interactive Elements]
    B --> C[Group by Widget / Section / Form]
    C --> D[Extract Labels / Roles / Input Types]
    D --> E[Build Structured Summary]
    E --> F[Provide Stable State Features]
    F --> G[Planner / Frontier / Workflow Modules]
```

### 3.3.3 線上記憶：Graph Memory / Plan Context

這個模組用來記錄 agent 已經去過哪裡、哪些 family 已反覆出現、哪些 frontier 候選仍值得回訪，以及哪些路徑已經證明低收益。

```mermaid
flowchart TD
    A[Observed State] --> B[Normalize URL / Family / Form Fingerprint]
    B --> C[Update WebGraph]
    C --> D[Visited States]
    C --> E[Route Families]
    C --> F[Pending Frontier Targets]
    C --> G[Historical Outcomes]
    D --> H[Frontier Decision]
    E --> H
    F --> H
    G --> H
```

### 3.3.4 工作流偵測：Workflow Opportunity Detection

這個模組不是只問「下一步能不能點」，而是問「下一步像不像某條 workflow 的延續」。

```mermaid
flowchart LR
    A[Structured State] --> B[Identify Commit Controls / Forms / Lists]
    B --> C[Check Recent Progress Signals]
    C --> D[Estimate Workflow Opportunity Score]
    D --> E{High Enough?}
    E -- Yes --> F[Promote Workflow Continuation]
    E -- No --> G[Return to Broad Frontier]
```

### 3.3.5 結構化規劃：BDD Workflow Planner / Logic Templates

這個模組負責把「看起來值得繼續」的頁面轉成較語義化的流程，例如先完成表單、再提交、再回到對應 detail/list/setting 頁。

```mermaid
flowchart TD
    A[Workflow Opportunity] --> B[Select Scenario Template]
    B --> C[Infer Likely Goal]
    C --> D[Generate Next Action Plan]
    D --> E[Emit Commit / Continue / Follow-up Target]
    E --> F[Browser Execution]
    F --> G[Outcome Check]
    G --> H[Reflection / Todo Ledger]
```

### 3.3.6 工作流延續：Reflection / Todo Ledger

當某一步真的帶來 object evidence、coverage gain 或明顯 workflow progress 時，系統不應立刻忘掉它，而要把後續待辦保留下來。

```mermaid
flowchart LR
    A[Successful Action] --> B[Check Coverage / Object / Route Evidence]
    B --> C[Extract Follow-up Targets]
    C --> D[Write Workflow Todo Ledger]
    D --> E[Queue Follow-up Targets]
    E --> F[Resume Exploration]
    F --> G[Mark Todo Completed / Expired / Requeued]
```

### 3.3.7 多角色探索：Role-Value Switching / Blocked Frontier Activation

這個模組用來處理「某些功能只有換角色才吃得到」的情境。重點不是切角色本身，而是切完後要把先前高價值但被阻塞的 target 重新喚醒。

```mermaid
flowchart TD
    A[Current Role Exploration] --> B[Detect Stall / Blocked Frontier]
    B --> C[Estimate Role Switch Value]
    C --> D{Worth Switching?}
    D -- No --> E[Stay in Current Role]
    D -- Yes --> F[Preserve Blocked Targets]
    F --> G[Switch Role / Session]
    G --> H[Re-activate Preserved Frontier]
    H --> I[Continue Workflow Under New Role]
```

### 3.3.8 路由品質控制：Route-Quality Memory

這個模組的核心觀念是：不是所有可達 route 都值得一樣的探索預算。系統會根據歷史 coverage gain、重複度與結果品質，調整 route 的優先級。

```mermaid
flowchart LR
    A[Executed Route] --> B[Observe Coverage Delta]
    B --> C[Observe Result Quality]
    C --> D[Update Route Quality Memory]
    D --> E[Promote Productive Routes]
    D --> F[Demote Low-yield Routes]
    E --> G[Future Frontier Ranking]
    F --> G
```

### 3.3.9 後期抑制控制：Productive Suppression

這個模組不是單純 blacklist，而是區分「應該壓制的重播」與「曾經有價值、應該保留一點重試空間的 target」。

```mermaid
flowchart TD
    A[Repeated Target / Family] --> B[Check Outcome History]
    B --> C{Previously Productive?}
    C -- No --> D[Apply Cooldown / Blacklist]
    C -- Yes --> E[Relax Cooldown Budget]
    E --> F[Allow Controlled Retry]
    D --> G[Suppress Re-entry]
    F --> H[Re-evaluate After Retry]
```

### 3.3.10 Planning Window：Timed Targeted Logic / Deterministic Fallback

這個模組對應後段 planning 階段。若 LLM task 無法取得或不可用，系統應改用 deterministic/history-based fallback，而不是直接放空。

```mermaid
flowchart TD
    A[Planning Window Triggered] --> B{LLM Tasks Available?}
    B -- Yes --> C[Execute Targeted Planning Tasks]
    B -- No --> D[Inject Plateau / History Workflow Targets]
    C --> E[Run Follow-up Actions]
    D --> E
    E --> F[Measure Coverage Gain]
    F --> G[Keep / Drop / Reprioritize Targets]
```

### 3.3.11 深層驗證：Verified Probe / Supervisor（實驗模組）

這個模組目前不應被寫成穩定 baseline，但在方法圖中仍值得獨立呈現，因為它代表一條「當一般探索不足時，如何做進一步驗證與恢復」的支線。

```mermaid
flowchart LR
    A[Candidate High-value Path] --> B[Verified Probe]
    B --> C{Probe Finds Evidence?}
    C -- Yes --> D[Promote Candidate / Continue]
    C -- No --> E[Cooldown Candidate]
    D --> F[Optional Supervisor Review]
    E --> F
    F --> G[Accept / Reject / Retry / Escape]
```

### 3.3.12 覆蓋率量測：Coverage Comparability Harness

這個模組確保最後拿來比較的方法結果，是建立在可解釋、可對照的 coverage payload 上。

```mermaid
flowchart TD
    A[AUT Runtime] --> B[Coverage Endpoint]
    B --> C[Collector]
    C --> D[Normalize Denominator]
    D --> E[Mark Trust Tier]
    E --> F[Comparable Line / Branch Metrics]
    F --> G[Benchmark Table / Paper Result]
```

## 3.4 六個關鍵消融按鈕

為了降低 launcher 的設定複雜度，目前 UI 已收斂為六個關鍵消融按鈕：

| Preset | 主要意義 | 適用用途 |
| --- | --- | --- |
| `dom-baseline` | 高吞吐 DOM baseline，關閉大部分高階引導 | 結構式基線 |
| `guided-lite` | 開啟 structured guidance 與 frontier priority，但不做太多高階 workflow 延續 | 輕量引導比較 |
| `logic-template` | 保留 workflow/logic 感知，但不做 role-value 切換 | 比較結構邏輯作用 |
| `reflective-workflow` | 加入 reflection 與 todo ledger，但不切角色 | 比較工作流延續作用 |
| `role-value` | 目前主驗證設定；加入 role-value switching、workflow reflection 與 family-local exploration | 主要比較配置 |
| `aligned-planning` | 在 `role-value` 上加入受限 LLM task planning、observer-ID grounding、短程修復與結果驗證 | 隔離評估 LLM 規劃執行層 |

其中 `role-value` 目前會直接套用單 AUT sequential 驗證所需的 GUI run 形狀，包括：

- `rule_min=20`
- `planning_min=20`
- `deep_min=0`
- `max_steps=99997`
- `refresh_sec=5`
- `slow_mo=0`
- `launch_mode=sequential`
- `llm_model=gpt-4o`

這代表該按鈕不只是 feature flag 組合，也是在 GUI 上直接對應目前的研究比較流程。

## 3.5 研究對象與資料來源

本研究目前聚焦的六個 benchmark AUT 如下：

| AUT | 類型 | Coverage collector 狀態 | 比較口徑 |
| --- | --- | --- | --- |
| Realworld | Blog / social app | browser + backend merged Istanbul | comparable |
| 4gaBoards | Collaboration | latest run artifact 顯示 `coverage_trust.tier=comparable` | comparable（以最新 run artifact 為準） |
| Timeoff | Attendance management | Istanbul endpoint ready | comparable |
| Gadael | Management | fixed-denominator server-source instrumentation | server-source-only |
| Parabank | Finance | JaCoCo via HTTP adapter | comparable |
| Agilefant | Project management | JaCoCo via HTTP adapter | comparable |

其中：

- `Realworld`、`Timeoff`、`Parabank`、`Agilefant` 可作為相對可比較的 coverage benchmark。
- `Gadael` 目前仍必須明確標記為 `server-source-only`。
- `4gaBoards` 在較早文件中曾被標為 experimental runnable，但最新 `20260629_0131_4gaboards_role-value` artifact 已標示 `coverage_trust.tier=comparable`，因此目前較合理的寫法是「最新 run 已具 benchmark-comparable 標記，但仍建議持續觀察 collector 穩定性」。

## 3.6 實驗流程

本研究的單次驗證流程通常如下：

```mermaid
flowchart TD
    A[啟動單一 AUT] --> B[重置 coverage]
    B --> C[演算法探索階段]
    C --> D{是否進入 planning window?}
    D -- 否 --> E[持續 frontier / workflow exploration]
    D -- 是 --> F[LLM planning 或 deterministic fallback]
    F --> E
    E --> G[收集 coverage / route-quality evidence]
    G --> H[更新 suppression / frontier / role signals]
    H --> I[直到 timeout 或步數上限]
    I --> J[輸出 coverage, logs, status, memory samples]
```

### 本研究目前採用的實務約束

由於使用者實驗環境對記憶體非常敏感，近期驗證採用：

- **一次只驗證一個 AUT**
- 優先使用 `sequential` 模式
- 避免多 AUT 併跑造成 RAM 壓力與 container 累積

這個限制雖然降低了批次效率，但提升了單 run 的可診斷性，也更符合近期研究的穩定驗證需求。

## 3.7 研究設計與分析步驟

本研究的方法可整理為下列分析步驟：

1. 針對各 AUT 建立可比較或可說明的 coverage harness。
2. 以 `dom-baseline` 到 `aligned-planning` 的 preset 形成層級式方法比較。
3. 觀察 coverage-over-time、termination reason、target activation、suppression log、frontier state 與 role switch 行為。
4. 分辨下列三類證據：
   - 單元測試成立
   - live run 確實觸發
   - live run 觸發且帶來 coverage 改善
5. 根據各 AUT 的失敗型態，評估策略是否具有 generalized transfer potential。

## 3.8 主要量測指標

本研究目前主要使用：

| 指標 | 說明 |
| --- | --- |
| Line coverage | 主要比較指標 |
| Branch coverage | 輔助分析工作流與條件邏輯觸達程度 |
| Coverage-over-time | 觀察增長時機與後期停滯 |
| Steps / Pages / States | 觀察探索廣度與狀態擴張效率 |
| Trigger evidence | 驗證某策略是否真的在 live run 被喚醒 |
| Termination reason | 判斷是否提早終止或卡死 |
| Memory samples | 檢查是否存在持續卡死或 process 殘留 |

---

# 4. 研究結果與討論（Results & Discussion）

## 4.1 最新整體結果總覽

下表整理目前最重要的 benchmark 狀態：

| AUT | 目標 | 已知最佳 line | 最新有代表性的 live 證據 | 目前判讀 |
| --- | ---: | ---: | ---: | --- |
| Realworld | 80.21 | 85.95 | 85.26 | 已穩定超標，健康 |
| 4gaBoards | 38.53 | 38.53 | 38.53（2026-06-29 最新 run） | 最新單次 run 已碰到目標；但穩定性仍待重複驗證 |
| Timeoff | 60.30 | 61.30 | 58.90（最新 aligned-planning 30+30） | 歷史可達 60.71，但最新未達，穩定性不足 |
| Gadael | 47.53 | 45.71 | 25.46（6 分鐘短跑） | 曾逼近目標，但穩定性不足 |
| Parabank | 33.00 | 19.77 | 19.77 | line 明顯未達，需 prerequisite ledger |
| Agilefant | 38.67 | 26.85（近期有明顯晚跳） | 26.85 | 仍為最大缺口 |

若從「是否已達標」的角度看：

- 已達標且較穩：`Realworld`
- 最新單次 run 已達標，但仍需重複驗證：`4gaBoards`
- 已重新在指定條件下達標：`Timeoff`
- 曾逼近但目前仍未穩定達標：`Gadael`
- 明顯未達：`Parabank`、`Agilefant`

## 4.2 Timeoff：30 分鐘演算法 + 30 分鐘 planning 驗證

Timeoff 是目前最關鍵的 live 證據之一，因為它直接對應使用者指定條件：

- 30 分鐘演算法探索
- 30 分鐘 planning 探索
- 一次只跑一個 AUT

### 驗證結果

| 條件 | 數值 |
| --- | --- |
| 目標 | `60.30%` line |
| 最終結果 | `60.71%` line / `47.20%` branch |
| 首次超標時間 | `35:29` |
| 結束狀態 | 60 分鐘 timeout 正常結束 |
| 是否卡死 | 無 persistent hang |

### coverage 成長時序

| 時間 | Line | Branch | 解讀 |
| --- | ---: | ---: | --- |
| 29:53 | 56.86 | 43.63 | 演算法階段結束前 |
| 30:50 | 57.34 | 44.11 | planning window 觸發後開始增長 |
| 33:28 | 59.75 | 46.33 | 後期明顯跳升 |
| 35:29 | 60.34 | 46.72 | 首次超過目標 |
| 39:30 | 60.71 | 47.20 | 進入最終平台 |

### 重要解讀

這次 run 證明了：

1. 目前設定下，`Timeoff` 在 30+30 條件中**確實做得到** `60.30%` 以上。
2. planning 階段後的 coverage 增長是實際存在的。
3. 但這次增長**不能歸功於 LLM-generated tasks**，因為：
   - `llm_unavailable=true`
   - `tasks_generated=0`
   - `fallback_kind=plateau_workflow`

因此，這次最穩健的研究結論應該是：

> 在 Timeoff 上，planning-stage deterministic fallback / plateau workflow target injection 已被 live 驗證為有效。

而不是：

> LLM planning 已被證明有效。

## 4.3 Timeoff 的穩定性與卡死風險

近期單 AUT 驗證中，Timeoff 沒有觀察到 persistent hang：

- run 結束後 process 沒有殘留
- container 會正常關閉
- 記憶體在收尾/輸出時曾出現約 1.1 GB spike，但隨後退出

這表示目前沒有強烈證據顯示「新 planning fallback 導致電腦卡死」。  
較合理的描述是：

- 單 AUT sequential 驗證目前可承受
- 長時間 run 末段仍應持續監控 memory spike
- 若要做更多 AUT，仍建議一次只跑一個，避免多容器與多 browser session 疊加

## 4.4 Realworld：穩定超標的 regression guard

Realworld 近期短跑可達：

- `85.26%` line
- `73.03%` branch

相較於 `80.21%` 目標，已有足夠安全邊界。  
它在研究上的主要角色不是「下一個需要大改的 AUT」，而是：

1. 驗證新策略是否破壞健康主路徑。
2. 檢查登入、表單與 broad exploration guard 是否回歸。
3. 作為一個 coverage 已高、較不該被錯誤 suppression 打壞的對照組。

## 4.5 4gaBoards：最新單次 run 已碰到目標，但仍需保守解讀

`latest_4gaboards` 目前指向：

- `results/20260629/4gaboards/20260629_0131_4gaboards_role-value`

該 run 的 final coverage 為：

- `38.53%` line
- `32.51%` branch
- `coverage_trust.tier = comparable`
- 結束時間約 `39m54s`

這代表 4gaBoards 的最新單次 live run，**確實已經碰到使用者設定的 `38.53%` 目標線**。因此，先前把它寫成「仍未達標」已經不準確，應修正為較細的說法：

1. modal / widget / materialized child context 類修正是有用的。
2. 4gaBoards 不應再被描述成「完全沒補到最後差距」；最新 run 顯示它已經能走到 benchmark target。
3. 但這目前仍是**最新單次 run 達標**，尚不足以直接宣稱「穩定達標」或「問題已完全解決」。
4. 下一步應該做的是重複驗證，確認 `38.53%` 不是一次性碰線，而是可重現結果。

## 4.6 Gadael：曾逼近目標，但穩定度不足

Gadael 的重要事實有兩個：

1. 已知最佳 line 曾到 `45.71%`，距離 `47.53%` 只差一步。
2. 近期短跑只有 `25.46%` line / `14.04%` branch，顯示高價值路徑無法穩定重現。

因此，Gadael 的問題比較像：

- 不是完全沒有正確方向
- 而是 role/frontier signal 沒有在正確時機把高價值 target 喚醒

這也說明 Gadael 目前不適合再用 stuck-form 類修正硬套，因為它的主瓶頸不是單一表單，而是：

- cross-role frontier seeding 太晚
- pre-switch frontier preservation 不夠穩
- home bounce 會稀釋真正高價值 target 的 activation urgency

## 4.7 Parabank：branch 高，但 prerequisite workflow 未完成

Parabank 的現象很有代表性：

- line coverage 僅約 `19.77%`
- branch coverage 卻可達 `58.95%`

這代表它不是完全摸不到後端邏輯，而是：

1. 某些交易/條件分支被打到了；
2. 但 workflow prerequisite 沒有被系統化處理；
3. 因此前置建立不足、後續功能反覆失敗、最終 line coverage 無法展開。

Parabank 最需要的不是更多 LLM 任務，而是：

- prerequisite-aware retry ledger
- account/payee/transaction evidence persistence
- controlled retry after prerequisite satisfaction

## 4.8 Agilefant：目前最大的性能缺口

Agilefant 是目前與目標差距最大的 AUT 之一。

近期六分鐘 short run 已看到一個重要訊號：

- 晚段 coverage 會跳升
- 代表系統不是完全看不到高價值 target
- 問題在於這些 target 被啟動得太晚、追打得太短

因此 Agilefant 最重要的下一步不是「再加入更多 target source」，而是：

### Productive Target Activation Urgency

當某個 materialized target 或 action-style target 已經證明自己有 coverage 或 object evidence 時，系統應在短窗口內：

1. 提高其 local follow-up 優先度
2. 暫時降低過早 cooling/blacklist 的權重
3. 先把高價值局部走完，再決定是否退出

這一點對 Agilefant 特別關鍵，也有機會外溢幫助 4gaBoards 與 Gadael。

## 4.9 哪些策略已被 live evidence 支持？

這是本研究目前最重要的一張表，因為它直接區分「系統有這功能」和「這功能真的改善 coverage」。

| 策略 / 模組 | Unit test | Live trigger | 可保守宣稱帶來 coverage 價值 | 目前結論 |
| --- | --- | --- | --- | --- |
| Route-quality memory | 是 | 是 | 是 | 已被 live 支持 |
| Productive suppression | 是 | 是 | 是 | 已被 live 支持 |
| Weak fallback suppression | 是 | 是 | 部分是 | 可視為有效保護機制 |
| Deterministic planning fallback | 是 | 是 | 是（Timeoff） | 已被 Timeoff 30+30 支持 |
| Stuck-form exhaustion handoff | 是 | 尚未明顯看到 | 否 | 只能說 unit-level 成立 |
| LLM-generated planning tasks | 有實作 | 本次關鍵 run 無 | 否 | 尚待獨立證明 |
| Workflow commitment policy | 有實作 | 有 | 證據混合 | 不宜當穩定 baseline |
| LLM family audit reviewer | 有實作 | 可觸發 | 未有強證據 | 仍屬實驗模組 |

## 4.10 對近期性能波動的解讀

### Timeoff 為何曾掉出 60%？

根據近期診斷，較可能的原因不是單一 bug，而是多種控制壓力的組合：

1. `/users/edit/:id` family 的 suppression 可能過廣  
   schedule、absence、edit 等變體容易被混成同一家族壓掉。

2. mixed outcomes 造成高價值 target 被提早黑名單化  
   即使 productive suppression 有 relax，仍可能不夠細緻。

3. planning 階段沒有任務時，若缺乏 deterministic fallback，後段會提前進入平台。

因此，Timeoff 的改善方向不是「放掉所有 suppression」，而是更細緻地區分高價值 workflow target 的 suppression key。

### Gadael 為何會比歷史最佳弱很多？

Gadael 的主要問題不在 stuck form，而在：

1. role-value signal 啟動太晚
2. preserved frontier 未在切角色後快速回補
3. 高價值 role-specific workflow 沒有足夠 activation urgency

### 哪些新策略可能傷害表現？

若要保守歸納，目前最值得警惕的是：

1. **過度廣泛的 suppression / blacklist family 合併**
2. **把 workflow commitment 用在錯的 family 上**
3. **高價值 target 缺乏局部追打急迫性**

這三者都會讓 agent 看起來「更有紀律」，但實際上錯失真正有價值的 follow-up。

## 4.11 有效性威脅（Threats to Validity）

### 內部效度（Internal Validity）

| 威脅 | 影響 | 已採取的緩解方式 |
| --- | --- | --- |
| 某些 run 中 LLM quota / availability 異常 | 會讓結果被誤判為 LLM 有效或無效 | 明確記錄 `llm_unavailable`、`tasks_generated`、fallback 路徑 |
| 多策略同時上線 | 難以隔離單一策略的因果效果 | 使用 preset/ablation 與單 AUT 逐步驗證 |
| suppression 與 fallback 互相影響 | 可能誤判何者帶來增益 | 讀取 trigger evidence 與 targeted logic 狀態 |

### 外部效度（External Validity）

| 威脅 | 影響 | 已採取的緩解方式 |
| --- | --- | --- |
| AUT 類型有限 | 不代表所有 Web 系統 | 使用六個異質 benchmark，涵蓋 blog、協作、金融、管理 |
| 單 AUT sequential 驗證 | 與大規模平行測試場景不同 | 明確將其視為當前硬體限制下的穩定驗證 protocol |
| Gadael 仍為 server-source-only | 不能直接與 whole-app coverage 混算 | 在所有報告中明確標記 metric scope |

### 建構效度（Construct Validity）

| 威脅 | 影響 | 已採取的緩解方式 |
| --- | --- | --- |
| line coverage 不完全等於測試品質 | 可能高估某些低價值路徑 | 輔以 branch coverage、workflow evidence、termination quality |
| page/state 數量不代表高價值探索 | 可能誤判 agent 廣度為有效性 | 以 coverage delta 與 productive evidence 為主 |

### 結論效度（Conclusion Validity）

| 威脅 | 影響 | 已採取的緩解方式 |
| --- | --- | --- |
| 將程式存在誤當成功能有效 | 會過度承諾研究貢獻 | 區分 unit evidence、live trigger、coverage gain evidence |
| 用短跑結果推論長跑穩定性 | 可能高估策略成熟度 | 對 4gaBoards、Gadael 僅作保守判讀，不直接宣稱穩定超標 |

---

# 5. 結論與展望（Conclusion & Future Work）

## 5.1 核心結論

本研究目前最重要的結論可整理如下：

### 結論一：本系統已從「結構探索工具」演化成「workflow-aware exploration framework」

其核心價值不再只是多點幾個按鈕，而是能整合：

- 結構化頁面理解
- 工作流延續
- 角色切換
- 路由品質記憶
- 停滯抑制
- 覆蓋率回饋

### 結論二：generalized stagnation control 是目前最有研究價值的成果之一

與其說系統是靠大量 AUT-specific hack 進步，不如說近期真正成熟的部分是把共通失效型態抽象為可泛化控制，例如：

- route-quality memory
- productive suppression
- weak fallback suppression
- blocked frontier activation
- deterministic fallback rescue

### 結論三：Timeoff 歷史上可在 30+30 條件達標，但目前尚未穩定重現

歷史單 AUT、30 分鐘演算法探索 + 30 分鐘 planning run 曾達：

- `60.71%` line

超過使用者目標：

- `60.30%`

但 2026-07-01 最新 `aligned-planning` 30+30 run 僅達 `58.90%` line，因此目前較正確的結論是「曾達標，但最新策略尚未穩定重現」。

### 結論四：目前有 live 證據支持的是 deterministic fallback，不是 LLM planning 本身

這是一個非常重要、也非常誠實的研究結論。  
目前不應宣稱：

- 「LLM planning 已提升 coverage」

較正確的說法是：

- 「在 planning window 中，deterministic fallback / plateau workflow target injection 已被證明有用；LLM-generated tasks 的獨立效果仍待驗證。」

### 結論五：Agilefant、Parabank、Gadael 代表了三種不同層次的未解瓶頸

| AUT | 主要瓶頸類型 |
| --- | --- |
| Agilefant | 高價值 target 啟動太晚、追打太短 |
| Parabank | prerequisite workflow 未被持久化與回補 |
| Gadael | role/frontier signal 與 cross-role activation 不穩 |

這也說明下一步不能再用單一修補思維處理所有 AUT。

## 5.2 本研究的主要貢獻

本研究目前可主張的貢獻包括：

1. 提出一套結構式、工作流感知、coverage-driven 的 Web GUI 探索框架。
2. 將後期低收益循環問題抽象為 generalized stagnation-control。
3. 建立了區分「功能存在」與「live 生效」的證據文化。
4. 在單 AUT 嚴格驗證條件下，重新證明 Timeoff 可達既定 coverage 目標。
5. 對多 AUT benchmark 的剩餘缺口提出更有系統性的改進方向。

## 5.3 未來展望（Future Prospects）

接下來最值得投入的研究方向如下：

### 1. Productive Target Activation Urgency

這是目前最優先、也最有可能立即改善 Agilefant 與 4gaBoards 的方向。

目標是讓高價值 target 一旦出現 coverage 或 object evidence，就能在短窗口內被優先吃完，而不是太早被 cooling 或 family noise 稀釋。

### 2. Prerequisite-Aware Retry Ledger

對 Parabank 類型 AUT，需要把：

- 哪些前置條件已完成
- 哪些交易因 prerequisite 不足而失敗
- 何時應重新允許 controlled retry

明確持久化為 workflow ledger。

### 3. Role / Frontier Signal Repair

對 Gadael，需要補強：

- cross-role frontier seeding
- pre-switch preserved frontier activation
- home bounce outcome guard

讓角色切換後不是回到低價值 landing，而是立刻接回高價值 backlog。

### 4. LLM Planning 的真正獨立驗證

若要主張 LLM planning 有效，後續必須在下列條件都成立時再下結論：

1. LLM 可用
2. tasks 真正被生成
3. tasks 被執行
4. coverage delta 可歸因於該任務，而非 fallback 或既有 frontier

### 5. 更完整的跨 AUT ablation study

目前 launcher 已收斂為六個關鍵消融按鈕，未來可進一步用它們形成更清楚的比較軸線：

- `dom-baseline`
- `guided-lite`
- `logic-template`
- `reflective-workflow`
- `role-value`
- `aligned-planning`

這樣可更具體回答：

- workflow reflection 的價值是什麼？
- role-value switching 在哪些 AUT 最關鍵？
- 純結構式基線與中階引導之間的差距有多大？

## 5.4 建議的後續實驗順序

| 優先級 | 實驗主題 | 驗證 AUT | 預期回答 |
| --- | --- | --- | --- |
| P0 | Productive target activation urgency | Agilefant | 能否突破晚段才吃到高價值 target 的瓶頸 |
| P1 | Prerequisite-aware retry ledger | Parabank | 能否把 branch signal 轉成更高 line coverage |
| P2 | Role/frontier signal repair | Gadael | 能否重新逼近 45%+ 並提升穩定性 |
| P3 | repeat confirmation | 4gaBoards | `38.53%` 是否可重現，並確認是否能穩定停留在目標線以上 |
| P4 | regression confirmation | Timeoff | 驗證 60.71% 是否可重現 |
| P5 | regression guard | Realworld | 確保高 coverage AUT 不被新策略破壞 |

---

# 6. 附錄（可選投影片）

## 6.1 建議的 20 頁投影片拆法

1. 題目與研究摘要  
2. 研究背景  
3. 問題痛點與研究缺口  
4. 研究目的與 RQ  
5. Benchmark 與目標 coverage  
6. 相關研究分類  
7. TEMAC 與本研究定位  
8. 系統總架構圖  
9. 核心功能模組  
10. 六個關鍵消融按鈕  
11. 實驗對象與 coverage harness  
12. 實驗流程與單 AUT 驗證 protocol  
13. 整體結果總表  
14. Timeoff 30+30 case study  
15. Realworld 與 4gaBoards 討論  
16. Gadael、Parabank、Agilefant 討論  
17. 哪些策略真的被 live 證明有效  
18. Threats to Validity  
19. 結論與研究貢獻  
20. Future Work 與下一輪實驗計畫

## 6.2 建議在簡報中特別強調的句子

1. **本研究目前最可信的 live 貢獻，不是「LLM 變很強」，而是 generalized stagnation control 已逐步成熟。**
2. **Timeoff 已在單 AUT、30+30 條件下重新達到 60.71% line coverage。**
3. **route-quality memory 與 productive suppression 已有跨 AUT live evidence。**
4. **stuck-form handoff 目前只能說 unit-level 成立，不能說已改善整體 coverage。**
5. **4gaBoards 最新單次 run 已達 `38.53%`，但目前更準確的結論是「已碰到目標線，仍待重複驗證穩定性」。**
6. **Agilefant 的下一刀應放在 productive target activation urgency，而不是再盲目增加 target source。**

## 6.3 內部文件來源

本稿主要根據下列本地文件整理：

- `aiguide_standalone/README.md`
- `aiguide_standalone/ARCHITECTURE.md`
- `aiguide_standalone/docs/TEMAC_AUT_ONBOARDING.md`
- `aiguide_standalone/docs/experiments/2026-05-26/2026-05-26_METHOD_VS_TEMAC_README.md`
- `aiguide_standalone/docs/experiments/2026-06-23/2026-06-23_PAPER_RQ_AND_METHOD_EVOLUTION_ZH.md`
- `aiguide_standalone/docs/experiments/2026-06-26/2026-06-26_TEMAC_TARGET_GAP_PRIORITY_AND_PLAN_ZH.md`
- `aiguide_standalone/docs/experiments/2026-06-27/2026-06-27_ROUTE_QUALITY_GUARD_VALIDATION_ZH.md`
- `aiguide_standalone/docs/experiments/2026-06-28/llm_planning_fallback_timeoff_validation.md`
- `aiguide_standalone/docs/experiments/2026-06-29/new_planning_timeoff_30p30_validation.md`

## 6.4 參考文獻（簡報版可只留一頁）

1. Chenxu Liu et al. *Temac: Multi-Agent Collaboration for Automated Web GUI Testing*. arXiv:2506.00520.
2. 本研究內部實驗記錄與 benchmark onboarding 文件。
