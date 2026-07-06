from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class ActionIntent:
    """Intent for an agent action — pure value object."""
    action_type: str
    target_locator: str
    parameters: Dict[str, Any] = field(default_factory=dict)


class ResourceStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    CONSUMED = "CONSUMED"


@dataclass
class Resource:
    type: str
    value: Dict[str, Any]
    status: ResourceStatus = ResourceStatus.AVAILABLE

    def consume(self) -> None:
        self.status = ResourceStatus.CONSUMED

    def is_available(self) -> bool:
        return self.status == ResourceStatus.AVAILABLE


class PlanningStatus(str, Enum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class IllegalStateTransitionError(Exception):
    pass


class UnresolvableDependencyError(Exception):
    def __init__(self, resource_type: str, goal: str = "") -> None:
        message = f"No provider found for resource: {resource_type}"
        if goal:
            message = f"{message} (required by goal: {goal})"
        super().__init__(message)


class TransitionValidator:
    _ALLOWED_TRANSITIONS = {
        PlanningStatus.PENDING: {PlanningStatus.ACTIVE},
        PlanningStatus.ACTIVE: {PlanningStatus.SUCCESS, PlanningStatus.FAILED},
        PlanningStatus.FAILED: {PlanningStatus.PENDING},
        PlanningStatus.SUCCESS: set(),
    }

    def validate(
        self,
        current_status: PlanningStatus,
        next_status: PlanningStatus,
        compensation_reset: bool = False,
        plan_restart: bool = False,
    ) -> None:
        if current_status == next_status:
            return

        if plan_restart and next_status == PlanningStatus.PENDING:
            return

        if current_status == PlanningStatus.SUCCESS:
            raise IllegalStateTransitionError(
                f"Illegal transition: {current_status} -> {next_status}. SUCCESS is immutable until plan restart."
            )

        if (
            current_status == PlanningStatus.FAILED
            and next_status == PlanningStatus.PENDING
            and not compensation_reset
        ):
            raise IllegalStateTransitionError(
                "Illegal transition: FAILED -> PENDING requires compensation reset flag."
            )

        allowed = self._ALLOWED_TRANSITIONS.get(current_status, set())
        if next_status not in allowed:
            raise IllegalStateTransitionError(
                f"Illegal transition: {current_status} -> {next_status}"
            )


@dataclass
class PlanningNode:
    goal: str
    pre_conditions: List[str] = field(default_factory=list)
    post_conditions: List[str] = field(default_factory=list)
    motivation: str = ""
    status: PlanningStatus = PlanningStatus.PENDING
    child_nodes: List["PlanningNode"] = field(default_factory=list)
    required_child_goals: List[str] = field(default_factory=list)
    alternative_child_goals: Dict[str, List[str]] = field(default_factory=dict)

    @property
    def required_resources(self) -> List[str]:
        return list(self.pre_conditions)

    def transition_to(
        self,
        next_status: PlanningStatus,
        validator: TransitionValidator,
        compensation_reset: bool = False,
        plan_restart: bool = False,
    ) -> None:
        validator.validate(
            current_status=self.status,
            next_status=next_status,
            compensation_reset=compensation_reset,
            plan_restart=plan_restart,
        )
        self.status = next_status

    def restart(self) -> None:
        self.status = PlanningStatus.PENDING

    def evaluate_cascade(
        self,
        node_lookup: Dict[str, "PlanningNode"],
        validator: TransitionValidator,
    ) -> None:
        required_goals = self.required_child_goals or [child.goal for child in self.child_nodes]
        if not required_goals:
            return

        if self.status not in {PlanningStatus.PENDING, PlanningStatus.ACTIVE, PlanningStatus.FAILED}:
            return

        for required_goal in required_goals:
            required_node = node_lookup.get(required_goal)
            if required_node is None:
                continue

            if required_node.status == PlanningStatus.FAILED:
                alternatives = self.alternative_child_goals.get(required_goal, [])
                has_viable_alternative = any(
                    node_lookup.get(alt_goal)
                    and node_lookup[alt_goal].status in {
                        PlanningStatus.PENDING,
                        PlanningStatus.ACTIVE,
                        PlanningStatus.SUCCESS,
                    }
                    for alt_goal in alternatives
                )
                if not has_viable_alternative and self.status == PlanningStatus.ACTIVE:
                    self.transition_to(PlanningStatus.FAILED, validator=validator)
                    return

        all_required_success = all(
            self._is_requirement_satisfied(required_goal, node_lookup)
            for required_goal in required_goals
        )
        if all_required_success and self.status == PlanningStatus.ACTIVE:
            self.transition_to(PlanningStatus.SUCCESS, validator=validator)

    def _is_requirement_satisfied(
        self,
        required_goal: str,
        node_lookup: Dict[str, "PlanningNode"],
    ) -> bool:
        required_node = node_lookup.get(required_goal)
        if required_node and required_node.status == PlanningStatus.SUCCESS:
            return True

        alternatives = self.alternative_child_goals.get(required_goal, [])
        return any(
            node_lookup.get(alt_goal)
            and node_lookup[alt_goal].status == PlanningStatus.SUCCESS
            for alt_goal in alternatives
        )


@dataclass
class InteractiveElement:
    """An interactive DOM element discovered on a page."""
    selector: str
    tag: str  # a, button, input, select, textarea
    text: str = ""
    element_type: str = ""  # link, button, input, select, …
    semantic_role: str = "UNKNOWN"  # SUBMIT, ACCOUNT, navigation, …
    interacted: bool = False
    coverage_delta: float = 0.0  # estimated coverage gain
    triggered_api_requests: bool = False  # True if clicking this triggered XHR/Fetch
    api_request_count: int = 0  # number of API calls triggered
    crud_intent: str = "UNKNOWN"  # CREATE, READ, UPDATE, DELETE, UNKNOWN


@dataclass
class StateNode:
    ui_hash: str
    url: str
    captured_resources: List[Resource] = field(default_factory=list)
    elements: List[InteractiveElement] = field(default_factory=list)
    is_virtual: bool = False  # True for API-triggered virtual states (no URL change)
    # ISP Error deduplication: field_role -> set of error message hashes
    error_memory: Dict[str, set] = field(default_factory=dict)
    # ISP density annotations
    isp_combos_tested: int = 0
    isp_errors_caught: int = 0
    # --- Test Saturation Tracking ---
    success_captured: bool = False       # True after a successful form submission + state transition
    individual_isp_complete: bool = False  # True after all single-field ISP negative combos tested
    causal_isp_complete: bool = False      # True after causal adversarial combos tested
    # --- Visual Evidence ---
    screenshot_path: Optional[str] = None  # Path to screenshot captured on state discovery
    # --- Cross-field Causal Constraints ---
    inferred_constraints: List[Dict[str, Any]] = field(default_factory=list)  # from causal stage 2
    # --- Error-Field Mapping (P33) ---
    error_field_mappings: List[Dict[str, Any]] = field(default_factory=list)  # error_text → field mapping
    # --- DEAD_END marking (P33) ---
    dead_end: bool = False

    @property
    def is_completed_stable(self) -> bool:
        """A node is COMPLETED_STABLE when all three test phases are done."""
        return self.success_captured and self.individual_isp_complete and self.causal_isp_complete

    def has_seen_error(self, field_role: str, error_msg: str) -> bool:
        """Check if this exact error was already seen for the given field."""
        import hashlib as _hl
        key = _hl.md5(error_msg.strip().lower().encode()).hexdigest()[:12]
        return key in self.error_memory.get(field_role, set())

    def record_error(self, field_role: str, error_msg: str) -> None:
        """Record an error message for a field so it won't be tested again."""
        import hashlib as _hl
        key = _hl.md5(error_msg.strip().lower().encode()).hexdigest()[:12]
        if field_role not in self.error_memory:
            self.error_memory[field_role] = set()
        self.error_memory[field_role].add(key)


@dataclass
class NavigationEdge:
    action_type: str
    target_locator: str
    interaction_payload: Dict[str, str] = field(default_factory=dict)


class CRUDIntent(str, Enum):
    """CRUD semantic label for interactive elements."""
    CREATE = "CREATE"
    READ = "READ"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    UNKNOWN = "UNKNOWN"


class ActionSemantic(str, Enum):
    PRODUCER = "PRODUCER"
    CONSUMER = "CONSUMER"


@dataclass
class Action:
    goal: str
    action_type: str
    target_locator: str
    semantic: ActionSemantic = ActionSemantic.CONSUMER
    parameters: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ResourceMissingEvent:
    failed_goal: str
    missing_resource_type: str
    reason: str


@dataclass
class FailureContext:
    failed_goal: str
    reason: str
    timestamp: str = ""


class ExecutionHistory:
    def __init__(self) -> None:
        self.failure_contexts: List[FailureContext] = []

    def add_failure_context(self, context: FailureContext) -> None:
        self.failure_contexts.append(context)


class PlanningTreePort(ABC):
    @abstractmethod
    def get_node(self, goal: str) -> PlanningNode:
        raise NotImplementedError

    @abstractmethod
    def iter_nodes(self) -> List[PlanningNode]:
        raise NotImplementedError

    @abstractmethod
    def add_dependency(self, parent_goal: str, child_node: PlanningNode) -> None:
        raise NotImplementedError

    @abstractmethod
    def restart_plan(self) -> None:
        raise NotImplementedError


class ResourcePoolPort(ABC):
    @abstractmethod
    def add(self, resource: Resource) -> None:
        raise NotImplementedError

    @abstractmethod
    def has(self, resource_type: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def all(self) -> List[Resource]:
        raise NotImplementedError

    @abstractmethod
    def restart(self, keep_resource_types: List[str] | None = None) -> None:
        raise NotImplementedError


class DirectedGraphPort(ABC):
    @abstractmethod
    def shortest_path(self, start_ui_hash: str, target_function: str) -> List[NavigationEdge]:
        raise NotImplementedError

    @abstractmethod
    def clear_temporary_state(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def reset_failure_weights(self) -> None:
        raise NotImplementedError


class EventPublisherPort(ABC):
    @abstractmethod
    def publish_resource_missing(self, event: ResourceMissingEvent) -> None:
        raise NotImplementedError


class ResourcePool(ResourcePoolPort):
    def __init__(self) -> None:
        self._resources: List[Resource] = []

    def add(self, resource: Resource) -> None:
        self._resources.append(resource)

    def has(self, resource_type: str) -> bool:
        return any(
            resource.type == resource_type and resource.status == ResourceStatus.AVAILABLE
            for resource in self._resources
        )

    def all(self) -> List[Resource]:
        return list(self._resources)

    def restart(self, keep_resource_types: List[str] | None = None) -> None:
        if not keep_resource_types:
            self._resources = []
            return
        keep = set(keep_resource_types)
        self._resources = [resource for resource in self._resources if resource.type in keep]


class TaskGraph(PlanningTreePort):
    def __init__(self) -> None:
        self.resources: List[Resource] = []
        self.nodes: Dict[str, PlanningNode] = {}
        self.transition_validator = TransitionValidator()

    def add_node(self, node: PlanningNode) -> None:
        self.nodes[node.goal] = node

    def add_resource(self, resource: Resource) -> None:
        self.resources.append(resource)

    def add_dependency(self, parent_goal_id: str, child_node: PlanningNode) -> None:
        if parent_goal_id not in self.nodes:
            raise KeyError(f"Parent node not found: {parent_goal_id}")
        self.add_node(child_node)

        parent = self.nodes[parent_goal_id]
        if not any(node.goal == child_node.goal for node in parent.child_nodes):
            parent.child_nodes.append(child_node)

    def resolve_node(self, goal_id: str) -> bool:
        node = self._get_node(goal_id)
        return all(self._has_available_resource(rt) for rt in node.pre_conditions)

    def _has_available_resource(self, resource_type: str) -> bool:
        return any(
            resource.type == resource_type and resource.is_available()
            for resource in self.resources
        )

    def _get_node(self, goal_id: str) -> PlanningNode:
        if goal_id not in self.nodes:
            raise KeyError(f"Node not found: {goal_id}")
        return self.nodes[goal_id]

    def get_node(self, goal: str) -> PlanningNode:
        return self._get_node(goal)

    def iter_nodes(self) -> List[PlanningNode]:
        return list(self.nodes.values())

    def update_node_status(
        self,
        goal: str,
        next_status: PlanningStatus,
        compensation_reset: bool = False,
        plan_restart: bool = False,
    ) -> None:
        node = self.get_node(goal)
        node.transition_to(
            next_status,
            validator=self.transition_validator,
            compensation_reset=compensation_reset,
            plan_restart=plan_restart,
        )
        self._cascade_to_parents(goal)

    def restart_plan(self) -> None:
        for node in self.nodes.values():
            if node.status in {PlanningStatus.ACTIVE, PlanningStatus.FAILED}:
                node.restart()

    def _cascade_to_parents(self, child_goal: str) -> None:
        for parent in self.nodes.values():
            if any(child.goal == child_goal for child in parent.child_nodes):
                parent.evaluate_cascade(self.nodes, validator=self.transition_validator)


class DirectedGraph(DirectedGraphPort):
    def __init__(self) -> None:
        self.states: Dict[str, StateNode] = {}
        self._adjacency: Dict[str, List[tuple[NavigationEdge, str]]] = {}
        self._function_targets: Dict[str, set[str]] = {}
        self._temporary_states: set[str] = set()
        self._edge_failure_weights: Dict[str, int] = {}

    def add_state(self, state: StateNode) -> None:
        self.states[state.ui_hash] = state
        if state.ui_hash not in self._adjacency:
            self._adjacency[state.ui_hash] = []

    def add_temporary_state(self, state: StateNode) -> None:
        self.add_state(state)
        self._temporary_states.add(state.ui_hash)

    def add_transition(self, from_ui_hash: str, to_ui_hash: str, edge: NavigationEdge) -> None:
        if from_ui_hash not in self._adjacency:
            self._adjacency[from_ui_hash] = []
        self._adjacency[from_ui_hash].append((edge, to_ui_hash))

    def mark_edge_failure(self, edge: NavigationEdge) -> None:
        key = self._edge_key(edge)
        self._edge_failure_weights[key] = self._edge_failure_weights.get(key, 0) + 1

    def register_functionality(self, ui_hash: str, function_name: str) -> None:
        if function_name not in self._function_targets:
            self._function_targets[function_name] = set()
        self._function_targets[function_name].add(ui_hash)

    def shortest_path(self, start_ui_hash: str, target_function: str) -> List[NavigationEdge]:
        targets = self._function_targets.get(target_function, set())
        if not targets:
            return []
        if start_ui_hash in targets:
            return []

        queue = deque([(start_ui_hash, [])])
        visited = {start_ui_hash}

        while queue:
            current_hash, path = queue.popleft()
            for edge, next_hash in self._adjacency.get(current_hash, []):
                if next_hash in visited:
                    continue
                next_path = [*path, edge]
                if next_hash in targets:
                    return next_path
                visited.add(next_hash)
                queue.append((next_hash, next_path))

        return []

    def clear_temporary_state(self) -> None:
        temporary = set(self._temporary_states)
        for ui_hash in temporary:
            self.states.pop(ui_hash, None)
            self._adjacency.pop(ui_hash, None)
        for from_hash in list(self._adjacency.keys()):
            self._adjacency[from_hash] = [
                (edge, to_hash)
                for edge, to_hash in self._adjacency[from_hash]
                if to_hash not in temporary
            ]
        for func in list(self._function_targets.keys()):
            self._function_targets[func] = {
                ui_hash for ui_hash in self._function_targets[func] if ui_hash not in temporary
            }
            if not self._function_targets[func]:
                del self._function_targets[func]
        self._temporary_states.clear()

    def reset_failure_weights(self) -> None:
        self._edge_failure_weights.clear()

    def get_failure_weight(self, edge: NavigationEdge) -> int:
        return self._edge_failure_weights.get(self._edge_key(edge), 0)

    def _edge_key(self, edge: NavigationEdge) -> str:
        return f"{edge.action_type}|{edge.target_locator}"

    # --- Graph-based experience memory ---

    def lookup_payload(self, from_ui_hash: str) -> Optional[Dict[str, str]]:
        """Find the most recent successful interaction_payload on edges leaving *from_ui_hash*."""
        for edge, _target in self._adjacency.get(from_ui_hash, []):
            if edge.interaction_payload:
                return dict(edge.interaction_payload)
        return None

    def record_payload(self, from_ui_hash: str, to_ui_hash: str, payload: Dict[str, str]) -> None:
        """Attach *payload* to the edge from *from_ui_hash* → *to_ui_hash*."""
        for edge, target in self._adjacency.get(from_ui_hash, []):
            if target == to_ui_hash:
                edge.interaction_payload = dict(payload)
                return

    # --- Persistence ---

    def save_to_file(self, path: str) -> None:
        """Serialize the graph (states, edges, payloads) to JSON."""
        data: Dict[str, Any] = {
            "states": {
                uid: {
                    "url": sn.url,
                    "is_virtual": sn.is_virtual,
                    "isp_combos_tested": sn.isp_combos_tested,
                    "isp_errors_caught": sn.isp_errors_caught,
                    "success_captured": sn.success_captured,
                    "individual_isp_complete": sn.individual_isp_complete,
                    "causal_isp_complete": sn.causal_isp_complete,
                    "screenshot_path": sn.screenshot_path,
                    "inferred_constraints": sn.inferred_constraints,
                    "error_field_mappings": sn.error_field_mappings,
                    "dead_end": sn.dead_end,
                    "error_memory": {
                        role: list(hashes)
                        for role, hashes in sn.error_memory.items()
                    },
                    "elements": [
                        {
                            "selector": e.selector,
                            "tag": e.tag,
                            "text": e.text,
                            "element_type": e.element_type,
                            "semantic_role": e.semantic_role,
                            "interacted": e.interacted,
                            "coverage_delta": e.coverage_delta,
                            "triggered_api_requests": e.triggered_api_requests,
                            "api_request_count": e.api_request_count,
                        }
                        for e in sn.elements
                    ],
                }
                for uid, sn in self.states.items()
            },
            "edges": [
                {
                    "from": from_hash,
                    "to": to_hash,
                    "action_type": edge.action_type,
                    "target_locator": edge.target_locator,
                    "interaction_payload": edge.interaction_payload,
                }
                for from_hash, neighbours in self._adjacency.items()
                for edge, to_hash in neighbours
            ],
            "functions": {
                fn: list(hashes)
                for fn, hashes in self._function_targets.items()
            },
        }
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False))

    @classmethod
    def load_from_file(cls, path: str) -> "DirectedGraph":
        """Deserialize a previously saved graph."""
        p = Path(path)
        if not p.exists():
            return cls()
        data = json.loads(p.read_text())
        g = cls()
        for uid, info in data.get("states", {}).items():
            elements = [
                InteractiveElement(
                    selector=e_data.get("selector", ""),
                    tag=e_data.get("tag", ""),
                    text=e_data.get("text", ""),
                    element_type=e_data.get("element_type", ""),
                    semantic_role=e_data.get("semantic_role", "UNKNOWN"),
                    interacted=e_data.get("interacted", False),
                    coverage_delta=e_data.get("coverage_delta", 0.0),
                    triggered_api_requests=e_data.get("triggered_api_requests", False),
                    api_request_count=e_data.get("api_request_count", 0),
                )
                for e_data in info.get("elements", [])
            ]
            g.add_state(StateNode(
                ui_hash=uid,
                url=info.get("url", ""),
                elements=elements,
                is_virtual=info.get("is_virtual", False),
                error_memory={
                    role: set(hashes)
                    for role, hashes in info.get("error_memory", {}).items()
                },
                isp_combos_tested=info.get("isp_combos_tested", 0),
                isp_errors_caught=info.get("isp_errors_caught", 0),
                success_captured=info.get("success_captured", False),
                individual_isp_complete=info.get("individual_isp_complete", False),
                causal_isp_complete=info.get("causal_isp_complete", False),
                screenshot_path=info.get("screenshot_path"),
                inferred_constraints=info.get("inferred_constraints", []),
                error_field_mappings=info.get("error_field_mappings", []),
                dead_end=info.get("dead_end", False),
            ))
        for e in data.get("edges", []):
            edge = NavigationEdge(
                action_type=e["action_type"],
                target_locator=e["target_locator"],
                interaction_payload=e.get("interaction_payload") or {},
            )
            g.add_transition(e["from"], e["to"], edge)
        for fn, hashes in data.get("functions", {}).items():
            for h in hashes:
                g.register_functionality(h, fn)
        return g

    # --- Element registry ---

    def register_elements(self, ui_hash: str, elements: List[InteractiveElement]) -> None:
        """Register interactive elements discovered on a page state.
        Only adds elements not already registered (by selector)."""
        state = self.states.get(ui_hash)
        if not state:
            return
        existing_selectors = {e.selector for e in state.elements}
        for el in elements:
            if el.selector not in existing_selectors:
                state.elements.append(el)
                existing_selectors.add(el.selector)

    def get_uninteracted_elements(self, ui_hash: str) -> List[InteractiveElement]:
        """Return elements on the given state that have not been interacted with."""
        state = self.states.get(ui_hash)
        if not state:
            return []
        return [e for e in state.elements if not e.interacted]

    def mark_element_interacted(self, ui_hash: str, selector: str) -> None:
        """Mark an element as already interacted."""
        state = self.states.get(ui_hash)
        if not state:
            return
        for e in state.elements:
            if e.selector == selector:
                e.interacted = True
                break

    def get_all_uninteracted(self) -> List[tuple[str, InteractiveElement]]:
        """Return (ui_hash, element) for ALL uninteracted elements across the graph."""
        result: List[tuple[str, InteractiveElement]] = []
        for uid, sn in self.states.items():
            for el in sn.elements:
                if not el.interacted:
                    result.append((uid, el))
        return result

    def mark_element_api_triggered(self, ui_hash: str, selector: str, api_count: int = 1) -> None:
        """Mark that interacting with this element triggered API requests."""
        state = self.states.get(ui_hash)
        if not state:
            return
        for e in state.elements:
            if e.selector == selector:
                e.triggered_api_requests = True
                e.api_request_count += api_count
                break

    def add_virtual_state(self, parent_ui_hash: str, trigger_selector: str,
                          api_urls: List[str]) -> str:
        """Create a virtual state node for an action that triggered API calls
        without changing the page URL. Returns the virtual state's ui_hash."""
        import hashlib as _hl
        raw = f"{parent_ui_hash}|{trigger_selector}|{'|'.join(api_urls)}"
        virtual_hash = "virtual_" + _hl.md5(raw.encode()).hexdigest()[:12]

        if virtual_hash not in self.states:
            parent = self.states.get(parent_ui_hash)
            parent_url = parent.url if parent else ""
            self.add_state(StateNode(
                ui_hash=virtual_hash,
                url=parent_url,
                is_virtual=True,
            ))
            edge = NavigationEdge(
                action_type="click",
                target_locator=trigger_selector,
            )
            self.add_transition(parent_ui_hash, virtual_hash, edge)
            # Register as API-triggered functionality
            self.register_functionality(virtual_hash, "API_TRIGGERED")
        return virtual_hash

    def get_api_triggering_elements(self) -> List[tuple[str, InteractiveElement]]:
        """Return elements that have previously triggered API requests, sorted by api_request_count desc."""
        result: List[tuple[str, InteractiveElement]] = []
        for uid, sn in self.states.items():
            for el in sn.elements:
                if el.triggered_api_requests and not el.interacted:
                    result.append((uid, el))
        result.sort(key=lambda x: x[1].api_request_count, reverse=True)
        return result

    def clear_all(self) -> None:
        """Wipe all states, edges, payloads, function targets."""
        self.states.clear()
        self._adjacency.clear()
        self._function_targets.clear()
        self._temporary_states.clear()
        self._edge_failure_weights.clear()

    # --- Semantic Similarity ---

    def find_similar_completed_state(self, current_hash: str, threshold: float = 0.6) -> Optional[str]:
        """Find a COMPLETED_STABLE state structurally similar to *current_hash*.

        Compares interactive element sets (semantic roles, tags, element types)
        instead of URL-only matching.  Returns ui_hash of the best match or None.
        """
        current = self.states.get(current_hash)
        if not current or not current.elements:
            return None

        current_sig = self._element_signature(current)
        if not current_sig:
            return None

        best_hash: Optional[str] = None
        best_score: float = 0.0

        for uid, sn in self.states.items():
            if uid == current_hash:
                continue
            if not sn.is_completed_stable:
                continue
            if not sn.elements:
                continue

            other_sig = self._element_signature(sn)
            if not other_sig:
                continue

            score = self._jaccard(current_sig, other_sig)
            if score > best_score:
                best_score = score
                best_hash = uid

        if best_score >= threshold:
            return best_hash
        return None

    @staticmethod
    def _element_signature(sn: StateNode) -> set:
        """Build a signature set from a StateNode's interactive elements."""
        sig: set = set()
        for el in sn.elements:
            # Use (semantic_role, tag, element_type) as the fingerprint
            sig.add((el.semantic_role, el.tag, el.element_type))
        return sig

    @staticmethod
    def _jaccard(a: set, b: set) -> float:
        if not a and not b:
            return 1.0
        union = len(a | b)
        if union == 0:
            return 0.0
        return len(a & b) / union


class InMemoryEventPublisher(EventPublisherPort):
    def __init__(self) -> None:
        self.events: List[ResourceMissingEvent] = []

    def publish_resource_missing(self, event: ResourceMissingEvent) -> None:
        self.events.append(event)
