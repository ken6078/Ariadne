# 2026-06-29 Generalized Prerequisite Retry Promotion Validation

日期: 2026-06-29

## 目的

針對「低 coverage AUT 常在 prerequisite 完成後，沒有把先前被卡住的高價值 workflow 重新喚醒」這個問題，新增一條泛用策略:

- 記錄被 prerequisite 阻塞的 follow-up route
- 當後續觀察到 prerequisite 已滿足時，重新 promotion 這些 blocked follow-up
- 不綁定 AUT 名稱，只依賴 shared workflow/prerequisite evidence

本次要求維持同一個 SOP:

- 一次只跑一個 AUT
- `role-value`
- `rule-min=5`
- `planning-min=5`
- `deep-min=0`
- `max-steps=1200`
- `launch-mode=sequential`

## 實作內容

本輪新增的 shared logic:

1. `blocked follow-up ledger`
   - 新增 `_workflow_prerequisite_blocked_followups`
   - 當 `workflow_prerequisite` 或 `crud_expiry_inference` 發生時，記錄被卡住的原始 follow-up route

2. `prerequisite satisfaction evidence`
   - satisfaction 不只看 active created object context
   - 也看:
     - `create_confirmed` CRUD entries
     - 已完成的 `workflow_prerequisite` TODO

3. `retry promotion`
   - 新增 `_workflow_prerequisite_retry_promotion(...)`
   - prerequisite evidence 出現後，將 blocked follow-up route 重新放回 `tier1`
   - promotion 前會清掉 generic low-yield / similarity / actionability 壓制

4. `artifact persistence`
   - 新增 `workflow_prerequisite_blocked_followups.json`
   - 方便 live run 檢查是否真的有 blocked follow-up 被 promotion

## 單元測試

驗證通過:

- `test_workflow_prerequisite_failure_queues_create_like_route`
- `test_workflow_prerequisite_retry_reopens_low_yield_target`
- `test_workflow_prerequisite_satisfied_retry_promotes_blocked_followup`
- 以及相關 regression 子集:
  - completion retry
  - productive non-form workflow

指令:

```bash
PYTHONPATH=/home/maple/AgentOccam pytest -q aiguide_standalone/tests/test_bfs_temac.py -k "workflow_prerequisite or completion_retry or productive_non_form_page"
```

結果:

- `8 passed, 241 deselected`

## Live Validation

### 1. Parabank r1: ledger 有記錄，但沒有 promotion

artifact:

- `results/20260629/parabank/20260629_1443_parabank_role-value`

final:

- line: `19.38%`
- branch: `58.85%`

觀察:

- `agent_status.json` 顯示:
  - `prerequisite_blocked_followups = 3`
  - `prerequisite_retry_last = {}`
- 代表 blocked follow-up ledger 已在 live run 中工作
- 但當時 satisfaction evidence 還不足以觸發 retry promotion

### 2. Parabank r2: live promotion 成立

artifact:

- `results/20260629/parabank/20260629_1456_parabank_role-value_10m_20.3-59.3`

final:

- line: `20.29%`
- branch: `59.34%`

關鍵 live evidence:

- `workflow_prerequisite_blocked_followups.json`
- promoted entries:
  - `/parabank/requestloan.htm`
  - `/parabank/billpay.htm`
  - `/parabank/findtrans.htm`
  - `/parabank/updateprofile.htm`
- matched resource 均為:
  - `account`

promotion step:

- `requestloan`, `billpay`: step `161`
- `findtrans`, `updateprofile`: step `167`

解讀:

- 這代表新策略已不只是「記住 blocked prerequisite」
- 而是已經在 live run 中完成:
  - prerequisite satisfied
  - blocked follow-up re-promotion

coverage 影響:

- 相較 r1:
  - line `19.38 -> 20.29`
  - branch `58.85 -> 59.34`

但仍需保守解讀:

- 尚未超過先前 Parabank 較佳 smoke `21.27%`
- 更沒有接近 benchmark 目標 `33.00%`

因此目前最誠實的結論是:

> generalized prerequisite retry promotion 已有 Parabank live trigger evidence，且有小幅 coverage 正增益，但還不足以解決 Parabank 主缺口。

### 3. Agilefant: 沒有吃到 prerequisite path，但沒有造成退化

artifact:

- `results/20260629/agilefant/20260629_1507_agilefant_role-value_10m_30.5-62.9`

final:

- line: `30.50%`
- branch: `62.92%`

狀態:

- `prerequisite_blocked_followups = 0`
- `prerequisite_retry_last = {}`
- `prerequisite_last = {}`

解讀:

- Agilefant 這輪沒有進入 prerequisite-retry 的問題型態
- 所以這個泛用策略沒有在此 AUT 觸發
- 但也沒有把 coverage 打壞
- 最終結果回到先前同等級:
  - `30.50%`

因此目前可說:

> 該策略對 Agilefant 至少是 neutral，沒有觀察到回歸；但 Agilefant 的主瓶頸仍不是 prerequisite retry，而是 productive target activation urgency。

## 本輪總結

### 已成立

1. 單元層級成立
2. Parabank live blocked-followup ledger 成立
3. Parabank live retry promotion 成立
4. Agilefant 未觸發時沒有明顯退化

### 尚未成立

1. 沒有證據顯示這個策略能單獨把 Parabank 拉近 `33%`
2. 沒有證據顯示它能改善 Agilefant 主缺口
3. 不能把這條策略誇大成「已解決最後兩個 AUT」

## 研究判讀

這一刀屬於泛用策略，因為它抽象的是:

- blocked workflow follow-up memory
- prerequisite satisfaction evidence
- post-prerequisite retry promotion

而不是:

- Parabank 專屬的 `requestloan -> openaccount` hardcode

但從目前 evidence 看，它比較像:

- **必要但不充分的 shared recovery primitive**

也就是說，它可以修補一類共通失效模式，但不會單獨補平所有 coverage gap。

## 下一步建議

優先順序:

1. **Parabank**
   - 補 `prerequisite-aware retry ledger`
   - 讓 promoted follow-up 不是只被 requeue，而是帶著 prerequisite completion context 被短窗追打

2. **Agilefant**
   - 回到 `productive target activation urgency`
   - 這仍然是 Agilefant 與目標 `38.67%` 的主缺口

3. **Cross-AUT**
   - 將 promoted blocked follow-up 加上短期 local urgency / anti-cooldown
   - 避免雖然被 re-promote，卻很快又被 family noise 稀釋

---

## 後續加刀: promoted follow-up urgency / anti-cooldown

在上面結果之後，又補了一條更小但更直接的 shared policy:

- 對剛被 `prerequisite_retry_promotion` 喚醒的 route
- 給一個短窗 `urgency`:
  - frontier score bonus
  - 暫時忽略 generic `no_gain` / `low_yield` 類 page blacklist
- 但仍保留 auth / permission / security 類 unsafe suppression

### 追加單元測試

在 `test_workflow_prerequisite_satisfied_retry_promotes_blocked_followup` 中補驗證:

1. promotion 後會寫入 `urgency_until_step`
2. urgency window 內 frontier score 會高於無 urgency 情況
3. urgency window 內 generic blacklist 會被 bypass
4. urgency window 結束後，blacklist 重新生效

結果:

- `8 passed, 241 deselected`

### 追加 live smoke: Parabank

artifact:

- `results/20260629/parabank/20260629_2001_parabank_role-value`

final:

- line: `19.38%`
- branch: `58.85%`

trigger 狀態:

- `workflow_prerequisite_blocked_followups.json` 存在
- blocked follow-ups:
  - `/parabank/transfer.htm`
  - `/parabank/requestloan.htm`
  - `/parabank/updateprofile.htm`
- 但本次全部停在:
  - `status = waiting_for_prerequisite`
  - `promotion_attempts = 0`

因此這輪的正確解讀不是:

- 「urgency 沒效果」

而是:

- **這次 live run 沒有走到 prerequisite satisfied -> promotion 這個階段，所以 urgency 沒有機會被實際驗證。**

### 與上一輪對照

