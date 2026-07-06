"""Tests for DeepAudit V2: Shadow Observer, ΔElements, Message Fingerprint,
CRUD Expectation Injection, Priority Weighting, and 3-Level Orchestrator."""

import hashlib
import os
import re
import sys
import unittest
from collections import deque
from unittest.mock import MagicMock, patch
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ---------------------------------------------------------------------------
# Minimal mocks
# ---------------------------------------------------------------------------


class _FakeBrowser:
    def __init__(self):
        self.last_action = None
        self.page = MagicMock()
        self._url = "http://localhost:3000"

    def execute(self, cmd):
        self.last_action = cmd
        return MagicMock(extra={"api_requests": [], "url_changed": False})

    def observe_state(self):
        return {"url": self._url, "html": "<html></html>", "title": "Test"}


class _FakeRuntime:
    def __init__(self):
        self.browser = _FakeBrowser()
        self.site_map = MagicMock()
        self.site_map.states = {}
        self.blackbox_coverage_tracker = MagicMock()
        self.blackbox_coverage_tracker.current_line_pct.return_value = 10.0
        self.blackbox_coverage_tracker.current_branch_pct.return_value = 5.0
        self.resource_pool = MagicMock()


class _V2Ctx:
    """Minimal mock of AgentContext with DeepAudit V2 fields."""
    def __init__(self, enable_v2=True):
        self.runtime = _FakeRuntime()
        self.aut_url = "http://localhost:3000"
        self.aut_name = "test"
        self._visited_links = set()
        self._interacted_url_selectors = set()
        self._recent_actions = []
        self._current_step = 0
        self._current_stage = "Initializing"
        self._last_coverage_pct = 10.0
        self._coverage_stall_count = 0
        self.plan = []
        self._loop_ctx = None
        self.cred_store = MagicMock()
        self._last_fill_payload = None
        self._last_fill_hash = None
        self._last_form_state_hash = ""

        # DeepAudit V2 fields
        self.enable_deep_audit_v2 = enable_v2
        self._shadow_observed = set()
        self._shadow_seen_count = {}
        self._shadow_last_snapshot = {}
        self._delta_elements_history = []
        self._delta_prev_element_count = 0
        self._msg_fingerprints = {}
        self._MSG_DECAY_BASE = 0.5
        self._crud_expectations = deque()
        self._deep_audit_level = 0
        self._level_step_counts = {0: 0, 1: 0, 2: 0}
        self._level_zero_stall = 0
        self._LEVEL_ESCALATION_THRESHOLD = 5

        # Fields needed by idle strategy
        self._bfs_tier1 = deque()
        self._bfs_tier2 = deque()
        self._bfs_tier3 = deque()
        self._bfs_scanned_pages = set()
        self._cold_storage = []
        self._page_stall_count = {}
        self._PAGE_STALL_THRESHOLD = 5
        self._major_state_generation = 0
        self._action_exec_count = {}
        self._action_family_exec_count = {}
        self._ACTION_REPEAT_CAP = 3
        self._ACTION_FAMILY_REPEAT_CAP = 3
        self._error_page_memory = {}
        self._seed_urls_visited = set()
        self._seed_url_list = []
        self._llm_done_check_count = 0
        self._llm_done_check_max = 0
        self.last_state_hash = "h1"
        self.viewport = MagicMock()


# ---------------------------------------------------------------------------
# Shadow Observer Tests
# ---------------------------------------------------------------------------


