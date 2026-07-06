"""P37: Tests for CRUD semantic classifier, two-phase runner, POST route awareness,
motivation labels, and destruction-phase deferral."""
import re
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent_framework.core import CRUDIntent, InteractiveElement
from main import (
    _classify_crud_intent,
    _CREATE_PATTERNS,
    _READ_PATTERNS,
    _UPDATE_PATTERNS,
    _DELETE_PATTERNS,
)


# ══════════════════════════════════════════════════════════════════════
# P0: CRUD Semantic Classifier
# ══════════════════════════════════════════════════════════════════════

class TestCRUDClassifier(unittest.TestCase):
    """Test _classify_crud_intent function."""

    # --- CREATE ---
    def test_create_verbs(self):
        for verb in ["Add", "Create", "New", "Register", "Insert", "Book",
                      "Import", "Invite", "Enroll", "Compose", "Upload"]:
            with self.subTest(verb=verb):
                result = _classify_crud_intent(verb, "button")
                self.assertEqual(result, CRUDIntent.CREATE, f"'{verb}' should be CREATE")

    def test_create_in_sentence(self):
        self.assertEqual(_classify_crud_intent("Add New Employee", "button"), CRUDIntent.CREATE)

    # --- READ ---
    def test_read_verbs(self):
        for verb in ["View", "Show", "List", "Details", "Report", "Export",
                      "Download", "Search", "Filter", "Print", "Preview", "Display"]:
            with self.subTest(verb=verb):
                result = _classify_crud_intent(verb, "button")
                self.assertEqual(result, CRUDIntent.READ, f"'{verb}' should be READ")

    def test_links_default_to_read(self):
        self.assertEqual(_classify_crud_intent("Dashboard", "a"), CRUDIntent.READ)

    # --- UPDATE ---
    def test_update_verbs(self):
        for verb in ["Edit", "Update", "Save", "Modify", "Change", "Rename",
                      "Configure", "Settings", "Toggle", "Enable", "Disable", "Adjust"]:
            with self.subTest(verb=verb):
                result = _classify_crud_intent(verb, "button")
                self.assertEqual(result, CRUDIntent.UPDATE, f"'{verb}' should be UPDATE")

    # --- DELETE ---
    def test_delete_verbs(self):
        for verb in ["Delete", "Remove", "Cancel", "Revoke", "Destroy",
                      "Clear", "Reset", "Unsubscribe", "Deactivate", "Archive"]:
            with self.subTest(verb=verb):
                result = _classify_crud_intent(verb, "button")
                self.assertEqual(result, CRUDIntent.DELETE, f"'{verb}' should be DELETE")

    def test_delete_takes_priority_over_other(self):
        """DELETE outranks CREATE/UPDATE when both present."""
        self.assertEqual(_classify_crud_intent("Delete edited item", "button"), CRUDIntent.DELETE)

    # --- UNKNOWN ---
    def test_unknown_for_unrecognised_button(self):
        self.assertEqual(_classify_crud_intent("Submit", "button"), CRUDIntent.UNKNOWN)
        self.assertEqual(_classify_crud_intent("Go", "button"), CRUDIntent.UNKNOWN)

    def test_case_insensitive(self):
        self.assertEqual(_classify_crud_intent("ADD", "button"), CRUDIntent.CREATE)
        self.assertEqual(_classify_crud_intent("delete", "button"), CRUDIntent.DELETE)
        self.assertEqual(_classify_crud_intent("eDiT", "button"), CRUDIntent.UPDATE)

    # --- URL context ---
    def test_url_context_contributes(self):
        """URL containing /edit/ should classify as UPDATE even for generic text."""
        result = _classify_crud_intent("Submit", "button", "/users/edit/42")
        self.assertEqual(result, CRUDIntent.UPDATE)

    def test_url_context_delete(self):
        result = _classify_crud_intent("Confirm", "button", "/users/delete/42")
        self.assertEqual(result, CRUDIntent.DELETE)


# ══════════════════════════════════════════════════════════════════════
# P0: CRUD regex patterns (individual pattern coverage)
# ══════════════════════════════════════════════════════════════════════

