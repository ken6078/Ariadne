# 2026-06-26 Child Context Transfer Cross-AUT Regression

## 目的

前一輪在 4gaboards 上加入了 **child context transfer**：

> 當 `created_object_local_followup` 成功打開新的 entity-detail URL，例如 board 裡的 card detail，就把該 URL 建成下一層 created-object context。

4gaboards 驗證顯示這能把 12 分鐘短跑推到：

```text
37.61 line / 31.41 branch
```

但這類泛化策略有一個風險：

- 它可能在其他 AUT 上誤觸發。
- 它可能把 collection/shell route 當成新物件。
- 它可能干擾原本正常的 workflow exploration。
- 它可能造成 premature termination 或 launcher/agent crash。

所以這次做一輪 cross-AUT smoke regression，確認改動是否影響 4gaboards 以外的 AUT。

## 實驗設定

Command：

```text
/home/maple/AgentOccam/.venv/bin/python /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 8 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 180 \
  --refresh-sec 30 \
  --group-id verify_cross_aut_child_context_8m_20260626 \
  timeoff gadael parabank agilefant realworld
```

這不是正式 coverage ranking run。

它的目的比較像 regression smoke test：

1. 是否能正常啟動 AUT。
2. 是否能正常蒐集 coverage。
3. 是否會提早 crash。
4. child context transfer 是否在不該觸發的 AUT 上亂觸發。
5. 若有 plateau，記錄是既有探索策略問題還是新改動副作用。

## 結果總表

| AUT | Run | Exit | Steps | Time | Final line | Final branch | Termination | Child context observation |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Timeoff | `20260626_0145_timeoff_role-value` | 0 | 92 | 7m59s | 48.33 | 37.45 | `shutdown_requested` | 有 materialized contexts，但不是 child-transfer；未見污染 |
| Gadael | `20260626_0154_gadael_role-value` | 0 | 17 | 8m06s | 25.77 | 14.35 | `shutdown_requested` | 有 observer materialized contexts；無 child-transfer 誤觸發 |
| Parabank | `20260626_0202_parabank_role-value_4m_18.8-58.4` | 0 | 180 | 4m48s | 18.77 | 58.45 | `max_steps_exhausted` | 無 created-object context |
| Agilefant | `20260626_0208_agilefant_role-value` | 0 | 102 | 7m51s | 16.77 | 55.37 | `shutdown_requested` | 無 created-object context |
| Realworld | `20260626_0217_realworld_role-value_8m_86.0-73.5` | 0 | 81 | 7m56s | 85.95 | 73.48 | `shutdown_requested` | 無 created-object context |

## 整體判斷

這輪沒有看到 child context transfer 對其他 AUT 造成明顯 regression。

具體來說：

1. 五個 AUT 都 `exit=0`。
2. 沒有 AUT 因這次改動 crash。
3. Realworld 沒有重現之前 1 分鐘死亡或 0 coverage 的問題。
4. Gadael 沒有重現 launcher/agent 到該 AUT 就閃退的問題。
5. Parabank / Agilefant 的問題是 plateau / frontier rebuild，不是 child context transfer 誤觸發。
6. 除 Timeoff / Gadael 的 observer materialized context 外，其餘 AUT 沒有 created-object context 檔案。
7. 沒有看到 `/cards` 類 collection route 污染在其他 AUT 複製出來。

所以目前結論是：

> child context transfer + entity-detail guard 對 4gaboards 有幫助，對這輪其他 AUT 沒有觀察到直接負面影響。

## AUT-by-AUT 觀察

### Timeoff

Run：

```text
aiguide_standalone/results/20260626/timeoff/20260626_0145_timeoff_role-value
```

結果：

```text
exit=0
steps=92
final=48.33 line / 37.45 branch
termination=shutdown_requested
```

Timeoff 正常跑滿 8 分鐘，coverage 持續上升。

`created_object_contexts.json` 有一些 context，例如：

