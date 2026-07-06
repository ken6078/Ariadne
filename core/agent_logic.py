"""Decision loop integrating sitemap fingerprinting and diff-based action verification.

Responsibilities
----------------
- Integrate ``core.sitemap.GraphManager`` and ``core.browser_driver.BrowserSnapshotDriver``
  into the existing agent architecture (``main.AgentContext``).
- On every loop iteration:
  1. Fingerprint the current page → update GraphManager.
  2. Obtain the next action (from existing strategy pipeline).
  3. Execute via ``execute_action_with_diff`` with a short post-fill settle.
  4. Route the diff verdict back into the map and the LLM feedback loop.

This module is designed to be called *from* the existing ``main.py`` loop —
it does **not** replace the main loop, but provides helper functions that
the main loop can delegate to for fingerprint-aware execution and adaptive
form handling.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from agent_framework import ActionCommand, ActionResult
from core.logging import _log, _think
from core.sitemap import GraphManager, PageAction, SitemapStateNode, get_fingerprint
from core.browser_driver import BrowserSnapshotDriver, DiffResult, DiffVerdict, PageSnapshot
from core.component_memory import ComponentInteractionMemory
from core.input_strategy import InputStrategyManager
from core.llm_service import LLMFormService


# ---------------------------------------------------------------------------
# Per-loop context — lightweight wrapper around the two new modules
# ---------------------------------------------------------------------------

@dataclass
class AgentLoopContext:
    """Holds the GraphManager and BrowserSnapshotDriver for a session.

    Created once at agent startup and passed into each iteration.
    """
    graph: GraphManager = field(default_factory=GraphManager)
    snapshot_driver: Optional[BrowserSnapshotDriver] = None
    # Input strategy manager — adaptive value selection + constraint memory
    input_strategy: InputStrategyManager = field(default_factory=InputStrategyManager)
    component_memory: ComponentInteractionMemory = field(default_factory=ComponentInteractionMemory)
    # LLM form service — classification + value generation (ablation-controlled)
    llm_service: LLMFormService = field(default_factory=LLMFormService)
    # Error feedback buffer — accumulated error messages the LLM should see
    _error_feedback: List[str] = field(default_factory=list)
    # Consecutive error counter — for adaptive backoff
    _consecutive_errors: int = 0
    # Maximum retries before giving up on a form
    max_form_retries: int = 3

    def init_snapshot_driver(self, browser: Any) -> None:
        """Lazily initialise the snapshot driver from the existing browser."""
        if self.snapshot_driver is None:
            self.snapshot_driver = BrowserSnapshotDriver(browser)


# ---------------------------------------------------------------------------
# Step 1:  Observe & fingerprint current page
# ---------------------------------------------------------------------------

def observe_and_fingerprint(
    loop_ctx: AgentLoopContext,
    state: Dict[str, Any],
) -> tuple[str, SitemapStateNode, bool]:
    """Take the raw browser state, compute a fingerprint, and update the graph.

    Returns
    -------
    (fingerprint, node, is_new) — the fingerprint string, the
    ``SitemapStateNode``, and whether this is a brand-new state.
    """
    html = str(state.get("html") or "")
    url = str(state.get("url") or "")
    title = str(state.get("title") or "")

    fp = get_fingerprint(html, url)

    # Check for equivalent existing state (loop-back detection)
    is_equivalent = loop_ctx.graph.check_equivalence(fp)
    if is_equivalent:
        _think(f"[Sitemap] Fingerprint {fp[:8]} already in graph → loop-back (no new node)")

    has_form = _quick_form_check(html)

    node, is_new = loop_ctx.graph.visit_state(
        fp, url, page_title=title, has_form=has_form,
    )

    if is_new:
        _log("Sitemap", f"New state: {fp[:8]} @ {url} (form={has_form})")
    else:
        _log("Sitemap", f"Revisit state: {fp[:8]} @ {url} (visits={node.visit_count})")

    return fp, node, is_new


# ---------------------------------------------------------------------------
# Step 2:  Execute an action with diff-aware verification
# ---------------------------------------------------------------------------

def execute_with_verification(
    loop_ctx: AgentLoopContext,
    action_fn: Callable[[], Any],
    action_label: str = "",
    action_type: str = "",
) -> DiffResult:
    """Execute *action_fn* through the snapshot driver and return the diff result.

    Parameters
    ----------
    action_type : str
        "fill", "type", "click", etc.  When this is an input action the
        snapshot driver uses a lighter diff analysis that won't mistake
        live-validation churn for a state transition.

    The caller can then inspect ``result.verdict`` for routing.
    """
    if loop_ctx.snapshot_driver is None:
        raise RuntimeError("BrowserSnapshotDriver not initialised — call loop_ctx.init_snapshot_driver(browser) first")

    _think(f"[AgentLogic] Executing action: {action_label}  (type={action_type})")
    diff = loop_ctx.snapshot_driver.execute_action_with_diff(action_fn, action_type=action_type)

    _log("ActionDiff", f"Verdict={diff.verdict.value}  action='{action_label}'")
    if diff.diff_text:
        preview = diff.diff_text[:200].replace("\n", " ↵ ")
        _log("ActionDiff", f"  diff_text (first 200): {preview}")

    return diff


# ---------------------------------------------------------------------------
# Step 3:  Route the diff result → update graph + feedback
# ---------------------------------------------------------------------------

def route_diff_result(
    loop_ctx: AgentLoopContext,
    diff: DiffResult,
    *,
    action_selector: str = "",
    before_fp: str = "",
) -> str:
    """Route a ``DiffResult`` into graph updates and return a control signal.

    Returns
    -------
    "SUCCESS"     — action succeeded, agent should continue advancing.
    "RETRY"       — action failed with inline error; LLM should correct.
    "STALE"       — action led back to an already-known state (loop-back).
    "INPUT_OK"    — input action completed normally (no graph update).
    "INPUT_ERROR" — live-validation error during input; buffer for LLM.
    """
    graph = loop_ctx.graph

    # ---- INPUT_CONTINUE: typing finished, no navigation, no error ----
    if diff.verdict == DiffVerdict.INPUT_CONTINUE:
        _think("[AgentLogic] INPUT_CONTINUE — DOM churn from typing, staying on current node")
        return "INPUT_OK"

    # ---- INPUT_ERROR: live-validation fired during typing ----
    if diff.verdict == DiffVerdict.INPUT_ERROR:
        error_msg = diff.diff_text.strip() if diff.diff_text else "(live-validation error)"
        loop_ctx._error_feedback.append(error_msg)
        _think(f"[AgentLogic] INPUT_ERROR: {error_msg[:120]}")
        # Don't increment _consecutive_errors for input — it's not a
        # submit failure, just a field-level hint the LLM should see.
        return "INPUT_ERROR"

    if diff.verdict == DiffVerdict.FAILED_WITH_ERROR:
        # ── FAILURE path ──
        loop_ctx._consecutive_errors += 1
        error_msg = diff.diff_text.strip() if diff.diff_text else "(no visible error text)"
        loop_ctx._error_feedback.append(error_msg)
        _think(f"[AgentLogic] FAILED (#{loop_ctx._consecutive_errors}): {error_msg[:120]}")

        # Don't move the graph pointer — stay on the same node
        return "RETRY"

    # ── SUCCESS path (navigated or content change) ──
    loop_ctx._consecutive_errors = 0
    loop_ctx._error_feedback.clear()

    # Fingerprint the new state
    after_fp = get_fingerprint(diff.after.html, diff.after.url)
    is_loopback = graph.check_equivalence(after_fp)

    # Register the new state (or revisit)
    node, is_new = graph.visit_state(
        after_fp, diff.after.url,
        has_form=_quick_form_check(diff.after.html),
    )

    # Record the transition edge
    if before_fp:
        graph.add_edge(
            before_fp, after_fp,
            action_selector=action_selector,
            action_type="submit" if diff.verdict == DiffVerdict.SUCCESS_CONTENT_CHANGE else "navigate",
            is_loopback=is_loopback,
        )

    # Mark the action as tried on the source node
    if before_fp and action_selector:
        graph.mark_action_tried(before_fp, action_selector, result_fp=after_fp)

    if is_loopback and not is_new:
        _think(f"[AgentLogic] SUCCESS but loop-back to {after_fp[:8]} — state already known")
        return "STALE"

    _think(f"[AgentLogic] SUCCESS → new state {after_fp[:8]} @ {diff.after.url}")
    return "SUCCESS"


# ---------------------------------------------------------------------------
# Adaptive form submission — ties everything together
# ---------------------------------------------------------------------------

def submit_form_with_adaptive_feedback(
    loop_ctx: AgentLoopContext,
    browser: Any,
    submit_selector: str,
    *,
    before_fp: str = "",
) -> DiffResult:
    """Click a submit button and adaptively handle the page response.

    This is the high-level "fill → submit → observe" helper:
    1. Snapshot before.
    2. Click submit.
    3. Wait for settle (networkidle + short delay).
    4. Diff analysis.
    5. If FAILED_WITH_ERROR and retries left → return result so caller
       can correct fields and retry.

    Parameters
    ----------
    browser : PlaywrightDriver / BrowserPort
        The live browser.
    submit_selector : str
        CSS selector for the submit button.
    before_fp : str
        Fingerprint of the current state (for graph edge recording).
    """
    loop_ctx.init_snapshot_driver(browser)

    def _do_submit():
        browser.execute(ActionCommand(
            goal_id="adaptive_submit",
            action_name="click",
            params={"selector": submit_selector},
        ))

    diff = execute_with_verification(
        loop_ctx, _do_submit, action_label=f"submit via {submit_selector}",
    )

    signal = route_diff_result(
        loop_ctx, diff,
        action_selector=submit_selector,
        before_fp=before_fp,
    )

    _log("AdaptiveSubmit", f"signal={signal}  verdict={diff.verdict.value}")
    return diff


# ---------------------------------------------------------------------------
# Error feedback for LLM / correction loop
# ---------------------------------------------------------------------------

def get_pending_errors(loop_ctx: AgentLoopContext) -> List[str]:
    """Return all accumulated error messages since last success, then clear."""
    errors = list(loop_ctx._error_feedback)
    loop_ctx._error_feedback.clear()
    return errors


def should_retry_form(loop_ctx: AgentLoopContext) -> bool:
    """Whether the agent should retry the current form (errors present + retries left)."""
    return (
        loop_ctx._consecutive_errors > 0
        and loop_ctx._consecutive_errors <= loop_ctx.max_form_retries
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _quick_form_check(html: str) -> bool:
    """Fast heuristic: does the HTML contain form elements?"""
    lower = html.lower()
    return "<form" in lower or "type=\"submit\"" in lower or "type='submit'" in lower
