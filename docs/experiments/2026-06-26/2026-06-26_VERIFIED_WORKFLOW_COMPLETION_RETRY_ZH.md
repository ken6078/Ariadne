# 2026-06-26 Verified Workflow Completion Retry 實作與驗證

## 目標

這一輪要處理的是前一階段留下的問題：

- 有些 workflow 看起來已經產生局部進展，例如 coverage gain 或新 widget。
- 但系統沒有看到真正的新物件、detail route 或 object evidence。
- 這時如果馬上 cooling/blacklist，可能會太早放棄一條其實只差最後 submit/save/next 的 chain。

因此本輪實作 `Verified Workflow Completion Retry`。

核心想法是：

> 只在 create-like workflow 已經有局部成功訊號、但缺少 object confirmation 時，允許一次有 budget 的 completion retry；retry 必須點擊精準的完成控件，且後續必須看到 coverage、URL、materialized target 或 object evidence 才算成功。

這比單純的 `productive-family probation retry` 更保守，因為它不是看到 family productive 就放行，而是要求「前一步像 create workflow」且「現場有可驗證 completion control」。

## 實作內容

### 1. 新增可關閉的策略開關

位置：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:652)
- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:1030)

新增設定：

- `ENABLE_VERIFIED_WORKFLOW_COMPLETION_RETRY=1`
- `WORKFLOW_COMPLETION_RETRY_MAX_ATTEMPTS=1`
- `WORKFLOW_COMPLETION_RETRY_COOLDOWN_STEPS=60`

預設開啟，但每個 create-like pending entry 最多只補跑一次。

### 2. CRUD pending 過期時嘗試補一次 completion retry

位置：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:6542)
- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:6606)
- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:7021)

只有以下 expire reason 會進入 retry gate：

- `workflow_widget_without_object`
- `coverage_gain_without_object`

以下情況不會 retry：

- `weak_success_no_object`
- `navigation_selector_no_object`
- global settings/profile/about 類 noise route
- 現場沒有精準 completion control

retry 會被放進既有的 `workflow_widget_todos`，原因標成：

- `verified_workflow_completion_retry`

這樣可以複用原本 widget continuation 的排程與 cooldown，不新增另一套 frontier。

### 3. completion retry 的成功條件更嚴格

位置：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:7695)

一般 widget todo 看到新 widget 可能算 strong useful。

但 completion retry 不同，它必須看到至少一種強證據：

- line / branch coverage gain
- URL gain
- materialized target
- object evidence count
- DOM object delta

如果只有新 widget，會標成：

- `completion_retry_no_strong_gain`

並套用較長 cooldown，避免同一個假 completion 一直被重試。

### 4. 補上 selector precision guard

第一版驗證時發現 Realworld 有一次 false-positive：

- retry 被排到 `div:nth-of-type(2) > div:nth-of-type(3)`
- 該元素文字包含整段 onboarding 文案與 `NEXT`
- 它不是精準 button，而是大容器

因此第二刀補上 precision filter：

- 實際 `button` / `input` 可以作為 completion control
- 短文字 `role=button/menuitem/tab` 可以作為 fallback
- 長文案的大容器不可以作為 completion retry target

這避免 modal/shell/text container 被誤當成完成按鈕。

## 單元測試

位置：

- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py:6462)

新增/覆蓋測試重點：

- `workflow_widget_without_object` 會排入 `verified_workflow_completion_retry`
- `navigation_selector_no_object` 不會排入 retry
- broad text container 不會被選為 completion target，會優先選真正 button
- completion retry 失敗會標成 `completion_retry_no_strong_gain`

驗證：

```text
pytest aiguide_standalone/tests/test_bfs_temac.py -k "WorkflowObjectEvidence or workflow_widget_todo"
8 passed

py_compile main.py test_bfs_temac.py
passed
```

## 第一輪 5 分鐘多 AUT 驗證

命令：

```bash
python aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 --planning-min 0 --deep-min 0 \
  --max-steps 140 \
  --refresh-sec 30 \
  --group-id verify_workflow_completion_retry_5m_20260626 \
  timeoff realworld 4gaboards gadael parabank agilefant
```

結果：

| AUT | Step | Line | Branch | Termination |
| --- | ---: | ---: | ---: | --- |
| Timeoff | 50 | 37.58 | 25.10 | shutdown_requested |
| Realworld | 35 | 85.26 | 72.93 | shutdown_requested |
| 4gaboards | 11 | 31.88 | 24.29 | shutdown_requested |
| Gadael | 10 | 25.32 | 13.95 | shutdown_requested |
| Parabank | 140 | 18.79 | 58.45 | max_steps_exhausted |
| Agilefant | 64 | 16.77 | 55.37 | shutdown_requested |

觀察：

- 6 個 AUT 都 exit 0，沒有 launcher/agent crash。
- 4gaboards 仍回到 31% line coverage 以上，沒有被新策略打壞。
- Realworld 觸發 1 次 retry，但 selector 是大容器，這暴露出第一版 precision 不夠。

第一輪的重要失敗紀錄：

```text
realworld retry:
selector = div:nth-of-type(2) > div:nth-of-type(3)
text = Get Started with Real World App ... LOGOUT NEXT
```