```text
http://localhost:3001/users/add
http://localhost:3001/users/edit/1
http://localhost:3001/users/edit/2
http://localhost:3001/users?department=1
http://localhost:3001/users/edit/3
```

但這些都是：

```text
reason = observer_materialized_target_after_action
```

不是這次新增的：

```text
reason = transferred_from_local_followup
```

也就是說，Timeoff 沒有受到 child-transfer 直接影響。

後段 graph 顯示仍有既有 loop：

```text
/calendar/teamview
/users
/users/edit/:id
```

但這是 Timeoff 原本的 same-entity / calendar loop 類問題，和本次改動無直接關係。

### Gadael

Run：

```text
aiguide_standalone/results/20260626/gadael/20260626_0154_gadael_role-value
```

結果：

```text
exit=0
steps=17
final=25.77 line / 14.35 branch
termination=shutdown_requested
```

Gadael 短跑分數不高，但這輪重點是穩定性。

觀察到：

1. AUT container 正常 healthy。
2. agent 沒有 crash。
3. sequential launcher 正常從 Gadael 切到 Parabank。
4. 曾經進入 `/#/home`，但後續能離開到：
   - `/#/admin/invitation-edit`
   - `/#/admin/users`
   - `/#/admin/users/:token`
5. created-object context 只有 observer materialized target，沒有 child-transfer 誤觸發。

所以 Gadael 沒有被這次 child context transfer 破壞。

但 Gadael 仍有老問題：

```text
/admin/user-edit form outcome 低收益
短跑內 role/cross-role value 還沒有充分兌現
```

這應該歸到 Gadael role/frontier 策略，不是本次 regression。

### Parabank

Run：

```text
aiguide_standalone/results/20260626/parabank/20260626_0202_parabank_role-value_4m_18.8-58.4
```

結果：

```text
exit=0
steps=180
final=18.77 line / 58.45 branch
termination=max_steps_exhausted
```

Parabank 在 4m48s 就打滿 `max_steps=180`，所以不是按時間結束。

這表示：

- agent 沒有 crash。
- coverage collection 正常。
- 但動作非常快，容易消耗 steps。
- 後段陷入 workflow opportunity / dead-end / false-DONE recovery 循環。

後段 graph 顯示 productive families 包含：

```text
/parabank/openaccount.htm
/parabank/billpay.htm
/parabank/contact.htm
```

但同時 dead-end families 也包含：

```text
/parabank/openaccount.htm
/parabank/index.htm
/parabank/news.htm
/parabank/requestloan.htm
/parabank/sitemap.htm
```

並且 plateau injection：

```text
bfs_exhausted:plateau
injected=0
```

判斷：

> Parabank 的問題是 productive/dead-end family 混在一起時，frontier rebuild 沒能產生下一個有效 prerequisite-aware target。

這不是 child context transfer 的副作用，因為本 run 沒有 created-object context。

### Agilefant

Run：

```text
aiguide_standalone/results/20260626/agilefant/20260626_0208_agilefant_role-value
```

結果：

```text
exit=0
steps=102
final=16.77 line / 55.37 branch
termination=shutdown_requested
```

Agilefant 也沒有 created-object context。

主要問題仍是 edit/action loop：

```text
/agilefant/editUser.action
/agilefant/editUser.action?userId=5
/agilefant/databaseExport.action
```

graph 已經標出：

```text
loop_risk=high
dead_end evidence
known productive family nearby
```

但仍然沒有足夠有效地把 exploration 拉離 editUser / databaseExport。

這表示：

> Agilefant 需要更強的 edit/detail low-yield escape 或 productive-family activation，而不是 child-object transfer。

本次改動對 Agilefant 看起來是 inert。

### Realworld

Run：

```text
aiguide_standalone/results/20260626/realworld/20260626_0217_realworld_role-value_8m_86.0-73.5
```

結果：

```text
exit=0
steps=81
final=85.95 line / 73.48 branch
termination=shutdown_requested
```

Realworld 是這輪很重要的 sanity check，因為之前曾經提到：

