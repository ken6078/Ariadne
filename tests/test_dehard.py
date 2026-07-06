"""Tests for de-hardcoding: verify no AUT-specific selectors, keywords,
or domain logic remain in production code.

Each test class validates a specific category of de-hardcoding."""

import re
import unittest
from unittest.mock import MagicMock, patch, PropertyMock


# ═══════════════════════════════════════════════════════════════════════
# 1. Save Button Selectors — no hardcoded element IDs
# ═══════════════════════════════════════════════════════════════════════

class TestSaveButtonSelectorsGeneric(unittest.TestCase):
    """_SAVE_BUTTON_SELECTORS must contain only generic patterns."""

    def test_no_element_ids(self):
        from core.classifiers import _SAVE_BUTTON_SELECTORS
        for sel in _SAVE_BUTTON_SELECTORS:
            self.assertFalse(
                sel.startswith("#"),
                f"Hardcoded element ID '{sel}' — only generic selectors allowed",
            )

    def test_no_aut_specific_names(self):
        from core.classifiers import _SAVE_BUTTON_SELECTORS
        aut_patterns = [
            "save_settings", "save_changes", "save_user_specific",
            "schedule", "leave", "timeoff", "absence",
        ]
        for sel in _SAVE_BUTTON_SELECTORS:
            for pat in aut_patterns:
                self.assertNotIn(
                    pat, sel.lower(),
                    f"AUT-specific pattern '{pat}' in selector '{sel}'",
                )

    def test_contains_generic_submit(self):
        from core.classifiers import _SAVE_BUTTON_SELECTORS
        self.assertIn("button[type='submit']", _SAVE_BUTTON_SELECTORS)
        self.assertIn("input[type='submit']", _SAVE_BUTTON_SELECTORS)

    def test_no_bootstrap_class_selectors(self):
        """Save selectors should not depend on CSS framework classes."""
        from core.classifiers import _SAVE_BUTTON_SELECTORS
        for sel in _SAVE_BUTTON_SELECTORS:
            self.assertNotIn(".btn-success", sel)
            self.assertNotIn(".btn-primary", sel)


# ═══════════════════════════════════════════════════════════════════════
# 2. Success Keywords — no domain-specific keywords
# ═══════════════════════════════════════════════════════════════════════

class TestSuccessKeywordsGeneric(unittest.TestCase):
    """_SUCCESS_KEYWORDS must not contain AUT-specific phrases."""

    def test_no_employee_calendar(self):
        from agent_framework.page_perception import PagePerceptor
        keywords = PagePerceptor._SUCCESS_KEYWORDS
        for kw in keywords:
            self.assertNotIn("employee", kw.lower())
            self.assertNotIn("calendar", kw.lower())

    def test_no_leave_absence_references(self):
        from agent_framework.page_perception import PagePerceptor
        keywords = PagePerceptor._SUCCESS_KEYWORDS
        for kw in keywords:
            self.assertNotIn("leave", kw.lower())
            self.assertNotIn("absence", kw.lower())

    def test_contains_generic_dashboard(self):
        from agent_framework.page_perception import PagePerceptor
        keywords = PagePerceptor._SUCCESS_KEYWORDS
        self.assertIn("dashboard", keywords)


# ═══════════════════════════════════════════════════════════════════════
# 3. Field Classification — no domain-specific hardcoding
# ═══════════════════════════════════════════════════════════════════════

class TestFieldClassificationGeneric(unittest.TestCase):
    """_classify_field should use generic patterns, not AUT-specific names."""

    def test_no_leave_type_hardcoding(self):
        """The string 'leave_type' should not be a special-case trigger."""
        from agent_framework.page_perception import PagePerceptor
        p = PagePerceptor()
        # A field named "leave_type" should still classify as REASON via
        # the generic "type" pattern, but not via a hardcoded check.
        import inspect
        source = inspect.getsource(p._classify_field)
        self.assertNotIn('"leave_type"', source)
        self.assertNotIn("'leave_type'", source)

    def test_reason_via_generic_pattern(self):
        from agent_framework.page_perception import PagePerceptor
        p = PagePerceptor()
        # "reason" in name → REASON
        self.assertEqual(p._classify_field("text", "reason", "", ""), "REASON")
        # select with "type" in name → REASON
        self.assertEqual(p._classify_field("select", "category_type", "", ""), "REASON")

    def test_generic_fields_still_work(self):
        from agent_framework.page_perception import PagePerceptor
        p = PagePerceptor()
        self.assertEqual(p._classify_field("password", "pass", "", ""), "PASSWORD")
        self.assertEqual(p._classify_field("email", "email", "", ""), "EMAIL")
        self.assertEqual(p._classify_field("text", "username", "", ""), "USERNAME")
        self.assertEqual(p._classify_field("text", "full_name", "", ""), "NAME")
        self.assertEqual(p._classify_field("date", "start_date", "", ""), "START_DATE")