這不是好 selector，所以不能把第一輪 retry 視為成功。

## 第二輪 3 分鐘 precision smoke

修掉 broad-container false-positive 後，再跑一輪較短 smoke。

命令：

```bash
python aiguide_standalone/parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 3 --planning-min 0 --deep-min 0 \
  --max-steps 100 \
  --refresh-sec 30 \
  --group-id verify_workflow_completion_retry_precision_3m_20260626 \
  timeoff realworld 4gaboards gadael parabank agilefant
```

結果：

| AUT | Step | Line | Branch | Retry enqueued | No candidate | Termination |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Timeoff | 29 | 33.02 | 23.84 | 0 | 0 | shutdown_requested |
| Realworld | 19 | 85.23 | 72.93 | 0 | 3 | shutdown_requested |
| 4gaboards | 8 | 31.65 | 23.96 | 0 | 2 | shutdown_requested |
| Gadael | 6 | 24.98 | 13.60 | 0 | 0 | shutdown_requested |
| Parabank | 97 | 17.42 | 57.95 | 0 | 2 | shutdown_requested |
| Agilefant | 42 | 16.65 | 55.34 | 0 | 5 | shutdown_requested |

第二輪重點：

- 6 個 AUT 都 exit 0。
- Realworld 不再產生 broad-container retry。
- 4gaboards 3 分鐘仍達到 line 31.65 / branch 23.96。
- 多數候選被標成 `completion_retry_no_candidate_step`，代表 guard 變保守後，沒有找到合格 completion control。

## 解讀

### 這次有做對的地方

1. 策略已接到 CRUD pending / widget todo / cooldown 系統中。
2. 它不是 AUT-specific hardcode，而是依據 outcome evidence 與現場 completion control 判斷。
3. 第一輪抓到 false-positive，第二輪修掉後沒有再亂排 retry。
4. 兩輪多 AUT 都沒有造成 early crash 或明顯 coverage regression。

### 這次還不能宣稱 coverage 有提升

第二輪 precision guard 後，沒有任何 AUT 真正 enqueue retry。

這代表目前策略是安全的，但短跑還沒證明它能帶來新 coverage。

比較合理的結論是：

> Verified completion retry 現在是一個安全的 fallback guard，但還不是已驗證能提升 coverage 的主策略。

### 為什麼沒有觸發

目前最常見原因是：

- workflow pending 已經過期
- expire reason 是 `coverage_gain_without_object` 或 `workflow_widget_without_object`
- 但當下 structured observer 沒有找到精準 completion control

這可能有兩種解釋：

1. 確實沒有可補跑的 completion button，所以不 retry 是正確的。
2. completion button 曾經出現過，但到 CRUD expire 時已經不在當前 snapshot。

第二點比較值得後續追。

## 下一步建議

下一刀不應該再放寬 selector。

比較泛化且安全的方向是：

1. 在 workflow outcome 當下保存短期 `completion_candidate_snapshot`
2. CRUD pending expire 時，除了看當前 snapshot，也看最近 2-3 個 structured observer snapshots
3. 只有 candidate 在同一 source URL / same modal context 內出現過，才允許 retry
4. retry 前先 navigate/restore 到 source URL，再確認 selector 仍可見

這樣可以解決「button 曾經出現過，但 expire 時已經不在畫面上」的問題，同時不放寬到亂點 shell/container。

## Artifacts

5 分鐘第一輪：

- [Timeoff](/home/maple/AgentOccam/aiguide_standalone/results/20260626/timeoff/20260626_0803_timeoff_role-value)
- [Realworld](/home/maple/AgentOccam/aiguide_standalone/results/20260626/realworld/20260626_0808_realworld_role-value_5m_85.3-72.9)
- [4gaboards](/home/maple/AgentOccam/aiguide_standalone/results/20260626/4gaboards/20260626_0814_4gaboards_role-value_5m_31.9-24.3)
- [Gadael](/home/maple/AgentOccam/aiguide_standalone/results/20260626/gadael/20260626_0819_gadael_role-value)
- [Parabank](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_0825_parabank_role-value_4m_18.8-58.4)
- [Agilefant](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_0831_agilefant_role-value)

3 分鐘 precision smoke：

- [Timeoff](/home/maple/AgentOccam/aiguide_standalone/results/20260626/timeoff/20260626_0838_timeoff_role-value)
- [Realworld](/home/maple/AgentOccam/aiguide_standalone/results/20260626/realworld/20260626_0841_realworld_role-value_3m_85.2-72.9)
- [4gaboards](/home/maple/AgentOccam/aiguide_standalone/results/20260626/4gaboards/20260626_0845_4gaboards_role-value_3m_31.7-24.0)
- [Gadael](/home/maple/AgentOccam/aiguide_standalone/results/20260626/gadael/20260626_0848_gadael_role-value)
- [Parabank](/home/maple/AgentOccam/aiguide_standalone/results/20260626/parabank/20260626_0852_parabank_role-value_3m_17.4-58.0)
- [Agilefant](/home/maple/AgentOccam/aiguide_standalone/results/20260626/agilefant/20260626_0857_agilefant_role-value_3m_16.6-55.3)
