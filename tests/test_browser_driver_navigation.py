import unittest
from types import SimpleNamespace
from unittest import mock

from agent_framework import ActionCommand
from infrastructure.browser_drivers import PlaywrightDriver


class _FakePage:
    def __init__(self):
        self.goto_calls = []
        self.wait_calls = []
        self.evaluate_calls = []

    def goto(self, url, **kwargs):
        self.goto_calls.append((url, kwargs))

    def wait_for_load_state(self, state, timeout=None):
        self.wait_calls.append((state, timeout))

    def evaluate(self, script, *args):
        self.evaluate_calls.append((script, args))
        if "body.outerHTML" in script:
            return "<body><script>boom()</script><div> Alpha </div></body>"
        return ""


class _FakeFillPage:
    def __init__(self):
        self.fill_calls = []
        self.dispatched = []

    def fill(self, selector, value):
        self.fill_calls.append((selector, value))

    def select_option(self, selector, value):
        self.fill_calls.append((selector, value))

    def dispatch_event(self, selector, event_type):
        self.dispatched.append((selector, event_type))

    def wait_for_load_state(self, state, timeout=None):
        pass


class TestPlaywrightDriverFillEvents(unittest.TestCase):
    def test_fill_dispatches_change_and_blur(self):
        # framework-managed inputs (ExtJS/React) need change/blur to register a fill,
        # else a later Save reads an unchanged model and fires no request.
        driver = PlaywrightDriver(timeout_ms=3000, base_url="http://localhost:3204")
        page = _FakeFillPage()
        driver._handles = SimpleNamespace(page=page)

        result = driver.execute(ActionCommand(
            goal_id="g", action_name="fill",
            params={"selector": "#name", "value": "Bob"},
        ))

        self.assertTrue(result.success)
        self.assertEqual(page.fill_calls, [("#name", "Bob")])
        events = [ev for sel, ev in page.dispatched if sel == "#name"]
        self.assertIn("change", events)
        self.assertIn("blur", events)

    def test_fill_many_dispatches_change_blur_per_field(self):
        driver = PlaywrightDriver(timeout_ms=3000, base_url="http://localhost:3204")
        page = _FakeFillPage()
        driver._handles = SimpleNamespace(page=page)

        driver.execute(ActionCommand(
            goal_id="g", action_name="fill_many",
            params={"pairs": [{"selector": "#a", "value": "1"},
                              {"selector": "#b", "value": "2", "type": "select"}]},
        ))

        for sel in ("#a", "#b"):
            events = [ev for s, ev in page.dispatched if s == sel]
            self.assertIn("change", events, sel)
            self.assertIn("blur", events, sel)


