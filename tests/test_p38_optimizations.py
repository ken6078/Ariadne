"""Unit tests for P38 optimizations (P1–P5).

P1: Modal Form-Filler — after idle click opens modal, detect+fill+submit
P2: Save-Button Affinity — after idle toggle/checkbox/select, click Save
P3: URL Normalization — strip noisy query params (date, department, page)
P4: Input Priority Boost — checkbox/toggle/select ranked above text inputs
P5: Strategy Switching — coverage stall detection → deep interaction mode
"""

import re
import sys
import os
import unittest
from collections import deque
from dataclasses import dataclass, field
from unittest.mock import MagicMock, patch, PropertyMock
from typing import Any, Dict, List, Optional

# Ensure project root is on sys.path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from main import (
    _normalize_url,
    _NOISE_QUERY_PARAMS,
    _SAVE_BUTTON_TEXT_PATTERNS,
    _STALL_THRESHOLD,
    _handle_idle_strategy,
    _CRUD_ACTION_PATTERNS,
    _derive_self_bootstrap_urls,
    _prime_self_bootstrap_queue,
    _run_workflow_cycle_refresh,
)
from agent_framework.core import DirectedGraph, InteractiveElement, CRUDIntent, StateNode


# ══════════════════════════════════════════════════════════════════════
# P3: URL Normalization
# ══════════════════════════════════════════════════════════════════════

class TestURLNormalization(unittest.TestCase):
    """P3: Verify that noisy query params are stripped from URLs."""

    def test_strip_date_param(self):
        url = "http://localhost:3001/teamview?date=2026-03-15"
        self.assertEqual(_normalize_url(url), "http://localhost:3001/teamview")

    def test_strip_department_param(self):
        """'department' is no longer a noise param (was AUT-specific)."""
        url = "http://localhost:3001/teamview?department=5"
        result = _normalize_url(url)
        # department is now preserved as a meaningful param
        self.assertIn("department=5", result)

    def test_strip_multiple_noise_params(self):
        url = "http://localhost:3001/teamview?date=2026-03&department=5&page=2"
        result = _normalize_url(url)
        # date and page are noise; department is preserved
        self.assertNotIn("date=", result)
        self.assertNotIn("page=", result)
        self.assertIn("department=5", result)

    def test_preserve_non_noise_params(self):
        url = "http://localhost:3001/users?role=admin"
        self.assertEqual(_normalize_url(url), "http://localhost:3001/users?role=admin")

    def test_mixed_params(self):
        url = "http://localhost:3001/calendar?date=2026-03&user_id=42"
        result = _normalize_url(url)
        self.assertIn("user_id=42", result)
        self.assertNotIn("date=", result)

    def test_no_query_string(self):
        url = "http://localhost:3001/settings/general"
        self.assertEqual(_normalize_url(url), "http://localhost:3001/settings/general")

    def test_strip_fragment_still_works(self):
        url = "http://localhost:3001/page#section"
        self.assertEqual(_normalize_url(url), "http://localhost:3001/page")

    def test_preserve_hash_router_route(self):
        url = "http://localhost:3201/#/login"
        self.assertEqual(_normalize_url(url), "http://localhost:3201#/login")

    def test_preserve_hashbang_router_route(self):
        url = "http://localhost:3201/#!/admin/"
        self.assertEqual(_normalize_url(url), "http://localhost:3201#!/admin")

    def test_hash_router_route_keeps_filtered_query(self):
        url = "http://localhost:3201/?date=2026-05&tenant=demo#/login"
        self.assertEqual(_normalize_url(url), "http://localhost:3201?tenant=demo#/login")

    def test_strip_trailing_slash(self):
        url = "http://localhost:3001/settings/"
        self.assertEqual(_normalize_url(url), "http://localhost:3001/settings")

    def test_collapse_teamview_variants(self):
        """Teamview URL variants should collapse (department now preserved)."""
        variants = [
            "http://localhost:3001/teamview?date=2026-03-01",
            "http://localhost:3001/teamview?date=2026-03-15",
            "http://localhost:3001/teamview?date=2026-04-01",
            "http://localhost:3001/teamview?department=1",
            "http://localhost:3001/teamview?department=2&date=2026-03",
            "http://localhost:3001/teamview?page=2&date=2026-03",
            "http://localhost:3001/teamview?date=2026-03&sort=name",
            "http://localhost:3001/teamview",
        ]
        normalized = set(_normalize_url(v) for v in variants)
        # department=1 and department=2 are now distinct (not noise)
        self.assertLessEqual(len(normalized), 4)

    def test_noise_params_set_completeness(self):
        """All expected noise params are in the set (no AUT-specific terms)."""
        expected = {"date", "page", "year", "month", "day",
                    "start_date", "end_date", "sort", "order", "t", "_",
                    # session tokens that appear as query params (JSP/ASP/PHP/CF)
                    "jsessionid", "sessionid", "phpsessid", "cfid", "cftoken"}
        self.assertEqual(_NOISE_QUERY_PARAMS, frozenset(expected))

    def test_sort_param_stripped(self):
        url = "http://localhost:3001/list?sort=asc&order=name"
        result = _normalize_url(url)
        self.assertNotIn("sort=", result)
        self.assertNotIn("order=", result)

    def test_drop_blank_query_values(self):
        url = "http://localhost:3001/audit/email/?start_date=&end_date=&user_id="
        self.assertEqual(_normalize_url(url), "http://localhost:3001/audit/email")


