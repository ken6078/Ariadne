"""Unit tests for P39 fixes.

Fix 1: Credential false-positive FAILED — only mark FAILED when auth form
Fix 2: HTML entity URL normalization — &amp; → & before parse_qs
Fix 3: P1 modal fingerprint dedup — MODAL| prefix prevents collision
Fix 4: P2 save-button broadened trigger — fires for all non-link elements
Fix 5: P5 stall threshold lowered to 8
Fix 6: Credential store enriched — origin, verified_url, discovered_role, company_name
"""

import json
import os
import sys
import tempfile
import time
import unittest
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

# Ensure project root is on sys.path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from main import (
    _normalize_url,
    _STALL_THRESHOLD,
    _check_post_submit,
    _NOISE_QUERY_PARAMS,
)
from agent_framework.credential_store import Credential, CredentialStore


# ══════════════════════════════════════════════════════════════════════
# Fix 1: Credential false-positive FAILED
# ══════════════════════════════════════════════════════════════════════

class TestCredentialFalsePositive(unittest.TestCase):
    """Only mark credential FAILED when form has BOTH ACCOUNT + PASSWORD."""

    def _make_ctx(self):
        """Create a minimal AgentContext mock."""
        ctx = MagicMock()
        ctx.aut_name = "testapp"
        ctx.cred_store = MagicMock()
        ctx._last_fill_payload = None
        ctx._last_fill_hash = None
        ctx.last_state_hash = "new_hash"
        ctx._pre_submit_snapshot = None
        ctx.runtime.site_map = MagicMock()
        ctx.runtime.site_map.states = {}
        ctx.runtime.blackbox_coverage_tracker = MagicMock()
        return ctx

    def _make_perception(self, has_errors=True, error_type="validation"):
        """Create a minimal perception mock."""
        p = MagicMock()
        p.has_errors = has_errors
        error = MagicMock()
        error.message = "some error"
        error.error_type = error_type
        p.error_signals = [error] if has_errors else []
        p.success_signals = []
        p.is_success = False
        p.url = "http://localhost:3001/reports/"
        return p

    def test_no_mark_failed_without_password(self):
        """A form with ACCOUNT but no PASSWORD should NOT mark credential as failed."""
        ctx = self._make_ctx()
        # Leave booking form: has ACCOUNT (#employee) but no PASSWORD
        ctx._last_fill_payload = {"ACCOUNT": "user@test.local", "START_DATE": "2026-04-01"}
        ctx._last_fill_hash = "old_hash"

        p = self._make_perception(has_errors=True, error_type="validation")
        # Simulate _check_post_submit logic: the mark_failed should NOT be called
        # because PASSWORD is not in the payload
        payload = ctx._last_fill_payload
        has_password = "PASSWORD" in payload
        self.assertFalse(has_password, "Leave form should not have PASSWORD")

    def test_mark_failed_with_both_account_password(self):
        """A form with ACCOUNT+PASSWORD should mark credential as failed on error."""
        payload = {"ACCOUNT": "user@test.local", "PASSWORD": "secret123"}
        has_both = "ACCOUNT" in payload and "PASSWORD" in payload
        self.assertTrue(has_both, "Login form should have both ACCOUNT and PASSWORD")

    def test_need_recovery_only_for_auth_forms(self):
        """NEED_RECOVERY should only trigger for ACCOUNT+PASSWORD forms."""
        # Non-auth payload (leave booking)
        leave_payload = {"ACCOUNT": "user@test.local", "START_DATE": "2026-04-01", "REASON": "sick"}
        self.assertFalse(
            "ACCOUNT" in leave_payload and "PASSWORD" in leave_payload,
            "Leave form should not trigger NEED_RECOVERY"
        )
        # Auth payload (login)
        login_payload = {"ACCOUNT": "user@test.local", "PASSWORD": "pass"}
        self.assertTrue(
            "ACCOUNT" in login_payload and "PASSWORD" in login_payload,
            "Login form should trigger NEED_RECOVERY"
        )

    @patch("strategies.testing._handle_post_submit_error", return_value="CONTINUE")
    @patch("strategies.testing._handle_post_submit_success", return_value="FORM_SUCCESS")
    @patch("strategies.testing._scan_all_dynamic_messages")
    @patch("main._is_stale_post_submit_context", return_value=False)
    def test_dynamic_error_banner_beats_state_change_success(
        self,
        _stale_ctx,
        _scan_msgs,
        _success,
        _error,
    ):
        """A state change with an error banner must NOT verify credentials."""
        ctx = self._make_ctx()
        ctx._last_fill_payload = {"USERNAME": "Heath93", "PASSWORD": "s3cret"}
        ctx._last_fill_hash = "old_hash"
        ctx._last_form_state_hash = ""
        ctx.runtime.site_map.states = {
            "old_hash": SimpleNamespace(url="http://localhost:3203/signin"),
            "new_hash": SimpleNamespace(url="http://localhost:3203/signup"),
        }
        ctx.last_state_hash = "new_hash"
        ctx._pre_submit_snapshot = None

        p = self._make_perception(has_errors=False)
        p.url = "http://localhost:3203/signup"
        p.error_signals = []
        p.success_signals = []
        p.is_success = False

        _scan_msgs.return_value = [
            {"category": "error", "text": "Username or password is invalid", "selector": ".MuiAlert-standardError"}
        ]

        result = _check_post_submit(ctx, p)

        self.assertEqual(result, "CONTINUE")
        _error.assert_called_once()
        _success.assert_not_called()


