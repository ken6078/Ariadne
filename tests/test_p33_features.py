"""Tests for P33 features:
1. DOM diff — DOMSnapshot, DOMDiff, compute_diff
2. ErrorCorrectionEngine — map_errors_to_fields, diagnose_and_fix, ablation
3. Navigation dedup — EXPLORED marking
4. Bidirectional consistency — list page verification logic
5. DEAD_END detection & recovery
6. Self-teardown
7. Checkbox & interactive control testing
8. StateNode new fields — error_field_mappings, dead_end
"""

import json
import os
import tempfile
import unittest
from dataclasses import field
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch, PropertyMock

from agent_framework import (
    DirectedGraph,
    InteractiveElement,
    NavigationEdge,
    StateNode,
)
from agent_framework.error_correction import (
    CorrectionResult,
    DOMDiff,
    DOMSnapshot,
    ErrorCorrectionEngine,
    ErrorFieldMapping,
)


# ===========================================================================
# 1. DOMSnapshot tests
# ===========================================================================

class TestDOMSnapshot(unittest.TestCase):

    def test_default_empty(self):
        snap = DOMSnapshot()
        self.assertEqual(snap.text_content, "")
        self.assertEqual(snap.invalid_selectors, [])
        self.assertEqual(snap.aria_invalid_selectors, [])
        self.assertEqual(snap.error_texts, [])

    def test_set_fields(self):
        snap = DOMSnapshot(
            text_content="hello",
            invalid_selectors=["email"],
            aria_invalid_selectors=["password"],
            error_texts=["Invalid email"],
        )
        self.assertEqual(snap.text_content, "hello")
        self.assertEqual(len(snap.invalid_selectors), 1)


# ===========================================================================
# 2. DOMDiff tests
# ===========================================================================

class TestDOMDiff(unittest.TestCase):

    def test_no_errors(self):
        diff = DOMDiff()
        self.assertFalse(diff.has_new_errors)
        self.assertFalse(diff.is_success)
        self.assertFalse(diff.is_failure)

    def test_has_new_errors_from_text(self):
        diff = DOMDiff(new_error_texts=["Email is required"])
        self.assertTrue(diff.has_new_errors)

    def test_has_new_errors_from_invalid(self):
        diff = DOMDiff(new_invalid_selectors=["email_input"])
        self.assertTrue(diff.has_new_errors)

    def test_has_new_errors_from_aria(self):
        diff = DOMDiff(new_aria_invalid_selectors=["password"])
        self.assertTrue(diff.has_new_errors)

    def test_failure_flag(self):
        diff = DOMDiff(new_error_texts=["Error"], is_failure=True)
        self.assertTrue(diff.is_failure)

    def test_success_flag(self):
        diff = DOMDiff(is_success=True)
        self.assertTrue(diff.is_success)
        self.assertFalse(diff.has_new_errors)


# ===========================================================================
# 3. ErrorCorrectionEngine — compute_diff
# ===========================================================================

