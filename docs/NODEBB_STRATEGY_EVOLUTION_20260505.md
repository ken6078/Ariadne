# NodeBB 策略演進紀錄

更新日期：2026-05-05

## 1. 背景

這份紀錄整理的是 NodeBB 在黑箱探索過程中，從「黑名單/死路遮罩策略帶來高 coverage」開始，到後來發現策略過於激進、反而拖累整體探索，再一路修正到目前版本的完整脈絡。

這裡的重點不是只記「加了哪些 feature」，而是把每一輪觀察到的現象、對應的推論、以及後續修正串成一條因果線。

---

## 2. 早期高點：黑名單策略帶來 67% coverage

一個很重要的基準點是這個 run：

- `results/20260427/nodebb/20260427_2024_nodebb_59m_67-33`

在這一輪中，NodeBB 在：

- `42m53s`
- `step 132`
- `67.22% line / 32.52% branch`

就已經到達很高的 coverage。

對應檔案：

- `results/20260427/nodebb/20260427_2024_nodebb_59m_67-33/logs/agent_status.json`
- `results/20260427/nodebb/20260427_2024_nodebb_59m_67-33/logs/coverage_history.json`

當時這個結果讓我們注意到一件事：

- 某些「黑名單 / dead-end family / repeated warning」型的機制，的確能幫 agent 很快避開沒價值頁面。

也就是說，黑名單不是沒用；它曾經明確帶來 NodeBB 的高覆蓋率成果。

---

## 3. 問題浮現：後續版本掉到 57%~58%，而且越跑越卡

到了後續版本，NodeBB 的表現明顯下滑。

代表性 run：

- `results/20260504/nodebb/20260504_1849_nodebb_82m_58-33`

在約 `43m` 時：

- `56.59% line / 30.89% branch`

整體最終只到：

- `58.02% line / 32.98% branch`

這和 `20260427_2024_nodebb_59m_67-33` 的差距非常明顯。

對應檔案：

- `results/20260504/nodebb/20260504_1849_nodebb_82m_58-33/logs/coverage_history.json`
- `results/20260504/nodebb/20260504_1849_nodebb_82m_58-33/logs/agent_status.json`

### 當時觀察到的症狀

1. NodeBB 會反覆卡在少數 route family。
2. 很多步數花在高相似頁面橫跳，而不是打開新功能。
3. agent 會被 repeated warning / empty page / admin category timeout 等訊號反覆打回。
4. `pages` 指標看起來很大，但實際上有很大一部分不是「真頁面」，而是 `state explosion`。

---

## 4. 關鍵反思：不是黑名單本身錯，而是策略太激進

後來的判斷是：

- 問題不是「黑名單完全不該有」
- 而是「它和其他恢復策略、workflow replay、state 計數方式疊在一起後，變得太激進」

這裡的「太激進」主要體現在幾件事：

1. 把壞頁判掉之後，agent 沒有真正學會不要立刻回去，導致 loop 只是換個形式重來。
2. 某些 family 被壓掉太快，但恢復策略又會把它重新喚醒，形成 oscillation。
3. `pages` 與 `states` 混在一起，讓我們一開始誤以為是「探索很廣」，實際上是「少數 URL 狂裂 state」。
4. success / failure / dead-end 的處理，有些是頁面級別，有些是 workflow 級別，彼此沒有統一。

換句話說，真正要改善的不是單一黑名單規則，而是整體探索控制邏輯。

---

## 5. 改進過程

### 5.1 先修觀測：coverage 與 launcher 同步

最先修的是觀測可靠性問題。

#### 改動

- `coverage.json` / `coverage_history.json` 改成每 5 秒同步到 `results/.../logs`
- launcher 改成每 5 秒 refresh
- `Early Finish` 加入兩個 launcher

#### 目的

- 讓畫面看到的 coverage 與實際 run 同步
- 避免誤以為 agent 沒動，實際上只是沒 flush

---

### 5.2 拆開 Pages 與 States

