"""Central registry for launcher-controlled runtime knobs.

The launchers used to grow by copying env assignments into several places.
This registry is the first step toward making those settings auditable: every
option has a default, group, stability tag, and optional dependency.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


TRUTHY = {"1", "true", "yes", "on"}
FALSY = {"0", "false", "no", "off", ""}


@dataclass(frozen=True)
class LauncherOption:
    env: str
    label: str
    default: Any
    group: str
    kind: str = "str"
    stability: str = "experimental"
    active_when: tuple[str, str] | None = None
    description: str = ""

    def env_value(self, value: Any | None = None) -> str:
        raw = self.default if value is None else value
        if self.kind == "bool":
            return "1" if _as_bool(raw) else "0"
        return str(raw)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in TRUTHY:
        return True
    if text in FALSY:
        return False
    return bool(value)


SUPERVISOR_RECOVERY_OPTIONS: tuple[LauncherOption, ...] = (
    LauncherOption("ENABLE_SUPERVISOR_TOOL", "Supervisor Tool", False, "Supervisor Recovery", "bool", "experimental"),
    LauncherOption("ENABLE_SUPERVISOR_STRICT_VERDICT", "Strict Verdict", True, "Supervisor Recovery", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_RECOVERY_POLICY", "Recovery Policy", True, "Supervisor Recovery", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_LLM_ESCALATION", "LLM Escalation", True, "Supervisor Recovery", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_RECOVERY_NAVIGATE", "Recovery Navigate", True, "Supervisor Recovery", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_NOOP_NAVIGATE", "Noop First Navigate", False, "Supervisor Recovery", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_CANDIDATE_QUEUE", "Candidate Queue", True, "Supervisor Recovery", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_CANDIDATE_TTL_STEPS", "Candidate TTL", 8, "Supervisor Recovery", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_STRUCTURED_CANDIDATES", "Structured Candidates", True, "Supervisor Recovery", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_STRUCTURED_MAX_CANDIDATES", "Structured Max", 2, "Supervisor Recovery", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_ESCALATE_REPEAT", "Escalate Repeat", 2, "Supervisor Recovery", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_RECOVERY_COOLDOWN_STEPS", "Recovery Cooldown", 72, "Supervisor Recovery", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_NAVIGATE_REPEAT", "Navigate Repeat", 1, "Supervisor Recovery", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_NAVIGATE_STALL", "Navigate Stall", 6, "Supervisor Recovery", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_PARENT_CANDIDATES", "Parent Candidates", True, "Supervisor Candidate Kinds", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_SIBLING_CANDIDATES", "Sibling Candidates", False, "Supervisor Candidate Kinds", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_FRONTIER_CANDIDATES", "Frontier Candidates", True, "Supervisor Candidate Kinds", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_STATE_CANDIDATES", "State Candidates", True, "Supervisor Candidate Kinds", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_KNOWLEDGE_CANDIDATES", "Knowledge Candidates", True, "Supervisor Candidate Kinds", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_ESCAPE_CANDIDATES", "Escape Candidates", True, "Supervisor Candidate Kinds", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_OUTCOME_GUARD", "Outcome Guard", True, "Supervisor Guardrails", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_OUTCOME_WINDOW_STEPS", "Outcome Window", 4, "Supervisor Guardrails", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_NO_GAIN_COOLDOWN_STEPS", "No-gain Cooldown", 80, "Supervisor Guardrails", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("ENABLE_SUPERVISOR_BUDGET_GUARD", "Budget Guard", True, "Supervisor Guardrails", "bool", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_BUDGET_WINDOW_STEPS", "Budget Window", 50, "Supervisor Guardrails", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_MAX_ACCEPTS_PER_WINDOW", "Max Accepts / Window", 4, "Supervisor Guardrails", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
    LauncherOption("SUPERVISOR_MAX_FAMILY_ACCEPTS_PER_WINDOW", "Max Family Accepts / Window", 1, "Supervisor Guardrails", "int", "experimental", ("ENABLE_SUPERVISOR_TOOL", "1")),
)


LAUNCHER_OPTIONS: tuple[LauncherOption, ...] = (
    *SUPERVISOR_RECOVERY_OPTIONS,
)

OPTION_BY_ENV: dict[str, LauncherOption] = {option.env: option for option in LAUNCHER_OPTIONS}

SUPERVISOR_SAFE_OVERRIDES: dict[str, Any] = {
    "ENABLE_SUPERVISOR_TOOL": True,
    "ENABLE_SUPERVISOR_CANDIDATE_QUEUE": True,
    "SUPERVISOR_CANDIDATE_TTL_STEPS": 8,
    "ENABLE_SUPERVISOR_STRUCTURED_CANDIDATES": True,
    "SUPERVISOR_STRUCTURED_MAX_CANDIDATES": 2,
    "ENABLE_SUPERVISOR_SIBLING_CANDIDATES": False,
    "ENABLE_SUPERVISOR_OUTCOME_GUARD": True,
    "ENABLE_SUPERVISOR_BUDGET_GUARD": True,
    "SUPERVISOR_RECOVERY_COOLDOWN_STEPS": 72,
    "SUPERVISOR_NAVIGATE_REPEAT": 1,
    "SUPERVISOR_NAVIGATE_STALL": 6,
}

SUPERVISOR_AGGRESSIVE_OVERRIDES: dict[str, Any] = {
    **SUPERVISOR_SAFE_OVERRIDES,
    "SUPERVISOR_CANDIDATE_TTL_STEPS": 24,
    "SUPERVISOR_STRUCTURED_MAX_CANDIDATES": 4,
    "ENABLE_SUPERVISOR_SIBLING_CANDIDATES": True,
    "SUPERVISOR_RECOVERY_COOLDOWN_STEPS": 36,
    "SUPERVISOR_NAVIGATE_REPEAT": 2,
    "SUPERVISOR_NAVIGATE_STALL": 5,
    "SUPERVISOR_MAX_ACCEPTS_PER_WINDOW": 8,
    "SUPERVISOR_MAX_FAMILY_ACCEPTS_PER_WINDOW": 3,
}


def registry_defaults(options: Iterable[LauncherOption] = LAUNCHER_OPTIONS) -> dict[str, str]:
    return {option.env: option.env_value() for option in options}


def apply_registry_env(
    env: dict[str, str],
    overrides: dict[str, Any] | None = None,
    *,
    options: Iterable[LauncherOption] = LAUNCHER_OPTIONS,
) -> dict[str, str]:
    values = dict(overrides or {})
    for option in options:
        env[option.env] = option.env_value(values.get(option.env, None))
    return env


def inactive_options(env: dict[str, str], options: Iterable[LauncherOption] = LAUNCHER_OPTIONS) -> list[LauncherOption]:
    inactive: list[LauncherOption] = []
    for option in options:
        if not option.active_when:
            continue
        dep, expected = option.active_when
        if str(env.get(dep, "")).strip().lower() != str(expected).strip().lower():
            inactive.append(option)
    return inactive


def format_config_health(env: dict[str, str]) -> list[str]:
    inactive = inactive_options(env)
    lines: list[str] = []
    if inactive:
        grouped: dict[str, int] = {}
        for option in inactive:
            grouped[option.group] = grouped.get(option.group, 0) + 1
        joined = ", ".join(f"{group}: {count}" for group, count in sorted(grouped.items()))
        lines.append(f"Inactive settings because dependencies are off: {joined}")
    return lines