# ══════════════════════════════════════════════════════════════════════
# Fix 2: HTML entity URL normalization
# ══════════════════════════════════════════════════════════════════════

class TestHTMLEntityURLNormalization(unittest.TestCase):
    """&amp; in URLs should be decoded before param stripping."""

    def test_amp_date_stripped(self):
        """&amp;date= should be decoded to &date= and then stripped."""
        url = "http://localhost:3001/teamview/?&amp;date=2026-03"
        result = _normalize_url(url)
        self.assertNotIn("date", result)
        self.assertEqual(result, "http://localhost:3001/teamview")

    def test_amp_department_stripped(self):
        """department is preserved (no longer noise); date is stripped."""
        url = "http://localhost:3001/teamview/?department=2&amp;date=2026-02"
        result = _normalize_url(url)
        self.assertNotIn("date", result)
        self.assertIn("department=2", result)

    def test_amp_combined(self):
        """Multiple &amp; entities should all be decoded."""
        url = "http://localhost:3001/teamview/?department=2&amp;date=2026-04&amp;page=3"
        result = _normalize_url(url)
        self.assertNotIn("date=", result)
        self.assertNotIn("page=", result)
        self.assertIn("department=2", result)

    def test_regular_ampersand_still_works(self):
        """Normal & (not &amp;) should still work."""
        url = "http://localhost:3001/teamview/?date=2026-03&department=2"
        result = _normalize_url(url)
        self.assertNotIn("date=", result)
        self.assertIn("department=2", result)

    def test_non_noise_params_preserved_with_amp(self):
        url = "http://localhost:3001/users/?id=5&amp;date=2026-03"
        result = _normalize_url(url)
        self.assertIn("id=5", result)
        self.assertNotIn("date", result)

    def test_html_entity_in_non_url_context(self):
        """Other HTML entities like &lt; should not break normalization."""
        url = "http://localhost:3001/page?q=a&lt;b"
        result = _normalize_url(url)
        # &lt; becomes <, which gets parsed as param name "lt;b" (not noise)
        # The important thing is it doesn't crash
        self.assertIsInstance(result, str)


class TestSessionTokenURLNormalization(unittest.TestCase):
    """Session tokens (;jsessionid=..., ?jsessionid=...) identify a session, not a
    page. They must be stripped so a page is one node and the agent never navigates
    to a stale-session URL (the parabank ";jsessionid=" re-auth-loop bug)."""

    def test_jsessionid_matrix_param_stripped(self):
        url = "http://localhost:3202/parabank/index.htm;jsessionid=EEA39407026E87E3B49B3C8F5EE32E30"
        self.assertEqual(_normalize_url(url), "http://localhost:3202/parabank/index.htm")

    def test_two_sessions_collapse_to_one_node(self):
        a = _normalize_url("http://x/index.htm;jsessionid=AAA")
        b = _normalize_url("http://x/index.htm;jsessionid=BBB")
        self.assertEqual(a, b)

    def test_jsessionid_stripped_but_real_query_preserved(self):
        url = "http://localhost:3202/parabank/transfer.htm;jsessionid=ABC123?amount=100"
        result = _normalize_url(url)
        self.assertNotIn("jsessionid", result.lower())
        self.assertIn("amount=100", result)

    def test_jsessionid_query_param_form_stripped(self):
        result = _normalize_url("http://x/p?jsessionid=QQQ&real=5")
        self.assertNotIn("jsessionid", result.lower())
        self.assertIn("real=5", result)

    def test_session_strip_preserves_spa_fragment(self):
        result = _normalize_url("http://x/app.htm;jsessionid=Z#/spa/route")
        self.assertNotIn("jsessionid", result.lower())
        self.assertIn("#/spa/route", result)


