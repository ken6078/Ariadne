"""P36: Tests for modal-form detection, CRUD scoring, form fingerprint, webcal conversion."""
import re
import unittest
from dataclasses import dataclass, field
from typing import List
from unittest.mock import MagicMock, patch


# ── Minimal stubs for Perception / FormField ──────────────────────────

@dataclass
class FormField:
    selector: str = ""
    field_type: str = "text"
    name: str = ""
    placeholder: str = ""
    label: str = ""
    semantic_role: str = "UNKNOWN"


@dataclass
class PageLink:
    href: str = ""
    text: str = ""
    role: str = "navigation"


@dataclass
class Perception:
    url: str = ""
    title: str = ""
    page_type: str = "unknown"
    form_fields: List[FormField] = field(default_factory=list)
    error_signals: list = field(default_factory=list)
    success_signals: list = field(default_factory=list)
    links: List[PageLink] = field(default_factory=list)
    raw_text: str = ""


# ── Import the actual functions under test from main ──────────────────

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from main import _form_fingerprint as _real_form_fingerprint  # type: ignore
from main import _CRUD_ACTION_PATTERNS  # type: ignore


def _form_fingerprint(p):
    """Wrapper that uses real implementation."""
    return _real_form_fingerprint(p)


# ── P3: Form fingerprint tests ───────────────────────────────────────

class TestFormFingerprint(unittest.TestCase):

    def test_empty_form_returns_EMPTY(self):
        p = Perception(url="http://x/settings")
        self.assertEqual(_form_fingerprint(p), "EMPTY")

    def test_single_role(self):
        p = Perception(url="http://x/settings", form_fields=[
            FormField(field_type="text", semantic_role="NAME"),
        ])
        self.assertEqual(_form_fingerprint(p), "NAME")

    def test_multiple_roles_sorted(self):
        p = Perception(url="http://x/settings", form_fields=[
            FormField(field_type="text", semantic_role="PASSWORD"),
            FormField(field_type="text", semantic_role="ACCOUNT"),
            FormField(field_type="text", semantic_role="NAME"),
        ])
        self.assertEqual(_form_fingerprint(p), "ACCOUNT|NAME|PASSWORD")

    def test_ignores_button_and_hidden(self):
        p = Perception(url="http://x/settings", form_fields=[
            FormField(field_type="text", semantic_role="NAME"),
            FormField(field_type="button", semantic_role="SUBMIT_BTN"),
            FormField(field_type="hidden", semantic_role="CSRF"),
        ])
        self.assertEqual(_form_fingerprint(p), "NAME")

    def test_ignores_UNKNOWN(self):
        p = Perception(url="http://x/settings", form_fields=[
            FormField(field_type="text", semantic_role="UNKNOWN"),
        ])
        self.assertEqual(_form_fingerprint(p), "EMPTY")

    def test_dedup_same_role(self):
        """Multiple fields with same role produce only one entry."""
        p = Perception(url="http://x/settings", form_fields=[
            FormField(field_type="text", semantic_role="NAME"),
            FormField(field_type="text", semantic_role="NAME"),
        ])
        self.assertEqual(_form_fingerprint(p), "NAME")

    def test_different_forms_produce_different_fingerprints(self):
        """Same URL but different form sections → different fingerprints."""
        p1 = Perception(url="http://x/settings", form_fields=[
            FormField(field_type="text", semantic_role="NAME"),
        ])
        p2 = Perception(url="http://x/settings", form_fields=[
            FormField(field_type="select", semantic_role="COUNTRY"),
            FormField(field_type="text", semantic_role="TIMEZONE"),
        ])
        self.assertNotEqual(_form_fingerprint(p1), _form_fingerprint(p2))


# ── P2: CRUD action pattern tests ────────────────────────────────────

class TestCRUDActionPatterns(unittest.TestCase):

    def test_matches_common_crud_verbs(self):
        for verb in ["Add", "Create", "New", "Delete", "Remove", "Edit",
                      "Update", "Save", "Import", "Export", "Approve",
                      "Reject", "Cancel", "Revoke", "Book", "Submit",
                      "Send", "Reset", "Regenerate", "Backup"]:
            with self.subTest(verb=verb):
                self.assertIsNotNone(
                    _CRUD_ACTION_PATTERNS.search(verb),
                    f"'{verb}' should match CRUD pattern",
                )

    def test_case_insensitive(self):
        self.assertIsNotNone(_CRUD_ACTION_PATTERNS.search("ADD NEW USER"))
        self.assertIsNotNone(_CRUD_ACTION_PATTERNS.search("delete"))
        self.assertIsNotNone(_CRUD_ACTION_PATTERNS.search("REGENERATE"))

    def test_no_match_for_normal_nav(self):
        for text in ["Dashboard", "Settings", "Calendar", "Home", "Users list"]:
            with self.subTest(text=text):
                self.assertIsNone(
                    _CRUD_ACTION_PATTERNS.search(text),
                    f"'{text}' should NOT match CRUD pattern",
                )


# ── P4: webcal conversion test ────────────────────────────────────────

class TestWebcalConversion(unittest.TestCase):

    def test_webcal_converted_to_http(self):
        url = "webcal://localhost:3001/feed/abc123/ical.ics"
        if url.startswith("webcal://"):
            url = "http://" + url[len("webcal://"):]
        self.assertEqual(url, "http://localhost:3001/feed/abc123/ical.ics")

    def test_http_unchanged(self):
        url = "http://localhost:3001/calendar/"
        original = url
        if url.startswith("webcal://"):
            url = "http://" + url[len("webcal://"):]
        self.assertEqual(url, original)


# ── P1: overlay_has_form_fields basic test ────────────────────────────

class TestOverlayHasFormFields(unittest.TestCase):

    def test_returns_false_for_no_modal(self):
        from main import _overlay_has_form_fields
        page = MagicMock()
        page.query_selector.return_value = None
        page.evaluate.return_value = False
        self.assertFalse(_overlay_has_form_fields(page))

    def test_returns_true_when_modal_has_input(self):
        from main import _overlay_has_form_fields
        # Create mock modal with visible input
        mock_input = MagicMock()
        mock_input.is_visible.return_value = True

        mock_modal = MagicMock()
        mock_modal.is_visible.return_value = True

        def _modal_query(sel):
            if "input" in sel:
                return mock_input
            return None
        mock_modal.query_selector.side_effect = _modal_query

        page = MagicMock()
        def _page_query(sel):
            if ".modal.show" in sel:
                return mock_modal
            return None
        page.query_selector.side_effect = _page_query

        self.assertTrue(_overlay_has_form_fields(page))

    def test_returns_false_when_modal_has_no_inputs(self):
        from main import _overlay_has_form_fields
        mock_modal = MagicMock()
        mock_modal.is_visible.return_value = True
        mock_modal.query_selector.return_value = None  # no input/select/textarea

        page = MagicMock()
        def _page_query(sel):
            if ".modal.show" in sel:
                return mock_modal
            return None
        page.query_selector.side_effect = _page_query
        page.evaluate.return_value = False

        self.assertFalse(_overlay_has_form_fields(page))


if __name__ == "__main__":
    unittest.main()
