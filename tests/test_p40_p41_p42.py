"""Unit tests for P40/P41/P42 features and architecture refactoring.

P40: Multi-section Form Awareness — detect_form_sections, container-bound submit,
     _handle_multi_section_forms, _fill_form_section
P41: Multi-Account Workflow — _load_identities, _switch_account, _reset_exploration_state
P42: File Upload Interaction — _get_test_file_for_input, _handle_file_inputs, set_input_files
Architecture: core/ module extraction (classifiers, overlay, logging)
"""

import os
import sys
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch, PropertyMock, call

# Ensure project root is on sys.path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ══════════════════════════════════════════════════════════════════════
# Architecture: Core module extraction verifications
# ══════════════════════════════════════════════════════════════════════

class TestArchitectureModuleImports(unittest.TestCase):
    """Verify that the architecture refactoring preserved all public API."""

    def test_import_core_classifiers(self):
        from core.classifiers import classify_crud_intent, normalize_url, form_fingerprint
        self.assertTrue(callable(classify_crud_intent))
        self.assertTrue(callable(normalize_url))
        self.assertTrue(callable(form_fingerprint))

    def test_import_core_overlay(self):
        from core.overlay import (
            detect_form_sections,
            dismiss_overlays,
            overlay_has_form_fields,
            has_visible_overlay,
            capture_dom_snapshot,
        )
        self.assertTrue(callable(detect_form_sections))
        self.assertTrue(callable(dismiss_overlays))

    def test_import_core_logging(self):
        from core.logging import _log, _think
        self.assertTrue(callable(_log))
        self.assertTrue(callable(_think))

    def test_main_re_exports_backward_compat(self):
        """Old test imports from main.py must still work via aliased re-imports."""
        from main import (
            _normalize_url,
            _form_fingerprint,
            _classify_crud_intent,
            _NOISE_QUERY_PARAMS,
            _SUCCESS_PHRASES,
            _SAVE_BUTTON_SELECTORS,
            _SAVE_BUTTON_TEXT_PATTERNS,
            _SKIP_ELEMENT_PATTERNS,
            _SKIP_LINK_PATTERNS,
            _CRUD_ACTION_PATTERNS,
        )
        self.assertTrue(callable(_normalize_url))
        self.assertTrue(callable(_form_fingerprint))
        self.assertTrue(callable(_classify_crud_intent))
        self.assertIsInstance(_NOISE_QUERY_PARAMS, (set, frozenset))
        self.assertIsInstance(_SUCCESS_PHRASES, (list, tuple, set, frozenset))
        self.assertIsInstance(_SAVE_BUTTON_SELECTORS, (list, tuple))

    def test_classifiers_normalize_url(self):
        from core.classifiers import normalize_url
        url = "http://localhost:3001/settings?date=2026-03#section"
        result = normalize_url(url)
        self.assertNotIn("#section", result)
        self.assertNotIn("date=2026-03", result)

    def test_classifiers_form_fingerprint_empty(self):
        from core.classifiers import form_fingerprint
        p = MagicMock()
        p.form_fields = []
        fp = form_fingerprint(p)
        # Empty form fields → "EMPTY"
        self.assertEqual(fp, "EMPTY")


# ══════════════════════════════════════════════════════════════════════
# P40: Multi-Section Form Awareness
# ══════════════════════════════════════════════════════════════════════

