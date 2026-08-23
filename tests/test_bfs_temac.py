"""Tests for BFS exploration and targeted planning LLM agents."""

import os
import time
import unittest
from collections import deque
from unittest import mock
from unittest.mock import MagicMock, patch, PropertyMock
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Dict, List, Any, Optional

from agent_framework.core import (
    DirectedGraph,
    InteractiveElement,
    NavigationEdge,
    StateNode,
)
from core.data_recorder import DataRecorder


# ---------------------------------------------------------------------------
# BFS Exploration Tests
# ---------------------------------------------------------------------------


class _FakeLink:
    def __init__(self, href: str, text: str = ""):
        self.href = href
        self.text = text


class _FakePerception:
    def __init__(self, url: str, links: list):
        self.url = url
        self.links = links


class _MinimalBrowser:
    def __init__(self):
        self.last_action = None
        self.page = MagicMock()
        self.execute_count = 0

    def execute(self, cmd):
        self.last_action = cmd
        self.execute_count += 1
        return MagicMock(extra={"api_requests": [], "url_changed": False})

    def observe_state(self):
        return {"url": "http://localhost:3000", "html": "<html></html>", "title": "Test"}

    def get_runtime_issue_snapshot(self):
        return {"count": 0, "console_errors": []}


class _MinimalRuntime:
    def __init__(self):
        self.browser = _MinimalBrowser()
        self.site_map = DirectedGraph()
        self.blackbox_coverage_tracker = MagicMock()
        self.blackbox_coverage_tracker.current_line_pct.return_value = 10.0
        self.blackbox_coverage_tracker.current_branch_pct.return_value = 5.0


class _MinimalCtx:
    """Minimal mock of AgentContext for exploration tests."""
    def __init__(self):
        self.runtime = _MinimalRuntime()
        self.aut_url = "http://localhost:3000"
        self.aut_name = "test"
        self._visited_links = set()
        self._explored_nav = set()
        self._error_page_memory = {}
        self._bfs_tier1 = deque()
        self._bfs_tier2 = deque()
        self._bfs_tier3 = deque()
        self._bfs_scanned_pages = set()
        self._seed_urls_visited = set()
        self._seed_url_list = []
        self.enable_self_bootstrap = True
        self._knowledge_routes = set()
        self._blacklisted_page_families = {}
        self._blacklisted_pages = {}
        self._dead_end_family_pages = {}
        self._llm_done_check_count = 0
        self._llm_done_check_max = 0  # disable LLM rescue in tests
        self._interacted_url_selectors = set()
        self._filled_states = set()
        self._recent_actions = []
        self._action_exec_count = {}
        self._action_family_exec_count = {}
        self._action_failure_count = {}
        self._action_failure_family_count = {}
        self._action_failure_cooldowns = {}
        self._ACTION_REPEAT_CAP = 3
        self._ACTION_FAMILY_REPEAT_CAP = 3
        self.enable_action_failure_memory = True
        self.enable_similarity_route_throttling = True
        self.enable_actionability_aware_exploration = True
        self.enable_family_local_exploration_mode = True
        self.enable_periodic_family_audit = True
        self.enable_llm_family_audit_reviewer = True
        self.enable_workflow_commitment_policy = True
        self.enable_lightweight_state_abstraction = True
        self.enable_stuck_form_submit_guard = True
        self.enable_large_form_submit_first = True
        self._similarity_route_streaks = {}
        self._similarity_route_cooldowns = {}
        self._actionability_family_hits = {}
        self._actionability_family_cooldowns = {}
        self._ACTIONABILITY_LOW_SCORE_THRESHOLD = -2
        self._ACTIONABILITY_FAMILY_REPEAT_CAP = 3
        self._ACTIONABILITY_ROUTE_COOLDOWN_STEPS = 18
        self._LOW_YIELD_FAMILY_REPEAT_CAP = 2
        self._LOW_YIELD_PAGE_STALL_THRESHOLD = 3
        self._LOW_YIELD_STATE_REVISIT_THRESHOLD = 4
        self._family_local_stats = {}
        self._family_local_modes = {}
        self._family_local_focus = {}
        self._family_local_suppressed = {}
        self._family_value_scores = {}
        self._family_audit_last_step = 0
        self._family_audit_summary = ""
        self._FAMILY_AUDIT_INTERVAL = 8
        self._FAMILY_AUDIT_STALL_THRESHOLD = 4
        self._FAMILY_AUDIT_REVISIT_THRESHOLD = 5
        self._FAMILY_AUDIT_FOCUS_STEPS = 10
        self._llm_family_audit_count = 0
        self._llm_family_audit_max = 3
        self._workflow_commitment = {}
        self._workflow_page_stats = {}
        self._unfinished_workflows = {}
        self._workflow_page_demotions = {}
        self._workflow_replay_cooldowns = {}
        self._workflow_entity_chain_cooldowns = {}
        self._active_workflow_chain = {}
        self._workflow_chain_history = []
        self._created_object_contexts = []
        self._workflow_chain_min_continuity_score = 4.0
        self._workflow_chain_budget_steps = 5
        self._workflow_chain_min_step = 10
        self._workflow_chain_min_elapsed_seconds = 300
        self._workflow_chain_min_stall_steps = 2
        self._workflow_crud_pending_ledger = []
        self._workflow_crud_pending_window_steps = 4
        self._workflow_widget_todos = []
        self._workflow_widget_todo_last = {}
        self._workflow_widget_todo_max_attempts = 3
        self._created_object_context_fallback_last = {}
        self._created_object_context_fallback_history = []
        self._created_object_context_fallback_targets = {}
        self._created_object_context_fallback_bypass_last = {}
        self._created_object_context_fallback_bypass_history = []
        self._created_object_context_fallback_activation_last = {}
        self._created_object_context_fallback_activation_history = []
        self._created_object_context_fallback_activation_outcomes = []
        self.enable_verified_workflow_completion_retry = True
        self._workflow_completion_retry_max_attempts = 1
        self._workflow_completion_retry_cooldown_steps = 60
        self.enable_workflow_prerequisite_reasoning = True
        self._workflow_prerequisite_last = {}
        self._workflow_prerequisite_min_score = 6.0
        self._workflow_prerequisite_inferred_attempts = {}
        self._workflow_prerequisite_blocked_followups = []
        self._workflow_prerequisite_retry_last = {}
        self._workflow_prerequisite_retry_max_attempts = 2
        self._workflow_prerequisite_retry_urgency_steps = 16
        self._workflow_prerequisite_retry_urgency_bonus = 6.0
        self._workflow_prerequisite_satisfied_memory = []
        self._workflow_prerequisite_followup_windows = []
        self._workflow_prerequisite_followup_window_steps = 8
        self._workflow_prerequisite_followup_widget_limit = 3
        self.enable_form_backed_object_materialization = True
        self._form_backed_object_min_score = 4.0
        self._workflow_page_stats = {}
        self._blank_render_family_signals = {}
        self._WORKFLOW_COMMIT_STEPS = 14
        self._WORKFLOW_COMMIT_LLM_STALL_THRESHOLD = 5
        self._WORKFLOW_COMMIT_ESCAPE_STALL_THRESHOLD = 9
        self._WORKFLOW_UNFINISHED_REQUEUE_STEPS = 6
        self._page_cluster_stats = {}
        self._page_cluster_by_url = {}
        self._PAGE_CLUSTER_LOW_YIELD_REPEAT_CAP = 2
        self._PAGE_CLUSTER_SCAN_LINK_CAP = 3
        self._last_chance_acquisition_count = 0
        self._last_chance_acquisition_last_step = 0
        self._LAST_CHANCE_ACQUISITION_MAX = 2
        self.enable_false_done_recovery = True
        self._false_done_recovery_count = 0
        self._FALSE_DONE_RECOVERY_MAX = 8
        self._FALSE_DONE_LOW_COVERAGE_MINUTES = 45.0
        self._FAMILY_LOCAL_PROBE_VISITS = 2
        self._FAMILY_LOCAL_DEEP_FOCUS_STEPS = 8
        self._FAMILY_LOCAL_LOW_YIELD_STALL = 3
        self._FAMILY_LOCAL_LOW_YIELD_REPEAT = 2
        self._FAMILY_VALUE_DEEP_THRESHOLD = 6.0
        self._FAMILY_VALUE_BROAD_THRESHOLD = -1.5
        self._FAMILY_VALUE_PERSISTENCE_THRESHOLD = 7.5
        self._SIMILARITY_ROUTE_REPEAT_CAP = 2
        self._SIMILARITY_ROUTE_STALL_THRESHOLD = 3
        self._SIMILARITY_ROUTE_MIN_CONSECUTIVE = 3
        self._SIMILARITY_ROUTE_COOLDOWN_STEPS = 18
        self._adaptive_similarity_trace = []
        self._last_line_delta = 0.0
        self._last_branch_delta = 0.0
        self._stuck_form_submit_attempts = {}
        self._stuck_form_handoff_attempts = {}
        self._STUCK_FORM_REVISIT_THRESHOLD = 4
        self._STUCK_FORM_STALL_THRESHOLD = 3
        self._STUCK_FORM_MAX_SUBMIT_ATTEMPTS = 2
        self._current_step = 0
        self.last_state_hash = "h1"
        self._dead_ends = set()
        self._consecutive_no_progress = 0
        self.plan = []
        self.enable_plantree = False
        self._loop_ctx = None
        self._isp_planner = None
        self._current_stage = ""
        self._has_authenticated = False
        self._registration_attempted = False
        self._structured_observer_latest = {}
        self.enable_pre_deep_logic = True
        self._pre_deep_logic_budget = 3600
        self._pre_deep_logic_executed = False
        self._pre_deep_logic_summary = {}
        self.enable_plateau_workflow_targets = True
        self._plateau_workflow_min_stall_steps = 8
        self._plateau_workflow_cooldown_steps = 90
        self._plateau_workflow_injections = {}
        self._plateau_workflow_last = {}
        self.enable_productive_target_activation_urgency = True
        self._productive_target_activation_min_stall_steps = 2
        self._productive_target_activation_min_score = 24.0
        self._productive_target_activation_sitemap_min_score = 26.0
        self._productive_target_activation_cooldown_steps = 16
        self._productive_target_activation_limit = 2
        self._productive_target_activation_last_step = -999
        self._productive_target_activation_last = {}
        self.viewport = MagicMock()
        self.perceptor = SimpleNamespace(
            perceive=lambda state: SimpleNamespace(
                url=state.get("url", ""),
                page_type=SimpleNamespace(value="CONTENT_PAGE"),
                form_fields=[],
                raw_text=state.get("html", ""),
                title=state.get("title", ""),
                links=[],
                error_signals=[],
                success_signals=[],
            )
        )
        self.cred_store = MagicMock()
        self.cred_store.get_credentials.return_value = []
        self._cold_storage = []
        self._page_stall_count = {}
        self._PAGE_STALL_THRESHOLD = 5
        self._major_state_generation = 0
        self._targeted_phase = "RULE"
        self._targeted_test_tasks = []
        self._targeted_state_descriptions = {}
        self._targeted_executed_tasks = 0
        self._data_recorder = DataRecorder()
        self.results_dir = ""
        # DeepAudit V2 fields (default off for existing tests)
        self.enable_deep_audit_v2 = False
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
        self._p46_state_sig_count = {}


