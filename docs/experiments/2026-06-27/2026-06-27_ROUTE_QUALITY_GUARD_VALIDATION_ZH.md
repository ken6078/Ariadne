# 2026-06-27 Route Quality Guard 長跑驗證

## 目的

這次延續 2026-06-26 的 object / workflow 改進，重點不是再加一個 AUT-specific rule，而是確認新的泛化過濾是否真的有幫助。

這次驗證的策略包含：

1. invalid dynamic route guard：擋掉明顯不可能成功的動態 URL，例如 `undefined`、`NaN`、空 id。
2. fallback activation outcome memory：created-object fallback 被啟動後，記錄它到底有沒有帶來 coverage / object / widget 收益。
3. weak fallback suppression：如果 fallback route 只帶來弱 widget 變化、沒有 strong gain，後續會短期壓低或擋掉同 chain 的重試。
4. frontier route quality memory：frontier 排序時參考過去 route / family 的收益，讓有 productive evidence 的 family 能在冷卻中被控制式重試。

設計原則：

- 不依賴 AUT 名稱。
- 優先用 route / query / family / coverage / object evidence 判斷。
- LLM 不負責低階補救；低階補救應該先由 deterministic graph / frontier 記憶處理。

## 已完成的實作重點

### Invalid dynamic route guard

新增 `_invalid_dynamic_route_reason(url)`。

它會擋掉以下類型：

- path/query 中含 `undefined`
- path/query 中含 `null`、`none`、`nan`
- selector template 沒被實例化，例如 `:id`、`{id}`、`<id>`、`${...}`
- id 類 query key 但 value 是空值或壞值

目的不是保守到不走任何 dynamic route，而是擋掉「確定是壞資料」的候選。正常的 `userId=5`、`projectId=6`、`iterationId=7` 仍然可以走。

### Fallback activation outcome memory

當 created-object fallback 被啟動後，系統會記錄：

- target url
- 是否 useful
- 是否 strong gain
- line / branch gain
- 是否出現 materialized object
- 是否出現新 widget

若結果是 weak/no gain，後續會把同一 context-chain 的低收益 route 壓下去，避免一直重走「看起來有動、coverage 沒動」的路。

### Route quality memory

frontier ranking 會參考：

- workflow page stats
- workflow opportunity outcomes
- created-object fallback activation outcomes

如果 route / family 曾經有 productive evidence，允許有限次 controlled retry；如果只是弱 widget/no gain，則降低排序或直接 suppression。

這比單純 blacklist 更細，因為它保留了「曾經有收益但暫時被冷卻」的 family，也避免弱收益 family 無限重試。

## 測試

### Static check

```bash
/home/maple/AgentOccam/.venv/bin/python -m py_compile \
  aiguide_standalone/main.py \
  aiguide_standalone/tests/test_bfs_temac.py
```

結果：通過。

### Focused tests

```bash
/home/maple/AgentOccam/.venv/bin/python -m pytest \
  aiguide_standalone/tests/test_bfs_temac.py \
  -k "invalid_dynamic_route or frontier_quality_memory or fallback_activation_no_strong_gain"
```

結果：`5 passed`。

測到的行為：

- `backlogId=undefined` 會被拒絕。
- 有 productive family evidence 的 frontier 會被排高。
- fallback activation 沒有 strong gain 時，後續同 chain route 會被 suppression。

### Broader regression

也跑過 object / workflow / role 相關測試：

- object/workflow focused set：`29 passed`
- selected broader regression：`40 passed`
- `git diff --check`：通過

## Live 驗證一：Agilefant 30 分鐘

### 指令

```bash
/home/maple/AgentOccam/.venv/bin/python \
  /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 30 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 900 \
  agilefant
```

### 結果

- Run: `aiguide_standalone/results/20260627/agilefant/20260627_0032_agilefant_role-value`
- Exit: `0`
- Final: line `30.64%`, branch `62.95%`
- Trust: comparable
- Termination: `shutdown_requested`

### 重點觀察

這裡需要校正：Agilefant 的參考目標 `38.7%` 是 **line coverage**，不是 branch coverage。

所以這場結果的正確解讀是：

- branch `62.95%` 很高
- 但 line `30.64%` 還沒有追上 `38.7%` line 目標
- 因此不能稱為超過 Agilefant 參考目標

過程上不是一開始就停住：

- 約 3-5 分鐘已到 branch `60.x`
- 約 13 分鐘附近跳到 line `30.6` / branch `62.95`
- 後半段 page/state 繼續增加，但 coverage 幾乎不再上升

