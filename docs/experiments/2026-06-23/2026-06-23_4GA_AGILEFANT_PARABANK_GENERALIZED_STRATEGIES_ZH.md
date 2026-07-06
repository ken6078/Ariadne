# 2026-06-23 4gaboards / Agilefant / Parabank 泛化策略整理

## 目的

整理 `4gaboards`、`Agilefant`、`Parabank` 目前較明顯的後段探索問題，抽成可共用的策略模組，而不是各 AUT 各修一份特例。

這三個 AUT 表面上問題不同，但實際上可以落在三類泛化策略：

1. `UI Shell Awareness`
2. `Mutable Object Budgeting`
3. `Workflow Prerequisite Reasoning`

這份文件先整理設計，再標記這一輪已經開始落地的部分。

## 1. 4gaboards：UI Shell Awareness

### 典型症狀

- 登入後畫面看起來像進了 dashboard，但其實可能是 public shell
- modal / drawer / settings shell 很多
- 有很多可點元素，但真正能帶來 coverage 的 workflow 很少
- 空白 render、假 hydrate、授權不足 widget 很容易被當成正常探索

### 核心問題

目前系統比較晚才意識到這是空 shell：

- 要等到 blank render suspect 累積很多次
- 或最後直接提早終止

但在那之前，workflow opportunity / BDD workflow 候選仍然可能繼續把 shell opener 視為「有潛力的 create / detail 動作」。

### 泛化策略

不是單純加更多 modal 特判，而是做：

1. `shell-to-workflow conversion awareness`
2. `blank-shell family pressure`
3. `auth/noise aware shell suppression`

### 這一輪已落地

這一輪先做了第一版：

- 把 `BlankRender` 的家族訊號聚合成 family-level state
- 讓 shell-like workflow candidate 在 family 已有 blank-shell 壓力時提早被擋掉

具體實作：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py)
  - `_blank_render_family_signals`
  - `_blank_render_shell_block_reason(...)`
  - `_record_blank_render_suspect(...)` 現在會聚合 family signal

- [exploration.py](/home/maple/AgentOccam/aiguide_standalone/strategies/exploration.py)
  - `_workflow_opportunity_candidates(...)`
  - `_bdd_workflow_candidates(...)`
  - 都會在 shell-like candidate 產生時查 `blank_render` family 壓力

### 目前效果

這一版的目的不是完全解決 `4gaboards`，而是讓系統更早知道：

- 這個 family 現在比較像空 shell
- 不值得再把相似 shell opener 當成高價值候選

這是比較泛化的第一步。

## 2. Agilefant：Mutable Object Budgeting

### 典型症狀

Agilefant 常見的浪費不是單一頁，而是同一個 mutable object 被反覆編輯：

- `editUser`
- `editProject`
- `editIteration`

agent 很容易一直在同一個 business object 上做很多小變體探索。

### 核心問題

page family 太粗，無法有效表達：

- 不是整個 `/project/edit` 都沒價值
- 而是某個 `project:17` 已經被摸得差不多了

### 泛化策略

`Mutable Object Budgeting`

核心概念：

1. 對同一個 business object 設探索預算
2. detail / edit / subpage / sibling route 共用預算
3. 要嘛有效 submit，要嘛及早退出

### 與現有工作的關係

這一輪沒有直接改 `Agilefant` 專用邏輯，但前一輪已經開始做了基礎版：

- entity-chain cooling

這其實就是 `Mutable Object Budgeting` 的前置基礎。

接下來若要再往上泛化，應該把：

- current same-entity chain

擴大成：

- same mutable object budget

不只看 URL sibling，還看 object-level workflow 成熟度。

## 3. Parabank：Workflow Prerequisite Reasoning

### 典型症狀

Parabank 常卡在：

- `openaccount`
- `requestloan`
- transfer / billpay

表單本身容易找到，但 workflow 成功通常仰賴前置條件：

- 帳戶餘額
- 已存在 account
- payee 已建立
- 某些 profile / state 已準備好

### 核心問題

現在系統比較容易把這些 workflow 視為：

- 表單失敗，再試一次
- 或換個值再試一次

但真正缺的是：

- prerequisite discovery

### 泛化策略

`Workflow Prerequisite Reasoning`

做法：

1. 將 workflow failure 抽象化
2. 判斷是 validation failure 還是 prerequisite failure
3. 如果是 prerequisite failure，就提升補前置條件的 frontier
4. 降低原 blocked workflow 的重試優先級

這會比現在的單純表單重試更適合 transactional AUT。

## 這三個策略的關係

### 共通核心

這三者其實都在回答同一個問題：

- 這個互動是不是「看起來有事可做」，但其實邊際收益已經很低？

只是低收益來源不同：

- `4gaboards`: shell / blank render / auth noise
- `Agilefant`: mutable object 被過度反覆編輯
- `Parabank`: workflow 缺前置條件，重試無效

### 可共用的上位原則

1. 不用單一 URL 判斷
2. 要保留 workflow 結構語意
3. 要把「假進展」跟「真進展」分開
4. 低收益抑制要盡量早於 budget 被燒光

## 這一輪實作範圍

這一輪先實作第一個最有槓桿的模組：

- `UI Shell Awareness`

因為它：

1. 直接對 `4gaboards` 有幫助
2. 不太會綁定 AUT-specific route
3. 可以沿用現有 `BlankRender` 與 `WorkflowOpportunity` 基礎設施

## 測試

這一輪已補的相關測試在：

- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)

新增 / 強化了兩類驗證：

1. `BlankRender` family signal 會正確累積
2. shell-like workflow candidate 在 blank-shell 壓力下會被擋掉

## 下一步

建議順序：

1. 先重新看 `4gaboards` 短跑
   - 確認 shell-like candidate 是否更早被壓下來
2. 再把 `Mutable Object Budgeting` 往 `Agilefant` 的 object-level 擴展
3. 最後做 `Workflow Prerequisite Reasoning`
   - 專門改善 `Parabank` 這種 transactional workflow

## 小結

目前進度可以整理成：

- 第一階段：`Auth Evidence Scorer`  
  - 已做第一版

- 第二階段：`Entity-Chain Yield Cooling`  
  - 已做第一版

- 第三批泛化補強：`4gaboards / Agilefant / Parabank`
  - `UI Shell Awareness` 已開始落地
  - `Mutable Object Budgeting` 已有基礎，待往上擴
  - `Workflow Prerequisite Reasoning` 仍在設計階段
