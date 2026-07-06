"""Semantic Decider V1.

Turns a page snapshot plus a test goal into a logical GUI action.  This layer
intentionally avoids selectors, observer ids, and coordinates; Widget Matcher is
responsible for mapping the semantic target to concrete elements.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Sequence

from core import prompts as _prompts

try:  # pragma: no cover - import style depends on execution cwd
    from core.llm_service import _extract_json
except Exception:  # pragma: no cover
    from .llm_service import _extract_json


@dataclass(frozen=True)
class LogicalAction:
    action_type: str
    intent: str
    target_description: str = ""
    input_text: str = ""
    scroll_direction: str = ""
    confidence: float = 0.0
    rationale: str = ""


class SemanticDecider:
    """LLM-backed logical action planner.

    It is side-effect-free: no Playwright calls, no clicks, no selector choice.
    """

    VALID_ACTIONS: frozenset[str] = frozenset({
        "click",
        "fill",
        "scroll",
        "navigate",
        "back",
        "wait",
        "skip",
    })
    VALID_SCROLL_DIRECTIONS: frozenset[str] = frozenset({
        "",
        "up",
        "down",
        "left",
        "right",
    })

    def decide_with_backend(
        self,
        backend: Any,
        snapshot: Dict[str, Any],
        *,
        goal: str = "",
        recent_actions: Sequence[Dict[str, Any] | str] | None = None,
        page_summary: str = "",
        graph_plan_context: Dict[str, Any] | None = None,
        max_elements: int = 20,
    ) -> LogicalAction:
        system, user = self.build_prompt(
            snapshot,
            goal=goal,
            recent_actions=recent_actions,
            page_summary=page_summary,
            graph_plan_context=graph_plan_context,
            max_elements=max_elements,
        )
        response = backend.chat(system, user, temperature=0.2, max_tokens=700)
        payload = _extract_json(response)
        if not isinstance(payload, dict):
            raise ValueError("SemanticDecider expected a JSON object response")
        return self.parse_logical_action(payload)

    def build_prompt(
        self,
        snapshot: Dict[str, Any],
        *,
        goal: str = "",
        recent_actions: Sequence[Dict[str, Any] | str] | None = None,
        page_summary: str = "",
        graph_plan_context: Dict[str, Any] | None = None,
        max_elements: int = 20,
    ) -> tuple[str, str]:
        elements = self._summarize_elements(snapshot.get("elements") or [], max_elements=max_elements)
        history = self._summarize_recent_actions(recent_actions or [])
        graph_plan = self._summarize_graph_plan_context(graph_plan_context or {})
        system = _prompts.SEMANTIC_DECIDER_SYSTEM
        user = (
            "Goal:\n"
            f"{goal or '(no explicit goal; maximize meaningful feature coverage)'}\n\n"
            "Current page:\n"
            f"- url: {snapshot.get('url', '')}\n"
            f"- title: {snapshot.get('title', '')}\n"
            f"- page_type: {snapshot.get('page_type', '')}\n"
            f"- ready_state: {snapshot.get('ready_state', '')}\n"
            f"- summary: {page_summary or '(none)'}\n\n"
            "Recent actions:\n"
            f"{history or '(none)'}\n\n"
            "Graph/Plan working memory:\n"
            f"{graph_plan or '(none)'}\n\n"
            "Visible actionable elements, summarized for reasoning only:\n"
            f"{elements or '(none)'}\n\n"
            "Return JSON with exactly these fields:\n"
            "{\n"
            '  "action_type": "click|fill|scroll|navigate|back|wait|skip",\n'
            '  "intent": "short natural-language reason for the next step",\n'
            '  "target_description": "semantic target, e.g. save button or email input",\n'
            '  "input_text": "text only for fill/navigate when needed",\n'
            '  "scroll_direction": "up|down|left|right only for scroll",\n'
            '  "confidence": 0.0,\n'
            '  "rationale": "brief explanation"\n'
            "}\n"
            "Remember: do not output selectors, XPath, pixels, coordinates, bounding boxes, or observer_id."
        )
        return system, user

    def parse_logical_action(self, payload: Dict[str, Any]) -> LogicalAction:
        action_type = str(payload.get("action_type") or "").strip().lower()
        if action_type == "type":
            action_type = "fill"
        elif action_type == "submit":
            action_type = "click"
        if action_type not in self.VALID_ACTIONS:
            action_type = "skip"

        scroll_direction = str(payload.get("scroll_direction") or "").strip().lower()
        if scroll_direction not in self.VALID_SCROLL_DIRECTIONS:
            scroll_direction = ""
        if action_type != "scroll":
            scroll_direction = ""

        confidence = self._clamp_float(payload.get("confidence"), default=0.0)
        target_description = self._clean_semantic_text(payload.get("target_description"))
        input_text = self._clean_input_text(payload.get("input_text"))
        intent = self._clean_semantic_text(payload.get("intent"))
        rationale = self._clean_semantic_text(payload.get("rationale"))

        if action_type in {"click", "fill"} and not target_description:
            action_type = "skip"
            rationale = rationale or "Missing semantic target description."
        if action_type == "fill" and not input_text:
            action_type = "skip"
            rationale = rationale or "Missing input text for fill action."

        return LogicalAction(
            action_type=action_type,
            intent=intent,
            target_description=target_description,
            input_text=input_text,
            scroll_direction=scroll_direction,
            confidence=confidence,
            rationale=rationale,
        )

    def _summarize_elements(self, elements: Iterable[Any], *, max_elements: int) -> str:
        lines: List[str] = []
        for element in elements:
            if len(lines) >= max(1, max_elements):
                break
            if not isinstance(element, dict):
                continue
            parts = [
                f"tag={element.get('tag', '')}",
                f"role={element.get('role', '')}",
                f"type={element.get('type', '')}",
                f"text={element.get('text', '')}",
                f"label={element.get('aria_label', '')}",
                f"placeholder={element.get('placeholder', '')}",
                f"name={element.get('name', '')}",
                f"disabled={bool(element.get('disabled'))}",
            ]
            lines.append("- " + "; ".join(str(part)[:180] for part in parts))
        return "\n".join(lines)

    def _summarize_recent_actions(self, recent_actions: Sequence[Dict[str, Any] | str]) -> str:
        lines: List[str] = []
        for item in recent_actions[-8:]:
            if isinstance(item, dict):
                action = item.get("action") or item.get("action_type") or item.get("type") or ""
                target = item.get("target") or item.get("target_description") or item.get("selector") or ""
                result = item.get("result") or item.get("status") or ""
                lines.append(f"- {action}: {target} {result}".strip())
            else:
                lines.append(f"- {str(item)[:220]}")
        return "\n".join(lines)

    def _summarize_graph_plan_context(self, context: Dict[str, Any]) -> str:
        if not context:
            return ""
        lines = [
            f"- current_family: {context.get('current_family', '')}",
            f"- loop_risk: {context.get('loop_risk', '')}",
        ]
        for key, label in (
            ("attention_notes", "attention"),
            ("pending_plan", "pending_plan"),
            ("productive_families", "productive"),
            ("dead_end_families", "dead_end"),
            ("frontier_hints", "frontier"),
        ):
            values = context.get(key) or []
            if not values:
                continue
            snippets: List[str] = []
            for item in values[:3]:
                if isinstance(item, dict):
                    snippets.append(str(item.get("goal") or item.get("family") or item.get("url") or "")[:120])
                else:
                    snippets.append(str(item)[:160])
            lines.append(f"- {label}: {', '.join(s for s in snippets if s)}")
        return "\n".join(line for line in lines if line.strip())

    def _clean_semantic_text(self, value: Any) -> str:
        text = str(value or "").replace("\n", " ").strip()
        forbidden = ("#", ".", "//", "xpath", "css=", "observer_id", "bbox", "coordinate", "pixel")
        lowered = text.lower()
        if any(token in lowered for token in forbidden):
            return ""
        return " ".join(text.split())[:240]

    def _clean_input_text(self, value: Any) -> str:
        return str(value or "").replace("\n", " ").strip()[:500]

    def _clamp_float(self, value: Any, *, default: float) -> float:
        try:
            parsed = float(value)
        except Exception:
            return default
        return max(0.0, min(1.0, parsed))