class TestShadowObserver(unittest.TestCase):
    """Test _shadow_observer_scan and _shadow_get_uninteracted."""

    def test_scan_discovers_new_elements(self):
        """Scan should discover new interactive elements and record them."""
        ctx = _V2Ctx()
        # Mock page.evaluate to return some selectors
        ctx.runtime.browser.page.evaluate.return_value = [
            "#btn-add", "#btn-edit", "a:text(\"Home\")"
        ]
        ctx.runtime.browser.page.url = "http://localhost:3000/page1"

        from main import _shadow_observer_scan
        with patch("main._normalize_url", return_value="http://localhost:3000/page1"):
            delta = _shadow_observer_scan(ctx)

        self.assertEqual(delta, 3)
        self.assertEqual(len(ctx._shadow_observed), 3)
        self.assertIn("http://localhost:3000/page1|#btn-add", ctx._shadow_observed)
        self.assertIn("http://localhost:3000/page1|#btn-edit", ctx._shadow_observed)

    def test_scan_second_call_no_new(self):
        """Second scan with same elements should return 0 delta."""
        ctx = _V2Ctx()
        ctx.runtime.browser.page.evaluate.return_value = ["#btn-add", "#btn-edit"]
        ctx.runtime.browser.page.url = "http://localhost:3000/page1"

        from main import _shadow_observer_scan
        with patch("main._normalize_url", return_value="http://localhost:3000/page1"):
            delta1 = _shadow_observer_scan(ctx)
            delta2 = _shadow_observer_scan(ctx)

        self.assertEqual(delta1, 2)
        self.assertEqual(delta2, 0)
        self.assertEqual(ctx._shadow_seen_count["http://localhost:3000/page1|#btn-add"], 2)
        self.assertEqual(ctx._shadow_seen_count["http://localhost:3000/page1|#btn-edit"], 2)

    def test_scan_new_page_new_elements(self):
        """Scanning a different page should discover new elements."""
        ctx = _V2Ctx()

        from main import _shadow_observer_scan
        # First page
        ctx.runtime.browser.page.evaluate.return_value = ["#btn-a"]
        ctx.runtime.browser.page.url = "http://localhost:3000/page1"
        with patch("main._normalize_url", return_value="http://localhost:3000/page1"):
            _shadow_observer_scan(ctx)

        # Second page
        ctx.runtime.browser.page.evaluate.return_value = ["#btn-b"]
        ctx.runtime.browser.page.url = "http://localhost:3000/page2"
        with patch("main._normalize_url", return_value="http://localhost:3000/page2"):
            delta = _shadow_observer_scan(ctx)

        self.assertEqual(delta, 1)
        self.assertEqual(len(ctx._shadow_observed), 2)

    def test_scan_disabled_returns_zero(self):
        """When V2 is disabled, scan should return 0."""
        ctx = _V2Ctx(enable_v2=False)
        from main import _shadow_observer_scan
        delta = _shadow_observer_scan(ctx)
        self.assertEqual(delta, 0)

    def test_get_uninteracted(self):
        """Should return elements in shadow_observed but not interacted."""
        ctx = _V2Ctx()
        ctx._shadow_observed = {
            "http://localhost:3000/p1|#btn-a",
            "http://localhost:3000/p1|#btn-b",
            "http://localhost:3000/p1|#btn-c",
        }
        ctx._interacted_url_selectors = {
            "http://localhost:3000/p1|#btn-b",
        }

        from main import _shadow_get_uninteracted
        result = _shadow_get_uninteracted(ctx)

        self.assertEqual(len(result), 2)
        urls_sels = {(r["url"], r["selector"]) for r in result}
        self.assertIn(("http://localhost:3000/p1", "#btn-a"), urls_sels)
        self.assertIn(("http://localhost:3000/p1", "#btn-c"), urls_sels)

    def test_get_uninteracted_disabled(self):
        """When V2 is disabled, return empty list."""
        ctx = _V2Ctx(enable_v2=False)
        ctx._shadow_observed = {"http://localhost:3000|#btn"}
        from main import _shadow_get_uninteracted
        result = _shadow_get_uninteracted(ctx)
        self.assertEqual(result, [])

    def test_get_forced_candidates_applies_threshold_and_same_page_priority(self):
        """Forced candidates should prefer same-page high-frequency elements."""
        ctx = _V2Ctx()
        ctx._shadow_observed = {
            "http://localhost:3000/p1|#btn-a",
            "http://localhost:3000/p2|#btn-b",
            "http://localhost:3000/p2|#btn-c",
        }
        ctx._shadow_seen_count = {
            "http://localhost:3000/p1|#btn-a": 5,
            "http://localhost:3000/p2|#btn-b": 4,
            "http://localhost:3000/p2|#btn-c": 2,
        }

        from main import _shadow_get_forced_candidates
        result = _shadow_get_forced_candidates(
            ctx,
            current_url="http://localhost:3000/p2",
            limit=2,
        )

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["url"], "http://localhost:3000/p2")
        self.assertEqual(result[0]["selector"], "#btn-b")
        self.assertEqual(result[0]["seen_count"], 4)
        self.assertEqual(result[0]["same_page"], 1)
        self.assertEqual(result[1]["url"], "http://localhost:3000/p1")
        self.assertEqual(result[1]["selector"], "#btn-a")
        self.assertEqual(result[1]["seen_count"], 5)
        self.assertEqual(result[1]["same_page"], 0)