# ══════════════════════════════════════════════════════════════════════
# P4: Input Priority Boost
# ══════════════════════════════════════════════════════════════════════

class TestInputPriorityBoost(unittest.TestCase):
    """P4: Verify that checkbox/toggle/select elements are ranked higher
    than generic text inputs in the idle strategy sort key."""

    def _make_element(self, etype: str, selector: str = "", text: str = "") -> InteractiveElement:
        return InteractiveElement(
            selector=selector or f"#{etype}",
            tag=etype if etype in ("button", "select") else "input",
            text=text or etype,
            element_type=etype,
        )

    def test_checkbox_selector_ranked_highest(self):
        """Elements with 'checkbox' in selector get priority 0."""
        checkbox = self._make_element("input", selector="input[type=checkbox]#schedule_mon")
        button = self._make_element("button")
        text_input = self._make_element("input", selector="input#name")

        # Simulate the sort key logic from _handle_idle_strategy
        def sort_key(el):
            api_score = 0 if el.triggered_api_requests else 1
            combined_text = f"{el.text} {el.selector}"
            crud_score = 0 if _CRUD_ACTION_PATTERNS.search(combined_text) else 1
            sel_lower = el.selector.lower()
            is_checkbox = "checkbox" in sel_lower or "toggle" in sel_lower or "switch" in sel_lower
            is_select = el.element_type == "select"
            if is_checkbox or is_select:
                type_priority_val = 0
            else:
                type_priority = {"button": 1, "input": 2, "textarea": 2, "link": 3}
                type_priority_val = type_priority.get(el.element_type, 4)
            return (api_score, crud_score, type_priority_val)

        # Checkbox should have lower sort value (higher priority) than button and input
        self.assertLess(sort_key(checkbox), sort_key(button))
        self.assertLess(sort_key(checkbox), sort_key(text_input))

    def test_select_ranked_highest(self):
        """Select elements get priority 0."""
        select_el = self._make_element("select", selector="select#country")
        button = self._make_element("button")

        def sort_key(el):
            api_score = 0 if el.triggered_api_requests else 1
            combined_text = f"{el.text} {el.selector}"
            crud_score = 0 if _CRUD_ACTION_PATTERNS.search(combined_text) else 1
            sel_lower = el.selector.lower()
            is_checkbox = "checkbox" in sel_lower or "toggle" in sel_lower or "switch" in sel_lower
            is_select = el.element_type == "select"
            if is_checkbox or is_select:
                type_priority_val = 0
            else:
                type_priority = {"button": 1, "input": 2, "textarea": 2, "link": 3}
                type_priority_val = type_priority.get(el.element_type, 4)
            return (api_score, crud_score, type_priority_val)

        self.assertLess(sort_key(select_el), sort_key(button))

    def test_toggle_selector_boosted(self):
        """Elements with 'toggle' in selector get priority 0."""
        toggle = self._make_element("input", selector="input.toggle-switch")

        def sort_key(el):
            sel_lower = el.selector.lower()
            is_checkbox = "checkbox" in sel_lower or "toggle" in sel_lower or "switch" in sel_lower
            is_select = el.element_type == "select"
            if is_checkbox or is_select:
                return 0
            type_priority = {"button": 1, "input": 2, "textarea": 2, "link": 3}
            return type_priority.get(el.element_type, 4)

        self.assertEqual(sort_key(toggle), 0)

    def test_link_still_lowest_priority(self):
        """Links should have the lowest type priority."""
        link = self._make_element("link", selector="a.nav")
        link.element_type = "link"
        text_input = self._make_element("input", selector="input#name")

        def sort_key(el):
            sel_lower = el.selector.lower()
            is_checkbox = "checkbox" in sel_lower or "toggle" in sel_lower or "switch" in sel_lower
            is_select = el.element_type == "select"
            if is_checkbox or is_select:
                return 0
            type_priority = {"button": 1, "input": 2, "textarea": 2, "link": 3}
            return type_priority.get(el.element_type, 4)

        self.assertGreater(sort_key(link), sort_key(text_input))


# ══════════════════════════════════════════════════════════════════════
# P2: Save-Button Affinity
# ══════════════════════════════════════════════════════════════════════

class TestSaveButtonAffinity(unittest.TestCase):
    """P2: Verify save button text patterns match expected buttons."""

    def test_matches_save(self):
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Save"))

    def test_matches_submit(self):
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Submit"))

    def test_matches_apply(self):
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Apply Changes"))

    def test_matches_confirm(self):
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Confirm"))

    def test_matches_update(self):
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Update Settings"))

    def test_no_match_cancel(self):
        self.assertIsNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Cancel"))

    def test_no_match_close(self):
        self.assertIsNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Close"))

    def test_case_insensitive(self):
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("SAVE"))
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("save"))


