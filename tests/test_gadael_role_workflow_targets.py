from types import SimpleNamespace
from collections import deque

from aiguide_standalone.main import (
    _append_streamed_runtime_history,
    _auth_collapse_scope_memory_pressure_active,
    _is_auth_collapse_scope_stable_hub_route,
    _maybe_escape_auth_collapse_scope_pressure,
    _maybe_apply_auth_collapse_scope_escape_after_reauth,
    _derive_plateau_workflow_targets,
    _maybe_handoff_productive_login_wall,
    _maybe_restore_login_form_for_protected_auth_collapse,
    _normalize_aut_false_login_form,
    _preferred_reauth_credentials,
    _maybe_gadael_home_deterministic_breakout,
    _maybe_escape_gadael_role_scope_drift,
    _maybe_record_admin_stuck_virtual_role_task,
    _prime_plateau_workflow_targets,
    _pending_stuck_virtual_role_tasks,
    _record_auth_collapse_scope_login_wall,
    _record_workflow_success_reflection,
    _release_streamed_runtime_histories,
    _record_state_transition_after_submit,
    _role_allows_navigation,
    _maybe_switch_for_role_blocked_frontier,
    _should_force_stuck_form_submit,
    _remember_role_blocked_idle_frontier,
    _role_cycle_available_roles,
    _score_role_switch_value,
    _run_deterministic_history_rescue,
    _stuck_virtual_role_commit_hint,
    _stuck_virtual_role_field_hint,
    _stuck_virtual_role_task_budget,
    _stuck_virtual_role_window_outcome_policy,
    _workflow_todo_status_counts,
    _workflow_todo_requeue_pending,
    _workflow_todo_verify,
    _maybe_run_role_cycle_exploration,
    _role_cycle_activate_preserved_target,
)
from aiguide_standalone.strategies.targeted_planning import _ground_task_action, _stuck_virtual_role_tasks
from aiguide_standalone.strategies.exploration import _filter_idle_elements
from agent_framework import FormField, PageType, Perception

import pytest


@pytest.fixture(autouse=True)
def _enable_aut_specific_behavior(monkeypatch):
    """Application-named routines are off by default (see
    main._aut_specific_behavior_enabled). This module exercises them as the
    measurable upper bound, so it opts in explicitly; the reported baseline
    configuration must never have them on."""
    monkeypatch.setenv("ENABLE_AUT_SPECIFIC_RECIPES", "1")


def _ctx(role="account"):
    return SimpleNamespace(
        aut_name="gadael",
        aut_url="http://localhost:3201",
        enable_role_cycle_exploration=True,
        _current_role=role,
        _current_step=100,
        _coverage_stall_count=20,
        enable_plateau_workflow_targets=True,
        _plateau_workflow_min_stall_steps=8,
        _plateau_workflow_cooldown_steps=90,
        _plateau_workflow_injections={},
        _plateau_workflow_last={},
        _knowledge_routes=set(),
        _blacklisted_page_families={},
        _visited_links=set(),
        _bfs_tier1=deque(),
        _bfs_tier2=deque(),
        _bfs_tier3=deque(),
        _workflow_reflections=[],
        _workflow_reflection_last={},
        _workflow_todos=[],
        _workflow_todo_last={},
        _workflow_todo_max_attempts=4,
        enable_workflow_success_reflection=True,
        enable_workflow_todo_ledger=True,
        enable_state_transition_awareness=True,
        enable_resource_dependency_chains=False,
        enable_action_failure_memory=True,
        enable_similarity_route_throttling=True,
        enable_actionability_aware_exploration=True,
        _action_failure_count={},
        _action_failure_family_count={},
        _action_failure_cooldowns={},
        _similarity_route_streaks={},
        _similarity_route_cooldowns={},
        _actionability_family_hits={},
        _actionability_family_cooldowns={},
        _state_transitions=[],
        _state_transition_last={},
        _state_transition_revisit_attempts=8,
        _state_transition_strict_verify=True,
        _state_transition_require_coverage_or_url=False,
        _resource_chain_min_step=120,
        _resource_chain_min_stall_steps=8,
        enable_role_value_switching=True,
        enable_role_blocked_done_recovery=True,
        _role_blocked_frontier_last={},
        _role_blocked_frontier_targets={},
        _role_blocked_frontier_history=[],
        _role_blocked_frontier_history_limit=48,
        _role_blocked_frontier_scope_url_cap=6,
        _role_blocked_frontier_switch_min=2,
        _role_switch_guard_window={},
        _role_switch_guard_last={},
        _role_switch_guard_scopes={},
        _role_switch_guard_history=[],
        _role_switch_guard_min_steps=6,
        _role_switch_guard_cooldown_steps=18,
        _role_switch_guard_min_line_gain=0.15,
        _role_switch_guard_min_branch_gain=0.1,
        enable_stuck_virtual_role_tasks=True,
        enable_vault_credentials=True,
        _role_cycle_roles=["account"],
        _role_cycle_min_step=80,
        _role_cycle_min_stall_steps=5,
        _role_cycle_min_elapsed_seconds=180,
        _role_cycle_min_dwell_steps=0,
        _role_cycle_max_switches=1,
        _role_cycle_switches=0,
        _role_cycle_last_step=-999,
        _frontier_followup_window={},
        _frontier_followup_window_steps=4,
        _family_local_focus={},
        _family_local_suppressed={},
        _roles_explored=set(),
        _role_cycle_mode="stall",
        _role_cycle_last={},
        _role_switch_value_threshold=5.0,
        _stuck_virtual_role_min_stall_steps=7,
        _stuck_virtual_role_max_tasks=16,
        _stuck_virtual_role_window_min_elapsed_seconds=1800,
        _stuck_virtual_role_window_min_stall_steps=8,
        _stuck_virtual_role_window_budget_seconds=240,
        _stuck_virtual_role_window_executed=False,
        _stuck_virtual_role_window_stop_on_no_gain=True,
        _stuck_virtual_role_no_gain_policy="soft_block",
        _stuck_virtual_role_window_summary={},
        _stuck_virtual_role_window_policy_last={},
        _deterministic_history_rescue_last={},
        _deterministic_history_rescue_history=[],
        _stuck_virtual_role_memory=[],
        _stuck_virtual_role_seen={},
        _stuck_virtual_role_last={},
        _role_switch_value_history=[],
        _role_switch_value_last={},
        results_dir=None,
        vault=SimpleNamespace(list_roles=lambda _aut: ["admin", "account"]),
        runtime=SimpleNamespace(
            site_map=SimpleNamespace(
                states={
                    "admin": SimpleNamespace(
                        url="http://localhost:3201/#/admin/requests",
                        elements=[SimpleNamespace(element_type="select")],
                        is_virtual=False,
                    ),
                    "account": SimpleNamespace(
                        url="http://localhost:3201/#/account/requests/absence-edit",
                        elements=[SimpleNamespace(element_type="input")],
                        is_virtual=False,
                    ),
                }
            ),
            blackbox_coverage_tracker=SimpleNamespace(
                current_line_pct=lambda: 10.0,
                current_branch_pct=lambda: 5.0,
            ),
        ),
    )


def test_gadael_account_role_blocks_admin_routes():
    ctx = _ctx(role="account")

    assert _role_allows_navigation(ctx, "http://localhost:3201/#/account/requests")
    assert not _role_allows_navigation(ctx, "http://localhost:3201/#/admin/requests")


def test_gadael_admin_role_blocks_account_routes():
    ctx = _ctx(role="primary")

    assert _role_allows_navigation(ctx, "http://localhost:3201/#/admin/requests")
    assert not _role_allows_navigation(ctx, "http://localhost:3201/#/account/requests")


def test_role_blocked_frontier_boosts_role_value_score():
    ctx = _ctx(role="account")
    site_map = SimpleNamespace(
        states={
            "a": SimpleNamespace(url="http://localhost:3201/#/admin/rights"),
            "b": SimpleNamespace(url="http://localhost:3201/#/admin/right-edit"),
            "c": SimpleNamespace(url="http://localhost:3201/#/account/requests"),
        }
    )
    all_uninteracted = [
        ("a", SimpleNamespace(selector="#a")),
        ("b", SimpleNamespace(selector="#b")),
        ("c", SimpleNamespace(selector="#c")),
    ]

    summary = _remember_role_blocked_idle_frontier(ctx, site_map, all_uninteracted, source="test")
    score = _score_role_switch_value(ctx, "admin")

    assert summary["by_scope"]["admin"]["count"] == 2
    assert any(str(reason).startswith("role_blocked_frontier:2") for reason in score["reasons"])
    assert score["ready"] is True
    assert any(target["reason"] == "role_blocked_frontier" for target in score["targets"])