# ═══════════════════════════════════════════════════════════════════════
# 4. Noise Query Params — no domain-specific params
# ═══════════════════════════════════════════════════════════════════════

class TestNoiseQueryParamsGeneric(unittest.TestCase):
    """_NOISE_QUERY_PARAMS must not contain AUT-specific terms."""

    def test_no_department(self):
        from core.classifiers import _NOISE_QUERY_PARAMS
        self.assertNotIn("department", _NOISE_QUERY_PARAMS)

    def test_no_domain_specific_terms(self):
        from core.classifiers import _NOISE_QUERY_PARAMS
        domain_terms = {"leave", "absence", "employee", "timeoff", "schedule"}
        self.assertEqual(len(domain_terms & _NOISE_QUERY_PARAMS), 0)

    def test_still_filters_pagination(self):
        from core.classifiers import _NOISE_QUERY_PARAMS
        self.assertIn("page", _NOISE_QUERY_PARAMS)
        self.assertIn("sort", _NOISE_QUERY_PARAMS)
        self.assertIn("order", _NOISE_QUERY_PARAMS)

    def test_normalize_url_strips_noise(self):
        from core.classifiers import normalize_url
        url = "http://localhost:3000/users?page=2&sort=name&id=5"
        result = normalize_url(url)
        self.assertNotIn("page=", result)
        self.assertNotIn("sort=", result)
        self.assertIn("id=5", result)


# ═══════════════════════════════════════════════════════════════════════
# 5. Synthetic Data Generator — no domain-specific values
# ═══════════════════════════════════════════════════════════════════════

class TestSyntheticDataGeneric(unittest.TestCase):
    """SyntheticDataGenerator must produce generic test values."""

    def test_reason_not_leave_specific(self):
        from agent_framework.resource_injector import SyntheticDataGenerator
        gen = SyntheticDataGenerator()
        # Generate several reasons and ensure none are leave-specific
        leave_terms = {"annual leave", "sick leave", "personal day", "holiday"}
        for _ in range(20):
            reason = gen.generate("REASON").lower()
            self.assertNotIn(reason, leave_terms,
                             f"Generated AUT-specific reason: '{reason}'")

    def test_reason_valid_set_generic(self):
        from agent_framework.resource_injector import SyntheticDataGenerator
        gen = SyntheticDataGenerator()
        valid = gen.get_valid_set("REASON")
        for v in valid:
            self.assertNotIn("leave", v.lower())
            self.assertNotIn("sick", v.lower())

    def test_generic_generators_work(self):
        from agent_framework.resource_injector import SyntheticDataGenerator
        gen = SyntheticDataGenerator()
        self.assertTrue(gen.generate("ACCOUNT").endswith("@test.local"))
        self.assertTrue(gen.generate("EMAIL").endswith("@test.local"))
        # USERNAME must NOT contain '@' — it's a short alphanumeric
        username = gen.generate("USERNAME")
        self.assertNotIn("@", username)
        self.assertTrue(username.startswith("agent_"))
        self.assertTrue(len(gen.generate("PASSWORD")) > 8)
        self.assertTrue(gen.generate("NAME").startswith("Agent"))


# ═══════════════════════════════════════════════════════════════════════
# 6. Self-Teardown — text-based discovery, no Bootstrap selectors
# ═══════════════════════════════════════════════════════════════════════

class TestSelfTeardownGeneric(unittest.TestCase):
    """_self_teardown must use text-based discovery, not hardcoded selectors."""

    def test_no_bootstrap_selectors_in_source(self):
        import inspect
        from strategies.controls import _self_teardown
        source = inspect.getsource(_self_teardown)
        # No Bootstrap class selectors  
        self.assertNotIn("btn-danger", source)
        self.assertNotIn("btn-warning", source)

    def test_no_settings_general_path(self):
        """Should not have AUT-specific path like /settings/general/."""
        import inspect
        from strategies.controls import _self_teardown
        source = inspect.getsource(_self_teardown)
        self.assertNotIn("/settings/general/", source)

    def test_try_confirm_dialog_exists(self):
        """Generic confirm dialog helper should exist."""
        from strategies.controls import _try_confirm_dialog
        self.assertTrue(callable(_try_confirm_dialog))


# ═══════════════════════════════════════════════════════════════════════
# 7. Modal Form Filler — docstring has no AUT references
# ═══════════════════════════════════════════════════════════════════════

class TestModalFormFillerGeneric(unittest.TestCase):
    """_idle_fill_modal_if_present docstring must be generic."""

    def test_no_aut_references_in_docstring(self):
        from strategies.exploration import _idle_fill_modal_if_present
        doc = _idle_fill_modal_if_present.__doc__ or ""
        aut_terms = ["new absence", "leave_type", "#from", "#to",
                     "#leave_reason", "timeoff", "leave-booking"]
        for term in aut_terms:
            self.assertNotIn(term.lower(), doc.lower(),
                             f"AUT-specific term '{term}' in docstring")