class TestDetectFormSections(unittest.TestCase):
    """P40: detect_form_sections() should call page.evaluate and return results."""

    def test_returns_empty_for_single_form(self):
        """Single or zero forms → return []."""
        from core.overlay import detect_form_sections
        page = MagicMock()
        page.evaluate.return_value = []
        result = detect_form_sections(page)
        self.assertEqual(result, [])

    def test_returns_empty_when_only_one_visible(self):
        """DOM has 2+ forms but filtering leaves only 1 visible → return []."""
        from core.overlay import detect_form_sections
        page = MagicMock()
        # JS now returns [] if results.length < 2 after filtering
        page.evaluate.return_value = []
        result = detect_form_sections(page)
        self.assertEqual(result, [])

    def test_returns_sections_for_multi_form(self):
        """Multiple forms → return section dicts."""
        from core.overlay import detect_form_sections
        page = MagicMock()
        page.evaluate.return_value = [
            {"form_selector": "#form1", "field_count": 3, "has_submit": True,
             "form_id": "form1", "form_action": "/save1"},
            {"form_selector": "form:nth-of-type(2)", "field_count": 2,
             "has_submit": False, "form_id": "", "form_action": "/save2"},
        ]
        result = detect_form_sections(page)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["form_selector"], "#form1")
        self.assertTrue(result[0]["has_submit"])

    def test_handles_exception(self):
        """page.evaluate raises → return []."""
        from core.overlay import detect_form_sections
        page = MagicMock()
        page.evaluate.side_effect = RuntimeError("page crashed")
        result = detect_form_sections(page)
        self.assertEqual(result, [])


class TestHandleMultiSectionForms(unittest.TestCase):
    """P40: _handle_multi_section_forms dedup and delegation."""

    def _make_ctx(self):
        ctx = MagicMock()
        ctx._filled_states = set()
        ctx.runtime.browser.page = MagicMock()
        ctx.runtime.browser.observe_state.return_value = {"url": "http://localhost/settings"}
        ctx.runtime.blackbox_coverage_tracker = MagicMock()
        ctx.last_state_hash = "hash1"
        return ctx

    @patch("strategies.form_ops._detect_form_sections_raw")
    @patch("strategies.form_ops._fill_form_section", return_value={})
    @patch("strategies.form_ops._submit_form")
    @patch("main._track_coverage")
    @patch("strategies.form_ops._dismiss_overlays")
    def test_skip_when_no_sections(self, _dismiss, _track, _submit, _fill, _detect):
        from main import _handle_multi_section_forms
        _detect.return_value = []
        ctx = self._make_ctx()
        result = _handle_multi_section_forms(ctx, {"url": "http://localhost/settings"})
        self.assertEqual(result, "SKIP")

    @patch("strategies.form_ops._detect_form_sections_raw")
    @patch("strategies.form_ops._fill_form_section", return_value={"NAME": "Alice"})
    @patch("strategies.form_ops._submit_form")
    @patch("main._track_coverage")
    @patch("strategies.form_ops._dismiss_overlays")
    def test_continue_when_forms_processed(self, _dismiss, _track, _submit, _fill, _detect):
        from main import _handle_multi_section_forms
        _detect.return_value = [
            {"form_selector": "#f1", "field_count": 2, "has_submit": True,
             "form_id": "f1", "form_action": "/save"},
        ]
        ctx = self._make_ctx()
        result = _handle_multi_section_forms(ctx, {"url": "http://localhost/settings"})
        self.assertEqual(result, "CONTINUE")
        _fill.assert_called_once()
        _submit.assert_called_once()

    @patch("strategies.form_ops._detect_form_sections_raw")
    @patch("strategies.form_ops._fill_form_section", return_value={"NAME": "Alice"})
    @patch("strategies.form_ops._submit_form")
    @patch("main._track_coverage")
    @patch("strategies.form_ops._dismiss_overlays")
    def test_dedup_skips_already_processed(self, _dismiss, _track, _submit, _fill, _detect):
        from main import _handle_multi_section_forms, _normalize_url
        _detect.return_value = [
            {"form_selector": "#f1", "field_count": 2, "has_submit": True,
             "form_id": "f1", "form_action": "/save"},
        ]
        ctx = self._make_ctx()
        # Pre-add dedup key
        url = _normalize_url("http://localhost/settings")
        ctx._filled_states.add(f"P40|{url}|#f1")
        result = _handle_multi_section_forms(ctx, {"url": "http://localhost/settings"})
        self.assertEqual(result, "SKIP")
        _fill.assert_not_called()

    @patch("strategies.form_ops._detect_form_sections_raw")
    @patch("strategies.form_ops._fill_form_section", return_value={})
    @patch("strategies.form_ops._submit_form")
    @patch("main._track_coverage")
    @patch("strategies.form_ops._dismiss_overlays")
    def test_skip_submit_if_no_fields_filled(self, _dismiss, _track, _submit, _fill, _detect):
        from main import _handle_multi_section_forms
        _detect.return_value = [
            {"form_selector": "#f1", "field_count": 2, "has_submit": True,
             "form_id": "f1", "form_action": "/save"},
        ]
        ctx = self._make_ctx()
        result = _handle_multi_section_forms(ctx, {"url": "http://localhost/settings"})
        # Empty payload → no submit, so no section processed
        self.assertEqual(result, "SKIP")
        _submit.assert_not_called()


