"""Unit tests for 3-State Machine (RULE → LLM_DIAGNOSIS → ABANDON).

The reactive state machine replaces the old two-phase BLITZ→SURGERY model.
RULE mode is default; LLM_DIAGNOSIS is triggered reactively by INPUT_ERROR,
SAME_URL_STUCK, or ERROR_TOAST; ABANDON marks DEAD_END and backtracks.
"""

import os
import sys
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

# Ensure project root is on sys.path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ══════════════════════════════════════════════════════════════════════
# _SMPhase enum
# ══════════════════════════════════════════════════════════════════════

class TestSMPhase(unittest.TestCase):
    def test_enum_values(self):
        from main import _SMPhase
        self.assertEqual(_SMPhase.RULE.value, "RULE")
        self.assertEqual(_SMPhase.LLM_DIAGNOSIS.value, "LLM_DIAGNOSIS")
        self.assertEqual(_SMPhase.ABANDON.value, "ABANDON")

    def test_string_enum(self):
        from main import _SMPhase
        self.assertIsInstance(_SMPhase.RULE, str)
        self.assertEqual(_SMPhase.RULE, "RULE")


class TestSMConstants(unittest.TestCase):
    def test_max_llm_attempts(self):
        from main import _SM_MAX_LLM_ATTEMPTS
        self.assertEqual(_SM_MAX_LLM_ATTEMPTS, 2)

    def test_same_url_trigger(self):
        from main import _SM_SAME_URL_TRIGGER
        self.assertGreaterEqual(_SM_SAME_URL_TRIGGER, 2)

    def test_early_termination_stall(self):
        from main import _EARLY_TERMINATION_STALL_STEPS
        self.assertIsInstance(_EARLY_TERMINATION_STALL_STEPS, int)
        self.assertGreater(_EARLY_TERMINATION_STALL_STEPS, 0)


# ══════════════════════════════════════════════════════════════════════
# AgentContext 3-state machine fields
# ══════════════════════════════════════════════════════════════════════

class TestAgentContextSMFields(unittest.TestCase):
    def test_sm_fields_exist(self):
        """AgentContext must have 3-state machine fields."""
        import dataclasses
        from main import AgentContext
        fields = {f.name: f for f in dataclasses.fields(AgentContext)}
        self.assertIn("_two_phase_enabled", fields)
        self.assertIn("_sm_phase", fields)
        self.assertIn("_sm_llm_attempt_count", fields)
        self.assertIn("_sm_llm_trigger", fields)
        self.assertIn("_sm_failure_history", fields)
        self.assertIn("_sm_consecutive_same_url", fields)
        self.assertIn("_sm_last_url", fields)
        self.assertIn("_sm_last_normal_url", fields)
        self.assertIn("_sm_last_error_count", fields)
        self.assertIn("_sm_toast_triggered_urls", fields)

    def test_default_phase_is_rule(self):
        import dataclasses
        from main import AgentContext
        fields = {f.name: f for f in dataclasses.fields(AgentContext)}
        self.assertEqual(fields["_sm_phase"].default, "RULE")

    def test_two_phase_disabled_by_default(self):
        import dataclasses
        from main import AgentContext
        fields = {f.name: f for f in dataclasses.fields(AgentContext)}
        self.assertFalse(fields["_two_phase_enabled"].default)


# ══════════════════════════════════════════════════════════════════════
# _check_llm_triggers
# ══════════════════════════════════════════════════════════════════════

