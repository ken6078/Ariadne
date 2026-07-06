"""CoT Mutation + RCA — Chain-of-Thought form exploration with Root Cause Analysis.

When the rule engine is stuck on a form:
1. LLM analyses form intent → generates primary_attempt + 2-3 edge_cases
2. Agent tries each mutation sequentially
3. RCA: if URL doesn't change or error toast detected → mark payload invalid,
   backtrack (page.reload or goto previous_url), try next edge_case
4. Record insights for knowledge persistence

Activates ONLY when:
- Rule engine is stuck (form already tried) OR
- Page has input fields and rule engine produced no state change
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from core.logging import _log, _think

if TYPE_CHECKING:
    from core.llm_service import LLMFormService
    from main import AgentContext


# ---------------------------------------------------------------------------
# CoT Mutation Generation
# ---------------------------------------------------------------------------

_COT_SYSTEM_PROMPT = """You are a web application test expert. Analyse this form and generate DIVERSE test inputs.

Your task:
1. Understand the INTENT of the form (what data it expects)
2. Generate a primary_attempt with the most likely correct values
3. Generate 2-3 edge_cases that test boundary conditions, alternative formats, or unusual but valid inputs

Reply with ONLY a JSON object:
{
  "form_intent": "one-sentence description of what the form does",
  "primary_attempt": {
    "field_selector_1": "value_1",
    "field_selector_2": "value_2"
  },
  "edge_cases": [
    {
      "rationale": "why this variant might reveal new behavior",
      "values": {
        "field_selector_1": "variant_value_1",
        "field_selector_2": "variant_value_2"
      }
    }
  ]
}

IMPORTANT:
- Use the exact CSS selectors from the field list
- For edge_cases, vary ONE field at a time from the primary_attempt
- Consider: min/max length, special characters, numeric boundaries, date formats
- 請考慮表單的語意：如果是請假單，日期欄位應該是未來的日期；如果是員工資料，電話應該是合理格式"""

_COT_USER_TEMPLATE = """Current URL: {page_url}
Page title: {page_title}

Form fields:
{fields_desc}

{failure_context}"""


def generate_cot_mutations(
    llm_service: "LLMFormService",
    form_fields: List[Dict[str, str]],
    page_url: str = "",
    page_title: str = "",
    failure_history: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Use LLM to generate CoT-based form mutations.

    Returns dict with keys: form_intent, primary_attempt, edge_cases
    or None if LLM is disabled/fails.
    """
    if not llm_service or not llm_service._backend:
        return None
    if not llm_service._fill_enabled and not llm_service._classify_enabled:
        return None

    # Build field description
    field_lines = []
    for ff in form_fields[:20]:
        line = (
            f"  - selector={ff.get('selector', '?')}, "
            f"type={ff.get('html_type', ff.get('field_type', '?'))}, "
            f"role={ff.get('semantic_role', '?')}, "
            f"label=\"{ff.get('label_text', ff.get('label', ''))}\", "
            f"placeholder=\"{ff.get('placeholder', '')}\""
        )
        field_lines.append(line)
    fields_desc = "\n".join(field_lines)

    # Build failure context
    failure_context = ""
    if failure_history:
        failure_context = (
            "【已知失敗嘗試 — 請勿重複】\n"
            + json.dumps(failure_history[-5:], indent=2, ensure_ascii=False)
        )

    user_prompt = _COT_USER_TEMPLATE.format(
        page_url=page_url,
        page_title=page_title,
        fields_desc=fields_desc,
        failure_context=failure_context,
    )

    try:
        raw = llm_service._backend.chat(
            _COT_SYSTEM_PROMPT, user_prompt, temperature=0.4
        )
        # Extract JSON
        result = _extract_json_from_response(raw)
        if not isinstance(result, dict):
            return None

        # Validate structure
        primary = result.get("primary_attempt", {})
        edge_cases = result.get("edge_cases", [])
        if not isinstance(primary, dict) or not isinstance(edge_cases, list):
            return None

        # Sanitize edge_cases
        clean_edges = []
        for ec in edge_cases[:3]:  # cap at 3
            if isinstance(ec, dict) and "values" in ec:
                clean_edges.append({
                    "rationale": str(ec.get("rationale", ""))[:200],
                    "values": ec["values"],
                })

        _log("CoT", f"Generated: intent='{result.get('form_intent', '')[:80]}', "
             f"primary={len(primary)} fields, edge_cases={len(clean_edges)}")

        return {
            "form_intent": str(result.get("form_intent", ""))[:200],
            "primary_attempt": primary,
            "edge_cases": clean_edges,
        }
    except Exception as e:
        _log("CoT", f"Generation failed: {e}")
        return None


def _extract_json_from_response(text: str) -> Any:
    """Extract JSON from LLM response, handling markdown code blocks."""
    import re
    # Try direct parse first
    text = text.strip()
    if text.startswith("{"):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
    # Try extracting from markdown code block
    match = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1).strip())
        except json.JSONDecodeError:
            pass
    # Try finding the first { ... } block
    brace_start = text.find("{")
    if brace_start >= 0:
        depth = 0
        for i in range(brace_start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[brace_start:i + 1])
                    except json.JSONDecodeError:
                        break
    return None


# ---------------------------------------------------------------------------
# RCA — Root Cause Analysis after mutation attempt
# ---------------------------------------------------------------------------

@dataclass
class RCAInsight:
    """A single RCA observation."""
    form_state_hash: str
    attempt_type: str           # "primary" | "edge_case_N"
    input_values: Dict[str, str]
    diagnosis: str              # what went wrong
    error_msg: Optional[str]    # error message if any
    url_changed: bool           # did the URL change after submit?
    action_taken: str           # "backtrack" | "reload" | "skip"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "form_state_hash": self.form_state_hash,
            "attempt_type": self.attempt_type,
            "input_values": self.input_values,
            "diagnosis": self.diagnosis,
            "error_msg": self.error_msg,
            "url_changed": self.url_changed,
            "action_taken": self.action_taken,
        }