# ---------------------------------------------------------------------------
# Message Fingerprint Tests
# ---------------------------------------------------------------------------


class TestMessageFingerprint(unittest.TestCase):
    """Test _msg_fingerprint_weight."""

    def test_first_occurrence_weight_one(self):
        """First message occurrence should have weight 1.0."""
        ctx = _V2Ctx()
        from main import _msg_fingerprint_weight
        with patch("main._log"):
            weight = _msg_fingerprint_weight(ctx, "Error: invalid input")
        self.assertAlmostEqual(weight, 1.0)

    def test_second_occurrence_decayed(self):
        """Second occurrence should have weight = decay_base."""
        ctx = _V2Ctx()
        from main import _msg_fingerprint_weight
        with patch("main._log"):
            _msg_fingerprint_weight(ctx, "Error: invalid input")
            weight2 = _msg_fingerprint_weight(ctx, "Error: invalid input")
        self.assertAlmostEqual(weight2, 0.5)

    def test_third_occurrence_further_decayed(self):
        """Third occurrence should have weight = decay_base^2."""
        ctx = _V2Ctx()
        from main import _msg_fingerprint_weight
        with patch("main._log"):
            _msg_fingerprint_weight(ctx, "Error: invalid input")
            _msg_fingerprint_weight(ctx, "Error: invalid input")
            weight3 = _msg_fingerprint_weight(ctx, "Error: invalid input")
        self.assertAlmostEqual(weight3, 0.25)

    def test_different_messages_independent(self):
        """Different messages should have independent counters."""
        ctx = _V2Ctx()
        from main import _msg_fingerprint_weight
        with patch("main._log"):
            _msg_fingerprint_weight(ctx, "Error A")
            _msg_fingerprint_weight(ctx, "Error A")
            weight_b = _msg_fingerprint_weight(ctx, "Error B")
        self.assertAlmostEqual(weight_b, 1.0)

    def test_whitespace_normalization(self):
        """Messages with different whitespace should be treated as same."""
        ctx = _V2Ctx()
        from main import _msg_fingerprint_weight
        with patch("main._log"):
            _msg_fingerprint_weight(ctx, "  Error:  invalid  input  ")
            weight2 = _msg_fingerprint_weight(ctx, "Error: invalid input")
        self.assertAlmostEqual(weight2, 0.5)

    def test_empty_message_returns_one(self):
        """Empty message should return weight 1.0 and not be tracked."""
        ctx = _V2Ctx()
        from main import _msg_fingerprint_weight
        weight = _msg_fingerprint_weight(ctx, "")
        self.assertAlmostEqual(weight, 1.0)
        self.assertEqual(len(ctx._msg_fingerprints), 0)


# ---------------------------------------------------------------------------
# Level Orchestrator Tests
# ---------------------------------------------------------------------------