也就是說，目前的新 guard 對 Agilefant 有幫助，但還不夠。後半段仍然有「狀態很多、coverage 不動」的探索品質問題。

### Guard 觸發證據

invalid dynamic route 有確實觸發：

```text
Skip enqueue blocked navigation (invalid_dynamic_route:bad_query_value:backlogid)
-> http://localhost:3204/agilefant/editBacklog.action?backlogId=undefined
```

productive cooldown retry 有確實觸發：

```text
ProductiveSuppression Relaxed cooldown for /agilefant/portlets.action
ProductiveSuppression Relaxed cooldown for /agilefant/editproject.action
ProductiveSuppression Relaxed cooldown for /agilefant/systemsettings.action
```

weak fallback suppression 也有確實觸發：

```text
Fallback activation outcome url=http://localhost:3204/agilefant/editIteration.action?iterationId=7 strong=False useful=True
Skip enqueue blocked navigation (created_object_fallback_suppressed:fallback_activation_weak_gain)
-> http://localhost:3204/agilefant/editIteration.action?iterationId=7
```

### Agilefant 結論

這次 Agilefant 是正向但未達標的結果。

但它不是已經完美。後半段還有很多：

- `Workflow Opportunity`
- `Workflow Chain Form`
- `Link Exploration`
- `Dead-End Recovery`

這些會讓 page/state 繼續增加，但沒有換來 coverage。下一步若要再提升 Agilefant，不應該再單純補更多 frontier source，而是要做「plateau 後的 route utility reevaluation」：當 graph 記憶顯示某些 family 只是在增加 state 而沒有 coverage，就要更快切到其他 high-value route family。

## 追加改善：Agilefant line target 修正後的第二輪

### 問題重判

使用者指出 `38.7%` 是 line coverage 後，前面的 Agilefant 判斷需要修正：

- 舊 30 分鐘 run：line `30.64%`
- Agilefant 參考目標：line `38.7%`
- 差距：約 `8.06` 個百分點

重新看 log 後，主要問題不是 branch 不足，而是 line coverage 在後半段停住。具體瓶頸是：

1. plateau scorer 原本較偏向 `/edit/...` 這種 route 格式，對 `editBacklog.action`、`listUsers.action`、`dailyWork.action` 這種 Struts/action endpoint 格式辨識不夠好。
2. workflow reflection 已經產生 `editBacklog.action?backlogId=5/6/7` 這些新 business object target，但一般 frontier score floor 會把它們壓掉。
3. family cooldown 對 materialized target 太粗，吃過 `editBacklog?backlogId=5` 後，`backlogId=6/7` 也會被 `/editbacklog.action` family cooldown 擋住。

### 追加實作

這次補三個泛化策略：

1. **Action endpoint route recognition**
   - plateau workflow route scorer 現在能辨識 `edit*.action`、`list*.action`、`daily*.action`、`generate*.action`、`.do`、`.htm`、`.html` 類 endpoint。
   - 這不是 Agilefant-specific，而是補 Web MVC / Struts 類 AUT 常見 URL 格式。

2. **Trusted materialized target promotion**
   - `workflow_reflection_target` / `workflow_todo_target` 若帶有 `observer_materialized_target` 或 state transition 類 verification，會獲得更高分。
   - 如果這類 target 的一般 frontier score 暫時低於 floor，允許 controlled score-floor bypass。
   - 目的：不要讓「已被 structured observer 證實的新物件 target」被普通低分規則誤殺。

3. **Materialized instance-level cooldown**
   - 一般 route 仍用 family cooldown。
   - 但 verified materialized target 會用 instance key，例如：
     - `/agilefant/editbacklog.action?backlogid=5`
     - `/agilefant/editbacklog.action?backlogid=6`
     - `/agilefant/editbacklog.action?backlogid=7`
   - 這避免 family 過粗，把同一類但不同 business object 的探索機會全部冷卻掉。

### 追加測試

```bash
/home/maple/AgentOccam/.venv/bin/python -m py_compile \
  aiguide_standalone/main.py \
  aiguide_standalone/tests/test_bfs_temac.py

/home/maple/AgentOccam/.venv/bin/python -m pytest \
  aiguide_standalone/tests/test_bfs_temac.py \
  -k "plateau_workflow_targets or invalid_dynamic_route or frontier_quality_memory or fallback_activation_no_strong_gain"

git diff --check -- \
  aiguide_standalone/main.py \
  aiguide_standalone/tests/test_bfs_temac.py \
  aiguide_standalone/docs/experiments/2026-06-27/2026-06-27_ROUTE_QUALITY_GUARD_VALIDATION_ZH.md
```

