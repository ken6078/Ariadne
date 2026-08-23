"""Regression tests for the silent-no-op submit gate.

Two independent defects let a form that never reached the server be reported as
a successful submit:

1. The harness's own browser-side coverage collector POSTs to /coverage/browser
   on a timer, and the write detector counted those, so a submit that changed
   nothing still logged "committed 5 write(s): ['browser','browser',…]".
2. When the gate DID fire, `_last_post_submit_silent_noop` was set and then read
   by nobody — the detection was correct and inert.

Both meant the repair strategies never learned the page still had an unusable
control (Gadael's D3 timeline: fields filled, button pressed, zero requests).
"""
from types import SimpleNamespace

from aiguide_standalone.strategies.form_ops import _is_save_request


def _req(method, url):
    return SimpleNamespace(method=method, url=url)


class TestTelemetryIsNotAWrite:
    def test_coverage_collector_post_is_not_a_write(self):
        assert _is_save_request(_req("POST", "http://localhost:3201/coverage/browser")) is False

    def test_coverage_object_put_is_not_a_write(self):
        assert _is_save_request(_req("PUT", "http://localhost:3201/coverage/object")) is False

    def test_other_telemetry_endpoints_are_not_writes(self):
        for url in (
            "http://app/__coverage__",
            "http://app/jacoco/dump",
            "http://app/telemetry/events",
            "http://app/metrics",
            "http://app/analytics?x=1",
            "http://app/beacon",
        ):
            assert _is_save_request(_req("POST", url)) is False, url

    def test_real_application_writes_still_count(self):
        for method, url in (
            ("POST", "http://localhost:3201/rest/account/requests"),
            ("POST", "http://localhost:3201/rest/admin/users"),
            ("PUT", "http://localhost:3201/rest/admin/rights/1"),
            ("DELETE", "http://localhost:3201/rest/admin/rights/1"),
        ):
            assert _is_save_request(_req(method, url)) is True, url

    def test_reads_are_still_not_writes(self):
        assert _is_save_request(_req("GET", "http://app/rest/requests")) is False
        assert _is_save_request(_req("POST", "http://app/rest/getList")) is False

    def test_an_endpoint_merely_containing_coverage_as_a_word_is_unaffected(self):
        # "/coverages" is a plausible application resource; only the telemetry
        # path segment itself is excluded.
        assert _is_save_request(_req("POST", "http://app/rest/coverages")) is True


class TestSilentNoopEngagesTheTeacher:
    """The flag must reach the widget teacher's trigger, not just be recorded."""

    def test_trigger_reads_the_flag(self):
        import inspect

        from aiguide_standalone.strategies import exploration

        src = inspect.getsource(exploration._maybe_run_widget_teacher)
        assert "_last_post_submit_silent_noop" in src, (
            "the silent-no-op flag must gate the widget teacher; it was previously "
            "set by the submit path and read by nobody"
        )
        # and it must be able to bypass the stall gate
        assert "not silent_noop" in src