NodeBB 的一個核心誤導，是 `pages` 其實不是唯一 URL 數。

#### 改動

- `agent_status.json` 改成：
  - `pages = unique_urls`
  - `raw_states = site_map state count`
- GUI 分開顯示 `Pages / States`
- tree 改成 `URL 為主，state 為子節點`

---

## 6. 2026-05-07：Pseudo-Form 降權修正

### 6.1 問題

在 `20260506_2355_nodebb` 這輪中，NodeBB 最終只有：

- `54.21% line / 30.42% branch`

而且後段明顯停滯。進一步看 log，會發現 agent 大量花在這類頁面家族：

- `/user/vector/*`
- `/flags`
- `/notifications`

這些頁面有幾個共同特徵：

1. 看起來像有 form 或按鈕
2. 但多半只是 `search / filter / list-management` 型控制項
3. `ISP-Planner` 經常回報 `No business-logic targets`
4. 卻仍然被探索策略與 adaptive profile 當成「值得深挖的 form page」

換句話說，問題已經不是 state explosion，而是：

- `pseudo-form page` 被誤判成真正 workflow form

### 6.2 這次修正

這次的修正目標是泛化，而不是對 NodeBB 特判。

新增的邏輯是：

1. 將 `SEARCH_QUERY` 以外，但在 `name / label / placeholder / selector` 上明顯呈現：
   - `search`
   - `filter`
   - `sort`
   - `query`
   - `keyword`
   - `lookup`
   - `find`
   - `tag`
   等訊號的欄位，也視為 `search/filter-like field`
2. 如果一個頁面：
   - 有 form fields
   - 但所有可填欄位都像 search/filter
   - 並且連結很多、像列表頁
   則將它視為 `pseudo-form list page`
3. `Actionability-Aware Exploration` 對這類頁面降分
4. `Adaptive Exploration Profile` 不再因這類頁面很多，就把整體誤判成 `depth-heavy`

### 6.3 為什麼這算泛化

這個規則沒有使用：

- `NodeBB`
- 特定 URL family 名稱
- 專案內部 coverage 資訊
- 原始碼結構

它只使用黑箱執行時可觀察到的訊號：

- URL
- form 欄位型態
- 欄位的 `name / label / placeholder / selector`
- links / buttons 數量
- page type

所以這一刀是：

- `泛化的`
- `黑箱相容的`

### 6.4 自我質疑

做完這刀後，必須主動質疑以下幾點，而不是直接假設它一定更好：

1. 會不會把真的 workflow form 誤判成 pseudo-form？
2. 有些 app 的主流程本來就是「搜尋後再操作」，這條規則會不會太早降權？
3. `Adaptive Profile` 少看這些 pseudo-form 之後，是否反而過度偏向 breadth？
4. 這刀是改善 NodeBB，還是只是在把問題藏起來？

### 6.5 紀錄方法

後續每次驗證這刀時，都用同一個方法記錄：

1. `Coverage 對照`
   - line / branch 最終值
   - plateau 開始時間
2. `Pseudo-form 壓制效果`
   - `/user/vector/*`、`flags`、`notifications` 類頁面在 log 的出現次數
   - `No business-logic targets` 次數
3. `誤殺檢查`
   - 是否還能進真正的 settings / edit / admin form
   - 是否仍能出現 submit / post-submit success
4. `Adaptive Profile 檢查`
   - 是否仍長時間卡在 `depth-heavy`
   - profile 切換理由是否合理

### 6.6 這次自我檢查

本次修改後先做了兩層檢查：

1. 單元測試
   - 新增 pseudo-form 相關測試
   - 驗證 pseudo-form 不會被當成 depth-heavy
   - 驗證 pseudo-form 的 actionability score 低於真正 form
2. NodeBB 短跑 smoke
   - 修改後的早期短跑沒有立刻掉進 `/user/vector/settings`
   - 起始幾步仍能正常成長 coverage

這只能證明：

- 規則 `沒有立刻壞掉`
- 並且 `形式上是泛化且黑箱相容`

但還不能證明：

