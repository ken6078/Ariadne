"""Widget Matcher V1.

Maps a semantic target description from a future Decider onto elements captured
by Structured Observer.  This layer deliberately returns ranked candidates; it
does not click or mutate browser state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Sequence


_TOKEN_RE = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)


@dataclass(frozen=True)
class WidgetMatch:
    observer_id: str
    selector: str
    score: float
    confidence: str
    reasons: tuple[str, ...]
    element: Dict[str, Any]
    click_point: tuple[int, int] | None = None


class WidgetMatcher:
    ACTION_TAG_BONUS: dict[str, tuple[str, ...]] = {
        "click": ("a", "button"),
        "submit": ("button", "input"),
        "fill": ("input", "textarea", "select"),
        "type": ("input", "textarea"),
        "select": ("select",),
    }

    ACTION_ROLE_BONUS: dict[str, tuple[str, ...]] = {
        "click": ("button", "link", "menuitem", "tab", "option"),
        "submit": ("button",),
        "fill": ("textbox", "combobox", "searchbox"),
        "type": ("textbox", "searchbox"),
        "select": ("combobox", "listbox", "option"),
    }

    SYNONYMS: dict[str, tuple[str, ...]] = {
        "login": ("log in", "sign in", "signin", "登入"),
        "signup": ("sign up", "register", "create account", "註冊"),
        "save": ("submit", "create", "update", "done", "儲存", "保存", "送出"),
        "delete": ("remove", "trash", "destroy", "刪除", "移除"),
        "search": ("find", "query", "lookup", "搜尋", "查詢"),
        "email": ("e-mail", "mail", "account", "username"),
        "password": ("pass", "pwd", "credential", "密碼"),
    }

    FIELD_KEYS: tuple[str, ...] = (
        "text",
        "aria_label",
        "placeholder",
        "title",
        "name",
        "id",
        "selector",
        "href",
        "tag",
        "role",
        "type",
    )

    GENERIC_TERMS: frozenset[str] = frozenset({
        "button",
        "click",
        "date",
        "field",
        "form",
        "input",
        "option",
        "select",
        "submit",
        "type",
        "value",
    })

    def __init__(self, *, strict_action_types: bool = True) -> None:
        self.strict_action_types = strict_action_types

    def rank(
        self,
        snapshot: Dict[str, Any],
        *,
        target_description: str,
        action_type: str = "",
        top_k: int = 5,
    ) -> List[WidgetMatch]:
        terms = self._expand_terms(target_description)
        action = str(action_type or "").strip().lower()
        matches: List[WidgetMatch] = []
        for element in snapshot.get("elements") or []:
            if not isinstance(element, dict):
                continue
            selector = str(element.get("selector") or "").strip()
            observer_id = str(element.get("observer_id") or "").strip()
            if not selector or not observer_id:
                continue
            if self.strict_action_types and not self._action_compatible(
                element,
                action_type=action,
            ):
                continue
            score, reasons = self._score_element(element, terms=terms, action_type=action)
            if score <= 0:
                continue
            click_point = self._click_point(element)
            matches.append(
                WidgetMatch(
                    observer_id=observer_id,
                    selector=selector,
                    score=round(score, 3),
                    confidence=self._confidence(
                        element,
                        terms=terms,
                        reasons=reasons,
                    ),
                    reasons=tuple(reasons),
                    element=element,
                    click_point=click_point,
                )
            )
        matches.sort(key=lambda match: match.score, reverse=True)
        return matches[: max(1, top_k)]

    def best(
        self,
        snapshot: Dict[str, Any],
        *,
        target_description: str,
        action_type: str = "",
    ) -> WidgetMatch | None:
        ranked = self.rank(
            snapshot,
            target_description=target_description,
            action_type=action_type,
            top_k=1,
        )
        return ranked[0] if ranked else None

    def action_compatible(self, element: Dict[str, Any], *, action_type: str) -> bool:
        return self._action_compatible(element, action_type=action_type)

    def _score_element(
        self,
        element: Dict[str, Any],
        *,
        terms: Sequence[str],
        action_type: str,
    ) -> tuple[float, List[str]]:
        haystack_fields = {
            key: str(element.get(key) or "").strip().lower()
            for key in self.FIELD_KEYS
        }
        haystack = " ".join(haystack_fields.values())
        score = 0.0
        semantic_score = 0.0
        reasons: List[str] = []

        for term in terms:
            if not term:
                continue
            if term in haystack:
                score += 2.0
                semantic_score += 2.0
                reasons.append(f"text:{term}")
            for key in ("text", "aria_label", "placeholder", "name", "id"):
                if term and term in haystack_fields.get(key, ""):
                    score += 1.0
                    semantic_score += 1.0
                    reasons.append(f"{key}:{term}")

        if semantic_score <= 0:
            return 0.0, []

        tag = haystack_fields.get("tag", "")
        role = haystack_fields.get("role", "")
        if action_type:
            if tag in self.ACTION_TAG_BONUS.get(action_type, ()):
                score += 2.0
                reasons.append(f"tag_matches_action:{tag}")
            if role in self.ACTION_ROLE_BONUS.get(action_type, ()):
                score += 2.0
                reasons.append(f"role_matches_action:{role}")

        if element.get("disabled"):
            score -= 4.0
            reasons.append("disabled_penalty")

        bbox = element.get("bbox") or {}
        try:
            area = float(bbox.get("width", 0)) * float(bbox.get("height", 0))
        except Exception:
            area = 0
        if area > 0:
            score += min(1.0, area / 10_000.0)
            reasons.append("visible_bbox")

        return score, reasons

    def _action_compatible(
        self,
        element: Dict[str, Any],
        *,
        action_type: str,
    ) -> bool:
        """Reject candidates that cannot support typed task actions."""
        tag = str(element.get("tag") or "").strip().lower()
        role = str(element.get("role") or "").strip().lower()
        input_type = str(element.get("type") or "").strip().lower()
        action = str(action_type or "").strip().lower()

        if not action or action == "click":
            return True
        if action in {"fill", "type"}:
            if tag == "input":
                return input_type not in {"button", "checkbox", "hidden", "radio", "reset", "submit"}
            return tag == "textarea" or role in {"textbox", "combobox", "searchbox"}
        if action == "select":
            return tag == "select" or role in {"combobox", "listbox", "option"}
        if action == "submit":
            return (
                tag == "button"
                or role == "button"
                or (tag == "input" and input_type in {"button", "submit"})
            )
        return True

    def _confidence(
        self,
        element: Dict[str, Any],
        *,
        terms: Sequence[str],
        reasons: Sequence[str],
    ) -> str:
        """Summarize whether a semantic match has enough target-specific signal."""
        non_generic = {
            term for term in terms
            if term and term not in self.GENERIC_TERMS
        }
        if not non_generic:
            return "weak"

        reason_text = "\n".join(reasons)
        if any(
            f"{field}:{term}" in reason_text
            for field in ("aria_label", "placeholder", "name", "id")
            for term in non_generic
        ):
            return "strong"

        searchable = " ".join(
            str(element.get(key) or "").strip().lower()
            for key in ("text", "title", "href")
        )
        if any(term in searchable for term in non_generic):
            return "medium"

        return "weak"

    def _expand_terms(self, text: str) -> List[str]:
        raw = str(text or "").lower()
        terms = [token for token in _TOKEN_RE.findall(raw) if len(token) > 1]
        for token in list(terms):
            terms.extend(self.SYNONYMS.get(token, ()))
        # Keep order but remove duplicates.
        seen: set[str] = set()
        deduped: List[str] = []
        for term in terms:
            normalized = str(term).strip().lower()
            if normalized and normalized not in seen:
                seen.add(normalized)
                deduped.append(normalized)
        return deduped

    def _click_point(self, element: Dict[str, Any]) -> tuple[int, int] | None:
        bbox = element.get("bbox") or {}
        try:
            x = int(float(bbox.get("x", 0)) + float(bbox.get("width", 0)) / 2)
            y = int(float(bbox.get("y", 0)) + float(bbox.get("height", 0)) / 2)
        except Exception:
            return None
        if x <= 0 and y <= 0:
            return None
        return (x, y)
