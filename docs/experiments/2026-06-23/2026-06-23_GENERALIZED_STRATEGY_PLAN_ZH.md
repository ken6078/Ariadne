# 2026-06-23 泛化改善策略規劃

## 目標

這一輪的目標不是再替單一 AUT 補更多特例，而是把最近幾個反覆出現的問題，整理成可泛化的策略層改善：

1. `Timeoff` 的同 entity edit/detail/schedule/absences 迴圈
2. `4gaboards` 的假登入成功與 public shell 誤判
3. `Gadael` 的 cross-role frontier 發現太晚、切換後吃不到
4. 沒有 LLM quota 時 rescue 能力明顯變弱

這份文件先描述策略，再對應到建議的落地順序。

## 核心原則

### 1. 不用單一頁面判斷，改用「結構化證據」

很多錯誤不是出在某一個 URL，而是出在我們太快用單一訊號下結論。

典型例子：

- 只因為登入後跳到新 URL，就當作登入成功
- 只因為某一個 detail page 暫時有 gain，就繼續留在同一條 sibling chain
- 只因為切到新 role，就假設 preserved frontier 之後自然會被吃到

泛化改善的方向，是把這些判斷改成多訊號證據累積：

- auth evidence
- workflow chain yield
- blocked frontier readiness
- rescue opportunity cost

### 2. 冷卻單位從 page 擴大到 workflow neighborhood

只冷卻單一 URL 常常不夠，因為 agent 會立刻從 sibling route 繞回來。

更好的做法是把冷卻單位切成：

1. `family`
2. `entity`
3. `entity-chain`
4. `workflow neighborhood`

例如：

- `/users/edit/1`
- `/users/edit/1/schedule`
- `/users/edit/1/absences`

本質上屬於同一條 entity-chain。若整條鏈已經顯示低收益，就應該一起降權，而不是只封其中一頁。

### 3. role / auth / workflow blocked frontier 要保留語意

frontier 不應該只是普通 queue。

應該區分：

- local frontier
- workflow frontier
- role-blocked frontier
- auth-blocked frontier

當阻塞條件解除時：

- role 切換成功
- auth 恢復
- current family plateau

就應該立即提升對應 frontier，而不是讓它重新跟一般 BFS 候選競爭。

## 策略模組

### A. Auth Evidence Scorer

#### 問題

目前 auth 判定容易走向兩種極端：

1. 太鬆：
   - `4gaboards` 只到 `/public/dashboard` 就被當作成功
2. 太嚴：
   - `Timeoff` 明明可以進 `/calendar/`，卻因某些 post-submit error signal 被誤殺

#### 泛化解法

改成 evidence-based auth scoring，而不是單點 hard gate。

#### 建議訊號

正向訊號：

- 已離開 login/register/forgot-password family
- 沒有 visible login form
- route 不在 public family
- page 具有 meaningful surface
- 出現 authenticated-only affordance
- 可穩定打開 protected route 而不被送回 login

負向訊號：

- runtime `401/403/unauthorized`
- visible login form 仍存在
- login/signin/register route 仍存在
- error page / blank shell
- public landing 但沒有後續 protected evidence

#### 目標

讓 auth success 變成：

- 對假成功更嚴格
- 對真成功更寬容
- 不需要為每個 AUT 寫死 landing page

### B. Entity-Chain Yield Cooling

#### 問題

`Timeoff` 目前最大問題不是單一 `/users/edit/1/`，而是：

- `edit`
- `schedule`
- `absences`

這些 sibling route 會彼此重新喚醒。

#### 泛化解法

建立 entity-chain 層級的 yield stats：

1. sibling page 數量
2. repeated visits
3. recent branch/line gain
4. submit success / error banner
5. redirect / auth noise

當整條 chain 顯示低收益時：

- 不只 demote current page
- 也 suppress 新的 sibling detail candidate
- BFS enqueue / dequeue 同步略過

### C. Blocked Frontier Activation

#### 問題

`Gadael` 現在已經能找到 cross-role frontier，但切換後還是常常太晚吃到。

#### 泛化解法

當 role switch / auth recovery 是由 blocked frontier 驅動時：

1. 將 preserved target 升級成 immediate next target
2. 在切換後的前 1~2 步給它較高優先級
3. 暫時降低 landing normalization / dwell hesitation 對它的抑制

這不需要硬編碼 `/#/home`，而是把「阻塞解除後要立即啟動」做成通用規則。

### D. Deterministic Rescue First

#### 問題

當 LLM quota 不足時，很多 stuck analyzer / rescue 會直接退化。

#### 泛化解法

rescue pipeline 改成：

1. deterministic diagnosis
2. deterministic rescue
3. only then LLM escalation

deterministic diagnosis 訊號可包含：

- revisit count
- similarity loop
- no-gain window
- redirect loop
- repeated error banner
- blank shell / empty observer

對應 deterministic rescue：

- auth revalidation
- entity-chain cooldown
- structured observer rebuild frontier
- preserved blocked frontier promotion
- breadth fallback

## 建議落地順序

### 第一階段：Auth Evidence Scorer

理由：

- 現在 `4gaboards` 被 auth correctness 卡住
- `Timeoff` 也已經出現誤殺成功 session 的跡象
- auth 判斷若不穩，後面的 coverage 解讀都會被污染

### 第二階段：Entity-Chain Yield Cooling

理由：

- 這是目前 `Timeoff` 最明顯的 coverage 浪費來源
- 也是最常見、最泛化的一種 workflow loop 類型

### 第三階段：Blocked Frontier Activation

理由：

- `Gadael` 已經證明 preserved frontier 有用
- 現在差的是把「知道」變成「立刻行動」

## 本輪先做什麼

本輪先開始第一階段：

1. 把 auth success/failure 從 hard gate 改成 evidence scoring
2. 讓 current post-login landing 也能被評估，不必只能靠固定 verify path
3. 保留對 `4gaboards` 的嚴格 public-route 檢查
4. 避免 `Timeoff` 這種已落到受保護頁面卻被誤判失敗

後續再接第二階段的 entity-chain 冷卻。