- 一小時長跑一定回到 `58%+`

那需要下一輪長跑驗證。

#### 收穫

- 我們確認 NodeBB 問題不是「真的有幾百頁」
- 而是「少數 URL 上發生狀態膨脹」

這是後面所有修正的基礎。

---

### 5.3 修掉 NodeBB 的 workflow replay loop

在 NodeBB 中，曾經很明顯的一個 bug 是：

- category/admin workflow timeout
- 被打回首頁
- 但舊的 submit context 還留著
- 下一步又把同一筆 payload replay 一次

#### 改動

- 加入 `workflow replay guard`
- timeout / dead-end escape 後，清掉 pending form submission
- 對該 workflow family 加短暫 cooldown

#### 影響

- 切掉了一類最明顯的 submit loop

---

### 5.4 泛化成 `Action Failure Memory`

後來發現這類問題不只 NodeBB 有，MERN 也會一直踩壞路。

因此把 NodeBB 特例往上抽象成：

- `Action Failure Memory`

#### 核心概念

- 對最近失敗過的 action / target / family 記憶
- 連續失敗後進 cooldown
- BFS / idle / shadow / rescue 共用同一套負回饋

#### 目的

- 讓 agent 不只記「哪裡沒去過」
- 還能記「哪裡去過，但最近很不值得再去」

---

### 5.5 修掉 state explosion：`state dedup hardening`

再往下挖，發現 NodeBB 很大一部分的混亂來自 state 判定太敏感。

#### 原本問題

- `ui_hash` 太依賴 `url + tag:text`
- badge、數字、時間、banner、count、token 這種全域變化
- 也會被當成新 state

#### 改動

- state hash 改成偏穩定的：
  - `normalized URL + interactive skeleton`
- 優先看互動元素集合，而不是整頁全文字
- 忽略 badge、長 token、query noise、時間等動態噪音

#### 驗證

在乾淨條件下：

- `results/20260505/nodebb/20260505_0156_nodebb_104m_58-34`

這輪一開始是：

- `KB=OFF`
- `SEED_URLS=OFF`

而且早期狀態明顯變乾淨：

- `step 16` 時 `pages=15 / raw_states=15`

這表示新的 dedup 確實壓住了早期 state explosion。

---

### 5.6 問題轉移：從 state explosion 變成高相似頁面橫跳

在 dedup 壓住之後，NodeBB 的主要瓶頸改變了。

以 `20260505_0156_nodebb_104m_58-34` 為例：

- 最後 `58.13% line / 33.66% branch`
- `pages=120`
- `raw_states=133`

這代表：

- state 指標已經健康很多
- 但 coverage 還是沒有回到 `67%`

原因變成：

- agent 會在高相似 route family 內橫跳
- 例如 `user/existing_user/*`、`recent*`、某些 `category/*`

也就是說，瓶頸從「觀測錯」變成「策略選路不夠挑」。

---

### 5.7 加入 `Similarity Route Throttling`

針對這個新瓶頸，後來加入了：

- `Similarity Route Throttling`

#### 核心概念

當同一 route family：

- 持續高相似
- coverage 已 stall
- 壓力累積到門檻

就對該 family 進行暫時 cooldown，而不是永久黑名單。

#### 為什麼不是永久封鎖

因為有些高相似頁面後面仍可能藏價值分支。

所以設計上採用：

- `temporary cooldown`
- `coverage 恢復後可解除`
- `可消融`

這樣保留黑箱泛用性，也降低誤傷。

---

### 5.8 再往前一步：`Adaptive Exploration Profile`

最後又進一步意識到，單靠一條 similarity 規則還不夠。

不同 AUT 的探索型態不同：

- 有些偏 `breadth-heavy`
- 有些偏 `depth-heavy`

因此加了一版滾動式的：

- `Adaptive Exploration Profile`

目前分為三種模式：

- `balanced`
- `breadth-heavy`
- `depth-heavy`

它只會調整少數參數：

1. similarity throttling 強度
2. BFS family queue budget
3. idle batch size
4. page stall threshold