class TestPlaywrightDriverNavigation(unittest.TestCase):
    def test_navigate_uses_bounded_timeout(self):
        driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        fake_page = _FakePage()
        driver._handles = SimpleNamespace(page=fake_page)

        result = driver.execute(
            ActionCommand(
                goal_id="nav",
                action_name="navigate",
                params={"url": "http://localhost:3201/#/admin/users"},
            )
        )

        self.assertTrue(result.success)
        self.assertEqual(len(fake_page.goto_calls), 1)
        url, kwargs = fake_page.goto_calls[0]
        self.assertEqual(url, "http://localhost:3201/#/admin/users")
        self.assertEqual(kwargs.get("wait_until"), "domcontentloaded")
        self.assertEqual(kwargs.get("timeout"), 4321)
        self.assertEqual(fake_page.wait_calls[-1], ("networkidle", 4321))

    def test_step_screenshot_policy_can_throttle_repeated_urls(self):
        with mock.patch.dict(
            "os.environ",
            {
                "CAPTURE_STEP_SCREENSHOTS": "1",
                "STEP_SCREENSHOT_EVERY_N": "4",
                "STEP_SCREENSHOT_ONLY_ON_URL_CHANGE": "1",
            },
            clear=False,
        ):
            driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")

        driver._step_count = 2
        driver._last_screenshot_url = "http://localhost:3201/#/admin/users"
        self.assertFalse(driver._should_capture_step_screenshot("http://localhost:3201/#/admin/users"))
        self.assertFalse(driver._should_capture_step_screenshot("http://localhost:3201/#/admin/requests"))
        driver._step_count = 4
        self.assertTrue(driver._should_capture_step_screenshot("http://localhost:3201/#/admin/requests"))

    def test_html_budget_is_not_tied_to_an_aut_name(self):
        """The capture budget must key off document size, never the AUT name.

        It previously defaulted to compact <body> for gadael specifically, which
        made a resource limit an application-identity decision.
        """
        for aut in ("gadael", "timeoff", ""):
            with mock.patch.dict("os.environ", {"AUT_NAME": aut}, clear=False):
                driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
            self.assertEqual(driver._browser_html_scope, "document", aut)
            self.assertFalse(driver._browser_html_compact, aut)
            self.assertEqual(driver._browser_html_max_chars, 0, aut)

    def test_oversized_document_trips_compaction_for_any_aut(self):
        with mock.patch.dict(
            "os.environ", {"AUT_NAME": "some-new-app", "BROWSER_HTML_ADAPT_THRESHOLD": "500"}, clear=False
        ):
            driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")

        driver._adapt_html_budget(200)
        self.assertEqual(driver._browser_html_scope, "document")

        driver._adapt_html_budget(5000)
        self.assertEqual(driver._browser_html_scope, "body")
        self.assertTrue(driver._browser_html_compact)
        self.assertEqual(driver._browser_html_max_chars, 200000)

    def test_explicit_env_freezes_the_budget(self):
        with mock.patch.dict(
            "os.environ",
            {"BROWSER_HTML_SCOPE": "document", "BROWSER_HTML_ADAPT_THRESHOLD": "500"},
            clear=False,
        ):
            driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")

        driver._adapt_html_budget(999999)
        self.assertEqual(driver._browser_html_scope, "document")
        self.assertFalse(driver._browser_html_compact)

    def test_capture_runtime_html_compacts_body_content(self):
        with mock.patch.dict(
            "os.environ",
            {
                "BROWSER_HTML_SCOPE": "body",
                "BROWSER_HTML_COMPACT": "1",
                "BROWSER_HTML_MAX_CHARS": "0",
            },
            clear=False,
        ):
            driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        fake_page = _FakePage()
        driver._handles = SimpleNamespace(page=fake_page)

        html = driver.capture_runtime_html()

        self.assertIn("<body><div> Alpha </div></body>", html)
        self.assertNotIn("<script>", html)


