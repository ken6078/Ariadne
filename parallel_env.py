from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    from .launcher import (
        ALWAYS_ON as GUI_ALWAYS_ON,
        AUTS as GUI_AUTS,
        FEATURES as GUI_FEATURES,
        PRESETS as GUI_PRESETS,
        _ABLATION_AUTS,
    )
    from .launcher_config import SUPERVISOR_SAFE_OVERRIDES, apply_registry_env
    from .env_paths import resolve_key_file, resolve_python_bin
except ImportError:
    from launcher import (
        ALWAYS_ON as GUI_ALWAYS_ON,
        AUTS as GUI_AUTS,
        FEATURES as GUI_FEATURES,
        PRESETS as GUI_PRESETS,
        _ABLATION_AUTS,
    )
    from launcher_config import SUPERVISOR_SAFE_OVERRIDES, apply_registry_env
    from env_paths import resolve_key_file, resolve_python_bin


def _resolve_script_dir() -> Path:
    if getattr(sys, "frozen", False):
        _d = Path(sys.executable).resolve().parent
        for _cand in (_d, *_d.parents):
            if (_cand / "run_ablation.sh").exists():
                return _cand
        return _d
    return Path(__file__).resolve().parent


SCRIPT_DIR = _resolve_script_dir()
AUTS = GUI_AUTS