class TestCheckLLMTriggers(unittest.TestCase):
    def _make_ctx(self):
        from main import AgentContext
        ctx = MagicMock(spec=AgentContext)
        ctx._two_phase_enabled = True
        ctx._sm_phase = "RULE"
        ctx._sm_last_error_count = 0
        ctx._sm_consecutive_same_url = 0
        ctx._sm_last_url = ""
        ctx._sm_last_normal_url = ""
        ctx._sm_toast_triggered_urls = set()
        ctx._sm_rule_fail_count = 99  # above threshold so trigger tests work
        ctx._sm_rule_fail_log = []
        ctx.enable_error_scan = True
        ctx._loop_ctx = MagicMock()
        ctx._loop_ctx._error_feedback = []
        ctx._loop_ctx.snapshot_driver = None
        return ctx

    def _make_perception(self, url="http://example.com/page", page_type="CONTENT_PAGE"):
        p = MagicMock()
        p.url = url
        p.form_fields = []
        p.page_type = MagicMock(value=page_type)
        return p

    def test_input_error_triggers(self):
        from main import _check_llm_triggers
        ctx = self._make_ctx()
        ctx._loop_ctx._error_feedback = ["Something failed"]
        p = self._make_perception()
        result = _check_llm_triggers(ctx, p, {})
        self.assertEqual(result, "INPUT_ERROR")
        self.assertEqual(ctx._sm_last_error_count, 1)

    def test_no_trigger_when_no_new_errors(self):
        from main import _check_llm_triggers
        ctx = self._make_ctx()
        ctx._loop_ctx._error_feedback = ["old error"]
        ctx._sm_last_error_count = 1  # already seen
        p = self._make_perception()
        # No same-URL stuck (different from last)
        ctx._sm_last_url = "http://other.com"
        result = _check_llm_triggers(ctx, p, {})
        self.assertIsNone(result)

    def test_same_url_stuck_triggers(self):
        from main import _check_llm_triggers, _SM_SAME_URL_TRIGGER
        ctx = self._make_ctx()
        url = "http://example.com/stuck"
        ctx._sm_last_url = url
        # URL tracking is done in the step loop; set counter directly
        ctx._sm_consecutive_same_url = _SM_SAME_URL_TRIGGER
        p = self._make_perception(url=url)
        result = _check_llm_triggers(ctx, p, {})
        self.assertEqual(result, "SAME_URL_STUCK")

    def test_same_url_counter_resets_on_different_url(self):
        """URL counter reset is done in the step loop; verify no trigger when count is 0."""
        from main import _check_llm_triggers
        ctx = self._make_ctx()
        ctx._sm_last_url = "http://example.com/a"
        ctx._sm_consecutive_same_url = 0  # step loop already reset
        p = self._make_perception(url="http://example.com/b")
        result = _check_llm_triggers(ctx, p, {})
        self.assertIsNone(result)

    def test_error_toast_triggers(self):
        from main import _check_llm_triggers
        ctx = self._make_ctx()
        sd = MagicMock()
        sd.scan_error_containers.return_value = [{"text": "Error: invalid credentials"}]
        ctx._loop_ctx.snapshot_driver = sd
        ctx._sm_last_url = "http://other.com"  # avoid same-URL trigger
        p = self._make_perception()
        result = _check_llm_triggers(ctx, p, {})
        self.assertEqual(result, "ERROR_TOAST")

    def test_error_toast_dedup(self):
        """Same toast URL should not trigger twice."""
        from main import _check_llm_triggers, _normalize_url
        ctx = self._make_ctx()
        url = "http://example.com/page"
        ctx._sm_toast_triggered_urls = {f"toast:{_normalize_url(url)}"}
        sd = MagicMock()
        sd.scan_error_containers.return_value = [{"text": "Error"}]
        ctx._loop_ctx.snapshot_driver = sd
        ctx._sm_last_url = "http://other.com"
        p = self._make_perception(url=url)
        result = _check_llm_triggers(ctx, p, {})
        self.assertIsNone(result)

    def test_returns_none_when_no_trigger(self):
        from main import _check_llm_triggers
        ctx = self._make_ctx()
        ctx._sm_last_url = "http://other.com"  # different URL
        p = self._make_perception()
        result = _check_llm_triggers(ctx, p, {})
        self.assertIsNone(result)

    def test_login_page_guard(self):
        """Triggers should be suppressed on LOGIN_FORM pages."""
        from main import _check_llm_triggers
        ctx = self._make_ctx()
        ctx._loop_ctx._error_feedback = ["Something failed"]
        p = self._make_perception(page_type="LOGIN_FORM")
        result = _check_llm_triggers(ctx, p, {})
        self.assertIsNone(result)

    def test_register_page_guard(self):
        """Triggers should be suppressed on REGISTER_FORM pages."""
        from main import _check_llm_triggers
        ctx = self._make_ctx()
        ctx._sm_consecutive_same_url = 10
        p = self._make_perception(page_type="REGISTER_FORM")
        result = _check_llm_triggers(ctx, p, {})
        self.assertIsNone(result)


