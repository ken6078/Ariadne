from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent_framework import ActionCommand, ActionResult, BrowserPort
from core.logging import _log
from core.page_settle import settle as _settle


@dataclass
class CapturedRequest:
    """A network request captured during an action."""
    url: str
    method: str
    resource_type: str  # "xhr", "fetch", "document", …
    status: int = 0
    failed: bool = False


@dataclass
class _PlaywrightHandles:
    playwright: Any
    browser: Any
    context: Any
    page: Any


@dataclass
class BrowserRuntimeIssue:
    kind: str
    text: str
    url: str = ""
    level: str = ""


def _safe_close_popup(popup: Any) -> None:
    """Close a popup page silently — used as event handler."""
    try:
        popup.close()
    except Exception:
        pass


class PlaywrightDriver(BrowserPort):
    """Playwright browser driver with network interception and networkidle waits."""

    def __init__(self, headless: bool = True, timeout_ms: int = 8000, base_url: str = "", slow_mo: int = 0) -> None:
        aut_name = str(os.environ.get("AUT_NAME", "") or "").strip().lower()
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.base_url = base_url
        self.slow_mo = slow_mo
        self._handles: _PlaywrightHandles | None = None
        self._step_count: int = 0
        self._screenshot_dir: str = os.environ.get("SCREENSHOT_DIR", "output/screenshots")
        self._capture_step_screenshots: bool = str(
            os.environ.get("CAPTURE_STEP_SCREENSHOTS", "1")
        ).strip().lower() in {"1", "true", "yes", "on"}
        self._step_screenshot_every_n: int = max(
            1,
            int(os.environ.get("STEP_SCREENSHOT_EVERY_N", "1") or 1),
        )
        self._step_screenshot_only_on_url_change: bool = str(
            os.environ.get("STEP_SCREENSHOT_ONLY_ON_URL_CHANGE", "0")
        ).strip().lower() in {"1", "true", "yes", "on"}
        self._observe_networkidle_timeout_ms: int = max(
            0,
            int(os.environ.get("OBSERVE_NETWORKIDLE_TIMEOUT_MS", "5000") or 0),
        )
        self._observe_domcontentloaded_timeout_ms: int = max(
            0,
            int(os.environ.get("OBSERVE_DOMCONTENTLOADED_TIMEOUT_MS", "3000") or 0),
        )
        # HTML capture budget. These used to default off "is this gadael?", which
        # tied a resource limit to an application name. The property that actually
        # matters is how big the captured document is, so it is measured instead:
        # _adapt_html_budget() trips the compaction the first time a page exceeds
        # the threshold, for whatever AUT that happens to be. Explicit env values
        # still win and freeze the setting.
        self._browser_html_scope: str = (
            os.environ.get("BROWSER_HTML_SCOPE", "document").strip().lower() or "document"
        )
        self._browser_html_compact: bool = str(
            os.environ.get("BROWSER_HTML_COMPACT", "0")
        ).strip().lower() in {"1", "true", "yes", "on"}
        self._browser_html_max_chars: int = max(
            0,
            int(os.environ.get("BROWSER_HTML_MAX_CHARS", "0") or 0),
        )
        self._browser_html_budget_locked: bool = any(
            os.environ.get(name, "").strip()
            for name in ("BROWSER_HTML_SCOPE", "BROWSER_HTML_COMPACT", "BROWSER_HTML_MAX_CHARS")
        )
        # Documents above this size cost more in tokens and latency than they add
        # in signal, so capture switches to a compacted <body> for the rest of run.
        # 200k matches the cap that was previously hard-coded for the one AUT known
        # to need it; measured against document size, it now applies to whichever
        # AUT actually renders that much.
        self._browser_html_adapt_threshold: int = max(
            0, int(os.environ.get("BROWSER_HTML_ADAPT_THRESHOLD", "200000") or 0)
        )
        self._last_screenshot_url: str = ""
        # Network interception state
        self._captured_requests: List[CapturedRequest] = []
        # Filenames/URLs of downloads triggered since the last drain. An export
        # button is a real outcome that leaves no trace in the DOM and writes
        # nothing back to the server, so neither the effect gate nor the coverage
        # delta can see it — without this the agent reads its own successful
        # export as "clicked, nothing happened".
        self._downloads: List[str] = []
        self._is_intercepting: bool = False
        self._runtime_issues: List[BrowserRuntimeIssue] = []
        self._lock = threading.RLock()
        # Captured just before a recovery-driven close(), so the next start()
        # can restore cookies/localStorage instead of logging the AUT out.
        self._pending_storage_state: Optional[Dict[str, Any]] = None
        # Fully opt-in: baseline performs no PO observation or persistence.
        from core.po_runtime import create_runtime
        self.page_objects = create_runtime(self)

    # -- Network interception helpers --

    def _on_request(self, request: Any) -> None:
        rtype = getattr(request, "resource_type", "")
        method = str(getattr(request, "method", "") or "").upper()
        # xhr/fetch: capture everything (reads are filtered later by _is_save_request).
        # document: capture MUTATING navigations only — a classic full-page form POST
        # (parabank admin.htm, any legacy JSP app) is a write the effect-gate must see;
        # without this every such submit was judged a silent no-op. Document GETs are
        # ordinary navigation noise and stay out.
        if rtype in ("xhr", "fetch") or (
            rtype == "document" and method in ("POST", "PUT", "PATCH", "DELETE")
        ):
            with self._lock:
                self._captured_requests.append(CapturedRequest(
                    url=request.url,
                    method=method or request.method,
                    resource_type=rtype,
                ))

    def _on_response(self, response: Any) -> None:
        request = getattr(response, "request", None)
        resource_type_attr = getattr(request, "resource_type", "") if request is not None else ""
        resource_type = str(resource_type_attr() if callable(resource_type_attr) else resource_type_attr or "")
        status = int(getattr(response, "status", 0) or 0)
        with self._lock:
            for cr in reversed(self._captured_requests):
                if cr.url == response.url and cr.status == 0:
                    cr.status = status
                    break
        # A response the browser will hand to the user as a file. Sniffed here as
        # well as via page.on("download") because the two miss different cases:
        # the event does not fire when the response opens in a viewer or a new
        # tab, and the header is absent when a blob is built client-side.
        if status and status < 400:
            try:
                headers = getattr(response, "headers", {}) or {}
                if callable(headers):
                    headers = headers() or {}
                disposition = str(headers.get("content-disposition", "") or "").lower()
            except Exception:
                disposition = ""
            if "attachment" in disposition:
                self._remember_download(str(getattr(response, "url", "") or ""))

        if status >= 400 and resource_type in {"document", "script", "stylesheet", "xhr", "fetch"}:
            self._remember_runtime_issue(
                BrowserRuntimeIssue(
                    kind="http",
                    text=f"HTTP {status} for {resource_type}",
                    url=str(getattr(response, "url", "") or ""),
                    level=resource_type,
                )
            )

    def _on_request_failed(self, request: Any) -> None:
        failure_attr = getattr(request, "failure", None)
        if callable(failure_attr):
            try:
                failure_text = str(failure_attr() or "request failed")
            except Exception:
                failure_text = "request failed"
        else:
            failure_text = str(failure_attr or "request failed")
        with self._lock:
            for cr in reversed(self._captured_requests):
                if cr.url == request.url:
                    cr.failed = True
                    break
        self._remember_runtime_issue(
            BrowserRuntimeIssue(
                kind="requestfailed",
                text=failure_text,
                url=str(getattr(request, "url", "") or ""),
                level=str(getattr(request, "resource_type", "") or ""),
            )
        )

    def _on_console(self, message: Any) -> None:
        try:
            msg_type_attr = getattr(message, "type", "")
            msg_type = str(msg_type_attr() if callable(msg_type_attr) else msg_type_attr or "")
        except Exception:
            msg_type = ""
        try:
            msg_text_attr = getattr(message, "text", "")
            text = str(msg_text_attr() if callable(msg_text_attr) else msg_text_attr or "")
        except Exception:
            text = ""
        if not text:
            return
        if msg_type not in {"error", "warning", "assert"}:
            return
        self._remember_runtime_issue(
            BrowserRuntimeIssue(
                kind="console",
                text=text[:500],
                level=msg_type,
            )
        )

    def _on_page_error(self, error: Any) -> None:
        self._remember_runtime_issue(
            BrowserRuntimeIssue(
                kind="pageerror",
                text=str(error or "")[:500],
                level="error",
            )
        )

    def _remember_runtime_issue(self, issue: BrowserRuntimeIssue) -> None:
        if not issue.text and not issue.url:
            return
        with self._lock:
            signature = (issue.kind, issue.level, issue.url, issue.text)
            for existing in self._runtime_issues[-20:]:
                if (existing.kind, existing.level, existing.url, existing.text) == signature:
                    return
            self._runtime_issues.append(issue)
            if len(self._runtime_issues) > 50:
                self._runtime_issues = self._runtime_issues[-50:]

    def _remember_download(self, name: str) -> None:
        if not name:
            return
        with self._lock:
            if name in self._downloads:
                return                      # the event and the header both fired
            self._downloads.append(name)
            if len(self._downloads) > 40:
                self._downloads = self._downloads[-40:]

    def _on_download(self, download: Any) -> None:
        try:
            name = str(getattr(download, "suggested_filename", "") or "")
            if callable(getattr(download, "suggested_filename", None)):
                name = str(download.suggested_filename() or "")
        except Exception:
            name = ""
        self._remember_download(name or str(getattr(download, "url", "") or ""))

    def _start_intercept(self) -> None:
        """Start capturing XHR/Fetch requests. Clears previous captures."""
        with self._lock:
            self._captured_requests.clear()
            self._runtime_issues.clear()
            self._downloads.clear()
        if not self._is_intercepting and self._handles:
            page = self._handles.page
            page.on("request", self._on_request)
            page.on("response", self._on_response)
            page.on("requestfailed", self._on_request_failed)
            page.on("console", self._on_console)
            page.on("pageerror", self._on_page_error)
            page.on("download", self._on_download)
            self._is_intercepting = True

    def drain_captured_requests(self) -> List[CapturedRequest]:
        """Return and clear all captured network requests since last drain."""
        with self._lock:
            result = list(self._captured_requests)
            self._captured_requests.clear()
        return result

    def drain_downloads(self) -> List[str]:
        """Return and clear the downloads triggered since the last drain."""
        with self._lock:
            result = list(self._downloads)
            self._downloads.clear()
        return result

    def get_runtime_issue_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            issues = list(self._runtime_issues)
        return {
            "count": len(issues),
            "console_errors": [
                {
                    "kind": issue.kind,
                    "level": issue.level,
                    "text": issue.text,
                    "url": issue.url,
                }
                for issue in issues[-10:]
            ],
        }

    def _wait_networkidle(self, timeout_ms: int = 5000) -> None:
        """Wait for networkidle state (best-effort)."""
        if not self._handles:
            return
        try:
            _settle(self._handles.page, timeout_ms)
        except Exception:
            pass

    def _should_capture_step_screenshot(self, current_url: str) -> bool:
        if not self._capture_step_screenshots:
            return False
        if self._step_count <= 1:
            return True
        if self._step_screenshot_only_on_url_change and current_url == self._last_screenshot_url:
            return False
        if self._step_screenshot_every_n > 1 and (self._step_count % self._step_screenshot_every_n) != 0:
            return False
        return True

    @staticmethod
    def _compact_runtime_html(raw_html: str, *, max_chars: int = 0) -> str:
        html = str(raw_html or "")
        if not html:
            return ""
        html = re.sub(r"<script\b.*?>.*?</script>", "", html, flags=re.IGNORECASE | re.DOTALL)
        html = re.sub(r"<style\b.*?>.*?</style>", "", html, flags=re.IGNORECASE | re.DOTALL)
        html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
        html = re.sub(r">\s+<", "><", html)
        html = re.sub(r"\s+", " ", html).strip()
        if max_chars > 0 and len(html) > max_chars:
            html = html[:max_chars]
        return html

    def _adapt_html_budget(self, size: int) -> None:
        """Switch to compacted <body> capture once a document proves oversized."""
        if self._browser_html_budget_locked or self._browser_html_scope == "body":
            return
        if self._browser_html_adapt_threshold <= 0 or size <= self._browser_html_adapt_threshold:
            return
        self._browser_html_scope = "body"
        self._browser_html_compact = True
        self._browser_html_max_chars = self._browser_html_max_chars or 200000
        _log(
            "BrowserDriver",
            f"HTML capture exceeded {self._browser_html_adapt_threshold} chars ({size}); "
            f"compacting to <body> with a {self._browser_html_max_chars}-char cap for the rest of the run",
        )

    def _capture_runtime_html_from_page(self, page: Any) -> str:
        raw_html = ""
        if self._browser_html_scope == "body":
            try:
                raw_html = str(
                    page.evaluate(
                        "() => { const body = document.body; return body ? body.outerHTML : "
                        "(document.documentElement ? document.documentElement.outerHTML : ''); }"
                    )
                    or ""
                )
            except Exception:
                raw_html = ""
        if not raw_html:
            try:
                raw_html = str(page.content() or "")
            except Exception:
                raw_html = ""
        self._adapt_html_budget(len(raw_html))
        if self._browser_html_compact or self._browser_html_max_chars > 0 or self._browser_html_scope == "body":
            return self._compact_runtime_html(raw_html, max_chars=self._browser_html_max_chars)
        return raw_html

    def capture_runtime_html(self) -> str:
        self.start()
        assert self._handles is not None
        return self._capture_runtime_html_from_page(self._handles.page)

    def _low_memory_chromium_args(self) -> List[str]:
        """Conservative Chromium flags that curb per-navigation memory growth.

        The memory guard sums the RSS of the whole browser process tree (browser +
        renderer/GPU/utility subprocesses). SPAs like Gadael grow the renderer heap
        on every hash-route navigation without a full reload, so we cap the V8 heap,
        drop the on-disk/GPU caches, and shed the separate GPU process. These are
        behaviour-neutral for headless DOM crawling (no visible rendering needed).
        Controlled by BROWSER_LOW_MEMORY (default on); disable with "0".
        """
        enabled = str(os.environ.get("BROWSER_LOW_MEMORY", "1")).strip().lower() in {"1", "true", "yes", "on"}
        if not enabled:
            return []
        max_old_space_mb = max(0, int(os.environ.get("BROWSER_V8_MAX_OLD_SPACE_MB", "512") or 0))
        args = [
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-software-rasterizer",
            "--disk-cache-size=0",
            "--media-cache-size=0",
            "--disable-background-networking",
            "--disable-extensions",
            "--disable-back-forward-cache",
        ]
        if max_old_space_mb > 0:
            args.append(f"--js-flags=--max-old-space-size={max_old_space_mb}")
        return args

    def start(self) -> None:
        if self._handles is not None:
            return
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover
            raise RuntimeError(
                "Playwright is not installed. Install it with `pip install playwright` and run `playwright install`."
            ) from exc

        playwright = sync_playwright().start()
        launch_args: dict = {"headless": self.headless}
        if self.slow_mo > 0:
            launch_args["slow_mo"] = self.slow_mo
        chromium_args = self._low_memory_chromium_args()
        if chromium_args:
            launch_args["args"] = chromium_args
        browser = playwright.chromium.launch(**launch_args)
        storage_state = self._pending_storage_state
        self._pending_storage_state = None
        # accept_downloads is the default in this Playwright, but stated here
        # because the download event is now load-bearing: if a future default
        # flips it off, downloads are cancelled and export actions silently stop
        # registering as outcomes again.
        context = (browser.new_context(storage_state=storage_state, accept_downloads=True)
                   if storage_state else browser.new_context(accept_downloads=True))
        page = context.new_page()
        page.set_default_timeout(self.timeout_ms)
        try:
            page.set_default_navigation_timeout(self.timeout_ms)
        except Exception:
            pass
        self._handles = _PlaywrightHandles(
            playwright=playwright,
            browser=browser,
            context=context,
            page=page,
        )

        # ── Popup / new-tab isolation ──────────────────────────────
        # Some AUTs open popups or target="_blank" links that steal focus.
        # We close every new page immediately so the agent always stays on
        # its single main page.
        def _on_new_page(new_page: Any) -> None:
            try:
                new_page.close()
            except Exception:
                pass

        context.on("page", _on_new_page)

        # Also block window.open at the JS level — route all navigations
        # into the current tab instead of opening a new one.
        page.on("popup", lambda popup: _safe_close_popup(popup))

        # Start network interception from the beginning
        self._start_intercept()
        automatic = getattr(self.page_objects, "automatic", None)
        if automatic is not None:
            automatic.attach(page)

    def snapshot_storage_state(self) -> None:
        """Best-effort capture of cookies/localStorage before a recovery-driven close().

        Consumed once by the next start(), so a memory-guard rebuild (or other
        error recovery) can relaunch the browser without logging the AUT out.
        """
        if self._handles is None:
            return
        try:
            self._pending_storage_state = self._handles.context.storage_state()
        except Exception:
            pass

    def close(self) -> None:
        if self._handles is None:
            return
        handles = self._handles
        self._handles = None
        self._is_intercepting = False
        for closer in (
            getattr(handles.context, "close", None),
            getattr(handles.browser, "close", None),
            getattr(handles.playwright, "stop", None),
        ):
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass

    def hard_reset_context(self) -> None:
        """Close and reopen a FRESH browser context (no storage/cookie restore).

        Some server-validated apps reject a re-login attempted on a context that has
        already held a (now-dead) session — parabank returns 'ParaBank | Error' and the
        agent falls into a re-auth loop (130 failed re-logins in one run). A fresh
        context always logs in cleanly. Discards `_pending_storage_state` so the new
        context starts session-free."""
        self._pending_storage_state = None
        self.close()
        self.start()

    def soft_reset_context(self) -> None:
        """Close and reopen a fresh browser context but RESTORE the session cookie.

        Same cold-cache / fresh-DOM benefit as hard_reset_context (the server re-renders
        every revisited page against evolved state), WITHOUT logging the AUT out. For apps
        whose re-login is not a plain form (gadael authenticates via a REST bootstrap the
        generic auth guard can't reproduce), dropping the session leaves the whole run on a
        login wall. Snapshotting storage_state before close means start() re-injects it."""
        self.snapshot_storage_state()
        self.close()
        self.start()

    def execute_interaction_steps(self, anchor_selector: str, value: str,
                                  steps: list) -> "ActionResult":
        """Run a learned step-plan against a widget the native fill can't handle
        (e.g. agilefant dynamictable: click cell -> await spawned editor -> type ->
        blur). `{anchor}`/`{value}` in a step's sel/val are substituted. Returns an
        ActionResult with any captured POST/PUT requests so the caller can effect-gate
        (did it actually commit?)."""
        page = self._handles.page
        active = anchor_selector
        active_handle = None  # element found by await_new_input (framework-agnostic)
        step_errors: List[str] = []
        _EDITABLE = "input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, [contenteditable='true']"

        def _editable_keys():
            try:
                return set(page.evaluate(
                    "(sel) => Array.from(document.querySelectorAll(sel)).map((e,i) =>"
                    " (e.id||'')+'|'+(e.name||'')+'|'+(e.className||'')+'|'+i)", _EDITABLE))
            except Exception:
                return set()

        # Snapshot editable elements up-front so await_new_input can diff for a newly
        # spawned inline editor without knowing any framework-specific selector.
        pre_editables = _editable_keys()

        for st in steps or []:
            op = str(st.get("op") or "")
            sel = str(st.get("sel") or "").replace("{anchor}", anchor_selector).replace("{value}", value) or active
            val = str(st.get("val") or "").replace("{value}", value)
            ms = int(st.get("ms") or 0)
            # Each step is best-effort: a later step failing because the inline editor
            # already committed & detached (blur on a removed node) must NOT abort the
            # plan or discard the captured POST — success is decided by effect (POSTs),
            # not by every step being exception-free.
            try:
                if op == "click_anchor":
                    # Real click first: ExtJS caption-actions ("Create story") bind
                    # trusted-event handlers that a JS .click() does NOT fire. Fall back
                    # to JS click when a real click is intercepted (overlapping grid
                    # cells) — that path is what inline-edit cells need. Covers both.
                    try:
                        page.click(anchor_selector, timeout=1500)
                    except Exception:
                        page.eval_on_selector(anchor_selector, "e => e.click()")
                elif op == "click":
                    try:
                        page.click(sel, timeout=1500)
                    except Exception:
                        page.eval_on_selector(sel, "e => e.click()")
                elif op == "await":
                    page.wait_for_selector(sel, state="visible", timeout=ms or 1500)
                    active = sel
                elif op == "await_new_input":
                    deadline = ms or 1500
                    waited = 0
                    while waited <= deadline:
                        cand = None
                        for h in page.query_selector_all(_EDITABLE):
                            try:
                                if not h.is_visible():
                                    continue
                                key = h.evaluate(
                                    "(e) => (e.id||'')+'|'+(e.name||'')+'|'+(e.className||'')")
                            except Exception:
                                continue
                            # any editable whose identity wasn't present pre-click
                            if not any(k.startswith(key + "|") for k in pre_editables):
                                cand = h
                                break
                        if cand is not None:
                            active_handle = cand
                            break
                        page.wait_for_timeout(150)
                        waited += 150
                    if active_handle is None:
                        step_errors.append("await_new_input:no new editable appeared")
                elif op == "type":
                    page.fill(sel, val)
                    self._commit_field_events(page, sel)
                    active = sel
                elif op == "type_spawned":
                    if active_handle is not None:
                        active_handle.fill(val)
                        try:
                            active_handle.dispatch_event("input")
                            active_handle.dispatch_event("change")
                        except Exception:
                            pass
                    else:
                        step_errors.append("type_spawned:no spawned editor")
                elif op == "press":
                    if active_handle is not None and not st.get("sel"):
                        active_handle.press(val or "Enter")
                    else:
                        page.press(sel or active, val or "Enter")
                elif op == "blur":
                    if active_handle is not None and not st.get("sel"):
                        active_handle.evaluate(
                            "e => { e.dispatchEvent(new Event('change',{bubbles:true}));"
                            " if (e.blur) e.blur(); }")
                    else:
                        page.eval_on_selector(
                            sel or active,
                            "e => { e.dispatchEvent(new Event('change',{bubbles:true}));"
                            " if (e.blur) e.blur(); }",
                        )
                elif op == "wait":
                    page.wait_for_timeout(ms or 400)
            except Exception as exc:
                step_errors.append(f"{op}:{str(exc)[:60]}")
        try:
            self._wait_networkidle(timeout_ms=3000)
        except Exception:
            pass
        captured = self.drain_captured_requests()
        has_failure = any(cr.failed or (cr.status >= 400) for cr in captured)
        result = ActionResult(
            success=True, observation=f"step_plan:{anchor_selector}",
            produced_resources=[{"type": "STEP_PLAN_RUN", "value": {"anchor": anchor_selector}}],
        )
        result.extra = {"api_requests": captured, "has_api_failure": has_failure,
                        "step_errors": step_errors}
        return result

    @staticmethod
    def _commit_field_events(page: Any, selector: str) -> None:
        """Dispatch change/blur after a fill. Playwright's fill() fires only `input`,
        but framework-managed inputs (ExtJS/React/Vue/Angular) update their model on
        `change`/`blur`. Without these, a subsequent Save reads an unchanged model and
        no-ops — agilefant's dynamics-button Save fired zero POST because the ExtJS
        model never saw our filled value."""
        for ev in ("input", "change", "blur"):
            try:
                page.dispatch_event(selector, ev)
            except Exception:
                pass

    @property
    def page(self) -> Any:
        """Expose the Playwright page for advanced operations (hover probing, etc.)."""
        self.start()
        assert self._handles is not None
        return self._handles.page

    def execute(self, action: ActionCommand) -> ActionResult:
        workflow = getattr(self.page_objects, "workflow", None)
        automatic = getattr(self.page_objects, "automatic", None)
        if workflow is not None and workflow.scope is not None:
            if automatic is not None and automatic.pending is not None:
                automatic.abandon("explicit-workflow-boundary")
            return workflow.execute(action)
        components = [getattr(self.page_objects, name, None) for name in ("form", "dropdown", "date_picker")]
        if automatic is not None and not getattr(self.page_objects, "_replaying", False) and not any(getattr(component, "context", None) is not None for component in components):
            return automatic.execute(action, self._execute)
        if automatic is not None and automatic.pending is not None:
            automatic.abandon("component-replay-boundary")
        if self.page_objects is not None:
            return self.page_objects.execute(action, self._execute)
        return self._execute(action)

    def _execute(self, action: ActionCommand) -> ActionResult:
        self.start()
        assert self._handles is not None
        page = self._handles.page

        action_name = action.action_name.lower()
        params = action.params

        # Clear captured requests before each action
        with self._lock:
            self._captured_requests.clear()

        try:
            if action_name in {"navigate", "open", "goto"}:
                url = str(params.get("url") or params.get("target") or self.base_url)
                if not url:
                    return ActionResult(success=False, observation="missing url", error="missing url")
                page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
                self._wait_networkidle(timeout_ms=min(5000, self.timeout_ms))
                return ActionResult(success=True, observation=f"navigated:{url}")

            if action_name in {"click", "tap"}:
                selector = str(params.get("selector") or params.get("target") or "")
                if not selector:
                    return ActionResult(success=False, observation="missing selector", error="missing selector")
                url_before = page.url
                page.click(selector)
                self._wait_networkidle()
                captured = self.drain_captured_requests()
                obs = f"clicked:{selector}"
                if captured:
                    obs += f"|api_calls:{len(captured)}"
                result = ActionResult(success=True, observation=obs)
                result.extra = {
                    "url_changed": page.url != url_before,
                    "api_requests": captured,
                }
                return result

            if action_name == "interaction_steps":
                return self.execute_interaction_steps(
                    str(params.get("selector") or ""),
                    str(params.get("value") or ""), params.get("steps") or [])

            if action_name == "hover":
                selector = str(params.get("selector") or params.get("target") or "")
                if not selector:
                    return ActionResult(success=False, observation="missing selector", error="missing selector")
                page.hover(selector)
                # Brief wait for dynamic content
                try:
                    page.wait_for_timeout(500)
                except Exception:
                    pass
                return ActionResult(success=True, observation=f"hovered:{selector}")

            if action_name == "press":
                selector = str(params.get("selector") or "")
                key = str(params.get("key") or "")
                if not selector or not key:
                    return ActionResult(success=False, observation="missing selector or key", error="missing selector or key")
                page.press(selector, key)
                self._wait_networkidle(timeout_ms=3000)
                captured = self.drain_captured_requests()
                return ActionResult(success=True, observation=f"pressed:{selector}", extra={"api_requests": captured})

            if action_name in {"fill", "type", "input"}:
                selector = str(params.get("selector") or params.get("target") or "")
                value = str(params.get("value") or params.get("text") or "")
                if not selector:
                    return ActionResult(success=False, observation="missing selector", error="missing selector")
                page.fill(selector, value)
                if params.get("commit_events", True):
                    self._commit_field_events(page, selector)
                self._wait_networkidle(timeout_ms=3000)
                captured = self.drain_captured_requests()
                result = ActionResult(
                    success=True,
                    observation=f"filled:{selector}",
                    produced_resources=[{"type": "INPUT_FILLED", "value": {"selector": selector}}],
                )
                result.extra = {"api_requests": captured}
                return result

            if action_name == "fill_many":
                pairs = list(params.get("pairs") or [])
                if not pairs:
                    return ActionResult(success=False, observation="missing fill pairs", error="missing fill pairs")
                filled_selectors: List[str] = []
                for pair in pairs:
                    selector = str(pair.get("selector") or "")
                    value = str(pair.get("value") or "")
                    fill_type = str(pair.get("type") or "fill")
                    if not selector:
                        return ActionResult(success=False, observation="missing selector in pair", error="missing selector in pair")
                    def perform_pair():
                        if fill_type == "select":
                            page.select_option(selector, value)
                        else:
                            page.fill(selector, value)
                        self._commit_field_events(page, selector)
                    automatic = getattr(self.page_objects, "automatic", None)
                    if automatic is not None and automatic.batch_active:
                        automatic.execute_inner(ActionCommand(action.goal_id,
                            "select_option" if fill_type == "select" else "fill",
                            {"selector": selector, "value": value}), perform_pair)
                    else:
                        perform_pair()
                    filled_selectors.append(selector)
                # Post-fill silence: wait for networkidle after all fills
                self._wait_networkidle(timeout_ms=3000)
                captured = self.drain_captured_requests()
                has_failure = any(cr.failed or (cr.status >= 400) for cr in captured)
                result = ActionResult(
                    success=True,
                    observation=f"filled_many:{','.join(filled_selectors)}",
                    produced_resources=[{"type": "INPUT_FILLED", "value": {"selectors": filled_selectors}}],
                )
                result.extra = {
                    "api_requests": captured,
                    "has_api_failure": has_failure,
                }
                return result

            if action_name == "set_input_files":
                selector = str(params.get("selector") or "")
                files = params.get("files") or []
                if not selector:
                    return ActionResult(success=False, observation="missing selector", error="missing selector")
                page.set_input_files(selector, files)
                self._wait_networkidle(timeout_ms=3000)
                captured = self.drain_captured_requests()
                result = ActionResult(success=True, observation=f"set_input_files:{selector}")
                result.extra = {"api_requests": captured}
                return result

            if action_name == "select_option":
                selector = str(params.get("selector") or "")
                value = str(params.get("value") or "")
                if not selector:
                    return ActionResult(success=False, observation="missing selector", error="missing selector")
                page.select_option(selector, value)
                self._wait_networkidle(timeout_ms=3000)
                captured = self.drain_captured_requests()
                return ActionResult(success=True, observation=f"selected:{selector}={value}",
                                    extra={"api_requests": captured})

            if action_name in {"screenshot", "snap"}:
                path = str(params.get("path") or "playwright-shot.png")
                output_path = Path(path)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output_path), full_page=bool(params.get("full_page", False)))
                return ActionResult(success=True, observation=f"screenshot:{output_path}")

            return ActionResult(success=True, observation=f"noop:{action.action_name}")
        except Exception as exc:  # pragma: no cover
            return ActionResult(success=False, observation=f"error:{exc}", error=str(exc))

    def observe_state(self) -> Dict[str, Any]:
        self.start()
        assert self._handles is not None
        page = self._handles.page

        # ── Tab isolation: close stray pages & stay on main page ──
        if self._handles.context:
            all_pages = self._handles.context.pages
            if len(all_pages) > 1:
                for extra in all_pages:
                    if extra is not page:
                        try:
                            extra.close()
                        except Exception:
                            pass
            # Bring focus back to the main page
            try:
                page.bring_to_front()
            except Exception:
                pass

        # Rewrite target="_blank" / target="_new" on links so clicks stay
        # in the current tab. This runs once per observe cycle.
        try:
            page.evaluate("""() => {
                document.querySelectorAll('a[target="_blank"], a[target="_new"]')
                    .forEach(a => a.removeAttribute('target'));
                document.querySelectorAll('form[target="_blank"], form[target="_new"]')
                    .forEach(f => f.removeAttribute('target'));
            }""")
        except Exception:
            pass

        # Wait for page settle — configurable so high-churn AUTs can avoid
        # spending every observe cycle on expensive idle waits.
        if self._observe_networkidle_timeout_ms > 0:
            try:
                _settle(page, self._observe_networkidle_timeout_ms)
            except Exception:
                pass
        if self._observe_domcontentloaded_timeout_ms > 0:
            try:
                page.wait_for_load_state("domcontentloaded", timeout=self._observe_domcontentloaded_timeout_ms)
            except Exception:
                pass
        automatic = getattr(self.page_objects, "automatic", None)
        if automatic is not None:
            automatic.flush()
        state: Dict[str, Any] = {
            "url": page.url,
            "html": self._capture_runtime_html_from_page(page),
            "title": page.title(),
            "status_code": None,
        }
        # Auto-screenshot: capture AFTER page content is loaded, but allow
        # heavy AUTs to throttle or disable per-step screenshots.
        self._step_count += 1
        current_url = str(state.get("url") or "")
        if self._should_capture_step_screenshot(current_url):
            shot_dir = Path(self._screenshot_dir)
            shot_dir.mkdir(parents=True, exist_ok=True)
            shot_path = shot_dir / f"step_{self._step_count:04d}.png"
            try:
                page.screenshot(path=str(shot_path))
                state["screenshot_path"] = str(shot_path)
                self._last_screenshot_url = current_url
            except Exception:
                pass
        return state


