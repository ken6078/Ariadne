# 2026-07-01 Gadael Role Switch Guard 與 Blocked Frontier 壓縮

日期：2026-07-01  
目的：先做保守泛化修補，降低 Gadael 因角色切換與跨角色待辦造成的記憶體膨脹，同時避免無收益的重複切角色。

---

## 背景

近期 Gadael 的現象不是單純「不會探索」，而是：

1. 很快衝到 36% 到 42% 左右。
2. 之後進入平台。
3. 高價值跨角色 target 常被記成 `blocked_by_role`。
4. 若 role-cycle 反覆切換但沒有 coverage gain，會把 pending context、history 與 queue 一起放大。

因此這次修補先不增加新的大型規劃流程，也不做新的 LLM 主導控制，而是直接加在控制層：

- 避免無收益 role switch 連續重播
- 將 `role_blocked_frontier` 從偏歷史記錄改成偏控制訊號

---

## 本次修改

### 1. Role switch outcome guard

新增一個短窗口 outcome guard：

- 角色切換發生時，記錄：
  - `start_step`
  - `start_line_pct`
  - `start_branch_pct`
  - `start_completed_todos`
- 經過最小觀察窗口後，判定該次 switch 是：
  - `success`
  - `no_gain`

判定條件目前採保守版：

- line gain >= `0.15`
- 或 branch gain >= `0.10`
- 或 completed todo 數增加

若是 `no_gain`：

- 對該 scope 建立 cooldown
- 後續 `role_blocked_frontier` 或 `role_value` 想再切去同 scope 時，會先被 guard 壓住

這樣的目的是避免：

- 同一個 scope 在短時間內反覆切
- 切了沒有新成果卻繼續累積 pending state

### 2. `role_blocked_frontier` 壓縮

`role_blocked_frontier` 現在做兩件壓縮：

1. 每個 scope 只保留 compact URL 集
   - 以 actionability score 做簡單排序
   - 只保留少量代表性 URL

2. history 不再無條件 append
   - 若新 summary 與上一筆 materially 相同
   - 直接覆蓋最後一筆，而不是再新增一筆

這讓它更像：

- 「目前要不要切角色」的控制訊號

而不是：

- 「把所有 blocked 情境都長期保存下來」的歷史資料

### 3. Memory trim 納入新結構

新的：

- `_role_blocked_frontier_targets`
- `_role_switch_guard_scopes`
- `_role_switch_guard_history`

都納入既有 trim / memory pressure 節流。

也就是說，這次不是只新增狀態，而是同步把 retention 邊界補上。

---

## 為什麼這樣做

這次的判斷是：

- **主要問題是策略失焦**
- **記憶體膨脹是策略失焦後的放大結果**

所以這次不採用「少切角色」這種粗暴解法。  
因為那樣通常只會讓 agent 在錯角色底下逛更久，最後一樣生成更多低收益 state。

這次採的是：

- 切角色可以繼續做
- 但切了之後要被 outcome 約束
- 若沒有收益，就暫時壓住同 scope 的再切換

---

## 對 LLM 的立場

這次修改刻意**不要求 LLM 來掌握角色切換**。

目前較穩定的分工仍是：

- rule-based / memory-based control：
  - 角色切換
  - blocked frontier 壓縮
  - cooldown / guard
  - revisit window

- LLM：
  - 提供 attention
  - 提醒哪些未互動連結、未完成 workflow、或 mutation 後應回訪的頁面值得看

原因是角色切換屬於高頻、硬約束、需要 bounded 行為的控制問題，  
現階段放在 rule-based 層比交給 LLM 直接主導穩定得多。

---

## 影響預期

預期效果不是立刻把 Gadael 推到目標，而是先改善兩件事：

1. 降低無收益 role switch 的連續重播
2. 降低 blocked frontier / role history 的保留膨脹

若這兩件事成立，下一步才比較適合繼續加：

- mutation-aware semantic revisit
- role-blocked todo activation urgency

---

## 本次驗證

本次未做大型 live 驗證，只做 focused unit checks：

- `test_gadael_role_workflow_targets.py -k 'role_blocked or role_value or role_cycle'`
- `py_compile`

結果：

- 12 tests passed

這表示：

- role-blocked frontier 壓縮邏輯存在
- no-gain role switch cooldown 會生效
- 既有 Gadael role-cycle 單元行為沒有被打斷

---

## 建議觀測點

你下一輪自己跑單 AUT 時，建議優先看：

1. `role_switch_value_history.json`
   - 是否出現 `recent_switch_no_gain_cooldown:*`

2. `role_blocked_frontier_history.json`
   - 是否仍然快速長到大量近似 summary

3. memory / RSS log
   - 平台期是否比之前更晚進入高壓

4. coverage history
   - 是否減少「切角色後無成長又反覆切」的平段