def test_role_blocked_frontier_summary_is_compact_and_deduped():
    ctx = _ctx(role="account")
    urls = [
        "http://localhost:3201/#/admin/reports",
        "http://localhost:3201/#/admin/reports?sort=desc",
        "http://localhost:3201/#/admin/users",
        "http://localhost:3201/#/admin/users/abc",
        "http://localhost:3201/#/admin/user-edit",
        "http://localhost:3201/#/admin/settings",
        "http://localhost:3201/#/admin/departments",
        "http://localhost:3201/#/admin/departments/xyz",
    ]

    first = _remember_role_blocked_idle_frontier(
        ctx,
        SimpleNamespace(states={str(i): SimpleNamespace(url=url) for i, url in enumerate(urls)}),
        [(str(i), SimpleNamespace(selector=f"#{i}")) for i, _url in enumerate(urls)],
        source="test_compact",
    )
    second = _remember_role_blocked_idle_frontier(
        ctx,
        SimpleNamespace(states={str(i): SimpleNamespace(url=url) for i, url in enumerate(urls)}),
        [(str(i), SimpleNamespace(selector=f"#{i}")) for i, _url in enumerate(urls)],
        source="test_compact",
    )

    assert first["by_scope"]["admin"]["count"] == len(urls)
    assert len(first["by_scope"]["admin"]["urls"]) <= ctx._role_blocked_frontier_scope_url_cap
    assert len(ctx._role_blocked_frontier_history) == 1
    assert second["by_scope"]["admin"]["urls"] == first["by_scope"]["admin"]["urls"]


def test_role_blocked_frontier_switch_guard_blocks_repeat_no_gain(monkeypatch):
    line = {"value": 10.0}
    branch = {"value": 5.0}
    ctx = _ctx(role="account")
    ctx._role_cycle_roles = ["account", "admin"]
    ctx.runtime.blackbox_coverage_tracker = SimpleNamespace(
        current_line_pct=lambda: line["value"],
        current_branch_pct=lambda: branch["value"],
    )
    site_map = SimpleNamespace(
        states={
            "a": SimpleNamespace(url="http://localhost:3201/#/admin/requests"),
            "b": SimpleNamespace(url="http://localhost:3201/#/admin/users"),
        }
    )
    all_uninteracted = [
        ("a", SimpleNamespace(selector="#a")),
        ("b", SimpleNamespace(selector="#b")),
    ]

    def fake_switch(switch_ctx, role, reason=""):
        switch_ctx._current_role = role
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    _remember_role_blocked_idle_frontier(ctx, site_map, all_uninteracted, source="test_guard")
    assert _maybe_switch_for_role_blocked_frontier(ctx, reason="test_guard") is True

    ctx._current_step += 8
    ctx._current_role = "account"
    _remember_role_blocked_idle_frontier(ctx, site_map, all_uninteracted, source="test_guard")

    blocked_score = _score_role_switch_value(ctx, "admin")
    assert "recent_switch_no_gain_cooldown:18" in blocked_score["reasons"]
    assert _maybe_switch_for_role_blocked_frontier(ctx, reason="test_guard") is False


def test_plateau_targets_are_role_aware_and_requeue_visited_workflows(monkeypatch):
    ctx = _ctx(role="account")
    visited = "http://localhost:3201#/account/requests/absence-edit"
    ctx._visited_links.add(visited)
    monkeypatch.setattr("aiguide_standalone.main._frontier_url_rank", lambda *_args, **_kwargs: 3.0)

    targets = _derive_plateau_workflow_targets(ctx, limit=8)

    assert targets
    assert all("/admin/" not in target for target in targets)
    assert any("/account/requests" in target for target in targets)

    injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:test")

    assert injected >= 1
    assert ctx._bfs_tier1
    assert visited not in ctx._visited_links


def test_gadael_home_breakout_queues_role_routes_and_navigates():
    ctx = _ctx(role="primary")
    navigations = []
    ctx.runtime.browser = SimpleNamespace(
        execute=lambda cmd: navigations.append(cmd),
        observe_state=lambda: {"url": "http://localhost:3201/#/home"},
    )
    ctx._graph_plan_context_latest = {"frontier_count": 0}

    injected = _maybe_gadael_home_deterministic_breakout(
        ctx,
        reason="test_home_breakout",
        immediate=True,
    )

    assert injected >= 1
    assert ctx._bfs_tier1
    assert getattr(ctx, "_gadael_home_breakout_last", {})["url"].endswith("#/admin/users")
    assert navigations
    assert getattr(ctx, "_gadael_home_breakout_last", {})["reason"] == "test_home_breakout"


def test_gadael_scope_guard_escapes_account_role_drift_to_admin_login():
    ctx = _ctx(role="account")
    calls = []
    ctx.runtime.browser = SimpleNamespace(execute=lambda cmd: calls.append(cmd))
    perception = SimpleNamespace(
        url="http://localhost:3201/#/admin/departments",
        page_type=PageType.LOGIN_FORM,
    )

    result = _maybe_escape_gadael_role_scope_drift(ctx, perception, reason="test")

    assert result == "CONTINUE"
    assert calls
    assert calls[0].params["url"].endswith("#/account/requests")
    event = getattr(ctx, "_gadael_role_scope_guard_last", {})
    assert event["current_scope"] == "account"
    assert event["route_scope"] == "admin"
    assert event["login_wall"] is True
    assert ctx._current_stage == "Gadael Role Scope Guard"


def test_productive_login_wall_handoff_reuses_recent_widget_source():
    ctx = _ctx(role="account")
    calls = []
    ctx.runtime.browser = SimpleNamespace(execute=lambda cmd: calls.append(cmd))
    ctx._workflow_widget_todos = [
        {
            "id": "wfw-12-2",
            "status": "needs_source_url",
            "created_step": 96,
            "updated_step": 99,
            "created_role": "account",
            "source_url": "http://localhost:3201#/account/requests",
            "selector": "button.absence",
            "text": "Absence request",
            "reason": "new_actionable_widget_after_workflow",
            "weight": 3.0,
            "expected_next": "modal_or_form_or_new_object",
            "attempts": 1,
        }
    ]
    perception = SimpleNamespace(
        url="http://localhost:3201/#/account/requests/absence-edit",
        page_type=PageType.LOGIN_FORM,
    )

    result = _maybe_handoff_productive_login_wall(ctx, perception, reason="test_login_wall")

    assert result == "CONTINUE"
    assert calls
    assert calls[0].params["url"].endswith("#/account/requests")
    event = getattr(ctx, "_productive_login_wall_handoff_last", {})
    assert event["source"] == "workflow_widget_todo_source"
    assert event["current_scope"] == "account"
    assert ctx._frontier_followup_window["target_family"] == "/account/requests"
    assert ctx._family_local_focus["family"] == "/account/requests"


def test_productive_login_wall_handoff_falls_back_to_scope_recovery_route():
    ctx = _ctx(role="account")
    calls = []
    ctx.runtime.browser = SimpleNamespace(execute=lambda cmd: calls.append(cmd))
    perception = SimpleNamespace(
        url="http://localhost:3201/#/account/calendar",
        page_type=PageType.LOGIN_FORM,
    )

    result = _maybe_handoff_productive_login_wall(ctx, perception, reason="test_login_wall")

    assert result == "CONTINUE"
    assert calls
    assert calls[0].params["url"].endswith("#/account/requests")
    event = getattr(ctx, "_productive_login_wall_handoff_last", {})
    assert event["source"] == "role_scope_recovery_fallback"
    assert event["from"] == "gadael_scope_recovery"
    assert ctx._frontier_followup_window["target_family"] == "/account/requests"
    assert "http://localhost:3201#/account/calendar" in ctx._recent_login_wall_routes
    assert "/account/calendar" in ctx._recent_login_wall_families
    assert "/account/calendar" in ctx._family_local_suppressed


