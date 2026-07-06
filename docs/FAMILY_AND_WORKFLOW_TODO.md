# Family 與 Workflow 機制 — Done / In-Progress / To-do

下列將目前 repository 中與 Family、Workflow 關聯的機制，依狀態分類（Done / In-Progress / To-do），並附上簡短說明與主要實作位置。

---

## Done（已完成 / 已實作）

- Family-Local Mode
  - 說明：對每個 route family 判定 `probe` / `deep` / `broad`，用以決定本地化探索策略（BFS / idle 排序、短期 focus）。
  - 主要實作：`aiguide_standalone/main.py`（flag）、`aiguide_standalone/parallel_launcher.py`（env / GUI）。

- Periodic Family Audit
  - 說明：在達到 stall/revisit 門檻時，做整體 family 重評分、挑選 breakout candidate、並對低收益 family 施加短暫 cooldown。
  - 主要實作：agent 端 family statistics 與 audit trigger。

- Family Value Scoring
  - 說明：根據黑箱訊號（post-submit success、line/branch gain、no-business-target 等）計算 family 連續分數，用於 acquisition 與 persistence。
  - 主要實作：family statistics aggregation。

- Action Failure Memory
  - 說明：記錄最近失敗的 action/target/family，連續失敗後進 cooldown，避免重覆踩壞路。
  - 主要實作：agent 的 failure memory 機制。

- Similarity Route Throttling
  - 說明：暫時抑制高相似 route family 的過度探索（temporary cooldown 而非永久封鎖）。

- Adaptive Exploration Profile
  - 說明：global profile（balanced / breadth-heavy / depth-heavy），自動調整 similarity throttling、BFS budget、idle batch size 等參數。

- Pseudo-form Deweighting
  - 說明：辨識 search/filter-like 的 pseudo-form，給予較低 actionability 分數以降低深挖優先度。

- Workflow Replay Guard
  - 說明：在 timeout / dead-end 情況清掉 pending submission，避免 payload replay 與 loop。

- Page-level Commitment
  - 說明：只對具體 workflow page（有 submit/save/create 意圖）做短期 commit（`unfinished workflow queue`），失敗時只 release 該 page instance。

- Input-Page Breakthrough Priority
  - 說明：覆蓋率停滯時，優先找尚未成功提交的 input page 作突破。

- State Abstraction / Near-Duplicate Filter
  - 說明：以 URL-agnostic abstraction signature 對近似頁做 representative sampling，減少 sibling link 擴張污染。

- Dead-end Blacklist
  - 說明：遇到長期無進展或 ABANDON 流程會將該 state/instance 標為 dead-end（`_dead_ends`），並在回溯/復原時避免短期重試。
  - 主要實作：`aiguide_standalone/main.py` (`_handle_abandon`, `_dead_ends`)、單元測試：`aiguide_standalone/tests/test_two_phase.py`。

- Strict Success Verification
  - 說明：post-submit 的嚴格驗證已實作，包含 DOM diff、error-scan 與 success-phrase 檢測；可做二次驗證（檢查提交值是否出現在後續頁面）。
  - 主要實作：`aiguide_standalone/strategies/testing.py`（`_isp_fill_and_submit`, `_detect_validation_error`, `_check_post_submit`）與 overlay / diff 工具。

- Coverage Format Conversion (基本已實作)
  - 說明：將 Xdebug payload 轉成 Istanbul 風格的 `s` / `b` 結構已存在（phpMyAdmin / Faveo adapters + 單元測試）。
  - 主要實作：`aiguide_standalone/docker/phpmyadmin/coverage_adapter.py`、`aiguide_standalone/docker/faveo/coverage_adapter.py`、單元測試 `aiguide_standalone/tests/test_php_coverage_adapter.py`。
  - Caveat：adapter 會把 branch→istanbul 的轉換做對，但仍有 branch-only 檔案被略過的情況（若無 `lines` 則不會把檔案加入結果），建議小改以保留 branch-only 記錄（見下方 Branch coverage 調查）。

---

## In-Progress（進行中）

