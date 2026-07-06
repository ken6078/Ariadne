# Agent 中使用的 Prompt — 按三大階段分類

## 概述
本文檔整理 aiguide_standalone 代碼中所有 LLM 調用使用的 system/user prompt。按三大核心階段重新分類：
1. **Perception & Analysis** (感知與分析) — 理解頁面、抽象狀態、識別語義
2. **Decision & Execution** (決策與執行) — 生成任務、選擇動作、執行計劃
3. **Feedback & Evaluation** (回饋與評估) — 分析失敗、診斷問題、更新記憶

---

# 第一階段：Perception & Analysis（感知與分析）

## 層級 1.1：表單成功判定（Form Success Detection）

### P1.1.1 判斷表單提交結果
**位置**: `strategies/form_success_detector.py:420–443`  
**功能**: 比較表單提交前後頁面，判斷成功或失敗（觀察狀態變化）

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

## 層級 1.2：頁面狀態描述（State Summarization）

### P1.2.1 頁面叢集功能描述
**位置**: `strategies/targeted_planning.py:724–740`  
**功能**: 為簡化的頁面叢集生成功能描述（抽象相似頁面特徵）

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

### P1.2.2 單頁自然語言描述
**位置**: `strategies/targeted_planning.py:866–880`  
**功能**: 轉換每個訪問頁面的元數據為自然語言描述（理解單一頁面功能）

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

## 層級 1.3：欄位語義分類（Field Classification）

### P1.3.1 未知表單欄位推論
**位置**: `core/llm_field_classifier.py:180–210`  
**功能**: 將未知表單欄位分類並推斷其語義角色（結構化欄位理解）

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

## 層級 1.4：深度頁面審計（Deep Audit）

### P1.4.1 API 請求檢測與分類
**位置**: `core/deep_audit.py:720`  
**功能**: 檢測與分類頁面發起的 API 請求（觀察頁面副作用）

**參數**: `temperature=0.2, max_tokens=...` 

---

### P1.4.2 表單角色識別
**位置**: `core/deep_audit.py:847`  
**功能**: 識別表單類型（登入、註冊、搜尋等）（語義角色推論）

**參數**: `temperature=0.2, max_tokens=...`

---

### P1.4.3 DOM 結構變更偵測
**位置**: `core/deep_audit.py:1968`  
**功能**: 偵測動作前後的 DOM 變化（狀態轉移觀察）

**參數**: `temperature=0.2, max_tokens=...`

---

## 層級 1.5：LLM 服務層通用分析（LLM Service）

### P1.5.1 多用途文本摘要與分析
**位置**: `core/llm_service.py:270, 327, 414, 474, 641, 740, 887, 1002`  
**功能**: 多種文本摘要、分類、推論任務（多層面感知）

**參數**: 
- `temperature=0.0` 用於確定性任務（摘要、分類）
- `temperature=0.2–0.3` 用於推論任務
- `max_tokens=600–1500`

---

---

# 第二階段：Decision & Execution（決策與執行）

## 層級 2.1：覆蓋度導向規劃（Coverage-Directed Planning）

### D2.1.1 產生高影響測試任務（Task Generation）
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

## 層級 2.2：語義決策（Semantic Decision Making）

### D2.2.1 GUI 邏輯動作決策
**位置**: `core/semantic_decider.py:40–105`  
**功能**: 決定下一個邏輯動作（不使用選擇器/XPath/像素座標），接收感知層的頁面快照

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

## 層級 2.3：動作執行（Action Execution）

### D2.3.1 動態任務執行者（Live Task Planner）
**位置**: `strategies/targeted_planning.py:1354–1383`  
**功能**: 選擇下一個動作以推進當前頁面上的任務，直接與頁面互動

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

## 層級 2.4：恢復策略（Recovery Strategy）

### D2.4.1 尋找登陸替代方案
**位置**: `strategies/recovery.py:172–195`  
**功能**: 在登陸頁面尋找「註冊/建立帳號」入口，作為失敗恢復決策