class TestContainerBoundSubmit(unittest.TestCase):
    """P40: _submit_form with container_selector restricts button search."""

    def _make_ctx(self):
        ctx = MagicMock()
        ctx.runtime.browser = MagicMock()
        ctx.runtime.browser.page = MagicMock()
        ctx.runtime.browser.execute.return_value = MagicMock(success=True)
        ctx.runtime.blackbox_coverage_tracker = MagicMock()
        ctx.last_state_hash = "hash1"
        ctx.runtime.site_map = MagicMock()
        return ctx

    @patch("strategies.form_ops.FuzzyMatcher")
    def test_container_bound_finds_button_in_container(self, _fm):
        from main import _submit_form
        ctx = self._make_ctx()
        # Create mock button element within container
        mock_btn = MagicMock()
        mock_btn.is_visible.return_value = True
        mock_btn.get_attribute.side_effect = lambda attr: {
            "id": "sub1", "type": "submit"
        }.get(attr, "")
        mock_btn.text_content.return_value = "Submit"
        mock_btn.inner_text.return_value = "Submit"

        mock_container = MagicMock()
        # The submit paths enumerate a form's actions rather than taking the first
        # match, so that a form offering several of them exercises all of them
        # across visits (see tests/test_form_action_rotation.py). Only the first
        # selector matches here, giving the single-action case.
        mock_container.query_selector_all.side_effect = lambda sel: (
            [mock_btn] if sel == "button[type='submit']" else []
        )

        ctx.runtime.browser.page.query_selector.return_value = mock_container
        ctx.runtime.browser.page.wait_for_load_state = MagicMock()

        state = {"url": "http://localhost/settings"}
        result = _submit_form(ctx, state, container_selector="#form1")
        # Container path calls btn.click() directly (not browser.execute)
        mock_btn.click.assert_called_once()
        self.assertTrue(result)

    def test_global_submit_rejects_text_input_fallback(self):
        from main import _submit_form
        ctx = self._make_ctx()
        ctx.viewport = MagicMock()
        ctx.matcher = MagicMock()
        ctx.perceptor = MagicMock()
        ctx.runtime.browser.page.query_selector.return_value = None
        ctx.viewport.get_actionable_elements.return_value = [
            {
                "selector": "input[type=\"text\"]",
                "tag": "input",
                "type": "text",
                "text": "",
                "value": "",
                "aria_label": "",
                "name": "query",
                "id": "search",
                "score": "5",
            }
        ]
        ctx.matcher.best_match.return_value = None
        ctx.perceptor.perceive.return_value = MagicMock(form_fields=[])

        result = _submit_form(ctx, {"html": "<input id='search' type='text'>"})

        self.assertFalse(result)
        ctx.runtime.browser.execute.assert_not_called()


# ══════════════════════════════════════════════════════════════════════
# P41: Multi-Account Workflow
# ══════════════════════════════════════════════════════════════════════