結果：

- `py_compile`：通過
- focused plateau / guard tests：`12 passed`
- `git diff --check`：通過

新增測試確認：

- `editBacklog.action?backlogId=6` 這種 action-style entity route 會被 plateau target derivation 納入。
- observer materialized target 會優先於 stale no-gain route。
- 同一 family 的不同 materialized instance 不會互相吃掉 cooldown。

### 追加 Live 驗證 A：20 分鐘

- Run: `aiguide_standalone/results/20260627/agilefant/20260627_0200_agilefant_role-value_20m_28.2-61.2`
- Exit: `0`
- Final: line `28.18%`, branch `61.18%`
- Trust: comparable

重要過程：

- 約 4 分鐘：line `15.87%`
- 約 5 分 26 秒：line `20.27%`
- 約 5 分 51 秒：line `26.43%`
- 約 7 分 21 秒：line `28.05%`
- final：line `28.18%`

這場確認新策略有觸發：

- `editBacklog.action?backlogId=5` 被排成 top candidate，score `42.0`
- `qr.action?q=backlog:5` 也因 query 中的 entity evidence 被辨識
- `score_floor` bypass 有觸發

但這場沒有追上舊 30 分鐘的 line `30.64%`，更沒有達到 `38.7%`。

### 追加 Live 驗證 B：12 分鐘 sanity

- Run: `aiguide_standalone/results/20260627/agilefant/20260627_0223_agilefant_role-value_12m_28.2-61.2`
- Exit: `0`
- Final: line `28.21%`, branch `61.18%`
- Trust: comparable

這場確認 instance-level cooldown 有生效。最後 plateau derive 裡：

- top candidates 包含：
  - `editBacklog.action?backlogId=7`
  - `editBacklog.action?backlogId=6`
  - `editBacklog.action?backlogId=5`
  - `qr.action?q=backlog:7`
  - `qr.action?q=backlog:5`
- selected 包含：
  - `editBacklog.action?backlogId=7`
  - `editBacklog.action?backlogId=5`
  - `qr.action?q=backlog:7`
  - `contextView.action?contextName=backlog`

也就是說，新的 instance-level cooldown 不是死碼，確實避免了單一 `/editbacklog.action` family 把全部 backlog object 一起冷卻。

### 追加結論

這輪改善有效，但不足以追上 `38.7%` line target。

比較準確的結論是：

1. action endpoint / materialized target / instance cooldown 改善了早中期探索，能穩定把 Agilefant 推到約 `28.2%` line。
2. 仍未回到舊 30 分鐘 `30.64%`，也離 `38.7%` line 目標還有距離。
3. 新瓶頸轉移到 `systemSettings`、`portlets`、widget continuation、export/burndown 類低收益 surface。
4. 下一刀應該不是再放寬 materialized target，而是對「HTTP 500 / aborted / low-yield widget」建立更強的 negative utility，避免後半段被 settings/portlets 類 route 吃掉時間。

## 追加改善：低收益 surface / error outcome 的 negative utility

### 動機

前兩輪把 Agilefant 推到約 `28.2%` line 後，後半段常出現兩種噪音：

- `systemSettings`、`portlets`、`projectPortfolio`、chart / export / burndown 類 route 會產生新 state 或 widget，但 coverage 幾乎不動。
- browser runtime 會看到 `HTTP 500`、`HTTP 404`、`ERR_ABORTED`，例如 `storeSettings.action`、`generateDbExport.action`、`ajax/widget...`。

如果只看「有沒有新 state / widget」，這些 route 仍容易被當成 useful。這次補的是更細的 route-level negative utility：當同一 route/family 最近只產生弱 widget、沒有 coverage/object gain，或 route 本身對應到 5xx/aborted 類 runtime error，就在 plateau target scoring 中扣分。

### 實作重點

這次新增的是泛化判斷，不依賴 Agilefant 名稱：

1. **low-value surface pattern**
   - 辨識 `settings/profile/portlets/widgets/dashboard/chart/graph/burndown/report/export/download` 這類 route surface。
   - 但不直接封殺；只有最近 outcome 沒有 strong gain 時才加重扣分。

