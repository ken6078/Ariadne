"""Tests for browser error page detection and recovery (chrome-error, etc.)."""
from collections import deque
from types import SimpleNamespace
import unittest
from unittest import mock
from agent_framework.page_perception import PagePerceptor, PageType, Perception, FormField


class TestBrowserErrorUrl(unittest.TestCase):
    """PagePerceptor.is_browser_error_url static method."""

    def test_chrome_error_url(self):
        self.assertTrue(PagePerceptor.is_browser_error_url("chrome-error://chromewebdata/"))

    def test_chrome_network_error(self):
        self.assertTrue(PagePerceptor.is_browser_error_url("chrome://network-error"))

    def test_about_neterror(self):
        self.assertTrue(PagePerceptor.is_browser_error_url("about:neterror"))

    def test_about_blank(self):
        self.assertTrue(PagePerceptor.is_browser_error_url("about:blank"))

    def test_normal_http_url(self):
        self.assertFalse(PagePerceptor.is_browser_error_url("http://localhost:3000/settings"))

    def test_normal_https_url(self):
        self.assertFalse(PagePerceptor.is_browser_error_url("https://example.com"))

    def test_empty_url(self):
        self.assertFalse(PagePerceptor.is_browser_error_url(""))

    def test_none_url(self):
        self.assertFalse(PagePerceptor.is_browser_error_url(None))

    def test_case_insensitive(self):
        self.assertTrue(PagePerceptor.is_browser_error_url("Chrome-Error://chromewebdata/"))


class TestClassifyPageErrorDetection(unittest.TestCase):
    """_classify_page returns ERROR_PAGE for browser error URLs."""

    def setUp(self):
        self.perceptor = PagePerceptor()

    def test_chrome_error_classified_as_error_page(self):
        p = Perception(url="chrome-error://chromewebdata/", raw_text="This site can't be reached")
        result = self.perceptor._classify_page(p)
        self.assertEqual(result, PageType.ERROR_PAGE)

    def test_chrome_error_with_buttons_still_error_page(self):
        """Even if chrome error page has interactive elements, classify as ERROR_PAGE."""
        p = Perception(
            url="chrome-error://chromewebdata/",
            raw_text="ERR_EMPTY_RESPONSE",
            form_fields=[
                FormField(selector="#details-button", field_type="button", name="Details"),
            ],
        )
        result = self.perceptor._classify_page(p)
        self.assertEqual(result, PageType.ERROR_PAGE)

    def test_about_blank_classified_as_error_page(self):
        p = Perception(url="about:blank", raw_text="")
        result = self.perceptor._classify_page(p)
        self.assertEqual(result, PageType.ERROR_PAGE)

    def test_normal_form_not_error_page(self):
        p = Perception(
            url="http://localhost:3000/login",
            raw_text="Login",
            form_fields=[
                FormField(selector="#email", field_type="email", semantic_role="EMAIL"),
                FormField(selector="#pass", field_type="password", semantic_role="PASSWORD"),
                FormField(selector="#submit", field_type="submit", semantic_role="SUBMIT"),
            ],
        )
        result = self.perceptor._classify_page(p)
        self.assertNotEqual(result, PageType.ERROR_PAGE)


class TestReasonAndActErrorPageBailout(unittest.TestCase):
    """_reason_and_act returns CONTINUE immediately for ERROR_PAGE."""

    def test_error_page_returns_continue(self):
        from unittest.mock import MagicMock, patch
        from main import _reason_and_act

        ctx = MagicMock()
        ctx._recent_actions = []
        p = Perception(url="chrome-error://chromewebdata/", raw_text="Error")
        p.page_type = PageType.ERROR_PAGE
        state = {"url": "chrome-error://chromewebdata/", "html": "<html></html>"}

        result = _reason_and_act(ctx, p, state)
        self.assertEqual(result, "CONTINUE")


class _RecoveryBrowserStub:
    def __init__(self, execute_results, states, *, snapshot_raises=False):
        self._execute_results = list(execute_results)
        self._states = list(states)
        self.close_calls = 0
        self.snapshot_calls = 0
        self._snapshot_raises = snapshot_raises
        self.actions = []

    def execute(self, action):
        self.actions.append(action)
        return self._execute_results.pop(0)

    def observe_state(self):
        state = self._states.pop(0)
        if isinstance(state, Exception):
            raise state
        return state

    def snapshot_storage_state(self):
        self.snapshot_calls += 1
        if self._snapshot_raises:
            raise RuntimeError("storage_state failed")

    def close(self):
        self.close_calls += 1


class _NoSnapshotRecoveryBrowserStub:
    """Recovery stub that predates snapshot_storage_state(), to check getattr guarding."""

    def __init__(self, execute_results, states):
        self._execute_results = list(execute_results)
        self._states = list(states)
        self.close_calls = 0
        self.actions = []

    def execute(self, action):
        self.actions.append(action)
        return self._execute_results.pop(0)

    def observe_state(self):
        state = self._states.pop(0)
        if isinstance(state, Exception):
            raise state
        return state

    def close(self):
        self.close_calls += 1


class _NavigateOnlyBrowserStub:
    def __init__(self):
        self.actions = []

    def execute(self, action):
        self.actions.append(action)
        return SimpleNamespace(success=True, error="", observation="navigated")