def test_productive_login_wall_suppresses_same_scope_auth_collapse():
    ctx = _ctx(role="account")
    calls = []
    ctx._has_authenticated = True
    ctx.runtime.browser = SimpleNamespace(
        execute=lambda cmd: calls.append(cmd),
        get_runtime_issue_snapshot=lambda: {
            "count": 2,
            "console_errors": [
                "GET http://localhost:3201/rest/account/requests 401 (Unauthorized)",
                "XHR http://localhost:3201/rest/account/profile 401 (Unauthorized)",
            ],
        },
    )
    perception = SimpleNamespace(
        url="http://localhost:3201/#/account/requests",
        page_type=PageType.LOGIN_FORM,
    )

    result = _maybe_handoff_productive_login_wall(ctx, perception, reason="test_auth_collapse")

    assert result is None
    assert calls == []
    event = getattr(ctx, "_productive_login_wall_handoff_last", {})
    assert event["source"] == "auth_collapse_guard"
    assert event["current_scope"] == "account"
    collapse = getattr(ctx, "_auth_collapse_last", {})
    assert collapse["should_suppress"] is True
    assert collapse["recent_401_count"] == 2
    assert collapse["same_scope_authenticated"] is True


def test_auth_collapse_scope_state_escalates_under_memory_pressure():
    ctx = _ctx(role="admin")
    ctx._has_authenticated = True
    ctx._memory_guard_last = {"tree_rss_mb": 1960.0, "limit_mb": 2200}
    ctx.runtime.browser = SimpleNamespace(
        get_runtime_issue_snapshot=lambda: {
            "count": 1,
            "console_errors": [
                "GET http://localhost:3201/rest/admin/users 401 (Unauthorized)",
            ],
        }
    )

    first = _record_auth_collapse_scope_login_wall(
        ctx,
        scope="admin",
        current_url="http://localhost:3201/#/admin/invitation-edit",
    )
    ctx._current_step += 1
    second = _record_auth_collapse_scope_login_wall(
        ctx,
        scope="admin",
        current_url="http://localhost:3201/#/admin/invitation-edit",
    )

    assert _auth_collapse_scope_memory_pressure_active(ctx) is True
    assert first["should_suppress"] is True
    assert second["escalated"] is True
    assert second["escape_target"].endswith("#/admin/requests")


def test_auth_collapse_scope_escape_after_reauth_quarantines_current_family():
    ctx = _ctx(role="admin")
    calls = []
    ctx._has_authenticated = True
    ctx._memory_guard_last = {"tree_rss_mb": 1960.0, "limit_mb": 2200}
    ctx.runtime.browser = SimpleNamespace(
        execute=lambda cmd: calls.append(cmd),
        get_runtime_issue_snapshot=lambda: {
            "count": 1,
            "console_errors": [
                "GET http://localhost:3201/rest/admin/users 401 (Unauthorized)",
            ],
        },
    )

    _record_auth_collapse_scope_login_wall(
        ctx,
        scope="admin",
        current_url="http://localhost:3201/#/admin/invitation-edit",
    )
    ctx._current_step += 1
    state = _record_auth_collapse_scope_login_wall(
        ctx,
        scope="admin",
        current_url="http://localhost:3201/#/admin/invitation-edit",
    )

    result = _maybe_apply_auth_collapse_scope_escape_after_reauth(
        ctx,
        login_url="http://localhost:3201/#/admin/invitation-edit",
        scope="admin",
        reason="test_direct_login",
    )

    assert state["escalated"] is True
    assert result == "CONTINUE"
    assert calls
    assert calls[0].params["url"].endswith("#/admin/requests")
    assert "http://localhost:3201#/admin/invitation-edit" in ctx._recent_login_wall_routes
    assert "/admin/invitation-edit" in ctx._recent_login_wall_families
    assert "/admin/invitation-edit" in ctx._family_local_suppressed
    assert getattr(ctx, "_auth_collapse_scope_state", {})["admin"]["escape_count"] == 1
    assert ctx._current_stage == "Auth Collapse Scope Escape"


def test_auth_collapse_scope_pressure_escapes_risky_child_route_before_workflow():
    ctx = _ctx(role="admin")
    calls = []
    ctx._has_authenticated = True
    ctx._memory_guard_last = {"tree_rss_mb": 1960.0, "limit_mb": 2200}
    ctx.runtime.browser = SimpleNamespace(
        execute=lambda cmd: calls.append(cmd),
        get_runtime_issue_snapshot=lambda: {
            "count": 1,
            "console_errors": [
                "GET http://localhost:3201/rest/admin/users 401 (Unauthorized)",
            ],
        },
    )
    _record_auth_collapse_scope_login_wall(
        ctx,
        scope="admin",
        current_url="http://localhost:3201/#/admin/users",
    )
    ctx._current_step += 1
    _record_auth_collapse_scope_login_wall(
        ctx,
        scope="admin",
        current_url="http://localhost:3201/#/admin/user-edit",
    )
    perception = Perception(
        url="http://localhost:3201/#/admin/user-edit",
        title="Gadael - Login",
        page_type=PageType.LOGIN_FORM,
        form_fields=[
            FormField(selector="#user_firstname", field_type="text", semantic_role="USERNAME"),
            FormField(selector="#user_lastname", field_type="text", semantic_role="USERNAME"),
        ],
    )

    result = _maybe_escape_auth_collapse_scope_pressure(
        ctx,
        perception,
        reason="test_pressure",
    )

    assert result == "CONTINUE"
    assert calls
    assert calls[0].params["url"].endswith("#/admin/requests")
    assert getattr(ctx, "_auth_collapse_scope_pressure_last", {})["current_url"].endswith("#/admin/user-edit")
    assert ctx._current_stage == "Auth Collapse Pressure Escape"


def test_auth_collapse_scope_pressure_does_not_escape_stable_hub_login_wall():
    ctx = _ctx(role="admin")
    calls = []
    ctx._has_authenticated = True
    ctx._memory_guard_last = {"tree_rss_mb": 1960.0, "limit_mb": 2200}
    ctx.runtime.browser = SimpleNamespace(
        execute=lambda cmd: calls.append(cmd),
        get_runtime_issue_snapshot=lambda: {
            "count": 1,
            "console_errors": [
                "GET http://localhost:3201/rest/admin/users 401 (Unauthorized)",
            ],
        },
    )
    _record_auth_collapse_scope_login_wall(
        ctx,
        scope="admin",
        current_url="http://localhost:3201/#/admin/users",
    )
    ctx._current_step += 1
    _record_auth_collapse_scope_login_wall(
        ctx,
        scope="admin",
        current_url="http://localhost:3201/#/admin/users",
    )
    perception = Perception(
        url="http://localhost:3201/#/admin/users",
        title="Gadael - Login",
        page_type=PageType.LOGIN_FORM,
        form_fields=[
            FormField(selector="input[name=\"username\"]", field_type="text", semantic_role="USERNAME"),
            FormField(selector="input[name=\"password\"]", field_type="password", semantic_role="PASSWORD"),
        ],
    )

    result = _maybe_escape_auth_collapse_scope_pressure(
        ctx,
        perception,
        reason="test_pressure",
    )

    assert result is None
    assert calls == []


def test_auth_collapse_stable_hub_route_helper():
    assert _is_auth_collapse_scope_stable_hub_route("http://localhost:3201/#/admin/users", "admin") is True
    assert _is_auth_collapse_scope_stable_hub_route("http://localhost:3201/#/admin/user-edit", "admin") is False
    assert _is_auth_collapse_scope_stable_hub_route("http://localhost:3201/#/account/requests", "account") is True


def test_preferred_reauth_credentials_use_current_gadael_role_before_admin():
    ctx = _ctx(role="account")
    ctx.cred_store = SimpleNamespace(get_credentials=lambda _aut: [])
    secrets = {
        ("gadael", "account"): {"username": "account_user", "password": "account_pw"},
        ("gadael", "admin"): {"username": "admin_user", "password": "admin_pw"},
    }
    ctx.vault = SimpleNamespace(
        reveal_secret=lambda aut, role: secrets.get((aut, str(role).strip().lower())),
    )

    username, password, source = _preferred_reauth_credentials(ctx)

    assert (username, password) == ("account_user", "account_pw")
    assert source == "vault:account"