class TestLoadIdentities(unittest.TestCase):
    """P41: _load_identities() parses AUT_IDENTITIES env var."""

    @patch.dict(os.environ, {"AUT_IDENTITIES": "admin:pass123,employee:emp456"})
    def test_parse_two_identities(self):
        from main import _load_identities
        ids = _load_identities()
        self.assertEqual(len(ids), 2)
        self.assertEqual(ids[0], {"username": "admin", "password": "pass123"})
        self.assertEqual(ids[1], {"username": "employee", "password": "emp456"})

    @patch.dict(os.environ, {"AUT_IDENTITIES": ""})
    def test_empty_returns_empty(self):
        from main import _load_identities
        ids = _load_identities()
        self.assertEqual(ids, [])

    @patch.dict(os.environ, {}, clear=False)
    def test_missing_env_returns_empty(self):
        from main import _load_identities
        # Remove AUT_IDENTITIES if present
        os.environ.pop("AUT_IDENTITIES", None)
        ids = _load_identities()
        self.assertEqual(ids, [])

    @patch.dict(os.environ, {"AUT_IDENTITIES": "admin:pass:with:colons"})
    def test_password_with_colons(self):
        from main import _load_identities
        ids = _load_identities()
        self.assertEqual(len(ids), 1)
        self.assertEqual(ids[0]["username"], "admin")
        self.assertEqual(ids[0]["password"], "pass:with:colons")

    @patch.dict(os.environ, {"AUT_IDENTITIES": " admin : pass123 , emp : ep "})
    def test_whitespace_stripped(self):
        from main import _load_identities
        ids = _load_identities()
        self.assertEqual(ids[0], {"username": "admin", "password": "pass123"})
        self.assertEqual(ids[1], {"username": "emp", "password": "ep"})

    @patch.dict(os.environ, {"AUT_IDENTITIES": "bad_entry,admin:pass"})
    def test_skip_entries_without_colon(self):
        from main import _load_identities
        ids = _load_identities()
        self.assertEqual(len(ids), 1)
        self.assertEqual(ids[0]["username"], "admin")


class TestResetExplorationState(unittest.TestCase):
    """P41: _reset_exploration_state() clears all tracking sets."""

    def test_resets_all_tracking(self):
        from main import _reset_exploration_state
        ctx = MagicMock()
        # Use real sets so .clear() actually works
        ctx._filled_states = {"a", "b"}
        ctx._visited_links = {"x", "y"}
        ctx._explored_nav = {"n"}
        ctx._interacted_url_selectors = {"ius"}
        ctx._isp_tested_states = {"isp"}
        ctx._consecutive_no_progress = 5
        ctx._coverage_stall_count = 10
        ctx._deep_interaction_mode = True

        _reset_exploration_state(ctx)

        self.assertEqual(len(ctx._filled_states), 0)
        self.assertEqual(len(ctx._visited_links), 0)
        self.assertEqual(len(ctx._explored_nav), 0)
        self.assertEqual(len(ctx._interacted_url_selectors), 0)
        self.assertEqual(len(ctx._isp_tested_states), 0)
        self.assertEqual(ctx._consecutive_no_progress, 0)
        self.assertEqual(ctx._coverage_stall_count, 0)
        self.assertEqual(ctx._deep_interaction_mode, False)


