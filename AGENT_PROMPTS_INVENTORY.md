# Agent 中使用的 Prompt 清單

## 概述
本文檔整理 aiguide_standalone 代碼中所有 LLM 調用使用的 system/user prompt。按三大核心階段分類：
1. **Perception & Analysis** (感知與分析)
2. **Decision & Execution** (決策與執行)
3. **Feedback & Evaluation** (回饋與評估)

---

# 第一階段：Perception & Analysis（感知與分析）

## 1. 表單成功偵測層（Form Success Detector）

### P1.1 判斷表單提交結果
**位置**: `strategies/form_success_detector.py:420–443`  
**功能**: 比較表單提交前後頁面，判斷成功或失敗（**感知與分析** — 觀察狀態變化）

**System Prompt**:
```
You are a web testing expert. You analyzed a form submission by comparing 
the page before and after clicking submit. The page structure is very similar 
(high cosine similarity), so the change is subtle. 
Based on the diff of visible text, determine if the form submission SUCCEEDED or FAILED.

Rules:
- If you see error messages (e.g. 'invalid credentials', 'field is required', 
'incorrect password') → FAILED
- If the page shows a dashboard, welcome message, or different content → SUCCEEDED
- If the page is essentially identical (same form, same fields) → FAILED
- If you see a success toast or redirect indication → SUCCEEDED

Reply in JSON: {"success": true/false, "reasoning": "brief explanation"}
```

**User Prompt**:
```
Form type: {form_type}
URL before: {pre_url}
URL after: {post_url}
Error messages found: {errors if errors else 'none'}

Text diff (before vs after):
{diff_text[:self.MAX_DIFF_LEN]}
```

**參數**: `temperature=0.1, max_tokens=256`

---

## 2. 狀態頁面描述層（State Summarization）
**位置**: `strategies/targeted_planning.py:999–1065`  
**功能**: 根據覆蓋率與已訪頁面，生成最大化代碼覆蓋的測試任務清單

**System Prompt**:
```
You are a coverage-directed web test task generator.
Your goal: generate specific test tasks that will maximise code coverage 
in areas the automated agent has NOT yet explored.

You will receive:
1. State descriptions — what each visited page does
2. State transition graph — how pages are connected
3. Coverage report — bottom 50 least-covered source files
4. Visited URLs — pages the agent has already explored

If Admin Stuck Virtual Role Memory is provided, prioritize it before 
inventing new broad navigation tasks. These are workflows where the 
admin session got stuck; the virtual role is only a testing motivation, 
not a real account switch.

Use Chain-of-Thought reasoning:
Step 1: What functionality does this web application provide?
Step 2: What has the agent already explored vs missed?
Step 3: Which low-coverage source files correlate with unvisited functionality?
Step 4: Generate specific test tasks targeting those coverage gaps.

Each task should specify:
- target_url: the starting page URL
- description: what to test (e.g. 'test pagination on user list')
- actions: sequence of semantic actions. For click/fill/select use 
{"type": "click|fill|select", "target_description": 
"visible semantic widget description", "value": "optional"}. 
For navigate use {"type": "navigate", "target_url": "URL"}.
- reasoning: why this task should improve coverage

Do NOT output CSS selectors, XPath, element ids, observer ids, or pixel 
coordinates. The executor will ground each semantic target against the 
live structured page.

Reply in JSON: {"reasoning": "...", "tasks": [...]}
Generate 5-10 high-impact tasks.
```

**User Prompt**:
```
{app_info}
Current coverage: {line_pct:.1f}% line, {branch_pct:.1f}% branch

=== Page State Descriptions ===
{states_text}

=== State Transition Graph ===
{stg_summary}

=== Low-Coverage Source Files (bottom 50) ===
{coverage_text}

=== Visited URLs (last 50) ===
{visited_text}

[Optional] === Admin Stuck Virtual Role Memory ===
{stuck_memory}

[Optional] === Live Opportunity Scope ===
Target URL: {opportunity_scope['url']}
Allowed URL family: {opportunity_scope['family']}
Opportunity score: {opportunity_scope['score']}
Visible live widgets: [...]
```

