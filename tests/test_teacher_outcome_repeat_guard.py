from types import SimpleNamespace

from aiguide_standalone.main import (
    _widget_teacher_evaluate_outcome,
    _workflow_opportunity_evaluate_outcome,
)
from aiguide_standalone.strategies.testing import _cooldown_exhausted_stuck_form


class _Tracker:
    def current_line_pct(self):
        return 10.0

    def current_branch_pct(self):
        return 5.0


def _ctx_with_frontier_only_gain(pending_attr, pending):
    return SimpleNamespace(
        _current_step=10,
        _last_coverage_pct=10.0,
        _last_branch_coverage_pct=5.0,
        _bfs_tier1=["http://localhost/new"],
        _bfs_tier2=[],
        _bfs_tier3=[],
        _visited_links=set(),
        runtime=SimpleNamespace(
            blackbox_coverage_tracker=_Tracker(),
            site_map=SimpleNamespace(states={}),
        ),
        results_dir=None,
        enable_failure_abstraction=False,
        _widget_teacher_no_gain_cooldown_steps=30,
        _widget_teacher_outcome_window_steps=1,
        _widget_teacher_cooldowns={},
        _widget_teacher_outcomes=[],
        _widget_teacher_pending=pending if pending_attr == "widget" else {},
        _workflow_opportunity_no_gain_cooldown_steps=40,
        _workflow_opportunity_outcome_window_steps=1,
        _workflow_opportunity_cooldowns={},
        _workflow_opportunity_outcomes=[],
        _workflow_opportunity_pending=pending if pending_attr == "workflow" else {},
        _bdd_workflow_strict_outcome=True,
        _bdd_workflow_no_gain_cooldown_steps=40,
        _bdd_workflow_cooldowns={},
        _bdd_workflow_outcomes=[],
    )


def test_widget_teacher_frontier_growth_alone_is_no_gain():
    pending = {
        "accepted_step": 1,
        "recipe": "open_chooser",
        "target": "#choose",
        "baseline": {
            "step": 1,
            "line_pct": 10.0,
            "branch_pct": 5.0,
            "raw_states": 0,
            "unique_urls": 0,
            "frontier_count": 0,
        },
        "cooldown_keys": ["open_chooser|/request", "open_chooser|/request|#choose"],
    }
    ctx = _ctx_with_frontier_only_gain("widget", pending)

    _widget_teacher_evaluate_outcome(
        ctx,
        current_line_pct=10.0,
        current_branch_pct=5.0,
        current_url="http://localhost/#/request",
    )

    assert ctx._widget_teacher_pending == {}
    assert ctx._widget_teacher_outcomes[-1]["useful"] is False
    assert ctx._widget_teacher_outcomes[-1]["frontier_gain"] == 1
    assert "open_chooser|/request" in ctx._widget_teacher_cooldowns


def test_workflow_opportunity_frontier_growth_alone_is_no_gain():
    pending = {
        "accepted_step": 1,
        "kind": "open_create",
        "target": "http://localhost/#/request/new",
        "baseline": {
            "step": 1,
            "line_pct": 10.0,
            "branch_pct": 5.0,
            "raw_states": 0,
            "unique_urls": 0,
            "frontier_count": 0,
        },
        "cooldown_keys": ["open_create|/request"],
    }
    ctx = _ctx_with_frontier_only_gain("workflow", pending)

    _workflow_opportunity_evaluate_outcome(
        ctx,
        current_line_pct=10.0,
        current_branch_pct=5.0,
        current_url="http://localhost/#/request",
    )

    assert ctx._workflow_opportunity_pending == {}
    assert ctx._workflow_opportunity_outcomes[-1]["useful"] is False
    assert ctx._workflow_opportunity_outcomes[-1]["frontier_gain"] == 1
    assert "open_create|/request" in ctx._workflow_opportunity_cooldowns


