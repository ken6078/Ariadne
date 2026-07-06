"""
Comprehensive tests for PlaywrightAuditor dual-channel monitoring.

Tests cover:
- Network path (HTTP response detection)
- Visual path (DOM text scanning)
- Status translation logic
- Error classification and labeling
- Timeout handling
- Error context generation
- Docker/headless compatibility
"""

import unittest
from agent_framework import (
    PlaywrightAuditor,
    AuditContext,
    NetworkSignal,
    VisualSignal,
    PlanningStatus,
)
from agent_framework.core import ActionIntent


class TestNetworkSignal(unittest.TestCase):
    """Test network signal detection and error parsing."""

    def test_network_signal_detects_error_response(self):
        """Network signals should identify 4xx/5xx responses."""
        signal = NetworkSignal(
            url="https://api.example.com/login",
            status_code=401,
            response_text='{"error": "Unauthorized"}',
        )
        self.assertTrue(signal.is_error_response())

    def test_network_signal_detects_success_response(self):
        """Network signals should identify 2xx responses."""
        signal = NetworkSignal(
            url="https://api.example.com/login",
            status_code=200,
            response_text='{"success": true}',
        )
        self.assertFalse(signal.is_error_response())

    def test_network_signal_parses_json_error_body(self):
        """Network signals should extract error info from JSON responses."""
        signal = NetworkSignal(
            url="https://api.example.com/login",
            status_code=400,
            response_text='{"error": "invalid credentials", "code": "WRONG_PASSWORD"}',
        )
        parsed = signal.parse_error_body()
        
        self.assertIn("json", parsed)
        self.assertEqual(parsed.get("error"), "invalid credentials")
        self.assertEqual(parsed.get("code"), "WRONG_PASSWORD")

    def test_network_signal_handles_non_json_response(self):
        """Network signals should handle plain text error responses."""
        signal = NetworkSignal(
            url="https://api.example.com/login",
            status_code=500,
            response_text="Internal Server Error",
        )
        parsed = signal.parse_error_body()
        
        self.assertIn("raw", parsed)
        self.assertEqual(parsed["raw"], "Internal Server Error")


class TestVisualSignal(unittest.TestCase):
    """Test visual/DOM signal detection."""

    def test_visual_signal_detects_success_keywords(self):
        """Visual signals should find success keywords in page text."""
        signal = VisualSignal(
            page_text="Login successful. Welcome to your dashboard.",
            page_url="https://example.com/dashboard",
        )
        
        self.assertTrue(signal.has_success_signal())
        self.assertGreater(len(signal.success_keywords_found), 0)

    def test_visual_signal_detects_error_keywords(self):
        """Visual signals should find error keywords in page text."""
        signal = VisualSignal(
            page_text="Invalid username or password",
            page_url="https://example.com/login",
        )
        
        self.assertTrue(signal.has_error_signal())
        self.assertGreater(len(signal.error_keywords_found), 0)

    def test_visual_signal_classifies_wrong_password_error(self):
        """Visual signals should classify password errors correctly."""
        signal = VisualSignal(
            page_text="Error: incorrect password provided",
            page_url="https://example.com/login",
        )
        
        classification = signal.classify_errors()
        self.assertEqual(classification, "WRONG_PASSWORD")

    def test_visual_signal_classifies_account_not_found_error(self):
        """Visual signals should classify account-not-found errors."""
        signal = VisualSignal(
            page_text="Account not found. Please register first.",
            page_url="https://example.com/login",
        )
        
        classification = signal.classify_errors()
        self.assertEqual(classification, "ACCOUNT_NOT_FOUND")

    def test_visual_signal_classifies_account_locked_error(self):
        """Visual signals should classify account-locked errors."""
        signal = VisualSignal(
            page_text="Your account has been locked due to multiple failed attempts.",
            page_url="https://example.com/login",
        )
        
        classification = signal.classify_errors()
        self.assertEqual(classification, "ACCOUNT_LOCKED")