class TestSwitchAccount(unittest.TestCase):
    """P41: _switch_account() logs out and logs in with new credentials."""

    def _make_ctx(self):
        ctx = MagicMock()
        ctx.aut_url = "http://localhost:3001"
        ctx.aut_name = "timeoff"
        ctx.runtime.browser = MagicMock()
        ctx.runtime.browser.execute.return_value = MagicMock(success=True)
        ctx.runtime.resource_pool = MagicMock()
        ctx.runtime.resource_pool._resources = []
        ctx.runtime.resource_pool.add = MagicMock()
        ctx.cred_store = MagicMock()
        ctx.perceptor = MagicMock()
        return ctx

    @patch("main._submit_form")
    @patch("main._fill_form_fields", return_value={"ACCOUNT": "alice"})
    @patch("main._build_injector")
    def test_switch_account_succeeds(self, _inj, _fill, _submit):
        from main import _switch_account
        ctx = self._make_ctx()

        # Mock Playwright page for direct-fill approach
        pw_page = MagicMock()
        ctx.runtime.browser.page = pw_page
        pw_page.context = MagicMock()
        pw_page.url = "http://localhost:3001/"
        pw_page.title.return_value = "Dashboard"

        # Track query_selector calls; return truthy for login form fields
        # during fill, then None for the post-submit "#username" check
        _calls = []
        def _qs(sel):
            _calls.append(sel)
            # Post-submit check: 2nd call to #username → form gone
            if sel == "#username" and _calls.count("#username") >= 3:
                return None
            if sel in ("#username", "#password", "#login"):
                return MagicMock()
            return None
        pw_page.query_selector.side_effect = _qs
        pw_page.goto.return_value = None
        pw_page.fill.return_value = None
        pw_page.wait_for_load_state.return_value = None

        okay = _switch_account(ctx, "alice", "pass123")
        pw_page.context.clear_cookies.assert_called_once()
        self.assertTrue(pw_page.fill.called)
        self.assertGreaterEqual(pw_page.goto.call_count, 1)
        # Intentional role-switch logout must stay isolated from the recovery-driven
        # rebuild path (main.py::_close_browser_for_recovery), which snapshots
        # storage_state before browser.close(). _switch_account should never touch
        # browser.close()/snapshot_storage_state() — it clears cookies directly.
        ctx.runtime.browser.close.assert_not_called()
        ctx.runtime.browser.snapshot_storage_state.assert_not_called()

    @patch("main._submit_form")
    @patch("main._fill_form_fields", return_value={"ACCOUNT": "alice"})
    @patch("main._build_injector")
    def test_switch_account_falls_back_to_sign_in_button(self, _inj, _fill, _submit):
        from main import _switch_account
        ctx = self._make_ctx()
        ctx.aut_url = "http://localhost:3201"
        ctx.aut_name = "gadael"

        pw_page = MagicMock()
        ctx.runtime.browser.page = pw_page
        pw_page.context = MagicMock()
        pw_page.url = "http://localhost:3201/"
        pw_page.title.return_value = "Dashboard"
        pw_page.goto.return_value = None
        pw_page.fill.return_value = None
        pw_page.wait_for_load_state.return_value = None
        sign_in_btn = MagicMock()
        sign_in_btn.is_visible.return_value = True
        username_el = MagicMock()
        password_el = MagicMock()
        query_counts = {"input[name='username']": 0, "input[type='password']": 0}

        def _qs(sel):
            if sel in query_counts:
                query_counts[sel] += 1
                if query_counts[sel] >= 3:
                    return None
            if sel == "button[type='submit']":
                return None
            if sel == "button:has-text('Sign In')":
                return sign_in_btn
            if sel == "input[name='username']":
                return username_el
            if sel == "input[type='password']":
                return password_el
            return None

        pw_page.query_selector.side_effect = _qs
        okay = _switch_account(ctx, "alice", "pass123")

        self.assertTrue(okay)
        sign_in_btn.click.assert_called_once()

    @patch("main._submit_form")
    @patch("main._fill_form_fields", return_value={})
    @patch("main._build_injector")
    def test_switch_clears_old_resources(self, _inj, _fill, _submit):
        """Old ACCOUNT/PASSWORD resources should be removed before adding new ones."""
        from main import _switch_account
        from agent_framework import Resource
        ctx = self._make_ctx()
        # Pre-existing resources
        old_acct = MagicMock()
        old_acct.type = "ACCOUNT"
        old_pw = MagicMock()
        old_pw.type = "PASSWORD"
        other = MagicMock()
        other.type = "COMPANY_NAME"
        ctx.runtime.resource_pool._resources = [old_acct, old_pw, other]

        # Mock Playwright page
        pw_page = MagicMock()
        ctx.runtime.browser.page = pw_page
        pw_page.context = MagicMock()
        pw_page.url = "http://localhost:3001/"
        pw_page.title.return_value = "Dashboard"

        _calls = []
        def _qs(sel):
            _calls.append(sel)
            if sel == "#username" and _calls.count("#username") >= 3:
                return None
            if sel in ("#username", "#password", "#login"):
                return MagicMock()
            return None
        pw_page.query_selector.side_effect = _qs
        pw_page.goto.return_value = None
        pw_page.fill.return_value = None
        pw_page.wait_for_load_state.return_value = None

        _switch_account(ctx, "bob", "bob_pass")

        remaining = ctx.runtime.resource_pool._resources
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0].type, "COMPANY_NAME")