class MockDriver(BrowserPort):
    def __init__(self, seed_url: str = "https://mock.local") -> None:
        self.seed_url = seed_url
        self.actions: List[ActionCommand] = []
        self._current_url = seed_url
        self._login_html = (
            "<html><body>"
            "<input id='email_inp' name='username' placeholder='Email' type='text'/>"
            "<input id='pass_inp' name='password' placeholder='Password' type='password'/>"
            "<button id='submit_login' aria-label='Sign in'>Login</button>"
            "</body></html>"
        )
        self._dashboard_html = (
            "<html><body><h1>Welcome back — Dashboard</h1></body></html>"
        )
        self._submitted = False

    def execute(self, action: ActionCommand) -> ActionResult:
        self.actions.append(action)
        if action.action_name.lower() in {"navigate", "open", "goto"}:
            self._current_url = str(action.params.get("url") or action.params.get("target") or self.seed_url)
            self._submitted = False
        if action.action_name.lower() == "click":
            self._submitted = True
        if action.action_name.lower() == "fail":
            return ActionResult(success=False, observation="forced failure", error="Mock failure")
        return ActionResult(success=True, observation=f"mock:{action.action_name}")

    def observe_state(self) -> Dict[str, Any]:
        html = self._dashboard_html if self._submitted else self._login_html
        return {
            "url": self._current_url,
            "html": html,
            "title": "Mock Page",
            "status_code": 200,
        }
