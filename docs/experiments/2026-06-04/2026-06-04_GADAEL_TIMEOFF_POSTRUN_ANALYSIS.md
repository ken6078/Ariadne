# 2026-06-04 Gadael / TimeOff Post-run Analysis

## 最新結果

| AUT | Run | Line | Branch | 觀察 |
| --- | --- | ---: | ---: | --- |
| TimeOff | `20260604_1950_timeoff_guided-lite` | 63.31% | 49.81% | 已恢復，且高於前一輪 guided-lite |
| Gadael | `20260604_1950_gadael_guided-lite` | 16.95% | 15.90% | 小幅優於 custom，但仍卡在 17% 左右 |
| Gadael | `20260604_0509_gadael_custom` | 16.84% | 14.79% | 與 guided-lite 接近 |
| Gadael | `20260604_0051_gadael_role-value_15m_14-13` | 14.24% | 13.45% | stuck-memory window 有啟動，但 grounding/表單依賴失敗 |

## TimeOff 判斷

TimeOff 這輪不差，已經回到甚至超過前次穩定結果：

- 30m: 54.71%
- 45m: 61.38%
- 60m: 63.31%

因此目前不建議針對 TimeOff 再打開更多 LLM / rescue 類功能。`guided-lite` 是比較好的穩定基線。

## Gadael 主要問題

### 1. LLM ISP catalog 對 hash-route 不敏感

最新 Gadael 的 `llm_isp_catalog.json` 顯示：

- `pages_recorded=1`
- page key 被折成 `http://localhost:3201`

但實際 Gadael 是 hash-router，真實路由在 `#/admin/...`。這代表 LLM ISP planner 看不到大部分 form pages，後段 ISP planning 幾乎無法產生有效計畫。

已修正：

- `LLMISPPlanner._norm_url()` 改用共用 `normalize_url()`，保留 SPA hash route。
- 新增測試 `test_llm_isp_planner_preserves_spa_hash_routes`。

### 2. Page-wide validation 被錯綁成欄位錯誤

Gadael department form 多次出現：

```text
At least one manager must confirm approval step
```

舊邏輯把這段同時記到：

- `#department_name`
- `#department_minActiveUsers`
- `select:nth-of-type(1)`

並分類成 `TOO_SHORT`，導致 SubmitBlock 反覆阻止提交。這不是欄位長度問題，而是流程依賴/角色依賴問題。

已修正：

- 新增 page-wide validation classifier。
- `approval step` / `manager must confirm` / duplicate key / permission 類訊息不再寫入欄位級 ConstraintMemory。
- 新增測試 `test_page_wide_validation_messages_are_not_field_constraints`。

### 3. 後段仍繞在 rights / rightrule lifecycle

最新 Gadael 後段大量時間在：

- `/admin/rights/...`
- `/admin/rightrule-edit?right=...`
- `/admin/rightrenewal-edit?right=...`

其中許多 workflow outcome 只有 state/url gain，coverage gain 很低。這表示需要更強的「依賴式 workflow template」：建立 right 後，應把 right id 帶入 rightrule / rightrenewal，再 commit，而不是單純重複打開 detail/edit 頁。

## 下一輪建議

Gadael 建議跑：

```bash
bash run_ablation.sh gadael role-value
```

並確認：

- `llm_isp_catalog.json` 的 `pages_recorded` 是否大於 1。
- `page_index` 是否保留 `#/admin/user-edit`、`#/admin/invitation-edit`、`#/admin/right-edit`。
- department approval 訊息是否變成 `page-wide validation`，不再造成 SubmitBlock 反覆列三個欄位。
- 若 stuck-memory window 開啟，task actions 不應包含不可見 optional toggle。

## 下一個可修點

若下一輪仍停在 17% 附近，優先做：

1. Gadael right-family dependency template：`right-edit -> rights/:id -> rightrule-edit?right=:id -> commit`。
2. Invitation duplicate recovery：遇到 duplicate email 時強制改用 fresh email，而不是把該頁冷卻掉。
3. Department approval dependency：如果看到 `manager must confirm approval step`，優先生成/切換 manager-like motivation 或選擇 manager approval option，而不是改文字欄位。

