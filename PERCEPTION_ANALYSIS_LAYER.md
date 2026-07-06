# Perception and Analysis Layer — Visual Illustration

下面這張 Mermaid 圖是針對 Perception and Analysis Layer 的圖像說明，圖中使用英文標籤，說明使用中文。

```mermaid
flowchart TD
    A[Browser Observation] --> B[Page Perception Module]
    B --> C[Structure Extraction]
    C --> D[Form / Link / Error Detection]
    D --> E[Semantic Filtering]
    E --> F[State Representation]
    F --> G[Graph Memory Update]

    subgraph Example[Example: Login Flow]
        H[URL: /login]
        I[Input: Email]
        J[Input: Password]
        K[Button: Login]
        L[URL: /dashboard]
    end

    H --> B
    I --> C
    J --> C
    K --> C
    L --> G

    F --> M[State Node: LoginPage]
    G --> N[State Node: Dashboard]
    M -->|Click Login| N

    classDef main fill:#E8F1FF,stroke:#4A78C2,stroke-width:1.5px;
    classDef example fill:#F8F6E8,stroke:#B88A00,stroke-width:1px;

    class A,B,C,D,E,F,G main;
    class H,I,J,K,L,M,N example;
```

## 中文說明

這張圖表示 Perception and Analysis Layer 的核心工作是：先觀察目前網頁，然後把它轉換成可供後續決策使用的結構化資訊。

### 1. 觀測頁面
- 系統先從瀏覽器取得目前頁面的狀態，例如 URL、HTML、標題與可互動元素。
- 這一步屬於「感知」階段。

### 2. 解析頁面內容
- 接著，Page Perception Module 會分析頁面內容，辨識出：
  - 表單欄位
  - 超連結
  - 錯誤訊息
  - 成功訊號
  - 頁面類型

### 3. 形成語義化表示
- 系統會把這些資訊整理成一個可理解的狀態描述。
- 例如在登入頁面中，會辨識出 email 欄位、password 欄位與 Login 按鈕。

### 4. 建立狀態節點與圖結構
- 這個頁面狀態會被轉換成一個 State Node。
- 如果系統從這個頁面導航到下一個頁面，就會建立一條 Edge。
- 這樣之後就可以記住：「哪些頁面已經看過」、「哪些路徑曾經走過」、「哪些頁面可能是死胡同」。

## Graph 範例

下面是一個更直觀的 graph 範例：

```mermaid
graph TD
    A[State: LoginPage]
    B[State: Dashboard]
    C[State: ErrorPage]

    A -->|Click Login| B
    A -->|Invalid Credentials| C
```

這個範例說明了三件事：
- A 是一個觀測到的頁面狀態，稱為 State Node。
- B 和 C 是後續可能到達的不同狀態。
- 連線 A --> B 或 A --> C 代表一條 Edge，表示系統從某個頁面狀態轉移到下一個狀態。

## 案例說明

以登入頁面為例：
- 觀察到網址是 /login
- 辨識出三個互動元素：Email、Password、Login
- 系統把這些資訊整合成一個 LoginPage 狀態節點
- 若後續點擊 Login 並進入 Dashboard，則會建立一條從 LoginPage 到 Dashboard 的邊
- 若輸入錯誤帳號密碼，則可能導向 ErrorPage

## 這一層的目的

Perception and Analysis Layer 的角色不是直接執行操作，而是負責把「看到的網頁」轉成「可被後續策略模組使用的資訊」。
它是整個系統中最基礎的記憶與理解層。

### 1. 觀測頁面
- 系統先從瀏覽器取得目前頁面的狀態，例如 URL、HTML、標題與可互動元素。
- 這一步屬於「感知」階段。

### 2. 解析頁面內容
- 接著，Page Perception Module 會分析頁面內容，辨識出：
  - 表單欄位
  - 超連結
  - 錯誤訊息
  - 成功訊號
  - 頁面類型

### 3. 形成語義化表示
- 系統會把這些資訊整理成一個可理解的狀態描述。
- 例如在登入頁面中，會辨識出 email 欄位、password 欄位與 Login 按鈕。

### 4. 建立狀態節點與圖結構
- 這個頁面狀態會被轉換成一個 State Node。
- 如果系統從這個頁面導航到下一個頁面，就會建立一條 Edge。
- 這樣之後就可以記住：「哪些頁面已經看過」、「哪些路徑曾經走過」、「哪些頁面可能是死胡同」。

## 案例說明

以登入頁面為例：
- 觀察到網址是 /login
- 辨識出三個互動元素：Email、Password、Login
- 系統把這些資訊整合成一個 LoginPage 狀態節點
- 若後續點擊 Login 並進入 Dashboard，則會建立一條從 LoginPage 到 Dashboard 的邊

## 這一層的目的

Perception and Analysis Layer 的角色不是直接執行操作，而是負責把「看到的網頁」轉成「可被後續策略模組使用的資訊」。
它是整個系統中最基礎的記憶與理解層。