2. **error outcome pattern**
   - 辨識 `5xx`、`Internal Server Error`、`net::ERR_*`、`ERR_ABORTED`、timeout、browser closed 類訊號。
   - runtime issue 是 browser 全域尾巴，所以又加了一層 route 對齊：錯誤訊息必須能對上該 candidate 的 route path / route tail，才會懲罰該 route。
   - 這避免 `storeSettings.action` 的 500 誤傷 `editUser.action`。

3. **strong evidence override**
   - 如果 route 有 coverage gain、materialized target、object evidence，仍然會被視為 strong。
   - 也就是說，`settings` 類 route 若真的帶來 coverage / object，它不會被這條規則壓死。

### 追加測試

```bash
/home/maple/AgentOccam/.venv/bin/python -m py_compile \
  aiguide_standalone/main.py \
  aiguide_standalone/tests/test_bfs_temac.py

/home/maple/AgentOccam/.venv/bin/python -m pytest \
  aiguide_standalone/tests/test_bfs_temac.py \
  -k "plateau_workflow_targets or workflow_recent_route_utility or invalid_dynamic_route or frontier_quality_memory or fallback_activation_no_strong_gain"
```

結果：`15 passed`。

新增測到：

- repeated weak widget surface 會得到負 utility。
- route 對齊的 500/error surface 會得到負 utility。
- unrelated runtime error tail 不會誤傷有 object evidence 的 route。

### 追加 Live 驗證 C：12 分鐘

- Run: `aiguide_standalone/results/20260627/agilefant/20260627_0242_agilefant_role-value_12m_28.2-61.2`
- Exit: `0`
- Final: line `28.18%`, branch `61.18%`
- Trust: comparable

過程：

- 約 5 分 06 秒：line `20.27%`
- 約 5 分 31 秒：line `26.77%`
- 約 7 分 15 秒：line `28.05%`
- final：line `28.18%`

診斷：

- 後段 `systemSettings.action` 多次被 idle weight 跳過：
  - `Skipping low-score idle navigation target 'Account settings' -> .../systemSettings.action`
- plateau 最後選到的主要 target 是：
  - `editBacklog.action?backlogId=5`
  - `editUser.action`
  - `listUsers.action`
- browser runtime 確實收集到：
  - `HTTP 500 for document .../storeSettings.action`
  - `net::ERR_ABORTED .../generateDbExport.action`
  - `HTTP 500 for xhr .../ajax/widget...`
- route-aligned runtime error 修正很重要，因為這些錯誤是全域尾巴，不能直接拿來懲罰所有 route。

結論：negative utility 有觸發、沒有打壞主要 coverage jump，但短跑 final 幾乎中性，仍停在 `28.18%`。

### 追加 Live 驗證 D：8 分鐘 sanity

- Run: `aiguide_standalone/results/20260627/agilefant/20260627_0256_agilefant_role-value_8m_28.1-61.1`
- Exit: `0`
- Final: line `28.07%`, branch `61.15%`
- Trust: comparable

過程：

- 約 5 分 06 秒：line `20.27%`
- 約 5 分 31 秒：line `26.43%`
- 約 7 分 22 秒：line `28.07%`
- final：line `28.07%`

這場確認 route-aligned error 修正後，主要 early/mid coverage path 沒有被破壞。

### 第三輪結論

這次改善是「正確但不足」：

1. 它讓 low-yield surface / error outcome 的評分更誠實。
2. 它沒有讓 Agilefant 短跑掉分，仍能到約 `28.1%` line。
3. 但它也沒有把 Agilefant 推過 `30.64%`，更沒有接近 `38.7%` line。

新的清楚瓶頸是：

- `Workflow Chain Form`
- `Stuck Form Submit`
- `Checkbox Form`
- `P46 Loop Breaker`

也就是說，Agilefant 下一步不該再優先補 route source 或 route utility；應該修「表單/checkbox/submit workflow completion」的品質，尤其是 action-style form 裡 commit control、hidden required fields、submit 後是否真正完成 workflow 的判斷。

## Live 驗證二：Timeoff 15 分鐘

### 指令

```bash
/home/maple/AgentOccam/.venv/bin/python \
  /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 15 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 450 \
  timeoff gadael
```

Timeoff 是第一個 sequential AUT。

### 結果

- Run: `aiguide_standalone/results/20260627/timeoff/20260627_0103_timeoff_role-value`
- Exit: `0`
- Final: line `50.85%`, branch `39.29%`
- Trust: comparable
- Termination: `shutdown_requested`

