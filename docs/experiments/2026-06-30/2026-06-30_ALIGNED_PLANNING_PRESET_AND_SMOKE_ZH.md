# Aligned Planning 消融設定與 Timeoff Smoke 驗證

日期：2026-06-30

## 目的

新增第六個 `aligned-planning` 消融按鈕，用來隔離評估受限 LLM 規劃執行層。此 preset 以 `role-value` 為基礎，不啟用 supervisor、verified probe、欄位分類、LLM 表單填值或 LLM diagnostic。

## 實作範圍

`aligned-planning` 額外啟用：

- coverage task planning 與 task filter
- 純導航 task 排除
- live observed widget inventory
- observer-ID action grounding
- action-type compatibility check
- 弱 grounding 拒絕
- 最多 6 步短程 micro planning
- grounding 失敗後最多 1 次修復
- opportunity trigger 與 timed planning fallback
- planning-only LLM backend 初始化

執行層沿用既有 Playwright page 與 structured observer，不建立第二套瀏覽器或 DOM state store。

## 測試

精準測試結果：

- preset、GUI、CLI 與 shell 接線：`4 passed, 9 subtests passed`
- live widget planning、grounding 與 repair：`5 passed`
- planning-only backend 初始化：通過

較大測試集合結果為 `291 passed, 19 subtests passed, 1 failed`。唯一失敗是既有 Gadael 記憶體測試仍期待 `2600 MB`，但目前保守 runtime 設定是 `2200 MB`；本次未放寬該門檻。

## Live 驗證過程

### Smoke A：phase 接線檢查

Artifact：`results/20260630/timeoff/20260630_2238_timeoff_aligned-planning`

- 單一 AUT、sequential、5 分鐘 rule + 5 分鐘 planning
- final：`50.22%` line / `40.83%` branch
- timed planning 正確觸發
- 因 backend 尚未獨立初始化，使用 deterministic fallback
- fallback 注入 4 個 workflow targets
- 正常以 `shutdown_requested` 結束

此 run 證明 phase fallback 接線成立，但不能作為 LLM 執行證據。

### Smoke B：planning-only backend 與 grounded execution

Artifact：`results/20260630/timeoff/20260630_2251_timeoff_aligned-planning`

- 單一 AUT、sequential、2 分鐘 rule + 3 分鐘 planning
- backend：OpenAI `gpt-4o`
- generated tasks：5
- filtered navigation-only tasks：1
- ready/executed tasks：4 / 4
- productive meaningful-change tasks：2
- unmatched tasks：2
- targeted-window line delta：`0.000%`
- targeted-window branch delta：`0.000%`
- final：`40.51%` line / `30.89%` branch
- 正常以 `shutdown_requested` 結束

兩個 productive tasks 分別執行 6 與 5 個 live-planned actions。兩個 unmatched tasks 在找不到相符 widget 時安全 abort，沒有使用虛構 selector。

## 記憶體

Smoke B 的 memory samples 顯示：

- agent 主程序峰值 RSS 約 `255 MB`
- browser child RSS 約 `116 MB`
- 未觸發 memory guard
- run 結束後程序正常退出

此結果只支持短跑沒有明顯記憶體異常，不能推論 Gadael 一小時 run 已安全。

## 結論

目前可以宣稱：

1. 第六個消融按鈕已完整接到 GUI、CLI 與 shell profile。
2. planning-only backend、task generation、task filter、live micro planner 與安全 abort 已有 live trigger 證據。
3. deterministic fallback 在 LLM 不可用時仍可運作。

目前不能宣稱：

1. `aligned-planning` 已改善 coverage。
2. 短跑中的 meaningful state change 等同 coverage gain。
3. Timeoff 已在此 preset 下重新達到 `60.30%`。

下一步應以單一 Timeoff 執行正式 30+30 比較，並與相同條件的 `role-value` 對照 targeted-window delta、productive ratio、unmatched ratio、最終 coverage 與 RSS 峰值。
