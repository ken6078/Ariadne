"""Regression tests for the Gadael absence-request recipe.

The recipe used to return True the moment the Save click did not raise, without
checking that a request had actually been created. Because a "success" keeps
`stall` at 0, every repair path (WidgetTeacher, LLM rescue, supervisor) stayed
silent while nothing was ever POSTed -- the failure was invisible for months.

These tests pin the contract that made that possible impossible to reintroduce:
a recipe may only report success on an OBSERVED state change.
"""
import os
from types import SimpleNamespace

import pytest

from aiguide_standalone.strategies.testing import _handle_gadael_account_request_form


@pytest.fixture(autouse=True)
def _enable_aut_recipes(monkeypatch):
    """The recipe is off by default; these tests pin its behaviour as the
    ablation upper bound, so they opt in explicitly."""
    monkeypatch.setenv("ENABLE_AUT_SPECIFIC_RECIPES", "1")


class _Mouse:
    def __init__(self):
        self.clicks = []

    def click(self, x, y):
        self.clicks.append((x, y))


class _FakePage:
    """Minimal Playwright page stand-in for the recipe's happy/sad paths."""

    def __init__(self, *, timeline_items, periods, save_disabled=False, commits=True):
        self.url = "http://localhost:3201/#/account/requests/absence-edit"
        self._timeline_items = timeline_items
        self._periods = periods
        self._save_disabled = save_disabled
        self._commits = commits
        self.mouse = _Mouse()
        self.filled = {}
        self.clicked = []

    # -- queries ---------------------------------------------------------
    def evaluate(self, script, *args):
        if "workingtime-item" in script:
            return self._timeline_items
        if "selection.periods" in script:
            return self._periods
        if "ng-model" in script:  # datepicker model assignment
            return 2
        return 0

    def query_selector(self, selector):
        if "Continue" in selector:
            return _FakeButton(self, selector)
        if "Save" in selector:
            return _FakeButton(self, selector, disabled=self._save_disabled)
        if selector.startswith("#absence"):
            return _FakeButton(self, selector)
        return None

    def query_selector_all(self, selector):
        return []

    def fill(self, selector, value):
        self.filled[selector] = value

    def wait_for_timeout(self, ms):
        return None

    def wait_for_function(self, expr, timeout=None):
        # Mirrors "the wizard navigated away", the recipe's success signal.
        if self._commits:
            self.url = "http://localhost:3201/#/account/requests"
            return True
        raise TimeoutError("still on absence-edit")


class _FakeButton:
    def __init__(self, page, selector, disabled=False):
        self._page = page
        self._selector = selector
        self._disabled = disabled

    def is_visible(self):
        return True

    def is_disabled(self):
        return self._disabled

    def click(self):
        self._page.clicked.append(self._selector)


def _ctx(page):
    site_map = SimpleNamespace(mark_element_interacted=lambda *a, **k: None)
    return SimpleNamespace(
        aut_name="gadael",
        last_state_hash="deadbeef",
        runtime=SimpleNamespace(browser=SimpleNamespace(page=page), site_map=site_map),
    )


_ITEMS = [
    {"x": 320.0, "y": 350.0, "w": 29.0, "h": 77.0},
    {"x": 350.0, "y": 350.0, "w": 29.0, "h": 77.0},
    {"x": 380.0, "y": 350.0, "w": 29.0, "h": 77.0},
]
_P = SimpleNamespace(url="http://localhost:3201/#/account/requests/absence-edit")


def test_commits_when_the_wizard_navigates_away():
    page = _FakePage(timeline_items=_ITEMS, periods=5, commits=True)
    assert _handle_gadael_account_request_form(_ctx(page), _P) is True
    # Two timeline clicks are what produce selection.periods; without them the
    # request has no working periods and createDistribution() throws.
    assert len(page.mouse.clicks) == 2


def test_reports_failure_when_save_does_not_commit():
    """The false-positive that hid the bug: Save clicked, nothing created."""
    page = _FakePage(timeline_items=_ITEMS, periods=5, commits=False)
    assert _handle_gadael_account_request_form(_ctx(page), _P) is False


def test_reports_failure_when_timeline_yields_no_periods():
    page = _FakePage(timeline_items=_ITEMS, periods=0, commits=True)
    assert _handle_gadael_account_request_form(_ctx(page), _P) is False


def test_reports_failure_when_timeline_is_absent():
    page = _FakePage(timeline_items=[], periods=0, commits=True)
    assert _handle_gadael_account_request_form(_ctx(page), _P) is False
    assert page.mouse.clicks == []


def test_reports_failure_when_save_is_disabled():
    """distribution.completed false -> Save stays ng-disabled; never claim success."""
    page = _FakePage(timeline_items=_ITEMS, periods=5, save_disabled=True, commits=True)
    assert _handle_gadael_account_request_form(_ctx(page), _P) is False


def test_does_not_run_for_other_auts():
    page = _FakePage(timeline_items=_ITEMS, periods=5)
    ctx = _ctx(page)
    ctx.aut_name = "timeoff"
    assert _handle_gadael_account_request_form(ctx, _P) is False
    assert page.mouse.clicks == []


def test_aut_specific_recipes_are_off_by_default(monkeypatch):
    """A reported baseline must never include hand-written per-app recipes."""
    monkeypatch.delenv("ENABLE_AUT_SPECIFIC_RECIPES", raising=False)
    page = _FakePage(timeline_items=_ITEMS, periods=5, commits=True)
    assert _handle_gadael_account_request_form(_ctx(page), _P) is False
    assert page.mouse.clicks == []