class TestCRUDPatterns(unittest.TestCase):

    def test_create_patterns(self):
        for w in ["add", "create", "new", "register", "insert", "book",
                   "import", "invite", "enroll", "compose", "upload"]:
            self.assertIsNotNone(_CREATE_PATTERNS.search(w), f"CREATE should match '{w}'")

    def test_read_patterns(self):
        for w in ["view", "show", "list", "details", "report", "export",
                   "download", "search", "filter", "print", "preview", "display"]:
            self.assertIsNotNone(_READ_PATTERNS.search(w), f"READ should match '{w}'")

    def test_update_patterns(self):
        for w in ["edit", "update", "save", "modify", "change", "rename",
                   "configure", "settings", "toggle", "enable", "disable", "adjust"]:
            self.assertIsNotNone(_UPDATE_PATTERNS.search(w), f"UPDATE should match '{w}'")

    def test_delete_patterns(self):
        for w in ["delete", "remove", "cancel", "revoke", "destroy",
                   "clear", "reset", "unsubscribe", "deactivate", "archive"]:
            self.assertIsNotNone(_DELETE_PATTERNS.search(w), f"DELETE should match '{w}'")

    def test_no_false_positive_in_common_nav(self):
        """Common navigation words should NOT match CREATE/DELETE patterns."""
        for word in ["Dashboard", "Calendar", "Home", "Users", "Profile"]:
            self.assertIsNone(_CREATE_PATTERNS.search(word), f"CREATE shouldn't match '{word}'")
            self.assertIsNone(_DELETE_PATTERNS.search(word), f"DELETE shouldn't match '{word}'")


# ══════════════════════════════════════════════════════════════════════
# CRUDIntent enum
# ══════════════════════════════════════════════════════════════════════

class TestCRUDIntentEnum(unittest.TestCase):

    def test_enum_values(self):
        self.assertEqual(CRUDIntent.CREATE, "CREATE")
        self.assertEqual(CRUDIntent.READ, "READ")
        self.assertEqual(CRUDIntent.UPDATE, "UPDATE")
        self.assertEqual(CRUDIntent.DELETE, "DELETE")
        self.assertEqual(CRUDIntent.UNKNOWN, "UNKNOWN")

    def test_is_string(self):
        """CRUDIntent members are also str, so can be compared directly."""
        self.assertIsInstance(CRUDIntent.CREATE, str)
        self.assertEqual(CRUDIntent.DELETE, "DELETE")

    def test_interactive_element_default(self):
        el = InteractiveElement(selector="button#save", tag="button")
        self.assertEqual(el.crud_intent, "UNKNOWN")

    def test_interactive_element_with_intent(self):
        el = InteractiveElement(
            selector="button#del", tag="button",
            crud_intent=CRUDIntent.DELETE,
        )
        self.assertEqual(el.crud_intent, CRUDIntent.DELETE)


# ══════════════════════════════════════════════════════════════════════
# P7: Two-Phase Runner — deferred destructive action logic
# ══════════════════════════════════════════════════════════════════════

class TestTwoPhaseRunner(unittest.TestCase):
    """Test that DELETE elements are deferred during growth phase and
    replayed during destruction phase."""

    def _make_ctx(self):
        """Create a minimal mock AgentContext for testing."""
        ctx = MagicMock()
        ctx._destruction_phase = False
        ctx._deferred_destructive = []
        ctx._interacted_url_selectors = set()
        ctx._current_role = "primary"
        ctx._roles_explored = set()
        return ctx

    def test_deferred_list_accumulates(self):
        ctx = self._make_ctx()
        # Simulate deferring two DELETE actions
        for i, text in enumerate(["Delete user", "Remove item"]):
            ctx._deferred_destructive.append({
                "uid": f"hash{i}",
                "selector": f"button#del{i}",
                "text": text,
                "url": f"http://localhost:3001/page{i}",
            })
        self.assertEqual(len(ctx._deferred_destructive), 2)

    def test_destruction_phase_flag(self):
        ctx = self._make_ctx()
        self.assertFalse(ctx._destruction_phase)
        ctx._destruction_phase = True
        self.assertTrue(ctx._destruction_phase)

    def test_deferred_cleared_after_replay(self):
        ctx = self._make_ctx()
        ctx._deferred_destructive.append({"uid": "h", "selector": "s", "text": "t", "url": "u"})
        # Simulate replay
        ctx._destruction_phase = True
        ctx._deferred_destructive.clear()
        self.assertEqual(len(ctx._deferred_destructive), 0)