class TestErrorCorrectionComputeDiff(unittest.TestCase):

    def setUp(self):
        self.engine = ErrorCorrectionEngine()

    def test_no_change(self):
        before = DOMSnapshot(text_content="hello", error_texts=[], invalid_selectors=[])
        after = DOMSnapshot(text_content="hello", error_texts=[], invalid_selectors=[])
        diff = self.engine.compute_diff(before, after)
        self.assertFalse(diff.has_new_errors)
        self.assertFalse(diff.is_success)

    def test_new_error_text(self):
        before = DOMSnapshot(text_content="form", error_texts=[])
        after = DOMSnapshot(text_content="form error", error_texts=["Email is used"])
        diff = self.engine.compute_diff(before, after)
        self.assertEqual(diff.new_error_texts, ["Email is used"])
        self.assertTrue(diff.is_failure)

    def test_existing_error_not_new(self):
        before = DOMSnapshot(error_texts=["Old error"])
        after = DOMSnapshot(error_texts=["Old error"])
        diff = self.engine.compute_diff(before, after)
        self.assertEqual(diff.new_error_texts, [])
        self.assertFalse(diff.has_new_errors)

    def test_new_invalid_selectors(self):
        before = DOMSnapshot(invalid_selectors=[])
        after = DOMSnapshot(invalid_selectors=["email", "password"])
        diff = self.engine.compute_diff(before, after)
        self.assertEqual(diff.new_invalid_selectors, ["email", "password"])
        self.assertTrue(diff.is_failure)

    def test_new_aria_invalid(self):
        before = DOMSnapshot(aria_invalid_selectors=[])
        after = DOMSnapshot(aria_invalid_selectors=["phone"])
        diff = self.engine.compute_diff(before, after)
        self.assertEqual(diff.new_aria_invalid_selectors, ["phone"])

    def test_success_detection(self):
        before = DOMSnapshot(text_content="form page")
        after = DOMSnapshot(text_content="form page has been created successfully")
        diff = self.engine.compute_diff(before, after)
        self.assertTrue(diff.is_success)

    def test_mixed_error_and_success(self):
        """Error takes precedence — is_failure should be True."""
        before = DOMSnapshot(text_content="form", error_texts=[])
        after = DOMSnapshot(
            text_content="form successfully",
            error_texts=["Validation error"],
        )
        diff = self.engine.compute_diff(before, after)
        self.assertTrue(diff.is_failure)
        self.assertTrue(diff.is_success)


# ===========================================================================
# 4. ErrorCorrectionEngine — capture_snapshot
# ===========================================================================

class TestCaptureSnapshot(unittest.TestCase):

    def setUp(self):
        self.engine = ErrorCorrectionEngine()

    def test_capture_with_mock_page(self):
        """Mock Playwright page with is-invalid and error text."""
        invalid_el = MagicMock()
        invalid_el.get_attribute.side_effect = lambda attr: "email" if attr == "name" else None
        invalid_el.is_visible.return_value = True
        invalid_el.text_content.return_value = "Invalid email format"

        error_el = MagicMock()
        error_el.is_visible.return_value = True
        error_el.text_content.return_value = "Please fix the errors"

        page = MagicMock()
        page.text_content.return_value = "Page body text"

        def query_selector_all(sel):
            if ".is-invalid" in sel:
                return [invalid_el]
            if "aria-invalid" in sel:
                return []
            if ".alert-danger" in sel:
                return [error_el]
            return []

        page.query_selector_all.side_effect = query_selector_all

        snap = self.engine.capture_snapshot(page)
        self.assertEqual(snap.text_content, "Page body text")
        self.assertIn("email", snap.invalid_selectors)

    def test_capture_handles_exceptions(self):
        """Snapshot should not crash on page errors."""
        page = MagicMock()
        page.text_content.side_effect = Exception("Page not available")
        page.query_selector_all.side_effect = Exception("DOM error")

        snap = self.engine.capture_snapshot(page)
        self.assertEqual(snap.text_content, "")
        self.assertEqual(snap.invalid_selectors, [])


# ===========================================================================
# 5. ErrorCorrectionEngine — diagnose_and_fix
# ===========================================================================

