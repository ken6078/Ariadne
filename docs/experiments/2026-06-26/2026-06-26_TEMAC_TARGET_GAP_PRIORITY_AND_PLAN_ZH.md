# 2026-06-26 TEMAC 目標差距與優先改進計畫

## 目的

這份紀錄把目前各 AUT 的結果拿來和「超過 TEMAC」的目標做對照，並根據缺口大小與既有紀錄，決定下一輪優先改進方向。

使用者設定的目標：

| AUT | 目標 |
| --- | ---: |
| Realworld | 80.0 |
| 4gaBoards | 38.5 |
| Timeoff | 60.0 |
| Gadael | 47.0 |
| Parabank | 33.0 |
| Agilefant | 38.7 |

目前本地報告主要使用 `line / branch coverage`。這裡先用 line coverage 當主排序指標，branch coverage 作為輔助解讀。

## 目前結果對照

| AUT | 目標 | 已知最佳 line | 最新短跑 line | 已知最佳 branch | 判斷 |
| --- | ---: | ---: | ---: | ---: | --- |
| Realworld | 80.0 | 85.95 | 85.23 | 73.48 | 已超過，主要作為 regression guard |
| 4gaboards | 38.5 | 37.61 | 31.65 | 31.41 | 接近目標，但不穩，差最後一段 |
| Timeoff | 60.0 | 61.30 | 33.02 | 45.37 | 曾達標，重點是重現與穩定 |
| Gadael | 47.0 | 45.71 | 24.98 | 27.38 | 接近但未達，好路徑不穩 |
| Parabank | 33.0 | 19.77 | 17.42 | 58.95 | 明顯未達，需策略突破 |
| Agilefant | 38.7 | 16.77 | 16.65 | 55.37 | 明顯未達，最高優先 |

## 優先順序

### P0：Agilefant

Agilefant 是最大缺口：

- 目標：`38.7`
- 已知最佳 line：`16.77`
- 差距：約 `21.93`

從既有紀錄看，Agilefant 的問題不是沒有候選，而是候選品質與 workflow 成功判斷不準。

相關紀錄：

- [2026-06-26_AGILEFANT_OBJECT_WORKFLOW_STRATEGY_DESIGN_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-26/2026-06-26_AGILEFANT_OBJECT_WORKFLOW_STRATEGY_DESIGN_ZH.md)
- [2026-06-26_PRODUCTIVE_FAMILY_PLATEAU_REBUILD_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-26/2026-06-26_PRODUCTIVE_FAMILY_PLATEAU_REBUILD_ZH.md)

已知症狀：

- `editUser.action`
- `projectPortfolio.action`
- `portlets.action`
- `systemSettings.action`
- `databaseExport.action`

這些 family 會被 runtime graph 視為 productive，但實際上常落入 edit/detail/system loop。

已做但效果有限：

- productive-family plateau rebuild 有觸發
- object workflow sanity check 有抓到 `weak_success_no_object`
- verified completion retry 安全落地，但沒有在 Agilefant 觸發有效 retry

下一步應該做：

1. `Mutable Object Budgeting v2`
   - 不是只看 route family，而是看同一個 mutable object neighborhood。
   - 例如 edit user / project portfolio / portlet collection 周圍要共用探索預算。

2. `Workflow Success Type Split`
   - 把 Agilefant 的 success 分成：
     - real object progress
     - dashboard/navigation success
     - mutable edit success
     - system/settings noise
   - 只有 real object progress 才能延長 chain 或解除 cooling。

3. `Create Menu To Object-Type Plan`
   - Agilefant 的 create 入口常需要先選 object type / parent / backlog。
   - 需要從 structured observer 中建立「create type -> required parent -> target page」的短計畫，而不是看到 create/new 就直接當作單一步 action。

### P1：Parabank

Parabank 目前 line coverage 明顯低：

- 目標：`33.0`
- 已知最佳 line：`19.77`
- 差距：約 `13.23`

但 Parabank branch coverage 高：

- 已知最佳 branch：`58.95`

這代表它不是完全沒打到後端邏輯，而是探索集中在少數 transaction/workflow 分支，line coverage 沒有展開。

相關紀錄：

- [2026-06-23_4GA_AGILEFANT_PARABANK_GENERALIZED_STRATEGIES_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-23/2026-06-23_4GA_AGILEFANT_PARABANK_GENERALIZED_STRATEGIES_ZH.md)
- [2026-06-26_PRODUCTIVE_FAMILY_PLATEAU_REBUILD_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-26/2026-06-26_PRODUCTIVE_FAMILY_PLATEAU_REBUILD_ZH.md)

已知症狀：

- productive family 找得到，但被 blacklist 全部擋掉
- `openaccount.htm`
- `billpay.htm`
- `requestloan.htm`
- `transfer.htm`
- `findtrans.htm`

Parabank 的核心不是「再重試表單」，而是 workflow prerequisite：

- 是否已有 account
- 是否需要先建立 payee
- request loan 是否缺 profile/account state
- open account 是否需要先完成某個前置狀態

下一步應該做：

1. `Workflow Prerequisite Reasoning`
   - 將失敗分成 validation failure、auth failure、prerequisite failure。
   - 如果是 prerequisite failure，降權目前 blocked workflow，提升前置 workflow。

2. `Evidence-weighted Cooldown Override`
   - productive family 不應永遠被 blacklist 一刀切。
   - 但 override 必須有 budget，一次失敗後加重 cooldown。

