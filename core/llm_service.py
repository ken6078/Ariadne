"""LLM Service — concrete implementation for form field classification & value generation.

Provides two capabilities that can be independently enabled via env vars:
- LLM_CLASSIFY=1  → classify UNKNOWN form fields via LLM
- LLM_FILL=1      → generate form values via LLM (batch, one call per form)

Supports OpenAI and Google Gemini backends.  Backend selected via LLM_PROVIDER env var.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.logging import _log, _think
from core import prompts as _prompts


# ---------------------------------------------------------------------------
# Predefined business-logic categories
# ---------------------------------------------------------------------------
# These are the ONLY categories that page-level detection & ISP planning may
# return.  New categories may ONLY be introduced via the "LLM rescue" path
# (coverage-stall diagnosis) — which writes to the dynamic catalog.
PREDEFINED_BL_CATEGORIES: frozenset = frozenset({
    "UNIQUENESS_CONFLICT",
    "TEMPORAL_ANOMALY",
    "RESOURCE_QUOTA_EXTREMES",
    "PRIVILEGE_ESCALATION",
    "STATE_MACHINE_VIOLATION",
})


# ---------------------------------------------------------------------------
# Provider abstraction
# ---------------------------------------------------------------------------

class _LLMBackend:
    """Thin wrapper — call an LLM with a system + user message, return text."""

    def chat(self, system: str, user: str, *, temperature: float = 0.3, max_tokens: int = 1024) -> str:
        raise NotImplementedError


class _OpenAIBackend(_LLMBackend):
    def __init__(self) -> None:
        import openai  # noqa: F811
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY not set")
        self._client = openai.OpenAI(api_key=api_key)
        self._model = os.environ.get("LLM_MODEL", "gpt-4o-mini")

    def chat(self, system: str, user: str, *, temperature: float = 0.3, max_tokens: int = 1024) -> str:
        import time as _time
        _t0 = _time.perf_counter()
        resp = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if os.environ.get("STEP_TIMING", "0").strip() in ("1", "true", "yes", "on"):
            _log("StepTiming", f"LLM chat: {(_time.perf_counter()-_t0)*1000:.0f}ms (prompt~{len(system)+len(user)} chars)")
        return resp.choices[0].message.content or ""


class _GeminiBackend(_LLMBackend):
    def __init__(self) -> None:
        import google.generativeai as genai
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not set")
        genai.configure(api_key=api_key)
        model_name = os.environ.get("LLM_MODEL", "gemini-2.0-flash")
        self._model = genai.GenerativeModel(model_name)

    def chat(self, system: str, user: str, *, temperature: float = 0.3, max_tokens: int = 1024) -> str:
        import time as _time
        prompt = f"{system}\n\n{user}"
        _t0 = _time.perf_counter()
        resp = self._model.generate_content(
            prompt,
            generation_config={"temperature": temperature, "max_output_tokens": max_tokens},
        )
        if os.environ.get("STEP_TIMING", "0").strip() in ("1", "true", "yes", "on"):
            _log("StepTiming", f"LLM chat: {(_time.perf_counter()-_t0)*1000:.0f}ms (prompt~{len(prompt)} chars)")
        return resp.text or ""


def _build_backend() -> _LLMBackend:
    provider = os.environ.get("LLM_PROVIDER", "openai").strip().lower()
    if provider == "gemini":
        return _GeminiBackend()
    return _OpenAIBackend()


# ---------------------------------------------------------------------------
# JSON extraction helper
# ---------------------------------------------------------------------------

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*\n?(.*?)```", re.DOTALL)
# Also match unclosed code blocks (LLM truncation)
_JSON_BLOCK_OPEN_RE = re.compile(r"```(?:json)?\s*\n?(.*)", re.DOTALL)


def _sanitize_json(raw: str) -> str:
    """Fix common LLM JSON output issues: trailing commas, comments, JS expressions."""
    # Remove single-line // comments, but preserve // inside quoted strings
    raw = re.sub(
        r'("(?:[^"\\]|\\.)*")|//[^\n]*',
        lambda m: m.group(1) if m.group(1) else '',
        raw,
    )
    # Remove trailing commas before } or ]
    raw = re.sub(r',\s*([\]}])', r'\1', raw)
    # Convert JS string.repeat(N) expressions to actual strings
    # e.g. "a".repeat(256) → "aaaa...a" (capped at 500 chars)
    def _expand_repeat(m):
        char = m.group(1)
        count = min(int(m.group(2)), 500)
        return json.dumps(char * count)
    raw = re.sub(r'"([^"]{1,5})"\.repeat\((\d+)\)', _expand_repeat, raw)
    # Handle JS string concatenation: "str1" + "str2" → "str1str2"
    # Apply multiple times for chains like "a" + "b" + "c"
    for _ in range(5):
        prev = raw
        raw = re.sub(r'"([^"]*)"\s*\+\s*"([^"]*)"', r'"\1\2"', raw)
        if raw == prev:
            break
    return raw


def _extract_json(text: str) -> Any:
    """Extract JSON from LLM response (handles markdown code blocks, truncation)."""

    # Strategy 1: Match complete ```json ... ``` blocks
    m = _JSON_BLOCK_RE.search(text)
    if m:
        raw = m.group(1).strip()
    else:
        # Strategy 2: Match unclosed ```json ... (truncated response)
        m2 = _JSON_BLOCK_OPEN_RE.search(text)
        if m2:
            raw = m2.group(1).strip()
            # Remove trailing ``` if present
            if raw.endswith("```"):
                raw = raw[:-3].strip()
        else:
            raw = text.strip()

    # Try strict parse first
    if raw.startswith("{") or raw.startswith("["):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
        # Try sanitized parse
        try:
            return json.loads(_sanitize_json(raw))
        except json.JSONDecodeError:
            pass

        # Strategy 3: Truncated array recovery — try successive '}' from right
        if raw.startswith("["):
            search_end = len(raw)
            for attempt in range(20):  # try up to 20 positions
                idx = raw.rfind("}", 0, search_end)
                if idx <= 0:
                    break
                candidate = raw[:idx + 1] + "]"
                try:
                    return json.loads(_sanitize_json(candidate))
                except json.JSONDecodeError:
                    search_end = idx

    # Strategy 4: Find JSON array/object anywhere in the text
    for pattern in [r'\[.*\]', r'\{.*\}']:
        found = re.search(pattern, raw, re.DOTALL)
        if found:
            try:
                return json.loads(found.group())
            except json.JSONDecodeError:
                try:
                    return json.loads(_sanitize_json(found.group()))
                except json.JSONDecodeError:
                    pass

    raise ValueError(f"No JSON found in LLM response ({len(text)} chars, raw={len(raw)} chars, starts={raw[:30]!r}): {text[:200]}")


# ---------------------------------------------------------------------------
# Public API: LLMFormService
# ---------------------------------------------------------------------------

class LLMFormService:
    """Stateless service for LLM-assisted form field classification & value generation.

    Created once per session.  Each method is guarded by its own enable flag
    so the caller doesn't need to check.
    """

    def __init__(self) -> None:
        self._backend: Optional[_LLMBackend] = None
        self._classify_enabled = os.environ.get("LLM_CLASSIFY", "0").strip() in ("1", "true", "yes")
        self._fill_enabled = os.environ.get("LLM_FILL", "0").strip() in ("1", "true", "yes")
        self._diagnostic_enabled = os.environ.get("LLM_DIAGNOSTIC", "0").strip() in ("1", "true", "yes", "ON", "on")
        self._planning_enabled = os.environ.get("LLM_PLANNING", "0").strip() in ("1", "true", "yes", "on")
        self._call_count = 0  # total API calls (for cost tracking)

        if self._classify_enabled or self._fill_enabled or self._diagnostic_enabled or self._planning_enabled:
            try:
                self._backend = _build_backend()
                provider = os.environ.get("LLM_PROVIDER", "openai")
                model = os.environ.get("LLM_MODEL", "")
                _log("LLM", f"Initialised {provider} backend (model={model})")
            except Exception as e:
                _log("LLM", f"Failed to initialise backend: {e} — disabling LLM features")
                self._classify_enabled = False
                self._fill_enabled = False
                self._diagnostic_enabled = False
                self._planning_enabled = False

    @property
    def classify_enabled(self) -> bool:
        return self._classify_enabled

    @property
    def fill_enabled(self) -> bool:
        return self._fill_enabled

    @property
    def backend_available(self) -> bool:
        """True when an LLM backend is live (regardless of the fill/classify flags).

        Lets conditional escalations (e.g. value rescue on submit failure) reuse the
        backend even when the blunt LLM_FILL switch is off — matching how planning /
        logic-sensing escalation already gate on backend presence, not on LLM_FILL."""
        return self._backend is not None

    @property
    def planning_enabled(self) -> bool:
        return self._planning_enabled

    @property
    def call_count(self) -> int:
        return self._call_count

    # ------------------------------------------------------------------ classify
    def classify_field(
        self,
        selector: str,
        html_type: str,
        name_attr: str,
        id_attr: str,
        placeholder: str,
        label_text: str,
        context_text: str,
    ) -> str:
        """Classify a single form field that regex couldn't resolve.

        Returns a semantic_role string like "EMAIL", "USERNAME", "NAME", etc.
        Falls back to "UNKNOWN" on any error.
        """
        if not self._classify_enabled or not self._backend:
            return "UNKNOWN"

        system = _prompts.FIELD_CLASSIFIER_SYSTEM
        user = (
            f"HTML type: {html_type}\n"
            f"name attribute: {name_attr}\n"
            f"id attribute: {id_attr}\n"
            f"placeholder: {placeholder}\n"
            f"label text: {label_text}\n"
            f"surrounding text: {context_text[:300]}\n"
            f"selector: {selector}"
        )

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.0)
            role = raw.strip().upper().replace(" ", "_")
            # Validate against known roles
            valid_roles = {
                "EMAIL", "USERNAME", "PASSWORD", "CONFIRM_PASSWORD", "NAME",
                "PHONE", "COMPANY", "DATE", "START_DATE", "END_DATE",
                "NUMBER", "DESCRIPTION", "COMMENT", "REASON", "ADDRESS",
                "SEARCH", "URL", "SELECT", "UNKNOWN",
            }
            if role not in valid_roles:
                _log("LLM", f"classify_field({selector}): invalid role '{role}' → UNKNOWN")
                return "UNKNOWN"
            _log("LLM", f"classify_field({selector}): {role}")
            return role
        except Exception as e:
            _log("LLM", f"classify_field error: {e}")
            return "UNKNOWN"

    # ------------------------------------------------------------------ batch classify
    def classify_fields_batch(
        self,
        fields: List[Dict[str, str]],
    ) -> Dict[str, str]:
        """Classify multiple UNKNOWN fields in a single LLM call.

        Args:
            fields: list of dicts with keys: selector, html_type, name_attr,
                    id_attr, placeholder, label_text, context_text

        Returns:
            dict mapping selector → semantic_role
        """
        if not self._classify_enabled or not self._backend or not fields:
            return {}

        system = _prompts.FIELD_CLASSIFIER_BATCH_SYSTEM
        field_desc = []
        for f in fields:
            field_desc.append(
                f"- selector={f['selector']}, type={f.get('html_type','')}, "
                f"name={f.get('name_attr','')}, id={f.get('id_attr','')}, "
                f"placeholder={f.get('placeholder','')}, "
                f"label=\"{f.get('label_text','')}\", "
                f"context=\"{f.get('context_text','')[:200]}\""
            )
        user = "Fields:\n" + "\n".join(field_desc)

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.0)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                _log("LLM", f"classify_fields_batch: expected dict, got {type(result)}")
                return {}

            valid_roles = {
                "EMAIL", "USERNAME", "PASSWORD", "CONFIRM_PASSWORD", "NAME",
                "PHONE", "COMPANY", "DATE", "START_DATE", "END_DATE",
                "NUMBER", "DESCRIPTION", "COMMENT", "REASON", "ADDRESS",
                "SEARCH", "URL", "SELECT", "UNKNOWN",
            }
            cleaned: Dict[str, str] = {}
            for sel, role in result.items():
                role = str(role).strip().upper().replace(" ", "_")
                if role in valid_roles:
                    cleaned[sel] = role
            _log("LLM", f"classify_fields_batch: {len(cleaned)}/{len(fields)} classified")
            return cleaned
        except Exception as e:
            _log("LLM", f"classify_fields_batch error: {e}")
            return {}

    # ------------------------------------------------------------------ fill values
    def generate_form_values(
        self,
        fields: List[Dict[str, str]],
        error_constraints: Optional[List[str]] = None,
        page_url: str = "",
        page_title: str = "",
        force: bool = False,
    ) -> Dict[str, str]:
        """Generate values for all fields in one batch LLM call.

        Args:
            fields: list of dicts with keys: selector, semantic_role, html_type,
                    label_text, placeholder, context_text
            error_constraints: optional list of constraint strings from prior failures
            page_url: current page URL (for context)
            page_title: current page title (for context)

        Returns:
            dict mapping selector → generated value
        """
        # `force` lets a conditional escalation (submit-failure value rescue) run even
        # when LLM_FILL is off, as long as a backend is live.
        if (not self._fill_enabled and not force) or not self._backend or not fields:
            return {}

        system = _prompts.FORM_VALUE_GENERATOR_SYSTEM

        field_desc = []
        for f in fields:
            field_desc.append(
                f"- selector={f['selector']}, role={f.get('semantic_role','UNKNOWN')}, "
                f"type={f.get('html_type','')}, "
                f"name=\"{f.get('name_attr','')}\", "
                f"label=\"{f.get('label_text','')}\", "
                f"placeholder=\"{f.get('placeholder','')}\", "
                f"context=\"{f.get('context_text','')[:200]}\""
            )

        user_parts = []
        if page_url:
            user_parts.append(f"Page: {page_url}")
        if page_title:
            user_parts.append(f"Title: {page_title}")
        user_parts.append("Fields:\n" + "\n".join(field_desc))
        if error_constraints:
            user_parts.append("Previous errors (must fix):\n" + "\n".join(error_constraints))

        user = "\n\n".join(user_parts)

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.3)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                _log("LLM", f"generate_form_values: expected dict, got {type(result)}")
                return {}
            # Sanitize — ensure all values are strings
            cleaned = {str(k): str(v) for k, v in result.items() if v}
            _log("LLM", f"generate_form_values: {len(cleaned)} values generated")
            return cleaned
        except Exception as e:
            _log("LLM", f"generate_form_values error: {e}")
            return {}

    def infer_interaction_recipes(
        self,
        fields: List[Dict[str, str]],
        *,
        page_url: str = "",
        page_title: str = "",
    ) -> Dict[str, str]:
        """Infer non-default interaction recipes for difficult form components.

        Returns a dict mapping selector -> recipe type.
        """
        if not self._backend or not fields:
            return {}

        system = _prompts.COMPONENT_RECIPE_PLANNER_SYSTEM

        field_desc = []
        for f in fields:
            field_desc.append(
                f"- selector={f.get('selector','')}, role={f.get('semantic_role','UNKNOWN')}, "
                f"type={f.get('html_type','')}, "
                f"name=\"{f.get('name_attr','')}\", "
                f"label=\"{f.get('label_text','')}\", "
                f"placeholder=\"{f.get('placeholder','')}\", "
                f"context=\"{f.get('context_text','')[:200]}\""
            )

        user_parts = []
        if page_url:
            user_parts.append(f"Page: {page_url}")
        if page_title:
            user_parts.append(f"Title: {page_title}")
        user_parts.append("Fields:\n" + "\n".join(field_desc))
        user = "\n\n".join(user_parts)

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.0, max_tokens=768)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                _log("LLM", f"infer_interaction_recipes: expected dict, got {type(result)}")
                return {}

            allowed = {
                "NATIVE_FILL", "TYPE_ENTER", "NATIVE_SELECT",
                "CODE_EDITOR_ACE", "CODE_EDITOR_CODEMIRROR",
            }
            cleaned: Dict[str, str] = {}
            for sel, recipe in result.items():
                recipe_norm = str(recipe).strip().upper().replace("-", "_").replace(" ", "_")
                if recipe_norm in allowed:
                    cleaned[str(sel)] = recipe_norm
            _log("LLM", f"infer_interaction_recipes: {len(cleaned)}/{len(fields)} recipes generated")
            return cleaned
        except Exception as e:
            _log("LLM", f"infer_interaction_recipes error: {e}")
            return {}

    # ------------------------------------------------------------------ diagnostic
    def diagnose_and_plan(
        self,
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
        # Coverage-Aware fields (Layer 4)
        coverage_line_pct: float = 0.0,
        coverage_branch_pct: float = 0.0,
        unvisited_known_routes: Optional[List[str]] = None,
        behavioral_gap_summary: Optional[Dict[str, Any]] = None,
        current_role: str = "",
        available_roles: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """LLM diagnostic reasoner — semantic disambiguation, causal reasoning,
        error interpretation.  Returns a structured action plan.

        Called when the agent detects a stall, repeated errors, or ambiguous state.
        The LLM analyses the situation and outputs a JSON action sequence.

        Returns
        -------
        dict with keys:
          - "diagnosis": str — what the LLM thinks is happening
          - "actions": list[dict] — each {"type": str, "selector": str|None, "value": str|None, "reason": str}
          - "confidence": float — 0.0-1.0
        or None on failure / when disabled.
        """
        if not self._backend:
            return None
        # Allow diagnostic calls when LLM_DIAGNOSTIC is enabled
        if not self._fill_enabled and not self._classify_enabled and not self._diagnostic_enabled:
            return None

        system = _prompts.RECOVERY_DIAGNOSTIC_SYSTEM

        # Build context for the LLM
        user_parts = []
        user_parts.append(f"Current URL: {page_url}")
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
                    f"  - selector={f.get('selector','?')}, role={f.get('semantic_role','?')}, "
                    f"type={f.get('html_type','?')}, label=\"{f.get('label_text','')}\""
                )

        if visible_text:
            # Truncate to avoid blowing token budget
            user_parts.append(f"Visible page text (truncated):\n{visible_text[:1500]}")

        # Cross-role context: lets the LLM reason about workflows that need a
        # different role to advance (e.g. approve a 'Waiting approval' request).
        if current_role:
            user_parts.append(f"Current exploration role: {current_role}")
        other_roles = [r for r in (available_roles or []) if r and r != current_role]
        if other_roles:
            user_parts.append(
                "Other credentialed roles available via switch_role: "
                + ", ".join(other_roles)
                + ". If an item is stuck in a pending/waiting state that this role "
                "cannot advance (e.g. awaiting manager approval), switch to the "
                "responsible role and complete that step."
            )

        # Coverage-Aware context (Layer 4)
        if coverage_line_pct > 0:
            user_parts.append(f"Coverage status: line={coverage_line_pct:.1f}%, branch={coverage_branch_pct:.1f}%")
        if unvisited_known_routes:
            user_parts.append(f"Unvisited known routes ({len(unvisited_known_routes)}) — consider navigating to one:")
            for route in unvisited_known_routes[:10]:
                user_parts.append(f"  → {route}")

        # Behavioral gap summary — black-box coverage guidance
        if behavioral_gap_summary:
            bg = behavioral_gap_summary
            if bg.get("steps_since_last_growth", 0) > 5:
                user_parts.append(f"\n--- COVERAGE STALL ANALYSIS (black-box) ---")
                user_parts.append(f"Steps since last coverage growth: {bg['steps_since_last_growth']}")

            productive = bg.get("recent_productive_actions", [])
            if productive:
                user_parts.append("Actions that previously INCREASED coverage (what worked):")
                for pa in productive[-5:]:
                    user_parts.append(f"  ✓ {pa['action'][:100]} on {pa['url']} (+{pa['line_delta']:.3f}% line)")

            action_types = bg.get("productive_action_types", {})
            if action_types:
                user_parts.append(f"Productive action types: {dict(list(action_types.items())[:10])}")

            unvisited_pages = bg.get("unvisited_pages", [])
            if unvisited_pages:
                user_parts.append(f"Pages discovered but NOT yet visited ({len(unvisited_pages)}):")
                for up in unvisited_pages[:8]:
                    user_parts.append(f"  → {up}")

            untried = bg.get("untried_current_page_elements", [])
            if untried:
                user_parts.append(f"UI elements on current page NOT yet interacted with ({len(untried)}):")
                for el in untried[:10]:
                    user_parts.append(f"  • {el.get('type','?')} {el.get('selector','')[:80]} \"{el.get('text','')}\"")

            user_parts.append(
                "Based on what HAS worked and what HASN'T been tried, "
                "suggest actions to discover NEW functionality and increase coverage."
            )

        user = "\n".join(user_parts)

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.2)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                _log("LLM", f"diagnose_and_plan: expected dict, got {type(result)}")
                return None

            # Validate structure
            diagnosis = str(result.get("diagnosis", ""))
            actions = result.get("actions", [])
            confidence = float(result.get("confidence", 0.5))

            if not isinstance(actions, list):
                actions = []

            # Sanitise actions
            valid_types = {"navigate", "click", "fill", "back", "skip", "wait", "request_elevation", "switch_role"}
            clean_actions = []
            for a in actions[:10]:  # cap at 10 actions
                if not isinstance(a, dict):
                    continue
                a_type = str(a.get("type", "skip")).lower()
                if a_type not in valid_types:
                    a_type = "skip"
                clean_actions.append({
                    "type": a_type,
                    "selector": a.get("selector"),
                    "value": a.get("value"),
                    "role": a.get("role"),
                    "reason": str(a.get("reason", ""))[:200],
                })

            plan = {
                "diagnosis": diagnosis[:500],
                "actions": clean_actions,
                "confidence": max(0.0, min(1.0, confidence)),
            }
            _log("LLM", f"diagnose_and_plan: {diagnosis[:120]} | {len(clean_actions)} actions | conf={confidence:.2f}")
            return plan
        except Exception as e:
            _log("LLM", f"diagnose_and_plan error: {e}")
            return None

    def supervise_transition(
        self,
        *,
        action_intent: str = "",
        before: Optional[Dict[str, Any]] = None,
        after: Optional[Dict[str, Any]] = None,
        signals: Optional[Dict[str, Any]] = None,
        recent_actions: Optional[List[str]] = None,
        error_messages: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Post-action supervisor.

        The caller provides structure-first evidence about a transition.  The
        LLM only classifies whether the action produced meaningful progress and
        what kind of recovery should be attempted.
        """
        if not self._backend:
            return None
        if not self._diagnostic_enabled:
            return None

        before = before or {}
        after = after or {}
        signals = signals or {}
        recent_actions = recent_actions or []
        error_messages = error_messages or []

        system = _prompts.SUPERVISOR_JUDGE_SYSTEM

        payload = {
            "last_action": action_intent[:300],
            "before": before,
            "after": after,
            "signals": signals,
            "recent_actions": recent_actions[-8:],
            "error_messages": error_messages[-8:],
        }
        user = json.dumps(payload, ensure_ascii=False, indent=2)[:7000]

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.1, max_tokens=600)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                _log("LLM", f"supervise_transition: expected dict, got {type(result)}")
                return None

            valid_verdicts = {
                "meaningful", "noop", "wrong_transition", "blocked",
                "loading", "error", "completed", "unknown",
            }
            valid_failures = {
                "none", "locator_error", "logical_error", "precondition_missing",
                "state_not_ready", "validation_error", "dead_end", "unknown",
            }
            verdict = str(result.get("verdict", "unknown")).strip().lower()
            if verdict not in valid_verdicts:
                verdict = "unknown"
            failure_type = str(result.get("failure_type", "unknown")).strip().lower()
            if failure_type not in valid_failures:
                failure_type = "unknown"
            try:
                confidence = float(result.get("confidence", 0.5))
            except Exception:
                confidence = 0.5

            supervised = {
                "verdict": verdict,
                "failure_type": failure_type,
                "confidence": max(0.0, min(1.0, confidence)),
                "reason": str(result.get("reason", ""))[:300],
                "repair_hint": str(result.get("repair_hint", ""))[:300],
                "should_retry_locator": bool(result.get("should_retry_locator", False)),
                "should_replan": bool(result.get("should_replan", False)),
                "should_wait": bool(result.get("should_wait", False)),
            }
            _log(
                "LLM",
                "supervise_transition: "
                f"{supervised['verdict']} / {supervised['failure_type']} "
                f"conf={supervised['confidence']:.2f}",
            )
            return supervised
        except Exception as e:
            _log("LLM", f"supervise_transition error: {e}")
            return None

    # ------------------------------------------------------------------ post-submit interpretation
    def interpret_post_submit(
        self,
        *,
        page_url: str = "",
        page_title: str = "",
        dynamic_messages: Optional[List[Dict[str, Any]]] = None,
        submitted_fields: Optional[List[str]] = None,
        form_purpose: str = "",
        error_messages: Optional[List[str]] = None,
        available_credentials: Optional[List[Dict[str, str]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Interpret dynamic messages after form submission and produce a recovery plan.

        This is a GENERIC method — it reads page messages (errors, warnings, success)
        and reasons about what happened and what to do next. No page-specific logic.

        Returns
        -------
        dict with keys:
          - "diagnosis": str — what the LLM thinks happened
          - "message_analysis": list[dict] — interpretation of each message
          - "recovery_strategy": str — "retry_with_fix" | "try_login" | "try_admin" |
                                       "navigate_away" | "accept_and_continue" | "escalate"
          - "actions": list[dict] — concrete action plan
          - "reasoning": str — chain-of-thought explanation
          - "confidence": float
        or None on failure / when disabled.
        """
        if not self._backend:
            return None
        if not self._diagnostic_enabled and not self._fill_enabled:
            return None

        system = _prompts.POST_SUBMIT_MESSAGE_SYSTEM

        user_parts = []
        user_parts.append(f"Page URL: {page_url}")
        if page_title:
            user_parts.append(f"Page title: {page_title}")
        if form_purpose:
            user_parts.append(f"Form purpose (inferred): {form_purpose}")
        if submitted_fields:
            user_parts.append(f"Fields that were submitted: {', '.join(submitted_fields)}")

        if dynamic_messages:
            user_parts.append("Dynamic messages visible on page after submission:")
            for msg in dynamic_messages[:15]:
                pos = msg.get("position", {})
                user_parts.append(
                    f"  [{msg.get('category','?')}] \"{msg.get('text','')}\" "
                    f"(selector={msg.get('selector','')}, "
                    f"tag={pos.get('tag','')}, top={pos.get('top','')}, "
                    f"id={pos.get('id','')}, class={pos.get('className','')})"
                )

        if error_messages:
            user_parts.append("Error messages from DOM diff:")
            for em in error_messages[:5]:
                user_parts.append(f"  - {em[:300]}")

        if available_credentials:
            user_parts.append("Known credentials that could be tried:")
            for cred in available_credentials[:3]:
                user_parts.append(f"  - role={cred.get('role','?')}, user={cred.get('username','?')}")

        user = "\n".join(user_parts)

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.2, max_tokens=1500)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                _log("LLM", f"interpret_post_submit: expected dict, got {type(result)}")
                return None

            diagnosis = str(result.get("diagnosis", ""))
            reasoning = str(result.get("reasoning", ""))
            recovery_strategy = str(result.get("recovery_strategy", "escalate"))
            confidence = float(result.get("confidence", 0.5))

            valid_strategies = {
                "retry_with_fix", "try_login", "try_admin",
                "navigate_away", "accept_and_continue", "escalate",
            }
            if recovery_strategy not in valid_strategies:
                recovery_strategy = "escalate"

            # Parse message analysis
            msg_analysis = result.get("message_analysis", [])
            if not isinstance(msg_analysis, list):
                msg_analysis = []

            # Parse actions
            valid_types = {"navigate", "click", "fill", "back", "skip", "wait", "request_elevation", "switch_role"}
            actions = []
            for a in (result.get("actions") or [])[:10]:
                if not isinstance(a, dict):
                    continue
                a_type = str(a.get("type", "skip")).lower()
                if a_type not in valid_types:
                    a_type = "skip"
                actions.append({
                    "type": a_type,
                    "selector": a.get("selector"),
                    "value": a.get("value"),
                    "reason": str(a.get("reason", ""))[:200],
                })

            plan = {
                "diagnosis": diagnosis[:500],
                "message_analysis": msg_analysis[:15],
                "recovery_strategy": recovery_strategy,
                "actions": actions,
                "reasoning": reasoning[:1000],
                "confidence": max(0.0, min(1.0, confidence)),
            }
            _log("LLM", f"interpret_post_submit: strategy={recovery_strategy} | "
                 f"{diagnosis[:100]} | {len(actions)} actions | conf={confidence:.2f}")
            return plan
        except Exception as e:
            _log("LLM", f"interpret_post_submit error: {e}")
            return None

    # ------------------------------------------------------------------ reactive diagnostic (3-state machine)
    def diagnose_reactive(
        self,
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
        failure_history: Optional[List[Dict]] = None,
        rule_failure_log: Optional[List[Dict]] = None,
        # Coverage-Aware fields (Layer 4)
        coverage_line_pct: float = 0.0,
        coverage_branch_pct: float = 0.0,
        visited_urls: Optional[List[str]] = None,
        unvisited_known_routes: Optional[List[str]] = None,
        available_roles: Optional[List[str]] = None,
        # Causal WebGraph (simplified) for prerequisite reasoning
        simplified_graph: Optional[Dict] = None,
    ) -> Optional[Dict[str, Any]]:
        """Reactive LLM diagnosis for the 3-state machine.

        Uses prompt_generator to build prompts with failure history injection.
        Returns a plan with primary_attempt + alternative_attempts structure,
        or None on failure.
        """
        if not self._backend:
            return None
        if not self._fill_enabled and not self._classify_enabled and not self._diagnostic_enabled:
            return None

        from core.prompt_generator import build_diagnostic_prompt

        system, user = build_diagnostic_prompt(
            page_url=page_url,
            page_title=page_title,
            visible_text=visible_text,
            error_messages=error_messages,
            recent_actions=recent_actions,
            stall_steps=stall_steps,
            error_containers=error_containers,
            form_fields=form_fields,
            node_delta=node_delta,
            trigger_reason=trigger_reason,
            failure_history=failure_history,
            rule_failure_log=rule_failure_log,
            coverage_line_pct=coverage_line_pct,
            coverage_branch_pct=coverage_branch_pct,
            visited_urls=visited_urls,
            unvisited_known_routes=unvisited_known_routes,
            available_roles=available_roles,
            simplified_graph=simplified_graph,
        )

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.2)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                _log("LLM", f"diagnose_reactive: expected dict, got {type(result)}")
                return None

            diagnosis = str(result.get("diagnosis", ""))
            confidence = float(result.get("confidence", 0.5))

            valid_types = {"navigate", "click", "fill", "back", "skip", "wait", "request_elevation", "switch_role"}

            def _clean_actions(raw_actions: Any) -> List[Dict[str, Any]]:
                if not isinstance(raw_actions, list):
                    return []
                out = []
                for a in raw_actions[:10]:
                    if not isinstance(a, dict):
                        continue
                    a_type = str(a.get("type", "skip")).lower()
                    if a_type not in valid_types:
                        a_type = "skip"
                    out.append({
                        "type": a_type,
                        "selector": a.get("selector"),
                        "value": a.get("value"),
                        "role": a.get("role"),
                        "reason": str(a.get("reason", ""))[:200],
                    })
                return out

            # Parse primary_attempt
            primary_raw = result.get("primary_attempt", {})
            if not isinstance(primary_raw, dict):
                primary_raw = {}
            primary = {"actions": _clean_actions(primary_raw.get("actions", []))}

            # Fallback: if response uses old format (flat "actions" list), treat as primary
            if not primary["actions"] and "actions" in result:
                primary = {"actions": _clean_actions(result["actions"])}

            # Parse alternative_attempts
            alt_raw = result.get("alternative_attempts", [])
            if not isinstance(alt_raw, list):
                alt_raw = []
            alternatives = []
            for alt in alt_raw[:3]:
                if not isinstance(alt, dict):
                    continue
                alternatives.append({
                    "actions": _clean_actions(alt.get("actions", [])),
                    "rationale": str(alt.get("rationale", ""))[:200],
                })

            plan = {
                "diagnosis": diagnosis[:500],
                "primary_attempt": primary,
                "alternative_attempts": alternatives,
                "confidence": max(0.0, min(1.0, confidence)),
            }
            total_actions = len(primary["actions"]) + sum(len(a["actions"]) for a in alternatives)
            _log("LLM", f"diagnose_reactive: {diagnosis[:120]} | {total_actions} actions | conf={confidence:.2f}")
            return plan
        except Exception as e:
            _log("LLM", f"diagnose_reactive error: {e}")
            return None

    # ------------------------------------------------------------------ business-logic detection
    def detect_business_logic(
        self,
        fields: List[Dict[str, str]],
        page_url: str = "",
        page_title: str = "",
        visible_text: str = "",
    ) -> List[str]:
        """Detect which high-level business-logic categories a form/page maps to.

        Returns a list with any of:
          - "UNIQUENESS_CONFLICT"
          - "TEMPORAL_ANOMALY"
          - "RESOURCE_QUOTA_EXTREMES"
          - "PRIVILEGE_ESCALATION"
          - "STATE_MACHINE_VIOLATION"

        Uses the LLM backend when available; returns an empty list on failure.
        """
        if not self._backend:
            return []

        system = _prompts.BUSINESS_LOGIC_CATEGORIES_SYSTEM

        # Build a concise user description
        user_parts = []
        if page_url:
            user_parts.append(f"Page: {page_url}")
        if page_title:
            user_parts.append(f"Title: {page_title}")
        if visible_text:
            user_parts.append(f"VisibleText: {visible_text[:800]}")
        user_parts.append("Fields:")
        for f in fields[:30]:
            user_parts.append(
                f"- role={f.get('semantic_role') or f.get('name', '')}, type={f.get('html_type','')}, label={f.get('label_text','')[:60]}"
            )

        user = "\n".join(user_parts)

        try:
            raw = self._backend.chat(system, user, temperature=0.0, max_tokens=512)
            data = _extract_json(raw)
            if not data:
                return []
            if isinstance(data, list):
                out: List[str] = []
                for item in data:
                    try:
                        s = str(item).strip().upper().replace(" ", "_")
                        # Map common synonyms
                        if s in ("UNIQUENESS_CONFLICT", "DUPLICATE", "DUPLICATEENTRY"):
                            out.append("UNIQUENESS_CONFLICT")
                        elif s in ("TEMPORAL_ANOMALY", "TIME_ANOMALY", "TIME_OVERLAP"):
                            out.append("TEMPORAL_ANOMALY")
                        elif s in ("RESOURCE_QUOTA_EXTREMES", "QUOTA", "LIMIT_EXCEEDED"):
                            out.append("RESOURCE_QUOTA_EXTREMES")
                        elif s in ("PRIVILEGE_ESCALATION", "UNAUTHORIZED", "UNAUTHORIZED_ACCESS"):
                            out.append("PRIVILEGE_ESCALATION")
                        elif s in ("STATE_MACHINE_VIOLATION", "ILLEGAL_STATE_TRANSITION", "ILLEGAL_TRANSITION"):
                            out.append("STATE_MACHINE_VIOLATION")
                    except Exception:
                        continue
                # Deduplicate while preserving order
                seen = set()
                out_unique: List[str] = []
                for x in out:
                    if x not in seen:
                        seen.add(x)
                        out_unique.append(x)
                return out_unique
        except Exception:
            _log("LLM", "detect_business_logic: LLM call failed")
            return []
        return []

    # ------------------------------------------------------------------ adversarial combo generation
    def generate_adversarial_combos(
        self,
        fields: List[Dict[str, str]],
        business_logic_targets: List[str],
        page_url: str = "",
        page_title: str = "",
    ) -> List[Dict[str, str]]:
        """Generate adversarial ISP combos targeting the requested business logic categories.

        Returns a flat list of dicts mapping semantic_role -> value. Each combo will
        also include a key "_isp_tier": "llm" so callers can prioritise them.
        """
        if not self._backend or not business_logic_targets:
            return []

        system = _prompts.ADVERSARIAL_GENERATOR_SYSTEM

        user_parts = []
        if page_url:
            user_parts.append(f"Page: {page_url}")
        if page_title:
            user_parts.append(f"Title: {page_title}")
        user_parts.append("Targets: " + ", ".join(business_logic_targets))
        user_parts.append("Fields:")
        for f in fields[:50]:
            user_parts.append(
                f"- role={f.get('semantic_role') or f.get('name','')}, type={f.get('html_type','')}, label={f.get('label_text','')[:80]}"
            )
        user = "\n".join(user_parts)

        try:
            raw = self._backend.chat(system, user, temperature=0.3, max_tokens=2048)
            data = _extract_json(raw)
            if not data:
                return []
            result: List[Dict[str, str]] = []
            # Accept either list-of-objects or dict of business_logic->combos
            if isinstance(data, dict):
                # Convert dict to list of entries
                items = []
                for k, v in data.items():
                    items.append({"business_logic": k, "combos": v})
            elif isinstance(data, list):
                items = data
            else:
                return []

            for entry in items:
                bl = str(entry.get("business_logic", "")).upper()
                combos = entry.get("combos") or []
                if not isinstance(combos, list):
                    continue
                for c in combos:
                    if not isinstance(c, dict):
                        continue
                    combo_clean: Dict[str, str] = {str(k).upper(): str(v) for k, v in c.items()}
                    combo_clean["_isp_tier"] = "llm"
                    combo_clean["_isp_bl"] = bl
                    result.append(combo_clean)
            return result
        except Exception as e:
            _log("LLM", f"generate_adversarial_combos error: {e}")
            return []

    # ------------------------------------------------------------------ exploration completeness check
    def review_family_audit(
        self,
        *,
        current_family: str = "",
        current_score: float = 0.0,
        coverage_stalls: int = 0,
        state_revisits: int = 0,
        candidates: Optional[List[Dict[str, Any]]] = None,
        audit_summary: str = "",
    ) -> Optional[Dict[str, Any]]:
        """LLM stalled-time family reranker.

        Used only when rule-based periodic family audit cannot confidently
        choose a breakout family. The LLM must pick from the provided
        candidate families only.
        """
        if not self._backend:
            return None
        if not self._fill_enabled and not self._classify_enabled and not self._diagnostic_enabled:
            return None
        if not candidates:
            return None

        system = _prompts.ROUTE_BREAKOUT_SYSTEM

        user_parts = [
            f"Current family: {current_family}",
            f"Current family score: {current_score:.2f}",
            f"Coverage stalls: {coverage_stalls}",
            f"State revisits: {state_revisits}",
        ]
        if audit_summary:
            user_parts.append(f"Current audit summary: {audit_summary}")
        user_parts.append("Candidate families:")
        for cand in candidates[:8]:
            user_parts.append(
                "  - "
                f"{cand.get('family','')} | url={cand.get('representative_url','')} | "
                f"value={cand.get('value_score',0):.2f} | breakthrough={cand.get('breakthrough_score',0):.2f} | "
                f"fallback={cand.get('fallback_score',0):.2f} | candidate={cand.get('candidate_score',0):.2f} | "
                f"recent_pos={cand.get('recent_positive',0):.2f} | recent_drag={cand.get('recent_drag',0):.2f} | "
                f"recent_branch={cand.get('recent_branch_gain',0):.3f} | "
                f"recent_targets={cand.get('recent_business_targets',0):.2f} | "
                f"recent_success={cand.get('recent_post_submit_successes',0):.2f} | "
                f"recent_no_target={cand.get('recent_no_business_targets',0):.2f} | "
                f"recent_low_yield={cand.get('recent_low_yield_hits',0):.2f} | "
                f"pseudo={cand.get('recent_pseudo_hits',0):.2f} | cooled={cand.get('cooled', False)}"
            )

        user = "\n".join(user_parts)

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.1, max_tokens=700)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                return None
            return {
                "breakout_family": str(result.get("breakout_family") or "").strip(),
                "mode": str(result.get("mode") or "probe").strip().lower(),
                "confidence": float(result.get("confidence", 0.0) or 0.0),
                "reason": str(result.get("reason") or "").strip(),
            }
        except Exception as e:
            _log("LLM", f"review_family_audit error: {e}")
            return None

    # ------------------------------------------------------------------ exploration completeness check
    def check_exploration_completeness(
        self,
        *,
        page_url: str = "",
        page_title: str = "",
        visible_text: str = "",
        visited_urls: Optional[List[str]] = None,
        links_on_page: Optional[List[Dict[str, str]]] = None,
        interactive_elements: Optional[List[Dict[str, str]]] = None,
        recent_actions: Optional[List[str]] = None,
        stall_reason: str = "",
        coverage_line_pct: float = 0.0,
        coverage_branch_pct: float = 0.0,
    ) -> Optional[Dict[str, Any]]:
        """LLM exploration completeness check — called before declaring 'DONE'.

        When the rule-based explorer thinks all links/elements are exhausted,
        this method asks the LLM to verify by analysing the page content and
        suggesting undiscovered navigation paths (e.g. table rows, pagination,
        search variations, in-page buttons, different query parameters).

        Returns
        -------
        dict with keys:
          - "truly_done": bool — True if LLM agrees exploration is complete
          - "suggestions": list[dict] — each {"type": "navigate|click|fill|search",
                "target": str, "value": str|None, "reason": str}
          - "new_categories": list[str] — new BL categories the LLM thinks apply
          - "category_mappings": list[dict] — fuzzy matches to existing categories
                {"page_pattern": str, "suggested_category": str, "confidence": float}
        or None on failure / when disabled.
        """
        if not self._backend:
            return None
        if not self._fill_enabled and not self._classify_enabled and not self._diagnostic_enabled:
            return None

        system = _prompts.EXPLORATION_COMPLETENESS_SYSTEM

        user_parts = []
        user_parts.append(f"Current URL: {page_url}")
        if page_title:
            user_parts.append(f"Page title: {page_title}")
        if stall_reason:
            user_parts.append(f"Stall reason: {stall_reason}")

        if coverage_line_pct > 0:
            user_parts.append(f"Coverage: line={coverage_line_pct:.1f}%, branch={coverage_branch_pct:.1f}%")

        if visited_urls:
            user_parts.append(f"Already visited URLs ({len(visited_urls)}):")
            for u in visited_urls[-30:]:
                user_parts.append(f"  - {u}")

        if links_on_page:
            user_parts.append(f"Links on current page ({len(links_on_page)}):")
            for lnk in links_on_page[:20]:
                user_parts.append(f"  - href={lnk.get('href','')}, text='{lnk.get('text','')}'")

        if interactive_elements:
            user_parts.append(f"Interactive elements on page ({len(interactive_elements)}):")
            for el in interactive_elements[:20]:
                user_parts.append(
                    f"  - <{el.get('tag','')}> selector={el.get('selector','')}, "
                    f"text='{el.get('text','')[:60]}', type={el.get('type','')}")

        if recent_actions:
            user_parts.append("Recent actions:")
            for ra in recent_actions[-10:]:
                user_parts.append(f"  - {ra[:200]}")

        if visible_text:
            user_parts.append(f"Visible page text (truncated):\n{visible_text[:2000]}")

        user = "\n".join(user_parts)

        try:
            self._call_count += 1
            raw = self._backend.chat(system, user, temperature=0.2, max_tokens=2048)
            result = _extract_json(raw)
            if not isinstance(result, dict):
                _log("LLM", f"check_exploration_completeness: expected dict, got {type(result)}")
                return None

            truly_done = bool(result.get("truly_done", True))
            reasoning = str(result.get("reasoning", ""))[:300]

            # Parse suggestions
            raw_suggestions = result.get("suggestions", [])
            if not isinstance(raw_suggestions, list):
                raw_suggestions = []
            valid_types = {"navigate", "click", "fill", "search"}
            suggestions = []
            for s in raw_suggestions[:15]:
                if not isinstance(s, dict):
                    continue
                s_type = str(s.get("type", "navigate")).lower()
                if s_type not in valid_types:
                    s_type = "navigate"
                suggestions.append({
                    "type": s_type,
                    "target": str(s.get("target", ""))[:500],
                    "value": s.get("value"),
                    "reason": str(s.get("reason", ""))[:200],
                })

            # Parse new categories
            raw_cats = result.get("new_categories", [])
            new_categories = []
            if isinstance(raw_cats, list):
                for c in raw_cats[:5]:
                    cat = str(c).strip().upper().replace(" ", "_")
                    if cat and cat not in PREDEFINED_BL_CATEGORIES:
                        new_categories.append(cat)

            # Parse category mappings
            raw_mappings = result.get("category_mappings", [])
            category_mappings = []
            if isinstance(raw_mappings, list):
                for m in raw_mappings[:10]:
                    if not isinstance(m, dict):
                        continue
                    suggested = str(m.get("suggested_category", "")).strip().upper().replace(" ", "_")
                    category_mappings.append({
                        "page_pattern": str(m.get("page_pattern", ""))[:200],
                        "suggested_category": suggested,
                        "confidence": max(0.0, min(1.0, float(m.get("confidence", 0.5)))),
                    })

            plan = {
                "truly_done": truly_done,
                "reasoning": reasoning,
                "suggestions": suggestions,
                "new_categories": new_categories,
                "category_mappings": category_mappings,
            }
            _log("LLM", f"check_exploration_completeness: done={truly_done} | "
                 f"{len(suggestions)} suggestions | reasoning={reasoning[:100]}")
            return plan
        except Exception as e:
            _log("LLM", f"check_exploration_completeness error: {e}")
            return None


# ---------------------------------------------------------------------------
# LLM ISP Pre-Planner — background ISP planning + cross-page linkage
# ---------------------------------------------------------------------------

@dataclass
class PlannedISPTest:
    """A single pre-planned ISP test case generated by the LLM."""
    page_url: str
    page_title: str
    business_logic: str          # e.g. "TEMPORAL_ANOMALY"
    motivation: str              # human-readable reason
    fill_values: Dict[str, str]  # semantic_role -> value
    linked_pages: List[str]      # URLs of linked pages (cross-page deps)
    executed: bool = False
    result: Optional[str] = None  # "validation_error" | "no_change" | "error"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page_url": self.page_url,
            "page_title": self.page_title,
            "business_logic": self.business_logic,
            "motivation": self.motivation,
            "fill_values": self.fill_values,
            "linked_pages": self.linked_pages,
            "executed": self.executed,
            "result": self.result,
        }


@dataclass
class PageFormInfo:
    """Cached form page info for cross-page linkage detection."""
    url: str
    title: str
    fields: List[Dict[str, str]]
    visible_text: str
    discovered_step: int


class LLMISPPlanner:
    """Background LLM ISP planner with cross-page linkage awareness.

    Responsibilities:
    - Queue form pages for ISP planning as the rule agent visits them
    - Call LLM to generate ISP test plans (with fill values + motivations)
    - Detect cross-page linkage when new form pages are discovered
    - Store planned tests for later execution by the rule agent
    """

    def __init__(self, llm_service: Optional[LLMFormService] = None) -> None:
        self._llm: Optional[LLMFormService] = llm_service
        self._page_forms: Dict[str, PageFormInfo] = {}       # url -> form info
        self._planned_tests: List[PlannedISPTest] = []       # all planned tests
        self._linkage_checked: set = set()                    # (url_a, url_b) pairs already checked
        self._planning_in_progress: set = set()               # URLs currently being planned
        self._dynamic_categories: set = set()                 # categories added via LLM rescue
        import threading
        self._lock = threading.Lock()
        self._executor: Optional[Any] = None

    def _get_executor(self) -> Any:
        if self._executor is None:
            from concurrent.futures import ThreadPoolExecutor
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="isp-planner")
        return self._executor

    @property
    def has_pending_tests(self) -> bool:
        return any(not t.executed for t in self._planned_tests)

    @property
    def pending_count(self) -> int:
        return sum(1 for t in self._planned_tests if not t.executed)

    @property
    def total_planned(self) -> int:
        return len(self._planned_tests)

    def get_pending_tests(self) -> List[PlannedISPTest]:
        """Return all not-yet-executed planned tests."""
        with self._lock:
            return [t for t in self._planned_tests if not t.executed]

    def get_tests_for_page(self, url: str) -> List[PlannedISPTest]:
        """Return pending tests for a specific page URL."""
        norm = self._norm_url(url)
        with self._lock:
            return [t for t in self._planned_tests if not t.executed and self._norm_url(t.page_url) == norm]

    def record_page_visit(
        self,
        url: str,
        title: str,
        fields: List[Dict[str, str]],
        visible_text: str,
        step: int,
        background: bool = True,
    ) -> None:
        """Record a form page visit and queue ISP planning.

        If background=True, the LLM call runs in a background thread.
        """
        norm = self._norm_url(url)
        if norm in self._page_forms:
            return  # already recorded

        info = PageFormInfo(url=url, title=title, fields=fields,
                            visible_text=visible_text[:1500], discovered_step=step)
        with self._lock:
            self._page_forms[norm] = info

        _log("ISP-Planner", f"Recorded form page: {url} ({len(fields)} fields, step={step})")

        if not self._llm or not getattr(self._llm, '_backend', None):
            _log("ISP-Planner", "No LLM backend — skipping ISP planning")
            return

        if background:
            self._get_executor().submit(self._plan_page_isp, info)
            # Also check cross-page linkage in background
            self._get_executor().submit(self._check_cross_page_linkage, info)
        else:
            self._plan_page_isp(info)
            self._check_cross_page_linkage(info)

    def _plan_page_isp(self, info: PageFormInfo) -> None:
        """Generate ISP test plans for a page using the LLM."""
        norm = self._norm_url(info.url)
        with self._lock:
            if norm in self._planning_in_progress:
                return
            self._planning_in_progress.add(norm)

        try:
            llm = self._llm
            if not llm or not getattr(llm, '_backend', None):
                return

            # Step 1: Detect business logic targets
            bl_targets = llm.detect_business_logic(
                info.fields, page_url=info.url,
                page_title=info.title, visible_text=info.visible_text,
            )
            if not bl_targets:
                _log("ISP-Planner", f"No business-logic targets for {info.url}")
                return

            _log("ISP-Planner", f"BL targets for {info.url}: {bl_targets}")

            # Step 2: Generate adversarial combos with motivations
            planned = self._generate_planned_tests(llm, info, bl_targets)
            if planned:
                with self._lock:
                    self._planned_tests.extend(planned)
                _log("ISP-Planner", f"Pre-planned {len(planned)} ISP test(s) for {info.url}")
        except Exception as e:
            _log("ISP-Planner", f"Planning failed for {info.url}: {e}")
        finally:
            with self._lock:
                self._planning_in_progress.discard(norm)

    def _generate_planned_tests(
        self, llm: LLMFormService, info: PageFormInfo, bl_targets: List[str],
    ) -> List[PlannedISPTest]:
        """Ask LLM to generate fill values + motivations for each BL target."""
        backend = getattr(llm, '_backend', None)
        if not backend:
            return []

        system = _prompts.ISP_PLANNER_SYSTEM

        user_parts = [f"Page: {info.url}", f"Title: {info.title}"]
        user_parts.append("Targets: " + ", ".join(bl_targets))
        user_parts.append("Fields:")
        for f in info.fields[:30]:
            user_parts.append(
                f"- role={f.get('semantic_role','')}, type={f.get('html_type','')}, "
                f"label={f.get('label_text','')[:60]}"
            )
        if info.visible_text:
            user_parts.append(f"VisibleText: {info.visible_text[:600]}")

        try:
            raw = backend.chat(system, "\n".join(user_parts), temperature=0.2, max_tokens=2048)
            data = _extract_json(raw)
            if not isinstance(data, list):
                return []

            results: List[PlannedISPTest] = []
            for item in data[:10]:  # cap at 10 tests per page
                if not isinstance(item, dict):
                    continue
                bl = str(item.get("business_logic", "")).strip().upper().replace(" ", "_")
                # Strict enforcement: only predefined categories allowed on pages
                if bl not in PREDEFINED_BL_CATEGORIES:
                    _log("ISP-Planner", f"Rejected non-predefined category '{bl}' for {info.url}")
                    continue
                motivation = str(item.get("motivation", ""))[:200]
                fill = item.get("fill_values", {})
                if not isinstance(fill, dict) or not fill:
                    continue
                linked = item.get("linked_pages", [])
                if not isinstance(linked, list):
                    linked = []
                results.append(PlannedISPTest(
                    page_url=info.url,
                    page_title=info.title,
                    business_logic=bl,
                    motivation=motivation,
                    fill_values={str(k): str(v) for k, v in fill.items()},
                    linked_pages=[str(u) for u in linked[:5]],
                ))
            return results
        except Exception as e:
            _log("ISP-Planner", f"_generate_planned_tests error: {e}")
            return []

    def _check_cross_page_linkage(self, new_info: PageFormInfo) -> None:
        """When a new form page is discovered, check if existing pages have linked logic."""
        if not self._llm or not getattr(self._llm, '_backend', None):
            return
        backend = getattr(self._llm, '_backend', None)
        if not backend:
            return

        new_norm = self._norm_url(new_info.url)
        existing_pages: List[PageFormInfo] = []
        with self._lock:
            for norm, info in self._page_forms.items():
                if norm == new_norm:
                    continue
                pair = (min(norm, new_norm), max(norm, new_norm))
                if pair in self._linkage_checked:
                    continue
                self._linkage_checked.add(pair)
                existing_pages.append(info)

        if not existing_pages:
            return

        # Ask LLM if any pair of pages has cross-page linked logic
        for existing in existing_pages[:5]:  # cap to avoid excessive API calls
            self._detect_linkage_pair(backend, existing, new_info)

    def _detect_linkage_pair(self, backend: Any, page_a: PageFormInfo, page_b: PageFormInfo) -> None:
        """Ask LLM if two form pages have cross-page linked logic worth testing."""
        system = _prompts.CROSS_PAGE_DEPENDENCY_SYSTEM

        user_parts = [
            f"Page A: {page_a.url} (title: {page_a.title})",
            "Fields A:",
        ]
        for f in page_a.fields[:15]:
            user_parts.append(f"  - role={f.get('semantic_role','')}, label={f.get('label_text','')[:40]}")
        user_parts.append(f"Page B: {page_b.url} (title: {page_b.title})")
        user_parts.append("Fields B:")
        for f in page_b.fields[:15]:
            user_parts.append(f"  - role={f.get('semantic_role','')}, label={f.get('label_text','')[:40]}")

        try:
            raw = backend.chat(system, "\n".join(user_parts), temperature=0.1, max_tokens=1500)
            data = _extract_json(raw)
            if not isinstance(data, list) or not data:
                return

            new_tests: List[PlannedISPTest] = []
            for item in data[:5]:
                if not isinstance(item, dict):
                    continue
                bl = str(item.get("business_logic", "CROSS_PAGE")).strip().upper().replace(" ", "_")
                # Strict enforcement: only predefined categories in cross-page plans
                if bl not in PREDEFINED_BL_CATEGORIES:
                    _log("ISP-Planner", f"Rejected non-predefined cross-page category '{bl}'")
                    continue
                motivation = str(item.get("motivation", "cross-page linkage"))[:200]
                sequence = item.get("sequence", [])
                if not isinstance(sequence, list) or len(sequence) < 2:
                    continue

                # Create a planned test for each step, linking to the sequence
                linked_urls = [str(s.get("page_url", "")) for s in sequence if isinstance(s, dict)]
                for step_item in sequence:
                    if not isinstance(step_item, dict):
                        continue
                    step_url = str(step_item.get("page_url", ""))
                    fill = step_item.get("fill_values", {})
                    if not isinstance(fill, dict) or not fill:
                        continue
                    new_tests.append(PlannedISPTest(
                        page_url=step_url,
                        page_title="",
                        business_logic=bl,
                        motivation=f"[cross-page] {motivation}",
                        fill_values={str(k): str(v) for k, v in fill.items()},
                        linked_pages=linked_urls,
                    ))

            if new_tests:
                with self._lock:
                    self._planned_tests.extend(new_tests)
                _log("ISP-Planner", f"Cross-page linkage: {page_a.url} ↔ {page_b.url} → {len(new_tests)} test(s)")

        except Exception as e:
            _log("ISP-Planner", f"Cross-page linkage check failed: {e}")

    def save_plans(self, path: str) -> None:
        """Save all planned tests to a JSON file (llm_isp_plans.json)."""
        with self._lock:
            data = {
                "total_planned": len(self._planned_tests),
                "total_executed": sum(1 for t in self._planned_tests if t.executed),
                "pages_recorded": len(self._page_forms),
                "plans": [t.to_dict() for t in self._planned_tests],
            }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        _log("ISP-Planner", f"Saved {len(self._planned_tests)} planned tests to {path}")

    def save_catalog(self, catalog_path: str) -> None:
        """Save LLM ISP catalog — the authoritative LLM-generated test repository.

        This is write-only for the LLM planner, read-only for the rule agent.
        Separated from llm_isp_plans.json to enforce clear ownership boundaries.
        """
        with self._lock:
            catalog = {
                "version": 1,
                "description": "LLM ISP Catalog — LLM-generated test plans. Rule agent: READ-ONLY.",
                "predefined_categories": sorted(PREDEFINED_BL_CATEGORIES),
                "dynamic_categories": sorted(self._dynamic_categories),
                "total_plans": len(self._planned_tests),
                "total_executed": sum(1 for t in self._planned_tests if t.executed),
                "pages_recorded": len(self._page_forms),
                "page_index": {
                    norm: {
                        "url": info.url,
                        "title": info.title,
                        "field_count": len(info.fields),
                        "discovered_step": info.discovered_step,
                    }
                    for norm, info in self._page_forms.items()
                },
                "plans": [t.to_dict() for t in self._planned_tests],
            }
        with open(catalog_path, "w", encoding="utf-8") as f:
            json.dump(catalog, f, indent=2, ensure_ascii=False)
        _log("ISP-Planner", f"Saved LLM ISP catalog ({len(self._planned_tests)} plans) to {catalog_path}")

    @staticmethod
    def load_catalog_readonly(catalog_path: str) -> Dict[str, Any]:
        """Load the LLM ISP catalog for read-only consumption by the rule agent.

        Returns the catalog dict, or an empty dict on failure.
        """
        try:
            with open(catalog_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def get_categories_for_url(self, url: str) -> List[str]:
        """Return the BL categories detected for a given URL (for rule agent lookup)."""
        norm = self._norm_url(url)
        with self._lock:
            return list({
                t.business_logic for t in self._planned_tests
                if self._norm_url(t.page_url) == norm and not t.executed
            })

    def add_dynamic_category(self, category: str) -> None:
        """Register a new dynamic category discovered via LLM rescue (coverage stall).

        Only this method may introduce categories beyond the predefined set.
        """
        cat = category.strip().upper().replace(" ", "_")
        with self._lock:
            self._dynamic_categories.add(cat)
        _log("ISP-Planner", f"Registered dynamic category via LLM rescue: {cat}")

    def shutdown(self) -> None:
        """Shutdown the background executor."""
        if self._executor:
            self._executor.shutdown(wait=False)

    @staticmethod
    def _norm_url(url: str) -> str:
        """Normalize URL for comparison while preserving SPA hash routes."""
        try:
            from core.classifiers import normalize_url
        except Exception:
            from .classifiers import normalize_url
        return normalize_url(url or "")