# ══════════════════════════════════════════════════════════════════════
# P1: Modal Form-Filler
# ══════════════════════════════════════════════════════════════════════

class TestModalFormFiller(unittest.TestCase):
    """P1: Verify _idle_fill_modal_if_present detects modals with forms."""

    def test_overlay_has_form_fields_imported(self):
        """Ensure the _overlay_has_form_fields function exists and is callable."""
        from main import _overlay_has_form_fields
        self.assertTrue(callable(_overlay_has_form_fields))

    def test_idle_fill_modal_if_present_imported(self):
        """Ensure the new _idle_fill_modal_if_present function exists."""
        from main import _idle_fill_modal_if_present
        self.assertTrue(callable(_idle_fill_modal_if_present))

    def test_modal_filler_returns_false_without_browser_page(self):
        """If browser has no 'page' attribute, function returns False."""
        from main import _idle_fill_modal_if_present
        ctx = MagicMock()
        ctx.runtime.browser = MagicMock(spec=[])  # No 'page' attribute
        self.assertFalse(_idle_fill_modal_if_present(ctx))


# ══════════════════════════════════════════════════════════════════════
# P5: Strategy Switching (coverage stall detection)
# ══════════════════════════════════════════════════════════════════════

class TestStrategySwitching(unittest.TestCase):
    """P5: Verify coverage stall detection and mode switching."""

    def test_stall_threshold_default(self):
        """Default stall threshold is 8 steps (lowered from 15 in P39)."""
        self.assertEqual(_STALL_THRESHOLD, 8)

    def test_update_coverage_stall_enters_deep_mode(self):
        """After _STALL_THRESHOLD consecutive stalls, deep mode activates."""
        from main import _update_coverage_stall

        ctx = MagicMock()
        ctx._coverage_stall_count = 0
        ctx._last_coverage_pct = 40.0
        ctx._last_branch_coverage_pct = 10.0
        ctx._deep_interaction_mode = False
        ctx._page_stall_count = {}
        ctx._PAGE_STALL_THRESHOLD = 5
        ctx._cold_storage = []
        ctx._major_state_generation = 0

        # Mock tracker to return the same coverage (stall)
        tracker = MagicMock()
        tracker.current_line_pct.return_value = 40.0
        tracker.current_branch_pct.return_value = 10.0
        ctx.runtime.blackbox_coverage_tracker = tracker

        # Simulate _STALL_THRESHOLD steps of zero gain
        for _ in range(_STALL_THRESHOLD):
            _update_coverage_stall(ctx)

        self.assertTrue(ctx._deep_interaction_mode)

    def test_update_coverage_stall_resets_on_growth(self):
        """Coverage growth resets stall counter and exits deep mode."""
        from main import _update_coverage_stall

        ctx = MagicMock()
        ctx._coverage_stall_count = 10
        ctx._last_coverage_pct = 40.0
        ctx._last_branch_coverage_pct = 10.0
        ctx._deep_interaction_mode = True
        ctx._page_stall_count = {}
        ctx._PAGE_STALL_THRESHOLD = 5
        ctx._cold_storage = []
        ctx._major_state_generation = 0

        tracker = MagicMock()
        tracker.current_line_pct.return_value = 41.0  # Growth!
        tracker.current_branch_pct.return_value = 10.0
        ctx.runtime.blackbox_coverage_tracker = tracker

        _update_coverage_stall(ctx)

        self.assertFalse(ctx._deep_interaction_mode)


class TestIdleEfficiencyHeuristics(unittest.TestCase):
    """Verify generic repeat-pruning heuristics for workflow-heavy apps."""

    def test_family_repeat_penalty_applies_across_sibling_pages(self):
        from strategies.exploration import _idle_family_action_key, _idle_repeat_penalty

        ctx = MagicMock()
        ctx._action_exec_count = {}
        ctx._action_family_exec_count = {}
        ctx._ACTION_REPEAT_CAP = 3
        ctx._ACTION_FAMILY_REPEAT_CAP = 3

        element = InteractiveElement(
            selector="button.save",
            tag="button",
            text="Save changes",
            element_type="button",
        )
        url = "http://localhost:3001/users/edit/7"
        ctx._action_family_exec_count[_idle_family_action_key(url, element)] = 3

        self.assertEqual(_idle_repeat_penalty(ctx, url, element), 1)

    def test_stale_filter_select_is_pruned_as_low_yield(self):
        from strategies.exploration import _is_low_yield_idle_element

        ctx = MagicMock()
        ctx._page_stall_count = {"http://localhost:3001/audit/email?user_id=1": 2}
        ctx._action_exec_count = {}
        ctx._action_family_exec_count = {}
        ctx._ACTION_REPEAT_CAP = 3
        ctx._ACTION_FAMILY_REPEAT_CAP = 3

        state_node = MagicMock()
        state_node.url = "http://localhost:3001/audit/email?start_date=&end_date=&user_id=1"
        state_node.visit_count = 5

        element = InteractiveElement(
            selector='select[name="user_id"]',
            tag="select",
            text="Employee to filter by",
            element_type="select",
        )

        self.assertTrue(_is_low_yield_idle_element(ctx, state_node, element))