def test_bdd_workflow_frontier_growth_alone_is_no_gain():
    pending = {
        "accepted_step": 1,
        "kind": "bdd_logic_frontier",
        "target": "http://localhost/#/request/new",
        "baseline": {
            "step": 1,
            "line_pct": 10.0,
            "branch_pct": 5.0,
            "raw_states": 0,
            "unique_urls": 0,
            "frontier_count": 0,
        },
        "cooldown_keys": ["bdd_logic_frontier|/request"],
        "bdd_plan": {
            "feature": "Request workflow",
            "scenario": "Open likely unfinished request frontier",
            "confidence": 0.7,
        },
    }
    ctx = _ctx_with_frontier_only_gain("workflow", pending)

    _workflow_opportunity_evaluate_outcome(
        ctx,
        current_line_pct=10.0,
        current_branch_pct=5.0,
        current_url="http://localhost/#/request",
    )

    assert ctx._workflow_opportunity_pending == {}
    assert ctx._workflow_opportunity_outcomes[-1]["useful"] is False
    assert ctx._bdd_workflow_outcomes[-1]["useful"] is False
    assert ctx._bdd_workflow_outcomes[-1]["frontier_gain"] == 1
    assert "bdd_logic_frontier|/request" in ctx._workflow_opportunity_cooldowns


def test_bdd_workflow_state_growth_alone_is_no_gain():
    pending = {
        "accepted_step": 1,
        "kind": "bdd_commit",
        "target": "button[type=submit]",
        "baseline": {
            "step": 1,
            "line_pct": 10.0,
            "branch_pct": 5.0,
            "raw_states": 0,
            "unique_urls": 0,
            "frontier_count": 1,
        },
        "cooldown_keys": ["bdd_commit|/request"],
        "bdd_plan": {
            "feature": "Request workflow",
            "scenario": "Submit the current request form",
            "confidence": 0.8,
        },
    }
    ctx = _ctx_with_frontier_only_gain("workflow", pending)
    ctx.runtime.site_map.states = {"a": object()}
    ctx._bfs_tier1 = ["http://localhost/existing"]

    _workflow_opportunity_evaluate_outcome(
        ctx,
        current_line_pct=10.0,
        current_branch_pct=5.0,
        current_url="http://localhost/#/request",
    )

    assert ctx._workflow_opportunity_pending == {}
    assert ctx._workflow_opportunity_outcomes[-1]["useful"] is False
    assert ctx._bdd_workflow_outcomes[-1]["useful"] is False
    assert ctx._bdd_workflow_outcomes[-1]["state_gain"] == 1
    assert "bdd_commit|/request" in ctx._workflow_opportunity_cooldowns


def test_workflow_opportunity_state_growth_alone_is_no_gain():
    pending = {
        "accepted_step": 1,
        "kind": "open_create",
        "target": "#invite-member",
        "baseline": {
            "step": 1,
            "line_pct": 10.0,
            "branch_pct": 5.0,
            "raw_states": 0,
            "unique_urls": 0,
            "frontier_count": 1,
        },
        "cooldown_keys": ["open_create|/boards"],
    }
    ctx = _ctx_with_frontier_only_gain("workflow", pending)
    ctx.runtime.site_map.states = {"modal-open": object()}
    ctx._bfs_tier1 = ["http://localhost/existing"]

    _workflow_opportunity_evaluate_outcome(
        ctx,
        current_line_pct=10.0,
        current_branch_pct=5.0,
        current_url="http://localhost/#/boards",
    )

    assert ctx._workflow_opportunity_pending == {}
    assert ctx._workflow_opportunity_outcomes[-1]["useful"] is False
    assert ctx._workflow_opportunity_outcomes[-1]["state_gain"] == 1
    assert "open_create|/boards" in ctx._workflow_opportunity_cooldowns


