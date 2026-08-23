"""Action execution with before/after snapshot diff analysis.

Responsibilities
----------------
- ``take_snapshot()`` — capture ``{url, html, text_content}`` from the live
  browser page, waiting for the page to finish loading first.
- ``execute_action_with_diff(action_coroutine)`` — three-phase execution:
  1. Before snapshot
  2. Execute the action + wait for network idle + short settle delay
  3. After snapshot + diff analysis → return ``(DiffVerdict, snapshot | diff_text)``

The diff analysis determines:
- **SUCCESS_NAVIGATED** — URL changed (page navigation).
- **SUCCESS_CONTENT_CHANGE** — same URL but significant text change (>100 chars).
- **FAILED_WITH_ERROR** — same URL + negligible change → extract the diff
  text (likely an inline validation error) and return it.
"""

from __future__ import annotations

import enum
import os
import re
import time
from dataclasses import dataclass, field
from difflib import unified_diff
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.logging import _log, _think
from core.page_settle import settle as _settle_page


# ---------------------------------------------------------------------------
# Snapshot value object
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PageSnapshot:
    """Immutable snapshot of a page at a point in time."""
    url: str
    html: str
    text_content: str
    visible_text_node_count: int = 0  # P-Diag: count of visible text nodes


# ---------------------------------------------------------------------------
# Diff Verdicts
# ---------------------------------------------------------------------------

class DiffVerdict(str, enum.Enum):
    SUCCESS_NAVIGATED = "SUCCESS_NAVIGATED"
    SUCCESS_CONTENT_CHANGE = "SUCCESS_CONTENT_CHANGE"
    FAILED_WITH_ERROR = "FAILED_WITH_ERROR"
    INPUT_CONTINUE = "INPUT_CONTINUE"        # fill/type action — DOM changed but expected
    INPUT_ERROR = "INPUT_ERROR"              # fill/type action — live validation error appeared


# ---------------------------------------------------------------------------
# Diff result
# ---------------------------------------------------------------------------

@dataclass
class DiffResult:
    """Outcome of an action with before/after analysis."""
    verdict: DiffVerdict
    before: PageSnapshot
    after: PageSnapshot
    diff_text: str = ""         # only meaningful for FAILED_WITH_ERROR


# -- Text diff threshold (characters) for "significant content change" ------
_CONTENT_CHANGE_THRESHOLD = 100
# -- Post-action settle delay (ms) — gives the page time to re-render ------
_SETTLE_DELAY_MS = 1500
# -- Shorter settle for input actions (just enough for live-validation) ------
_INPUT_SETTLE_DELAY_MS = 300
# -- Action types considered "input" (not a state transition) ------
_INPUT_ACTION_TYPES = frozenset({"fill", "type", "input", "fill_many"})