# ══════════════════════════════════════════════════════════════════════
# P42: File Upload Interaction
# ══════════════════════════════════════════════════════════════════════

class TestGetTestFileForInput(unittest.TestCase):
    """P42: _get_test_file_for_input returns correct fixture paths."""

    def test_csv_accept(self):
        from main import _get_test_file_for_input
        path = _get_test_file_for_input(".csv")
        self.assertIsNotNone(path)
        self.assertTrue(path.endswith("test.csv"))
        self.assertTrue(os.path.exists(path))

    def test_text_csv_mime(self):
        from main import _get_test_file_for_input
        path = _get_test_file_for_input("text/csv")
        self.assertIsNotNone(path)
        self.assertTrue(path.endswith("test.csv"))

    def test_empty_accept_returns_default_csv(self):
        from main import _get_test_file_for_input
        path = _get_test_file_for_input("")
        self.assertIsNotNone(path)
        self.assertTrue(path.endswith("test.csv"))

    def test_unknown_type_returns_none(self):
        from main import _get_test_file_for_input
        path = _get_test_file_for_input("application/pdf")
        self.assertIsNone(path)

    def test_txt_accept(self):
        from main import _get_test_file_for_input
        path = _get_test_file_for_input(".txt")
        self.assertIsNotNone(path)

    def test_fixture_file_has_content(self):
        """resources/test.csv should have valid CSV content."""
        from main import _RESOURCES_DIR
        csv_path = os.path.join(_RESOURCES_DIR, "test.csv")
        self.assertTrue(os.path.exists(csv_path))
        with open(csv_path) as f:
            lines = f.readlines()
        self.assertGreater(len(lines), 1)
        # First line should be a header
        header = lines[0].strip()
        self.assertIn("name", header.lower())


class TestHandleFileInputs(unittest.TestCase):
    """P42: _handle_file_inputs detects file inputs and injects test files."""

    def _make_ctx(self):
        ctx = MagicMock()
        ctx.runtime.browser = MagicMock()
        ctx.runtime.browser.page = MagicMock()
        ctx.runtime.browser.execute.return_value = MagicMock(success=True)
        ctx.runtime.site_map = MagicMock()
        ctx.last_state_hash = "hash1"
        return ctx

    def test_handles_file_field_from_perception(self):
        from main import _handle_file_inputs
        ctx = self._make_ctx()

        ff = MagicMock()
        ff.field_type = "file"
        ff.selector = "#csv_file"
        ff.name = "csv_file"
        ff.semantic_role = "FILE_UPLOAD"

        perception = MagicMock()
        perception.form_fields = [ff]

        mock_el = MagicMock()
        mock_el.get_attribute.return_value = ".csv"
        ctx.runtime.browser.page.query_selector.return_value = mock_el
        ctx.runtime.browser.page.query_selector_all.return_value = []

        site_map = MagicMock()
        count = _handle_file_inputs(ctx, perception, site_map)
        self.assertGreaterEqual(count, 1)
        ctx.runtime.browser.execute.assert_called()

    def test_skips_auth_form_file_inputs(self):
        from main import _handle_file_inputs
        from agent_framework import PageType
        ctx = self._make_ctx()

        ff = MagicMock()
        ff.field_type = "file"
        ff.selector = "#fileInput"

        perception = MagicMock()
        perception.form_fields = [ff]
        perception.page_type = PageType.LOGIN_FORM

        site_map = MagicMock()
        count = _handle_file_inputs(ctx, perception, site_map)
        self.assertEqual(count, 0)
        ctx.runtime.browser.execute.assert_not_called()

    def test_returns_zero_when_no_file_inputs(self):
        from main import _handle_file_inputs
        ctx = self._make_ctx()
        perception = MagicMock()
        perception.form_fields = []
        ctx.runtime.browser.page.query_selector_all.return_value = []
        site_map = MagicMock()
        count = _handle_file_inputs(ctx, perception, site_map)
        self.assertEqual(count, 0)

    def test_dom_scan_ignores_invisible_file_inputs(self):
        from main import _handle_file_inputs
        ctx = self._make_ctx()
        perception = MagicMock()
        perception.form_fields = []
        perception.page_type = None

        hidden_input = MagicMock()
        hidden_input.is_visible.return_value = False
        ctx.runtime.browser.page.query_selector_all.return_value = [hidden_input]

        site_map = MagicMock()
        count = _handle_file_inputs(ctx, perception, site_map)
        self.assertEqual(count, 0)
        ctx.runtime.browser.execute.assert_not_called()

    def test_no_browser_page_returns_zero(self):
        from main import _handle_file_inputs
        ctx = MagicMock()
        ctx.runtime.browser = MagicMock(spec=[])  # No .page attribute
        perception = MagicMock()
        perception.form_fields = []
        count = _handle_file_inputs(ctx, perception, MagicMock())
        self.assertEqual(count, 0)