class TestRecoverBrowserSession(unittest.TestCase):
    def _make_ctx(
        self,
        browser,
        *,
        last_good_url="http://localhost:4567/topic/1",
        sm_last_normal_url="",
    ):
        return SimpleNamespace(
            runtime=SimpleNamespace(browser=browser),
            _loop_ctx=SimpleNamespace(snapshot_driver=object()),
            _last_good_url=last_good_url,
            _sm_last_normal_url=sm_last_normal_url,
            aut_url="http://localhost:4567",
            _browser_error_streak=2,
            _browser_recovery_count=0,
        )

    def test_rebuilds_after_closed_target(self):
        from main import _recover_browser_session

        browser = _RecoveryBrowserStub(
            execute_results=[
                SimpleNamespace(success=False, error="Target page, context or browser has been closed", observation=""),
                SimpleNamespace(success=True, error="", observation="navigated"),
            ],
            states=[
                {"url": "http://localhost:4567/admin", "html": "<html></html>"},
            ],
        )
        ctx = self._make_ctx(browser)

        recovered = _recover_browser_session(ctx, "unit test", force_rebuild=False)

        self.assertIsNotNone(recovered)
        self.assertEqual(recovered["url"], "http://localhost:4567/admin")
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(browser.snapshot_calls, 1)
        self.assertIsNone(ctx._loop_ctx.snapshot_driver)
        self.assertEqual(ctx._browser_error_streak, 0)
        self.assertEqual(ctx._browser_recovery_count, 1)

    def test_rebuild_snapshots_storage_state_before_close(self):
        """memory_guard (and other) rebuilds must preserve cookies via storage_state
        snapshot before closing the browser, so the AUT session survives the rebuild."""
        from main import _recover_browser_session

        browser = _RecoveryBrowserStub(
            execute_results=[
                SimpleNamespace(success=True, error="", observation="navigated"),
            ],
            states=[
                {"url": "http://localhost:4567/admin", "html": "<html></html>"},
            ],
        )
        ctx = self._make_ctx(browser)

        recovered = _recover_browser_session(ctx, "memory_guard", force_rebuild=True)

        self.assertIsNotNone(recovered)
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(browser.snapshot_calls, 1)

    def test_rebuild_tolerates_missing_snapshot_method(self):
        """Drivers without snapshot_storage_state() (e.g. MockDriver) must not break recovery."""
        from main import _recover_browser_session

        browser = _NoSnapshotRecoveryBrowserStub(
            execute_results=[
                SimpleNamespace(success=True, error="", observation="navigated"),
            ],
            states=[
                {"url": "http://localhost:4567/admin", "html": "<html></html>"},
            ],
        )
        ctx = self._make_ctx(browser)

        recovered = _recover_browser_session(ctx, "memory_guard", force_rebuild=True)

        self.assertIsNotNone(recovered)
        self.assertEqual(browser.close_calls, 1)

    def test_rebuild_tolerates_snapshot_exception(self):
        """A failing storage_state() capture must not block the rebuild from proceeding."""
        from main import _recover_browser_session

        browser = _RecoveryBrowserStub(
            execute_results=[
                SimpleNamespace(success=True, error="", observation="navigated"),
            ],
            states=[
                {"url": "http://localhost:4567/admin", "html": "<html></html>"},
            ],
            snapshot_raises=True,
        )
        ctx = self._make_ctx(browser)

        recovered = _recover_browser_session(ctx, "memory_guard", force_rebuild=True)

        self.assertIsNotNone(recovered)
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(browser.snapshot_calls, 1)

    def test_returns_none_when_browser_error_persists(self):
        from main import _recover_browser_session

        browser = _RecoveryBrowserStub(
            execute_results=[
                SimpleNamespace(success=True, error="", observation="navigated"),
                SimpleNamespace(success=True, error="", observation="navigated"),
            ],
            states=[
                {"url": "chrome-error://chromewebdata/", "html": "<html></html>"},
                {"url": "chrome-error://chromewebdata/", "html": "<html></html>"},
            ],
        )
        ctx = self._make_ctx(browser, last_good_url="")

        recovered = _recover_browser_session(ctx, "unit test", force_rebuild=False)

        self.assertIsNone(recovered)
        self.assertEqual(browser.close_calls, 1)
        self.assertIsNone(ctx._loop_ctx.snapshot_driver)
        self.assertEqual(ctx._browser_error_streak, 2)
        self.assertEqual(ctx._browser_recovery_count, 1)

    def test_uses_last_normal_url_as_recovery_candidate(self):
        from main import _recover_browser_session

        browser = _RecoveryBrowserStub(
            execute_results=[
                SimpleNamespace(success=False, error="navigate failed", observation=""),
                SimpleNamespace(success=False, error="navigate failed again", observation=""),
                SimpleNamespace(success=True, error="", observation="navigated"),
            ],
            states=[
                {"url": "http://localhost:4567/admin/recent", "html": "<html></html>"},
            ],
        )
        ctx = self._make_ctx(
            browser,
            last_good_url="",
            sm_last_normal_url="http://localhost:4567/admin/recent",
        )

        recovered = _recover_browser_session(ctx, "unit test", force_rebuild=False)

        self.assertIsNotNone(recovered)
        self.assertEqual(recovered["url"], "http://localhost:4567/admin/recent")
        attempted_urls = [action.params["url"] for action in browser.actions]
        self.assertIn("http://localhost:4567/admin/recent", attempted_urls)