def test_stuck_form_submit_exhaustion_sets_route_cooldowns(monkeypatch):
    import aiguide_standalone.main as main_mod

    monkeypatch.setattr(main_mod, "_stuck_form_state_signature", lambda ctx, p: "sig-form")
    ctx = SimpleNamespace(
        enable_actionability_aware_exploration=True,
        enable_similarity_route_throttling=True,
        _current_step=10,
        _stuck_form_submit_attempts={"sig-form": 2},
        _STUCK_FORM_MAX_SUBMIT_ATTEMPTS=2,
        _workflow_opportunity_no_gain_cooldown_steps=40,
        _actionability_family_cooldowns={},
        _actionability_family_hits={},
        _similarity_route_cooldowns={},
        _similarity_route_streaks={},
        _workflow_replay_cooldowns={},
        _visited_links={"http://localhost/#/admin/user-edit"},
    )
    p = SimpleNamespace(url="http://localhost/#/admin/user-edit", form_fields=[object()])

    _cooldown_exhausted_stuck_form(ctx, p, reason="test_failure")

    assert ctx._actionability_family_cooldowns
    assert ctx._similarity_route_cooldowns
    assert ctx._workflow_replay_cooldowns
    assert "http://localhost/#/admin/user-edit" not in ctx._visited_links


def test_stuck_form_exhaustion_downweight_escalates_on_repeat(monkeypatch):
    """Repeated exhaustion of the same form family must back off geometrically so the
    agent stops re-navigating to it (parabank findtrans 500+ re-hits, ~10s each)."""
    import aiguide_standalone.main as main_mod

    monkeypatch.setattr(main_mod, "_stuck_form_state_signature", lambda ctx, p: "sig-form")
    captured = []
    monkeypatch.setattr(main_mod, "_set_actionability_route_cooldown",
                        lambda ctx, url, **kw: captured.append(kw.get("steps")))
    monkeypatch.setattr(main_mod, "_set_similarity_route_cooldown", lambda *a, **k: None)
    monkeypatch.setattr(main_mod, "_set_workflow_replay_cooldown", lambda *a, **k: None)

    ctx = SimpleNamespace(
        _current_step=10,
        _stuck_form_submit_attempts={"sig-form": 2},
        _STUCK_FORM_MAX_SUBMIT_ATTEMPTS=2,
        _workflow_opportunity_no_gain_cooldown_steps=40,
        _stuck_form_exhaust_count={},
        _visited_links=set(),
    )
    p = SimpleNamespace(url="http://localhost/parabank/findtrans.htm", form_fields=[object()])

    for _ in range(3):
        _cooldown_exhausted_stuck_form(ctx, p, reason="no_gain")

    assert ctx._stuck_form_exhaust_count["http://localhost/parabank/findtrans.htm"] == 3
    # cooldown steps escalate across repeated exhaustions (40, 80, 120 ...).
    assert captured == sorted(captured) and captured[-1] > captured[0]


def test_workflow_opportunity_cooldown_escalates_and_saturates():
    """Repeated no-gain on the same workflow key must back off geometrically and
    saturate, instead of re-entering every base-cooldown window (the parabank
    open_new_account plateau leak)."""
    from aiguide_standalone.main import (
        _workflow_opportunity_set_cooldown,
        _workflow_opportunity_cooldown_reason,
        _workflow_opportunity_reset_cooldown,
    )

    ctx = SimpleNamespace(
        _current_step=0,
        _workflow_opportunity_no_gain_cooldown_steps=40,
        _workflow_opportunity_cooldown_max_multiplier=8,
        _workflow_opportunity_cooldown_saturate_repeats=4,
        _workflow_opportunity_cooldowns={},
    )
    key = ["open_create|/parabank/openaccount.htm"]

    spans = []
    step = 0
    for _ in range(5):
        ctx._current_step = step
        _workflow_opportunity_set_cooldown(ctx, key, reason="no_gain")
        entry = ctx._workflow_opportunity_cooldowns[key[0]]
        spans.append(entry["until_step"] - step)
        step = entry["until_step"]  # jump to expiry, re-attempt

    # Geometric growth then saturation (40, 80, 120, then capped at 8x=320).
    assert spans[0] == 40
    assert spans[1] == 80
    assert spans[2] == 120
    assert spans[3] >= 320 and spans[4] >= 320
    assert spans == sorted(spans)  # monotonic non-decreasing

    # Still blocks while active; streak persists across expiry (that's why it escalates).
    ctx._current_step = step - 1
    assert _workflow_opportunity_cooldown_reason(ctx, *key)

    # A useful outcome clears the streak so the workflow can pay off again.
    _workflow_opportunity_reset_cooldown(ctx, key)
    assert key[0] not in ctx._workflow_opportunity_cooldowns