**System Prompt**:
```
You are a web page analyst. The user is on a LOGIN page and needs to find 
a REGISTRATION / SIGN-UP entry point on this page.

Analyse the page content and interactive elements to determine if there is 
a way to REGISTER or CREATE A NEW ACCOUNT.

Reply with ONLY a JSON object:
{
  "has_registration": true/false,
  "method": "link|button|none",
  "target": "URL or CSS selector",
  "reasoning": "one-sentence explanation"
}
```

**User Prompt**:
```
Current URL: {p.url}
Visible text:
{visible_text[:1500]}

Interactive elements ({len(elements_desc)}):
  <{tag}> text='{text}' href='{href}' sel='{selector}'
  ...
```

**參數**: `temperature=0.2, max_tokens=512`

---

---

# 第三階段：Feedback & Evaluation（回饋與評估）

## 層級 3.1：卡住路徑診斷（Stuck Path Analysis）

### F3.1.1 故障根因分析
**位置**: `core/stuck_path_analyzer.py:100–150`  
**功能**: 分析 agent 卡住的根本原因並提出修復建議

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

---

# 流程整合：Prompt 在三階段的角色

## Perception → Decision → Feedback 流程

```
┌─────────────────────────────────────────────────────────┐
│ PERCEPTION & ANALYSIS 感知與分析                        │
├─────────────────────────────────────────────────────────┤
│ • P1.1: 表單成功判定                                    │
│ • P1.2: 頁面描述（叢集、單頁）                          │
│ • P1.3: 欄位分類                                        │
│ • P1.4: 深度審計（API、表單角色、DOM）                │
│ • P1.5: 通用文本分析                                    │
│                                                         │
│ 輸出：Sitemap（狀態圖）、Plantree（計劃樹）            │
└────────────┬────────────────────────────────────────────┘
             │
             ↓
┌─────────────────────────────────────────────────────────┐
│ DECISION & EXECUTION 決策與執行                         │
├─────────────────────────────────────────────────────────┤
│ • D2.1: 覆蓋度導向規劃（任務生成）                      │
│ • D2.2: 語義決策（下一動作）                            │
│ • D2.3: 動態任務執行（直接互動）                        │
│ • D2.4: 恢復策略（失敗時尋找替代）                      │
│                                                         │
│ 輸出：行動序列、任務進度、測試結果                      │
└────────────┬────────────────────────────────────────────┘
             │
             ↓
┌─────────────────────────────────────────────────────────┐
│ FEEDBACK & EVALUATION 回饋與評估                        │
├─────────────────────────────────────────────────────────┤
│ • F3.1: 故障根因分析                                    │
│         根據卡住事件、覆蓋率、LLM診斷更新記憶          │
│                                                         │
│ 輸出：診斷報告、修復建議、記憶更新                      │
└────────────┬────────────────────────────────────────────┘
             │
             └──→ 回饋到 Perception（更新 Sitemap/Plantree）
```

---

## 溫度參數策略

| 階段 | 層級 | Prompt | 溫度 | 目的 |
|------|------|--------|------|------|
| P | 1.1 | 表單成功判定 | 0.1 | 確定性判定 |
| P | 1.2–1.4 | 頁面理解、分類 | 0.2–0.3 | 平衡推論 |
| D | 2.1 | 任務生成 | 0.4 | 創意探索 |
| D | 2.2–2.4 | 決策、執行 | 0.1–0.2 | 穩健選擇 |
| F | 3.1 | 故障診斷 | 0.3 | 多面向分析 |

---

## 後續改進建議

1. **Prompt 版本控制**: 將所有 prompt 抽出到 `prompts/` 目錄，使用版本號管理
2. **A/B 測試**: 記錄每個 prompt 版本的成功率、LLM 呼叫成本、回應品質
3. **動態微調**: 根據 AUT 特性（form-heavy vs navigation-heavy）調整 prompt 
4. **多語言支持**: 為不同語言的 AUT 準備本地化 prompt
5. **統計一致性**: 確保各層 prompt 的溫度參數與用途相符

