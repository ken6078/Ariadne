# Feedback and Evaluation Layer — Visual Illustration

這一層是系統的「反饋與評估中心」。每次執行完動作後，這一層會評估結果、更新記憶體、並決定是否需要重試或進行修復。

## 1. 整體圖：Feedback and Evaluation Layer

```mermaid
flowchart TD
    A[Browser Action Outcome]
    B[Outcome Observation and Diagnosis]
    C[Graph Memory Update]
    D[Coverage and Trace Evaluation]
    E[Logging, Snapshot, and Result Export]
    F[Historical Replay and Recovery Feedback]
    G[Result Aggregation and Presentation]
    H[Decision Module]

    A --> B
    B --> C
    B --> D
    B --> E
    C --> F
    D --> G
    E --> G
    F --> H
    G --> H
```

## 中文說明

### 1. 瀏覽器動作結果作為輸入
這一層的起點是「Browser Action Outcome」，也就是前一層執行動作後，瀏覽器返回的結果。
例如：
- 頁面成功轉移到新 URL
- 表單提交成功，得到確認訊息
- 出現錯誤訊息或驗證失敗
- 頁面無反應或超時

### 2. Outcome Observation and Diagnosis
這個模組會分析執行結果，判斷是否成功：
- 比較執行前後的頁面狀態是否改變
- 檢查是否出現預期的成功訊號
- 檢查是否出現任何錯誤訊息或異常
- 判斷是否需要重試或修復

這一步的目的是把「原始瀏覽器反饋」轉成「可理解的成功/失敗判斷」。

### 3. Graph Memory Update
如果執行成功，這個模組會更新 Sitemap（頁面狀態圖）：
- 記錄新到達的頁面狀態
- 建立從上一個狀態到這個狀態的邊（Edge）
- 標記這個狀態的特徵（是否是死胡同、是否成功等）
- 存儲可互動元素與可採取的下一步動作

如果失敗，也會更新圖，但會標記為失敗路徑，供之後修復時參考。

### 4. Coverage and Trace Evaluation
這個模組會收集與評估代碼覆蓋率：
- 從 AUT（應用程式）收集代碼覆蓋率資料
- 計算與上一步相比是否有新的覆蓋
- 判斷是否觸發了新的功能或代碼路徑
- 如果覆蓋率停滯，可能觸發深層互動策略

這讓系統知道「這步動作是否帶來了進展」。

### 5. Logging, Snapshot, and Result Export
這個模組會記錄執行細節：
- 存儲本步驟的截圖
- 記錄執行日誌（包含動作、結果、錯誤等）
- 導出結果數據為 JSON / PNG / 文本
- 準備供後續分析或展示用的資料

### 6. Historical Replay and Recovery Feedback
這個模組會檢查歷史記錄並決定是否需要修復：
- 查看歷史上是否有相似的失敗
- 尋找之前成功的解決方法
- 如果這個狀態曾經成功過，可能建議重用之前的策略
- 如果持續失敗，可能建議進入修復模式

### 7. Result Aggregation and Presentation
這個模組會把所有結果聚合起來：
- 把覆蓋率、日誌、截圖組織成一份完整的結果報告
- 更新 results/ 目錄中的各種輸出檔案
- 準備供 Launcher 或使用者查看的資訊

### 8. 反饋回決策模組
最後，這一層會把評估結果送回 Decision Layer：
- 如果成功，決策層可以繼續執行下一個任務
- 如果失敗，決策層會進入診斷或修復模式
- 如果覆蓋率停滯，決策層會切換探索策略

這形成一個完整的閉環。

---

## 2. 更細緻的流程圖：評估與更新迴圈

```mermaid
flowchart LR
    A[Execute Action] --> B[Observe Result]
    B --> C[Successful?]
    C -->|Yes| D[Update Sitemap]
    C -->|No| E[Log Failure]
    D --> F[Update Coverage]
    E --> F
    F --> G[Decide Next Step]
    G --> H[Next Action]
```

這張圖說明的是一個完整的反饋迴圈：
- 執行動作
- 觀察結果
- 判斷成功或失敗
- 更新系統記憶
- 決定下一步

---

## 3. 以登入流程為例

```mermaid
flowchart TD
    A[Submit Login Form]
    B[Wait for Result]
    C[Page Changed?]
    D1[Success: Update Sitemap with Dashboard State]
    D2[Failure: Log Error, Update Error Memory]
    E1[Coverage Increased?]
    E2[No Progress]
    F1[Next: Task Verification]
    F2[Next: Retry or Repair]

    A --> B
    B --> C
    C -->|URL changed to /dashboard| D1
    C -->|Still at /login| D2
    D1 --> E1
    D2 --> E2
    E1 -->|Yes| F1
    E1 -->|No| F2
    E2 --> F2
```

### 這個案例的含義
- 系統執行 Submit Login Form
- 等待瀏覽器反饋
- 判斷頁面是否改變
  - 如果成功進入 Dashboard，更新 Sitemap
  - 如果仍在登入頁，記錄失敗
- 檢查覆蓋率是否增長
  - 如果有新覆蓋，進入任務驗證
  - 如果沒有進展，進入重試或修復模式

---

## 4. 這一層的核心價值

Feedback and Evaluation Layer 的關鍵作用是：
- 確保系統知道「上一步是否成功」
- 積累系統的記憶與經驗
- 發現進展停滯並觸發修復機制
- 為後續決策提供基礎

沒有這一層，系統會變成：
- 無法判斷動作是否有效
- 無法積累經驗
- 容易陷入無限重複

---

## 5. 與其他層的連接

```mermaid
flowchart LR
    P[Perception & Analysis Layer]
    D[Decision & Execution Layer]
    F[Feedback & Evaluation Layer]

    P -->|State Information| D
    D -->|Execute Action| F
    F -->|Update Memory| P
    F -->|Next Decision| D
```

這張圖說明了三層的完整互動：
- Perception 告訴系統「看到什麼」
- Decision 決定「下一步做什麼」
- Feedback 評估「結果如何」並回饋給前兩層

這形成一個持續的感知 → 決策 → 執行 → 評估的循環。

---

## 一句話總結

Feedback and Evaluation Layer 的作用是把「執行的結果」轉成「系統的學習」，讓系統不只會做動作，還會記住每次的成敗並據此調整策略。
