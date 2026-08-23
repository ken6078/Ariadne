"""Holding off stall accounting while a multi-step workflow is mid-flight.

The anti-stall machinery measures value as coverage-gained-per-step. That is the
wrong signal for a wizard: filling page 1 and pressing Continue produce no
coverage, because the write only happens at the end. Counting those steps as
stall drives the run off the page a few steps before the payoff.

Measured over 11 runs of the same AUT, with the same code:

    absence-edit held >=4 consecutive steps  ->  blocking widget engaged 18.6x (n=5)
    absence-edit held  <4 consecutive steps  ->  engaged 1.3x (n=6), never completed

Average dwell across all routes was ~2 steps; that wizard needs 4. The split is
clean with no exceptions, and the threshold falls exactly at the wizard's length.

The grace is bounded on purpose: a workflow that cannot finish must not be able
to consume the whole run. And it is deliberately NOT a larger global stall
threshold — that would hand the same extra budget to every worthless page. The
defect is in the signal's meaning, not its magnitude.
"""
import os
from types import SimpleNamespace

import pytest

from aiguide_standalone.core import workflow_funnel as wf
from aiguide_standalone.main import _workflow_in_flight_grace

FORM = "http://localhost:3201/#/account/requests/absence-edit"
OTHER = "http://localhost:3201/#/admin/users"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("DISABLE_WORKFLOW_INFLIGHT_GRACE", raising=False)
    monkeypatch.delenv("WORKFLOW_INFLIGHT_GRACE_STEPS", raising=False)


def _ctx():
    return SimpleNamespace(_workflow_funnel={}, runtime=SimpleNamespace())


def _started(ctx, url=FORM, stage="filled"):
    wf.visit(ctx, url)
    wf.mark(ctx, url, stage)
    return ctx


class TestWhenItApplies:
    def test_a_filled_but_unwritten_route_gets_grace(self):
        assert _workflow_in_flight_grace(_started(_ctx()), FORM) is True

    def test_engaging_a_widget_also_counts_as_in_flight(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        wf.mark(ctx, FORM, "widget")
        assert _workflow_in_flight_grace(ctx, FORM) is True

    def test_merely_reaching_a_page_is_not_in_flight(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        assert _workflow_in_flight_grace(ctx, FORM) is False

    def test_an_unvisited_route_gets_nothing(self):
        assert _workflow_in_flight_grace(_ctx(), FORM) is False

    def test_a_route_that_already_wrote_needs_no_grace(self):
        ctx = _started(_ctx())
        wf.mark(ctx, FORM, "committed")
        assert _workflow_in_flight_grace(ctx, FORM) is False

    def test_an_empty_url_is_ignored(self):
        assert _workflow_in_flight_grace(_started(_ctx()), "") is False


class TestItIsBounded:
    def test_grace_runs_out(self):
        ctx = _started(_ctx())
        granted = [_workflow_in_flight_grace(ctx, FORM) for _ in range(10)]
        assert granted[:6] == [True] * 6
        assert granted[6:] == [False] * 4, "a wizard that cannot finish must not own the run"

    def test_the_cap_is_configurable(self, monkeypatch):
        monkeypatch.setenv("WORKFLOW_INFLIGHT_GRACE_STEPS", "2")
        ctx = _started(_ctx())
        assert [_workflow_in_flight_grace(ctx, FORM) for _ in range(4)] == [True, True, False, False]

    def test_zero_disables_it(self, monkeypatch):
        monkeypatch.setenv("WORKFLOW_INFLIGHT_GRACE_STEPS", "0")
        assert _workflow_in_flight_grace(_started(_ctx()), FORM) is False

    def test_the_kill_switch_works(self, monkeypatch):
        monkeypatch.setenv("DISABLE_WORKFLOW_INFLIGHT_GRACE", "1")
        assert _workflow_in_flight_grace(_started(_ctx()), FORM) is False

    def test_leaving_the_route_resets_the_budget(self):
        ctx = _started(_ctx())
        for _ in range(6):
            _workflow_in_flight_grace(ctx, FORM)
        assert _workflow_in_flight_grace(ctx, FORM) is False
        _started(ctx, OTHER)                      # move elsewhere, in flight there too
        assert _workflow_in_flight_grace(ctx, OTHER) is True
        assert _workflow_in_flight_grace(ctx, FORM) is True, "returning later gets a fresh budget"


class TestItIsNotAGlobalThresholdChange:
    def test_a_route_with_no_workflow_started_is_unaffected(self):
        """The whole point: worthless pages must keep being evicted as before."""
        ctx = _ctx()
        wf.visit(ctx, OTHER)
        assert _workflow_in_flight_grace(ctx, OTHER) is False

    def test_grace_is_per_route(self):
        ctx = _started(_ctx(), FORM)
        assert _workflow_in_flight_grace(ctx, FORM) is True
        assert _workflow_in_flight_grace(ctx, OTHER) is False


class TestWiring:
    def test_the_stall_counter_consults_the_grace(self):
        import inspect

        from aiguide_standalone import main

        src = inspect.getsource(main)
        idx = src.find("_workflow_in_flight_grace(ctx, current_url)")
        assert idx > 0, "the grace must gate the stall increment, not just exist"
        # the branch it guards must sit immediately before the increment
        assert "_coverage_stall_count += 1" in src[idx: idx + 1400]
