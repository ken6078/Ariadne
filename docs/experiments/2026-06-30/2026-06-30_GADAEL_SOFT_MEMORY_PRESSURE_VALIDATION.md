# Gadael Soft Memory Pressure Validation

日期：2026-06-30  
AUT：`gadael`  
設定：`role-value`  
目的：在 `memory_guard` 強制停機之前，先用演算法層的縮容機制壓低記憶體成長

---

## 1. 動機

先前的 `memory_guard` 比較像保險絲：

1. RSS 超線
2. 嘗試 `gc + malloc_trim`
3. 不行就 rebuild browser
4. 再不行就 terminate

這能保護機器，但不能回答一個更根本的問題：

> 演算法本身能不能在記憶體壓力出現時，先主動降載，而不是等到快爆了才停？

因此這次新增的是 **soft memory pressure throttling**。

---

## 2. 本次修改

在 [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:748) 附近新增：

- `enable_memory_pressure_throttling`
- `_memory_pressure_soft_ratio`
- `_memory_pressure_recover_ratio`
- `_memory_pressure_queue_budget`
- `_memory_pressure_structured_observer_max_elements`
- `_memory_pressure_recent_snapshot_limit`
- `_memory_pressure_todo_limit`
- `_memory_pressure_active`
- `_memory_pressure_last`

### 2.1 觸發邏輯

在正式進入 `memory_guard` rebuild / terminate 流程前，若 tree RSS 已達 soft ratio，就會先進入：

- `_apply_memory_pressure_throttling(...)`

位置：

- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:2493)
- [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py:2430)

### 2.2 soft mode 會做什麼

soft mode 主要做四件事：

1. 把 `_history_trim_every_steps` 強制降成 `1`
2. 把 `_structured_observer_max_elements` 降到較小值
3. 修剪 BFS queues、structured observer recent snapshots、workflow/todo/history buffers
4. 立刻做一次 `gc + malloc_trim`

也就是說：

> 先縮容、先減載、先回收，還壓不住才交給原本的 memory guard 緊急處理。

---

## 3. 單元測試

已補在：

- [tests/test_browser_error_recovery.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_browser_error_recovery.py:303)

重點新增測試：

- `test_memory_guard_soft_throttles_before_rebuild`

驗證：

1. 超過 soft threshold 時，不會直接 rebuild
2. queue / snapshots / todo / observer cap 會被壓縮
3. 若 soft throttling 後 RSS 已回到 guard limit 以下，run 可繼續

測試結果：

- `PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone pytest -q tests/test_browser_error_recovery.py`
  - `37 passed`

另確認：

- `PYTHONPATH=/home/maple/AgentOccam pytest -q tests/test_gadael_role_workflow_targets.py`
  - `45 passed`

---

## 4. Smoke 驗證

執行：

```bash
bash -lc "cd /home/maple/AgentOccam/aiguide_standalone && source /home/maple/AgentOccam/key.sh && /home/maple/AgentOccam/.venv/bin/python parallel_launcher.py --launch-mode sequential --profile role-value --rule-min 5 --planning-min 5 --deep-min 0 --max-steps 1200 --refresh-sec 30 --group-id smoke_gadael_family_handoff_20260630 gadael"
```

artifact：

- [results/20260630/gadael/20260630_0941_gadael_role-value](/home/maple/AgentOccam/aiguide_standalone/results/20260630/gadael/20260630_0941_gadael_role-value)

### 4.1 最終結果

- line coverage: `42.14%`
- branch coverage: `23.45%`
- termination: `shutdown_requested`

### 4.2 與前一輪 smoke 對照

前一輪 artifact：

- [20260630_0924_gadael_role-value_8m_40.0-21.7](/home/maple/AgentOccam/aiguide_standalone/results/20260630/gadael/20260630_0924_gadael_role-value_8m_40.0-21.7)

對照如下：

| run | line | branch | 結束型態 |
| --- | ---: | ---: | --- |
| 舊 smoke | `40.03%` | `21.68%` | `memory_guard` |
| 新 smoke | `42.14%` | `23.45%` | `shutdown_requested` |

### 4.3 關鍵觀察

1. 新版 short smoke 沒有再被 `memory_guard` 提前收掉。
2. 同樣 10 分鐘等級的 run，coverage 從約 `40.03%` 提高到 `42.14%`。
3. 這代表記憶體控制已不只是「保護機器」，而是開始真正影響探索壽命與 coverage。

---

## 5. 結論

本次可以保守主張：

1. Gadael 的記憶體控制從「硬停機導向」進一步變成「先縮容再求生」。
2. soft memory pressure throttling 已在 smoke 中展現正向效果。
3. 至少在短跑下，它讓 run 更有機會撐完整段時間，而不是先被 `memory_guard` 收掉。

但目前還不能直接宣稱：

1. 1 小時 run 已完全不會遇到記憶體壓力
2. 42% 已可穩定延伸到 47.53%

---

## 6. 下一步

下一輪 1 小時 `role-value` 正式驗證時，建議特別看：

1. 是否仍出現 `memory_guard` termination
2. 若不再被 `memory_guard` 提前打斷，coverage 能否越過 `42%` 平台
3. soft mode 之後，是否只是活得更久，還是能真的把多出來的時間轉成高價值 workflow coverage
