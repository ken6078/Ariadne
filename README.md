## AIGuide Python Agent Framework

This folder contains a Python-first Domain Layer for agent planning logic.

### Installation

```bash
./setup_env.sh --venv      # Python deps + Chromium, then verify
python check_env.py        # re-check the environment any time
```

See [INSTALL.md](INSTALL.md) for prerequisites (Docker, API keys, the AUT
images) and troubleshooting.

### Domain entities

- `Resource`: typed resource with `type`, `value`, and lifecycle `status`.
- `PlanningNode`: task node with `goal`, `pre_conditions`, `post_conditions`, `status`, and `child_nodes`.
- `StateNode`: directed-state node with `ui_hash`, `url`, and `captured_resources`.
- `NavigationEdge`: directed transition edge with `action_type` and `target_locator`.
- `ResourcePool`: manager for all discovered resources.
- `TaskGraph`: maintains node/resource relationships and provides:
	- `add_dependency(parent_goal_id, child_node)`
	- `resolve_node(goal_id)`

### Clean Architecture rule

- The Domain Layer must remain pure Python logic.
- Do not import network/browser/automation frameworks in this layer.

## Use Case Layer

### Core business rules

- `ResourcePool`: use-case level resource scheduling view.
- `TaskOrchestrator`: accepts a high-level goal, checks `ResourcePool`, and auto-generates child task paths when resources are missing.
- `CausalInferenceEngine`: receives execution failure signals and dynamically repairs `TaskGraph` paths (for example, switching from consumed-resource paths to producer paths).
- `RestartPlanUseCase`: coordinates `PlanningTree`, `ResourcePool`, and `DirectedGraph` on restart:
	- stores failure context into `ExecutionHistory`
	- resets FAILED/ACTIVE nodes to PENDING
	- supports `keep_resources` policy (for example, keep `CREDENTIAL`)
	- clears directed graph temporary states and resets navigation failure weights
	- provides `should_restart()` based on threshold or environment-crash detection
- `ResourceDrivenDispatcher`: selects next executable PENDING node by resource readiness and activates it; can trigger prerequisite producer insertion when resources are missing.
- `CausalRecoveryLogic`: when a node is FAILED, finds missing resources, injects producer template nodes before retry, and resets the failed node back to PENDING via compensation reset.

### Ports (Abstract Interfaces)

- `BrowserPort.execute_action(command: ActionCommand) -> ActionResult`
- `LLMPort.analyze_page(request: PageAnalysisRequest) -> PageAnalysisResult`

## Adapter Layer

### Interface adapters

- `SemanticAnalyzer`: converts LLM natural language/JSON suggestions into Domain `Action` objects and classifies semantic role (`PRODUCER` / `CONSUMER`).
- `DOMParser`: simplifies Playwright-captured raw HTML and converts it into `StateNode` with resource-relevance hints in `captured_resources`.
- `FailureTranslator`: translates browser/tool failures (for example, `Timeout`, `Text not found`) into use-case level causal failure reports (`FailureSignal`).
- `ResourceAwareViewport`: filters noisy DOM by `current_node.required_resources`, keeps only semantically relevant interactive elements.
- `VerificationAuditor`: converts infrastructure evidence (HTTP status, page text markers, error payloads) into `PlanningStatus.SUCCESS/FAILED` with error context.
- Compatibility wrappers kept: `WebPageAdapter` and `LLMResponseAdapter`.

## Infrastructure Layer

### Framework implementation (Playwright only here)

- `PlaywrightDriver`: concrete `BrowserPort` implementation for browser startup, click, input/fill, screenshot, and state observation.
- `DependencyInjector`: reads environment variables (such as `ENABLE_PLAYWRIGHT`, `PLAYWRIGHT_HEADLESS`, `PLAYWRIGHT_TIMEOUT_MS`, `AUT_ROOT_URL`, `BROWSER_DRIVER`) and injects runtime dependencies.
- `main.py`: starts the full loop through orchestrator + browser driver.
- `MockDriver`: drop-in replacement for `PlaywrightDriver`; upper layers remain unchanged.

### Run tests

```bash
cd /home/maple/AgentOccam/web-crawler/git-repository/aiguide_python
python -m unittest tests/test_task_graph.py tests/test_use_cases.py tests/test_ports.py -v
python -m unittest tests/test_adapters.py -v
python -m unittest tests/test_infrastructure.py -v
```

## Recent Result Review

更新日期：`2026-05-06`

最近一次跨 AUT 檢查，主要看的是：

- `results/latest_phpmyadmin`
- `results/latest_petclinic`
- `results/latest_faveo`
- `results/latest_nodebb`

### Observed patterns

