"""Treating a downloaded file as an outcome rather than a dead click.

Export, report and print actions are the one class of real outcome that every
existing success signal is blind to at once:

    write-effect gate   nothing is written, so the submit reads as a silent no-op
    similarity check    the DOM does not change, so the page reads as a repeat
    coverage delta      the server work is a read, so the step usually gains 0

The action is therefore indistinguishable from clicking a dead button, and the
stall machinery evicts the agent from the page — permanently once the route is
shelved.

The hypothesis that this unlocks agilefant's 1,447 statements of export/report
code was tested and is FALSE: its timesheet export downloads a real file and
adds +0 statements, the neighbouring report button having already covered that
path. What remains is worth keeping on its own terms — the run could not see
this class of outcome at all — but it is not a coverage claim.

Detection is deliberately doubled up, because the two halves miss different
cases: page.on("download") does not fire when the response opens in a viewer or
a new tab, and Content-Disposition is absent when a blob is built client-side.
"""
import os
from types import SimpleNamespace

import pytest

from aiguide_standalone.infrastructure.browser_drivers import PlaywrightDriver
from aiguide_standalone.main import _action_produced_a_download


def _driver():
    return PlaywrightDriver.__new__(PlaywrightDriver)   # no browser needed


def _wired(driver):
    """A driver with just the state the download bookkeeping touches."""
    import threading
    driver._downloads = []
    driver._captured_requests = []
    driver._runtime_issues = []
    driver._lock = threading.RLock()
    driver._handles = None
    driver._is_intercepting = False
    return driver


def _response(url, status=200, disposition=None):
    headers = {"content-type": "application/octet-stream"}
    if disposition:
        headers["content-disposition"] = disposition
    return SimpleNamespace(url=url, status=status, headers=headers,
                           request=SimpleNamespace(resource_type="document"))


class TestTheDriverNoticesDownloads:
    def test_the_download_event_records_the_filename(self):
        d = _wired(_driver())
        d._on_download(SimpleNamespace(suggested_filename="iteration.xls", url="http://x/e"))
        assert d.drain_downloads() == ["iteration.xls"]

    def test_a_download_with_no_filename_falls_back_to_its_url(self):
        d = _wired(_driver())
        d._on_download(SimpleNamespace(suggested_filename="", url="http://x/export.csv"))
        assert d.drain_downloads() == ["http://x/export.csv"]

    def test_an_attachment_response_is_recorded_without_any_event(self):
        d = _wired(_driver())
        d._on_response(_response("http://x/report.pdf",
                                 disposition='attachment; filename="report.pdf"'))
        assert d.drain_downloads() == ["http://x/report.pdf"]

    def test_an_ordinary_response_records_nothing(self):
        d = _wired(_driver())
        d._on_response(_response("http://x/api/users"))
        assert d.drain_downloads() == []

    def test_a_failed_response_is_not_a_download(self):
        """A 500 that happens to set the header produced no file."""
        d = _wired(_driver())
        d._on_response(_response("http://x/export", status=500, disposition="attachment"))
        assert d.drain_downloads() == []

    def test_the_event_and_the_header_do_not_double_count(self):
        d = _wired(_driver())
        d._on_download(SimpleNamespace(suggested_filename="a.csv", url="http://x/a.csv"))
        d._on_download(SimpleNamespace(suggested_filename="a.csv", url="http://x/a.csv"))
        assert d.drain_downloads() == ["a.csv"]

    def test_draining_clears(self):
        d = _wired(_driver())
        d._on_download(SimpleNamespace(suggested_filename="a.csv", url=""))
        assert d.drain_downloads() == ["a.csv"]
        assert d.drain_downloads() == []

    def test_a_new_interception_starts_from_empty(self):
        d = _wired(_driver())
        d._on_download(SimpleNamespace(suggested_filename="stale.csv", url=""))
        d._start_intercept()
        assert d.drain_downloads() == []

    def test_the_buffer_is_bounded(self):
        d = _wired(_driver())
        for i in range(200):
            d._on_download(SimpleNamespace(suggested_filename=f"f{i}.csv", url=""))
        assert len(d.drain_downloads()) <= 40


