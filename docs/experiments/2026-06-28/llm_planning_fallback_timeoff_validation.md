# 2026-06-28 LLM planning fallback 與 Timeoff 單 AUT 驗證

## 背景

前一輪 30+30 Timeoff live 顯示：

- `targeted_logic.executed=true`
- `tasks_generated=0`
- `tasks_executed=0`
- `reason=timed_targeted_logic`

也就是 planning window 有被觸發，但沒有產生可執行 task。這不能算 LLM planning 帶來 coverage；真正 live 有證據的是 workflow/productive target activation。

## 本次改動

1. `main.py`
   - `_run_pre_deep_logic_stage` 在 LLM backend 不可用、或 targeted task window 回傳 `tasks_generated=0` 時，不再只留下空 summary。
   - 新增 `_pre_deep_logic_zero_task_fallback`：
     - 先用 `_prime_plateau_workflow_targets(..., bypass_stall_gate=True)` 注入 grounded workflow targets。
     - 若沒有 target，再退到 `_run_deterministic_history_rescue`。
   - summary 新增：
     - `fallback_kind`
     - `fallback_reason`
     - `fallback_injected`
     - `llm_unavailable`
   - agent status 的 `targeted_logic` 區塊也會輸出上述 fallback 欄位，方便 30+30 live 判讀。

2. `main.py`
   - plateau/productive target candidate 增加低價值 target filter。
   - 目前會拒絕：
     - `webcal:` scheme
     - `/feed`, `/feeds`, `/rss`, `/sitemap`, `/backup`, `/export`, `/download`, `/print`
     - `.csv`, `.ics`, `.rss`
     - `as-csv=1`, `format=csv`, `export=csv`
   - diagnostics 會記錄：
     - `rejected.low_value_target`
     - `top_rejected[].reason=low_value_target`

3. `main.py`
   - productive suppression 對 `repeated_success_message` / `repeated_error_message` / `repeated_sticky_message` 增加一個高分 productive evidence 的額外 retry budget。
   - 目的：避免 Timeoff/Gadael 晚段高價值 workflow target 被 repeated-message blacklist 永久鎖住。

4. `tests/test_bfs_temac.py`
   - 新增低價值 document/feed target 過濾測試。
   - 新增 repeated-message suppression 額外 retry 測試。
   - 新增 pre-deep logic zero-task fallback 測試。
   - 新增 no-LLM fallback 測試。

## Unit 驗證

Command:

```bash
PYTHONPATH=/home/maple/AgentOccam /home/maple/AgentOccam/.venv/bin/python -m pytest aiguide_standalone/tests/test_bfs_temac.py -k "plateau_workflow_targets or productive_suppression or pre_deep_logic"
```

Result:

```text
15 passed, 226 deselected
```

## Live smoke 驗證，一次一個 AUT

AUT: `timeoff`

Command:

```bash
cd /home/maple/AgentOccam/aiguide_standalone
source /home/maple/AgentOccam/key.sh
/home/maple/AgentOccam/.venv/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 5 \
  --planning-min 5 \
  --deep-min 0 \
  --max-steps 800 \
  --refresh-sec 20 \
  --group-id verify_llm_planning_fallback_timeoff_20260628 \
  timeoff
```

Run:

- Result dir: `results/20260628/timeoff/20260628_2359_timeoff_role-value`
- Launcher log: `parallel_runs/verify_llm_planning_fallback_timeoff_20260628/timeoff.log`
- Exit code: `0`
- Duration: about 10 minutes
- Final monitor coverage: `line=46.15%`, `branch=33.30%`
- Final output `coverage.json` summary: `line=48.41%`, `branch=35.33%`

Important live evidence:

- At step 43 / around 5:15:
  - `targeted_logic.executed=true`
  - `tasks_generated=0`
  - `reason=timed_targeted_logic`
  - `plateau_workflow_targets.last.reason=timed_targeted_logic:llm_unavailable`
  - `plateau_workflow_targets.last.injected=4`
  - injected targets:
    - `http://localhost:3001/users/edit/1/schedule`
    - `http://localhost:3001/users/edit/1/absences`
    - `http://localhost:3001/users/edit/1`
    - `http://localhost:3001/users?department=1`
- After fallback, coverage jumped from about `34.03/22.68` to `40.40/29.25` by 5:40.
- Later diagnostics confirmed low-value filtering:
  - `rejected.low_value_target=1`
  - rejected `http://localhost:3001/calendar/feeds`
  - reason `low_value_target`, detail `document_segment`
- Memory/resource observation:
  - main agent RSS stayed roughly 136-142 MB for most of the run, with final emergency-save sample around 236 MB.
  - no live evidence of memory-induced hang in this single AUT smoke.

## 判讀

這次 smoke 不是 30+30 覆蓋率目標驗證；它驗證的是本次改動是否解掉「planning window 空轉」。

結論：有 live 證據。當 targeted task window 仍然 `tasks_generated=0` 時，現在會把 grounded workflow targets 注入 BFS，不再只有 `executed=true` 的空 summary。

另外，低價值 feed target filter 有 live 命中，`calendar/feeds` 被拒絕，沒有進入 selected targets。

## 下一步

正式性能驗證仍要一次一個 AUT 跑，建議順序：

1. Timeoff：完整 `30min algorithm + 30min planning`，確認是否仍能達到或超過 `60.30%`，並追蹤 planning fallback 是否在 30 分鐘點注入。
2. Gadael：完整 `30+30`，確認是否穩定達到 `45%+`，並觀察 repeated-message suppression relaxation 是否避免晚段卡住。
3. Agilefant：完整 `30+30`，看 productive target activation 是否更早碰到高價值 target。
4. Parabank / 4gaBoards / Realworld：同樣單 AUT 分開跑，避免記憶體壓力混入結果。