class TestPlaywrightAuditorNetworkPath(unittest.TestCase):
    """Test network path detection in PlaywrightAuditor."""

    def test_auditor_detects_network_success(self):
        """Auditor should return SUCCESS for 2xx network responses."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={"username": "test", "password": "pass"},
        )
        browser_state = {
            "network_response": {
                "url": "https://api.example.com/login",
                "status_code": 200,
                "text": '{"success": true}',
                "headers": {},
            }
        }
        
        status = auditor.audit_action(browser_state, intent)
        
        self.assertEqual(status, PlanningStatus.SUCCESS)

    def test_auditor_detects_network_error_401(self):
        """Auditor should return FAILED for 401 errors."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={"username": "invalid", "password": "wrong"},
        )
        browser_state = {
            "network_response": {
                "url": "https://api.example.com/login",
                "status_code": 401,
                "text": '{"error": "Unauthorized", "message": "Invalid credentials"}',
                "headers": {},
            }
        }
        
        status = auditor.audit_action(browser_state, intent)
        
        self.assertEqual(status, PlanningStatus.FAILED)
        context = auditor.get_audit_context()
        self.assertIsNotNone(context)
        self.assertIn("Network error", context.decision_reason)

    def test_auditor_extracts_error_classification_from_response(self):
        """Auditor should classify errors based on response body."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "network_response": {
                "url": "https://api.example.com/login",
                "status_code": 401,
                "text": '{"error": "incorrect password"}',
                "headers": {},
            }
        }
        
        status = auditor.audit_action(browser_state, intent)
        context = auditor.get_audit_context()
        
        self.assertEqual(status, PlanningStatus.FAILED)
        self.assertEqual(context.error_label, "WRONG_PASSWORD")


class TestPlaywrightAuditorVisualPath(unittest.TestCase):
    """Test visual path detection in PlaywrightAuditor."""

    def test_auditor_detects_visual_success(self):
        """Auditor should return SUCCESS when success keywords found."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "page_text": "Welcome to your dashboard. You have successfully logged in.",
            "url": "https://example.com/dashboard",
        }
        
        status = auditor.audit_action(browser_state, intent)
        
        self.assertEqual(status, PlanningStatus.SUCCESS)

    def test_auditor_detects_visual_error(self):
        """Auditor should return FAILED when error keywords found."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "page_text": "Invalid username or password",
            "url": "https://example.com/login",
        }
        
        status = auditor.audit_action(browser_state, intent)
        
        self.assertEqual(status, PlanningStatus.FAILED)

    def test_auditor_classifies_error_from_visual_signal(self):
        """Auditor should classify error type from page text."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="register",
            target_locator="#signup-btn",
            parameters={},
        )
        browser_state = {
            "page_text": "This email is already registered.",
            "url": "https://example.com/signup",
        }
        
        status = auditor.audit_action(browser_state, intent)
        context = auditor.get_audit_context()
        
        self.assertEqual(status, PlanningStatus.FAILED)
        self.assertEqual(context.error_label, "ALREADY_EXISTS")


class TestPlaywrightAuditorDualPath(unittest.TestCase):
    """Test dual-path decision logic."""

    def test_network_error_takes_priority_over_visual_success(self):
        """Network errors should be prioritized in decision."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        # Network shows 500, page text shows success (inconsistent state)
        browser_state = {
            "network_response": {
                "url": "https://api.example.com/login",
                "status_code": 500,
                "text": "Internal Server Error",
                "headers": {},
            },
            "page_text": "Successfully submitted",
        }
        
        status = auditor.audit_action(browser_state, intent)
        
        # Network error should take priority
        self.assertEqual(status, PlanningStatus.FAILED)

    def test_visual_error_takes_priority_over_network_pending(self):
        """Visual errors should trigger failure even without network signal."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "page_text": "Invalid password entered",
            "url": "https://example.com/login",
        }
        
        status = auditor.audit_action(browser_state, intent)
        
        self.assertEqual(status, PlanningStatus.FAILED)


class TestPlaywrightAuditorTimeout(unittest.TestCase):
    """Test timeout handling."""

    def test_auditor_marks_timeout_failure(self):
        """Auditor should detect timeout signals and fail."""
        auditor = PlaywrightAuditor(timeout_ms=5000)
        intent = ActionIntent(
            action_type="submit_form",
            target_locator="#submit-btn",
            parameters={},
        )
        browser_state = {"timeout": True}
        
        status = auditor.audit_action(browser_state, intent)
        context = auditor.get_audit_context()
        
        self.assertEqual(status, PlanningStatus.FAILED)
        self.assertTrue(context.timeout_occurred)
        self.assertIn("timeout", context.decision_reason.lower())