| run | promotion 有無 live 觸發 | final line | final branch |
| --- | --- | ---: | ---: |
| `20260629_1456_parabank_role-value_10m_20.3-59.3` | 有 | `20.29` | `59.34` |
| `20260629_2001_parabank_role-value` | 無 | `19.38` | `58.85` |

### 更新後判讀

這表示:

1. urgency / anti-cooldown 這刀在 shared logic 層級已完成。
2. 但目前還不能宣稱它已改善 live coverage。
3. 真正卡住的更前一層是:
   - prerequisite satisfaction evidence 是否穩定出現
   - promotion 是否穩定重現

換句話說，現在的 dependency 是:

1. 先讓 promotion 穩定發生
2. urgency 才有機會證明自己是否能把 re-promoted follow-up 追得更完整

---

## 再下一刀: persistent prerequisite satisfaction memory

### 動機

前一輪 artifact 顯示一個很像根因的問題:

- 某些 run 明明完成了 `workflow_prerequisite` TODO
- 也確實到過 `/parabank/openaccount.htm`
- 但後續如果 active object context 已過期、`create_confirmed` evidence 不夠強，
  promotion 仍可能不會發生

因此又補了一條更底層的 shared memory:

- `workflow_prerequisite_satisfied_memory.json`

它會把已成立的 prerequisite satisfaction 明確記住，而不是只靠短期上下文。

### 實作

新增 shared behavior:

1. `route resource inference` 改成支援 compact route
   - 例如 `openaccount`, `requestloan`

2. `completed prerequisite todo -> satisfied memory`
   - `verification = prerequisite_route_reached`
   - 或 `reason = workflow_prerequisite`
   - 一旦完成，就把對應 resource 寫入 satisfied memory

3. `create_confirmed -> satisfied memory`
   - CRUD create-confirmed 也會把推得出的 prerequisite resources 寫入 memory

4. `satisfied_resources()` 先讀 persistent memory
   - 即使 object context 過期，agent 仍可回想 prerequisite 已滿足

### 追加單元測試

新增驗證:

- `test_completed_prerequisite_todo_persists_satisfaction_and_enables_retry`

確認:

1. completed prerequisite evidence 會被寫入 memory
2. 即使沒有 active object context，也能靠該 memory promotion blocked follow-up

結果:

- `8 passed, 242 deselected`

### Live smoke: Parabank

artifact:

- `results/20260629/parabank/20260629_2016_parabank_role-value`

final:

- line: `19.55%`
- branch: `58.95%`

live evidence:

- `workflow_prerequisite_satisfied_memory.json` 存在
- memory 內容:
  - `account`
  - `customer`
- 最早記錄 step:
  - `41`
- `workflow_prerequisite_blocked_followups.json` 中已有 promotion:
  - `/parabank/transfer.htm` at step `33`
  - `/parabank/requestloan.htm` at step `67`

`agent_status.json`:

- `prerequisite_satisfied_memory = 2`
- `prerequisite_retry_last.event = promoted_blocked_followups`

### 解讀

這次和前一輪相比，最大的改變不是 coverage，而是 **trigger reliability**:

- prerequisite satisfied evidence 不再只是瞬時訊號
- live run 中 promotion 更早、更穩定地出現

但 coverage 面仍要保守:

| run | 主要特徵 | final line | final branch |
| --- | --- | ---: | ---: |
| `20260629_1456_parabank_role-value_10m_20.3-59.3` | 有 promotion | `20.29` | `59.34` |
| `20260629_2001_parabank_role-value` | 無 promotion | `19.38` | `58.85` |
| `20260629_2016_parabank_role-value` | 有 persistent satisfaction memory，promotion 更早 | `19.55` | `58.95` |

所以目前最準確的說法是:

> persistent prerequisite satisfaction memory 已改善 Parabank 上 prerequisite retry 的 live trigger stability，但 coverage 仍未同步突破，表示後段 follow-up 追打與 prerequisite-aware local urgency 仍有缺口。

---

## 再下一刀: prerequisite-aware local follow-up window

### 動機

前一輪雖然已證明:

- prerequisite satisfaction memory 會建立
- blocked follow-up 會 promotion

但 coverage 仍卡住，表示問題已經往後移到:

- promoted route 回來之後，沒有被當成一小段 workflow 持續追打

因此這輪補的是:

- `prerequisite-aware local follow-up window`
- `widget package`

也就是:

1. promotion 不只 requeue URL
2. promotion 後建立短窗 follow-up window
3. 真正走到 promoted route 時，從當前頁面抽出 1~3 個高價值 widget 當 package
4. 以 `prerequisite_followup_window` 的 reason 進行後續 continuation

### 實作

新增 shared behavior:

1. `workflow_prerequisite_followup_windows.json`
   - 記錄 promoted route 的短窗狀態

2. `local widget package activation`
   - 當 current route 命中 follow-up window
   - 從 structured observer 抽 submit / action-like widget
   - 建立 `workflow_widget_todos`

3. `follow-up chain`
   - 若 package 成功建立
   - 啟動 `phase = prerequisite_followup_window` 的短 chain

4. `frontier bonus`
   - active follow-up window 期間
   - 同 route / 同 family 有額外 frontier 分數

### 追加單元測試

新增驗證:

- promotion 後會建立 follow-up window
- 命中 promoted route 時會自動產生 `prerequisite_followup_window` widget todo
- 並啟動對應短 chain

結果:

- `8 passed, 243 deselected`

### Live smoke: Parabank

artifact:

- `results/20260629/parabank/20260629_2036_parabank_role-value`

final:

- line: `20.93%`
- branch: `59.54%`

這是目前這條泛用路線中，最佳的一次 Parabank smoke:

| run | 特徵 | final line | final branch |
| --- | --- | ---: | ---: |
| `20260629_1456_parabank_role-value_10m_20.3-59.3` | promotion | `20.29` | `59.34` |
| `20260629_2016_parabank_role-value` | persistent satisfaction memory | `19.55` | `58.95` |
| `20260629_2036_parabank_role-value` | memory + follow-up window + widget package | `20.93` | `59.54` |

### 關鍵 live evidence

1. `workflow_prerequisite_satisfied_memory.json`
   - resources:
     - `account`
     - `customer`

2. `workflow_prerequisite_followup_windows.json`
   - `/parabank/transfer.htm`
     - `promotion_step = 33`
     - `widget_package_created = 4`
   - `/parabank/requestloan.htm`
     - `promotion_step = 183`
     - `widget_package_created = 0`

3. `workflow_widget_todos.json`
   - `reason = prerequisite_followup_window`
   - 共 `8` 筆
   - status 分佈:
     - `completed = 2`
     - `expired = 3`
     - `needs_source_url = 3`

### 解讀

這是目前第一個可以比較有把握說的結果:

> 在 Parabank 上，泛用版 prerequisite-aware local follow-up window 已不只改善 trigger，還帶來 coverage 正增益。

但仍要保守:

1. 雖然 `20.93` 已超過前幾輪 `20.29 / 19.55 / 19.38`
2. 仍未超過較早的 `21.27`
3. 也距離 benchmark `33.00` 很遠

### 下一個仍然明顯的缺口

從 artifact 可看出:

- `transfer` 的 follow-up window 很成功
- `requestloan` 雖然被 promotion，但 `widget_package_created = 0`

這表示下一個最值得補的方向是:

- **follow-up package precision**

也就是:

1. 對不同 promoted route，更精準抓該頁的真正核心 widget
2. 降低 `needs_source_url` / `expired` 的 package 浪費
3. 讓 `requestloan` 這類高價值頁也能穩定長出可追打 package

---

## 後續連續迭代：follow-up package precision / submit-first / no-reexpand

在 `20260629_2036_parabank_role-value` 之後，又做了三輪單 AUT Parabank 驗證，目的都是收斂 promoted route 的 local follow-up package。

### Iteration A: precision filter（只靠 form-local / submit-like 過濾）

artifact:

- `results/20260629/parabank/20260629_2057_parabank_role-value_10m_20.9-59.5`

final:

