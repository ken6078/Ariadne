# 2026-06-26 Evidence-Sensitive Suppression 實作與多 AUT 驗證

## 動機

前一輪 `productive_family plateau rebuild` 已經證明：

- Parabank / Agilefant 並不是完全找不到下一個 frontier
- runtime graph 已經知道一些 family 曾經 productive
- 但這些 family 後來被 blacklist 或 cooldown 擋住

所以如果繼續補更多 frontier source，幫助有限。

這次改成比較泛化的方向：

> suppression 不應該是永久的一刀切，而應該根據後來累積的新 evidence 動態放鬆。

我把它稱為：

```text
evidence-sensitive suppression
```

它不是硬 override blacklist/cooldown，而是讓低收益抑制在高 productive evidence 下有限度衰減。

## 設計

### 原則

1. blacklist / cooldown 仍然存在
2. 只有 `productive_family` 來源可以觸發 relaxation
3. productive score 必須夠高
4. auth / security / permission 類原因不能放鬆
5. 每個 family 只有有限 retry budget
6. 放鬆只發生在 plateau workflow rebuild，不全域改 BFS 行為

這樣可以避免變成「被擋就硬闖」，而是：

> productive evidence 讓 suppression strength 暫時下降，允許 family 重新進入競爭。

### 目前參數

- `enable_evidence_sensitive_suppression = True`
- `_productive_suppression_min_score = 22.0`
- `_productive_suppression_max_retries = 2`
- `_productive_suppression_retry_cooldown_steps = 80`

### Unsafe guard

如果 suppression reason 包含以下類型，不會 relaxation：

- `auth`
- `login`
- `logout`
- `csrf`
- `forbidden`
- `unauthorized`
- `permission`
- `security`
- `credential`

## 實作內容

### 1. 新增 suppression relaxation state

在 `AgentContext` 增加：

- `_productive_suppression_relaxations`
- `_productive_suppression_max_retries`
- `_productive_suppression_retry_cooldown_steps`
- `_productive_suppression_min_score`

### 2. 新增 helper

新增：

- `_blacklisted_page_family_reason`
- `_maybe_relax_productive_suppression`

用途：

- 找出 blacklist 的實際 reason
- 判斷 productive evidence 是否足以讓 cooldown / blacklist 暫時放鬆
- 記錄 relaxation budget

### 3. 接入 plateau workflow candidate filter

在 `_derive_plateau_workflow_targets` 裡：

- 遇到 plateau cooldown 時，先問 productive suppression helper 能不能 relax
- 遇到 blacklist 時，也先問 helper
- 不能 relax 才 reject
- diagnostics 新增：
  - `relaxed.cooldown`
  - `relaxed.blacklisted`
  - `relaxations`

### 4. 補 agent status 觀測欄位

新增 `agent_status.json` 欄位：

```json
"productive_suppression": {
  "enabled": true,
  "min_score": 22.0,
  "max_retries": 2,
  "retry_cooldown_steps": 80,
  "relaxations": 0,
  "last": []
}
```

這個欄位是在實驗後補上的，未來 run 會直接可見；本次 run 主要靠 `run_python.log` 與 plateau diagnostics 判讀。

## 測試

Focused tests：

```bash
.venv/bin/python -m pytest aiguide_standalone/tests/test_bfs_temac.py -k "plateau_workflow_targets or workflow_cycle_refresh_rebuilds_frontier or runtime_graph_reprime"
.venv/bin/python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/exploration.py
```

結果：

- `8 passed`
- compile passed

新增測試涵蓋：

- productive family 可從 graph 進 plateau rebuild
- low score productive family 仍會被拒絕並留下診斷
- low-yield blacklist 可以被 productive evidence 放鬆
- auth/security 類 blacklist 不會被放鬆
- plateau cooldown 可以被 productive evidence 放鬆

## 多 AUT 實驗

命令：

```bash
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 8 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 180 \
  --refresh-sec 30 \
  --group-id verify_evidence_sensitive_suppression_8m_20260626 \
  parabank agilefant timeoff 4gaboards
```

## 結果總表

| AUT | Run | Stop reason | Step | Line | Branch | ProductiveSuppression log count | 判斷 |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| Parabank | `20260626_0541_parabank_role-value_6m_19.8-58.9` | `max_steps_exhausted` | 180 | 19.77 | 58.95 | 12 | 小幅改善 |
| Agilefant | `20260626_0548_agilefant_role-value_8m_16.8-55.4` | `shutdown_requested` | 117 | 16.77 | 55.37 | 4 | 觸發但無改善 |
| Timeoff | `20260626_0557_timeoff_role-value_8m_48.6-36.5` | `shutdown_requested` | 103 | 48.00 | 36.39 | 3 | 無明顯回歸 |
| 4gaboards | `20260626_0605_4gaboards_role-value` | `shutdown_requested` | 18 | 35.69 | 29.18 | 0 | 無明顯策略干擾，但低於最佳 |

## AUT 分析

### Parabank：有效，小幅提升

前一輪 productive family plateau rebuild：

- `18.79 line / 58.45 branch`

本輪：

- `19.77 line / 58.95 branch`

提升：

- `+0.98 line`
- `+0.50 branch`

log 中有多次 relaxation：

```text
ProductiveSuppression Relaxed cooldown for /parabank/contact.htm
ProductiveSuppression Relaxed blacklisted for /parabank/contact.htm
PlateauWorkflow Injected 2 workflow target(s) (bfs_exhausted:plateau)
```

後面也有：