```text
realworld 跑 1 分鐘就死
```

這次沒有重現。

Realworld 正常跑滿接近 8 分鐘，coverage 很快到高位，並且後段仍有小幅提升。

值得注意的是 Realworld 的 plateau rebuild 有成功：

```json
{
  "reason": "bfs_exhausted:plateau",
  "injected": 1,
  "targets": [
    "http://localhost:3203/bankaccounts/new"
  ]
}
```

這和 Parabank / Agilefant 的 `injected=0` 形成對照。

判斷：

> Realworld 的 structured/frontier rebuild 可以補出新 target；Parabank/Agilefant 則常補不出來。

這是下一階段泛化策略很有用的對照組。

## 這次 regression 的結論

### 1. child context transfer 沒有看到跨 AUT 負面副作用

這次只有 4gaboards 明確吃到：

```text
board -> card detail -> card local follow-up
```

其他 AUT 沒有出現不合理 child context。

這表示 entity-detail guard 的方向是對的。

### 2. 其他 AUT 的主要問題不是 object transfer

這輪暴露出的主要瓶頸是：

| AUT | 主要問題 | 是否本次改動造成 |
| --- | --- | --- |
| Timeoff | calendar/teamview、users/edit same-entity loop | 否 |
| Gadael | role/frontier 轉換仍慢，短跑 coverage 偏低 | 否 |
| Parabank | productive/dead-end workflow 混雜，frontier rebuild injected=0 | 否 |
| Agilefant | editUser / databaseExport loop，dead-end escape 不夠強 | 否 |
| Realworld | 基本正常，plateau rebuild 有補出 `/bankaccounts/new` | 否 |

### 3. 下一個泛化切入點應該不是再調 child context

4gaboards 的 child context transfer 已經有效。

跨 AUT 看起來，下一個更泛化的問題是：

> 當 graph 已經知道 productive families，但 BFS/frontier exhausted 時，如何從 structured observer 或 workflow graph 重建出真正可執行的新 target？

這尤其對：

- Parabank
- Agilefant

很重要。

## 下一步建議

### A. Productive-family activation before generic recovery

如果 graph 裡已有 productive family，而且目前進入 dead-end recovery / false-DONE recovery：

1. 先從 productive family 的 recent page / structured snapshot 裡重建候選 target。
2. 優先選 create/request/setup/continue 類 action。
3. 不要立刻退到 generic index/profile/settings。

### B. Plateau rebuild 要回報為什麼 injected=0

Parabank / Agilefant 都出現：

```text
bfs_exhausted:plateau injected=0
```

但現在只知道「沒補到」，不知道原因。

建議補 diagnostic：

```text
candidate_count
filtered_by_seen
filtered_by_cooldown
filtered_by_low_score
filtered_by_role
filtered_by_noise
top_rejected_candidates
```

這會讓下一輪修 frontier rebuild 更可控。

### C. Edit/detail dead-end escape 要用 productive-family 對照

Agilefant 已經知道：

```text
editUser.action = loop/dead-end
systemSettings.action / projectPortfolio.action = productive
```

但 agent 還是反覆回 editUser。

泛化做法應該是：

1. 如果 current family 是 dead-end。
2. 且有 nearby productive family。
3. 則短期內 hard-demote current family。
4. 同時把 productive family 的可見 target 或歷史 target 回灌 frontier。

### D. 保留 child context transfer，但不要擴大 scope

目前 child context transfer 應維持：

```text
created_object_local_followup + useful + current_url is entity_detail
```

不要急著讓 collection route / shell route 也能 transfer。

這次 cross-AUT regression 顯示 guard 很重要，應該保守保留。

## 最終判斷

這輪可以把 child context transfer 視為通過初步 cross-AUT smoke regression。

它在 4gaboards 有正面效果，在其他五個 AUT 沒有觀察到直接負面影響。

接下來最值得做的，不是再擴大 object detector，而是把 plateau/frontier rebuild 做得更會利用已知 productive family。