class TestMemoryGuard(unittest.TestCase):
    def _make_ctx(self):
        return SimpleNamespace(
            enable_memory_guard=True,
            # Post-rebuild activation can route into frontier ranking, which reads
            # action-failure memory; keep it disabled so this fixture stays isolated
            # from cross-test global state (avoids a flaky _action_failure_count gap).
            enable_action_failure_memory=False,
            _action_failure_count={},
            _memory_guard_limit_mb=2600,
            _memory_guard_hard_limit_mb=3200,
            _memory_guard_min_elapsed_seconds=300,
            _memory_guard_check_every_steps=2,
            _memory_guard_rebuild_cooldown_steps=10,
            _memory_guard_max_rebuilds=3,
            _memory_guard_rebuilds=0,
            _memory_guard_last_rebuild_step=-999,
            _memory_guard_last_reclaim_step=-999,
            _memory_guard_productive_refund_window_steps=6,
            _memory_guard_productive_refund_min_progress_gain=0.35,
            _memory_guard_pending_refund={},
            _memory_guard_last={},
            enable_memory_pressure_throttling=True,
            _memory_pressure_soft_ratio=0.88,
            _memory_pressure_recover_ratio=0.78,
            _memory_pressure_queue_budget=6,
            _memory_pressure_structured_observer_max_elements=24,
            _memory_pressure_recent_snapshot_limit=4,
            _memory_pressure_todo_limit=6,
            _memory_pressure_active=False,
            _memory_pressure_last_step=-999,
            _memory_pressure_last={},
            _termination_reason="",
            _termination_detail="",
            _last_coverage_pct=0.0,
            _last_branch_coverage_pct=0.0,
            _coverage_history=[{"step": i} for i in range(300)],
            _delta_elements_history=[{"step": i} for i in range(260)],
            _post_recovery_productive_shortlist={},
            _post_recovery_productive_shortlist_ttl_steps=24,
            _post_recovery_productive_shortlist_max_uses=2,
            _post_recovery_productive_shortlist_max_entries=8,
            _post_recovery_productive_shortlist_decay_penalty=10.0,
            _post_recovery_productive_shortlist_min_score=20.0,
            _post_recovery_family_handoff_pending={},
            _post_recovery_family_handoff_ttl_steps=8,
            _post_recovery_family_handoff_min_score=1.2,
            _post_recovery_family_handoff_focus_steps=4,
            _post_recovery_family_handoff_suppress_old_family_steps=6,
            _structured_observer_recent_snapshots=[{"step": i} for i in range(8)],
            _workflow_opportunity_outcomes=[{"step": i} for i in range(120)],
            _workflow_reflections=[{"step": i} for i in range(120)],
            _workflow_todos=[{"id": f"wf-{i}"} for i in range(10)],
            _workflow_widget_todos=[{"id": f"wwf-{i}"} for i in range(8)],
            _created_object_contexts=[{"step": i} for i in range(100)],
            _created_object_context_fallback_history=[{"step": i} for i in range(90)],
            _created_object_context_fallback_activation_history=[{"step": i} for i in range(90)],
            _created_object_context_fallback_activation_outcomes=[{"step": i} for i in range(90)],
            _bdd_workflow_plans=[{"step": i} for i in range(90)],
            _bdd_workflow_outcomes=[{"step": i} for i in range(90)],
            _role_switch_value_history=[{"step": i} for i in range(90)],
            _role_blocked_frontier_history=[{"step": i} for i in range(90)],
            _state_transitions=[{"step": i} for i in range(90)],
            _family_local_focus={},
            _family_local_suppressed={},
            _frontier_followup_window={},
            _frontier_followup_window_steps=4,
            _current_role="admin",
            _bfs_tier1=deque(["a", "b", "c", "d", "e"]),
            _bfs_tier2=deque(["f", "g", "h", "i"]),
            _bfs_tier3=deque(["j", "k", "l", "m"]),
            _structured_observer_max_elements=80,
            _history_trim_every_steps=3,
        )

    def test_memory_guard_skips_before_warmup_window(self):
        from main import _maybe_enforce_memory_guard

        ctx = self._make_ctx()
        with mock.patch("main._process_tree_rss_kb", return_value=4000 * 1024):
            action = _maybe_enforce_memory_guard(ctx, 2, elapsed_seconds=120)

        self.assertEqual(action, "")
        self.assertEqual(ctx._termination_reason, "")

    def test_memory_guard_prefers_browser_rebuild_before_terminate(self):
        from main import _maybe_enforce_memory_guard

        ctx = self._make_ctx()
        with (
            mock.patch("main._process_tree_rss_kb", return_value=2800 * 1024),
            mock.patch("main._recover_browser_session", return_value={"url": "http://localhost:4567"}) as recover,
            mock.patch("main._reclaim_python_heap", return_value={"released": True}),
        ):
            action = _maybe_enforce_memory_guard(ctx, 4, elapsed_seconds=360)

        self.assertEqual(action, "recovered")
        self.assertEqual(ctx._memory_guard_rebuilds, 1)
        self.assertEqual(ctx._memory_guard_last_rebuild_step, 4)
        self.assertEqual(ctx._termination_reason, "")
        self.assertEqual(ctx._memory_guard_pending_refund.get("step"), 4)
        recover.assert_called_once()

    def test_memory_guard_soft_throttles_before_rebuild(self):
        from main import _maybe_enforce_memory_guard

        ctx = self._make_ctx()
        with (
            mock.patch("main._process_tree_rss_kb", side_effect=[2300 * 1024, 2100 * 1024]),
            mock.patch("main._recover_browser_session") as recover,
            mock.patch("main._reclaim_python_heap", return_value={"released": True, "post_tree_rss_mb": 2100.0}),
        ):
            action = _maybe_enforce_memory_guard(ctx, 4, elapsed_seconds=360)

        self.assertEqual(action, "")
        self.assertEqual(ctx._termination_reason, "")
        self.assertTrue(ctx._memory_pressure_active)
        self.assertEqual(ctx._history_trim_every_steps, 1)
        self.assertEqual(ctx._structured_observer_max_elements, 24)
        self.assertLessEqual(len(ctx._bfs_tier1), 4)
        self.assertLessEqual(len(ctx._bfs_tier2), 4)
        self.assertLessEqual(len(ctx._bfs_tier3), 4)
        self.assertLessEqual(len(ctx._structured_observer_recent_snapshots), 4)
        self.assertLessEqual(len(ctx._workflow_todos), 12)
        self.assertIn("soft_pressure", ctx._memory_guard_last)
        recover.assert_not_called()

    def test_memory_guard_terminates_after_hard_limit(self):
        from main import _maybe_enforce_memory_guard

        ctx = self._make_ctx()
        with (
            mock.patch("main._process_tree_rss_kb", return_value=3300 * 1024),
            mock.patch("main._recover_browser_session") as recover,
            mock.patch("main._reclaim_python_heap", return_value={"released": True}),
        ):
            action = _maybe_enforce_memory_guard(ctx, 4, elapsed_seconds=360)

        self.assertEqual(action, "terminate")
        self.assertEqual(ctx._termination_reason, "memory_guard")
        self.assertIn("hard_limit_mb=3200", ctx._termination_detail)
        recover.assert_not_called()

    def test_memory_guard_defers_instead_of_terminating_during_rebuild_cooldown(self):
        """Over soft limit but a recent rebuild is still cooling down and we're below
        the hard limit: the guard must throttle/wait, not kill the run. This is the
        regression that made Gadael runs die within ~2 steps of a rebuild."""
        from main import _maybe_enforce_memory_guard

        ctx = self._make_ctx()
        # One rebuild already spent, next one still inside the cooldown window.
        ctx._memory_guard_rebuilds = 1
        ctx._memory_guard_last_rebuild_step = 4
        with (
            # Over soft limit (2600) but under hard limit (3200).
            mock.patch("main._process_tree_rss_kb", return_value=2800 * 1024),
            mock.patch("main._recover_browser_session") as recover,
            mock.patch("main._reclaim_python_heap", return_value={"released": True}),
        ):
            action = _maybe_enforce_memory_guard(ctx, 6, elapsed_seconds=360)

        self.assertEqual(action, "throttled")
        self.assertEqual(ctx._termination_reason, "")
        recover.assert_not_called()
        self.assertIn("cooldown_deferral", ctx._memory_guard_last)
        self.assertEqual(ctx._memory_guard_last["cooldown_deferral"]["step"], 6)

    def test_memory_guard_still_terminates_in_cooldown_when_rebuilds_exhausted(self):
        """Cooldown deferral only applies while rebuild credits remain; once exhausted
        (and no productive refund earned it back) the guard still terminates."""
        from main import _maybe_enforce_memory_guard

        ctx = self._make_ctx()
        ctx._memory_guard_rebuilds = 3  # == max_rebuilds, none left
        ctx._memory_guard_last_rebuild_step = 4
        with (
            mock.patch("main._process_tree_rss_kb", return_value=2800 * 1024),
            mock.patch("main._recover_browser_session") as recover,
            mock.patch("main._reclaim_python_heap", return_value={"released": True}),
        ):
            action = _maybe_enforce_memory_guard(ctx, 6, elapsed_seconds=360)

        self.assertEqual(action, "terminate")
        self.assertEqual(ctx._termination_reason, "memory_guard")
        recover.assert_not_called()

    def test_productive_recovery_refunds_one_rebuild_credit(self):
        from main import _maybe_refund_memory_guard_rebuild

        ctx = self._make_ctx()
        ctx._memory_guard_rebuilds = 2
        ctx._memory_guard_pending_refund = {
            "step": 10,
            "expires_step": 16,
            "baseline_line_pct": 40.0,
            "baseline_branch_pct": 20.0,
            "activation_target": "http://localhost:4567/admin/requests",
            "activation_source": "productive_plateau_target",
        }

        _maybe_refund_memory_guard_rebuild(
            ctx,
            step=12,
            current_line_pct=40.3,
            current_branch_pct=20.2,
        )

        self.assertEqual(ctx._memory_guard_rebuilds, 1)
        self.assertEqual(ctx._memory_guard_pending_refund, {})
        self.assertEqual(ctx._memory_guard_last["productive_refund"]["step"], 12)
        self.assertIn("http://localhost:4567/admin/requests", ctx._post_recovery_productive_shortlist)

    def test_productive_recovery_refund_expires_without_gain(self):
        from main import _maybe_refund_memory_guard_rebuild

        ctx = self._make_ctx()
        ctx._memory_guard_rebuilds = 2
        ctx._memory_guard_pending_refund = {
            "step": 10,
            "expires_step": 12,
            "baseline_line_pct": 40.0,
            "baseline_branch_pct": 20.0,
        }

        _maybe_refund_memory_guard_rebuild(
            ctx,
            step=13,
            current_line_pct=40.1,
            current_branch_pct=20.0,
        )

        self.assertEqual(ctx._memory_guard_rebuilds, 2)
        self.assertEqual(ctx._memory_guard_pending_refund, {})

    def test_shortlist_reuse_expiry_decays_entry(self):
        from main import _maybe_refund_memory_guard_rebuild

        ctx = self._make_ctx()
        ctx._post_recovery_productive_shortlist = {
            "http://localhost:4567/admin/requests": {
                "url": "http://localhost:4567/admin/requests",
                "source": "productive_plateau_target",
                "score": 30.0,
                "until_step": 30,
                "use_count": 1,
                "decay_count": 0,
            }
        }
        ctx._memory_guard_pending_refund = {
            "step": 10,
            "expires_step": 12,
            "baseline_line_pct": 40.0,
            "baseline_branch_pct": 20.0,
            "activation_target": "http://localhost:4567/admin/requests",
            "activation_source": "recent_post_recovery_shortlist",
        }

        _maybe_refund_memory_guard_rebuild(
            ctx,
            step=13,
            current_line_pct=40.05,
            current_branch_pct=20.0,
        )

        entry = ctx._post_recovery_productive_shortlist["http://localhost:4567/admin/requests"]
        self.assertEqual(entry["decay_count"], 1)
        self.assertEqual(entry["score"], 20.0)
        self.assertEqual(
            ctx._post_recovery_family_handoff_pending["retired_target"],
            "http://localhost:4567/admin/requests",
        )

    def test_shortlist_reuse_expiry_removes_weak_entry(self):
        from main import _maybe_refund_memory_guard_rebuild

        ctx = self._make_ctx()
        ctx._post_recovery_productive_shortlist = {
            "http://localhost:4567/admin/requests": {
                "url": "http://localhost:4567/admin/requests",
                "source": "productive_plateau_target",
                "score": 24.0,
                "until_step": 30,
                "use_count": 1,
                "decay_count": 0,
            }
        }
        ctx._memory_guard_pending_refund = {
            "step": 10,
            "expires_step": 12,
            "baseline_line_pct": 40.0,
            "baseline_branch_pct": 20.0,
            "activation_target": "http://localhost:4567/admin/requests",
            "activation_source": "recent_post_recovery_shortlist",
        }

        _maybe_refund_memory_guard_rebuild(
            ctx,
            step=13,
            current_line_pct=40.01,
            current_branch_pct=20.0,
        )

        entry = ctx._post_recovery_productive_shortlist["http://localhost:4567/admin/requests"]
        self.assertEqual(entry["decay_count"], 1)
        self.assertEqual(entry["score"], 20.0)
        self.assertEqual(
            ctx._post_recovery_family_handoff_pending["retired_family"],
            "/admin/requests",
        )

    def test_rebuild_settles_pending_shortlist_decay_before_overwrite(self):
        from main import _settle_pending_recovery_shortlist_decay

        ctx = self._make_ctx()
        ctx._post_recovery_productive_shortlist = {
            "http://localhost:4567/admin/requests": {
                "url": "http://localhost:4567/admin/requests",
                "source": "productive_plateau_target",
                "score": 28.0,
                "until_step": 30,
                "use_count": 1,
                "decay_count": 0,
            }
        }
        ctx._memory_guard_pending_refund = {
            "step": 10,
            "expires_step": 16,
            "activation_target": "http://localhost:4567/admin/requests",
            "activation_source": "recent_post_recovery_shortlist",
        }

        settled = _settle_pending_recovery_shortlist_decay(
            ctx,
            step=14,
            reason="rebuild_before_refund",
        )

        self.assertTrue(settled)
        self.assertEqual(ctx._memory_guard_pending_refund, {})
        entry = ctx._post_recovery_productive_shortlist["http://localhost:4567/admin/requests"]
        self.assertEqual(entry["score"], 20.0)
        self.assertEqual(entry["decay_count"], 1)
        self.assertEqual(
            ctx._post_recovery_family_handoff_pending["retired_target"],
            "http://localhost:4567/admin/requests",
        )

    def test_shortlist_second_weak_reuse_removes_entry(self):
        from main import _decay_post_recovery_productive_target

        ctx = self._make_ctx()
        ctx._post_recovery_productive_shortlist = {
            "http://localhost:4567/admin/requests": {
                "url": "http://localhost:4567/admin/requests",
                "source": "productive_plateau_target",
                "score": 20.0,
                "until_step": 30,
                "use_count": 1,
                "decay_count": 1,
            }
        }

        decayed = _decay_post_recovery_productive_target(
            ctx,
            url="http://localhost:4567/admin/requests",
            step=18,
            reason="refund_window_expired",
        )

        self.assertTrue(decayed)
        self.assertNotIn("http://localhost:4567/admin/requests", ctx._post_recovery_productive_shortlist)
        self.assertEqual(
            ctx._post_recovery_family_handoff_pending["retired_family"],
            "/admin/requests",
        )

    def test_post_recovery_activation_immediately_navigates_productive_target(self):
        from main import _maybe_activate_post_recovery_target

        browser = _NavigateOnlyBrowserStub()
        ctx = SimpleNamespace(
            _current_step=12,
            _post_recovery_activation_last_step=-999,
            _post_recovery_activation_cooldown_steps=2,
            _post_recovery_activation_limit=1,
            _post_recovery_activation_min_score=20.0,
            _current_role="admin",
            aut_name="gadael",
            runtime=SimpleNamespace(browser=browser),
            _bfs_tier1=[],
            _bfs_tier2=[],
            _bfs_tier3=[],
            _visited_links=set(),
            _post_recovery_activation_last={},
            _frontier_followup_window={},
            _frontier_followup_window_steps=4,
        )

        with (
            mock.patch("main._prime_plateau_workflow_targets", return_value=1),
            mock.patch("main._clear_actionability_route_pressure"),
            mock.patch("main._clear_similarity_route_pressure"),
            mock.patch.object(
                ctx,
                "_plateau_workflow_last",
                {"targets": ["http://localhost:3201/#/admin/requests"]},
                create=True,
            ),
        ):
            activated = _maybe_activate_post_recovery_target(
                ctx,
                {"url": "http://localhost:3201/#/home"},
                reason="memory_guard",
            )

        self.assertTrue(activated)
        self.assertEqual(browser.actions[-1].params["url"], "http://localhost:3201#/admin/requests")
        self.assertTrue(ctx._post_recovery_activation_last["activated"])
        self.assertEqual(ctx._post_recovery_activation_last["source"], "productive_plateau_target")
        self.assertEqual(ctx._frontier_followup_window["target_family"], "/admin/requests")

    def test_post_recovery_activation_prefers_recent_shortlist_target(self):
        from main import _maybe_activate_post_recovery_target

        browser = _NavigateOnlyBrowserStub()
        ctx = SimpleNamespace(
            _current_step=18,
            _post_recovery_activation_last_step=-999,
            _post_recovery_activation_cooldown_steps=2,
            _post_recovery_activation_limit=1,
            _post_recovery_activation_min_score=20.0,
            _post_recovery_productive_shortlist={
                "http://localhost:3201#/admin/requests": {
                    "url": "http://localhost:3201#/admin/requests",
                    "source": "productive_plateau_target",
                    "score": 32.0,
                    "last_productive_step": 16,
                    "until_step": 40,
                    "use_count": 0,
                }
            },
            _post_recovery_productive_shortlist_max_uses=2,
            _current_role="admin",
            aut_name="gadael",
            runtime=SimpleNamespace(browser=browser),
            _bfs_tier1=[],
            _bfs_tier2=[],
            _bfs_tier3=[],
            _visited_links=set(),
            _post_recovery_activation_last={},
            _frontier_followup_window={},
            _frontier_followup_window_steps=4,
        )

        with (
            mock.patch("main._prime_plateau_workflow_targets", return_value=0) as prime,
            mock.patch("main._clear_actionability_route_pressure"),
            mock.patch("main._clear_similarity_route_pressure"),
        ):
            activated = _maybe_activate_post_recovery_target(
                ctx,
                {"url": "http://localhost:3201/#/home"},
                reason="memory_guard",
            )

        self.assertTrue(activated)
        self.assertEqual(browser.actions[-1].params["url"], "http://localhost:3201#/admin/requests")
        self.assertEqual(ctx._post_recovery_activation_last["source"], "recent_post_recovery_shortlist")
        self.assertEqual(
            ctx._post_recovery_productive_shortlist["http://localhost:3201#/admin/requests"]["use_count"],
            1,
        )
        prime.assert_not_called()

    def test_post_recovery_activation_skips_recent_login_wall_shortlist_target(self):
        from main import _maybe_activate_post_recovery_target

        browser = _NavigateOnlyBrowserStub()
        ctx = SimpleNamespace(
            _current_step=18,
            _post_recovery_activation_last_step=-999,
            _post_recovery_activation_cooldown_steps=2,
            _post_recovery_activation_limit=1,
            _post_recovery_activation_min_score=20.0,
            _post_recovery_productive_shortlist={
                "http://localhost:3201#/admin/requests": {
                    "url": "http://localhost:3201#/admin/requests",
                    "source": "productive_plateau_target",
                    "score": 32.0,
                    "family": "/admin/requests",
                    "last_productive_step": 16,
                    "until_step": 40,
                    "use_count": 0,
                    "role": "admin",
                },
                "http://localhost:3201#/admin/users": {
                    "url": "http://localhost:3201#/admin/users",
                    "source": "productive_plateau_target",
                    "score": 30.0,
                    "family": "/admin/users",
                    "last_productive_step": 17,
                    "until_step": 40,
                    "use_count": 0,
                    "role": "admin",
                },
            },
            _post_recovery_productive_shortlist_max_uses=2,
            _recent_login_wall_routes={
                "http://localhost:3201#/admin/requests": {
                    "until_step": 24,
                    "reason": "productive_login_wall",
                    "family": "/admin/requests",
                }
            },
            _recent_login_wall_families={},
            _current_role="admin",
            aut_name="gadael",
            runtime=SimpleNamespace(browser=browser),
            _bfs_tier1=[],
            _bfs_tier2=[],
            _bfs_tier3=[],
            _visited_links=set(),
            _post_recovery_activation_last={},
            _frontier_followup_window={},
            _frontier_followup_window_steps=4,
        )

        with (
            mock.patch("main._prime_plateau_workflow_targets", return_value=0) as prime,
            mock.patch("main._clear_actionability_route_pressure"),
            mock.patch("main._clear_similarity_route_pressure"),
        ):
            activated = _maybe_activate_post_recovery_target(
                ctx,
                {"url": "http://localhost:3201/#/home"},
                reason="memory_guard",
            )

        self.assertTrue(activated)
        self.assertEqual(browser.actions[-1].params["url"], "http://localhost:3201#/admin/users")
        self.assertEqual(ctx._post_recovery_activation_last["source"], "recent_post_recovery_shortlist")
        self.assertEqual(
            ctx._post_recovery_productive_shortlist["http://localhost:3201#/admin/users"]["use_count"],
            1,
        )
        self.assertEqual(
            ctx._post_recovery_productive_shortlist["http://localhost:3201#/admin/requests"]["use_count"],
            0,
        )
        prime.assert_not_called()

    def test_post_recovery_activation_prefers_family_handoff_after_weak_reuse(self):
        from main import _maybe_activate_post_recovery_target

        browser = _NavigateOnlyBrowserStub()
        ctx = SimpleNamespace(
            _current_step=29,
            _post_recovery_activation_last_step=-999,
            _post_recovery_activation_cooldown_steps=2,
            _post_recovery_activation_limit=1,
            _post_recovery_activation_min_score=20.0,
            _post_recovery_productive_shortlist={
                "http://localhost:3201#/account/requests/absence-edit": {
                    "url": "http://localhost:3201#/account/requests/absence-edit",
                    "source": "productive_plateau_target",
                    "family": "/account/requests",
                    "score": 33.0,
                    "last_productive_step": 27,
                    "until_step": 45,
                    "use_count": 1,
                    "decay_count": 1,
                    "role": "account",
                },
                "http://localhost:3201#/account/calendar": {
                    "url": "http://localhost:3201#/account/calendar",
                    "source": "productive_plateau_target",
                    "family": "/account/calendar",
                    "score": 28.0,
                    "last_productive_step": 28,
                    "until_step": 45,
                    "use_count": 0,
                    "decay_count": 0,
                    "role": "account",
                },
            },
            _post_recovery_productive_shortlist_max_uses=2,
            _post_recovery_family_handoff_pending={
                "step": 28,
                "until_step": 36,
                "retired_target": "http://localhost:3201#/account/requests/absence-edit",
                "retired_family": "/account/requests",
                "role": "account",
                "reason": "rebuild_before_refund",
            },
            _post_recovery_family_handoff_min_score=1.2,
            _post_recovery_family_handoff_focus_steps=4,
            _post_recovery_family_handoff_suppress_old_family_steps=6,
            _current_role="account",
            aut_name="gadael",
            runtime=SimpleNamespace(browser=browser),
            _family_local_stats={},
            _family_local_focus={},
            _family_local_suppressed={},
            _bfs_tier1=[],
            _bfs_tier2=[],
            _bfs_tier3=[],
            _visited_links=set(),
            _post_recovery_activation_last={},
            _frontier_followup_window={},
            _frontier_followup_window_steps=4,
        )

        with (
            mock.patch("main._prime_plateau_workflow_targets", return_value=0) as prime,
            mock.patch("main._clear_actionability_route_pressure"),
            mock.patch("main._clear_similarity_route_pressure"),
        ):
            activated = _maybe_activate_post_recovery_target(
                ctx,
                {"url": "http://localhost:3201/#/home"},
                reason="memory_guard",
            )

        self.assertTrue(activated)
        self.assertEqual(browser.actions[-1].params["url"], "http://localhost:3201#/account/calendar")
        self.assertEqual(ctx._post_recovery_activation_last["source"], "recent_post_recovery_family_handoff")
        self.assertEqual(ctx._post_recovery_family_handoff_pending, {})
        self.assertEqual(ctx._family_local_focus["family"], "/account/calendar")
        self.assertIn("/account/requests", ctx._family_local_suppressed)
        prime.assert_not_called()

    def test_arm_post_recovery_family_urgency_focus_sets_focus_and_suppresses_retired_family(self):
        from main import _arm_post_recovery_family_urgency_focus

        ctx = SimpleNamespace(
            _current_step=31,
            _post_recovery_family_handoff_focus_steps=4,
            _post_recovery_family_handoff_suppress_old_family_steps=6,
            _family_local_focus={},
            _family_local_suppressed={},
        )

        event = _arm_post_recovery_family_urgency_focus(
            ctx,
            target_url="http://localhost:3201#/account/calendar",
            retired_family="/account/requests",
            reason="memory_guard:family_handoff",
            score=2.4,
        )

        self.assertTrue(event["focus_armed"])
        self.assertTrue(event["suppressed_old_family"])
        self.assertEqual(ctx._family_local_focus["family"], "/account/calendar")
        self.assertEqual(ctx._family_local_focus["until_step"], 35)
        self.assertIn("/account/requests", ctx._family_local_suppressed)

    def test_post_recovery_activation_falls_back_to_gadael_home_breakout(self):
        from main import _maybe_activate_post_recovery_target

        ctx = SimpleNamespace(
            _current_step=12,
            _post_recovery_activation_last_step=-999,
            _post_recovery_activation_cooldown_steps=2,
            _post_recovery_activation_limit=1,
            _post_recovery_activation_min_score=20.0,
            _current_role="admin",
            aut_name="gadael",
            runtime=SimpleNamespace(browser=_NavigateOnlyBrowserStub()),
            _bfs_tier1=[],
            _bfs_tier2=[],
            _bfs_tier3=[],
            _visited_links=set(),
            _post_recovery_activation_last={},
        )

        with (
            mock.patch("main._prime_plateau_workflow_targets", return_value=0),
            mock.patch("main._maybe_gadael_home_deterministic_breakout", return_value=3) as breakout,
            mock.patch.object(ctx, "_plateau_workflow_last", {}, create=True),
        ):
            activated = _maybe_activate_post_recovery_target(
                ctx,
                {"url": "http://localhost:3201/#/home"},
                reason="memory_guard",
            )

        self.assertTrue(activated)
        breakout.assert_called_once()
        self.assertEqual(ctx._post_recovery_activation_last["source"], "gadael_home_breakout")

    def test_post_recovery_activation_skips_recent_login_wall_plateau_target(self):
        from main import _maybe_activate_post_recovery_target

        browser = _NavigateOnlyBrowserStub()
        ctx = SimpleNamespace(
            _current_step=12,
            _post_recovery_activation_last_step=-999,
            _post_recovery_activation_cooldown_steps=2,
            _post_recovery_activation_limit=2,
            _post_recovery_activation_min_score=20.0,
            _current_role="admin",
            aut_name="gadael",
            runtime=SimpleNamespace(browser=browser),
            _bfs_tier1=[],
            _bfs_tier2=[],
            _bfs_tier3=[],
            _visited_links=set(),
            _post_recovery_activation_last={},
            _frontier_followup_window={},
            _frontier_followup_window_steps=4,
            _recent_login_wall_routes={
                "http://localhost:3201#/admin/requests": {
                    "until_step": 18,
                    "reason": "productive_login_wall",
                    "family": "/admin/requests",
                }
            },
            _recent_login_wall_families={},
        )

        with (
            mock.patch("main._prime_plateau_workflow_targets", return_value=2),
            mock.patch("main._clear_actionability_route_pressure"),
            mock.patch("main._clear_similarity_route_pressure"),
            mock.patch.object(
                ctx,
                "_plateau_workflow_last",
                {
                    "targets": [
                        "http://localhost:3201/#/admin/requests",
                        "http://localhost:3201/#/admin/users",
                    ]
                },
                create=True,
            ),
        ):
            activated = _maybe_activate_post_recovery_target(
                ctx,
                {"url": "http://localhost:3201/#/home"},
                reason="memory_guard",
            )

        self.assertTrue(activated)
        self.assertEqual(browser.actions[-1].params["url"], "http://localhost:3201#/admin/users")
        self.assertEqual(ctx._post_recovery_activation_last["source"], "productive_plateau_target")
        self.assertEqual(ctx._post_recovery_activation_last["blocked_targets"][0]["url"], "http://localhost:3201#/admin/requests")

    def test_apply_gadael_conservative_guardrails_lowers_defaults(self):
        from main import _apply_aut_runtime_guardrails

        ctx = SimpleNamespace(
            aut_name="gadael",
            _memory_guard_limit_mb=2600,
            _memory_guard_hard_limit_mb=3200,
            _memory_guard_min_elapsed_seconds=300,
            _memory_guard_check_every_steps=3,
            _memory_guard_rebuild_cooldown_steps=12,
            _memory_guard_max_rebuilds=2,
            _history_trim_every_steps=3,
            _structured_observer_max_elements=80,
        )
        with mock.patch.dict("os.environ", {}, clear=True):
            _apply_aut_runtime_guardrails(ctx)

        self.assertEqual(ctx._memory_guard_limit_mb, 2200)
        self.assertEqual(ctx._memory_guard_hard_limit_mb, 2600)
        self.assertEqual(ctx._memory_guard_min_elapsed_seconds, 45)
        self.assertEqual(ctx._memory_guard_check_every_steps, 1)
        self.assertEqual(ctx._memory_guard_rebuild_cooldown_steps, 4)
        self.assertEqual(ctx._memory_guard_max_rebuilds, 4)
        self.assertEqual(ctx._history_trim_every_steps, 1)
        self.assertEqual(ctx._structured_observer_max_elements, 60)

    def test_apply_gadael_conservative_guardrails_respects_explicit_env(self):
        from main import _apply_aut_runtime_guardrails

        ctx = SimpleNamespace(
            aut_name="gadael",
            _memory_guard_limit_mb=2800,
            _memory_guard_hard_limit_mb=3400,
            _memory_guard_min_elapsed_seconds=120,
            _memory_guard_check_every_steps=2,
            _memory_guard_rebuild_cooldown_steps=7,
            _memory_guard_max_rebuilds=5,
            _history_trim_every_steps=5,
            _structured_observer_max_elements=72,
        )
        with mock.patch.dict(
            "os.environ",
            {
                "MEMORY_GUARD_TREE_RSS_MB": "2800",
                "MEMORY_GUARD_HARD_TREE_RSS_MB": "3400",
                "MEMORY_GUARD_MIN_ELAPSED_SECONDS": "120",
                "MEMORY_GUARD_CHECK_EVERY_STEPS": "2",
                "MEMORY_GUARD_REBUILD_COOLDOWN_STEPS": "7",
                "MEMORY_GUARD_MAX_REBUILDS": "5",
                "HISTORY_TRIM_EVERY_STEPS": "5",
                "STRUCTURED_OBSERVER_MAX_ELEMENTS": "72",
            },
            clear=True,
        ):
            _apply_aut_runtime_guardrails(ctx)

        self.assertEqual(ctx._memory_guard_limit_mb, 2800)
        self.assertEqual(ctx._memory_guard_hard_limit_mb, 3400)
        self.assertEqual(ctx._memory_guard_min_elapsed_seconds, 120)
        self.assertEqual(ctx._memory_guard_check_every_steps, 2)
        self.assertEqual(ctx._memory_guard_rebuild_cooldown_steps, 7)
        self.assertEqual(ctx._memory_guard_max_rebuilds, 5)
        self.assertEqual(ctx._history_trim_every_steps, 5)
        self.assertEqual(ctx._structured_observer_max_elements, 72)


