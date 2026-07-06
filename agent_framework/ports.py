from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class ActionCommand:
    goal_id: str
    action_name: str
    params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ActionResult:
    success: bool
    observation: str
    produced_resources: List[Dict[str, Any]] = field(default_factory=list)
    error: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PageAnalysisRequest:
    url: str
    html: str
    screenshot_path: str = ""
    objective: str = ""


@dataclass
class PageAnalysisResult:
    summary: str
    detected_elements: List[Dict[str, Any]] = field(default_factory=list)
    candidate_actions: List[Dict[str, Any]] = field(default_factory=list)


class BrowserPort(ABC):
    @abstractmethod
    def execute(self, action: ActionCommand) -> ActionResult:
        raise NotImplementedError

    @abstractmethod
    def observe_state(self) -> Dict[str, Any]:
        raise NotImplementedError

    def execute_action(self, command: ActionCommand) -> ActionResult:
        return self.execute(command)


class LLMPort(ABC):
    @abstractmethod
    def analyze_page(self, request: PageAnalysisRequest) -> PageAnalysisResult:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Use-case / domain port interfaces (formerly in src/use_case/interfaces.py)
# ---------------------------------------------------------------------------

class IDispatcher(ABC):
    @abstractmethod
    def select_next_node(
        self,
        task_graph: Any,   # TaskGraph (PlanningTreePort)
        resource_pool: Any, # ResourcePool (ResourcePoolPort)
    ) -> Any:
        raise NotImplementedError


class IRecoveryLogic(ABC):
    @abstractmethod
    def handle_failure(
        self,
        failed_node: Any,  # PlanningNode
        error_context: Dict,
    ) -> Any:
        raise NotImplementedError


class IViewportFilter(ABC):
    @abstractmethod
    def clean_dom(self, raw_html: str, target_resources: List[str]) -> str:
        raise NotImplementedError


class IAuditor(ABC):
    @abstractmethod
    def audit_action(
        self,
        browser_state: Dict,
        intent: Any,  # ActionIntent
    ) -> Any:
        raise NotImplementedError
