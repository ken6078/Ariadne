"""Tests for ISP early-exit heuristic.

When N consecutive ISP combinations detect no validation error
('unexpected accept'), ISP should abort early to avoid wasting steps
on forms with JS-based validation invisible to scan_error_containers.
"""
import unittest
from unittest.mock import MagicMock, patch, PropertyMock
from types import SimpleNamespace


def _make_mock_ctx(enable_isp=True, url="http://localhost:4567/register"):
    """Build a minimal mock AgentContext for ISP testing."""
    ctx = MagicMock()
    ctx.enable_isp = enable_isp
    ctx._isp_tested_states = set()
    ctx._isp_negative_results = {}
    ctx._data_recorder = MagicMock()

    # Mock browser/state
    state = {"url": url}
    ctx.runtime.browser.observe_state.return_value = state
    ctx.runtime.site_map = MagicMock()
    ctx.runtime.site_map.states = {}

    # Mock generator
    ctx.generator = MagicMock()
    ctx.generator.classify_field.return_value = "high"
    ctx.generator.get_valid_set.return_value = ["valid"]

    # Mock perceptor
    ctx.perceptor.perceive.return_value = MagicMock(form_fields=[])

    # No loop_ctx / llm
    ctx._loop_ctx = None

    # Step budget fields (needed by check_step_budget)
    ctx._step_start_time = 0
    ctx._step_pause_start = 0.0
    ctx._step_pause_accumulated = 0.0

    return ctx


def _make_perception(url="http://localhost:4567/register"):
    """Build a minimal Perception mock."""
    p = MagicMock()
    p.url = url
    p.form_fields = []
    return p


class TestISPEarlyExit(unittest.TestCase):
    """Verify early-exit logic in _run_isp_negative_testing."""

    @patch("strategies.testing._isp_fill_and_submit")
    @patch("main._track_coverage")
    @patch("main._shutdown_requested", False)
    def test_early_exit_after_consecutive_no_errors(self, mock_track, mock_fill_submit):
        """If _isp_fill_and_submit always returns (False, None),
        ISP should abort after 3 consecutive unexpected accepts."""
        from strategies.testing import _run_isp_negative_testing
        from agent_framework import DirectedGraph

        mock_fill_submit.return_value = (False, None)  # no error ever

        ctx = _make_mock_ctx()
        p = _make_perception()
        site_map = DirectedGraph()

        # Supply 10 combos — without early-exit all 10 would run
        combos = [{"email": f"bad{i}@x", "_isp_tier": "logic"} for i in range(10)]
        ctx.generator.get_invalid_combinations.return_value = combos

        _run_isp_negative_testing(
            ctx, p,
            roles_list=["email"],
            field_types={"email": "email"},
            current_hash="abc123",
            state_node=None,
            site_map=site_map,
            isp_key="test_key",
        )

        # Should have called fill_and_submit only 3 times (the threshold),
        # not all 10
        self.assertEqual(mock_fill_submit.call_count, 3)

    @patch("strategies.testing._isp_fill_and_submit")
    @patch("main._track_coverage")
    @patch("main._shutdown_requested", False)
    def test_no_early_exit_when_errors_detected(self, mock_track, mock_fill_submit):
        """If errors are detected, the counter resets and all combos run."""
        from strategies.testing import _run_isp_negative_testing
        from agent_framework import DirectedGraph

        # Pattern: fail, fail, succeed, fail, fail, succeed, ...
        # This means consecutive_no_error never reaches 3
        side_effects = [
            (False, None),  # 1: no error, count=1
            (False, None),  # 2: no error, count=2
            (True, "required"),  # 3: error! count=0
            (False, None),  # 4: no error, count=1
            (False, None),  # 5: no error, count=2
            (True, "invalid"),  # 6: error! count=0
        ]
        mock_fill_submit.side_effect = side_effects

        ctx = _make_mock_ctx()
        p = _make_perception()
        site_map = DirectedGraph()

        combos = [{"email": f"bad{i}@x", "_isp_tier": "logic"} for i in range(6)]
        ctx.generator.get_invalid_combinations.return_value = combos

        _run_isp_negative_testing(
            ctx, p,
            roles_list=["email"],
            field_types={"email": "email"},
            current_hash="abc123",
            state_node=None,
            site_map=site_map,
            isp_key="test_key",
        )

        # All 6 combos should run because errors reset the counter
        self.assertEqual(mock_fill_submit.call_count, 6)

    @patch("strategies.testing._isp_fill_and_submit")
    @patch("main._track_coverage")
    @patch("main._shutdown_requested", False)
    def test_early_exit_resets_on_success(self, mock_track, mock_fill_submit):
        """2 fails, 1 success, then 3 fails → should stop after combo #6."""
        from strategies.testing import _run_isp_negative_testing
        from agent_framework import DirectedGraph

        side_effects = [
            (False, None),   # 1: count=1
            (False, None),   # 2: count=2
            (True, "err"),   # 3: count=0
            (False, None),   # 4: count=1
            (False, None),   # 5: count=2
            (False, None),   # 6: count=3 → triggers exit before combo #7
            (False, None),   # 7: should NOT be reached
            (False, None),   # 8: should NOT be reached
        ]
        mock_fill_submit.side_effect = side_effects

        ctx = _make_mock_ctx()
        p = _make_perception()
        site_map = DirectedGraph()

        combos = [{"email": f"bad{i}@x", "_isp_tier": "logic"} for i in range(8)]
        ctx.generator.get_invalid_combinations.return_value = combos

        _run_isp_negative_testing(
            ctx, p,
            roles_list=["email"],
            field_types={"email": "email"},
            current_hash="abc123",
            state_node=None,
            site_map=site_map,
            isp_key="test_key",
        )

        # 6 combos tested, then early exit before #7
        self.assertEqual(mock_fill_submit.call_count, 6)


