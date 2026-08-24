# Decision and Execution Layer — Visual Illustration

這一層是系統的「決策與執行中心」。它不是單純觀察頁面，而是根據 Perception Layer 提供的資訊，選擇下一步要執行的動作，並把這些動作真正送到瀏覽器中執行。

## 1. 整體圖：Decision and Execution Layer

```mermaid
flowchart TD
    A[Observed State]
    B[Decision State Controller]
    C[Rule-Based Strategy Module]
    D[LLM Diagnostic and Repair Module]
    E[Policy Execution Subsystem]
    F[Action Selection and Planning]
    G[Browser Interaction Execution]
    H[Outcome Observation]

    A --> B
    B -->|Rule-based path| C
    B -->|LLM diagnostic path| D
    C --> E
    D --> E
    E --> F
    F --> G
    G --> H
```

## 中文說明

### 1. 觀察到的狀態作為輸入
這一層的起點是「Observed State」。也就是前一層 Perception and Analysis Layer 已經整理好的資訊，例如：
- 目前頁面是什麼類型
- 有哪些可互動元素
- 是否出現錯誤訊息
- 目前是否需要重試或修復

這些資訊會作為 Decision Layer 的輸入。

### 2. Decision State Controller
這一層的核心是 Decision State Controller。它負責判斷目前應該走哪條路徑：
- Rule-based path：使用規則引擎做穩定、可重複的決策
- LLM diagnostic path：當規則無法處理時，使用 LLM 進行診斷與修復

也就是說，這個控制器並不直接操作瀏覽器，而是負責決定「要採用哪種決策策略」。

### 3. Rule-Based Strategy Module
當系統處於穩定狀態時，通常會選擇規則引擎。
這一模組會依據現有的頁面特徵與歷史經驗，決定下一步最可能的動作，例如：
- 點擊某個按鈕
- 填寫某個欄位
- 選擇某個導航連結
- 跳過某些不相關的元素

這種方式的優點是：
- 決策較穩定
- 比較可重現
- 適合大多數常規操作

### 4. LLM Diagnostic and Repair Module
當規則無法有效處理時，系統會切換到 LLM Diagnostic and Repair Module。
這一模組的作用是：
- 分析目前失敗的原因
- 推斷為什麼上一個動作沒有成功
- 產生下一步更有可能成功的修復策略

例如：
- 表單填寫失敗
- 頁面跳轉異常
- 出現驗證錯誤
- 動作被某個隱藏元件或彈窗阻擋

這個模組讓系統具備「從失敗中修復」的能力。

### 5. Policy Execution Subsystem
當決策路徑確定後，系統會進入 Policy Execution Subsystem。
這裡的目的不是再做決策，而是把決策轉成可執行的行為規劃。
也就是說，系統會把抽象的策略轉成具體的下一步操作。

### 6. Action Selection and Planning
在這一步，系統會選出真正要執行的動作，例如：
- Click Login Button
- Fill Email Input
- Navigate to Dashboard
- Submit Form

這一階段會把動作整理成一個可執行的計畫，供後續執行。

### 7. Browser Interaction Execution
最後，系統將這些行為真正送入瀏覽器執行。
這個階段會直接影響外部環境，例如：
- 點擊元素
- 輸入內容
- 切換頁面
- 提交表單

### 8. Outcome Observation
每次執行後，系統會觀察結果，判斷這一步是成功、失敗，還是需要再次修復。
這些觀察結果會再回流到下一輪決策。

---

## 2. 更細緻的流程圖：從狀態到執行

```mermaid
flowchart LR
    A[Current Page State] --> B[Decision State Controller]
    B --> C[Rule-Based Strategy]
    B --> D[LLM Repair Strategy]
    C --> E[Action Planning]
    D --> E
    E --> F[Browser Action]
    F --> G[Observed Result]
    G --> B
```

這張圖說明的是一個完整的閉環：
- 先觀察目前頁面狀態
- 再判斷使用哪種策略
- 然後產生下一步動作
- 執行後再重新觀測結果
- 觀測結果再次回到決策階段

這就是系統的「感知 → 決策 → 執行 → 觀測」循環。

---

## 3. 以登入流程為例

```mermaid
flowchart TD
    A[Login Page]
    B[Decision Controller]
    C[Rule-Based Fill Form]
    D[Submit Action]
    E[Observe Result]
    F[Dashboard]
    G[Error Page]

    A --> B
    B --> C
    C --> D
    D --> E
    E -->|Success| F
    E -->|Failure| G
```

### 這個案例的含義
- 系統先看到 Login Page
- 決策模組判斷接下來要填寫表單
- 規則策略會把欄位內容填入
- 然後執行 Submit
- 執行後觀察結果
  - 成功則進入 Dashboard
  - 失敗則進入 Error Page

這正是 Decision and Execution Layer 的典型工作方式。

---

## 4. 這一層的核心價值

Decision and Execution Layer 的關鍵不是「知道頁面長什麼樣」，而是「知道下一步該怎麼做」。
它將前一層的感知結果轉化為具體行為，讓系統真正具備行動能力。

簡單來說：
- Perception Layer 告訴系統「看到什麼」
- Decision and Execution Layer 告訴系統「下一步做什麼」