這一版的目的不是一口氣解完所有問題，而是先讓 agent 能根據近期訊號做較合理的探索風格切換。

---

## 6. 目前的整體結論

### 已經明確改善的部分

1. coverage / launcher 的觀測已可靠很多
2. `pages` 與 `states` 已分清
3. NodeBB 的早期 state explosion 已大幅壓住
4. submit replay 這類明顯 loop 已被切掉
5. failure memory 與 similarity cooldown 已能泛化到多 AUT

### 目前尚未完全解決的部分

1. NodeBB 還沒有回到 `20260427_2024_nodebb_59m_67-33` 那種高點
2. 現在的主瓶頸是：
   - 高相似 family 之間橫跳
   - admin / user 子頁的價值排序還不夠準
3. adaptive profile 目前是第一版，還需要更多 run 驗證

---

## 7. 關鍵對照

| Run | 條件/現象 | 結果 | 解讀 |
|---|---|---:|---|
| `20260427_2024_nodebb_59m_67-33` | 黑名單/死路處理有效，早期路徑選擇佳 | `67.22 / 32.52` @ `42m53s` | 代表 aggressive pruning 並非完全錯誤 |
| `20260504_1849_nodebb_82m_58-33` | 後期策略疊加後過於激進，loop/route oscillation 增加 | `58.02 / 32.98` 最終 | 問題不在單點，而在策略整體互動 |
| `20260505_0156_nodebb_104m_58-34` | `KB=OFF`、dedup hardening 生效 | `58.13 / 33.66` 最終，`pages=120 / raw_states=133` | state explosion 已明顯改善，但選路仍待優化 |

---

## 8. 核心結論（一句話版）

NodeBB 從 `67%` 掉下來，不是因為黑名單概念本身錯，而是因為後續策略把「避開壞路」做得太激進，卻沒有同步做好 workflow、state dedup、failure memory 與相似 family 的協調；目前我們已經把問題從「觀測失真 + 狂裂 state」收斂到「高相似 family 選路仍不夠好」這一層。

---

## 9. 建議的下一步

1. 以 `KB=OFF` 為基準做 NodeBB A/B：
   - `Similarity Route Throttling` on/off
   - `Adaptive Exploration Profile` on/off
2. 比較：
   - `40~45 分鐘 coverage`
   - `pages/raw_states 比值`
   - `top repeated families`
3. 如果 profile 有效，再考慮把它擴到更多 AUT 的預設策略。

---

## 10. 2026-05-06 補充：跨 AUT 對照後的新結論

在只看 NodeBB 時，我們很容易把焦點放在：

- `高相似 family`
- `state explosion`
- `depth-heavy` 誤判

但把 `phpMyAdmin`、`Petclinic`、`Faveo` 一起對照後，問題輪廓其實更完整：

1. `phpMyAdmin` 暴露的是 `off-target documentation loop`
2. `Petclinic` 暴露的是 `duplicate-conflict replay`
3. `Faveo` 暴露的是 `large-form exploration ordering` 與 `DOM noise`
4. `NodeBB` 則暴露 `adaptive profile` 在 form-stall 場景下的誤判

這有一個很重要的意義：

- 最近幾輪表現不穩，並不是單純「NodeBB 特別難」
- 而是探索策略裡有幾種共通的失真源，會在不同 AUT 上以不同形式出現

### 10.1 已落地修正

根據這個跨 AUT 對照，已經先補了三個偏泛用的修正：

1. `Off-target documentation suppression`
   - 對 `doc/docs/documentation/manual/help/guide` 類頁面做辨識
   - 避免 idle / shadow / cold-storage 把它們反覆當成主目標

2. `Duplicate-conflict replay suppression`
   - 一旦歷史互動出現 `already exists`、`already in use`、`duplicate`、`taken`
   - 就不要再對同 form state 重播相同 payload 家族

3. `latest/latest_<aut> alias repair`
   - 修正 stale symlink，避免 launcher 指向舊 run