class TestLevelOrchestrator(unittest.TestCase):
    """Test _update_deep_audit_level escalation and de-escalation."""

    def test_no_escalation_when_disabled(self):
        """Level should not change when V2 is disabled."""
        ctx = _V2Ctx(enable_v2=False)
        from main import _update_deep_audit_level
        with patch("main._log"):
            _update_deep_audit_level(ctx, 0)
        self.assertEqual(ctx._deep_audit_level, 0)

    def test_escalate_to_level1_after_threshold(self):
        """Should escalate to Level 1 after threshold stalls with no ΔElem."""
        ctx = _V2Ctx()
        ctx._LEVEL_ESCALATION_THRESHOLD = 3
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.return_value = 10.0
        ctx._last_coverage_pct = 10.0

        from main import _update_deep_audit_level
        with patch("main._log"):
            for _ in range(3):
                _update_deep_audit_level(ctx, delta_elements=0)

        self.assertEqual(ctx._deep_audit_level, 1)

    def test_escalate_to_level2(self):
        """Should escalate from Level 1 to Level 2."""
        ctx = _V2Ctx()
        ctx._LEVEL_ESCALATION_THRESHOLD = 2
        ctx._deep_audit_level = 1
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.return_value = 10.0
        ctx._last_coverage_pct = 10.0

        from main import _update_deep_audit_level
        with patch("main._log"):
            for _ in range(2):
                _update_deep_audit_level(ctx, delta_elements=0)

        self.assertEqual(ctx._deep_audit_level, 2)

    def test_deescalate_on_coverage_growth(self):
        """Should de-escalate to Level 0 when coverage grows."""
        ctx = _V2Ctx()
        ctx._deep_audit_level = 2
        ctx._last_coverage_pct = 10.0
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.return_value = 11.0

        from main import _update_deep_audit_level
        with patch("main._log"):
            _update_deep_audit_level(ctx, delta_elements=0)

        self.assertEqual(ctx._deep_audit_level, 0)

    def test_deescalate_on_large_delta(self):
        """Should de-escalate to Level 0 when ΔElements > 2."""
        ctx = _V2Ctx()
        ctx._deep_audit_level = 1
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.return_value = 10.0
        ctx._last_coverage_pct = 10.0

        from main import _update_deep_audit_level
        with patch("main._log"):
            _update_deep_audit_level(ctx, delta_elements=5)

        self.assertEqual(ctx._deep_audit_level, 0)

    def test_level_step_counts_tracked(self):
        """Step counts should be tracked per level."""
        ctx = _V2Ctx()
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.return_value = 10.0
        ctx._last_coverage_pct = 10.0

        from main import _update_deep_audit_level
        with patch("main._log"):
            _update_deep_audit_level(ctx, delta_elements=0)
            _update_deep_audit_level(ctx, delta_elements=0)

        self.assertEqual(ctx._level_step_counts[0], 2)


# ---------------------------------------------------------------------------
# Priority Weighting Tests
# ---------------------------------------------------------------------------


class _FakeElement:
    def __init__(self, text="", selector="", element_type="button",
                 triggered_api_requests=False):
        self.text = text
        self.selector = selector
        self.element_type = element_type
        self.triggered_api_requests = triggered_api_requests
        self.api_request_count = 0
        self._repeat_penalty = 0
        self._shadow_priority = 1
        self._delta_yield = 1


class TestPriorityWeighting(unittest.TestCase):
    """Test _idle_element_sort_key with V2 shadow/delta annotations."""

    def test_shadow_priority_sorts_first(self):
        """Shadow-unseen elements (priority=0) should sort before normal (1)."""
        from strategies.exploration import _idle_element_sort_key

        el_shadow = _FakeElement("Add", "#btn-add")
        el_shadow._shadow_priority = 0

        el_normal = _FakeElement("Edit", "#btn-edit")
        el_normal._shadow_priority = 1

        key_shadow = _idle_element_sort_key(("uid1", el_shadow))
        key_normal = _idle_element_sort_key(("uid2", el_normal))

        self.assertLess(key_shadow, key_normal)

    def test_delta_yield_sorts_high_yield_first(self):
        """High-yield pages (delta_yield=0) should sort before normal (1)."""
        from strategies.exploration import _idle_element_sort_key

        el_high = _FakeElement("Save", "#btn-save")
        el_high._delta_yield = 0
        el_high._shadow_priority = 1

        el_low = _FakeElement("View", "#btn-view")
        el_low._delta_yield = 1
        el_low._shadow_priority = 1

        key_high = _idle_element_sort_key(("uid1", el_high))
        key_low = _idle_element_sort_key(("uid2", el_low))

        self.assertLess(key_high, key_low)

    def test_repeat_penalty_trumps_shadow(self):
        """Repeat penalty should always sort after shadow priority."""
        from strategies.exploration import _idle_element_sort_key

        el_penalized = _FakeElement("Add", "#btn-add")
        el_penalized._repeat_penalty = 1
        el_penalized._shadow_priority = 0

        el_fresh = _FakeElement("Edit", "#btn-edit")
        el_fresh._repeat_penalty = 0
        el_fresh._shadow_priority = 1

        key_pen = _idle_element_sort_key(("uid1", el_penalized))
        key_fresh = _idle_element_sort_key(("uid2", el_fresh))

        self.assertGreater(key_pen, key_fresh)


