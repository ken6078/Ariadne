"""Unit tests for LLM exploration completeness check and rescue logic."""
import json
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

from core.llm_service import LLMFormService, PREDEFINED_BL_CATEGORIES


# ---------------------------------------------------------------------------
# Stub LLM backend (reusable)
# ---------------------------------------------------------------------------

class StubBackend:
    def __init__(self, resp_text: str):
        self._resp = resp_text
        self.call_count = 0
        self.last_system = ""
        self.last_user = ""

    def chat(self, system: str, user: str, *, temperature: float = 0.3, max_tokens: int = 1024) -> str:
        self.call_count += 1
        self.last_system = system
        self.last_user = user
        return self._resp


# ===========================================================================
# Tests for LLMFormService.check_exploration_completeness
# ===========================================================================

class TestCheckExplorationCompleteness:
    """Tests for the check_exploration_completeness LLM method."""

    def _make_svc(self, resp: dict) -> tuple:
        svc = LLMFormService()
        backend = StubBackend(json.dumps(resp))
        svc._backend = backend
        svc._fill_enabled = True
        return svc, backend

    def test_returns_none_when_no_backend(self):
        svc = LLMFormService()
        svc._backend = None
        result = svc.check_exploration_completeness(page_url="http://app/")
        assert result is None

    def test_returns_none_when_disabled(self):
        svc = LLMFormService()
        svc._backend = StubBackend("{}")
        svc._fill_enabled = False
        svc._classify_enabled = False
        result = svc.check_exploration_completeness(page_url="http://app/")
        assert result is None

    def test_truly_done_true(self):
        svc, _ = self._make_svc({
            "truly_done": True,
            "reasoning": "All pages fully explored",
            "suggestions": [],
            "new_categories": [],
            "category_mappings": [],
        })
        result = svc.check_exploration_completeness(
            page_url="http://app/owners",
            page_title="Owners",
            stall_reason="all_links_visited",
        )
        assert result is not None
        assert result["truly_done"] is True
        assert result["suggestions"] == []

    def test_truly_done_false_with_suggestions(self):
        svc, _ = self._make_svc({
            "truly_done": False,
            "reasoning": "Table rows are clickable",
            "suggestions": [
                {"type": "click", "target": "table tbody tr:nth-child(2) a",
                 "value": None, "reason": "Click second owner row"},
                {"type": "search", "target": "#lastName",
                 "value": "Davis", "reason": "Search for more owners"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })
        result = svc.check_exploration_completeness(
            page_url="http://app/owners",
            visited_urls=["http://app/", "http://app/owners"],
            interactive_elements=[
                {"tag": "a", "selector": "table a", "text": "George Franklin", "type": ""},
                {"tag": "input", "selector": "#lastName", "text": "", "type": "text"},
            ],
            stall_reason="all_links_visited",
        )
        assert result is not None
        assert result["truly_done"] is False
        assert len(result["suggestions"]) == 2
        assert result["suggestions"][0]["type"] == "click"
        assert result["suggestions"][1]["type"] == "search"

    def test_new_categories_parsed(self):
        svc, _ = self._make_svc({
            "truly_done": False,
            "reasoning": "Found date fields for vet visits",
            "suggestions": [{"type": "navigate", "target": "/vets", "reason": "explore vets"}],
            "new_categories": ["VET_SCHEDULING_CONFLICT", "DATA_INTEGRITY"],
            "category_mappings": [
                {"page_pattern": "/owners/*/edit",
                 "suggested_category": "UNIQUENESS_CONFLICT", "confidence": 0.8},
            ],
        })
        result = svc.check_exploration_completeness(page_url="http://app/vets")
        assert result is not None
        # New categories should exclude predefined
        assert "VET_SCHEDULING_CONFLICT" in result["new_categories"]
        assert "DATA_INTEGRITY" in result["new_categories"]
        # Predefined categories must NOT appear in new_categories
        for cat in result["new_categories"]:
            assert cat not in PREDEFINED_BL_CATEGORIES

    def test_category_mappings_parsed(self):
        svc, _ = self._make_svc({
            "truly_done": True,
            "reasoning": "done",
            "suggestions": [],
            "new_categories": [],
            "category_mappings": [
                {"page_pattern": "/owners/new",
                 "suggested_category": "UNIQUENESS_CONFLICT", "confidence": 0.9},
                {"page_pattern": "/pets/*/visits/new",
                 "suggested_category": "TEMPORAL_ANOMALY", "confidence": 0.7},
            ],
        })
        result = svc.check_exploration_completeness(page_url="http://app/")
        assert len(result["category_mappings"]) == 2
        assert result["category_mappings"][0]["confidence"] == 0.9


class TestReviewFamilyAudit:
    def _make_svc(self, resp: dict) -> tuple:
        svc = LLMFormService()
        backend = StubBackend(json.dumps(resp))
        svc._backend = backend
        svc._fill_enabled = True
        return svc, backend

    def test_review_family_audit_parses_valid_response(self):
        svc, _backend = self._make_svc({
            "breakout_family": "/dashboard/reports",
            "mode": "probe",
            "confidence": 0.87,
            "reason": "Recent signals suggest reports is a better workflow corridor than dashboard lists.",
        })
        result = svc.review_family_audit(
            current_family="/dashboard",
            current_score=-10.5,
            coverage_stalls=7,
            state_revisits=12,
            candidates=[
                {"family": "/dashboard/reports", "representative_url": "http://app/dashboard/reports"},
                {"family": "/dashboard/boards", "representative_url": "http://app/dashboard/boards"},
            ],
            audit_summary="stall=7 revisits=12 current=/dashboard score=-10.5 cooled=13 breakout=-",
        )
        assert result is not None
        assert result["breakout_family"] == "/dashboard/reports"
        assert result["mode"] == "probe"
        assert result["confidence"] == 0.87

    def test_invalid_suggestion_types_normalized(self):
        svc, _ = self._make_svc({
            "truly_done": False,
            "reasoning": "test",
            "suggestions": [
                {"type": "INVALID_TYPE", "target": "/foo", "reason": "x"},
                {"type": "navigate", "target": "/bar", "reason": "y"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })
        result = svc.check_exploration_completeness(page_url="http://app/")
        assert result["suggestions"][0]["type"] == "navigate"  # normalized
        assert result["suggestions"][1]["type"] == "navigate"

    def test_llm_error_returns_none(self):
        svc = LLMFormService()
        backend = StubBackend("this is not json at all!!!")
        svc._backend = backend
        svc._fill_enabled = True
        result = svc.check_exploration_completeness(page_url="http://app/")
        assert result is None

    def test_increments_call_count(self):
        svc, _ = self._make_svc({"truly_done": True, "suggestions": []})
        before = svc.call_count
        svc.check_exploration_completeness(page_url="http://app/")
        assert svc.call_count == before + 1

    def test_coverage_info_passed_to_prompt(self):
        svc, backend = self._make_svc({"truly_done": True, "suggestions": []})
        svc.check_exploration_completeness(
            page_url="http://app/",
            coverage_line_pct=88.5,
            coverage_branch_pct=75.0,
        )
        assert "88.5" in backend.last_user
        assert "75.0" in backend.last_user

    def test_visited_urls_passed_to_prompt(self):
        svc, backend = self._make_svc({"truly_done": True, "suggestions": []})
        svc.check_exploration_completeness(
            page_url="http://app/",
            visited_urls=["http://app/owners", "http://app/vets"],
        )
        assert "http://app/owners" in backend.last_user
        assert "http://app/vets" in backend.last_user

    def test_suggestions_cap_at_15(self):
        many_suggestions = [
            {"type": "navigate", "target": f"/page{i}", "reason": f"test {i}"}
            for i in range(20)
        ]
        svc, _ = self._make_svc({
            "truly_done": False,
            "reasoning": "too many",
            "suggestions": many_suggestions,
            "new_categories": [],
            "category_mappings": [],
        })
        result = svc.check_exploration_completeness(page_url="http://app/")
        assert len(result["suggestions"]) == 15  # capped


# ===========================================================================
# Tests for _llm_exploration_rescue (integration with exploration.py)
# ===========================================================================

class TestLLMExplorationRescue:
    """Tests for the rescue function that hooks into exploration.py."""

    def _make_ctx(self, llm_response=None, done_check_count=0, done_check_max=3):
        """Create a minimal mock AgentContext."""
        ctx = MagicMock()
        ctx._llm_done_check_count = done_check_count
        ctx._llm_done_check_max = done_check_max
        ctx.aut_url = "http://app/"
        ctx._visited_links = {"http://app/", "http://app/owners"}
        ctx._recent_actions = ["click #find-btn", "navigate /owners"]
        ctx._isp_planner = MagicMock()
        ctx._bfs_tier1 = []
        ctx._bfs_tier2 = []
        ctx._bfs_tier3 = []
        ctx._error_page_memory = set()

        # Mock loop context with LLM service
        if llm_response is not None:
            llm_svc = LLMFormService()
            llm_svc._backend = StubBackend(json.dumps(llm_response))
            llm_svc._fill_enabled = True
            ctx._loop_ctx = MagicMock()
            ctx._loop_ctx.llm_service = llm_svc
        else:
            ctx._loop_ctx = None

        # Mock browser
        mock_browser = MagicMock()
        mock_browser.observe_state.return_value = {
            "url": "http://app/owners",
            "text": "Find Owners: George Franklin",
            "title": "Owners",
            "html": "<html><body>test</body></html>",
        }
        ctx.runtime.browser = mock_browser
        ctx.runtime.site_map.states = {}

        # Mock viewport
        ctx.viewport.get_actionable_elements.return_value = [
            {"tag": "button", "selector": "button.next-page", "text": "Next", "type": "button"},
            {"tag": "input", "selector": "#lastName", "text": "", "type": "text"},
        ]

        # Mock coverage tracker
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.return_value = 85.0
        ctx.runtime.blackbox_coverage_tracker.current_branch_pct.return_value = 70.0

        return ctx

    @patch("main._run_workflow_cycle_refresh", return_value=0)
    def test_rate_limit_reached_returns_done(self, mock_refresh):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(done_check_count=3, done_check_max=3)
        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "DONE"
        mock_refresh.assert_called_once()

    @patch("main._run_workflow_cycle_refresh", return_value=2)
    def test_rate_limit_requeues_workflow_candidates(self, mock_refresh):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(done_check_count=3, done_check_max=3)
        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "CONTINUE"
        mock_refresh.assert_called_once()

    @patch("main._run_workflow_cycle_refresh", return_value=0)
    def test_no_llm_service_returns_done(self, mock_refresh):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response=None)
        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "DONE"
        mock_refresh.assert_called_once()

    @patch("main._run_workflow_cycle_refresh", return_value=3)
    def test_no_llm_service_requeues_workflow_candidates(self, mock_refresh):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response=None)
        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "CONTINUE"
        mock_refresh.assert_called_once()

    @patch("main._run_workflow_cycle_refresh", return_value=2)
    def test_empty_llm_result_refreshes_deterministically(self, mock_refresh):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={})
        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "CONTINUE"
        mock_refresh.assert_called_once()

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_llm_says_truly_done_returns_done(self, mock_log_plan, mock_track_cov):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": True,
            "reasoning": "All explored",
            "suggestions": [],
            "new_categories": [],
            "category_mappings": [],
        })
        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "DONE"
        assert ctx._llm_done_check_count == 1

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_llm_suggests_navigate_returns_continue(self, mock_log_plan, mock_track_cov):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Table rows not yet clicked",
            "suggestions": [
                {"type": "navigate", "target": "/owners/2", "reason": "Visit owner 2"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })
        with patch("strategies.exploration._weighted_route_score_snapshot", return_value=(1.0, -999.0)):
            result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "CONTINUE"
        assert ctx._llm_done_check_count == 1
        # Verify browser was called
        ctx.runtime.browser.execute.assert_called()

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_llm_suggests_click_returns_continue(self, mock_log_plan, mock_track_cov):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Pagination button not clicked",
            "suggestions": [
                {"type": "click", "target": "button.next-page", "reason": "Go to next page"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })
        result = _llm_exploration_rescue(ctx, None, "no_uninteracted_elements")
        assert result == "CONTINUE"

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_new_categories_registered(self, mock_log_plan, mock_track_cov):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Found scheduling forms",
            "suggestions": [{"type": "navigate", "target": "/schedule", "reason": "explore"}],
            "new_categories": ["SCHEDULING_OVERLAP"],
            "category_mappings": [],
        })
        _llm_exploration_rescue(ctx, None, "all_links_visited")
        ctx._isp_planner.add_dynamic_category.assert_called_with("SCHEDULING_OVERLAP")

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_suggestion_failure_falls_through(self, mock_log_plan, mock_track_cov):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Has undiscovered pages",
            "suggestions": [
                {"type": "click", "target": "#nonexistent", "reason": "try this"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })
        # Make browser.execute raise
        ctx.runtime.browser.execute.side_effect = Exception("selector not found")
        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "DONE"

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_empty_suggestions_returns_done(self, mock_log_plan, mock_track_cov):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Not sure",
            "suggestions": [],
            "new_categories": [],
            "category_mappings": [],
        })
        result = _llm_exploration_rescue(ctx, None, "all_elements_handled")
        assert result == "DONE"

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_counter_increments_each_call(self, mock_log_plan, mock_track_cov):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": True,
            "reasoning": "done",
            "suggestions": [],
        })
        assert ctx._llm_done_check_count == 0
        _llm_exploration_rescue(ctx, None, "test1")
        assert ctx._llm_done_check_count == 1
        _llm_exploration_rescue(ctx, None, "test2")
        assert ctx._llm_done_check_count == 2
        _llm_exploration_rescue(ctx, None, "test3")
        assert ctx._llm_done_check_count == 3
        # Now rate-limited
        _llm_exploration_rescue(ctx, None, "test4")
        assert ctx._llm_done_check_count == 3  # not incremented

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_search_url_like_target_navigates_first(self, mock_log_plan, mock_track_cov):
        """When search target is a URL like /owners/find, navigate first then fill input."""
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Search for more owners",
            "suggestions": [
                {"type": "search", "target": "/owners/find", "value": "Davis", "reason": "Search owners"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })
        # Setup mock page with a visible text input
        mock_page = MagicMock()
        mock_input = MagicMock()
        mock_input.is_visible.return_value = True
        mock_page.query_selector.return_value = mock_input
        ctx.runtime.browser.page = mock_page

        with patch("strategies.exploration._weighted_route_score_snapshot", return_value=(1.0, -999.0)):
            result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "CONTINUE"
        # Verify navigate was called (not fill with URL selector)
        navigate_calls = [
            c for c in ctx.runtime.browser.execute.call_args_list
            if c[0][0].action_name == "navigate"
        ]
        assert len(navigate_calls) == 1
        # Verify page.fill was called with the search input
        mock_page.fill.assert_called_once()
        fill_args = mock_page.fill.call_args[0]
        assert fill_args[1] == "Davis"  # value filled

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_search_css_selector_target_fills_directly(self, mock_log_plan, mock_track_cov):
        """When search target is a CSS selector like #lastName, fill directly."""
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Search for more owners",
            "suggestions": [
                {"type": "search", "target": "#lastName", "value": "Davis", "reason": "Search owners"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })
        mock_page = MagicMock()
        ctx.runtime.browser.page = mock_page

        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "CONTINUE"
        # Verify fill was called via browser.execute (not navigate)
        fill_calls = [
            c for c in ctx.runtime.browser.execute.call_args_list
            if c[0][0].action_name == "fill"
        ]
        assert len(fill_calls) == 1
        assert fill_calls[0][0][0].params["selector"] == "#lastName"
        assert fill_calls[0][0][0].params["value"] == "Davis"

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_search_url_target_empty_search_submits(self, mock_log_plan, mock_track_cov):
        """When search target is URL and no value, submit empty search for all results."""
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Get all owners",
            "suggestions": [
                {"type": "search", "target": "/owners/find", "value": "", "reason": "List all"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })
        mock_page = MagicMock()
        mock_input = MagicMock()
        mock_input.is_visible.return_value = True
        mock_page.query_selector.return_value = mock_input
        ctx.runtime.browser.page = mock_page

        with patch("strategies.exploration._weighted_route_score_snapshot", return_value=(1.0, -999.0)):
            result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result == "CONTINUE"
        # Verify page.fill was called with empty string
        mock_page.fill.assert_called_once()
        fill_args = mock_page.fill.call_args[0]
        assert fill_args[1] == ""  # empty search

    @patch("main._track_coverage")
    @patch("main._log_plan")
    def test_navigate_selector_like_target_is_rejected(self, mock_log_plan, mock_track_cov):
        from strategies.exploration import _llm_exploration_rescue
        ctx = self._make_ctx(llm_response={
            "truly_done": False,
            "reasoning": "Try this malformed path",
            "suggestions": [
                {"type": "navigate", "target": "a[href='2/pets/new']", "reason": "bad target"},
            ],
            "new_categories": [],
            "category_mappings": [],
        })

        result = _llm_exploration_rescue(ctx, None, "all_links_visited")
        assert result in {"DONE", "CONTINUE"}
        navigate_calls = [
            c for c in ctx.runtime.browser.execute.call_args_list
            if c[0][0].action_name == "navigate"
        ]
        assert len(navigate_calls) == 0


# ===========================================================================
# Test scan_error_containers fix (ISP exec uses snapshot driver)
# ===========================================================================

class TestScanErrorContainersFix:
    """Verify the scan_error_containers import was fixed."""

    def test_no_import_error(self):
        """The broken import at main.py line 1536 should no longer exist."""
        import ast
        with open("main.py", "r") as f:
            source = f.read()
        # Ensure the old broken import is gone
        assert "from agent_framework.error_correction import scan_error_containers" not in source

    def test_snapshot_driver_scan_used(self):
        """The ISP exec block should use ctx._loop_ctx.snapshot_driver."""
        with open("main.py", "r") as f:
            source = f.read()
        assert "snapshot_driver.scan_error_containers()" in source or \
               "_sd.scan_error_containers()" in source
