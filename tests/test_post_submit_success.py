"""Tests for post-submit success trust gating and bidirectional verification."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class TestBidirectionalVerification(unittest.TestCase):
    def test_verify_bidirectional_ignores_filter_only_payloads(self):
        from strategies.recovery import _verify_bidirectional

        ctx = MagicMock()
        payload = {"SELECT": "enabled", "NUMBER": "50"}

        result = _verify_bidirectional(ctx, payload, "http://localhost/admin/manage/users/edit")

        self.assertFalse(result)
        ctx.runtime.browser.execute.assert_not_called()


class TestPostSubmitSuccessTrust(unittest.TestCase):
    def _make_ctx(self):
        ctx = MagicMock()
        ctx.runtime.site_map = MagicMock()
        ctx.runtime.site_map.states = {
            "oldhash": SimpleNamespace(url="http://localhost/admin/manage/users", success_captured=False),
        }
        ctx.enable_interaction_tree = False
        ctx._interaction_tree = MagicMock()
        ctx._data_recorder = MagicMock()
        ctx.cred_store = MagicMock()
        ctx.runtime.resource_pool = MagicMock()
        ctx.aut_name = "nodebb"
        return ctx

    @patch("strategies.testing._run_adversarial_variants")
    @patch("strategies.testing._verify_bidirectional", return_value=False)
    def test_unverified_manage_success_skips_payload_persistence(self, _verify, _variants):
        from strategies.testing import _handle_post_submit_success

        ctx = self._make_ctx()
        p = MagicMock(url="http://localhost/admin/manage/users", success_signals=["dashboard"])
        payload = {
            "EMAIL": "testuser@test.local",
            "USERNAME": "user123",
            "NUMBER": "50",
            "SELECT": "enabled",
        }

        result = _handle_post_submit_success(
            ctx, p, payload, "oldhash", "newhash", True, None,
        )

        self.assertEqual(result, "FORM_SUCCESS")
        ctx.runtime.site_map.record_payload.assert_not_called()
        _variants.assert_not_called()
        self.assertFalse(ctx.runtime.site_map.states["oldhash"].success_captured)
        ctx._data_recorder.record_form_test_case.assert_called_once()
        self.assertEqual(
            ctx._data_recorder.record_form_test_case.call_args.kwargs["result"],
            "unverified_success",
        )

    @patch("main._persist_graph")
    @patch("strategies.testing._run_adversarial_variants")
    @patch("strategies.testing._verify_bidirectional", return_value=True)
    def test_verified_manage_success_persists_payload(self, _verify, _variants, _persist_graph):
        from strategies.testing import _handle_post_submit_success

        ctx = self._make_ctx()
        p = MagicMock(url="http://localhost/admin/manage/categories", success_signals=["dashboard"])
        payload = {"TITLE": "category-abc-123"}

        result = _handle_post_submit_success(
            ctx, p, payload, "oldhash", "newhash", True, None,
        )

        self.assertEqual(result, "FORM_SUCCESS")
        ctx.runtime.site_map.record_payload.assert_called_once_with("oldhash", "newhash", payload)
        _persist_graph.assert_called_once()
        _variants.assert_called_once()
        self.assertTrue(ctx.runtime.site_map.states["oldhash"].success_captured)
        self.assertEqual(
            ctx._data_recorder.record_form_test_case.call_args.kwargs["result"],
            "success",
        )

    @patch("main._get_active_workflow_replay_cooldown", return_value={"reason": "completed_transition"})
    @patch("main._mark_completed_workflow_transition", return_value=True)
    @patch("main._record_family_value_event")
    @patch("main._persist_graph")
    @patch("strategies.testing._run_adversarial_variants")
    def test_write_form_success_cools_completed_source(
        self, mock_variants, _persist, _event, mock_complete, mock_cooldown
    ):
        from strategies.testing import _handle_post_submit_success

        ctx = self._make_ctx()
        ctx.runtime.site_map.states["oldhash"].url = "http://localhost:3201/#/admin/invitation-edit"
        p = MagicMock(url="http://localhost:3201/#/admin/invitations", success_signals=["sent"])

        result = _handle_post_submit_success(
            ctx, p, {"EMAIL": "fresh@example.invalid"}, "oldhash", "newhash", True, None,
        )

        self.assertEqual(result, "FORM_SUCCESS")
        mock_complete.assert_called_once_with(
            ctx,
            "http://localhost:3201/#/admin/invitation-edit",
            "http://localhost:3201/#/admin/invitations",
            reason="post_submit_success",
        )
        mock_cooldown.assert_called_once_with(
            ctx,
            "http://localhost:3201/#/admin/invitation-edit",
        )
        mock_variants.assert_not_called()


if __name__ == "__main__":
    unittest.main()