### 重點觀察

Timeoff 15 分鐘沒有回到歷史高點 `60-63%` branch，這是預期內，因為這次不是完整 30+30 或 60 分鐘驗證。

但它也沒有被新 guard 打壞：

- 7 分鐘附近從 line `34.58` / branch `22.68` 跳到 `40.99` / `29.34`
- 10 分鐘附近到 `48.78` / `37.64`
- 14 分鐘附近到 `50.85` / `39.29`

所以短中程看起來是健康的。

### Guard 觸發證據

Timeoff 也觸發了 invalid route guard：

```text
Skip enqueue blocked navigation (invalid_dynamic_route:bad_query_value:user_id)
-> http://localhost:3001/audit/email?user_id=NaN&page=1
```

weak fallback suppression 擋掉了大量 teamview / users filter 迴圈：

```text
created_object_fallback_suppressed:fallback_activation_weak_gain
-> /calendar/teamview
-> /users?department=1
```

同時 productive retry 沒被完全禁止：

```text
ProductiveSuppression Relaxed cooldown for /users/edit/:id
ProductiveSuppression Relaxed blacklisted for /users/edit/:id
ProductiveSuppression Relaxed cooldown for /users/add
```

這點重要：它表示策略不是一刀切地禁止 edit/detail，而是有 productive evidence 時仍允許有限重試。

### Timeoff 結論

Timeoff 沒有退化成無效探索。

但要確認它能回到歷史高點，仍需要 30+30 或 60 分鐘完整 run。這次 15 分鐘只能支持一個較保守的結論：

- 新 route-quality guard 沒有明顯破壞 Timeoff。
- weak fallback suppression 對 Timeoff 的低收益 calendar/users filter loop 有作用。
- productive-family probation retry 對 `/users/edit/:id` 與 `/users/add` 沒有被誤殺。

## Live 驗證三：Gadael 15 分鐘

### 結果

- Run: `aiguide_standalone/results/20260627/gadael/20260627_0118_gadael_role-value`
- Exit: `0`
- Final: line `25.80%`, branch `14.38%`
- Trust: comparable
- Termination: `shutdown_requested`

### 重點觀察

Gadael 這場是失敗案例。

它沒有 crash，也沒有 adapter 失效，但沒有回到近期較好的 Gadael 路徑：

- 先前較強 run 可以到 branch `23%+`，甚至 final `27%+`
- 這次 15 分鐘只到 branch `14.38%`

這表示目前策略沒有及時轉入高價值 admin/cross-role route。

### 失敗線索

log 顯示有 fallback activation：

```text
Activated fallback context window url=http://localhost:3201#/admin/users/...
Activated fallback context window url=http://localhost:3201#/admin/user-edit
Fallback activation outcome url=http://localhost:3201#/admin/user-edit strong=True useful=True widgets=0 objects=8
```

但 role-value 沒有真的切：

```text
RoleCycle Value switch skipped best=account score=1.0 threshold=5.0
RoleCycle Value switch skipped best=account score=1.2 threshold=5.0
RoleCycle Value switch skipped best=account score=1.4 threshold=5.0
RoleCycle Value switch skipped best=account score=1.6 threshold=5.0
RoleCycle Value switch skipped best=account score=1.8 threshold=5.0
```

agent status 也顯示：

- `cross_role_followup_count: 0`
- `cross_role_targets: []`

所以問題不是「知道有 cross-role target 但太晚切」，而是這場根本沒有累積出足夠 cross-role evidence。

### Gadael 結論

這次新 route-quality guard 沒有修好 Gadael。

更精確地說：

- deterministic fallback 有運作。
- strong fallback outcome 有被記錄。
- 但 workflow reflection 沒有把 admin/user/request 類 productive evidence 轉成 cross-role follow-up。
- role-value score 因此一直低於 threshold。

下一步應該修的是「Gadael 類 multi-role frontier signal」，不是再加 LLM rescue。

## 總結

| AUT | 時間 | Final line | Final branch | 判斷 |
| --- | ---: | ---: | ---: | --- |
| Agilefant | 30m | `30.64%` | `62.95%` | branch 很高，但未達 `38.7%` line 目標 |
| Agilefant | 20m | `28.18%` | `61.18%` | 追加策略有觸發，但未達標 |
| Agilefant | 12m | `28.21%` | `61.18%` | instance cooldown 有觸發，但仍 plateau |
| Agilefant | 12m | `28.18%` | `61.18%` | low-yield surface/error negative utility 中性，未推高 |
| Agilefant | 8m | `28.07%` | `61.15%` | route-aligned error 修正後 sanity 正常 |
| Timeoff | 15m | `50.85%` | `39.29%` | 短中程健康，未證明回到歷史高點 |
| Gadael | 15m | `25.80%` | `14.38%` | 失敗，沒有進入強路徑 |