class TestPlaywrightAuditorErrorContext(unittest.TestCase):
    """Test error context generation for recovery logic."""

    def test_error_context_includes_action_details(self):
        """Error context should include original action intent."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={"username": "test"},
        )
        browser_state = {
            "page_text": "Invalid credentials",
            "url": "https://example.com/login",
        }
        
        auditor.audit_action(browser_state, intent)
        error_context = auditor.get_error_context()
        
        self.assertEqual(error_context.get("action_type"), "submit_login")
        self.assertEqual(error_context.get("target_locator"), "#login-btn")

    def test_error_context_suggests_recovery_resource(self):
        """Error context should suggest recovery resources."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "page_text": "Your account is locked",
            "url": "https://example.com/login",
        }
        
        auditor.audit_action(browser_state, intent)
        error_context = auditor.get_error_context()
        
        self.assertIn("missing_resource_suggestion", error_context)
        self.assertEqual(error_context["missing_resource_suggestion"], "ACCOUNT_UNLOCK_TASK")

    def test_error_context_includes_http_details(self):
        """Error context should include HTTP status and body."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "network_response": {
                "url": "https://api.example.com/login",
                "status_code": 401,
                "text": '{"error": "wrong password"}',
                "headers": {},
            }
        }
        
        auditor.audit_action(browser_state, intent)
        error_context = auditor.get_error_context()
        
        self.assertIn("http_status", error_context)
        self.assertEqual(error_context["http_status"], 401)
        self.assertIn("http_error", error_context)


class TestPlaywrightAuditorHeadlessMode(unittest.TestCase):
    """Test compatibility with headless/Docker environments."""

    def test_auditor_handles_minimal_browser_state(self):
        """Auditor should work with minimal browser state in headless mode."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="click",
            target_locator="#button",
            parameters={},
        )
        # Minimal state: just page text
        browser_state = {"page_text": "Button clicked successfully"}
        
        status = auditor.audit_action(browser_state, intent)
        
        # Should handle gracefully
        self.assertIsNotNone(status)

    def test_auditor_handles_missing_fields_gracefully(self):
        """Auditor should handle partial/missing browser state fields."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="fill",
            target_locator="#input",
            parameters={},
        )
        # Empty state
        browser_state = {}
        
        status = auditor.audit_action(browser_state, intent)
        
        # Should return PENDING (no signal)
        self.assertEqual(status, PlanningStatus.PENDING)


class TestPlaywrightAuditorSignalStorage(unittest.TestCase):
    """Test signal capture and retrieval."""

    def test_auditor_stores_network_signals(self):
        """Auditor should retain network signals for inspection."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "network_response": {
                "url": "https://api.example.com/login",
                "status_code": 200,
                "text": '{"success": true}',
                "headers": {},
            }
        }
        
        auditor.audit_action(browser_state, intent)
        
        self.assertEqual(len(auditor.network_signals), 1)
        self.assertEqual(auditor.network_signals[0].status_code, 200)

    def test_auditor_stores_visual_signals(self):
        """Auditor should retain visual signals for inspection."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "page_text": "Successfully logged in",
            "url": "https://example.com/dashboard",
        }
        
        auditor.audit_action(browser_state, intent)
        
        self.assertEqual(len(auditor.visual_signals), 1)
        self.assertIn("dashboard", auditor.visual_signals[0].page_url)

    def test_auditor_can_clear_signals(self):
        """Auditor should support clearing signals for fresh audit."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={},
        )
        browser_state = {
            "page_text": "Success",
            "url": "https://example.com",
        }
        
        auditor.audit_action(browser_state, intent)
        self.assertEqual(len(auditor.visual_signals), 1)
        
        auditor.clear_signals()
        
        self.assertEqual(len(auditor.network_signals), 0)
        self.assertEqual(len(auditor.visual_signals), 0)
        self.assertIsNone(auditor.current_context)


class TestPlaywrightAuditorIntegration(unittest.TestCase):
    """Integration tests for complete audit flows."""

    def test_full_login_flow_success(self):
        """Full login success path: network + visual confirmation."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={"username": "user1", "password": "pass123"},
        )
        browser_state = {
            "network_response": {
                "url": "https://api.example.com/login",
                "status_code": 200,
                "text": '{"token": "abc123", "user": "user1"}',
                "headers": {"content-type": "application/json"},
            },
            "page_text": "Welcome back, user1! You have successfully logged in.",
            "url": "https://example.com/dashboard",
        }
        
        status = auditor.audit_action(browser_state, intent)
        context = auditor.get_audit_context()
        
        self.assertEqual(status, PlanningStatus.SUCCESS)
        self.assertIn("success", context.decision_reason.lower())

    def test_full_login_flow_wrong_password(self):
        """Full login failure: password error detection."""
        auditor = PlaywrightAuditor()
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={"username": "user1", "password": "wrong"},
        )
        browser_state = {
            "network_response": {
                "url": "https://api.example.com/login",
                "status_code": 401,
                "text": '{"error": "Invalid password", "code": "WRONG_PASSWORD"}',
                "headers": {},
            },
            "page_text": "Error: Incorrect password provided. Please try again.",
            "url": "https://example.com/login",
        }
        
        status = auditor.audit_action(browser_state, intent)
        context = auditor.get_audit_context()
        error_context = auditor.get_error_context()
        
        self.assertEqual(status, PlanningStatus.FAILED)
        self.assertEqual(context.error_label, "WRONG_PASSWORD")
        self.assertIn("WRONG_PASSWORD", str(error_context.get("error_label")))


if __name__ == "__main__":
    unittest.main()