- line: `20.93%`
- branch: `59.54%`

表面上 coverage 與 `20260629_2036` 持平，但 live evidence 顯示核心問題其實沒有被解掉：

1. `workflow_prerequisite_followup_windows.json`
   - `/parabank/transfer.htm`
     - `widget_package_created = 4`
   - `/parabank/requestloan.htm`
     - `widget_package_created = 4`
2. `workflow_widget_todos.json`
   - `reason = prerequisite_followup_window`
   - 仍然是 `8` 筆
   - 仍然混有:
     - `Open New Account`
     - `Transfer Funds`
     - `Bill Pay`

解讀:

> 這輪不能說 precision filter 已在 live run 中生效；coverage 持平，但 follow-up package 仍被 sidebar links 污染。

### Iteration B: submit-first（沒有先處理 repeated expansion）

artifact:

- `results/20260629/parabank/20260629_2113_parabank_role-value_10m_20.3-59.3`

final（以 `coverage.json` summary 為準）:

- line: `20.31%`
- branch: `59.34%`

這輪結果比前一輪差，且 artifact 仍顯示：

1. promoted route 的 follow-up package 依然會長成 `4` 個 widget
2. submit widget 雖然存在，但下一步仍會把 sidebar links 補進來

進一步比對 `structured_observer_history.jsonl` 後，找到真正原因：

1. 在 `transfer/requestloan` 的第一個命中 step，snapshot 其實有:
   - form fields
   - submit control
2. 但在下一個 step，同一 route 只剩 sidebar links
3. follow-up window 會在第一步先建立 submit package，接著在第二步又被**重複擴包**

也就是說，問題不是單純「抓不到 submit」，而是：

> window 已經建立 package 後，後續同 route revisit 仍繼續往內塞新 widget，造成 nav 污染回流。

### Iteration C: no-reexpand guard（真正修掉 repeated package expansion）

本輪修正：

1. follow-up window 一旦 `status` 已不是:
   - `awaiting_route_visit`
   - `visited_without_package`
2. 就不允許再次執行 `_activate_workflow_prerequisite_followup_window(...)`
3. 也就是 package 建立後，不再因後續同 route revisit 把 sidebar links 補進來

另外補了 focused regression test：

- 先在 promoted route 建立 submit package
- 下一步 snapshot 只剩 action links
- 驗證 window 不會 re-expand

測試結果：

- `4 passed, 250 deselected`

artifact:

- `results/20260629/parabank/20260629_2142_parabank_role-value`

final:

- line: `20.76%`
- branch: `59.44%`

### 關鍵 live evidence

1. `workflow_prerequisite_followup_windows.json`
   - 只有 `/parabank/transfer.htm`
   - `widget_package_created = 1`

2. `workflow_widget_todos.json`
   - `reason = prerequisite_followup_window`
   - 只有 `1` 筆
   - selector:
     - `div > div:nth-of-type(1) > form > div:nth-of-type(2) > input`
   - 不再混入:
     - `Open New Account`
     - `Transfer Funds`
     - `Bill Pay`

### 綜合判讀

這三輪的結論要分開看：

| run | 目的 | final line | final branch | live package 是否變乾淨 | 結論 |
| --- | --- | ---: | ---: | --- | --- |
| `20260629_2057` | precision filter | `20.93` | `59.54` | 否 | coverage 持平，但真正問題未解 |
| `20260629_2113` | submit-first only | `20.31` | `59.34` | 否 | 方向不夠，且被 repeated expansion 抵消 |
| `20260629_2142` | no-reexpand guard | `20.76` | `59.44` | 是 | live package 污染被實際修掉 |

因此目前最誠實的研究結論是：

1. **follow-up window repeated expansion** 的確是一個真實、泛用且已被 live artifact 證明的問題。
2. **no-reexpand guard** 已成功把 promoted route 的 local follow-up package 從 `4` 個 noisy widgets 收斂到 `1` 個 submit widget。
3. 但這個修正目前帶來的是**package quality 改善**，還不能說已經把 Parabank coverage 推過既有最佳 `20.93 / 59.54`。