### 10.2 這些修正對 NodeBB 的意義

這些改動雖然不是 NodeBB 專屬，但會讓我們之後判讀 NodeBB 更乾淨：

- 先排除 results alias 指錯 run 的觀測誤差
- 先排除 payload replay 在別的 AUT 造成的假 stall 類比
- 先把明顯 off-target family 的處理抽象成更泛用的規則

也就是說，NodeBB 下一步就可以更聚焦在真正剩下的瓶頸：

- `同 form family 卡住時，adaptive profile 如何安全退出 depth-heavy`
- `大表單 / 設定頁該何時停止 exploration，改做 targeted submit`

### 10.3 更新後的下一步

現在最值得優先切的順序，我會排成：

1. `large-form submit-first`
   - 先解像 Faveo、NodeBB settings 這種「表單大、controls 多、但其實應先提交一次」的場景

2. `adaptive-profile escape hatch`
   - 同一 form state 重訪過高時，強制從 `depth-heavy` 回退

3. `noise-aware DOM filtering`
   - 進一步清掉 debugbar / dump / injected script 造成的感知噪音

---

## 11. 2026-05-07 補充：Family-Local Exploration Mode

### 11.1 為什麼要補這刀

在 `20260507_1631_nodebb` 這輪 1 小時 run 裡，agent 並不是完全進不去高價值區域。

- `admin/manage/*` 有進到約 `50` 次
- `click SUBMIT` 約 `33` 次
- `Post-submit success` 約 `8` 次

但 coverage 最後仍只停在：

- `56.31% line`
- `31.84% branch`

和 `20260427_2024_nodebb_59m_67-33` 在 `43 分鐘` 時的：

- `67.22% line`
- `32.52% branch`

相比，差距仍很大。

這代表真正的問題不再只是：

- 進不進得去某個區域

而是：

- `進入某個 family 後，要不要繼續深挖`
- `還是應該把它當成廣擴型 family，早點跳出來`

### 11.2 這刀的核心概念

新增 `Family-Local Exploration Mode`，讓 agent 對每個 route family 做本地判斷：

- `probe`
- `deep`
- `broad`

不是看整體 run 像不像 depth-heavy，而是看：

- 這個 family 最近有沒有 branch/line gain
- 有沒有可提交表單
- 有沒有 post-submit 產出
- 是否只是 pseudo-form / 搜尋篩選殼
- 是否已經長時間 stall / revisit

### 11.3 為什麼這算泛化

這刀沒有寫 NodeBB 特判，判斷只用黑箱可觀察到的訊號：

- URL family
- 當前 perception 裡的 form/buttons/links
- line/branch delta
- page stall
- state revisit
- recent similarity

因此它不是：

- `看到 /user/vector 就降權`
- `看到 /admin/manage 就深挖`

而是：

- `任何 AUT 的 family，如果最近像高價值 workflow family，就切 deep`
- `任何 AUT 的 family，如果最近像低收益 sibling/list family，就切 broad`

### 11.4 目前實作到哪

目前這版已經做了最小可驗證版本：

1. 對每個 family 累積黑箱統計
2. 依統計判成 `probe/deep/broad`
3. 把結果接到：
   - `BFS enqueue`
   - `BFS dequeue`
   - `idle element prioritization`
4. `deep` family 會暫時成為 focus family
5. `broad` family 在有其他候選時會先讓路，但不會永久封死

### 11.5 自我質疑

這刀我目前最擔心三件事：

1. `broad` 會不會太早誤殺？
   - 某些 family 前兩步看起來像列表，後面才有 workflow 入口

2. `deep` 會不會又把 agent 黏死？
   - 某些 family 短暫有 gain，但後面其實很快就進入低收益真表單迴圈

3. family 粒度會不會太粗？
   - 同一家族下可能同時有高價值頁與低價值 sibling

因此目前這版刻意採保守策略：

- `broad` 只做 defer，不做永久 skip
- `deep` 只有短暫 focus window
- 仍保留原本的 similarity / actionability / failure memory 保護