class TestPlaywrightDriverStorageStateRecovery(unittest.TestCase):
    """A memory-guard/error-recovery rebuild must preserve cookies/localStorage
    (via storage_state) instead of forcing a fresh, logged-out browser context."""

    def test_snapshot_is_noop_before_start(self):
        driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        driver.snapshot_storage_state()
        self.assertIsNone(driver._pending_storage_state)

    def test_snapshot_captures_context_storage_state(self):
        driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        fake_context = mock.Mock()
        fake_context.storage_state.return_value = {"cookies": [{"name": "connect.sid"}]}
        driver._handles = SimpleNamespace(page=_FakePage(), context=fake_context)

        driver.snapshot_storage_state()

        self.assertEqual(driver._pending_storage_state, {"cookies": [{"name": "connect.sid"}]})

    def test_snapshot_failure_is_swallowed(self):
        driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        fake_context = mock.Mock()
        fake_context.storage_state.side_effect = RuntimeError("boom")
        driver._handles = SimpleNamespace(page=_FakePage(), context=fake_context)

        driver.snapshot_storage_state()  # must not raise

        self.assertIsNone(driver._pending_storage_state)

    def _patched_playwright(self):
        fake_page = mock.Mock()
        fake_context = mock.Mock()
        fake_context.new_page.return_value = fake_page
        fake_context.on = mock.Mock()
        fake_browser = mock.Mock()
        fake_browser.new_context.return_value = fake_context
        fake_playwright_instance = mock.Mock()
        fake_playwright_instance.chromium.launch.return_value = fake_browser
        fake_sync_playwright_cm = mock.Mock()
        fake_sync_playwright_cm.start.return_value = fake_playwright_instance
        return fake_sync_playwright_cm, fake_browser

    def test_start_restores_pending_storage_state_once(self):
        driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        driver._pending_storage_state = {"cookies": [{"name": "connect.sid"}]}
        fake_sync_playwright_cm, fake_browser = self._patched_playwright()

        with mock.patch("playwright.sync_api.sync_playwright", return_value=fake_sync_playwright_cm):
            driver.start()

        fake_browser.new_context.assert_called_once_with(
            storage_state={"cookies": [{"name": "connect.sid"}]},
            accept_downloads=True,
        )
        self.assertIsNone(driver._pending_storage_state)

    def test_start_without_pending_storage_state_uses_fresh_context(self):
        driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        fake_sync_playwright_cm, fake_browser = self._patched_playwright()

        with mock.patch("playwright.sync_api.sync_playwright", return_value=fake_sync_playwright_cm):
            driver.start()

        # accept_downloads is stated explicitly rather than left to the default:
        # the download event is load-bearing for recognising export actions as
        # outcomes, and a flipped default would silently disable that again.
        fake_browser.new_context.assert_called_once_with(accept_downloads=True)


class TestPlaywrightDriverLowMemoryArgs(unittest.TestCase):
    """Chromium low-memory launch flags curb per-navigation renderer heap growth
    (the dominant memory-guard pressure for SPAs like Gadael)."""

    def test_low_memory_args_enabled_by_default(self):
        driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        args = driver._low_memory_chromium_args()
        self.assertIn("--disable-gpu", args)
        self.assertIn("--disk-cache-size=0", args)
        self.assertIn("--disable-dev-shm-usage", args)
        self.assertTrue(any(a.startswith("--js-flags=--max-old-space-size=") for a in args))

    def test_low_memory_args_can_be_disabled(self):
        with mock.patch.dict("os.environ", {"BROWSER_LOW_MEMORY": "0"}, clear=False):
            driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
            self.assertEqual(driver._low_memory_chromium_args(), [])

    def test_v8_old_space_cap_is_configurable_and_omittable(self):
        with mock.patch.dict("os.environ", {"BROWSER_V8_MAX_OLD_SPACE_MB": "256"}, clear=False):
            driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
            self.assertIn("--js-flags=--max-old-space-size=256", driver._low_memory_chromium_args())
        with mock.patch.dict("os.environ", {"BROWSER_V8_MAX_OLD_SPACE_MB": "0"}, clear=False):
            driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
            self.assertFalse(
                any(a.startswith("--js-flags=") for a in driver._low_memory_chromium_args())
            )

    def test_start_passes_low_memory_args_to_launch(self):
        driver = PlaywrightDriver(timeout_ms=4321, base_url="http://localhost:3201")
        fake_page = mock.Mock()
        fake_context = mock.Mock()
        fake_context.new_page.return_value = fake_page
        fake_context.on = mock.Mock()
        fake_browser = mock.Mock()
        fake_browser.new_context.return_value = fake_context
        fake_playwright_instance = mock.Mock()
        fake_playwright_instance.chromium.launch.return_value = fake_browser
        fake_cm = mock.Mock()
        fake_cm.start.return_value = fake_playwright_instance

        with mock.patch("playwright.sync_api.sync_playwright", return_value=fake_cm):
            driver.start()

        _, kwargs = fake_playwright_instance.chromium.launch.call_args
        self.assertIn("args", kwargs)
        self.assertIn("--disable-gpu", kwargs["args"])


if __name__ == "__main__":
    unittest.main()
