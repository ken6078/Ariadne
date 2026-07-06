"""Graph + Plan context summarizer.

Compresses Webgraph and Plantree into a small working-memory payload for
Decider/Supervisor prompts.  This module is intentionally side-effect-free.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Sequence
from urllib.parse import urlparse


_NUMERIC_SEGMENT_RE = re.compile(r"^\d+$")
_HEXISH_SEGMENT_RE = re.compile(r"^[a-f0-9]{8,}$", re.IGNORECASE)


@dataclass(frozen=True)
class GraphPlanContext:
    schema_version: int = 1
    step: int = 0
    current_url: str = ""
    current_family: str = ""
    unique_url_count: int = 0
    raw_state_count: int = 0
    url_transition_count: int = 0
    loop_risk: str = "low"
    productive_families: List[Dict[str, Any]] = field(default_factory=list)
    dead_end_families: List[Dict[str, Any]] = field(default_factory=list)
    frontier_hints: List[Dict[str, Any]] = field(default_factory=list)
    high_visit_families: List[Dict[str, Any]] = field(default_factory=list)
    pending_plan: List[Dict[str, Any]] = field(default_factory=list)
    recent_plan_goals: List[str] = field(default_factory=list)
    attention_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "step": self.step,
            "current_url": self.current_url,
            "current_family": self.current_family,
            "unique_url_count": self.unique_url_count,
            "raw_state_count": self.raw_state_count,
            "url_transition_count": self.url_transition_count,
            "loop_risk": self.loop_risk,
            "productive_families": self.productive_families,
            "dead_end_families": self.dead_end_families,
            "frontier_hints": self.frontier_hints,
            "high_visit_families": self.high_visit_families,
            "pending_plan": self.pending_plan,
            "recent_plan_goals": self.recent_plan_goals,
            "attention_notes": self.attention_notes,
        }


def summarize_graph_plan_context(
    *,
    webgraph: Dict[str, Any] | None,
    plantree: Sequence[Dict[str, Any]] | None,
    current_url: str = "",
    step: int = 0,
    max_items: int = 5,
    visited_urls: Iterable[str] | None = None,
) -> GraphPlanContext:
    webgraph = webgraph or {}
    pages = [page for page in (webgraph.get("pages") or []) if isinstance(page, dict)]
    current_family = family_key(current_url)
    visited_families = {family_key(url) for url in (visited_urls or []) if str(url or "").strip()}
    productive = _top_pages(pages, predicate=_has_success, max_items=max_items)
    dead_ends = _top_pages(pages, predicate=_has_dead_end, max_items=max_items)
    high_visit = _top_pages(
        pages,
        predicate=lambda page: int(page.get("state_count") or 0) >= 3,
        max_items=max_items,
    )
    frontier = _frontier_pages(
        pages,
        current_family=current_family,
        visited_families=visited_families,
        max_items=max_items,
    )
    pending_plan = _pending_plan_nodes(plantree or [], max_items=max_items)
    recent_goals = _recent_plan_goals(plantree or [], max_items=max_items)
    loop_risk = _loop_risk(current_family=current_family, high_visit=high_visit, dead_ends=dead_ends)
    notes = _attention_notes(
        current_family=current_family,
        loop_risk=loop_risk,
        productive=productive,
        dead_ends=dead_ends,
        frontier=frontier,
        pending_plan=pending_plan,
    )
    return GraphPlanContext(
        step=step,
        current_url=current_url,
        current_family=current_family,
        unique_url_count=int(webgraph.get("unique_url_count") or len(pages)),
        raw_state_count=int(webgraph.get("raw_state_count") or 0),
        url_transition_count=int(webgraph.get("url_transition_count") or 0),
        loop_risk=loop_risk,
        productive_families=productive,
        dead_end_families=dead_ends,
        frontier_hints=frontier,
        high_visit_families=high_visit,
        pending_plan=pending_plan,
        recent_plan_goals=recent_goals,
        attention_notes=notes,
    )


def family_key(url: str) -> str:
    parsed = urlparse(str(url or ""))
    route_path = parsed.path or "/"
    fragment = parsed.fragment or ""
    if fragment.startswith("!"):
        fragment = fragment[1:]
    if fragment.startswith("/"):
        route_path = fragment.split("?", 1)[0] or "/"
    parts: List[str] = []
    for segment in route_path.split("/"):
        if not segment:
            continue
        lowered = segment.lower()
        if _NUMERIC_SEGMENT_RE.match(lowered):
            parts.append(":id")
        elif _HEXISH_SEGMENT_RE.match(lowered):
            parts.append(":token")
        else:
            parts.append(lowered)
    return "/" + "/".join(parts) if parts else "/"


def _page_summary(page: Dict[str, Any]) -> Dict[str, Any]:
    states = [state for state in (page.get("states") or []) if isinstance(state, dict)]
    return {
        "url": str(page.get("url") or ""),
        "family": family_key(str(page.get("url") or "")),
        "state_count": int(page.get("state_count") or len(states) or 0),
        "success_count": sum(1 for state in states if state.get("success_captured")),
        "dead_end_count": sum(1 for state in states if state.get("dead_end")),
        "max_element_count": max((int(state.get("element_count") or 0) for state in states), default=0),
    }


def _top_pages(
    pages: Iterable[Dict[str, Any]],
    *,
    predicate: Any,
    max_items: int,
) -> List[Dict[str, Any]]:
    summaries = [_page_summary(page) for page in pages if predicate(page)]
    summaries.sort(
        key=lambda item: (
            -int(item.get("success_count") or 0),
            -int(item.get("dead_end_count") or 0),
            -int(item.get("state_count") or 0),
            str(item.get("family") or ""),
        )
    )
    return summaries[: max(1, max_items)]


def _frontier_pages(
    pages: Iterable[Dict[str, Any]],
    *,
    current_family: str,
    visited_families: set[str] | None = None,
    max_items: int,
) -> List[Dict[str, Any]]:
    visited_families = visited_families or set()
    summaries = []
    for page in pages:
        summary = _page_summary(page)
        if summary["family"] == current_family:
            continue
        if summary["family"] in visited_families:
            continue
        if summary["dead_end_count"] > 0:
            continue
        if summary["state_count"] <= 2 or summary["max_element_count"] >= 20:
            summaries.append(summary)
    summaries.sort(key=lambda item: (int(item["state_count"]), -int(item["max_element_count"]), item["family"]))
    return summaries[: max(1, max_items)]


def _has_success(page: Dict[str, Any]) -> bool:
    return any(isinstance(state, dict) and state.get("success_captured") for state in page.get("states") or [])


def _has_dead_end(page: Dict[str, Any]) -> bool:
    return any(isinstance(state, dict) and state.get("dead_end") for state in page.get("states") or [])


def _pending_plan_nodes(plantree: Sequence[Dict[str, Any]], *, max_items: int) -> List[Dict[str, Any]]:
    if not plantree:
        return []
    latest = plantree[-1] if isinstance(plantree[-1], dict) else {}
    nodes = [node for node in (latest.get("nodes") or []) if isinstance(node, dict)]
    pending: List[Dict[str, Any]] = []
    for node in nodes:
        status = str(node.get("status") or "").upper()
        if status and status != "PENDING":
            continue
        pending.append({
            "goal": str(node.get("goal") or "")[:120],
            "motivation": str(node.get("motivation") or "")[:240],
            "pre_conditions": list(node.get("pre_conditions") or [])[:6],
            "post_conditions": list(node.get("post_conditions") or [])[:6],
        })
    return pending[: max(1, max_items)]


def _recent_plan_goals(plantree: Sequence[Dict[str, Any]], *, max_items: int) -> List[str]:
    goals: List[str] = []
    for snapshot in list(plantree)[-max_items:]:
        if not isinstance(snapshot, dict):
            continue
        for node in snapshot.get("nodes") or []:
            if isinstance(node, dict) and node.get("goal"):
                goals.append(str(node.get("goal"))[:120])
    seen: set[str] = set()
    deduped: List[str] = []
    for goal in goals:
        if goal not in seen:
            seen.add(goal)
            deduped.append(goal)
    return deduped[-max_items:]


def _loop_risk(
    *,
    current_family: str,
    high_visit: Sequence[Dict[str, Any]],
    dead_ends: Sequence[Dict[str, Any]],
) -> str:
    current_high = next((item for item in high_visit if item.get("family") == current_family), None)
    current_dead = next((item for item in dead_ends if item.get("family") == current_family), None)
    if current_dead:
        return "high"
    if current_high and int(current_high.get("state_count") or 0) >= 5:
        return "high"
    if current_high:
        return "medium"
    return "low"


def _attention_notes(
    *,
    current_family: str,
    loop_risk: str,
    productive: Sequence[Dict[str, Any]],
    dead_ends: Sequence[Dict[str, Any]],
    frontier: Sequence[Dict[str, Any]],
    pending_plan: Sequence[Dict[str, Any]],
) -> List[str]:
    notes: List[str] = []
    if loop_risk != "low":
        notes.append(f"Loop risk is {loop_risk} for {current_family}; prefer a meaningful transition over repeated local clicks.")
    if any(item.get("family") == current_family for item in dead_ends):
        notes.append(f"Current family {current_family} has dead-end evidence; avoid repeating the same action pattern.")
    if pending_plan:
        notes.append(f"Continue or validate pending plan goal: {pending_plan[0].get('goal')}.")
    if productive:
        notes.append(f"Known productive family nearby: {productive[0].get('family')}.")
    if frontier:
        notes.append(f"Unexplored frontier candidate: {frontier[0].get('family')}.")
    return notes[:5]