這次最重要的結論是：

1. route-quality guard 不是 dead code，三個 AUT 都有 telemetry 或 log evidence。
2. Agilefant branch 表現很高，但 line 還沒追上 `38.7%` 目標；追加策略能修正部分 route selection，low-yield/error negative utility 也能更誠實地壓低弱 surface，但不足以完成追趕。
3. Timeoff 沒有被新 guard 打壞，但需要長跑確認能否回到歷史高點。
4. Gadael 仍需要獨立改進，瓶頸是 cross-role signal / role-value promotion 不足。

## 下一步

### 1. 對 Gadael 做 role signal repair

泛化方向：

- 當一個 role 下出現 strong fallback outcome
- 且 route family 包含 user/request/assignment/account 類跨角色資源
- 且目前 role 已 plateau
- 但 cross-role ledger 沒有被建立

應該把這類 productive route 轉成「possible cross-role follow-up candidate」，再由 role-value scoring 判斷是否切換。

這不是寫死 Gadael，而是補一個缺失：workflow productive evidence 應該能變成 role-value signal。

### 2. 對 Agilefant 做 form / submit workflow completion repair

第三輪已經讓 route utility 更誠實，但短跑仍停在 `28.1-28.2%` line。log 顯示後半段主要 stage 是：

- `Workflow Chain Form`
- `Stuck Form Submit`
- `Checkbox Form`
- `P46 Loop Breaker`

下一刀應該針對 action-style form：

- 確認 submit control 是否真的被觸發
- hidden required fields / checkbox / radio 是否被合理填完
- submit 後是否有 workflow completion evidence
- 如果只是 widget / same-page 弱變化，要更快退出並回到 high-value materialized target

### 3. 跑完整 30+30 或 60 分鐘回歸

Timeoff 和 Gadael 的歷史高點都不是 15 分鐘 smoke run 能完全驗證。

下一次要確認：

- Timeoff 是否能回到 branch `60-63%`
- Gadael 是否能回到 branch `23%+` 短中程，並往 `36%+` 目標前進

## Artifacts

- Agilefant:
  - `aiguide_standalone/results/20260627/agilefant/20260627_0032_agilefant_role-value`
  - `aiguide_standalone/results/20260627/agilefant/20260627_0200_agilefant_role-value_20m_28.2-61.2`
  - `aiguide_standalone/results/20260627/agilefant/20260627_0223_agilefant_role-value_12m_28.2-61.2`
  - `aiguide_standalone/results/20260627/agilefant/20260627_0242_agilefant_role-value_12m_28.2-61.2`
  - `aiguide_standalone/results/20260627/agilefant/20260627_0256_agilefant_role-value_8m_28.1-61.1`
- Timeoff:
  - `aiguide_standalone/results/20260627/timeoff/20260627_0103_timeoff_role-value`
- Gadael:
  - `aiguide_standalone/results/20260627/gadael/20260627_0118_gadael_role-value`

---

## 追加改善四：stuck form exhaustion handoff 與六 AUT smoke

### 為什麼補這個

前幾輪修正 route quality、materialized target 與 productive suppression 後，Agilefant / Parabank 還會出現另一種泛化失效：

1. agent 已經知道目前 form 反覆卡住。
2. 系統做了 fill / submit recovery。
3. submit 失敗或到 attempt cap 後，只把目前 route 冷卻。
4. 但沒有立刻把控制權交回 workflow frontier / plateau targets。

結果就是表單確實被降權了，但探索不一定馬上轉向「下一個高價值 workflow target」。

所以這次補的是 **stuck form exhaustion handoff**：

- 當同一個可填 form 已經達到 stuck submit attempt cap；
- 且它不是 search/filter 類弱表單；
- 且沒有新的 fill payload 可以合理重試；
- 系統會把該 form family 冷卻，清掉對應 filled-state，並嘗試從 plateau workflow / graph memory 重新注入少量高價值 target。

這個設計刻意不看 AUT 名稱，也不看 Agilefant / Parabank 的固定 URL。它只看：

