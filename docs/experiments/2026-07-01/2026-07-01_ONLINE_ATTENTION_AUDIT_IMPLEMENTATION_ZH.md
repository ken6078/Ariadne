# 2026-07-01 Online Attention Audit 實作紀錄

日期：2026-07-01  
主題：將 LLM 從「後半段獨立 planning phase」改成「背景定期注意力審核器」

---

## 1. 動機

這次調整的核心不是再做一個更長的 task planner，而是回應目前 `Timeoff` 暴露出的問題：

1. LLM 容易把注意力集中在已經看見的單一路徑上，例如同一個 family 的深挖。
2. 真正沒被吃到的常常是：
   - 尚未發現的頁面邊緣
   - 已可見但尚未被優先處理的連結
   - 當前 family 內仍有 action surface，但 agent 太快跳走
3. `30+30` 的硬切 phase 會讓策略形狀突然改變，也讓 fallback 與 LLM 任務彼此干擾。

因此，這次改法改成：

- `rule-based` 仍主導探索與執行
- LLM 不直接接管成第二階段 executor
- LLM 改成背景定期做 `attention audit`
- audit 的輸出只影響 `frontier / family focus / deprioritization`

---

## 2. 這次實作了什麼

### 2.1 新增 `online-attention` 消融 preset

目的：

- 保留 `role-value` 的結構式主幹
- 關閉獨立 targeted planning 視窗
- 改成啟用背景 `online attention audit`

行為特性：

- `LLM_PLANNING=1`：只用來初始化 LLM backend
- `ENABLE_PRE_DEEP_LOGIC=0`：不再跑獨立 planning stage
- `ENABLE_ONLINE_ATTENTION_AUDIT=1`
- GUI key ablation 預設改成：
  - `rule_min=60`
  - `planning_min=0`
  - `deep_min=0`

### 2.2 新增背景 attention audit 機制

新增主流程元件：

- `_maybe_run_online_attention_audit(...)`
- `_online_attention_audit_trigger(...)`
- `_online_attention_collect_candidates(...)`
- `_apply_online_attention_adjustments(...)`
- `_online_attention_route_adjustment_score(...)`

設計原則：

1. 只在條件成立時觸發，不每步都問 LLM。
2. 只允許 LLM 從「已提供的 candidate URLs / families」中選擇。
3. 不允許 LLM 直接生成操作序列。
4. 只透過 rule engine 可理解的方式生效：
   - URL boost
   - family boost
   - family penalty
   - current-family local focus

### 2.3 觸發條件

目前實作的 trigger 來源：

- 距離上次 audit 已過一段時間
- 新增 states 達門檻
- 新增 unique URLs 達門檻
- coverage stall 達門檻

目前預設值：

- `ONLINE_ATTENTION_AUDIT_MIN_STEP=12`
- `ONLINE_ATTENTION_AUDIT_INTERVAL_SECONDS=120`
- `ONLINE_ATTENTION_AUDIT_MIN_NEW_STATES=40`
- `ONLINE_ATTENTION_AUDIT_MIN_NEW_URLS=8`
- `ONLINE_ATTENTION_AUDIT_STALL_STEPS=25`

### 2.4 LLM 看到的候選集合

attention audit 不看整個世界，而是看一個壓縮後的候選集合：

1. 目前頁面上可見的同源連結
2. 既有 BFS frontier URLs
3. graph frontier hints
4. knowledge routes 中尚未訪問的 routes
5. candidate families
   - current family
   - candidate URL 對應 family
   - graph 中 productive / dead-end / high-visit families

### 2.5 LLM 可以輸出的內容

限定 JSON 結構：

```json
{
  "boost_urls": [{"url": "...", "reason": "..."}],
  "boost_families": [{"family": "...", "reason": "..."}],
  "deprioritize_families": [{"family": "...", "reason": "..."}],
  "summary": "..."
}
```

而且只接受「候選清單裡本來就存在」的 URL / family。

### 2.6 Rule engine 如何套用 audit 結果

#### boost URL

- 寫入 `_online_attention_url_boosts`
- 清掉該 URL 的 actionability / similarity 壓力
- 直接 requeue 到 `BFS tier1`

#### boost family

- 寫入 `_online_attention_family_boosts`
- 若為目前 family，設定 `_family_local_focus`
- 若有 representative URL，requeue 到 `BFS tier1`

#### deprioritize family

- 寫入 `_online_attention_family_penalties`
- 不做 hard suppress，只做 ranking penalty

### 2.7 Frontier ranking 已接上 attention adjustment

`_frontier_url_rank(...)` 現在會加上：

- exact URL boost
- family boost
- family penalty

也就是說 attention audit 並不是另一條平行執行器，而是回到既有 frontier scoring 迴路裡。

### 2.8 追加：mutation-aware / prerequisite-aware revisit 直接併入 `online-attention`

為了避免再拆一輪獨立實驗流程，這次把「前提條件滿足後應允許重訪」直接併入既有 `online-attention`。

核心想法：

1. 有些頁面雖然之前去過，但世界狀態已經改變，例如：
   - 新增成功後的 list / detail / edit
   - prerequisite 已滿足後原本 blocked 的 route
