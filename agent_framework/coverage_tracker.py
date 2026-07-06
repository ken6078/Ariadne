from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Protocol, Tuple

from .core import PlanningNode, PlanningStatus, Resource, ResourcePoolPort, StateNode


class CoverageObserver(Protocol):
    def on_signal(self, source: str, signal_type: str, payload: Dict[str, Any]) -> None:
        raise NotImplementedError


@dataclass
class CoverageSnapshot:
    execution_seconds: float
    token_estimate: int
    new_pages_discovered: int
    edge_coverage_by_page: Dict[str, float] = field(default_factory=dict)
    average_edge_coverage: float = 0.0
    goal_success_ratio: float = 0.0
    successful_goals: int = 0
    tracked_goals: int = 0
    unlocked_resource_labels: List[str] = field(default_factory=list)
    resource_output_rate: int = 0
    causal_repair_attempts: int = 0
    causal_repair_successes: int = 0
    causal_repair_success_rate: float = 0.0


class CoverageTracker:
    """Observer-style tracker for structural and functional coverage metrics."""

    _INTERACTIVE_TOTAL_KEYS = {
        "VIEWPORT_INTERACTIVE_TOTAL",
        "INTERACTIVE_TOTAL",
        "TOTAL_INTERACTIVE",
        "INTERACTABLE_TOTAL",
    }
    _INTERACTIVE_LIST_KEYS = {
        "VIEWPORT_INTERACTIVE_ELEMENTS",
        "INTERACTIVE_ELEMENTS",
        "INTERACTABLE_ELEMENTS",
    }
    _CLICKED_SINGLE_KEYS = {"CLICKED_COMPONENT", "CLICKED_ELEMENT", "CLICKED_LOCATOR"}
    _CLICKED_LIST_KEYS = {"CLICKED_COMPONENTS", "CLICKED_ELEMENTS", "CLICKED_LOCATORS"}

    def __init__(self) -> None:
        self._started_at = time.perf_counter()
        self._visited_pages: set[Tuple[str, str]] = set()
        self._page_interactable_total: Dict[Tuple[str, str], int] = {}
        self._page_clicked_components: Dict[Tuple[str, str], set[str]] = {}

        self._goal_status_by_goal: Dict[str, PlanningStatus] = {}
        self._unlocked_resource_labels: set[str] = set()

        self._causal_repair_attempts = 0
        self._causal_repair_successes = 0
        self._token_estimate = 0

    def track_state_visit(self, state_node: StateNode) -> None:
        page_key = (state_node.ui_hash, state_node.url)
        self._visited_pages.add(page_key)

        inferred_total, clicked = self._extract_interaction_signals(state_node.captured_resources)
        if inferred_total is not None:
            prev_total = self._page_interactable_total.get(page_key, 0)
            self._page_interactable_total[page_key] = max(prev_total, inferred_total)

        if clicked:
            clicked_set = self._page_clicked_components.setdefault(page_key, set())
            clicked_set.update(clicked)

    def track_goal_completion(self, planning_node: PlanningNode) -> None:
        previous = self._goal_status_by_goal.get(planning_node.goal)
        current = planning_node.status
        self._goal_status_by_goal[planning_node.goal] = current

        if previous == PlanningStatus.FAILED and current == PlanningStatus.SUCCESS:
            self._causal_repair_successes += 1

    def track_resource_unlock(self, resource_pool: ResourcePoolPort) -> None:
        for resource in resource_pool.all():
            if resource.is_available():
                self._unlocked_resource_labels.add(resource.type)

    def generate_summary(self) -> Dict[str, Any]:
        execution_seconds = max(0.0, time.perf_counter() - self._started_at)

        edge_by_page: Dict[str, float] = {}
        page_coverages: List[float] = []
        for key in self._visited_pages:
            total = self._page_interactable_total.get(key, 0)
            clicked_count = len(self._page_clicked_components.get(key, set()))
            if total <= 0:
                coverage = 0.0
            else:
                coverage = min(100.0, (clicked_count / total) * 100.0)
            edge_by_page[f"{key[0]}|{key[1]}"] = round(coverage, 2)
            page_coverages.append(coverage)

        successful_goals = sum(
            1 for status in self._goal_status_by_goal.values() if status == PlanningStatus.SUCCESS
        )
        tracked_goals = len(self._goal_status_by_goal)
        goal_success_ratio = (successful_goals / tracked_goals) if tracked_goals else 0.0

        causal_rate = (
            self._causal_repair_successes / self._causal_repair_attempts
            if self._causal_repair_attempts
            else 0.0
        )

        snapshot = CoverageSnapshot(
            execution_seconds=round(execution_seconds, 3),
            token_estimate=self._token_estimate,
            new_pages_discovered=len(self._visited_pages),
            edge_coverage_by_page=edge_by_page,
            average_edge_coverage=round(sum(page_coverages) / len(page_coverages), 2)
            if page_coverages
            else 0.0,
            goal_success_ratio=round(goal_success_ratio, 4),
            successful_goals=successful_goals,
            tracked_goals=tracked_goals,
            unlocked_resource_labels=sorted(self._unlocked_resource_labels),
            resource_output_rate=len(self._unlocked_resource_labels),
            causal_repair_attempts=self._causal_repair_attempts,
            causal_repair_successes=self._causal_repair_successes,
            causal_repair_success_rate=round(causal_rate, 4),
        )
        return snapshot.__dict__

    def on_signal(self, source: str, signal_type: str, payload: Dict[str, Any]) -> None:
        if source == "orchestrator":
            self._handle_orchestrator_signal(signal_type=signal_type, payload=payload)
            return
        if source == "auditor":
            self._handle_auditor_signal(signal_type=signal_type, payload=payload)

    def _handle_orchestrator_signal(self, signal_type: str, payload: Dict[str, Any]) -> None:
        if signal_type == "plan_generated":
            nodes = payload.get("plan") or []
            for node in nodes:
                if isinstance(node, PlanningNode):
                    self._goal_status_by_goal.setdefault(node.goal, node.status)
                    self._token_estimate += max(1, len(node.goal) // 2)
            pool = payload.get("resource_pool")
            if pool is not None:
                self.track_resource_unlock(pool)
            return

        if signal_type == "node_status_changed":
            node = payload.get("node")
            if isinstance(node, PlanningNode):
                self.track_goal_completion(node)
            pool = payload.get("resource_pool")
            if pool is not None:
                self.track_resource_unlock(pool)
            return

        if signal_type == "causal_repair_attempted":
            self._causal_repair_attempts += 1
            return

        if signal_type == "causal_repair_succeeded":
            self._causal_repair_successes += 1

    def _handle_auditor_signal(self, signal_type: str, payload: Dict[str, Any]) -> None:
        if signal_type != "audit_completed":
            return

        browser_state = payload.get("browser_state") or {}
        intent = payload.get("intent")

        state_node = self._state_node_from_browser_state(browser_state, intent)
        self.track_state_visit(state_node)

        text = str(browser_state.get("page_text") or browser_state.get("text") or browser_state.get("html") or "")
        self._token_estimate += max(1, len(text) // 4)

    def _state_node_from_browser_state(self, browser_state: Dict[str, Any], intent: Any) -> StateNode:
        url = str(browser_state.get("url") or "")
        ui_hash = str(browser_state.get("ui_hash") or "")
        if not ui_hash:
            basis = "|".join(
                [
                    url,
                    str(browser_state.get("title") or ""),
                    str(browser_state.get("html") or browser_state.get("page_text") or ""),
                ]
            )
            ui_hash = hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]

        resources: List[Resource] = []

        explicit_total = browser_state.get("viewport_total_interactive")
        interactive_elements = browser_state.get("viewport_interactive_elements")
        if explicit_total is None and isinstance(interactive_elements, list):
            explicit_total = len(interactive_elements)
        if explicit_total is not None:
            resources.append(
                Resource(
                    type="VIEWPORT_INTERACTIVE_TOTAL",
                    value={"count": int(explicit_total)},
                )
            )

        clicked = (
            browser_state.get("clicked_component")
            or browser_state.get("clicked_element")
            or browser_state.get("clicked_locator")
            or getattr(intent, "target_locator", "")
        )
        if clicked:
            resources.append(Resource(type="CLICKED_COMPONENT", value={"id": str(clicked)}))

        return StateNode(ui_hash=ui_hash, url=url, captured_resources=resources)

    def _extract_interaction_signals(
        self,
        resources: Iterable[Resource],
    ) -> Tuple[Optional[int], List[str]]:
        total: Optional[int] = None
        clicked: List[str] = []

        for resource in resources:
            key = str(resource.type or "").upper()
            value = resource.value or {}

            if key in self._INTERACTIVE_TOTAL_KEYS:
                count_val = value.get("count")
                if isinstance(count_val, int):
                    total = count_val
                    continue

            if key in self._INTERACTIVE_LIST_KEYS:
                elems = value.get("elements")
                if isinstance(elems, list):
                    total = len(elems)
                    continue

            if key in self._CLICKED_SINGLE_KEYS:
                comp_id = value.get("id") or value.get("locator") or value.get("element")
                if comp_id:
                    clicked.append(str(comp_id))
                    continue

            if key in self._CLICKED_LIST_KEYS:
                comp_ids = value.get("ids") or value.get("elements") or value.get("locators")
                if isinstance(comp_ids, list):
                    clicked.extend(str(comp_id) for comp_id in comp_ids if comp_id)

        return total, clicked