class TestAdversarialEarlyExit(unittest.TestCase):
    """Verify early-exit logic in _test_adversarial_combos."""

    @patch("strategies.testing._isp_fill_and_submit")
    @patch("main._track_coverage")
    @patch("main._shutdown_requested", False)
    def test_adversarial_early_exit(self, mock_track, mock_fill_submit):
        """Adversarial combos also stop after 3 consecutive no-error."""
        from strategies.testing import _test_adversarial_combos
        from agent_framework import DirectedGraph

        mock_fill_submit.return_value = (False, None)

        ctx = _make_mock_ctx()
        site_map = DirectedGraph()
        origin_state = MagicMock()
        origin_state.url = "http://localhost:4567/register"

        combos = [{"email": f"bad{i}@x"} for i in range(10)]

        _test_adversarial_combos(
            ctx, combos,
            origin_hash="abc123",
            origin_state=origin_state,
            state_node=None,
            site_map=site_map,
            tag_prefix="ISP-Adv",
            action_type="adversarial",
        )

        self.assertEqual(mock_fill_submit.call_count, 3)

    @patch("strategies.testing._isp_fill_and_submit")
    @patch("main._track_coverage")
    @patch("main._shutdown_requested", False)
    def test_adversarial_no_early_exit_with_errors(self, mock_track, mock_fill_submit):
        """Adversarial combos run all when errors are interspersed."""
        from strategies.testing import _test_adversarial_combos
        from agent_framework import DirectedGraph

        side_effects = [
            (False, None),
            (True, "caught!"),
            (False, None),
            (True, "caught!"),
            (False, None),
        ]
        mock_fill_submit.side_effect = side_effects

        ctx = _make_mock_ctx()
        site_map = DirectedGraph()
        origin_state = MagicMock()
        origin_state.url = "http://localhost:4567/register"

        combos = [{"email": f"bad{i}@x"} for i in range(5)]

        _test_adversarial_combos(
            ctx, combos,
            origin_hash="abc123",
            origin_state=origin_state,
            state_node=None,
            site_map=site_map,
            tag_prefix="ISP-Adv",
            action_type="adversarial",
        )

        self.assertEqual(mock_fill_submit.call_count, 5)