# ---------------------------------------------------------------------------
# CRUD Expectation Tests
# ---------------------------------------------------------------------------


class TestCRUDExpectation(unittest.TestCase):
    """Test _try_crud_expectation."""

    def test_execute_expectation(self):
        """Should navigate and click the first CRUD expectation."""
        ctx = _V2Ctx()
        ctx._crud_expectations.append({
            "url": "http://localhost:3000/entity/1",
            "selector": "#btn-edit",
            "text": "Edit",
            "step": 10,
        })

        from strategies.exploration import _try_crud_expectation
        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan", create=True):
            result = _try_crud_expectation(ctx)

        self.assertEqual(result, "CONTINUE")
        self.assertIn(
            "http://localhost:3000/entity/1|#btn-edit",
            ctx._interacted_url_selectors,
        )

    def test_skip_already_interacted(self):
        """Should skip expectations that are already interacted."""
        ctx = _V2Ctx()
        ctx._interacted_url_selectors.add("http://localhost:3000/e/1|#btn-edit")
        ctx._crud_expectations.append({
            "url": "http://localhost:3000/e/1",
            "selector": "#btn-edit",
            "text": "Edit",
            "step": 10,
        })

        from strategies.exploration import _try_crud_expectation
        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan", create=True):
            result = _try_crud_expectation(ctx)

        self.assertEqual(result, "DONE")

    def test_empty_queue_returns_done(self):
        """Empty queue should return DONE."""
        ctx = _V2Ctx()

        from strategies.exploration import _try_crud_expectation
        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._log_plan", create=True):
            result = _try_crud_expectation(ctx)

        self.assertEqual(result, "DONE")


# ---------------------------------------------------------------------------
# ΔElements History Tests
# ---------------------------------------------------------------------------


class TestDeltaElementsHistory(unittest.TestCase):
    """Test that ΔElements tracking records history correctly."""

    def test_history_recorded_on_new_elements(self):
        """History entry should be created when new elements found."""
        ctx = _V2Ctx()
        ctx._current_step = 5
        ctx.runtime.browser.page.evaluate.return_value = ["#a", "#b", "#c"]
        ctx.runtime.browser.page.url = "http://localhost:3000/p1"

        from main import _shadow_observer_scan
        with patch("main._normalize_url", return_value="http://localhost:3000/p1"):
            _shadow_observer_scan(ctx)

        self.assertEqual(len(ctx._delta_elements_history), 1)
        entry = ctx._delta_elements_history[0]
        self.assertEqual(entry["delta"], 3)
        self.assertEqual(entry["total"], 3)
        self.assertEqual(entry["step"], 5)

    def test_history_not_recorded_when_no_change_and_empty(self):
        """No history entry when nothing new AND history is empty."""
        ctx = _V2Ctx()
        ctx.runtime.browser.page.evaluate.return_value = []
        ctx.runtime.browser.page.url = "http://localhost:3000/p1"

        from main import _shadow_observer_scan
        with patch("main._normalize_url", return_value="http://localhost:3000/p1"):
            _shadow_observer_scan(ctx)

        self.assertEqual(len(ctx._delta_elements_history), 0)


# ---------------------------------------------------------------------------
# Integration: V2 fields in AgentContext
# ---------------------------------------------------------------------------


class TestAgentContextV2Fields(unittest.TestCase):
    """Verify that AgentContext has all V2 fields with proper defaults."""

    def test_v2_fields_exist(self):
        """All V2 fields should be present in AgentContext."""
        from main import AgentContext
        import inspect
        source = inspect.getsource(AgentContext)

        v2_fields = [
            "enable_deep_audit_v2",
            "_shadow_observed",
            "_shadow_seen_count",
            "_shadow_last_snapshot",
            "_delta_elements_history",
            "_delta_prev_element_count",
            "_msg_fingerprints",
            "_MSG_DECAY_BASE",
            "_crud_expectations",
            "_deep_audit_level",
            "_level_step_counts",
            "_level_zero_stall",
            "_LEVEL_ESCALATION_THRESHOLD",
            "_action_family_exec_count",
            "_ACTION_FAMILY_REPEAT_CAP",
        ]
        for f in v2_fields:
            self.assertIn(f, source, f"AgentContext missing field: {f}")


if __name__ == "__main__":
    unittest.main()