# Patterns that indicate a live-validation error near an input field
_VALIDATION_ERROR_PATTERNS = re.compile(
    r"invalid|error|required|too short|too long|must be|cannot be|please enter"
    r"|not valid|already exists|already taken|does not match|at least",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# BrowserSnapshotDriver — wraps a PlaywrightDriver / BrowserPort
# ---------------------------------------------------------------------------

class BrowserSnapshotDriver:
    """Wraps an existing browser driver to add snapshot + diff capabilities.

    Parameters
    ----------
    browser : BrowserPort (PlaywrightDriver)
        The existing browser driver instance (must expose ``.page`` and
        ``.execute()`` / ``.observe_state()``).
    settle_delay_ms : int
        Milliseconds to wait after action execution for the page to settle.
    """

    def __init__(self, browser: Any, *, settle_delay_ms: int = _SETTLE_DELAY_MS) -> None:
        self._browser = browser
        self._settle_delay_ms = settle_delay_ms
        # Visible-text budget. Previously defaulted off "is this gadael?"; the
        # property that matters is how much text a page actually produces, so it
        # is measured: the cap engages once a snapshot proves oversized, for
        # whatever AUT that turns out to be. An explicit env value freezes it.
        self._visible_text_max_chars = max(
            0, int(os.environ.get("SNAPSHOT_VISIBLE_TEXT_MAX_CHARS", "0") or 0)
        )
        self._visible_text_budget_locked = bool(
            os.environ.get("SNAPSHOT_VISIBLE_TEXT_MAX_CHARS", "").strip()
        )
        self._visible_text_adapt_threshold = max(
            0, int(os.environ.get("SNAPSHOT_VISIBLE_TEXT_ADAPT_THRESHOLD", "24000") or 0)
        )

    # -- Snapshot -----------------------------------------------------------

    def take_snapshot(self) -> PageSnapshot:
        """Capture the current page state, waiting for loading to complete first.

        Returns a frozen ``PageSnapshot`` with url, html, visible text,
        and visible text node count.
        """
        page = self._get_page()
        _timing = os.environ.get("STEP_TIMING", "0").strip() in ("1", "true", "yes", "on")
        _t = time.perf_counter if _timing else None

        # Wait for the page to be fully loaded
        _t0 = _t() if _t else 0
        self._wait_for_ready(page)
        _t_wait = (_t() - _t0) if _t else 0

        url = page.url
        _t0 = _t() if _t else 0
        capture_runtime_html = getattr(self._browser, "capture_runtime_html", None)
        if callable(capture_runtime_html):
            html = str(capture_runtime_html() or "")
        else:
            html = page.content()
        _t_html = (_t() - _t0) if _t else 0
        _t0 = _t() if _t else 0
        text_content = self._extract_visible_text(page, max_chars=self._visible_text_max_chars)
        if (
            not self._visible_text_budget_locked
            and not self._visible_text_max_chars
            and self._visible_text_adapt_threshold > 0
            and len(text_content) > self._visible_text_adapt_threshold
        ):
            # Cap at half the threshold that tripped it: enough to keep the page
            # recognisable, small enough to stop dominating the context window.
            self._visible_text_max_chars = self._visible_text_adapt_threshold // 2
            _log(
                "BrowserDriver",
                f"visible text {len(text_content)} chars exceeded "
                f"{self._visible_text_adapt_threshold}; capping at "
                f"{self._visible_text_max_chars} for the rest of the run",
            )
            text_content = text_content[: self._visible_text_max_chars]
        _t_text = (_t() - _t0) if _t else 0
        _t0 = _t() if _t else 0
        node_count = self._count_visible_text_nodes(page)
        _t_nodes = (_t() - _t0) if _t else 0
        if _timing:
            _log("StepTiming",
                 f"snapshot: wait={_t_wait*1000:.0f}ms html={_t_html*1000:.0f}ms(len={len(html)}) "
                 f"text={_t_text*1000:.0f}ms nodes={_t_nodes*1000:.0f}ms")
        return PageSnapshot(url=url, html=html, text_content=text_content,
                            visible_text_node_count=node_count)

    # -- Execute with diff --------------------------------------------------

    def execute_action_with_diff(
        self,
        action_fn: Callable[[], Any],
        *,
        action_type: str = "",
    ) -> DiffResult:
        """Execute an action and analyse the before/after page diff.

        Parameters
        ----------
        action_fn : callable
            A zero-argument callable that performs the browser action.
            Typically a lambda wrapping ``browser.execute(ActionCommand(…))``.
        action_type : str
            The type of action ("fill", "type", "click", etc.).  When this
            is an input action (fill/type/input/fill_many) the diff analysis
            uses a lighter-weight comparison that ignores expected DOM churn
            from live-validation, autocomplete, character counters, etc.

        Returns
        -------
        DiffResult
            Contains the verdict, both snapshots, and optional diff text.
        """
        is_input = action_type.lower() in _INPUT_ACTION_TYPES

        # ── Phase 1: Before snapshot ──
        before = self.take_snapshot()
        _think(f"[SnapshotDriver] Before: url={before.url}  text_len={len(before.text_content)}  is_input={is_input}")

        # ── Phase 2: Execute the action ──
        try:
            action_fn()
        except Exception as exc:
            _log("SnapshotDriver", f"Action raised: {exc}")
            after = self.take_snapshot()
            diff_text = str(exc)
            return DiffResult(
                verdict=DiffVerdict.FAILED_WITH_ERROR,
                before=before,
                after=after,
                diff_text=diff_text,
            )

        # ── Phase 2b: Settle — input gets a short wait; click gets full ──
        page = self._get_page()
        if is_input:
            self._settle_input(page)
        else:
            self._wait_for_ready(page)
            self._settle(page)

        # ── Phase 3: After snapshot ──
        after = self.take_snapshot()
        _think(f"[SnapshotDriver] After: url={after.url}  text_len={len(after.text_content)}")

        # ── Phase 4: Diff analysis — branched by action category ──
        if is_input:
            return self._analyse_input_diff(before, after)
        return self._analyse_diff(before, after)

    # -- Internal helpers ---------------------------------------------------

    def _analyse_diff(self, before: PageSnapshot, after: PageSnapshot) -> DiffResult:
        """Compare before and after snapshots and return a verdict."""

        # Case 1: URL changed → navigation
        if after.url != before.url:
            _think(f"[Diff] URL changed: {before.url} → {after.url} → SUCCESS_NAVIGATED")
            return DiffResult(
                verdict=DiffVerdict.SUCCESS_NAVIGATED,
                before=before,
                after=after,
            )

        # Case 2: Same URL — compute text delta
        added_text = self._extract_added_text(before.text_content, after.text_content)
        delta_len = len(added_text)

        # P-Diag: Also check visible text node count delta for subtle changes
        node_delta = after.visible_text_node_count - before.visible_text_node_count

        if delta_len > _CONTENT_CHANGE_THRESHOLD:
            _think(f"[Diff] Same URL, content delta={delta_len} chars, node_delta={node_delta} → SUCCESS_CONTENT_CHANGE")
            return DiffResult(
                verdict=DiffVerdict.SUCCESS_CONTENT_CHANGE,
                before=before,
                after=after,
                diff_text=added_text,
            )

        # P-Diag: Significant text node count change even if text delta is small
        # (e.g. icon change, badge update, toast appeared)
        if abs(node_delta) >= 3 and delta_len > 0:
            _think(f"[Diff] Same URL, small text delta={delta_len} but node_delta={node_delta} → checking errors")
            # Check if the new text looks like an error
            if added_text and _VALIDATION_ERROR_PATTERNS.search(added_text):
                return DiffResult(
                    verdict=DiffVerdict.FAILED_WITH_ERROR,
                    before=before,
                    after=after,
                    diff_text=added_text,
                )
            return DiffResult(
                verdict=DiffVerdict.SUCCESS_CONTENT_CHANGE,
                before=before,
                after=after,
                diff_text=added_text,
            )

        # Case 3: Negligible change — likely inline error or no effect
        _think(f"[Diff] Same URL, content delta={delta_len} chars → FAILED_WITH_ERROR")
        return DiffResult(
            verdict=DiffVerdict.FAILED_WITH_ERROR,
            before=before,
            after=after,
            diff_text=added_text if added_text else "",
        )

    def _analyse_input_diff(self, before: PageSnapshot, after: PageSnapshot) -> DiffResult:
        """Lightweight diff for fill/type actions.

        During input, DOM changes are *expected* (autocomplete dropdowns,
        character counters, live-validation badges).  We only care about:
        1. Did a validation error appear?  → INPUT_ERROR
        2. Otherwise → INPUT_CONTINUE (don't update the graph).
        """
        # If the URL changed during a fill, something unexpected happened
        # (e.g. an autosave redirect).  Treat as navigation to be safe.
        if after.url != before.url:
            _think(f"[Diff-Input] URL changed during input: {before.url} → {after.url} → treating as NAVIGATED")
            return DiffResult(
                verdict=DiffVerdict.SUCCESS_NAVIGATED,
                before=before,
                after=after,
            )

        added_text = self._extract_added_text(before.text_content, after.text_content)

        # Check for validation-error patterns in the newly added text
        if added_text and _VALIDATION_ERROR_PATTERNS.search(added_text):
            _think(f"[Diff-Input] Live-validation error detected: {added_text[:120]}")
            return DiffResult(
                verdict=DiffVerdict.INPUT_ERROR,
                before=before,
                after=after,
                diff_text=added_text,
            )

        # Normal input churn — not an error, not a navigation.
        _think(f"[Diff-Input] Input settled, delta={len(added_text)} chars → INPUT_CONTINUE")
        return DiffResult(
            verdict=DiffVerdict.INPUT_CONTINUE,
            before=before,
            after=after,
            diff_text=added_text,
        )

    def _extract_added_text(self, before_text: str, after_text: str) -> str:
        """Return only the text lines that were *added* in the ``after`` snapshot."""
        before_lines = before_text.splitlines()
        after_lines = after_text.splitlines()
        diff = unified_diff(before_lines, after_lines, lineterm="")
        added: list[str] = []
        for line in diff:
            if line.startswith("+") and not line.startswith("+++"):
                added.append(line[1:].strip())
        return "\n".join(added)

    def _extract_visible_text(self, page: Any, *, max_chars: int = 0) -> str:
        """Extract the visible (rendered) text from the page via JS."""
        try:
            if max_chars > 0:
                text: str = page.evaluate(
                    "(limit) => { const text = document.body ? document.body.innerText : ''; "
                    "return text ? text.slice(0, limit) : ''; }",
                    max_chars,
                )
            else:
                text = page.evaluate("() => document.body ? document.body.innerText : ''")
            return text or ""
        except Exception:
            return ""

    def _get_page(self) -> Any:
        """Obtain the Playwright page handle from the wrapped driver."""
        if hasattr(self._browser, "page"):
            return self._browser.page
        if hasattr(self._browser, "_handles") and self._browser._handles:
            return self._browser._handles.page
        raise RuntimeError("Cannot access Playwright page from the wrapped browser driver")

    def _wait_for_ready(self, page: Any) -> None:
        """Wait for the page to reach a usable state.

        An application that polls in the background never reaches networkidle, so the
        wait burns its FULL timeout — the dominant per-step cost, where the DOM
        processing itself is ~20ms. That is now handled once, for every call site in
        the run, by core.page_settle: it detects the condition from three consecutive
        timeouts and stops paying for it. WAIT_READY_NETWORKIDLE_MS still caps this
        particular wait, and 0 still means "skip straight to domcontentloaded"."""
        _ni_ms = max(0, int(os.environ.get("WAIT_READY_NETWORKIDLE_MS", "5000") or 0))
        try:
            if _ni_ms > 0:
                _settle_page(page, _ni_ms)
            else:
                page.wait_for_load_state("domcontentloaded", timeout=3000)
        except Exception:
            try:
                page.wait_for_load_state("domcontentloaded", timeout=3000)
            except Exception:
                pass

    def _settle(self, page: Any) -> None:
        """Short delay after an action to let JS re-render / validation fire."""
        if self._settle_delay_ms > 0:
            try:
                page.wait_for_timeout(self._settle_delay_ms)
            except Exception:
                pass

    def _settle_input(self, page: Any) -> None:
        """Shorter settle for input actions — just enough for live-validation."""
        try:
            page.wait_for_timeout(_INPUT_SETTLE_DELAY_MS)
        except Exception:
            pass

    # -- P-Diag: Visible text node counting ---------------------------------

    _COUNT_TEXT_NODES_JS = """() => {
        const walker = document.createTreeWalker(
            document.body || document, NodeFilter.SHOW_TEXT, null
        );
        let count = 0;
        while (walker.nextNode()) {
            const node = walker.currentNode;
            if (!node.textContent || !node.textContent.trim()) continue;
            const el = node.parentElement;
            if (!el) continue;
            const style = window.getComputedStyle(el);
            if (style.display === 'none' || style.visibility === 'hidden' ||
                style.opacity === '0' || el.offsetHeight === 0) continue;
            count++;
        }
        return count;
    }"""

    def _count_visible_text_nodes(self, page: Any) -> int:
        """Count visible text nodes in the DOM."""
        try:
            return int(page.evaluate(self._COUNT_TEXT_NODES_JS))
        except Exception:
            return 0

    # -- P-Diag: Scoped diff around a specific selector ----------------------

    _SCOPED_TEXT_JS = """(selector) => {
        const el = document.querySelector(selector);
        if (!el) return '';
        const parent = el.closest('form') || el.parentElement?.parentElement || el.parentElement || el;
        return parent.innerText || '';
    }"""

    def scoped_text_near(self, selector: str) -> str:
        """Extract visible text from the DOM subtree around *selector*."""
        try:
            page = self._get_page()
            return str(page.evaluate(self._SCOPED_TEXT_JS, selector) or "")
        except Exception:
            return ""

    def scoped_diff_after_fill(
        self, selector: str, before_scoped: str
    ) -> Optional[str]:
        """Compare scoped text near *selector* before and after a fill.

        Returns newly-added text that matches validation-error patterns,
        or ``None`` if nothing alarming appeared.
        """
        after_scoped = self.scoped_text_near(selector)
        added = self._extract_added_text(before_scoped, after_scoped)
        if added and _VALIDATION_ERROR_PATTERNS.search(added):
            return added.strip()
        return None

    # -- P-Diag: Post-submit error container scanning -----------------------

    _ERROR_CONTAINER_JS = """() => {
        const selectors = [
            '.alert-danger', '.alert-warning', '.error-message',
            '.toast-error', '.toast.error', '.notification-error',
            '[role="alert"]', '.is-invalid', '.invalid-feedback',
            '.help-block.error', '.form-error', '.field-error',
            '.alert:not(.alert-success):not(.alert-info)',
            '.text-danger', '.text-error', '.validation-error',
            '.has-error', '.error', '.errors',
            '.validation-summary-errors',
            '.notice.error', '.notice-error', '.message-error',
            '[aria-invalid="true"]',
            '.flash-error', '.flash-danger', '.flash.error',
            '.Toastify__toast--error',
            '.noty_type__error', '.noty_type__warning',
            '.swal2-error', '.swal2-warning',
            '.uk-alert-danger', '.uk-alert-warning',
            '.ant-message-error', '.ant-alert-error',
            '.el-message--error', '.el-alert--error',
            '.MuiAlert-standardError'
        ];
        const results = [];
        const seen = new Set();
        for (const sel of selectors) {
            for (const el of document.querySelectorAll(sel)) {
                const style = window.getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden'
                    || el.offsetHeight === 0) continue;
                const text = (el.innerText || el.textContent || '').trim();
                if (text && text.length < 500 && !seen.has(text)) {
                    seen.add(text);
                    results.push({selector: sel, text: text});
                }
            }
        }
        return results;
    }"""

    def scan_error_containers(self) -> List[Dict[str, str]]:
        """Actively scan the page for visible error containers (toast, alert, etc.)."""
        try:
            page = self._get_page()
            return page.evaluate(self._ERROR_CONTAINER_JS) or []
        except Exception:
            return []

    def post_submit_error_scan(
        self, before_errors: List[Dict[str, str]]
    ) -> Optional[str]:
        """After submit, compare error containers. Returns new error text or None."""
        after_errors = self.scan_error_containers()
        before_texts = {e["text"] for e in before_errors}
        new_errors = [e for e in after_errors if e["text"] not in before_texts]
        if new_errors:
            combined = "; ".join(e["text"][:200] for e in new_errors[:5])
            return combined
        return None

    # -- Generic dynamic-message scanner (all types: error/success/warning/info) --

    _ALL_MESSAGES_JS = """() => {
        const selectors = {
            error: [
                '.alert-danger', '.error-message', '.toast-error',
                '.toast.error', '.notification-error', '.is-invalid',
                '.invalid-feedback', '.help-block.error', '.form-error',
                '.field-error', '.text-danger', '.text-error',
                '.validation-error', '.has-error', '.errors',
                '.validation-summary-errors', '.notice.error',
                '.flash-error', '.flash-danger',
                '.Toastify__toast--error', '.noty_type__error',
                '.swal2-error', '.ant-message-error', '.ant-alert-error',
                '.el-message--error', '.MuiAlert-standardError',
                '[role="alert"]', '[aria-invalid="true"]'
            ],
            warning: [
                '.alert-warning', '.toast-warning', '.notification-warning',
                '.flash-warning', '.noty_type__warning', '.swal2-warning',
                '.uk-alert-warning', '.ant-message-warning',
                '.el-message--warning', '.MuiAlert-standardWarning'
            ],
            success: [
                '.alert-success', '.toast-success', '.notification-success',
                '.flash-success', '.flash-notice', '.flash-info',
                '.Toastify__toast--success', '.noty_type__success',
                '.swal2-success', '.ant-message-success',
                '.el-message--success', '.MuiAlert-standardSuccess',
                '.uk-alert-success', '.text-success'
            ],
            info: [
                '.alert-info', '.alert-primary', '.toast-info',
                '.notification-info',
                '.Toastify__toast--info', '.noty_type__info',
                '.ant-message-info', '.el-message--info',
                '.MuiAlert-standardInfo', '.uk-alert-primary'
            ]
        };
        /* Refine category for elements matched by broad selectors like [role="alert"] */
        function refineCategory(el, cat) {
            const cls = (el.className || '').toString();
            if (cat === 'error') {
                if (cls.match(/\\balert-info\\b/) || cls.match(/\\balert-primary\\b/))
                    return 'info';
                if (cls.match(/\\balert-success\\b/)) return 'success';
                if (cls.match(/\\balert-warning\\b/)) return 'warning';
            }
            return cat;
        }
        const results = [];
        const seen = new Set();
        for (const [category, sels] of Object.entries(selectors)) {
            for (const sel of sels) {
                for (const el of document.querySelectorAll(sel)) {
                    const style = window.getComputedStyle(el);
                    if (style.display === 'none' || style.visibility === 'hidden'
                        || el.offsetHeight === 0) continue;
                    const text = (el.innerText || el.textContent || '').trim();
                    if (!text || text.length > 500 || seen.has(text)) continue;
                    seen.add(text);
                    const rect = el.getBoundingClientRect();
                    const refinedCat = refineCategory(el, category);
                    results.push({
                        category: refinedCat,
                        selector: sel,
                        text: text,
                        position: {
                            top: Math.round(rect.top),
                            left: Math.round(rect.left),
                            tag: el.tagName.toLowerCase(),
                            id: el.id || '',
                            className: (el.className || '').toString().substring(0, 100)
                        }
                    });
                }
            }
        }
        return results;
    }"""

    def scan_all_dynamic_messages(self) -> List[Dict[str, Any]]:
        """Scan all visible dynamic messages on the page — errors, warnings, success, info.

        Returns list of dicts with keys: category, selector, text, position.
        Position includes: top, left, tag, id, className.
        """
        try:
            page = self._get_page()
            return page.evaluate(self._ALL_MESSAGES_JS) or []
        except Exception:
            return []