def test_gadael_false_login_form_is_normalized_to_generic_form():
    ctx = _ctx(role="admin")
    perception = Perception(
        url="http://localhost:3201/#/admin/user-edit",
        title="Gadael - Leaves managment",
        page_type=PageType.LOGIN_FORM,
        form_fields=[
            FormField(selector="#user_firstname", field_type="text", semantic_role="USERNAME"),
            FormField(selector="#user_lastname", field_type="text", semantic_role="USERNAME"),
            FormField(selector="#user_department", field_type="select", semantic_role="USERNAME"),
            FormField(selector="#user_setpassword", field_type="checkbox", semantic_role="PASSWORD"),
        ],
    )

    changed = _normalize_aut_false_login_form(ctx, perception)

    assert changed is True
    assert perception.page_type == PageType.GENERIC_FORM
    assert getattr(ctx, "_false_login_form_last", {})["route"] == "/admin/user-edit"


def test_false_login_form_is_not_normalized_when_auth_collapse_signals_exist():
    ctx = _ctx(role="account")
    ctx._has_authenticated = True
    ctx.runtime.browser = SimpleNamespace(
        get_runtime_issue_snapshot=lambda: {
            "count": 2,
            "console_errors": [
                {"kind": "http", "level": "xhr", "text": "HTTP 401 for xhr", "url": "http://localhost:3201/rest/user"},
                {"kind": "http", "level": "xhr", "text": "HTTP 400 for xhr", "url": "http://localhost:3201/rest/anonymous/formlogin"},
            ],
        }
    )
    perception = Perception(
        url="http://localhost:3201/#/account/requests/absence-edit",
        title="Gadael - Login",
        page_type=PageType.LOGIN_FORM,
        raw_text="Sign In Forget your password?",
        form_fields=[
            FormField(selector="input[name=\"username\"]", field_type="text", semantic_role="USERNAME"),
            FormField(selector="input[name=\"password\"]", field_type="password", semantic_role="PASSWORD"),
            FormField(selector="#absence_name", field_type="text", semantic_role="UNKNOWN", name="absence_name"),
        ],
    )

    changed = _normalize_aut_false_login_form(ctx, perception)

    assert changed is False
    assert perception.page_type == PageType.LOGIN_FORM


def test_protected_auth_collapse_restores_generic_form_to_login_form():
    ctx = _ctx(role="account")
    ctx._has_authenticated = True
    ctx.runtime.browser = SimpleNamespace(
        get_runtime_issue_snapshot=lambda: {
            "count": 1,
            "console_errors": [
                {"kind": "http", "level": "xhr", "text": "HTTP 401 for xhr", "url": "http://localhost:3201/rest/user"},
            ],
        }
    )
    perception = Perception(
        url="http://localhost:3201/#/account/requests/absence-edit",
        title="Gadael - Login",
        page_type=PageType.GENERIC_FORM,
        raw_text="Sign In Forget your password?",
        form_fields=[
            FormField(selector="input[name=\"username\"]", field_type="text", semantic_role="USERNAME"),
            FormField(selector="input[name=\"password\"]", field_type="password", semantic_role="PASSWORD"),
        ],
    )

    changed = _maybe_restore_login_form_for_protected_auth_collapse(ctx, perception)

    assert changed is True
    assert perception.page_type == PageType.LOGIN_FORM
    event = getattr(ctx, "_protected_form_auth_collapse_last", {})
    assert event["route_scope"] == "account"
    assert event["recent_auth_issue_count"] >= 1


def test_stuck_form_submit_guard_skips_protected_auth_collapse_forms():
    ctx = _ctx(role="account")
    ctx._has_authenticated = True
    ctx.enable_stuck_form_submit_guard = True
    ctx._last_fill_payload = None
    ctx._filled_states = {
        "http://localhost:3201#/account/requests/absence-edit|input[name=\"username\"]|text|USERNAME|input[name=\"password\"]|password|PASSWORD"
    }
    sig = "http://localhost:3201#/account/requests/absence-edit|GENERIC_FORM|input[name=\"username\"]|text|USERNAME|input[name=\"password\"]|password|PASSWORD"
    ctx._p46_state_sig_count = {sig: 6}
    ctx._page_stall_count = {"http://localhost:3201#/account/requests/absence-edit": 4}
    ctx.runtime.browser = SimpleNamespace(
        get_runtime_issue_snapshot=lambda: {
            "count": 2,
            "console_errors": [
                {"kind": "http", "level": "xhr", "text": "HTTP 401 for xhr", "url": "http://localhost:3201/rest/user"},
                {"kind": "http", "level": "xhr", "text": "HTTP 400 for xhr", "url": "http://localhost:3201/rest/anonymous/formlogin"},
            ],
        }
    )
    perception = Perception(
        url="http://localhost:3201/#/account/requests/absence-edit",
        title="Gadael - Login",
        page_type=PageType.GENERIC_FORM,
        raw_text="Sign In Forget your password?",
        form_fields=[
            FormField(selector="input[name=\"username\"]", field_type="text", semantic_role="USERNAME"),
            FormField(selector="input[name=\"password\"]", field_type="password", semantic_role="PASSWORD"),
        ],
    )

    assert _should_force_stuck_form_submit(ctx, perception) is False


def test_idle_candidates_are_role_aware_for_gadael_account_phase():
    ctx = _ctx(role="account")
    ctx._error_page_memory = {}
    ctx._interacted_url_selectors = set()
    ctx._action_failure_count = {}
    ctx._action_failure_family_count = {}
    ctx._action_failure_cooldowns = {}
    ctx._similarity_route_cooldowns = {}
    ctx._actionability_family_cooldowns = {}
    ctx.enable_action_failure_memory = True
    ctx.enable_similarity_route_throttling = True
    ctx.enable_actionability_aware_exploration = True

    admin_element = SimpleNamespace(
        text="Department name",
        selector="#department_name",
        href="",
        element_type="input",
        triggered_api_requests=[],
    )
    account_element = SimpleNamespace(
        text="Continue",
        selector="button:has-text('Continue')",
        href="",
        element_type="button",
        triggered_api_requests=[],
    )

    class SiteMap:
        def __init__(self):
            self.states = {
                "admin": SimpleNamespace(
                    url="http://localhost:3201/#/admin/department-edit",
                    is_virtual=False,
                ),
                "account": SimpleNamespace(
                    url="http://localhost:3201/#/account/requests/absence-edit",
                    is_virtual=False,
                ),
            }
            self.marked = []

        def mark_element_interacted(self, uid, selector):
            self.marked.append((uid, selector))

    site_map = SiteMap()

    filtered = _filter_idle_elements(
        ctx,
        site_map,
        [("admin", admin_element), ("account", account_element)],
    )

    assert [uid for uid, _ in filtered] == ["account"]


def test_workflow_breakthrough_creates_and_verifies_todo_ledger():
    ctx = _ctx(role="account")
    outcome = {
        "kind": "bdd_logic_commit",
        "target": "http://localhost:3201/#/account/requests/absence-edit",
        "line_gain": 0.0,
        "branch_gain": 0.0,
        "state_gain": 1,
        "url_gain": 1,
    }

    _record_workflow_success_reflection(
        ctx,
        outcome,
        current_url="http://localhost:3201/#/account/requests/absence-edit",
    )

    counts = _workflow_todo_status_counts(ctx)
    assert counts.get("queued", 0) >= 1
    assert counts.get("blocked_by_role", 0) >= 1
    assert any(todo["target_route"] == "/account/requests" for todo in ctx._workflow_todos)

    ctx._current_step += 1
    _workflow_todo_verify(
        ctx,
        current_url="http://localhost:3201/#/account/requests",
        line_pct=10.0,
        branch_pct=5.0,
        raw_states=3,
        unique_urls=4,
    )

    counts = _workflow_todo_status_counts(ctx)
    assert counts.get("completed", 0) >= 1
    assert any(todo.get("completed_url", "").endswith("#/account/requests") for todo in ctx._workflow_todos)


