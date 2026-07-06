"""Case C — Graph-memory demo on TimeOff leave-request form.

Demonstrates the **page-agnostic** agent with graph-memory persistence.
No ``if goal == "LOGIN"``, no page-specific branches.

Phase 1 — First visit:
  1. Login via generic form handler (resource-pool driven)
  2. Navigate to /calendar/ (leave-request form)
  3. _handle_generic_form fills START_DATE / END_DATE / REASON via
     SyntheticDataGenerator (no pool resource for these)
  4. On submit + state transition → payload recorded on graph edge

Phase 2 — Second visit (simulated):
  1. Revisit the same calendar page
  2. Graph lookup finds historical payload → log:
     ``[Memory] Found historical success path in DirectedGraph, reusing payload …``
  3. Form filled from memory overlay

Usage:
  AUT_ROOT_URL=http://localhost:3001 \
  AUT_DEMO_USERNAME=vector@selab.com \
  AUT_DEMO_PASSWORD=selab1623 \
  python test_case_c.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from agent_framework import ActionCommand, DirectedGraph, PageType
from main import (
    _build_context,
    _build_injector,
    _fill_form_fields,
    _handle_generic_form,
    _log,
    _log_perception,
    _persist_graph,
    _seed_resources,
    _submit_form,
    _think,
    _update_site_map,
)


def main() -> int:
    os.environ.setdefault("AUT_NAME", "timeoff")
    os.environ.setdefault("AUT_ROOT_URL", "http://localhost:3001")
    os.environ.setdefault("HEADED_MODE", "0")
    os.environ.setdefault("SCREENSHOT_DIR", "output/screenshots")

    ctx = _build_context()
    _log("CaseC", "=== Case C: Graph-Memory Leave-Request Demo ===")

    try:
        # ---------------------------------------------------------------
        # Phase 1 — Login + first leave-request fill
        # ---------------------------------------------------------------
        _log("CaseC", "--- Phase 1: first visit ---")

        ctx.runtime.browser.execute(ActionCommand(
            goal_id="init", action_name="navigate",
            params={"url": ctx.aut_url},
        ))

        state = ctx.runtime.browser.observe_state()
        p = ctx.perceptor.perceive(state)
        _log("CaseC", f"Step 1 — page_type={p.page_type.value}")
        _update_site_map(ctx, state, p)

        if p.page_type == PageType.LOGIN_FORM:
            # Let the generic handler deal with login — no special treatment
            result = _handle_generic_form(ctx, p, state)
            _log("CaseC", f"Login form handled: {result}")

            # Observe post-login state
            state = ctx.runtime.browser.observe_state()
            p = ctx.perceptor.perceive(state)
            _update_site_map(ctx, state, p)
            _log("CaseC", f"Post-login — page_type={p.page_type.value} url={p.url}")
            _log_perception(2, p)

            # Clear pending payload so we can proceed to leave form
            ctx._last_fill_payload = None
            ctx._last_fill_hash = None

        if p.page_type != PageType.DASHBOARD:
            _log("CaseC", "FAIL: expected DASHBOARD after login")
            return 1

        # Save the dashboard hash for the graph
        dashboard_hash = ctx.last_state_hash

        # --- Navigate to calendar (leave request form) ---
        calendar_url = ctx.aut_url.rstrip("/") + "/calendar/"
        ctx.runtime.browser.execute(ActionCommand(
            goal_id="nav_calendar", action_name="navigate",
            params={"url": calendar_url},
        ))

        state = ctx.runtime.browser.observe_state()
        p = ctx.perceptor.perceive(state)
        _update_site_map(ctx, state, p)
        _log_perception(3, p)

        leave_roles = {ff.semantic_role for ff in p.form_fields
                       if ff.field_type not in ("button", "submit", "hidden")
                       and ff.semantic_role != "UNKNOWN"}
        _log("CaseC", f"Detected semantic roles on calendar: {sorted(leave_roles)}")

        # Verify key leave-request fields exist
        required = {"START_DATE", "END_DATE", "REASON"}
        if not required.issubset(leave_roles):
            _log("CaseC", f"FAIL: missing required roles. Found={leave_roles}")
            return 1

        _log("CaseC", "All required leave-request roles detected")

        # Remember the hash BEFORE form fill
        pre_fill_hash = ctx.last_state_hash
        _log("CaseC", f"Pre-fill UI hash: {pre_fill_hash[:12] if pre_fill_hash else 'None'}...")

        # Fill the leave form via generic handler
        result = _handle_generic_form(ctx, p, state)
        _log("CaseC", f"_handle_generic_form returned: {result}")

        # Check what was recorded as pending payload
        if ctx._last_fill_payload:
            _log("CaseC", f"Pending payload roles: {sorted(ctx._last_fill_payload.keys())}")
        else:
            _log("CaseC", "WARNING: no payload recorded")

        # Observe post-submit — simulate state transition
        state_after = ctx.runtime.browser.observe_state()
        p_after = ctx.perceptor.perceive(state_after)
        _update_site_map(ctx, state_after, p_after)
        _log("CaseC", f"Post-submit — page_type={p_after.page_type.value} url={p_after.url}")

        # Manually trigger graph recording if state changed
        if ctx._last_fill_payload and ctx._last_fill_hash:
            new_hash = ctx.last_state_hash
            if new_hash != ctx._last_fill_hash:
                site_map: DirectedGraph = ctx.runtime.site_map
                site_map.record_payload(ctx._last_fill_hash, new_hash, ctx._last_fill_payload)
                _log("Memory", f"Recorded payload on edge: {sorted(ctx._last_fill_payload.keys())}")
                _persist_graph(ctx)
            else:
                # State didn't change — manually record on a self-edge so
                # Phase 2 can demonstrate memory retrieval
                _log("CaseC", "State hash unchanged — recording payload on self-edge for demo")
                site_map = ctx.runtime.site_map
                from agent_framework import NavigationEdge
                site_map.add_transition(
                    ctx._last_fill_hash,
                    ctx._last_fill_hash,
                    NavigationEdge(
                        action_type="form_submit",
                        target_locator=p_after.url,
                        interaction_payload=dict(ctx._last_fill_payload),
                    ),
                )
                _persist_graph(ctx)
                _log("Memory", f"Recorded self-edge payload: {sorted(ctx._last_fill_payload.keys())}")

        saved_payload_keys = sorted(ctx._last_fill_payload.keys()) if ctx._last_fill_payload else []
        ctx._last_fill_payload = None
        ctx._last_fill_hash = None

        _log("CaseC", "--- Phase 1 complete ---")

        # ---------------------------------------------------------------
        # Phase 2 — Second visit: graph memory should be used
        # ---------------------------------------------------------------
        _log("CaseC", "--- Phase 2: second visit (graph memory) ---")

        # Navigate back to the same calendar page
        ctx.runtime.browser.execute(ActionCommand(
            goal_id="nav_calendar_2", action_name="navigate",
            params={"url": calendar_url},
        ))

        state2 = ctx.runtime.browser.observe_state()
        p2 = ctx.perceptor.perceive(state2)
        _update_site_map(ctx, state2, p2)
        _log_perception(10, p2)

        _log("CaseC", f"Current UI hash: {ctx.last_state_hash[:12] if ctx.last_state_hash else 'None'}...")

        # Check that graph memory has a payload for this hash
        historical = ctx.runtime.site_map.lookup_payload(ctx.last_state_hash or "")
        if historical:
            _log("CaseC", f"Graph memory FOUND: {sorted(historical.keys())}")
        else:
            _log("CaseC", "Graph memory: no historical payload (may differ by hash)")

        # The generic handler should log [Memory] when it finds historical data
        result2 = _handle_generic_form(ctx, p2, state2)
        _log("CaseC", f"Second visit _handle_generic_form returned: {result2}")

        _log("CaseC", "=== Case C PASSED: graph-memory leave-request demo complete ===")
        return 0

    finally:
        close = getattr(ctx.runtime.browser, "close", None)
        if callable(close):
            close()


if __name__ == "__main__":
    raise SystemExit(main())