class TestSelfBootstrapQueue(unittest.TestCase):
    """Verify generic self-bootstrap routing when explicit seeding is disabled."""

    def test_derive_self_bootstrap_urls_prefers_create_and_register_routes(self):
        ctx = MagicMock()
        ctx.aut_url = "http://localhost:3004"
        ctx._knowledge_routes = {
            "http://localhost:3004/boards/new",
            "http://localhost:3004/register",
            "http://localhost:3004/users/5",
            "http://localhost:3004/reports",
        }
        ctx.runtime.site_map.states = {
            "s1": MagicMock(
                url="http://localhost:3004/posts/create",
                is_virtual=False,
                elements=[1, 2, 3],
                success_captured=False,
            ),
            "s2": MagicMock(
                url="http://localhost:3004/admin/invite",
                is_virtual=False,
                elements=[1],
                success_captured=False,
            ),
            "s3": MagicMock(
                url="http://localhost:3004/users/42",
                is_virtual=False,
                elements=[],
                success_captured=False,
            ),
            "s4": MagicMock(
                url="http://localhost:3005/register",
                is_virtual=False,
                elements=[],
                success_captured=False,
            ),
        }

        routes = _derive_self_bootstrap_urls(ctx, limit=6)

        self.assertIn("http://localhost:3004/register", routes)
        self.assertIn("http://localhost:3004/posts/create", routes)
        self.assertIn("http://localhost:3004/admin/invite", routes)
        self.assertNotIn("http://localhost:3004/users/5", routes)
        self.assertNotIn("http://localhost:3004/users/42", routes)
        self.assertNotIn("http://localhost:3005/register", routes)
        self.assertLess(routes.index("http://localhost:3004/register"), routes.index("http://localhost:3004/boards/new"))

    def test_declared_spa_bootstrap_route_survives_login_tier_heuristic(self):
        ctx = MagicMock()
        ctx.aut_url = "http://localhost:3201/"
        ctx._self_bootstrap_url_list = ["#/login/createfirstadmin"]
        ctx._knowledge_routes = set()
        ctx.runtime.site_map.states = {}

        routes = _derive_self_bootstrap_urls(ctx, limit=2)

        self.assertEqual(routes, ["http://localhost:3201#/login/createfirstadmin"])

    def test_prime_self_bootstrap_queue_injects_unseen_routes_into_tier2(self):
        ctx = MagicMock()
        ctx._bfs_tier1 = deque(["http://localhost:3004/existing"])
        ctx._bfs_tier2 = deque(["http://localhost:3004/posts/create"])
        ctx._bfs_tier3 = deque()
        ctx._visited_links = {"http://localhost:3004/register"}
        ctx._blacklisted_page_families = {}

        with patch("main._derive_self_bootstrap_urls", return_value=[
            "http://localhost:3004/register",
            "http://localhost:3004/posts/create",
            "http://localhost:3004/admin/invite",
            "http://localhost:3004/boards/new",
        ]), patch("main._log"):
            count = _prime_self_bootstrap_queue(ctx, limit=3, reason="test")

        self.assertEqual(count, 2)
        self.assertEqual(
            list(ctx._bfs_tier2),
            [
                "http://localhost:3004/admin/invite",
                "http://localhost:3004/boards/new",
                "http://localhost:3004/posts/create",
            ],
        )

    def test_workflow_cycle_refresh_combines_bootstrap_graph_and_awaken(self):
        ctx = MagicMock()
        ctx.enable_self_bootstrap = True
        ctx._cold_storage = [{"url": "http://localhost:3004/stuck"}]

        with patch("main._prime_self_bootstrap_queue", return_value=2) as boot_mock, \
             patch("main._prime_runtime_graph_queue", return_value=3) as graph_mock, \
             patch("main._awaken_cold_storage", return_value=0) as awaken_mock, \
             patch("main._log"):
            total = _run_workflow_cycle_refresh(ctx, reason="unit")

        self.assertEqual(total, 5)
        boot_mock.assert_called_once()
        graph_mock.assert_called_once()
        awaken_mock.assert_not_called()

    def test_workflow_cycle_refresh_falls_back_to_cold_storage_awaken(self):
        ctx = MagicMock()
        ctx.enable_self_bootstrap = True
        ctx._cold_storage = [{"url": "http://localhost:3004/stuck"}]

        with patch("main._prime_self_bootstrap_queue", return_value=0), \
             patch("main._prime_runtime_graph_queue", return_value=0), \
             patch("main._awaken_cold_storage", return_value=2) as awaken_mock, \
             patch("main._log"):
            total = _run_workflow_cycle_refresh(ctx, reason="unit")

        self.assertEqual(total, 2)
        awaken_mock.assert_called_once()


