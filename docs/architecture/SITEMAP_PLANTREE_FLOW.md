# Sitemap and Plantree — Visual Illustration

下面提供兩張較大規模的 Mermaid 圖，分別表示 Sitemap 與 Plantree 的角色。兩者都以英文標籤呈現，中文說明則說明其意義與用途。

## 1. Sitemap: Web State Graph

```mermaid
flowchart TD
    A[Home Page]
    B[Login Page]
    C[Dashboard]
    D[Settings Page]
    E[Error Page]
    F[Admin Page]

    A --> B
    B --> C
    B --> E
    C --> D
    C --> F
    D --> E

    B:::state
    C:::state
    D:::state
    E:::state
    F:::state
    A:::state

    classDef state fill:#EAF4FF,stroke:#4A78C2,stroke-width:1.5px;
```

### 中文說明
Sitemap 主要記錄「頁面狀態圖」。
它把每一次觀測到的網頁視為一個 State Node，並把不同頁面之間的轉移記錄為 Edge。

這張圖展示了一個較大規模的例子：
- 從 Home Page 進入 Login Page
- 從 Login Page 可能進入 Dashboard 或 Error Page
- 從 Dashboard 再進入 Settings Page 或 Admin Page

這代表系統會逐步建立一張「網頁地圖」，記錄哪些頁面曾被訪問、哪些路徑曾被走過，以及哪些狀態可能是成功或失敗的分支。

## 2. Plantree: Task Planning Tree

```mermaid
flowchart TD
    A[Root Goal: Access Account]
    B[Subtask: Open Login Page]
    C[Subtask: Fill Credentials]
    D[Subtask: Submit Form]
    E[Subtask: Verify Result]
    F[Alternative: Retry with Correct Credentials]
    G[Alternative: Redirect to Error Recovery]

    A --> B
    B --> C
    C --> D
    D --> E
    D --> F
    D --> G

    A:::task
    B:::task
    C:::task
    D:::task
    E:::task
    F:::task
    G:::task

    classDef task fill:#F6F3E8,stroke:#B88A00,stroke-width:1.5px;
```

### 中文說明
Plantree 主要記錄「任務規劃樹」。
它不是在記錄頁面，而是在記錄一個高層目標如何被拆解成多個子任務，並依序執行。

這張圖展示了一個較大規模的例子：
- 根目標是 Access Account
- 先開啟登入頁面
- 再填寫帳號密碼
- 接著提交表單
- 最後驗證結果
- 如果提交失敗，系統可以進入 Retry 或 Error Recovery 的替代分支

這代表 Plantree 不只記錄「做什麼」，也記錄「如果失敗怎麼修正」。

## 3. 兩者的關係

```mermaid
flowchart LR
    A[Sitemap: Observed Web States] --> C[Decision Module]
    B[Plantree: Planned Subtasks] --> C
    C --> D[Next Action]
```

### 中文說明
- Sitemap 提供系統「目前在哪個頁面」的狀態資訊。
- Plantree 提供系統「接下來要完成哪些任務」的計畫資訊。
- 兩者共同驅動 Decision Module，決定下一步要執行什麼行動。

## 一句話總結
- Sitemap = 網頁地圖，記錄狀態與轉移。
- Plantree = 任務樹，記錄目標與子任務。

### 1. Sitemap 是什麼
Sitemap 主要用來記錄「網頁狀態圖」。
它把每次觀測到的頁面當成一個 State Node，並把不同頁面之間的導航行為記成 Edge。

它的用途包括：
- 記錄哪些頁面已經被訪問
- 記錄不同頁面之間的轉移關係
- 發現哪些路徑是成功的，哪些是死胡同
- 幫助系統避免重複探索相同狀態

### 2. Plantree 是什麼
Plantree 主要用來記錄「任務與執行計畫」。
它不是記錄頁面，而是記錄一個目標如何被拆解成若干子任務，並依序執行。

它的用途包括：
- 將高層目標拆成可執行的子任務
- 記錄任務的前後依賴關係
- 追蹤哪個子任務已完成、正在執行、或失敗
- 在失敗時提供重試與修復依據

### 3. 它們的關係
Sitemap 和 Plantree 雖然各自關注不同層次，但彼此是互補的：
- Sitemap 提供「世界狀態」
- Plantree 提供「任務計畫」

也就是說：
- Sitemap 告訴系統「現在在哪一個頁面」
- Plantree 告訴系統「現在要完成哪一個任務」

## 範例說明

假設目前系統在 LoginPage：
- Sitemap 會記錄這個頁面的狀態與可互動元素
- Plantree 會記錄目前任務是要完成「Fill Form」與「Submit」
- 如果提交成功，Sitemap 會新增 Dashboard 的狀態節點，而 Plantree 會把 Verify Result 標記為下一個子任務

## 一句話總結
- Sitemap = 網頁地圖
- Plantree = 任務樹