- LLM Audit Reviewer
  - 說明：可選讓 LLM 做 stalled families 的 re-rank 或補判；目前為實驗性選項（`ENABLE_LLM_FAMILY_AUDIT_REVIEWER`）。
  - 位置：`testtools/domclearer/llm_interactive_plantree.py`（LLM-driven flow 範例）、agent 的 LLM-review hook（實驗中）。

- Skill Extraction Prototype
  - 說明：已存在將重複動作抽成可重用 skill 的 prototype，需要整合到 runtime 與驗證其恢復/重放正確性。
  - 位置：探索性實作分散在 `testtools/domclearer/plantree_executor.py` 與 agent 的 execution hooks（需確認具體模組）。

---

## To-do（待辦）

- UI: Total Lines
  - 任務：在 launcher/UI 與 logs 中新增 `total lines` 顯示，便於快速比較 runs。

- Date Format Adaptation
  - 任務：支援多種日期格式（自動偵測與格式化輸入），特別是有預設值的欄位需動態調整輸入格式。

- Java Projects Support
  - 任務：擴展測試範本到 Java 專案（例如 JFreeChart、Joda-Time），處理 format 變化與專案特性。

---

## Notes / Next Steps
- 若要我為每個待辦展開具體執行步驟（優先順序、估時與必要的測試），我可以逐項列出並更新任務追蹤。
- 檔案來源：`aiguide_standalone/parallel_launcher.py`, `aiguide_standalone/main.py`, `aiguide_standalone/docs/NODEBB_STRATEGY_EVOLUTION_20260505.md`, `testtools/domclearer/*`。

---

---

## Internal strategies — BFS / idle / shadow / rescue

- BFS (Breadth-First Search)
  - 角色：主動擴展新 frontier（候選 URL / link），以 `tiered BFS queue` 管理不同優先等級。
  - 行為要點：遵守 `family` budget、接受 family value boost（高分 family 的 sibling/child URL 提前排入 BFS tier1）、支援 enqueue / dequeue 策略可由 `Adaptive Exploration Profile` 調整。
  - 參數：`BFS family queue budget`、`enqueue thresholds`、`tier1/tier2` 分級。

- Idle
  - 角色：在主流程空閒時處理低優先候選（background prioritization），用於探索低成本或長尾候選。
  - 行為要點：使用 `idle batch size` 與 `idle element prioritization`，配合 `representative sampling` 避免 sibling link 爆炸。

- Shadow
  - 角色：低成本探測（non-invasive probes / read-only checks），用於快速驗證候選是否具備 workflow 潛力，而不污染主要執行狀態或大量消耗 budget。
  - 行為要點：通常不寫入主 graph／state，作為後續 deep 或 broad 決策的先行訊號。

- Rescue
  - 角色：當遇到 dead-end、timeout、或被 failure memory 拉回時，嘗試有限次數且具針對性的 recovery（例如清掉 pending submission、短暫 replay、或 LLM 幫助補判）
  - 行為要點：會尊重 failure memory 與 cooldown，避免無限重試；若 rescue 成功會更新 family value score 與 persistence window。

所有這些策略（BFS / idle / shadow / rescue）共用一套負回饋來源（failure memory、similarity / revisit signals、pseudo-form hits 等），以避免策略之間互相抵觸造成 oscillation。

## Workflow 去重（de-dup）與場景化處理

下列列出常見狀況與系統目前或建議的處理方式：

- 重複/完全相同頁面
  - 偵測：`normalized URL` + `abstraction signature`（URL-agnostic skeleton）相同。
  - 處理：視為同一 cluster，採 `representative sampling`；只把代表 URL 放入 BFS，其他類似 URL 設為低優先或 cold-storage。

- 近似頁面（near-duplicate, dynamic tokens / badges / timestamps）
  - 偵測：DOM skeleton 相同但大量動態 noise（badge、時間、token）。
  - 處理：state dedup hardening（忽略已知 noise patterns），以互動元素集合與 form fingerprint 為主，減少誤判新 state。

- replay / submit loop
  - 偵測：相同 payload / same submit flow 重覆導致回到相同或相似 state 並反覆失敗。
  - 處理：`Workflow Replay Guard`：清掉 pending submission、對該 workflow family 加短暫 cooldown、並視需要把該具體 page 放入 blacklist（或 mark 為 low-yield）。