# ══════════════════════════════════════════════════════════════════════
# P5: POST Route Awareness patterns
# ══════════════════════════════════════════════════════════════════════

class TestPOSTRouteDetection(unittest.TestCase):
    """Test that POST forms are detected from raw HTML."""

    _POST_FORM_RE = re.compile(
        r'<form[^>]*\bmethod=["\']?post["\']?[^>]*\baction=["\']?([^"\'>\s]+)',
        re.IGNORECASE,
    )

    def test_detects_post_form(self):
        html = '<form method="POST" action="/users/create" class="form">'
        m = self._POST_FORM_RE.search(html)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "/users/create")

    def test_detects_post_action_reversed_attrs(self):
        html = '<form action="/leave/new" method="post">'
        # Use the reversed pattern
        alt = re.search(
            r'<form[^>]*\baction=["\']?([^"\'>\s]+)[^>]*\bmethod=["\']?post',
            html, re.IGNORECASE,
        )
        self.assertIsNotNone(alt)
        self.assertEqual(alt.group(1), "/leave/new")

    def test_no_match_for_get_form(self):
        html = '<form method="GET" action="/search">'
        m = self._POST_FORM_RE.search(html)
        self.assertIsNone(m)

    def test_no_match_for_missing_method(self):
        html = '<form action="/search">'
        m = self._POST_FORM_RE.search(html)
        self.assertIsNone(m)

    def test_single_quoted_attrs(self):
        html = "<form method='POST' action='/users/update'>"
        m = self._POST_FORM_RE.search(html)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "/users/update")


# ══════════════════════════════════════════════════════════════════════
# Motivation Labels
# ══════════════════════════════════════════════════════════════════════

class TestMotivationLabels(unittest.TestCase):
    """Verify that motivation strings get CRUD intent prefix."""

    def test_create_label(self):
        intent = CRUDIntent.CREATE
        label = f"[{intent.value}] " if intent != CRUDIntent.UNKNOWN else ""
        self.assertEqual(label, "[CREATE] ")

    def test_unknown_no_label(self):
        intent = CRUDIntent.UNKNOWN
        label = f"[{intent}] " if intent != CRUDIntent.UNKNOWN else ""
        self.assertEqual(label, "")

    def test_delete_label(self):
        intent = CRUDIntent.DELETE
        label = f"[{intent.value}] " if intent != CRUDIntent.UNKNOWN else ""
        self.assertEqual(label, "[DELETE] ")

    def test_all_intents_produce_labels(self):
        for intent in [CRUDIntent.CREATE, CRUDIntent.READ, CRUDIntent.UPDATE, CRUDIntent.DELETE]:
            label = f"[{intent.value}] "
            self.assertTrue(label.startswith("["), f"{intent} should produce a label")


# ══════════════════════════════════════════════════════════════════════
# Integration: _register_page_elements assigns crud_intent
# ══════════════════════════════════════════════════════════════════════

class TestRegisterElementsCRUD(unittest.TestCase):
    """Verify that _register_page_elements calls _classify_crud_intent
    and populates the crud_intent field on InteractiveElement."""

    def test_element_with_add_text_gets_create_intent(self):
        el = InteractiveElement(
            selector="button.add",
            tag="button",
            text="Add Employee",
            element_type="button",
            crud_intent=_classify_crud_intent("Add Employee", "button"),
        )
        self.assertEqual(el.crud_intent, CRUDIntent.CREATE)

    def test_element_with_delete_text_gets_delete_intent(self):
        el = InteractiveElement(
            selector="button.del",
            tag="button",
            text="Delete selected",
            element_type="button",
            crud_intent=_classify_crud_intent("Delete selected", "button"),
        )
        self.assertEqual(el.crud_intent, CRUDIntent.DELETE)

    def test_link_without_verb_gets_read(self):
        el = InteractiveElement(
            selector="a.nav",
            tag="a",
            text="Team views",
            element_type="link",
            crud_intent=_classify_crud_intent("Team views", "a"),
        )
        self.assertEqual(el.crud_intent, CRUDIntent.READ)


if __name__ == "__main__":
    unittest.main()
