"""Checkbox, select, radio testing and self-teardown."""
from __future__ import annotations

import itertools
import time
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING
from urllib.parse import urljoin

from core.logging import _log
from agent_framework import (
    ActionCommand, FormField, Perception,
)

if TYPE_CHECKING:
    from main import AgentContext

# ---------------------------------------------------------------------------
# Checkbox & Interactive Control Testing (P33)
# ---------------------------------------------------------------------------

def _test_single_checkbox(page: Any, cb: Any) -> bool:
    """Test a single checkbox/radio: toggle, label click, keyboard Space.

    Returns True if the control was successfully tested.
    """
    el = page.query_selector(cb.selector)
    if not el:
        return False

    # Skip hidden checkboxes (e.g. NodeBB #user-control-list-check)
    try:
        if not el.is_visible():
            _log("Checkbox", f"{cb.selector} is hidden — skipping")
            return False
    except Exception:
        pass

    is_checked = el.is_checked()
    is_disabled = False
    try:
        is_disabled = el.is_disabled()
    except Exception:
        pass

    _log("Checkbox", f"{cb.selector}: default={'checked' if is_checked else 'unchecked'}"
         f", disabled={is_disabled}")

    if is_disabled:
        _log("Checkbox", f"{cb.selector} is disabled — verified immutable")
        return True

    # Toggle test — click → verify → click back → verify restore
    # Use force=True to bypass interception checks (labels over inputs)
    # that otherwise cause 8-second timeouts per element.
    el.click(force=True)
    page.wait_for_timeout(200)
    after_first = el.is_checked()
    _log("Checkbox", f"{cb.selector}: toggle1 {is_checked} → {after_first}")

    el.click(force=True)
    page.wait_for_timeout(200)
    after_second = el.is_checked()
    _log("Checkbox", f"{cb.selector}: toggle2 {after_first} → {after_second}")

    if after_second != is_checked:
        _log("Checkbox",
             f"WARNING: {cb.selector} state mismatch after double-toggle: "
             f"expected {is_checked}, got {after_second}")

    # Label click test
    id_attr = el.get_attribute("id") or ""
    if id_attr:
        try:
            label = page.query_selector(f"label[for='{id_attr}']")
            if label and label.is_visible():
                before_label = el.is_checked()
                label.click(force=True)
                page.wait_for_timeout(200)
                after_label = el.is_checked()
                if after_label != before_label:
                    _log("Checkbox",
                         f"{cb.selector}: label click toggled "
                         f"{before_label} → {after_label}")
                else:
                    _log("Checkbox",
                         f"WARNING: {cb.selector} label click had no effect")
                label.click(force=True)
                page.wait_for_timeout(200)
        except Exception:
            pass

    # Keyboard: Tab + Space
    try:
        el.focus()
        page.keyboard.press("Space")
        page.wait_for_timeout(200)
        after_space = el.is_checked()
        _log("Checkbox",
             f"{cb.selector}: keyboard Space toggled to {after_space}")
        page.keyboard.press("Space")
        page.wait_for_timeout(200)
    except Exception:
        pass

    return True


def _test_select_all(page: Any) -> bool:
    """Test select-all / group logic checkbox. Returns True if tested."""
    selectall = page.query_selector(
        "input[type='checkbox'][name*='select_all'], "
        "input[type='checkbox'][id*='select_all'], "
        "input[type='checkbox'][id*='selectAll'], "
        "input[type='checkbox'].select-all, "
        "th input[type='checkbox']"
    )
    if not selectall or not selectall.is_visible() or selectall.is_disabled():
        return False

    _log("Checkbox", "Detected select-all checkbox — testing group logic")
    selectall.click()
    page.wait_for_timeout(300)
    all_cbs = page.query_selector_all("input[type='checkbox']")
    checked = sum(1 for c in all_cbs if c.is_checked())
    _log("Checkbox", f"After select-all: {checked}/{len(all_cbs)} checked")
    selectall.click()
    page.wait_for_timeout(300)
    checked_after = sum(1 for c in all_cbs if c.is_checked())
    _log("Checkbox", f"After unselect-all: {checked_after}/{len(all_cbs)} checked")
    return True