class TestShadowForcedInteraction(unittest.TestCase):
    """Verify forced shadow interactions are attempted before graph idle work."""

    def test_idle_strategy_uses_forced_shadow_budget_first(self):
        ctx = MagicMock()
        ctx.enable_deep_audit_v2 = True
        ctx._interacted_url_selectors = set()
        ctx._crud_expectations = []
        ctx.runtime.site_map = MagicMock()
        ctx.runtime.site_map.get_all_uninteracted.return_value = [("uid1", MagicMock())]
        ctx.runtime.browser.observe_state.return_value = {"url": "http://localhost:3000/current"}
        ctx.runtime.browser.execute.return_value = MagicMock(extra={"api_requests": [], "url_changed": False})

        with patch("main._shadow_get_forced_candidates", return_value=[
            {
                "url": "http://localhost:3000/forced",
                "selector": "#btn-force",
                "seen_count": 4,
                "same_page": 0,
            }
        ]), \
             patch("main._SHADOW_FORCE_INTERACTION_BUDGET", 3), \
             patch("main._log_plan", create=True), \
             patch("strategies.exploration._log"), \
             patch("strategies.exploration._think"):
            result = _handle_idle_strategy(ctx)

        self.assertEqual(result, "CONTINUE")
        self.assertIn("http://localhost:3000/forced|#btn-force", ctx._interacted_url_selectors)
        self.assertEqual(ctx.runtime.browser.execute.call_count, 2)
        first_action = ctx.runtime.browser.execute.call_args_list[0].args[0]
        second_action = ctx.runtime.browser.execute.call_args_list[1].args[0]
        self.assertEqual(first_action.action_name, "navigate")
        self.assertEqual(first_action.params["url"], "http://localhost:3000/forced")
        self.assertEqual(second_action.action_name, "click")
        self.assertEqual(second_action.params["selector"], "#btn-force")
        ctx.runtime.site_map.get_all_uninteracted.assert_not_called()

    def test_update_coverage_stall_resets_on_branch_growth(self):
        """Branch-only growth should also reset the stall counter."""
        from main import _update_coverage_stall

        ctx = MagicMock()
        ctx._coverage_stall_count = 6
        ctx._last_coverage_pct = 40.0
        ctx._last_branch_coverage_pct = 10.0
        ctx._deep_interaction_mode = True
        ctx._page_stall_count = {}
        ctx._PAGE_STALL_THRESHOLD = 5
        ctx._cold_storage = []
        ctx._major_state_generation = 0

        tracker = MagicMock()
        tracker.current_line_pct.return_value = 40.0
        tracker.current_branch_pct.return_value = 10.5
        ctx.runtime.blackbox_coverage_tracker = tracker

        _update_coverage_stall(ctx)

        self.assertFalse(ctx._deep_interaction_mode)
        self.assertEqual(ctx._coverage_stall_count, 0)
        self.assertEqual(ctx._last_coverage_pct, 40.0)
        self.assertEqual(ctx._last_branch_coverage_pct, 10.5)

    def test_update_coverage_stall_handles_exception(self):
        """If tracker.current_line_pct() raises, function returns silently."""
        from main import _update_coverage_stall

        ctx = MagicMock()
        ctx._coverage_stall_count = 5
        ctx._last_coverage_pct = 40.0
        ctx._last_branch_coverage_pct = 10.0
        ctx._deep_interaction_mode = False
        ctx._page_stall_count = {}
        ctx._PAGE_STALL_THRESHOLD = 5

        tracker = MagicMock()
        tracker.current_line_pct.side_effect = Exception("No data")
        ctx.runtime.blackbox_coverage_tracker = tracker

        # Should not raise
        _update_coverage_stall(ctx)
        # Stall count unchanged
        self.assertEqual(ctx._coverage_stall_count, 5)

    def test_update_coverage_stall_respects_cooldown(self):
        """P5 should not re-enter deep mode while cooldown is active."""
        from main import _update_coverage_stall

        ctx = MagicMock()
        ctx._coverage_stall_count = _STALL_THRESHOLD - 1
        ctx._last_coverage_pct = 40.0
        ctx._last_branch_coverage_pct = 10.0
        ctx._deep_interaction_mode = False
        ctx._p5_cooldown_until_step = 100
        ctx._current_step = 95
        ctx._page_stall_count = {}
        ctx._PAGE_STALL_THRESHOLD = 5
        ctx._cold_storage = []
        ctx._major_state_generation = 0

        tracker = MagicMock()
        tracker.current_line_pct.return_value = 40.0
        tracker.current_branch_pct.return_value = 10.0
        ctx.runtime.blackbox_coverage_tracker = tracker

        _update_coverage_stall(ctx)

        self.assertFalse(ctx._deep_interaction_mode)
        self.assertEqual(ctx._coverage_stall_count, _STALL_THRESHOLD)

    def test_repeated_sticky_message_escapes_with_seed_url(self):
        """Repeated sticky messages should shelve the page and escape."""
        from main import _maybe_escape_known_dead_end_banner

        ctx = MagicMock()
        ctx._coverage_stall_count = 3
        ctx._page_stall_count = {"http://localhost:4567/admin": 3}
        ctx._sm_rule_fail_count = 0
        ctx._dead_end_banner_hits = {}
        ctx._dead_end_family_hits = {}
        ctx._dead_end_family_pages = {}
        ctx._blacklisted_pages = {}
        ctx._blacklisted_page_families = {}
        ctx._p5_cooldown_until_step = 0
        ctx._current_step = 42
        ctx._deep_interaction_mode = True
        ctx._last_good_url = "http://localhost:4567/home"
        ctx.aut_url = "http://localhost:4567"
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0

        snapshot_driver = MagicMock()
        snapshot_driver.scan_all_dynamic_messages.return_value = [
            {"text": "Changes not saved. Missing configuration file for this page.", "category": "warning"}
        ]
        snapshot_driver.scan_error_containers.return_value = []
        ctx._loop_ctx.snapshot_driver = snapshot_driver

        p = MagicMock()
        p.url = "http://localhost:4567/admin"

        with patch("main._shelve_current_path") as shelve_mock, \
             patch("strategies.exploration._navigate_next_seed_url", return_value="CONTINUE"):
            result = None
            for _ in range(3):
                result = _maybe_escape_known_dead_end_banner(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx._coverage_stall_count, 0)
        self.assertFalse(ctx._deep_interaction_mode)
        self.assertGreater(ctx._p5_cooldown_until_step, ctx._current_step)
        self.assertEqual(ctx._blacklisted_pages["http://localhost:4567/admin"], "repeated_warning_message")
        self.assertEqual(ctx._blacklisted_page_families, {})
        shelve_mock.assert_called_once()
        self.assertEqual(shelve_mock.call_args.kwargs["reason"], "repeated_warning_message")
        self.assertTrue(shelve_mock.call_args.kwargs["skip_probe"])

    def test_repeated_sticky_message_blacklists_page_family_across_siblings(self):
        """Sibling pages with the same repeated message should trip family blacklist."""
        from main import _maybe_escape_known_dead_end_banner, _page_family_key

        ctx = MagicMock()
        ctx._coverage_stall_count = 3
        ctx._page_stall_count = {}
        ctx._sm_rule_fail_count = 0
        ctx._dead_end_banner_hits = {}
        ctx._dead_end_family_hits = {}
        ctx._dead_end_family_pages = {}
        ctx._blacklisted_pages = {}
        ctx._blacklisted_page_families = {}
        ctx._p5_cooldown_until_step = 0
        ctx._current_step = 50
        ctx._deep_interaction_mode = True
        ctx._last_good_url = "http://localhost:4567/home"
        ctx.aut_url = "http://localhost:4567"
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0

        snapshot_driver = MagicMock()
        snapshot_driver.scan_all_dynamic_messages.return_value = [
            {"text": "Changes not saved. Missing configuration file for this page.", "category": "warning"}
        ]
        snapshot_driver.scan_error_containers.return_value = []
        ctx._loop_ctx.snapshot_driver = snapshot_driver

        sibling_urls = [
            "http://localhost:4567/admin/manage/users/latest?resultsPerPage=50",
            "http://localhost:4567/admin/manage/users/no-posts?resultsPerPage=50",
            "http://localhost:4567/admin/manage/users/top-posters?resultsPerPage=50",
        ]

        with patch("main._shelve_current_path") as shelve_mock, \
             patch("strategies.exploration._navigate_next_seed_url", return_value="CONTINUE"):
            result = None
            for url in sibling_urls:
                p = MagicMock()
                p.url = url
                ctx._page_stall_count[url] = 3
                result = _maybe_escape_known_dead_end_banner(ctx, p)

        family = _page_family_key(sibling_urls[0])
        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx._blacklisted_page_families[family], "repeated_warning_message")
        shelve_mock.assert_called_once()

    def test_repeated_sticky_message_blacklists_parent_family_across_section(self):
        """Section siblings should also trip the broader parent family bucket."""
        from main import _maybe_escape_known_dead_end_banner

        ctx = MagicMock()
        ctx._coverage_stall_count = 3
        ctx._page_stall_count = {}
        ctx._sm_rule_fail_count = 0
        ctx._dead_end_banner_hits = {}
        ctx._dead_end_family_hits = {}
        ctx._dead_end_family_pages = {}
        ctx._blacklisted_pages = {}
        ctx._blacklisted_page_families = {}
        ctx._p5_cooldown_until_step = 0
        ctx._current_step = 75
        ctx._deep_interaction_mode = True
        ctx._last_good_url = "http://localhost:4567/home"
        ctx.aut_url = "http://localhost:4567"
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0

        snapshot_driver = MagicMock()
        snapshot_driver.scan_all_dynamic_messages.return_value = [
            {"text": "Changes not saved. Missing configuration file for this page.", "category": "warning"}
        ]
        snapshot_driver.scan_error_containers.return_value = []
        ctx._loop_ctx.snapshot_driver = snapshot_driver

        sibling_urls = [
            "http://localhost:4567/admin/general/homepage",
            "http://localhost:4567/admin/general/navigation",
            "http://localhost:4567/admin/general/languages",
        ]

        with patch("main._shelve_current_path") as shelve_mock, \
             patch("strategies.exploration._navigate_next_seed_url", return_value="CONTINUE"):
            result = None
            for url in sibling_urls:
                p = MagicMock()
                p.url = url
                ctx._page_stall_count[url] = 3
                result = _maybe_escape_known_dead_end_banner(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx._blacklisted_page_families["/admin/general"], "repeated_warning_message")
        shelve_mock.assert_called_once()

    def test_repeated_error_blacklists_route_variant_without_blocking_leaf_sibling(self):
        from main import (
            _is_blacklisted_page_family,
            _maybe_escape_known_dead_end_banner,
            _route_variant_key,
        )

        ctx = MagicMock()
        ctx._coverage_stall_count = 3
        ctx._page_stall_count = {}
        ctx._sm_rule_fail_count = 0
        ctx._dead_end_banner_hits = {}
        ctx._dead_end_family_hits = {}
        ctx._dead_end_family_pages = {}
        ctx._blacklisted_pages = {}
        ctx._blacklisted_page_families = {}
        ctx._p5_cooldown_until_step = 0
        ctx._current_step = 80
        ctx._deep_interaction_mode = True
        ctx._last_good_url = "http://localhost:3001/users"
        ctx.aut_url = "http://localhost:3001"
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0
        ctx._workflow_prerequisite_blocked_followups = []

        snapshot_driver = MagicMock()
        snapshot_driver.scan_all_dynamic_messages.return_value = [
            {"text": "The employee record failed validation and could not be updated.", "category": "error"}
        ]
        snapshot_driver.scan_error_containers.return_value = []
        ctx._loop_ctx.snapshot_driver = snapshot_driver

        edit_url = "http://localhost:3001/users/edit/1/"
        schedule_url = "http://localhost:3001/users/edit/1/schedule/"
        p = MagicMock()
        p.url = edit_url
        ctx._page_stall_count[edit_url] = 3

        with patch("main._shelve_current_path"), \
             patch("strategies.exploration._navigate_next_seed_url", return_value="CONTINUE"):
            result = None
            for _ in range(3):
                result = _maybe_escape_known_dead_end_banner(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(
            ctx._blacklisted_page_families[_route_variant_key(edit_url)],
            "repeated_error_message",
        )
        self.assertTrue(_is_blacklisted_page_family(ctx, edit_url))
        self.assertFalse(_is_blacklisted_page_family(ctx, schedule_url))
        self.assertNotIn("/users", ctx._blacklisted_page_families)

    def test_derive_seed_urls_from_graph_prefers_deeper_interactive_routes(self):
        from main import _derive_seed_urls_from_graph

        ctx = MagicMock()
        ctx.aut_url = "http://localhost:3001"
        ctx._knowledge_routes = set()
        ctx.runtime.site_map = DirectedGraph()

        ctx.runtime.site_map.add_state(StateNode(ui_hash="root", url="http://localhost:3001/"))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="login", url="http://localhost:3001/login/"))
        ctx.runtime.site_map.add_state(StateNode(
            ui_hash="settings",
            url="http://localhost:3001/settings/company/authentication/",
            elements=[
                InteractiveElement("#ldap", "input", "", "input", "URL_FIELD"),
                InteractiveElement("button[type='submit']", "button", "Save", "button", "UNKNOWN"),
            ],
            success_captured=True,
        ))
        ctx.runtime.site_map.add_state(StateNode(
            ui_hash="audit",
            url="http://localhost:3001/audit/email/?user_id=3",
            elements=[
                InteractiveElement("#employee", "select", "", "select", "USERNAME"),
                InteractiveElement("button[type='submit']", "button", "Filter", "button", "UNKNOWN"),
            ],
        ))

        derived = _derive_seed_urls_from_graph(ctx, limit=5)

        self.assertIn("http://localhost:3001/settings/company/authentication", derived)
        self.assertIn("http://localhost:3001/audit/email?user_id=3", derived)
        self.assertNotEqual(derived[0], "http://localhost:3001/login")

    def test_repeated_message_escape_avoids_same_blacklisted_family_without_seeds(self):
        from main import _maybe_escape_known_dead_end_banner

        ctx = MagicMock()
        ctx._coverage_stall_count = 3
        ctx._page_stall_count = {"http://localhost:3001/users/edit/4": 3}
        ctx._sm_rule_fail_count = 0
        ctx._dead_end_banner_hits = {}
        ctx._dead_end_family_hits = {}
        ctx._dead_end_family_pages = {}
        ctx._blacklisted_pages = {}
        ctx._blacklisted_page_families = {}
        ctx._p5_cooldown_until_step = 0
        ctx._current_step = 80
        ctx._deep_interaction_mode = True
        ctx._last_good_url = "http://localhost:3001/users/edit/4"
        ctx.aut_url = "http://localhost:3001/"
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0
        ctx._visited_links = {"http://localhost:3001/users/edit/4"}
        ctx._knowledge_routes = {"http://localhost:3001/settings/general"}
        ctx.runtime.site_map = DirectedGraph()
        ctx.runtime.site_map.add_state(StateNode(ui_hash="alt", url="http://localhost:3001/settings/general"))

        snapshot_driver = MagicMock()
        snapshot_driver.scan_all_dynamic_messages.return_value = [
            {"text": "Failed to remove user. Error: Cannot remove administrator user", "category": "error"}
        ]
        snapshot_driver.scan_error_containers.return_value = []
        ctx._loop_ctx.snapshot_driver = snapshot_driver
        ctx.runtime.browser.execute = MagicMock()

        p = MagicMock()
        p.url = "http://localhost:3001/users/edit/4"

        with patch("main._shelve_current_path") as shelve_mock, \
             patch("strategies.exploration._navigate_next_seed_url", return_value="DONE"):
            result = None
            for _ in range(3):
                result = _maybe_escape_known_dead_end_banner(ctx, p)

        self.assertEqual(result, "CONTINUE")
        ctx.runtime.browser.execute.assert_called_once()
        action = ctx.runtime.browser.execute.call_args.args[0]
        self.assertEqual(
            _normalize_url(action.params["url"]),
            "http://localhost:3001",
        )
        shelve_mock.assert_called_once()

    def test_deep_mode_skips_exploration_in_reason_and_act(self):
        """In deep interaction mode, _reason_and_act skips link exploration."""
        # This is a structural test: verify that _reason_and_act checks
        # ctx._deep_interaction_mode before calling _handle_exploration
        import inspect
        from main import _reason_and_act
        source = inspect.getsource(_reason_and_act)
        self.assertIn("_deep_interaction_mode", source)
        self.assertIn("_handle_exploration", source)

    def test_context_has_stall_fields(self):
        """AgentContext has the P5 stall tracking fields."""
        from main import AgentContext
        import dataclasses
        field_names = {f.name for f in dataclasses.fields(AgentContext)}
        self.assertIn("_coverage_stall_count", field_names)
        self.assertIn("_last_coverage_pct", field_names)
        self.assertIn("_last_branch_coverage_pct", field_names)
        self.assertIn("_deep_interaction_mode", field_names)
        self.assertIn("_p5_cooldown_until_step", field_names)
        self.assertIn("_dead_end_banner_hits", field_names)