class TestTheAgentSignal:
    def _ctx(self, names):
        return SimpleNamespace(
            runtime=SimpleNamespace(browser=SimpleNamespace(drain_downloads=lambda: list(names)))
        )

    def test_no_download_is_not_an_outcome(self):
        assert _action_produced_a_download(self._ctx([])) is False

    def test_a_download_is_an_outcome(self):
        ctx = self._ctx(["iteration.xls"])
        assert _action_produced_a_download(ctx) is True
        assert ctx._download_outcomes == 1

    def test_outcomes_accumulate_across_steps(self):
        ctx = self._ctx([])
        step = iter([["a.csv", "b.csv"], ["c.csv"]])
        ctx.runtime.browser.drain_downloads = lambda: next(step)
        _action_produced_a_download(ctx)
        _action_produced_a_download(ctx)
        assert ctx._download_outcomes == 3

    def test_the_same_file_again_is_not_a_new_outcome(self):
        """Re-fetching one file is as unproductive as re-clicking any control.

        Counting it grants the route unlimited immunity from stall accounting.
        Observed on gadael: one endpoint re-emitted an attachment response on 44
        of the run's 129 steps, muting a third of the run's stall signal while
        adding no code coverage at all.
        """
        ctx = self._ctx(["report.csv"])
        assert _action_produced_a_download(ctx) is True
        assert _action_produced_a_download(ctx) is False
        assert ctx._download_outcomes == 1

    def test_a_new_file_still_counts_after_a_repeat(self):
        ctx = self._ctx([])
        step = iter([["a.csv"], ["a.csv"], ["a.csv", "b.csv"]])
        ctx.runtime.browser.drain_downloads = lambda: next(step)
        assert _action_produced_a_download(ctx) is True
        assert _action_produced_a_download(ctx) is False
        assert _action_produced_a_download(ctx) is True     # b.csv is new
        assert ctx._download_outcomes == 2

    def test_names_are_logged_whole(self):
        """Truncating made two distinct URLs print identically, which read as a
        broken de-duplication that was not broken."""
        import inspect

        from aiguide_standalone import main

        src = inspect.getsource(main._action_produced_a_download)
        assert "[:40]" not in src

    def test_a_driver_without_the_method_is_safe(self):
        """An older driver must degrade to 'no signal', never to a crash."""
        ctx = SimpleNamespace(runtime=SimpleNamespace(browser=SimpleNamespace()))
        assert _action_produced_a_download(ctx) is False

    def test_a_mock_driver_does_not_read_as_a_download(self):
        """The signal must require a real sequence, not merely a truthy value.

        A MagicMock browser returns a truthy object with no length, which read as
        "a download happened" and suppressed stall accounting on every single
        step — this signal's own failure mode, inverted. Caught by two unrelated
        stall tests rather than by anything here, hence this test.
        """
        from unittest.mock import MagicMock

        ctx = SimpleNamespace(runtime=SimpleNamespace(browser=MagicMock()))
        assert _action_produced_a_download(ctx) is False

    def test_a_non_sequence_return_is_rejected(self):
        for value in (True, 3, "report.csv", {"a": 1}):
            ctx = self._ctx([])
            ctx.runtime.browser.drain_downloads = lambda v=value: v
            assert _action_produced_a_download(ctx) is False, value

    def test_the_kill_switch_works(self, monkeypatch):
        monkeypatch.setenv("DISABLE_DOWNLOAD_OUTCOME_SIGNAL", "1")
        assert _action_produced_a_download(self._ctx(["a.csv"])) is False

    def test_the_kill_switch_does_not_drain(self, monkeypatch):
        """Disabled means inert, so re-enabling mid-run cannot fire on old files."""
        drained = []
        ctx = SimpleNamespace(runtime=SimpleNamespace(
            browser=SimpleNamespace(drain_downloads=lambda: drained.append(1) or ["a"])))
        monkeypatch.setenv("DISABLE_DOWNLOAD_OUTCOME_SIGNAL", "1")
        _action_produced_a_download(ctx)
        assert drained == []


class TestWiring:
    def _source(self):
        import inspect

        from aiguide_standalone import main

        src = inspect.getsource(main)
        start = src.index("_download_outcome = _action_produced_a_download(ctx)")
        return src[start: start + 4000]

    def test_the_drain_happens_before_the_branch_that_consumes_it(self):
        """Draining inside the else-branch would leave a download sitting in the
        buffer whenever coverage grew, ready to excuse a later idle step."""
        src = self._source()
        assert src.index("if current_progress > last_progress") < src.index("elif _download_outcome:")

    def test_a_download_step_is_not_counted_as_stall(self):
        src = self._source()
        branch = src.index("elif _download_outcome:")
        increment = src.index("ctx._coverage_stall_count += 1", branch)
        assert src.index("else:", branch) < increment, (
            "the download branch must sit above the stall increment, not inside it"
        )

    def test_a_download_clears_the_page_pressure_it_would_have_added(self):
        src = self._source()
        branch = src[src.index("elif _download_outcome:"): src.index("ctx._coverage_stall_count += 1")]
        assert "_page_stall_count[current_url] = 0" in branch
        assert "_clear_similarity_route_pressure" in branch, (
            "an export page reached its cooldown by looking repetitive; leaving that "
            "pressure in place re-evicts it on the next visit"
        )
