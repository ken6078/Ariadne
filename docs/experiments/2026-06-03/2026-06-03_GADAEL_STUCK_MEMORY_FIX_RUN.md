# 2026-06-03 Gadael Stuck-Memory 修正與驗證

## 背景

這輪目標是修正 Gadael 在 role-value 設定下，卡住時雖然會把 admin 表單記成 stuck-memory，但第二階段 targeted window 不能有效使用這些記憶的問題。

上一輪主要失敗點：

| Run | 結果 | Stuck-memory window |
| --- | --- | --- |
| `20260603_2252_gadael_role-value_30m_13-13` | line `13.08%`, branch `13.00%` | `tasks_executed=2`, `tasks_unmatched=2`, coverage delta `0` |

根因不是 Gadael image 壞掉，而是我們產生的 stuck-memory action 含有 selector-like 描述，例如 `#department_name text field`。執行端會把它視為 locator，拒絕當作 semantic target，因此 grounding 失敗成 `action missing semantic target description`。

## 本輪修正

| 修正 | 目的 | 狀態 |
| --- | --- | --- |
| `selector_hint` | stuck-memory action 保留原始 selector，grounder 先用 live DOM 精準定位 | 已完成 |
| semantic label 清理 | `#department_name` 轉成 `department name text field`，避免被當 locator | 已完成 |
| select 類型保守化 | `#user_department` 不再被誤判成 USERNAME，也不填假 username | 已完成 |
| numeric radio 過濾 | `input[name="124"]` 這種無語意 radio 不再生成動作 | 已完成 |
| 空任務過濾 | 沒有可填值的 stuck-memory 不再記錄，例如 `/home` 空 submit 任務 | 已完成，但尚未跑完整 30 分鐘驗證 |

## 驗證

### 單元測試

```bash
python -m py_compile aiguide_standalone/main.py aiguide_standalone/strategies/temac.py
python -m pytest aiguide_standalone/tests/test_gadael_role_workflow_targets.py aiguide_standalone/tests/test_teacher_outcome_repeat_guard.py -q
```

結果：`29 passed`

### 30 分鐘驗證 Run

設定：

```bash
TIMEOUT_MIN=45 \
STUCK_VIRTUAL_ROLE_WINDOW_MIN_ELAPSED_SECONDS=1800 \
STUCK_VIRTUAL_ROLE_WINDOW_MIN_STALL_STEPS=6 \
STUCK_VIRTUAL_ROLE_WINDOW_BUDGET_SECONDS=180 \
STUCK_VIRTUAL_ROLE_WINDOW_STOP_ON_NO_GAIN=1 \
bash run_ablation.sh gadael role-value
```

結果目錄：

`results/20260603/gadael/20260603_2327_gadael_role-value_31m_15-14`

| 指標 | 數值 |
| --- | --- |
| Final line coverage | `15.34%` |
| Final branch coverage | `14.45%` |
| Covered lines | `1427 / 9305` |
| Covered branches | `418 / 2893` |
| Graph | `66 states`, `142 edges`, `16 payload edges` |
| Stuck-memory tasks recorded | `14` |
| Stuck-memory window | triggered at step `210`, elapsed `~1830s` |

Stuck-memory window summary:

| 指標 | 數值 |
| --- | --- |
| tasks generated | `8` |
| tasks ready | `8` |
| tasks executed | `3` |
| tasks productive | `3` |
| tasks unmatched | `0` |
| line delta | `0.0%` |
| branch delta | `0.0%` |
| stop reason | no coverage gain, stopped for diagnosis |

## 解讀

這次有明確修到原本的 grounding bug：`unmatched` 從上一輪的 `2/2` 變成 `0/3`，而且 executed tasks 都有實際 actions。也就是說 stuck-memory 任務現在能被 executor 吃進去。

但 coverage 沒有因 window 增加。原因看起來有兩層：

| 問題 | 證據 | 下一步 |
| --- | --- | --- |
| 前幾個 task navigation failed | invitation / user-edit 前 5 個 stuck tasks 被 skip | 讓 stuck-memory task 優先選「目前可回放/可導航」的 route，或在記錄時保存 replay path |
| meaningful change 不等於 coverage gain | department tasks `3 actions` 且 `meaningful_change`，但 line/branch delta `0` | outcome guard 需要把 coverage gain 與 state/form success 分開統計 |
| 無 fill value 任務仍曾被記錄 | `/home`、`/admin/users/:id` 出現 `fill_values={}` | 已加過濾，需下一輪確認 |

## 結論

這次不是最終提升版，但有把問題往前推進一層：

- 已修掉 stuck-memory action 被清洗/誤判造成的 `unmatched`。
- Gadael 30 分鐘結果從上一輪約 `13%` 回到 `15.34%`，但仍低於 ClawJax 約 `30%` 的目標。
- 目前 stuck-memory window 能執行，但還沒有證明能帶來 coverage gain。

下一個最值得做的是 **stuck-memory task 的 reachable ordering / replay path**：不要按記錄順序硬跑，而是先跑當前 graph 中最容易導航回去、且有 fill values 的 task。這會比再加更多 LLM 或更多 family 策略更直接。