3. `Transaction Outcome Evidence`
   - Parabank 不一定會產生明顯 DOM object。
   - 所以 object evidence 要加入 transaction/result page/message/account table delta，而不是只看 URL 或 materialized target。

### P2：Gadael

Gadael 目前是「接近目標但不穩」：

- 目標：`47.0`
- 已知最佳 line：`45.71`
- 差距：約 `1.29`
- 最新短跑 line：`24.98`

相關紀錄：

- [2026-06-22_GENERALIZED_STRATEGY_NOTES.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-22/2026-06-22_GENERALIZED_STRATEGY_NOTES.md)
- [2026-06-22_GADAEL_GENERALIZED_BREAKOUT_EVAL.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-22/2026-06-22_GADAEL_GENERALIZED_BREAKOUT_EVAL.md)

已知症狀：

- 好 run 可以到 `45.71`
- 弱 run 早期沒有產生足夠 cross-role backlog
- 角色切換本身不是唯一瓶頸，問題更早出現在 admin workflow 如何轉成 durable cross-role frontier

下一步應該做：

1. `Cross-role Frontier Seeding Earlier`
   - admin workflow 一旦產生 account/request follow-up，就立刻保存 role-blocked frontier。

2. `Pre-switch Frontier Preservation Audit`
   - 切角色前後要確認 preserved target 是否真的被重新啟用，而不是只切到 landing page。

3. `Home Bounce Outcome Guard`
   - `/#/home` bounce 不能被當作完成探索；需要優先轉回 role-specific preserved targets。

### P3：4gaboards

4gaboards 已經非常接近目標：

- 目標：`38.5`
- 已知最佳 line：`37.61`
- 差距：約 `0.89`

相關紀錄：

- [2026-06-24_MODAL_CHAIN_COMPLETION_DESIGN_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-24/2026-06-24_MODAL_CHAIN_COMPLETION_DESIGN_ZH.md)
- [2026-06-26_CHILD_CONTEXT_CROSS_AUT_REGRESSION_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-26/2026-06-26_CHILD_CONTEXT_CROSS_AUT_REGRESSION_ZH.md)

關鍵已知最佳：

- `20260626_0008`: `37.61 line / 31.41 branch`
- `20260626_0021`: `37.61 line / 31.41 branch`

這證明 child context transfer + entity-detail guard 是有用的。

目前問題：

- 最新 3-5 分鐘短跑只到 `31.x`
- 這只是早期門檻，不代表上限
- 要回到 `37.61` 需要跑到 child context/local follow-up 高收益段

下一步不應大改：

1. 先把 `37.61` 當作 12 分鐘 regression baseline。
2. 新策略都要確認不破壞 child context transfer。
3. 若要補最後 0.89，應該做 child context 的穩定化，而不是再擴大 retry。

### P4：Timeoff

Timeoff 曾經達標：

- 目標：`60.0`
- 已知最佳 line：`61.30`

所以 Timeoff 不是主要策略缺口，而是 regression/stability 問題。

下一步：

1. 用 current config 重跑較長 Timeoff，確認能否回到 60+。
2. 如果掉回 51 左右，再查 same-entity edit/detail cooling 是否過強或過弱。
3. 保護 `/users/edit/:id`、schedule、absence 的 same-entity cooling，不要讓新策略重新放大 edit loop。

### P5：Realworld

Realworld 已超過目標：

- 目標：`80.0`
- 已知最佳 line：`85.95`
- 最新短跑 line：`85.23`

目前主要角色：

- regression guard
- auth correctness guard
- broad selector / hidden form guard 的驗證 AUT

不建議優先改 Realworld。

## 建議的下一輪實作順序

### Step 1：Agilefant Mutable Object Budgeting v2

優先原因：

- 最大缺口
- 舊紀錄已定位到 edit/object loop
- 這個策略也能反向幫 Timeoff / 4gaboards / Gadael

驗證方式：

- Agilefant 8-12 分鐘
- 目標先不是直接到 38.7，而是突破 `16.77` 平台
- 成功跡象：
  - fewer repeated editUser/projectPortfolio loops
  - more object-type workflow attempts
  - line coverage 明顯高於 17

### Step 2：Parabank Workflow Prerequisite Reasoning

優先原因：

- 第二大缺口
- branch 高但 line 低，表示需要讓 workflow 展開，而不是繼續撞同一批 transaction branch

驗證方式：

- Parabank 8-12 分鐘
- 目標先突破 `19.77`
- 檢查 openaccount/requestloan/billpay 是否從 blocked retry 轉成 prerequisite plan

### Step 3：Gadael Cross-role Frontier Stabilization

優先原因：

- 差距小，但 run variance 大
- 達標機會高

驗證方式：

- Gadael 12 分鐘與 30 分鐘各一輪
- 看是否穩定接近或超過 `47`

### Step 4：4gaboards Regression to 37.61

優先原因：

- 接近目標
- 不需要大改，主要防止新策略破壞已知好路徑

驗證方式：

- 12 分鐘 smoke
- 至少回到 `37.61 / 31.41` 附近
- 若沒有，查 child context transfer 是否被新 cooling/retry 擋掉

## 一句話總結

目前不是平均用力的階段。

比較合理的策略是：

> Realworld / Timeoff 先當 guard，4gaboards 當接近達標的 regression target；真正優先攻 Agilefant 與 Parabank，Gadael 則做穩定化以跨過最後一點差距。