### 目前下一個最可能的缺口

在 package 已變乾淨後，剩下最明顯的問題變成：

1. submit widget 本身常以 `no_strong_widget_followup_gain` 結束
2. 也就是 agent 已經比較準地回到高價值局部頁面
3. 但 submit 後的：
   - fill quality
   - same-route success detection
   - object evidence capture
   仍然不足

所以 Parabank 這條泛用路線的下一刀，較合理應轉向：

- **submit outcome quality / same-route success evidence**

而不是再繼續擴充 follow-up package 候選來源。

### Iteration D: prerequisite follow-up form rearm

在 no-reexpand 之後，又往下挖到一個更接近根因的問題：

1. 被 prerequisite promotion 拉回來的頁面，常常在更早的探索階段已經填過一次
2. 因此 `_filled_states` 會把相同 `URL + form fingerprint` 的 generic form completion 直接擋掉
3. agent 於是更容易退化成：
   - 直接點 submit widget
   - 或停留在 widget-level follow-up
   - 而不是重新走完整 form fill

本輪修正：

1. 若 active chain 的 `source_kind = prerequisite_followup_window`
2. 且該頁 form dedup key 已在 `_filled_states`
3. 則允許該 chain **rearm 一次 form completion**
4. 重新走 generic form flow，而不是直接視為「這張表單已經處理過」

另外補了 focused regression test：

- promoted follow-up chain 在 prior fill 後，仍可重開一次 form completion

測試結果：

- `4 passed, 251 deselected`

artifact:

- `results/20260629/parabank/20260629_2208_parabank_role-value_10m_22.2-60.8`

final:

- line: `22.23%`
- branch: `60.83%`

這是目前此泛用路線在 Parabank 上的**最佳 live 結果**。

### 關鍵 live evidence

1. `workflow_chain_history.json`
   - 出現:
     - `id = prereq-chain-69-12`
     - `source_kind = prerequisite_followup_window`
     - `phase = modal_form_completion`
     - `form_refill_rearmed = true`
     - `form_refill_rearmed_step = 69`

這代表：

> prerequisite follow-up chain 的 form rearm 不只存在於 unit test，而是真的在 live run 觸發。

2. `coverage_history.json`
   - 後段關鍵增長:
     - step `257`: `20.71 / 59.74`
     - step `257`: `21.98 / 60.34`
     - step `260`: `22.23 / 60.83`

3. `workflow_widget_todos.json`
   - `reason = prerequisite_followup_window`
   - `findtrans` follow-up 中：
     - `#findById` → `completed`
     - `#findByDate` → `completed`
   - `requestloan` submit todo 仍為：
     - `expired`
     - `expire_reason = no_strong_widget_followup_gain`

### 解讀

這輪與前面幾輪最大的差異是：

1. 不只是 package quality 變動
2. 而是 prerequisite promotion 後，真正打通了「同頁表單可再嘗試一次」這條 workflow path
3. 並且在 live artifact 中看到了直接的 `form_refill_rearmed` 證據

因此，這輪可以比前面更有把握地說：

> prerequisite follow-up form rearm 是一個有效的泛用策略，且在 Parabank 上已帶來新的最佳 live coverage。

但仍需保守：

1. 後段 `22.23 / 60.83` 的最終跳升，未必全部都來自單一 rearm 事件
2. 只能說：
   - patch 與 live trigger 有直接證據
   - 最終 coverage 改善與這條策略相容，且高度相關
3. 目前仍距 benchmark `33.00` 很遠

### 目前新的主要缺口

在 form rearm 之後，最明顯留下的缺口是：

1. `requestloan` submit todo 仍然會以 `no_strong_widget_followup_gain` 結束
2. `transfer` family 仍可能混入部分 action-link follow-up
3. 同頁 submit 後的成功判定與 object evidence 收集，仍不夠強

所以 Parabank 下一刀，較合理改成：

- **same-route submit success evidence / object confirmation**

也就是讓 agent 在 submit 後，即使沒有立刻跳 URL，也更穩定辨識：

- object 已建立
- list/detail 已更新
- 條件分支已被打開