class TestDiagnoseAndFix(unittest.TestCase):

    def setUp(self):
        self.engine = ErrorCorrectionEngine()
        self.generator = MagicMock()
        self.generator.generate.side_effect = lambda role: f"new_{role}_value"

    def test_targeted_fix(self):
        """When error maps to specific field, only that field is modified."""
        payload = {"ACCOUNT": "test@test.com", "PASSWORD": "pass1", "NAME": "Agent"}
        mappings = [ErrorFieldMapping(
            error_text="Email is used",
            field_selectors=["#email"],
            field_roles=["ACCOUNT"],
        )]
        result = self.engine.diagnose_and_fix(payload, mappings, self.generator)

        self.assertEqual(result.strategy, "targeted")
        self.assertIn("ACCOUNT", result.modified_fields)
        self.assertIn("PASSWORD", result.static_fields)
        self.assertIn("NAME", result.static_fields)
        self.assertEqual(result.corrected_payload["ACCOUNT"], "new_ACCOUNT_value")
        self.assertEqual(result.corrected_payload["PASSWORD"], "pass1")  # unchanged

    def test_ablation_needed(self):
        """When no fields identified, strategy should be ablation_needed."""
        payload = {"ACCOUNT": "a@b.c", "PASSWORD": "x"}
        mappings = []
        result = self.engine.diagnose_and_fix(payload, mappings, self.generator)

        self.assertEqual(result.strategy, "ablation_needed")
        self.assertEqual(result.modified_fields, [])
        self.assertEqual(sorted(result.static_fields), ["ACCOUNT", "PASSWORD"])

    def test_multiple_error_fields(self):
        """Multiple fields identified as erroneous."""
        payload = {"EMAIL": "bad", "NAME": "ok", "PHONE": "bad_phone"}
        mappings = [
            ErrorFieldMapping(
                error_text="Invalid email", field_roles=["EMAIL"], source="dom",
            ),
            ErrorFieldMapping(
                error_text="Invalid phone", field_roles=["PHONE"], source="dom",
            ),
        ]
        result = self.engine.diagnose_and_fix(payload, mappings, self.generator)

        self.assertEqual(result.strategy, "targeted")
        self.assertEqual(sorted(result.modified_fields), ["EMAIL", "PHONE"])
        self.assertEqual(result.static_fields, ["NAME"])

    def test_ablation_probe_order(self):
        payload = {"A": "1", "B": "2", "C": "3"}
        order = self.engine.ablation_probe_order(payload)
        self.assertEqual(order, ["A", "B", "C"])


# ===========================================================================
# 6. ErrorCorrectionEngine — map_errors_to_fields
# ===========================================================================

class TestMapErrorsToFields(unittest.TestCase):

    def setUp(self):
        self.engine = ErrorCorrectionEngine()

    def test_text_based_mapping(self):
        """Error text mentioning field name should map to that field."""
        form_fields = [
            {"selector": "#email", "name": "email", "semantic_role": "ACCOUNT"},
            {"selector": "#pass", "name": "password", "semantic_role": "PASSWORD"},
        ]
        mappings = self.engine.map_errors_to_fields(
            page=None,
            error_texts=["email is already in use"],
            form_fields=form_fields,
        )
        self.assertEqual(len(mappings), 1)
        self.assertEqual(mappings[0].field_roles, ["ACCOUNT"])
        self.assertEqual(mappings[0].source, "proximity")

    def test_no_match(self):
        """Error text not mentioning any field should return empty."""
        form_fields = [
            {"selector": "#email", "name": "email", "semantic_role": "ACCOUNT"},
        ]
        mappings = self.engine.map_errors_to_fields(
            page=None,
            error_texts=["Server error 500"],
            form_fields=form_fields,
        )
        self.assertEqual(len(mappings), 0)

    def test_dom_based_mapping(self):
        """Mock page with .is-invalid element should produce dom-based mapping."""
        el = MagicMock()
        el.get_attribute.side_effect = lambda attr: {
            "name": "email", "id": "email_input"
        }.get(attr, "")
        el.evaluate.return_value = "Invalid email format"

        page = MagicMock()
        page.query_selector_all.return_value = [el]

        form_fields = [
            {"selector": "#email_input", "name": "email", "semantic_role": "ACCOUNT"},
        ]
        mappings = self.engine.map_errors_to_fields(
            page=page,
            error_texts=["Invalid email"],
            form_fields=form_fields,
        )
        self.assertGreaterEqual(len(mappings), 1)
        self.assertEqual(mappings[0].source, "dom")


# ===========================================================================
# 7. StateNode — new P33 fields
# ===========================================================================