def _test_interactive_controls(
    ctx: AgentContext, p: Perception, state: Dict[str, Any],
) -> int:
    """Test checkboxes, radio buttons: toggle, default state, label click, keyboard."""
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return 0
    page = browser.page
    tested = 0

    # Collect checkboxes from perception + direct DOM query
    checkboxes = [ff for ff in p.form_fields if ff.field_type in ("checkbox", "radio")]
    seen_selectors = {ff.selector for ff in checkboxes}

    try:
        for el in page.query_selector_all("input[type='checkbox'], input[type='radio']"):
            id_attr = el.get_attribute("id") or ""
            name = el.get_attribute("name") or ""
            sel = f"#{id_attr}" if id_attr else (f"input[name='{name}']" if name else "")
            if not sel or sel in seen_selectors:
                continue
            seen_selectors.add(sel)
            checkboxes.append(FormField(
                selector=sel,
                field_type=el.get_attribute("type") or "checkbox",
                name=name,
                semantic_role="CHECKBOX",
            ))
    except Exception:
        pass

    if not checkboxes:
        return 0

    # Dedup: skip pages where controls have already been tested
    from core.classifiers import normalize_url as _norm_url
    norm_url = _norm_url(p.url) if hasattr(p, 'url') else ''
    if norm_url and norm_url in ctx._tested_control_urls:
        return 0
    if norm_url:
        ctx._tested_control_urls.add(norm_url)

    _log("Checkbox", f"Found {len(checkboxes)} checkbox/radio element(s) to test")

    for cb in checkboxes:
        try:
            if _test_single_checkbox(page, cb):
                tested += 1
        except Exception as e:
            _log("Checkbox", f"Error testing {cb.selector}: {e}")

    # Select-all / group logic
    try:
        if _test_select_all(page):
            tested += 1
    except Exception:
        pass

    if tested > 0:
        _log("Checkbox", f"Tested {tested} interactive control(s)")

    return tested


# ---------------------------------------------------------------------------
# Select/Dropdown All-Combination Testing
# ---------------------------------------------------------------------------

# Safety caps to prevent combinatorial explosion
_MAX_OPTIONS_PER_SELECT = 20      # ignore selects with more options
_MAX_TOTAL_COMBINATIONS = 200     # cap on total combos across all selects
_MAX_SELECT_ELEMENTS = 8          # max number of selects to combine
_COMBO_TIME_LIMIT_SEC = 120       # wall-clock timeout per page's combo testing


def _collect_select_options_live(page: Any) -> List[Dict[str, Any]]:
    """Scrape all visible <select> elements and their <option> values from the live DOM.

    Returns list of dicts: {selector, name, options: [{value, text}]}.
    """
    js = """() => {
        const results = [];
        for (const sel of document.querySelectorAll('select')) {
            const style = window.getComputedStyle(sel);
            if (style.display === 'none' || style.visibility === 'hidden'
                || sel.offsetHeight === 0) continue;
            const id = sel.id;
            const name = sel.name || '';
            const selector = id ? '#' + CSS.escape(id)
                : (name ? 'select[name="' + name.replace(/"/g, '\\\\"') + '"]' : null);
            if (!selector) continue;
            const opts = [];
            for (const opt of sel.options) {
                const v = opt.value;
                const t = (opt.textContent || '').trim();
                // Skip placeholder/empty options
                if (!v && !t) continue;
                if (t.toLowerCase().startsWith('select') || t === '---' || t === '--') continue;
                opts.push({value: v, text: t});
            }
            if (opts.length > 0) {
                results.push({selector, name, options: opts});
            }
        }
        return results;
    }"""
    try:
        return page.evaluate(js) or []
    except Exception:
        return []


def _build_select_combinations(
    selects: List[Dict[str, Any]],
) -> List[List[Tuple[str, str]]]:
    """Build all-combination product of select option values.

    Each combo is a list of (selector, value) pairs.
    Returns at most _MAX_TOTAL_COMBINATIONS combos.
    """
    # Filter to viable selects
    viable = []
    for s in selects:
        opts = s["options"]
        if len(opts) > _MAX_OPTIONS_PER_SELECT:
            _log("SelectCombo", f"Skipping {s['selector']} — {len(opts)} options exceeds cap")
            continue
        viable.append(s)
    viable = viable[:_MAX_SELECT_ELEMENTS]

    if not viable:
        return []

    # Compute theoretical count
    total = 1
    for s in viable:
        total *= len(s["options"])
        if total > _MAX_TOTAL_COMBINATIONS:
            break

    option_lists = []
    for s in viable:
        option_lists.append([(s["selector"], o["value"]) for o in s["options"]])

    combos = list(itertools.islice(itertools.product(*option_lists), _MAX_TOTAL_COMBINATIONS))
    return [list(c) for c in combos]


