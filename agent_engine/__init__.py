"""agent_engine — Core Python Agent logic, isolated from run scripts and tests.

This package re-exports the essential modules for the autonomous testing agent:
  - agent_framework: core abstractions (DirectedGraph, PlanningNode, etc.)
  - infrastructure: Playwright driver, dependency injector
  - main: agent entry point (run function)
"""

from agent_framework import (
    ActionCommand,
    ActionResult,
    BrowserPort,
    CausalReviser,
    CredentialStore,
    DirectedGraph,
    FuzzyMatcher,
    InteractiveElement,
    NavigationEdge,
    PagePerceptor,
    Perception,
    PlanningNode,
    Resource,
    ResourcePool,
    SemanticResourceViewport,
    StateNode,
    TaskGraph,
)
from infrastructure import DependencyInjector
from infrastructure.browser_drivers import CapturedRequest, PlaywrightDriver

__all__ = [
    "ActionCommand",
    "ActionResult",
    "BrowserPort",
    "CapturedRequest",
    "CausalReviser",
    "CredentialStore",
    "DirectedGraph",
    "DependencyInjector",
    "FuzzyMatcher",
    "InteractiveElement",
    "NavigationEdge",
    "PagePerceptor",
    "Perception",
    "PlanningNode",
    "PlaywrightDriver",
    "Resource",
    "ResourcePool",
    "SemanticResourceViewport",
    "StateNode",
    "TaskGraph",
]