| AUT | Result snapshot | Main issue |
|---|---:|---|
| `phpMyAdmin` | `98.89% line / 57.29% branch` | 後期掉進 `/doc/html/*` 文件頁循環，`DeadEndBanner`、`ShadowForce`、`WorkflowCycle` 互相把 docs 頁喚醒 |
| `Petclinic` | `85.47% line / 98.61% branch` | `Add New Pet` 提交後撞到 `already in use`，顯示 historical payload replay 可能重用到舊值 |
| `Faveo` | `99.19% line / 96.72% branch` | `/public/getticket` 大表單被 `SelectCombo` 與 DOM 噪音拖慢，StepBudget 容易耗盡 |
| `NodeBB` | `59.18% line / 34.83% branch` | 仍會卡在 user-form family；雖然 state 已較穩定，但策略仍可能把「卡住」誤判成 `depth-heavy` |

### Changes landed from this review

1. `Off-target documentation suppression`
   - 對 `doc/docs/documentation/manual/help/guide` 類頁面做泛用偵測。
   - idle exploration、shadow clicks、cold-storage awaken 都會避免把文件頁重新當成高價值目標。
   - 目的：切掉 phpMyAdmin 那種高 coverage 後期還在 docs 站打轉的浪費。

2. `Duplicate-conflict replay suppression`
   - 如果互動歷史已經出現 `already exists`、`already in use`、`duplicate`、`taken` 這類失敗訊號，就不要再重播同組 payload。
   - graph-memory replay、similarity replay、historical payload overlay 都會一起避開。
   - 目的：切掉 Petclinic 這種 uniqueness collision 後還一直重試舊值的情況。

3. `latest/latest_<aut> alias repair`
   - launcher 讀取 results 前，會先修正 stale `latest` 與 `latest_<aut>` symlink。
   - 目的：避免 GUI 指到舊 run，讓觀察結果和實際最新 run 脫節。

4. `Large-form submit-first`
   - 對像 Faveo `/public/getticket`、NodeBB settings 這類「欄位多、select 多、而且已 stall」的頁面，優先走 targeted submit。
   - `SelectCombo` 在這類 stalled large-form 上會先退讓，不再搶走整步預算。

5. `Workflow Commitment Policy`
   - 對已經顯示出 workflow 訊號的 family，不會因為旁邊 sibling/list/filter 頁很多就立刻跳開。
   - 策略順序改成：`先完成導向` → `stall 到門檻後讓 LLM / audit 幫忙` → `仍無效才允許退出`。
   - 目的：避免像 NodeBB、MERN 這種剛進到可能有價值 corridor，又被相似 family 拉走。

6. `LLM Family Audit Reviewer`
   - 只在 `Periodic Family Audit` stalled、且 rule-based audit 沒有明確 breakout 時觸發。
   - LLM 只做 family 級 reranking，不直接接管每一步動作；真正 enqueue / cooldown / focus 還是交給 rule engine。
   - 目的：在多個都不太好的 family 候選中，幫 agent 猜測下一個更像突破口的 corridor。
   - 現狀：保留為實驗功能，但預設關閉；需明確勾選後才會參與新 run。

7. `Workflow Commitment Policy`
   - 對已經顯示 workflow 訊號的 family，嘗試限制 agent 在短窗口內先完成該流程，再考慮跳離。
   - 目的：避免 agent 剛進到可能有價值的 corridor，就被 sibling/list/filter 頁拉走。
   - 現狀：保留為實驗功能，但預設關閉；目前結果顯示它可能讓 agent 在錯的 family 停留過久。

### Why these fixes matter

- 這一輪的重點不是再多加 AUT-specific hack，而是把共通問題往上抽成泛用規則。
- 現在比較確定：
  - `NodeBB` 的早期 state explosion 已不是主因。
  - `phpMyAdmin` 的主要浪費來自 off-target docs。
  - `Petclinic` 的主要浪費來自 duplicate replay。
  - `Faveo` 的主要浪費來自大表單的探索順序與 DOM 噪音。
  - `NodeBB` / `MERN` 後續更大的問題，是 family acquisition 與 workflow commitment，不只是單步互動成敗。
  - `LLM Family Audit Reviewer` 與 `Workflow Commitment Policy` 目前仍屬實驗策略，不應作為穩定 baseline 預設開啟。

### Next recommended changes

1. `Noise-aware DOM filtering`
   - 降低 `phpdebugbar`、debug dump、長 script 文本對表單判讀的污染。

2. `Adaptive-profile escape hatch`
   - 若同一 form state 重訪過高，應強制退出 `depth-heavy`，避免像 NodeBB 一樣把「卡住」誤判成「值得深挖」。

3. `Cold-storage wake-up hygiene`
   - 被判成 repeated dead-end 的頁面，不該太容易被 workflow/cold-storage 再次喚醒。

### Verification notes

這一輪文件化前，已確認以下檢查通過：

```bash
python -m py_compile aiguide_standalone/main.py \
  aiguide_standalone/strategies/testing.py \
  aiguide_standalone/strategies/exploration.py \
  aiguide_standalone/launcher.py \
  aiguide_standalone/agent_launcher.py

python -m unittest \
  aiguide_standalone.tests.test_bfs_temac \
  aiguide_standalone.tests.test_agent_launcher \
  aiguide_standalone.tests.test_visual_overlay_similarity
```