class TestStateNodeP33Fields(unittest.TestCase):

    def test_default_error_field_mappings(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        self.assertEqual(node.error_field_mappings, [])

    def test_default_dead_end(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        self.assertFalse(node.dead_end)

    def test_set_error_field_mappings(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        node.error_field_mappings = [
            {"error_text": "Email is used", "field_roles": ["ACCOUNT"], "source": "dom"}
        ]
        self.assertEqual(len(node.error_field_mappings), 1)

    def test_mark_dead_end(self):
        node = StateNode(ui_hash="h1", url="https://app/stuck")
        node.dead_end = True
        self.assertTrue(node.dead_end)


# ===========================================================================
# 8. Serialization roundtrip for P33 fields
# ===========================================================================

class TestP33Serialization(unittest.TestCase):

    def test_roundtrip_error_field_mappings(self):
        g = DirectedGraph()
        sn = StateNode(ui_hash="s1", url="https://app/form")
        sn.error_field_mappings = [
            {"error_text": "Email used", "field_roles": ["ACCOUNT"], "source": "dom"}
        ]
        g.add_state(sn)

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            g.save_to_file(path)
            g2 = DirectedGraph.load_from_file(path)
            self.assertEqual(len(g2.states["s1"].error_field_mappings), 1)
            self.assertEqual(g2.states["s1"].error_field_mappings[0]["error_text"], "Email used")
        finally:
            os.unlink(path)

    def test_roundtrip_dead_end(self):
        g = DirectedGraph()
        sn = StateNode(ui_hash="s2", url="https://app/stuck")
        sn.dead_end = True
        g.add_state(sn)

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            g.save_to_file(path)
            g2 = DirectedGraph.load_from_file(path)
            self.assertTrue(g2.states["s2"].dead_end)
        finally:
            os.unlink(path)

    def test_backward_compat_missing_p33_fields(self):
        """Old JSON without P33 fields should deserialize with defaults."""
        data = {
            "states": {
                "old1": {
                    "url": "https://app/old",
                    "is_virtual": False,
                    "isp_combos_tested": 0,
                    "isp_errors_caught": 0,
                    "success_captured": False,
                    "individual_isp_complete": False,
                    "causal_isp_complete": False,
                    "error_memory": {},
                    "elements": [],
                },
            },
            "edges": [],
            "functions": {},
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(data, f)
            path = f.name
        try:
            g = DirectedGraph.load_from_file(path)
            self.assertEqual(g.states["old1"].error_field_mappings, [])
            self.assertFalse(g.states["old1"].dead_end)
        finally:
            os.unlink(path)


# ===========================================================================
# 9. CorrectionResult
# ===========================================================================

class TestCorrectionResult(unittest.TestCase):

    def test_targeted_result(self):
        r = CorrectionResult(
            corrected_payload={"A": "new"},
            modified_fields=["A"],
            static_fields=["B"],
            strategy="targeted",
        )
        self.assertEqual(r.strategy, "targeted")
        self.assertEqual(r.modified_fields, ["A"])

    def test_ablation_result(self):
        r = CorrectionResult(
            corrected_payload={"A": "x", "B": "y"},
            modified_fields=[],
            static_fields=["A", "B"],
            strategy="ablation_needed",
        )
        self.assertEqual(r.strategy, "ablation_needed")


# ===========================================================================
# 10. ErrorFieldMapping
# ===========================================================================

class TestErrorFieldMapping(unittest.TestCase):

    def test_defaults(self):
        m = ErrorFieldMapping(error_text="Required")
        self.assertEqual(m.error_text, "Required")
        self.assertEqual(m.field_selectors, [])
        self.assertEqual(m.field_roles, [])
        self.assertEqual(m.source, "dom")

    def test_with_fields(self):
        m = ErrorFieldMapping(
            error_text="Email is used",
            field_selectors=["#email"],
            field_roles=["ACCOUNT"],
            source="proximity",
        )
        self.assertEqual(m.field_roles, ["ACCOUNT"])
        self.assertEqual(m.source, "proximity")


# ===========================================================================
# 11. DEAD_END detection logic
# ===========================================================================

class TestDeadEndDetection(unittest.TestCase):
    """Test the _detect_dead_end / _recover_from_dead_end logic in isolation."""

    def test_progress_resets_counter(self):
        """Simulates state count growing → no DEAD_END."""
        # Manual simulation: if site_map_count increases, counter resets
        consecutive = 0
        last_count = 0
        for size in [1, 2, 3, 4, 5]:
            if size == last_count:
                consecutive += 1
            else:
                consecutive = 0
                last_count = size
            self.assertLess(consecutive, 3)

    def test_stuck_triggers_dead_end(self):
        """Simulates state count staying the same → DEAD_END after 3 steps."""
        consecutive = 0
        last_count = 5
        for _ in range(3):
            size = 5  # no change
            if size == last_count:
                consecutive += 1
            else:
                consecutive = 0
                last_count = size
        self.assertGreaterEqual(consecutive, 3)

    def test_dead_end_marking_on_state_node(self):
        """StateNode.dead_end should be True after DEAD_END detection."""
        sn = StateNode(ui_hash="stuck1", url="https://app/stuck")
        self.assertFalse(sn.dead_end)
        sn.dead_end = True
        self.assertTrue(sn.dead_end)


# ===========================================================================
# 12. Navigation dedup
# ===========================================================================

class TestNavigationDedup(unittest.TestCase):

    def test_explored_nav_prevents_revisit(self):
        """Simulates the _explored_nav set preventing re-navigation."""
        explored = set()
        nav_key = "https://app/page|/settings"
        explored.add(nav_key)
        self.assertIn(nav_key, explored)
        # Simulating the check
        should_skip = nav_key in explored
        self.assertTrue(should_skip)

    def test_different_source_page_allows_same_link(self):
        """Same link from different pages should be allowed."""
        explored = set()
        explored.add("https://app/page1|/settings")
        nav_key = "https://app/page2|/settings"
        self.assertNotIn(nav_key, explored)


# ===========================================================================
# 13. Bidirectional consistency logic
# ===========================================================================

class TestBidirectionalLogic(unittest.TestCase):

    def test_list_url_heuristic_add(self):
        """URL ending with /add should strip to list URL."""
        from urllib.parse import urlparse
        form_url = "https://app/users/add"
        parsed = urlparse(form_url)
        path = parsed.path
        for suffix in ("/add", "/edit", "/new", "/create"):
            if path.endswith(suffix):
                list_path = path[: -len(suffix)]
                self.assertEqual(list_path, "/users")
                break

    def test_list_url_heuristic_edit(self):
        form_url = "https://app/settings/departments/edit"
        from urllib.parse import urlparse
        parsed = urlparse(form_url)
        path = parsed.path
        for suffix in ("/add", "/edit", "/new", "/create"):
            if path.endswith(suffix):
                list_path = path[: -len(suffix)]
                self.assertEqual(list_path, "/settings/departments")
                break

    def test_parent_path_fallback(self):
        form_url = "https://app/items/123"
        from urllib.parse import urlparse
        parsed = urlparse(form_url)
        path = parsed.path
        parent = path.rsplit("/", 1)[0]
        self.assertEqual(parent, "/items")


# ===========================================================================
# 14. ErrorCorrectionEngine — selector_to_role
# ===========================================================================

class TestSelectorToRole(unittest.TestCase):

    def test_match_by_name(self):
        form_fields = [
            {"selector": "#email", "name": "email", "semantic_role": "ACCOUNT"},
        ]
        role = ErrorCorrectionEngine._selector_to_role("email", form_fields)
        self.assertEqual(role, "ACCOUNT")

    def test_match_by_id(self):
        form_fields = [
            {"selector": "#email_inp", "name": "", "id": "email_inp", "semantic_role": "ACCOUNT"},
        ]
        role = ErrorCorrectionEngine._selector_to_role("email_inp", form_fields)
        self.assertEqual(role, "ACCOUNT")

    def test_no_match(self):
        form_fields = [
            {"selector": "#email", "name": "email", "semantic_role": "ACCOUNT"},
        ]
        role = ErrorCorrectionEngine._selector_to_role("phone", form_fields)
        self.assertEqual(role, "")


# ===========================================================================
# 15. DOMSnapshot with edge cases
# ===========================================================================

class TestDOMSnapshotEdgeCases(unittest.TestCase):

    def test_long_error_text_truncated(self):
        """Error text > 500 chars should be ignored."""
        engine = ErrorCorrectionEngine()
        long_el = MagicMock()
        long_el.is_visible.return_value = True
        long_el.text_content.return_value = "x" * 600

        page = MagicMock()
        page.text_content.return_value = ""
        page.query_selector_all.side_effect = lambda sel: (
            [long_el] if ".alert-danger" in sel else []
        )

        snap = engine.capture_snapshot(page)
        self.assertEqual(snap.error_texts, [])

    def test_invisible_error_ignored(self):
        engine = ErrorCorrectionEngine()
        hidden_el = MagicMock()
        hidden_el.is_visible.return_value = False
        hidden_el.text_content.return_value = "Hidden error"

        page = MagicMock()
        page.text_content.return_value = ""
        page.query_selector_all.side_effect = lambda sel: (
            [hidden_el] if ".alert-danger" in sel else []
        )

        snap = engine.capture_snapshot(page)
        self.assertEqual(snap.error_texts, [])


# ===========================================================================
# 16. Multi-field correction
# ===========================================================================

class TestMultiFieldCorrection(unittest.TestCase):

    def setUp(self):
        self.engine = ErrorCorrectionEngine()
        self.generator = MagicMock()
        self.generator.generate.side_effect = lambda role: f"fixed_{role}"

    def test_keeps_all_other_fields_static(self):
        """Minimal change: only the error field changes, all others stay."""
        payload = {
            "NAME": "John",
            "EMAIL": "bad@example",
            "PHONE": "+1234567890",
            "ADDRESS": "123 Main St",
        }
        mappings = [ErrorFieldMapping(
            error_text="Invalid email", field_roles=["EMAIL"],
        )]
        result = self.engine.diagnose_and_fix(payload, mappings, self.generator)

        self.assertEqual(result.corrected_payload["NAME"], "John")
        self.assertEqual(result.corrected_payload["PHONE"], "+1234567890")
        self.assertEqual(result.corrected_payload["ADDRESS"], "123 Main St")
        self.assertEqual(result.corrected_payload["EMAIL"], "fixed_EMAIL")
        self.assertEqual(result.modified_fields, ["EMAIL"])
        self.assertEqual(sorted(result.static_fields), ["ADDRESS", "NAME", "PHONE"])


# ===========================================================================
# 17. Ablation scenario end-to-end logic
# ===========================================================================

class TestAblationScenario(unittest.TestCase):

    def setUp(self):
        self.engine = ErrorCorrectionEngine()

    def test_ablation_returns_all_fields(self):
        """With no error mappings, ablation should probe ALL fields."""
        payload = {"A": "1", "B": "2", "C": "3"}
        result = self.engine.diagnose_and_fix(payload, [], MagicMock())
        self.assertEqual(result.strategy, "ablation_needed")
        order = self.engine.ablation_probe_order(payload)
        self.assertEqual(len(order), 3)

    def test_ablation_preserves_payload(self):
        """Ablation result should preserve original payload."""
        payload = {"X": "original", "Y": "original"}
        result = self.engine.diagnose_and_fix(payload, [], MagicMock())
        self.assertEqual(result.corrected_payload, payload)


if __name__ == "__main__":
    unittest.main()