**參數**: `temperature=0.4, max_tokens=4096`

---

### P3.2 狀態簡化與描述
**位置**: `strategies/targeted_planning.py:724–740`  
**功能**: 為簡化的頁面叢集生成功能描述

**System Prompt**:
```
You are a web application analyst. Given a simplified cluster of similar pages, 
describe the shared functionality in 2-3 sentences and list the most important 
features a test agent should verify. Reply in JSON: 
{"description": "...", "functionality": ["...", ...]}
```

**User Prompt**:
```
Representative URL: {rep_url}
Page family: {page_family}
State count: {cluster.get('state_count', 0)}
Form roles: {', '.join(roles) if roles else 'none'}
Action labels: {', '.join(actions) if actions else 'none'}
Hints: {', '.join(hints) if hints else 'none'}
Max elements: {cluster.get('max_elements', 0)}
```

**參數**: `temperature=0.2, max_tokens=384`

---

### P3.3 單頁狀態描述
**位置**: `strategies/targeted_planning.py:866–880`  
**功能**: 轉換每個訪問頁面的元數據為自然語言描述

**System Prompt**:
```
You are a web application analyst. Given a page URL and its 
interactive elements, describe what functionality this page provides 
in 2-3 sentences. Also list the key functionalities as bullet points.
Reply in JSON: {"description": "...", "functionality": ["...", ...]}
```

**User Prompt**:
```
URL: {sn.url}
Form fields ({len(form_fields)}): {', '.join(e.semantic_role for e in form_fields[:10])}
Buttons ({len(buttons)}): {', '.join(e.text for e in buttons[:10])}
Links ({len(links)}): {', '.join(e.text for e in links[:10])}
All elements:
<{tag}> '{text}' (type={element_type}, role={semantic_role})
...
```

**參數**: `temperature=0.2, max_tokens=512`

---

### P3.4 動態任務執行者（Live Task Planner）
**位置**: `strategies/targeted_planning.py:1354–1383`  
**功能**: 選擇下一個動作以推進當前頁面上的任務

**System Prompt**:
```
You are a coverage-directed web GUI task executor.
Choose exactly one next action from the live observed widget inventory. 
Do not invent widgets, selectors, text labels, URLs, or later workflow steps.
The Navigator already brought the browser to the target page. Prefer an 
interaction that advances the task on this page. If no listed widget can 
advance the task, return abort.
Allowed action types: click, fill, select. Choose an action type listed 
in the selected widget's allowed_actions. For fill/select include a short 
safe value. Choose only an observer_id that appears in widgets. If a prior 
history item has grounding='failed', avoid repeating that incompatible 
observer/action pair.
Reply as JSON only: 
{"status":"act|done|abort","reason":"...","action":{"type":"click|fill|select","observer_id":"el_...","value":"optional"}}
```

**User Prompt** (JSON object):
```json
{
  "task": {
    "description": "...",
    "reasoning": "...",
    "target_url": "...",
    "planned_semantic_hints": [...]
  },
  "current_url": "...",
  "actions_already_taken": [...],
  "widgets": [...]
}
```

**參數**: `temperature=0.1, max_tokens=512`

---

## 4. 欄位分類層（LLM Field Classifier）

### P4.1 未知表單欄位分類
**位置**: `core/llm_field_classifier.py:180–210`  
**功能**: 將未知表單欄位分類並推斷其語義角色

**System Prompt** (模板):
```
_FIELD_CLASSIFY_PROMPT.format(
    aut_url=aut_url,
    page_url=page_url,
    page_title=page_title,
    known_fields=known_fields,
    unknown_fields=fields_desc
)
```

**User Prompt**:
```
Classify these unknown form fields.
```

**參數**: `temperature=0.3, max_tokens=2048`

---

## 5. 語義決策層（Semantic Decider）

### P5.1 GUI 測試邏輯動作決策
**位置**: `core/semantic_decider.py:40–105`  
**功能**: 決定下一個邏輯動作（不使用選擇器/XPath/像素座標）

