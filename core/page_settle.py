"""Waiting for a page to become usable, without paying for an idle that never comes.

Playwright's `networkidle` resolves when the network has been quiet for 500ms.
An application that polls or holds a socket open never satisfies that, so every
wait burns its entire timeout and returns having learned nothing. Measured
directly against the two applications concerned:

    4gaboards   domcontentloaded 0.56s | load 0.42s | networkidle 25s TIMEOUT
    gadael                                            networkidle 25s TIMEOUT

Those are exactly the two slowest applications in the campaign, and the gap is
not small — over three 60-minute rounds:

    parabank  3406 steps      timeoff   2122      agilefant 1543
    realworld 1384 steps      gadael     351      4gaboards  361

`browser_driver._wait_for_ready` already carried this diagnosis in a comment and
an env knob, but only for itself. The other twenty call sites still spent 3-10
seconds each, several times per step, waiting for a condition their application
cannot reach.

The fix has to be self-calibrating rather than a per-application setting: which
applications idle is not known in advance, can change with a feature (one
WebSocket is enough), and must not become another thing to configure. So the
first few waits are ordinary networkidle waits, and if they all time out this
concludes the application does not idle and stops asking. It re-probes
occasionally, because "does not idle" can be a phase — a page mid-upload rather
than a property of the app.
"""
from __future__ import annotations

import os
import threading
from typing import Any

# Consecutive timeouts before concluding the application does not idle. Three,
# so that a single slow page or an unlucky upload cannot flip it.
_TIMEOUTS_BEFORE_GIVING_UP = 3
# Calls to wait before re-probing once the conclusion has been drawn.
_REPROBE_EVERY = 120

_lock = threading.Lock()
_state = {"consecutive_timeouts": 0, "never_idles": False, "calls_since_probe": 0,
          "saved_ms": 0, "announced": False}


def _flag(name: str) -> bool:
    return str(os.environ.get(name, "")).strip().lower() in {"1", "true", "yes", "on"}


def reset_state() -> None:
    """Forget what was learned. For tests, and for a driver restart."""
    with _lock:
        _state.update({"consecutive_timeouts": 0, "never_idles": False,
                       "calls_since_probe": 0, "saved_ms": 0, "announced": False})


def stats() -> dict:
    with _lock:
        return dict(_state)


def _fallback(page: Any) -> None:
    """The wait to use once networkidle is known to be unreachable.

    domcontentloaded has fired long before, so this is nearly free; the short
    fixed pause afterwards is what actually buys the settled DOM that the
    networkidle wait was there to provide.
    """
    try:
        page.wait_for_load_state("domcontentloaded", timeout=3000)
    except Exception:
        pass
    delay = max(0, int(os.environ.get("SETTLE_FALLBACK_MS", "300") or 0))
    if delay:
        try:
            page.wait_for_timeout(delay)
        except Exception:
            pass


def settle(page: Any, timeout_ms: int = 5000, log: Any = None) -> bool:
    """Wait for `page` to be usable. Returns True if networkidle was reached.

    A drop-in for `page.wait_for_load_state("networkidle", timeout=N)`, except
    that it never raises and stops paying the timeout on an application that has
    already shown it cannot idle.
    """
    if page is None:
        return False
    if _flag("DISABLE_ADAPTIVE_SETTLE"):
        try:
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
            return True
        except Exception:
            return False

    with _lock:
        skip = _state["never_idles"]
        if skip:
            _state["calls_since_probe"] += 1
            if _state["calls_since_probe"] >= _REPROBE_EVERY:
                _state["calls_since_probe"] = 0
                skip = False              # occasional re-probe, in case it was a phase
            else:
                _state["saved_ms"] += max(0, int(timeout_ms or 0))
    if skip:
        _fallback(page)
        return False

    try:
        page.wait_for_load_state("networkidle", timeout=max(0, int(timeout_ms or 0)))
    except Exception:
        with _lock:
            _state["consecutive_timeouts"] += 1
            crossed = (_state["consecutive_timeouts"] >= _TIMEOUTS_BEFORE_GIVING_UP
                       and not _state["never_idles"])
            if crossed:
                _state["never_idles"] = True
                _state["calls_since_probe"] = 0
            announce = crossed and not _state["announced"]
            if announce:
                _state["announced"] = True
        if announce and log:
            log("Settle", f"networkidle timed out {_TIMEOUTS_BEFORE_GIVING_UP} times in a row — "
                          f"this application never goes idle (a poll or an open socket). "
                          f"Falling back to domcontentloaded + a short pause; re-probing every "
                          f"{_REPROBE_EVERY} waits.")
        _fallback(page)
        return False

    with _lock:
        _state["consecutive_timeouts"] = 0
        if _state["never_idles"]:
            _state["never_idles"] = False   # the re-probe succeeded
            _state["announced"] = False
    return True
