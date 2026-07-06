# AIGuide Standalone — 系統架構說明

> **文件版本**: 2026-04-27  
> **定位**: AIGuide Standalone 的實作架構、技術棧、資料流與結果輸出說明  
> **備註**: 本文件以目前 `main.py`、`launcher.py` 與 `results/` 行為為準；精確行數、測試數與最佳覆蓋率會隨版本變動

---

## 目錄

1. [系統概述](#1-系統概述)
2. [目錄結構](#2-目錄結構)
3. [主入口 — `main.py` 與 `AgentContext`](#3-主入口--mainpy-與-agentcontext)
4. [三態狀態機 (3-State Machine)](#4-三態狀態機-3-state-machine)
5. [每步資料流 (Step Data Flow)](#5-每步資料流-step-data-flow)
6. [核心模組 — `core/`](#6-核心模組--core)
7. [基礎設施 — `infrastructure/`](#7-基礎設施--infrastructure)
8. [策略模組 — `strategies/`](#8-策略模組--strategies)
9. [代理框架 — `agent_framework/`](#9-代理框架--agent_framework)
10. [WebGraph 演進範例](#10-webgraph-演進範例)
11. [PlanTree 演進範例](#11-plantree-演進範例)
12. [覆蓋率追蹤系統](#12-覆蓋率追蹤系統)
13. [LLM 整合與因果推論](#13-llm-整合與因果推論)
14. [環境變數完整參照表](#14-環境變數完整參照表)
15. [執行腳本流程](#15-執行腳本流程)
16. [四部曲深度特性 (4-Part Deep Features)](#16-四部曲深度特性-4-part-deep-features)
17. [DeepAudit 六階段分支爆破系統](#17-deepaudit-六階段分支爆破系統)

---

## 1. 系統概述

AIGuide Standalone 是一個**頁面無關 (page-agnostic)** 的自動化 Web 測試代理。它使用
Playwright 操作瀏覽器，以**規則引擎優先、LLM 診斷備援**的策略探索任意 Web 應用程式 (AUT)。

### 設計哲學

- **規則優先**：約 95% 的操作由確定性規則完成（分類頁面、填表、導航、ISP 測試）
- **LLM 備援**：僅當規則引擎連續失敗 ≥ 2 輪後，才切換到 LLM 進行因果診斷
- **圖記憶體**：WebGraph 記錄所有頁面狀態與轉移，避免重覆探索
- **覆蓋率驅動**：監控 Istanbul line/branch coverage，偵測停滯後切換深層互動模式

### 1.1 技術棧總覽

| 類別 | 目前使用技術 | 角色 |
|------|-------------|------|
| 執行語言 | Python 3 | Agent 主程式、Launcher、coverage 整理、測試 |
| 瀏覽器自動化 | Playwright (`sync_api`) | 操作瀏覽器、截圖、抓取 DOM 與互動 |
| GUI Launcher | Tkinter + Pillow | 啟動 AUT / agent、attach 既有 run、顯示 coverage 與 graph |
| 容器化 | Docker / Docker Compose | 啟動各 AUT 與 coverage-instrumented 映像 |
| LLM 後端 | OpenAI / Gemini | 表單填寫、分類、診斷、因果修復備援 |
| JS 覆蓋率 | Istanbul / nyc-style JSON | Node/JS AUT 的 line / branch coverage |
| Java 覆蓋率 | JaCoCo | Spring PetClinic 類型 AUT 的 coverage 來源 |
| PHP 覆蓋率 | Xdebug + adapter 轉 Istanbul 形狀 | phpMyAdmin / Faveo 的 line / branch coverage |
| 輸出格式 | JSON / PNG / log text | status、coverage、graph、screenshot、執行紀錄 |

### 1.2 端到端執行架構

系統可以拆成四個層次：

1. `launcher.py`
   啟動 AUT、組裝環境變數、啟動 agent，並讀取 `results/latest*` 下的 coverage 與狀態。
2. `main.py`
   單一主控迴圈，負責 perceive → decide → act → observe → persist。
3. AUT + coverage container
   各目標站台跑在 Docker 內，並暴露對應 coverage 來源，例如 Istanbul endpoint、JaCoCo、Xdebug adapter。
4. `results/`
   所有可觀測輸出都落盤到結果目錄，供 launcher、分析腳本與人工檢查使用。

### 1.3 關鍵資料流

一次 run 的主要資料流如下：

1. Launcher 選定 AUT 與 feature flags，透過 shell script 啟動 agent。
2. `main.py` 建立 `AgentContext`、browser driver、perceptor、graph/coverage tracker。
3. 每一步 agent 先感知頁面，再由規則引擎或 LLM 診斷決定下一個動作。
4. 動作執行後同步更新 WebGraph、PlanTree、coverage tracker、截圖與日誌。
5. AUT coverage 由對應 collector 拉回，統一整理成 `coverage.json` 與 `coverage_history.json`。
6. Launcher 透過 `agent_status.json`、`coverage.json`、圖檔與 alias 目錄即時顯示進度。

### 1.4 結果目錄與 Alias

目前 `results/` 不只有時間戳目錄，還有穩定 alias 方便 launcher 與 IDE 追最新結果：

- `results/YYYYMMDD_HHMM_<aut>/`
- `results/YYYYMMDD_HHMM_<aut>_<duration>_<line-branch>/`
- `results/latest`
- `results/latest_<aut>`

`latest` 與 `latest_<aut>` 會指向最近一次成功同步的 run；launcher 也會優先從這些 alias 與實際 results 目錄讀取 `coverage.json`、`coverage_history.json`、`agent_status.json`、`plantree.png`、`webgraph.png`。

### 高層架構

```
┌─────────────────────────────────────────────────────────────────┐
│                        main.py: run()                           │
│                                                                 │
│  ┌──────────┐   ┌────────────┐   ┌───────────┐   ┌──────────┐ │
│  │ Perceive │ → │ 3-State SM │ → │ Strategies│ → │  Update  │ │
│  │ (感知)   │   │ (決策)     │   │ (執行)    │   │ (記憶)   │ │
│  └──────────┘   └────────────┘   └───────────┘   └──────────┘ │
│       ↑                                                 │       │
│       └─────────── Playwright Browser ←─────────────────┘       │
└────────────────────────────┬────────────────────────────────────┘
                             │
                    ┌────────▼────────┐
                    │ Docker AUT      │
                    │ (Istanbul 插樁) │
                    └─────────────────┘
```

---

## 2. 目錄結構

```
aiguide_standalone/
├── main.py                          # 主控迴圈 — AgentContext, state machine, step loop
├── launcher.py                      # Tkinter launcher — AUT 啟動 / attach / coverage dashboard
├── run_aiguide_python.sh            # 執行腳本 — Docker + Agent + Coverage 收集
├── ARCHITECTURE.md                  # 本文件
│
├── core/                            # 核心決策模組 (7 檔案)
│   ├── agent_logic.py               #   AgentLoopContext, 每步推論邏輯 (297 行)
│   ├── browser_driver.py            #   PageSnapshot, DiffVerdict, BrowserSnapshotDriver (438 行)
│   ├── classifiers.py               #   CRUD 意圖分類, URL 正規化, 跳過模式 (128 行)
│   ├── input_strategy.py            #   InputStrategyManager, FieldConstraintMemory (484 行)
│   ├── llm_service.py               #   OpenAI/Gemini 後端, LLMFormService (581 行)
│   ├── prompt_generator.py          #   build_diagnostic_prompt — 因果推論提示詞 (157 行)
│   ├── sitemap.py                   #   GraphManager, SitemapStateNode, 指紋比對 (333 行)
│   ├── overlay.py                   #   彈窗偵測與清除 (317 行)
│   └── logging.py                   #   日誌工具 (13 行)
│
├── infrastructure/                  # 基礎設施層
│   ├── browser_drivers.py           #   PlaywrightDriver — Playwright sync_api 封裝 (338 行)
│   └── dependency_injector.py       #   DependencyInjector — 建構 AppRuntime (140 行)
│
├── strategies/                      # 策略執行層 (6 檔案)
│   ├── form_ops.py                  #   表單填寫管線 — LLM → ISM → ResourcePool (700 行)
│   ├── testing.py                   #   _handle_generic_form, ISP 負測試 (721 行)
│   ├── exploration.py               #   連結探索, idle 互動 (558 行)
│   ├── recovery.py                  #   憑證因果搜尋, 錯誤修正迴圈 (335 行)
│   ├── controls.py                  #   checkbox/radio 交互測試 (297 行)
│   └── identity.py                  #   登入/註冊身份策略 (113 行)
│
├── agent_framework/                 # 代理框架層 (12 檔案)
│   ├── core.py                      #   PlanningNode, FormField, InteractiveElement, DirectedGraph (818 行)
│   ├── page_perception.py           #   PagePerceptor — 頁面分類+欄位辨識 (344 行)
│   ├── credential_store.py          #   CredentialStore — JSON 持久化憑證 (112 行)
│   ├── error_correction.py          #   ErrorCorrectionEngine — 針對性修正+消融探測 (277 行)
│   ├── resource_injector.py         #   SyntheticDataGenerator — ISP 合成資料 (596 行)
│   ├── coverage_tracker.py          #   CoverageTracker — 觀察者模式覆蓋率 (255 行)
│   ├── blackbox_coverage.py         #   BlackBoxCoverageTracker — 狀態/邊覆蓋 (288 行)
│   ├── line_branch_coverage.py      #   LineBranchCoverageSnapshot — Istanbul 行/分支 (151 行)
│   ├── fuzzy_matcher.py             #   FuzzyMatcher — Levenshtein 模糊匹配 (60 行)
│   ├── semantic_viewport.py         #   SemanticResourceViewport — 資源上下文 (327 行)
│   └── playwright_auditor.py        #   PlaywrightAuditor — 瀏覽器審計器 (453 行)
│
├── tests/                           # 單元測試 (28 檔案, 427 tests)
│
├── docs/
│   └── 3state_machine_flowchart.md  # 三態狀態機 Mermaid 流程圖
│
└── results/                         # 每次執行結果與 latest alias
    ├── latest -> ...                #   最近一次 run 的 alias
    ├── latest_<aut> -> ...          #   某個 AUT 的最近一次 run alias
    └── YYYYMMDD_HHMM_<aut>/
        ├── logs/                    #   run_python.log, coverage.json, coverage_history.json, agent_status.json
        ├── webgraph/                #   site_map.json
        ├── plantree/                #   plan_tree.json
        └── screenshot/              #   步驟截圖 (*.png)
```

**總程式碼量**: ~15,000 行 (不含測試)

---

## 3. 主入口 — `main.py` 與 `AgentContext`

### `AgentContext` — 所有可變狀態集中管理

`AgentContext` 是一個 `@dataclass`，包含 **~60 欄位**，分為 8 大類別：

#### 3.1 核心依賴

| 欄位 | 型別 | 說明 |
|------|------|------|
| `runtime` | `AppRuntime` | 包含 `browser` (PlaywrightDriver) + `site_map` (DirectedGraph) |
| `perceptor` | `PagePerceptor` | 頁面感知器 |
| `cred_store` | `CredentialStore` | 憑證儲存 |
| `viewport` | `SemanticResourceViewport` | 語義資源視窗 |
| `matcher` | `FuzzyMatcher` | 欄位模糊匹配 |
| `generator` | `SyntheticDataGenerator` | ISP 合成資料產生器 |

#### 3.2 執行參數

| 欄位 | 型別 | 預設 | 說明 |
|------|------|------|------|
| `aut_name` | `str` | env `AUT_NAME` | AUT 識別名稱 |
| `aut_url` | `str` | env `AUT_ROOT_URL` | AUT 根 URL |
| `max_steps` | `int` | 25 | 最大步數 |
| `results_dir` | `str` | auto | `results/YYYY_MM_DD_HHMM/` |

#### 3.3 探索追蹤

| 欄位 | 型別 | 說明 |
|------|------|------|
| `_filled_states` | `set` | 已填表的 ui_hash 集合 |
| `_visited_links` | `set` | 已導航的正規化 URL |
| `_interacted_url_selectors` | `set` | idle mode 已互動的 `"url\|selector"` |
| `_explored_nav` | `set` | 已標記 EXPLORED 的導航 |
| `_dead_ends` | `set` | 標記為 DEAD_END 的 ui_hash |

#### 3.4 消融開關 (Ablation Switches)

所有開關預設 ON (`"1"`)，可透過環境變數關閉：

| 開關 | 環境變數 | 控制功能 |
|------|---------|---------|
| `enable_isp` | `ENABLE_ISP` | ISP 負面測試 |
| `enable_graph_memory` | `ENABLE_GRAPH_MEMORY` | WebGraph payload 重播 |
| `enable_error_correction` | `ENABLE_ERROR_CORRECTION` | 錯誤修正引擎 |
| `enable_coverage_stall` | `ENABLE_COVERAGE_STALL` | 覆蓋率停滯偵測 |
| `enable_input_awareness` | `ENABLE_INPUT_AWARENESS` | DOM diff / SnapshotDriver |
| `enable_multi_section` | `ENABLE_MULTI_SECTION` | 多區段表單處理 |
| `enable_control_testing` | `ENABLE_CONTROL_TESTING` | checkbox/radio 測試 |
| `enable_plantree` | `ENABLE_PLANTREE` | PlanTree 持久化 |
| `enable_llm_diagnostic` | `ENABLE_LLM_DIAGNOSTIC` | LLM 診斷推論器 |
| `enable_scoped_diff` | `ENABLE_SCOPED_DIFF` | 逐欄位 scoped diff |
| `enable_error_scan` | `ENABLE_ERROR_SCAN` | 錯誤容器掃描 |

#### 3.5 三態狀態機欄位

| 欄位 | 型別 | 說明 |
|------|------|------|
| `_sm_phase` | `str` | 當前階段: `"RULE"` / `"LLM_DIAGNOSIS"` / `"ABANDON"` |
| `_sm_llm_attempt_count` | `int` | 當前障礙的 LLM 嘗試次數 (最多 2) |
| `_sm_llm_trigger` | `str` | LLM 觸發原因 |
| `_sm_failure_history` | `List[Dict]` | LLM 失敗歷史 (注入提示詞) |
| `_sm_consecutive_same_url` | `int` | 連續同 URL 計數器 |
| `_sm_last_url` | `str` | 上一步 URL |
| `_sm_rule_fail_count` | `int` | 規則引擎在當前狀態的提交失敗次數 |
| `_sm_rule_fail_state` | `str` | 失敗計數所屬的狀態 hash |
| `_sm_rule_fail_log` | `List[Dict]` | 規則失敗詳情 (注入 LLM 因果推論) |

#### 3.6 覆蓋率追蹤

| 欄位 | 型別 | 說明 |
|------|------|------|
| `_coverage_stall_count` | `int` | 連續零覆蓋率增長步數 |
| `_last_coverage_pct` | `float` | 上次記錄的覆蓋率 |
| `_deep_interaction_mode` | `bool` | 深層互動模式 (覆蓋率停滯後啟動) |

#### 3.7 ISP 追蹤

| 欄位 | 型別 | 說明 |
|------|------|------|
| `_isp_tested_states` | `set` | ISP 負面測試完成的 ui_hash |
| `_isp_negative_results` | `Dict[str, List]` | `ui_hash → [negative test results]` |
| `_last_fill_payload` | `Dict[str, str]` | 最近填表的 payload |

#### 3.8 其他

| 欄位 | 說明 |
|------|------|
| `plan` / `_plan_history` | PlanTree 資料與歷史 |
| `_error_engine` | ErrorCorrectionEngine 實例 |
| `_loop_ctx` | AgentLoopContext (core 模組) |
| `_recent_actions` | 最近 N 步的動作描述 (供 LLM 上下文) |

---

## 4. 三態狀態機 (3-State Machine)

Agent 的決策核心是一個反應式三態狀態機，取代原始的兩階段策略。

### 狀態定義

```python
class _SMPhase(str, Enum):
    RULE           = "RULE"            # 確定性規則引擎
    LLM_DIAGNOSIS  = "LLM_DIAGNOSIS"   # LLM 因果診斷
    ABANDON        = "ABANDON"          # 放棄當前障礙
```

### 全域常數

| 常數 | 值 | 說明 |
|------|---|------|
| `_SM_MAX_LLM_ATTEMPTS` | 2 | LLM 最多嘗試次數 |
| `_SM_SAME_URL_TRIGGER` | 3 | 連續同 URL 步數觸發 LLM |
| `_SM_RULE_FAIL_THRESHOLD` | 2 (可調 env) | 規則引擎提交失敗 ≥ N 輪才允許 LLM |
| `_STALL_THRESHOLD` | 8 | 覆蓋率停滯 N 步後切換深層互動 |
| `_EARLY_TERMINATION_STALL_STEPS` | 50 (可調 env) | 長期停滯 → 提前終止 |

### 狀態轉移圖

```
                    ┌─────────────────────────────────────┐
                    │            ① RULE 階段             │
                    │  (確定性規則引擎 — 登入/填表/探索)  │
                    └──────────────┬────────────────------┘
                                   │
                    ┌──────────────▼──────────────┐
                    │      觸發條件檢查            │
                    │ (a) INPUT_ERROR 連續出現     │
                    │ (b) 同 URL ≥ 3 步           │
                    │ (c) Toast 錯誤訊息          │
                    └──────────┬──────────────────┘
                               │
                    ┌──────────▼──────────────┐      NO
                    │ Rule Fail ≥ Threshold?  │ ──────────→ 繼續 RULE
                    │ (規則至少失敗 2 輪)      │
                    └──────────┬──────────────┘
                               │ YES
                    ┌──────────▼──────────────────────────┐
                    │         ② LLM_DIAGNOSIS 階段       │
                    │  gather context → diagnostic prompt  │
                    │  → execute_llm_plan (最多 2 次)     │
                    └──────────────┬──────────────────────┘
                                   │
                         ┌─────────▼────────┐
                         │ 成功解決障礙？    │
                         ├── YES → 回到 RULE │
                         ├── NO  → 嘗試 < 2? → 重試 LLM
                         └── NO, 嘗試 ≥ 2 ──┐
                                             │
                    ┌────────────────────────▼────────────┐
                    │          ③ ABANDON 階段            │
                    │  回退到 _sm_last_normal_url          │
                    │  記入 dead_ends → 繼續探索其他路徑   │
                    └────────────────────────────────────┘
```

### 關鍵函式

| 函式 | 說明 |
|------|------|
| `_check_llm_triggers(ctx, p)` | 檢查是否滿足 LLM 觸發條件 |
| `_run_llm_diagnosis_step(ctx, p, state)` | 蒐集上下文 → 呼叫 LLM → 執行計畫 |
| `_gather_llm_context(ctx, p, state)` | 構建 LLM 輸入：URL、HTML 片段、可見欄位、錯誤訊息、失敗歷史 |
| `_execute_llm_plan(ctx, plan)` | 解析 LLM 回應的 actions 並逐一執行 |
| `_handle_abandon(ctx)` | 回退 + 標記 dead_end |

### 防止過早切換到 LLM

規則引擎的憑證恢復鏈（嘗試已知密碼 → 註冊新帳號 → 重試）在第一次 INPUT_ERROR
時就會被 `_check_llm_triggers` 偵測到。為防止在規則引擎完成重試前就切換到 LLM：

```
Rule Fail Gate:
  if ctx._sm_rule_fail_count < _SM_RULE_FAIL_THRESHOLD:
      return  # 不觸發 LLM — 規則引擎仍在嘗試
```

每次規則引擎在同一狀態 (`_sm_rule_fail_state`) 完成一輪提交但偵測到驗證錯誤，
`_sm_rule_fail_count` +1 並記錄失敗詳情到 `_sm_rule_fail_log`。

當 `_sm_rule_fail_count ≥ _SM_RULE_FAIL_THRESHOLD` 且其他觸發條件滿足時，
才切換到 `LLM_DIAGNOSIS`，並將 `_sm_rule_fail_log` 注入 LLM 提示詞作為因果推論材料。

---

## 5. 每步資料流 (Step Data Flow)

每一步 (`step`) 的完整資料流：

```
┌─ Step N ──────────────────────────────────────────────────────────────┐
│                                                                       │
│  1. OBSERVE                                                           │
│     browser.observe_state()                                           │
│     → { url, html, visible_text, DOM }                                │
│                                                                       │
│  2. PERCEIVE                                                          │
│     perceptor.perceive(state)                                         │
│     → Perception { page_type, form_fields[], error_signals[],         │
│                     success_signals[], links[], register_link }        │
│                                                                       │
│  3. FINGERPRINT & SITEMAP                                             │
│     get_fingerprint(html, url) → 16-char SHA256                       │
│     graph_manager.visit_state(fingerprint, url, ...)                  │
│     graph_manager.register_actions(fingerprint, elements)             │
│                                                                       │
│  4. COVERAGE CHECK                                                    │
│     Istanbul HTTP → line_pct, branch_pct                              │
│     Δcoverage == 0 ? → _coverage_stall_count++                        │
│     stall ≥ 8 → _deep_interaction_mode = True                        │
│     stall ≥ 50 → Early Termination                                   │
│                                                                       │
│  5. DECIDE (3-State Machine)                                          │
│     ┌─ RULE phase:                                                    │
│     │   _reason_and_act(ctx, perception, state)                       │
│     │   → 根據 page_type 選擇策略:                                    │
│     │     LOGIN_FORM → identity (登入/註冊)                           │
│     │     REGISTER_FORM / GENERIC_FORM → testing (填表+ISP)          │
│     │     CONTENT_PAGE / DASHBOARD → exploration (導航)               │
│     │   → Rule fail? → _sm_rule_fail_count++                          │
│     │                                                                 │
│     ├─ LLM_DIAGNOSIS phase:                                           │
│     │   _gather_llm_context → _run_llm_diagnosis_step                 │
│     │   → diagnose_reactive → primary + alternatives                  │
│     │   → _execute_llm_plan(plan)                                     │
│     │                                                                 │
│     └─ ABANDON phase:                                                 │
│         _handle_abandon → backtrack + mark dead_end                   │
│                                                                       │
│  6. POST-ACTION                                                       │
│     screenshot → results/screenshot/step_{N}.png                      │
│     _persist_graph() → results/webgraph/site_map.json                 │
│     _save_plan_tree() → results/plantree/plan_tree.json               │
│     _sm_consecutive_same_url tracking                                 │
│                                                                       │
│  7. TERMINATION CHECK                                                 │
│     "DONE" / "FATAL" → graceful shutdown                              │
│     SIGTERM handler → save coverage, graph, plantree                  │
└───────────────────────────────────────────────────────────────────────┘
```

---

## 6. 核心模組 — `core/`

### 6.1 `sitemap.py` — WebGraph 圖記憶體

這是 Agent 的持久化頁面狀態記憶。

#### 指紋計算

```python
def get_fingerprint(html: str, url: str) -> str:
    """
    1. 用 _TagStructureCollector (HTMLParser) 提取 tag 結構 (跳過 script/style/svg)
    2. 過濾動態內容: ISO 時間戳、CSRF token、hex ID、session ID
    3. SHA-256(tag_structure + normalized_url)[:16]
    """
```

**設計原理**: 兩個頁面如果 HTML 標籤結構相同且 URL 相同，即視為同一狀態，
即使 DOM 中有動態時間戳或 CSRF token 改變也不影響。

#### 資料結構

```python
@dataclass
class PageAction:
    selector: str               # CSS selector
    action_type: str            # "click", "fill", "select"
    label: str                  # 按鈕/連結文字
    crud_intent: str            # CREATE/READ/UPDATE/DELETE/UNKNOWN
    tried: bool = False         # 是否已嘗試
    result_fingerprint: str = ""  # 執行後到達的狀態指紋

@dataclass
class SitemapStateNode:
    fingerprint: str            # 16-char SHA256
    url: str
    actions: List[PageAction]   # 此頁面上的所有可互動元素
    visit_count: int = 0
    page_title: str = ""
    has_form: bool = False
    dead_end: bool = False

@dataclass
class SitemapEdge:
    from_fp: str                # 起始狀態指紋
    to_fp: str                  # 目標狀態指紋
    action_selector: str        # 觸發轉移的 selector
    action_type: str            # "click", "submit", "navigate"
    is_loopback: bool = False   # 自環 (回到同一頁面)
    payload: Dict[str, str] = field(default_factory=dict)  # 表單提交資料
```

#### GraphManager API

```python
class GraphManager:
    nodes: Dict[str, SitemapStateNode]  # fingerprint → node
    edges: List[SitemapEdge]

    def visit_state(fp, url, title, has_form) → SitemapStateNode
    def add_edge(from_fp, to_fp, selector, action_type, is_loopback, payload)
    def register_actions(fp, elements: List[dict])
    def get_untried_actions(fp) → List[PageAction]
    def mark_element_interacted(fp, selector, result_fp)
    def shortest_path(from_fp, to_fp) → List[SitemapEdge]  # BFS
    def save_to_file(path) / load_from_file(path)          # JSON 持久化
```

### 6.2 `browser_driver.py` — 瀏覽器抽象與 Diff

```python
@dataclass(frozen=True)
class PageSnapshot:
    url: str
    html: str
    text_content: str
    visible_text_node_count: int

class DiffVerdict(str, Enum):
    SUCCESS_NAVIGATED    = "SUCCESS_NAVIGATED"    # URL 改變 → 導航成功
    SUCCESS_CONTENT_CHANGE = "SUCCESS_CONTENT_CHANGE"  # 同 URL 但 DOM 顯著變化
    FAILED_WITH_ERROR    = "FAILED_WITH_ERROR"    # 出現錯誤訊息
    INPUT_CONTINUE       = "INPUT_CONTINUE"       # 仍在填表中 (無顯著變化)
    INPUT_ERROR          = "INPUT_ERROR"          # 輸入驗證失敗
```

`BrowserSnapshotDriver` 提供:
- `take_snapshot()` → `PageSnapshot`
- `execute_action_with_diff(action)` → `(DiffVerdict, before, after)`
- `scan_error_containers()` → 掃描 `.alert-danger`, `.is-invalid`, `[aria-invalid]` 等

**常數**: `_SETTLE_DELAY_MS=1500`, `_INPUT_SETTLE_DELAY_MS=300`, `_CONTENT_CHANGE_THRESHOLD=100`

### 6.3 `classifiers.py` — CRUD 意圖分類

```python
_CREATE_PATTERNS = ["add", "create", "new", "register", ...]
_READ_PATTERNS   = ["view", "list", "show", "detail", ...]
_UPDATE_PATTERNS = ["edit", "update", "modify", "save", ...]
_DELETE_PATTERNS = ["delete", "remove", "cancel", "revoke", ...]

_SKIP_LINK_PATTERNS = ["logout", "log out", "sign out", "signout", ...]
_NOISE_QUERY_PARAMS = {"_", "t", "ts", "timestamp", "nocache", ...}
_SUCCESS_PHRASES    = ["success", "saved", "created", "updated", ...]

def classify_crud_intent(text, href) → CRUDIntent
def normalize_url(url) → str          # 移除 noise 參數
def form_fingerprint(fields) → str    # 表單結構簽名
```

### 6.4 `input_strategy.py` — 自適應輸入策略

```python
class FieldFailureType(str, Enum):
    TOO_LONG       = "TOO_LONG"
    TOO_SHORT      = "TOO_SHORT"
    BAD_FORMAT     = "BAD_FORMAT"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    REQUIRED       = "REQUIRED"
    GENERIC        = "GENERIC"

@dataclass
class FieldMetadata:
    min_length: Optional[int]
    max_length: Optional[int]
    pattern: Optional[str]       # HTML5 pattern 屬性
    required: bool
    input_type: str              # "text", "email", "number"...

class FieldConstraintMemory:
    """每個 selector 的失敗記憶 — 追蹤什麼值曾失敗及原因"""

class InputStrategyManager:
    def get_value_for_field(selector, role, metadata) → str
    def on_input_error(selector, value, failure_type)      # 回報錯誤 → 調整策略
    def get_error_constraints(selector) → Dict              # 取得已知約束
```

ISM 的核心邏輯是**自適應**：每次 `on_input_error` 回報失敗後，下次 `get_value_for_field`
會避免相同的失敗模式。例如 TOO_LONG → 下次生成更短的值。

### 6.5 `llm_service.py` — LLM 整合

```python
class _OpenAIBackend:
    def chat(system_prompt, user_prompt, temperature) → str

class _GeminiBackend:
    def chat(system_prompt, user_prompt, temperature) → str

class LLMFormService:
    def classify_field(field_info)     → semantic_role         # 單欄位語義分類
    def classify_fields_batch(fields)  → Dict[selector, role]  # 批次分類
    def generate_form_values(fields, context) → Dict[selector, value]  # 生成填表值
    def diagnose_reactive(context)     → DiagnosticResult      # 因果診斷
```

`diagnose_reactive()` 回傳結構：
```json
{
  "diagnosis": "登入表單需要公司帳號而非個人 email",
  "primary_attempt": {
    "actions": [
      {"selector": "#email", "action": "fill", "value": "admin@company.com"},
      {"selector": "#password", "action": "fill", "value": "admin"}
    ]
  },
  "alternative_attempts": [
    {
      "rationale": "嘗試預設管理員帳號",
      "actions": [{"selector": "#email", "action": "fill", "value": "admin@admin.com"}]
    }
  ],
  "confidence": 0.6
}
```

### 6.6 `prompt_generator.py` — LLM 提示詞

```python
def build_diagnostic_prompt(context) → (system_prompt, user_prompt)
```

**System Prompt 定義 3 項能力**:
1. **語義消歧 (Semantic Disambiguation)**: 根據 HTML 結構推斷欄位真正含義
2. **因果前置推論 (Causal Prerequisite Inference)**: 推測需要先完成什麼操作
3. **錯誤回饋解讀 (Error Feedback Interpretation)**: 解讀驗證錯誤的根本原因

**失敗歷史注入** (中文):
```
【重要：已知失敗嘗試】
以下是先前嘗試的方法及結果，請勿重複使用失敗的值：
1. 填入 "test@test.com" → INPUT_ERROR
2. 填入 "admin@admin.com" → INPUT_ERROR
```

**規則引擎失敗紀錄注入** (中文):
```
【因果推論：規則引擎失敗紀錄】
在此頁面，規則引擎已嘗試 2 輪提交均失敗：
  輪次 1: 填表 {email: "agent_xxx@test.local", ...} → 驗證錯誤
  輪次 2: 填表 {email: "agent_yyy@test.local", ...} → 驗證錯誤
請根據以上失敗模式推論根本原因。
```

### 6.7 `agent_logic.py` — 每步推論

`AgentLoopContext` 管理核心模組的每步上下文，包含：
- `BrowserSnapshotDriver` 的快照管理
- `InputStrategyManager` 的欄位策略
- 每步的 diff 判定與錯誤追蹤

---

## 7. 基礎設施 — `infrastructure/`

### 7.1 `browser_drivers.py` — PlaywrightDriver

Playwright sync_api 的封裝層，提供：

```python
class PlaywrightDriver:
    page: Page                           # Playwright Page 物件
    _captured_requests: List[CapturedRequest]  # 攔截的 XHR/Fetch

    # 導航
    def goto(url)
    def navigate(url)
    def observe_state() → Dict           # {url, html, visible_text, dom}

    # 表單操作
    def fill_many(payload: Dict[str, str])
    #   → 對 <select> 使用 selectOption
    #   → 對其他元素使用 fill (clear + type)

    # 網路攔截
    def _on_request(request)             # 攔截 XHR/Fetch 請求
    def _on_response(response)           # 對應回應
    def get_captured_requests() → List[CapturedRequest]
    def clear_captured_requests()

    # 等待
    def _wait_networkidle()              # 等待網路穩定
```

**網路攔截**: 記錄所有 XHR 和 Fetch 請求，供 Agent 判斷操作是否觸發了 API 呼叫。

```python
@dataclass
class CapturedRequest:
    url: str
    method: str                  # GET, POST, PUT, DELETE
    resource_type: str           # xhr, fetch
    status: Optional[int]        # HTTP status code
    response_body: Optional[str] # 回應內容 (截斷)
```

### 7.2 `dependency_injector.py`

```python
class DependencyInjector:
    def build_runtime() → AppRuntime
    #   1. 建立 PlaywrightDriver (headed/headless, slow_mo)
    #   2. 建立 DirectedGraph (空白或從檔案載入)
    #   3. 組合成 AppRuntime
```

---

## 8. 策略模組 — `strategies/`

### 8.1 `form_ops.py` — 表單填寫管線 (700 行)

這是 Agent 最核心的操作模組，實作三層優先級填表策略：

```
填表優先級:
  ┌─ 1. LLM_FILL (環境變數啟用時)
  │     LLMFormService.classify_fields_batch() → 語義角色
  │     LLMFormService.generate_form_values()  → 填表值
  │
  ├─ 2. InputStrategyManager (ISM)
  │     自適應策略 — 根據歷史失敗自動調整
  │
  └─ 3. ResourcePool + SyntheticDataGenerator
        合成資料兜底
```

#### `_fill_form_fields()` 流程：

```
_fill_form_fields(ctx, perception, fields)
│
├─ 1. 分類未知欄位 (LLM_CLASSIFY=1 時)
│     → classify_fields_batch → 更新 semantic_role
│
├─ 2. 產生填表值 (LLM_FILL=1 時)
│     → generate_form_values → {selector: value}
│
├─ 3. ISM 自適應補充
│     → 對 LLM 未覆蓋的欄位用 ISM 產值
│
├─ 4. SyntheticDataGenerator 兜底
│     → 對仍為空的欄位用合成資料
│
├─ 5. 執行 fill_many
│     → <select> → page.selectOption(selector, value)
│     → 其他   → page.fill(selector, value)
│
└─ 6. 輸入後 diff 分析
      → 偵測即時驗證錯誤 (live validation)
      → ISM.on_input_error() 回報
```

### 8.2 `testing.py` — 表單測試策略 (721 行)

```python
def _handle_generic_form(ctx, perception, state):
    """
    ~600 行的核心函式，處理任意表單：
    1. _dismiss_overlays()
    2. 建構 ResourceInjector → 產生 payload
    3. _fill_form_fields() → 填表
    4. 定位 submit 按鈕 → 點擊
    5. BrowserSnapshotDriver 快照 → DiffVerdict
    6. 錯誤偵測 → error_correction_loop (targeted + ablation)
    7. 成功 → ISP negative testing (get_invalid_combinations)
    """

def _detect_validation_error(ctx, perception):
    """
    雙重偵測:
    1. Perception.error_signals (感知器層)
    2. DOM 選擇器: .alert-danger, .is-invalid, [aria-invalid=true],
       .error, .field-error, .validation-error
    """

def _isp_fill_and_submit(ctx, perception, combo):
    """
    ISP 負面測試: 用 invalid combo 填表 → 提交 → 檢查驗證
    → max_combinations=8 per form
    """
```

### 8.3 `exploration.py` — 探索策略 (558 行)

```python
def _handle_exploration(ctx, perception, state):
    """
    1. 過濾連結: 跳過 logout/external, 去重 _explored_nav
    2. 導航未訪問連結 → 記錄 edge
    3. 無未訪問連結 → idle 互動 (_handle_idle_strategy)
    4. fallback → sitemap 回溯 (shortest_path 到未試動作的狀態)
    """

def _handle_idle_strategy(ctx, perception, state):
    """
    深層互動: 與當前頁面剩餘元素互動
    - 按鈕: click → 觀察回應
    - 下拉選單: select 所有選項
    - checkbox/radio: toggle
    """
```

### 8.4 `recovery.py` — 恢復策略 (335 行)

```python
def _causal_search_for_credentials(ctx, perception):
    """
    因果搜尋: 如果登入失敗，追溯 TaskGraph 尋找 VALID_ACCOUNT 生產者
    → 找到 register page → 先去註冊 → 回來登入
    """

def _error_correction_loop(ctx, perception, payload):
    """
    兩階段錯誤修正:
    1. Targeted Fix: 根據錯誤訊息 + DOM proximity 定位問題欄位 → 重新產值
    2. Ablation Probe: 如果 targeted fix 失敗 → 逐一消除欄位找出元兇
    """

def _detect_dead_end(ctx):
    """
    3+ 連續無進展步驟 → 標記 dead_end → 回退
    """
```

### 8.5 `controls.py` — 控制元件測試 (297 行)

```python
def _test_interactive_controls(ctx, perception, state):
    """
    測試 checkbox / radio / toggle / switch 元件:
    1. 辨識頁面上的控制元件
    2. 逐一切換 (check/uncheck)
    3. 觀察 DOM 變化 → 記錄網路請求
    4. 去重: _tested_control_urls
    """
```

### 8.6 `identity.py` — 身份策略 (113 行)

處理 LOGIN_FORM 和 REGISTER_FORM 的專用策略：
- 已有憑證 → 直接填入登入
- 無憑證 + 有 register_link → 導航到註冊頁
- 註冊成功 → `cred_store.add()`

---

## 9. 代理框架 — `agent_framework/`

### 9.1 `core.py` — PlanTree 與 DirectedGraph (818 行)

```python
# ─── PlanTree ───

class PlanningStatus(str, Enum):
    PENDING  = "PENDING"
    ACTIVE   = "ACTIVE"
    SUCCESS  = "SUCCESS"
    FAILED   = "FAILED"

class CRUDIntent(str, Enum):
    CREATE = "CREATE"
    READ   = "READ"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    UNKNOWN = "UNKNOWN"

@dataclass
class PlanningNode:
    goal: str                                        # "Login to TimeOff"
    pre_conditions: List[str]                        # ["Have valid credentials"]
    post_conditions: List[str]                       # ["Authenticated session"]
    motivation: str = ""
    status: PlanningStatus = PlanningStatus.PENDING
    child_nodes: List["PlanningNode"]                # 子目標
    required_child_goals: List[str]                  # 必要子目標
    alternative_child_goals: Dict[str, List[str]]    # 替代路徑

# ─── 互動元素 ───

@dataclass
class FormField:
    selector: str
    field_type: str           # text, email, password, submit, button
    name: str = ""
    placeholder: str = ""
    label: str = ""
    semantic_role: str = "UNKNOWN"  # ACCOUNT, PASSWORD, SUBMIT, NAME, EMAIL...

@dataclass
class InteractiveElement:
    selector: str
    tag: str
    text: str = ""
    element_type: str = ""
    semantic_role: str = "UNKNOWN"
    interacted: bool = False
    coverage_delta: float = 0.0
    triggered_api_requests: bool = False
    api_request_count: int = 0
    crud_intent: str = "UNKNOWN"

# ─── DirectedGraph (WebGraph) ───

class DirectedGraph:
    states: Dict[str, StateNode]
    edges: List[NavigationEdge]
    functions: Dict[str, Dict]

    def find_similar_completed_state(hash) → Optional[str]
    def save_to_file(path) / load_from_file(path)
```

### 9.2 `page_perception.py` — 頁面感知 (344 行)

```python
class PageType(str, Enum):
    LOGIN_FORM    = "LOGIN_FORM"
    REGISTER_FORM = "REGISTER_FORM"
    DASHBOARD     = "DASHBOARD"
    ERROR_PAGE    = "ERROR_PAGE"
    GENERIC_FORM  = "GENERIC_FORM"
    CONTENT_PAGE  = "CONTENT_PAGE"
    UNKNOWN       = "UNKNOWN"

@dataclass
class Perception:
    url: str
    title: str
    page_type: PageType
    form_fields: List[FormField]
    error_signals: List[ErrorSignal]
    success_signals: List[str]
    links: List[PageLink]
    raw_text: str

    # 便捷屬性
    @property
    def has_login_form(self) → bool
    @property
    def has_register_form(self) → bool
    @property
    def has_errors(self) → bool
    @property
    def is_success(self) → bool
    @property
    def register_link(self) → Optional[PageLink]
    @property
    def login_link(self) → Optional[PageLink]

class PagePerceptor:
    def perceive(browser_state: Dict) → Perception
```

### 9.3 `error_correction.py` — 錯誤修正引擎 (277 行)

```python
@dataclass
class DOMSnapshot:
    text_content: str
    invalid_selectors: List[str]
    aria_invalid_selectors: List[str]
    error_texts: List[str]

@dataclass
class DOMDiff:
    new_error_texts: List[str]
    new_invalid_selectors: List[str]
    new_aria_invalid_selectors: List[str]
    is_success: bool
    is_failure: bool

    @property
    def has_new_errors(self) → bool

@dataclass
class ErrorFieldMapping:
    error_text: str
    field_selectors: List[str]
    field_roles: List[str]
    source: str = "dom"          # dom | proximity | ablation

@dataclass
class CorrectionResult:
    corrected_payload: Dict[str, str]
    modified_fields: List[str]
    static_fields: List[str]
    strategy: str                # "targeted" | "ablation_needed"

class ErrorCorrectionEngine:
    def capture_snapshot(page) → DOMSnapshot
    def compute_diff(before, after) → DOMDiff
    def diagnose_and_fix(payload, mappings, generator) → CorrectionResult
```

**兩階段修正流程**:

```
1. Targeted Fix:
   ErrorFieldMapping 將錯誤訊息 → 映射到問題欄位
   → SyntheticDataGenerator 產生替代值
   → 只修改問題欄位，其餘不動

2. Ablation Probe (若 targeted 失敗):
   → 逐一將欄位還原為原始值
   → 重新提交 → 觀察哪個欄位的還原消除了錯誤
   → 定位元兇欄位 → 替換值
```

### 9.4 `resource_injector.py` — ISP 合成資料 (596 行)

```python
class SyntheticDataGenerator:
    # 有效值集合
    VALID_SET = {
        "ACCOUNT":   ["valid_user@test.local"],
        "EMAIL":     ["valid_user@test.local"],
        "USERNAME":  ["agent_tester"],
        "PASSWORD":  ["Test@SecurePass1"],
        "NAME":      ["Agent Tester"],
        "COMPANY":   ["TestCorp Ltd"],
        "PHONE":     ["+1234567890"],
        "REASON":    ["General"],
        ...
    }

    # 無效值集合 (ISP 負面測試)
    INVALID_SET = {
        "ACCOUNT":   ["", "not-an-email", "@missing.local", "a" * 260],
        "EMAIL":     ["", "not-an-email", "@missing.local", "a" * 260],
        "USERNAME":  ["", "a" * 260, "@invalid", "ab"],
        "PASSWORD":  ["", "x", "no_special_chars", "a" * 260],
        ...
    }

    def generate(semantic_role) → str          # 產生一個有效值
    def get_valid_set(role) → List[str]
    def get_invalid_set(role) → List[str]
    def classify_field(role, type) → "high" | "low"  # ISP 潛力分類
    def get_invalid_combinations(
        roles, *, max_combinations=8, field_types=None
    ) → List[Dict[str, str]]
    #   ISP 算法: 每次只讓 1-2 個欄位用 invalid 值，其他保持 valid
    #   啟發式排序: 優先測試 "high potential" 欄位
```

### 9.5 `credential_store.py` — 憑證管理 (112 行)

```python
@dataclass
class Credential:
    username: str
    password: str
    status: str = "untested"        # untested | verified | failed
    fail_count: int = 0
    origin: str = ""                # "login" | "registration"
    verified_url: str = ""
    discovered_role: str = ""       # "admin" | "employee"
    company_name: str = ""

class CredentialStore:
    def get_credentials(aut_name) → List[Credential]  # 排序: verified > untested
    def get_best(aut_name) → Optional[Credential]
    def add(aut_name, username, password) → Credential
    def mark_verified(aut_name, username, ...)
    def mark_failed(aut_name, username)
```

**無 ENV 憑證設計**: Agent 不從環境變數讀取任何帳密。必須從頁面發現 register link → 自行註冊 → 存入 CredentialStore → 後續自動登入。

### 9.6 覆蓋率模組

#### `coverage_tracker.py` (255 行) — 觀察者模式

```python
@dataclass
class CoverageSnapshot:
    execution_seconds: float
    token_estimate: int
    new_pages_discovered: int
    average_edge_coverage: float
    goal_success_ratio: float
    causal_repair_attempts: int
    causal_repair_successes: int
    causal_repair_success_rate: float

class CoverageTracker:
    def track_state_visit(state_node)
    def track_goal_completion(planning_node)
    def generate_summary() → Dict
```

#### `blackbox_coverage.py` (288 行) — 狀態/邊覆蓋

```python
class BlackBoxCoverageTracker:
    _states: Dict[str, Dict]         # state_hash → {url, interactive_count}
    _actions_by_state: Dict[str, set]  # state_hash → {element_xpath}
    _edges: set[tuple]               # (state_hash, element_xpath)

    def record_visit(url, dom_content) → state_hash
    def log_action(state_hash, element_xpath) → bool  # is_new_edge?
    def current_line_pct() → float
    def current_branch_pct() → float
```

#### `line_branch_coverage.py` (151 行) — Istanbul 整合

從 Istanbul HTTP endpoint (`/coverage/object`) 拉取覆蓋率資料，
計算 line% 和 branch%。

---

## 10. WebGraph 演進範例

以 TimeOff Management 為例，展示 WebGraph 在 Agent 探索過程中的演進：

### Step 1: 初始狀態 — 登入頁

```
訪問 http://localhost:3001/login/
→ get_fingerprint(html, url) = "a1b2c3d4e5f67890"

nodes: {
  "a1b2c3d4e5f67890": {
    url: "/login/",
    visit_count: 1,
    has_form: true,
    actions: [
      { selector: "#email",     type: "fill",   tried: false },
      { selector: "#password",  type: "fill",   tried: false },
      { selector: "button[type=submit]", type: "click", tried: false },
      { selector: "a[href='/register/']", type: "click", tried: false }
    ]
  }
}
edges: []
```

### Step 2: 發現 register link → 導航

```
Agent: 無憑證 → 點擊 register link

graph_manager.mark_element_interacted(
    "a1b2c3d4e5f67890",          # login page fingerprint
    "a[href='/register/']",       # clicked selector
    "f0e1d2c3b4a59876"           # register page fingerprint
)

nodes: {
  "a1b2c3d4e5f67890": { url: "/login/",    visit_count: 1 },
  "f0e1d2c3b4a59876": { url: "/register/", visit_count: 1, has_form: true,
    actions: [
      { selector: "#name",             type: "fill",  tried: false },
      { selector: "#lastname",         type: "fill",  tried: false },
      { selector: "#email",            type: "fill",  tried: false },
      { selector: "#password",         type: "fill",  tried: false },
      { selector: "#confirm_password", type: "fill",  tried: false },
      { selector: "#company",          type: "fill",  tried: false },
      { selector: "button[type=submit]", type: "click", tried: false }
    ]
  }
}
edges: [
  { from: "a1b2...", to: "f0e1...", selector: "a[href='/register/']",
    action_type: "click", is_loopback: false }
]
```

### Step 3: 註冊成功 → 導航到 Dashboard

```
Agent: 填表 → 提交 → 成功導航到 /calendar/

nodes 新增:
  "1234abcd5678ef01": { url: "/calendar/", visit_count: 1, has_form: false,
    actions: [
      { selector: "a[href='/users/']",     type: "click", tried: false },
      { selector: "a[href='/settings/']",  type: "click", tried: false },
      { selector: "a[href='/requests/']",  type: "click", tried: false },
      ...
    ]
  }

edges 新增:
  { from: "f0e1...", to: "1234...", selector: "button[type=submit]",
    action_type: "submit", is_loopback: false,
    payload: { "#name": "Agent Tester", "#email": "agent_xxx@test.local", ... } }

cred_store.add("timeoff", "agent_xxx@test.local", "Test@SecurePass1")
→ Credential { status: "verified", origin: "registration" }
```

### Step 5+: 圖逐步擴展

```
探索 /users/ → 新增 state + 邊
探索 /settings/general/ → 新增 state + 邊, has_form=true
填表 settings → 提交成功 → add_edge (payload 記錄)
  → ISP: 用 invalid combo 試填 → 記錄驗證錯誤
探索 /settings/departments/ → 再新增...
...

最終 (step 50):
  nodes: ~30 狀態
  edges: ~45 轉移
  actions tried: ~120 個互動元素已嘗試
```

### 指紋去重效果

```
第 1 次訪問 /calendar/ (有 CSRF token abc123):
  get_fingerprint → "1234abcd5678ef01"

第 3 次訪問 /calendar/ (CSRF token 變成 xyz789):
  get_fingerprint → "1234abcd5678ef01"  ← 同一指紋! 因為:
    1. _TagStructureCollector 只擷取 tag 結構，忽略文字內容
    2. 動態內容 (CSRF, 時間戳, hex ID) 被正則過濾掉
    3. SHA256(filtered_structure + normalized_url) 相同
```

---

## 11. PlanTree 演進範例

PlanTree 追蹤 Agent 的高層目標與執行狀態。以下為典型演進：

### 初始狀態

```json
{
  "goal": "Test TimeOff Management",
  "status": "ACTIVE",
  "child_nodes": [
    {
      "goal": "Obtain authentication",
      "status": "PENDING",
      "pre_conditions": [],
      "post_conditions": ["Authenticated session"],
      "child_nodes": [
        {
          "goal": "Login with existing credentials",
          "status": "PENDING",
          "pre_conditions": ["Valid credentials in store"]
        },
        {
          "goal": "Register new account",
          "status": "PENDING",
          "pre_conditions": ["Register page reachable"],
          "post_conditions": ["New credentials stored"]
        }
      ],
      "alternative_child_goals": {
        "Login with existing credentials": ["Register new account"]
      }
    }
  ]
}
```

### 登入失敗 → 切換到 Register

```json
{
  "goal": "Obtain authentication",
  "status": "ACTIVE",
  "child_nodes": [
    {
      "goal": "Login with existing credentials",
      "status": "FAILED",           // ← 無憑證，失敗
      "motivation": "No credentials in store"
    },
    {
      "goal": "Register new account",
      "status": "ACTIVE",           // ← 替代路徑啟動
      "child_nodes": [
        { "goal": "Navigate to /register/", "status": "SUCCESS" },
        { "goal": "Fill registration form", "status": "ACTIVE" },
        { "goal": "Submit and verify", "status": "PENDING" }
      ]
    }
  ]
}
```

### 註冊成功 → 探索展開

```json
{
  "goal": "Test TimeOff Management",
  "status": "ACTIVE",
  "child_nodes": [
    {
      "goal": "Obtain authentication",
      "status": "SUCCESS",          // ← 認證完成
      "post_conditions": ["Authenticated session", "Credential stored"]
    },
    {
      "goal": "Explore application features",
      "status": "ACTIVE",
      "child_nodes": [
        { "goal": "Test /users/ management", "status": "PENDING" },
        { "goal": "Test /settings/ forms", "status": "PENDING" },
        { "goal": "Test /requests/ flows", "status": "PENDING" }
      ]
    }
  ]
}
```

### PlanTree 持久化

每步結束後 `_save_plan_tree()` 將 `ctx.plan` + `ctx._plan_history` 序列化為 JSON：

```
results/YYYY_MM_DD_HHMM/plantree/plan_tree.json
```

`_plan_history` 記錄每步的 plan snapshot，可用於事後分析 Agent 的決策演化。

---

## 12. 覆蓋率追蹤系統

### 三層覆蓋率

| 層級 | 模組 | 資料來源 | 說明 |
|------|------|---------|------|
| **Istanbul** | `line_branch_coverage.py` | HTTP `GET /coverage/object` | AUT server-side JS line/branch coverage |
| **BlackBox** | `blackbox_coverage.py` | Agent 自身記錄 | 狀態/邊覆蓋 (DOM fingerprint + action xpath) |
| **Observer** | `coverage_tracker.py` | Agent 內部事件 | 目標進度、資源解鎖、因果修復率 |

### Istanbul 覆蓋率收集流程

```
1. Docker 啟動 AUT (Istanbul 插樁版本)
   → port 3001 暴露 /coverage/object endpoint

2. Agent 每步透過 HTTP 拉取:
   GET http://localhost:3001/coverage/object
   → JSON { statementMap, s, branchMap, b, fnMap, f }

3. 計算:
   line_pct   = covered_lines / total_lines × 100
   branch_pct = covered_branches / total_branches × 100

4. 追蹤覆蓋率增長:
   Δ = current_line_pct - _last_coverage_pct
   if Δ == 0: _coverage_stall_count++
   else:      _coverage_stall_count = 0

5. 觸發策略切換:
   _coverage_stall_count ≥ 8  → _deep_interaction_mode = True
   _coverage_stall_count ≥ 50 → Early Termination
```

### 覆蓋率停滯 → 深層互動模式

```
Normal Mode (預設):
  → 優先探索新連結
  → 快速覆蓋更多頁面

Deep Interaction Mode (停滯後):
  → 優先填表 + 提交
  → 測試 checkbox/radio
  → idle 互動 (未測試按鈕)
  → 在已知頁面深挖

每 _STALL_THRESHOLD 步重新評估:
  如果覆蓋率恢復增長 → 退出深層模式
```

---

## 13. LLM 整合與因果推論

### 架構

```
┌─────────────┐     env:LLM_PROVIDER     ┌──────────────┐
│ main.py     │  ─────────────────────→   │ llm_service  │
│ 3-State SM  │                           │              │
│             │  LLM_CLASSIFY / LLM_FILL  │ ┌──────────┐ │
│             │  ←─────────────────────   │ │ OpenAI   │ │
│             │                           │ │ Backend  │ │
│             │                           │ └──────────┘ │
│             │                           │ ┌──────────┐ │
│             │                           │ │ Gemini   │ │
│             │                           │ │ Backend  │ │
│             │                           │ └──────────┘ │
└─────────────┘                           └──────────────┘
       │
       │  _run_llm_diagnosis_step
       ▼
┌─────────────────┐
│ prompt_generator │
│                  │
│ 1. 系統角色      │
│ 2. 失敗歷史      │
│ 3. 規則失敗紀錄  │
│ 4. HTML 上下文   │
│ 5. 可見欄位      │
│ 6. 錯誤訊息      │
└─────────────────┘
```

### LLM 觸發條件

必須**同時**滿足:
1. 觸發信號 (任一):
   - INPUT_ERROR 出現
   - 連續同 URL ≥ 3 步
   - Toast 錯誤訊息偵測到
2. 規則引擎門檻:
   - `_sm_rule_fail_count ≥ _SM_RULE_FAIL_THRESHOLD` (預設 2)

### 因果推論流程

```
1. _gather_llm_context():
   收集: URL, HTML 片段 (截斷), 可見 FormField[],
         error_signals[], _sm_failure_history[],
         _sm_rule_fail_log[]

2. build_diagnostic_prompt():
   系統角色: "你是一個 Web 測試專家，具備語義消歧、因果推論、錯誤解讀能力"
   用戶消息: 上下文 + 失敗歷史 + 規則失敗紀錄

3. LLMFormService.diagnose_reactive():
   → { diagnosis, primary_attempt, alternative_attempts, confidence }

4. _execute_llm_plan():
   執行 primary_attempt.actions
   → 失敗? → 嘗試 alternative_attempts[0]
   → 全部失敗? → _sm_llm_attempt_count++ → 可能 ABANDON
```

### 規則引擎失敗紀錄的價值

LLM 的因果推論強項在於**根據已知失敗模式推導根本原因**。

例:
```
規則引擎嘗試:
  輪次 1: email="agent_abc@test.local" → 驗證錯誤 "Invalid email format"
  輪次 2: email="agent_def@test.local" → 驗證錯誤 "Invalid email format"

LLM 因果推論:
  "此表單要求公司 email 格式 (@company.com)，非一般 email。
   建議: email='admin@timeoff.company'"
```

---

## 14. 環境變數完整參照表

### 必要參數

| 變數 | 預設值 | 說明 |
|------|--------|------|
| `AUT_ROOT_URL` | `http://localhost:3000` | AUT 根 URL |
| `AUT_NAME` | `unknown` | AUT 識別名稱 |

### 執行控制

| 變數 | 預設值 | 說明 |
|------|--------|------|
| `MAX_AGENT_STEPS` | `25` | 最大步數 |
| `HEADED_MODE` | `0` | `1` = 顯示瀏覽器視窗 |
| `PLAYWRIGHT_SLOW_MO` | `0` | 慢動作毫秒 |
| `CAUSAL_RECOVERY_MODE` | `0` | `1` = 禁止從 ENV 讀憑證 |
| `EARLY_TERMINATION_STALL_STEPS` | `50` | 長期停滯提前終止門檻 |
| `SM_RULE_FAIL_THRESHOLD` | `2` | 規則失敗門檻 (影響 LLM 觸發) |

### 覆蓋率

| 變數 | 預設值 | 說明 |
|------|--------|------|
| `ISTANBUL_COVERAGE_URL` | (自動) | Istanbul 覆蓋率 endpoint |
| `ISTANBUL_RESET_ON_START` | `0` | `1` = 啟動時重置覆蓋率 |
| `BLACKBOX_COVERAGE_OUTPUT` | `output/coverage.json` | 黑盒覆蓋率輸出路徑 |

### 消融開關 (預設全部 ON)

| 變數 | 說明 |
|------|------|
| `ENABLE_ISP` | ISP 負面測試 |
| `ENABLE_GRAPH_MEMORY` | WebGraph payload 重播 |
| `ENABLE_ERROR_CORRECTION` | 錯誤修正引擎 |
| `ENABLE_COVERAGE_STALL` | 覆蓋率停滯偵測 |
| `ENABLE_INPUT_AWARENESS` | DOM diff / SnapshotDriver |
| `ENABLE_MULTI_SECTION` | 多區段表單處理 |
| `ENABLE_CONTROL_TESTING` | checkbox/radio 測試 |
| `ENABLE_PLANTREE` | PlanTree 持久化 |
| `ENABLE_LLM_DIAGNOSTIC` | LLM 診斷推論器 |
| `ENABLE_SCOPED_DIFF` | 逐欄位 scoped diff |
| `ENABLE_ERROR_SCAN` | 錯誤容器掃描 |

### LLM 設定 (預設關閉)

| 變數 | 預設值 | 說明 |
|------|--------|------|
| `LLM_CLASSIFY` | `0` | `1` = 用 LLM 分類欄位語義角色 |
| `LLM_FILL` | `0` | `1` = 用 LLM 產生填表值 |
| `LLM_PROVIDER` | `openai` | `openai` 或 `gemini` |
| `LLM_MODEL` | (空) | 模型名稱，如 `gpt-4o-mini` |
| `OPENAI_API_KEY` | (空) | OpenAI API 金鑰 |
| `GEMINI_API_KEY` | (空) | Gemini API 金鑰 |

### 路徑設定

| 變數 | 預設值 | 說明 |
|------|--------|------|
| `SCREENSHOT_DIR` | `output/screenshots` | 截圖目錄 |
| `CREDENTIAL_STORE_PATH` | `{results_dir}/credential_store.json` | 憑證儲存路徑 |
| `TWO_PHASE` | `0` | `1` = 啟用兩階段探索 (先探索後破壞) |

---

## 15. 執行腳本流程

`run_aiguide_python.sh` 的完整執行序列：

```
┌─ Step 1: Docker ─────────────────────────────────────────────────┐
│  docker run -d ntutselab/timeoff_management_with_coverage        │
│  → port 3001                                                     │
│  → 等待 /login/ 回應 (最多 30s)                                   │
│  → 檢查 Istanbul /coverage/object endpoint                       │
└──────────────────────────────────────────────────────────────────┘
                              │
┌─ Step 2: Clear old state ────────────────────────────────────────┐
│  rm output/credential_store.json                                  │
│  rm output/site_map.json                                          │
│  rm output/coverage.json                                          │
└──────────────────────────────────────────────────────────────────┘
                              │
┌─ Step 3: Run Agent ──────────────────────────────────────────────┐
│  export 所有環境變數 (AUT_*, ENABLE_*, LLM_*)                     │
│  python main.py &                                                 │
│  → agent_pid                                                      │
│                                                                   │
│  Watchdog: sleep ${TIMEOUT_MIN}min → kill agent                   │
│  wait agent_pid                                                   │
│                                                                   │
│  Agent 內部建立: results/YYYY_MM_DD_HHMM/                         │
│    ├── logs/                                                      │
│    ├── webgraph/site_map.json                                     │
│    ├── plantree/plan_tree.json                                    │
│    └── screenshot/*.png                                           │
└──────────────────────────────────────────────────────────────────┘
                              │
┌─ Step 4: Collect results ────────────────────────────────────────┐
│  cp run_python.log → results/.../logs/                            │
│  印出最終 line% / branch% 覆蓋率                                   │
└──────────────────────────────────────────────────────────────────┘
```

### 常用執行命令

```bash
# 基本 60 分鐘執行
TIMEOUT_MIN=60 MAX_STEPS=200 bash run_aiguide_python.sh

# 2 小時 + LLM 診斷
TIMEOUT_MIN=120 MAX_STEPS=200 \
  LLM_CLASSIFY=0 LLM_FILL=0 \
  LLM_PROVIDER=openai LLM_MODEL=gpt-4o-mini \
  OPENAI_API_KEY=sk-xxx \
  bash run_aiguide_python.sh

# 消融實驗: 關閉 ISP
ENABLE_ISP=0 TIMEOUT_MIN=60 bash run_aiguide_python.sh

# 有界面模式 (除錯用)
HEADED_MODE=1 PLAYWRIGHT_SLOW_MO=500 MAX_STEPS=10 python main.py
```

---

## 16. 四部曲深度特性 (4-Part Deep Features)

> 目標: 突破 ~68% 覆蓋率瓶頸。包含四個相互協作的子系統。

### 16.1 Pre-Action: InteractionTree + FormStateHash

**檔案**: `agent_framework/interaction_tree.py`  
**開關**: `ENABLE_INTERACTION_TREE=1`

**FormStateHash** — 從表單欄位結構 (name/id/placeholder/label) 計算 SHA-256 雜湊，用於辨識「相同表單」。

**InteractionTree** — 追蹤所有表單提交的樹狀結構：
- `record_submission()` — 記錄成功/失敗的提交（URL、payload、resource_id）
- `record_failure()` — 記錄失敗嘗試（form_state_hash、error_msg）
- `has_failure()` — 檢查此表單雜湊是否有已知失敗
- `topological_sort_for_deletion()` — 葉節點優先排序（用於 Delete Commander）
- JSON 持久化至 `knowledge_base/` 支持跨次執行學習

**整合點**:
- `strategies/testing.py::_handle_generic_form()` — 填表前計算 FormStateHash
- `strategies/testing.py::_handle_post_submit_success()` — 成功後記錄到樹
- `strategies/testing.py::_handle_post_submit_error()` — 失敗後記錄失敗歷史
- `strategies/form_ops.py::_fill_form_fields()` — 查詢失敗歷史，注入 LLM 約束

### 16.2 Decision: CoT Mutation + RCA

**檔案**: `core/cot_rca.py`  
**開關**: `ENABLE_COT_MUTATIONS=1`

**策略**: 當規則引擎在某表單卡住（已嘗試但未成功），啟動 LLM Chain-of-Thought：
1. `generate_cot_mutations()` — LLM 分析表單語意 → 生成 primary_attempt + 2-3 edge_cases
2. `execute_cot_mutations()` — 依序嘗試每個變異：
   - 填入 → 提交 → 檢查結果
   - 成功 → 回報 `FORM_SUCCESS`
   - 失敗 → **RCA backtrack** (reload 頁面，嘗試下一個 edge_case)
3. `RCATracker` — 收集所有嘗試的診斷資訊

**觸發條件**: `_handle_generic_form()` Step 6b — `form_dedup_key in _filled_states`

### 16.3 Late-Stage: Smart Delete Commander

**檔案**: `core/delete_commander.py`  
**開關**: `ENABLE_DELETE_COMMANDER=1`

**策略**: 最後 15 分鐘進入刪除模式，系統性刪除已建立的資源以觸及 delete/cancel 路徑：
1. 探索階段：`scan_for_delete_elements()` 掃描頁面上的 delete/remove/trash/cancel 按鈕
2. 排程：使用 InteractionTree 的 `topological_sort_for_deletion()` 建立葉先刪除佇列
3. 執行：依序導航 → 點擊刪除 → 處理確認對話框（modal、browser confirm）

**觸發條件**: `main.py` 步驟迴圈中 `_remaining_min <= 15.0`

### 16.4 Data Recording

**檔案**: `core/data_recorder.py`

**輸出檔案** (存於 `results/<timestamp>/`):
- `form_test_cases.json` — 所有表單測試案例 (hash, url, payload, result, source)
- `rca_insights.md` — 人類可讀的 RCA 分析報告
- `delete_operations.json` — 刪除操作記錄

### 16.5 新增環境變數

| 變數 | 預設 | 說明 |
|------|------|------|
| `ENABLE_INTERACTION_TREE` | `1` | 啟用表單語意標記 + 失敗檢查 |
| `ENABLE_COT_MUTATIONS` | `1` | 啟用 CoT 突變 + RCA 回溯 |
| `ENABLE_DELETE_COMMANDER` | `1` | 啟用最後 15 分鐘刪除階段 |

### 16.6 新增 AgentContext 欄位

```python
_interaction_tree: InteractionTree     # 表單提交追蹤樹
_rca_tracker: RCATracker               # RCA 洞察收集器
_delete_commander: DeleteCommander     # 刪除指揮官
_data_recorder: DataRecorder           # 資料記錄器
_last_form_state_hash: str             # 最近一次表單的 FormStateHash
enable_interaction_tree: bool          # 消融開關
enable_cot_mutations: bool             # 消融開關
enable_delete_commander: bool          # 消融開關
_delete_commander_executed: bool       # DC 是否已執行
```

---

## 17. DeepAudit 六階段分支爆破系統

> **檔案**: `core/deep_audit.py` (~2,200 行)  
> **開關**: `ENABLE_DEEP_AUDIT=1`  
> **觸發**: 覆蓋率停滯後，由 `main.py` 自動啟動  
> **預算**: `DEEP_AUDIT_SECONDS` (預設 1800s)  
> **學術定位**: 從黑箱測試 → **灰箱測試 (Grey-box Testing)** 的關鍵進化

### 17.1 系統總覽圖 (L0: 最高層)

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          AIGuide Standalone                                 │
│                                                                             │
│   ┌─────────────┐     覆蓋率停滯      ┌──────────────────────────────────┐  │
│   │   探索迴圈   │ ──────────────────→ │    DeepAuditManager              │  │
│   │  (main.py)  │ ←────────────────── │    6-Phase Branch Blaster        │  │
│   └─────────────┘     覆蓋率改善       └──────────────────────────────────┘  │
│         ↑                                          │                        │
│         └──────── Playwright Browser ◄─────────────┘                        │
└──────────────────────────────┬──────────────────────────────────────────────┘
                               │
                     ┌─────────▼─────────┐
                     │   Docker AUT       │
                     │   (Istanbul 插樁)  │
                     └───────────────────┘
```

### 17.2 六階段管線圖 (L1: 階段層)

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    DeepAuditManager.run()                                    │
│                                                                             │
│  Phase 1         Phase 1.5        Phase 2       Phase 2b                   │
│  ┌──────────┐   ┌──────────────┐  ┌──────────┐  ┌──────────────┐          │
│  │ 圖形抽象  │→ │ 活體 DOM 充實 │→│ ISP 單頁  │→│ ISP 多步序列  │          │
│  │ (靜態)   │  │ (灰箱升級)   │  │ 計畫生成  │  │ 計畫生成     │          │
│  └──────────┘  └──────────────┘  └──────────┘  └──────────────┘          │
│       ↓                                              ↓                     │
│  Phase 3                          Phase 3b       Phase 4                   │
│  ┌──────────────────────┐  ┌──────────────────┐  ┌──────────┐             │
│  │ 單頁 ISP 執行         │  │ 多步序列執行      │  │ 報告生成  │             │
│  │ (Element-Grounding)  │  │ (狀態鏈爆破)     │  │          │             │
│  └──────────────────────┘  └──────────────────┘  └──────────┘             │
│                                                        ↓                   │
│                                               audit_report.json            │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 17.3 Phase 1 — 圖形抽象 (L2: 模組層)

```
┌───────────────────────────────────────────────────┐
│              Phase 1: 圖形抽象                     │
│                                                    │
│  ┌────────────────────┐  ┌─────────────────────┐  │
│  │ simplify_web_graph  │  │ extract_form_context│  │
│  │                     │  │                     │  │
│  │ ・URL 正規化         │  │ ・StateNode 遍歷    │  │
│  │   /user/1 → /{id}  │  │ ・表單欄位萃取       │  │
│  │ ・跨 AUT 過濾       │  │ ・語意標籤衍生       │  │
│  │ ・BFS 最短路徑       │  │ ・全域欄位去重       │  │
│  │ ・模板合併           │  │ ・失敗歷史注入       │  │
│  └────────┬───────────┘  └──────────┬──────────┘  │
│           │                         │              │
│           └─────────┬───────────────┘              │
│                     ▼                              │
│           SimplifiedGraph                          │
│           ├─ pages: Dict[template → Page]          │
│           └─ input_pages: Dict[template → Page]    │
│              └─ FormContext                         │
│                 ├─ field_names  (CSS selectors)     │
│                 ├─ field_labels (語意標籤)          │
│                 └─ field_types  (HTML types)        │
└───────────────────────────────────────────────────┘
```

**頁面分類規則**:

| 分類 | 條件 | 處理 |
|------|------|------|
| `input_page` | 含有 `<input>`, `<textarea>`, `<select>` | 生成 ISP 測試 |
| `navigation_page` | 僅含連結/按鈕 | 跳過 ISP (僅計入圖形) |
| `foreign_page` | netloc ≠ AUT | 完全過濾 |
| `merged_page` | URL pattern 相同 (e.g., `/user/1`, `/user/2`) | 合併為 `/user/{id}` 模板 |

**全域欄位去重**:
- 同一欄位出現在 ≥50% 的頁面 (最少 3 頁) → 標記為「全域/彈窗欄位」
- 範例: 請假彈窗的欄位出現在 `/login`, `/calendar`, `/users` → 被去重
- 去重後僅保留「頁面特有」的欄位用於 ISP 生成

### 17.4 Phase 1.5 — 活體 DOM 充實 (Mutation-Aware / 灰箱升級)

```
┌────────────────────────────────────────────────────────────────┐
│          Phase 1.5: 活體 DOM 充實 (Grey-Box Upgrade)           │
│                                                                │
│  對每個 input_page 執行:                                       │
│                                                                │
│  ┌──────────────┐   ┌────────────────────────┐                │
│  │  瀏覽器導航   │ → │  _scan_live_fields()    │                │
│  │  到目標頁面   │   │  ・掃描可見 form fields  │                │
│  └──────────────┘   │  ・擷取 <select> options │                │
│                     │  ・擷取 label/placeholder │                │
│                     └──────────┬─────────────┘                │
│                                │                               │
│                     ┌──────────▼─────────────┐                │
│                     │ _scan_existing_values()  │                │
│                     │ ・擷取欄位現有值          │                │
│                     │ ・select 當前選項文字     │                │
│                     └──────────┬─────────────┘                │
│                                │                               │
│                     ┌──────────▼─────────────────┐            │
│                     │ FormContext 充實             │            │
│                     │ ├─ select_options:           │            │
│                     │ │   {"#dept": [              │            │
│                     │ │     {value:"eng",           │            │
│                     │ │      text:"Engineering"},   │            │
│                     │ │     {value:"hr",            │            │
│                     │ │      text:"HR"}]}           │            │
│                     │ └─ existing_values:          │            │
│                     │     {"#name": "John Doe",    │            │
│                     │      "#email": "john@co.com"}│            │
│                     └────────────────────────────┘            │
└────────────────────────────────────────────────────────────────┘
```

**核心價值**: 不只看 Schema，更看「現有的資料」——這讓 LLM 能生成**基於現有資料的變異測試**，實現灰箱測試。

### 17.5 Phase 2 — 單頁 ISP 計畫生成 (Mutation-Aware)

```
┌──────────────────────────────────────────────────────────────────┐
│           Phase 2: ISP 計畫生成 (LLM + Rule-Based)               │
│                                                                   │
│  ┌────────────────┐      ┌─────────────────────────────────────┐ │
│  │ SimplifiedGraph │  →  │ _ISP_SYSTEM_PROMPT                   │ │
│  │ + FormContext   │     │                                       │ │
│  │ + select_options│     │ 指令 LLM 生成:                        │ │
│  │ + existing_vals │     │ ・boundary (邊界值) — 超長/空/最大最小  │ │
│  └────────────────┘     │ ・omission (省略) — 必填欄位留白        │ │
│                          │ ・injection (注入) — XSS, SQL          │ │
│         ↓                │ ・type_error (型別錯誤) — 文字填數字    │ │
│  ┌────────────────┐     │ ・mutation (變異) — 用現有 select 值    │ │
│  │ generate_isp    │     │   搭配非法其他欄位                     │ │
│  │ _plan()         │     │ ・duplicate (重複) — 重交已存在值       │ │
│  └───────┬────────┘     └─────────────────────────────────────┘ │
│          │                                                        │
│          ▼                                                        │
│  ┌──────────────┐  URL 驗證?  ┌─────────────────────────┐       │
│  │ LLM Response  │───────────→│ 比對 valid_url_set       │       │
│  │ (JSON Array)  │           │ ・reject hallucinated URL│       │
│  └──────────────┘           └────────────┬──────────────┘       │
│                                          │                       │
│                    ┌─────────────────────▼──────────────────┐   │
│                    │ 混合計畫:                                │   │
│                    │ ├─ LLM 生成 tests (3-4/page, mutation) │   │
│                    │ ├─ rule-based 補充 (未覆蓋頁面)          │   │
│                    │ └─ 每頁上限 8 筆 (cap)                   │   │
│                    └────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────┘
```

**ISP 測試類別完整表**:

| 類別 | 說明 | 範例 |
|------|------|------|
| `boundary` | 邊界值 | `"A" × 500`, `""`, `"0"`, `"99999"` |
| `omission` | 必填欄位省略 | 所有欄位留空提交 |
| `injection` | 注入攻擊 | `<script>alert(1)</script>`, `' OR 1=1 --` |
| `type_error` | 型別錯誤 | 數字欄位填 `"abc"`, 日期填 `"not_a_date"` |
| `mutation` | 基於現有資料的變異 | select 選 "Engineering" + name 填超長字串 |
| `duplicate` | 重複現有值 | 已存在 "John Doe" → 再次提交 "John Doe" |
| `conflict` | 矛盾值 | start_date=2030, end_date=2020 |

### 17.6 Phase 2b — 多步序列 ISP 計畫 (Sequential / Stateful)

```
┌──────────────────────────────────────────────────────────────────────┐
│        Phase 2b: Sequential ISP 計畫生成 (Stateful Testing)          │
│                                                                       │
│  ┌──────────────────────────────────────────────────────────────┐    │
│  │ _SEQUENTIAL_ISP_PROMPT:                                       │    │
│  │ "生成需要跨頁面狀態變更的多步驟測試序列"                         │    │
│  │                                                               │    │
│  │ 範例序列:                                                     │    │
│  │ ┌─────────┐    ┌─────────────┐    ┌──────────────────┐       │    │
│  │ │ Step 1   │ →  │   Step 2    │ →  │    Step 3        │       │    │
│  │ │ 設年假=0 │    │ 申請1天年假  │    │ 驗證「餘額不足」  │       │    │
│  │ │ /settings│    │ /leave/new  │    │ → error branch   │       │    │
│  │ └─────────┘    └─────────────┘    └──────────────────┘       │    │
│  │                                                               │    │
│  │ ┌─────────┐    ┌─────────────┐                               │    │
│  │ │ Step 1   │ →  │   Step 2    │                               │    │
│  │ │建立員工A │    │再建同名員工A│  → 觸發 "duplicate name" 分支   │    │
│  │ └─────────┘    └─────────────┘                               │    │
│  └──────────────────────────────────────────────────────────────┘    │
│                                                                       │
│  生成來源:                                                            │
│  ├─ LLM: 3-5 序列 (基於頁面間的語意關係)                              │
│  └─ Rule-Based 補充:                                                  │
│     ├─ duplicate_submit: 同頁面連續提交相同資料                        │
│     ├─ partial_then_full: 先不完整 → 再完整送出                       │
│     └─ cross_page: A 頁送出 → B 頁驗證                               │
│                                                                       │
│  輸出: List[SequentialISPTestCase]                                    │
│  ├─ sequence_name                                                     │
│  ├─ description (目標分支)                                            │
│  └─ steps: List[ISPTestCase] (有序執行，不重設狀態)                    │
└──────────────────────────────────────────────────────────────────────┘
```

### 17.7 Phase 3 — 單頁 ISP 執行 (Element-Grounding)

```
┌──────────────────────────────────────────────────────────────────────┐
│          Phase 3: ISP 執行 (6-Strategy Element-Grounding)            │
│                                                                       │
│  for each ISPTestCase:                                                │
│                                                                       │
│  ┌─────────────┐   ┌────────────────┐   ┌────────────────────────┐  │
│  │ 1. Navigate  │ → │ 2. Field Guard │ → │ 3. Fill Fields         │  │
│  │ → page_url   │   │ ・重導向檢查    │   │ _fill_isp_fields()     │  │
│  └─────────────┘   │ ・可見欄位掃描   │   │ (6-Strategy Pipeline)  │  │
│                     │ ・URL skip set  │   └───────────┬────────────┘  │
│                     └────────────────┘               │               │
│                                                       ▼               │
│  ┌───────────────────────────────────────────────────────────────┐   │
│  │ 6-Strategy Field Matching Pipeline (Element-Grounding)        │   │
│  │                                                                │   │
│  │  ┌────────────────────────────────────────────────────────┐   │   │
│  │  │ S1: CSS Selector     #email → page.query_selector()   │   │   │
│  │  │ S2: ID/Name Derive   email → #email, input[name=email]│   │   │
│  │  │ S3: Semantic Locator  get_by_label("email")           │   │   │
│  │  │ S4: Fuzzy Match       Levenshtein on id/name/label    │   │   │
│  │  │ S5: Type-Based ★NEW  "email" → type="email" fallback │   │   │
│  │  │ S6: Wildcard ★NEW    [id*='email'], [name*='email']  │   │   │
│  │  └────────────────────────────────────────────────────────┘   │   │
│  │                                                                │   │
│  │  ★ S5 Type-Based Hints:                                       │   │
│  │  email→type=email, password→type=password, date→type=date     │   │
│  │  phone→type=tel, number→type=number, url→type=url             │   │
│  │                                                                │   │
│  │  ★ S6 Composite Wildcard:                                     │   │
│  │  從 field_key 提取最長有意義單詞 → 構建 CSS 萬用選擇器          │   │
│  │  input[id*='keyword'], input[name*='keyword'],                │   │
│  │  textarea[placeholder*='keyword' i]                           │   │
│  └───────────────────────────────────────────────────────────────┘   │
│                                                                       │
│  ┌──────────┐   ┌────────────────┐   ┌──────────────────────────┐   │
│  │ 4. Submit │ → │ 5. Observe     │ → │ 6. Coverage Δ            │   │
│  │ _submit() │   │ ・error signal  │   │ ・line_before vs after   │   │
│  └──────────┘   │ ・success signal │   │ ・branch_before vs after │   │
│                  │ ・redirect       │   │ ・Istanbul collect       │   │
│                  └────────────────┘   └──────────────────────────┘   │
│                                                                       │
│  每 BATCH_SIZE(5) 筆 → _generate_adaptive_tests() 回饋生成            │
└──────────────────────────────────────────────────────────────────────┘
```

**動態 URL 跳過機制**:

| 結果 | 行為 |
|------|------|
| `redirect_no_fields` | 加入 skip set → 跳過同 URL template 的後續測試 |
| `no_visible_fields` | 加入 skip set |
| `no_form_fields` | 不跳過 (可能是 DOM 變動的一次性問題) |
| `validation_error` | 正常 — 測試觸發了後端驗證 |
| `success` | 正常 — 提交成功 |

### 17.8 Phase 3b — 多步序列執行 (Stateful Blasting)

```
┌──────────────────────────────────────────────────────────────────┐
│        Phase 3b: Sequential ISP 執行 (Stateful Blasting)         │
│                                                                   │
│  for each SequentialISPTestCase:                                  │
│                                                                   │
│  ┌──────────┐   ┌──────────┐   ┌──────────┐                     │
│  │  Step 1   │ → │  Step 2   │ → │  Step 3   │                     │
│  │  Navigate │   │  Navigate │   │  Navigate │   ← 步驟間不重設！  │
│  │  Fill     │   │  Fill     │   │  Fill     │     狀態向前傳遞    │
│  │  Submit   │   │  Submit   │   │  Submit   │                     │
│  └──────────┘   └──────────┘   └──────────┘                     │
│       ↓               ↓               ↓                          │
│  result_1        result_2        result_3                        │
│                                                                   │
│  Coverage Δ = (sequence_end) - (sequence_start)                  │
│  ├─ 整個序列視為一個 coverage 單位                                  │
│  └─ 序列完成後才重設到 AUT root                                    │
└──────────────────────────────────────────────────────────────────┘
```

**與 Phase 3 的關鍵差異**:

| 特性 | Phase 3 (單頁) | Phase 3b (序列) |
|------|---------------|----------------|
| 狀態重設 | 每筆測試後 reload | 序列結束後才重設 |
| 覆蓋率計算 | per-test Δ | per-sequence Δ |
| 目標分支 | 輸入驗證分支 | 狀態依賴分支 |
| 範例 | 填長字串觸發 maxlength check | 餘額=0 → 申請假 → insufficient balance |

### 17.9 Phase 4 — 報告生成

```
┌──────────────────────────────────────────────────────────────┐
│                    Phase 4: AuditReport                       │
│                                                               │
│  ┌──────────────────────────┐                                │
│  │ audit_report.json         │                                │
│  │ ├─ phase_1_abstraction    │                                │
│  │ │  ├─ graph_original      │    ┌───────────────────────┐  │
│  │ │  ├─ graph_simplified    │    │ simplified_graph.json  │  │
│  │ │  └─ input_pages_count   │    │ (輔助分析用)          │  │
│  │ ├─ phase_2_isp_plan       │    └───────────────────────┘  │
│  │ │  ├─ tests_planned       │                                │
│  │ │  └─ by_category         │                                │
│  │ ├─ phase_2b_sequential    │                                │
│  │ │  └─ sequences_planned   │                                │
│  │ ├─ phase_3_execution      │                                │
│  │ │  ├─ tests_executed      │                                │
│  │ │  ├─ with_coverage_gain  │                                │
│  │ │  └─ total_line/branch_Δ │                                │
│  │ ├─ phase_3b_sequential    │                                │
│  │ │  ├─ sequences_executed  │                                │
│  │ │  └─ with_coverage_gain  │                                │
│  │ ├─ coverage_comparison    │                                │
│  │ │  ├─ before              │                                │
│  │ │  └─ after               │                                │
│  │ ├─ test_results[]         │                                │
│  │ ├─ sequential_results[]   │                                │
│  │ └─ uncoverable_paths_hint │                                │
│  └──────────────────────────┘                                │
└──────────────────────────────────────────────────────────────┘
```

### 17.10 預算分配策略

```
Total Budget (e.g., 1800s)
├── Phase 1:   ~5s   (圖形抽象)
├── Phase 1.5: ~5%   (最多 90s, 活體充實)
├── Phase 2:   ~10s  (LLM ISP 生成)
├── Phase 2b:  ~10s  (LLM 序列生成)
├── Phase 3:   ~60%  (單頁執行, 最多 ~1080s)
├── Phase 3b:  ~30%  (序列執行, 最多 ~540s)
└── Phase 4:   ~5s   (報告生成)
```

### 17.11 三大核心創新之間的關係圖

```
┌─────────────────────────────────────────────────────────────────────┐
│                    三大核心創新的協作關係                             │
│                                                                     │
│  ┌─────────────────┐                                               │
│  │ ① Mutation-Aware │ ── 餵入 select options ──→ LLM               │
│  │    (灰箱升級)     │ ── 餵入 existing values ──→ ISP Prompt       │
│  │   Phase 1.5      │                                               │
│  └────────┬────────┘                                               │
│           │ 充實 FormContext                                        │
│           ▼                                                         │
│  ┌─────────────────┐   ┌──────────────────────────────────────┐    │
│  │ ② Sequential ISP │   │ ③ Element-Grounding                  │    │
│  │   (狀態鏈爆破)    │   │   (模糊語意匹配)                     │    │
│  │   Phase 2b + 3b  │   │   Phase 3 填值管線                   │    │
│  └────────┬────────┘   └──────────────────┬───────────────────┘    │
│           │                                │                        │
│           │ 生成多步驟序列                   │ 6-Strategy 確保                         │
│           │ (需要跨頁狀態)                   │ ISP 測試真正填入                         │
│           │                                │                        │
│           └──────────┬─────────────────────┘                       │
│                      ▼                                              │
│             ┌────────────────┐                                      │
│             │  覆蓋率提升      │                                      │
│             │  (新分支觸發)    │                                      │
│             └────────────────┘                                      │
└─────────────────────────────────────────────────────────────────────┘
```

### 17.12 DeepAudit 新增環境變數

| 變數 | 預設 | 說明 |
|------|------|------|
| `ENABLE_DEEP_AUDIT` | `0` | 啟用 6-Phase DeepAudit |
| `DEEP_AUDIT_SECONDS` | `1800` | 審計預算 (秒) |

### 17.13 DeepAudit 新增 AgentContext 欄位

```python
enable_deep_audit: bool                     # 消融開關
_deep_audit_executed: bool                  # 是否已執行
_deep_audit_budget: int                     # 審計預算秒數
_deep_audit_manager: DeepAuditManager       # Phase 3 adaptive 回饋用
_llm_service: LLMFormService                # LLM 後端 (from AgentLoopContext)
```

### 17.14 單元測試覆蓋

| 測試類別 | 數量 | 覆蓋的功能 |
|---------|------|-----------|
| `TestURLNormalisation` | 5 | URL 正規化 — 數字 ID、query、fragment |
| `TestSimplifyWebGraph` | 4 | 圖形簡化 — 合併、過濾、input 偵測 |
| `TestExtractFormContext` | 2 | 表單上下文萃取 — 欄位數、enrichment |
| `TestRuleBasedPlan` | 3 | 規則 ISP — 類別分布、空提交 |
| `TestLLMPlan` | 3 | LLM ISP — mock 生成、fallback |
| `TestAuditReport` | 2 | 報告序列化 |
| `TestSimplifiedGraphSerialisation` | 1 | 圖形序列化 |
| `TestFuzzyMatchField` | 6 | 模糊匹配 — id/name/label/placeholder |
| `TestURLValidation` | 3 | URL 幻覺防禦 |
| `TestJSONExtraction` | 7 | JSON 萃取 — 截斷、JS repeat、concat |
| `TestMutationAwareFormContext` | 4 | Mutation-Aware — options/values in to_dict |
| `TestSequentialISPTestCase` | 4 | Sequential ISP — to_dict、rule-based、LLM mock |
| `TestAuditReportSequential` | 2 | 報告含序列結果 |
| **合計** | **46** | |

---

## 附錄 A: 程式碼量統計

| 模組 | 檔案數 | 行數 |
|------|--------|------|
| `main.py` | 1 | 1,551 |
| `core/` | 9 | 2,747 |
| `infrastructure/` | 3 | 482 |
| `strategies/` | 6 | 2,724 |
| `agent_framework/` | 11 | 3,698 |
| **合計** | **30** | **~11,200** |
| `tests/` | 28 | ~4,000 |
| **總計 (含測試)** | **58** | **~15,200** |

---

## 18. DeepAudit V2：語義感知與多級協同架構

> 核心問題：「很多按鈕都沒有按過」— 現有架構僅追蹤 link/form，忽略大量 DOM 互動元素。

### 18.1 三級架構概覽

```
┌─────────────────────────────────────────────────────────────────────┐
│                        DeepAudit V2 三級架構                         │
│                                                                     │
│  Level 0 (確定性規則層)          ← 預設，BFS/tab/dropdown/idle       │
│    ├─ Shadow Observer：掃描所有 DOM 互動元素，標記未互動者             │
│    ├─ ΔElements：追蹤每步驟新發現的互動元素數                         │
│    ├─ Message Fingerprint：重複 toast/error 指數衰減                  │
│    └─ CRUD Expectation：Create 成功 → 注入 edit/delete 預期           │
│                                                                     │
│  Level 1 (弱 LLM 計劃器)        ← ΔCov=0 且 ΔElem=0 連續 5 步      │
│    ├─ 優先權重加權：Weight ∝ NewElemDiscovered / ActionSteps          │
│    ├─ Shadow 優先：從未互動過的元素排序靠前                            │
│    └─ Delta Yield：產出較多新元素的頁面獲得更高優先                    │
│                                                                     │
│  Level 2 (強 LLM 執行器)        ← Level 1 再停滯 5 步               │
│    ├─ Mission Briefing：包含 Shadow/ΔElem/失敗歷史/CRUD 期望          │
│    └─ 複用 _llm_exploration_rescue 但帶增強上下文                     │
└─────────────────────────────────────────────────────────────────────┘
```

### 18.2 Shadow Observer

**目的**: 發現 DOM 中所有互動元素（button、a、input、select、textarea、role=button 等），與已互動集合交叉比對，找出「看到但從未點擊」的元素。

```python
_SHADOW_INTERACTIVE_SELECTORS = (
    "a[href]", "button", "input:not([type='hidden'])",
    "select", "textarea", "[role='button']", "[role='link']",
    "[role='tab']", "[role='menuitem']", "[onclick]",
)
```

- **掃描時機**: 每個 step 在 `_track_coverage()` 後執行 `_shadow_observer_scan()`
- **資料結構**: `ctx._shadow_observed: set` — `"norm_url|selector"` 格式
- **整合點**: 當 idle strategy 無元素時，取 shadow 未互動清單嘗試點擊

### 18.3 ΔElements 追蹤

每步記錄新發現的 DOM 互動元素數量：

```python
ctx._delta_elements_history.append({
    "step": step, "url": current_url,
    "delta": new_count, "total": len(current_selectors),
})
```

用途：
- **Level 1 排序**: 頁面 ΔElem 產出多 → 元素排序靠前 (`_delta_yield = 0`)
- **升級判斷**: ΔCov = 0 且 ΔElem = 0 → 停滯計數器 +1

### 18.4 Message Fingerprint Store

```python
weight = decay_base ^ (occurrence_count - 1)
# 首次: 1.0, 第二次: 0.5, 第三次: 0.25 ...
```

- 將 toast/error message 正規化後取 MD5 摘要
- 追蹤出現次數，重複訊息指數衰減
- 低權重 (< 0.25) 的錯誤訊息降低重試優先度

### 18.5 CRUD Expectation Injection

Submit 成功且為 **Create** 類操作時：
1. 掃描結果頁面的 edit/delete/update 按鈕
2. 偵測到的按鈕注入 `ctx._crud_expectations` 佇列
3. Idle strategy 在無其他元素時消費此佇列

### 18.6 Level 升降機制

| 條件 | 動作 |
|------|------|
| ΔCov > 0 或 ΔElem > 2 | 降回 Level 0，重設停滯計數器 |
| ΔCov = 0 且 ΔElem = 0 連續 5 步 (L0) | 升至 Level 1 |
| Level 1 再連續 5 步無進展 | 升至 Level 2 |
| Level 2 執行 LLM 後有進展 | 降回 Level 0 |

### 18.7 Priority Weighting (Idle Element Sort Key)

```python
sort_tuple = (repeat_penalty,   # 0=fresh, 1=over-repeated
              shadow_bonus,     # 0=shadow-unseen(high), 1=normal
              delta_yield,      # 0=high-yield page, 1=normal
              api_score,        # 0=triggered APIs, 1=no
              action_score,     # 0=CRUD/toolbar, 1=other
              type_priority_val) # 0=checkbox, 1=button, 2=input, 3=link
```

### 18.8 新增 AgentContext 欄位

```python
# DeepAudit V2 master switch
enable_deep_audit_v2: bool = False

# Shadow Observer
_shadow_observed: set           # "norm_url|selector" 已觀察集合
_shadow_last_snapshot: Dict     # norm_url -> set of selectors

# ΔElements
_delta_elements_history: List   # [{step, url, delta, total}]
_delta_prev_element_count: int

# Message Fingerprint
_msg_fingerprints: Dict         # msg_hash -> occurrence_count
_MSG_DECAY_BASE: float = 0.5

# CRUD Expectations
_crud_expectations: deque       # [{url, selector, text, step}]

# Level Orchestrator
_deep_audit_level: int = 0     # 0/1/2
_level_step_counts: Dict       # level -> steps
_level_zero_stall: int = 0
_LEVEL_ESCALATION_THRESHOLD: int = 5
```

### 18.9 環境變數

| 變數 | 預設 | 說明 |
|------|------|------|
| `ENABLE_DEEP_AUDIT_V2` | `0` | 啟用 DeepAudit V2 三級架構 |

### 18.10 Launcher 整合

- 新增 "DeepAudit V2 (3-Level)" 功能開關
- 新增 `full+v2` ablation preset
- Stage 顯示格式: `[L0] Idle Strategy (👁42/🔴15/Δ3)`
  - 👁 = Shadow 觀察總數, 🔴 = 未互動數, Δ = 本步新增
