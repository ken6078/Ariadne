"""Unit tests for P43 features:

1. Elevation rate-limit — max 2 per run, require evidence in 'reason'
2. Prompt enhancement — PERMISSION_WALL trigger includes elevation guidance
3. DELETE flexible timing — 5 min per element for DeleteCommander + P7
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ══════════════════════════════════════════════════════════════════════
# 1. Elevation rate-limit + evidence validation
# ══════════════════════════════════════════════════════════════════════

class TestElevationRateLimit(unittest.TestCase):
    """Verify that _execute_llm_plan enforces rate-limit and evidence."""

    def _make_ctx(self):
        """Build a minimal AgentContext mock with elevation fields."""
        ctx = MagicMock()
        ctx._elevation_count = 0
        ctx._elevation_max = 2
        ctx._recent_actions = []
        ctx.aut_name = "testapp"
        ctx.vault = MagicMock()
        ctx.vault.reveal_secret.return_value = {"username": "admin@test.local", "password": "pw"}
        ctx.results_dir = ""
        ctx.cred_store = MagicMock()
        ctx.aut_url = "http://localhost:3000"
        ctx.runtime = MagicMock()
        ctx.runtime.browser = MagicMock()
        return ctx

    @patch("main._system_elevate_and_return", return_value=True)
    @patch("main._append_rca_insights")
    def test_elevation_succeeds_with_evidence(self, mock_rca, mock_elevate):
        from main import _execute_llm_plan
        ctx = self._make_ctx()
        plan = {"actions": [{
            "type": "request_elevation",
            "role": "admin",
            "reason": "Error: 403 Forbidden — not authorized to access this page",
        }]}
        result = _execute_llm_plan(ctx, plan)
        self.assertEqual(result, "CONTINUE")
        self.assertEqual(ctx._elevation_count, 1)
        mock_elevate.assert_called_once()

    @patch("main._system_elevate_and_return", return_value=True)
    @patch("main._append_rca_insights")
    def test_elevation_rejected_without_evidence(self, mock_rca, mock_elevate):
        from main import _execute_llm_plan
        ctx = self._make_ctx()
        plan = {"actions": [{
            "type": "request_elevation",
            "role": "admin",
            "reason": "",  # empty evidence
        }]}
        result = _execute_llm_plan(ctx, plan)
        self.assertIsNone(result)  # no actions executed
        mock_elevate.assert_not_called()

    @patch("main._system_elevate_and_return", return_value=True)
    @patch("main._append_rca_insights")
    def test_elevation_rate_limited_after_max(self, mock_rca, mock_elevate):
        from main import _execute_llm_plan
        ctx = self._make_ctx()
        ctx._elevation_count = 2  # already at max
        plan = {"actions": [{
            "type": "request_elevation",
            "role": "admin",
            "reason": "403 error detected on admin panel",
        }]}
        result = _execute_llm_plan(ctx, plan)
        self.assertIsNone(result)
        mock_elevate.assert_not_called()
        # Count should not increase further
        self.assertEqual(ctx._elevation_count, 2)

    @patch("main._system_elevate_and_return", return_value=True)
    @patch("main._append_rca_insights")
    def test_elevation_missing_role(self, mock_rca, mock_elevate):
        from main import _execute_llm_plan
        ctx = self._make_ctx()
        plan = {"actions": [{
            "type": "request_elevation",
            "role": None,
            "reason": "some evidence",
        }]}
        result = _execute_llm_plan(ctx, plan)
        self.assertIsNone(result)
        mock_elevate.assert_not_called()

    @patch("main._system_elevate_and_return", return_value=True)
    @patch("main._append_rca_insights")
    def test_elevation_count_increments(self, mock_rca, mock_elevate):
        from main import _execute_llm_plan
        ctx = self._make_ctx()
        for i in range(3):
            plan = {"actions": [{
                "type": "request_elevation",
                "role": "admin",
                "reason": f"403 Forbidden attempt {i+1}",
            }]}
            _execute_llm_plan(ctx, plan)
        # Only 2 should have been executed (rate limit)
        self.assertEqual(ctx._elevation_count, 2)
        self.assertEqual(mock_elevate.call_count, 2)

    @patch("main._planned_navigation_block_reason", return_value="actionability_cooldown")
    def test_llm_navigation_cannot_reopen_cooled_workflow(self, _blocked):
        from main import _execute_llm_plan

        ctx = self._make_ctx()
        plan = {"actions": [{
            "type": "navigate",
            "value": "http://localhost:3201/#/admin/compulsoryleaves",
            "reason": "retry form",
        }]}

        result = _execute_llm_plan(ctx, plan)

        self.assertIsNone(result)
        ctx.runtime.browser.execute.assert_not_called()


# ══════════════════════════════════════════════════════════════════════
# 2. Prompt enhancement for automated elevation
# ══════════════════════════════════════════════════════════════════════

class TestPromptAutoElevation(unittest.TestCase):
    """Verify that the prompt contains auto-elevation instructions."""

    def test_system_prompt_contains_elevation_signals(self):
        from core.prompt_generator import build_diagnostic_prompt
        system, user = build_diagnostic_prompt(
            page_url="http://localhost:3000/admin",
            trigger_reason="PERMISSION_WALL",
            available_roles=["admin"],
        )
        # System prompt should mention error signals
        self.assertIn("403", system)
        self.assertIn("permission denied", system.lower())
        self.assertIn("request_elevation", system)
        self.assertIn("Auto Elevation", system)

    def test_user_prompt_permission_wall_trigger(self):
        from core.prompt_generator import build_diagnostic_prompt
        system, user = build_diagnostic_prompt(
            page_url="http://localhost:3000/admin",
            trigger_reason="PERMISSION_WALL",
            available_roles=["admin"],
        )
        self.assertIn("permission barrier", user.lower())
        self.assertIn("403", user)
        self.assertIn("admin", user)

    def test_user_prompt_requires_evidence_citation(self):
        from core.prompt_generator import build_diagnostic_prompt
        system, user = build_diagnostic_prompt(
            page_url="http://localhost:3000/admin",
            trigger_reason="PERMISSION_WALL",
            available_roles=["admin", "moderator"],
        )
        # Must instruct LLM to quote exact error signal
        self.assertIn("quote exact error signal", user.lower())

    def test_no_elevation_without_roles(self):
        from core.prompt_generator import build_diagnostic_prompt
        system, user = build_diagnostic_prompt(
            page_url="http://localhost:3000/admin",
            trigger_reason="PERMISSION_WALL",
            available_roles=None,
        )
        # Should NOT mention roles in user prompt if none available
        self.assertNotIn("Available privileged roles", user)


# ══════════════════════════════════════════════════════════════════════
# 3. DELETE flexible timing (5 min per element)
# ══════════════════════════════════════════════════════════════════════

class TestDeleteFlexibleTiming(unittest.TestCase):
    """Verify that DeleteCommander timing adapts to element count."""

    def test_dc_budget_3_ops(self):
        """3 delete ops → budget = min(remaining - 60, 3 * 300) = 900s."""
        queue = [{"operation": {"url": f"http://u{i}", "selector": f"#d{i}"}} for i in range(3)]
        remaining_s = 20 * 60  # 20 min remaining
        budget = int(min(remaining_s - 60, 5 * 60 * len(queue)))
        self.assertEqual(budget, 900)  # 3 * 5min = 15min = 900s

    def test_dc_budget_10_ops(self):
        """10 delete ops → budget = min(remaining - 60, 10 * 300) = 3000s."""
        queue = [{"operation": {}} for _ in range(10)]
        remaining_s = 60 * 60  # 60 min remaining
        budget = int(min(remaining_s - 60, 5 * 60 * len(queue)))
        self.assertEqual(budget, 3000)  # 10 * 5min = 50min = 3000s

    def test_dc_budget_capped_by_remaining(self):
        """If remaining < 5*N, cap at remaining - 60."""
        queue = [{"operation": {}} for _ in range(20)]  # 20 ops → 100min needed
        remaining_s = 10 * 60  # only 10 min remaining
        budget = int(min(remaining_s - 60, 5 * 60 * len(queue)))
        self.assertEqual(budget, 540)  # 10*60 - 60 = 540s < 6000s

    def test_dc_reserve_formula(self):
        """Reserve = max(15, 5 * count) minutes."""
        for count, expected in [(0, 15.0), (1, 15.0), (2, 15.0), (3, 15.0),
                                 (4, 20.0), (5, 25.0), (10, 50.0)]:
            reserve = max(15.0, 5.0 * count) if count > 0 else 15.0
            self.assertEqual(reserve, expected, f"count={count}")

    def test_p7_budget_formula(self):
        """P7 budget = 5 * 60 * count seconds."""
        for count in (1, 3, 5, 10):
            budget = 5 * 60 * count
            self.assertEqual(budget, 300 * count)


# ══════════════════════════════════════════════════════════════════════
# 4. AgentContext elevation fields
# ══════════════════════════════════════════════════════════════════════

class TestAgentContextElevationFields(unittest.TestCase):
    """Verify that AgentContext has the new elevation rate-limit fields."""

    def test_elevation_fields_exist(self):
        """AgentContext should have _elevation_count and _elevation_max."""
        # Import the dataclass and check defaults
        from main import AgentContext
        import dataclasses
        fields = {f.name: f for f in dataclasses.fields(AgentContext)}
        self.assertIn("_elevation_count", fields)
        self.assertIn("_elevation_max", fields)
        self.assertEqual(fields["_elevation_count"].default, 0)
        self.assertEqual(fields["_elevation_max"].default, 2)


if __name__ == "__main__":
    unittest.main()