class _ISPBrowserStub:
    def __init__(self):
        self.actions = []

    def execute(self, action):
        self.actions.append(action)
        return SimpleNamespace(success=True, error="", observation="ok")

    def observe_state(self):
        raise RuntimeError("Page.content: Target page, context or browser has been closed")


class _PlannerStub:
    def __init__(self, tests):
        self._tests = tests

    def get_pending_tests(self):
        return self._tests


class TestLLMISPAbortOnFatalBrowserFailure(unittest.TestCase):
    def test_fatal_browser_error_aborts_remaining_isp_tests(self):
        from main import _run_llm_planned_isp

        first = SimpleNamespace(
            business_logic="UNIQUENESS_CONFLICT",
            motivation="first",
            page_url="http://localhost:4567/admin/manage/categories/1",
            fill_values={"NAME": "X"},
            executed=False,
            result="",
        )
        second = SimpleNamespace(
            business_logic="STATE_MACHINE_VIOLATION",
            motivation="second",
            page_url="http://localhost:4567/admin/manage/categories/2",
            fill_values={"NAME": "Y"},
            executed=False,
            result="",
        )
        ctx = SimpleNamespace(
            _isp_planner=_PlannerStub([first, second]),
            runtime=SimpleNamespace(browser=_ISPBrowserStub()),
            perceptor=SimpleNamespace(perceive=lambda state: state),
            _loop_ctx=None,
            _data_recorder=SimpleNamespace(record_form_test_case=lambda **kwargs: None),
            results_dir=None,
            _run_start_time=0.0,
        )

        _run_llm_planned_isp(ctx, current_step=1)

        self.assertTrue(first.executed)
        self.assertEqual(first.result, "fatal_browser_error")
        self.assertFalse(second.executed)
        self.assertEqual(second.result, "")


if __name__ == "__main__":
    unittest.main()