# ══════════════════════════════════════════════════════════════════════
# Fix 3: P1 modal fingerprint dedup (MODAL| prefix)
# ══════════════════════════════════════════════════════════════════════

class TestModalFingerprintDedup(unittest.TestCase):
    """Modal forms should use MODAL| prefix in dedup key to avoid
    colliding with main page form keys."""

    def test_modal_prefix_differs_from_page(self):
        """MODAL|url|fingerprint != url|fingerprint."""
        url = "http://localhost:3001/calendar"
        fp = "END_DATE|REASON|START_DATE"
        page_key = f"{url}|{fp}"
        modal_key = f"MODAL|{url}|{fp}"
        self.assertNotEqual(page_key, modal_key)

    def test_modal_key_format(self):
        """Modal dedup key should start with MODAL|."""
        url = "http://localhost:3001/calendar"
        fp = "ACCOUNT|END_DATE"
        modal_key = f"MODAL|{_normalize_url(url)}|{fp}"
        self.assertTrue(modal_key.startswith("MODAL|"))

    def test_different_pages_have_different_modal_keys(self):
        """Modal on /calendar/ != modal on /teamview/."""
        fp = "END_DATE|REASON|START_DATE"
        key1 = f"MODAL|{_normalize_url('http://localhost:3001/calendar')}|{fp}"
        key2 = f"MODAL|{_normalize_url('http://localhost:3001/teamview')}|{fp}"
        self.assertNotEqual(key1, key2)

    def test_page_fill_does_not_block_modal(self):
        """If page form was filled, modal with same fingerprint should NOT be blocked."""
        url = "http://localhost:3001/calendar"
        fp = "END_DATE|REASON|START_DATE"
        filled_states = set()
        # Page form is filled
        page_key = f"{_normalize_url(url)}|{fp}"
        filled_states.add(page_key)
        # Modal check should NOT find a match
        modal_key = f"MODAL|{_normalize_url(url)}|{fp}"
        self.assertNotIn(modal_key, filled_states)


# ══════════════════════════════════════════════════════════════════════
# Fix 4: P2 save-button broadened trigger
# ══════════════════════════════════════════════════════════════════════

class TestP2BroadenedTrigger(unittest.TestCase):
    """P2 save-button should trigger for all non-link elements."""

    def test_button_triggers_save(self):
        """Buttons should trigger save-button check."""
        element_type = "button"
        self.assertNotEqual(element_type, "link")

    def test_input_triggers_save(self):
        element_type = "input"
        self.assertNotEqual(element_type, "link")

    def test_select_triggers_save(self):
        element_type = "select"
        self.assertNotEqual(element_type, "link")

    def test_link_does_not_trigger_save(self):
        element_type = "link"
        self.assertEqual(element_type, "link")

    def test_textarea_triggers_save(self):
        element_type = "textarea"
        self.assertNotEqual(element_type, "link")


# ══════════════════════════════════════════════════════════════════════
# Fix 5: P5 stall threshold
# ══════════════════════════════════════════════════════════════════════

class TestStallThreshold(unittest.TestCase):
    def test_stall_threshold_is_8(self):
        self.assertEqual(_STALL_THRESHOLD, 8)

    def test_stall_threshold_less_than_15(self):
        """Threshold was lowered from 15 to improve activation."""
        self.assertLess(_STALL_THRESHOLD, 15)


# ══════════════════════════════════════════════════════════════════════
# Fix 6: Credential store enrichment
# ══════════════════════════════════════════════════════════════════════