# ══════════════════════════════════════════════════════════════════════
# Integration: P2 Save selectors
# ══════════════════════════════════════════════════════════════════════

class TestSaveButtonSelectors(unittest.TestCase):
    """Verify _SAVE_BUTTON_SELECTORS contains only generic selectors."""

    def test_no_hardcoded_element_ids(self):
        from main import _SAVE_BUTTON_SELECTORS
        selectors = _SAVE_BUTTON_SELECTORS
        for sel in selectors:
            self.assertFalse(
                sel.startswith("#"),
                f"Hardcoded element ID found: {sel} — selectors should be generic",
            )
            self.assertNotIn(
                "name='save_user", sel,
                f"AUT-specific selector found: {sel}",
            )

    def test_fallback_submit_selector(self):
        from main import _SAVE_BUTTON_SELECTORS
        self.assertIn("button[type='submit']", _SAVE_BUTTON_SELECTORS)


# ══════════════════════════════════════════════════════════════════════
# BlackBoxCoverageTracker.current_line_pct
# ══════════════════════════════════════════════════════════════════════

class TestCoverageTrackerLinePercent(unittest.TestCase):
    """Verify BlackBoxCoverageTracker.current_line_pct works."""

    def test_returns_zero_when_empty(self):
        from agent_framework.blackbox_coverage import BlackBoxCoverageTracker
        tracker = BlackBoxCoverageTracker()
        self.assertEqual(tracker.current_line_pct(), 0.0)

    def test_returns_correct_percentage(self):
        from agent_framework.blackbox_coverage import BlackBoxCoverageTracker
        tracker = BlackBoxCoverageTracker()
        tracker._line_vector_covered = [True, True, False, False, False]
        self.assertAlmostEqual(tracker.current_line_pct(), 40.0)

    def test_returns_100_when_all_covered(self):
        from agent_framework.blackbox_coverage import BlackBoxCoverageTracker
        tracker = BlackBoxCoverageTracker()
        tracker._line_vector_covered = [True, True, True]
        self.assertAlmostEqual(tracker.current_line_pct(), 100.0)


if __name__ == "__main__":
    unittest.main()