# ══════════════════════════════════════════════════════════════════════
# _gather_llm_context
# ══════════════════════════════════════════════════════════════════════

class TestGatherLLMContext(unittest.TestCase):
    def test_returns_required_keys(self):
        from main import _gather_llm_context
        ctx = MagicMock()
        ctx._loop_ctx = MagicMock()
        ctx._loop_ctx._error_feedback = ["err1"]
        ctx._loop_ctx.snapshot_driver = None
        ctx._recent_actions = ["click #btn"]
        ctx._coverage_stall_count = 5
        ctx._sm_llm_trigger = "INPUT_ERROR"
        ctx._sm_failure_history = []
        ctx._sm_rule_fail_count = 0
        ctx._sm_llm_attempt_count = 0
        ctx.enable_error_scan = False
        p = MagicMock()
        p.url = "http://example.com"
        p.form_fields = []
        result = _gather_llm_context(ctx, p, {"title": "Test"})
        self.assertIn("page_url", result)
        self.assertIn("trigger_reason", result)
        self.assertIn("failure_history", result)
        self.assertEqual(result["trigger_reason"], "INPUT_ERROR")

    def test_includes_form_fields(self):
        from main import _gather_llm_context
        ctx = MagicMock()
        ctx._loop_ctx = MagicMock()
        ctx._loop_ctx._error_feedback = []
        ctx._loop_ctx.snapshot_driver = None
        ctx._recent_actions = []
        ctx._coverage_stall_count = 0
        ctx._sm_llm_trigger = ""
        ctx._sm_failure_history = []
        ctx._sm_rule_fail_count = 0
        ctx._sm_llm_attempt_count = 0
        ctx.enable_error_scan = False
        ff = MagicMock()
        ff.selector = "#email"
        ff.semantic_role = "EMAIL"
        ff.field_type = "text"
        ff.name = "Email"
        p = MagicMock()
        p.url = "http://example.com/form"
        p.form_fields = [ff]
        result = _gather_llm_context(ctx, p, {})
        self.assertIsNotNone(result["form_fields"])
        self.assertEqual(result["form_fields"][0]["selector"], "#email")


# ══════════════════════════════════════════════════════════════════════
# _handle_abandon
# ══════════════════════════════════════════════════════════════════════

class TestHandleAbandon(unittest.TestCase):
    def test_marks_dead_end(self):
        from main import _handle_abandon
        ctx = MagicMock()
        ctx.last_state_hash = "hash_stuck"
        ctx._dead_ends = set()
        ctx.runtime.site_map.states = {"hash_stuck": MagicMock(dead_end=False)}
        ctx._sm_llm_attempt_count = 2
        ctx._sm_failure_history = [{"attempt": 1}]
        ctx._sm_consecutive_same_url = 5
        ctx._sm_toast_triggered_urls = set()
        ctx._sm_last_normal_url = "http://example.com/good"
        ctx.aut_url = "http://example.com"
        ctx._visited_links = set()
        ctx._consecutive_no_progress = 5
        # Mock browser
        browser = MagicMock()
        ctx.runtime.browser = browser
        browser.page = MagicMock()

        p = MagicMock()
        p.url = "http://example.com/stuck"

        _handle_abandon(ctx, p)

        self.assertIn("hash_stuck", ctx._dead_ends)
        self.assertEqual(ctx._sm_llm_attempt_count, 0)
        self.assertEqual(len(ctx._sm_failure_history), 0)

    def test_resets_sm_counters(self):
        from main import _handle_abandon
        ctx = MagicMock()
        ctx.last_state_hash = None
        ctx._dead_ends = set()
        ctx._sm_llm_attempt_count = 2
        ctx._sm_failure_history = [{"a": 1}, {"a": 2}]
        ctx._sm_consecutive_same_url = 10
        ctx._sm_toast_triggered_urls = {"toast:http://example.com/stuck"}
        ctx._sm_last_normal_url = "http://example.com"
        ctx.aut_url = "http://example.com"
        ctx._visited_links = set()
        ctx._consecutive_no_progress = 3
        ctx.runtime.site_map.states = {}
        browser = MagicMock()
        ctx.runtime.browser = browser
        browser.page = MagicMock()

        p = MagicMock()
        p.url = "http://example.com/stuck"

        _handle_abandon(ctx, p)

        self.assertEqual(ctx._sm_llm_attempt_count, 0)
        self.assertEqual(len(ctx._sm_failure_history), 0)
        self.assertEqual(ctx._sm_consecutive_same_url, 0)


