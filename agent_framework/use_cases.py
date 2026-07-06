from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from .ports import IDispatcher, IRecoveryLogic

from .core import (
    DirectedGraphPort,
    ExecutionHistory,
    EventPublisherPort,
    FailureContext,
    IllegalStateTransitionError,
    NavigationEdge,
    PlanningNode,
    PlanningStatus,
    PlanningTreePort,
    ResourceMissingEvent,
    ResourcePoolPort,
    StateNode,
    UnresolvableDependencyError,
)


class ResourceMissingError(Exception):
    def __init__(self, resource_type: str, detail: str = "") -> None:
        self.resource_type = resource_type
        self.detail = detail
        message = f"Missing required resource: {resource_type}"
        if detail:
            message = f"{message}. {detail}"
        super().__init__(message)


class ViewportPort(ABC):
    @abstractmethod
    def filter_dom_by_goal(
        self,
        raw_dom: Dict[str, Any] | List[Dict[str, Any]],
        current_node: PlanningNode,
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError


@dataclass
class FailureSignal:
    failed_goal: str
    reason: str
    missing_resource_type: str = ""


class TaskOrchestrator:
    def __init__(self, planning_tree: PlanningTreePort, resource_pool: ResourcePoolPort) -> None:
        self.planning_tree = planning_tree
        self.resource_pool = resource_pool
        self._observers: List[Any] = []

    def register_observer(self, observer: Any) -> None:
        if observer not in self._observers:
            self._observers.append(observer)

    def unregister_observer(self, observer: Any) -> None:
        self._observers = [candidate for candidate in self._observers if candidate is not observer]

    def notify_node_status_changed(self, node: PlanningNode) -> None:
        self._notify(
            signal_type="node_status_changed",
            payload={"node": node, "resource_pool": self.resource_pool},
        )

    def notify_causal_repair_attempt(self, succeeded: bool) -> None:
        self._notify(signal_type="causal_repair_attempted", payload={})
        if succeeded:
            self._notify(signal_type="causal_repair_succeeded", payload={})

    def plan(self, high_level_goal_id: str) -> List[PlanningNode]:
        root = self._get_node(high_level_goal_id)
        self._ensure_dependencies(root, visited=set())
        plan = self._collect_execution_path(root, visited=set())
        self._notify(
            signal_type="plan_generated",
            payload={
                "goal_id": high_level_goal_id,
                "plan": plan,
                "resource_pool": self.resource_pool,
            },
        )
        return plan

    def _notify(self, signal_type: str, payload: Dict[str, Any]) -> None:
        for observer in list(self._observers):
            callback = getattr(observer, "on_signal", None)
            if callable(callback):
                callback("orchestrator", signal_type, payload)

    def _ensure_dependencies(self, node: PlanningNode, visited: Set[str]) -> None:
        if node.goal in visited:
            return
        visited.add(node.goal)

        for resource_type in node.pre_conditions:
            if self.resource_pool.has(resource_type):
                continue

            provider = self._find_provider_for_resource(resource_type, exclude_goal=node.goal)
            if provider is None:
                continue

            if not any(child.goal == provider.goal for child in node.child_nodes):
                self.planning_tree.add_dependency(node.goal, provider)
            self._ensure_dependencies(provider, visited)

    def _collect_execution_path(
        self, node: PlanningNode, visited: Set[str]
    ) -> List[PlanningNode]:
        if node.goal in visited:
            return []
        visited.add(node.goal)

        path: List[PlanningNode] = []
        for child in node.child_nodes:
            path.extend(self._collect_execution_path(child, visited))
        path.append(node)
        return path

    def _find_provider_for_resource(
        self, resource_type: str, exclude_goal: str = ""
    ) -> PlanningNode | None:
        for candidate in self.planning_tree.iter_nodes():
            if candidate.goal == exclude_goal:
                continue
            if resource_type in candidate.post_conditions:
                return candidate
        return None

    def _get_node(self, goal_id: str) -> PlanningNode:
        return self.planning_tree.get_node(goal_id)


class PathFinder:
    def __init__(self, directed_graph: DirectedGraphPort) -> None:
        self.directed_graph = directed_graph

    def shortest_path(
        self, current_state: StateNode, target_function: str
    ) -> List[NavigationEdge]:
        return self.directed_graph.shortest_path(current_state.ui_hash, target_function)


class CausalReviser:
    def __init__(
        self,
        planning_tree: PlanningTreePort,
        event_publisher: EventPublisherPort,
        task_orchestrator: TaskOrchestrator | None = None,
    ) -> None:
        self.planning_tree = planning_tree
        self.event_publisher = event_publisher
        self.task_orchestrator = task_orchestrator

    def revise(self, signal: FailureSignal) -> bool:
        node = self._get_node(signal.failed_goal)
        validator = getattr(self.planning_tree, "transition_validator", None)
        if validator is not None:
            try:
                if node.status == PlanningStatus.PENDING:
                    node.transition_to(PlanningStatus.ACTIVE, validator=validator)
                if node.status != PlanningStatus.FAILED:
                    node.transition_to(PlanningStatus.FAILED, validator=validator)
            except IllegalStateTransitionError:
                return False
        else:
            if node.status == PlanningStatus.PENDING:
                node.status = PlanningStatus.ACTIVE
            node.status = PlanningStatus.FAILED

        target_resource = signal.missing_resource_type or self._infer_resource_from_reason(
            signal.reason, node
        )
        if not target_resource:
            return False

        event = ResourceMissingEvent(
            failed_goal=node.goal,
            missing_resource_type=target_resource,
            reason=signal.reason,
        )
        self.event_publisher.publish_resource_missing(event)

        if self.task_orchestrator is not None:
            self.task_orchestrator.plan(node.goal)

        return True

    def _infer_resource_from_reason(self, reason: str, node: PlanningNode) -> str:
        lower_reason = reason.lower()
        for resource_type in node.pre_conditions:
            if resource_type.lower() in lower_reason:
                return resource_type
        if "consum" in lower_reason and node.pre_conditions:
            return node.pre_conditions[0]
        return ""

    def _get_node(self, goal_id: str) -> PlanningNode:
        return self.planning_tree.get_node(goal_id)


class RestartPlanUseCase:
    def __init__(
        self,
        planning_tree: PlanningTreePort,
        resource_pool: ResourcePoolPort,
        directed_graph: DirectedGraphPort,
        execution_history: ExecutionHistory,
        restart_threshold: int = 3,
    ) -> None:
        self.planning_tree = planning_tree
        self.resource_pool = resource_pool
        self.directed_graph = directed_graph
        self.execution_history = execution_history
        self.restart_threshold = restart_threshold

    def should_restart(self, failure_count: int, failure_reason: str) -> bool:
        if failure_count >= self.restart_threshold:
            return True
        lower_reason = failure_reason.lower()
        crash_markers = ["environment crash", "browser crashed", "session died", "connection reset"]
        return any(marker in lower_reason for marker in crash_markers)

    def restart(
        self,
        failed_goal: str,
        failure_reason: str,
        keep_resources: List[str] | None = None,
    ) -> None:
        self.execution_history.add_failure_context(
            FailureContext(
                failed_goal=failed_goal,
                reason=failure_reason,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
        )

        self.planning_tree.restart_plan()

        for node in self.planning_tree.iter_nodes():
            if node.status in {PlanningStatus.ACTIVE, PlanningStatus.FAILED}:
                node.restart()

        self.resource_pool.restart(keep_resource_types=keep_resources)

        self.directed_graph.clear_temporary_state()
        self.directed_graph.reset_failure_weights()


class ResourceDrivenDispatcher(IDispatcher):
    def select_next_node(
        self,
        task_graph: PlanningTreePort,
        resource_pool: ResourcePoolPort,
    ) -> Optional[PlanningNode]:
        for node in task_graph.iter_nodes():
            if node.status != PlanningStatus.PENDING:
                continue

            required_resources = self._required_resources(node)
            missing_resources = [
                resource_type
                for resource_type in required_resources
                if not resource_pool.has(resource_type)
            ]

            if not missing_resources:
                self._activate_node(task_graph, node)
                return node

            self._try_generate_prerequisite_nodes(task_graph, node, missing_resources)

        return None

    def get_next_executable_node(
        self,
        task_graph: PlanningTreePort,
        resource_pool: ResourcePoolPort,
    ) -> PlanningNode | None:
        return self.select_next_node(task_graph=task_graph, resource_pool=resource_pool)

    def _required_resources(self, node: PlanningNode) -> List[str]:
        return list(getattr(node, "required_resources", node.pre_conditions))

    def _activate_node(self, task_graph: PlanningTreePort, node: PlanningNode) -> None:
        if hasattr(task_graph, "update_node_status"):
            task_graph.update_node_status(node.goal, PlanningStatus.ACTIVE)
            return
        validator = getattr(task_graph, "transition_validator", None)
        if validator is not None:
            node.transition_to(PlanningStatus.ACTIVE, validator=validator)
            return
        node.status = PlanningStatus.ACTIVE

    def _try_generate_prerequisite_nodes(
        self,
        task_graph: PlanningTreePort,
        node: PlanningNode,
        missing_resources: List[str],
    ) -> None:
        existing_child_goals = {child.goal for child in node.child_nodes}
        for missing_resource in missing_resources:
            producer = self._find_producer_template(task_graph, missing_resource, node.goal)
            if producer is None:
                continue
            if producer.goal in existing_child_goals:
                continue
            task_graph.add_dependency(node.goal, producer)
            existing_child_goals.add(producer.goal)

    def _find_producer_template(
        self,
        task_graph: PlanningTreePort,
        resource_type: str,
        exclude_goal: str,
    ) -> PlanningNode | None:
        for candidate in task_graph.iter_nodes():
            if candidate.goal == exclude_goal:
                continue
            if resource_type in candidate.post_conditions:
                return candidate
        return None


class CausalRecoveryLogic(IRecoveryLogic):
    def __init__(
        self,
        task_graph: PlanningTreePort | None = None,
        resource_pool: ResourcePoolPort | None = None,
    ) -> None:
        self._task_graph = task_graph
        self._resource_pool = resource_pool

    def handle_failure(
        self,
        failed_node: PlanningNode,
        error_context: Dict,
    ) -> PlanningTreePort:
        task_graph = self._resolve_task_graph(error_context)
        resource_pool = self._resolve_resource_pool(error_context)

        if failed_node.status != PlanningStatus.FAILED:
            return task_graph

        missing_resources = self._collect_missing_resources(
            failed_node=failed_node,
            resource_pool=resource_pool,
            error_context=error_context,
        )
        if not missing_resources:
            self._reset_to_pending(task_graph, failed_node)
            return task_graph

        inserted = False
        existing_child_goals = {child.goal for child in failed_node.child_nodes}
        for missing_resource in missing_resources:
            producer = self._find_producer_template(task_graph, missing_resource, failed_node.goal)
            if producer is None:
                producer = self._discover_producer_template(
                    error_context=error_context,
                    resource_type=missing_resource,
                    exclude_goal=failed_node.goal,
                )
            if producer is None or producer.goal in existing_child_goals:
                if producer is None:
                    raise UnresolvableDependencyError(
                        resource_type=missing_resource,
                        goal=failed_node.goal,
                    )
                continue
            task_graph.add_dependency(failed_node.goal, producer)
            existing_child_goals.add(producer.goal)
            inserted = True

        if inserted:
            self._reset_to_pending(task_graph, failed_node)

        return task_graph

    def recover(
        self,
        task_graph: PlanningTreePort,
        resource_pool: ResourcePoolPort,
        failed_goal: str,
    ) -> bool:
        failed_node = task_graph.get_node(failed_goal)
        before_children = {child.goal for child in failed_node.child_nodes}
        try:
            self.handle_failure(
                failed_node=failed_node,
                error_context={
                    "task_graph": task_graph,
                    "resource_pool": resource_pool,
                },
            )
        except UnresolvableDependencyError:
            return False
        after_children = {child.goal for child in failed_node.child_nodes}
        inserted = len(after_children - before_children) > 0
        if inserted:
            return True
        if failed_node.status == PlanningStatus.PENDING:
            return True
        return False

    def _resolve_task_graph(self, error_context: Dict) -> PlanningTreePort:
        task_graph = error_context.get("task_graph") or self._task_graph
        if task_graph is None:
            raise ValueError("CausalRecoveryLogic requires task_graph in constructor or error_context")
        return task_graph

    def _resolve_resource_pool(self, error_context: Dict) -> ResourcePoolPort:
        resource_pool = error_context.get("resource_pool") or self._resource_pool
        if resource_pool is None:
            raise ValueError("CausalRecoveryLogic requires resource_pool in constructor or error_context")
        return resource_pool

    def _collect_missing_resources(
        self,
        failed_node: PlanningNode,
        resource_pool: ResourcePoolPort,
        error_context: Dict,
    ) -> List[str]:
        explicit = error_context.get("missing_resources")
        if isinstance(explicit, list):
            return [str(resource) for resource in explicit if str(resource)]

        indicated_resource = error_context.get("missing_resource") or error_context.get(
            "missing_resource_type"
        )
        if indicated_resource:
            return [str(indicated_resource)]

        return [
            resource_type
            for resource_type in self._required_resources(failed_node)
            if not resource_pool.has(resource_type)
        ]

    def _required_resources(self, node: PlanningNode) -> List[str]:
        return list(getattr(node, "required_resources", node.pre_conditions))

    def _find_producer_template(
        self,
        task_graph: PlanningTreePort,
        resource_type: str,
        exclude_goal: str,
    ) -> PlanningNode | None:
        for candidate in task_graph.iter_nodes():
            if candidate.goal == exclude_goal:
                continue
            if resource_type in candidate.post_conditions:
                return candidate
        return None

    def _discover_producer_template(
        self,
        error_context: Dict,
        resource_type: str,
        exclude_goal: str,
    ) -> PlanningNode | None:
        discovery = error_context.get("discovery")
        if discovery is None:
            return None

        discover_fn = getattr(discovery, "discover_provider", None)
        if callable(discover_fn):
            candidate = discover_fn(resource_type)
            if isinstance(candidate, PlanningNode) and candidate.goal != exclude_goal:
                return candidate

        discover_many_fn = getattr(discovery, "discover_providers", None)
        if callable(discover_many_fn):
            candidates = discover_many_fn(resource_type) or []
            for candidate in candidates:
                if isinstance(candidate, PlanningNode) and candidate.goal != exclude_goal:
                    return candidate

        return None

    def _reset_to_pending(self, task_graph: PlanningTreePort, node: PlanningNode) -> None:
        if hasattr(task_graph, "update_node_status"):
            task_graph.update_node_status(
                node.goal,
                PlanningStatus.PENDING,
                compensation_reset=True,
            )
            return
        validator = getattr(task_graph, "transition_validator", None)
        if validator is not None:
            node.transition_to(
                PlanningStatus.PENDING,
                validator=validator,
                compensation_reset=True,
            )
            return
        node.status = PlanningStatus.PENDING
