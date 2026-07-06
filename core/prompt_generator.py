"""Prompt Generator — builds LLM system prompts with Failure History Injection.

When the state machine transitions from RULE → LLM_DIAGNOSIS, this module
injects previously failed input combinations into the system prompt so the
LLM avoids repeating them and provides fresh strategies.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional


def build_diagnostic_prompt(
    *,
    page_url: str = "",
    page_title: str = "",
    visible_text: str = "",
    error_messages: Optional[List[str]] = None,
    recent_actions: Optional[List[str]] = None,
    stall_steps: int = 0,
    error_containers: Optional[List[str]] = None,
    form_fields: Optional[List[Dict[str, str]]] = None,
    node_delta: int = 0,
    trigger_reason: str = "",
    failure_history: Optional[List[Dict[str, Any]]] = None,
    rule_failure_log: Optional[List[Dict[str, Any]]] = None,
    # Coverage-Aware fields (Layer 4)
    coverage_line_pct: float = 0.0,
    coverage_branch_pct: float = 0.0,
    visited_urls: Optional[List[str]] = None,
    unvisited_known_routes: Optional[List[str]] = None,
    available_roles: Optional[List[str]] = None,
    # Causal WebGraph (simplified)
    simplified_graph: Optional[Dict[str, Any]] = None,
) -> tuple:
    """Build (system_prompt, user_prompt) for LLM diagnostic reasoning.

    Parameters
    ----------
    failure_history : list of dicts, each with keys:
        - attempt: int
        - actions: list of action dicts that were tried
        - error_feedback: list of error strings seen after the attempt
    trigger_reason : why LLM mode was triggered (INPUT_ERROR, SAME_URL_STUCK, ERROR_TOAST)

    Returns
    -------
    (system_prompt: str, user_prompt: str)
    """

    # ── System prompt ────────────────────────────────────────────────
    system_parts = [
        "You are a web application test agent diagnostic expert. "
        "Analyse the current situation and produce a JSON recovery plan.\n",
        "Capabilities:\n"
        "1. SEMANTIC DISAMBIGUATION — when form fields conflict or are ambiguous, "
        "determine which field to fill first and with what type of data.\n"
        "2. CAUSAL PREREQUISITE INFERENCE — when an action fails, reason about what "
        "prerequisite steps might be needed (e.g. must create an account before configuring, "
        "must enable a feature before its settings appear).\n"
        "3. ERROR FEEDBACK INTERPRETATION — parse error messages and suggest concrete fixes "
        "(correct value format, different field order, missing required fields).\n",
        "Reply with ONLY a JSON object (no markdown, no explanation outside JSON):\n"
        "{\n"
        '  "diagnosis": "one-sentence summary of the problem",\n'
        '  "primary_attempt": {\n'
        '    "actions": [\n'
        '      {"type": "navigate|click|fill|back|skip|wait|request_elevation", '
        '"selector": "CSS selector or null", '
        '"value": "value or null", '
        '"role": "role name when requesting elevation (optional)", '
        '"reason": "why this action"}\n'
        "    ]\n"
        "  },\n"
        '  "alternative_attempts": [\n'
        "    {\n"
        '      "actions": [same format as above],\n'
        '      "rationale": "why this alternative might work"\n'
        "    }\n"
        "  ],\n"
        '  "confidence": 0.0 to 1.0\n'
        "}\n\n"
        "IMPORTANT: primary_attempt is your best fix for the current obstacle.\n\n"
        "【自動權限提升 — Auto Elevation】\n"
        "When you observe ANY of the following error signals, you MUST include a "
        "request_elevation action in primary_attempt:\n"
        "  • HTTP 403 / 401 indicators in error messages or toasts\n"
        "  • Text containing 'permission denied', 'forbidden', 'not authorized', 'access denied'\n"
        "  • Page redirected to a login/sign-in URL unexpectedly\n"
        "  • A 'permission wall' trigger reason in the context\n"
        "To request elevation: {\"type\": \"request_elevation\", \"role\": \"<role>\", "
        "\"reason\": \"<quote the exact error signal you observed>\"}\n"
        "The system handles the actual credential switch — you only provide the role name "
        "and the error evidence. Do NOT guess or fabricate error signals.",
    ]

    # ── Coverage-Aware Routing (Layer 4) ──────────────────────────────
    if coverage_line_pct > 0 or unvisited_known_routes:
        cov_parts = [
            "\n\n【覆蓋率感知導航 Coverage-Aware Routing】"
        ]
        if coverage_line_pct > 0:
            cov_parts.append(
                f"Current coverage: line={coverage_line_pct:.1f}%, branch={coverage_branch_pct:.1f}%."
            )
        if stall_steps >= 8:
            cov_parts.append(
                f"COVERAGE STALL: No coverage gain for {stall_steps} consecutive steps. "
                "The agent is stuck. Consider navigating to a completely different section "
                "of the application to discover new code paths."
            )
        if unvisited_known_routes:
            cov_parts.append(
                "The following routes are KNOWN from prior test runs but have NOT been "
                "visited in this session. When you are stuck or stalled, prioritize "
                "navigating to one of these unvisited routes to maximize coverage:"
            )
            for route in unvisited_known_routes:
                cov_parts.append(f"  - {route}")
        system_parts.append("\n".join(cov_parts))

    # ── Failure History Injection ─────────────────────────────────────
    if failure_history:
        history_json = json.dumps(failure_history, indent=2, ensure_ascii=False)
        system_parts.append(
            "\n\n【重要：已知失敗嘗試】\n"
            "底下的自動化規則（Rule-based Engine）剛才已經嘗試過以下輸入組合，"
            "但皆以失敗告終：\n"
            f"{history_json}\n"
            "請你在給出下一步策略時，絕對不要重複上述失敗的輸入組合。"
            "請分析其失敗原因（查看 error_feedback），並基於當前的 DOM 結構，"
            "提供一組全新且符合語意邏輯的 primary_attempt 與 alternative_attempts。"
        )

    # ── Rule Engine Failure Log (Causal Reasoning) ────────────────────
    if rule_failure_log:
        log_json = json.dumps(rule_failure_log, indent=2, ensure_ascii=False)
        system_parts.append(
            "\n\n【因果推論：規則引擎失敗紀錄】\n"
            "以下是規則引擎在同一頁面連續嘗試的完整紀錄，包含每次嘗試的動作與錯誤回饋。\n"
            "請運用因果推論(Causal Reasoning)分析：\n"
            "1. 這些嘗試為何失敗？根本原因(Root Cause)是什麼？\n"
            "2. 是否有前置條件(Prerequisite)尚未滿足？\n"
            "3. 當前頁面的狀態與規則引擎的假設有何矛盾？\n"
            f"{log_json}\n"
            "基於以上分析，提出一個全新的、不重複歷史嘗試的解決方案。"
        )

    # ── Causal WebGraph: simplified application map for dependency reasoning ──
    if simplified_graph:
        graph_json = json.dumps(simplified_graph, indent=2, ensure_ascii=False)
        # Keep token budget manageable — truncate graph if too large
        if len(graph_json) > 4000:
            graph_json = graph_json[:4000] + "\n... (truncated)"
        system_parts.append(
            "\n\n【因果分析：應用程式頁面結構圖 (WebGraph)】\n"
            "以下是目前已探索到的網頁結構圖（簡化版），包含所有已知頁面及其表單。\n"
            "請利用此結構圖進行因果依賴分析(Causal Dependency Analysis)：\n"
            "1. 當前頁面的表單操作是否需要先在其他頁面完成前置步驟？\n"
            "   例如：填寫設定頁面 → 可能需要先在另一個頁面建立資源(Create)。\n"
            "2. 是否有尚未造訪的 input_pages 包含可能解決當前卡住問題的操作？\n"
            "3. 在歷史導航路徑中，是否有一個頁面的成功提交(payload)可以作為\n"
            "   當前表單的前置條件或參考值？\n"
            "4. 如果所有嘗試都失敗，建議回溯(backtrack)到哪個頁面重新嘗試。\n\n"
            "如果分析發現需要前置步驟，請在 primary_attempt 的 actions 中\n"
            "先用 navigate 導航到前置頁面完成操作，再回到當前頁面重試。\n\n"
            f"{graph_json}"
        )

    system = "\n".join(system_parts)

    # ── User prompt ──────────────────────────────────────────────────
    user_parts = []
    user_parts.append(f"Current URL: {page_url}")

    if trigger_reason:
        trigger_descriptions = {
            "INPUT_ERROR": "A form input validation error was detected.",
            "SAME_URL_STUCK": "The agent has been on the same URL for 3+ consecutive steps without progress.",
            "ERROR_TOAST": "An error toast/alert is visible on the page.",
            "PERMISSION_WALL": "A permission barrier was detected (403, redirect-to-login, or permission toast)."
        }
        desc = trigger_descriptions.get(trigger_reason, trigger_reason)
        user_parts.append(f"Trigger: {desc}")

    if page_title:
        user_parts.append(f"Page title: {page_title}")
    if stall_steps:
        user_parts.append(f"Agent has been stalled for {stall_steps} steps with no coverage gain.")
    if node_delta:
        user_parts.append(f"Visible text node delta (last action): {node_delta:+d}")

    if error_messages:
        user_parts.append("Error messages seen:")
        for em in error_messages[-10:]:
            user_parts.append(f"  - {em[:300]}")

    if error_containers:
        user_parts.append("Active error containers on page:")
        for ec in error_containers[:5]:
            user_parts.append(f"  - {ec[:300]}")

    if recent_actions:
        user_parts.append("Recent actions (most recent first):")
        for ra in recent_actions[-10:]:
            user_parts.append(f"  - {ra[:200]}")

    if form_fields:
        user_parts.append("Form fields on current page:")
        for f in form_fields[:20]:
            user_parts.append(
                f"  - selector={f.get('selector', '?')}, role={f.get('semantic_role', '?')}, "
                f"type={f.get('html_type', '?')}, label=\"{f.get('label_text', '')}\""
            )

    if visible_text:
        user_parts.append(f"Visible page text (truncated):\n{visible_text[:1500]}")

    # If the system has a privileged-vault, expose only role metadata to the LLM
    if available_roles:
        user_parts.append("Available privileged roles: " + ", ".join(available_roles))
        user_parts.append(
            "If you detect a permission barrier (see error signals above), "
            "you MUST include: {\"type\": \"request_elevation\", \"role\": \"<role>\", "
            "\"reason\": \"<quote exact error signal>\"}. "
            "The 'reason' MUST cite the actual error text or trigger you observed."
        )

    # Coverage-Aware context
    if coverage_line_pct > 0:
        user_parts.append(f"Coverage status: line={coverage_line_pct:.1f}%, branch={coverage_branch_pct:.1f}%")
    if visited_urls:
        user_parts.append(f"Pages visited this session: {len(visited_urls)}")
    if unvisited_known_routes:
        user_parts.append(f"Unvisited known routes ({len(unvisited_known_routes)}):")
        for route in unvisited_known_routes[:10]:
            user_parts.append(f"  → {route}")

    user = "\n".join(user_parts)

    return system, user