- form 是否可填；
- form 是否反覆 stuck；
- submit recovery 是否已經用完；
- 是否有 workflow / graph target 可交棒。

### 實作位置

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:18050)
  - `_stuck_form_submit_exhausted(...)`
  - `_handle_exhausted_stuck_form_handoff(...)`
- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py:5259)
  - `test_exhausted_stuck_form_handoff_primes_workflow_targets`
  - `test_exhausted_stuck_form_handoff_waits_for_attempt_cap`

### 測試

```bash
/home/maple/AgentOccam/.venv/bin/python -m py_compile \
  aiguide_standalone/main.py \
  aiguide_standalone/tests/test_bfs_temac.py

/home/maple/AgentOccam/.venv/bin/python -m pytest \
  aiguide_standalone/tests/test_bfs_temac.py \
  -k "stuck_form or plateau_workflow_targets or workflow_recent_route_utility"
```

結果：

- `py_compile`：通過
- focused tests：`16 passed, 213 deselected`

### 六 AUT smoke 設定

這次使用短時間全面 smoke，不是 30+30 或 60 分鐘最終成績。

```bash
/home/maple/AgentOccam/.venv/bin/python \
  /home/maple/AgentOccam/aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 6 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 240 \
  realworld 4gaboards timeoff gadael parabank agilefant
```

| AUT | Run | Line | Branch | Trust | Steps | Pages | States | 判斷 |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| Realworld | `20260627_0400_realworld_role-value` | `85.26%` | `73.03%` | comparable | 42 | 10 | 29 | 健康，無明顯退化 |
| 4gaboards | `20260627_0406_4gaboards_role-value` | `35.64%` | `29.09%` | comparable | 16 | 5 | 16 | 六分鐘已接近 `38.5%` line 目標，短跑正向 |
| Timeoff | `20260627_0413_timeoff_role-value` | `34.58%` | `22.68%` | comparable | 51 | 15 | 40 | 短跑無法代表歷史 `60%+`，但沒有早死 |
| Gadael | `20260627_0419_gadael_role-value_6m_25.5-14.0` | `25.46%` | `14.04%` | comparable | 12 | 5 | 11 | 穩定但弱，仍沒有進入高價值 role/frontier |
| Parabank | `20260627_0426_parabank_role-value_6m_19.8-58.9` | `19.77%` | `58.95%` | comparable | 176 | 16 | 39 | branch 高但 line 低，仍卡 prerequisite/form workflow |
| Agilefant | `20260627_0433_agilefant_role-value_6m_26.9-60.8` | `26.85%` | `60.81%` | comparable | 82 | 21 | 83 | 有晚段跳升，但距 `38.7%` line 目標仍遠 |

### 觸發證據

這輪六 AUT 共同結論是：既有 route-quality / productive suppression 有觸發，但新的 handoff 本身沒有明顯打出 `StuckForm Handoff` log。

這不應該被解讀成成功，只能解讀成：

- unit test 證明 handoff path 可用；
- live smoke 中 stuck form recovery / cooldown 有出現；
- 但 handoff guard 可能太保守，或 6 分鐘內沒有剛好走到它的觸發窗口。

Agilefant 有 stuck form attempt cap：

```text
Cooldown /agilefant/editproduct.action until step 123 (reason=stuck_form_attempt_cap)
```

Parabank 也有 stuck form attempt cap：

```text
Cooldown /parabank/openaccount.htm until step 256 (reason=stuck_form_attempt_cap)
```

但沒有看到：

```text
StuckForm Handoff after exhausted submit attempts
```

所以目前需要承認：這次新增的 handoff 在 live 中還沒有足夠證據說它改善 coverage。

### 其他策略的觸發

Agilefant 的 invalid dynamic route guard 有觸發：

```text
Skip enqueue blocked navigation (invalid_dynamic_route:bad_query_value:backlogid)
-> /agilefant/editBacklog.action?backlogId=undefined
```

Agilefant 的 productive-family retry 有觸發：

```text
ProductiveSuppression Relaxed cooldown for /agilefant/editproduct.action
```

Parabank 的 productive retry 也有觸發：

```text
ProductiveSuppression Relaxed blacklisted for /parabank/openaccount.htm
ProductiveSuppression Relaxed cooldown for /parabank/billpay.htm
ProductiveSuppression Relaxed blacklisted for /parabank/requestloan.htm
```

Timeoff 的 weak fallback suppression 有觸發：