**System Prompt**:
```
You are the Semantic Decider in a GUI testing agent. Decide the next 
logical action only. Do not choose CSS selectors, XPath, pixels, 
coordinates, bounding boxes, or observer_id values. A separate Widget 
Matcher will locate the target widget from your semantic description. 
Return one JSON object and no prose.
```

**User Prompt**:
```
Goal:
{goal or '(no explicit goal; maximize meaningful feature coverage)'}

Current page:
- url: {snapshot.get('url', '')}
- title: {snapshot.get('title', '')}
- page_type: {snapshot.get('page_type', '')}
- ready_state: {snapshot.get('ready_state', '')}

[Elements summary]
[Recent actions history]
[Graph plan context]
```

**參數**: `temperature=0.2, max_tokens=700`

---

## 6. 卡住路徑分析層（Stuck Path Analyzer）

### P6.1 故障根因分析
**位置**: `core/stuck_path_analyzer.py:100–150`  
**功能**: 分析 agent 卡住的根本原因並提出建議

**System Prompt**:
```
You are a web testing diagnostician. The agent got stuck at a state 
and cannot make progress. Analyze the stuck record and provide:
1. Root cause (why the agent is stuck)
2. Diagnosis (what went wrong)
3. Suggestions for recovery (list 2-3 recovery strategies)

Reply in JSON:
{
  "root_cause": "...",
  "diagnosis": "...",
  "suggestions": ["strategy1", "strategy2", ...]
}
```

**User Prompt** (包含):
```
URL: {rec.url}
Current page state: {rec.page_state}
Step: {rec.step}

Form fields on page: {...}
Error messages:
  - ...

Recent actions before stuck:
  - ...

Rule engine failures:
  - step=N: action | errors=[...]
```

**參數**: `temperature=0.3, max_tokens=512`

---

## 7. 深度審計層（Deep Audit）

### P7.1 API 請求檢測與分類
**位置**: `core/deep_audit.py:720`  
**功能**: 檢測與分類頁面發起的 API 請求

**參數**: （詳細 prompt 需要讀取）

### P7.2 表單角色識別
**位置**: `core/deep_audit.py:847`  
**功能**: 識別表單類型（登入、註冊、搜尋等）

**參數**: （詳細 prompt 需要讀取）

### P7.3 DOM 結構變更偵測
**位置**: `core/deep_audit.py:1968`  
**功能**: 偵測動作前後的 DOM 變化

**參數**: （詳細 prompt 需要讀取）

---

## 8. LLM 服務層（LLM Service）

### P8.1 LLM 文本摘要
**位置**: `core/llm_service.py:270, 327, 414, 474, 641, 740, 887, 1002`  
**功能**: 多種文本摘要、分析、推論任務

**參數**: 
- `temperature=0.0` 用於確定性任務（摘要、分類）
- `temperature=0.2–0.3` 用於創意任務
- `max_tokens=600–1500`

---

## 總結：Prompt 策略

| 層級 | 功能 | 溫度 | 目的 |
|------|------|------|------|
| Recovery | 尋找登陸替代方案 | 0.2 | 診斷與修復 |
| Form Success | 判斷表單結果 | 0.1 | 確定性判定 |
| Planning | 任務生成 | 0.4 | 創意探索 |
| Field Classify | 欄位分類 | 0.3 | 平衡推論 |
| Semantic Decide | 動作決策 | 0.2 | 穩健決策 |
| Stuck Analysis | 故障診斷 | 0.3 | 根因分析 |
| Deep Audit | 結構分析 | 0.2 | 頁面特徵提取 |

---

## 後續改進建議

1. **Prompt 版本控制**: 將所有 prompt 抽出到 `prompts/` 目錄，使用版本號管理
2. **A/B 測試**: 記錄每個 prompt 版本的成功率、LLM 呼叫成本、回應品質
3. **動態微調**: 根據 AUT 特性（form-heavy vs navigation-heavy）調整 prompt 
4. **多語言支持**: 為不同語言的 AUT 準備本地化 prompt
5. **統計一致性**: 確保各層 prompt 的溫度參數與用途相符