class RCATracker:
    """Collects RCA insights during the run."""

    def __init__(self) -> None:
        self._insights: List[RCAInsight] = []

    def record(self, insight: RCAInsight) -> None:
        self._insights.append(insight)
        _log("RCA", f"[{insight.attempt_type}] {insight.diagnosis[:100]} "
             f"(url_changed={insight.url_changed}, action={insight.action_taken})")

    def get_insights(self) -> List[RCAInsight]:
        return list(self._insights)

    def __len__(self) -> int:
        return len(self._insights)


# ---------------------------------------------------------------------------
# CoT Mutation Executor — tries mutations with RCA
# ---------------------------------------------------------------------------

def execute_cot_mutations(
    ctx: "AgentContext",
    mutations: Dict[str, Any],
    form_state_hash: str,
    form_url: str,
) -> Optional[str]:
    """Execute CoT mutations with RCA backtracking.

    Tries primary_attempt first, then edge_cases.
    Returns "FORM_SUCCESS" if any mutation succeeds, None otherwise.
    """
    from agent_framework import ActionCommand
    from strategies.testing import _detect_validation_error
    from core.classifiers import normalize_url as _normalize_url

    browser = ctx.runtime.browser
    rca_tracker = getattr(ctx, '_rca_tracker', None)

    primary = mutations.get("primary_attempt", {})
    edge_cases = mutations.get("edge_cases", [])

    all_attempts = [("primary", primary)]
    for i, ec in enumerate(edge_cases):
        all_attempts.append((f"edge_case_{i+1}", ec.get("values", {})))

    for attempt_type, values in all_attempts:
        if not values:
            continue

        _log("CoT-Exec", f"Trying {attempt_type}: {list(values.keys())}")

        # Navigate back to form URL if needed
        try:
            current_state = browser.observe_state()
            current_url = _normalize_url(str(current_state.get("url", "")))
            target_url = _normalize_url(form_url)
            if current_url != target_url:
                browser.execute(ActionCommand(
                    goal_id="cot_nav", action_name="navigate",
                    params={"url": form_url},
                ))
        except Exception as e:
            _log("CoT-Exec", f"Navigation failed: {e}")
            continue

        # Fill form with mutation values
        pre_url = _normalize_url(form_url)
        pairs = [{"selector": sel, "value": val} for sel, val in values.items()]
        if not pairs:
            continue

        try:
            browser.execute(ActionCommand(
                goal_id="cot_fill", action_name="fill_many",
                params={"pairs": pairs},
            ))
        except Exception as e:
            _log("CoT-Exec", f"Fill failed: {e}")
            continue

        # Submit
        try:
            _submit_cot_form(ctx)
        except Exception as e:
            _log("CoT-Exec", f"Submit failed: {e}")
            continue

        # RCA: Check result
        try:
            post_state = browser.observe_state()
            post_url = _normalize_url(str(post_state.get("url", "")))
            url_changed = post_url != pre_url

            error_msg = _detect_validation_error(ctx)

            if url_changed and not error_msg:
                # Success!
                _log("CoT-Exec", f"{attempt_type} SUCCEEDED — URL changed to {post_url}")
                if rca_tracker:
                    rca_tracker.record(RCAInsight(
                        form_state_hash=form_state_hash,
                        attempt_type=attempt_type,
                        input_values=values,
                        diagnosis="Form submission succeeded",
                        error_msg=None,
                        url_changed=True,
                        action_taken="none",
                    ))
                return "FORM_SUCCESS"

            # Failure — RCA
            diagnosis = f"URL {'changed' if url_changed else 'unchanged'}"
            if error_msg:
                diagnosis += f", error: {error_msg[:100]}"

            if rca_tracker:
                rca_tracker.record(RCAInsight(
                    form_state_hash=form_state_hash,
                    attempt_type=attempt_type,
                    input_values=values,
                    diagnosis=diagnosis,
                    error_msg=error_msg,
                    url_changed=url_changed,
                    action_taken="backtrack",
                ))

            # Backtrack: reload page for next attempt
            _log("CoT-RCA", f"{attempt_type} FAILED: {diagnosis} — backtracking")
            try:
                if hasattr(browser, 'page'):
                    browser.page.reload()
                    browser.page.wait_for_load_state("networkidle", timeout=5000)
                else:
                    browser.execute(ActionCommand(
                        goal_id="cot_backtrack", action_name="navigate",
                        params={"url": form_url},
                    ))
            except Exception:
                pass

        except Exception as e:
            _log("CoT-RCA", f"RCA check failed: {e}")

    _log("CoT-Exec", "All mutations exhausted — no success")
    return None


def _submit_cot_form(ctx: "AgentContext") -> None:
    """Submit the current form using standard submit button detection."""
    from core.classifiers import _SAVE_BUTTON_SELECTORS
    browser = ctx.runtime.browser
    from agent_framework import ActionCommand

    if not hasattr(browser, 'page'):
        return

    page = browser.page
    # Try standard submit selectors
    for sel in _SAVE_BUTTON_SELECTORS:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                browser.execute(ActionCommand(
                    goal_id="cot_submit", action_name="click",
                    params={"selector": sel},
                ))
                try:
                    page.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    pass
                return
        except Exception:
            continue

    # Fallback: press Enter
    try:
        page.keyboard.press("Enter")
        page.wait_for_load_state("networkidle", timeout=5000)
    except Exception:
        pass