- pseudo-form 被誤判為真 workflow
  - 偵測：form 欄位都是 search/filter-like，或 ISP Planner 回報 `No business-logic targets`。
  - 處理：`Pseudo-form Deweighting`：降低 actionability，避免 Adaptive Profile 因為大量 pseudo-form 而誤判 depth-heavy；若後續出現 post-submit success 才升回高優先。

- 部分成功 / ambiguous submit
  - 偵測：submit 後畫面沒有明確 success indicator，但有輕微 DOM 變化或非結構性變化。
  - 處理：若為嚴格驗證的 workflow，啟用 `Strict Success Verification`：檢查提交值是否出現在下一頁面（例如輸入 `andy` 應能在下一頁找到 `andy` 的資料）；若仍不確定，將該 instance 交由 LLM 補判（可視成本限制為 fallback）。

- branch / coverage-only 差異
  - 偵測：coverage adapter 回傳有 branch hits 但沒有 line hits，或 coverage 數據格式與 pipeline 不一致。
  - 處理：不要因為沒有 line hits 就忽略該檔案（應保留 branch-only 記錄），並在 coverage pipeline 中做額外核查與合併步驟（見下方 Branch coverage 調查）。

以上規則均以保守為主：採 temporary cooldown、代表性 sampling 與短期 focus window，而非永久封鎖，避免誤殺仍有潛力的 corridor。

## Branch coverage 蒐集：初步調查與建議

發現點（代碼位置）：
- Coverage adapter: `aiguide_standalone/docker/phpmyadmin/coverage_adapter.py`、`aiguide_standalone/docker/faveo/coverage_adapter.py`
- Unit tests: `aiguide_standalone/tests/test_php_coverage_adapter.py`

潛在問題（由程式閱讀得出）：
1. Adapter 目前只在 `statements` 非空時把檔案加入結果：若某檔案沒有 `lines`（只有 function/branch hit），會被忽略，造成 branch-only 檔案遺失。
   - 建議：改為當 `branches` 非空時也加入 result（即使 `s` 為空），以保留 branch-only 資料供後端合併與計算。
2. `s`（statements）在 adapter 中以「連續 index（0,1,2..）」表示，而非直接使用原始行號。
   - 影響：若下游工具或 UI 依賴 statementMap（原行號映射）來渲染，會產生對應錯誤或顯示偏差。
   - 建議：產生 `statementMap`（原始行號 -> statement id）或在轉換流程中保留 line→statement 的映射，便於準確回溯。
3. Branch key 格式混用（數字 id 與 `function:branch`）—需確認後端 consumer 能正確解析與合併不同格式的 branch key。

調查步驟（可由 CI / 本地執行驗證）：
1. 執行單元測試：
```bash
pytest aiguide_standalone/tests/test_php_coverage_adapter.py -q
```
   - 若測試通過，代表基本轉換邏輯符合目前預期的例子；仍要用真實 collector payload 進一步驗證。
2. 啟動 coverage adapter（以 Faveo / phpMyAdmin 範例）並直接查詢 endpoint：
```bash
# 啟動 adapter（或直接從容器內執行）
curl http://localhost:8081/coverage/object | jq .
```
   - 檢查回傳 JSON 是否包含 `s` / `b` 欄位，以及是否有 branch-only 的檔案被漏掉。
3. 若有 branch-only 檔案被漏掉，修改 adapter 的 `xdebug_to_istanbul()`：在 `if statements:` 判斷前加入 `if branch_map:` 的分支，確保 branch-only 檔案也被加入 result。
4. 如果 UI 端顯示錯誤的行號或 branch 匯總，考慮在轉換階段產生 `statementMap` 與 `branchMap`（原始位置映射），或改用保留原始行號的輸出格式。

短期建議：先跑測試與直接取回 adapter 的 `/coverage/object`，以觀察真實 payload；若 reproducible，優先修掉 adapter 不加入 branch-only 檔案的問題。

---

_Last updated: 2026-05-11_