class TestBFSExploration(unittest.TestCase):
    """Test that _handle_exploration uses BFS ordering."""

    def _call(self, ctx, perception, state=None):
        """Call _handle_exploration with the given context."""
        if state is None:
            state = {"url": perception.url, "html": "<html></html>"}
        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._think"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan"):
            from strategies.exploration import _handle_exploration
            return _handle_exploration(ctx, perception, state)

    def _bfs_total(self, ctx):
        return len(ctx._bfs_tier1) + len(ctx._bfs_tier2) + len(ctx._bfs_tier3)

    def test_bfs_enqueues_all_links(self):
        """All links on a page should be enqueued, not just the first one."""
        ctx = _MinimalCtx()
        links = [
            _FakeLink("/page-a", "A"),
            _FakeLink("/page-b", "B"),
            _FakeLink("/page-c", "C"),
        ]
        p = _FakePerception("http://localhost:3000/", links)

        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        # The first link should have been navigated to (dequeued)
        # The remaining links should be in the queue
        # Exactly: 3 enqueued, 1 dequeued → 2 remaining
        self.assertEqual(self._bfs_total(ctx), 2)

    def test_bfs_enqueues_visible_spa_hash_route(self):
        ctx = _MinimalCtx()
        perception = _FakePerception(
            "http://localhost:3000/",
            [_FakeLink("http://localhost:3000/#/login", "Sign In")],
        )

        self._call(ctx, perception)

        self.assertEqual(ctx.runtime.browser.last_action.params["url"], "http://localhost:3000/#/login")
        self.assertIn("http://localhost:3000#/login", ctx._visited_links)
        # _normalize_url strips trailing slash
        norm_root = "http://localhost:3000"
        self.assertTrue(
            norm_root in ctx._bfs_scanned_pages or "http://localhost:3000/" in ctx._bfs_scanned_pages
        )

    def test_bfs_does_not_rescan_page(self):
        """Once a page is scanned, its links should not be re-enqueued."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")

        links = [_FakeLink("/page-a", "A")]
        p = _FakePerception("http://localhost:3000/", links)

        # Queue is empty and page already scanned → should fall through
        result = self._call(ctx, p)

        self.assertEqual(result, "DONE")
        self.assertEqual(self._bfs_total(ctx), 0)

    def test_bfs_skips_visited_links(self):
        """Links already in _visited_links should not be enqueued."""
        ctx = _MinimalCtx()
        ctx._visited_links.add("http://localhost:3000/page-a")

        links = [
            _FakeLink("/page-a", "A"),
            _FakeLink("/page-b", "B"),
        ]
        p = _FakePerception("http://localhost:3000/", links)

        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        # page-a skipped (visited), page-b navigated → 0 in queue
        self.assertEqual(self._bfs_total(ctx), 0)

    def test_bfs_skips_external_links(self):
        """External links (different host) should not be enqueued."""
        ctx = _MinimalCtx()
        links = [
            _FakeLink("https://external.com/page", "External"),
            _FakeLink("/internal", "Internal"),
        ]
        p = _FakePerception("http://localhost:3000/", links)

        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        # Only /internal matters
        self.assertEqual(self._bfs_total(ctx), 0)

    def test_bfs_enqueue_skips_same_entity_chain_after_demoted_sibling(self):
        ctx = _MinimalCtx()
        ctx._current_step = 50
        ctx._workflow_page_demotions = {
            "http://localhost:3000/users/edit/1/": {
                "until_step": 80,
                "reason": "same_entity_chain",
            }
        }

        with patch("main._role_allows_navigation", return_value=True), \
             patch("main._is_blacklisted_page_family", return_value=False), \
             patch("main._planned_navigation_block_reason", return_value=""), \
             patch("main._is_similarity_route_on_cooldown", return_value=False), \
             patch("main._is_actionability_route_on_cooldown", return_value=False), \
             patch("main._is_action_on_cooldown", return_value=False), \
             patch("main._estimate_url_actionability_score", return_value=0), \
             patch("main._workflow_commitment_url", return_value=""), \
             patch("main._workflow_commitment_stage", return_value=""), \
             patch("main._unfinished_workflow_score", return_value=0), \
             patch("main._best_unfinished_workflow_url", return_value=""):
            from strategies.exploration import _bfs_enqueue

            _bfs_enqueue(ctx, "http://localhost:3000/users/edit/1/schedule/", 1)

        self.assertEqual(self._bfs_total(ctx), 0)

    def test_page_cluster_scan_budget_caps_near_duplicate_link_expansion(self):
        from main import _record_page_cluster_observation

        ctx = _MinimalCtx()
        links = [
            _FakeLink("/user/vector/followers", "Followers"),
            _FakeLink("/user/vector/topics", "Topics"),
            _FakeLink("/user/vector/posts", "Posts"),
            _FakeLink("/admin/settings/post", "Posting"),
            _FakeLink("/admin/general/navigation", "Navigation"),
        ]
        p = _FakePerception("http://localhost:3000/user/vector", links)
        p.page_type = "CONTENT_PAGE"
        p.form_fields = []

        html = """
        <html><body>
          <a href="/user/vector/followers">Followers</a>
          <a href="/user/vector/topics">Topics</a>
          <a href="/user/vector/posts">Posts</a>
          <input name="q" placeholder="Search users" />
        </body></html>
        """

        for step, url in enumerate(
            [
                "http://localhost:3000/user/vector",
                "http://localhost:3000/user/existing_user",
                "http://localhost:3000/user/newuser",
            ],
            start=1,
        ):
            ctx._current_step = step
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[url] = 4
            warm_p = _FakePerception(url, [])
            warm_p.page_type = "CONTENT_PAGE"
            warm_p.form_fields = []
            _record_page_cluster_observation(ctx, {"url": url, "html": html}, warm_p)

        ctx._current_step = 4
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0
        result = self._call(ctx, p, {"url": p.url, "html": html})

        self.assertEqual(result, "CONTINUE")
        self.assertLessEqual(self._bfs_total(ctx), 2)

    def test_bfs_dequeues_in_fifo_order(self):
        """BFS queue should be consumed FIFO within same tier."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        ctx._bfs_tier1 = deque([
            "http://localhost:3000/first",
            "http://localhost:3000/second",
            "http://localhost:3000/third",
        ])

        p = _FakePerception("http://localhost:3000/", [])

        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        # First item should have been navigated to
        self.assertIn("http://localhost:3000/first", ctx._visited_links)

    def test_bfs_skips_similarity_cooled_family(self):
        """Similarity-cooled route families should be skipped during BFS dequeue."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        ctx._current_step = 10
        ctx._similarity_route_cooldowns["/user/existing_user"] = {
            "until_step": 20,
            "reason": "high_similarity_no_gain",
        }
        ctx._bfs_tier1 = deque([
            "http://localhost:3000/user/existing_user/ignored",
            "http://localhost:3000/admin",
        ])

        p = _FakePerception("http://localhost:3000/", [])

        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn("http://localhost:3000/admin", ctx._visited_links)
        self.assertNotIn("http://localhost:3000/user/existing_user/ignored", ctx._visited_links)

    def test_bfs_dequeue_respects_workflow_page_commitment(self):
        from main import _set_workflow_commitment

        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        ctx._current_step = 10
        _set_workflow_commitment(ctx, "http://localhost:3000/admin/settings/post", reason="workflow_page", score=8.0)
        ctx._bfs_tier1 = deque([
            "http://localhost:3000/user/list",
            "http://localhost:3000/admin/settings/post",
        ])

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn("http://localhost:3000/admin/settings/post", ctx._visited_links)
        self.assertNotIn("http://localhost:3000/user/list", ctx._visited_links)

    def test_bfs_dequeue_allows_revisiting_unfinished_workflow_url(self):
        from main import _queue_unfinished_workflow

        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        ctx._current_step = 12
        workflow_url = "http://localhost:3000/admin/settings/post"
        ctx._visited_links.add(workflow_url)
        _queue_unfinished_workflow(ctx, workflow_url, score=4.0, reason="needs completion")
        ctx._bfs_tier1 = deque([workflow_url, "http://localhost:3000/user/list"])

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn(workflow_url, ctx._visited_links)
        self.assertNotIn("http://localhost:3000/user/list", ctx._visited_links)

    def test_bfs_dequeue_prefers_recent_workflow_gain_within_same_tier(self):
        """Same-tier BFS should prefer concrete workflow pages over low-yield list siblings."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        list_url = "http://localhost:3000/users?section=online"
        workflow_url = "http://localhost:3000/admin/settings/post"
        ctx._bfs_tier1 = deque([list_url, workflow_url])
        ctx._workflow_page_stats[workflow_url] = {
            "recent_actionable_form_hits": 1.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 0.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.12,
            "recent_line_gain": 0.30,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 1.0,
        }
        ctx._workflow_page_stats[list_url] = {
            "recent_actionable_form_hits": 0.0,
            "recent_submit_intent_hits": 0.0,
            "recent_business_target_hits": 0.0,
            "recent_post_submit_successes": 0.0,
            "recent_yield_hits": 0.0,
            "recent_branch_gain": 0.0,
            "recent_line_gain": 0.0,
            "recent_low_yield_hits": 2.0,
            "recent_no_business_target_hits": 1.0,
            "recent_visits": 3.0,
        }

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn(workflow_url, ctx._visited_links)
        self.assertNotIn(list_url, ctx._visited_links)

    def test_bfs_dequeue_demotes_low_yield_near_duplicate_cluster(self):
        """Low-yield near-duplicate clusters should lose to fresher actionable pages."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        cluster_url = "http://localhost:3000/user/vector/followers"
        fresh_url = "http://localhost:3000/admin/general/navigation"
        ctx._bfs_tier1 = deque([cluster_url, fresh_url])
        ctx._page_cluster_by_url[cluster_url] = "content|cluster-a"
        ctx._page_cluster_stats["content|cluster-a"] = {
            "distinct_urls": {
                cluster_url,
                "http://localhost:3000/user/vector/topics",
                "http://localhost:3000/user/vector/posts",
            },
            "recent_yield_hits": 0.0,
            "recent_low_yield_hits": 3.0,
        }
        ctx._workflow_page_stats[fresh_url] = {
            "recent_actionable_form_hits": 1.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 0.0,
            "recent_post_submit_successes": 0.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.06,
            "recent_line_gain": 0.25,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 1.0,
        }

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn(fresh_url, ctx._visited_links)
        self.assertNotIn(cluster_url, ctx._visited_links)

    def test_low_yield_workflow_page_is_temporarily_demoted(self):
        from main import _frontier_url_rank, _maybe_demote_low_yield_workflow_page, _queue_unfinished_workflow, _unfinished_workflow_score

        ctx = _MinimalCtx()
        ctx._current_step = 40
        workflow_url = "http://localhost:3000/user/profile/settings"
        ctx._page_stall_count[workflow_url] = 5
        page_stats = {
            "recent_visits": 4.0,
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 2.0,
            "recent_post_submit_successes": 0.0,
            "recent_business_target_hits": 0.0,
            "recent_no_business_target_hits": 2.0,
            "recent_low_yield_hits": 2.0,
            "recent_branch_gain": 0.0,
            "recent_line_gain": 0.02,
        }
        ctx._workflow_page_stats[workflow_url] = dict(page_stats)
        _queue_unfinished_workflow(ctx, workflow_url, score=5.0, reason="needs completion")

        demoted = _maybe_demote_low_yield_workflow_page(ctx, workflow_url, page_stats=ctx._workflow_page_stats[workflow_url], current_step=40)

        self.assertTrue(demoted)
        self.assertTrue(workflow_url in ctx._workflow_page_demotions)
        self.assertEqual(_unfinished_workflow_score(ctx, workflow_url), 0.0)
        self.assertLess(_frontier_url_rank(ctx, workflow_url), -1.0)

    def test_frontier_rank_demotes_observed_low_value_family(self):
        from main import _frontier_url_rank

        ctx = _MinimalCtx()
        ctx._current_step = 20
        low_url = "http://localhost:3000/settings/profile"
        neutral_url = "http://localhost:3000/boards/123"
        low_family = "/settings/profile"
        ctx._family_local_stats[low_family] = {
            "visits": 6,
            "value_score": -6.0,
            "recent_visits": 4.0,
            "recent_low_yield_hits": 3.5,
            "recent_no_business_target_hits": 2.5,
            "recent_pseudo_hits": 1.0,
            "recent_last_step": 20,
            "last_low_yield_step": 19,
        }
        ctx._family_value_scores[low_family] = -6.0
        ctx._page_cluster_by_url[low_url] = "cluster_low"
        ctx._page_cluster_stats["cluster_low"] = {
            "distinct_urls": {
                low_url,
                "http://localhost:3000/settings/account",
                "http://localhost:3000/settings/preferences",
            },
            "recent_yield_hits": 0.0,
            "recent_low_yield_hits": 3.0,
        }

        self.assertLess(_frontier_url_rank(ctx, low_url), _frontier_url_rank(ctx, neutral_url))

    def test_frontier_rank_prefers_live_page_signal_over_coarse_family_penalty(self):
        from main import _frontier_url_rank

        ctx = _MinimalCtx()
        ctx._current_step = 24
        live_url = "http://localhost:3000/projects/1/settings/profile"
        stale_url = "http://localhost:3000/projects/1/settings/authentication"
        family = "/projects/:id/settings"
        ctx._family_local_stats[family] = {
            "visits": 8,
            "value_score": -5.5,
            "recent_visits": 5.0,
            "recent_low_yield_hits": 3.0,
            "recent_no_business_target_hits": 2.0,
            "recent_last_step": 24,
            "last_low_yield_step": 23,
        }
        ctx._family_value_scores[family] = -5.5
        ctx._workflow_page_stats[live_url] = {
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 0.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.08,
            "recent_line_gain": 0.25,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 2.0,
        }

        self.assertGreater(_frontier_url_rank(ctx, live_url), _frontier_url_rank(ctx, stale_url))

    def test_frontier_rank_penalizes_cold_settings_route_against_board_detail(self):
        from main import _frontier_url_rank

        ctx = _MinimalCtx()
        settings_url = "http://localhost:3000/settings/profile"
        board_url = "http://localhost:3000/boards/123"

        self.assertLess(_frontier_url_rank(ctx, settings_url), _frontier_url_rank(ctx, board_url))

    def test_runtime_graph_reprime_skips_low_score_settings_when_stalled(self):
        from main import _prime_runtime_graph_queue

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 3
        low_url = "http://localhost:3000/settings/profile"
        high_url = "http://localhost:3000/boards/123"
        ctx._workflow_page_stats[high_url] = {
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 1.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.05,
            "recent_line_gain": 0.18,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 2.0,
        }

        with patch("aiguide_standalone.main._derive_seed_urls_from_graph", return_value=[low_url, high_url]), \
             patch("aiguide_standalone.main._log"):
            injected = _prime_runtime_graph_queue(ctx, limit=4, reason="bfs_exhausted:graph")

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [high_url])

    def test_workflow_cycle_refresh_rebuilds_frontier_from_structured_observer_when_graph_empty(self):
        from main import _run_workflow_cycle_refresh

        ctx = _MinimalCtx()
        ctx.enable_self_bootstrap = False
        ctx._coverage_stall_count = 3
        high_url = "http://localhost:3000/boards/123"
        low_url = "http://localhost:3000/settings/profile"
        ctx._structured_observer_latest = {
            "url": "http://localhost:3000/dashboard",
            "elements": [
                {"tag": "a", "href": "/settings/profile", "text": "Profile", "selector": "a[href='/settings/profile']"},
                {"tag": "a", "href": "/boards/123", "text": "Open board", "selector": "a[href='/boards/123']"},
            ],
        }
        ctx._workflow_page_stats[high_url] = {
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 1.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.05,
            "recent_line_gain": 0.18,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 2.0,
        }

        with patch("main._prime_plateau_workflow_targets", return_value=0), \
             patch("main._prime_runtime_graph_queue", return_value=0), \
             patch("main._log"):
            injected = _run_workflow_cycle_refresh(ctx, reason="bfs_exhausted", bootstrap_limit=4, graph_limit=6)

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [high_url])
        self.assertEqual(ctx._structured_observer_frontier_last["reason"], "bfs_exhausted:structured")

    def test_plateau_workflow_targets_skip_demoted_route_below_refresh_floor(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 3
        ctx._current_step = 10
        low_url = "http://localhost:3000/admin/users"
        high_url = "http://localhost:3000/admin/invitation-edit"
        ctx._workflow_page_demotions[low_url] = {"until_step": 20, "score": 3.0}
        ctx._workflow_page_stats[high_url] = {
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 1.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.05,
            "recent_line_gain": 0.18,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 2.0,
        }
        ctx.runtime.site_map.add_state(
            StateNode(ui_hash="h_low", url=low_url, elements=[SimpleNamespace(element_type="input")])
        )
        ctx.runtime.site_map.add_state(
            StateNode(ui_hash="h_high", url=high_url, elements=[SimpleNamespace(element_type="input")])
        )

        with patch("aiguide_standalone.main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [high_url])

    def test_plateau_workflow_targets_use_productive_family_graph_entries(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3202/parabank"
        ctx._coverage_stall_count = 8
        productive_url = "http://localhost:3202/parabank/openaccount.htm"
        ctx._graph_plan_context_latest = {
            "productive_families": [
                {
                    "url": productive_url,
                    "family": "/parabank/openaccount.htm",
                    "state_count": 1,
                    "success_count": 1,
                    "dead_end_count": 1,
                    "max_element_count": 48,
                }
            ],
        }

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=1.5), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [productive_url])
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["source_counts"]["productive_family"], 1)
        self.assertEqual(derive["selected"], [productive_url])

    def test_plateau_workflow_targets_filter_low_value_document_targets(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3001"
        ctx._coverage_stall_count = 8
        noisy_urls = [
            "webcal://localhost:3001/feed/team/ical.ics",
            "http://localhost:3001/feed/team/ical.ics",
            "http://localhost:3001/users/?department=1&as-csv=1",
            "http://localhost:3001/settings/company/backup/",
        ]
        good_url = "http://localhost:3001/users/edit/1"
        for idx, url in enumerate(noisy_urls + [good_url]):
            ctx.runtime.site_map.add_state(
                StateNode(
                    ui_hash=f"low_value_{idx}",
                    url=url,
                    elements=[SimpleNamespace(element_type="input"), SimpleNamespace(element_type="button")],
                )
            )

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [good_url])
        derive = ctx._plateau_workflow_last["derive"]
        self.assertGreaterEqual(derive["rejected"]["low_value_target"], 3)
        self.assertEqual(derive["selected"], [good_url])

    def test_productive_target_activation_urgency_primes_before_plateau(self):
        from main import _try_productive_target_activation_urgency

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx.aut_name = "agilefant"
        ctx._coverage_stall_count = 2
        ctx._current_step = 30
        productive_url = "http://localhost:3204/agilefant/projectPortfolio.action"
        ctx._graph_plan_context_latest = {
            "productive_families": [
                {
                    "url": productive_url,
                    "family": "/agilefant/projectportfolio.action",
                    "state_count": 3,
                    "success_count": 2,
                    "dead_end_count": 0,
                    "max_element_count": 54,
                }
            ],
        }
        p = SimpleNamespace(url="http://localhost:3204/agilefant/index.action")

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("aiguide_standalone.main._try_frontier_priority", return_value=None), \
             patch("main._log"):
            result = _try_productive_target_activation_urgency(ctx, p, {"url": p.url})

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], productive_url)
        self.assertEqual(ctx._current_stage, "Productive Target Activation")
        self.assertEqual(ctx._productive_target_activation_last["injected"], 1)
        self.assertEqual(ctx._plateau_workflow_last["reason"], "productive_target_activation_urgency")
        self.assertEqual(ctx._plateau_workflow_last["derive"]["selected"], [productive_url])
        self.assertNotIn(productive_url, ctx._bfs_tier1)

    def test_productive_target_activation_urgency_uses_gadael_role_seed(self):
        from main import _try_productive_target_activation_urgency

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3201"
        ctx.aut_name = "gadael"
        ctx._current_role = "admin"
        ctx._coverage_stall_count = 2
        ctx._current_step = 19
        p = SimpleNamespace(url="http://localhost:3201/#/admin/users")

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("aiguide_standalone.main._try_frontier_priority", return_value=None), \
             patch("main._log"):
            result = _try_productive_target_activation_urgency(ctx, p, {"url": p.url})

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], "http://localhost:3201#/admin/requests")
        self.assertEqual(ctx._productive_target_activation_last["fallback_source"], "")
        derive = ctx._productive_target_activation_last["productive_derive"]
        self.assertEqual(derive["source_counts"]["gadael_role_seed"], 5)
        self.assertIn("http://localhost:3201#/admin/requests", derive["selected"])

    @mock.patch.dict(os.environ, {"ENABLE_AUT_SPECIFIC_RECIPES": "1"})
    def test_gadael_admin_user_guard_escapes_broken_users_endpoint(self):
        # Application-named guards are off by default (see
        # main._aut_specific_behavior_enabled); this pins the opt-in path.
        from main import _maybe_escape_gadael_admin_user_crud

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3201"
        ctx.aut_name = "gadael"
        ctx._current_role = "admin"
        ctx._current_step = 6
        ctx.runtime.browser.get_runtime_issue_snapshot = lambda: {
            "count": 2,
            "console_errors": [
                {
                    "kind": "http",
                    "level": "xhr",
                    "text": "HTTP 500 for xhr",
                    "url": "http://localhost:3201/rest/admin/users",
                }
            ],
        }
        p = SimpleNamespace(url="http://localhost:3201/#/admin/user-edit")

        with patch("main._log"):
            result = _maybe_escape_gadael_admin_user_crud(ctx, p, reason="test")

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], "http://localhost:3201#/admin/requests")
        self.assertEqual(ctx._current_stage, "Gadael Admin User Guard")
        self.assertIn("open_create|/admin/user-edit", ctx._workflow_opportunity_cooldowns)
        self.assertEqual(ctx._gadael_admin_user_crud_guard_last["chosen"], "http://localhost:3201#/admin/requests")

    def test_productive_target_activation_urgency_rejects_weak_sitemap_fallback(self):
        from main import _try_productive_target_activation_urgency

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx.aut_name = "agilefant"
        ctx._coverage_stall_count = 2
        ctx._current_step = 30
        ctx._productive_target_activation_sitemap_min_score = 40.0
        candidate = "http://localhost:3204/agilefant/editBacklog.action?backlogId=6"
        ctx.runtime.site_map.add_state(
            StateNode(
                ui_hash="agilefant_backlog",
                url=candidate,
                elements=[SimpleNamespace(element_type="input"), SimpleNamespace(element_type="link")],
            )
        )
        p = SimpleNamespace(url="http://localhost:3204/agilefant/index.action")

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0):
            result = _try_productive_target_activation_urgency(ctx, p, {"url": p.url})

        self.assertIsNone(result)
        self.assertIsNone(ctx.runtime.browser.last_action)
        derive = ctx._productive_target_activation_last["derive"]
        self.assertEqual(derive["rejected"]["score_threshold"], 1)
        self.assertEqual(ctx._productive_target_activation_last["fallback_source"], "site_map")

    def test_productive_target_activation_urgency_allows_strong_sitemap_fallback(self):
        from main import _try_productive_target_activation_urgency

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx.aut_name = "agilefant"
        ctx._coverage_stall_count = 2
        ctx._current_step = 30
        ctx._productive_target_activation_sitemap_min_score = 20.0
        candidate = "http://localhost:3204/agilefant/dailyWork.action"
        ctx.runtime.site_map.add_state(
            StateNode(
                ui_hash="agilefant_daily_work",
                url=candidate,
                elements=[
                    SimpleNamespace(element_type="input"),
                    SimpleNamespace(element_type="input"),
                    SimpleNamespace(element_type="button"),
                    SimpleNamespace(element_type="link"),
                ],
            )
        )
        p = SimpleNamespace(url="http://localhost:3204/agilefant/index.action")

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("aiguide_standalone.main._try_frontier_priority", return_value=None), \
             patch("main._log"):
            result = _try_productive_target_activation_urgency(ctx, p, {"url": p.url})

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], candidate)
        self.assertEqual(ctx._productive_target_activation_last["fallback_source"], "site_map")
        self.assertEqual(ctx._plateau_workflow_last["reason"], "productive_target_activation_urgency:sitemap_fallback")

    def test_productive_target_activation_urgency_keeps_frontier_score_guard(self):
        from main import _try_productive_target_activation_urgency

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx.aut_name = "agilefant"
        ctx._coverage_stall_count = 2
        ctx._current_step = 30
        productive_url = "http://localhost:3204/agilefant/projectPortfolio.action"
        ctx._graph_plan_context_latest = {
            "productive_families": [
                {
                    "url": productive_url,
                    "state_count": 3,
                    "success_count": 2,
                    "dead_end_count": 0,
                    "max_element_count": 54,
                }
            ],
        }
        p = SimpleNamespace(url="http://localhost:3204/agilefant/index.action")

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=-5.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0):
            result = _try_productive_target_activation_urgency(ctx, p, {"url": p.url})

        self.assertIsNone(result)
        self.assertIsNone(ctx.runtime.browser.last_action)
        derive = ctx._productive_target_activation_last["productive_derive"]
        self.assertEqual(derive["rejected"]["low_score"], 1)

    def test_productive_target_activation_urgency_uses_created_object_fallback_target(self):
        from main import _try_productive_target_activation_urgency

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx.aut_name = "agilefant"
        ctx._coverage_stall_count = 3
        ctx._current_step = 64
        target = "http://localhost:3204/agilefant/editBacklog.action?backlogId=6"
        ctx._created_object_context_fallback_targets[target] = {
            "url": target,
            "context_id": "cobj-55-2",
            "object_kind": "project",
            "object_url": "http://localhost:3204/agilefant/editProject.action?projectId=5",
            "created_step": 58,
            "until_step": 96,
            "attempts": 0,
            "max_attempts": 1,
            "source": "graph_frontier",
            "score": 4.8,
            "productive_activation_step": 62,
        }
        p = SimpleNamespace(url="http://localhost:3204/agilefant/projectPortfolio.action")

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("aiguide_standalone.main._try_frontier_priority", return_value=None), \
             patch("main._log"):
            result = _try_productive_target_activation_urgency(ctx, p, {"url": p.url})

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], target)
        derive = ctx._productive_target_activation_last["productive_derive"]
        self.assertEqual(derive["source_counts"]["created_object_fallback_target"], 1)
        self.assertEqual(ctx._plateau_workflow_last["derive"]["selected"], [target])

    def test_plateau_workflow_targets_record_low_score_diagnostics(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx._coverage_stall_count = 8
        productive_url = "http://localhost:3204/agilefant/projectPortfolio.action"
        ctx._graph_plan_context_latest = {
            "productive_families": [
                {
                    "url": productive_url,
                    "family": "/agilefant/projectportfolio.action",
                    "state_count": 3,
                    "success_count": 1,
                    "dead_end_count": 1,
                    "max_element_count": 51,
                }
            ],
        }

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=-5.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 0)
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["candidate_count"], 1)
        self.assertEqual(derive["rejected"]["low_score"], 1)
        self.assertEqual(derive["top_rejected"][0]["url"], productive_url)

    def test_plateau_workflow_targets_relax_low_yield_blacklist_with_productive_evidence(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3202/parabank"
        ctx._coverage_stall_count = 8
        ctx._current_step = 40
        productive_url = "http://localhost:3202/parabank/openaccount.htm"
        ctx._blacklisted_page_families["/parabank/openaccount.htm"] = "low_yield_family_no_branch_gain"
        ctx._graph_plan_context_latest = {
            "productive_families": [
                {
                    "url": productive_url,
                    "state_count": 2,
                    "success_count": 2,
                    "dead_end_count": 1,
                    "max_element_count": 48,
                }
            ],
        }

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [productive_url])
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["relaxed"]["blacklisted"], 1)
        self.assertEqual(derive["rejected"]["blacklisted"], 0)
        self.assertEqual(derive["relaxations"][0]["kind"], "blacklisted")

    def test_productive_suppression_allows_extra_repeated_message_retry(self):
        from main import _maybe_relax_productive_suppression

        ctx = _MinimalCtx()
        ctx._productive_suppression_max_retries = 2
        ctx._productive_repeated_message_max_retries = 4
        ctx._productive_repeated_message_retry_cooldown_steps = 30
        ctx._productive_suppression_relaxations = {
            "blacklisted|/requests": {
                "count": 2,
                "until_step": 40,
                "last_url": "http://localhost:3001/requests",
                "last_reason": "repeated_success_message",
            }
        }

        with patch("main._log"):
            relaxed = _maybe_relax_productive_suppression(
                ctx,
                url="http://localhost:3001/requests",
                family="/requests",
                score=48.0,
                sources=["workflow_reflection_target"],
                kind="blacklisted",
                reason="repeated_success_message",
                current_step=80,
            )

        entry = ctx._productive_suppression_relaxations["blacklisted|/requests"]
        self.assertTrue(relaxed)
        self.assertEqual(entry["count"], 3)
        self.assertEqual(entry["until_step"], 110)

    def test_plateau_workflow_targets_do_not_relax_auth_blacklist(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3202/parabank"
        ctx._coverage_stall_count = 8
        productive_url = "http://localhost:3202/parabank/openaccount.htm"
        ctx._blacklisted_page_families["/parabank/openaccount.htm"] = "unauthorized_auth_failure"
        ctx._graph_plan_context_latest = {
            "productive_families": [
                {
                    "url": productive_url,
                    "state_count": 2,
                    "success_count": 2,
                    "dead_end_count": 1,
                    "max_element_count": 48,
                }
            ],
        }

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 0)
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["relaxed"]["blacklisted"], 0)
        self.assertEqual(derive["rejected"]["blacklisted"], 1)

    def test_productive_activation_rejects_low_evidence_route_on_navigation_guard(self):
        from main import _prime_plateau_workflow_targets, _similarity_route_family_key

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3001"
        ctx._coverage_stall_count = 3
        ctx._current_step = 40
        target = "http://localhost:3001/calendar/teamview?department=1"
        family = _similarity_route_family_key(target)
        ctx._actionability_family_cooldowns[family] = {
            "until_step": 60,
            "reason": "low_yield_family_no_branch_gain",
            "url": target,
        }
        ctx.runtime.site_map.add_state(StateNode(ui_hash="calendar", url=target))

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=30.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0):
            injected = _prime_plateau_workflow_targets(
                ctx,
                limit=2,
                reason="productive_target_activation_urgency:sitemap_fallback",
                bypass_stall_gate=True,
                source_allowlist=["site_map"],
                min_candidate_score=20.0,
            )

        self.assertEqual(injected, 0)
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["rejected"]["navigation_guard"], 1)
        self.assertEqual(derive["top_rejected"][0]["detail"], "actionability_cooldown")

    def test_plateau_workflow_targets_relax_plateau_cooldown_with_productive_evidence(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx._coverage_stall_count = 8
        ctx._current_step = 60
        productive_url = "http://localhost:3204/agilefant/projectPortfolio.action"
        ctx._plateau_workflow_injections = {
            "/agilefant/projectportfolio.action": {
                "until_step": 120,
                "set_at_step": 50,
                "reason": "coverage_stall:plateau",
                "url": productive_url,
            }
        }
        ctx._graph_plan_context_latest = {
            "productive_families": [
                {
                    "url": productive_url,
                    "state_count": 3,
                    "success_count": 2,
                    "dead_end_count": 1,
                    "max_element_count": 51,
                }
            ],
        }

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [productive_url])
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["relaxed"]["cooldown"], 1)
        self.assertEqual(derive["rejected"]["cooldown"], 0)

    def test_plateau_workflow_targets_include_action_style_entity_routes(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx._coverage_stall_count = 8
        target = "http://localhost:3204/agilefant/editBacklog.action?backlogId=6"
        ctx.runtime.site_map.add_state(
            StateNode(
                ui_hash="agilefant_backlog",
                url=target,
                elements=[SimpleNamespace(element_type="input"), SimpleNamespace(element_type="link")],
            )
        )

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [target])
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["source_counts"]["site_map"], 1)

    def test_plateau_workflow_targets_prioritize_materialized_reflection_target(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx._coverage_stall_count = 8
        ctx._current_step = 180
        stale_url = "http://localhost:3204/agilefant/editProject.action?projectId=6"
        target = "http://localhost:3204/agilefant/editBacklog.action?backlogId=6"
        ctx._workflow_opportunity_outcomes = [
            {
                "step": 170 + idx,
                "target": stale_url,
                "source_url": stale_url,
                "useful": False,
                "line_gain": 0.0,
                "branch_gain": 0.0,
            }
            for idx in range(5)
        ]
        ctx._workflow_reflections = [
            {
                "step": 174,
                "source_kind": "workflow_opportunity",
                "all_targets": [
                    {
                        "url": target,
                        "reason": "observer_materialized_target_after_action",
                        "weight": 4.2,
                        "verification": "observer_materialized_target",
                    }
                ],
            }
        ]
        ctx.runtime.site_map.add_state(
            StateNode(ui_hash="stale", url=stale_url, elements=[SimpleNamespace(element_type="input")])
        )
        ctx.runtime.site_map.add_state(
            StateNode(ui_hash="target", url=target, elements=[SimpleNamespace(element_type="input")])
        )

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertGreaterEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1)[0], target)
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["source_counts"]["workflow_reflection_target"], 1)

    def test_plateau_workflow_targets_keep_distinct_materialized_instances(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3204/agilefant"
        ctx._coverage_stall_count = 8
        ctx._current_step = 260
        targets = [
            f"http://localhost:3204/agilefant/editBacklog.action?backlogId={idx}"
            for idx in (5, 6, 7)
        ]
        ctx._workflow_reflections = [
            {
                "step": 255,
                "source_kind": "bdd_open_create",
                "all_targets": [
                    {
                        "url": target,
                        "reason": "observer_materialized_target_after_action",
                        "weight": 4.0,
                        "verification": "observer_materialized_target",
                    }
                    for target in targets
                ],
            }
        ]

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=0.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.75), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="coverage_stall:plateau")

        self.assertEqual(injected, 3)
        self.assertEqual(set(ctx._bfs_tier1), set(targets))
        cooldown_keys = "\n".join(ctx._plateau_workflow_injections.keys()).lower()
        self.assertIn("backlogid=5", cooldown_keys)
        self.assertIn("backlogid=6", cooldown_keys)
        self.assertIn("backlogid=7", cooldown_keys)
        self.assertEqual(len(ctx._plateau_workflow_injections), 3)
        derive = ctx._plateau_workflow_last["derive"]
        self.assertEqual(derive["relaxed"]["score_floor"], 3)
        self.assertEqual(derive["rejected"]["family_seen"], 0)

    def test_plateau_workflow_targets_keep_timeoff_edit_subroutes_distinct(self):
        from main import _plateau_materialized_instance_key

        sources = ["workflow_reflection_target"]
        keys = {
            _plateau_materialized_instance_key("http://localhost:3001/users/edit/3", sources),
            _plateau_materialized_instance_key("http://localhost:3001/users/edit/3/schedule", sources),
            _plateau_materialized_instance_key("http://localhost:3001/users/edit/3/absences", sources),
        }

        self.assertEqual(len(keys), 3)
        joined = "\n".join(sorted(keys))
        self.assertIn("path_id=users:3", joined)
        self.assertIn("path_id=users:3:schedule", joined)
        self.assertIn("path_id=users:3:absences", joined)

    def test_productive_activation_uses_short_cooldown_not_plateau_cooldown(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3001"
        ctx._coverage_stall_count = 2
        ctx._current_step = 40
        ctx._plateau_workflow_cooldown_steps = 90
        ctx._productive_target_activation_cooldown_steps = 16
        target = "http://localhost:3001/users/edit/3/schedule"
        ctx._workflow_reflections = [
            {
                "step": 38,
                "all_targets": [
                    {
                        "url": target,
                        "reason": "observer_materialized_target_after_action",
                        "weight": 4.0,
                        "verification": "observer_materialized_target",
                    }
                ],
            }
        ]

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=0.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(
                ctx,
                limit=1,
                reason="productive_target_activation_urgency",
                bypass_stall_gate=True,
                source_allowlist=["workflow_reflection_target"],
                min_candidate_score=24.0,
            )

        self.assertEqual(injected, 1)
        self.assertEqual(len(ctx._plateau_workflow_injections), 1)
        cooldown = next(iter(ctx._plateau_workflow_injections.values()))
        self.assertEqual(cooldown["until_step"], 56)
        self.assertEqual(cooldown["reason"], "productive_target_activation_urgency")

    def test_workflow_recent_route_utility_penalizes_weak_surface_widgets(self):
        from main import _workflow_recent_route_utility

        ctx = _MinimalCtx()
        ctx._current_step = 120
        url = "http://localhost:3204/agilefant/portlets.action?collectionId=2"
        ctx._workflow_opportunity_outcomes = [
            {
                "step": 112,
                "target": url,
                "source_url": url,
                "current_url": url,
                "useful": True,
                "weak_success_no_object": True,
                "success_strength": "weak_success_no_object",
                "line_gain": 0.0,
                "branch_gain": 0.0,
                "materialized_target_count": 0,
                "object_evidence_count": 0,
                "dom_object_delta_count": 0,
                "materialized_widget_count": 2,
            },
            {
                "step": 118,
                "target": url,
                "source_url": url,
                "current_url": url,
                "useful": False,
                "line_gain": 0.0,
                "branch_gain": 0.0,
                "materialized_target_count": 0,
                "object_evidence_count": 0,
                "dom_object_delta_count": 0,
                "materialized_widget_count": 1,
            },
        ]

        self.assertLessEqual(_workflow_recent_route_utility(ctx, url), -4.0)

    def test_workflow_recent_route_utility_penalizes_error_surface(self):
        from main import _workflow_recent_route_utility

        ctx = _MinimalCtx()
        ctx._current_step = 80
        url = "http://localhost:3204/agilefant/generatePortfolioReport.action"
        ctx._workflow_opportunity_outcomes = [
            {
                "step": 78,
                "target": url,
                "source_url": url,
                "current_url": url,
                "useful": False,
                "line_gain": 0.0,
                "branch_gain": 0.0,
                "materialized_target_count": 0,
                "object_evidence_count": 0,
                "dom_object_delta_count": 0,
                "materialized_widget_count": 0,
                "runtime_issue_text": "HTTP 500 for document http://localhost:3204/agilefant/generatePortfolioReport.action",
            }
        ]

        self.assertLessEqual(_workflow_recent_route_utility(ctx, url), -2.0)

    def test_workflow_recent_route_utility_ignores_unrelated_runtime_error_tail(self):
        from main import _workflow_recent_route_utility

        ctx = _MinimalCtx()
        ctx._current_step = 80
        url = "http://localhost:3204/agilefant/editUser.action"
        ctx._workflow_opportunity_outcomes = [
            {
                "step": 78,
                "target": url,
                "source_url": url,
                "current_url": url,
                "useful": True,
                "line_gain": 0.0,
                "branch_gain": 0.0,
                "materialized_target_count": 1,
                "object_evidence_count": 1,
                "dom_object_delta_count": 0,
                "materialized_widget_count": 0,
                "runtime_issue_text": "HTTP 500 for document http://localhost:3204/agilefant/storeSettings.action",
            }
        ]

        self.assertGreater(_workflow_recent_route_utility(ctx, url), 0.0)

    def test_idle_filter_skips_low_score_navigation_target_when_stalled(self):
        from strategies.exploration import _filter_idle_elements

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 3
        good_url = "http://localhost:3000/admin/invitation-edit"
        ctx._workflow_page_stats[good_url] = {
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 1.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.05,
            "recent_line_gain": 0.18,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 2.0,
        }
        site_map = ctx.runtime.site_map
        site_map.states["root"] = SimpleNamespace(url="http://localhost:3000/", is_virtual=False)
        low_el = SimpleNamespace(
            text="Profile",
            selector='a[href="/settings/profile"]',
            element_type="link",
            triggered_api_requests=False,
            href="/settings/profile",
        )
        good_el = SimpleNamespace(
            text="Invite User",
            selector='a[href="/admin/invitation-edit"]',
            element_type="link",
            triggered_api_requests=False,
            href="/admin/invitation-edit",
        )

        filtered = _filter_idle_elements(ctx, site_map, [("root", low_el), ("root", good_el)])

        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0][1].selector, good_el.selector)

    def test_idle_filter_anti_starvation_readmits_least_bad_when_all_below_floor(self):
        """When every idle target scores below floor, re-admit the single least-bad
        one instead of skipping all and livelocking (idling to timeout)."""
        import os
        from unittest import mock
        import strategies.exploration as expl
        from strategies.exploration import _filter_idle_elements

        # Force every target below the floor; make one less-bad than the other so
        # the fallback deterministically picks the least-bad ("prefs", -3.0).
        def fake_score(ctx, url, reason="", hint_text=""):
            if "prefs" in url:
                return (-3.0, 0.75)
            return (-5.0, 0.75)

        def _mk():
            ctx = _MinimalCtx()
            ctx._coverage_stall_count = 3
            site_map = ctx.runtime.site_map
            site_map.states["root"] = SimpleNamespace(url="http://localhost:3000/", is_virtual=False)
            els = [
                ("root", SimpleNamespace(text="Profile", selector='a[href="/settings/profile"]',
                                         element_type="link", triggered_api_requests=False, href="/settings/profile")),
                ("root", SimpleNamespace(text="Preferences", selector='a[href="/settings/prefs"]',
                                         element_type="link", triggered_api_requests=False, href="/settings/prefs")),
            ]
            return ctx, site_map, els

        # Default (anti-starvation on): all below floor → exactly one re-admitted (least-bad).
        ctx, site_map, els = _mk()
        with mock.patch.object(expl, "_weighted_route_score_snapshot", fake_score):
            filtered = _filter_idle_elements(ctx, site_map, els)
        self.assertEqual(len(filtered), 1)
        self.assertIn("prefs", filtered[0][1].selector)

        # Disabled via env: all below floor → none admitted (old livelock behavior).
        ctx, site_map, els = _mk()
        with mock.patch.object(expl, "_weighted_route_score_snapshot", fake_score), \
             mock.patch.dict(os.environ, {"IDLE_ANTI_STARVATION": "0"}, clear=False):
            filtered_off = _filter_idle_elements(ctx, site_map, els)
        self.assertEqual(len(filtered_off), 0)

    def test_idle_sort_prefers_modal_opener_over_blank_generic_div(self):
        from strategies.exploration import _filter_idle_elements, _idle_element_sort_key

        ctx = _MinimalCtx()
        site_map = ctx.runtime.site_map
        blank_el = InteractiveElement(
            selector="div.board-shell",
            tag="div",
            text="",
            element_type="div",
        )
        modal_el = InteractiveElement(
            selector='div[data-bs-toggle="modal"]',
            tag="div",
            text="Invite member",
            element_type="div",
        )
        site_map.add_state(
            StateNode(
                ui_hash="root",
                url="http://localhost:3000/",
                elements=[blank_el, modal_el],
            )
        )

        with patch("main._action_failure_penalty", return_value=0), \
             patch("main._is_action_on_cooldown", return_value=False), \
             patch("main._is_actionability_route_on_cooldown", return_value=False), \
             patch("main._is_off_target_documentation_page", return_value=False), \
             patch("main._role_allows_navigation", return_value=True), \
             patch("main._is_similarity_route_on_cooldown", return_value=False), \
             patch("strategies.exploration._weighted_route_score_snapshot", return_value=(1.0, -999.0)):
            filtered = _filter_idle_elements(ctx, site_map, site_map.get_all_uninteracted())

        for _uid, _el in filtered:
            _el._repeat_penalty = 0
        filtered.sort(key=_idle_element_sort_key)

        self.assertEqual(filtered[0][1].selector, modal_el.selector)

    def test_idle_filter_prunes_blank_generic_div_on_low_score_page(self):
        from strategies.exploration import _filter_idle_elements

        ctx = _MinimalCtx()
        site_map = ctx.runtime.site_map
        blank_el = InteractiveElement(
            selector="div.board-shell",
            tag="div",
            text="",
            element_type="div",
        )
        site_map.add_state(
            StateNode(
                ui_hash="root",
                url="http://localhost:3000/settings",
                elements=[blank_el],
            )
        )

        with patch("main._action_failure_penalty", return_value=0), \
             patch("main._is_action_on_cooldown", return_value=False), \
             patch("main._is_actionability_route_on_cooldown", return_value=False), \
             patch("main._is_off_target_documentation_page", return_value=False), \
             patch("main._role_allows_navigation", return_value=True), \
             patch("main._is_similarity_route_on_cooldown", return_value=False), \
             patch("strategies.exploration._weighted_route_score_snapshot", return_value=(-1.0, 0.75)), \
             patch("strategies.exploration._log"):
            filtered = _filter_idle_elements(ctx, site_map, site_map.get_all_uninteracted())

        self.assertEqual(filtered, [])
        self.assertTrue(blank_el.interacted)
        self.assertIn("http://localhost:3000/settings|div.board-shell", ctx._interacted_url_selectors)

    def test_llm_rescue_skips_low_score_navigate_suggestion_and_uses_better_one(self):
        from strategies.exploration import _llm_exploration_rescue

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 3
        ctx._llm_done_check_max = 3
        good_url = "http://localhost:3000/admin/invitation-edit"
        ctx._workflow_page_stats[good_url] = {
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 1.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.05,
            "recent_line_gain": 0.18,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 2.0,
        }
        llm = MagicMock()
        llm._backend = True
        llm.check_exploration_completeness.return_value = {
            "truly_done": False,
            "suggestions": [
                {"type": "navigate", "target": "/settings/profile", "reason": "check profile settings"},
                {"type": "navigate", "target": "/admin/invitation-edit", "reason": "open invite workflow"},
            ],
            "new_categories": [],
            "category_mappings": [],
            "reasoning": "There are still unexplored workflows.",
        }
        ctx._loop_ctx = SimpleNamespace(llm_service=llm)

        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan"):
            result = _llm_exploration_rescue(ctx, _FakePerception("http://localhost:3000/", []), stall_reason="bfs_complete")

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], good_url)

    def test_llm_diag_skips_low_score_navigation_and_uses_better_target(self):
        from main import _execute_llm_plan

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 3
        good_url = "http://localhost:3000/admin/invitation-edit"
        ctx._workflow_page_stats[good_url] = {
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 1.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.05,
            "recent_line_gain": 0.18,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 2.0,
        }
        plan = {
            "actions": [
                {"type": "navigate", "value": "http://localhost:3000/settings/profile", "reason": "open profile settings"},
                {"type": "navigate", "value": good_url, "reason": "open invite workflow"},
            ]
        }
        ctx.runtime.browser.observe_state = MagicMock(
            side_effect=[
                {"url": "http://localhost:3000/", "html": "<html></html>", "title": "Root"},
                {"url": "http://localhost:3000/", "html": "<html></html>", "title": "Root"},
                {"url": good_url, "html": "<html></html>", "title": "Invite"},
            ]
        )

        with patch("main._log"), \
             patch(
                 "strategies.exploration._weighted_route_score_snapshot",
                 side_effect=[(-1.0, 0.75), (2.0, 0.75)],
             ):
            result = _execute_llm_plan(ctx, plan)

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], good_url)

    def test_llm_diag_click_no_transition_records_failure_and_skips_repeat(self):
        from main import _execute_llm_plan

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 6
        same_state = {"url": "http://localhost:3000/projects/111", "html": "<html></html>", "title": "Project"}
        ctx.runtime.browser.observe_state = MagicMock(
            side_effect=[
                same_state,
                same_state,
                same_state,
            ]
        )
        plan = {
            "actions": [
                {"type": "click", "selector": ".new-project-button", "reason": "Try to create a new project"},
            ]
        }

        with patch("main._log"):
            first = _execute_llm_plan(ctx, plan)
            second = _execute_llm_plan(ctx, plan)

        self.assertIsNone(first)
        self.assertIsNone(second)
        self.assertEqual(ctx.runtime.browser.execute_count, 1)
        self.assertTrue(ctx._action_failure_count)

    def test_llm_diag_wait_only_is_not_counted_as_productive(self):
        from main import _execute_llm_plan

        ctx = _MinimalCtx()
        plan = {
            "actions": [
                {"type": "wait", "value": "5000", "reason": "Allow async work to settle"},
            ]
        }

        with patch("main._log"):
            result = _execute_llm_plan(ctx, plan)

        self.assertIsNone(result)
        ctx.runtime.browser.page.wait_for_timeout.assert_called_once()
        self.assertEqual(ctx.runtime.browser.execute_count, 0)

    def test_llm_diag_navigate_same_state_is_not_productive(self):
        from main import _execute_llm_plan

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 6
        same_state = {"url": "http://localhost:3000/dashboard", "html": "<html></html>", "title": "Dashboard"}
        ctx.runtime.browser.observe_state = MagicMock(
            side_effect=[
                same_state,
                same_state,
            ]
        )
        plan = {
            "actions": [
                {"type": "navigate", "value": "http://localhost:3000/dashboard", "reason": "try dashboard again"},
            ]
        }

        with patch("main._log"), \
             patch("strategies.exploration._weighted_route_score_snapshot", return_value=(1.0, 0.75)):
            result = _execute_llm_plan(ctx, plan)

        self.assertIsNone(result)
        self.assertEqual(ctx.runtime.browser.execute_count, 1)
        self.assertTrue(ctx._action_failure_count)

    def test_llm_diag_fill_same_state_is_not_productive(self):
        from main import _execute_llm_plan

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 6
        same_state = {"url": "http://localhost:3000/profile", "html": "<html></html>", "title": "Profile"}
        ctx.runtime.browser.observe_state = MagicMock(
            side_effect=[
                same_state,
                same_state,
            ]
        )
        plan = {
            "actions": [
                {"type": "fill", "selector": "input[name='displayName']", "value": "Maple", "reason": "update profile"},
            ]
        }

        with patch("main._log"):
            result = _execute_llm_plan(ctx, plan)

        self.assertIsNone(result)
        self.assertEqual(ctx.runtime.browser.execute_count, 1)
        self.assertTrue(ctx._action_failure_count)

    def test_llm_diag_fill_new_success_signal_counts_as_productive(self):
        from main import _execute_llm_plan

        ctx = _MinimalCtx()
        before_state = {"url": "http://localhost:3000/profile", "html": "<html></html>", "title": "Profile"}
        after_state = {"url": "http://localhost:3000/profile", "html": "<html></html>", "title": "Profile saved"}
        ctx.runtime.browser.observe_state = MagicMock(
            side_effect=[
                before_state,
                after_state,
            ]
        )

        def perceive(state):
            success = ["saved"] if state.get("title") == "Profile saved" else []
            return SimpleNamespace(
                url=state.get("url", ""),
                page_type=SimpleNamespace(value="CONTENT_PAGE"),
                form_fields=[],
                raw_text=state.get("html", ""),
                title=state.get("title", ""),
                links=[],
                error_signals=[],
                success_signals=success,
            )

        ctx.perceptor = SimpleNamespace(perceive=perceive)
        plan = {
            "actions": [
                {"type": "fill", "selector": "input[name='displayName']", "value": "Maple", "reason": "update profile"},
            ]
        }

        with patch("main._log"):
            result = _execute_llm_plan(ctx, plan)

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.execute_count, 1)

    def test_llm_diag_repeated_same_family_failure_sets_actionability_cooldown(self):
        from main import _execute_llm_plan, _is_actionability_route_on_cooldown

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 6
        same_state = {"url": "http://localhost:3000/dashboard", "html": "<html></html>", "title": "Dashboard"}
        ctx.runtime.browser.observe_state = MagicMock(
            side_effect=[
                same_state,
                same_state,
                same_state,
                same_state,
            ]
        )
        plan = {
            "actions": [
                {"type": "navigate", "value": "http://localhost:3000/dashboard", "reason": "try dashboard again"},
            ]
        }

        with patch("main._log"), \
             patch("strategies.exploration._weighted_route_score_snapshot", return_value=(1.0, 0.75)):
            first = _execute_llm_plan(ctx, plan)
            second = _execute_llm_plan(ctx, plan)

        self.assertIsNone(first)
        self.assertIsNone(second)
        self.assertTrue(_is_actionability_route_on_cooldown(ctx, same_state["url"]))

    def test_sanitize_loaded_family_memory_clears_cross_run_recent_bias(self):
        from main import _sanitize_loaded_family_memory, _family_recent_positive_strength

        raw = {
            "family_local_stats": {
                "/boards/:id": {
                    "visits": 106,
                    "yield_hits": 25,
                    "line_gain": 187.60254749568213,
                    "branch_gain": 173.48736208896446,
                    "low_yield_hits": 16,
                    "pseudo_hits": 23,
                    "actionable_form_hits": 1,
                    "submit_intent_hits": 14,
                    "similar_hits": 87,
                    "post_submit_successes": 3.0,
                    "business_target_hits": 0.0,
                    "no_business_target_hits": 1.0,
                    "recent_visits": 84.69255159544309,
                    "recent_line_gain": 180.3108913045444,
                    "recent_branch_gain": 163.016957660876,
                    "recent_yield_hits": 20.018932187304024,
                    "recent_low_yield_hits": 5.001207179176458,
                    "recent_pseudo_hits": 2.692551595171858,
                    "recent_actionable_form_hits": 2.7122993169483145e-10,
                    "recent_submit_intent_hits": 0.02009914049402938,
                    "recent_similar_hits": 65.69255159544309,
                    "recent_post_submit_successes": 1.2228982602819276e-05,
                    "recent_business_target_hits": 0.0,
                    "recent_no_business_target_hits": 2.7122993169483145e-10,
                    "recent_last_step": 220,
                    "last_visit_step": 10,
                    "last_yield_step": 1,
                    "last_low_yield_step": 10,
                    "last_business_target_step": 0,
                    "last_post_submit_success_step": 150,
                    "last_no_business_target_step": 93,
                    "max_page_stall": 6,
                    "value_score": 11.12,
                }
            },
            "family_local_modes": {"/boards/:id": {"mode": "deep", "reason": "stale", "step": 220}},
            "family_local_focus": {"family": "/boards/:id", "until_step": 230},
            "family_local_suppressed": {"/boards/:id": {"until_step": 240, "reason": "stale"}},
            "family_value_scores": {"/boards/:id": 11.12},
            "family_audit_summary": "stale",
        }

        sanitized = _sanitize_loaded_family_memory(raw)
        stats = sanitized["family_local_stats"]["/boards/:id"]

        self.assertEqual(stats["recent_branch_gain"], 0.0)
        self.assertEqual(stats["recent_line_gain"], 0.0)
        self.assertEqual(stats["recent_yield_hits"], 0.0)
        self.assertEqual(stats["recent_last_step"], 0)
        self.assertEqual(stats["last_post_submit_success_step"], 0)
        self.assertEqual(sanitized["family_local_modes"], {})
        self.assertEqual(sanitized["family_local_focus"], {})
        self.assertEqual(sanitized["family_local_suppressed"], {})
        self.assertEqual(sanitized["family_audit_summary"], "")
        self.assertLess(_family_recent_positive_strength(stats), 1.0)
        self.assertAlmostEqual(sanitized["family_value_scores"]["/boards/:id"], 11.12, places=2)

    def test_dead_end_recovery_prefers_higher_ranked_unexplored_state(self):
        from strategies.recovery import _recover_from_dead_end

        ctx = _MinimalCtx()
        ctx.runtime.browser.page.go_back.side_effect = Exception("no history")
        low_url = "http://localhost:3000/settings/profile"
        high_url = "http://localhost:3000/admin/invitation-edit"
        ctx._workflow_page_stats[high_url] = {
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_post_submit_successes": 1.0,
            "recent_yield_hits": 1.0,
            "recent_branch_gain": 0.05,
            "recent_line_gain": 0.18,
            "recent_low_yield_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "recent_visits": 2.0,
        }
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_low", url=low_url))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_high", url=high_url))

        with patch("strategies.recovery._log"), patch("main._log_plan"):
            result = _recover_from_dead_end(ctx)

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], high_url)

    def test_frontier_small_variation_penalty_hits_low_yield_sibling_loop(self):
        from main import _frontier_small_variation_repeat_penalty, _similarity_route_family_key

        ctx = _MinimalCtx()
        ctx._last_good_url = "http://localhost:3000/projects/111"
        ctx._current_step = 18
        ctx._coverage_stall_count = 6
        candidate = "http://localhost:3000/projects/222"
        family = _similarity_route_family_key(candidate)
        ctx._family_local_stats[family] = {
            "recent_visits": 6.0,
            "recent_low_yield_hits": 3.0,
            "recent_similar_hits": 5.0,
            "recent_business_target_hits": 0.0,
            "recent_post_submit_successes": 0.0,
            "recent_yield_hits": 0.0,
            "recent_branch_gain": 0.0,
            "last_post_submit_success_step": 0,
            "last_business_target_step": 0,
            "last_yield_step": 0,
        }
        cluster = "CONTENT_PAGE|no_form|project_cluster"
        ctx._page_cluster_by_url[candidate] = cluster
        ctx._page_cluster_stats[cluster] = {
            "distinct_urls": {
                "http://localhost:3000/projects/111",
                "http://localhost:3000/projects/222",
                "http://localhost:3000/projects/333",
            },
            "recent_yield_hits": 0.0,
            "recent_low_yield_hits": 3.0,
        }

        penalty = _frontier_small_variation_repeat_penalty(ctx, candidate)

        self.assertGreaterEqual(penalty, 2.0)

    def test_frontier_small_variation_penalty_preserves_live_workflow_page(self):
        from main import _frontier_small_variation_repeat_penalty, _similarity_route_family_key

        ctx = _MinimalCtx()
        ctx._last_good_url = "http://localhost:3000/projects/111"
        ctx._current_step = 18
        ctx._coverage_stall_count = 6
        candidate = "http://localhost:3000/projects/222/edit"
        family = _similarity_route_family_key(candidate)
        ctx._family_local_stats[family] = {
            "recent_visits": 6.0,
            "recent_low_yield_hits": 4.0,
            "recent_similar_hits": 5.0,
            "recent_business_target_hits": 0.0,
            "recent_post_submit_successes": 0.0,
            "recent_yield_hits": 0.0,
            "recent_branch_gain": 0.0,
            "last_post_submit_success_step": 0,
            "last_business_target_step": 0,
            "last_yield_step": 0,
        }

        penalty = _frontier_small_variation_repeat_penalty(
            ctx,
            candidate,
            page_stats={"recent_actionable_form_hits": 2.0, "recent_submit_intent_hits": 1.0},
            page_has_live_work=True,
        )

        self.assertEqual(penalty, 0.0)

    def test_idle_link_to_demoted_workflow_target_is_suppressed(self):
        from main import _workflow_page_demotion_entry
        from strategies.exploration import _idle_target_is_demoted_workflow

        ctx = _MinimalCtx()
        ctx._current_step = 15
        target = "http://localhost:3000/signup"
        entry = _workflow_page_demotion_entry(ctx, target)
        entry.update({"until_step": 25, "reason": "low_yield_workflow"})
        element = SimpleNamespace(selector='a[href="/signup"]', href="", text="Sign Up")

        self.assertTrue(
            _idle_target_is_demoted_workflow(ctx, "http://localhost:3000/signin", element)
        )

    def test_productive_workflow_page_is_not_demoted(self):
        from main import _maybe_demote_low_yield_workflow_page

        ctx = _MinimalCtx()
        ctx._current_step = 22
        workflow_url = "http://localhost:3000/admin/settings/post"
        ctx._page_stall_count[workflow_url] = 2
        ctx._workflow_page_stats[workflow_url] = {
            "recent_visits": 4.0,
            "recent_actionable_form_hits": 2.0,
            "recent_submit_intent_hits": 2.0,
            "recent_post_submit_successes": 1.0,
            "recent_business_target_hits": 1.0,
            "recent_no_business_target_hits": 0.0,
            "recent_low_yield_hits": 0.0,
            "recent_branch_gain": 0.08,
            "recent_line_gain": 0.20,
        }

        demoted = _maybe_demote_low_yield_workflow_page(
            ctx,
            workflow_url,
            page_stats=ctx._workflow_page_stats[workflow_url],
            current_step=22,
        )

        self.assertFalse(demoted)
        self.assertNotIn(workflow_url, ctx._workflow_page_demotions)

    def test_repeat_sensitive_entity_detail_page_demotes_earlier(self):
        from main import _maybe_demote_low_yield_workflow_page

        ctx = _MinimalCtx()
        ctx._current_step = 18
        workflow_url = "http://localhost:3000/projects/123456"
        ctx._page_stall_count[workflow_url] = 3
        ctx._workflow_page_stats[workflow_url] = {
            "recent_visits": 2.2,
            "recent_actionable_form_hits": 0.0,
            "recent_submit_intent_hits": 0.0,
            "recent_post_submit_successes": 0.0,
            "recent_business_target_hits": 0.0,
            "recent_no_business_target_hits": 1.5,
            "recent_low_yield_hits": 1.2,
            "recent_branch_gain": 0.0,
            "recent_line_gain": 0.0,
        }

        demoted = _maybe_demote_low_yield_workflow_page(
            ctx,
            workflow_url,
            page_stats=ctx._workflow_page_stats[workflow_url],
            current_step=18,
        )

        self.assertTrue(demoted)
        self.assertIn(workflow_url, ctx._workflow_page_demotions)

    def test_same_entity_repeat_chain_demotes_sibling_edit_pages(self):
        from main import _maybe_demote_low_yield_workflow_page

        ctx = _MinimalCtx()
        ctx._current_step = 40
        current_url = "http://localhost:3000/users/edit/6/absences"
        sibling_url = "http://localhost:3000/users/edit/6/schedule"
        ctx._page_stall_count[current_url] = 3
        ctx._page_stall_count[sibling_url] = 4
        ctx._workflow_page_stats[current_url] = {
            "recent_visits": 2.2,
            "recent_actionable_form_hits": 0.0,
            "recent_submit_intent_hits": 0.0,
            "recent_post_submit_successes": 0.8,
            "recent_business_target_hits": 0.0,
            "recent_no_business_target_hits": 1.6,
            "recent_low_yield_hits": 1.6,
            "recent_branch_gain": 0.0,
            "recent_line_gain": 0.0,
        }
        ctx._workflow_page_stats[sibling_url] = {
            "recent_visits": 2.1,
            "recent_actionable_form_hits": 0.0,
            "recent_submit_intent_hits": 0.0,
            "recent_post_submit_successes": 0.9,
            "recent_business_target_hits": 0.0,
            "recent_no_business_target_hits": 1.7,
            "recent_low_yield_hits": 1.7,
            "recent_branch_gain": 0.0,
            "recent_line_gain": 0.0,
        }

        demoted = _maybe_demote_low_yield_workflow_page(
            ctx,
            current_url,
            page_stats=ctx._workflow_page_stats[current_url],
            current_step=40,
        )

        self.assertTrue(demoted)
        self.assertIn(current_url, ctx._workflow_page_demotions)
        self.assertIn(sibling_url, ctx._workflow_page_demotions)
        self.assertIn("/users/edit/6", ctx._workflow_entity_chain_cooldowns)

    def test_same_entity_chain_block_reason_uses_explicit_chain_cooldown(self):
        from main import _workflow_same_entity_chain_block_reason

        ctx = _MinimalCtx()
        ctx._current_step = 25
        ctx._workflow_entity_chain_cooldowns["/users/edit/6"] = {
            "until_step": 40,
            "reason": "low_yield_chain",
            "score": 4.0,
        }

        reason = _workflow_same_entity_chain_block_reason(
            ctx,
            "http://localhost:3000/users/edit/6/schedule/",
        )

        self.assertEqual(reason, "same_entity_chain_cooldown:/users/edit/6")

    def test_completed_workflow_transition_temporarily_suppresses_source_replay(self):
        from main import (
            _is_actionability_route_on_cooldown,
            _mark_completed_workflow_transition,
            _queue_unfinished_workflow,
            _unfinished_workflow_score,
            _workflow_page_is_demoted,
        )

        ctx = _MinimalCtx()
        ctx._current_step = 12
        source_url = "http://localhost:3201/#/admin/invitation-edit"
        destination_url = "http://localhost:3201/#/admin/invitations"
        _queue_unfinished_workflow(ctx, source_url, score=4.0, reason="pending submit")

        completed = _mark_completed_workflow_transition(
            ctx,
            source_url,
            destination_url,
            reason="post_submit_success",
        )

        self.assertTrue(completed)
        self.assertTrue(_workflow_page_is_demoted(ctx, source_url))
        self.assertTrue(_is_actionability_route_on_cooldown(ctx, source_url))
        self.assertEqual(_unfinished_workflow_score(ctx, source_url), 0.0)

    def test_planned_navigation_blocks_cooled_workflow_but_allows_required_login(self):
        from main import _planned_navigation_block_reason, _set_actionability_route_cooldown

        ctx = _MinimalCtx()
        ctx._current_step = 9
        stalled_form = "http://localhost:3201/#/admin/compulsoryleaves"
        _set_actionability_route_cooldown(
            ctx,
            stalled_form,
            reason="low_yield_family_no_branch_gain",
            steps=10,
        )

        self.assertEqual(
            _planned_navigation_block_reason(ctx, stalled_form),
            "actionability_cooldown",
        )
        ctx._has_authenticated = False
        self.assertEqual(
            _planned_navigation_block_reason(ctx, "http://localhost:3201/#/login"),
            "",
        )

    def test_planned_navigation_blocks_generic_low_value_docs_and_service_surfaces(self):
        from main import _planned_navigation_block_reason

        ctx = _MinimalCtx()

        self.assertEqual(
            _planned_navigation_block_reason(ctx, "http://localhost:3202/parabank/api-docs/index.html"),
            "low_value_surface:document_segment",
        )
        self.assertEqual(
            _planned_navigation_block_reason(ctx, "http://localhost:3202/parabank/services/ParaBank?wsdl"),
            "low_value_surface:service_endpoint_route",
        )

    def test_planned_navigation_allows_tiny_graph_authenticated_breakout_despite_cooldown(self):
        from main import _planned_navigation_block_reason, _set_actionability_route_cooldown

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3201"
        ctx._current_step = 9
        ctx._has_authenticated = True
        ctx._false_done_recovery_count = 1
        ctx._structured_observer_latest = {"element_count": 0}
        ctx._visited_links = {
            "http://localhost:3201/boards/1",
            "http://localhost:3201/dashboard",
        }
        ctx.runtime.site_map.add_state(StateNode(ui_hash="s1", url="http://localhost:3201/boards/1", elements=[]))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="s2", url="http://localhost:3201/dashboard", elements=[]))
        ctx.runtime.browser.observe_state = MagicMock(return_value={"url": "http://localhost:3201/boards/1"})

        target = "http://localhost:3201/admin"
        _set_actionability_route_cooldown(
            ctx,
            target,
            reason="low_yield_family_no_branch_gain",
            steps=10,
        )

        self.assertEqual(_planned_navigation_block_reason(ctx, target), "")

    def test_authenticated_landing_context_reopens_same_spa_route(self):
        from main import (
            _is_actionability_route_on_cooldown,
            _is_similarity_route_on_cooldown,
            _set_actionability_route_cooldown,
            _set_similarity_route_cooldown,
            _unlock_authenticated_landing_context,
        )

        ctx = _MinimalCtx()
        ctx._current_step = 8
        landing = "http://localhost:3201/#/home"
        normalized = "http://localhost:3201#/home"
        _set_actionability_route_cooldown(ctx, landing, reason="pre_auth_dead_end", steps=20)
        _set_similarity_route_cooldown(
            ctx,
            landing,
            reason="pre_auth_dead_end",
            similarity_score=1.0,
            steps=20,
        )
        ctx._bfs_scanned_pages.add(normalized)
        ctx._visited_links.add(normalized)
        ctx._interacted_url_selectors.add(f'{normalized}|button[type="button"]')

        unlocked = _unlock_authenticated_landing_context(ctx, landing)

        self.assertTrue(unlocked)
        self.assertFalse(_is_actionability_route_on_cooldown(ctx, landing))
        self.assertFalse(_is_similarity_route_on_cooldown(ctx, landing))
        self.assertNotIn(normalized, ctx._bfs_scanned_pages)
        self.assertNotIn(normalized, ctx._visited_links)
        self.assertNotIn(f'{normalized}|button[type="button"]', ctx._interacted_url_selectors)

    def test_similarity_route_family_key_groups_sibling_user_pages(self):
        """Similarity throttling should group sibling user sub-pages together."""
        from main import (
            _estimate_url_actionability_score,
            _page_family_key,
            _similarity_route_family_key,
        )

        self.assertEqual(
            _similarity_route_family_key("http://localhost:4567/user/existing_user/bookmarks"),
            "/user/existing_user",
        )
        self.assertEqual(
            _similarity_route_family_key("http://localhost:4567/admin/manage/categories/1"),
            "/admin/manage/categories",
        )
        self.assertEqual(
            _page_family_key("http://localhost:3201/#/admin/invitation-edit"),
            "/admin/invitation-edit",
        )
        self.assertNotEqual(
            _similarity_route_family_key("http://localhost:3201/#/admin/invitation-edit"),
            _similarity_route_family_key("http://localhost:3201/#/admin/user-edit"),
        )
        self.assertGreater(
            _estimate_url_actionability_score("http://localhost:3201/#/admin/invitation-edit"),
            0,
        )

    def test_adaptive_profile_classifies_breadth_heavy(self):
        """High similarity across many unique URLs should prefer breadth mode."""
        from main import _classify_adaptive_exploration_profile

        recent_trace = [
            (i, f"http://localhost:4567/user/existing_user/page-{i}", "CONTENT_PAGE", "no_form")
            for i in range(1, 9)
        ]
        profile, reason = _classify_adaptive_exploration_profile(
            recent_trace,
            [1, 1, 1, 1, 0, 1, 1, 0],
            4,
        )

        self.assertEqual(profile, "breadth-heavy")
        self.assertIn("sim=", reason)

    def test_adaptive_profile_classifies_depth_heavy(self):
        """Repeated form-heavy flow in one family should prefer depth mode."""
        from main import _classify_adaptive_exploration_profile

        recent_trace = [
            (1, "http://localhost:4567/wizard/flow/step-1", "GENERIC_FORM", "f1"),
            (2, "http://localhost:4567/wizard/flow/step-1", "GENERIC_FORM", "f1"),
            (3, "http://localhost:4567/wizard/flow/step-2", "GENERIC_FORM", "f2"),
            (4, "http://localhost:4567/wizard/flow/step-2", "GENERIC_FORM", "f2"),
            (5, "http://localhost:4567/wizard/flow/step-3", "GENERIC_FORM", "f3"),
            (6, "http://localhost:4567/wizard/flow/step-3", "GENERIC_FORM", "f3"),
        ]
        profile, reason = _classify_adaptive_exploration_profile(
            recent_trace,
            [0, 0, 0, 0, 0, 0],
            1,
        )

        self.assertEqual(profile, "depth-heavy")
        self.assertIn("forms=", reason)

    def test_adaptive_profile_ignores_pseudo_form_lists_for_depth_mode(self):
        """Search/filter pseudo-forms should not force depth-heavy classification."""
        from main import _classify_adaptive_exploration_profile

        recent_trace = [
            (1, "http://localhost:4567/user/vector/followers", "GENERIC_FORM", "f1", False),
            (2, "http://localhost:4567/user/vector/topics", "GENERIC_FORM", "f1", False),
            (3, "http://localhost:4567/user/vector/posts", "GENERIC_FORM", "f1", False),
            (4, "http://localhost:4567/user/vector/groups", "GENERIC_FORM", "f1", False),
            (5, "http://localhost:4567/user/vector/best", "GENERIC_FORM", "f1", False),
            (6, "http://localhost:4567/user/vector/following", "GENERIC_FORM", "f1", False),
        ]
        profile, _ = _classify_adaptive_exploration_profile(
            recent_trace,
            [1, 1, 1, 1, 1, 1],
            3,
        )

        self.assertNotEqual(profile, "depth-heavy")

    def test_actionability_penalizes_pseudo_form_list_page(self):
        """Search/filter-only form pages should score lower than actionable forms."""
        from main import _estimate_perception_actionability_score

        ctx = _MinimalCtx()
        pseudo_form = SimpleNamespace(
            url="http://localhost:3000/user/list?section=followers",
            form_fields=[
                SimpleNamespace(field_type="text", semantic_role="UNKNOWN", name="search", placeholder="Search users", label="Search"),
            ],
            page_type="GENERIC_FORM",
            buttons=[],
            links=[_FakeLink(f"/user/{i}", f"User {i}") for i in range(6)],
        )
        actionable_form = SimpleNamespace(
            url="http://localhost:3000/admin/settings",
            form_fields=[
                SimpleNamespace(field_type="text", semantic_role="DISPLAY_NAME", name="display_name", placeholder="Display name", label="Display Name"),
            ],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(selector="#save")],
            links=[],
        )

        self.assertLess(
            _estimate_perception_actionability_score(ctx, pseudo_form),
            _estimate_perception_actionability_score(ctx, actionable_form),
        )

    def test_low_yield_form_family_cools_even_when_form_is_real(self):
        """Repeated low-yield form families should cool before pure low-actionability pages."""
        from main import _record_actionability_route_pressure

        ctx = _MinimalCtx()
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0
        url = "http://localhost:3000/admin/settings/post"
        ctx._page_stall_count[url] = 3
        p = SimpleNamespace(
            url=url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(selector="#save")],
            links=[],
        )
        sig = "http://localhost:3000/admin/settings/post|GENERIC_FORM|TITLE"
        ctx._p46_state_sig_count[sig] = 4

        with patch("main._p46_state_signature", return_value=sig):
            _record_actionability_route_pressure(ctx, p)
            self.assertNotIn("/admin/settings/post", ctx._actionability_family_cooldowns)
            _record_actionability_route_pressure(ctx, p)

        self.assertIn("/admin/settings", ctx._actionability_family_cooldowns)
        self.assertEqual(
            ctx._actionability_family_cooldowns["/admin/settings"]["reason"],
            "low_yield_family_no_branch_gain",
        )

    def test_hotspot_low_yield_route_shapes_cool_immediately(self):
        from main import _record_actionability_route_pressure, _similarity_route_family_key

        cases = [
            ("http://localhost:3000/users/edit/1", "GENERIC_FORM"),
            ("http://localhost:3000/reports/feed", "CONTENT_PAGE"),
            ("http://localhost:3000/logs/history", "CONTENT_PAGE"),
            ("http://localhost:3000/search?tab=details", "CONTENT_PAGE"),
            ("http://localhost:3000", "CONTENT_PAGE"),
        ]

        for url, page_type in cases:
            with self.subTest(url=url):
                ctx = _MinimalCtx()
                ctx._last_line_delta = 0.0
                ctx._last_branch_delta = 0.0
                ctx._page_stall_count[url] = 3
                p = SimpleNamespace(
                    url=url,
                    form_fields=[SimpleNamespace(field_type="text", semantic_role="NAME", name="name", placeholder="", label="")] if page_type == "GENERIC_FORM" else [],
                    page_type=page_type,
                    buttons=[SimpleNamespace(selector="#save")],
                    links=[],
                )
                sig = f"{url}|{page_type}|NAME"
                ctx._p46_state_sig_count[sig] = 4

                with patch("main._p46_state_signature", return_value=sig):
                    _record_actionability_route_pressure(ctx, p)

                family = _similarity_route_family_key(url)
                self.assertIn(family, ctx._actionability_family_cooldowns)

    def test_generic_route_trait_penalty_prefers_create_over_stale_edit_detail(self):
        from main import _route_family_low_yield_trait_penalty, _similarity_route_family_key

        ctx = _MinimalCtx()
        ctx._current_step = 18
        edit_url = "http://localhost:3000/users/edit/1"
        create_url = "http://localhost:3000/users/create"
        edit_family = _similarity_route_family_key(edit_url)
        ctx._family_local_stats[edit_family] = {
            "recent_visits": 5.0,
            "recent_line_gain": 0.0,
            "recent_branch_gain": 0.0,
            "recent_yield_hits": 0.0,
            "recent_low_yield_hits": 3.5,
            "recent_pseudo_hits": 0.0,
            "recent_actionable_form_hits": 0.5,
            "recent_submit_intent_hits": 0.5,
            "recent_similar_hits": 3.0,
            "recent_post_submit_successes": 0.0,
            "recent_business_target_hits": 0.0,
            "recent_no_business_target_hits": 2.0,
            "recent_last_step": 18,
            "value_score": -3.0,
        }
        ctx._workflow_page_stats[edit_url] = {
            "recent_visits": 4.0,
            "recent_actionable_form_hits": 0.0,
            "recent_submit_intent_hits": 0.0,
            "recent_post_submit_successes": 0.0,
            "recent_business_target_hits": 0.0,
            "recent_no_business_target_hits": 2.0,
            "recent_low_yield_hits": 2.0,
            "recent_branch_gain": 0.0,
            "recent_line_gain": 0.0,
        }

        edit_penalty = _route_family_low_yield_trait_penalty(ctx, edit_url)
        create_penalty = _route_family_low_yield_trait_penalty(ctx, create_url)

        self.assertGreater(edit_penalty, 1.0)
        self.assertLess(create_penalty, edit_penalty)

    def test_workflow_opportunity_skips_low_rank_detail_navigation_generically(self):
        from strategies.exploration import _workflow_opportunity_candidates

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 3
        ctx._workflow_opportunity_min_stall_steps = 1
        ctx._structured_observer_latest = {
            "elements": [
                {
                    "tag": "a",
                    "href": "/users/edit/1",
                    "text": "Edit User",
                    "selector": 'a[href="/users/edit/1"]',
                },
            ],
        }
        p = SimpleNamespace(url="http://localhost:3000/users", page_type="LIST_PAGE")

        with patch("main._frontier_url_rank", return_value=-2.0), \
             patch("main._workflow_refresh_score_floor", return_value=0.75):
            candidates = _workflow_opportunity_candidates(
                ctx,
                p,
                has_fillable_fields=False,
                form_dedup_key="users-list",
            )

        self.assertEqual(candidates, [])

    def test_workflow_opportunity_adds_shell_guard_keys_for_root_create_button(self):
        from strategies.exploration import _workflow_opportunity_candidates

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 3
        ctx._workflow_opportunity_min_stall_steps = 1
        ctx._structured_observer_latest = {
            "elements": [
                {
                    "tag": "button",
                    "text": "Add Project",
                    "selector": "button.add-project",
                    "type": "button",
                },
            ],
        }
        p = SimpleNamespace(url="http://localhost:3000/", page_type="DASHBOARD")

        candidates = _workflow_opportunity_candidates(
            ctx,
            p,
            has_fillable_fields=False,
            form_dedup_key="root-dashboard",
        )

        self.assertTrue(candidates)
        self.assertTrue(
            any(key.startswith("shell_family|open_create|/") for key in candidates[0]["cooldown_keys"])
        )

    def test_workflow_opportunity_skips_shell_candidate_under_blank_render_pressure(self):
        from strategies.exploration import _workflow_opportunity_candidates

        ctx = _MinimalCtx()
        ctx._coverage_stall_count = 3
        ctx._workflow_opportunity_min_stall_steps = 1
        ctx._blank_render_family_signals["/"] = {
            "count": 2,
            "urls": {"http://localhost:3000/", "http://localhost:3000/public/dashboard"},
            "runtime_issue_max": 1,
            "last_reason": "test_blank_shell",
            "last_url": "http://localhost:3000/public/dashboard",
        }
        ctx._structured_observer_latest = {
            "elements": [
                {
                    "tag": "button",
                    "text": "Add Project",
                    "selector": "button.add-project",
                    "type": "button",
                },
            ],
        }
        p = SimpleNamespace(url="http://localhost:3000/", page_type="DASHBOARD")

        candidates = _workflow_opportunity_candidates(
            ctx,
            p,
            has_fillable_fields=False,
            form_dedup_key="root-dashboard",
        )

        self.assertEqual(candidates, [])

    def test_workflow_outcome_promotes_new_materialized_business_link(self):
        from main import _workflow_opportunity_evaluate_outcome

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 12
        ctx._current_role = "primary"
        ctx.results_dir = None
        ctx.enable_workflow_success_reflection = True
        ctx.enable_workflow_todo_ledger = True
        ctx._workflow_opportunity_outcome_window_steps = 1
        ctx._bdd_workflow_strict_outcome = True
        ctx._workflow_opportunity_outcomes = []
        ctx._bdd_workflow_outcomes = []
        ctx._workflow_reflections = []
        ctx._workflow_reflection_last = {}
        ctx._workflow_todos = []
        ctx._workflow_todo_last = {}
        before = {
            "url": "http://localhost:3200/",
            "elements": [
                {"tag": "button", "text": "Add Project", "selector": "button.add-project"},
            ],
        }
        after = {
            "url": "http://localhost:3200/",
            "elements": [
                {"tag": "button", "text": "Add Project", "selector": "button.add-project"},
                {
                    "tag": "a",
                    "text": "test",
                    "href": "http://localhost:3200/projects/1804331870851171434",
                    "selector": "a[href='/projects/1804331870851171434']",
                    "observer_id": "el_project",
                },
            ],
        }
        ctx._structured_observer_latest = after
        ctx._workflow_opportunity_pending = {
            "accepted_step": 10,
            "kind": "bdd_commit",
            "target": "button.add-project",
            "source_url": "http://localhost:3200/",
            "baseline": {
                "step": 10,
                "line_pct": 10.0,
                "branch_pct": 5.0,
                "raw_states": 0,
                "unique_urls": 0,
                "frontier_count": 0,
                "structured_observer": before,
            },
            "cooldown_keys": ["bdd_commit|/"],
            "bdd_plan": {"feature": "Project lifecycle", "scenario": "Create project"},
        }

        _workflow_opportunity_evaluate_outcome(
            ctx,
            current_line_pct=10.0,
            current_branch_pct=5.0,
            current_url="http://localhost:3200/",
        )

        target = "http://localhost:3200/projects/1804331870851171434"
        self.assertTrue(ctx._workflow_opportunity_outcomes[-1]["useful"])
        self.assertEqual(ctx._workflow_opportunity_outcomes[-1]["materialized_target_count"], 1)
        self.assertEqual(list(ctx._bfs_tier1), [target])
        self.assertEqual(ctx._workflow_todos[-1]["target_url"], target)
        self.assertEqual(ctx._workflow_todos[-1]["verification"], "observer_materialized_target")

    def test_workflow_todo_skips_low_value_api_docs_followup(self):
        from main import _workflow_todo_update_from_reflection

        ctx = _MinimalCtx()
        ctx.aut_name = "parabank"
        ctx.aut_url = "http://localhost:3202/parabank"
        ctx._current_step = 12
        ctx.enable_workflow_todo_ledger = True
        ctx._workflow_todos = []
        reflection = {
            "step": 12,
            "source_kind": "bdd_commit",
            "source_target": "input[type='submit']",
            "source_url": "http://localhost:3202/parabank/requestloan.htm",
            "all_targets": [
                {
                    "url": "http://localhost:3202/parabank/api-docs/index.html#/Accounts/createAccount_1",
                    "reason": "graph_frontier_after_success",
                    "weight": 3.0,
                },
                {
                    "url": "http://localhost:3202/parabank/openaccount.htm",
                    "reason": "workflow_prerequisite",
                    "weight": 5.0,
                },
            ],
        }

        _workflow_todo_update_from_reflection(ctx, reflection)

        self.assertEqual(len(ctx._workflow_todos), 1)
        self.assertEqual(ctx._workflow_todos[0]["target_url"], "http://localhost:3202/parabank/openaccount.htm")

    def test_observer_materialization_ignores_generic_profile_link(self):
        from main import _observer_materialized_targets_after_action

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        before = {"url": "http://localhost:3200/", "elements": []}
        after = {
            "url": "http://localhost:3200/",
            "elements": [
                {
                    "tag": "a",
                    "text": "Profile",
                    "href": "http://localhost:3200/settings/profile",
                    "selector": "a[href='/settings/profile']",
                },
            ],
        }

        targets = _observer_materialized_targets_after_action(
            ctx,
            before_snapshot=before,
            after_snapshot=after,
            current_url="http://localhost:3200/",
        )

        self.assertEqual(targets, [])

    def test_observer_materialization_ignores_generic_settings_account_link(self):
        from main import _observer_materialized_targets_after_action

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        before = {"url": "http://localhost:3200/projects/123/settings", "elements": []}
        after = {
            "url": "http://localhost:3200/projects/123/settings",
            "elements": [
                {
                    "tag": "a",
                    "text": "账号",
                    "href": "http://localhost:3200/settings/account",
                    "selector": "a[href='/settings/account']",
                },
            ],
        }

        targets = _observer_materialized_targets_after_action(
            ctx,
            before_snapshot=before,
            after_snapshot=after,
            current_url="http://localhost:3200/projects/123/settings",
        )

        self.assertEqual(targets, [])

    def test_workflow_outcome_promotes_new_materialized_widget(self):
        from main import _workflow_opportunity_evaluate_outcome, _workflow_widget_todo_candidates

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 14
        ctx._current_role = "primary"
        ctx.results_dir = None
        ctx.enable_workflow_success_reflection = True
        ctx.enable_workflow_todo_ledger = True
        ctx._workflow_opportunity_outcome_window_steps = 1
        ctx._bdd_workflow_strict_outcome = True
        ctx._workflow_opportunity_outcomes = []
        ctx._bdd_workflow_outcomes = []
        ctx._workflow_reflections = []
        ctx._workflow_reflection_last = {}
        ctx._workflow_todos = []
        ctx._workflow_todo_last = {}
        ctx._workflow_widget_todos = []
        ctx._workflow_widget_todo_last = {}
        before = {
            "url": "http://localhost:3200/boards/1804331870851171434",
            "elements": [
                {"tag": "button", "text": "Board Menu", "selector": "button.board-menu"},
            ],
        }
        after = {
            "url": "http://localhost:3200/boards/1804331870851171434",
            "elements": [
                {"tag": "button", "text": "Board Menu", "selector": "button.board-menu"},
                {
                    "tag": "button",
                    "text": "添加卡片",
                    "selector": "button.add-card",
                    "observer_id": "el_add_card",
                },
            ],
        }
        ctx._structured_observer_latest = after
        ctx._workflow_opportunity_pending = {
            "accepted_step": 13,
            "kind": "open_create",
            "target": "button.board-menu",
            "source_url": "http://localhost:3200/boards/1804331870851171434",
            "baseline": {
                "step": 13,
                "line_pct": 10.0,
                "branch_pct": 5.0,
                "raw_states": 0,
                "unique_urls": 0,
                "frontier_count": 0,
                "structured_observer": before,
            },
            "cooldown_keys": ["open_create|/boards/:id"],
        }

        _workflow_opportunity_evaluate_outcome(
            ctx,
            current_line_pct=10.0,
            current_branch_pct=5.0,
            current_url="http://localhost:3200/boards/1804331870851171434",
        )

        self.assertTrue(ctx._workflow_opportunity_outcomes[-1]["useful"])
        self.assertEqual(ctx._workflow_opportunity_outcomes[-1]["materialized_widget_count"], 1)
        self.assertEqual(ctx._workflow_widget_todos[-1]["selector"], "button.add-card")
        candidates = _workflow_widget_todo_candidates(ctx, "http://localhost:3200/boards/1804331870851171434")
        self.assertEqual(candidates[0]["selector"], "button.add-card")
        self.assertEqual(candidates[0]["kind"], "observer_widget_continue")

    def test_workflow_element_feedback_detects_modal_chain_elements(self):
        from main import _workflow_element_feedback_after_action

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        source_url = "http://localhost:3200/projects/1804331870851171434"
        before = {
            "url": source_url,
            "elements": [
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Add Board",
                    "selector": "button.add-board",
                }
            ],
        }
        after = {
            "url": source_url,
            "elements": [
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Add Board",
                    "selector": "button.add-board",
                },
                {
                    "tag": "input",
                    "type": "text",
                    "name": "boardName",
                    "placeholder": "Board name",
                    "selector": "input[name='boardName']",
                },
                {
                    "tag": "button",
                    "type": "submit",
                    "text": "Add Board",
                    "selector": "button.submit-board",
                },
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Add Card",
                    "selector": "button.add-card",
                },
            ],
        }

        feedback = _workflow_element_feedback_after_action(
            ctx,
            before_snapshot=before,
            after_snapshot=after,
            current_url=source_url,
            source_target="button.add-board",
        )

        self.assertGreaterEqual(feedback["new_interactive_element_count"], 2)
        self.assertEqual(feedback["new_form_field_count"], 1)
        self.assertEqual(feedback["new_submit_control_count"], 1)
        self.assertEqual(feedback["new_business_widget_count"], 2)
        self.assertGreater(feedback["chain_continuity_score"], 0)

    def test_active_workflow_chain_starts_from_high_element_feedback(self):
        from main import _update_active_workflow_chain_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 12
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:3200/projects/1804331870851171434",
            "target": "button.add-board",
            "materialized_widget_count": 3,
            "element_feedback": {
                "chain_continuity_score": 9.5,
                "new_business_widget_count": 3,
                "new_form_field_count": 2,
                "new_submit_control_count": 1,
            },
        }

        _update_active_workflow_chain_from_outcome(
            ctx,
            outcome,
            current_url="http://localhost:3200/projects/1804331870851171434",
        )

        self.assertTrue(ctx._active_workflow_chain)
        self.assertEqual(ctx._active_workflow_chain["source_family"], "/projects/:id")
        self.assertGreater(ctx._active_workflow_chain["until_step"], ctx._current_step)

    def test_active_workflow_chain_skips_early_breadth_window(self):
        from main import _update_active_workflow_chain_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 3
        ctx._run_start_time = time.time()
        ctx._coverage_stall_count = 0
        outcome = {
            "kind": "open_create",
            "source_url": "http://localhost:3200/projects/1804331870851171434",
            "target": "button.add-project",
            "materialized_widget_count": 1,
            "element_feedback": {
                "chain_continuity_score": 4.45,
                "new_business_widget_count": 1,
                "new_form_field_count": 1,
                "new_submit_control_count": 1,
            },
        }

        _update_active_workflow_chain_from_outcome(
            ctx,
            outcome,
            current_url="http://localhost:3200/projects/1804331870851171434",
        )

        self.assertEqual(ctx._active_workflow_chain, {})

    def test_active_workflow_chain_ignores_global_settings_source(self):
        from main import _update_active_workflow_chain_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 12
        outcome = {
            "kind": "observer_widget_continue",
            "source_url": "http://localhost:3200/settings/preferences",
            "target": "button.detect",
            "materialized_widget_count": 2,
            "element_feedback": {"chain_continuity_score": 8.0},
        }

        _update_active_workflow_chain_from_outcome(
            ctx,
            outcome,
            current_url="http://localhost:3200/settings/preferences",
        )

        self.assertEqual(ctx._active_workflow_chain, {})

    def test_workflow_widget_candidates_prioritize_active_chain_and_skip_settings(self):
        from main import _workflow_widget_todo_candidates

        ctx = _MinimalCtx()
        ctx._current_step = 20
        source_url = "http://localhost:3200/projects/1804331870851171434"
        ctx._active_workflow_chain = {
            "id": "chain-20-1",
            "status": "active",
            "source_url": source_url,
            "source_family": "/projects/:id",
            "until_step": 25,
        }
        ctx._structured_observer_latest = {
            "url": source_url,
            "elements": [
                {"tag": "button", "type": "button", "text": "Add Board", "selector": "button.add-board"},
                {"tag": "button", "type": "button", "text": "Add Project", "selector": "button.add-project"},
            ],
        }
        ctx._workflow_widget_todos = [
            {
                "id": "wfw-1",
                "status": "queued",
                "created_step": 20,
                "source_url": source_url,
                "selector": "button.add-project",
                "text": "Add Project",
                "reason": "new_actionable_widget_after_workflow",
                "weight": 4.2,
                "attempts": 0,
            },
            {
                "id": "wfw-2",
                "status": "queued",
                "created_step": 20,
                "source_url": source_url,
                "selector": "button.add-board",
                "text": "Add Board",
                "reason": "new_actionable_widget_after_workflow",
                "weight": 3.0,
                "chain_id": "chain-20-1",
                "attempts": 0,
            },
            {
                "id": "wfw-3",
                "status": "queued",
                "created_step": 20,
                "source_url": "http://localhost:3200/settings/preferences",
                "selector": "button.detect",
                "text": "Detect automatically",
                "reason": "new_actionable_widget_after_workflow",
                "weight": 9.0,
                "attempts": 0,
            },
        ]

        candidates = _workflow_widget_todo_candidates(ctx, source_url, immediate=True)

        self.assertEqual(candidates[0]["selector"], "button.add-board")
        self.assertTrue(candidates[0]["chain_priority"])
        self.assertEqual(ctx._workflow_widget_todos[2]["status"], "expired")

    @mock.patch.dict(os.environ, {"ENABLE_AUT_SPECIFIC_RECIPES": "1"})
    def test_agilefant_chain_focus_guard_reenters_profitable_chain_from_admin_hub(self):
        # Application-named guards are off by default; this pins the opt-in path.
        from main import _maybe_enforce_agilefant_workflow_chain_focus

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 80
        ctx._active_workflow_chain = {
            "id": "chain-80-1",
            "status": "active",
            "source_url": "http://localhost:3205/agilefant/projectPortfolio.action",
            "source_family": "/agilefant/projectportfolio.action",
            "until_step": 84,
            "last_step": 79,
        }
        target = "http://localhost:3205/agilefant/editBacklog.action?backlogId=5"
        ctx._workflow_todos = [
            {
                "id": "wf-1",
                "status": "queued",
                "created_step": 78,
                "updated_step": 78,
                "target_url": target,
                "target_route": "/agilefant/editBacklog.action",
                "reason": "observer_materialized_target_after_action",
                "weight": 4.2,
                "attempts": 0,
                "chain_id": "chain-80-1",
            }
        ]
        p = SimpleNamespace(url="http://localhost:3205/agilefant/listUsers.action")

        result = _maybe_enforce_agilefant_workflow_chain_focus(ctx, p, {"url": p.url})

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], target)
        self.assertEqual(ctx._active_workflow_chain["phase"], "focused_chain_reentry")
        self.assertEqual(ctx._agilefant_chain_focus_last["chosen"], target)

    def test_workflow_crud_confirmed_requeues_created_object(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 20
        ctx._active_workflow_chain = {
            "id": "chain-20-1",
            "status": "active",
            "source_url": "http://localhost:3200/projects/123",
            "source_family": "/projects/123",
            "until_step": 24,
        }
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:3200/projects/123",
            "target": "button.add-board",
            "text": "Add Board",
            "label_key": "add_board",
            "materialized_target_count": 1,
            "materialized_targets": [
                {
                    "url": "http://localhost:3200/boards/1804584550781682695",
                    "reason": "observer_materialized_target_after_action",
                    "weight": 6.3,
                }
            ],
            "materialized_widget_count": 2,
        }

        _workflow_crud_update_from_outcome(
            ctx,
            outcome,
            current_url="http://localhost:3200/projects/123",
        )

        self.assertEqual(ctx._workflow_crud_pending_ledger[-1]["status"], "create_confirmed")
        self.assertIn("http://localhost:3200/boards/1804584550781682695", list(ctx._bfs_tier1))
        self.assertEqual(ctx._active_workflow_chain["phase"], "crud_object_created")

    def test_dom_object_delta_detects_same_route_card_count_change(self):
        from main import _observer_dom_object_deltas_after_action

        ctx = _MinimalCtx()
        url = "http://localhost:3200/boards/1804584550781682695"
        before = {
            "url": url,
            "elements": [
                {
                    "selector": "div.list-header",
                    "tag": "div",
                    "role": "button",
                    "text": "Getting Started 0 of 4 cards",
                    "bbox": {"width": 272, "height": 48},
                },
                {
                    "selector": "button.add-card",
                    "tag": "button",
                    "type": "button",
                    "text": "Add Card",
                    "bbox": {"width": 272, "height": 36},
                },
            ],
        }
        after = {
            "url": url,
            "elements": [
                {
                    "selector": "div.list-header",
                    "tag": "div",
                    "role": "button",
                    "text": "Getting Started 1 of 4 cards",
                    "bbox": {"width": 272, "height": 48},
                },
                {
                    "selector": "button.add-card",
                    "tag": "button",
                    "type": "button",
                    "text": "Add Card",
                    "bbox": {"width": 272, "height": 36},
                },
            ],
        }

        deltas = _observer_dom_object_deltas_after_action(
            ctx,
            before_snapshot=before,
            after_snapshot=after,
            current_url=url,
        )

        self.assertEqual(len(deltas), 1)
        self.assertIn("1 of 4 cards", deltas[0]["text"])

    def test_workflow_crud_confirmed_by_dom_object_delta_without_new_route(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 20
        ctx._workflow_crud_pending_ledger = [
            {
                "id": "crud-18-1",
                "status": "pending",
                "created_step": 18,
                "source_family": "/boards/:id",
                "label_key": "add_card",
                "source_target": "button.add-card",
            }
        ]
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:3200/boards/1804584550781682695",
            "target": "button.add-card",
            "text": "Add Card",
            "label_key": "add_card",
            "materialized_target_count": 0,
            "materialized_targets": [],
            "materialized_widget_count": 0,
            "dom_object_delta_count": 1,
            "dom_object_deltas": [
                {
                    "kind": "observer_dom_object_delta",
                    "source_url": "http://localhost:3200/boards/1804584550781682695",
                    "selector": "div.list-header",
                    "text": "Getting Started 1 of 4 cards",
                }
            ],
        }

        _workflow_crud_update_from_outcome(
            ctx,
            outcome,
            current_url="http://localhost:3200/boards/1804584550781682695",
        )

        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["status"], "create_confirmed")
        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["dom_object_delta_count"], 1)

    def test_dom_object_delta_href_becomes_created_object_context_url(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 20
        board_url = "http://localhost:3200/boards/1804584550781682695"
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:3200/projects/123/settings",
            "target": "button.add-board",
            "text": "Add Board",
            "label_key": "add_board",
            "materialized_target_count": 0,
            "materialized_targets": [],
            "materialized_widget_count": 0,
            "dom_object_delta_count": 1,
            "dom_object_deltas": [
                {
                    "kind": "observer_dom_object_delta",
                    "source_url": "http://localhost:3200/projects/123",
                    "href": board_url,
                    "selector": "a.board-link",
                    "text": "Learn 4ga Boards",
                    "signature": "a.board-link|a||http://localhost:3200/boards/1804584550781682695|learn 4ga boards",
                }
            ],
        }

        _workflow_crud_update_from_outcome(ctx, outcome, current_url="http://localhost:3200/projects/123/settings")

        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["status"], "create_confirmed")
        self.assertEqual(len(ctx._created_object_contexts), 1)
        self.assertEqual(ctx._created_object_contexts[0]["object_url"], board_url)
        self.assertEqual(ctx._created_object_contexts[0]["evidence"], "dom")

    def test_created_object_context_generates_local_widget_followup(self):
        from main import (
            _created_object_local_followups_from_contexts,
            _workflow_crud_update_from_outcome,
            _workflow_widget_todo_candidates,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 12
        board_url = "http://localhost:3200/boards/1804584550781682695"
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:3200/projects/123/settings",
            "target": "button.add-board",
            "text": "Add Board",
            "label_key": "add_board",
            "materialized_target_count": 1,
            "materialized_targets": [
                {
                    "url": board_url,
                    "reason": "observer_materialized_target_after_action",
                    "observed_text": "Learn 4ga Boards",
                    "selector": "a.board-link",
                }
            ],
            "materialized_widget_count": 0,
            "dom_object_delta_count": 0,
            "dom_object_deltas": [],
        }

        _workflow_crud_update_from_outcome(ctx, outcome, current_url="http://localhost:3200/projects/123/settings")
        self.assertEqual(ctx._created_object_contexts[0]["object_url"], board_url)

        ctx._current_step = 15
        ctx._structured_observer_latest = {
            "url": board_url,
            "elements": [
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Add Card",
                    "selector": "button.add-card",
                    "observer_id": "el_add_card",
                },
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Settings",
                    "selector": "button.settings",
                    "observer_id": "el_settings",
                },
            ],
        }

        created = _created_object_local_followups_from_contexts(ctx, board_url)
        candidates = _workflow_widget_todo_candidates(ctx, board_url, immediate=True)

        self.assertEqual(created, 1)
        self.assertEqual(ctx._workflow_widget_todos[0]["reason"], "created_object_local_followup")
        self.assertEqual(ctx._workflow_widget_todos[0]["selector"], "button.add-card")
        self.assertEqual(candidates[0]["selector"], "button.add-card")
        self.assertNotIn("button.settings", [todo["selector"] for todo in ctx._workflow_widget_todos])

    def test_created_object_context_without_widgets_queues_related_fallback_routes(self):
        from main import _created_object_local_followups_from_contexts

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 36
        object_url = "http://localhost:3205/editUser.action?userId=5"
        ctx._created_object_contexts = [
            {
                "id": "cobj-35-1",
                "status": "active",
                "created_step": 35,
                "updated_step": 35,
                "until_step": 45,
                "object_url": object_url,
                "source_url": "http://localhost:3205/userList.action",
                "source_target": "input.save-user",
                "label_key": "save_user",
                "object_kind": "user",
                "selector": "input.save-user",
                "selector_scope": "object",
                "local_followups_created": 0,
            }
        ]
        ctx._structured_observer_latest = {
            "url": object_url,
            "elements": [],
        }
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_user", url=object_url))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_team", url="http://localhost:3205/teamList.action"))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_access", url="http://localhost:3205/accessRights.action"))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_export", url="http://localhost:3205/databaseExport.action"))

        created = _created_object_local_followups_from_contexts(ctx, object_url)

        queued = list(ctx._bfs_tier1)
        self.assertGreaterEqual(created, 1)
        self.assertIn("http://localhost:3205/teamList.action", queued)
        self.assertIn("http://localhost:3205/accessRights.action", queued)
        self.assertNotIn("http://localhost:3205/databaseExport.action", queued)
        self.assertEqual(ctx._workflow_widget_todos, [])
        self.assertGreaterEqual(ctx._created_object_contexts[0]["fallback_frontier_created"], 1)
        self.assertEqual(ctx._created_object_context_fallback_last["event"], "created_object_fallback_frontier")

    def test_created_object_fallback_rejects_invalid_dynamic_route(self):
        from main import (
            _created_object_context_related_route_score,
            _frontier_url_rank,
            _invalid_dynamic_route_reason,
            _planned_navigation_block_reason,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 36
        bad = "http://localhost:3205/editBacklog.action?backlogId=undefined"
        context = {
            "id": "cobj-55-2",
            "object_kind": "project",
            "object_url": "http://localhost:3205/editProject.action?projectId=7",
        }

        self.assertEqual(_invalid_dynamic_route_reason(bad), "bad_query_value:backlogid")
        self.assertEqual(
            _created_object_context_related_route_score(
                ctx,
                bad,
                context,
                current_url="http://localhost:3205/projectPortfolio.action",
            ),
            float("-inf"),
        )
        self.assertEqual(_frontier_url_rank(ctx, bad), -999.0)
        self.assertTrue(_planned_navigation_block_reason(ctx, bad).startswith("invalid_dynamic_route:"))

    def test_frontier_quality_memory_prefers_productive_family(self):
        from main import _frontier_route_quality_memory_score

        ctx = _MinimalCtx()
        ctx._current_step = 80
        productive = "http://localhost:3205/projectPortfolio.action"
        stale = "http://localhost:3205/listTeams.action"
        ctx._workflow_opportunity_outcomes = [
            {
                "step": 72,
                "source_url": productive,
                "current_url": productive,
                "useful": True,
                "line_gain": 0.4,
                "branch_gain": 0.1,
                "materialized_target_count": 1,
                "object_evidence_count": 1,
                "materialized_widget_count": 1,
            },
            {
                "step": 75,
                "source_url": stale,
                "current_url": stale,
                "useful": False,
            },
        ]

        self.assertGreater(
            _frontier_route_quality_memory_score(ctx, productive),
            _frontier_route_quality_memory_score(ctx, stale),
        )

    def test_created_object_fallback_route_bypasses_actionability_cooldown_once(self):
        from main import (
            _planned_navigation_block_reason,
            _similarity_route_family_key,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 40
        target = "http://localhost:3205/teamList.action"
        family = _similarity_route_family_key(target)
        ctx._actionability_family_cooldowns[family] = {
            "until_step": 80,
            "reason": "low_actionability",
            "url": target,
        }
        ctx._created_object_context_fallback_targets[target] = {
            "url": target,
            "context_id": "cobj-35-1",
            "object_kind": "user",
            "object_url": "http://localhost:3205/editUser.action?userId=5",
            "created_step": 35,
            "until_step": 64,
            "attempts": 0,
            "max_attempts": 1,
            "source": "site_map",
            "score": 4.2,
        }

        first = _planned_navigation_block_reason(ctx, target)
        second = _planned_navigation_block_reason(ctx, target)

        self.assertEqual(first, "")
        self.assertEqual(second, "actionability_cooldown")
        self.assertEqual(ctx._created_object_context_fallback_targets[target]["attempts"], 1)
        self.assertEqual(
            ctx._created_object_context_fallback_bypass_last["event"],
            "created_object_fallback_cooldown_bypass",
        )

    def test_created_object_fallback_route_activates_short_widget_window(self):
        from main import (
            _activate_created_object_fallback_context,
            _workflow_widget_todo_candidates,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 42
        target = "http://localhost:3205/projectPortfolio.action"
        ctx._created_object_context_fallback_targets[target] = {
            "url": target,
            "context_id": "cobj-35-1",
            "object_kind": "user",
            "object_url": "http://localhost:3205/editUser.action?userId=5",
            "created_step": 35,
            "until_step": 64,
            "attempts": 0,
            "max_attempts": 1,
            "source": "site_map",
            "score": 4.2,
        }
        ctx._structured_observer_latest = {
            "url": target,
            "elements": [
                {
                    "tag": "button",
                    "role": "button",
                    "type": "button",
                    "text": "Create new dashboard",
                    "selector": "button.create-dashboard",
                    "observer_id": "el_create_dashboard",
                },
                {
                    "tag": "button",
                    "role": "button",
                    "type": "button",
                    "text": "Help",
                    "selector": "button.help",
                    "observer_id": "el_help",
                },
            ],
        }

        seeded = _activate_created_object_fallback_context(ctx, target)
        seeded_again = _activate_created_object_fallback_context(ctx, target)
        candidates = _workflow_widget_todo_candidates(ctx, target, immediate=True)

        self.assertEqual(seeded, 1)
        self.assertEqual(seeded_again, 0)
        self.assertEqual(ctx._active_workflow_chain["phase"], "fallback_context_activation")
        self.assertEqual(ctx._workflow_widget_todos[0]["reason"], "created_object_fallback_activation")
        self.assertEqual(ctx._workflow_widget_todos[0]["selector"], "button.create-dashboard")
        self.assertEqual(candidates[0]["selector"], "button.create-dashboard")
        self.assertEqual(
            ctx._created_object_context_fallback_activation_last["event"],
            "created_object_fallback_activation",
        )

    def test_created_object_fallback_activation_no_strong_gain_suppresses_chain(self):
        from main import (
            _activate_created_object_fallback_context,
            _created_object_fallback_record_activation_outcome,
            _created_object_fallback_suppression_reason,
            _planned_navigation_block_reason,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 42
        target = "http://localhost:3205/projectPortfolio.action"
        ctx._created_object_contexts = [{
            "id": "cobj-35-1",
            "status": "active",
            "object_kind": "user",
            "object_url": "http://localhost:3205/editUser.action?userId=5",
        }]
        ctx._created_object_context_fallback_targets[target] = {
            "url": target,
            "context_id": "cobj-35-1",
            "object_kind": "user",
            "object_url": "http://localhost:3205/editUser.action?userId=5",
            "created_step": 35,
            "until_step": 64,
            "attempts": 0,
            "max_attempts": 1,
            "source": "site_map",
            "score": 4.2,
        }
        ctx._structured_observer_latest = {
            "url": target,
            "elements": [{
                "tag": "button",
                "role": "button",
                "type": "button",
                "text": "Create new dashboard",
                "selector": "button.create-dashboard",
                "observer_id": "el_create_dashboard",
            }],
        }

        _activate_created_object_fallback_context(ctx, target)
        todo_id = ctx._workflow_widget_todos[0]["id"]
        ctx._workflow_opportunity_pending = {
            "widget_todo_id": todo_id,
            "source_url": target,
        }
        _created_object_fallback_record_activation_outcome(
            ctx,
            {
                "source_url": target,
                "current_url": target,
                "useful": True,
                "line_gain": 0.0,
                "branch_gain": 0.0,
                "object_evidence_count": 0,
                "materialized_target_count": 0,
                "materialized_widget_count": 1,
                "dom_object_delta_count": 0,
                "success_strength": "workflow_widget_success",
            },
        )

        self.assertEqual(len(ctx._created_object_context_fallback_activation_outcomes), 1)
        self.assertFalse(ctx._created_object_context_fallback_activation_outcomes[0]["strong_gain"])
        self.assertEqual(_created_object_fallback_suppression_reason(ctx, target), "fallback_activation_weak_gain")
        self.assertTrue(
            _planned_navigation_block_reason(ctx, target).startswith("created_object_fallback_suppressed:")
        )

    def test_created_object_local_followup_bypasses_recent_widget_cap(self):
        from main import _try_workflow_widget_continuation

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx.enable_workflow_opportunity_actions = True
        ctx.enable_structured_observer = True
        ctx._current_step = 15
        board_url = "http://localhost:3200/boards/1804584550781682695"
        ctx._recent_actions = [
            "WorkflowWidget:observer_widget_continue button.add-project",
            "WorkflowWidget:observer_widget_continue button.add-board",
        ]
        ctx._created_object_contexts = [
            {
                "id": "cobj-12-1",
                "status": "active",
                "created_step": 12,
                "updated_step": 12,
                "until_step": 20,
                "object_url": board_url,
                "source_url": "http://localhost:3200/projects/123/settings",
                "label_key": "add_board_add",
                "chain_id": "chain-12-2",
                "local_followups_created": 0,
            }
        ]
        ctx._structured_observer_latest = {
            "url": board_url,
            "elements": [
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Add Card",
                    "selector": "button.add-card",
                    "observer_id": "el_add_card",
                }
            ],
        }
        p = SimpleNamespace(
            url=board_url,
            has_login_form=False,
            form_fields=[
                SimpleNamespace(
                    field_type="text",
                    semantic_role="TITLE",
                    name="filter",
                    placeholder="Filter",
                    label="Filter",
                    selector="input.filter",
                )
            ],
            buttons=[SimpleNamespace(text="Search", selector="button.search", label="Search")],
            raw_text="",
            title="",
        )

        result = _try_workflow_widget_continuation(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.execute_count, 1)
        self.assertEqual(ctx.runtime.browser.last_action.params["selector"], "button.add-card")
        self.assertEqual(ctx._workflow_widget_todos[0]["reason"], "created_object_local_followup")

    def test_created_object_local_followup_prefers_child_object_over_anonymous_button(self):
        from main import (
            _created_object_local_followups_from_contexts,
            _workflow_widget_todo_candidates,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 15
        board_url = "http://localhost:3200/boards/1804584550781682695"
        ctx._created_object_contexts = [
            {
                "id": "cobj-12-1",
                "status": "active",
                "created_step": 12,
                "updated_step": 12,
                "until_step": 20,
                "object_url": board_url,
                "source_url": "http://localhost:3200/projects/123/settings",
                "label_key": "add_board",
                "object_kind": "board",
                "chain_id": "chain-12-2",
                "local_followups_created": 0,
            }
        ]
        ctx._structured_observer_latest = {
            "url": board_url,
            "elements": [
                {
                    "tag": "button",
                    "type": "button",
                    "text": "",
                    "selector": "div > div:nth-of-type(1) > div:nth-of-type(2) > div > button",
                    "observer_id": "el_icon",
                },
                {
                    "tag": "div",
                    "role": "button",
                    "text": "Collapsed list 1 card",
                    "selector": "div > div > div:nth-of-type(5) > div > div",
                    "observer_id": "el_list",
                },
            ],
        }

        created = _created_object_local_followups_from_contexts(ctx, board_url)
        candidates = _workflow_widget_todo_candidates(ctx, board_url, immediate=True)

        self.assertEqual(created, 2)
        self.assertEqual(candidates[0]["selector"], "div > div > div:nth-of-type(5) > div > div")
        list_todo = next(todo for todo in ctx._workflow_widget_todos if todo["selector"] == "div > div > div:nth-of-type(5) > div > div")
        icon_todo = next(todo for todo in ctx._workflow_widget_todos if todo["selector"] == "div > div:nth-of-type(1) > div:nth-of-type(2) > div > button")
        self.assertGreater(list_todo["child_score"], 0.0)
        self.assertGreater(list_todo["weight"], icon_todo["weight"])

    def test_created_object_local_followup_prefers_existing_child_before_add_child(self):
        from main import (
            _created_object_local_followups_from_contexts,
            _workflow_widget_todo_candidates,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 15
        board_url = "http://localhost:3200/boards/1804584550781682695"
        ctx._created_object_contexts = [
            {
                "id": "cobj-12-1",
                "status": "active",
                "created_step": 12,
                "updated_step": 12,
                "until_step": 20,
                "object_url": board_url,
                "source_url": "http://localhost:3200/projects/123/settings",
                "label_key": "add_board",
                "object_kind": "board",
                "chain_id": "chain-12-2",
                "local_followups_created": 0,
            }
        ]
        ctx._structured_observer_latest = {
            "url": board_url,
            "elements": [
                {
                    "tag": "button",
                    "type": "button",
                    "text": "添加卡片",
                    "title": "Add Card",
                    "selector": "div > div:nth-of-type(1) > div > div:nth-of-type(3) > button",
                    "observer_id": "el_add_card",
                },
                {
                    "tag": "div",
                    "role": "button",
                    "text": "Collapsed list 1 card",
                    "selector": "div > div > div:nth-of-type(5) > div > div",
                    "observer_id": "el_list",
                },
            ],
        }

        created = _created_object_local_followups_from_contexts(ctx, board_url)
        candidates = _workflow_widget_todo_candidates(ctx, board_url, immediate=True)

        self.assertEqual(created, 2)
        self.assertEqual(candidates[0]["selector"], "div > div > div:nth-of-type(5) > div > div")
        list_todo = next(todo for todo in ctx._workflow_widget_todos if todo["selector"] == "div > div > div:nth-of-type(5) > div > div")
        add_todo = next(todo for todo in ctx._workflow_widget_todos if todo["selector"] == "div > div:nth-of-type(1) > div > div:nth-of-type(3) > button")
        self.assertGreater(list_todo["child_score"], add_todo["child_score"])
        self.assertGreater(list_todo["weight"], add_todo["weight"])

    def test_successful_created_object_followup_transfers_child_context(self):
        from main import (
            _created_object_context_active_for_url,
            _workflow_widget_todo_mark_outcome,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 16
        board_url = "http://localhost:3200/boards/1804584550781682695"
        card_url = "http://localhost:3200/cards/1804584550999999999"
        ctx._created_object_contexts = [
            {
                "id": "cobj-12-1",
                "status": "active",
                "created_step": 12,
                "updated_step": 12,
                "until_step": 20,
                "object_url": board_url,
                "source_url": "http://localhost:3200/projects/123/settings",
                "label_key": "add_board",
                "object_kind": "board",
                "chain_id": "chain-12-2",
                "local_followups_created": 1,
            }
        ]
        ctx._workflow_widget_todos = [
            {
                "id": "wfwc-15-1",
                "status": "attempted",
                "created_step": 15,
                "updated_step": 15,
                "source_url": board_url,
                "selector": "div > div > div:nth-of-type(5) > div > div",
                "text": "Collapsed list 1 card",
                "reason": "created_object_local_followup",
                "chain_id": "chain-12-2",
                "created_object_context_id": "cobj-12-1",
                "attempts": 1,
            }
        ]
        ctx._workflow_opportunity_pending = {"widget_todo_id": "wfwc-15-1"}
        outcome = {
            "useful": True,
            "line_gain": 2.7,
            "branch_gain": 3.7,
            "url_gain": 1,
            "current_url": card_url,
            "source_url": board_url,
            "target": "div > div > div:nth-of-type(5) > div > div",
            "text": "Collapsed list 1 card",
            "materialized_target_count": 0,
            "materialized_widget_count": 8,
        }

        _workflow_widget_todo_mark_outcome(ctx, outcome)

        self.assertEqual(ctx._workflow_widget_todos[0]["status"], "completed")
        self.assertEqual(ctx._workflow_widget_todos[0]["transferred_object_context_count"], 1)
        self.assertTrue(_created_object_context_active_for_url(ctx, card_url))
        card_context = ctx._created_object_contexts[-1]
        self.assertEqual(card_context["object_url"], card_url)
        self.assertEqual(card_context["object_kind"], "card")
        self.assertEqual(card_context["parent_context_id"], "cobj-12-1")
        self.assertEqual(card_context["reason"], "transferred_from_local_followup")

    def test_created_object_followup_does_not_transfer_collection_route(self):
        from main import _workflow_widget_todo_mark_outcome

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 21
        card_url = "http://localhost:3200/cards/1805329984215057435"
        collection_url = "http://localhost:3200/cards"
        ctx._created_object_contexts = [
            {
                "id": "cobj-16-2",
                "status": "active",
                "created_step": 16,
                "until_step": 24,
                "source_url": "http://localhost:3200/boards/1805329983694963719",
                "object_url": card_url,
                "object_kind": "card",
                "chain_id": "chain-12-2",
                "depth": 1,
                "local_followups_created": 1,
            }
        ]
        ctx._workflow_widget_todos = [
            {
                "id": "wfwc-20-1",
                "status": "attempted",
                "created_step": 20,
                "updated_step": 20,
                "source_url": card_url,
                "selector": "button",
                "text": "card back button",
                "reason": "created_object_local_followup",
                "chain_id": "chain-12-2",
                "created_object_context_id": "cobj-16-2",
                "attempts": 1,
            }
        ]
        ctx._workflow_opportunity_pending = {"widget_todo_id": "wfwc-20-1"}
        outcome = {
            "useful": True,
            "line_gain": 0.2,
            "branch_gain": 0.3,
            "url_gain": 1,
            "current_url": collection_url,
            "source_url": card_url,
            "target": "button",
            "text": "card back button",
            "materialized_target_count": 0,
            "materialized_widget_count": 3,
        }

        _workflow_widget_todo_mark_outcome(ctx, outcome)

        self.assertEqual(ctx._workflow_widget_todos[0]["status"], "completed")
        self.assertNotIn("transferred_object_context_count", ctx._workflow_widget_todos[0])
        self.assertEqual(len(ctx._created_object_contexts), 1)
        self.assertEqual(ctx._created_object_contexts[0]["object_url"], card_url)

    def test_transferred_card_context_generates_card_local_followups(self):
        from main import (
            _created_object_local_followups_from_contexts,
            _workflow_widget_todo_candidates,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 17
        card_url = "http://localhost:3200/cards/1804584550999999999"
        ctx._created_object_contexts = [
            {
                "id": "cobj-16-2",
                "status": "active",
                "created_step": 16,
                "updated_step": 16,
                "until_step": 24,
                "object_url": card_url,
                "source_url": "http://localhost:3200/boards/1804584550781682695",
                "label_key": "Collapsed list 1 card",
                "object_kind": "card",
                "chain_id": "chain-12-2",
                "parent_context_id": "cobj-12-1",
                "local_followups_created": 0,
            }
        ]
        ctx._structured_observer_latest = {
            "url": card_url,
            "elements": [
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Add Comment",
                    "selector": "button.add-comment",
                    "observer_id": "el_comment",
                },
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Settings",
                    "selector": "button.settings",
                    "observer_id": "el_settings",
                },
            ],
        }

        created = _created_object_local_followups_from_contexts(ctx, card_url)
        candidates = _workflow_widget_todo_candidates(ctx, card_url, immediate=True)

        self.assertEqual(created, 1)
        self.assertEqual(candidates[0]["selector"], "button.add-comment")
        self.assertEqual(ctx._workflow_widget_todos[0]["object_kind"], "card")
        self.assertGreater(ctx._workflow_widget_todos[0]["child_score"], 0.0)

    def test_created_object_local_followups_skip_attempted_action_label(self):
        from main import (
            _created_object_action_label_key,
            _created_object_local_followups_from_contexts,
            _workflow_widget_todo_candidates,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 44
        project_url = "http://localhost:3205/projectportfolio.action?projectId=12345"
        edit_button = {
            "tag": "button",
            "type": "button",
            "text": "Edit Project",
            "selector": "div.project-actions > button.edit-project",
            "observer_id": "el_edit",
        }
        ctx._created_object_contexts = [
            {
                "id": "cobj-40-1",
                "status": "active",
                "created_step": 40,
                "updated_step": 40,
                "until_step": 50,
                "object_url": project_url,
                "source_url": "http://localhost:3205/projectportfolio.action",
                "label_key": "project",
                "object_kind": "project",
                "attempted_action_label_keys": [_created_object_action_label_key(edit_button)],
                "local_followups_created": 0,
            }
        ]
        ctx._structured_observer_latest = {
            "url": project_url,
            "elements": [
                edit_button,
                {
                    "tag": "button",
                    "type": "button",
                    "text": "Add Task",
                    "selector": "div.project-actions > button.add-task",
                    "observer_id": "el_task",
                },
            ],
        }

        created = _created_object_local_followups_from_contexts(ctx, project_url)
        candidates = _workflow_widget_todo_candidates(ctx, project_url, immediate=True)

        self.assertEqual(created, 1)
        self.assertEqual(candidates[0]["selector"], "div.project-actions > button.add-task")
        self.assertNotIn("edit-project", candidates[0]["selector"])

    def test_workflow_prerequisite_failure_queues_create_like_route(self):
        from main import _workflow_prerequisite_queue_from_outcome

        ctx = _MinimalCtx()
        ctx.aut_name = "parabank"
        ctx.aut_url = "http://localhost:8080/parabank"
        ctx._current_step = 31
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_req", url="http://localhost:8080/parabank/requestloan.htm"))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_open", url="http://localhost:8080/parabank/openaccount.htm"))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_profile", url="http://localhost:8080/parabank/updateprofile.htm"))
        pending = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:8080/parabank/requestloan.htm",
            "target": "input[type='submit']",
            "text": "Apply Now",
        }
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:8080/parabank/requestloan.htm",
            "current_url": "http://localhost:8080/parabank/requestloan.htm",
            "target": "input[type='submit']",
            "useful": False,
        }

        with patch(
            "aiguide_standalone.main._scan_current_page_messages",
            return_value=[{"text": "You must open an account before requesting a loan."}],
        ):
            queued = _workflow_prerequisite_queue_from_outcome(ctx, pending, outcome)

        self.assertEqual(queued, 1)
        self.assertEqual(list(ctx._bfs_tier1)[0], "http://localhost:8080/parabank/openaccount.htm")
        self.assertEqual(ctx._workflow_todos[-1]["reason"], "workflow_prerequisite")
        self.assertEqual(ctx._workflow_prerequisite_last["resources"], ["account", "loan"])

    def test_workflow_prerequisite_retry_reopens_low_yield_target(self):
        from main import _workflow_prerequisite_queue_from_outcome

        ctx = _MinimalCtx()
        ctx.aut_name = "parabank"
        ctx.aut_url = "http://localhost:8080/parabank"
        ctx._current_step = 31
        target = "http://localhost:8080/parabank/openaccount.htm"
        family = "/parabank/openaccount.htm"
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_req", url="http://localhost:8080/parabank/requestloan.htm"))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_open", url=target))
        ctx._visited_links.add(target)
        ctx._blacklisted_pages[target] = "no_gain_after_submit"
        ctx._blacklisted_page_families[family] = "low_yield_family_no_branch_gain"
        ctx._actionability_family_cooldowns[family] = {"until_step": 90, "reason": "low_yield", "url": target}
        ctx._similarity_route_cooldowns[family] = {"until_step": 90, "reason": "high_similarity_no_gain", "url": target}
        ctx._workflow_page_demotions[target] = {"until_step": 90, "reason": "workflow_demoted"}
        pending = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:8080/parabank/requestloan.htm",
            "target": "input[type='submit']",
            "text": "Apply Now",
        }
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:8080/parabank/requestloan.htm",
            "current_url": "http://localhost:8080/parabank/requestloan.htm",
            "target": "input[type='submit']",
            "useful": False,
        }

        with patch(
            "aiguide_standalone.main._scan_current_page_messages",
            return_value=[{"text": "You must open an account before requesting a loan."}],
        ):
            queued = _workflow_prerequisite_queue_from_outcome(ctx, pending, outcome)

        self.assertEqual(queued, 1)
        self.assertEqual(list(ctx._bfs_tier1)[0], target)
        self.assertNotIn(target, ctx._visited_links)
        self.assertNotIn(target, ctx._blacklisted_pages)
        self.assertNotIn(family, ctx._blacklisted_page_families)
        self.assertNotIn(family, ctx._actionability_family_cooldowns)
        self.assertNotIn(family, ctx._similarity_route_cooldowns)
        self.assertNotIn(target, ctx._workflow_page_demotions)

    def test_workflow_prerequisite_satisfied_retry_promotes_blocked_followup(self):
        from main import (
            _blacklisted_page_family_reason,
            _frontier_url_rank,
            _is_blacklisted_page_family,
            _workflow_prerequisite_queue_from_outcome,
            _workflow_prerequisite_retry_promotion,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "parabank"
        ctx.aut_url = "http://localhost:8080/parabank"
        ctx._current_step = 31
        request_loan = "http://localhost:8080/parabank/requestloan.htm"
        open_account = "http://localhost:8080/parabank/openaccount.htm"
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_req", url=request_loan))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_open", url=open_account))
        pending = {
            "kind": "bdd_commit",
            "source_url": request_loan,
            "target": "input[type='submit']",
            "text": "Apply Now",
        }
        outcome = {
            "kind": "bdd_commit",
            "source_url": request_loan,
            "current_url": request_loan,
            "target": "input[type='submit']",
            "useful": False,
        }

        with patch(
            "aiguide_standalone.main._scan_current_page_messages",
            return_value=[{"text": "You must open an account before requesting a loan."}],
        ):
            queued = _workflow_prerequisite_queue_from_outcome(ctx, pending, outcome)

        self.assertEqual(queued, 1)
        self.assertEqual(ctx._workflow_prerequisite_blocked_followups[0]["required_resources"], ["account"])

        ctx._current_step = 39
        ctx._visited_links.add(request_loan)
        ctx._blacklisted_pages[request_loan] = "no_gain_after_submit"
        ctx._created_object_contexts = [
            {
                "id": "cobj-1",
                "status": "active",
                "object_kind": "account",
                "object_url": "http://localhost:8080/parabank/activity.htm?id=12345",
                "source_url": open_account,
                "text": "Checking account 12345",
            }
        ]

        promoted = _workflow_prerequisite_retry_promotion(
            ctx,
            current_url="http://localhost:8080/parabank/activity.htm?id=12345",
            limit=1,
        )

        self.assertEqual(promoted, 1)
        self.assertEqual(list(ctx._bfs_tier1)[0], request_loan)
        self.assertEqual(ctx._workflow_prerequisite_blocked_followups[0]["status"], "promoted")
        self.assertEqual(ctx._workflow_prerequisite_blocked_followups[0]["matched_resources"], ["account"])
        self.assertNotIn(request_loan, ctx._blacklisted_pages)
        self.assertEqual(ctx._workflow_prerequisite_retry_last["count"], 1)
        self.assertEqual(ctx._workflow_prerequisite_followup_windows[0]["blocked_url"], request_loan)
        self.assertEqual(ctx._workflow_prerequisite_followup_windows[0]["status"], "awaiting_route_visit")
        self.assertGreater(
            int(ctx._workflow_prerequisite_blocked_followups[0]["urgency_until_step"]),
            ctx._current_step,
        )

        score_with_urgency = _frontier_url_rank(ctx, request_loan)
        ctx._blacklisted_pages[request_loan] = "no_gain_after_submit"
        self.assertFalse(_is_blacklisted_page_family(ctx, request_loan))
        self.assertEqual(_blacklisted_page_family_reason(ctx, request_loan), "")

        ctx_no_urgency = _MinimalCtx()
        ctx_no_urgency.aut_name = "parabank"
        ctx_no_urgency.aut_url = "http://localhost:8080/parabank"
        ctx_no_urgency._current_step = 39
        score_without_urgency = _frontier_url_rank(ctx_no_urgency, request_loan)
        self.assertGreater(score_with_urgency, score_without_urgency)

        ctx._current_step = int(ctx._workflow_prerequisite_blocked_followups[0]["urgency_until_step"]) + 1
        self.assertTrue(_is_blacklisted_page_family(ctx, request_loan))

    def test_completed_prerequisite_todo_persists_satisfaction_and_enables_retry(self):
        from main import (
            _record_workflow_prerequisite_satisfaction,
            _workflow_prerequisite_retry_promotion,
        )

        ctx = _MinimalCtx()
        ctx.aut_name = "parabank"
        ctx.aut_url = "http://localhost:8080/parabank"
        ctx._current_step = 50
        request_loan = "http://localhost:8080/parabank/requestloan.htm"
        ctx._workflow_prerequisite_blocked_followups = [
            {
                "key": f"{request_loan}|account",
                "status": "waiting_for_prerequisite",
                "created_step": 20,
                "updated_step": 20,
                "block_count": 1,
                "promotion_attempts": 0,
                "blocked_url": request_loan,
                "blocked_family": "/parabank/requestloan.htm",
                "required_resources": ["account"],
                "prerequisite_targets": ["http://localhost:8080/parabank/openaccount.htm"],
                "trigger_mode": "crud_expiry_inference",
            }
        ]
        ctx._visited_links.add(request_loan)
        ctx._blacklisted_pages[request_loan] = "no_gain_after_submit"

        _record_workflow_prerequisite_satisfaction(
            ctx,
            resources=["account"],
            source_url="http://localhost:8080/parabank/openaccount.htm",
            evidence="completed_prerequisite_todo",
            current_url="http://localhost:8080/parabank/openaccount.htm",
        )

        promoted = _workflow_prerequisite_retry_promotion(
            ctx,
            current_url="http://localhost:8080/parabank/news.htm",
            limit=1,
        )

        self.assertEqual(promoted, 1)
        self.assertEqual(list(ctx._bfs_tier1)[0], request_loan)
        self.assertEqual(ctx._workflow_prerequisite_satisfied_memory[0]["resource"], "account")
        self.assertEqual(ctx._workflow_prerequisite_blocked_followups[0]["status"], "promoted")
        self.assertEqual(ctx._workflow_prerequisite_retry_last["count"], 1)

    def test_prerequisite_followup_window_creates_local_widget_package(self):
        from main import _workflow_todo_verify

        ctx = _MinimalCtx()
        ctx.aut_name = "parabank"
        ctx.aut_url = "http://localhost:8080/parabank"
        ctx._current_step = 68
        request_loan = "http://localhost:8080/parabank/requestloan.htm"
        ctx._workflow_prerequisite_followup_windows = [
            {
                "blocked_url": request_loan,
                "blocked_family": "/parabank/requestloan.htm",
                "required_resources": ["account"],
                "matched_resources": ["account"],
                "created_step": 67,
                "updated_step": 67,
                "until_step": 76,
                "promotion_step": 67,
                "status": "awaiting_route_visit",
                "widget_package_created": 0,
            }
        ]
        ctx._structured_observer_latest = {
            "url": request_loan,
            "elements": [
                {
                    "tag": "input",
                    "type": "text",
                    "text": "Loan Amount",
                    "selector": "table > tbody > tr:nth-of-type(1) > td:nth-of-type(2) > input",
                    "observer_id": "field1",
                },
                {
                    "tag": "input",
                    "type": "button",
                    "text": "Apply Now",
                    "selector": "table > tbody > tr:nth-of-type(4) > td:nth-of-type(2) > input",
                    "observer_id": "submit1",
                },
                {
                    "tag": "a",
                    "text": "Transfer Funds",
                    "href": "/parabank/transfer.htm",
                    "selector": "div.sidebar > a.transfer",
                    "observer_id": "nav1",
                },
                {
                    "tag": "a",
                    "text": "Bill Pay",
                    "href": "/parabank/billpay.htm",
                    "selector": "div.sidebar > a.billpay",
                    "observer_id": "nav2",
                },
            ],
        }

        _workflow_todo_verify(
            ctx,
            current_url=request_loan,
            line_pct=19.0,
            branch_pct=58.0,
            raw_states=10,
            unique_urls=10,
        )

        self.assertTrue(any(todo["reason"] == "prerequisite_followup_window" for todo in ctx._workflow_widget_todos))
        self.assertEqual(ctx._workflow_prerequisite_followup_windows[0]["status"], "package_created")
        self.assertGreater(ctx._workflow_prerequisite_followup_windows[0]["widget_package_created"], 0)
        self.assertEqual(ctx._active_workflow_chain["phase"], "prerequisite_followup_window")
        self.assertEqual(ctx._workflow_widget_todos[0]["source_kind"], "prerequisite_followup_window")
        self.assertEqual(len(ctx._workflow_widget_todos), 1)
        self.assertEqual(
            ctx._workflow_widget_todos[0]["selector"],
            "table > tbody > tr:nth-of-type(4) > td:nth-of-type(2) > input",
        )

    def test_prerequisite_followup_candidates_keep_action_links_on_non_form_pages(self):
        from main import _workflow_prerequisite_followup_widget_candidates

        ctx = _MinimalCtx()
        current_url = "http://localhost:8080/parabank/overview.htm"
        ctx._structured_observer_latest = {
            "url": current_url,
            "elements": [
                {
                    "tag": "a",
                    "text": "Transfer Funds",
                    "href": "/parabank/transfer.htm",
                    "selector": "div.sidebar > a.transfer",
                    "observer_id": "nav1",
                },
                {
                    "tag": "a",
                    "text": "Open New Account",
                    "href": "/parabank/openaccount.htm",
                    "selector": "div.sidebar > a.open-account",
                    "observer_id": "nav2",
                },
            ],
        }

        candidates = _workflow_prerequisite_followup_widget_candidates(ctx, current_url)

        self.assertGreaterEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["selector"], "div.sidebar > a.transfer")

    def test_prerequisite_followup_candidates_prefer_submit_when_form_fields_are_not_exposed(self):
        from main import _workflow_prerequisite_followup_widget_candidates

        ctx = _MinimalCtx()
        current_url = "http://localhost:8080/parabank/requestloan.htm"
        ctx._structured_observer_latest = {
            "url": current_url,
            "elements": [
                {
                    "tag": "input",
                    "type": "button",
                    "text": "Apply Now",
                    "selector": "table > tbody > tr:nth-of-type(4) > td:nth-of-type(2) > input",
                    "observer_id": "submit1",
                },
                {
                    "tag": "a",
                    "text": "Transfer Funds",
                    "href": "/parabank/transfer.htm",
                    "selector": "div:nth-of-type(3) > div:nth-of-type(1) > ul > li:nth-of-type(3) > a",
                    "observer_id": "nav1",
                },
                {
                    "tag": "a",
                    "text": "Bill Pay",
                    "href": "/parabank/billpay.htm",
                    "selector": "div:nth-of-type(3) > div:nth-of-type(1) > ul > li:nth-of-type(4) > a",
                    "observer_id": "nav2",
                },
            ],
        }

        candidates = _workflow_prerequisite_followup_widget_candidates(ctx, current_url)

        self.assertEqual(len(candidates), 1)
        self.assertEqual(
            candidates[0]["selector"],
            "table > tbody > tr:nth-of-type(4) > td:nth-of-type(2) > input",
        )

    def test_prerequisite_followup_window_does_not_reexpand_after_package_created(self):
        from main import _workflow_todo_verify

        ctx = _MinimalCtx()
        ctx.aut_name = "parabank"
        ctx.aut_url = "http://localhost:8080/parabank"
        ctx._current_step = 67
        request_loan = "http://localhost:8080/parabank/requestloan.htm"
        ctx._workflow_prerequisite_followup_windows = [
            {
                "blocked_url": request_loan,
                "blocked_family": "/parabank/requestloan.htm",
                "required_resources": ["account"],
                "matched_resources": ["account"],
                "created_step": 66,
                "updated_step": 66,
                "until_step": 74,
                "promotion_step": 66,
                "status": "awaiting_route_visit",
                "widget_package_created": 0,
            }
        ]
        ctx._structured_observer_latest = {
            "url": request_loan,
            "elements": [
                {
                    "tag": "input",
                    "type": "text",
                    "selector": "#amount",
                    "observer_id": "field1",
                },
                {
                    "tag": "input",
                    "type": "button",
                    "text": "Apply Now",
                    "selector": "table > tbody > tr:nth-of-type(4) > td:nth-of-type(2) > input",
                    "observer_id": "submit1",
                },
            ],
        }

        _workflow_todo_verify(
            ctx,
            current_url=request_loan,
            line_pct=19.0,
            branch_pct=58.0,
            raw_states=10,
            unique_urls=10,
        )

        self.assertEqual(len(ctx._workflow_widget_todos), 1)
        self.assertEqual(ctx._workflow_prerequisite_followup_windows[0]["status"], "package_created")

        ctx._current_step = 68
        ctx._structured_observer_latest = {
            "url": request_loan,
            "elements": [
                {
                    "tag": "a",
                    "text": "Open New Account",
                    "href": "/parabank/openaccount.htm",
                    "selector": "div:nth-of-type(3) > div:nth-of-type(1) > ul > li:nth-of-type(1) > a",
                    "observer_id": "nav1",
                },
                {
                    "tag": "a",
                    "text": "Transfer Funds",
                    "href": "/parabank/transfer.htm",
                    "selector": "div:nth-of-type(3) > div:nth-of-type(1) > ul > li:nth-of-type(3) > a",
                    "observer_id": "nav2",
                },
            ],
        }

        _workflow_todo_verify(
            ctx,
            current_url=request_loan,
            line_pct=19.0,
            branch_pct=58.0,
            raw_states=10,
            unique_urls=10,
        )

        self.assertEqual(len(ctx._workflow_widget_todos), 1)
        self.assertEqual(
            ctx._workflow_widget_todos[0]["selector"],
            "table > tbody > tr:nth-of-type(4) > td:nth-of-type(2) > input",
        )

    def test_form_backed_action_route_creates_provisional_object_context(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 42
        current_url = "http://localhost:3205/editProject.action?projectId=12345"
        outcome = {
            "kind": "bdd_commit",
            "source_url": current_url,
            "current_url": current_url,
            "target": "input.save-project",
            "text": "Save Project",
            "label_key": "save_project",
            "line_gain": 0.3,
            "branch_gain": 0.0,
            "state_gain": 1,
            "materialized_target_count": 0,
            "materialized_targets": [],
            "materialized_widget_count": 1,
            "element_feedback": {
                "new_form_field_count": 1,
                "new_submit_control_count": 1,
                "chain_continuity_score": 2.5,
            },
        }

        _workflow_crud_update_from_outcome(ctx, outcome, current_url=current_url)

        self.assertEqual(ctx._workflow_crud_pending_ledger[-1]["status"], "create_confirmed")
        self.assertEqual(ctx._workflow_crud_pending_ledger[-1]["provisional_object_context_count"], 1)
        self.assertEqual(len(ctx._created_object_contexts), 1)
        self.assertEqual(ctx._created_object_contexts[0]["evidence"], "form_backed")
        self.assertEqual(ctx._created_object_contexts[0]["object_kind"], "project")

    def test_entity_action_route_without_create_verb_can_materialize_context(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 43
        current_url = "http://localhost:3205/projectPortfolio.action"
        outcome = {
            "kind": "bdd_logic_frontier",
            "source_url": current_url,
            "current_url": current_url,
            "target": "a.project-portfolio",
            "text": "Project Portfolio",
            "label_key": "project_portfolio",
            "line_gain": 0.2,
            "branch_gain": 0.0,
            "state_gain": 1,
            "materialized_target_count": 0,
            "materialized_targets": [],
            "materialized_widget_count": 0,
            "element_feedback": {
                "new_form_field_count": 0,
                "new_submit_control_count": 0,
                "chain_continuity_score": 0.0,
            },
        }

        _workflow_crud_update_from_outcome(ctx, outcome, current_url=current_url)

        self.assertEqual(ctx._workflow_crud_pending_ledger[-1]["status"], "create_confirmed")
        self.assertEqual(len(ctx._created_object_contexts), 1)
        self.assertEqual(ctx._created_object_contexts[0]["object_kind"], "project")
        self.assertGreaterEqual(ctx._created_object_contexts[0]["evidence_score"], 4.0)

    def test_noise_action_route_does_not_materialize_form_backed_context(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx.aut_name = "agilefant"
        ctx.aut_url = "http://localhost:3205"
        ctx._current_step = 44
        current_url = "http://localhost:3205/helpwithoutframes.action"
        outcome = {
            "kind": "bdd_logic_frontier",
            "source_url": current_url,
            "current_url": current_url,
            "target": "a.help",
            "text": "Help",
            "label_key": "help",
            "line_gain": 0.4,
            "state_gain": 1,
            "materialized_target_count": 0,
            "materialized_targets": [],
            "materialized_widget_count": 0,
        }

        _workflow_crud_update_from_outcome(ctx, outcome, current_url=current_url)

        self.assertFalse(ctx._created_object_contexts)

    def test_crud_expiry_can_infer_silent_prerequisite_route_once(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx.aut_name = "parabank"
        ctx.aut_url = "http://localhost:8080/parabank"
        ctx._workflow_crud_pending_window_steps = 2
        ctx._current_step = 12
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_req", url="http://localhost:8080/parabank/requestloan.htm"))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="h_open", url="http://localhost:8080/parabank/openaccount.htm"))
        ctx._workflow_crud_pending_ledger = [
            {
                "id": "crud-10-1",
                "status": "pending",
                "created_step": 10,
                "source_url": "http://localhost:8080/parabank/requestloan.htm",
                "source_family": "/parabank/requestloan.htm",
                "source_kind": "bdd_commit",
                "source_target": "input[type='submit']",
                "label_key": "request_loan",
            }
        ]
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:8080/parabank/requestloan.htm",
            "current_url": "http://localhost:8080/parabank/requestloan.htm",
            "target": "input[type='submit']",
            "text": "Apply Now",
            "label_key": "request_loan",
            "materialized_target_count": 0,
            "materialized_targets": [],
            "materialized_widget_count": 0,
        }

        _workflow_crud_update_from_outcome(
            ctx,
            outcome,
            current_url="http://localhost:8080/parabank/requestloan.htm",
        )

        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["status"], "expired")
        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["prerequisite_inferred_queued_count"], 1)
        self.assertEqual(list(ctx._bfs_tier1)[0], "http://localhost:8080/parabank/openaccount.htm")
        self.assertEqual(ctx._workflow_prerequisite_last["mode"], "crud_expiry_inference")

    def test_plateau_workflow_targets_filter_api_docs_and_wsdl_targets(self):
        from main import _prime_plateau_workflow_targets

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3202/parabank"
        ctx._coverage_stall_count = 8
        noisy_urls = [
            "http://localhost:3202/parabank/api-docs",
            "http://localhost:3202/parabank/api-docs/index.html#/Accounts/createAccount_1",
            "http://localhost:3202/parabank/services/store-01V2?wsdl",
        ]
        good_url = "http://localhost:3202/parabank/openaccount.htm"
        for idx, url in enumerate(noisy_urls + [good_url]):
            ctx.runtime.site_map.add_state(
                StateNode(
                    ui_hash=f"parabank_doc_{idx}",
                    url=url,
                    elements=[SimpleNamespace(element_type="input"), SimpleNamespace(element_type="button")],
                )
            )

        with patch("aiguide_standalone.main._frontier_url_rank", return_value=2.0), \
             patch("aiguide_standalone.main._workflow_refresh_score_floor", return_value=0.0), \
             patch("main._log"):
            injected = _prime_plateau_workflow_targets(ctx, limit=4, reason="bfs_exhausted:plateau")

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [good_url])
        derive = ctx._plateau_workflow_last["derive"]
        self.assertGreaterEqual(derive["rejected"]["low_value_target"], 3)
        self.assertEqual(derive["selected"], [good_url])

    def test_workflow_crud_pending_expires_without_created_object(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx._workflow_crud_pending_window_steps = 2
        ctx._current_step = 10
        ctx._workflow_crud_pending_ledger = [
            {
                "id": "crud-8-1",
                "status": "pending",
                "created_step": 8,
                "source_family": "/boards/:id",
                "label_key": "add_card",
                "source_target": "button.add-card",
            }
        ]
        outcome = {
            "kind": "bdd_commit",
            "source_url": "http://localhost:3200/boards/123",
            "target": "button.add-card",
            "text": "Add Card",
            "label_key": "add_card",
            "materialized_target_count": 0,
            "materialized_targets": [],
            "materialized_widget_count": 0,
        }

        _workflow_crud_update_from_outcome(
            ctx,
            outcome,
            current_url="http://localhost:3200/boards/123",
        )

        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["status"], "expired")
        self.assertIn("crud_no_object|/boards/:id|add_card", ctx._workflow_opportunity_cooldowns)

    def test_observer_materialized_widget_ignores_settings_control(self):
        from main import _observer_materialized_widgets_after_action

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        before = {"url": "http://localhost:3200/projects/123", "elements": []}
        after = {
            "url": "http://localhost:3200/projects/123",
            "elements": [
                {
                    "tag": "button",
                    "text": "Settings",
                    "selector": "button.settings",
                    "observer_id": "el_settings",
                },
            ],
        }

        widgets = _observer_materialized_widgets_after_action(
            ctx,
            before_snapshot=before,
            after_snapshot=after,
            current_url="http://localhost:3200/projects/123",
        )

        self.assertEqual(widgets, [])

    def test_observer_materialized_widget_ignores_generic_account_control(self):
        from main import _observer_materialized_widgets_after_action

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        before = {"url": "http://localhost:3200/settings/profile", "elements": []}
        after = {
            "url": "http://localhost:3200/settings/profile",
            "elements": [
                {
                    "tag": "button",
                    "text": "账号",
                    "selector": "button.account",
                    "observer_id": "el_account",
                },
            ],
        }

        widgets = _observer_materialized_widgets_after_action(
            ctx,
            before_snapshot=before,
            after_snapshot=after,
            current_url="http://localhost:3200/settings/profile",
        )

        self.assertEqual(widgets, [])

    def test_workflow_widget_immediate_candidates_skip_attempted_todo(self):
        from main import _workflow_widget_todo_candidates

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 15
        source_url = "http://localhost:3200/boards/1804331870851171434"
        ctx._structured_observer_latest = {
            "url": source_url,
            "elements": [
                {
                    "tag": "button",
                    "text": "添加卡片",
                    "selector": "button.add-card",
                    "observer_id": "el_add_card",
                },
            ],
        }
        ctx._workflow_widget_todos = [
            {
                "id": "wfw-14-1",
                "key": "/boards/:id|button.add-card|new_actionable_widget_after_workflow",
                "status": "attempted",
                "created_step": 14,
                "updated_step": 14,
                "source_url": source_url,
                "selector": "button.add-card",
                "text": "添加卡片",
                "reason": "new_actionable_widget_after_workflow",
                "weight": 4.2,
                "attempts": 1,
            }
        ]

        immediate = _workflow_widget_todo_candidates(ctx, source_url, immediate=True)
        regular = _workflow_widget_todo_candidates(ctx, source_url, immediate=False)

        self.assertEqual(immediate, [])
        self.assertEqual(regular[0]["selector"], "button.add-card")

    def test_workflow_widget_defers_when_modal_form_is_visible(self):
        from main import _try_workflow_widget_continuation

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx.enable_workflow_opportunity_actions = True
        ctx.enable_structured_observer = True
        ctx._current_step = 16
        source_url = "http://localhost:3200/boards/1804331870851171434"
        ctx._recent_actions = ["WorkflowWidget:observer_widget_continue button.board-menu"]
        ctx._structured_observer_latest = {
            "url": source_url,
            "elements": [
                {
                    "tag": "button",
                    "text": "添加卡片",
                    "selector": "button.add-card",
                    "observer_id": "el_add_card",
                },
            ],
        }
        ctx._workflow_widget_todos = [
            {
                "id": "wfw-15-1",
                "key": "/boards/:id|button.add-card|new_actionable_widget_after_workflow",
                "status": "queued",
                "created_step": 15,
                "updated_step": 15,
                "source_url": source_url,
                "selector": "button.add-card",
                "text": "添加卡片",
                "reason": "new_actionable_widget_after_workflow",
                "weight": 4.2,
                "attempts": 0,
            }
        ]
        p = SimpleNamespace(
            url=source_url,
            form_fields=[
                SimpleNamespace(
                    field_type="text",
                    semantic_role="TITLE",
                    name="cardTitle",
                    placeholder="Card title",
                    label="Card title",
                    selector="input[name='cardTitle']",
                ),
                SimpleNamespace(
                    field_type="submit",
                    semantic_role="SUBMIT",
                    name="save",
                    placeholder="",
                    label="Save",
                    selector="button.save",
                ),
            ],
            buttons=[SimpleNamespace(text="Save", selector="button.save", label="Save")],
        )

        result = _try_workflow_widget_continuation(ctx, p)

        self.assertIsNone(result)
        self.assertEqual(ctx.runtime.browser.execute_count, 0)
        self.assertEqual(ctx._workflow_widget_todos[0]["attempts"], 0)

    def test_workflow_opportunity_bridges_overlay_intercepted_modal(self):
        from strategies.exploration import _maybe_run_workflow_opportunity

        ctx = _MinimalCtx()
        ctx.enable_workflow_opportunity_actions = True
        ctx.enable_structured_observer = True
        ctx._current_step = 23
        ctx._coverage_stall_count = 0
        ctx._run_start_time = time.time() - 500
        ctx._workflow_opportunity_min_stall_steps = 2
        ctx._workflow_opportunity_min_elapsed_seconds = 60
        ctx._workflow_opportunity_no_gain_cooldown_steps = 40
        ctx._bdd_workflow_no_gain_cooldown_steps = 80
        ctx._workflow_opportunity_cooldowns = {}
        ctx._bdd_workflow_cooldowns = {}
        ctx._workflow_opportunity_pending = {}
        ctx.runtime.browser.execute = MagicMock(return_value=SimpleNamespace(
            success=False,
            error="Page.click: Timeout 8000ms exceeded. <div role=\"dialog\"> intercepts pointer events",
        ))
        p = SimpleNamespace(
            url="http://localhost:3000/requests",
            has_login_form=False,
            form_fields=[],
        )
        candidate = {
            "kind": "bdd_commit",
            "reason": "commit request type modal",
            "selector": "button.add-request",
            "target": "button.add-request",
            "action_name": "click",
            "cooldown_keys": ["bdd_commit|button.add-request"],
            "bdd_plan": {
                "feature": "Requests",
                "scenario": "Open request type chooser",
            },
        }

        with patch("strategies.exploration._bdd_workflow_candidates", return_value=[]), \
             patch("strategies.exploration._workflow_opportunity_candidates", return_value=[candidate]), \
             patch("strategies.exploration._rank_workflow_opportunity_candidates", return_value=[candidate]), \
             patch("strategies.exploration._has_visible_overlay", return_value=True), \
             patch("main._workflow_widget_todo_candidates", return_value=[]):
            result = _maybe_run_workflow_opportunity(
                ctx,
                p,
                {"url": p.url, "html": "<html></html>"},
                has_fillable_fields=False,
                form_dedup_key="",
            )

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(
            ctx._workflow_opportunity_cooldowns["bdd_commit|button.add-request"]["reason"],
            "overlay_modal_bridge",
        )
        self.assertEqual(
            ctx._bdd_workflow_cooldowns["target|button.add-request"]["reason"],
            "overlay_modal_bridge",
        )
        self.assertEqual(ctx._frontier_followup_window["target_family"], "/requests")
        self.assertTrue(any(str(action).startswith("WorkflowOverlayBridge:") for action in ctx._recent_actions))

    def test_prerequisite_followup_chain_rearms_form_completion_after_prior_fill(self):
        from main import _try_active_workflow_chain_form_completion, _form_fingerprint

        ctx = _MinimalCtx()
        ctx._current_step = 18
        current_url = "http://localhost:8080/parabank/transfer.htm"
        p = SimpleNamespace(
            url=current_url,
            has_login_form=False,
            buttons=[SimpleNamespace(text="Transfer", selector="input.transfer", label="Transfer")],
            links=[],
            form_fields=[
                SimpleNamespace(
                    field_type="text",
                    semantic_role="AMOUNT",
                    name="amount",
                    placeholder="Amount",
                    label="Amount",
                    selector="#amount",
                )
            ],
        )
        form_dedup_key = f"{current_url}|{_form_fingerprint(p)}"
        ctx._filled_states.add(form_dedup_key)
        ctx._active_workflow_chain = {
            "id": "prereq-chain-18-1",
            "status": "active",
            "phase": "prerequisite_followup_window",
            "source_kind": "prerequisite_followup_window",
            "source_url": current_url,
        }

        patch_target = f"{_try_active_workflow_chain_form_completion.__module__}._handle_generic_form"
        with patch(patch_target, return_value="CONTINUE") as handle_form:
            result = _try_active_workflow_chain_form_completion(ctx, p, {})

        self.assertEqual(result, "CONTINUE")
        self.assertTrue(ctx._active_workflow_chain["form_refill_rearmed"])
        self.assertIn(form_dedup_key, ctx._filled_states)
        handle_form.assert_called_once()

    def test_structured_observer_widget_sources_requeue_high_value_page(self):
        from main import _prime_structured_observer_widget_sources

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 20
        source_url = "http://localhost:3200/boards/1804331870851171434"
        ctx._visited_links.add(source_url)
        ctx._structured_observer_recent_snapshots = [
            {
                "url": source_url,
                "element_count": 2,
                "elements": [
                    {
                        "tag": "button",
                        "type": "button",
                        "text": "添加卡片",
                        "title": "添加卡片",
                        "selector": "button.add-card",
                        "href": "",
                        "disabled": False,
                    }
                ],
            }
        ]

        injected = _prime_structured_observer_widget_sources(
            ctx,
            limit=3,
            reason="test_bfs_exhausted",
        )

        self.assertEqual(injected, 1)
        self.assertEqual(list(ctx._bfs_tier1), [source_url])
        self.assertNotIn(source_url, ctx._visited_links)
        self.assertEqual(ctx._structured_observer_widget_sources_last["targets"][0]["url"], source_url)

    def test_structured_observer_widget_sources_skip_generic_account_page(self):
        from main import _prime_structured_observer_widget_sources

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        ctx._current_step = 20
        ctx._structured_observer_recent_snapshots = [
            {
                "url": "http://localhost:3200/settings/profile",
                "element_count": 1,
                "elements": [
                    {
                        "tag": "button",
                        "type": "button",
                        "text": "账号",
                        "title": "账号",
                        "selector": "button.account",
                        "href": "",
                        "disabled": False,
                    }
                ],
            }
        ]

        injected = _prime_structured_observer_widget_sources(
            ctx,
            limit=3,
            reason="test_bfs_exhausted",
        )

        self.assertEqual(injected, 0)
        self.assertEqual(list(ctx._bfs_tier1), [])

    def test_structured_observer_widget_sources_skip_already_useful_selector(self):
        from main import _prime_structured_observer_widget_sources

        ctx = _MinimalCtx()
        ctx.aut_name = "4gaboards"
        ctx.aut_url = "http://localhost:3200"
        source_url = "http://localhost:3200/projects/1804331870851171434"
        selector = "button.add-project"
        ctx._workflow_opportunity_outcomes = [
            {
                "source_url": source_url,
                "target": selector,
                "useful": True,
            }
        ]
        ctx._structured_observer_recent_snapshots = [
            {
                "url": source_url,
                "element_count": 1,
                "elements": [
                    {
                        "tag": "button",
                        "type": "button",
                        "text": "Add Project",
                        "title": "Add Project",
                        "selector": selector,
                        "href": "",
                        "disabled": False,
                    }
                ],
            }
        ]

        injected = _prime_structured_observer_widget_sources(
            ctx,
            limit=3,
            reason="test_bfs_exhausted",
        )

        self.assertEqual(injected, 0)
        self.assertEqual(list(ctx._bfs_tier1), [])

    def test_workflow_candidate_ranking_demotes_same_source_repeat_success(self):
        from strategies.exploration import _rank_workflow_opportunity_candidates

        ctx = _MinimalCtx()
        source_url = "http://localhost:3200/projects/1804331870851171434"
        ctx._workflow_opportunity_outcomes = [
            {
                "source_url": source_url,
                "target": "button.add-project",
                "useful": True,
            }
        ]
        candidates = [
            {
                "kind": "open_create",
                "score": 92,
                "target": "button.add-project",
                "selector": "button.add-project",
                "text": "Add Project",
            },
            {
                "kind": "open_create",
                "score": 90,
                "target": "button.add-board",
                "selector": "button.add-board",
                "text": "Add Board",
            },
        ]

        ranked = _rank_workflow_opportunity_candidates(ctx, source_url, candidates)

        self.assertEqual(ranked[0]["target"], "button.add-board")
        self.assertEqual(ranked[1]["target"], "button.add-project")
        self.assertGreater(ranked[1]["_history_penalty"], 0)

    def test_workflow_candidate_ranking_demotes_same_family_repeat_label(self):
        from strategies.exploration import _rank_workflow_opportunity_candidates

        ctx = _MinimalCtx()
        source_url = "http://localhost:3200/projects/1804331870851171434"
        ctx._workflow_opportunity_outcomes = [
            {
                "source_url": "http://localhost:3200/projects/1804331870850000000",
                "target": "div.old > button:nth-of-type(1)",
                "text": "Add Project",
                "label_key": "add_project",
                "useful": True,
            }
        ]
        candidates = [
            {
                "kind": "open_create",
                "score": 92,
                "target": "div.new > button:nth-of-type(1)",
                "selector": "div.new > button:nth-of-type(1)",
                "text": "Add Project",
            },
            {
                "kind": "open_create",
                "score": 90,
                "target": "div.new > button:nth-of-type(2)",
                "selector": "div.new > button:nth-of-type(2)",
                "text": "Add Board",
            },
        ]

        ranked = _rank_workflow_opportunity_candidates(ctx, source_url, candidates)

        self.assertEqual(ranked[0]["text"], "Add Board")
        self.assertEqual(ranked[1]["text"], "Add Project")
        self.assertGreater(ranked[1]["_history_penalty"], 0)

    def test_family_local_mode_classifies_yielding_form_family_as_deep(self):
        from main import _record_family_local_mode, _record_family_value_event

        ctx = _MinimalCtx()
        url = "http://localhost:3000/admin/settings/post"
        p = SimpleNamespace(
            url=url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Save", selector="#save", label="Save")],
            links=[],
        )
        _record_family_value_event(ctx, url, "business_targets_found", 2)
        for _ in range(2):
            ctx._current_step += 1
            ctx._last_line_delta = 0.35
            ctx._last_branch_delta = 0.07
            ctx._page_stall_count[url] = 0
            ctx._adaptive_similarity_trace.append(0)
            with patch("main._p46_state_signature", return_value=f"{url}|GENERIC_FORM|TITLE"):
                _record_family_local_mode(ctx, p)

        mode = ctx._family_local_modes["/admin/settings"]["mode"]
        self.assertEqual(mode, "deep")
        self.assertEqual(ctx._family_local_focus["family"], "/admin/settings")

    def test_productive_non_form_page_can_queue_unfinished_workflow(self):
        from main import _record_family_local_mode, _record_family_value_event

        ctx = _MinimalCtx()
        url = "http://localhost:3000/agilefant/projectPortfolio.action"
        p = SimpleNamespace(
            url=url,
            form_fields=[],
            page_type="CONTENT_PAGE",
            buttons=[SimpleNamespace(text="Open project", selector="#open-project", label="Open project")],
            links=[_FakeLink("/agilefant/editBacklog.action?backlogId=5", "Example project")],
        )
        _record_family_value_event(ctx, url, "business_targets_found", 2)
        for step in (1, 2):
            ctx._current_step = step
            ctx._last_line_delta = 0.18
            ctx._last_branch_delta = 0.06
            with patch("main._p46_state_signature", return_value=f"{url}|CONTENT_PAGE|portfolio"):
                _record_family_local_mode(ctx, p)

        self.assertIn(url, ctx._unfinished_workflows)
        self.assertGreater(ctx._unfinished_workflows[url]["score"], 1.5)

    def test_family_value_events_promote_high_value_family_and_focus(self):
        from main import (
            _get_family_value_score,
            _record_family_local_mode,
            _record_family_value_event,
        )

        ctx = _MinimalCtx()
        url = "http://localhost:3000/admin/workflows/post"
        p = SimpleNamespace(
            url=url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Save", selector="#save", label="Save")],
            links=[],
        )
        _record_family_value_event(ctx, url, "business_targets_found", 2)
        _record_family_value_event(ctx, url, "post_submit_success", 1)
        for step in (3, 4):
            ctx._current_step = step
            ctx._last_line_delta = 0.4
            ctx._last_branch_delta = 0.2
            with patch("main._p46_state_signature", return_value=f"{url}|GENERIC_FORM|TITLE"):
                _record_family_local_mode(ctx, p)

        self.assertGreaterEqual(_get_family_value_score(ctx, url), 7.5)
        self.assertEqual(ctx._family_local_modes["/admin/workflows"]["mode"], "deep")
        self.assertEqual(ctx._family_local_focus["family"], "/admin/workflows")

    def test_family_local_mode_classifies_pseudo_form_family_as_broad(self):
        from main import _record_family_local_mode

        ctx = _MinimalCtx()
        url = "http://localhost:3000/user/list?section=followers"
        p = SimpleNamespace(
            url=url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="UNKNOWN", name="search", placeholder="Search users", label="Search")],
            page_type="GENERIC_FORM",
            buttons=[],
            links=[_FakeLink(f"/user/{i}", f"User {i}") for i in range(8)],
        )
        for _ in range(2):
            ctx._current_step += 1
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[url] = 3
            ctx._adaptive_similarity_trace.append(1)
            ctx._p46_state_sig_count[f"{url}|GENERIC_FORM|search"] = 4
            with patch("main._p46_state_signature", return_value=f"{url}|GENERIC_FORM|search"):
                _record_family_local_mode(ctx, p)

        mode = ctx._family_local_modes["/user/list"]["mode"]
        self.assertEqual(mode, "broad")

    def test_bootstrap_route_priority_prefers_detail_routes_over_settings_and_root(self):
        from main import _bootstrap_route_priority

        ctx = _MinimalCtx()
        detail_tier, detail_score, _ = _bootstrap_route_priority(ctx, "http://localhost:3000/projects/123")
        settings_tier, settings_score, _ = _bootstrap_route_priority(ctx, "http://localhost:3000/projects/123/settings")
        root_tier, root_score, _ = _bootstrap_route_priority(ctx, "http://localhost:3000/")

        self.assertGreater(detail_score, settings_score)
        self.assertGreater(settings_score, root_score)
        self.assertLessEqual(detail_tier, settings_tier)
        self.assertEqual(root_tier, 3)

    def test_inject_ranked_bootstrap_urls_caps_same_family_and_preserves_seed_set(self):
        from main import _inject_ranked_bootstrap_urls

        ctx = _MinimalCtx()
        summary = _inject_ranked_bootstrap_urls(
            ctx,
            [
                "http://localhost:3000/",
                "http://localhost:3000/projects/123",
                "http://localhost:3000/projects/123/settings",
                "http://localhost:3000/boards/111",
                "http://localhost:3000/boards/222",
                "http://localhost:3000/boards/333",
            ],
            current_url="http://localhost:3000/boards/111",
            label="test",
            max_immediate=4,
            per_family_cap=2,
            immediate_tier_max=1,
        )

        queued = list(ctx._bfs_tier1) + list(ctx._bfs_tier2) + list(ctx._bfs_tier3)
        self.assertIn("http://localhost:3000/projects/123", queued)
        self.assertNotIn("http://localhost:3000/projects/123/settings", queued)
        self.assertNotIn("http://localhost:3000/", list(ctx._bfs_tier1))
        self.assertLessEqual(len([url for url in queued if "/boards/" in url]), 2)
        self.assertEqual(summary["ranked"], 5)
        self.assertNotIn("http://localhost:3000", ctx._seed_url_list)
        self.assertNotIn("http://localhost:3000/projects/123/settings", ctx._seed_url_list)
        self.assertIn("http://localhost:3000/boards/333", ctx._seed_url_list)

    def test_family_value_penalty_drives_broad_mode(self):
        from main import _record_family_local_mode, _record_family_value_event

        ctx = _MinimalCtx()
        url = "http://localhost:3000/reports/list?filter=latest"
        p = SimpleNamespace(
            url=url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="UNKNOWN", name="filter", placeholder="Filter", label="Filter")],
            page_type="GENERIC_FORM",
            buttons=[],
            links=[_FakeLink(f"/reports/{i}", f"Report {i}") for i in range(10)],
        )
        _record_family_value_event(ctx, url, "no_business_targets", 2)
        for _ in range(2):
            ctx._current_step += 1
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[url] = 4
            ctx._adaptive_similarity_trace.append(1)
            with patch("main._p46_state_signature", return_value=f"{url}|GENERIC_FORM|filter"):
                _record_family_local_mode(ctx, p)

        self.assertEqual(ctx._family_local_modes["/reports/list"]["mode"], "broad")

    def test_family_focus_overrides_global_depth_profile(self):
        from main import _maybe_update_adaptive_exploration_profile

        ctx = _MinimalCtx()
        ctx._family_local_focus = {
            "family": "/admin/settings",
            "until_step": 20,
            "reason": "score=8.4",
            "score": 8.4,
        }
        ctx._family_value_scores["/admin/settings"] = 8.4
        ctx._current_step = 10
        ctx._p46_step_trace = [
            (1, "http://localhost:3000/wizard/flow/step-1", "GENERIC_FORM", "f1"),
            (2, "http://localhost:3000/wizard/flow/step-1", "GENERIC_FORM", "f1"),
            (3, "http://localhost:3000/wizard/flow/step-2", "GENERIC_FORM", "f2"),
            (4, "http://localhost:3000/wizard/flow/step-2", "GENERIC_FORM", "f2"),
            (5, "http://localhost:3000/wizard/flow/step-3", "GENERIC_FORM", "f3"),
            (6, "http://localhost:3000/wizard/flow/step-3", "GENERIC_FORM", "f3"),
        ]
        ctx._adaptive_similarity_trace = [0, 0, 0, 0, 0, 0]
        ctx._coverage_stall_count = 1

        _maybe_update_adaptive_exploration_profile(ctx)

        self.assertEqual(ctx._adaptive_profile, "balanced")
        self.assertIn("family_focus=/admin/settings", ctx._adaptive_profile_reason)

    def test_periodic_family_audit_promotes_breakthrough_family(self):
        from main import _record_family_local_mode, _record_family_value_event, _run_periodic_family_audit

        ctx = _MinimalCtx()
        current_url = "http://localhost:3000/user/list?section=followers"
        breakout_url = "http://localhost:3000/admin/settings/post"
        current_p = SimpleNamespace(
            url=current_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="UNKNOWN", name="search", placeholder="Search users", label="Search")],
            page_type="GENERIC_FORM",
            buttons=[],
            links=[_FakeLink("/user/a", "User A"), _FakeLink("/user/b", "User B")],
        )
        breakout_p = SimpleNamespace(
            url=breakout_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Save", selector="#save", label="Save")],
            links=[],
        )
        ctx.runtime.site_map.states["s1"] = SimpleNamespace(url=current_url, interactive_count=12)
        ctx.runtime.site_map.states["s2"] = SimpleNamespace(url=breakout_url, interactive_count=24)
        _record_family_value_event(ctx, breakout_url, "business_targets_found", 2)
        _record_family_value_event(ctx, breakout_url, "post_submit_success", 1)

        for _ in range(2):
            ctx._current_step += 1
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[current_url] = 5
            ctx._adaptive_similarity_trace.append(1)
            with patch(
                "main._p46_state_signature",
                side_effect=lambda _ctx, per: (
                    f"{breakout_url}|GENERIC_FORM|TITLE"
                    if per.url == breakout_url
                    else f"{current_url}|GENERIC_FORM|search"
                ),
            ):
                _record_family_local_mode(ctx, current_p)
                _record_family_local_mode(ctx, breakout_p)

        ctx._current_step = 12
        ctx._coverage_stall_count = 5
        ctx._p46_state_sig_count[f"{current_url}|GENERIC_FORM|search"] = 6
        with patch("main._p46_state_signature", return_value=f"{current_url}|GENERIC_FORM|search"):
            _run_periodic_family_audit(ctx, current_p)

        self.assertEqual(ctx._family_local_focus["family"], "/admin/settings")
        self.assertEqual(ctx._bfs_tier1[0], breakout_url)
        self.assertIn("breakout=/admin/settings", ctx._family_audit_summary)

    def test_periodic_family_audit_keeps_committed_workflow_page_locked_before_llm_stage(self):
        from main import _record_family_local_mode, _run_periodic_family_audit, _set_workflow_commitment

        ctx = _MinimalCtx()
        current_url = "http://localhost:3000/admin/settings/post"
        other_url = "http://localhost:3000/dashboard/boards"
        current_p = SimpleNamespace(
            url=current_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Save", selector="#save", label="Save")],
            links=[],
        )
        other_p = SimpleNamespace(
            url=other_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Create", selector="#create", label="Create")],
            links=[],
        )
        ctx.runtime.site_map.states["s1"] = SimpleNamespace(url=current_url, interactive_count=15, elements=[])
        ctx.runtime.site_map.states["s2"] = SimpleNamespace(url=other_url, interactive_count=12, elements=[])
        _set_workflow_commitment(ctx, current_url, reason="workflow_page", score=4.0)

        for step in range(1, 4):
            ctx._current_step = step
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[current_url] = 2
            with patch("main._p46_state_signature", return_value=f"{current_url}|GENERIC_FORM|TITLE"):
                _record_family_local_mode(ctx, current_p)
        ctx._current_step = 4
        with patch("main._p46_state_signature", return_value=f"{other_url}|GENERIC_FORM|TITLE"):
            _record_family_local_mode(ctx, other_p)

        ctx._current_step = 12
        ctx._coverage_stall_count = 4
        ctx._p46_state_sig_count[f"{current_url}|GENERIC_FORM|TITLE"] = 6
        with patch("main._p46_state_signature", return_value=f"{current_url}|GENERIC_FORM|TITLE"):
            _run_periodic_family_audit(ctx, current_p)

        self.assertIn(f"workflow={current_url}:locked", ctx._family_audit_summary)
        self.assertIn("breakout=workflow_locked", ctx._family_audit_summary)

    def test_periodic_family_audit_ignores_stale_historical_breakthrough(self):
        from main import _record_family_local_mode, _record_family_value_event, _run_periodic_family_audit

        ctx = _MinimalCtx()
        current_url = "http://localhost:3000/user/list?section=followers"
        stale_url = "http://localhost:3000/user/profile/edit"
        recent_url = "http://localhost:3000/admin/settings/post"
        current_p = SimpleNamespace(
            url=current_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="UNKNOWN", name="search", placeholder="Search users", label="Search")],
            page_type="GENERIC_FORM",
            buttons=[],
            links=[_FakeLink("/user/a", "User A")],
        )
        stale_p = SimpleNamespace(
            url=stale_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="EMAIL", name="email", placeholder="Email", label="Email")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Save", selector="#save", label="Save")],
            links=[],
        )
        recent_p = SimpleNamespace(
            url=recent_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Save", selector="#save", label="Save")],
            links=[],
        )
        ctx.runtime.site_map.states["s1"] = SimpleNamespace(url=current_url, interactive_count=12)
        ctx.runtime.site_map.states["s2"] = SimpleNamespace(url=stale_url, interactive_count=24)
        ctx.runtime.site_map.states["s3"] = SimpleNamespace(url=recent_url, interactive_count=24)

        ctx._current_step = 1
        _record_family_value_event(ctx, stale_url, "business_targets_found", 2)
        _record_family_value_event(ctx, stale_url, "post_submit_success", 1)
        with patch("main._p46_state_signature", return_value=f"{stale_url}|GENERIC_FORM|EMAIL"):
            _record_family_local_mode(ctx, stale_p)

        ctx._current_step = 11
        _record_family_value_event(ctx, recent_url, "business_targets_found", 1)
        _record_family_value_event(ctx, recent_url, "post_submit_success", 1)
        with patch("main._p46_state_signature", return_value=f"{recent_url}|GENERIC_FORM|TITLE"):
            ctx._last_line_delta = 0.25
            ctx._last_branch_delta = 0.10
            _record_family_local_mode(ctx, recent_p)

        ctx._current_step = 12
        ctx._coverage_stall_count = 5
        ctx._p46_state_sig_count[f"{current_url}|GENERIC_FORM|search"] = 6
        ctx._page_stall_count[current_url] = 5
        with patch("main._p46_state_signature", return_value=f"{current_url}|GENERIC_FORM|search"):
            _record_family_local_mode(ctx, current_p)
            _run_periodic_family_audit(ctx, current_p)

        self.assertEqual(ctx._family_local_focus["family"], "/admin/settings")
        self.assertNotEqual(ctx._family_local_focus["family"], "/user/profile")

    def test_periodic_family_audit_uses_fallback_when_all_scores_are_low(self):
        from main import _record_family_local_mode, _run_periodic_family_audit

        ctx = _MinimalCtx()
        current_url = "http://localhost:3000/dashboard/files"
        fallback_url = "http://localhost:3000/dashboard/boards"
        current_p = SimpleNamespace(
            url=current_url,
            form_fields=[],
            page_type="CONTENT_PAGE",
            buttons=[],
            links=[_FakeLink("/dashboard/files", "Files")],
        )
        fallback_p = SimpleNamespace(
            url=fallback_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Create", selector="#create", label="Create")],
            links=[],
        )
        ctx.runtime.site_map.states["s1"] = SimpleNamespace(url=current_url, interactive_count=5)
        ctx.runtime.site_map.states["s2"] = SimpleNamespace(url=fallback_url, interactive_count=18)

        for step in range(1, 4):
            ctx._current_step = step
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[current_url] = 5
            with patch("main._p46_state_signature", return_value=f"{current_url}|CONTENT_PAGE|files"):
                _record_family_local_mode(ctx, current_p)

        ctx._current_step = 4
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0
        with patch("main._p46_state_signature", return_value=f"{fallback_url}|GENERIC_FORM|TITLE"):
            _record_family_local_mode(ctx, fallback_p)

        ctx._current_step = 12
        ctx._coverage_stall_count = 6
        ctx._p46_state_sig_count[f"{current_url}|CONTENT_PAGE|files"] = 7
        with patch("main._p46_state_signature", return_value=f"{current_url}|CONTENT_PAGE|files"):
            _run_periodic_family_audit(ctx, current_p)

        self.assertEqual(ctx._family_local_focus["family"], "/dashboard/boards")
        self.assertIn("fallback=/dashboard/boards", ctx._family_audit_summary)

    def test_periodic_family_audit_penalizes_exhausted_workflow_candidate(self):
        from main import _record_family_local_mode, _record_family_value_event, _run_periodic_family_audit

        ctx = _MinimalCtx()
        current_url = "http://localhost:3000/dashboard/files"
        stale_workflow_url = "http://localhost:3000/signup"
        fallback_url = "http://localhost:3000/dashboard/boards"
        current_p = SimpleNamespace(
            url=current_url,
            form_fields=[],
            page_type="CONTENT_PAGE",
            buttons=[],
            links=[_FakeLink("/dashboard/files", "Files")],
        )
        stale_p = SimpleNamespace(
            url=stale_workflow_url,
            form_fields=[
                SimpleNamespace(field_type="text", semantic_role="USERNAME", name="username", placeholder="Username", label="Username"),
                SimpleNamespace(field_type="password", semantic_role="PASSWORD", name="password", placeholder="Password", label="Password"),
                SimpleNamespace(field_type="submit", semantic_role="UNKNOWN", name="submit", placeholder="", label="Sign Up"),
            ],
            page_type="REGISTER_FORM",
            buttons=[SimpleNamespace(text="Sign Up", selector="#submit", label="Sign Up")],
            links=[],
        )
        fallback_p = SimpleNamespace(
            url=fallback_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Create", selector="#create", label="Create")],
            links=[],
        )
        ctx.runtime.site_map.states["s1"] = SimpleNamespace(url=current_url, interactive_count=5)
        ctx.runtime.site_map.states["s2"] = SimpleNamespace(url=stale_workflow_url, interactive_count=20)
        ctx.runtime.site_map.states["s3"] = SimpleNamespace(url=fallback_url, interactive_count=18)

        for step in range(1, 5):
            ctx._current_step = step
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[current_url] = 5
            with patch("main._p46_state_signature", return_value=f"{current_url}|CONTENT_PAGE|files"):
                _record_family_local_mode(ctx, current_p)

        for step in range(5, 10):
            ctx._current_step = step
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[stale_workflow_url] = 5
            with patch("main._p46_state_signature", return_value=f"{stale_workflow_url}|REGISTER_FORM|USERNAME|PASSWORD"):
                _record_family_local_mode(ctx, stale_p)
                _record_family_value_event(ctx, stale_workflow_url, "business_targets_found", 1)
                _record_family_value_event(ctx, stale_workflow_url, "no_business_targets", 1)

        ctx._current_step = 10
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0
        with patch("main._p46_state_signature", return_value=f"{fallback_url}|GENERIC_FORM|TITLE"):
            _record_family_local_mode(ctx, fallback_p)

        ctx._current_step = 20
        ctx._coverage_stall_count = 6
        ctx._p46_state_sig_count[f"{current_url}|CONTENT_PAGE|files"] = 7
        with patch("main._p46_state_signature", return_value=f"{current_url}|CONTENT_PAGE|files"):
            _run_periodic_family_audit(ctx, current_p)

        self.assertEqual(ctx._family_local_focus["family"], "/dashboard/boards")
        self.assertNotEqual(ctx._bfs_tier1[0], stale_workflow_url)

    def test_periodic_family_audit_can_use_llm_reviewer_when_rule_has_no_breakout(self):
        from main import _record_family_local_mode, _run_periodic_family_audit

        ctx = _MinimalCtx()
        current_url = "http://localhost:3000/dashboard/files"
        llm_url = "http://localhost:3000/dashboard/reports"
        current_p = SimpleNamespace(
            url=current_url,
            form_fields=[],
            page_type="CONTENT_PAGE",
            buttons=[],
            links=[_FakeLink("/dashboard/files", "Files")],
        )
        llm_p = SimpleNamespace(
            url=llm_url,
            form_fields=[SimpleNamespace(field_type="text", semantic_role="TITLE", name="title", placeholder="Title", label="Title")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Create", selector="#create", label="Create")],
            links=[],
        )
        ctx.runtime.site_map.states["s1"] = SimpleNamespace(url=current_url, interactive_count=5, elements=[])
        ctx.runtime.site_map.states["s2"] = SimpleNamespace(url=llm_url, interactive_count=18, elements=[])
        mock_llm = MagicMock()
        mock_llm._backend = object()
        mock_llm.review_family_audit.return_value = {
            "breakout_family": "/dashboard/reports",
            "mode": "probe",
            "confidence": 0.91,
            "reason": "recent reports-like route is the least exhausted corridor",
        }
        ctx._loop_ctx = SimpleNamespace(llm_service=mock_llm)

        for step in range(1, 4):
            ctx._current_step = step
            ctx._last_line_delta = 0.0
            ctx._last_branch_delta = 0.0
            ctx._page_stall_count[current_url] = 5
            with patch("main._p46_state_signature", return_value=f"{current_url}|CONTENT_PAGE|files"):
                _record_family_local_mode(ctx, current_p)

        ctx._current_step = 4
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0
        with patch("main._p46_state_signature", return_value=f"{llm_url}|GENERIC_FORM|TITLE"):
            _record_family_local_mode(ctx, llm_p)

        ctx._current_step = 12
        ctx._coverage_stall_count = 6
        ctx._p46_state_sig_count[f"{current_url}|CONTENT_PAGE|files"] = 7
        with patch("main._p46_state_signature", return_value=f"{current_url}|CONTENT_PAGE|files"):
            _run_periodic_family_audit(ctx, current_p)

        self.assertEqual(ctx._family_local_focus["family"], "/dashboard/reports")
        self.assertEqual(ctx._bfs_tier1[0], llm_url)
        self.assertIn("llm=/dashboard/reports", ctx._family_audit_summary)

    def test_family_local_mode_suppression_overrides_stale_deep_focus(self):
        from main import _get_family_local_mode, _suppress_family_local_family

        ctx = _MinimalCtx()
        ctx._family_local_modes["/user/vector"] = {
            "mode": "deep",
            "reason": "old deep",
            "step": 10,
        }
        ctx._family_local_focus = {
            "family": "/user/vector",
            "until_step": 20,
            "reason": "old focus",
            "score": 8.0,
        }
        ctx._current_step = 12
        _suppress_family_local_family(ctx, "/user/vector", reason="audit_fallback_to_/ip-blacklist", steps=8)

        mode, reason = _get_family_local_mode(ctx, "http://localhost:3000/user/vector/settings")
        self.assertEqual(mode, "broad")
        self.assertIn("suppressed:", reason)

    def test_family_local_mode_requires_recent_signal_for_deep(self):
        from main import _record_family_local_mode

        ctx = _MinimalCtx()
        p = SimpleNamespace(
            url="http://localhost:3000/user/vector/settings",
            form_fields=[SimpleNamespace(field_type="text", semantic_role="NAME", name="name", placeholder="Name", label="Name")],
            page_type="GENERIC_FORM",
            buttons=[SimpleNamespace(text="Save", selector="#save", label="Save")],
            links=[],
        )

        stats = ctx._family_local_stats["/user/vector"] = {
            "visits": 8,
            "line_gain": 1.8,
            "branch_gain": 0.8,
            "recent_visits": 2.0,
            "recent_line_gain": 0.0,
            "recent_branch_gain": 0.0,
            "yield_hits": 6,
            "recent_yield_hits": 0.0,
            "low_yield_hits": 2,
            "recent_low_yield_hits": 1.8,
            "pseudo_hits": 0,
            "recent_pseudo_hits": 0.0,
            "actionable_form_hits": 6,
            "recent_actionable_form_hits": 0.6,
            "submit_intent_hits": 6,
            "recent_submit_intent_hits": 0.6,
            "similar_hits": 5,
            "recent_similar_hits": 1.6,
            "max_page_stall": 5,
            "post_submit_successes": 0.0,
            "recent_post_submit_successes": 0.0,
            "business_target_hits": 4.0,
            "recent_business_target_hits": 0.0,
            "no_business_target_hits": 1.0,
            "recent_no_business_target_hits": 1.2,
            "recent_last_step": 9,
            "last_visit_step": 9,
            "last_yield_step": 1,
            "last_low_yield_step": 8,
            "last_business_target_step": 2,
            "last_post_submit_success_step": 0,
            "last_no_business_target_step": 8,
            "value_score": 0.0,
        }
        ctx._current_step = 10
        ctx._page_stall_count["http://localhost:3000/user/vector/settings"] = 5
        ctx._p46_state_sig_count["http://localhost:3000/user/vector/settings|GENERIC_FORM|NAME"] = 5
        ctx._last_line_delta = 0.0
        ctx._last_branch_delta = 0.0
        ctx._adaptive_similarity_trace.append(1)

        with patch("main._p46_state_signature", return_value="http://localhost:3000/user/vector/settings|GENERIC_FORM|NAME"):
            _record_family_local_mode(ctx, p)

        self.assertEqual(ctx._family_local_modes["/user/vector"]["mode"], "probe")

    def test_last_chance_family_acquisition_revives_cooled_family(self):
        from main import _attempt_last_chance_family_acquisition

        ctx = _MinimalCtx()
        current_url = "http://localhost:3000/dashboard"
        fallback_url = "http://localhost:3000/dashboard/boards"
        ctx._current_step = 20
        ctx._coverage_stall_count = 5
        ctx._family_local_stats["/dashboard"] = {
            "visits": 5,
            "recent_visits": 2.5,
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "recent_line_gain": 0.0,
            "recent_branch_gain": 0.0,
            "yield_hits": 0,
            "recent_yield_hits": 0.0,
            "low_yield_hits": 3,
            "recent_low_yield_hits": 1.5,
            "pseudo_hits": 0,
            "recent_pseudo_hits": 0.0,
            "actionable_form_hits": 0,
            "recent_actionable_form_hits": 0.0,
            "submit_intent_hits": 0,
            "recent_submit_intent_hits": 0.0,
            "similar_hits": 2,
            "recent_similar_hits": 1.0,
            "max_page_stall": 5,
            "value_score": -2.0,
        }
        ctx._family_local_stats["/dashboard/boards"] = {
            "visits": 1,
            "recent_visits": 1.0,
            "line_gain": 0.2,
            "branch_gain": 0.1,
            "recent_line_gain": 0.1,
            "recent_branch_gain": 0.08,
            "yield_hits": 1,
            "recent_yield_hits": 1.0,
            "low_yield_hits": 0,
            "recent_low_yield_hits": 0.0,
            "pseudo_hits": 0,
            "recent_pseudo_hits": 0.0,
            "actionable_form_hits": 1,
            "recent_actionable_form_hits": 1.0,
            "submit_intent_hits": 1,
            "recent_submit_intent_hits": 1.0,
            "similar_hits": 0,
            "recent_similar_hits": 0.0,
            "business_target_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "post_submit_successes": 0.0,
            "recent_post_submit_successes": 0.0,
            "no_business_target_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "max_page_stall": 1,
            "value_score": 3.0,
            "last_business_target_step": 18,
            "last_yield_step": 18,
            "last_post_submit_success_step": 0,
            "last_low_yield_step": 0,
            "last_no_business_target_step": 0,
        }
        ctx.runtime.site_map.states["s1"] = SimpleNamespace(url=current_url, interactive_count=4, elements=[])
        ctx.runtime.site_map.states["s2"] = SimpleNamespace(url=fallback_url, interactive_count=15, elements=[])
        ctx._actionability_family_cooldowns["/dashboard/boards"] = {"until_step": 30, "reason": "cool"}
        ctx._similarity_route_cooldowns["/dashboard/boards"] = {"until_step": 30, "reason": "cool"}

        injected = _attempt_last_chance_family_acquisition(
            ctx,
            reason="llm_rescue_rate_limit",
            current_url=current_url,
        )

        self.assertEqual(injected, 1)
        self.assertEqual(ctx._bfs_tier1[0], fallback_url)
        self.assertNotIn("/dashboard/boards", ctx._actionability_family_cooldowns)
        self.assertNotIn("/dashboard/boards", ctx._similarity_route_cooldowns)
        self.assertEqual(ctx._family_local_focus["family"], "/dashboard/boards")

    def test_llm_rescue_rate_limit_uses_last_chance_acquisition(self):
        from strategies.exploration import _llm_exploration_rescue

        ctx = _MinimalCtx()
        ctx._current_step = 20
        ctx._coverage_stall_count = 5
        ctx._llm_done_check_count = 0
        ctx._llm_done_check_max = 0
        current_url = "http://localhost:3000/dashboard"
        fallback_url = "http://localhost:3000/dashboard/boards"
        ctx.runtime.site_map.states["s1"] = SimpleNamespace(url=current_url, interactive_count=4, elements=[])
        ctx.runtime.site_map.states["s2"] = SimpleNamespace(url=fallback_url, interactive_count=15, elements=[])
        ctx._family_local_stats["/dashboard"] = {
            "visits": 4,
            "recent_visits": 2.0,
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "recent_line_gain": 0.0,
            "recent_branch_gain": 0.0,
            "yield_hits": 0,
            "recent_yield_hits": 0.0,
            "low_yield_hits": 3,
            "recent_low_yield_hits": 1.5,
            "pseudo_hits": 0,
            "recent_pseudo_hits": 0.0,
            "actionable_form_hits": 0,
            "recent_actionable_form_hits": 0.0,
            "submit_intent_hits": 0,
            "recent_submit_intent_hits": 0.0,
            "similar_hits": 2,
            "recent_similar_hits": 1.0,
            "max_page_stall": 5,
            "value_score": -2.0,
        }
        ctx._family_local_stats["/dashboard/boards"] = {
            "visits": 1,
            "recent_visits": 1.0,
            "line_gain": 0.2,
            "branch_gain": 0.1,
            "recent_line_gain": 0.1,
            "recent_branch_gain": 0.08,
            "yield_hits": 1,
            "recent_yield_hits": 1.0,
            "low_yield_hits": 0,
            "recent_low_yield_hits": 0.0,
            "pseudo_hits": 0,
            "recent_pseudo_hits": 0.0,
            "actionable_form_hits": 1,
            "recent_actionable_form_hits": 1.0,
            "submit_intent_hits": 1,
            "recent_submit_intent_hits": 1.0,
            "similar_hits": 0,
            "recent_similar_hits": 0.0,
            "business_target_hits": 1.0,
            "recent_business_target_hits": 1.0,
            "post_submit_successes": 0.0,
            "recent_post_submit_successes": 0.0,
            "no_business_target_hits": 0.0,
            "recent_no_business_target_hits": 0.0,
            "max_page_stall": 1,
            "value_score": 3.0,
            "last_business_target_step": 18,
            "last_yield_step": 18,
            "last_post_submit_success_step": 0,
            "last_low_yield_step": 0,
            "last_no_business_target_step": 0,
        }
        ctx._actionability_family_cooldowns["/dashboard/boards"] = {"until_step": 30, "reason": "cool"}

        with patch("strategies.exploration._log"), patch("main._log"), patch("main._log_plan", create=True):
            result = _llm_exploration_rescue(ctx, None, stall_reason="all_elements_handled")

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx._bfs_tier1[0], fallback_url)

    def test_false_done_recovery_rejects_low_coverage_early_exit(self):
        from main import (
            _recover_from_early_exploration_done,
            _should_reject_early_exploration_done,
        )

        ctx = _MinimalCtx()
        ctx._visited_links = {f"http://localhost:3000/page-{i}" for i in range(12)}
        for i in range(10):
            ctx.runtime.site_map.states[f"s{i}"] = SimpleNamespace(
                url=f"http://localhost:3000/page-{i}",
                interactive_count=8,
            )
        ctx._bfs_scanned_pages = set(ctx._visited_links)
        ctx._llm_done_check_count = 3
        ctx._last_chance_acquisition_count = 2
        ctx._coverage_stall_count = 9

        should_reject, reason = _should_reject_early_exploration_done(
            ctx,
            step=97,
            elapsed_s=12 * 60,
            line_pct=31.0,
            branch_pct=10.0,
        )
        self.assertTrue(should_reject, reason)

        with patch("main._log"):
            _recover_from_early_exploration_done(ctx, reason=reason)

        self.assertEqual(ctx._false_done_recovery_count, 1)
        self.assertEqual(ctx._llm_done_check_count, 0)
        self.assertEqual(ctx._last_chance_acquisition_count, 0)
        self.assertEqual(ctx._coverage_stall_count, 0)
        self.assertEqual(ctx._bfs_scanned_pages, set())

    def test_false_done_recovery_allows_high_coverage_done(self):
        from main import _should_reject_early_exploration_done

        ctx = _MinimalCtx()
        ctx._visited_links = {f"http://localhost:3000/page-{i}" for i in range(20)}
        for i in range(12):
            ctx.runtime.site_map.states[f"s{i}"] = SimpleNamespace(
                url=f"http://localhost:3000/page-{i}",
                interactive_count=4,
            )

        should_reject, reason = _should_reject_early_exploration_done(
            ctx,
            step=120,
            elapsed_s=12 * 60,
            line_pct=50.0,
            branch_pct=22.0,
        )

        self.assertFalse(should_reject, reason)

    def test_false_done_recovery_rejects_tiny_graph_early_exit(self):
        from main import _should_reject_early_exploration_done

        ctx = _MinimalCtx()
        ctx._current_stage = "Idle Strategy"
        ctx._visited_links = {
            "http://localhost:3000/",
            "http://localhost:3000/projects/123",
        }
        for i, url in enumerate(sorted(ctx._visited_links)):
            ctx.runtime.site_map.states[f"s{i}"] = SimpleNamespace(
                url=url,
                interactive_count=0,
                elements=[],
            )
        ctx._structured_observer_latest = {"element_count": 0}
        ctx._graph_plan_context_latest = {
            "current_family": "/projects/:id",
            "pending_plan": [{"goal": "frontier_priority_explore"}],
            "frontier_hints": [],
        }

        should_reject, reason = _should_reject_early_exploration_done(
            ctx,
            step=2,
            elapsed_s=2.0,
            line_pct=9.4,
            branch_pct=8.4,
        )

        self.assertTrue(should_reject, reason)
        self.assertIn("tiny_graph_early_done", reason)

    def test_false_done_recovery_relaxes_graph_reprime_score_floor(self):
        from main import _prime_runtime_graph_queue

        ctx = _MinimalCtx()
        ctx._false_done_recovery_count = 1
        ctx._visited_links = {
            "http://localhost:3000/",
            "http://localhost:3000/projects/123",
        }
        for i, url in enumerate(sorted(ctx._visited_links)):
            ctx.runtime.site_map.states[f"s{i}"] = SimpleNamespace(
                url=url,
                elements=[],
                interactive_count=0,
            )
        ctx.runtime.site_map.states["s_dashboard"] = SimpleNamespace(
            url="http://localhost:3000/dashboard",
            elements=[],
            interactive_count=0,
        )
        ctx._structured_observer_latest = {"element_count": 0}

        with patch("main._frontier_url_rank", return_value=-1.0), \
             patch("main._role_allows_navigation", return_value=True), \
             patch("main._is_blacklisted_page_family", return_value=False), \
             patch("main._log"):
            injected = _prime_runtime_graph_queue(ctx, reason="false_done_recovery")

        self.assertEqual(injected, 1)
        self.assertIn("http://localhost:3000/dashboard", list(ctx._bfs_tier1))

    def test_llm_rescue_empty_result_reopens_tiny_graph_false_done(self):
        from strategies.exploration import _llm_exploration_rescue

        ctx = _MinimalCtx()
        ctx._llm_done_check_max = 3
        ctx._current_step = 2
        ctx._run_start_time = time.time() - 2.0
        ctx._current_stage = "Idle Strategy"
        ctx._visited_links = {
            "http://localhost:3000/",
            "http://localhost:3000/projects/123",
        }
        for i, url in enumerate(sorted(ctx._visited_links)):
            ctx.runtime.site_map.states[f"s{i}"] = SimpleNamespace(
                url=url,
                interactive_count=0,
                elements=[],
            )
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.return_value = 9.4
        ctx.runtime.blackbox_coverage_tracker.current_branch_pct.return_value = 8.4
        ctx._structured_observer_latest = {"element_count": 0}
        ctx._graph_plan_context_latest = {
            "current_family": "/projects/:id",
            "pending_plan": [{"goal": "frontier_priority_explore"}],
            "frontier_hints": [],
        }
        llm = MagicMock()
        llm.check_exploration_completeness.return_value = None
        ctx._loop_ctx = SimpleNamespace(llm_service=llm)

        with patch("strategies.exploration._log"), \
             patch("main._log"), \
             patch("main._prime_runtime_graph_queue", return_value=0), \
             patch("main._attempt_last_chance_family_acquisition", return_value=False):
            result = _llm_exploration_rescue(
                ctx,
                _FakePerception("http://localhost:3000/projects/123", []),
                stall_reason="bfs_complete",
            )

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx._false_done_recovery_count, 1)
        self.assertEqual(ctx._current_stage, "False-DONE Recovery")

    def test_llm_rescue_skips_ungrounded_click_and_uses_navigation(self):
        from strategies.exploration import _llm_exploration_rescue

        ctx = _MinimalCtx()
        ctx._llm_done_check_max = 3
        good_url = "http://localhost:3000/admin"
        llm = MagicMock()
        llm._backend = True
        llm.check_exploration_completeness.return_value = {
            "truly_done": False,
            "suggestions": [
                {"type": "click", "target": ".table-row", "reason": "open a row"},
                {"type": "navigate", "target": "/admin", "reason": "open admin"},
            ],
            "new_categories": [],
            "category_mappings": [],
            "reasoning": "Admin may still expose unexplored features.",
        }
        ctx._loop_ctx = SimpleNamespace(llm_service=llm)
        ctx.viewport.get_actionable_elements.return_value = []

        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan"):
            result = _llm_exploration_rescue(
                ctx,
                _FakePerception("http://localhost:3000/projects/1", []),
                stall_reason="bfs_complete",
            )

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], good_url)

    def test_llm_rescue_allows_tiny_graph_breakout_navigation_despite_low_score(self):
        from strategies.exploration import _llm_exploration_rescue

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3000"
        ctx._llm_done_check_max = 3
        ctx._has_authenticated = True
        ctx._false_done_recovery_count = 1
        ctx._structured_observer_latest = {"element_count": 0}
        ctx._visited_links = {
            "http://localhost:3000/boards/1",
            "http://localhost:3000/dashboard",
        }
        ctx.runtime.site_map.add_state(StateNode(ui_hash="s1", url="http://localhost:3000/boards/1", elements=[]))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="s2", url="http://localhost:3000/dashboard", elements=[]))

        llm = MagicMock()
        llm._backend = True
        llm.check_exploration_completeness.return_value = {
            "truly_done": False,
            "suggestions": [
                {"type": "navigate", "target": "/admin", "reason": "open admin area"},
            ],
            "new_categories": [],
            "category_mappings": [],
            "reasoning": "Authenticated admin area may still contain unexplored workflows.",
        }
        ctx._loop_ctx = SimpleNamespace(llm_service=llm)

        with patch("strategies.exploration._weighted_route_score_snapshot", return_value=(-3.0, 0.75)), \
             patch("strategies.exploration._log"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan"):
            result = _llm_exploration_rescue(
                ctx,
                _FakePerception("http://localhost:3000/boards/1", []),
                stall_reason="bfs_complete",
            )

        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "navigate")
        self.assertEqual(ctx.runtime.browser.last_action.params["url"], "http://localhost:3000/admin")

    def test_llm_rescue_uses_heuristic_breakout_after_failed_tiny_graph_suggestions(self):
        from strategies.exploration import _llm_exploration_rescue

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3000"
        ctx._llm_done_check_max = 3
        ctx._has_authenticated = True
        ctx._false_done_recovery_count = 1
        ctx._structured_observer_latest = {"element_count": 0}
        ctx._visited_links = {
            "http://localhost:3000/boards/1",
            "http://localhost:3000/admin",
            "http://localhost:3000/projects/1",
        }
        ctx.runtime.site_map.add_state(StateNode(ui_hash="s1", url="http://localhost:3000/boards/1", elements=[]))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="s2", url="http://localhost:3000/admin", elements=[]))
        ctx.runtime.site_map.add_state(StateNode(ui_hash="s3", url="http://localhost:3000/projects/1", elements=[]))

        llm = MagicMock()
        llm._backend = True
        llm.check_exploration_completeness.return_value = {
            "truly_done": False,
            "suggestions": [
                {"type": "click", "target": ".table-row", "reason": "open a row"},
                {"type": "click", "target": ".menu-item", "reason": "open a menu"},
            ],
            "new_categories": [],
            "category_mappings": [],
            "reasoning": "There may still be hidden authenticated routes.",
        }
        ctx._loop_ctx = SimpleNamespace(llm_service=llm)
        ctx.viewport.get_actionable_elements.return_value = []

        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan"), \
             patch("main._attempt_last_chance_family_acquisition", return_value=False), \
             patch("main._p46_heuristic_navigate", return_value="CONTINUE") as heuristic:
            result = _llm_exploration_rescue(
                ctx,
                _FakePerception("http://localhost:3000/admin", []),
                stall_reason="bfs_complete",
            )

        self.assertEqual(result, "CONTINUE")
        heuristic.assert_called_once()

    def test_register_page_elements_uses_live_dom_fallback_when_viewport_is_empty(self):
        from strategies.exploration import _register_page_elements

        ctx = _MinimalCtx()
        ctx.last_state_hash = "state-1"
        ctx.runtime.site_map.add_state(StateNode(ui_hash="state-1", url="http://localhost:3000/admin", elements=[]))
        ctx.viewport.get_actionable_elements = MagicMock(return_value=[])
        ctx.runtime.browser.page.evaluate = MagicMock(
            return_value={
                "title": "Admin",
                "ready_state": "complete",
                "viewport": {"width": 1280, "height": 720},
                "elements": [
                    {
                        "selector": 'button[aria-label="Create board"]',
                        "tag": "button",
                        "role": "",
                        "type": "button",
                        "id": "",
                        "name": "",
                        "text": "Create board",
                        "aria_label": "Create board",
                        "title": "",
                        "placeholder": "",
                        "href": "",
                        "disabled": False,
                        "bbox": {"x": 1, "y": 2, "width": 3, "height": 4},
                    },
                    {
                        "selector": 'a[href="/admin/panel"]',
                        "tag": "a",
                        "role": "",
                        "type": "",
                        "id": "",
                        "name": "",
                        "text": "Admin panel",
                        "aria_label": "",
                        "title": "",
                        "placeholder": "",
                        "href": "http://localhost:3000/admin/panel",
                        "disabled": False,
                        "bbox": {"x": 1, "y": 2, "width": 3, "height": 4},
                    },
                ],
            }
        )

        with patch("strategies.exploration._probe_dynamic_elements", return_value=0), \
             patch("strategies.exploration._log"):
            _register_page_elements(
                ctx,
                {
                    "url": "http://localhost:3000/admin",
                    "html": "<html><body></body></html>",
                    "title": "Admin",
                },
            )

        registered = ctx.runtime.site_map.states["state-1"].elements
        selectors = {element.selector for element in registered}
        self.assertIn('button[aria-label="Create board"]', selectors)
        self.assertIn('a[href="/admin/panel"]', selectors)

    def test_stuck_form_followup_state_detects_repeated_filled_form(self):
        from main import _is_stuck_form_followup_state, _stuck_form_state_signature

        ctx = _MinimalCtx()
        p = SimpleNamespace(
            url="http://localhost:3000/user/settings",
            form_fields=[SimpleNamespace(field_type="text", semantic_role="NAME", selector="#name")],
            page_type="GENERIC_FORM",
        )
        ctx._filled_states.add("http://localhost:3000/user/settings|NAME")
        ctx._p46_state_sig_count[_stuck_form_state_signature(ctx, p)] = 4

        self.assertTrue(_is_stuck_form_followup_state(ctx, p))

    def test_force_stuck_form_submit_respects_attempt_cap(self):
        from main import (
            _mark_stuck_form_submit_attempt,
            _should_force_stuck_form_submit,
            _stuck_form_state_signature,
        )

        ctx = _MinimalCtx()
        p = SimpleNamespace(
            url="http://localhost:3000/user/settings",
            form_fields=[SimpleNamespace(field_type="text", semantic_role="NAME", selector="#name")],
            page_type="GENERIC_FORM",
        )
        ctx._filled_states.add("http://localhost:3000/user/settings|NAME")
        sig = _stuck_form_state_signature(ctx, p)
        ctx._p46_state_sig_count[sig] = 5

        self.assertTrue(_should_force_stuck_form_submit(ctx, p))
        self.assertEqual(_mark_stuck_form_submit_attempt(ctx, p), 1)
        self.assertTrue(_should_force_stuck_form_submit(ctx, p))
        self.assertEqual(_mark_stuck_form_submit_attempt(ctx, p), 2)
        self.assertFalse(_should_force_stuck_form_submit(ctx, p))

    def test_exhausted_stuck_form_handoff_primes_workflow_targets(self):
        from main import _handle_exhausted_stuck_form_handoff, _stuck_form_state_signature

        ctx = _MinimalCtx()
        p = SimpleNamespace(
            url="http://localhost:3000/user/settings",
            form_fields=[SimpleNamespace(field_type="text", semantic_role="NAME", selector="#name")],
            page_type="GENERIC_FORM",
        )
        ctx._filled_states.add("http://localhost:3000/user/settings|NAME")
        sig = _stuck_form_state_signature(ctx, p)
        ctx._p46_state_sig_count[sig] = 5
        ctx._stuck_form_submit_attempts[sig] = ctx._STUCK_FORM_MAX_SUBMIT_ATTEMPTS

        with patch("aiguide_standalone.main._cooldown_exhausted_stuck_form") as cooldown, \
             patch("aiguide_standalone.main._prime_plateau_workflow_targets", return_value=2) as prime, \
             patch("aiguide_standalone.main._try_frontier_priority", return_value=None), \
             patch("aiguide_standalone.main._log"):
            result = _handle_exhausted_stuck_form_handoff(ctx, p, {"url": p.url})

        self.assertEqual(result, "CONTINUE")
        cooldown.assert_called_once()
        prime.assert_called_once()
        self.assertEqual(ctx._stuck_form_handoff_last["injected"], 2)
        self.assertEqual(ctx._stuck_form_handoff_last["url"], "http://localhost:3000/user/settings")

    def test_exhausted_stuck_form_handoff_waits_for_attempt_cap(self):
        from main import _handle_exhausted_stuck_form_handoff, _stuck_form_state_signature

        ctx = _MinimalCtx()
        p = SimpleNamespace(
            url="http://localhost:3000/user/settings",
            form_fields=[SimpleNamespace(field_type="text", semantic_role="NAME", selector="#name")],
            page_type="GENERIC_FORM",
        )
        ctx._filled_states.add("http://localhost:3000/user/settings|NAME")
        sig = _stuck_form_state_signature(ctx, p)
        ctx._p46_state_sig_count[sig] = 5
        ctx._stuck_form_submit_attempts[sig] = ctx._STUCK_FORM_MAX_SUBMIT_ATTEMPTS - 1

        with patch("aiguide_standalone.main._prime_plateau_workflow_targets", return_value=2) as prime:
            result = _handle_exhausted_stuck_form_handoff(ctx, p, {"url": p.url})

        self.assertIsNone(result)
        prime.assert_not_called()

    def test_p46_loop_detector_accepts_extended_trace_items(self):
        from main import _p46_detect_loop

        ctx = _MinimalCtx()
        ctx._P46_ESCALATION_MAX = 5
        ctx._p46_escalation_count = 0
        ctx._P46_LOOP_WINDOW = 3
        ctx._P46_LOOP_THRESHOLD = 2
        ctx._p46_escalated_sigs = set()
        ctx._filled_states = set()
        ctx._p46_state_sig_count = {
            "http://localhost:3000/users|CONTENT_PAGE|no_form": 3,
        }
        ctx._p46_step_trace = [
            (1, "http://localhost:3000/users", "CONTENT_PAGE", "no_form", False),
            (2, "http://localhost:3000/users", "CONTENT_PAGE", "no_form", False),
            (3, "http://localhost:3000/users", "CONTENT_PAGE", "no_form", False),
        ]

        self.assertEqual(
            _p46_detect_loop(ctx),
            "http://localhost:3000/users|CONTENT_PAGE|no_form",
        )

    def test_large_form_submit_first_triggers_on_stalled_large_form(self):
        from main import _should_force_stuck_form_submit

        ctx = _MinimalCtx()
        p = SimpleNamespace(
            url="http://localhost:3000/public/getticket",
            form_fields=[
                *[
                    SimpleNamespace(field_type="text", semantic_role=f"FIELD_{i}", selector=f"#f{i}")
                    for i in range(8)
                ],
                SimpleNamespace(field_type="select", semantic_role="CATEGORY", selector="#cat"),
                SimpleNamespace(field_type="submit", semantic_role="UNKNOWN", selector="#save"),
            ],
            page_type="GENERIC_FORM",
        )
        ctx._page_stall_count["http://localhost:3000/public/getticket"] = 2

        self.assertTrue(_should_force_stuck_form_submit(ctx, p))

    def test_duplicate_conflict_history_detects_already_in_use(self):
        from strategies.testing import _has_duplicate_conflict_history

        ctx = _MinimalCtx()
        ctx.enable_interaction_tree = True
        ctx._interaction_tree = MagicMock()
        ctx._interaction_tree.get_failures.return_value = [
            {
                "input_values": {"NAME": "Bella"},
                "error_msg": "Name is already in use",
            }
        ]

        self.assertTrue(
            _has_duplicate_conflict_history(ctx, "fsh123", payload_keys=["NAME"])
        )

    def test_bfs_skips_error_page_urls(self):
        """URLs in error_page_memory should be skipped during dequeue."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        ctx._error_page_memory["http://localhost:3000/bad"] = {"step": 1}
        ctx._bfs_tier1 = deque([
            "http://localhost:3000/bad",
            "http://localhost:3000/good",
        ])

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn("http://localhost:3000/good", ctx._visited_links)

    def test_bfs_falls_through_to_sitemap(self):
        """When BFS queue is empty, should try unvisited site-map states."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")

        # Add an unvisited state to site_map
        sm = ctx.runtime.site_map
        sn = StateNode(ui_hash="h_other", url="http://localhost:3000/other")
        sm.add_state(sn)

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn("http://localhost:3000/other", ctx._visited_links)

    def test_bfs_sitemap_skips_login_when_already_authenticated(self):
        """Authenticated sitemap fallback should not bounce back into login routes."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        ctx._has_authenticated = True

        sm = ctx.runtime.site_map
        sm.add_state(StateNode(ui_hash="h_login", url="http://localhost:3000/login"))
        sm.add_state(StateNode(ui_hash="h_other", url="http://localhost:3000/other"))

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn("http://localhost:3000/other", ctx._visited_links)
        self.assertNotIn("http://localhost:3000/login", ctx._visited_links)

    def test_bfs_sitemap_prefers_higher_ranked_candidate_over_insertion_order(self):
        """Site-map fallback should score candidates, not just take the first state inserted."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        low_url = "http://localhost:3000/settings/profile"
        better_url = "http://localhost:3000/boards/123"
        ctx._family_local_stats["/settings/profile"] = {
            "visits": 6,
            "value_score": -6.0,
            "recent_visits": 4.0,
            "recent_low_yield_hits": 3.0,
            "recent_no_business_target_hits": 2.0,
            "recent_last_step": 12,
        }
        ctx._family_value_scores["/settings/profile"] = -6.0
        ctx._page_cluster_by_url[low_url] = "cluster_low"
        ctx._page_cluster_stats["cluster_low"] = {
            "distinct_urls": {
                low_url,
                "http://localhost:3000/settings/account",
                "http://localhost:3000/settings/preferences",
            },
            "recent_yield_hits": 0.0,
            "recent_low_yield_hits": 3.0,
        }

        sm = ctx.runtime.site_map
        sm.add_state(StateNode(ui_hash="h_low", url=low_url))
        sm.add_state(StateNode(ui_hash="h_better", url=better_url))

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")
        self.assertIn(better_url, ctx._visited_links)
        self.assertNotIn(low_url, ctx._visited_links)

    def test_bfs_sitemap_skips_low_score_candidate_when_stalled(self):
        """When every recovery path is low-score, BFS should end honestly."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        ctx._coverage_stall_count = 3
        low_url = "http://localhost:3000/settings/profile"
        sm = ctx.runtime.site_map
        sm.add_state(StateNode(ui_hash="h_low", url=low_url))

        p = _FakePerception("http://localhost:3000/", [])
        with patch("main._run_workflow_cycle_refresh", return_value=0), \
             patch("strategies.exploration._navigate_next_seed_url", return_value="DONE"):
            result = self._call(ctx, p)

        self.assertEqual(result, "DONE")
        self.assertNotIn(low_url, ctx._visited_links)

    def test_bfs_falls_through_to_seed_urls(self):
        """When BFS + site-map exhausted, should try seed URLs."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        ctx._seed_url_list = ["http://localhost:3000/admin"]

        p = _FakePerception("http://localhost:3000/", [])
        result = self._call(ctx, p)

        self.assertEqual(result, "CONTINUE")

    def test_bfs_workflow_cycle_refreshes_before_done(self):
        """When BFS is exhausted, workflow refresh should inject and continue."""
        ctx = _MinimalCtx()
        ctx._bfs_scanned_pages.add("http://localhost:3000")
        p = _FakePerception("http://localhost:3000/", [])

        def _inject(ctx_obj, **_kwargs):
            ctx_obj._bfs_tier2.append("http://localhost:3000/register")
            return 1

        with patch("main._run_workflow_cycle_refresh", side_effect=_inject), \
             patch("strategies.exploration._log"), \
             patch("strategies.exploration._think"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan"):
            from strategies.exploration import _handle_exploration
            result = _handle_exploration(ctx, p, {"url": p.url, "html": "<html></html>"})

        self.assertEqual(result, "CONTINUE")
        self.assertIn("http://localhost:3000/register", ctx._visited_links)


# ---------------------------------------------------------------------------
# Targeted Planning Tests
# ---------------------------------------------------------------------------


class TestTargetedSummarizer(unittest.TestCase):
    """Test summarize_states produces descriptions for graph states."""

    def test_summarize_states_rule_based_fallback(self):
        """Without LLM, should produce rule-based descriptions."""
        from strategies.targeted_planning import summarize_states

        ctx = _MinimalCtx()
        # No LLM service → rule-based fallback
        sm = ctx.runtime.site_map
        sn1 = StateNode(ui_hash="h1", url="http://localhost:3000/login")
        sn1.elements = [
            InteractiveElement(selector="#email", tag="input", text="Email",
                               element_type="input", semantic_role="EMAIL"),
            InteractiveElement(selector="#pass", tag="input", text="Password",
                               element_type="input", semantic_role="PASSWORD"),
            InteractiveElement(selector="#btn", tag="button", text="Login",
                               element_type="button"),
        ]
        sm.add_state(sn1)

        sn2 = StateNode(ui_hash="h2", url="http://localhost:3000/dashboard")
        sn2.elements = [
            InteractiveElement(selector="#nav", tag="a", text="Users",
                               element_type="link"),
        ]
        sm.add_state(sn2)

        result = summarize_states(ctx)

        self.assertIn("h1", result)
        self.assertIn("h2", result)
        self.assertIn("form fields", result["h1"]["description"].lower())
        self.assertEqual(result["h1"]["url"], "http://localhost:3000/login")

    def test_summarize_skips_virtual_states(self):
        """Virtual states should not be summarized."""
        from strategies.targeted_planning import summarize_states

        ctx = _MinimalCtx()
        sm = ctx.runtime.site_map
        sn = StateNode(ui_hash="v1", url="http://localhost:3000/api",
                       is_virtual=True)
        sm.add_state(sn)

        result = summarize_states(ctx)
        self.assertNotIn("v1", result)


class TestTargetedReviser(unittest.TestCase):
    """Test revise_test_tasks generates tasks from coverage gaps."""

    def test_no_llm_returns_empty(self):
        """Without LLM, should return empty task list."""
        from strategies.targeted_planning import revise_test_tasks

        ctx = _MinimalCtx()
        result = revise_test_tasks(ctx, {})
        self.assertEqual(result, [])

    @patch("strategies.targeted_planning._fetch_per_file_coverage")
    def test_reviser_with_mock_llm(self, mock_cov):
        """With a mock LLM, should produce test tasks."""
        from strategies.targeted_planning import revise_test_tasks

        mock_cov.return_value = [
            {"file": "/app/routes/users.js", "line_pct": 10.0,
             "branch_pct": 5.0, "total_stmts": 100, "covered_stmts": 10}
        ]

        ctx = _MinimalCtx()
        mock_llm = MagicMock()
        mock_backend = MagicMock()
        mock_backend.chat.return_value = '{"reasoning": "test", "tasks": [{"target_url": "/users", "description": "test users page", "actions": [{"type": "click", "target_description": "create user button"}], "reasoning": "low coverage"}]}'
        mock_llm._backend = mock_backend
        mock_llm._call_count = 0

        loop_ctx = MagicMock()
        loop_ctx.llm_service = mock_llm
        ctx._loop_ctx = loop_ctx

        descriptions = {"h1": {"url": "http://localhost:3000/", "description": "Home", "functionality": []}}
        result = revise_test_tasks(ctx, descriptions)

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["description"], "test users page")
        self.assertEqual(len(result[0]["actions"]), 1)
        self.assertEqual(result[0]["actions"][0]["target_description"], "create user button")

    def test_reviser_discards_selector_actions(self):
        from strategies.targeted_planning import _normalize_planned_actions

        self.assertEqual(
            _normalize_planned_actions([{"type": "click", "target": "button#create-user"}]),
            [],
        )
        self.assertEqual(
            _normalize_planned_actions([{"type": "fill", "target_description": "email input", "value": "a@b.test"}]),
            [{"type": "fill", "target_description": "email input", "value": "a@b.test"}],
        )

    def test_task_diversity_caps_similar_route_family(self):
        from strategies.targeted_planning import _select_diverse_planned_tasks

        tasks = [
            {
                "target_url": f"http://localhost:3000/admin/manage/{name}",
                "actions": [{"type": "click", "target_description": f"{name} button"}],
            }
            for name in ("groups", "tags", "users")
        ]

        self.assertEqual(len(_select_diverse_planned_tasks(tasks, per_family_cap=2)), 2)

    def test_task_filter_skips_navigate_only_tasks(self):
        from strategies.targeted_planning import _prepare_targeted_tasks

        tasks = [
            {
                "id": 1,
                "target_url": "http://localhost:3000/admin/upgrade",
                "actions": [{"type": "navigate", "target_url": "/admin/upgrade"}],
            },
            {
                "id": 2,
                "target_url": "http://localhost:3000/settings",
                "actions": [{"type": "fill", "target_description": "site title input", "value": "demo"}],
            },
        ]

        with patch.dict("os.environ", {"ENABLE_TARGETED_TASK_FILTER": "1"}, clear=False), \
             patch("strategies.targeted_planning._log"):
            prepared, filtered = _prepare_targeted_tasks(tasks)

        self.assertEqual([task["id"] for task in prepared], [2])
        self.assertEqual(filtered[0]["reason"], "navigate_only")

    def test_task_filter_skips_one_click_navigation_tasks(self):
        from strategies.targeted_planning import _prepare_targeted_tasks

        tasks = [
            {
                "id": 1,
                "description": "Test navigation to the Categories page",
                "target_url": "http://localhost:3000/",
                "actions": [{"type": "click", "target_description": "Categories"}],
            },
            {
                "id": 2,
                "description": "Test adding a new employee",
                "target_url": "http://localhost:3000/users",
                "actions": [{"type": "click", "target_description": "Add new employee"}],
            },
        ]

        with patch.dict("os.environ", {
            "ENABLE_TARGETED_TASK_FILTER": "1",
            "TARGETED_REJECT_NAV_TASKS": "1",
        }, clear=False), patch("strategies.targeted_planning._log"):
            prepared, filtered = _prepare_targeted_tasks(tasks)

        self.assertEqual([task["id"] for task in prepared], [2])
        self.assertEqual(filtered[0]["reason"], "navigation_click")

    def test_task_filter_skips_navigating_view_click_tasks(self):
        from strategies.targeted_planning import _prepare_targeted_tasks

        tasks = [
            {
                "id": 1,
                "description": "test navigating to team view",
                "target_url": "http://localhost:3000/calendar",
                "actions": [{"type": "click", "target_description": "Team View"}],
                "reasoning": "Navigating to the team view page will explore scheduling.",
            }
        ]

        with patch.dict("os.environ", {
            "ENABLE_TARGETED_TASK_FILTER": "1",
            "TARGETED_REJECT_NAV_TASKS": "1",
        }, clear=False), patch("strategies.targeted_planning._log"):
            prepared, filtered = _prepare_targeted_tasks(tasks)

        self.assertEqual(prepared, [])
        self.assertEqual(filtered[0]["reason"], "navigation_click")

    def test_task_filter_ablation_keeps_navigate_only_tasks(self):
        from strategies.targeted_planning import _prepare_targeted_tasks

        tasks = [{
            "id": 1,
            "target_url": "http://localhost:3000/admin/upgrade",
            "actions": [{"type": "navigate", "target_url": "/admin/upgrade"}],
        }]

        with patch.dict("os.environ", {"ENABLE_TARGETED_TASK_FILTER": "0"}, clear=False):
            prepared, filtered = _prepare_targeted_tasks(tasks)

        self.assertEqual(prepared, tasks)
        self.assertEqual(filtered, [])

    def test_opportunity_scope_filters_unrelated_task_family(self):
        from strategies.targeted_planning import _prepare_targeted_tasks

        ctx = _MinimalCtx()
        ctx.enable_targeted_opportunity_trigger = True
        ctx._targeted_opportunity_latest = {
            "ready": True,
            "current_family": "/audit/email",
        }
        ctx._structured_observer_latest = {
            "url": "http://localhost:3000/audit/email",
            "elements": [{"tag": "button", "text": "Update results"}],
        }
        tasks = [
            {
                "id": 1,
                "target_url": "http://localhost:3000/audit/email",
                "actions": [{"type": "click", "target_description": "update results button"}],
            },
            {
                "id": 2,
                "target_url": "http://localhost:3000/settings/general",
                "actions": [{"type": "click", "target_description": "save settings button"}],
            },
        ]

        with patch.dict("os.environ", {
            "ENABLE_TARGETED_TASK_FILTER": "1",
            "TARGETED_OPPORTUNITY_LOCAL_SCOPE": "1",
        }, clear=False), patch("strategies.targeted_planning._log"):
            prepared, filtered = _prepare_targeted_tasks(tasks, ctx=ctx)

        self.assertEqual([task["id"] for task in prepared], [1])
        self.assertIn("outside_opportunity_family:/audit/email", filtered[0]["reason"])

    def test_opportunity_scope_allows_parent_child_family(self):
        from strategies.targeted_planning import _prepare_targeted_tasks

        ctx = _MinimalCtx()
        ctx.enable_targeted_opportunity_trigger = True
        ctx._targeted_opportunity_latest = {
            "ready": True,
            "current_family": "/admin/manage/privileges",
        }
        ctx._structured_observer_latest = {
            "url": "http://localhost:3000/admin/manage/privileges",
            "elements": [{"tag": "button", "text": "Save privileges"}],
        }
        tasks = [
            {
                "id": 1,
                "target_url": "http://localhost:3000/admin/manage/privileges",
                "actions": [{"type": "click", "target_description": "save privileges button"}],
            }
        ]

        with patch.dict("os.environ", {
            "ENABLE_TARGETED_TASK_FILTER": "1",
            "TARGETED_OPPORTUNITY_LOCAL_SCOPE": "1",
        }, clear=False), patch("strategies.targeted_planning._log"):
            prepared, filtered = _prepare_targeted_tasks(tasks, ctx=ctx)

        self.assertEqual([task["id"] for task in prepared], [1])
        self.assertEqual(filtered, [])


class TestTargetedSimplifier(unittest.TestCase):
    """Test state-map simplification and feature matrix generation."""

    def test_simplify_state_map_deduplicates_sibling_pages(self):
        from strategies.targeted_planning import simplify_state_map

        g = DirectedGraph()
        sn1 = StateNode(ui_hash="h1", url="http://localhost:3000/users/edit/4")
        sn1.elements = [
            InteractiveElement(selector="#name", tag="input", text="Name",
                               element_type="input", semantic_role="PERSON_NAME"),
            InteractiveElement(selector="#save", tag="button", text="Save",
                               element_type="button"),
        ]
        sn2 = StateNode(ui_hash="h2", url="http://localhost:3000/users/edit/5")
        sn2.elements = [
            InteractiveElement(selector="#name", tag="input", text="Name",
                               element_type="input", semantic_role="PERSON_NAME"),
            InteractiveElement(selector="#save", tag="button", text="Save",
                               element_type="button"),
        ]
        sn3 = StateNode(ui_hash="h3", url="http://localhost:3000/reports")
        sn3.elements = [
            InteractiveElement(selector="#export", tag="button", text="Export",
                               element_type="button"),
        ]
        g.add_state(sn1)
        g.add_state(sn2)
        g.add_state(sn3)

        result = simplify_state_map(g)

        self.assertEqual(len(result), 2)
        users_cluster = next(item for item in result if item["page_family"] == "/users/edit")
        self.assertEqual(users_cluster["state_count"], 2)
        self.assertIn("save", users_cluster["action_labels"])

    def test_simplify_state_map_keeps_hash_route_forms_distinct(self):
        from strategies.targeted_planning import simplify_state_map

        g = DirectedGraph()
        g.add_state(StateNode(ui_hash="h1", url="http://localhost:3201/#/admin/user-edit"))
        g.add_state(StateNode(ui_hash="h2", url="http://localhost:3201/#/admin/invitation-edit"))

        result = simplify_state_map(g)

        self.assertEqual({item["page_family"] for item in result}, {
            "/admin/user-edit",
            "/admin/invitation-edit",
        })

    def test_feature_matrix_marks_observed_and_tested_features(self):
        recorder = DataRecorder()
        recorder.set_feature_catalog([
            {
                "feature_id": "cluster_1:1",
                "feature": "Edit user profile",
                "page_family": "/users/edit",
                "representative_url": "http://localhost:3000/users/edit/4",
                "description": "User edit workflow",
            }
        ])
        recorder.record_logic_test_case(
            task_id=1,
            target_url="http://localhost:3000/users/edit/4",
            description="Test edit workflow",
            actions=[{"type": "click", "target": "#save"}],
            result="success",
            source="pre_deep_logic",
            evidence_url="http://localhost:3000/users/edit/4",
        )
        rows = recorder._build_feature_coverage_rows()

        observed = next(row for row in rows if row["feature"] == "Edit user profile")
        self.assertTrue(observed["tested"])
        self.assertIn("pre_deep_logic", observed["test_sources"])


class TestTargetedNavigator(unittest.TestCase):
    """Test navigate_to_target brings the browser to the target."""

    def test_direct_navigation(self):
        """Should navigate directly when no graph path exists."""
        from strategies.targeted_planning import navigate_to_target

        ctx = _MinimalCtx()

        with patch("strategies.targeted_planning._log"), patch("strategies.targeted_planning._track_coverage", create=True), \
             patch("main._track_coverage"):
            result = navigate_to_target(ctx, target_url="http://localhost:3000/users")

        self.assertTrue(result)
        last_cmd = ctx.runtime.browser.last_action
        self.assertEqual(last_cmd.params["url"], "http://localhost:3000/users")

    def test_direct_navigation_skips_cooled_target(self):
        from main import _set_actionability_route_cooldown
        from strategies.targeted_planning import navigate_to_target

        ctx = _MinimalCtx()
        ctx._current_step = 20
        target_url = "http://localhost:3201/#/admin/compulsoryleaves"
        _set_actionability_route_cooldown(
            ctx,
            target_url,
            reason="low_yield_family_no_branch_gain",
            steps=12,
        )

        with patch("strategies.targeted_planning._log"), patch("main._track_coverage"):
            result = navigate_to_target(ctx, target_url=target_url)

        self.assertFalse(result)
        self.assertIsNone(ctx.runtime.browser.last_action)


class TestTargetedExecutor(unittest.TestCase):
    """Test execute_test_task runs actions and reports coverage delta."""

    def test_execute_click_action(self):
        """Should execute click actions and report results."""
        from strategies.targeted_planning import execute_test_task

        ctx = _MinimalCtx()
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.side_effect = [10.0, 10.5]
        ctx.runtime.blackbox_coverage_tracker.current_branch_pct.side_effect = [5.0, 5.2]

        task = {
            "id": 1,
            "description": "Click the button",
            "actions": [{"type": "click", "target": "#btn"}],
        }

        with patch("strategies.targeted_planning._log"), patch("strategies.targeted_planning._track_coverage", create=True), \
             patch("main._track_coverage"):
            result = execute_test_task(ctx, task)

        self.assertTrue(result["success"])
        self.assertEqual(result["actions_taken"], 1)
        self.assertAlmostEqual(result["line_delta"], 0.5, places=2)

    def test_meaningful_change_is_not_counted_as_coverage_productive(self):
        from strategies.targeted_planning import _task_result_progress

        coverage_productive, state_changed, made_progress = _task_result_progress("meaningful_change")

        self.assertFalse(coverage_productive)
        self.assertTrue(state_changed)
        self.assertTrue(made_progress)

    def test_execute_empty_actions(self):
        """Should handle tasks with no actions gracefully."""
        from strategies.targeted_planning import execute_test_task

        ctx = _MinimalCtx()
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.return_value = 10.0
        ctx.runtime.blackbox_coverage_tracker.current_branch_pct.return_value = 5.0

        task = {"id": 2, "description": "Empty", "actions": []}

        with patch("strategies.targeted_planning._log"), patch("strategies.targeted_planning._track_coverage", create=True), \
             patch("main._track_coverage"):
            result = execute_test_task(ctx, task)

        self.assertFalse(result["success"])
        self.assertEqual(result["actions_taken"], 0)

    def test_execute_semantic_action_grounds_live_widget(self):
        from strategies.targeted_planning import execute_test_task

        ctx = _MinimalCtx()
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.side_effect = [10.0, 10.4]
        ctx.runtime.blackbox_coverage_tracker.current_branch_pct.side_effect = [5.0, 5.0]
        task = {
            "id": 3,
            "description": "Save live form",
            "actions": [{"type": "click", "target_description": "save button"}],
        }
        snapshot = {
            "url": "http://localhost:3000/form",
            "elements": [{
                "observer_id": "el_save",
                "selector": "#save",
                "tag": "button",
                "text": "Save",
                "bbox": {"x": 10, "y": 10, "width": 80, "height": 30},
            }],
        }

        with patch("strategies.targeted_planning._capture_task_surface", return_value={
            "url": "http://localhost:3000/form",
            "html": "<button>Save</button>",
            "snapshot": snapshot,
        }), patch("strategies.targeted_planning._log"), patch("main._track_coverage"):
            result = execute_test_task(ctx, task)

        self.assertTrue(result["success"])
        self.assertEqual(result["result"], "coverage_gain")
        self.assertEqual(result["grounded_actions"][0]["target"], "#save")
        self.assertEqual(result["grounded_actions"][0]["grounding"], "widget_matcher")

    def test_execute_semantic_action_reports_unmatched_widget(self):
        from strategies.targeted_planning import execute_test_task

        ctx = _MinimalCtx()
        task = {
            "id": 4,
            "description": "Try absent control",
            "actions": [{"type": "click", "target_description": "publish button"}],
        }

        with patch("strategies.targeted_planning._capture_task_surface", return_value={
            "url": "http://localhost:3000/form",
            "html": "<button>Save</button>",
            "snapshot": {"elements": []},
        }), patch("strategies.targeted_planning._log"):
            result = execute_test_task(ctx, task)

        self.assertFalse(result["success"])
        self.assertEqual(result["result"], "unmatched")
        self.assertEqual(result["actions_taken"], 0)

    def test_execute_semantic_action_rejects_weak_widget_grounding(self):
        from strategies.targeted_planning import execute_test_task

        ctx = _MinimalCtx()
        task = {
            "id": 5,
            "description": "Fill generic date",
            "actions": [{"type": "fill", "target_description": "date input", "value": "2026-05-21"}],
        }
        snapshot = {
            "elements": [{
                "observer_id": "el_date",
                "selector": "#date",
                "tag": "input",
                "placeholder": "Date",
                "bbox": {"x": 10, "y": 10, "width": 80, "height": 30},
            }],
        }

        with patch.dict("os.environ", {"TARGETED_REJECT_WEAK_GROUNDING": "1"}, clear=False), \
             patch("strategies.targeted_planning._capture_task_surface", return_value={
                 "url": "http://localhost:3000/form",
                 "html": "<input placeholder='Date'>",
                 "snapshot": snapshot,
             }), patch("strategies.targeted_planning._log"):
            result = execute_test_task(ctx, task)

        self.assertFalse(result["success"])
        self.assertEqual(result["result"], "unmatched")
        self.assertIn("weak live widget match", result["error"])

    def test_live_task_planner_selects_visible_widget_id(self):
        from strategies.targeted_planning import _plan_live_task_action

        ctx = _MinimalCtx()
        backend = MagicMock()
        backend.chat.return_value = (
            '{"status":"act","reason":"fill the department name",'
            '"action":{"type":"fill","observer_id":"el_name","value":"Coverage Department"}}'
        )
        ctx._loop_ctx = SimpleNamespace(llm_service=SimpleNamespace(_backend=backend, _call_count=0))
        surface = {
            "url": "http://localhost:3000/departments",
            "snapshot": {"elements": [{
                "observer_id": "el_name",
                "selector": "#department-name",
                "tag": "input",
                "placeholder": "Department name",
            }]},
        }

        action, error = _plan_live_task_action(
            ctx,
            {"description": "add a department", "actions": []},
            surface,
            [],
        )

        self.assertEqual(error, "")
        self.assertEqual(action["observer_id"], "el_name")
        self.assertEqual(action["type"], "fill")

    def test_task_widget_inventory_exposes_allowed_actions(self):
        from strategies.targeted_planning import _task_widget_inventory

        widgets = _task_widget_inventory({
            "elements": [
                {
                    "observer_id": "el_button",
                    "selector": "#save",
                    "tag": "button",
                    "type": "submit",
                    "text": "Save",
                },
                {
                    "observer_id": "el_name",
                    "selector": "#name",
                    "tag": "input",
                    "type": "text",
                    "placeholder": "Name",
                },
            ],
        })

        by_id = {widget["observer_id"]: widget for widget in widgets}
        self.assertEqual(by_id["el_button"]["allowed_actions"], ["click"])
        self.assertIn("fill", by_id["el_name"]["allowed_actions"])

    def test_ground_live_observer_action_uses_selected_widget(self):
        from strategies.targeted_planning import _ground_task_action

        ctx = _MinimalCtx()
        surface = {
            "snapshot": {"elements": [{
                "observer_id": "el_name",
                "selector": "#department-name",
                "tag": "input",
                "placeholder": "Department name",
            }]},
        }

        grounded, error = _ground_task_action(
            ctx,
            {"type": "fill", "observer_id": "el_name", "value": "Coverage Department"},
            surface,
        )

        self.assertEqual(error, "")
        self.assertEqual(grounded["target"], "#department-name")
        self.assertEqual(grounded["grounding"], "observer_id")

    def test_execute_live_micro_plan_grounds_observed_widget(self):
        from strategies.targeted_planning import execute_test_task

        ctx = _MinimalCtx()
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.side_effect = [10.0, 10.3]
        ctx.runtime.blackbox_coverage_tracker.current_branch_pct.side_effect = [5.0, 5.0]
        ctx._loop_ctx = SimpleNamespace(llm_service=SimpleNamespace(_backend=MagicMock(), _call_count=0))
        task = {"id": 6, "description": "Fill department name", "actions": []}
        surface = {
            "url": "http://localhost:3000/departments",
            "html": "<input id='department-name'>",
            "snapshot": {"elements": [{
                "observer_id": "el_name",
                "selector": "#department-name",
                "tag": "input",
                "placeholder": "Department name",
                "bbox": {"x": 10, "y": 10, "width": 100, "height": 30},
            }]},
        }

        with patch.dict("os.environ", {"ENABLE_TARGETED_LIVE_MICRO_PLANNER": "1"}, clear=False), \
             patch("strategies.targeted_planning._capture_task_surface", return_value=surface), \
             patch("strategies.targeted_planning._plan_live_task_action", side_effect=[
                 ({"type": "fill", "observer_id": "el_name", "value": "Coverage Department"}, ""),
                 (None, "done"),
             ]), patch("strategies.targeted_planning._log"), patch("main._track_coverage"):
            result = execute_test_task(ctx, task)

        self.assertTrue(result["success"])
        self.assertEqual(result["grounded_actions"][0]["grounding"], "observer_id")
        self.assertEqual(result["grounded_actions"][0]["target"], "#department-name")

    def test_execute_live_micro_plan_repairs_incompatible_widget_action(self):
        from strategies.targeted_planning import execute_test_task

        ctx = _MinimalCtx()
        ctx.runtime.blackbox_coverage_tracker.current_line_pct.side_effect = [10.0, 10.2]
        ctx.runtime.blackbox_coverage_tracker.current_branch_pct.side_effect = [5.0, 5.0]
        ctx._loop_ctx = SimpleNamespace(llm_service=SimpleNamespace(_backend=MagicMock(), _call_count=0))
        task = {"id": 7, "description": "Open request form", "actions": []}
        surface = {
            "url": "http://localhost:3000/timeoff",
            "html": "<button id='book_time_off_btn'>Book Time Off</button>",
            "snapshot": {"elements": [{
                "observer_id": "el_book",
                "selector": "#book_time_off_btn",
                "tag": "button",
                "type": "button",
                "text": "Book Time Off",
                "bbox": {"x": 10, "y": 10, "width": 100, "height": 30},
            }]},
        }

        with patch.dict(
            "os.environ",
            {
                "ENABLE_TARGETED_LIVE_MICRO_PLANNER": "1",
                "ENABLE_TARGETED_MICRO_REPAIR": "1",
                "TARGETED_MICRO_REPAIR_ATTEMPTS": "1",
            },
            clear=False,
        ), patch("strategies.targeted_planning._capture_task_surface", return_value=surface), \
             patch("strategies.targeted_planning._plan_live_task_action", side_effect=[
                 ({"type": "fill", "observer_id": "el_book", "value": "x"}, ""),
                 ({"type": "click", "observer_id": "el_book"}, ""),
                 (None, "done"),
             ]), patch("strategies.targeted_planning._log"), patch("main._track_coverage"):
            result = execute_test_task(ctx, task)

        self.assertTrue(result["success"])
        self.assertEqual(result["live_replans"], 1)
        self.assertEqual(result["failed_groundings"][0]["observer_id"], "el_book")
        self.assertEqual(result["grounded_actions"][0]["type"], "click")
        self.assertEqual(ctx.runtime.browser.last_action.action_name, "click")

    def test_task_outcome_marks_unchanged_surface_no_effect(self):
        from strategies.targeted_planning import _verify_task_outcome

        surface = {
            "url": "http://localhost:3000/form",
            "html": "<form><button>Save</button></form>",
            "snapshot": {
                "elements": [{
                    "tag": "button",
                    "role": "",
                    "type": "submit",
                    "text": "Save",
                    "aria_label": "",
                    "placeholder": "",
                    "name": "",
                }],
            },
        }

        outcome = _verify_task_outcome(
            pre_surface=surface,
            post_surface=surface,
            line_delta=0.0,
            branch_delta=0.0,
            actions_taken=1,
            error_msg="",
            grounding_error=False,
        )

        self.assertFalse(outcome["success"])
        self.assertEqual(outcome["result"], "no_effect")


class TestTargetedPerFileCoverage(unittest.TestCase):
    """Test _fetch_per_file_coverage parses Istanbul data."""

    def test_parse_istanbul_coverage(self):
        """Should calculate per-file coverage from raw Istanbul data."""
        from strategies.targeted_planning import _fetch_per_file_coverage

        mock_raw = {
            "/app/routes/users.js": {
                "s": {"0": 1, "1": 0, "2": 1, "3": 0, "4": 0},  # 2/5 = 40%
                "b": {"0": [1, 0], "1": [0, 0]},  # 1/4 = 25%
            },
            "/app/routes/auth.js": {
                "s": {"0": 1, "1": 1, "2": 1},  # 3/3 = 100%
                "b": {"0": [1, 1]},  # 2/2 = 100%
            },
        }

        ctx = _MinimalCtx()
        mock_collector = MagicMock()
        mock_collector._get_json.return_value = mock_raw
        mock_collector.base_url = "http://localhost:3000"
        mock_collector.object_path = "/coverage/object"
        ctx.runtime.blackbox_coverage_tracker._collector = mock_collector

        result = _fetch_per_file_coverage(ctx)

        self.assertEqual(len(result), 2)
        # Sorted ascending by line_pct → users.js (40%) first
        self.assertIn("users.js", result[0]["file"])
        self.assertAlmostEqual(result[0]["line_pct"], 40.0)
        self.assertAlmostEqual(result[0]["branch_pct"], 25.0)
        # auth.js (100%) last
        self.assertIn("auth.js", result[1]["file"])
        self.assertAlmostEqual(result[1]["line_pct"], 100.0)


class TestTargetedOrchestrator(unittest.TestCase):
    """Test run_targeted_phase orchestrates the targeted planning window."""

    @patch("strategies.targeted_planning.execute_test_task")
    @patch("strategies.targeted_planning.navigate_to_target")
    @patch("strategies.targeted_planning.revise_test_tasks")
    @patch("strategies.targeted_planning.summarize_state_clusters")
    @patch("strategies.targeted_planning.simplify_state_map")
    def test_full_pipeline(self, mock_simplify, mock_summarize, mock_revise, mock_navigate, mock_execute):
        """Full pipeline: summarize → revise → navigate → execute."""
        from strategies.targeted_planning import run_targeted_phase

        mock_simplify.return_value = [{
            "cluster_id": "cluster_1",
            "page_family": "/",
            "representative_url": "http://localhost:3000/",
            "state_hashes": ["h1"],
            "urls": ["http://localhost:3000/"],
            "state_count": 1,
            "form_roles": [],
            "action_labels": [],
            "functionality_hints": [],
            "form_field_count": 0,
            "button_count": 0,
            "link_count": 0,
            "max_elements": 1,
        }]
        mock_summarize.return_value = {"cluster_1": {"url": "http://localhost:3000/", "description": "Home", "functionality": []}}
        mock_revise.return_value = [
            {"id": 1, "target_url": "http://localhost:3000/users", "description": "Test users",
             "actions": [{"type": "click", "target": "#btn"}], "reasoning": "low coverage",
             "target_state_hash": "h2"},
        ]
        mock_navigate.return_value = True
        mock_execute.return_value = {
            "success": True, "actions_taken": 1,
            "line_delta": 1.5, "branch_delta": 0.8, "error": "",
        }

        ctx = _MinimalCtx()
        ctx._targeted_phase = "RULE"
        ctx._targeted_test_tasks = []
        ctx._targeted_state_descriptions = {}
        ctx._targeted_executed_tasks = 0

        with patch("strategies.targeted_planning._log"):
            result = run_targeted_phase(ctx)

        self.assertEqual(result["tasks_generated"], 1)
        self.assertEqual(result["tasks_executed"], 1)
        self.assertAlmostEqual(result["total_line_delta"], 1.5)
        self.assertAlmostEqual(result["total_branch_delta"], 0.8)
        self.assertEqual(ctx._targeted_phase, "RULE")  # should return to RULE

    @patch("strategies.targeted_planning.revise_test_tasks")
    @patch("strategies.targeted_planning.summarize_state_clusters")
    @patch("strategies.targeted_planning.simplify_state_map")
    def test_no_tasks_generated(self, mock_simplify, mock_summarize, mock_revise):
        """When reviser generates no tasks, should exit gracefully."""
        from strategies.targeted_planning import run_targeted_phase

        mock_simplify.return_value = []
        mock_summarize.return_value = {}
        mock_revise.return_value = []

        ctx = _MinimalCtx()
        ctx._targeted_phase = "RULE"
        ctx._targeted_test_tasks = []
        ctx._targeted_state_descriptions = {}
        ctx._targeted_executed_tasks = 0

        with patch("strategies.targeted_planning._log"):
            result = run_targeted_phase(ctx)

        self.assertEqual(result["tasks_generated"], 0)
        self.assertEqual(result["tasks_executed"], 0)

    @patch("strategies.targeted_planning.execute_test_task")
    @patch("strategies.targeted_planning.navigate_to_target")
    @patch("strategies.targeted_planning.revise_test_tasks")
    @patch("strategies.targeted_planning.summarize_state_clusters")
    @patch("strategies.targeted_planning.simplify_state_map")
    @patch("strategies.targeted_planning.time.time")
    def test_budget_limits_task_execution(
        self,
        mock_time,
        mock_simplify,
        mock_summarize,
        mock_revise,
        mock_navigate,
        mock_execute,
    ):
        from strategies.targeted_planning import run_targeted_phase

        mock_simplify.return_value = [{
            "cluster_id": "cluster_1",
            "page_family": "/",
            "representative_url": "http://localhost:3000/",
            "state_hashes": ["h1"],
            "urls": ["http://localhost:3000/"],
            "state_count": 1,
            "form_roles": [],
            "action_labels": [],
            "functionality_hints": [],
            "form_field_count": 0,
            "button_count": 0,
            "link_count": 0,
            "max_elements": 1,
        }]
        mock_summarize.return_value = {"cluster_1": {"url": "http://localhost:3000/", "description": "Home", "functionality": []}}
        mock_revise.return_value = [
            {"id": 1, "target_url": "http://localhost:3000/a", "description": "A", "actions": [{"type": "click", "target": "#a"}]},
            {"id": 2, "target_url": "http://localhost:3000/b", "description": "B", "actions": [{"type": "click", "target": "#b"}]},
        ]
        mock_navigate.return_value = True
        mock_execute.return_value = {
            "success": True, "result": "success", "actions_taken": 1,
            "line_delta": 1.0, "branch_delta": 0.5, "error": "",
        }
        mock_time.side_effect = [0.0, 0.0, 61.0, 61.0, 61.0]

        ctx = _MinimalCtx()

        with patch("strategies.targeted_planning._log"):
            result = run_targeted_phase(ctx, budget_seconds=60)

        self.assertEqual(result["tasks_generated"], 2)
        self.assertEqual(result["tasks_executed"], 1)
        self.assertTrue(result["budget_exhausted"])


class TestPreDeepLogicHook(unittest.TestCase):
    """Test the pre-deep logic stage wrapper in main."""

    @patch("strategies.targeted_tasks.run_targeted_task_window")
    def test_pre_deep_logic_runs_once(self, mock_run_targeted):
        from main import _run_pre_deep_logic_stage

        ctx = _MinimalCtx()
        loop_ctx = MagicMock()
        loop_ctx.llm_service = MagicMock()
        loop_ctx.llm_service._backend = MagicMock()
        ctx._loop_ctx = loop_ctx
        mock_run_targeted.return_value = {
            "tasks_generated": 2,
            "tasks_executed": 1,
            "total_line_delta": 0.4,
            "total_branch_delta": 0.1,
            "simplified_state_count": 3,
        }

        first = _run_pre_deep_logic_stage(ctx, reason="timed_deep_audit")
        second = _run_pre_deep_logic_stage(ctx, reason="timed_deep_audit")

        self.assertEqual(first["tasks_generated"], 2)
        self.assertTrue(second["skipped"])
        self.assertEqual(mock_run_targeted.call_count, 1)

    @patch("strategies.targeted_tasks.run_targeted_task_window")
    def test_pre_deep_logic_zero_task_result_primes_workflow_fallback(self, mock_run_targeted):
        from main import _run_pre_deep_logic_stage

        ctx = _MinimalCtx()
        loop_ctx = MagicMock()
        loop_ctx.llm_service = MagicMock()
        loop_ctx.llm_service._backend = MagicMock()
        ctx._loop_ctx = loop_ctx
        mock_run_targeted.return_value = {
            "tasks_generated": 0,
            "tasks_executed": 0,
            "total_line_delta": 0.0,
            "total_branch_delta": 0.0,
        }

        with patch("aiguide_standalone.main._prime_plateau_workflow_targets", return_value=2) as prime, \
             patch("aiguide_standalone.main._run_deterministic_history_rescue") as rescue, \
             patch("main._log"):
            result = _run_pre_deep_logic_stage(ctx, reason="timed_targeted_logic")

        self.assertEqual(result["tasks_generated"], 0)
        self.assertEqual(result["fallback_injected"], 2)
        self.assertEqual(result["fallback_reason"], "timed_targeted_logic:no_tasks")
        prime.assert_called_once()
        rescue.assert_not_called()

    @patch("strategies.targeted_tasks.run_targeted_task_window")
    def test_pre_deep_logic_zero_coverage_tasks_preserve_workflow_fallback(self, mock_run_targeted):
        from main import _run_pre_deep_logic_stage

        ctx = _MinimalCtx()
        loop_ctx = MagicMock()
        loop_ctx.llm_service = MagicMock()
        loop_ctx.llm_service._backend = MagicMock()
        ctx._loop_ctx = loop_ctx
        mock_run_targeted.return_value = {
            "tasks_generated": 2,
            "tasks_executed": 2,
            "tasks_productive": 0,
            "tasks_state_changed": 2,
            "total_line_delta": 0.0,
            "total_branch_delta": 0.0,
        }

        with patch("aiguide_standalone.main._prime_plateau_workflow_targets", return_value=3) as prime, \
             patch("aiguide_standalone.main._run_deterministic_history_rescue", return_value={"injected": 2}) as rescue, \
             patch("main._log"):
            result = _run_pre_deep_logic_stage(ctx, reason="opportunity_targeted_logic:10.0")

        self.assertEqual(result["tasks_generated"], 2)
        self.assertEqual(result["tasks_state_changed"], 2)
        self.assertEqual(result["fallback_plateau_injected"], 3)
        self.assertEqual(result["fallback_history_injected"], 2)
        self.assertEqual(result["fallback_injected"], 5)
        self.assertEqual(
            result["fallback_reason"],
            "opportunity_targeted_logic:10.0:no_coverage_gain",
        )
        prime.assert_called_once()
        rescue.assert_called_once()

    def test_pre_deep_logic_without_llm_uses_workflow_fallback(self):
        from main import _run_pre_deep_logic_stage

        ctx = _MinimalCtx()
        ctx._loop_ctx = None

        with patch("aiguide_standalone.main._prime_plateau_workflow_targets", return_value=1) as prime, \
             patch("aiguide_standalone.main._run_deterministic_history_rescue") as rescue, \
             patch("main._log"):
            result = _run_pre_deep_logic_stage(ctx, reason="timed_targeted_logic")

        self.assertTrue(result["llm_unavailable"])
        self.assertFalse(result["skipped"])
        self.assertEqual(result["fallback_injected"], 1)
        prime.assert_called_once()
        rescue.assert_not_called()

    def test_online_attention_audit_trigger_fires_on_stall(self):
        from main import _online_attention_audit_trigger

        ctx = _MinimalCtx()
        ctx.enable_online_attention_audit = True
        ctx._current_step = 24
        ctx._coverage_stall_count = 25
        loop_ctx = MagicMock()
        loop_ctx.llm_service = MagicMock()
        loop_ctx.llm_service._backend = MagicMock()
        ctx._loop_ctx = loop_ctx

        trigger = _online_attention_audit_trigger(
            ctx,
            elapsed_seconds=240.0,
            unique_urls=12,
            raw_states=48,
        )

        self.assertEqual(trigger["step"], 24)
        self.assertIn("coverage_stall", trigger["reasons"])

    def test_online_attention_audit_trigger_fires_on_recent_mutation_evidence(self):
        from main import _online_attention_audit_trigger

        ctx = _MinimalCtx()
        ctx.enable_online_attention_audit = True
        ctx._current_step = 30
        ctx._coverage_stall_count = 0
        ctx._online_attention_audit_last = {"step": 18, "elapsed_seconds": 180.0, "unique_urls": 8, "raw_states": 32}
        loop_ctx = MagicMock()
        loop_ctx.llm_service = MagicMock()
        loop_ctx.llm_service._backend = MagicMock()
        ctx._loop_ctx = loop_ctx

        trigger = _online_attention_audit_trigger(
            ctx,
            elapsed_seconds=210.0,
            unique_urls=9,
            raw_states=33,
            mutation_signal_count=2,
            recent_change_count=1,
        )

        self.assertEqual(trigger["step"], 30)
        self.assertIn("mutation_evidence", trigger["reasons"])
        self.assertEqual(trigger["mutation_signal_count"], 2)
        self.assertEqual(trigger["recent_change_count"], 1)

    def test_online_attention_collect_candidates_includes_mutation_revisits(self):
        from main import _online_attention_collect_candidates

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3000"
        ctx._current_step = 40
        created_url = "http://localhost:3000/products/19"
        blocked_url = "http://localhost:3000/products/19/edit"
        todo_url = "http://localhost:3000/products"
        ctx._visited_links = {created_url, blocked_url, todo_url}
        ctx._created_object_contexts = [
            {
                "status": "active",
                "created_step": 36,
                "updated_step": 38,
                "until_step": 52,
                "object_url": created_url,
                "object_kind": "product",
                "source_url": "http://localhost:3000/products/new",
                "label_key": "create_product",
            }
        ]
        ctx._created_object_context_fallback_targets = {
            blocked_url: {
                "created_step": 38,
                "until_step": 52,
                "object_url": created_url,
                "object_kind": "product",
                "source": "created_object_followup",
                "score": 7.0,
            }
        }
        ctx._workflow_todos = [
            {
                "status": "queued",
                "target_url": todo_url,
                "target_route": "/products",
                "reason": "workflow_prerequisite",
                "verification": "prerequisite_route_reached",
                "created_step": 37,
                "updated_step": 39,
            }
        ]
        ctx._workflow_prerequisite_followup_windows = [
            {
                "blocked_url": blocked_url,
                "blocked_family": "/products/:id/edit",
                "reason": "need created product before edit",
                "created_step": 38,
                "updated_step": 39,
                "until_step": 54,
            }
        ]

        recent_mutations = {
            "created_object_contexts": [
                {
                    "url": created_url,
                    "family": "/products/:id",
                    "object_kind": "product",
                }
            ],
            "created_object_fallback_targets": [
                {
                    "url": blocked_url,
                    "family": "/products/:id/edit",
                    "object_kind": "product",
                }
            ],
            "workflow_todos": [
                {
                    "url": todo_url,
                    "family": "/products",
                    "reason": "workflow_prerequisite",
                }
            ],
            "prerequisite_followup_windows": [
                {
                    "url": blocked_url,
                    "family": "/products/:id/edit",
                    "reason": "need created product before edit",
                }
            ],
            "mutation_signal_count": 4,
            "recent_change_count": 4,
        }

        candidates = _online_attention_collect_candidates(
            ctx,
            current_url="http://localhost:3000/dashboard",
            structured_snapshot={"url": "http://localhost:3000/dashboard", "elements": []},
            graph_context={},
            recent_mutations=recent_mutations,
        )

        urls = {item["url"]: item for item in candidates["urls"]}
        self.assertIn(created_url, urls)
        self.assertIn(blocked_url, urls)
        self.assertIn(todo_url, urls)
        self.assertTrue(urls[created_url]["mutation_signal"])
        self.assertEqual(urls[created_url]["source"], "created_object_context")
        self.assertEqual(urls[blocked_url]["source"], "prerequisite_followup_window")

        families = {item["family"]: item for item in candidates["families"]}
        self.assertIn("/products/:id/edit", families)
        self.assertTrue(families["/products/:id/edit"]["mutation_signal"])

    def test_online_attention_collect_candidates_prefers_novel_edge_over_repeated_family(self):
        from main import _online_attention_collect_candidates

        ctx = _MinimalCtx()
        ctx.aut_url = "http://localhost:3000"
        ctx._current_step = 80
        repeated_url = "http://localhost:3000/reports/allowancebytime"
        fresh_url = "http://localhost:3000/calendar/teamview"
        ctx._visited_links = {repeated_url}
        ctx._online_attention_audit_history = [
            {
                "trigger": {"reasons": ["time"]},
                "boost_urls": [{"url": repeated_url}],
                "boost_families": [{"family": "/reports"}],
                "deprioritize_families": [],
            },
            {
                "trigger": {"reasons": ["time"]},
                "boost_urls": [{"url": repeated_url}],
                "boost_families": [{"family": "/reports"}],
                "deprioritize_families": [],
            },
            {
                "trigger": {"reasons": ["time"]},
                "boost_urls": [{"url": repeated_url}],
                "boost_families": [{"family": "/reports"}],
                "deprioritize_families": [],
            },
        ]

        candidates = _online_attention_collect_candidates(
            ctx,
            current_url="http://localhost:3000/reports",
            structured_snapshot={
                "url": "http://localhost:3000/reports",
                "elements": [
                    {"href": repeated_url, "text": "Allowance by time", "tag": "a"},
                    {"href": fresh_url, "text": "Team view", "tag": "a"},
                ],
            },
            graph_context={},
            recent_mutations={"mutation_signal_count": 0, "recent_change_count": 0},
        )

        urls = candidates["urls"]
        self.assertGreaterEqual(len(urls), 2)
        self.assertEqual(urls[0]["url"], fresh_url)
        self.assertGreater(urls[0]["attention_adjusted_rank"], urls[1]["attention_adjusted_rank"])

    def test_online_attention_adjustments_queue_url_and_focus_family(self):
        from main import _apply_online_attention_adjustments, _similarity_route_family_key

        ctx = _MinimalCtx()
        ctx._current_step = 40
        ctx._online_attention_audit_boost_steps = 24
        ctx._online_attention_audit_penalty_steps = 20
        ctx._online_attention_audit_current_family_focus_steps = 6
        ctx._online_attention_audit_max_url_boosts = 3
        ctx._online_attention_audit_max_family_adjustments = 2

        trigger = {"step": 40, "elapsed_seconds": 300.0, "unique_urls": 14, "raw_states": 60, "reasons": ["time"]}
        current_url = "http://localhost:3000/users/edit/7/absences"
        current_family = _similarity_route_family_key(current_url)
        allowed_urls = {
            "http://localhost:3000/calendar/teamview": {
                "url": "http://localhost:3000/calendar/teamview",
                "family": "/calendar/teamview",
            }
        }
        allowed_families = {
            current_family: {
                "family": current_family,
                "rep_url": current_url,
            },
            "/settings/general": {
                "family": "/settings/general",
                "rep_url": "http://localhost:3000/settings/general",
            },
        }
        plan = {
            "summary": "Prefer the visible team-view edge, keep the current absence family hot, and let settings wait.",
            "boost_urls": [
                {"url": "http://localhost:3000/calendar/teamview", "reason": "visible overlooked navigation edge"},
            ],
            "boost_families": [
                {"family": current_family, "reason": "current page still has local action controls"},
            ],
            "deprioritize_families": [
                {"family": "/settings/general", "reason": "settings is lower-value for now"},
            ],
        }

        with patch("aiguide_standalone.main._clear_actionability_route_pressure"), \
             patch("aiguide_standalone.main._clear_similarity_route_pressure"):
            event = _apply_online_attention_adjustments(
                ctx,
                plan=plan,
                trigger=trigger,
                current_url=current_url,
                allowed_urls=allowed_urls,
                allowed_families=allowed_families,
            )

        self.assertEqual(event["queued_urls"], ["http://localhost:3000/calendar/teamview"])
        self.assertIn("http://localhost:3000/calendar/teamview", list(ctx._bfs_tier1))
        self.assertIn(current_url, list(ctx._bfs_tier1))
        self.assertEqual(ctx._family_local_focus["family"], current_family)
        self.assertIn("/settings/general", ctx._online_attention_family_penalties)

    def test_online_attention_adjustments_decay_repeated_family_boost(self):
        from main import _apply_online_attention_adjustments

        ctx = _MinimalCtx()
        ctx._current_step = 50
        ctx._online_attention_audit_history = [
            {
                "trigger": {"reasons": ["time"]},
                "boost_urls": [],
                "boost_families": [{"family": "/reports"}],
                "deprioritize_families": [],
            },
            {
                "trigger": {"reasons": ["time"]},
                "boost_urls": [],
                "boost_families": [{"family": "/reports"}],
                "deprioritize_families": [],
            },
            {
                "trigger": {"reasons": ["time"]},
                "boost_urls": [],
                "boost_families": [{"family": "/reports"}],
                "deprioritize_families": [],
            },
        ]

        event = _apply_online_attention_adjustments(
            ctx,
            plan={
                "summary": "reports again",
                "boost_urls": [],
                "boost_families": [{"family": "/reports", "reason": "still interesting"}],
                "deprioritize_families": [],
            },
            trigger={"step": 50, "elapsed_seconds": 400.0, "unique_urls": 20, "raw_states": 40, "reasons": ["time"]},
            current_url="http://localhost:3000/settings/general",
            allowed_urls={},
            allowed_families={
                "/reports": {"family": "/reports", "rep_url": "http://localhost:3000/reports"}
            },
        )

        self.assertEqual(len(event["boost_families"]), 1)
        self.assertGreater(event["boost_families"][0]["repeat_decay"], 0.0)
        self.assertLess(event["boost_families"][0]["bonus"], 2.5)

    def test_timed_logic_window_runs_without_deep_audit_reserve(self):
        from main import _timed_pre_deep_logic_budget

        ctx = _MinimalCtx()
        ctx.enable_deep_audit = False
        ctx.enable_deep_audit_v2 = False
        ctx.enable_depth_probe_tool = False
        ctx._pre_deep_logic_budget = 600

        self.assertEqual(
            _timed_pre_deep_logic_budget(ctx, remaining_seconds=601),
            0,
        )
        self.assertEqual(
            _timed_pre_deep_logic_budget(ctx, remaining_seconds=540),
            540,
        )

    def test_opportunity_logic_scores_live_workflow_widgets(self):
        from main import _opportunity_pre_deep_logic_budget

        ctx = _MinimalCtx()
        ctx.enable_pre_deep_logic = True
        ctx.enable_targeted_opportunity_trigger = True
        ctx._pre_deep_logic_executed = False
        ctx._pre_deep_logic_budget = 600
        ctx._targeted_opportunity_budget = 120
        ctx._targeted_opportunity_min_score = 5.0
        ctx._targeted_opportunity_min_step = 10
        ctx._current_step = 14
        ctx._coverage_stall_count = 2
        ctx._has_authenticated = True
        perception = SimpleNamespace(has_login_form=False)
        snapshot = {
            "elements": [
                {"tag": "input", "type": "text", "placeholder": "Employee name"},
                {"tag": "select", "type": "", "name": "leave_type"},
                {"tag": "button", "type": "submit", "text": "Create absence"},
            ]
        }
        graph = {
            "current_family": "/calendar",
            "loop_risk": "low",
            "frontier_hints": [{"family": "/users"}],
            "productive_families": [{"family": "/settings"}],
            "pending_plan": [{"goal": "submit_form"}],
        }

        budget = _opportunity_pre_deep_logic_budget(
            ctx,
            perception,
            remaining_seconds=900,
            structured_snapshot=snapshot,
            graph_context=graph,
        )

        self.assertEqual(budget, 120)
        self.assertTrue(ctx._targeted_opportunity_latest["ready"])
        self.assertGreaterEqual(ctx._targeted_opportunity_latest["score"], 5.0)

    def test_opportunity_gate_rejects_nav_only_page(self):
        from main import _targeted_opportunity_score

        ctx = _MinimalCtx()
        ctx._targeted_opportunity_min_score = 1.0
        ctx._targeted_opportunity_workflow_gate = True
        ctx._coverage_stall_count = 4
        perception = SimpleNamespace(has_login_form=False)
        snapshot = {
            "elements": [
                {"tag": "a", "href": "/categories", "text": "Categories"},
                {"tag": "a", "href": "/recent", "text": "Recent"},
                {"tag": "a", "href": "/tags", "text": "Tags"},
                {"tag": "a", "href": "/users", "text": "Users"},
            ]
        }
        graph = {
            "current_family": "/",
            "loop_risk": "low",
            "frontier_hints": [{"family": "/categories"}],
            "productive_families": [{"family": "/recent"}],
            "pending_plan": [{"goal": "submit_form"}],
        }

        result = _targeted_opportunity_score(
            ctx,
            perception,
            structured_snapshot=snapshot,
            graph_context=graph,
        )

        self.assertFalse(result["ready"])
        self.assertEqual(result["reason"], "no_workflow_anchor")
        self.assertFalse(result["workflow_ready"])

    def test_opportunity_gate_penalizes_nav_dominant_page_without_visible_form(self):
        from main import _targeted_opportunity_score

        ctx = _MinimalCtx()
        ctx._targeted_opportunity_min_score = 5.0
        ctx._targeted_opportunity_workflow_gate = True
        ctx._coverage_stall_count = 0
        perception = SimpleNamespace(has_login_form=False)
        snapshot = {
            "elements": [
                *[
                    {"tag": "a", "href": f"/nav-{i}", "text": f"Nav {i}"}
                    for i in range(10)
                ],
                {"tag": "button", "type": "button", "text": "New absence"},
            ]
        }
        graph = {
            "current_family": "/calendar",
            "loop_risk": "low",
            "frontier_hints": [{"family": "/users"}],
            "productive_families": [{"family": "/settings"}],
            "pending_plan": [{"goal": "submit_form"}],
        }

        result = _targeted_opportunity_score(
            ctx,
            perception,
            structured_snapshot=snapshot,
            graph_context=graph,
        )

        self.assertFalse(result["ready"])
        self.assertEqual(result["breakdown"]["nav_dominant_no_visible_form"], -1.0)

    def test_opportunity_mode_disables_timed_fallback_by_default(self):
        from main import _timed_pre_deep_logic_budget

        ctx = _MinimalCtx()
        ctx.enable_deep_audit = False
        ctx.enable_deep_audit_v2 = False
        ctx.enable_depth_probe_tool = False
        ctx.enable_targeted_opportunity_trigger = True
        ctx._targeted_opportunity_timed_fallback = False
        ctx._pre_deep_logic_budget = 600

        self.assertEqual(
            _timed_pre_deep_logic_budget(ctx, remaining_seconds=540),
            0,
        )

    def test_timed_logic_window_preserves_deep_audit_reserve(self):
        from main import _timed_pre_deep_logic_budget

        ctx = _MinimalCtx()
        ctx.enable_deep_audit = True
        ctx.enable_deep_audit_v2 = False
        ctx.enable_depth_probe_tool = False
        ctx._pre_deep_logic_budget = 600
        ctx._deep_audit_budget = 300

        self.assertEqual(
            _timed_pre_deep_logic_budget(ctx, remaining_seconds=850),
            550,
        )
        self.assertEqual(
            _timed_pre_deep_logic_budget(ctx, remaining_seconds=300),
            0,
        )


class TestVerifiedProbeVisibility(unittest.TestCase):
    def test_probe_skips_link_missing_from_visible_observer_links(self):
        from main import _verified_probe_pick_candidate

        ctx = _MinimalCtx()
        ctx._current_step = 20
        ctx._verified_probe_cooldowns = {}
        ctx._verified_probe_family_calls = {}
        ctx._verified_probe_max_per_family = 1
        ctx._verified_probe_pattern_memory = {}
        ctx._verified_probe_adaptive_candidate_scoring = True
        ctx._structured_observer_latest = {
            "elements": [
                {
                    "tag": "a",
                    "href": "http://localhost:3000/calendar",
                    "selector": "a[href='/calendar']",
                }
            ]
        }
        perception = SimpleNamespace(
            url="http://localhost:3000/users/add",
            links=[
                _FakeLink("/settings/departments/", "Departments"),
                _FakeLink("/calendar", "Calendar"),
            ],
            form_fields=[],
        )

        candidate = _verified_probe_pick_candidate(ctx, perception)

        self.assertIsNotNone(candidate)
        self.assertEqual(candidate["href"], "/calendar")

    def test_probe_prefers_structured_control_over_generic_button_selector(self):
        from main import _verified_probe_pick_candidate

        ctx = _MinimalCtx()
        ctx._current_step = 20
        ctx._verified_probe_cooldowns = {}
        ctx._verified_probe_family_calls = {}
        ctx._verified_probe_max_per_family = 1
        ctx._verified_probe_pattern_memory = {}
        ctx._verified_probe_adaptive_candidate_scoring = True
        ctx._structured_observer_latest = {
            "url": "http://localhost:3000/users/add",
            "elements": [
                {
                    "tag": "button",
                    "type": "submit",
                    "selector": "#save-user",
                    "text": "Save",
                }
            ],
        }
        perception = SimpleNamespace(
            url="http://localhost:3000/users/add",
            links=[],
            form_fields=[
                SimpleNamespace(
                    selector='button[type="button"]',
                    name="Save",
                    label="Save",
                    placeholder="",
                    semantic_role="",
                    field_type="button",
                )
            ],
        )

        candidate = _verified_probe_pick_candidate(ctx, perception)

        self.assertIsNotNone(candidate)
        self.assertEqual(candidate["selector"], "#save-user")
        self.assertEqual(candidate["source"], "structured_observer")

    def test_probe_pattern_cooldown_blocks_same_control_in_another_family(self):
        from main import _verified_probe_pattern_key, _verified_probe_pick_candidate

        ctx = _MinimalCtx()
        ctx._current_step = 20
        ctx._verified_probe_cooldowns = {}
        ctx._verified_probe_family_calls = {}
        ctx._verified_probe_max_per_family = 1
        ctx._verified_probe_pattern_memory = {}
        ctx._verified_probe_pattern_cooldowns = {}
        ctx._verified_probe_pattern_cooldown = False
        ctx._verified_probe_adaptive_candidate_scoring = True
        ctx._structured_observer_latest = {
            "url": "http://localhost:3000/calendar",
            "elements": [
                {"tag": "button", "type": "button", "selector": "#book_time_off_btn", "text": "New absence"}
            ],
        }
        perception = SimpleNamespace(url="http://localhost:3000/calendar", links=[], form_fields=[])
        candidate = _verified_probe_pick_candidate(ctx, perception)
        self.assertIsNotNone(candidate)

        ctx._verified_probe_pattern_cooldown = True
        ctx._verified_probe_pattern_cooldowns[_verified_probe_pattern_key(candidate)] = {"until_step": 80}
        ctx._structured_observer_latest["url"] = "http://localhost:3000/reports/allowancebytime"
        perception.url = "http://localhost:3000/reports/allowancebytime"

        self.assertIsNone(_verified_probe_pick_candidate(ctx, perception))

    def test_low_gain_pattern_memory_is_ablatable(self):
        from main import _verified_probe_remember_low_gain_pattern

        candidate = {"source": "structured_observer", "selector": "#book_time_off_btn", "label": "New absence", "family": "/calendar"}
        ctx = _MinimalCtx()
        ctx._current_step = 30
        ctx._verified_probe_failure_cooldown_steps = 120
        ctx._verified_probe_pattern_cooldowns = {}
        ctx._verified_probe_pattern_cooldown = True

        self.assertTrue(_verified_probe_remember_low_gain_pattern(ctx, candidate, micro_gain=0.0, min_useful_gain=0.25))
        self.assertEqual(next(iter(ctx._verified_probe_pattern_cooldowns.values()))["until_step"], 150)

        ctx._verified_probe_pattern_cooldown = False
        ctx._verified_probe_pattern_cooldowns = {}
        self.assertFalse(_verified_probe_remember_low_gain_pattern(ctx, candidate, micro_gain=0.0, min_useful_gain=0.25))
        self.assertEqual(ctx._verified_probe_pattern_cooldowns, {})


class TestBuildSTGSummary(unittest.TestCase):
    """Test _build_stg_summary produces a readable graph summary."""

    def test_builds_summary_with_states_and_edges(self):
        from strategies.targeted_planning import _build_stg_summary

        g = DirectedGraph()
        sn1 = StateNode(ui_hash="h1", url="http://localhost:3000/login")
        sn1.elements = [
            InteractiveElement(selector="#email", tag="input", text="Email",
                               element_type="input", interacted=True),
        ]
        sn2 = StateNode(ui_hash="h2", url="http://localhost:3000/dashboard")

        g.add_state(sn1)
        g.add_state(sn2)
        g.add_transition("h1", "h2", NavigationEdge(action_type="submit", target_locator="#btn"))

        summary = _build_stg_summary(g)

        self.assertIn("States (2)", summary)
        self.assertIn("/login", summary)
        self.assertIn("/dashboard", summary)
        self.assertIn("Transitions", summary)


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# 4-Tier BFS Priority Tests
# ---------------------------------------------------------------------------

class TestTierClassification(unittest.TestCase):
    """Test classify_link_tier returns correct tier for various link types."""

    def test_navigation_links_are_tier1(self):
        from core.classifiers import classify_link_tier
        self.assertEqual(classify_link_tier("Dashboard", "/dashboard"), 1)
        self.assertEqual(classify_link_tier("Users", "/users"), 1)
        self.assertEqual(classify_link_tier("About", "/about"), 1)

    def test_create_register_links_are_tier2(self):
        from core.classifiers import classify_link_tier
        self.assertEqual(classify_link_tier("Sign Up", "/register"), 2)
        self.assertEqual(classify_link_tier("Register", "/signup"), 2)
        self.assertEqual(classify_link_tier("Create Account", "/create-account"), 2)
        self.assertEqual(classify_link_tier("Add User", "/admin/users/new"), 2)
        self.assertEqual(classify_link_tier("New Item", "/items/new"), 2)

    def test_login_links_are_tier3(self):
        from core.classifiers import classify_link_tier
        self.assertEqual(classify_link_tier("Log In", "/login"), 3)
        self.assertEqual(classify_link_tier("Sign In", "/signin"), 3)
        self.assertEqual(classify_link_tier("Authenticate", "/auth"), 3)

    def test_delete_links_are_tier4(self):
        from core.classifiers import classify_link_tier
        self.assertEqual(classify_link_tier("Delete Account", "/delete"), 4)
        self.assertEqual(classify_link_tier("Remove", "/remove"), 4)


class TestTieredBFSDequeue(unittest.TestCase):
    """Test _bfs_dequeue respects tier priority: T1 → T2 → T3."""

    def test_dequeues_tier1_first(self):
        from strategies.exploration import _bfs_dequeue
        ctx = _MinimalCtx()
        ctx._bfs_tier3.append("http://localhost:3000/login")
        ctx._bfs_tier2.append("http://localhost:3000/register")
        ctx._bfs_tier1.append("http://localhost:3000/about")

        url = _bfs_dequeue(ctx)
        self.assertEqual(url, "http://localhost:3000/about")

    def test_falls_to_tier2_when_tier1_empty(self):
        from strategies.exploration import _bfs_dequeue
        ctx = _MinimalCtx()
        ctx._bfs_tier2.append("http://localhost:3000/register")
        ctx._bfs_tier3.append("http://localhost:3000/login")

        url = _bfs_dequeue(ctx)
        self.assertEqual(url, "http://localhost:3000/register")

    def test_falls_to_tier3_when_others_empty(self):
        from strategies.exploration import _bfs_dequeue
        ctx = _MinimalCtx()
        ctx._bfs_tier3.append("http://localhost:3000/login")

        url = _bfs_dequeue(ctx)
        self.assertEqual(url, "http://localhost:3000/login")

    def test_returns_none_when_all_empty(self):
        from strategies.exploration import _bfs_dequeue
        ctx = _MinimalCtx()

        url = _bfs_dequeue(ctx)
        self.assertIsNone(url)

    def test_skips_visited_urls(self):
        from strategies.exploration import _bfs_dequeue
        ctx = _MinimalCtx()
        ctx._visited_links.add("http://localhost:3000/about")
        ctx._bfs_tier1.append("http://localhost:3000/about")
        ctx._bfs_tier1.append("http://localhost:3000/help")

        url = _bfs_dequeue(ctx)
        self.assertEqual(url, "http://localhost:3000/help")

    def test_skips_actionability_cooled_family(self):
        from strategies.exploration import _bfs_dequeue
        ctx = _MinimalCtx()
        ctx._current_step = 10
        ctx._actionability_family_cooldowns["/users"] = {
            "until_step": 20,
            "reason": "low_actionability_no_branch_gain",
        }
        ctx._bfs_tier1.append("http://localhost:3000/users?section=online")
        ctx._bfs_tier1.append("http://localhost:3000/admin/settings")

        url = _bfs_dequeue(ctx)
        self.assertEqual(url, "http://localhost:3000/admin/settings")

    def test_dequeue_ignores_focused_family_for_daily_bfs_order(self):
        from strategies.exploration import _bfs_dequeue
        ctx = _MinimalCtx()
        ctx._family_local_focus = {"family": "/admin/settings", "until_step": 99, "reason": "yielding"}
        ctx._current_step = 10
        ctx._bfs_tier1.append("http://localhost:3000/users")
        ctx._bfs_tier2.append("http://localhost:3000/admin/settings/post")

        url = _bfs_dequeue(ctx)
        self.assertEqual(url, "http://localhost:3000/users")


class TestHigherTiersPending(unittest.TestCase):
    """Test _bfs_higher_tiers_pending checks subordinate tiers."""

    def test_no_tiers_pending(self):
        from strategies.exploration import _bfs_higher_tiers_pending
        ctx = _MinimalCtx()
        self.assertFalse(_bfs_higher_tiers_pending(ctx, than_tier=3))

    def test_tier1_pending(self):
        from strategies.exploration import _bfs_higher_tiers_pending
        ctx = _MinimalCtx()
        ctx._bfs_tier1.append("http://localhost:3000/about")
        self.assertTrue(_bfs_higher_tiers_pending(ctx, than_tier=3))

    def test_tier2_pending(self):
        from strategies.exploration import _bfs_higher_tiers_pending
        ctx = _MinimalCtx()
        ctx._bfs_tier2.append("http://localhost:3000/register")
        self.assertTrue(_bfs_higher_tiers_pending(ctx, than_tier=3))

    def test_only_tier3_not_higher(self):
        from strategies.exploration import _bfs_higher_tiers_pending
        ctx = _MinimalCtx()
        ctx._bfs_tier3.append("http://localhost:3000/login")
        self.assertFalse(_bfs_higher_tiers_pending(ctx, than_tier=3))


class TestBFSEnqueueTier(unittest.TestCase):
    """Test that BFS enqueue places URLs into the correct tiered queue."""

    def _call(self, ctx, perception, state=None):
        if state is None:
            state = {"url": perception.url, "html": "<html></html>"}
        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._think"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan"):
            from strategies.exploration import _handle_exploration
            return _handle_exploration(ctx, perception, state)

    def test_login_link_enqueued_as_tier3(self):
        """A 'Log In' link should be enqueued in tier3."""
        ctx = _MinimalCtx()
        links = [
            _FakeLink("/about", "About Us"),
            _FakeLink("/login", "Log In"),
        ]
        p = _FakePerception("http://localhost:3000/", links)
        result = self._call(ctx, p)
        self.assertEqual(result, "CONTINUE")
        # /about → Tier 1 (dequeued immediately); /login → Tier 3 (deferred)
        self.assertEqual(len(ctx._bfs_tier3), 1)
        self.assertIn("http://localhost:3000/login", ctx._bfs_tier3)

    def test_register_link_enqueued_as_tier2(self):
        """A 'Sign Up' link should be enqueued in tier2."""
        ctx = _MinimalCtx()
        links = [
            _FakeLink("/signup", "Sign Up"),
        ]
        p = _FakePerception("http://localhost:3000/", links)
        result = self._call(ctx, p)
        self.assertEqual(result, "CONTINUE")
        # /signup → Tier 2, dequeued (only URL), 0 remaining
        self.assertEqual(len(ctx._bfs_tier2), 0)

    def test_low_actionability_link_is_demoted(self):
        """Low-actionability query/list siblings should not stay in tier1."""
        from strategies.exploration import _bfs_enqueue

        ctx = _MinimalCtx()
        _bfs_enqueue(ctx, "http://localhost:3000/users?section=online", 1)

        self.assertEqual(len(ctx._bfs_tier1), 0)
        self.assertEqual(list(ctx._bfs_tier2), ["http://localhost:3000/users?section=online"])

    def test_deep_family_url_is_not_promoted_by_family_mode(self):
        """Family mode should not directly promote BFS tier anymore."""
        from strategies.exploration import _bfs_enqueue

        ctx = _MinimalCtx()
        ctx._family_local_modes["/admin/settings"] = {"mode": "deep", "reason": "yielding"}
        _bfs_enqueue(ctx, "http://localhost:3000/admin/settings/post", 2)

        self.assertEqual(list(ctx._bfs_tier2), ["http://localhost:3000/admin/settings/post"])

    def test_broad_family_url_is_not_demoted_by_family_mode(self):
        """Family mode should not directly demote BFS tier anymore."""
        from strategies.exploration import _bfs_enqueue

        ctx = _MinimalCtx()
        ctx._family_local_modes["/user/list"] = {"mode": "broad", "reason": "pseudo"}
        _bfs_enqueue(ctx, "http://localhost:3000/user/list?section=followers", 1)

        self.assertEqual(list(ctx._bfs_tier2), ["http://localhost:3000/user/list?section=followers"])


class TestSiteMapUpdate(unittest.TestCase):
    def test_revisiting_same_state_preserves_registered_elements(self):
        from main import _update_site_map

        ctx = _MinimalCtx()
        ctx.last_state_hash = None
        state = {"url": "http://localhost:3000/boards/1", "html": "<html></html>"}
        perception = SimpleNamespace(
            url=state["url"],
            has_login_form=False,
            has_register_form=False,
            page_type=SimpleNamespace(value="CONTENT_PAGE"),
        )
        parsed_state = StateNode(ui_hash="h-boards", url=state["url"])

        with patch("main.DOMParser.parse", return_value=parsed_state), patch("main._log"):
            _update_site_map(ctx, state, perception)

        ctx.runtime.site_map.register_elements(
            "h-boards",
            [InteractiveElement(selector="#create-board", tag="button", text="Create Board")],
        )

        revisit_state = StateNode(ui_hash="h-boards", url="http://localhost:3000/boards/1?filter=all")
        with patch("main.DOMParser.parse", return_value=revisit_state), patch("main._log"):
            _update_site_map(ctx, state, perception)

        stored = ctx.runtime.site_map.states["h-boards"]
        self.assertEqual([el.selector for el in stored.elements], ["#create-board"])
        self.assertEqual(stored.url, "http://localhost:3000/boards/1?filter=all")


class TestBlankRenderDetection(unittest.TestCase):
    def test_blank_render_suspect_tracks_authenticated_spa_shell_without_actionables(self):
        from main import _record_blank_render_suspect, _should_abort_blank_render

        ctx = _MinimalCtx()
        ctx._has_authenticated = True
        html = "<html><body id='app'><div id='root'></div></body></html>"

        for idx in range(3):
            flagged = _record_blank_render_suspect(
                ctx,
                url=f"http://localhost:3000/boards/{idx}",
                html=html,
                raw_text="",
                reason="test_zero_actionables",
            )
            self.assertTrue(flagged)

        abort, detail = _should_abort_blank_render(ctx)
        self.assertTrue(abort)
        self.assertIn("count=3", detail)
        self.assertEqual(len(ctx._blank_render_suspect_urls), 3)

    def test_blank_render_logs_runtime_issue_count_when_available(self):
        from main import _record_blank_render_suspect

        ctx = _MinimalCtx()
        ctx.runtime.browser.get_runtime_issue_snapshot = MagicMock(return_value={
            "count": 2,
            "console_errors": [
                {"kind": "pageerror", "level": "error", "text": "ReferenceError: store is not defined", "url": ""}
            ],
        })
        html = "<html><body id='app'><div id='root'></div></body></html>"

        with patch("aiguide_standalone.main._log") as log_mock:
            self.assertTrue(_record_blank_render_suspect(
                ctx,
                url="http://localhost:3000/boards/1",
                html=html,
                raw_text="",
                reason="test_runtime_issue",
            ))

        joined = "\n".join(str(call.args[1]) for call in log_mock.call_args_list if len(call.args) >= 2)
        self.assertIn("runtime_issues=2", joined)
        self.assertIn("ReferenceError", joined)

    def test_blank_render_updates_family_signal_for_shell_feedback(self):
        from main import _record_blank_render_suspect, _blank_render_shell_block_reason

        ctx = _MinimalCtx()
        ctx._has_authenticated = True
        ctx.runtime.browser.get_runtime_issue_snapshot = MagicMock(return_value={
            "count": 1,
            "console_errors": [
                {"kind": "requestfailed", "level": "error", "text": "401 Unauthorized", "url": ""}
            ],
        })
        html = "<html><body id='app'><div id='root'></div></body></html>"

        for idx in range(2):
            flagged = _record_blank_render_suspect(
                ctx,
                url=f"http://localhost:3000/boards/{idx}",
                html=html,
                raw_text="",
                reason="test_shell_feedback",
            )
            self.assertTrue(flagged)

        self.assertIn("/boards/:id", ctx._blank_render_family_signals)
        self.assertEqual(
            _blank_render_shell_block_reason(ctx, "http://localhost:3000/boards"),
            "blank_shell_auth_noise:/boards/:id",
        )


# ---------------------------------------------------------------------------
# Workflow object evidence tests
# ---------------------------------------------------------------------------


class TestWorkflowObjectEvidence(unittest.TestCase):
    """Object workflow success should require object/widget/coverage evidence."""

    def test_navigation_selector_signal_detects_object_id_switcher(self):
        from main import _workflow_navigation_selector_signal

        self.assertTrue(_workflow_navigation_selector_signal({
            "kind": "fill",
            "target": "#objectIdInput",
            "text": "Change to selection",
            "label_key": "object_id",
        }))

    def test_success_strength_marks_create_route_only_as_weak(self):
        from main import _workflow_success_strength

        strength = _workflow_success_strength(
            coverage_useful=False,
            structural_useful=True,
            state_useful=False,
            materialized_useful=False,
            widget_useful=False,
            has_object_evidence=False,
            create_like=True,
            navigation_selector=False,
        )

        self.assertEqual(strength, "weak_success_no_object")

    def test_success_strength_keeps_coverage_success_strong(self):
        from main import _workflow_success_strength

        strength = _workflow_success_strength(
            coverage_useful=True,
            structural_useful=True,
            state_useful=True,
            materialized_useful=False,
            widget_useful=False,
            has_object_evidence=False,
            create_like=True,
            navigation_selector=True,
        )

        self.assertEqual(strength, "coverage_success")

    def test_workflow_crud_expiry_records_weak_success_reason(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 10
        ctx._workflow_crud_pending_window_steps = 2
        ctx._workflow_opportunity_no_gain_cooldown_steps = 40
        ctx._workflow_crud_pending_ledger = [{
            "id": "crud-test",
            "status": "pending",
            "created_step": 7,
            "source_family": "/projects/:id",
            "source_url": "http://localhost:3000/projects/1",
            "source_target": "#objectIdInput",
            "label_key": "object_id",
            "success_strength": "weak_success_no_object",
            "navigation_selector": True,
            "line_gain": 0.0,
            "branch_gain": 0.0,
        }]

        with patch("main._log"):
            _workflow_crud_update_from_outcome(
                ctx,
                {
                    "kind": "open_create",
                    "target": "#objectIdInput",
                    "text": "Create",
                    "label_key": "object_id",
                    "source_url": "http://localhost:3000/projects/1",
                    "success_strength": "weak_success_no_object",
                    "navigation_selector": True,
                    "materialized_targets": [],
                    "dom_object_deltas": [],
                },
                current_url="http://localhost:3000/projects/1",
            )

        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["status"], "expired")
        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["expire_reason"], "weak_success_no_object")
        cooldown_reasons = {
            value.get("reason")
            for value in getattr(ctx, "_workflow_opportunity_cooldowns", {}).values()
            if isinstance(value, dict)
        }
        self.assertIn("crud_weak_success_no_object", cooldown_reasons)

    def test_workflow_crud_expiry_queues_completion_retry_for_widget_without_object(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 12
        ctx._workflow_crud_pending_window_steps = 2
        ctx._workflow_opportunity_no_gain_cooldown_steps = 40
        ctx._structured_observer_latest = {
            "url": "http://localhost:3200/boards/123",
            "elements": [
                {
                    "selector": "button.save-card",
                    "tag": "button",
                    "text": "Save card",
                    "type": "button",
                    "role": "button",
                },
                {
                    "selector": "a.profile",
                    "tag": "a",
                    "text": "Profile",
                    "role": "link",
                },
            ],
        }
        ctx._workflow_crud_pending_ledger = [{
            "id": "crud-card",
            "status": "pending",
            "created_step": 9,
            "source_family": "/boards/:id",
            "source_url": "http://localhost:3200/boards/123",
            "source_target": "button.add-card",
            "source_kind": "open_create",
            "label_key": "add_card",
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "materialized_widget_count": 1,
            "success_strength": "workflow_widget_success",
        }]

        with patch("main._log"):
            _workflow_crud_update_from_outcome(
                ctx,
                {
                    "kind": "observer_widget_continue",
                    "source_url": "http://localhost:3200/boards/123",
                    "target": "button.add-card",
                    "label_key": "add_card",
                    "success_strength": "workflow_widget_success",
                    "materialized_widgets": [],
                    "materialized_widget_count": 0,
                    "materialized_targets": [],
                    "dom_object_deltas": [],
                },
                current_url="http://localhost:3200/boards/123",
            )

        entry = ctx._workflow_crud_pending_ledger[0]
        self.assertEqual(entry["status"], "expired")
        self.assertEqual(entry["expire_reason"], "workflow_widget_without_object")
        self.assertEqual(entry["completion_retry_enqueued_count"], 1)
        self.assertEqual(len(ctx._workflow_widget_todos), 1)
        todo = ctx._workflow_widget_todos[0]
        self.assertEqual(todo["reason"], "verified_workflow_completion_retry")
        self.assertEqual(todo["selector"], "button.save-card")
        self.assertEqual(todo["verification"], "object_or_coverage_after_completion_retry")

    def test_workflow_crud_completion_retry_skips_navigation_selector(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 12
        ctx._workflow_crud_pending_window_steps = 2
        ctx._structured_observer_latest = {
            "url": "http://localhost:3000/projects/1",
            "elements": [{
                "selector": "button.save",
                "tag": "button",
                "text": "Save",
                "role": "button",
            }],
        }
        ctx._workflow_crud_pending_ledger = [{
            "id": "crud-nav",
            "status": "pending",
            "created_step": 9,
            "source_family": "/projects/:id",
            "source_url": "http://localhost:3000/projects/1",
            "source_target": "#objectIdInput",
            "label_key": "object_id",
            "success_strength": "navigation_selector_no_object",
            "navigation_selector": True,
            "line_gain": 0.0,
            "branch_gain": 0.0,
            "materialized_widget_count": 1,
        }]

        with patch("main._log"):
            _workflow_crud_update_from_outcome(
                ctx,
                {
                    "kind": "open_create",
                    "source_url": "http://localhost:3000/projects/1",
                    "target": "#objectIdInput",
                    "label_key": "object_id",
                    "success_strength": "navigation_selector_no_object",
                    "navigation_selector": True,
                    "materialized_targets": [],
                    "dom_object_deltas": [],
                },
                current_url="http://localhost:3000/projects/1",
            )

        self.assertEqual(ctx._workflow_crud_pending_ledger[0]["expire_reason"], "navigation_selector_no_object")
        self.assertEqual(ctx._workflow_widget_todos, [])

    def test_workflow_crud_completion_retry_prefers_precise_button_over_broad_container(self):
        from main import _workflow_crud_update_from_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 12
        ctx._workflow_crud_pending_window_steps = 2
        ctx._structured_observer_latest = {
            "url": "http://localhost:3203/transaction/new",
            "elements": [
                {
                    "selector": "div:nth-of-type(2) > div:nth-of-type(3)",
                    "tag": "div",
                    "role": "button",
                    "text": "Get Started with Real World App Real World App requires a Bank Account to perform transactions. Click Next to begin setup of your Bank Account. LOGOUT NEXT",
                },
                {
                    "selector": "button.next",
                    "tag": "button",
                    "role": "button",
                    "text": "NEXT",
                },
            ],
        }
        ctx._workflow_crud_pending_ledger = [{
            "id": "crud-rwa",
            "status": "pending",
            "created_step": 9,
            "source_family": "/transaction/new",
            "source_url": "http://localhost:3203/transaction/new",
            "source_target": "button.start",
            "source_kind": "bdd_logic_commit",
            "label_key": "next",
            "line_gain": 0.2,
            "branch_gain": 0.0,
            "success_strength": "coverage_success",
        }]

        with patch("main._log"):
            _workflow_crud_update_from_outcome(
                ctx,
                {
                    "kind": "bdd_logic_commit",
                    "source_url": "http://localhost:3203/transaction/new",
                    "target": "button.start",
                    "label_key": "next",
                    "success_strength": "coverage_success",
                    "materialized_targets": [],
                    "dom_object_deltas": [],
                },
                current_url="http://localhost:3203/transaction/new",
            )

        self.assertEqual(len(ctx._workflow_widget_todos), 1)
        self.assertEqual(ctx._workflow_widget_todos[0]["selector"], "button.next")

    def test_completion_retry_failure_uses_specific_cooldown_reason(self):
        from main import _workflow_widget_todo_mark_outcome

        ctx = _MinimalCtx()
        ctx._current_step = 14
        ctx._workflow_opportunity_pending = {"widget_todo_id": "wfcr-12-1"}
        ctx._workflow_widget_todos = [{
            "id": "wfcr-12-1",
            "status": "attempted",
            "created_step": 12,
            "updated_step": 13,
            "source_url": "http://localhost:3200/boards/123",
            "selector": "button.save-card",
            "text": "Save card",
            "reason": "verified_workflow_completion_retry",
            "attempts": 1,
        }]

        with patch("main._log"):
            _workflow_widget_todo_mark_outcome(
                ctx,
                {
                    "useful": True,
                    "line_gain": 0.0,
                    "branch_gain": 0.0,
                    "url_gain": 0,
                    "materialized_target_count": 0,
                    "materialized_widget_count": 2,
                    "object_evidence_count": 0,
                    "dom_object_deltas": [],
                },
            )

        todo = ctx._workflow_widget_todos[0]
        self.assertEqual(todo["status"], "expired")
        self.assertEqual(todo["expire_reason"], "completion_retry_no_strong_gain")
        cooldown_reasons = {
            value.get("reason")
            for value in getattr(ctx, "_workflow_opportunity_cooldowns", {}).values()
            if isinstance(value, dict)
        }
        self.assertIn("completion_retry_no_strong_gain", cooldown_reasons)


# ---------------------------------------------------------------------------
# Cold Storage & Stagnation Tests
# ---------------------------------------------------------------------------

class TestColdStorage(unittest.TestCase):
    """Test cold storage shelving and awakening."""

    def test_shelve_adds_to_cold_storage(self):
        from main import _shelve_current_path
        ctx = _MinimalCtx()
        ctx._current_step = 10

        with patch("main._log"):
            _shelve_current_path(ctx, "http://localhost:3000/stuck", "test", stall_steps=5)

        self.assertEqual(len(ctx._cold_storage), 1)
        self.assertEqual(ctx._cold_storage[0]["url"], "http://localhost:3000/stuck")
        self.assertEqual(ctx._cold_storage[0]["reason"], "test")

    def test_shelve_no_duplicate(self):
        from main import _shelve_current_path
        ctx = _MinimalCtx()
        ctx._current_step = 10
        ctx._cold_storage = [{"url": "http://localhost:3000/stuck", "reason": "test",
                              "stall_steps": 5, "shelved_at_step": 5, "generation": 0}]

        with patch("main._log"):
            _shelve_current_path(ctx, "http://localhost:3000/stuck", "test2", stall_steps=8)

        # Should not add duplicate
        self.assertEqual(len(ctx._cold_storage), 1)

    def test_awaken_requeues_older_generation(self):
        from main import _awaken_cold_storage
        ctx = _MinimalCtx()
        ctx._cold_storage = [
            {"url": "http://localhost:3000/page-a", "reason": "stall", "stall_steps": 5,
             "shelved_at_step": 5, "generation": 0},
            {"url": "http://localhost:3000/page-b", "reason": "stall", "stall_steps": 3,
             "shelved_at_step": 8, "generation": 0},
        ]
        ctx._page_stall_count = {
            "http://localhost:3000/page-a": 10,
            "http://localhost:3000/page-b": 5,
        }

        with patch("main._log"):
            requeued = _awaken_cold_storage(ctx, reason="test")

        self.assertEqual(requeued, 2)
        self.assertEqual(len(ctx._cold_storage), 0)
        # Stall counts should be reset
        self.assertNotIn("http://localhost:3000/page-a", ctx._page_stall_count)
        # URLs should be re-queued into tier 1
        from strategies.exploration import _bfs_total_size
        self.assertEqual(_bfs_total_size(ctx), 2)

    def test_awaken_keeps_same_generation(self):
        from main import _awaken_cold_storage
        ctx = _MinimalCtx()
        ctx._major_state_generation = 5
        # Shelved at generation 6 (will match post-increment gen → too fresh)
        ctx._cold_storage = [
            {"url": "http://localhost:3000/recent", "reason": "stall",
             "stall_steps": 3, "shelved_at_step": 20, "generation": 6},
        ]

        with patch("main._log"):
            requeued = _awaken_cold_storage(ctx, reason="test")

        # Generation 6 == post-increment gen (6): NOT awakened (too fresh)
        self.assertEqual(requeued, 0)
        self.assertEqual(len(ctx._cold_storage), 1)


class TestLinkTierIntegration(unittest.TestCase):
    """Integration: verify tier-priority exploration order across multiple pages."""

    def _call(self, ctx, perception, state=None):
        if state is None:
            state = {"url": perception.url, "html": "<html></html>"}
        with patch("strategies.exploration._log"), \
             patch("strategies.exploration._think"), \
             patch("strategies.exploration._log_plan", create=True), \
             patch("main._log_plan"):
            from strategies.exploration import _handle_exploration
            return _handle_exploration(ctx, perception, state)

    def test_tier1_explored_before_tier3(self):
        """Tier 1 (navigation) should be explored before Tier 3 (login)."""
        ctx = _MinimalCtx()
        # Enqueue mixed links from 'homepage'
        links = [
            _FakeLink("/login", "Log In"),
            _FakeLink("/about", "About"),
            _FakeLink("/help", "Help"),
        ]
        p = _FakePerception("http://localhost:3000/", links)

        result = self._call(ctx, p)
        self.assertEqual(result, "CONTINUE")
        # /about and /help are T1; /login is T3
        # First dequeued should be a T1 URL
        navigated = ctx.runtime.browser.last_action
        nav_url = navigated.params.get("url", "")
        self.assertNotIn("/login", nav_url)  # Login should NOT be first


if __name__ == "__main__":
    unittest.main()