def compose_project_name(aut_name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", str(aut_name).strip().lower())
    return f"agentoccam_parallel_{slug or 'aut'}"


def _truthy_env(name: str) -> bool:
    return str(os.environ.get(name, "")).strip().lower() in {"1", "true", "yes", "on"}


def _env_or_value(name: str, value: Any, *, default: Any) -> str:
    """Preserve explicit process env when the CLI/GUI value is still default.

    The CLI parser uses ordinary defaults, so a caller can reasonably expect
    `ENABLE_FOO=1 python agent_launcher.py ...` to work.  Without this
    helper, those defaults overwrite the environment before run_ablation.sh
    sees it.
    """
    if name in os.environ and value == default:
        return str(os.environ[name])
    return str(value)


def supervisor_registry_overrides(
    *,
    enable_supervisor_tool: bool = False,
    enable_supervisor_strict_verdict: bool = True,
    enable_supervisor_recovery_policy: bool = True,
    enable_supervisor_llm_escalation: bool = True,
    enable_supervisor_recovery_navigate: bool = True,
    enable_supervisor_noop_navigate: bool = False,
    enable_supervisor_candidate_queue: bool = True,
    supervisor_candidate_ttl_steps: int = 8,
    enable_supervisor_structured_candidates: bool = True,
    supervisor_structured_max_candidates: int = 2,
    supervisor_escalate_repeat: int = 2,
    supervisor_recovery_cooldown_steps: int = 72,
    supervisor_navigate_repeat: int = 1,
    supervisor_navigate_stall: int = 6,
) -> dict[str, Any]:
    return {
        **SUPERVISOR_SAFE_OVERRIDES,
        "ENABLE_SUPERVISOR_TOOL": enable_supervisor_tool,
        "ENABLE_SUPERVISOR_STRICT_VERDICT": enable_supervisor_strict_verdict,
        "ENABLE_SUPERVISOR_RECOVERY_POLICY": enable_supervisor_recovery_policy,
        "ENABLE_SUPERVISOR_LLM_ESCALATION": enable_supervisor_llm_escalation,
        "ENABLE_SUPERVISOR_RECOVERY_NAVIGATE": enable_supervisor_recovery_navigate,
        "ENABLE_SUPERVISOR_NOOP_NAVIGATE": enable_supervisor_noop_navigate,
        "ENABLE_SUPERVISOR_CANDIDATE_QUEUE": enable_supervisor_candidate_queue,
        "SUPERVISOR_CANDIDATE_TTL_STEPS": supervisor_candidate_ttl_steps,
        "ENABLE_SUPERVISOR_STRUCTURED_CANDIDATES": enable_supervisor_structured_candidates,
        "SUPERVISOR_STRUCTURED_MAX_CANDIDATES": supervisor_structured_max_candidates,
        "SUPERVISOR_ESCALATE_REPEAT": supervisor_escalate_repeat,
        "SUPERVISOR_RECOVERY_COOLDOWN_STEPS": supervisor_recovery_cooldown_steps,
        "SUPERVISOR_NAVIGATE_REPEAT": supervisor_navigate_repeat,
        "SUPERVISOR_NAVIGATE_STALL": supervisor_navigate_stall,
    }


def make_common_env(
    *,
    rule_min: int,
    planning_min: int,
    deep_min: int,
    max_steps: int,
    headed: bool,
    enable_seed_urls: bool,
    llm_model: str = "gpt-4o",
    enable_knowledge_persistence: bool = False,
    enable_action_failure_memory: bool = True,
    enable_similarity_route_throttling: bool = True,
    enable_actionability_aware_exploration: bool = True,
    enable_family_local_exploration_mode: bool = True,
    enable_periodic_family_audit: bool = True,
    enable_llm_family_audit_reviewer: bool = False,
    enable_workflow_commitment_policy: bool = False,
    enable_workflow_opportunity_actions: bool = False,
    enable_bdd_workflow_planner: bool = False,
    enable_logic_sensing_templates: bool = True,
    enable_logic_sensing_llm_escalation: bool = False,
    enable_workflow_success_reflection: bool = True,
    enable_workflow_todo_ledger: bool = True,
    enable_state_transition_awareness: bool = False,
    state_transition_strict_verify: bool = True,
    state_transition_revisit_attempts: int = 8,
    enable_role_value_switching: bool = False,
    role_switch_value_threshold: float = 5.0,
    workflow_opportunity_min_stall_steps: int = 2,
    workflow_opportunity_min_elapsed_seconds: int = 60,
    workflow_opportunity_outcome_window_steps: int = 4,
    workflow_opportunity_no_gain_cooldown_steps: int = 40,
    enable_role_cycle_exploration: bool = True,
    role_cycle_mode: str = "admin_first",
    role_cycle_roles: str = "account",
    role_cycle_min_step: int = 120,
    role_cycle_min_stall_steps: int = 6,
    role_cycle_min_elapsed_seconds: int = 300,
    role_cycle_max_switches: int = 1,
    role_cycle_admin_first_task_seconds: int = 180,
    enable_adaptive_exploration_profile: bool = True,
    enable_frontier_priority_policy: bool = False,
    frontier_priority_early_min: int = 15,
    frontier_priority_early_steps: int = 80,
    frontier_priority_stall_steps: int = 6,
    frontier_priority_cooldown_steps: int = 2,
    enable_stuck_form_submit_guard: bool = True,
    enable_large_form_submit_first: bool = True,
    enable_adaptive_candidate_scoring: bool = True,
    enable_preseed: bool = False,
    enable_depth_probe_tool: bool = False,
    depth_probe_budget_min: int = 20,
    depth_probe_global_budget_min: int = 20,
    depth_probe_max_calls: int = 1,
    depth_probe_min_stall_steps: int = 4,
    depth_probe_min_score: float = 6.0,
    depth_probe_min_gain: float = 0.05,
    depth_probe_cooldown_steps: int = 20,
    depth_probe_failed_cooldown_steps: int = 120,
    depth_probe_gate_mode: str = "score_and_stall",
    enable_verified_probe: bool = False,
    verified_probe_budget_sec: int = 60,
    verified_probe_micro_deep_sec: int = 180,
    verified_probe_max_global: int = 20,
    verified_probe_max_per_family: int = 1,
    verified_probe_success_min_signal: float = 1.0,
    verified_probe_failure_cooldown_steps: int = 120,
    verified_probe_enable_scout: bool = True,
    verified_probe_scout_min_candidate_score: float = 6.5,
    verified_probe_scout_min_signal: float = 4.0,
    verified_probe_promote_to_depth: bool = False,
    verified_probe_promote_min_gain: float = 0.05,
    verified_probe_promote_depth_sec: int = 600,
    enable_supervisor_tool: bool = False,
    supervisor_min_stall_steps: int = 2,
    supervisor_max_calls: int = 60,
    supervisor_min_confidence: float = 0.65,
    supervisor_cooldown_steps: int = 12,
    enable_supervisor_strict_verdict: bool = True,
    enable_supervisor_recovery_policy: bool = True,
    enable_supervisor_llm_escalation: bool = True,
    enable_supervisor_recovery_navigate: bool = True,
    supervisor_escalate_repeat: int = 2,
    supervisor_recovery_cooldown_steps: int = 36,
    supervisor_navigate_repeat: int = 2,
    supervisor_navigate_stall: int = 5,
    enable_supervisor_noop_navigate: bool = False,
    enable_supervisor_candidate_queue: bool = True,
    supervisor_candidate_ttl_steps: int = 24,
    enable_supervisor_structured_candidates: bool = True,
    supervisor_structured_max_candidates: int = 4,
    slow_mo: int = 0,
) -> dict[str, str]:
    total_timeout = rule_min + planning_min + deep_min
    common_env = os.environ.copy()
    common_env.update(
        {
            "PARALLEL_SAFE": "1",
            "RESULTS_ALIAS_SCOPE": "aut",
            "TIMEOUT_MIN": str(total_timeout),
            "MAX_STEPS": str(max_steps),
            "LLM_MODEL": str(llm_model).strip() or "gpt-4o",
            "PRE_DEEP_LOGIC_SECONDS": str(planning_min * 60),
            "DEEP_AUDIT_SECONDS": str(deep_min * 60),
            "ENABLE_PRE_DEEP_LOGIC": "1" if planning_min > 0 else "0",
            "ENABLE_DEEP_AUDIT": "1" if deep_min > 0 else "0",
            "ENABLE_SEED_URLS": "1" if enable_seed_urls else "0",
            "ENABLE_KNOWLEDGE_PERSISTENCE": "1" if enable_knowledge_persistence else "0",
            "ENABLE_ACTION_FAILURE_MEMORY": "1" if enable_action_failure_memory else "0",
            "ENABLE_SIMILARITY_ROUTE_THROTTLING": "1" if enable_similarity_route_throttling else "0",
            "ENABLE_ACTIONABILITY_AWARE_EXPLORATION": "1" if enable_actionability_aware_exploration else "0",
            "ENABLE_FAMILY_LOCAL_EXPLORATION_MODE": "1" if enable_family_local_exploration_mode else "0",
            "ENABLE_PERIODIC_FAMILY_AUDIT": "1" if enable_periodic_family_audit else "0",
            "ENABLE_LLM_FAMILY_AUDIT_REVIEWER": "1" if enable_llm_family_audit_reviewer else "0",
            "ENABLE_WORKFLOW_COMMITMENT_POLICY": "1" if enable_workflow_commitment_policy else "0",
            "ENABLE_WORKFLOW_OPPORTUNITY_ACTIONS": "1" if enable_workflow_opportunity_actions else "0",
            "ENABLE_BDD_WORKFLOW_PLANNER": "1" if enable_bdd_workflow_planner else "0",
            "ENABLE_LOGIC_SENSING_TEMPLATES": "1" if enable_logic_sensing_templates else "0",
            "ENABLE_LOGIC_SENSING_LLM_ESCALATION": "1" if enable_logic_sensing_llm_escalation else "0",
            "ENABLE_WORKFLOW_SUCCESS_REFLECTION": "1" if enable_workflow_success_reflection else "0",
            "ENABLE_WORKFLOW_TODO_LEDGER": "1" if enable_workflow_todo_ledger else "0",
            # _env_or_value: an explicit ENABLE_STATE_TRANSITION_AWARENESS in the process
            # env survives (the CLI default False would otherwise clobber it to "0" before
            # the profile's _force even runs — a regression-hunt run couldn't force it on).
            "ENABLE_STATE_TRANSITION_AWARENESS": _env_or_value(
                "ENABLE_STATE_TRANSITION_AWARENESS",
                "1" if enable_state_transition_awareness else "0", default="0"),
            "STATE_TRANSITION_STRICT_VERIFY": "1" if state_transition_strict_verify else "0",
            "STATE_TRANSITION_REVISIT_ATTEMPTS": str(max(1, int(state_transition_revisit_attempts))),
            "ENABLE_ROLE_VALUE_SWITCHING": "1" if enable_role_value_switching else "0",
            "ROLE_SWITCH_VALUE_THRESHOLD": str(max(0.0, float(role_switch_value_threshold))),
            "WORKFLOW_OPPORTUNITY_MIN_STALL_STEPS": str(max(1, workflow_opportunity_min_stall_steps)),
            "WORKFLOW_OPPORTUNITY_MIN_ELAPSED_SECONDS": str(max(0, workflow_opportunity_min_elapsed_seconds)),
            "WORKFLOW_OPPORTUNITY_OUTCOME_WINDOW_STEPS": str(max(1, workflow_opportunity_outcome_window_steps)),
            "WORKFLOW_OPPORTUNITY_NO_GAIN_COOLDOWN_STEPS": str(max(0, workflow_opportunity_no_gain_cooldown_steps)),
            "ENABLE_ADAPTIVE_EXPLORATION_PROFILE": "1" if enable_adaptive_exploration_profile else "0",
            "ENABLE_FRONTIER_PRIORITY_POLICY": (
                "1" if enable_frontier_priority_policy or _truthy_env("ENABLE_FRONTIER_PRIORITY_POLICY") else "0"
            ),
            "FRONTIER_PRIORITY_EARLY_SECONDS": _env_or_value(
                "FRONTIER_PRIORITY_EARLY_SECONDS",
                max(0, frontier_priority_early_min) * 60,
                default=15 * 60,
            ),
            "FRONTIER_PRIORITY_EARLY_STEPS": _env_or_value(
                "FRONTIER_PRIORITY_EARLY_STEPS",
                max(0, frontier_priority_early_steps),
                default=80,
            ),
            "FRONTIER_PRIORITY_STALL_STEPS": _env_or_value(
                "FRONTIER_PRIORITY_STALL_STEPS",
                max(1, frontier_priority_stall_steps),
                default=6,
            ),
            "FRONTIER_PRIORITY_COOLDOWN_STEPS": _env_or_value(
                "FRONTIER_PRIORITY_COOLDOWN_STEPS",
                max(0, frontier_priority_cooldown_steps),
                default=2,
            ),
            "ENABLE_STUCK_FORM_SUBMIT_GUARD": "1" if enable_stuck_form_submit_guard else "0",
            "ENABLE_LARGE_FORM_SUBMIT_FIRST": "1" if enable_large_form_submit_first else "0",
            "ENABLE_ADAPTIVE_CANDIDATE_SCORING": "1" if enable_adaptive_candidate_scoring else "0",
            "ENABLE_PRESEED": "1" if enable_preseed else "0",
            "ENABLE_DEPTH_PROBE_TOOL": "1" if enable_depth_probe_tool else "0",
            "DEPTH_PROBE_BUDGET_SECONDS": str(max(0, depth_probe_budget_min) * 60),
            "DEPTH_PROBE_GLOBAL_BUDGET_SECONDS": str(max(0, depth_probe_global_budget_min) * 60),
            "DEPTH_PROBE_MAX_CALLS": str(depth_probe_max_calls),
            "DEPTH_PROBE_MIN_STALL_STEPS": str(depth_probe_min_stall_steps),
            "DEPTH_PROBE_MIN_SCORE": str(depth_probe_min_score),
            "DEPTH_PROBE_MIN_GAIN": str(depth_probe_min_gain),
            "DEPTH_PROBE_COOLDOWN_STEPS": str(depth_probe_cooldown_steps),
            "DEPTH_PROBE_FAILED_COOLDOWN_STEPS": str(depth_probe_failed_cooldown_steps),
            "DEPTH_PROBE_GATE_MODE": str(depth_probe_gate_mode),
            "ENABLE_VERIFIED_PROBE": "1" if enable_verified_probe else "0",
            "VERIFIED_PROBE_BUDGET_SECONDS": str(verified_probe_budget_sec),
            "VERIFIED_PROBE_MICRO_DEEP_SECONDS": str(verified_probe_micro_deep_sec),
            "VERIFIED_PROBE_MAX_GLOBAL": str(verified_probe_max_global),
            "VERIFIED_PROBE_MAX_PER_FAMILY": str(verified_probe_max_per_family),
            "VERIFIED_PROBE_SUCCESS_MIN_SIGNAL": str(verified_probe_success_min_signal),
            "VERIFIED_PROBE_FAILURE_COOLDOWN_STEPS": str(verified_probe_failure_cooldown_steps),
            "VERIFIED_PROBE_ENABLE_SCOUT": "1" if verified_probe_enable_scout else "0",
            "VERIFIED_PROBE_SCOUT_MIN_CANDIDATE_SCORE": str(verified_probe_scout_min_candidate_score),
            "VERIFIED_PROBE_SCOUT_MIN_SIGNAL": str(verified_probe_scout_min_signal),
            "VERIFIED_PROBE_PROMOTE_TO_DEPTH": "1" if verified_probe_promote_to_depth else "0",
            "VERIFIED_PROBE_PROMOTE_MIN_GAIN": str(verified_probe_promote_min_gain),
            "VERIFIED_PROBE_PROMOTE_DEPTH_SECONDS": str(verified_probe_promote_depth_sec),
            "ENABLE_SUPERVISOR_TOOL": "1" if enable_supervisor_tool else "0",
            "SUPERVISOR_MIN_STALL_STEPS": str(supervisor_min_stall_steps),
            "SUPERVISOR_MAX_CALLS": str(supervisor_max_calls),
            "SUPERVISOR_MIN_CONFIDENCE": str(supervisor_min_confidence),
            "SUPERVISOR_COOLDOWN_STEPS": str(supervisor_cooldown_steps),
            "ENABLE_SUPERVISOR_STRICT_VERDICT": "1" if enable_supervisor_strict_verdict else "0",
            "ENABLE_SUPERVISOR_RECOVERY_POLICY": "1" if enable_supervisor_recovery_policy else "0",
            "ENABLE_SUPERVISOR_LLM_ESCALATION": "1" if enable_supervisor_llm_escalation else "0",
            "ENABLE_SUPERVISOR_RECOVERY_NAVIGATE": "1" if enable_supervisor_recovery_navigate else "0",
            "ENABLE_SUPERVISOR_NOOP_NAVIGATE": "1" if enable_supervisor_noop_navigate else "0",
            "ENABLE_SUPERVISOR_CANDIDATE_QUEUE": "1" if enable_supervisor_candidate_queue else "0",
            "SUPERVISOR_CANDIDATE_TTL_STEPS": str(supervisor_candidate_ttl_steps),
            "ENABLE_SUPERVISOR_STRUCTURED_CANDIDATES": "1" if enable_supervisor_structured_candidates else "0",
            "SUPERVISOR_STRUCTURED_MAX_CANDIDATES": str(supervisor_structured_max_candidates),
            "SUPERVISOR_ESCALATE_REPEAT": str(supervisor_escalate_repeat),
            "SUPERVISOR_RECOVERY_COOLDOWN_STEPS": str(supervisor_recovery_cooldown_steps),
            "SUPERVISOR_NAVIGATE_REPEAT": str(supervisor_navigate_repeat),
            "SUPERVISOR_NAVIGATE_STALL": str(supervisor_navigate_stall),
            "ENABLE_ROLE_CYCLE_EXPLORATION": "1" if enable_role_cycle_exploration else "0",
            "ROLE_CYCLE_MODE": str(role_cycle_mode or "admin_first"),
            "ROLE_CYCLE_ROLES": str(role_cycle_roles or "account"),
            "ROLE_CYCLE_MIN_STEP": str(max(0, role_cycle_min_step)),
            "ROLE_CYCLE_MIN_STALL_STEPS": str(max(0, role_cycle_min_stall_steps)),
            "ROLE_CYCLE_MIN_ELAPSED_SECONDS": str(max(0, role_cycle_min_elapsed_seconds)),
            "ROLE_CYCLE_MAX_SWITCHES": str(max(0, role_cycle_max_switches)),
            "ROLE_CYCLE_ADMIN_FIRST_TASK_SECONDS": str(max(0, role_cycle_admin_first_task_seconds)),
            "HEADED_MODE": "1" if headed else "0",
            "PLAYWRIGHT_HEADLESS": "0" if headed else "1",
            "PLAYWRIGHT_SLOW_MO": str(slow_mo),
        }
    )
    apply_registry_env(
        common_env,
        supervisor_registry_overrides(
            enable_supervisor_tool=enable_supervisor_tool,
            enable_supervisor_strict_verdict=enable_supervisor_strict_verdict,
            enable_supervisor_recovery_policy=enable_supervisor_recovery_policy,
            enable_supervisor_llm_escalation=enable_supervisor_llm_escalation,
            enable_supervisor_recovery_navigate=enable_supervisor_recovery_navigate,
            enable_supervisor_noop_navigate=enable_supervisor_noop_navigate,
            enable_supervisor_candidate_queue=enable_supervisor_candidate_queue,
            supervisor_candidate_ttl_steps=supervisor_candidate_ttl_steps,
            enable_supervisor_structured_candidates=enable_supervisor_structured_candidates,
            supervisor_structured_max_candidates=supervisor_structured_max_candidates,
            supervisor_escalate_repeat=supervisor_escalate_repeat,
            supervisor_recovery_cooldown_steps=supervisor_recovery_cooldown_steps,
            supervisor_navigate_repeat=supervisor_navigate_repeat,
            supervisor_navigate_stall=supervisor_navigate_stall,
        ),
    )
    return common_env


def detect_profile_from_feature_flags(feature_flags: dict[str, bool]) -> str:
    defaults = {env_var: default for env_var, _label, default in GUI_FEATURES}
    for name, overrides in GUI_PRESETS.items():
        expected = dict(defaults)
        for key, value in overrides.items():
            if key in expected:
                expected[key] = value
        if feature_flags == expected:
            return name
    return "custom"


def build_gui_parallel_env(
    *,
    aut_name: str,
    feature_flags: dict[str, bool],
    rule_min: int,
    planning_min: int,
    deep_min: int,
    max_steps: int,
    slow_mo: int,
    llm_model: str = "gpt-4o",
    enable_depth_probe_tool: bool = False,
    depth_probe_budget_min: int = 20,
    depth_probe_global_budget_min: int = 20,
    depth_probe_max_calls: int = 1,
    depth_probe_min_stall_steps: int = 4,
    depth_probe_min_score: float = 6.0,
    depth_probe_min_gain: float = 0.05,
    depth_probe_cooldown_steps: int = 20,
    depth_probe_failed_cooldown_steps: int = 120,
    depth_probe_gate_mode: str = "score_and_stall",
    enable_verified_probe: bool = False,
    verified_probe_budget_sec: int = 60,
    verified_probe_micro_deep_sec: int = 180,
    verified_probe_max_global: int = 20,
    verified_probe_max_per_family: int = 1,
    verified_probe_success_min_signal: float = 1.0,
    verified_probe_failure_cooldown_steps: int = 120,
    verified_probe_enable_scout: bool = True,
    verified_probe_scout_min_candidate_score: float = 6.5,
    verified_probe_scout_min_signal: float = 4.0,
    verified_probe_promote_to_depth: bool = False,
    verified_probe_promote_min_gain: float = 0.05,
    verified_probe_promote_depth_sec: int = 600,
    frontier_priority_early_min: int = 15,
    frontier_priority_early_steps: int = 80,
    frontier_priority_stall_steps: int = 6,
    frontier_priority_cooldown_steps: int = 2,
    workflow_opportunity_min_stall_steps: int = 2,
    workflow_opportunity_min_elapsed_seconds: int = 60,
    workflow_opportunity_outcome_window_steps: int = 4,
    workflow_opportunity_no_gain_cooldown_steps: int = 40,
    enable_role_cycle_exploration: bool = True,
    role_cycle_mode: str = "admin_first",
    role_cycle_roles: str = "account",
    role_cycle_min_step: int = 120,
    role_cycle_min_stall_steps: int = 6,
    role_cycle_min_elapsed_seconds: int = 300,
    role_cycle_max_switches: int = 1,
    role_cycle_admin_first_task_seconds: int = 180,
    enable_supervisor_tool: bool = False,
    supervisor_min_stall_steps: int = 2,
    supervisor_max_calls: int = 60,
    supervisor_min_confidence: float = 0.65,
    supervisor_cooldown_steps: int = 12,
    enable_supervisor_strict_verdict: bool = True,
    enable_supervisor_recovery_policy: bool = True,
    enable_supervisor_llm_escalation: bool = True,
    enable_supervisor_recovery_navigate: bool = True,
    supervisor_escalate_repeat: int = 2,
    supervisor_recovery_cooldown_steps: int = 36,
    supervisor_navigate_repeat: int = 2,
    supervisor_navigate_stall: int = 5,
    enable_supervisor_noop_navigate: bool = False,
    enable_supervisor_candidate_queue: bool = True,
    supervisor_candidate_ttl_steps: int = 24,
    enable_supervisor_structured_candidates: bool = True,
    supervisor_structured_max_candidates: int = 4,
) -> dict[str, str]:
    info = AUTS[aut_name]
    env = dict(os.environ)
    env["AUT_NAME"] = aut_name
    env["AUT_PORT"] = str(info["port"])
    env["AUT_HOST"] = "localhost"
    env["CONTAINER_NAME"] = info["container"]
    env["AUT_IMAGE"] = info["image"]
    env["AUT_COMPOSE_FILE"] = str(SCRIPT_DIR / info["compose"])
    env["AUT_COMPOSE_PROJECT_NAME"] = compose_project_name(aut_name)
    env["AUT_BUILD_ON_START"] = "1" if info.get("build_on_start") else "0"
    env["SKIP_AUT_STARTUP"] = "1"
    env["AUT_ROOT_URL"] = info.get("root_url", f"http://localhost:{info['port']}/")
    env["AUT_HEALTHCHECK_URL"] = info["health"]
    env["TIMEOUT_MIN"] = str(rule_min + planning_min + deep_min)
    env["MAX_STEPS"] = str(max_steps)
    env["MAX_AGENT_STEPS"] = str(max_steps)
    env["PRE_DEEP_LOGIC_SECONDS"] = str(planning_min * 60)
    env["DEEP_AUDIT_SECONDS"] = str(deep_min * 60)
    env["ENABLE_PRE_DEEP_LOGIC"] = "1" if planning_min > 0 else "0"
    env["ENABLE_DEPTH_PROBE_TOOL"] = "1" if enable_depth_probe_tool else "0"
    env["DEPTH_PROBE_BUDGET_SECONDS"] = str(max(0, depth_probe_budget_min) * 60)
    env["DEPTH_PROBE_GLOBAL_BUDGET_SECONDS"] = str(max(0, depth_probe_global_budget_min) * 60)
    env["DEPTH_PROBE_MAX_CALLS"] = str(depth_probe_max_calls)
    env["DEPTH_PROBE_MIN_STALL_STEPS"] = str(depth_probe_min_stall_steps)
    env["DEPTH_PROBE_MIN_SCORE"] = str(depth_probe_min_score)
    env["DEPTH_PROBE_MIN_GAIN"] = str(depth_probe_min_gain)
    env["DEPTH_PROBE_COOLDOWN_STEPS"] = str(depth_probe_cooldown_steps)
    env["DEPTH_PROBE_FAILED_COOLDOWN_STEPS"] = str(depth_probe_failed_cooldown_steps)
    env["DEPTH_PROBE_GATE_MODE"] = str(depth_probe_gate_mode)
    env["ENABLE_VERIFIED_PROBE"] = "1" if enable_verified_probe else "0"
    env["VERIFIED_PROBE_BUDGET_SECONDS"] = str(verified_probe_budget_sec)
    env["VERIFIED_PROBE_MICRO_DEEP_SECONDS"] = str(verified_probe_micro_deep_sec)
    env["VERIFIED_PROBE_MAX_GLOBAL"] = str(verified_probe_max_global)
    env["VERIFIED_PROBE_MAX_PER_FAMILY"] = str(verified_probe_max_per_family)
    env["VERIFIED_PROBE_SUCCESS_MIN_SIGNAL"] = str(verified_probe_success_min_signal)
    env["VERIFIED_PROBE_FAILURE_COOLDOWN_STEPS"] = str(verified_probe_failure_cooldown_steps)
    env["VERIFIED_PROBE_ENABLE_SCOUT"] = "1" if verified_probe_enable_scout else "0"
    env["VERIFIED_PROBE_SCOUT_MIN_CANDIDATE_SCORE"] = str(verified_probe_scout_min_candidate_score)
    env["VERIFIED_PROBE_SCOUT_MIN_SIGNAL"] = str(verified_probe_scout_min_signal)
    env["VERIFIED_PROBE_PROMOTE_TO_DEPTH"] = "1" if verified_probe_promote_to_depth else "0"
    env["VERIFIED_PROBE_PROMOTE_MIN_GAIN"] = str(verified_probe_promote_min_gain)
    env["VERIFIED_PROBE_PROMOTE_DEPTH_SECONDS"] = str(verified_probe_promote_depth_sec)
    env["FRONTIER_PRIORITY_EARLY_SECONDS"] = str(max(0, frontier_priority_early_min) * 60)
    env["FRONTIER_PRIORITY_EARLY_STEPS"] = str(max(0, frontier_priority_early_steps))
    env["FRONTIER_PRIORITY_STALL_STEPS"] = str(max(1, frontier_priority_stall_steps))
    env["FRONTIER_PRIORITY_COOLDOWN_STEPS"] = str(max(0, frontier_priority_cooldown_steps))
    env["WORKFLOW_OPPORTUNITY_MIN_STALL_STEPS"] = str(max(1, workflow_opportunity_min_stall_steps))
    env["WORKFLOW_OPPORTUNITY_MIN_ELAPSED_SECONDS"] = str(max(0, workflow_opportunity_min_elapsed_seconds))
    env["WORKFLOW_OPPORTUNITY_OUTCOME_WINDOW_STEPS"] = str(max(1, workflow_opportunity_outcome_window_steps))
    env["WORKFLOW_OPPORTUNITY_NO_GAIN_COOLDOWN_STEPS"] = str(max(0, workflow_opportunity_no_gain_cooldown_steps))
    env["ENABLE_ROLE_CYCLE_EXPLORATION"] = "1" if enable_role_cycle_exploration else "0"
    env["ROLE_CYCLE_MODE"] = str(role_cycle_mode or "admin_first")
    env["ROLE_CYCLE_ROLES"] = str(role_cycle_roles or "account")
    env["ROLE_CYCLE_MIN_STEP"] = str(max(0, role_cycle_min_step))
    env["ROLE_CYCLE_MIN_STALL_STEPS"] = str(max(0, role_cycle_min_stall_steps))
    env["ROLE_CYCLE_MIN_ELAPSED_SECONDS"] = str(max(0, role_cycle_min_elapsed_seconds))
    env["ROLE_CYCLE_MAX_SWITCHES"] = str(max(0, role_cycle_max_switches))
    env["ROLE_CYCLE_ADMIN_FIRST_TASK_SECONDS"] = str(max(0, role_cycle_admin_first_task_seconds))
    env["ENABLE_SUPERVISOR_TOOL"] = "1" if enable_supervisor_tool else "0"
    env["SUPERVISOR_MIN_STALL_STEPS"] = str(supervisor_min_stall_steps)
    env["SUPERVISOR_MAX_CALLS"] = str(supervisor_max_calls)
    env["SUPERVISOR_MIN_CONFIDENCE"] = str(supervisor_min_confidence)
    env["SUPERVISOR_COOLDOWN_STEPS"] = str(supervisor_cooldown_steps)
    env["ENABLE_SUPERVISOR_STRICT_VERDICT"] = "1" if enable_supervisor_strict_verdict else "0"
    env["ENABLE_SUPERVISOR_RECOVERY_POLICY"] = "1" if enable_supervisor_recovery_policy else "0"
    env["ENABLE_SUPERVISOR_LLM_ESCALATION"] = "1" if enable_supervisor_llm_escalation else "0"
    env["ENABLE_SUPERVISOR_RECOVERY_NAVIGATE"] = "1" if enable_supervisor_recovery_navigate else "0"
    env["ENABLE_SUPERVISOR_NOOP_NAVIGATE"] = "1" if enable_supervisor_noop_navigate else "0"
    env["ENABLE_SUPERVISOR_CANDIDATE_QUEUE"] = "1" if enable_supervisor_candidate_queue else "0"
    env["SUPERVISOR_CANDIDATE_TTL_STEPS"] = str(supervisor_candidate_ttl_steps)
    env["ENABLE_SUPERVISOR_STRUCTURED_CANDIDATES"] = "1" if enable_supervisor_structured_candidates else "0"
    env["SUPERVISOR_STRUCTURED_MAX_CANDIDATES"] = str(supervisor_structured_max_candidates)
    env["SUPERVISOR_ESCALATE_REPEAT"] = str(supervisor_escalate_repeat)
    env["SUPERVISOR_RECOVERY_COOLDOWN_STEPS"] = str(supervisor_recovery_cooldown_steps)
    env["SUPERVISOR_NAVIGATE_REPEAT"] = str(supervisor_navigate_repeat)
    env["SUPERVISOR_NAVIGATE_STALL"] = str(supervisor_navigate_stall)
    apply_registry_env(
        env,
        supervisor_registry_overrides(
            enable_supervisor_tool=enable_supervisor_tool,
            enable_supervisor_strict_verdict=enable_supervisor_strict_verdict,
            enable_supervisor_recovery_policy=enable_supervisor_recovery_policy,
            enable_supervisor_llm_escalation=enable_supervisor_llm_escalation,
            enable_supervisor_recovery_navigate=enable_supervisor_recovery_navigate,
            enable_supervisor_noop_navigate=enable_supervisor_noop_navigate,
            enable_supervisor_candidate_queue=enable_supervisor_candidate_queue,
            supervisor_candidate_ttl_steps=supervisor_candidate_ttl_steps,
            enable_supervisor_structured_candidates=enable_supervisor_structured_candidates,
            supervisor_structured_max_candidates=supervisor_structured_max_candidates,
            supervisor_escalate_repeat=supervisor_escalate_repeat,
            supervisor_recovery_cooldown_steps=supervisor_recovery_cooldown_steps,
            supervisor_navigate_repeat=supervisor_navigate_repeat,
            supervisor_navigate_stall=supervisor_navigate_stall,
        ),
    )
    env["AUT_STARTUP_TIMEOUT_SEC"] = env.get("AUT_STARTUP_TIMEOUT_SEC", "300")
    env["PARALLEL_SAFE"] = "1"
    env["RESULTS_ALIAS_SCOPE"] = "aut"
    env["AUT_COVERAGE_TOOL"] = str(info.get("coverage_tool", ""))
    env["AUT_COVERAGE_SCOPE"] = str(info.get("coverage_scope", "full-app"))
    env["AUT_COVERAGE_SERVER_SOURCE_EXCLUDE"] = str(info.get("coverage_server_source_exclude", ""))
    env["AUT_COVERAGE_EXPERIMENTAL"] = "1" if info.get("coverage_experimental") else "0"
    env["AUT_BENCHMARK_COMPARABLE"] = "1" if info.get("benchmark_comparable", True) else "0"
    env["DISABLE_AUTO_COVERAGE_DETECTION"] = "1" if info.get("coverage_experimental") else "0"

    if "coverage_port" in info and not info.get("coverage_experimental"):
        env["ISTANBUL_COVERAGE_URL"] = f"http://localhost:{info['coverage_port']}"
    auth_bootstrap = info.get("auth_bootstrap")
    if auth_bootstrap:
        env["AUTH_BOOTSTRAP_USERNAME"] = auth_bootstrap["username"]
        env["AUTH_BOOTSTRAP_PASSWORD"] = auth_bootstrap["password"]
        env["AUTH_BOOTSTRAP_STATE_FILE"] = f"/tmp/aiguide_auth_bootstrap_{aut_name}.env"
        auth_bootstrap_script = str(auth_bootstrap.get("script") or "").strip()
        if auth_bootstrap_script:
            env["AUTH_BOOTSTRAP_SCRIPT"] = str(SCRIPT_DIR / auth_bootstrap_script)
        if info.get("auth_bootstrap_after_reset"):
            env["AUTH_BOOTSTRAP_AFTER_RESET"] = "1"
    if aut_name == "gadael":
        env.setdefault("ENABLE_GADAEL_DOMAIN_BOOTSTRAP", "1")
    auth_bootstrap_enabled = bool(auth_bootstrap) and env.get("ENABLE_AUTH_BOOTSTRAP", "0") == "1"
    if auth_bootstrap_enabled:
        env["ENABLE_SELF_BOOTSTRAP"] = "0"
        env.pop("SELF_BOOTSTRAP_URLS", None)
    elif info.get("self_bootstrap_urls"):
        env["SELF_BOOTSTRAP_URLS"] = ",".join(info["self_bootstrap_urls"])

    for key, value in GUI_ALWAYS_ON.items():
        env[key] = value
    env["LLM_MODEL"] = str(llm_model).strip() or str(GUI_ALWAYS_ON.get("LLM_MODEL", "gpt-4o"))

    for env_var, _label, _default in GUI_FEATURES:
        env[env_var] = "1" if feature_flags.get(env_var, False) else "0"

    if (
        aut_name == "gadael"
        and env.get("ENABLE_ROLE_VALUE_SWITCHING") == "1"
        and env.get("ENABLE_ROLE_CYCLE_EXPLORATION") == "1"
    ):
        if env.get("ROLE_CYCLE_ROLES", "account").strip() == "account":
            env["ROLE_CYCLE_ROLES"] = "account,admin"
        if env.get("ROLE_CYCLE_MAX_SWITCHES", "1").strip() == "1":
            env["ROLE_CYCLE_MAX_SWITCHES"] = "0"
        env["ENABLE_ROLE_BLOCKED_DONE_RECOVERY"] = "1"
        env["ROLE_BLOCKED_FRONTIER_SWITCH_MIN"] = "5"
        env["ROLE_CYCLE_MIN_ELAPSED_SECONDS"] = "300"
        env["ROLE_CYCLE_MIN_DWELL_STEPS"] = "35"
        env["BDD_WORKFLOW_NO_GAIN_COOLDOWN_STEPS"] = "120"
        env["WORKFLOW_OPPORTUNITY_NO_GAIN_COOLDOWN_STEPS"] = "120"
        env["STUCK_VIRTUAL_ROLE_WINDOW_MIN_ELAPSED_SECONDS"] = "720"
        env["STUCK_VIRTUAL_ROLE_WINDOW_MIN_STALL_STEPS"] = "6"
        env["STUCK_VIRTUAL_ROLE_WINDOW_BUDGET_SECONDS"] = "180"
        env["STUCK_VIRTUAL_ROLE_WINDOW_STOP_ON_NO_GAIN"] = "1"
        env.setdefault("CAPTURE_STEP_SCREENSHOTS", "0")
        env.setdefault("STEP_SCREENSHOT_EVERY_N", "8")
        env.setdefault("OBSERVE_NETWORKIDLE_TIMEOUT_MS", "1200")
        env.setdefault("OBSERVE_DOMCONTENTLOADED_TIMEOUT_MS", "1200")
        env.setdefault("ENABLE_MEMORY_GUARD", "1")
        env.setdefault("MEMORY_GUARD_TREE_RSS_MB", "2200")
        env.setdefault("MEMORY_GUARD_HARD_TREE_RSS_MB", "2600")
        env.setdefault("MEMORY_GUARD_MIN_ELAPSED_SECONDS", "45")
        env.setdefault("MEMORY_GUARD_CHECK_EVERY_STEPS", "1")
        env.setdefault("MEMORY_GUARD_REBUILD_COOLDOWN_STEPS", "4")
        # NOTE: rebuild budget (MEMORY_GUARD_MAX_REBUILDS) and the Chromium
        # low-memory flags (BROWSER_LOW_MEMORY / BROWSER_V8_MAX_OLD_SPACE_MB) are
        # AUT-agnostic policy and now live as global defaults in main.py — do not
        # re-pin them per-AUT here. Only the RSS *ceiling* above is Gadael-specific.
        env.setdefault("HISTORY_TRIM_EVERY_STEPS", "1")
        env.setdefault("STRUCTURED_OBSERVER_MAX_ELEMENTS", "60")
        env.setdefault("BROWSER_HTML_SCOPE", "body")
        env.setdefault("BROWSER_HTML_COMPACT", "1")
        env.setdefault("BROWSER_HTML_MAX_CHARS", "200000")
        env.setdefault("SNAPSHOT_VISIBLE_TEXT_MAX_CHARS", "12000")

    if env.get("ENABLE_STATE_TRANSITION_AWARENESS") == "1":
        env.setdefault("STATE_TRANSITION_STRICT_VERIFY", "1")
        env.setdefault("STATE_TRANSITION_REVISIT_ATTEMPTS", "8")
        env.setdefault("WORKFLOW_TODO_MAX_ATTEMPTS", "6")
    if env.get("ENABLE_RESOURCE_DEPENDENCY_CHAINS") == "1":
        env["ENABLE_STATE_TRANSITION_AWARENESS"] = "1"
        env["STATE_TRANSITION_STRICT_VERIFY"] = "1"
        env["STATE_TRANSITION_REVISIT_ATTEMPTS"] = "4"
        env["STATE_TRANSITION_REQUIRE_COVERAGE_OR_URL"] = "1"
        env["WORKFLOW_TODO_MAX_ATTEMPTS"] = "4"
        env.setdefault("RESOURCE_CHAIN_MIN_STEP", "120")
        env.setdefault("RESOURCE_CHAIN_MIN_STALL_STEPS", "8")

    if auth_bootstrap and env.get("ENABLE_AUTH_BOOTSTRAP", "0") == "1":
        env["ENABLE_SELF_BOOTSTRAP"] = "0"
        env.pop("SELF_BOOTSTRAP_URLS", None)

    if feature_flags.get("HEADED_MODE"):
        env["HEADED_MODE"] = "1"
        env["PLAYWRIGHT_HEADLESS"] = "0"
        env["PLAYWRIGHT_SLOW_MO"] = str(slow_mo)
    else:
        env["HEADED_MODE"] = "0"
        env["PLAYWRIGHT_HEADLESS"] = "1"
        env["PLAYWRIGHT_SLOW_MO"] = "0"

    env["PYTHON_BIN"] = resolve_python_bin(SCRIPT_DIR)

    key_file = resolve_key_file(SCRIPT_DIR)
    if key_file is not None:
        try:
            result = subprocess.run(
                ["bash", "-c", f"source {key_file} && env"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            for line in result.stdout.splitlines():
                if "=" in line:
                    key, _, value = line.partition("=")
                    if "API_KEY" in key:
                        env[key] = value
        except Exception:
            pass

    # A model-specific key sourced from key.sh takes PRECEDENCE over an inherited
    # OPENAI_API_KEY: the launcher does os.environ.copy(), so a stale key left in the
    # starting shell (run_full_on.sh, a prior export) would otherwise shadow the fresh
    # key.sh value and every LLM call 401s (the 07-07 contamination — 750-1195 401s per
    # run). Prefer the key matching LLM_MODEL, then any named candidate, then the raw var.
    _model = str(env.get("LLM_MODEL", "") or "").strip().lower()
    _model_slug = re.sub(r"[^a-z0-9]+", "_", _model).strip("_")
    _candidates = []
    if _model_slug:
        _candidates.append(f"OPENAI_API_KEY_{_model_slug}")
    _candidates += ["OPENAI_API_KEY_gpt_4o_mini", "OPENAI_API_KEY_gpt_4o", "OPENAI_API_KEY_gpt_5_mini"]
    for candidate in _candidates:
        if env.get(candidate):
            env["OPENAI_API_KEY"] = env[candidate]
            break

    return env


def build_run_spec_for_aut(
    *,
    aut_name: str,
    env: dict[str, str],
    profile: str,
) -> dict[str, Any]:
    # Non-ablation AUTs (parabank, agilefant, realworld, 4gaboards) run via
    # run_aiguide_python.sh — they do NOT go through run_ablation.sh, so the
    # online-attention LLM env (planning + value escalation + attention audit) that
    # run_ablation.sh sets must be applied here too. Without this, the key loads but
    # no LLM flag is on, so the backend never initialises (planning/Phase 2 no-op).
    env = dict(env)
    if profile in ("online-attention", "online-attention-broad",
                   "online-attention-broad+role", "online-attention-broad+config",
                   "online-attention-broad+auto", "full-llm"):
        env.setdefault("LLM_PLANNING", "1")
        env.setdefault("ENABLE_ONLINE_ATTENTION_AUDIT", "1")
        env.setdefault("ENABLE_LLM_VALUE_ESCALATION", "1")
        _broad = profile in ("online-attention-broad", "online-attention-broad+role",
                             "online-attention-broad+config", "online-attention-broad+auto")
        _role = profile == "online-attention-broad+role"
        _config = profile == "online-attention-broad+config"
        _auto = profile == "online-attention-broad+auto"
        # Form-focus split (for A/B experiments): 'online-attention' keeps the form-
        # dwelling submit guards; the '-broad' variants (or FORM_FOCUS=0) drop them so
        # the agent explores broadly instead of grinding forms. Form-focus = the stuck-form
        # / large-form-first submit guards (linger-and-retry). The registration window and
        # coverage-aware saturation stay in ALL (registration covers createCustomer;
        # saturation CAPS form flooding — anti-focus, always wanted).
        _form_focus = (
            not _broad
            and str(env.get("FORM_FOCUS", "1")).strip().lower() not in ("0", "false", "no", "off")
        )
        env["FORM_FOCUS"] = "1" if _form_focus else "0"
        # Role cycling generalized beyond gadael ONLY for the '+role' variant, so
        # 'online-attention-broad' vs 'online-attention-broad+role' is a clean A/B on
        # whether the registered-CUSTOMER → pre-existing-ADMIN switch (a strong refresh +
        # a second role's code) breaks the single-role plateau.
        if _role:
            env.setdefault("ROLE_CYCLE_GENERAL", "1")
        # Config-mode-switch ONLY for the '+config' variant: a committed enum-value delta
        # on admin.htm (loanProcessor local/JMS/WS, accessMode SOAP/REST/JDBC) swaps in a
        # PARALLEL IMPLEMENTATION STACK, so re-running billpay/transfer/loan under the new
        # mode covers different backend code. Generic detection (symbolic enum delta, not
        # entity-id); the payoff is concentrated on parabank (an enterprise-pattern demo).
        # A/B '-broad' vs '-broad+config' to isolate that lever.
        if _config:
            env.setdefault("CONFIG_SWITCH_RESATURATION", "1")
        # '+auto': the AGENTIC merge — the agent detects at a stall whether to sweep a
        # config mode-selector or switch role, from the affordances it has actually seen
        # (no per-AUT flag pre-deciding). Both underlying reactions are enabled so the
        # chosen lever can fire; parabank naturally hits config, agilefant role.
        if _auto:
            env.setdefault("AGENTIC_LEVERS", "1")
            env.setdefault("CONFIG_SWITCH_RESATURATION", "1")
            env.setdefault("ROLE_CYCLE_GENERAL", "1")
        # State-change replay: after a resource create/edit (form OR widget) changes
        # world state, re-visit previously-seen pages whose rendered state evolved —
        # the deliberate, evidence-gated (coverage + ui_hash change-detection) form of
        # the accidental browser-rebuild coverage boost. Gated by the state-transition
        # subsystem, so it must be enabled here (default off otherwise).
        # Force (not setdefault): ENABLE_STATE_TRANSITION_AWARENESS is pre-seeded to "0"
        # by the GUI feature-flag defaults, so setdefault would no-op and leave the
        # replay subsystem gated off. The online-attention profile explicitly wants it on.
        # Bisection override: the profile forces these on, but an explicit env value
        # ("0"/"1") passed by the caller wins, so a regression-hunt run can strip them
        # without a source edit (e.g. ENABLE_STATE_TRANSITION_AWARENESS=0 ...).
        def _force(key: str, on: str = "1") -> None:
            v = str(env.get(key, "")).strip().lower()
            env[key] = "0" if v in ("0", "false", "no", "off") else ("1" if v in ("1", "true", "yes", "on") else on)
        # Regression hunt (07-08, LLM-alive): the EVENT-DRIVEN mid-run replay cost ~2 pts
        # (it re-queued visited pages after every write, stealing early-exploration steps),
        # so state-transition awareness + mid-run replay default OFF. Replay instead runs
        # as a fixed END-OF-RUN sweep (STATE_CHANGE_REPLAY_ENDGAME) — no mid-run cost, and
        # apps with state-dependent rendering (agilefant) still get the harvest.
        _force("ENABLE_STATE_TRANSITION_AWARENESS", on="0")
        _force("STATE_CHANGE_REPLAY", on="0")
        env.setdefault("STATE_CHANGE_REPLAY_ENDGAME", "1")
        # Pre-login registration window: ON in BOTH variants (createCustomer + validation
        # branches a direct login skips are worth covering regardless of form focus).
        # The startgame mirror of the endgame replay/harvest.
        env.setdefault("REGISTER_WINDOW", "1")
        env.setdefault("REGISTER_WINDOW_MIN", "3")
        # Form focus = the stuck-form / large-form-first submit guards, which make the
        # agent linger on and RETRY forms. The broad variant drops just these (overrides
        # make_common_env); the registration window above stays in both.
        if not _form_focus:
            env["ENABLE_STUCK_FORM_SUBMIT_GUARD"] = "0"
            env["ENABLE_LARGE_FORM_SUBMIT_FIRST"] = "0"
        # Graceful context refresh, SPARSE tuning. Measured yield is +0.5–1.5 per
        # refresh (fresh render of evolved state) — worth having, but frequent
        # refreshes bleed the step budget on re-logins. Schedule only after the world
        # is rich and space them widely; the endgame harvest still collects the final
        # stretch. (The +12 "rebuild boosts" of the 36% runs turned out to be AUT
        # server restarts — ERR_CONNECTION_REFUSED in both — executing lifecycle
        # init/destroy code, NOT something a browser-side refresh can reproduce.)
        env["STATE_CHANGE_CONTEXT_REFRESH"] = "1"
        # Endgame-only: mid-run refreshes are net-negative (re-login churn cost the
        # 1250 run ~3 points vs the refresh-free 31.5 baseline). Keep just the single
        # end-of-run harvest, which re-renders the richest state for free. After its
        # re-login the agent re-lands on the first post-login page (parabank overview =
        # the full account list) so the harvest actually hits the evolved render.
        env.setdefault("CONTEXT_REFRESH_ENDGAME_ONLY", "1")
        env.setdefault("CONTEXT_REFRESH_MIN_ELAPSED_SEC", "300")
        # Coverage-aware write saturation, ON by default (07-08 regression hunt, LLM
        # alive): once commit detection was fixed, the agent flooded on redundant writes
        # (25× createAccount, 0 new lines each, spawning detail-page churn) and pace fell
        # 28→23. Saturation retires a form only after WRITE_SATURATION_LIMIT consecutive
        # commits add NO coverage — parabank's 2nd createAccount saturates, agilefant's
        # still-productive story-create does not (coverage-aware, not a raw count → no
        # per-AUT tuning). This recovered parabank to 28.9%@17min (= the 31.5 baseline
        # pace). Earlier "saturation net-negative" verdict was from LLM-dead (401) runs.
        env.setdefault("WRITE_SATURATION_GATE", "1")
        # INPUT_DIVERSITY / CONFIG_SWITCH stay OFF: their measured yield never beat the
        # step cost. Implemented + opt-in via env for targeted experiments.
        env.setdefault("INPUT_DIVERSITY", "0")
        env.setdefault("CONFIG_SWITCH_RESATURATION", "0")
        if profile == "full-llm":
            # 2x2 combined cell: keep online-attention's audit + state-change replay,
            # and ADD the aligned-planning targeted task window on top — but keep BOTH
            # hooks purely online/conditional (force TIMED_FALLBACK off) so full-llm
            # does not become accidentally phased and confound the 2x2.
            env.setdefault("ENABLE_TARGETED_OPPORTUNITY_TRIGGER", "1")
            env.setdefault("TARGETED_OPPORTUNITY_WORKFLOW_GATE", "1")
            env.setdefault("ENABLE_TARGETED_TASK_FILTER", "1")
            env.setdefault("TARGETED_REJECT_NAV_TASKS", "1")
            env.setdefault("ENABLE_TARGETED_LIVE_MICRO_PLANNER", "1")
            env.setdefault("ENABLE_TARGETED_MICRO_REPAIR", "1")
            env["TARGETED_OPPORTUNITY_TIMED_FALLBACK"] = "0"
    elif profile == "aligned-planning":
        env.setdefault("LLM_PLANNING", "1")
        env.setdefault("ENABLE_LLM_VALUE_ESCALATION", "1")
    if aut_name in _ABLATION_AUTS and profile != "custom":
        cmd = ["bash", "-c", f"cd {SCRIPT_DIR} && bash run_ablation.sh {aut_name} {profile}"]
        return {"aut": aut_name, "env": env, "cmd": cmd}

    info = AUTS[aut_name]
    compose_file = str(SCRIPT_DIR / info["compose"])
    compose_project = env.get("AUT_COMPOSE_PROJECT_NAME") or compose_project_name(aut_name)
    compose_up = "up -d --build" if info.get("build_on_start") else "up -d"
    pre_cmd = (
        f"echo '[ParallelLauncher] Cleaning {aut_name} compose state...'; "
        f"docker compose -p {compose_project} -f {compose_file} down -v --remove-orphans >/dev/null 2>&1 || true; "
        f"docker compose -f {compose_file} down -v --remove-orphans >/dev/null 2>&1 || true; "
        f"echo '[ParallelLauncher] Starting {aut_name} via docker-compose...'; "
        f"docker compose -p {compose_project} -f {compose_file} {compose_up}; "
        f"echo '[ParallelLauncher] Waiting for {aut_name} health check...'; "
        f"for i in $(seq 1 300); do "
        f"  curl -sf -o /dev/null {info['health']} && echo '[ParallelLauncher] {aut_name} ready' && break; "
        f"  sleep 1; "
        f"done; "
    )
    seed_cmd = info.get("seed_cmd", "")
    if seed_cmd:
        pre_cmd += seed_cmd
    auth_bootstrap = info.get("auth_bootstrap")
    auth_bootstrap_script = str(auth_bootstrap.get("script") or "").strip() if auth_bootstrap else ""
    if auth_bootstrap_script and env.get("ENABLE_AUTH_BOOTSTRAP", "0") == "1":
        pre_cmd += (
            f"bash {SCRIPT_DIR / auth_bootstrap['script']}; "
            "if [ -n \"${AUTH_BOOTSTRAP_STATE_FILE:-}\" ] && [ -f \"${AUTH_BOOTSTRAP_STATE_FILE}\" ]; then "
            "set -a; . \"${AUTH_BOOTSTRAP_STATE_FILE}\"; set +a; "
            "fi; "
        )
    if (
        aut_name == "gadael"
        and env.get("ENABLE_AUTH_BOOTSTRAP", "0") == "1"
        and env.get("ENABLE_GADAEL_DOMAIN_BOOTSTRAP", "1") == "1"
    ):
        pre_cmd += (
            f"GADAEL_BASE_URL={info['health']} "
            f"${{PYTHON_BIN:-python3}} {SCRIPT_DIR / 'scripts/gadael_domain_bootstrap.py'}; "
        )
    cmd = ["bash", "-c", pre_cmd + f"cd {SCRIPT_DIR} && bash run_aiguide_python.sh"]
    return {"aut": aut_name, "env": env, "cmd": cmd}