2. 這類頁面不應被單純視為「已訪問就沒價值」。
3. LLM 可以幫忙判斷哪些重訪值得做，但前提是候選集合本身必須先帶有 mutation/prerequisite evidence。

這次新增的 evidence 來源：

- `created_object_contexts`
- `created_object_context_fallback_targets`
- `workflow_todos`
  - 特別是 `state_transition_revisit`
  - `prerequisite_route_reached`
  - `workflow_prerequisite`
- `workflow_prerequisite_followup_windows`

新的行為：

1. `online-attention` 會把上述 route / family 直接加入 audit candidate 集合。
2. 這些 candidate 即使 `visited=true`，仍可因 mutation evidence 被保留。
3. 若自上次 audit 以來出現新的 mutation/prerequisite evidence，會提早以 `mutation_evidence` 觸發一次 audit。
4. prompt 會明確告訴 LLM：
   - 「已訪問 route 也可能因 create/update/prerequisite 而值得重訪」

換句話說，`online-attention` 現在不只會找「還沒看到的邊」，也會找「看過但已被世界狀態改變而值得再看的邊」。

### 2.9 追加：same-family repeated boost decay + post-mutation novelty bias

在第一輪 `online-attention` live 結果裡，雖然前段確實比較快摸到高價值邊，但中後段也出現另一個問題：

- 同一個 family / URL 被反覆 boost
- mutation evidence 用完後，attention 還是容易黏在同一族頁面上
- 導致中後段 coverage 成長變慢

因此這次又補了兩個保守控制：

1. `same-family repeated boost decay`
   - 讀取最近數次 audit history
   - 統計最近常被 boost 的 URL / family
   - 若同一個 family/URL 已被連續多次 boost，下一次再 boost 時自動降低 bonus

2. `post-mutation novelty bias`
   - 當前 audit 若沒有 fresh mutation evidence
   - candidate ranking 會比較偏向：
     - 未訪問 URL
     - 非 queued URL
     - visible / graph frontier / knowledge route 類的新邊
   - 反過來，對於最近一直被 boost 的已訪問 family，會加重 repeat penalty

這表示現在 `online-attention` 的策略是：

- 有 fresh mutation 時：允許 revisit，保守追打
- 沒有 fresh mutation 時：逐步把注意力讓回新邊與新 family

---

## 3. 可觀測性

### 3.1 新增 agent status 欄位

`agent_status.json` 新增：

- `online_attention.enabled`
- `online_attention.audits`
- `online_attention.last`
- `online_attention.active_url_boosts`
- `online_attention.active_family_boosts`
- `online_attention.active_family_penalties`

### 3.2 新增 log 檔

新增：

- `logs/online_attention_audit_history.json`

可用來確認：

1. audit 有沒有真的觸發
2. 是因為 `time / state_growth / url_growth / coverage_stall` 哪個原因觸發
3. LLM 實際 boost 了哪些 URL / family
4. 有沒有把注意力放到原本沒被優先處理的邊上

---

## 4. 這次改到的檔案

- `aiguide_standalone/main.py`
- `aiguide_standalone/launcher.py`
- `aiguide_standalone/parallel_launcher.py`
- `aiguide_standalone/run_ablation.sh`
- `aiguide_standalone/tests/test_bfs_temac.py`
- `aiguide_standalone/tests/test_parallel_launcher.py`

---

## 5. 驗證狀態

### 已完成

1. 單元測試
   - `test_bfs_temac.py -k 'online_attention or pre_deep_logic'`
   - `test_parallel_launcher.py -k 'online_attention or guided_comparison_presets_are_available or role_value_key_ablation_gui_overrides_use_current_sequential_budget'`

其中 `online_attention` 測試現在也涵蓋：

- stall 觸發 audit
- mutation evidence 觸發 audit
- created/prerequisite revisit 候選是否進入 candidate list

2. 靜態檢查
   - `python -m py_compile` 通過
   - `bash -n run_ablation.sh` 通過
   - `git diff --check` 通過

### 尚未完成

- 尚未做 live AUT 驗證
- 因此目前只能宣稱：
  - **實作已接好**
  - **單元與靜態檢查通過**
- 不能宣稱：
  - `Timeoff` 已改善 coverage
  - `online-attention` 已證明比 `aligned-planning` 更好
  - `mutation-aware revisit` 已被 live coverage 證明有效

---

## 6. 建議的第一個 live 驗證

優先 AUT：

- `Timeoff`

理由：

1. 目前最明確的問題就是邊緣發現不足
2. 相比 `Gadael`，記憶體風險較低
3. 能直接觀察是否比 `aligned-planning` 更早吃到高價值 route

建議觀察：

1. `online_attention_audit_history.json` 是否定期出現事件
2. 是否有 boost 到：
   - 未訪問 visible links
   - graph frontier hints
   - 當前 family 的 local follow-up
3. coverage 在中前段是否比目前版本更早成長
4. 是否減少「只盯單一路徑 absence family」的現象

---

## 7. 目前最保守的研究結論

這次改動的研究定位應該寫成：

> 我們新增了一個 online attention audit 機制，將 LLM 從獨立後期 planning phase 轉為背景式 frontier/family 注意力校正器。該機制目前已完成實作與單元驗證，但尚未有 live coverage 改善證據。

這樣的寫法最誠實，也最方便後續接實驗結果。