# ═══════════════════════════════════════════════════════════════════════
# 8. Overlay detection — docstrings are generic
# ═══════════════════════════════════════════════════════════════════════

class TestOverlayGeneric(unittest.TestCase):
    """Overlay module must not reference specific AUTs."""

    def test_no_timeoff_in_overlay_docstrings(self):
        import inspect
        from core.overlay import overlay_has_form_fields
        source = inspect.getsource(overlay_has_form_fields)
        self.assertNotIn("TimeOff", source)
        self.assertNotIn("timeoff", source)
        self.assertNotIn("leave-booking", source)


# ═══════════════════════════════════════════════════════════════════════
# 9. Error Detection — includes ARIA/HTML5 standard patterns
# ═══════════════════════════════════════════════════════════════════════

class TestErrorDetectionStandards(unittest.TestCase):
    """Error detection should include ARIA standards alongside CSS patterns."""

    def test_validation_error_includes_aria(self):
        import inspect
        from strategies.testing import _detect_validation_error
        source = inspect.getsource(_detect_validation_error)
        self.assertIn("aria-invalid", source)
        self.assertIn("role='alert'", source)

    def test_error_correction_includes_aria(self):
        import inspect
        from agent_framework.error_correction import ErrorCorrectionEngine
        source = inspect.getsource(ErrorCorrectionEngine.capture_snapshot)
        self.assertIn("role='alert'", source)


# ═══════════════════════════════════════════════════════════════════════
# 10. Text-based Save Button Discovery
# ═══════════════════════════════════════════════════════════════════════

class TestSaveButtonTextDiscovery(unittest.TestCase):
    """_idle_click_save_if_present should prefer text-based discovery."""

    def test_text_discovery_before_selectors(self):
        """Text-based discovery should come before selector-based."""
        import inspect
        from strategies.exploration import _idle_click_save_if_present
        source = inspect.getsource(_idle_click_save_if_present)
        # Text-based discovery should appear before selector loop
        text_pos = source.find("text_content")
        selector_pos = source.find("_SAVE_BUTTON_SELECTORS")
        self.assertGreater(selector_pos, 0, "Selector loop not found")
        self.assertGreater(text_pos, 0, "Text discovery not found")
        self.assertLess(text_pos, selector_pos,
                        "Text-based discovery should come before selector-based fallback")

    def test_save_text_patterns(self):
        from core.classifiers import _SAVE_BUTTON_TEXT_PATTERNS
        # These generic patterns should match
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Save"))
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Submit"))
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Apply Changes"))
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Update"))
        self.assertIsNotNone(_SAVE_BUTTON_TEXT_PATTERNS.search("Confirm"))


# ═══════════════════════════════════════════════════════════════════════
# 11. Comprehensive Scan — no AUT-specific terms in production code
# ═══════════════════════════════════════════════════════════════════════

class TestNoAUTSpecificTerms(unittest.TestCase):
    """Scan all production modules for AUT-specific terms."""

    _PRODUCTION_MODULES = [
        "core.classifiers",
        "core.overlay",
        "core.logging",
        "strategies.controls",
        "strategies.exploration",
        "strategies.form_ops",
        "strategies.testing",
        "strategies.recovery",
        "strategies.identity",
        "agent_framework.page_perception",
        "agent_framework.resource_injector",
        "agent_framework.error_correction",
    ]

    _FORBIDDEN_TERMS = [
        "save_settings_btn", "save_changes_btn",
        "save_user_specific_schedule",
        "employee calendar",
        "Annual Leave", "Sick Leave", "Personal Day",
        "New absence", "leave-booking",
    ]

    def test_no_forbidden_terms_in_source(self):
        import importlib
        import inspect
        for mod_path in self._PRODUCTION_MODULES:
            try:
                mod = importlib.import_module(mod_path)
            except ImportError:
                continue
            source = inspect.getsource(mod)
            for term in self._FORBIDDEN_TERMS:
                self.assertNotIn(
                    term, source,
                    f"Forbidden AUT-specific term '{term}' found in {mod_path}",
                )


# ═══════════════════════════════════════════════════════════════════════
# 12. Submit Form — no Bootstrap selectors in container-bound search
# ═══════════════════════════════════════════════════════════════════════

class TestSubmitFormGeneric(unittest.TestCase):
    """Container-bound submit should not use Bootstrap classes."""

    def test_no_bootstrap_in_container_submit(self):
        import inspect
        from strategies.form_ops import _submit_form
        source = inspect.getsource(_submit_form)
        self.assertNotIn(".btn-success", source)
        self.assertNotIn(".btn-primary", source)


if __name__ == "__main__":
    unittest.main()