### 11.6 紀錄方法

後續每次 NodeBB 驗證，除了 line/branch 之外，固定多記這些欄位：

1. `family_local_mode`
2. `family_local_reason`
3. `family_local_family`
4. top repeated URLs / families
5. `admin/manage/*`、`click SUBMIT`、`Post-submit success`
6. `No business-logic targets`
7. `user/vector/edit`、`user/vector/settings`、`notifications` 這類被懷疑是 side-family 的命中數

### 11.7 初步自查

目前已完成：

- 單元測試補齊
- `py_compile` 通過
- 短 smoke run 驗證 `agent_status.json` 已會寫出：
  - `family_local_mode`
  - `family_local_reason`
  - `family_local_family`

但還沒有證明：

- 它能把 NodeBB 從 `56.31 / 31.84` 穩定推回 `58%+`
- 更還沒證明能接近舊 run 的 `43 分鐘 67.22%`

所以這刀目前的狀態應該記成：

- `泛化：是`
- `黑箱：是`
- `有 live 自查：是`
- `已證明長跑優於前版：尚未`

---

## 12. 2026-05-07 補充二：Family Value Score / Acquisition / Persistence

### 12.1 為什麼 Family-Local 還不夠

`Family-Local Exploration Mode` 解的是：

- 進入某個 family 後，該深挖還是廣擴

但在後續 NodeBB 長跑中，我們又看到另一個更前面的問題：

- agent 根本沒有夠早、夠穩地抓住高價值 family

代表性 run：

- `results/20260507/nodebb/20260507_1802_nodebb`

在這輪中，最後只到：

- `46.0% line`
- `28.4% branch`

而且有幾個很明確的訊號：

- `admin/manage/* = 0`
- `admin/settings/general = 0`
- `No business-logic targets = 37`
- `notifications = 464`

這說明當時的問題不是：

- 已經進了高價值 family 但判錯 deep/broad

而是：

- 還在大量時間花在低收益 family
- 沒有足夠的機制把 agent 導向、並留在高價值 family

### 12.2 這次新增的核心概念

這次補的是三個連動概念：

1. `Family Value Score`
   - 不再只把 family 分成 `probe/deep/broad`
   - 而是給每個 family 一個連續分數

2. `Acquisition Boost`
   - 如果某個 family 已被證明有價值，它的 sibling / child URL 會在 BFS 中提早被考慮

3. `Persistence Window`
   - 如果某個 family 的分數高到一定程度，就給它一段短暫 focus window
   - 在這段時間內，family-local 的判斷暫時優先於全域 adaptive profile

### 12.3 Family Value Score 的黑箱訊號

這個分數完全來自黑箱可觀察訊號。

正向訊號：

- `post-submit success`
- `business targets found`
- 穩定的 `line/branch gain`
- actionable form
- submit intent

反向訊號：

- `no business targets`
- repeated low-yield hits
- pseudo-form hits
- similarity/revisit/stall

也就是說，這次不是：

- `看到 /admin/manage 就直接加分`
- `看到 /user/* 就直接扣分`

而是：

- 任何 AUT 的 family，只要表現出「像 workflow corridor」的黑箱行為，就會升分
- 任何 AUT 的 family，只要長時間表現出「像低收益 sibling/list corridor」，就會降分

### 12.4 這次實作做了什麼

目前已實作的部分是第一版最小閉環：

1. 每個 family 累積：
   - visits
   - line/branch gain
   - yield hits
   - low-yield hits
   - pseudo hits
   - actionable-form hits
   - submit-intent hits
   - post-submit successes
   - business-target hits
   - no-business-target hits

2. 由這些黑箱統計計算 `Family Value Score`

3. `Family-Local Mode` 在判 `probe/deep/broad` 時，不再只看局部 stall，而是也看 score

4. `BFS enqueue / idle prioritization`
   - 高分 family 會被輕度 boost
   - 低分 family 會被輕度降權