def test_completed_workflow_todo_key_is_not_recreated():
    ctx = _ctx(role="account")
    outcome = {
        "kind": "bdd_logic_commit",
        "target": "http://localhost:3201/#/account/requests/absence-edit",
        "line_gain": 0.0,
        "branch_gain": 0.0,
        "state_gain": 1,
        "url_gain": 1,
    }

    _record_workflow_success_reflection(
        ctx,
        outcome,
        current_url="http://localhost:3201/#/account/requests/absence-edit",
    )
    ctx._current_step += 1
    _workflow_todo_verify(
        ctx,
        current_url="http://localhost:3201/#/account/requests",
        line_pct=10.0,
        branch_pct=5.0,
        raw_states=3,
        unique_urls=4,
    )
    completed_keys = {
        todo["key"]
        for todo in ctx._workflow_todos
        if todo.get("status") == "completed"
    }
    before = len(ctx._workflow_todos)

    _record_workflow_success_reflection(
        ctx,
        outcome,
        current_url="http://localhost:3201/#/account/requests/absence-edit",
    )

    assert len(ctx._workflow_todos) == before
    assert completed_keys


def test_workflow_todo_requeue_expires_after_attempt_cap():
    ctx = _ctx(role="account")
    url = "http://localhost:3201/#/account/requests"
    ctx._workflow_todo_max_attempts = 2
    ctx._workflow_todos = [
        {
            "id": "wf-test",
            "key": "account|/account/requests|followup",
            "status": "queued",
            "target_url": url,
            "target_route": "/account/requests",
            "reason": "followup",
            "weight": 5.0,
            "attempts": 2,
        }
    ]

    assert _workflow_todo_requeue_pending(ctx, limit=1) == 0
    assert ctx._workflow_todos[0]["status"] == "expired"
    assert ctx._workflow_todos[0]["expire_reason"] == "max_attempts"
    assert not ctx._bfs_tier1


def test_gadael_state_transition_success_creates_semantic_revisit_todos():
    ctx = _ctx(role="admin")
    ctx._current_step = 200

    _record_state_transition_after_submit(
        ctx,
        origin_url="http://localhost:3201/#/admin/department-edit/abc123",
        current_url="http://localhost:3201/#/admin/departments/abc123",
        payload={"NAME": "Agent Dept"},
        messages=[{"category": "success", "text": "The department has been modified"}],
        state_changed=True,
        old_hash="old",
        new_hash="new",
    )

    assert ctx._state_transitions
    assert ctx._state_transitions[-1]["entity"] == "department"
    transition_todos = [
        todo for todo in ctx._workflow_todos
        if todo.get("verification") == "state_transition_revisit"
    ]
    assert transition_todos
    assert any(todo["target_route"] == "/admin/departments" for todo in transition_todos)
    assert any(todo["target_route"] == "/admin/users" for todo in transition_todos)
    assert all(todo.get("attempts_cap") == 8 for todo in transition_todos)


def test_state_transition_todo_requires_evidence_before_completion():
    ctx = _ctx(role="admin")
    ctx._current_step = 200

    _record_state_transition_after_submit(
        ctx,
        origin_url="http://localhost:3201/#/admin/department-edit/abc123",
        current_url="http://localhost:3201/#/admin/departments/abc123",
        payload={"NAME": "Agent Dept"},
        messages=[{"category": "success", "text": "The department has been modified"}],
        state_changed=True,
        old_hash="old",
        new_hash="new",
    )

    ctx._current_step = 201
    _workflow_todo_verify(
        ctx,
        current_url="http://localhost:3201/#/admin/departments",
        line_pct=10.0,
        branch_pct=5.0,
        raw_states=2,
        unique_urls=2,
    )
    department_todo = next(
        todo for todo in ctx._workflow_todos
        if todo.get("target_route") == "/admin/departments"
    )
    assert department_todo["status"] == "needs_observation"

    ctx._current_step = 202
    _workflow_todo_verify(
        ctx,
        current_url="http://localhost:3201/#/admin/departments",
        line_pct=10.2,
        branch_pct=5.0,
        raw_states=3,
        unique_urls=2,
    )
    assert department_todo["status"] == "completed"
    assert department_todo["completion_evidence"]["line_gain"] > 0
    assert department_todo["completion_evidence"]["raw_state_gain"] > 0


def test_resource_dependency_chain_requires_coverage_or_url_gain():
    ctx = _ctx(role="admin")
    ctx.enable_resource_dependency_chains = True
    ctx._state_transition_require_coverage_or_url = True
    ctx._current_step = 300

    _record_state_transition_after_submit(
        ctx,
        origin_url="http://localhost:3201/#/admin/right-edit",
        current_url="http://localhost:3201/#/admin/rights",
        payload={"NAME": "Annual Leave"},
        messages=[{"category": "success", "text": "The right has been created"}],
        state_changed=True,
        old_hash="old",
        new_hash="new",
    )

    transition_todos = [
        todo for todo in ctx._workflow_todos
        if todo.get("verification") == "state_transition_revisit"
    ]
    assert any(todo["target_route"] == "/account/requests/absence-edit" for todo in transition_todos)
    assert any(todo["target_route"] == "/admin/rightrule-edit" for todo in transition_todos)
    assert all(todo.get("required_evidence") == "coverage_or_url" for todo in transition_todos)

    absence_todo = next(
        todo for todo in transition_todos
        if todo["target_route"] == "/account/requests/absence-edit"
    )
    assert absence_todo["status"] == "blocked_by_role"

    ctx._current_role = "account"
    ctx._current_step = 301
    _workflow_todo_verify(
        ctx,
        current_url="http://localhost:3201/#/account/requests/absence-edit",
        line_pct=0.0,
        branch_pct=0.0,
        raw_states=99,
        unique_urls=0,
    )
    assert absence_todo["status"] == "needs_observation"

    ctx._current_step = 302
    _workflow_todo_verify(
        ctx,
        current_url="http://localhost:3201/#/account/requests/absence-edit",
        line_pct=10.2,
        branch_pct=5.0,
        raw_states=100,
        unique_urls=0,
    )
    assert absence_todo["status"] == "completed"
    assert absence_todo["completion_evidence"]["line_gain"] > 0


def test_resource_dependency_chain_waits_for_plateau_gate():
    ctx = _ctx(role="admin")
    ctx.enable_resource_dependency_chains = True
    ctx._state_transition_require_coverage_or_url = True
    ctx._current_step = 50
    ctx._coverage_stall_count = 0

    _record_state_transition_after_submit(
        ctx,
        origin_url="http://localhost:3201/#/admin/right-edit",
        current_url="http://localhost:3201/#/admin/rights",
        payload={"NAME": "Annual Leave"},
        messages=[{"category": "success", "text": "The right has been created"}],
        state_changed=True,
        old_hash="old",
        new_hash="new",
    )

    transition_todos = [
        todo for todo in ctx._workflow_todos
        if todo.get("verification") == "state_transition_revisit"
    ]
    routes = {todo["target_route"] for todo in transition_todos}
    assert "/admin/users" in routes
    assert "/account/requests" in routes
    assert "/account/requests/absence-edit" not in routes
    assert not any(todo.get("dependency_chain") == "right:rule_form" for todo in transition_todos)


def test_resource_chain_list_route_needs_more_than_url_gain():
    ctx = _ctx(role="admin")
    ctx._current_step = 300
    todo = {
        "id": "wf-list",
        "key": "admin|/admin/users|transition_verify_user_list|st-x",
        "status": "queued",
        "created_step": 299,
        "target_url": "http://localhost:3201/#/admin/users",
        "target_route": "/admin/users",
        "required_role_scope": "admin",
        "verification": "state_transition_revisit",
        "required_evidence": "coverage_or_url",
        "dependency_chain": "user:list",
        "baseline_line_pct": 10.0,
        "baseline_branch_pct": 5.0,
        "baseline_raw_states": 10,
        "baseline_unique_urls": 10,
    }
    ctx._workflow_todos = [todo]

    _workflow_todo_verify(
        ctx,
        current_url="http://localhost:3201/#/admin/users",
        line_pct=10.0,
        branch_pct=5.0,
        raw_states=20,
        unique_urls=11,
    )

    assert todo["status"] == "needs_observation"
    assert todo["action_surface"] is False