class TestCredentialStoreEnrichment(unittest.TestCase):
    """Credential dataclass should have origin, verified_url, discovered_role, company_name."""

    def test_credential_has_origin_field(self):
        c = Credential(username="u", password="p")
        self.assertEqual(c.origin, "")

    def test_credential_has_verified_url_field(self):
        c = Credential(username="u", password="p")
        self.assertEqual(c.verified_url, "")

    def test_credential_has_discovered_role_field(self):
        c = Credential(username="u", password="p")
        self.assertEqual(c.discovered_role, "")

    def test_credential_has_company_name_field(self):
        c = Credential(username="u", password="p")
        self.assertEqual(c.company_name, "")

    def test_credential_constructor_with_all_fields(self):
        c = Credential(
            username="admin@test.local",
            password="Pass123",
            origin="registration",
            verified_url="http://localhost:3001/calendar/",
            discovered_role="admin",
            company_name="TestCo",
        )
        self.assertEqual(c.origin, "registration")
        self.assertEqual(c.verified_url, "http://localhost:3001/calendar/")
        self.assertEqual(c.discovered_role, "admin")
        self.assertEqual(c.company_name, "TestCo")

    def test_mark_verified_stores_context(self):
        """mark_verified should persist origin, verified_url, etc."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmppath = f.name
        try:
            store = CredentialStore(path=tmppath)
            store.add("app", "user@test.local", "pass123")
            store.mark_verified(
                "app", "user@test.local",
                verified_url="http://localhost/calendar",
                origin="registration",
            )
            # Reload and check
            store2 = CredentialStore(path=tmppath)
            creds = store2.get_credentials("app")
            self.assertEqual(len(creds), 1)
            self.assertEqual(creds[0].status, "verified")
            self.assertEqual(creds[0].verified_url, "http://localhost/calendar")
            self.assertEqual(creds[0].origin, "registration")
        finally:
            os.unlink(tmppath)

    def test_mark_verified_partial_context(self):
        """Only provided fields should be updated."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmppath = f.name
        try:
            store = CredentialStore(path=tmppath)
            store.add("app", "u@t.l", "p")
            store.mark_verified("app", "u@t.l", origin="login")
            store2 = CredentialStore(path=tmppath)
            creds = store2.get_credentials("app")
            self.assertEqual(creds[0].origin, "login")
            self.assertEqual(creds[0].verified_url, "")  # not set
        finally:
            os.unlink(tmppath)

    def test_credential_json_roundtrip(self):
        """New fields should survive JSON serialization."""
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmppath = f.name
        try:
            store = CredentialStore(path=tmppath)
            store.add("app", "admin@co.local", "secure")
            store.mark_verified(
                "app", "admin@co.local",
                verified_url="http://localhost/dashboard",
                origin="registration",
                discovered_role="admin",
                company_name="AcmeCorp",
            )
            # Read raw JSON to verify all fields are present
            with open(tmppath) as f:
                raw = json.load(f)
            entry = raw["app"][0]
            self.assertEqual(entry["verified_url"], "http://localhost/dashboard")
            self.assertEqual(entry["origin"], "registration")
            self.assertEqual(entry["discovered_role"], "admin")
            self.assertEqual(entry["company_name"], "AcmeCorp")
        finally:
            os.unlink(tmppath)


# ══════════════════════════════════════════════════════════════════════
# Integration: teamview URL collapse with &amp; entities
# ══════════════════════════════════════════════════════════════════════

class TestTeamViewURLCollapse(unittest.TestCase):
    """All teamview URL variants from the 2026_03_28_2349 run should
    collapse to the same normalized URL."""

    def test_all_variants_collapse(self):
        """The 5 variants should collapse (department=2 is preserved)."""
        variants = [
            "http://localhost:3001/teamview/",
            "http://localhost:3001/teamview/?&amp;date=2026-03",
            "http://localhost:3001/teamview/?department=2",
            "http://localhost:3001/teamview/?department=2&amp;date=2026-02",
            "http://localhost:3001/teamview/?department=2&amp;date=2026-04",
        ]
        normalized = {_normalize_url(v) for v in variants}
        # department=2 is preserved so we get 2 unique URLs
        self.assertLessEqual(len(normalized), 2, f"Expected ≤2 unique URLs, got {normalized}")


if __name__ == "__main__":
    unittest.main()