```text
ProductiveSuppression Relaxed blacklisted for /parabank/openaccount.htm
ProductiveSuppression Relaxed cooldown for /parabank/billpay.htm
ProductiveSuppression Relaxed blacklisted for /parabank/billpay.htm
PlateauWorkflow Injected 3 workflow target(s) (bfs_exhausted:plateau)
```

判斷：

- 這次策略對 Parabank 有正向效果
- 效果不大，但方向正確
- 原本全部被 blacklist 擋掉的 productive family，現在能重新進 frontier

風險：

- 本次 relaxation 放鬆了 `repeated_error_message`
- 這可能是 business validation error，也可能是無效錯誤頁
- 下一步最好把 repeated error 分成 auth/security error 與 business/form error

### Agilefant：觸發但失敗

前一輪：

- `16.77 line / 55.37 branch`

本輪：

- `16.77 line / 55.37 branch`

log 顯示 relaxation 有觸發：

```text
ProductiveSuppression Relaxed cooldown for /agilefant/systemsettings.action
ProductiveSuppression Relaxed cooldown for /agilefant/portlets.action
PlateauWorkflow Injected 1 workflow target(s)
```

以及：

```text
ProductiveSuppression Relaxed cooldown for /agilefant/projectportfolio.action
PlateauWorkflow Injected 2 workflow target(s)
ProductiveSuppression Relaxed cooldown for /agilefant/edituser.action
PlateauWorkflow Injected 1 workflow target(s)
```

但 coverage 沒有提升。

判斷：

- Agilefant 的瓶頸不是 suppression 過硬
- 它更像是「重試後仍然回到同樣的 edit / system / portfolio form」
- 下一步應該看 action success / form semantic / object creation，而不是再放鬆 suppression

### Timeoff：無明顯回歸

本輪：

- `48.00 line / 36.39 branch`

上一輪短跑約：

- `48.33 line / 37.45 branch`

差異很小。

Timeoff 也有 relaxation：

```text
ProductiveSuppression Relaxed cooldown for /users/edit/:id
ProductiveSuppression Relaxed cooldown for /calendar/teamview
ProductiveSuppression Relaxed cooldown for /audit/email
```

判斷：

- 沒有看到明顯負面回歸
- 但 Timeoff 的長跑目標仍是 `61-63%`，8 分鐘短跑不能代表長跑表現
- 這次主要只能說策略沒有明顯破壞 Timeoff

### 4gaboards：未觸發 ProductiveSuppression，無明顯策略干擾

本輪：

- `35.69 line / 29.18 branch`

上一個較好的 4gaboards 短跑：

- 約 `37.61 line / 31.41 branch`

這次略低，但仍接近 30% branch 門檻。

重要的是：

- `ProductiveSuppression` log count = 0

判斷：

- 這次新策略沒有直接介入 4gaboards
- 因此 4gaboards 略低比較像 run variance / step path 差異
- 不應把它解讀成 evidence-sensitive suppression 的直接 regression

## 總結

這次策略不是全面勝利，但值得保留。

有效處：

- Parabank 有小幅提升
- blocked productive family 能重新進 frontier
- Timeoff 沒明顯受害
- 4gaboards 沒被新策略干擾

失敗處：

- Agilefant 觸發 relaxation 仍無 coverage gain
- 這表示 Agilefant 的下一瓶頸不是 frontier/suppression，而是後續 action / form / object workflow

## 是否「太硬」？

目前版本比 `probation retry` 自然：

- 不直接取消 blacklist/cooldown
- 不全域 override
- 只在 productive evidence 強時讓 suppression 衰減
- 有 retry budget
- auth/security 類原因不放鬆

但仍有一個偏硬的地方：

- `repeated_error_message` 目前只靠字面 unsafe guard 過濾

下一步應該把 repeated error 進一步分類：

1. auth/security error：不可 relaxation
2. business validation error：可有限 relaxation
3. generic repeated error：需要更保守

## 下一步建議

### 1. 保留 evidence-sensitive suppression

因為 Parabank 有小幅正效益，且未看到明顯 cross-AUT regression。

### 2. Agilefant 另開策略線

Agilefant 需要看：

- form field semantic 是否填對
- editUser / projectPortfolio 是否需要 object prerequisite
- 是否有 hidden submit / AJAX widget 沒被正確完成
- 是否應用 CRUD-created-object ledger 重新啟動 chain

### 3. repeated error 分類

把 `repeated_error_message` 拆細，避免未來 relaxation 誤闖真正錯誤頁。

這會讓策略更像 generalized control，而不是例外規則。

## Artifacts

- Parabank:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_0541_parabank_role-value_6m_19.8-58.9/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_0541_parabank_role-value_6m_19.8-58.9/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_0541_parabank_role-value_6m_19.8-58.9/logs/run_python.log)

- Agilefant:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_0548_agilefant_role-value_8m_16.8-55.4/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_0548_agilefant_role-value_8m_16.8-55.4/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_0548_agilefant_role-value_8m_16.8-55.4/logs/run_python.log)

- Timeoff:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/timeoff/20260626_0557_timeoff_role-value_8m_48.6-36.5/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/timeoff/20260626_0557_timeoff_role-value_8m_48.6-36.5/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/timeoff/20260626_0557_timeoff_role-value_8m_48.6-36.5/logs/run_python.log)

- 4gaboards:
  - [coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/4gaboards/20260626_0605_4gaboards_role-value/logs/coverage_history.json)
  - [agent_status.json](/home/maple/AgentOccam/aiguide_standalone/results/20260626/4gaboards/20260626_0605_4gaboards_role-value/logs/agent_status.json)
  - [run_python.log](/home/maple/AgentOccam/aiguide_standalone/results/20260626/4gaboards/20260626_0605_4gaboards_role-value/logs/run_python.log)