def test_admin_stuck_generates_virtual_role_task_memory():
    ctx = _ctx(role="admin")
    ctx._coverage_stall_count = 9
    p = SimpleNamespace(
        url="http://localhost:3201/#/admin/user-edit",
        page_type=SimpleNamespace(value="GENERIC_FORM"),
        buttons=[],
        form_fields=[
            SimpleNamespace(
                selector="#user_firstname",
                field_type="text",
                semantic_role="NAME",
                name="firstname",
                label="First name",
                placeholder="",
            ),
            SimpleNamespace(
                selector="#user_email",
                field_type="text",
                semantic_role="EMAIL",
                name="email",
                label="Email",
                placeholder="",
            ),
            SimpleNamespace(
                selector="button[type=button]",
                field_type="button",
                semantic_role="SUBMIT",
                name="Save",
                label="Save",
                placeholder="",
                text="Save",
            ),
        ],
    )

    entry = _maybe_record_admin_stuck_virtual_role_task(ctx, p, reason="test_stall")

    assert entry is not None
    assert entry["virtual_role"].startswith("admin_focus_")
    assert entry["route"] == "/admin/user-edit"
    assert entry["fill_values"]["EMAIL"].endswith("@test.local")
    assert ctx._stuck_virtual_role_memory == [entry]


def test_stuck_virtual_role_commit_hint_ignores_navigation_buttons():
    p = SimpleNamespace(
        form_fields=[
            SimpleNamespace(field_type="button", text="Toggle navigation", label="", name="", selector='button[type="button"]'),
            SimpleNamespace(field_type="button", text="Add a request...", label="", name="", selector='button[type="button"]'),
            SimpleNamespace(field_type="button", text="Save", label="", name="", selector='button[type="button"]'),
        ],
        buttons=[],
    )

    assert _stuck_virtual_role_commit_hint(p) == "Save"


def test_stuck_virtual_role_field_hint_skips_calendar_controls():
    field = SimpleNamespace(
        selector="#invitation_nonWorkingDaysCalendar",
        field_type="number",
        semantic_role="NUMBER",
        name="invitation_nonWorkingDaysCalendar",
        label="",
        placeholder="",
    )

    assert _stuck_virtual_role_field_hint(field, 42) is None


def test_stuck_virtual_role_memory_skips_tasks_without_fill_values():
    ctx = _ctx(role="admin")
    ctx._coverage_stall_count = 20
    p = SimpleNamespace(
        url="http://localhost:3201/#/home",
        page_type="GENERIC_FORM",
        form_fields=[
            SimpleNamespace(
                selector="#toggle",
                field_type="checkbox",
                semantic_role="TOGGLE",
                name="toggle",
                label="Toggle",
                placeholder="",
            ),
        ],
        buttons=[],
    )

    assert _maybe_record_admin_stuck_virtual_role_task(ctx, p, reason="test_stall") is None
    assert ctx._stuck_virtual_role_memory == []


def test_stuck_virtual_role_memory_becomes_targeted_task():
    ctx = _ctx(role="admin")
    ctx._stuck_virtual_role_memory = [
        {
            "id": "stuck-role-test",
            "status": "queued",
            "url": "http://localhost:3201/#/admin/user-edit",
            "route": "/admin/user-edit",
            "virtual_role": "admin_focus_1",
            "reason": "test_stall",
            "form_fields": [
                {
                    "semantic_role": "EMAIL",
                    "field_type": "text",
                    "label": "Email",
                    "value": "agent_task@test.local",
                },
                {
                    "semantic_role": "NAME",
                    "field_type": "text",
                    "label": "First name",
                    "value": "Agent Task",
                },
            ],
            "commit_hint": "Save",
            "priority": 9.0,
        }
    ]

    tasks = _stuck_virtual_role_tasks(ctx)

    assert len(tasks) == 1
    assert tasks[0]["source"] == "stuck_virtual_role_memory"
    assert tasks[0]["target_url"].endswith("#/admin/user-edit")
    assert any(action["type"] == "fill" and "EMAIL" in action["target_description"] for action in tasks[0]["actions"])
    assert tasks[0]["actions"][-1]["type"] == "click"
    assert tasks[0]["actions"][-1]["target_description"] == "Save"


def test_stuck_virtual_role_memory_opens_second_stage_budget_after_plateau():
    ctx = _ctx(role="admin")
    ctx._coverage_stall_count = 8
    ctx._stuck_virtual_role_memory = [
        {
            "id": "stuck-role-test",
            "status": "queued",
            "url": "http://localhost:3201/#/admin/user-edit",
        }
    ]

    assert len(_pending_stuck_virtual_role_tasks(ctx)) == 1
    assert _stuck_virtual_role_task_budget(
        ctx,
        elapsed_seconds=1799,
        remaining_seconds=1200,
    ) == 0
    assert _stuck_virtual_role_task_budget(
        ctx,
        elapsed_seconds=1800,
        remaining_seconds=1200,
    ) == 240


def test_stuck_virtual_role_window_runs_only_once():
    ctx = _ctx(role="admin")
    ctx._coverage_stall_count = 20
    ctx._stuck_virtual_role_window_executed = True
    ctx._stuck_virtual_role_memory = [
        {
            "id": "stuck-role-test",
            "status": "queued",
            "url": "http://localhost:3201/#/admin/user-edit",
        }
    ]

    assert _stuck_virtual_role_task_budget(
        ctx,
        elapsed_seconds=3600,
        remaining_seconds=1200,
    ) == 0


def test_stuck_virtual_role_no_gain_defaults_to_soft_block():
    ctx = _ctx(role="admin")
    ctx._stuck_virtual_role_window_stop_on_no_gain = True
    ctx._stuck_virtual_role_no_gain_policy = "soft_block"

    decision = _stuck_virtual_role_window_outcome_policy(
        ctx,
        {
            "tasks_ready": 1,
            "tasks_executed": 1,
            "total_line_delta": 0.024,
            "total_branch_delta": 0.009,
        },
        remaining_seconds=1800,
    )

    assert decision["action"] == "soft_block"
    assert decision["reason"] == "no_gain_soft_block"
    assert ctx._stuck_virtual_role_window_policy_last == decision


def test_stuck_virtual_role_no_gain_can_be_hard_stopped_explicitly():
    ctx = _ctx(role="admin")
    ctx._stuck_virtual_role_window_stop_on_no_gain = True
    ctx._stuck_virtual_role_no_gain_policy = "hard_stop"

    decision = _stuck_virtual_role_window_outcome_policy(
        ctx,
        {
            "tasks_ready": 1,
            "tasks_executed": 1,
            "total_line_delta": 0.0,
            "total_branch_delta": 0.0,
        },
        remaining_seconds=1800,
    )

    assert decision["action"] == "terminate"
    assert decision["reason"] == "no_gain_hard_stop"


def test_deterministic_history_rescue_reuses_workflow_refresh(monkeypatch):
    ctx = _ctx(role="admin")

    monkeypatch.setattr(
        "aiguide_standalone.main._maybe_switch_for_role_blocked_frontier",
        lambda *_args, **_kwargs: False,
    )
    monkeypatch.setattr(
        "aiguide_standalone.main._run_workflow_cycle_refresh",
        lambda *_args, **_kwargs: 3,
    )

    event = _run_deterministic_history_rescue(ctx, reason="unit_soft_block")

    assert event["action"] == "queued_history"
    assert event["injected"] == 3
    assert ctx._deterministic_history_rescue_last == event
    assert ctx._deterministic_history_rescue_history[-1] == event


def test_deterministic_history_rescue_records_role_switch(monkeypatch):
    ctx = _ctx(role="account")

    monkeypatch.setattr(
        "aiguide_standalone.main._maybe_switch_for_role_blocked_frontier",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "aiguide_standalone.main._run_workflow_cycle_refresh",
        lambda *_args, **_kwargs: 0,
    )

    event = _run_deterministic_history_rescue(ctx, reason="unit_role_blocked")

    assert event["action"] == "switched_role"
    assert event["switched_role"] is True


def test_frontier_only_workflow_outcome_does_not_create_todo_ledger_noise():
    ctx = _ctx(role="admin")

    _record_workflow_success_reflection(
        ctx,
        {
            "kind": "bdd_logic_frontier",
            "target": "http://localhost:3201/#/admin/requests",
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "state_gain": 0,
            "url_gain": 0,
            "frontier_gain": 2,
        },
        current_url="http://localhost:3201/#/admin/requests",
    )

    assert ctx._workflow_todos == []
    assert ctx._workflow_reflections == []


