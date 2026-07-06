import unittest
from unittest.mock import patch

from infrastructure import DependencyInjector, MockDriver, PlaywrightDriver
import main as app_main


class TestDependencyInjector(unittest.TestCase):
    def test_injector_uses_mock_driver_when_playwright_disabled(self):
        env = {
            "ENABLE_PLAYWRIGHT": "0",
            "BROWSER_DRIVER": "",
            "AUT_ROOT_URL": "https://mock.local",
        }
        runtime = DependencyInjector(env=env).build_runtime()

        self.assertIsInstance(runtime.browser, MockDriver)

    def test_injector_uses_playwright_driver_when_enabled(self):
        env = {
            "ENABLE_PLAYWRIGHT": "1",
            "BROWSER_DRIVER": "playwright",
            "PLAYWRIGHT_HEADLESS": "1",
            "PLAYWRIGHT_TIMEOUT_MS": "5000",
            "AUT_ROOT_URL": "https://example.com",
        }
        runtime = DependencyInjector(env=env).build_runtime()

        self.assertIsInstance(runtime.browser, PlaywrightDriver)
        self.assertTrue(runtime.browser.headless)
        self.assertEqual(runtime.browser.timeout_ms, 5000)


class TestPlaywrightDriverRuntimeIssues(unittest.TestCase):
    def test_http_error_response_is_recorded_with_url(self):
        class FakeRequest:
            resource_type = "script"

        class FakeResponse:
            request = FakeRequest()
            status = 404
            url = "http://localhost:3200/static/js/missing.js"

        driver = PlaywrightDriver()

        driver._on_response(FakeResponse())
        snapshot = driver.get_runtime_issue_snapshot()

        self.assertEqual(snapshot["count"], 1)
        self.assertEqual(snapshot["console_errors"][0]["kind"], "http")
        self.assertEqual(snapshot["console_errors"][0]["level"], "script")
        self.assertEqual(snapshot["console_errors"][0]["url"], FakeResponse.url)
        self.assertIn("HTTP 404", snapshot["console_errors"][0]["text"])


class TestMainEntry(unittest.TestCase):
    def test_main_runs_with_mock_driver_without_upper_layer_changes(self):
        env = {
            "BROWSER_DRIVER": "mock",
            "ENABLE_PLAYWRIGHT": "0",
            "AGENT_GOAL": "submit_form",
            "AUT_ROOT_URL": "https://mock.local",
            "AUT_DEMO_USERNAME": "test@example.com",
            "AUT_DEMO_PASSWORD": "testpass",
        }

        with patch.dict("os.environ", env, clear=False):
            code = app_main.run()

        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