def _test_select_combinations(
    ctx: AgentContext,
    p: Perception,
    state: Dict[str, Any],
) -> int:
    """Exercise all combinations of <select> dropdown options on the current page.

    For each combination:
      1. Set each <select> to its designated value
      2. Scan for dynamic content changes (new elements, error messages)
      3. If a form submit button is present, submit and check result
      4. Navigate back and continue with next combination

    Returns count of combinations tested.
    """
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return 0
    from main import _is_stuck_form_followup_state

    if _is_stuck_form_followup_state(ctx, p):
        _log(
            "StuckForm",
            f"Skipping SelectCombo on repeated form state: {p.url}",
        )
        return 0
    page = browser.page

    # Dedup: skip if already tested on this URL
    from core.classifiers import normalize_url as _norm_url
    norm_url = _norm_url(p.url) if hasattr(p, 'url') else ''
    tested_key = f"select_combo:{norm_url}"
    if tested_key in ctx._tested_control_urls:
        return 0

    # Collect live select elements and their options
    selects = _collect_select_options_live(page)
    if not selects:
        return 0

    total_opts = sum(len(s["options"]) for s in selects)
    try:
        from main import _is_large_form_submit_first_candidate
        if _is_large_form_submit_first_candidate(ctx, p) and (len(selects) >= 3 or total_opts >= 18):
            _log(
                "LargeForm",
                f"Skipping SelectCombo on stalled large form: {p.url} "
                f"({len(selects)} selects, {total_opts} options) — prefer targeted submit first",
            )
            return 0
    except Exception:
        pass

    _log("SelectCombo", f"Found {len(selects)} <select> element(s) with {total_opts} total options on {p.url}")

    combos = _build_select_combinations(selects)
    if not combos:
        return 0

    ctx._tested_control_urls.add(tested_key)
    _log("SelectCombo", f"Testing {len(combos)} combinations (from {len(selects)} selects)")

    tested = 0
    combo_start_time = time.monotonic()
    for combo_idx, combo in enumerate(combos):
        # Wall-clock time limit to avoid burning entire exploration budget
        if time.monotonic() - combo_start_time > _COMBO_TIME_LIMIT_SEC:
            _log("SelectCombo",
                 f"  Time limit ({_COMBO_TIME_LIMIT_SEC}s) reached after {tested}/{len(combos)} combos")
            break
        # Apply this combination of select values
        for selector, value in combo:
            try:
                page.select_option(selector, value)
                page.wait_for_timeout(150)
            except Exception as e:
                _log("SelectCombo", f"  Failed to set {selector}={value}: {e}")

        # Brief wait for dynamic reactions (AJAX, conditional fields)
        page.wait_for_timeout(400)

        # Scan for newly revealed error messages or dynamic content
        _scan_dynamic_after_select(ctx, page, combo_idx, combo)

        # If there's a submit button, try submitting and check result
        if combo_idx < 50:  # only submit first 50 combos to avoid excessive time
            _try_submit_after_combo(ctx, page, p.url, combo_idx)

        tested += 1

        # Brief log every 20 combos
        if tested % 20 == 0:
            _log("SelectCombo", f"  Progress: {tested}/{len(combos)} combos tested")

    _log("SelectCombo", f"Completed {tested} select combinations on {p.url}")
    return tested


def _scan_dynamic_after_select(
    ctx: AgentContext, page: Any, combo_idx: int,
    combo: List[Tuple[str, str]],
) -> None:
    """After setting a select combination, scan for dynamic changes."""
    # Check for newly visible error messages
    try:
        errors = page.query_selector_all(
            ".alert-danger, .is-invalid, .invalid-feedback:visible, "
            "[role='alert'], .field-error, .form-error, .error-message, "
            ".text-danger, .text-error, .validation-error"
        )
        for err in errors:
            try:
                if err.is_visible():
                    text = (err.text_content() or "").strip()[:200]
                    if text:
                        combo_desc = ", ".join(f"{s}={v}" for s, v in combo[:3])
                        _log("SelectCombo",
                             f"  Combo #{combo_idx}: error detected: '{text}' "
                             f"(select: {combo_desc})")
            except Exception:
                pass
    except Exception:
        pass

    # Check for newly appeared elements (conditional fields, etc.)
    try:
        new_inputs = page.query_selector_all(
            "input:visible, select:visible, textarea:visible"
        )
        visible_count = 0
        for inp in new_inputs:
            try:
                if inp.is_visible():
                    visible_count += 1
            except Exception:
                pass
        if visible_count > 0 and combo_idx == 0:
            _log("SelectCombo", f"  Page has {visible_count} visible input elements")
    except Exception:
        pass