def test_streamed_runtime_history_materializes_to_static_log_and_clears_dynamic(tmp_path):
    ctx = _ctx(role="account")
    ctx.results_dir = str(tmp_path)
    ctx.enable_static_runtime_history = True
    ctx._static_runtime_history_tail = 8

    for step in range(12):
        _append_streamed_runtime_history(
            ctx,
            "_workflow_reflections",
            {"step": step, "kind": "test"},
            json_name="workflow_reflections.json",
            jsonl_name="workflow_reflections.jsonl",
            default_limit=100,
        )

    assert len(ctx._workflow_reflections) == 8
    assert getattr(ctx, "_workflow_reflections_total_count", 0) == 12

    _release_streamed_runtime_histories(ctx)

    assert ctx._workflow_reflections == []
    logs_dir = tmp_path / "logs"
    final_path = logs_dir / "workflow_reflections.json"
    temp_path = logs_dir / "workflow_reflections.jsonl"
    assert final_path.exists()
    assert not temp_path.exists()
    payload = final_path.read_text(encoding="utf-8")
    assert '"step": 0' in payload
    assert '"step": 11' in payload


def test_blocked_workflow_todo_increases_role_switch_value():
    ctx = _ctx(role="account")
    _record_workflow_success_reflection(
        ctx,
        {
            "kind": "bdd_logic_commit",
            "target": "http://localhost:3201/#/account/requests/absence-edit",
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "state_gain": 1,
            "url_gain": 1,
        },
        current_url="http://localhost:3201/#/account/requests/absence-edit",
    )

    score = _score_role_switch_value(ctx, "admin")

    assert score["ready"]
    assert "workflow_todos:1" in score["reasons"]
    assert any(item["reason"] == "workflow_todo_for_role" for item in score["targets"])


def test_cross_role_reflection_preserves_role_blocked_frontier_summary():
    ctx = _ctx(role="account")
    _record_workflow_success_reflection(
        ctx,
        {
            "kind": "bdd_logic_commit",
            "target": "http://localhost:3201/#/account/requests/absence-edit",
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "state_gain": 1,
            "url_gain": 1,
        },
        current_url="http://localhost:3201/#/account/requests/absence-edit",
    )

    summary = ctx._role_blocked_frontier_last
    score = _score_role_switch_value(ctx, "admin")

    assert summary["source"] == "workflow_reflection"
    assert summary["by_scope"]["admin"]["count"] >= 1
    assert any(str(reason).startswith("role_blocked_frontier:") for reason in score["reasons"])


def test_role_cycle_can_immediately_activate_preserved_target():
    ctx = _ctx(role="account")
    calls = []
    ctx.runtime.browser = SimpleNamespace(execute=lambda cmd: calls.append(cmd))
    score = {
        "targets": [
            {
                "url": "http://localhost:3201/#/account/requests",
                "reason": "role_blocked_frontier",
                "weight": 2.5,
            }
        ]
    }

    activated = _role_cycle_activate_preserved_target(ctx, score)

    assert activated is True
    assert calls
    assert calls[0].params["url"].endswith("#/account/requests")
    assert ctx._frontier_followup_window["target_family"] == "/account/requests"


def test_role_value_can_switch_before_min_step_when_blocked_todo_is_ready(monkeypatch):
    ctx = _ctx(role="admin")
    ctx._current_step = 45
    ctx._coverage_stall_count = 5
    _record_workflow_success_reflection(
        ctx,
        {
            "kind": "bdd_logic_frontier",
            "target": "http://localhost:3201/#/admin/user-edit",
            "line_gain": 0.1,
            "branch_gain": 0.0,
            "state_gain": 1,
            "url_gain": 1,
        },
        current_url="http://localhost:3201/#/admin/requests",
    )
    switched = {}

    def fake_switch(switch_ctx, role, reason=""):
        switched["role"] = role
        switched["reason"] = reason
        switch_ctx._current_role = role
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    assert _maybe_run_role_cycle_exploration(ctx, None, elapsed_seconds=181.0)
    assert switched["role"] == "account"
    assert "workflow_todos" in switched["reason"]


def test_role_value_cross_role_backlog_can_override_elapsed_and_stall_guards(monkeypatch):
    ctx = _ctx(role="admin")
    ctx._current_step = 30
    ctx._coverage_stall_count = 1
    ctx._role_cycle_min_elapsed_seconds = 600
    ctx._role_cycle_min_stall_steps = 5
    _record_workflow_success_reflection(
        ctx,
        {
            "kind": "bdd_logic_commit",
            "target": "http://localhost:3201/#/admin/requests",
            "line_gain": 0.2,
            "branch_gain": 0.2,
            "state_gain": 1,
            "url_gain": 1,
        },
        current_url="http://localhost:3201/#/admin/requests",
    )
    switched = {}

    def fake_switch(switch_ctx, role, reason=""):
        switched["role"] = role
        switched["reason"] = reason
        switch_ctx._current_role = role
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    assert _maybe_run_role_cycle_exploration(ctx, None, elapsed_seconds=240.0)
    assert switched["role"] == "account"
    assert "workflow_todos" in switched["reason"] or "cross_role_followups" in switched["reason"]


def test_role_value_can_return_to_admin_after_account_discovers_admin_todo(monkeypatch):
    ctx = _ctx(role="account")
    ctx._role_cycle_roles = ["account", "admin"]
    ctx._role_cycle_switches = 1
    ctx._role_cycle_max_switches = 2
    ctx._role_cycle_min_dwell_steps = 20
    ctx._role_cycle_last_step = 95
    ctx._current_step = 120
    ctx._coverage_stall_count = 6
    ctx._roles_explored = {"account"}
    _record_workflow_success_reflection(
        ctx,
        {
            "kind": "bdd_logic_commit",
            "target": "http://localhost:3201/#/account/requests/absence-edit",
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "state_gain": 1,
            "url_gain": 1,
        },
        current_url="http://localhost:3201/#/account/requests/absence-edit",
    )
    switched = {}

    def fake_switch(switch_ctx, role, reason=""):
        switched["role"] = role
        switched["reason"] = reason
        switch_ctx._current_role = role
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    assert _maybe_run_role_cycle_exploration(ctx, None, elapsed_seconds=300.0)
    assert switched["role"] == "admin"
    assert "workflow_todos" in switched["reason"]
    assert "http://localhost:3201#/admin/requests" in list(ctx._bfs_tier1)


def test_role_value_return_to_admin_respects_dwell_guard(monkeypatch):
    ctx = _ctx(role="account")
    ctx._role_cycle_roles = ["account", "admin"]
    ctx._role_cycle_switches = 1
    ctx._role_cycle_max_switches = 2
    ctx._role_cycle_min_dwell_steps = 20
    ctx._role_cycle_last_step = 67
    ctx._current_step = 74
    ctx._coverage_stall_count = 6
    ctx._roles_explored = {"account"}
    _record_workflow_success_reflection(
        ctx,
        {
            "kind": "bdd_logic_commit",
            "target": "http://localhost:3201/#/account/requests/absence-edit",
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "state_gain": 1,
            "url_gain": 1,
        },
        current_url="http://localhost:3201/#/account/requests/absence-edit",
    )
    switched = {}

    def fake_switch(switch_ctx, role, reason=""):
        switched["role"] = role
        switched["reason"] = reason
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    assert not _maybe_run_role_cycle_exploration(ctx, None, elapsed_seconds=300.0)
    assert switched == {}


def test_role_value_skips_same_scope_admin_candidate(monkeypatch):
    ctx = _ctx(role="primary")
    ctx._role_cycle_roles = ["admin"]
    ctx._current_step = 120
    ctx._coverage_stall_count = 20
    ctx._graph_plan_context_latest = {
        "frontier_hints": [
            {"url": "http://localhost:3201/#/admin/requests", "score": 10.0},
            {"url": "http://localhost:3201/#/admin/users", "score": 10.0},
        ],
    }
    switched = {}

    def fake_switch(switch_ctx, role, reason=""):
        switched["role"] = role
        switched["reason"] = reason
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    assert not _maybe_run_role_cycle_exploration(ctx, None, elapsed_seconds=300.0)
    assert switched == {}


def test_role_cycle_available_roles_can_revisit_previously_explored_role():
    ctx = _ctx(role="admin")
    ctx._role_cycle_roles = ["account", "admin"]
    ctx._roles_explored = {"account", "admin"}

    assert _role_cycle_available_roles(ctx) == ["account"]


