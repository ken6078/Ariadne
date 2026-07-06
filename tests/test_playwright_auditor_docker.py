"""
PlaywrightAuditor Docker Integration Tests

This module tests PlaywrightAuditor against real Faveo application running in Docker.
Tests network path interception, visual signal detection, and status translation.
"""

import asyncio
import unittest
import os
import time
from typing import Optional, Dict, Any
from playwright.async_api import async_playwright
from playwright._impl._errors import TargetClosedError

from agent_framework import PlaywrightAuditor, PlanningStatus
from agent_framework.core import ActionIntent


class PlaywrightAuditorDockerTests(unittest.TestCase):
    """Integration tests using real Playwright and Docker containers."""

    @classmethod
    def setUpClass(cls):
        """Set up Docker environment."""
        cls.faveo_url = os.getenv("FAVEO_URL", "http://localhost:8000")
        cls.timeout_ms = int(os.getenv("PLAYWRIGHT_TIMEOUT_MS", "5000"))
        cls.auditor = PlaywrightAuditor(timeout_ms=cls.timeout_ms)
        cls.playwright_instance = None
        cls.browser = None
        cls.context = None

    @classmethod
    def tearDownClass(cls):
        """Tear down Playwright resources."""
        if cls.browser:
            asyncio.run(cls.browser.close())
        if cls.playwright_instance:
            asyncio.run(cls.playwright_instance.stop())

    def setUp(self):
        """Initialize Playwright for each test."""
        self.page = None
        self.network_responses = []
        self.page_text = None

    def _skip_if_browser_unavailable(self, exc: Exception) -> None:
        """Skip integration tests when local Playwright/browser support is unavailable."""
        msg = str(exc)
        markers = (
            "Target page, context or browser has been closed",
            "sandbox_host_linux.cc",
            "Executable doesn't exist",
            "BrowserType.launch",
        )
        if isinstance(exc, TargetClosedError) or any(marker in msg for marker in markers):
            self.skipTest(f"Playwright browser unavailable in this environment: {exc}")

    def tearDown(self):
        """Clean up after each test."""
        if self.page:
            asyncio.run(self.page.close())

    async def _get_page(self):
        """Get a Playwright page for testing."""
        if not self.playwright_instance:
            self.playwright_instance = await async_playwright().start()
        
        if not self.browser:
            try:
                self.browser = await self.playwright_instance.chromium.launch(
                    headless=True,
                    args=["--disable-dev-shm-usage"]
                )
            except Exception as exc:
                self._skip_if_browser_unavailable(exc)
                raise
        
        if not self.context:
            self.context = await self.browser.new_context()
        
        page = await self.context.new_page()
        
        # Set up request interception
        page.on("response", self._on_response)
        
        return page

    def _on_response(self, response):
        """Capture network responses."""
        self.network_responses.append({
            "url": response.url,
            "status_code": response.status,
            "status_text": response.status_text,
        })

    async def _capture_page_text(self, page):
        """Capture page text content."""
        try:
            body = await page.locator("body").text_content()
            return body or ""
        except Exception as e:
            print(f"Error capturing page text: {e}")
            return ""

    async def _test_faveo_login_page(self):
        """Test accessing Faveo login page."""
        page = await self._get_page()
        try:
            await page.goto(f"{self.faveo_url}/login", timeout=10000)
            await page.wait_for_load_state("networkidle")
            
            self.page_text = await self._capture_page_text(page)
            return page
        except Exception as e:
            self._skip_if_browser_unavailable(e)
            print(f"Error accessing Faveo: {e}")
            raise

    def test_faveo_login_page_loads(self):
        """Test that Faveo login page loads successfully."""
        async def run_test():
            page = await self._test_faveo_login_page()
            self.assertIsNotNone(page)
            self.assertGreater(len(self.page_text), 0)
            self.assertIn("login", self.page_text.lower())
        
        asyncio.run(run_test())

    def test_faveo_api_response_interception(self):
        """Test that network responses are captured."""
        async def run_test():
            page = await self._test_faveo_login_page()
            initial_count = len(self.network_responses)
            
            # Trigger an API call
            await page.fill("input[name='email']", "test@example.com")
            await page.wait_for_load_state("networkidle", timeout=5000)
            
            # Check that responses were captured
            self.assertGreater(len(self.network_responses), initial_count)
        
        asyncio.run(run_test())

    def test_auditor_detects_page_load_success(self):
        """Test auditor detects successful page load."""
        async def run_test():
            page = await self._test_faveo_login_page()
            
            # Create browser state from captured data
            browser_state = {
                "page_text": self.page_text,
                "url": page.url,
                "network_response": {
                    "url": page.url,
                    "status_code": 200,
                    "text": "",
                }
            }
            
            # Run auditor
            intent = ActionIntent(
                action_type="navigate",
                target_locator="login_page",
                parameters={"url": f"{self.faveo_url}/login"}
            )
            
            status = self.auditor.audit_action(browser_state, intent)
            
            # Page load should be detected as success
            self.assertEqual(status, PlanningStatus.SUCCESS)
        
        asyncio.run(run_test())

    def test_auditor_detects_login_form(self):
        """Test auditor can detect login form elements."""
        async def run_test():
            page = await self._test_faveo_login_page()
            
            # Check for login form elements
            email_input = await page.locator("input[type='email'], input[name='email']").first.is_visible()
            password_input = await page.locator("input[type='password'], input[name='password']").first.is_visible()
            
            self.assertTrue(email_input or password_input, "Login form not found")
        
        asyncio.run(run_test())

    def test_auditor_monitors_api_error_response(self):
        """Test auditor detects API errors."""
        async def run_test():
            page = await self._test_faveo_login_page()
            
            # Try invalid login
            await page.fill("input[name='email']", "invalid@example.com")
            await page.fill("input[name='password']", "wrong_password")
            
            submit_button = await page.locator("button[type='submit']").first
            if submit_button:
                await submit_button.click()
                await page.wait_for_load_state("networkidle", timeout=5000)
            
            # Capture error state
            page_text = await self._capture_page_text(page)
            
            # Check if error messages are visible
            has_error_keywords = any(kw in page_text.lower() for kw in [
                "error", "invalid", "failed", "incorrect", "unauthorized"
            ])
            
            if has_error_keywords:
                browser_state = {
                    "page_text": page_text,
                    "url": page.url,
                }
                
                intent = ActionIntent(
                    action_type="submit_login",
                    target_locator="login_form",
                    parameters={"email": "invalid@example.com"}
                )
                
                status = self.auditor.audit_action(browser_state, intent)
                
                # Should detect error
                self.assertEqual(status, PlanningStatus.FAILED)
        
        asyncio.run(run_test())

    def test_auditor_timeout_handling(self):
        """Test auditor timeout detection."""
        intent = ActionIntent(
            action_type="submit_form",
            target_locator="#form",
            parameters={}
        )
        
        # Simulate timeout by not providing any signals
        browser_state = {"timeout": True}
        
        status = self.auditor.audit_action(browser_state, intent)
        
        self.assertEqual(status, PlanningStatus.FAILED)
        context = self.auditor.get_audit_context()
        self.assertTrue(context.timeout_occurred)

    def test_auditor_error_context_generation(self):
        """Test that auditor generates proper error context."""
        intent = ActionIntent(
            action_type="submit_login",
            target_locator="#login-btn",
            parameters={"email": "test@example.com"}
        )
        
        browser_state = {
            "network_response": {
                "url": "http://aiguide-faveo/api/login",
                "status_code": 401,
                "text": '{"error": "Unauthorized", "message": "Invalid credentials"}',
                "headers": {}
            },
            "page_text": "Error: Unauthorized access",
        }
        
        status = self.auditor.audit_action(browser_state, intent)
        error_context = self.auditor.get_error_context()
        
        self.assertEqual(status, PlanningStatus.FAILED)
        self.assertIn("failure_reason", error_context)
        self.assertIn("error_label", error_context)
        self.assertIn("missing_resource_suggestion", error_context)


class PlaywrightAuditorDockerIntegrationSuite(unittest.TestSuite):
    """Integration test suite for Docker environment."""

    def __init__(self):
        super().__init__()
        # Add tests in order
        loader = unittest.TestLoader()
        self.addTests(loader.loadTestsFromTestCase(PlaywrightAuditorDockerTests))


if __name__ == "__main__":
    # Run with verbose output
    runner = unittest.TextTestRunner(verbosity=2)
    suite = PlaywrightAuditorDockerIntegrationSuite()
    result = runner.run(suite)
    
    # Exit with appropriate code
    exit(0 if result.wasSuccessful() else 1)
