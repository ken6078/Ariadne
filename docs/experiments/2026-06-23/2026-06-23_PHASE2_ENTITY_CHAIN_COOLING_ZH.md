# 2026-06-23 第二階段：Entity-Chain Yield Cooling

## 目標

把 workflow 低收益抑制從「單一 page demotion」提升到「entity-chain cooling」。

這一階段主要處理的現象是：

- `Timeoff` 在同一個 user 上反覆切換
  - `/users/edit/:id`
  - `/users/edit/:id/schedule`
  - `/users/edit/:id/absences`
- agent 雖然偶爾會 demote 某一頁
- 但 sibling route 很快又會被當成新的 detail opportunity 拉回來

換句話說，之前的行為比較像：

- 這一頁低收益，先冷卻

但實際上我們需要的是：

- 這整條 entity-chain 已經低收益，先冷卻

## 為什麼原本不夠

原本系統其實已經有一些 same-entity 邏輯：

1. `same_entity_chain_summary`
2. `same_entity_repeat` 條件
3. sibling page demotion
4. BFS / workflow candidate 會查 `same_entity_block_reason`

但問題是這套邏輯還是太依賴 page-level demotion 與嚴格條件。

具體缺點：

### 1. 沒有真正的 chain state

之前沒有獨立的 `entity_chain_cooldown` 狀態。

所以 chain block 多半只能靠：

- 某個 sibling page 剛好還在 demotion window
- 或 chain summary 剛好滿足很嚴格的條件

只要其中一個條件稍微鬆掉，整條鏈就可能重新回流。

### 2. chain 冷卻啟動條件偏晚

之前 `same_entity_repeat` 很依賴：

- page_count
- visits
- 很低的 branch / line gain
- 還要有一定的 success signal

這導致一種常見情況：

- agent 已經明顯在同一 entity-chain 打轉
- 但因為中間曾拿到一點局部 gain
- 或 success 訊號不完全符合
- chain-level block 就不會真的啟動

### 3. log 不夠清楚

之前就算 sibling demotion 有發生，也比較難直接從 log 看出：

- 現在到底是某一頁被 demote
- 還是整條 entity-chain 進入冷卻

這會讓後續分析 Timeoff / Agilefant / 類似 AUT 時比較不透明。

## 這次的泛化改動

### 1. 新增獨立的 entity-chain cooldown state

在 `AgentContext` 新增：

- `_workflow_entity_chain_cooldowns`

用途：

- 以 same-entity key 為單位保存冷卻狀態
- 不再只靠 individual page demotion 推斷 chain 是否該擋

這代表 system 現在可以明確知道：

- `/users/edit/6` 這整條鏈正在低收益冷卻中

而不是只能知道：

- `/users/edit/6/absences` 這一頁剛好被 demote

### 2. 抽出泛化的 chain cooling 判斷

新增：

- `_workflow_same_entity_chain_should_cool(summary)`

這個函式不再只看單一超嚴條件，而是用較泛化的結構訊號判斷 chain 是否該冷卻，例如：

- page_count
- visits
- success / actionable / submit signal
- low_yield + no_target drag
- branch / line gain
- max stall

這樣可以更早辨識：

- 雖然中間曾經有局部 gain
- 但整條 sibling chain 的邊際收益已經顯著下降

### 3. chain cooldown 與 page demotion 分離

新增：

- `_workflow_entity_chain_entry(...)`
- `_workflow_entity_chain_is_active(...)`
- `_activate_workflow_entity_chain_cooldown(...)`

現在流程變成：

1. page-level demotion 照常存在
2. 如果 repeat-sensitive route 顯示已經進入同 entity 的低收益反覆探索
3. 就額外啟動 chain-level cooldown

所以 page demotion 跟 chain cooldown 是兩層不同 state：

- page demotion：局部
- entity-chain cooldown：整條 sibling chain

### 4. block reason 先查 chain cooldown

更新：

- `_workflow_same_entity_chain_block_reason(...)`

現在順序會先查：

1. chain cooldown 是否 active
2. 再查 page demotion
3. 最後才看 summary 是否足夠差，應該即時擋掉

這讓 BFS enqueue / dequeue、workflow opportunity candidate、BDD workflow candidate 只要沿用既有 block reason 呼叫，就自然吃到新的 chain state。

### 5. chain 啟動條件比以前更實用

在 `_maybe_demote_low_yield_workflow_page(...)` 中，這次不只在 `same_entity_repeat` 為真時才處理 chain。

現在只要：

- route 屬於 repeat-sensitive 類型
- same-entity page_count / visits 已成形
- 當前 page 已經顯示低收益或 stall

就會啟動 chain cooldown。

這是比較早、也比較泛化的抑制點。

## 這次修改的檔案

### 核心邏輯

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)

主要新增：

- `_workflow_entity_chain_cooldowns`
- `_workflow_same_entity_chain_should_cool(...)`
- `_workflow_entity_chain_entry(...)`
- `_workflow_entity_chain_is_active(...)`
- `_activate_workflow_entity_chain_cooldown(...)`

並更新：

- `_workflow_same_entity_chain_block_reason(...)`
- `_maybe_demote_low_yield_workflow_page(...)`

### 測試

- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)

新增 / 強化驗證：

1. same-entity sibling demotion 會同步建立 chain cooldown
2. explicit chain cooldown 會被 block reason 優先讀到
3. BFS enqueue 仍會正確跳過 cooled same-entity route

## 驗證結果

本輪先做的是程式級驗證，尚未重新跑完整 AUT。

已通過：

1. `py_compile`
2. `test_bfs_temac.py`
   - `test_same_entity_repeat_chain_demotes_sibling_edit_pages`
   - `test_same_entity_chain_block_reason_uses_explicit_chain_cooldown`
   - `test_bfs_enqueue_skips_same_entity_chain_after_demoted_sibling`

結果：

- `3 passed`

## 這次改動的泛化價值

這個設計不是只為 `Timeoff` 存在。

它理論上會幫助任何有以下型態的 AUT：

1. 以 entity 為核心的 edit/detail siblings
2. 在同一 business object 上切換多個 tab / subpage / modal
3. 某些子頁短暫有 gain，但整條鏈長期邊際收益很低

可能受益的例子：

- `Timeoff`
- `Agilefant`
- `Gadael`
- 其他 CRUD-heavy AUT

## 下一步

下一個最合理的驗證順序是：

1. 先重新短跑 `Timeoff`
   - 看 `/users/edit/:id` family 是否更早被壓下來
2. 如果有效，再看其他 AUT 是否有類似 sibling chain 被同步改善
3. 接著再做第三階段：
   - blocked frontier activation

目前狀態可以描述成：

- 第一階段 `Auth Evidence Scorer`：已落地第一版
- 第二階段 `Entity-Chain Cooling`：已落地第一版
- 第三階段 `Blocked Frontier Activation`：下一步