5. `Persistence Window`
   - 當 family 分數夠高時，會建立 focus window
   - focus family 會暫時讓全域 adaptive profile 回到較中性的 `balanced`
   - 目的是避免剛抓到高價值 corridor 又立刻被全域 breadth/depth 切回去

### 12.5 為什麼這仍然算泛化

這次沒有做：

- NodeBB URL 特判
- admin family 硬編碼白名單
- coverage internals 專案特化
- 讀原始碼或後端路由表

因此這一刀仍然是：

- `泛化的`
- `黑箱相容的`

而且理論上不只會幫 NodeBB，也可能幫：

- Faveo 的真正 workflow family
- phpMyAdmin 的設定/提交走廊
- 任何有高相似低收益 family、同時又存在高價值管理/建立流程的 AUT

### 12.6 自我質疑

這刀做完後，我主動保留以下質疑：

1. `value score` 會不會過度獎勵短暫成功？
   - 某些 family 前幾步有 gain，後面其實會變低收益

2. `acquisition boost` 會不會把 family 粘太久？
   - 如果 sibling 很多，但其實只有少數頁有價值，boost 可能造成過度停留

3. `persistence window` 會不會和全域 adaptive profile 打架？
   - 雖然這次讓 local 暫時蓋過 global，但如果條件設太寬，可能又回到另一種黏住

4. family 粒度仍可能太粗
   - 同 family 下可能同時有高價值頁和低價值頁

因此目前仍採保守設計：

- score 只影響排序與 focus，不直接永久黑名單
- persistence window 有 step 限制
- family-local 仍可被後續低收益訊號拉回 broad

### 12.7 紀錄方法

後續驗證這一刀時，固定記錄：

1. `line / branch`
2. `family_local_mode / reason / family / score`
3. top repeated families
4. `post-submit success`
5. `business targets found`
6. `no business-logic targets`
7. 是否比前版更早進入高價值 corridor
8. 進入後是否能持續停留，而不是立刻被 `user/*`、`notifications*` 拉走

### 12.8 目前狀態

截至目前，這刀應該被標記成：

- `泛化：是`
- `黑箱：是`
- `有單元測試與 live smoke 自查：是`
- `已證明長跑優於前版：尚未`

換句話說，這一刀目前代表的是：

- `方向已經明確`
- `實作已經落地`
- `但仍需要下一輪正式 NodeBB 跑分驗證`

---

## 13. 2026-05-07 補充三：Periodic Family Audit

### 13.1 為什麼還要再加這刀

在 NodeBB 與 MERN 的後續實驗裡，出現了一個共同現象：

- agent 不是完全沒有 family 判斷
- 而是「在某些 family 裡重複探索太久之後」，缺少一個重新整理與重加權的時刻

也就是說，前面的 `Actionability / Family-Local / Family Value Score` 比較偏：

- `online local policy`

但仍然缺少：

- `periodic family audit`

### 13.2 這刀做什麼

這次新增的是：

- 當 `stall / revisit / low-yield` 累積到門檻時
- 暫停一下，用最近累積的 black-box family statistics 做一次整理

整理內容包括：

1. 冷卻明顯低收益 family
2. 從已觀察 family 裡找出目前最像突破口的 candidate
3. 把該 candidate 的代表 URL 放回 BFS 前面
4. 給它一段短暫的 focus window

### 13.3 Rule 怎麼算

這一刀仍然不使用原始碼資訊，只用 black-box 訊號：

- `line/branch gain`
- `post-submit success`
- `business targets found`
- `no business targets`
- `pseudo-form`
- `low-yield`
- `stall`
- `state revisit`

它不是每步都重算，而是：

- 每隔幾步
- 且在 `stall/revisit` 達門檻時才觸發

### 13.4 目前實作形式

目前是第一版保守實作：

1. `stall/revisit` 觸發 audit
2. 對低分 family 施加短期 cooldown
3. 計算 candidate family 的 breakout score
4. 選出目前最像突破口的 family
5. 將其代表 URL 插回 BFS tier1，並建立短 focus window

### 13.5 為什麼它仍是泛化與黑箱