def test_role_value_scores_no_new_pages_plus_coverage_stall_as_switch_signal():
    ctx = _ctx(role="admin")
    ctx._current_step = 120
    ctx._coverage_stall_count = 6
    ctx._role_cycle_page_discovery_progress = {
        "last_unique_urls": 2,
        "last_raw_states": 2,
        "last_growth_step": 110,
    }

    score = _score_role_switch_value(ctx, "account")

    assert score["ready"] is True
    assert any(str(reason).startswith("no_new_pages:") for reason in score["reasons"])
    assert score["page_stagnation_ready"] is True


def test_role_cycle_can_switch_on_page_and_coverage_stall_without_backlog(monkeypatch):
    ctx = _ctx(role="admin")
    ctx._current_step = 120
    ctx._coverage_stall_count = 6
    ctx._role_cycle_page_discovery_progress = {
        "last_unique_urls": 2,
        "last_raw_states": 2,
        "last_growth_step": 110,
    }
    switched = {}

    def fake_switch(switch_ctx, role, reason=""):
        switched["role"] = role
        switched["reason"] = reason
        switch_ctx._current_role = role
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    assert _maybe_run_role_cycle_exploration(ctx, None, elapsed_seconds=300.0)
    assert switched["role"] == "account"
    assert "no_new_pages" in switched["reason"]


def test_role_cycle_switch_gate_triggers_before_full_min_stall_when_no_new_pages(monkeypatch):
    ctx = _ctx(role="admin")
    ctx._current_step = 120
    ctx._coverage_stall_count = 3
    ctx._role_cycle_min_stall_steps = 5
    ctx._role_cycle_page_discovery_progress = {
        "last_unique_urls": 2,
        "last_raw_states": 2,
        "last_growth_step": 116,
    }
    switched = {}

    def fake_switch(switch_ctx, role, reason=""):
        switched["role"] = role
        switched["reason"] = reason
        switch_ctx._current_role = role
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    assert _maybe_run_role_cycle_exploration(ctx, None, elapsed_seconds=300.0)
    assert switched["role"] == "account"
    assert "no_new_pages" in switched["reason"]


def test_role_cycle_max_zero_is_unlimited_with_value_guard(monkeypatch):
    ctx = _ctx(role="account")
    ctx._role_cycle_roles = ["account", "admin"]
    ctx._role_cycle_switches = 4
    ctx._role_cycle_max_switches = 0
    ctx._role_cycle_min_dwell_steps = 20
    ctx._role_cycle_last_step = 100
    ctx._current_step = 130
    ctx._coverage_stall_count = 6
    ctx._roles_explored = {"account", "admin"}
    _record_workflow_success_reflection(
        ctx,
        {
            "kind": "bdd_logic_commit",
            "target": "http://localhost:3201/#/account/requests/absence-edit",
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "state_gain": 1,
            "url_gain": 1,
        },
        current_url="http://localhost:3201/#/account/requests/absence-edit",
    )
    switched = {}

    def fake_switch(switch_ctx, role, reason=""):
        switched["role"] = role
        switched["reason"] = reason
        switch_ctx._current_role = role
        return True

    monkeypatch.setattr("aiguide_standalone.main._system_switch_role_for_exploration", fake_switch)

    assert _maybe_run_role_cycle_exploration(ctx, None, elapsed_seconds=300.0)
    assert switched["role"] == "admin"
    assert any("/admin/requests" in url for url in ctx._bfs_tier1)


def test_stuck_virtual_role_tasks_keep_groundable_selector_hints():
    ctx = _ctx(role="admin")
    ctx._stuck_virtual_role_memory = [
        {
            "id": "stuck-role-1",
            "url": "http://localhost:3201#/admin/department-edit",
            "route": "/admin/department-edit",
            "virtual_role": "admin_focus_1",
            "status": "queued",
            "form_fields": [
                {
                    "selector": "#department_name",
                    "field_type": "text",
                    "semantic_role": "NAME",
                    "label": "#department_name",
                    "value": "Agent Task 1",
                },
                {
                    "selector": 'input[name="124"]',
                    "field_type": "radio",
                    "semantic_role": "TOGGLE",
                    "label": "124",
                    "value": "",
                },
            ],
            "commit_hint": "Save",
        }
    ]

    tasks = _stuck_virtual_role_tasks(ctx)

    assert tasks
    actions = tasks[0]["actions"]
    assert actions[0]["target_description"] == "department name text field"
    assert actions[0]["selector_hint"] == "#department_name"
    assert all(action.get("selector_hint") != 'input[name="124"]' for action in actions)


def test_stuck_virtual_role_tasks_skip_unstable_optional_toggles_by_default():
    ctx = _ctx(role="admin")
    ctx._stuck_virtual_role_memory = [
        {
            "id": "stuck-role-invite",
            "url": "http://localhost:3201#/admin/invitation-edit",
            "route": "/admin/invitation-edit",
            "virtual_role": "admin_focus_invite",
            "status": "queued",
            "form_fields": [
                {
                    "selector": "#emails",
                    "field_type": "textarea",
                    "semantic_role": "EMAIL",
                    "label": "#emails",
                    "value": "agent_task@test.local",
                },
                {
                    "selector": "input:nth-of-type(1)",
                    "field_type": "checkbox",
                    "semantic_role": "TOGGLE",
                    "label": "input:nth-of-type(1)",
                    "value": "",
                },
            ],
            "commit_hint": "Send invitations",
        }
    ]

    tasks = _stuck_virtual_role_tasks(ctx)

    assert tasks
    actions = tasks[0]["actions"]
    assert [action["type"] for action in actions] == ["fill", "click"]
    assert actions[0]["selector_hint"] == "#emails"
    assert actions[1]["target_description"] == "Send invitations"
    assert all(action.get("selector_hint") != "input:nth-of-type(1)" for action in actions)


def test_stuck_virtual_role_tasks_prioritize_reachable_graph_pages():
    ctx = _ctx(role="admin")
    ctx.runtime.site_map.states["dept_state"] = SimpleNamespace(
        url="http://localhost:3201/#/admin/department-edit",
        is_virtual=False,
    )
    ctx._stuck_virtual_role_memory = [
        {
            "id": "stuck-invite",
            "step": 10,
            "status": "queued",
            "url": "http://localhost:3201#/admin/invitation-edit",
            "route": "/admin/invitation-edit",
            "virtual_role": "admin_focus_1",
            "fill_values": {"EMAIL": "agent_task@test.local"},
            "form_fields": [
                {
                    "selector": "#emails",
                    "field_type": "textarea",
                    "semantic_role": "EMAIL",
                    "label": "#emails",
                    "value": "agent_task@test.local",
                },
            ],
            "commit_hint": "Send invitations",
        },
        {
            "id": "stuck-dept",
            "step": 11,
            "status": "queued",
            "url": "http://localhost:3201#/admin/department-edit",
            "route": "/admin/department-edit",
            "virtual_role": "admin_focus_2",
            "fill_values": {"NAME": "Agent Task 1"},
            "form_fields": [
                {
                    "selector": "#department_name",
                    "field_type": "text",
                    "semantic_role": "NAME",
                    "label": "#department_name",
                    "value": "Agent Task 1",
                },
            ],
            "commit_hint": "Save",
        },
    ]

    tasks = _stuck_virtual_role_tasks(ctx)

    assert tasks[0]["stuck_memory_id"] == "stuck-dept"
    assert tasks[0]["target_state_hash"] == "dept_state"
    assert tasks[0]["reachability_score"] > tasks[1]["reachability_score"]


def test_ground_task_action_uses_selector_hint_before_semantic_matching():
    surface = {
        "snapshot": {
            "elements": [
                {
                    "observer_id": "w1",
                    "selector": "#department_name",
                    "tag": "input",
                    "type": "text",
                    "id": "department_name",
                    "name": "department_name",
                }
            ]
        }
    }
    action = {
        "type": "fill",
        "selector_hint": "#department_name",
        "target_description": "department name text field",
        "value": "Agent Task 1",
    }

    grounded, error = _ground_task_action(_ctx(role="admin"), action, surface)

    assert error == ""
    assert grounded["grounding"] == "selector_hint"
    assert grounded["target"] == "#department_name"
    assert grounded["value"] == "Agent Task 1"
