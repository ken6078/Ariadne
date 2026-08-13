"""Overlay & modal management — detect and dismiss stacked overlays.

De-hardcoded: uses z-index + viewport coverage heuristics alongside
static selectors for reliable detection across different UI frameworks.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TYPE_CHECKING

from core.logging import _log

if TYPE_CHECKING:
    from agent_framework.error_correction import DOMDiff, DOMSnapshot, ErrorFieldMapping
    from agent_framework.page_perception import Perception


# ── Static Overlay Selectors (fallback) ──────────────────────────────

_OVERLAY_SELECTORS = (
    ".datepicker", ".calendar", ".ui-datepicker", ".flatpickr-calendar",
    ".modal.show", ".modal.in", ".modal[style*='display: block']",
    ".popup", ".popover.show", ".dropdown-menu.show",
    "[class*='overlay'][style*='display']",
    "[role='dialog']", "dialog[open]",
    ".drawer.show", ".offcanvas.show", ".offcanvas.showing",
    ".ant-modal-wrap:not([style*='display: none'])",
    ".el-dialog__wrapper:not([style*='display: none'])",
    ".MuiDialog-root", ".v-dialog--active",
    ".swal2-shown", ".bootbox.modal.in",
)

_OVERLAY_CLOSE_SELECTORS = (
    "button.close", ".modal .close", "[data-dismiss='modal']",
    "[data-bs-dismiss='modal']", "[data-dismiss='offcanvas']",
    ".datepicker .close", "button[aria-label='Close']",
    "button[aria-label='close']", ".btn-cancel", "button.cancel",
    ".ant-modal-close", ".el-dialog__close",
    "[role='dialog'] button[aria-label='Close']",
    "dialog button[aria-label='Close']",
)

# ── Modal Container Selectors (for form detection) ───────────────────

_MODAL_CONTAINERS = (
    ".modal.show", ".modal.in", ".modal[style*='display: block']",
    "[role='dialog']", "dialog[open]",
    ".popup", ".drawer.show", ".offcanvas.show", ".offcanvas.showing",
    ".ant-modal-wrap:not([style*='display: none'])",
    ".el-dialog__wrapper:not([style*='display: none'])",
    ".MuiDialog-root", ".v-dialog--active",
    ".swal2-shown",
)


# ── Dynamic Overlay Detection ────────────────────────────────────────

def _detect_dynamic_overlays(page: Any) -> list:
    """Detect overlays via z-index + viewport coverage heuristics.

    This supplements static selectors: any element with z-index ≥ 1000
    and covering ≥ 30% of viewport is treated as an overlay.
    """
    try:
        overlays = page.evaluate("""() => {
            const vw = window.innerWidth;
            const vh = window.innerHeight;
            const results = [];
            const all = document.querySelectorAll('*');
            for (const el of all) {
                const style = window.getComputedStyle(el);
                const zIndex = parseInt(style.zIndex, 10);
                if (isNaN(zIndex) || zIndex < 1000) continue;
                if (style.display === 'none' || style.visibility === 'hidden') continue;
                const rect = el.getBoundingClientRect();
                if (rect.width <= 0 || rect.height <= 0) continue;
                const coverage = (rect.width * rect.height) / (vw * vh);
                if (coverage >= 0.05) {
                    results.push({
                        tag: el.tagName.toLowerCase(),
                        id: el.id || '',
                        className: el.className || '',
                        zIndex: zIndex,
                        coverage: coverage
                    });
                }
            }
            return results;
        }""")
        return overlays or []
    except Exception:
        return []


# ── Public API ───────────────────────────────────────────────────────

def overlay_has_form_fields(page: Any) -> bool:
    """Check if the currently visible modal/overlay contains form fields.

    P36: instead of always dismissing, detect forms inside modals so the
    agent can fill+submit them (generic modal form detection).
    Uses both static CSS selectors and a JS-based catch-all for any
    high-z-index overlay containing fillable inputs.
    """
    # 1. Static container selectors
    for msel in _MODAL_CONTAINERS:
        try:
            modal = page.query_selector(msel)
            if modal and modal.is_visible():
                for tag in ("input", "select", "textarea"):
                    field = modal.query_selector(
                        f"{tag}:not([type='hidden']):not([type='submit']):not([type='button'])"
                    )
                    if field and field.is_visible():
                        return True
        except Exception:
            continue

    # 2. JS-based catch-all: any high-z-index overlay with form fields
    try:
        has_form = page.evaluate("""() => {
            const vw = window.innerWidth, vh = window.innerHeight;
            for (const el of document.querySelectorAll('*')) {
                const st = window.getComputedStyle(el);
                const z = parseInt(st.zIndex, 10);
                if (isNaN(z) || z < 100) continue;
                if (st.display === 'none' || st.visibility === 'hidden') continue;
                const r = el.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                const coverage = (r.width * r.height) / (vw * vh);
                if (coverage < 0.02) continue;
                const tags = el.querySelectorAll(
                    "input:not([type='hidden']):not([type='submit']):not([type='button']), select, textarea"
                );
                for (const f of tags) {
                    const fs = window.getComputedStyle(f);
                    if (fs.display !== 'none' && fs.visibility !== 'hidden') {
                        const fr = f.getBoundingClientRect();
                        if (fr.width > 0 && fr.height > 0) return true;
                    }
                }
            }
            return false;
        }""")
        if has_form:
            return True
    except Exception:
        pass

    return False


def _overlay_contains_pending_widget_target(ctx: Any, page: Any) -> bool:
    """True when a just-materialized widget-continuation TODO's target is visible.

    The panel the agent itself opened (e.g. an "Add a request..." request-type
    chooser) looks like an overlay, but dismissing it makes the queued
    continuation click time out — which records a failure and puts the whole
    route family on actionability cooldown (Gadael absence-edit was blocked for
    an entire run this way). Recently created, still-queued TODO targets that
    are visible right now mark the overlay as intentional.
    """
    todos = getattr(ctx, "_workflow_widget_todos", None)
    if not isinstance(todos, list) or not todos:
        return False
    current_step = int(getattr(ctx, "_current_step", 0) or 0)
    for todo in todos[-12:]:
        if not isinstance(todo, dict):
            continue
        if str(todo.get("status") or "") != "queued":
            continue
        if current_step - int(todo.get("created_step", -99) or -99) > 3:
            continue
        selector = str(todo.get("selector") or "").strip()
        if not selector:
            continue
        try:
            el = page.query_selector(selector)
            if el and el.is_visible():
                return True
        except Exception:
            continue
    return False


def dismiss_overlays(ctx: Any, force_dismiss: bool = False) -> int:
    """Detect and dismiss any visible overlays/modals/datepickers.

    P36: if modal contains form fields, do NOT dismiss — let the
    reasoning loop perceive and fill instead.  Only non-form overlays are closed.

    Returns the number of overlays dismissed.
    """
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return 0
    page = browser.page
    dismissed = 0

    for _ in range(3):  # max 3 stacked overlays
        overlay_found = False

        # Static selector check
        for sel in _OVERLAY_SELECTORS:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    overlay_found = True
                    break
            except Exception:
                continue

        # Dynamic z-index check
        if not overlay_found:
            dynamic = _detect_dynamic_overlays(page)
            if dynamic:
                overlay_found = True

        if not overlay_found:
            break

        # P36: If modal has form fields, leave it open for the form handler
        if not force_dismiss and overlay_has_form_fields(page):
            _log("Overlay", "Modal contains form fields — leaving open for form handler")
            break

        # P36b: a panel the agent just opened on purpose (pending continuation
        # TODO target visible inside it) is not an obstruction — leave it open.
        if not force_dismiss and _overlay_contains_pending_widget_target(ctx, page):
            _log("Overlay", "Overlay holds a pending widget-continuation target — leaving open")
            break

        # Try close buttons
        closed = False
        for close_sel in _OVERLAY_CLOSE_SELECTORS:
            try:
                btn = page.query_selector(close_sel)
                if btn and btn.is_visible():
                    btn.click()
                    page.wait_for_timeout(300)
                    closed = True
                    dismissed += 1
                    _log("Overlay", f"Dismissed overlay via {close_sel}")
                    break
            except Exception:
                continue

        if not closed:
            # Escape key fallback
            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)
                dismissed += 1
                _log("Overlay", "Dismissed overlay via Escape key")
            except Exception:
                break

    return dismissed


def has_visible_overlay(ctx: Any) -> bool:
    """Check if any overlay/modal/datepicker is currently visible."""
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return False
    page = browser.page

    # Static selectors
    for sel in _OVERLAY_SELECTORS:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                return True
        except Exception:
            continue

    # Dynamic z-index detection
    dynamic = _detect_dynamic_overlays(page)
    return len(dynamic) > 0


# ── DOM Snapshot & Diff Helpers ──────────────────────────────────────

def capture_dom_snapshot(ctx: Any) -> Optional["DOMSnapshot"]:
    """Capture DOM error state for before/after diff."""
    if not getattr(ctx, 'enable_error_correction', True):
        return None
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return None
    return ctx._error_engine.capture_snapshot(browser.page)


def compute_and_log_diff(
    ctx: Any, before: "DOMSnapshot", after: "DOMSnapshot",
) -> "DOMDiff":
    """Compute DOM diff and log results."""
    diff = ctx._error_engine.compute_diff(before, after)
    if diff.new_error_texts:
        _log("DOMDiff", f"New error texts: {diff.new_error_texts}")
    if diff.new_invalid_selectors:
        _log("DOMDiff", f"New .is-invalid fields: {diff.new_invalid_selectors}")
    if diff.new_aria_invalid_selectors:
        _log("DOMDiff", f"New aria-invalid fields: {diff.new_aria_invalid_selectors}")
    if diff.is_success:
        _log("DOMDiff", "Outcome: SUCCESS (success indicators detected)")
    elif diff.is_failure:
        _log("DOMDiff", "Outcome: FAILURE (new error indicators)")
    return diff


def store_error_field_mappings(
    ctx: Any, error_texts: List[str], p: "Perception",
) -> List["ErrorFieldMapping"]:
    """Map errors to fields, store on StateNode, screenshot evidence."""
    from agent_framework import DirectedGraph

    form_fields_info = [
        {"selector": ff.selector, "name": ff.name, "semantic_role": ff.semantic_role}
        for ff in p.form_fields if ff.field_type not in ("button", "submit")
    ]
    page = ctx.runtime.browser.page if hasattr(ctx.runtime.browser, 'page') else None
    mappings = ctx._error_engine.map_errors_to_fields(page, error_texts, form_fields_info)

    if mappings and ctx.last_state_hash:
        site_map: DirectedGraph = ctx.runtime.site_map
        sn = site_map.states.get(ctx.last_state_hash)
        if sn:
            for m in mappings:
                sn.error_field_mappings.append({
                    "error_text": m.error_text,
                    "field_selectors": m.field_selectors,
                    "field_roles": m.field_roles,
                    "source": m.source,
                })
            _log("ErrorMap", f"Mapped {len(mappings)} error(s) to field(s): "
                 f"{[(m.error_text[:40], m.field_roles) for m in mappings]}")

    return mappings


# ── P40: Multi-Form Section Detection ────────────────────────────────

def detect_form_sections(page: Any) -> List[Dict[str, Any]]:
    """Detect multiple <form> elements on the page.

    Returns a list of dicts with ``form_selector``, ``field_count``,
    ``has_submit``, ``form_id``, ``form_action`` for each visible form.
    Empty list if 0 or 1 forms (caller should use existing logic).
    """
    try:
        sections = page.evaluate("""() => {
            const forms = document.querySelectorAll('form');
            if (forms.length <= 1) return [];
            const results = [];
            let idx = 0;
            for (const form of forms) {
                idx++;
                const rect = form.getBoundingClientRect();
                if (rect.width <= 0 || rect.height <= 0) continue;
                const inputs = form.querySelectorAll(
                    'input:not([type="hidden"]):not([type="submit"]):not([type="button"]),' +
                    'select,textarea'
                );
                const visibleInputs = Array.from(inputs).filter(
                    el => el.offsetParent !== null
                );
                if (visibleInputs.length === 0) continue;
                const submitBtn = form.querySelector(
                    'button[type="submit"],input[type="submit"],button:not([type])'
                );
                const formId = form.id || '';
                results.push({
                    form_selector: formId ? '#' + formId : 'form:nth-of-type(' + idx + ')',
                    field_count: visibleInputs.length,
                    has_submit: !!submitBtn,
                    form_id: formId,
                    form_action: form.action || ''
                });
            }
            // Only return when 2+ visible forms survive filtering
            return results.length >= 2 ? results : [];
        }""")
        return sections or []
    except Exception:
        return []