這一刀沒有：

- 硬編碼 NodeBB 的 `/admin/manage`
- 硬編碼 MERN 的 `/dashboard`
- 依賴 coverage source code 或 routing table

所以它仍然是：

- `泛化的`
- `黑箱相容的`

### 13.6 自我質疑

我對這刀保留三個主要質疑：

1. audit 會不會太常觸發，導致 agent 過度保守？
2. family 粒度若太粗，代表 URL 可能把 agent 帶回混雜 family
3. breakout score 目前仍是 heuristic，可能把短暫高分 family 誤當突破口

因此現在這版刻意做成：

- `保守觸發`
- `短期 focus`
- `可消融`

### 13.7 目前狀態

這刀目前的標記應該是：

- `泛化：是`
- `黑箱：是`
- `單元測試：有`
- `NodeBB/MERN 長跑驗證：待跑`

## 14. Page/Workflow-Instance Commitment

### 14.1 為什麼要再往下切

後續實驗顯示，`family-level commitment` 還是太粗。

像：

- `/user/vector/*`
- `/dashboard/*`

這種 family 內同時混著：

- 低收益 list/filter/search shell
- 真正有 submit/save/create 的 workflow page

一旦 commit 整個 family，就很容易把 agent 綁在錯的 corridor。

### 14.2 新方向

這次改成：

- `commit` 單一 workflow page，而不是整個 family
- 維護一個小型 `unfinished workflow queue`
- 若某個具體頁面出現明顯 workflow 訊號，就允許它被短暫拉回一次
- 若該頁面變成 `no-target / low-yield / over-stalled`，就直接 release

### 14.3 使用哪些 black-box 訊號

仍然只用 runtime 可觀察資訊：

- `normalized URL`
- 是否有 `non-search fillable fields`
- 是否有 `submit/save/create` 意圖
- 最近的 `line/branch gain`
- 最近的 `business targets found`
- 最近的 `no business targets / low-yield / stall`

### 14.4 預期改善什麼

這刀要解的不是「找到更聰明的 family」，
而是：

- 不要因為某個 family 早期有一點收益，就整家族一直被高估
- 對具體 workflow page 做短承諾
- 失敗時只放棄這個 page instance，不連帶放棄整個 family

### 14.5 目前驗證方式

目前先用：

- `test_bfs_temac.py`
- `test_parallel_launcher.py`
- `test_llm_exploration_rescue.py`

確認：

- committed workflow page 會比一般 sibling URL 更優先
- unfinished workflow URL 可以被短暫重新拉回
- audit 的 locked/release 不再以整個 family 為對象

## 15. Lightweight State Abstraction / Near-Duplicate Filter

### 15.1 為什麼試這刀

前面多次實驗顯示，問題不一定只是 family ranking。

更底層的問題是：

- 很多 page 其實只是 `near-duplicate`
- crawler 卻把它們當成值得完整展開的新 frontier
- 結果 budget 被 `user/profile/dashboard/list/filter` 這類 sibling page 吃掉

### 15.2 這次的做法

先不導入訓練模型，而是做一版輕量實作：

1. 用 `DOMParser.abstraction_signature()` 產生 `URL-agnostic` 的 page abstraction signature
2. 以 `page_type + form_fingerprint + abstraction_signature` 建立 page cluster
3. 若某 cluster 已被觀察為：
   - 多個 distinct URLs
   - 最近沒有明顯 gain
   - 但 repeated stall / low-yield 持續累積
4. 則對這個 page 的 BFS scan 做 `representative sampling`

### 15.3 目前保守限制

這一刀目前只影響：

- 當前頁面往外擴 frontier 時，一次最多放進少量代表性 sibling links

它目前不直接改：

- coverage 計算
- state persistence
- family audit score

### 15.4 想解的問題

這刀想先減少：

- NodeBB 的 `/user/*` 近似頁擴張
- MERN 的 `/dashboard/*` sibling 掃描
- 其他 list/filter/search shell 對 BFS queue 的污染
