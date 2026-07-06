# Family 與 Workflow 機制摘要

本檔整理 repository 中與「family」與「workflow」相關的設計概念、運作機制、相關設定項與測試指引。主要來源：

- `aiguide_standalone/parallel_launcher.py`（CLI / GUI feature flags）
- `aiguide_standalone/main.py`（agent 端的 flag 讀取與行為開關）
- `aiguide_standalone/docs/NODEBB_STRATEGY_EVOLUTION_20260505.md`（設計脈絡與決策說明）
- `testtools/domclearer/plantree_executor.py`（action -> workflow 觸發流程）
- `testtools/domclearer/llm_interactive_plantree.py`（LLM-driven workflow）
- `aiguide_standalone/tests/*`（單元測試案例）

---

## 核心概念（摘要）

- Family（route family）
  - 定義：一組同屬同一 route pattern / URL 家族（例如 `/user/*`, `/admin/*`），用來做本地化探索判斷與排序。
  - 目的：在不靠原始碼的黑箱條件下（URL、DOM、submit 成功、line/branch gain 等），判斷是否對某個 family 深挖或廣擴。

- Family-Local Exploration Mode
  - 將每個 family 判成 `probe` / `deep` / `broad`，並根據局部統計（gain、submit、stall、similarity）決定 BFS / idle 排序與短期 focus。

- Family Value Score / Acquisition / Persistence
  - 為每個 family 計算連續分數（正向與反向訊號），用於 acquisition boost（提升高價值 family 的優先度）與 persistence window（短暫保留 focus）。

- Periodic Family Audit
  - 當 stall / revisit 達到門檻時，觸發一次全家族重評分：冷卻低收益 family、挑選 breakout candidate 並短暫給予 focus window。

- Action Failure Memory
  - 記錄最近失敗的 action/target/family，連續失敗會導致短期 cooldown，避免重覆踩壞路。

- Similarity Route Throttling
  - 暫時抑制高相似 route family 的過度探索，採 temporary cooldown 而非永久封鎖。

- Workflow Commitment Policy & Page-level Commitment
  - 改成對單一 workflow page（有 submit/save/create 意圖）做短期 commit（unfinished workflow queue），而非整個 family 永久承諾。
  - 若 workflow page 成功產生 post-submit success 或 business-target，會提升 family/子 URL 的 score；若變成 low-yield 則 release。

- Workflow Replay Guard
  - 防止 submit timeout / replay loop：escape 時清掉 pending submission，並對該 workflow family 加短暫 cooldown。

- LLM 結合
  - 有選項讓 LLM 作為 audit reviewer（`ENABLE_LLM_FAMILY_AUDIT_REVIEWER`），或以 2-step LLM workflow 產生 Plantree（見 `testtools/domclearer/llm_interactive_plantree.py`），再由 `plantree_executor.py` 做 mapping 驗證與 post-action workflow 觸發。

---

## 相關設定（env / CLI / GUI）

- 常見 environment 變數（由 launcher 設定並注入 agent process）
  - `ENABLE_FAMILY_LOCAL_EXPLORATION_MODE` （預設 on）
  - `ENABLE_PERIODIC_FAMILY_AUDIT` （預設 on）
  - `ENABLE_LLM_FAMILY_AUDIT_REVIEWER` （預設 off）
  - `ENABLE_WORKFLOW_COMMITMENT_POLICY` （預設 off）
  - 其它相關開關：`ENABLE_ACTION_FAILURE_MEMORY`, `ENABLE_SIMILARITY_ROUTE_THROTTLING`, `ENABLE_ADAPTIVE_EXPLORATION_PROFILE`, `ENABLE_STUCK_FORM_SUBMIT_GUARD`, `ENABLE_LARGE_FORM_SUBMIT_FIRST` 等。

- 在 CLI / GUI 的位置
  - 兩種啟動方式皆可設定：
    - CLI flags（見 `aiguide_standalone/parallel_launcher.py`，`--enable-workflow-commitment-policy` / `--disable-family-local-exploration-mode` 等）
    - GUI feature toggles（launcher GUI 在確認視窗會列出上述 feature 開關）

- 主要程式片段
  - launcher 在 `_make_common_env()` 會將布林選項轉為 env 並注入子 process（見 `aiguide_standalone/parallel_launcher.py`）
  - agent 端在啟動時會從環境讀取這些變數（見 `aiguide_standalone/main.py`，有 `os.environ.get(...).strip() in ("1","true","yes")` 的解析）

---

## 運作流程（簡述）

1. Launcher 建立 run 環境（env flags）並啟動 agent process（或 docker compose），同時可在 GUI 顯示目前啟用的 family/workflow 相關選項。
2. Agent 執行時根據開關啟用對應的策略：family-local 判斷、value score、failure memory、periodic audit、workflow commitment 等。
3. 當 agent 執行 action（例如 `plantree_executor.py` 的執行步驟）後，會觸發一輪 runner workflow（`run_crawler_and_clean.py`），重新收集 DOM、產生/更新 webmap 與 plantree，讓後續決策基於最新觀測。
4. 可選的 LLM 審閱/產生步驟會在必要時介入，提供 re-rank 或 plantree 建議（視 `ENABLE_LLM_FAMILY_AUDIT_REVIEWER` 與相關實驗開關而定）。

---

## 測試、驗證與實作注意事項

- 測試：
  - `aiguide_standalone/tests/test_parallel_launcher.py` 驗證 `_make_common_env()` 產生正確 env 值
  - `aiguide_standalone/tests/test_bfs_temac.py` 包含對 family flags 的測試場景
  - 另外有多個單元測試與 smoke run 用於驗證 pseudo-form 判別、family score 與 persistence 行為

- 驗證建議：
  - 用 CLI 先在小範圍（單一 AUT）做 short-run 確認 family_local fields 出現於 `agent_status.json`
  - 用兩組 AB 測試（有 / 無 `Similarity Route Throttling`、有 / 無 `Adaptive Exploration Profile`）觀察 `line/branch` 與 `pages/raw_states` 的差異
  - long-run（1 小時以上）用來驗證是否確實改善 coverage 與避免 replay loop

- 注意事項：
  - 家族（family）粒度的選擇會影響效果，過粗會混合高/低價值頁面；實作中採保守策略（短期 focus、temporary cooldown、不做永久封鎖）
  - Family Value Score 與 Persistence Window 皆為 heuristic，目前仍需要更多長跑驗證

---

## 重要參考檔案

- `aiguide_standalone/parallel_launcher.py` — CLI/GUI flags 與 `_make_common_env()`（env 注入）
- `aiguide_standalone/main.py` — agent 端讀取 flag 與行為開關
- `aiguide_standalone/docs/NODEBB_STRATEGY_EVOLUTION_20260505.md` — 設計脈絡、決策紀錄與多輪實驗觀察
- `testtools/domclearer/plantree_executor.py` — action 執行後觸發 runner workflow 的實作範例
- `testtools/domclearer/llm_interactive_plantree.py` — LLM-driven workflow 範例

---

若你要我把此檔案再精簡成快速 checklist、或把其中一個機制（例如 Family Value Score）擴寫為技術規格與數據欄位定義，我可以接著完成下一步。