```text
created_object_fallback_suppressed:fallback_activation_weak_gain
-> /calendar/teamview
-> /users/?department=1
```

這些比較能支持一個較穩的結論：route-quality memory 與 productive suppression 是 live-active 的；新的 stuck-form handoff 還需要下一輪調整。

### 六 AUT 解讀

#### 4gaboards

這輪最正向的是 4gaboards。

六分鐘就到 line `35.64%`，距離參考 `38.5%` line 目標不遠。這表示前面幾天做的 modal / widget / materialized child context 修正確實沒有白做。

但這場時間太短，不能直接宣稱穩定超過目標。下一次應該跑 30+30 或至少 20 分鐘確認是否能破 `38.5%`。

#### Agilefant

Agilefant 仍是主要落後點。

這場最後一分鐘有明顯跳升：

- 約 step 93：line `20.27%`
- 約 step 94：line `26.43%`
- final：line `26.85%`

這表示 action-style / materialized target 方向是有價值的，但觸發太晚、吃得太短。問題不是「完全看不到動態物件」，而是看到了以後沒有足夠 activation urgency 把 local follow-up 快速吃完。

#### Parabank

Parabank branch 看起來高，但 line 仍低。log 顯示 `openaccount` / `requestloan` / `billpay` 都被 productive retry 放行過，問題比較像 prerequisite chain 沒有被確認完成。

下一步不應該靠 LLM 重新導向歷史，而是要 deterministic 地記：

- 哪個 workflow prerequisite 已完成；
- 哪個 transaction route 因前置不足失敗；
- 前置條件一旦成立，要允許一次 controlled retry。

#### Gadael

Gadael 仍然不理想。這場沒有 crash，但 branch 只有 `14.04%`。

這不是 stuck form 問題，而是 role/frontier 問題：高價值 route 沒有早點被 role-value 或 preserved frontier 喚醒。下一步應該回到 role signal repair，而不是把表單 handoff 再硬套上去。

#### Timeoff

Timeoff 六分鐘只有 line `34.58%` / branch `22.68%`，不能用來驗證歷史高點。

但它沒有提早終止，也有 suppression 擋掉弱 teamview/users loop。這輪只能說「短跑未見退化」，不能說「已回到 60%+」。

#### Realworld

Realworld 六分鐘 line `85.26%` / branch `73.03%`，是健康的。這代表目前 guard 沒有把 Realworld 的登入/表單主路徑打壞。

### 下一步建議

這輪之後我不建議再立刻加更多 frontier source。比較泛化、也比較像論文方法的下一刀是：

1. **Productive target activation urgency**
   - 當某個 materialized/action-style target 帶來 coverage 或 object evidence；
   - 在短 budget 內優先吃它的 local follow-up；
   - 再交給 cooling 判斷是否退出。
   - 這對 Agilefant 的 late jump 最直接，也可能幫 4gaboards 穩定破 `38.5%`。

2. **Prerequisite-aware retry ledger**
   - 針對 Parabank 這種 workflow prerequisite；
   - 不是看到 `requestloan` 失敗就無限重試；
   - 而是等 `openaccount` / account evidence 成立後，才允許一次 controlled retry。

3. **Role/frontier signal repair**
   - 針對 Gadael；
   - productive route / fallback outcome 應該能轉成 role-value signal；
   - role switch 後要立刻 activate preserved frontier。

4. **完整回歸**
   - 4gaboards：至少 20 分鐘，看能否穩定越過 `38.5%` line。
   - Timeoff：30+30 或 60 分鐘，確認是否回到 `60%+` branch。
   - Gadael：至少 15-30 分鐘，看 role repair 後是否回到近期 `23%+` branch，再往 `36%+` 追。

### 這輪結論

泛化性方面，這次沒有加入 AUT-specific URL hardcode；新增 handoff 是以 form stuck / attempt cap / workflow frontier 作為觸發條件。

但全面實驗的結果也提醒我們：不是所有瓶頸都能用同一個 stuck-form handoff 解決。

目前最可信的結論是：

- route-quality memory / productive suppression：live 有效，且跨 AUT 觸發。
- stuck-form exhaustion handoff：unit-level 成立，但 live 證據不足，需要調整觸發或 telemetry。
- 4gaboards：短跑接近目標，值得長跑確認。
- Agilefant：方向有訊號，但需要 productive activation urgency。
- Parabank：需要 prerequisite ledger。
- Gadael：需要 role/frontier repair。
