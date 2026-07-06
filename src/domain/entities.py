"""Backward-compatibility re-exports.  Canonical definitions live in agent_framework.core."""
from __future__ import annotations

from agent_framework.core import (
    ActionIntent,
    PlanningNode,
    PlanningStatus,
    ResourcePool,
    TaskGraph,
)

__all__ = [
    "ActionIntent",
    "PlanningNode",
    "PlanningStatus",
    "ResourcePool",
    "TaskGraph",
]