class TestBrowserSetInputFilesAction(unittest.TestCase):
    """P42: The browser driver should support set_input_files action."""

    def test_set_input_files_in_driver(self):
        """Verify the action name is handled in execute()."""
        # We just verify the infrastructure code contains the handler
        import infrastructure.browser_drivers as bd
        source = open(bd.__file__).read()
        self.assertIn("set_input_files", source)
        self.assertIn("select_option", source)


# ══════════════════════════════════════════════════════════════════════
# P40 Integration: _reason_and_act calls _handle_multi_section_forms
# ══════════════════════════════════════════════════════════════════════

class TestP40IntegrationInReasonAndAct(unittest.TestCase):
    """P40 should be called in _reason_and_act AFTER single-form handling."""

    def test_p40_check_present_in_reason_and_act(self):
        """Verify the source code calls _handle_multi_section_forms."""
        import main
        import inspect
        source = inspect.getsource(main._reason_and_act)
        self.assertIn("_handle_multi_section_forms", source)
        # P40 must appear AFTER has_fillable_fields (normal form handling first)
        p40_pos = source.index("_handle_multi_section_forms")
        fillable_pos = source.index("has_fillable_fields")
        self.assertGreater(p40_pos, fillable_pos,
                           "P40 multi-form check must come AFTER single-form check")

    def test_p40_skipped_on_login_page(self):
        """P40 should not fire on login/register pages."""
        import main
        import inspect
        source = inspect.getsource(main._reason_and_act)
        # Check the guard: not p.has_login_form
        self.assertIn("has_login_form", source)


# ══════════════════════════════════════════════════════════════════════
# P41 Integration: run() uses identity pool
# ══════════════════════════════════════════════════════════════════════

class TestP41IntegrationInRun(unittest.TestCase):
    """P41: Identity pool should be loaded and used in run()."""

    def test_identity_pool_in_run_source(self):
        import main
        import inspect
        source = inspect.getsource(main.run)
        self.assertIn("_load_identities", source)
        self.assertIn("_switch_account", source)
        self.assertIn("_reset_exploration_state", source)
        self.assertIn("_identity_pool", source)


# ══════════════════════════════════════════════════════════════════════
# Dynamic overlay detection (de-hardcode)
# ══════════════════════════════════════════════════════════════════════