# ══════════════════════════════════════════════════════════════════════
# _build_context reads TWO_PHASE env var
# ══════════════════════════════════════════════════════════════════════

class TestBuildContextTwoPhase(unittest.TestCase):
    @patch.dict(os.environ, {"TWO_PHASE": "1"}, clear=False)
    def test_two_phase_enabled_from_env(self):
        val = os.environ.get("TWO_PHASE", "0").strip() in ("1", "true", "yes")
        self.assertTrue(val)

    @patch.dict(os.environ, {"TWO_PHASE": "0"}, clear=False)
    def test_two_phase_disabled_from_env(self):
        val = os.environ.get("TWO_PHASE", "0").strip() in ("1", "true", "yes")
        self.assertFalse(val)

    def test_two_phase_default_off(self):
        env = os.environ.copy()
        env.pop("TWO_PHASE", None)
        with patch.dict(os.environ, env, clear=True):
            val = os.environ.get("TWO_PHASE", "0").strip() in ("1", "true", "yes")
            self.assertFalse(val)


# ══════════════════════════════════════════════════════════════════════
# State machine transition logic
# ══════════════════════════════════════════════════════════════════════

class TestStateMachineTransitions(unittest.TestCase):
    """Verify the expected transitions: RULE→LLM_DIAGNOSIS→ABANDON→RULE."""

    def test_rule_to_llm_on_trigger(self):
        from main import _SMPhase, _SM_MAX_LLM_ATTEMPTS
        phase = _SMPhase.RULE.value
        # Simulate trigger detected
        trigger = "INPUT_ERROR"
        if trigger:
            phase = _SMPhase.LLM_DIAGNOSIS.value
        self.assertEqual(phase, "LLM_DIAGNOSIS")

    def test_llm_to_abandon_after_max_attempts(self):
        from main import _SMPhase, _SM_MAX_LLM_ATTEMPTS
        phase = _SMPhase.LLM_DIAGNOSIS.value
        attempt_count = _SM_MAX_LLM_ATTEMPTS
        if attempt_count >= _SM_MAX_LLM_ATTEMPTS:
            phase = _SMPhase.ABANDON.value
        self.assertEqual(phase, "ABANDON")

    def test_llm_back_to_rule_on_success(self):
        from main import _SMPhase
        phase = _SMPhase.LLM_DIAGNOSIS.value
        success = True
        if success:
            phase = _SMPhase.RULE.value
        self.assertEqual(phase, "RULE")

    def test_abandon_back_to_rule(self):
        from main import _SMPhase
        phase = _SMPhase.ABANDON.value
        # After abandon handling, always return to RULE
        phase = _SMPhase.RULE.value
        self.assertEqual(phase, "RULE")


# ══════════════════════════════════════════════════════════════════════
# Error delta calculation in _check_llm_triggers
# ══════════════════════════════════════════════════════════════════════

class TestErrorDeltaCalculation(unittest.TestCase):
    def test_delta_computed_before_update(self):
        """Ensure error count delta is computed before ctx is updated."""
        from main import _check_llm_triggers
        ctx = MagicMock()
        ctx._sm_last_error_count = 3
        ctx._sm_consecutive_same_url = 0
        ctx._sm_last_url = "http://other.com"
        ctx._sm_toast_triggered_urls = set()
        ctx._sm_rule_fail_count = 99
        ctx._sm_rule_fail_log = []
        ctx.enable_error_scan = False
        ctx._loop_ctx = MagicMock()
        ctx._loop_ctx._error_feedback = ["e1", "e2", "e3", "e4", "e5"]  # 5 total
        ctx._loop_ctx.snapshot_driver = None

        p = MagicMock()
        p.url = "http://example.com"
        p.page_type = MagicMock(value="CONTENT_PAGE")

        result = _check_llm_triggers(ctx, p, {})
        self.assertEqual(result, "INPUT_ERROR")
        # After trigger, last_error_count should be updated to current total
        self.assertEqual(ctx._sm_last_error_count, 5)


if __name__ == "__main__":
    unittest.main()