def _try_submit_after_combo(
    ctx: AgentContext, page: Any, form_url: str, combo_idx: int,
) -> None:
    """After setting select values, try to find and click a submit button."""
    try:
        submit_btn = page.query_selector(
            "button[type='submit'], input[type='submit'], "
            "button:not([type]):not([class*='close']):not([class*='cancel'])"
        )
        if not submit_btn or not submit_btn.is_visible():
            return

        # Take lightweight snapshot before submit
        pre_url = page.url
        submit_btn.click()
        try:
            page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass

        post_url = page.url
        if post_url != pre_url:
            _log("SelectCombo", f"  Combo #{combo_idx}: submit caused navigation to {post_url}")
            # Navigate back for next combo
            try:
                page.goto(form_url, wait_until="networkidle", timeout=8000)
            except Exception:
                page.go_back()
                try:
                    page.wait_for_load_state("networkidle", timeout=3000)
                except Exception:
                    pass
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Self-Teardown — delete account/company before shutdown (P33)
# ---------------------------------------------------------------------------

def _self_teardown(ctx: AgentContext) -> None:
    """Navigate to common settings paths and attempt to delete account/data.

    Uses text-based discovery to find delete buttons — no hardcoded element
    IDs.  Tries common paths (/settings/, /account/, /profile/) and looks
    for any visible element whose text contains 'delete'.
    """
    import re as _re
    browser = ctx.runtime.browser
    _log("Teardown", "Attempting self-teardown — looking for delete options")

    _DELETE_TEXT_RE = _re.compile(r'\bdelete\b', _re.IGNORECASE)

    for path in ["/settings/", "/account/", "/profile/"]:
        try:
            url = urljoin(ctx.aut_url, path)
            browser.execute(ActionCommand(
                goal_id="teardown_nav", action_name="navigate",
                params={"url": url},
            ))
            state = browser.observe_state()
            html_lower = str(state.get("html", "")).lower()

            if "delete" not in html_lower:
                continue

            if not hasattr(browser, 'page'):
                continue
            page = browser.page

            # Attribute-based selectors (generic)
            for sel in (
                "a[href*='delete']", "button[data-action='delete']",
            ):
                try:
                    btn = page.query_selector(sel)
                    if btn and btn.is_visible():
                        _log("Teardown", f"Found delete button: {sel}")
                        btn.click()
                        page.wait_for_timeout(1000)
                        _try_confirm_dialog(page)
                        return
                except Exception:
                    continue

            # Text-based discovery — find any visible a/button with "delete"
            try:
                for tag in ("button", "a"):
                    for el in page.query_selector_all(tag):
                        if not el.is_visible():
                            continue
                        text = (el.text_content() or "").strip()
                        if _DELETE_TEXT_RE.search(text):
                            _log("Teardown", f"Found delete element by text: '{text}'")
                            el.click()
                            page.wait_for_timeout(1000)
                            _try_confirm_dialog(page)
                            return
            except Exception:
                pass
        except Exception:
            continue

    _log("Teardown", "Could not find delete option — teardown skipped")


def _try_confirm_dialog(page: Any) -> bool:
    """Attempt to confirm a delete dialog using generic patterns.

    Tries ARIA dialog roles, common modal confirm patterns, and
    text-based button discovery.  Returns True if confirmed.
    """
    import re as _re
    _CONFIRM_TEXT_RE = _re.compile(r'\b(confirm|yes|ok|delete|proceed)\b', _re.IGNORECASE)

    # Generic confirm selectors
    for confirm_sel in (
        "button[name='confirm']",
        "[role='dialog'] button[type='submit']",
        ".modal button[type='submit']",
    ):
        try:
            btn = page.query_selector(confirm_sel)
            if btn and btn.is_visible():
                btn.click()
                page.wait_for_timeout(1000)
                _log("Teardown", "Confirmed via generic selector")
                return True
        except Exception:
            continue

    # Text-based confirm discovery
    try:
        for btn in page.query_selector_all(".modal button, [role='dialog'] button, button"):
            if not btn.is_visible():
                continue
            text = (btn.text_content() or "").strip()
            if _CONFIRM_TEXT_RE.search(text):
                btn.click()
                page.wait_for_timeout(1000)
                _log("Teardown", f"Confirmed via text: '{text}'")
                return True
    except Exception:
        pass
    return False