class TestDynamicOverlayDetection(unittest.TestCase):
    """core/overlay.py should use dynamic z-index detection."""

    def test_detect_dynamic_overlays_function_exists(self):
        from core.overlay import _detect_dynamic_overlays
        self.assertTrue(callable(_detect_dynamic_overlays))

    def test_detect_dynamic_overlays_returns_list(self):
        from core.overlay import _detect_dynamic_overlays
        page = MagicMock()
        page.evaluate.return_value = []
        result = _detect_dynamic_overlays(page)
        self.assertIsInstance(result, list)

    def test_detect_dynamic_overlays_with_high_z(self):
        from core.overlay import _detect_dynamic_overlays
        page = MagicMock()
        page.evaluate.return_value = [{"selector": ".modal-overlay", "z_index": 1050}]
        result = _detect_dynamic_overlays(page)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["z_index"], 1050)


# ── Visibility Filter Tests ──────────────────────────────────────────────

class TestFilterVisibleFields(unittest.TestCase):
    """Test _filter_visible_fields removes hidden fields."""

    def test_filters_out_invisible_fields(self):
        from main import _filter_visible_fields
        from agent_framework import FormField
        page = MagicMock()
        # First field visible, second hidden, third visible
        page.evaluate.return_value = [True, False, True]
        fields = [
            FormField(selector="#a", field_type="text", name="a"),
            FormField(selector="#b", field_type="text", name="b"),
            FormField(selector="#c", field_type="text", name="c"),
        ]
        result = _filter_visible_fields(page, fields)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].selector, "#a")
        self.assertEqual(result[1].selector, "#c")

    def test_keeps_buttons_even_if_invisible(self):
        from main import _filter_visible_fields
        from agent_framework import FormField
        page = MagicMock()
        page.evaluate.return_value = [False, False]
        fields = [
            FormField(selector="#submit", field_type="submit", name="go"),
            FormField(selector="#btn", field_type="button", name="click"),
        ]
        result = _filter_visible_fields(page, fields)
        self.assertEqual(len(result), 2)

    def test_returns_all_on_js_error(self):
        from main import _filter_visible_fields
        from agent_framework import FormField
        page = MagicMock()
        page.evaluate.side_effect = Exception("JS error")
        fields = [FormField(selector="#a", field_type="text", name="a")]
        result = _filter_visible_fields(page, fields)
        self.assertEqual(len(result), 1)

    def test_empty_fields_returns_empty(self):
        from main import _filter_visible_fields
        page = MagicMock()
        result = _filter_visible_fields(page, [])
        self.assertEqual(result, [])


# ── Checkbox Dedup Tests ─────────────────────────────────────────────────

class TestCheckboxDedup(unittest.TestCase):
    """Test that checkbox testing uses URL-based dedup."""

    def test_checkbox_dedup_skips_retested_url(self):
        from strategies.controls import _test_interactive_controls
        from agent_framework import FormField, Perception, PageType
        ctx = MagicMock()
        ctx._tested_control_urls = set()
        page = MagicMock()
        ctx.runtime.browser.page = page
        page.query_selector_all.return_value = []

        p = Perception(url="http://localhost/settings/general/")
        p.form_fields = [FormField(selector="#cb1", field_type="checkbox", name="cb1")]

        # First call should process (returns > 0 or at least marks URL)
        _test_interactive_controls(ctx, p, {})
        # URL gets normalized (trailing slash stripped)
        self.assertTrue(len(ctx._tested_control_urls) > 0)

        # Second call with same URL should skip
        page.query_selector.reset_mock()
        result = _test_interactive_controls(ctx, p, {})
        self.assertEqual(result, 0)

    def test_checkbox_force_click(self):
        """Checkbox el.click() should use force=True."""
        from strategies.controls import _test_single_checkbox
        from agent_framework import FormField
        page = MagicMock()
        el = MagicMock()
        page.query_selector.return_value = el
        el.is_checked.return_value = False
        el.is_disabled.return_value = False
        el.get_attribute.return_value = ""

        cb = FormField(selector="#test_cb", field_type="checkbox", name="test")
        _test_single_checkbox(page, cb)

        # Verify force=True was used in click calls
        for c in el.click.call_args_list:
            self.assertTrue(c.kwargs.get("force", False),
                            f"click() should use force=True, got: {c}")


if __name__ == "__main__":
    unittest.main()
