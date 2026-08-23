"""Not paying for a networkidle the application can never reach.

`networkidle` resolves after 500ms of network quiet. An app that polls, or holds
a socket open, never gets there, so each wait burns its whole timeout and
returns having learned nothing. Measured directly:

    4gaboards   domcontentloaded 0.56s | load 0.42s | networkidle 25s TIMEOUT
    gadael                                            networkidle 25s TIMEOUT

Those two are exactly the slowest applications in the campaign, by a wide
margin — steps completed over three 60-minute rounds:

    parabank 3406 | timeoff 2122 | agilefant 1543 | realworld 1384
    gadael 351 | 4gaboards 361

The diagnosis already existed as a comment on one call site, with an env knob
that only that site honoured; the other twenty spent 3-10s each, several times
per step, on the same doomed wait.

It has to be learned rather than configured: which apps idle is not known in
advance and changes with a single added WebSocket. Hence three strikes, then
stop asking — and re-probe periodically, because "not idling" can be a phase
(an upload in flight) rather than a property of the application.
"""
import pytest

from aiguide_standalone.core import page_settle
from aiguide_standalone.core.page_settle import reset_state, settle, stats


class FakePage:
    """Records waits; `idles` decides whether networkidle ever resolves."""

    def __init__(self, idles=True):
        self.idles = idles
        self.waits = []
        self.pauses = []

    def wait_for_load_state(self, state, timeout=0):
        self.waits.append((state, timeout))
        if state == "networkidle" and not self.idles:
            raise TimeoutError("networkidle never reached")

    def wait_for_timeout(self, ms):
        self.pauses.append(ms)


@pytest.fixture(autouse=True)
def _clean():
    reset_state()
    yield
    reset_state()


class TestAnApplicationThatIdles:
    def test_it_waits_for_networkidle_and_says_so(self):
        page = FakePage(idles=True)
        assert settle(page, 5000) is True
        assert page.waits == [("networkidle", 5000)]

    def test_it_keeps_waiting_for_every_call(self):
        page = FakePage(idles=True)
        for _ in range(20):
            settle(page, 5000)
        assert all(w[0] == "networkidle" for w in page.waits)
        assert stats()["never_idles"] is False


class TestAnApplicationThatNeverIdles:
    def test_it_gives_up_after_three_strikes(self):
        page = FakePage(idles=False)
        for _ in range(3):
            settle(page, 5000)
        assert stats()["never_idles"] is True

    def test_two_timeouts_are_not_enough(self):
        """One slow page, or an upload in flight, must not flip it."""
        page = FakePage(idles=False)
        settle(page, 5000)
        settle(page, 5000)
        assert stats()["never_idles"] is False

    def test_a_success_in_between_resets_the_count(self):
        page = FakePage(idles=False)
        settle(page, 5000)
        settle(page, 5000)
        page.idles = True
        settle(page, 5000)
        page.idles = False
        settle(page, 5000)
        assert stats()["never_idles"] is False

    def test_it_stops_asking_for_networkidle(self):
        page = FakePage(idles=False)
        for _ in range(3):
            settle(page, 5000)
        page.waits.clear()
        settle(page, 5000)
        assert [w[0] for w in page.waits] == ["domcontentloaded"]

    def test_the_fallback_still_lets_the_dom_settle(self):
        page = FakePage(idles=False)
        for _ in range(4):
            settle(page, 5000)
        assert page.pauses and page.pauses[-1] > 0, (
            "dropping the wait entirely would read the DOM mid-render"
        )

    def test_the_settle_pause_is_tunable(self, monkeypatch):
        monkeypatch.setenv("SETTLE_FALLBACK_MS", "50")
        page = FakePage(idles=False)
        for _ in range(4):
            settle(page, 5000)
        assert page.pauses[-1] == 50

    def test_it_never_raises(self):
        assert settle(FakePage(idles=False), 5000) is False

    def test_the_saved_time_is_counted(self):
        page = FakePage(idles=False)
        for _ in range(6):
            settle(page, 5000)
        assert stats()["saved_ms"] >= 5000 * 3


class TestReprobing:
    def test_it_re_probes_eventually(self):
        page = FakePage(idles=False)
        for _ in range(3):
            settle(page, 1000)
        page.waits.clear()
        for _ in range(page_settle._REPROBE_EVERY + 1):
            settle(page, 1000)
        assert any(w[0] == "networkidle" for w in page.waits), (
            "a page that stopped idling because of an upload must get another chance"
        )

    def test_a_successful_re_probe_restores_normal_waiting(self):
        page = FakePage(idles=False)
        for _ in range(3):
            settle(page, 1000)
        page.idles = True
        for _ in range(page_settle._REPROBE_EVERY + 1):
            settle(page, 1000)
        assert stats()["never_idles"] is False


class TestSafety:
    def test_a_missing_page_is_not_an_error(self):
        assert settle(None, 5000) is False

    def test_the_kill_switch_restores_the_old_behaviour(self, monkeypatch):
        monkeypatch.setenv("DISABLE_ADAPTIVE_SETTLE", "1")
        page = FakePage(idles=False)
        for _ in range(10):
            settle(page, 5000)
        assert all(w[0] == "networkidle" for w in page.waits)
        assert stats()["never_idles"] is False

    def test_a_page_that_throws_on_the_fallback_too_is_survivable(self):
        class Hostile(FakePage):
            def wait_for_load_state(self, state, timeout=0):
                raise RuntimeError("detached")

            def wait_for_timeout(self, ms):
                raise RuntimeError("detached")

        page = Hostile(idles=False)
        for _ in range(5):
            assert settle(page, 5000) is False


class TestWiring:
    def test_no_call_site_still_waits_for_networkidle_directly(self):
        """Twenty-one sites were replaced. A new direct wait would be exempt from
        the adaptation and silently reintroduce the cost."""
        import glob
        import os
        import re

        root = os.path.dirname(os.path.dirname(os.path.abspath(page_settle.__file__)))
        offenders = []
        for path in (["main.py"] + glob.glob("core/*.py") + glob.glob("strategies/*.py")
                     + glob.glob("infrastructure/*.py")):
            full = os.path.join(root, path)
            if not os.path.exists(full) or full.endswith("page_settle.py"):
                continue
            for i, line in enumerate(open(full, encoding="utf-8"), 1):
                if re.search(r'wait_for_load_state\(\s*"networkidle"', line):
                    offenders.append(f"{path}:{i}")
        assert not offenders, f"direct networkidle waits left: {offenders}"