class TestISPRedirectRecovery(unittest.TestCase):
    """Verify generic recovery after ISP causes same-AUT redirects."""

    def test_recover_form_after_isp_redirect(self):
        from strategies.testing import _recover_form_after_isp_redirect

        ctx = MagicMock()
        origin_p = MagicMock()
        origin_p.url = "http://localhost:8080/owners/find"
        origin_p.form_fields = [SimpleNamespace(
            selector="#lastName",
            id_attr="lastName",
            placeholder="",
            label_text="Last Name",
            field_type="text",
        )]

        redirected_state = {"url": "http://localhost:8080/owners?lastName="}
        recovered_state = {"url": "http://localhost:8080/owners/find"}
        ctx.runtime.browser.observe_state.side_effect = [redirected_state, recovered_state]
        ctx.runtime.browser.execute.return_value = MagicMock()
        ctx.perceptor.perceive.return_value = origin_p

        recovered, state, perceived = _recover_form_after_isp_redirect(
            ctx, origin_p, form_state_hash="",
        )

        self.assertTrue(recovered)
        self.assertEqual(state, recovered_state)
        self.assertIs(perceived, origin_p)
        self.assertEqual(ctx.runtime.browser.execute.call_count, 1)

    @patch("main._mark_completed_workflow_transition", return_value=True)
    def test_write_form_redirect_is_preserved_instead_of_replayed(self, mock_complete):
        from strategies.testing import _recover_form_after_isp_redirect

        ctx = MagicMock()
        origin_p = MagicMock()
        origin_p.url = "http://localhost:3201/#/admin/invitation-edit"
        origin_p.form_fields = [SimpleNamespace(
            selector="#email",
            id_attr="email",
            placeholder="",
            label_text="Email",
            field_type="email",
            semantic_role="UNKNOWN",
        )]
        redirected_state = {"url": "http://localhost:3201/#/admin/invitations"}
        redirected_p = MagicMock(form_fields=[])
        ctx.runtime.browser.observe_state.return_value = redirected_state
        ctx.perceptor.perceive.return_value = redirected_p

        recovered, state, perceived = _recover_form_after_isp_redirect(
            ctx, origin_p, form_state_hash="",
        )

        self.assertFalse(recovered)
        self.assertEqual(state, redirected_state)
        self.assertIs(perceived, redirected_p)
        ctx.runtime.browser.execute.assert_not_called()
        mock_complete.assert_called_once_with(
            ctx,
            origin_p.url,
            "http://localhost:3201#/admin/invitations",
            reason="isp_consumed_form",
        )

    def test_recover_form_after_isp_redirect_fails_without_form(self):
        from strategies.testing import _recover_form_after_isp_redirect

        ctx = MagicMock()
        origin_p = MagicMock()
        origin_p.url = "http://localhost:8080/owners/find"
        origin_p.form_fields = [SimpleNamespace(
            selector="#lastName",
            id_attr="lastName",
            placeholder="",
            label_text="Last Name",
            field_type="text",
        )]

        redirected_state = {"url": "http://localhost:8080/owners?lastName="}
        wrong_state = {"url": "http://localhost:8080/owners"}
        wrong_p = MagicMock()
        wrong_p.url = "http://localhost:8080/owners"
        wrong_p.form_fields = []
        ctx.runtime.browser.observe_state.side_effect = [redirected_state, wrong_state]
        ctx.runtime.browser.execute.return_value = MagicMock()
        ctx.perceptor.perceive.return_value = wrong_p

        recovered, state, perceived = _recover_form_after_isp_redirect(
            ctx, origin_p, form_state_hash="",
        )

        self.assertFalse(recovered)
        self.assertEqual(state, wrong_state)
        self.assertIs(perceived, wrong_p)

    @patch("main._mark_completed_workflow_transition")
    def test_auth_redirect_is_preserved_without_completed_workflow_mark(self, mock_complete):
        from strategies.testing import _recover_form_after_isp_redirect

        ctx = MagicMock()
        origin_p = MagicMock()
        origin_p.url = "http://localhost:3201/#/admin/user-edit"
        origin_p.form_fields = [SimpleNamespace(
            field_type="email",
            semantic_role="EMAIL",
        )]
        login_state = {"url": "http://localhost:3201/#/login"}
        ctx.runtime.browser.observe_state.return_value = login_state
        ctx.perceptor.perceive.return_value = MagicMock(form_fields=[])

        recovered, state, _ = _recover_form_after_isp_redirect(ctx, origin_p)

        self.assertFalse(recovered)
        self.assertEqual(state, login_state)
        ctx.runtime.browser.execute.assert_not_called()
        mock_complete.assert_not_called()


class TestPostSubmitLLMGuards(unittest.TestCase):
    """Verify generic guards around post-submit LLM recovery."""

    def test_nonblocking_runtime_warning_helper(self):
        from strategies.testing import _is_nonblocking_runtime_warning
        self.assertTrue(_is_nonblocking_runtime_warning("SSL is not being used"))
        self.assertTrue(_is_nonblocking_runtime_warning("configuration storage is not completely configured"))
        self.assertFalse(_is_nonblocking_runtime_warning("Name is already in use"))

    def test_try_login_ignored_for_non_auth_forms(self):
        from strategies.testing import _llm_interpret_post_submit_error

        ctx = MagicMock()
        ctx.enable_llm_diagnostic = True
        ctx._loop_ctx = SimpleNamespace(llm_service=MagicMock())
        ctx._loop_ctx.llm_service.interpret_post_submit.return_value = {
            "diagnosis": "name already exists",
            "recovery_strategy": "try_login",
            "reasoning": "maybe account exists",
            "message_analysis": [],
            "actions": [{"type": "navigate", "value": "http://localhost:8080/login"}],
        }

        p = MagicMock()
        p.url = "http://localhost:8080/owners/2/pets/new"
        p.title = "Add Pet"
        p.error_signals = [SimpleNamespace(message="Name is already in use", error_type="already_exists")]

        result = _llm_interpret_post_submit_error(
            ctx,
            p,
            payload={"NAME": "Bella", "DATE": "2022-05-15", "REASON": "dog"},
            dynamic_messages=[{"category": "error", "text": "Name is already in use"}],
            dom_diff=None,
        )

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
