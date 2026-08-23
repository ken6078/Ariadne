"""ISP negative testing, adversarial analysis, generic form handler, post-submit."""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, TYPE_CHECKING
from urllib.parse import urljoin

from core.logging import _log, _think
from core.classifiers import (
    normalize_url as _normalize_url,
    form_fingerprint as _form_fingerprint,
    _SUCCESS_PHRASES,
)
from core.overlay import (
    dismiss_overlays as _dismiss_overlays,
    capture_dom_snapshot as _capture_dom_snapshot,
    compute_and_log_diff as _compute_and_log_diff,
    store_error_field_mappings as _store_error_field_mappings,
)
from agent_framework import (
    ActionCommand, DirectedGraph, FormField, NavigationEdge,
    Perception, PlanningNode, Resource, ResourcePool,
    StateNode,
)
from agent_framework.resource_injector import (
    GenericResourceInjector, ResourcePoolProvider, SyntheticDataGenerator,
)
from agent_framework.error_correction import (
    DOMSnapshot, DOMDiff, ErrorCorrectionEngine,
)
from agent_framework.interaction_tree import FormStateHash
from core.cot_rca import generate_cot_mutations, execute_cot_mutations
from core.browser_driver import DiffVerdict

if TYPE_CHECKING:
    from main import AgentContext


def _budget_check(ctx: 'AgentContext', label: str = "") -> None:
    """Thin wrapper — import from core.step_budget to avoid __main__ identity issue."""
    from core.step_budget import check_step_budget
    check_step_budget(ctx, label)


def _budget_pause(ctx: 'AgentContext') -> None:
    from core.step_budget import pause_step_budget
    pause_step_budget(ctx)


def _budget_resume(ctx: 'AgentContext') -> None:
    from core.step_budget import resume_step_budget
    resume_step_budget(ctx)

# Cross-module strategy imports
from strategies.form_ops import (
    _build_injector, _fill_form_fields, _submit_form,
    _seed_resources, _handle_file_inputs,
)
from strategies.recovery import (
    _error_correction_loop,
    _requires_bidirectional_confirmation,
    _verify_bidirectional,
)
from strategies.controls import _test_interactive_controls


# ---------------------------------------------------------------------------
# The Generic Form Handler — truly page-agnostic
# ---------------------------------------------------------------------------

_DUPLICATE_ERROR_RE = re.compile(
    r"(already exists|already in use|already registered|duplicate|already taken|has been taken)",
    re.IGNORECASE,
)
_NONBLOCKING_RUNTIME_WARNING_RE = re.compile(
    r"(ssl is not being used|configuration storage is not completely configured)",
    re.IGNORECASE,
)
_READ_ONLY_FORM_ROUTE_RE = re.compile(
    r"(?:^|[/_-])(find|search|filter|lookup|query)(?:$|[/_-])",
    re.IGNORECASE,
)
_MUTATING_FORM_ROUTE_RE = re.compile(
    r"(?:^|[/_-])(create|new|add|edit|invite|invitation|register|signup|request|booking|leave|settings?)(?:$|[/_-])",
    re.IGNORECASE,
)
_AUTH_OR_ERROR_DESTINATION_RE = re.compile(
    r"(?:^|[/_-])(login|signin|auth|unauthori[sz]ed|forbidden|error)(?:$|[/_-])",
    re.IGNORECASE,
)


def _compute_form_state_hash(p: Perception) -> str:
    """Compute a stable form-state hash from the current perception."""
    ff_dicts = [
        {"name": ff.selector, "id": getattr(ff, 'id_attr', ''),
         "placeholder": getattr(ff, 'placeholder', ''),
         "label": getattr(ff, 'label_text', ''),
         "field_type": ff.field_type}
        for ff in getattr(p, "form_fields", []) or []
    ]
    if not ff_dicts:
        return ""
    return FormStateHash.compute(ff_dicts).hash_value


def _has_duplicate_conflict_history(
    ctx: AgentContext,
    form_state_hash: str,
    *,
    payload_keys: Optional[List[str]] = None,
) -> bool:
    if not (ctx.enable_interaction_tree and form_state_hash):
        return False
    failures = ctx._interaction_tree.get_failures(form_state_hash)
    if not failures:
        return False
    key_filter = set(payload_keys or [])
    for failure in reversed(failures[-8:]):
        msg = str(failure.get("error_msg") or "")
        if not _DUPLICATE_ERROR_RE.search(msg):
            continue
        if not key_filter:
            return True
        input_values = failure.get("input_values") or {}
        if key_filter.intersection(str(k) for k in input_values.keys()):
            return True
    return False


def _is_duplicate_conflict_message(message: str) -> bool:
    return bool(_DUPLICATE_ERROR_RE.search(str(message or "")))


def _is_nonblocking_runtime_warning(message: str) -> bool:
    return bool(_NONBLOCKING_RUNTIME_WARNING_RE.search(str(message or "")))


def _is_safe_read_only_form_recovery(origin_p: Perception) -> bool:
    source_url = _normalize_url(getattr(origin_p, "url", "") or "")
    roles = {
        str(getattr(field, "semantic_role", "") or "").upper()
        for field in list(getattr(origin_p, "form_fields", []) or [])
        if str(getattr(field, "field_type", "") or "").lower()
        not in {"button", "submit", "hidden", "checkbox", "radio"}
    }
    known_roles = {role for role in roles if role != "UNKNOWN"}
    if known_roles and known_roles.issubset({"SEARCH_QUERY"}):
        return True
    return bool(_READ_ONLY_FORM_ROUTE_RE.search(source_url)) and not bool(
        _MUTATING_FORM_ROUTE_RE.search(source_url)
    )


def _mark_consumed_workflow_redirect(
    ctx: AgentContext,
    origin_url: str,
    destination_url: str,
    *,
    reason: str,
) -> bool:
    if _AUTH_OR_ERROR_DESTINATION_RE.search(_normalize_url(destination_url or "")):
        _log(
            "Memory",
            f"Keeping authentication/error redirect at {destination_url}; not replaying source form {origin_url}",
        )
        return False
    from main import _mark_completed_workflow_transition
    return _mark_completed_workflow_transition(
        ctx,
        origin_url,
        destination_url,
        reason=reason,
    )


def _recover_form_after_isp_redirect(
    ctx: AgentContext,
    origin_p: Perception,
    *,
    form_state_hash: str = "",
) -> tuple[bool, Optional[Dict[str, Any]], Optional[Perception]]:
    """Try to recover the original form after ISP caused a same-AUT redirect.

    Read-only query forms may be revisited safely after viewing their result.
    A non-query form redirect is a consumed workflow transition: returning to
    the source can repeat a create/update side effect and waste exploration.
    """
    target_url = _normalize_url(origin_p.url)
    try:
        current_state = ctx.runtime.browser.observe_state()
    except Exception:
        return (False, None, None)
    current_url = _normalize_url(str(current_state.get("url", "")))
    if current_url == target_url:
        current_p = ctx.perceptor.perceive(current_state)
        return (True, current_state, current_p)

    if not _is_safe_read_only_form_recovery(origin_p):
        current_p = ctx.perceptor.perceive(current_state)
        _page_type = getattr(current_p, "page_type", None)
        _page_type_name = getattr(_page_type, "name", str(_page_type or ""))
        if _page_type_name == "ERROR_PAGE":
            _log(
                "Memory",
                f"ISP redirected to error page {current_url}; not marking source form {origin_p.url} as completed",
            )
            return (False, current_state, current_p)
        _mark_consumed_workflow_redirect(
            ctx,
            origin_p.url,
            current_url,
            reason="isp_consumed_form",
        )
        _log(
            "Memory",
            f"ISP consumed write-like form into {current_url}; preserving destination and skipping valid replay",
        )
        return (False, current_state, current_p)

    _log(
        "Memory",
        f"ISP redirected to {current_url} — attempting return to {target_url} before skipping valid jump",
    )
    try:
        ctx.runtime.browser.execute(ActionCommand(
            goal_id="isp_recover_form",
            action_name="navigate",
            params={"url": origin_p.url},
        ))
        recovered_state = ctx.runtime.browser.observe_state()
        recovered_p = ctx.perceptor.perceive(recovered_state)
    except Exception as exc:
        _log("Memory", f"ISP form recovery failed: {exc}")
        return (False, None, None)

    recovered_url = _normalize_url(str(recovered_state.get("url", "")))
    recovered_hash = _compute_form_state_hash(recovered_p)
    same_form = (
        recovered_url == target_url
        or (form_state_hash and recovered_hash == form_state_hash)
        or (
            bool(getattr(recovered_p, "form_fields", []))
            and _form_fingerprint(recovered_p) == _form_fingerprint(origin_p)
        )
    )
    if same_form:
        _log("Memory", f"Recovered form after ISP redirect — continuing valid jump on {recovered_url}")
        return (True, recovered_state, recovered_p)

    _log(
        "Memory",
        f"ISP recovery landed on {recovered_url} without the original form — treating as consumed",
    )
    return (False, recovered_state, recovered_p)


def _handle_stuck_form_submit(ctx: AgentContext, p: Perception, state: Dict[str, Any]) -> str:
    """Forced lightweight fill+submit pass for repeated form states."""
    from main import _log_plan

    current_hash = ctx.last_state_hash
    overlay: Dict[str, str] = {}
    form_state_hash = ""

    if ctx.enable_interaction_tree:
        form_state_hash = _compute_form_state_hash(p)
        _log("StuckForm", f"FormStateHash={form_state_hash} targeted submit path")

    if ctx.enable_graph_memory and current_hash and not _has_duplicate_conflict_history(ctx, form_state_hash):
        site_map: DirectedGraph = ctx.runtime.site_map
        historical = site_map.lookup_payload(current_hash)
        if historical:
            overlay = historical
            _log("StuckForm", f"Reusing historical payload keys: {sorted(historical.keys())}")

    _seed_resources(ctx)
    ctx.plan = [
        PlanningNode(
            goal="stuck_form_recovery_fill",
            pre_conditions=["FORM_REVISITED"],
            post_conditions=["FORM_FILLED"],
            motivation=f"Repeated form state on {p.url} — retry targeted fill",
        ),
        PlanningNode(
            goal="stuck_form_recovery_submit",
            pre_conditions=["FORM_FILLED"],
            post_conditions=["SUBMITTED"],
            motivation="Prefer one explicit save attempt over more local exploration",
        ),
    ]
    _log_plan(ctx)

    ctx._pre_submit_snapshot = _capture_dom_snapshot(ctx)
    if _handle_gadael_account_request_form(ctx, p):
        ctx._last_fill_payload = {"gadael_account_request_recipe": "1"}
        ctx._last_fill_hash = current_hash
        ctx._last_form_state_hash = form_state_hash
        return "CONTINUE"
    injector = _build_injector(ctx, overlay=overlay)
    ctx._fill_navigated = False
    _budget_check(ctx, "before stuck_form_fill")
    payload = _fill_form_fields(ctx, state, injector)

    if ctx._fill_navigated:
        _log("StuckForm", "Fill triggered navigation — skipping explicit submit")
    else:
        _budget_check(ctx, "before stuck_form_submit")
        submit_ok = _submit_form(ctx, state)
        if not submit_ok:
            _log("StuckForm", f"Explicit submit could not be completed on {p.url}")
            _cooldown_exhausted_stuck_form(ctx, p, reason="stuck_form_submit_failed")

    ctx._last_fill_payload = payload
    ctx._last_fill_hash = current_hash
    ctx._last_form_state_hash = form_state_hash
    return "CONTINUE"


def _cooldown_exhausted_stuck_form(ctx: AgentContext, p: Perception, *, reason: str) -> None:
    """Suppress a form family after the configured forced-submit attempts fail."""
    try:
        from aiguide_standalone.main import (
            _set_actionability_route_cooldown,
            _set_similarity_route_cooldown,
            _set_workflow_replay_cooldown,
            _stuck_form_state_signature,
        )
    except Exception:
        try:
            from main import (
                _set_actionability_route_cooldown,
                _set_similarity_route_cooldown,
                _set_workflow_replay_cooldown,
                _stuck_form_state_signature,
            )
        except Exception:
            return

    try:
        sig = _stuck_form_state_signature(ctx, p)
    except Exception:
        sig = ""
    attempts = int(getattr(ctx, "_stuck_form_submit_attempts", {}).get(sig, 0) or 0) if sig else 0
    max_attempts = int(getattr(ctx, "_STUCK_FORM_MAX_SUBMIT_ATTEMPTS", 2) or 2)
    if attempts < max_attempts:
        return

    url = _normalize_url(getattr(p, "url", "") or "")
    if not url:
        return
    base_cooldown = max(
        24,
        int(getattr(ctx, "_workflow_opportunity_no_gain_cooldown_steps", 40) or 40),
    )
    # Escalate on repeated exhaustion of the SAME form family: a flat cooldown just
    # expires and the agent navigates right back (parabank re-hit findtrans 500+ times,
    # each a ~10s submit). Back off geometrically so a form that keeps failing — even
    # after LLM value escalation — gets progressively abandoned.
    exhaust_counts = getattr(ctx, "_stuck_form_exhaust_count", None)
    if not isinstance(exhaust_counts, dict):
        ctx._stuck_form_exhaust_count = {}
        exhaust_counts = ctx._stuck_form_exhaust_count
    repeat = int(exhaust_counts.get(url, 0) or 0) + 1
    exhaust_counts[url] = repeat
    cooldown_steps = base_cooldown * min(repeat, 8)
    _set_actionability_route_cooldown(ctx, url, reason=reason, score=-4, steps=cooldown_steps)
    _set_similarity_route_cooldown(
        ctx,
        url,
        reason=reason,
        similarity_score=1.0,
        consecutive_similar=max_attempts,
        steps=cooldown_steps,
    )
    _set_workflow_replay_cooldown(ctx, url, reason=reason, current_url=url, steps=cooldown_steps)
    try:
        raw_url = str(getattr(p, "url", "") or "")
        visited = getattr(ctx, "_visited_links", set())
        visited.discard(url)
        visited.discard(raw_url)
        if "/#/" in raw_url:
            visited.discard(raw_url.replace("/#/", "#/", 1))
        if "#/" in url and "/#/" not in url:
            visited.discard(url.replace("#/", "/#/", 1))
    except Exception:
        pass
    _log(
        "StuckForm",
        f"Cooldown exhausted form family after {attempts}/{max_attempts} failed submit attempts: {url}",
    )


def _aut_specific_recipes_enabled() -> bool:
    """AUT-named recipes are OFF by default.

    Hand-written per-application recipes measure the author's knowledge of that
    application, not the agent's ability to explore an unfamiliar one, so any
    coverage they produce is not comparable to a general-purpose baseline. The
    generic replacement for this particular recipe is `graphic_region_select`
    in strategies/exploration.py, which reaches selectable graphic grids
    (timelines, calendars, gantt charts) structurally and names no AUT.

    Set ENABLE_AUT_SPECIFIC_RECIPES=1 only to measure the gap between the
    generic path and a hand-written one; never for a reported baseline.
    """
    return str(os.environ.get("ENABLE_AUT_SPECIFIC_RECIPES", "0")).strip().lower() in {"1", "true", "yes", "on"}


def _handle_gadael_account_request_form(ctx: AgentContext, p: Perception) -> bool:
    """Complete Gadael's account request wizard with its real field names.

    DISABLED BY DEFAULT — see _aut_specific_recipes_enabled(). Kept only as the
    measurable upper bound for the ablation that separates "the environment was
    fixed" from "a human wrote the interaction down".

    This is a domain recipe, not a coverage shortcut: it uses visible controls
    on the current page and records normal interactions, but avoids LLM guesses
    such as requestType/startDate that do not exist in Gadael's Angular form.
    """
    if not _aut_specific_recipes_enabled():
        return False
    if getattr(ctx, "aut_name", "") != "gadael":
        return False
    url = str(getattr(p, "url", "") or "")
    if "#/account/requests/absence-edit" not in url:
        return False
    page = getattr(ctx.runtime.browser, "page", None)
    if page is None:
        return False

    try:
        _log("GadaelRecipe", "Completing account absence request form")
        # The two date fields are AngularStrap bs-datepickers: their ng-model is a
        # Date object. A plain text fill sets the DOM .value but NOT the model, so
        # the 'Continue' button stays ng-disabled and the wizard never advances
        # (absence-edit was reached 150x/run without ever submitting). Set the model
        # through the framework instead. Hour fields are ordinary text inputs.
        hour_values = {
            "#absenceBeginHour": "09:00",
            "#absenceEndHour": "17:00",
        }
        for selector, value in hour_values.items():
            try:
                el = page.query_selector(selector)
                if el and el.is_visible():
                    page.fill(selector, value)
                    if ctx.last_state_hash:
                        ctx.runtime.site_map.mark_element_interacted(ctx.last_state_hash, selector)
            except Exception:
                continue

        # Set both datepicker ng-models to real Date objects. Dates must be in the
        # FUTURE relative to the server clock and land on working days, or Gadael
        # rejects the request ('no working periods' / past date). Compute the next
        # Monday at least two weeks out, through Wednesday (all business days).
        date_set = 0
        try:
            date_set = int(page.evaluate(
                """() => {
  if (!window.angular) return 0;
  let $p;
  try { $p = angular.element(document).injector().get('$parse'); } catch (e) { return 0; }
  let b = new Date(Date.now() + 14 * 864e5);
  while (b.getDay() !== 1) { b = new Date(b.getTime() + 864e5); }  // roll to Monday
  b.setHours(9, 0, 0, 0);
  const e = new Date(b.getTime() + 2 * 864e5);  // Wednesday same week
  e.setHours(17, 0, 0, 0);
  const specs = [['#adbsenceBeginDate', b], ['#adbsenceEndDate', e]];
  let n = 0;
  specs.forEach(function (s) {
    const el = document.querySelector(s[0]);
    if (!el) return;
    const expr = el.getAttribute('ng-model');
    const sc = angular.element(el).scope();
    if (!expr || !sc) return;
    sc.$apply(function () { $p(expr).assign(sc, s[1]); });
    n++;
  });
  return n;
}"""
            ) or 0)
            if date_set and ctx.last_state_hash:
                for selector in ("#adbsenceBeginDate", "#adbsenceEndDate"):
                    ctx.runtime.site_map.mark_element_interacted(ctx.last_state_hash, selector)
        except Exception as exc:
            _log("GadaelRecipe", f"datepicker ng-model set failed: {exc}")
        _log("GadaelRecipe", f"datepicker ng-model set on {date_set} field(s)")

        # Select the actual working periods on the teleperiod timeline.
        #
        # The four date/hour inputs only set selection.begin/end, i.e. the
        # timeline's VIEW RANGE. The request's periods (selection.periods ->
        # request.events, which saveAbsence() reads) are produced solely by the
        # <tp-period-picker> D3 widget: each `rect.workingtime-item` binds
        # `click: selection.setDate(getPointerDate(this))`, so the first click
        # sets the period start and the second the end. There is no form control
        # for this, which is why the wizard was reached ~150x/run and never
        # submitted -- without periods, createDistribution() throws on
        # `periods.length` and nothing is ever POSTed.
        #
        # Previously this block clicked `table tbody button`, believing those
        # were entitlement rows. At this point in the flow they are the
        # AngularStrap TIMEPICKER's hour/minute buttons, so it clicked an hour
        # (and silently rewrote the end time), never a leave right.
        periods = 0
        try:
            items = page.evaluate(
                """() => [...document.querySelectorAll('rect.workingtime.workingtime-item')]
                    .map(r => { const b = r.getBoundingClientRect();
                                return {x: b.x, y: b.y, w: b.width, h: b.height}; })
                    .filter(o => o.h > 10 && o.w > 0)
                    .sort((a, b) => a.x - b.x)"""
            ) or []
            if len(items) >= 2:
                first, last = items[0], items[min(2, len(items) - 1)]
                # Click near the top of the first block (period start) and near
                # the bottom of a later block (period end); y position selects
                # the hour within the day.
                page.mouse.click(first["x"] + first["w"] / 2, first["y"] + 4)
                page.wait_for_timeout(900)
                page.mouse.click(last["x"] + last["w"] / 2, last["y"] + last["h"] - 4)
                page.wait_for_timeout(1200)
                periods = int(page.evaluate(
                    """() => {
  for (const c of document.querySelectorAll('#adbsenceBeginDate,tp-period-picker,[tp-teleperiod],button')) {
    try { const s = angular.element(c).scope();
          if (s && s.selection && s.selection.periods) return s.selection.periods.length; } catch (e) {}
  }
  return 0;
}"""
                ) or 0)
                if ctx.last_state_hash:
                    ctx.runtime.site_map.mark_element_interacted(
                        ctx.last_state_hash, "rect.workingtime-item"
                    )
        except Exception as exc:
            _log("GadaelRecipe", f"timeline period selection failed: {exc}")
        _log("GadaelRecipe", f"timeline periods selected: {periods}")
        if not periods:
            # Without periods the wizard cannot produce a request; stop here so
            # the step registers as a failure and the repair strategies engage.
            return False

        clicked = False
        for selector in (
            "button:has-text('Continue')",
            "button:has-text('Next')",
            "button:has-text('Submit')",
            "button[type='submit']",
        ):
            try:
                btn = page.query_selector(selector)
                if btn and btn.is_visible():
                    btn.click()
                    clicked = True
                    if ctx.last_state_hash:
                        ctx.runtime.site_map.mark_element_interacted(ctx.last_state_hash, selector)
                    break
            except Exception:
                continue
        if not clicked:
            return False
        # Angular SPA never reaches networkidle; a short settle is enough for the
        # digest that swaps step 1 (dates) for step 2 (the confirmation summary).
        try:
            page.wait_for_timeout(800)
        except Exception:
            pass

        # Step 2 is the vacation-request summary: a 'Save' button commits the
        # request and drives the server-side rights / distribution / consumption
        # logic. The recipe must click Save itself — left to the generic agent it
        # clicked 'Cancel' first and abandoned the request. Never click Cancel.
        #
        # Do NOT touch the quantity inputs: initializeDistribution() has already
        # auto-distributed the selected duration across the rights, and writing
        # our own number makes the total mismatch, flipping distribution.completed
        # back to false and re-disabling Save.
        try:
            for selector in ("button:has-text('Save')", "button:has-text('Confirm')"):
                btn = page.query_selector(selector)
                if btn and btn.is_visible():
                    if btn.is_disabled():
                        _log("GadaelRecipe", f"{selector} is disabled (distribution incomplete)")
                        return False
                    btn.click()
                    if ctx.last_state_hash:
                        ctx.runtime.site_map.mark_element_interacted(ctx.last_state_hash, selector)
                    break
            else:
                _log("GadaelRecipe", "no visible Save button on the summary step")
                return False
        except Exception as exc:
            _log("GadaelRecipe", f"absence request save step failed: {exc}")
            return False

        # Verify the request was actually created instead of assuming it. The
        # old code logged "Committed" and returned True the moment the click did
        # not raise; because the recipe then reported success, `stall` stayed 0
        # and every repair path (WidgetTeacher, LLM rescue, supervisor) stayed
        # silent while the request had in fact never been POSTed. A successful
        # save leaves the wizard for the request list.
        try:
            page.wait_for_function(
                "() => !location.hash.includes('absence-edit')", timeout=8000
            )
        except Exception:
            _log("GadaelRecipe", "Save clicked but the wizard did not commit (no request created)")
            return False
        _log("GadaelRecipe", "Committed absence request (verified: left the wizard)")
        return True
    except Exception as exc:
        _log("GadaelRecipe", f"Account absence request recipe failed: {exc}")
        return False

# ---------------------------------------------------------------------------
# ISP validation error detection (_SUCCESS_PHRASES → core/classifiers.py)
# ---------------------------------------------------------------------------


def _detect_validation_error(ctx: AgentContext) -> Optional[str]:
    """After a form submit, detect validation errors or alerts.

    Returns the error message if found, None otherwise.
    Only matches actual error indicators — explicitly excludes success/info alerts.
    """
    post_state = ctx.runtime.browser.observe_state()
    post_p = ctx.perceptor.perceive(post_state)

    # Check perception error signals
    if post_p.error_signals:
        msg = post_p.error_signals[0].message.lower()
        if not any(s in msg for s in _SUCCESS_PHRASES):
            return post_p.error_signals[0].message

    # Check via Playwright for actual error DOM elements (strict selectors)
    browser = ctx.runtime.browser
    if hasattr(browser, 'page'):
        page = browser.page
        try:
            # Error indicators: CSS framework patterns + HTML5/ARIA standards
            alert_el = page.query_selector(
                ".alert-danger, .has-error, .is-invalid, "
                ".validation-summary-errors, .invalid-feedback:visible, "
                "[aria-invalid='true'], [role='alert'], "
                ".text-danger, .text-error, .validation-error, "
                ".field-error, .form-error, .error-message, "
                ".flash-error, .flash-danger, .errors"
            )
            if alert_el:
                text = (alert_el.text_content() or "").strip()[:120].lower()
                # Exclude success messages that might appear in error-styled containers
                if text and not any(s in text for s in _SUCCESS_PHRASES):
                    return text
        except Exception:
            pass

    return None


def _isp_fill_and_submit(
    ctx: AgentContext,
    state: Dict[str, Any],
    combo: Dict[str, str],
    p: Perception,
) -> tuple[bool, Optional[str]]:
    """Fill the form with a specific ISP combination and submit.

    Returns (got_error, error_message).
    Uses DOM diff to precisely identify new .is-invalid / aria-invalid / error text.
    """
    from main import _submit_form
    _budget_check(ctx, "ISP fill+submit")
    # DOM snapshot BEFORE fill+submit
    pre_snapshot = _capture_dom_snapshot(ctx)

    pairs: List[Dict[str, str]] = []
    filled_selectors: set[str] = set()

    for ff in p.form_fields:
        if ff.selector in filled_selectors:
            continue
        if ff.field_type in ("button", "submit", "hidden", "checkbox", "radio"):
            continue
        if ff.semantic_role == "UNKNOWN":
            continue
        if ff.semantic_role == "SEARCH_QUERY":
            continue
        value = combo.get(ff.semantic_role, "")
        if not value:
            continue
        pair: Dict[str, str] = {"selector": ff.selector, "value": value}
        if ff.field_type == "select":
            pair["type"] = "select"
        pairs.append(pair)
        filled_selectors.add(ff.selector)
        _log("Action", f"fill {ff.semantic_role} -> {ff.selector}")

    _isp_fill_navigated = False
    if pairs:
        # Input-awareness: snapshot before ISP fill
        _loop_ctx = getattr(ctx, '_loop_ctx', None)
        _sd = _loop_ctx.snapshot_driver if _loop_ctx else None
        _snap_before = None
        if _sd:
            try:
                _snap_before = _sd.take_snapshot()
            except Exception:
                _sd = None

        ctx.runtime.browser.execute(ActionCommand(
            goal_id="isp_fill", action_name="fill_many", params={"pairs": pairs},
        ))

        # Track last filled selector for P40-Auto form-context submit
        ctx._last_filled_selector = pairs[-1]["selector"]

        # Input-awareness: analyse ISP fill diff
        if _sd and _snap_before:
            try:
                _sd._settle_input(_sd._get_page())
                _snap_after = _sd.take_snapshot()
                _fill_diff = _sd._analyse_input_diff(_snap_before, _snap_after)
                if _fill_diff.verdict == DiffVerdict.INPUT_ERROR:
                    _log("InputAware", f"ISP fill validation error: {_fill_diff.diff_text[:200]}")
                elif _fill_diff.verdict == DiffVerdict.SUCCESS_NAVIGATED:
                    _isp_fill_navigated = True
            except Exception:
                pass

    # Submit (skip if fill already caused navigation)
    if not _isp_fill_navigated:
        _submit_form(ctx, state)

    # Dismiss any lingering overlays after ISP submit
    _dismiss_overlays(ctx)

    # DOM snapshot AFTER submit — detect new errors via diff
    post_snapshot = _capture_dom_snapshot(ctx)

    if pre_snapshot and post_snapshot:
        diff = _compute_and_log_diff(ctx, pre_snapshot, post_snapshot)
        if diff.has_new_errors:
            error_msg = (diff.new_error_texts[0] if diff.new_error_texts
                         else "Validation error (DOM diff)")
            # Store error-field mappings in site_map
            _store_error_field_mappings(ctx, diff.new_error_texts, p)
            return (True, error_msg)
        elif diff.is_success:
            return (False, None)

    # Fallback: use legacy detection
    error_msg = _detect_validation_error(ctx)
    return (error_msg is not None, error_msg)


# ---------------------------------------------------------------------------
# _handle_generic_form — extracted helpers
# ---------------------------------------------------------------------------

def _try_replay(
    ctx: AgentContext, state: Dict[str, Any],
    site_map: DirectedGraph, current_hash: Optional[str],
    state_node: Any,
    *,
    form_state_hash: str = "",
) -> Optional[str]:
    """Try FAST REPLAY or SEMANTIC SIMILARITY REPLAY.

    Returns "CONTINUE" if replay succeeded, None otherwise.
    """
    from main import _build_injector, _submit_form, _fill_form_fields
    # FAST REPLAY: COMPLETED_STABLE nodes skip testing, reuse historical payload
    if state_node and state_node.is_completed_stable:
        if _has_duplicate_conflict_history(ctx, form_state_hash):
            _log("Replay", f"Skipping fast replay for {current_hash[:8]} due to duplicate-conflict history")
            return None
        _log("Replay", f"Node {current_hash[:8]} is COMPLETED_STABLE — reusing historical success payload")
        overlay = site_map.lookup_payload(current_hash) if current_hash else None
        if overlay:
            _log("Replay", f"Fast-jumping with payload: {sorted(overlay.keys())}")
            injector = _build_injector(ctx, overlay=overlay)
            ctx._fill_navigated = False
            payload = _fill_form_fields(ctx, state, injector)
            if not ctx._fill_navigated:
                _submit_form(ctx, state)
            ctx._last_fill_payload = payload
            ctx._last_fill_hash = current_hash
            ctx._last_form_state_hash = form_state_hash
            return "CONTINUE"
        _log("Replay", "No historical payload found — falling through to normal flow")

    # SEMANTIC SIMILARITY REPLAY: find structurally similar COMPLETED_STABLE node
    if current_hash and state_node and not state_node.is_completed_stable:
        if _has_duplicate_conflict_history(ctx, form_state_hash):
            _log("Similarity", f"Skipping similarity replay for {current_hash[:8]} due to duplicate-conflict history")
            return None
        similar_hash = site_map.find_similar_completed_state(current_hash)
        if similar_hash:
            similar_payload = site_map.lookup_payload(similar_hash)
            if similar_payload:
                _log("Similarity", f"Node {current_hash[:8]} structurally similar to COMPLETED_STABLE {similar_hash[:8]}")
                _log("Similarity", f"Replaying payload: {sorted(similar_payload.keys())}")
                injector = _build_injector(ctx, overlay=similar_payload)
                ctx._fill_navigated = False
                payload = _fill_form_fields(ctx, state, injector)
                if not ctx._fill_navigated:
                    _submit_form(ctx, state)
                ctx._last_fill_payload = payload
                ctx._last_fill_hash = current_hash
                ctx._last_form_state_hash = form_state_hash
                return "CONTINUE"
    return None


def _run_isp_negative_testing(
    ctx: AgentContext, p: Perception,
    roles_list: List[str], field_types: Dict[str, str],
    current_hash: Optional[str], state_node: Any,
    site_map: DirectedGraph, isp_key: str,
    state: Optional[Dict[str, Any]] = None,
) -> bool:
    """ISP negative testing with Intelligent Input Pruning.

    Tests invalid combinations and records results to the graph.
    Returns True if the form was consumed (URL changed permanently).
    """
    from main import _track_coverage, _shutdown_requested
    combos = ctx.generator.get_invalid_combinations(
        roles_list, max_combinations=4, field_types=field_types,
    )
    # --- LLM-assisted ISP augmentation: detect business-logic targets and
    #     request adversarial combos tailored to those targets.
    #     Also consult the LLM ISP catalog (read-only) for pre-planned categories.
    from main import _record_family_value_event

    try:
        loop_ctx = getattr(ctx, '_loop_ctx', None)
        llm = getattr(loop_ctx, 'llm_service', None) if loop_ctx else None

        # Read-only: consult LLM ISP catalog for pre-planned categories on this URL
        catalog_bl: List[str] = []
        isp_planner = getattr(ctx, '_isp_planner', None)
        if isp_planner:
            catalog_bl = isp_planner.get_categories_for_url(p.url)
            if catalog_bl:
                _log('LLM-ISP', f'Catalog reference for {p.url}: {catalog_bl}')

        if llm and getattr(llm, '_backend', None):
            # Build simple field descriptors for the LLM
            fields_for_llm: List[Dict[str, str]] = []
            visible_text = ""
            sd = getattr(loop_ctx, 'snapshot_driver', None) if loop_ctx else None
            if sd:
                try:
                    snap = sd.take_snapshot()
                    visible_text = getattr(snap, 'text_content', '')[:1500]
                except Exception:
                    visible_text = ""
            for ff in p.form_fields:
                if ff.semantic_role == "SEARCH_QUERY":
                    continue
                fields_for_llm.append({
                    'selector': ff.selector or '',
                    'semantic_role': ff.semantic_role or ff.name or '',
                    'html_type': ff.field_type or '',
                    'label_text': ff.name or '',
                    'placeholder': getattr(ff, 'placeholder', ''),
                })
            _page_title = str((state or {}).get('title', ''))
            _budget_pause(ctx)
            bl_targets = llm.detect_business_logic(fields_for_llm, page_url=p.url, page_title=_page_title, visible_text=visible_text)
            _budget_resume(ctx)
            # Merge catalog categories as reference (add any the LLM missed)
            if catalog_bl:
                merged = set(bl_targets)
                for cat in catalog_bl:
                    if cat not in merged:
                        bl_targets.append(cat)
                        merged.add(cat)
                if len(bl_targets) > len(set(bl_targets) - set(catalog_bl)):
                    _log('LLM-ISP', f'Merged targets (LLM + catalog): {bl_targets}')
            if bl_targets:
                _log('LLM-ISP', f'Detected business-logic targets: {bl_targets}')
                _record_family_value_event(ctx, p.url, "business_targets_found", max(1, len(bl_targets)))
                _budget_pause(ctx)
                adv_combos = llm.generate_adversarial_combos(fields_for_llm, bl_targets, page_url=p.url, page_title=_page_title)
                _budget_resume(ctx)
                if adv_combos:
                    _log('LLM-ISP', f'LLM produced {len(adv_combos)} adversarial combo(s) — prioritising')
                    # Prepend LLM combos so they get tried first
                    for ac in reversed(adv_combos):
                        combos.insert(0, dict(ac))
            else:
                _record_family_value_event(ctx, p.url, "no_business_targets")
    except Exception as e:
        _log('LLM-ISP', f'LLM ISP generation failed: {e}')
    if not combos:
        return False

    # Log ranking summary
    high_roles = [r for r in roles_list if ctx.generator.classify_field(r, field_types.get(r, "")) == "high"]
    low_roles = [r for r in roles_list if ctx.generator.classify_field(r, field_types.get(r, "")) == "low"]
    if high_roles:
        _log("ISP-Logic", f"HIGH_POTENTIAL fields: {high_roles} → full ISP combos")
    if low_roles:
        _log("ISP-Basic", f"LOW_POTENTIAL fields: {low_roles} → basic edge cases only")

    _log("ISP-Logic", f"Starting negative testing on {len(combos)} combination(s) for roles {roles_list}")
    negative_results: List[Dict[str, Any]] = []
    skipped_dedup = 0
    _consecutive_no_error = 0
    _ISP_EARLY_EXIT_THRESHOLD = 3  # abort if N consecutive combos detect no validation error

    for i, combo in enumerate(combos, 1):
        _budget_check(ctx, f"ISP combo #{i}")
        if _shutdown_requested:
            _log("ISP-Logic", "Shutdown requested — aborting negative testing")
            break
        if _consecutive_no_error >= _ISP_EARLY_EXIT_THRESHOLD:
            _log("ISP-Logic",
                 f"Early exit — {_consecutive_no_error} consecutive combos detected no validation error; "
                 f"skipping remaining {len(combos) - i + 1} combo(s) (form likely uses JS-based validation)")
            break
        tier = combo.pop("_isp_tier", "logic")
        tag = "ISP-Logic" if tier == "logic" else "ISP-Basic"
        combo_summary = {k: v[:30] for k, v in combo.items()}
        _log(tag, f"Testing combination #{i} {combo_summary}...")

        current_state = ctx.runtime.browser.observe_state()
        current_p = ctx.perceptor.perceive(current_state)

        current_url = _normalize_url(str(current_state.get("url", "")))
        target_url = _normalize_url(p.url)
        if current_url != target_url:
            # Form was consumed (e.g. registration succeeded) — stop testing
            _log(tag, f"Form consumed — URL changed to {current_url} (was {target_url}), stopping ISP")
            break

        got_error, error_msg = _isp_fill_and_submit(ctx, current_state, combo, current_p)

        if got_error:
            _consecutive_no_error = 0  # reset early-exit counter
            invalidated_role = _find_invalidated_role(combo, ctx.generator, roles_list)
            if state_node and invalidated_role and error_msg:
                if state_node.has_seen_error(invalidated_role, error_msg):
                    _log(tag, f"#{i} SKIPPED (dedup) — same error already seen for {invalidated_role}")
                    skipped_dedup += 1
                    continue
                state_node.record_error(invalidated_role, error_msg)

            _log(tag, f"#{i} PASSED — validation error: '{error_msg}'")
            negative_results.append({
                "combo": combo_summary, "error": error_msg,
                "success": True, "tier": tier,
            })
            # Record to data recorder with LLM ISP source tag
            _isp_source = "llm_isp" if tier == "llm" else "isp"
            ctx._data_recorder.record_form_test_case(
                form_state_hash=current_hash or "",
                url=p.url,
                input_values=combo,
                result="validation_error",
                error_msg=error_msg,
                source=_isp_source,
            )
            if current_hash:
                edge = NavigationEdge(
                    action_type=f"isp_{tier}",
                    target_locator=f"ISP_{tier}_{i}",
                    interaction_payload=combo,
                )
                site_map.add_transition(current_hash, current_hash, edge)
        else:
            _consecutive_no_error += 1
            _log(tag, f"#{i} — no validation error detected (unexpected accept) [{_consecutive_no_error}/{_ISP_EARLY_EXIT_THRESHOLD}]")
            negative_results.append({
                "combo": combo_summary, "error": None,
                "success": False, "tier": tier,
            })
            _isp_source = "llm_isp" if tier == "llm" else "isp"
            ctx._data_recorder.record_form_test_case(
                form_state_hash=current_hash or "",
                url=p.url,
                input_values=combo,
                result="no_change",
                source=_isp_source,
            )

        _track_coverage(ctx, ctx.runtime.browser.observe_state())

    # Update ISP density on StateNode
    if state_node:
        state_node.isp_combos_tested += len(negative_results) + skipped_dedup
        state_node.isp_errors_caught += sum(1 for r in negative_results if r["success"])
        state_node.individual_isp_complete = True
        _log("Saturation", f"Individual ISP complete for node {current_hash[:8] if current_hash else '?'}")

    ctx._isp_tested_states.add(isp_key)
    ctx._isp_negative_results[isp_key] = negative_results
    passed = sum(1 for r in negative_results if r["success"])
    _log("ISP-Logic", f"Negative testing complete: {passed}/{len(negative_results)} caught, {skipped_dedup} skipped (dedup)")

    # Check if the form was consumed (URL changed permanently)
    try:
        post_url = _normalize_url(str(ctx.runtime.browser.observe_state().get("url", "")))
    except Exception:
        return True  # browser closed → treat as consumed
    return post_url != _normalize_url(p.url)


def _handle_generic_form(ctx: AgentContext, p: Perception, state: Dict[str, Any]) -> str:
    """Handle ANY page with form fields — Intelligent Input Pruning strategy.

    Upgrades:
    - Saturation Tracking: nodes marked COMPLETED_STABLE after all phases done
    - Fast Replay: COMPLETED_STABLE nodes skip ISP, reuse historical payload
    - Layered Causal Inference: 3-stage protocol for inter-field constraint testing
    - Heuristic Ranking: HIGH_POTENTIAL fields get full ISP, LOW_POTENTIAL basic
    - Error Deduplication: skip already-seen field+error combos
    - [ISP-Basic] / [ISP-Logic] / [Saturation] / [Replay] / [Causal-Stage-*] tags
    """
    from main import _log_plan, _track_coverage, _shutdown_requested, _page_has_submit_intent
    site_map: DirectedGraph = ctx.runtime.site_map
    current_hash = ctx.last_state_hash

    # Determine which roles the form needs
    roles_present = {ff.semantic_role for ff in p.form_fields
                     if ff.field_type not in ("button", "submit", "hidden", "checkbox", "radio")
                     and ff.semantic_role != "UNKNOWN"
                     and ff.semantic_role != "SEARCH_QUERY"}
    _think(f"Form detected. Roles: {sorted(roles_present)}")

    # --- Compute FormStateHash for InteractionTree ---
    form_state_hash = ""
    if ctx.enable_interaction_tree:
        form_state_hash = _compute_form_state_hash(p)
        _log("InterTree", f"FormStateHash={form_state_hash} fields={len(p.form_fields)}")

    # P5: POST Route Awareness — detect form method and action
    raw_html = str(state.get("html") or "")
    post_match = re.search(
        r'<form[^>]*\bmethod=["\']?post["\']?[^>]*\baction=["\']?([^"\'>\s]+)',
        raw_html, re.IGNORECASE,
    ) or re.search(
        r'<form[^>]*\baction=["\']?([^"\'>\s]+)[^>]*\bmethod=["\']?post',
        raw_html, re.IGNORECASE,
    )
    if post_match:
        post_route = post_match.group(1)
        info_gain = len(roles_present)  # more fields → higher information gain
        _log("P5-POST", f"Detected POST route: {post_route} | fields={info_gain} | info_gain=HIGH" if info_gain >= 3 else f"Detected POST route: {post_route} | fields={info_gain} | info_gain=LOW")

    # Build field_type mapping for heuristic ranking
    field_types: Dict[str, str] = {}
    for ff in p.form_fields:
        if ff.semantic_role not in ("UNKNOWN", "SEARCH_QUERY") and ff.semantic_role not in field_types:
            field_types[ff.semantic_role] = ff.field_type

    # Get the StateNode for saturation + dedup
    state_node = site_map.states.get(current_hash) if current_hash else None

    # ===================================================================
    # FAST REPLAY / SEMANTIC SIMILARITY — extracted to _try_replay()
    # ===================================================================
    # --- Replay: skip if graph memory disabled ---
    replay_result = None
    if ctx.enable_graph_memory:
        replay_result = _try_replay(
            ctx,
            state,
            site_map,
            current_hash,
            state_node,
            form_state_hash=form_state_hash,
        )
    if replay_result:
        return replay_result

    # --- Step 1: Check graph memory ---
    overlay: Dict[str, str] = {}
    if ctx.enable_graph_memory and current_hash:
        historical = site_map.lookup_payload(current_hash)
        if historical:
            if _has_duplicate_conflict_history(ctx, form_state_hash, payload_keys=sorted(historical.keys())):
                _log(
                    "Memory",
                    f"Skipping historical payload replay on {p.url} due to duplicate-conflict failure history",
                )
            else:
                _log("Memory", f"Found historical success path in DirectedGraph, reusing payload for {sorted(historical.keys())}")
                overlay = historical

    # --- Step 2: Seed ResourcePool if not already ---
    _seed_resources(ctx)

    # --- Step 3: ISP negative testing with Intelligent Input Pruning ---
    roles_list = sorted(roles_present)
    isp_key = current_hash or _normalize_url(p.url)

    if ctx.enable_isp and not overlay and isp_key not in ctx._isp_tested_states and roles_list:
        _budget_check(ctx, "before ISP negative testing")
        form_consumed = _run_isp_negative_testing(
            ctx, p, roles_list, field_types, current_hash,
            state_node, site_map, isp_key, state=state,
        )

        if form_consumed:
            recovered, recovered_state, recovered_p = _recover_form_after_isp_redirect(
                ctx, p, form_state_hash=form_state_hash,
            )
            if not recovered:
                _log("Memory", "Form consumed during ISP — skipping valid jump")
                return "CONTINUE"
            state = recovered_state or state
            p = recovered_p or p

        _log("Memory", "All negative cases tested, proceeding to valid jump.")

        # Dismiss any lingering overlays from ISP testing
        _dismiss_overlays(ctx)

        # Navigate back for valid submission
        current_state = ctx.runtime.browser.observe_state()
        current_url = _normalize_url(str(current_state.get("url", "")))
        target_url = _normalize_url(p.url)
        if current_url != target_url:
            ctx.runtime.browser.execute(ActionCommand(
                goal_id="isp_return", action_name="navigate",
                params={"url": p.url},
            ))
        state = ctx.runtime.browser.observe_state()
        p = ctx.perceptor.perceive(state)

    # --- Step 4: Build plan for valid submission ---
    ctx.plan = [
        PlanningNode(
            goal="fill_form",
            pre_conditions=list(roles_present),
            post_conditions=["FORM_FILLED"],
            motivation=f"Form with roles {sorted(roles_present)} — valid submission",
        ),
        PlanningNode(
            goal="submit_form",
            pre_conditions=["FORM_FILLED"],
            post_conditions=["SUBMITTED"],
            motivation="Submit form with valid data",
        ),
    ]
    _log_plan(ctx)

    # --- Step 5: Fill + Submit with valid data ---
    # Capture DOM snapshot BEFORE submit for diff analysis (P33)
    ctx._pre_submit_snapshot = _capture_dom_snapshot(ctx)

    if _handle_gadael_account_request_form(ctx, p):
        ctx._last_fill_payload = {"gadael_account_request_recipe": "1"}
        ctx._last_fill_hash = current_hash
        ctx._last_form_state_hash = form_state_hash
        return "CONTINUE"

    injector = _build_injector(ctx, overlay=overlay)
    ctx._fill_navigated = False
    _budget_check(ctx, "before fill_form_fields")
    payload = _fill_form_fields(ctx, state, injector)

    # Dynamic (ExtJS/React) edit forms render their fields async — the field can be
    # absent at fill time and only appear after. If nothing was filled but the page has
    # a commit control, don't submit an empty form (a guaranteed no-op, e.g. agilefant
    # editProject). Wait briefly, re-perceive, and re-fill once.
    if not payload and _page_has_submit_intent(p):
        try:
            _pg = getattr(ctx.runtime.browser, "page", None)
            if _pg is not None:
                _pg.wait_for_timeout(600)
            fresh_state = ctx.runtime.browser.observe_state()
            _retry_payload = _fill_form_fields(ctx, fresh_state, injector)
            if _retry_payload:
                _log("DynForm", f"Re-perceived after wait — filled {len(_retry_payload)} "
                     f"field(s) that rendered late on {p.url}")
                payload = _retry_payload
                state = fresh_state
        except Exception as _dyn_exc:
            _log("DynForm", f"Dynamic re-perceive skipped: {_dyn_exc}")

    # Inline-edit widget (form logic via learned step-plan): if we still filled nothing
    # via <input>s, the page may be an inline-edit grid (agilefant dynamictable etc.)
    # whose fields are read-only cells that spawn an editor on click and auto-commit on
    # blur — with a hidden/absent Save. Edit those cells via the generic step-plan and
    # skip the normal submit (which would click a hidden Save and no-op).
    if not payload and os.environ.get("INLINE_EDIT_WIDGET", "1").strip().lower() not in ("0", "false", "no"):
        try:
            from strategies.form_ops import _scan_inline_edit_widget, _scan_create_actions
            _mem = getattr(getattr(ctx, "_loop_ctx", None), "component_memory", None)
            # Create first (higher value: new objects open new pages/frontier), then edit.
            _n_new = _scan_create_actions(ctx.runtime.browser, _mem)
            _n_cells = _n_new + _scan_inline_edit_widget(ctx.runtime.browser, _mem)
            if _n_cells:
                _log("InlineEdit", f"handled {_n_cells} inline action(s) on {p.url} "
                     f"({_n_new} create) — per-cell auto-commit, skipping form submit")
                try:
                    _track_coverage(ctx, ctx.runtime.browser.observe_state())
                except Exception:
                    pass
                return "CONTINUE"
        except Exception as _ie_exc:
            _log("InlineEdit", f"inline-edit scan skipped: {_ie_exc}")

    # Skip submit if fill already caused navigation (e.g. JS auto-submit on login forms)
    _submit_ok = True
    if ctx._fill_navigated:
        _log("Action", "Skipping submit — fill already caused navigation")
    else:
        _budget_check(ctx, "before submit_form")
        _submit_ok = _submit_form(ctx, state)
        if not _submit_ok:
            # Submit was blocked (e.g. unresolved errors) — allow form retry
            _retry_key = f"{_normalize_url(p.url)}|{_form_fingerprint(p)}"
            _retries = ctx._form_retry_count.get(_retry_key, 0)
            if _retries < ctx._FORM_RETRY_LIMIT:
                ctx._form_retry_count[_retry_key] = _retries + 1
                ctx._filled_states.discard(_retry_key)
                _log("FormGuard", f"Submit blocked on {p.url} — "
                     f"allowing retry ({_retries+1}/{ctx._FORM_RETRY_LIMIT})")
            else:
                _log("FormGuard", f"Submit retry limit reached for {p.url} — accepting")

    # --- Step 5b: Test interactive controls (P33: checkboxes, radio, select-all, keyboard) ---
    _test_interactive_controls(ctx, p, state)

    # --- Step 6: Record context for graph memory recording ---
    ctx._last_fill_payload = payload
    ctx._last_fill_hash = current_hash
    ctx._last_form_state_hash = form_state_hash

    # --- Step 6b: CoT mutations when form is already tried + stuck ---
    form_dedup_key = current_hash or _normalize_url(p.url)
    if (ctx.enable_cot_mutations
            and form_dedup_key in ctx._filled_states
            and hasattr(ctx, '_loop_ctx') and ctx._loop_ctx
            and ctx._loop_ctx.llm_service):
        failure_hist = ctx._interaction_tree.get_failures(form_state_hash) if ctx.enable_interaction_tree else None
        ff_dicts = [
            {"selector": ff.selector, "html_type": ff.field_type,
             "semantic_role": ff.semantic_role,
             "label_text": getattr(ff, 'label_text', ''),
             "placeholder": getattr(ff, 'placeholder', '')}
            for ff in p.form_fields
        ]
        mutations = generate_cot_mutations(
            ctx._loop_ctx.llm_service, ff_dicts,
            page_url=p.url, page_title=str(state.get("title", "")),
            failure_history=failure_hist,
        )
        if mutations:
            cot_result = execute_cot_mutations(ctx, mutations, form_state_hash, p.url)
            if cot_result == "FORM_SUCCESS":
                _log("CoT", "CoT mutation succeeded — recording as FORM_SUCCESS")
                return "CONTINUE"

    return "CONTINUE"


def _find_invalidated_role(
    combo: Dict[str, str], generator: SyntheticDataGenerator, roles: list[str],
) -> Optional[str]:
    """Identify which role was invalidated in a given combo (single-role invalidation)."""
    for r in roles:
        valid_values = generator.get_valid_set(r)
        combo_val = combo.get(r, "")
        if valid_values and combo_val not in valid_values:
            return r
    return None


# ---------------------------------------------------------------------------
# Success-Driven Adversarial Analysis
# ---------------------------------------------------------------------------

def _test_adversarial_combos(
    ctx: AgentContext, combos: List[Dict[str, str]],
    origin_hash: str, origin_state: Any, state_node: Any,
    site_map: DirectedGraph, tag_prefix: str, action_type: str,
) -> None:
    """Test a list of adversarial/causal combos against the origin page.

    Shared logic for both success-driven adversarial variants and
    causal inference Stage 3 combos.
    """
    from main import _track_coverage, _shutdown_requested
    if origin_state:
        ctx.runtime.browser.execute(ActionCommand(
            goal_id=f"{action_type}_nav", action_name="navigate",
            params={"url": origin_state.url},
        ))

    _consecutive_no_error_adv = 0
    _ADV_EARLY_EXIT_THRESHOLD = 3

    for i, combo in enumerate(combos, 1):
        if _shutdown_requested:
            _log(tag_prefix, f"Shutdown requested — aborting {action_type} testing")
            break
        if _consecutive_no_error_adv >= _ADV_EARLY_EXIT_THRESHOLD:
            _log(tag_prefix,
                 f"Early exit — {_consecutive_no_error_adv} consecutive combos detected no validation error; "
                 f"skipping remaining {len(combos) - i + 1} combo(s)")
            break

        combo.pop("_isp_tier", None)
        constraint_desc = combo.pop("_causal_constraint", "")
        combo_summary = {k: v[:30] for k, v in combo.items()}
        suffix = f" [{constraint_desc}]" if constraint_desc else ""
        _log(tag_prefix, f"{action_type.capitalize()} combo #{i}{suffix}: {combo_summary}")

        current_state = ctx.runtime.browser.observe_state()
        current_p_fresh = ctx.perceptor.perceive(current_state)

        current_url = _normalize_url(str(current_state.get("url", "")))
        if origin_state and current_url != _normalize_url(origin_state.url):
            ctx.runtime.browser.execute(ActionCommand(
                goal_id=f"{action_type}_return", action_name="navigate",
                params={"url": origin_state.url},
            ))
            current_state = ctx.runtime.browser.observe_state()
            current_p_fresh = ctx.perceptor.perceive(current_state)

        got_error, error_msg = _isp_fill_and_submit(ctx, current_state, combo, current_p_fresh)

        if got_error:
            _consecutive_no_error_adv = 0
            _log(tag_prefix, f"#{i} CAUGHT: '{error_msg}'")
            if origin_hash:
                edge = NavigationEdge(
                    action_type=f"isp_{action_type}",
                    target_locator=f"ISP_{action_type}_{i}",
                    interaction_payload=combo,
                )
                site_map.add_transition(origin_hash, origin_hash, edge)
            if state_node:
                state_node.isp_errors_caught += 1
        else:
            _consecutive_no_error_adv += 1
            _log(tag_prefix, f"#{i} — accepted (no validation error) [{_consecutive_no_error_adv}/{_ADV_EARLY_EXIT_THRESHOLD}]")

        if state_node:
            state_node.isp_combos_tested += 1

        _track_coverage(ctx, ctx.runtime.browser.observe_state())


def _run_adversarial_variants(
    ctx: AgentContext, success_payload: Dict[str, str],
    origin_hash: str, current_p: Perception,
) -> None:
    """After a valid submission succeeds, generate adversarial variants
    and run Layered Causal Inference Protocol.
    """
    from main import _persist_graph
    site_map: DirectedGraph = ctx.runtime.site_map
    state_node = site_map.states.get(origin_hash)
    origin_state = site_map.states.get(origin_hash)

    # === Adversarial variants (success-driven) ===
    variants = ctx.generator.generate_adversarial_variants(success_payload)
    if variants:
        _log("ISP-Logic", f"Success-driven analysis: {len(variants)} adversarial variant(s)")
        _test_adversarial_combos(
            ctx, variants, origin_hash, origin_state, state_node,
            site_map, "ISP-Logic", "adversarial",
        )

    # === Layered Causal Inference Protocol (3 stages) ===
    field_roles = sorted(success_payload.keys())
    if len(field_roles) >= 2:
        pairs = ctx.generator.causal_stage1_perception(field_roles)
        if pairs:
            _log("Causal-Stage-1", f"Relational Perception: found {len(pairs)} pair(s): {pairs}")

            constraints = ctx.generator.causal_stage2_constraints(pairs)
            _log("Causal-Stage-2", f"Constraint Modeling: {len(constraints)} constraint(s): "
                 f"{[c['constraint_type'] for c in constraints]}")

            if state_node:
                state_node.inferred_constraints = list(constraints)
                _log("Causal-Stage-2", f"Stored {len(constraints)} constraint(s) on node {origin_hash[:8]}")

            causal_combos = ctx.generator.causal_stage3_adversarial(constraints, success_payload)
            if causal_combos:
                _log("Causal-Stage-3", f"Generated {len(causal_combos)} causal adversarial combo(s)")
                _test_adversarial_combos(
                    ctx, causal_combos, origin_hash, origin_state, state_node,
                    site_map, "Causal-Stage-3", "causal",
                )
            else:
                _log("Causal-Stage-3", "No causal adversarial combos generated")
        else:
            _log("Causal-Stage-1", "No relational pairs detected in field roles")

    # Mark causal ISP complete
    if state_node:
        state_node.causal_isp_complete = True
        _log("Saturation", f"causal_isp_complete=True for node {origin_hash[:8]}")
        if state_node.is_completed_stable:
            _log("Saturation",
                 f"All test phases complete for node {origin_hash[:8]} — COMPLETED_STABLE")


# ---------------------------------------------------------------------------
# Post-submit processing — unified, zero goal branching
# ---------------------------------------------------------------------------

def _check_post_submit(ctx: AgentContext, p: Perception) -> str:
    """After a form was submitted, check results purely by state transition
    and error/success signals.  No goal inference, no page-type branching.

    P33 enhancements:
    - DOM diff (before/after) for precise error detection
    - Error Correction Engine (minimal change / ablation)
    - Bidirectional consistency verification after success

    Returns: "FORM_SUCCESS" | "CONTINUE" | "NEED_RECOVERY"
    """
    payload = ctx._last_fill_payload
    old_hash = ctx._last_fill_hash
    new_hash = ctx.last_state_hash
    ctx._last_post_submit_duplicate_conflict = False
    ctx._last_post_submit_nonblocking_warning = False
    ctx._last_post_submit_silent_noop = False
    state_changed = old_hash is not None and new_hash != old_hash
    origin_url = ""
    if old_hash:
        try:
            origin_node = ctx.runtime.site_map.states.get(old_hash)
            origin_url = getattr(origin_node, "url", "") or ""
        except Exception:
            origin_url = ""

    if payload and origin_url:
        from main import _clear_pending_form_submission, _is_stale_post_submit_context
        if _is_stale_post_submit_context(ctx, origin_url, p.url):
            _log(
                "PostSubmitGuard",
                f"Dropping stale post-submit context from {origin_url} after escape; current page is {p.url}",
            )
            _clear_pending_form_submission(ctx)
            return "CONTINUE"

    # --- DOM Diff analysis (P33) ---
    dom_diff: Optional[DOMDiff] = None
    post_snapshot = _capture_dom_snapshot(ctx)
    pre_snapshot = ctx._pre_submit_snapshot
    if pre_snapshot and post_snapshot:
        dom_diff = _compute_and_log_diff(ctx, pre_snapshot, post_snapshot)
    ctx._pre_submit_snapshot = None  # reset

    # Dynamic messages can carry the only trustworthy error signal on SPAs
    # that transition views while still rendering an auth/validation banner.
    all_messages = _scan_all_dynamic_messages(ctx)
    error_msgs = [m for m in all_messages if m.get("category") == "error"]
    success_msgs = [m for m in all_messages if m.get("category") == "success"]
    only_nonblocking_warnings = bool(error_msgs) and all(
        _is_nonblocking_runtime_warning(m.get("text", "")) for m in error_msgs
    )

    # --- Check errors (perception + DOM diff) ---
    has_error = (
        p.has_errors
        or (dom_diff is not None and dom_diff.is_failure)
        or (error_msgs and not success_msgs and not only_nonblocking_warnings)
    )
    if has_error:
        result = _handle_post_submit_error(ctx, p, payload, old_hash, dom_diff)
        ctx._last_fill_payload = None
        ctx._last_fill_hash = None
        ctx._last_form_state_hash = ""
        return result

    # --- Success: state transitioned or success signals or DOM diff success ---
    if state_changed or p.is_success or (dom_diff is not None and dom_diff.is_success):
        result = _handle_post_submit_success(
            ctx, p, payload, old_hash, new_hash, state_changed, dom_diff,
        )
        ctx._last_fill_payload = None
        ctx._last_fill_hash = None
        ctx._last_form_state_hash = ""
        return result

    # --- No error, no clear success — check dynamic messages for hidden signals ---
    if all_messages:
        _log("DynMsg", f"═══ Post-submit ambiguous: dynamic messages ({len(all_messages)}) ═══")
        for msg in all_messages:
            pos = msg.get("position", {})
            _log("DynMsg", f"  [{msg['category']}] \"{msg['text'][:120]}\" "
                 f"(sel={msg['selector']}, tag={pos.get('tag','')}, "
                 f"top={pos.get('top','')}, id={pos.get('id','')}, "
                 f"class={pos.get('className','')[:60]})")
        # If we see error messages that DOM diff / perception missed, treat as error
        if only_nonblocking_warnings:
            _log("DynMsg", "Only non-blocking runtime warnings detected — continuing without error recovery")
            ctx._last_post_submit_nonblocking_warning = True
            ctx._last_fill_payload = None
            ctx._last_fill_hash = None
            ctx._last_form_state_hash = ""
            return "CONTINUE"
        if error_msgs and not success_msgs:
            _log("DynMsg", f"Detected {len(error_msgs)} hidden error(s) — routing to error handler")
            result = _handle_post_submit_error(ctx, p, payload, old_hash, dom_diff)
            ctx._last_fill_payload = None
            ctx._last_fill_hash = None
            ctx._last_form_state_hash = ""
            return result
        if success_msgs and not error_msgs:
            _log("DynMsg", f"Detected {len(success_msgs)} hidden success message(s) — treating as success")
            result = _handle_post_submit_success(
                ctx, p, payload, old_hash, new_hash, state_changed, dom_diff,
            )
            ctx._last_fill_payload = None
            ctx._last_fill_hash = None
            ctx._last_form_state_hash = ""
            return result

    # No error, no state change, no success/error message. If the submit ALSO
    # fired no real write side-effect, the mutation silently did nothing — the
    # agent must know it did NOT actually create/save (e.g. an openaccount that
    # never reached createAccount) instead of quietly moving on as if done.
    committed = getattr(ctx, "_last_submit_committed", None)
    if committed is False and payload:
        ctx._last_post_submit_silent_noop = True
        _log("PostSubmit", "SILENT NO-OP — submit produced no write side-effect and "
             "nothing changed; the create/save did NOT take effect")
        fsh = getattr(ctx, "_last_form_state_hash", "") or ""
        try:
            if ctx.enable_interaction_tree:
                ctx._interaction_tree.record_submission(
                    url=p.url, form_state_hash=fsh,
                    input_values=payload, success=False, created_resource_id=None,
                )
            ctx._data_recorder.record_form_test_case(
                form_state_hash=fsh, url=p.url,
                input_values=payload, result="no_effect",
            )
        except Exception as _rec_exc:
            _log("PostSubmit", f"no_effect record skipped: {_rec_exc}")
        ctx._last_fill_payload = None
        ctx._last_fill_hash = None
        ctx._last_form_state_hash = ""
        return "CONTINUE"

    _think("Post-submit: no error, no state transition — continuing")
    ctx._last_fill_payload = None
    ctx._last_fill_hash = None
    ctx._last_form_state_hash = ""
    return "CONTINUE"


def _handle_post_submit_error(
    ctx: AgentContext, p: Perception,
    payload: Optional[Dict[str, str]], old_hash: Optional[str],
    dom_diff: Optional[DOMDiff],
) -> str:
    """Handle post-submit error path: error correction, LLM interpretation, credential marking."""
    error = p.error_signals[0] if p.error_signals else None
    error_msg = (
        error.message if error
        else (dom_diff.new_error_texts[0] if dom_diff and dom_diff.new_error_texts
              else "unknown error")
    )
    ctx._last_post_submit_duplicate_conflict = _is_duplicate_conflict_message(error_msg)
    ctx._last_post_submit_nonblocking_warning = _is_nonblocking_runtime_warning(error_msg)
    if ctx._last_post_submit_nonblocking_warning:
        _log("PostSubmitLLM", f"Treating runtime warning as non-blocking: {error_msg[:80]}")
        return "CONTINUE"
    _think(f"Post-submit error: '{error_msg}' (type={error.error_type if error else 'dom_diff'})")

    # --- Scan ALL dynamic messages on page (generic, framework-agnostic) ---
    all_messages = _scan_all_dynamic_messages(ctx)
    if all_messages:
        _log("DynMsg", f"═══ Post-submit dynamic messages ({len(all_messages)}) ═══")
        for msg in all_messages:
            pos = msg.get("position", {})
            _log("DynMsg", f"  [{msg['category']}] \"{msg['text'][:120]}\" "
                 f"(sel={msg['selector']}, tag={pos.get('tag','')}, "
                 f"top={pos.get('top','')}, id={pos.get('id','')}, "
                 f"class={pos.get('className','')[:60]})")

    # --- DeepAudit V2: Message Fingerprint — record error message occurrence ---
    if ctx.enable_deep_audit_v2:
        from main import _msg_fingerprint_weight
        _msg_weight = _msg_fingerprint_weight(ctx, error_msg)
        if _msg_weight < 0.25:
            _log("MsgFP", f"Highly repeated error (weight={_msg_weight:.3f}) — reducing retry priority")

    # --- InteractionTree + DataRecorder: record failure ---
    fsh = getattr(ctx, '_last_form_state_hash', '')
    if ctx.enable_interaction_tree and payload:
        ctx._interaction_tree.record_failure(fsh, payload, error_msg)
        _log("InterTree", f"Recorded failure: hash={fsh}, error='{error_msg[:60]}'")
    if payload:
        ctx._data_recorder.record_form_test_case(
            form_state_hash=fsh, url=p.url,
            input_values=payload, result="validation_error",
            error_msg=error_msg,
        )

    # --- Rule-based error correction (existing) ---
    if payload and old_hash:
        fix_result = _error_correction_loop(ctx, payload, old_hash, p, dom_diff)
        if fix_result == "FORM_SUCCESS":
            return "FORM_SUCCESS"

    # --- LLM post-submit interpretation (generic, message-driven) ---
    llm_recovery = _llm_interpret_post_submit_error(ctx, p, payload, all_messages, dom_diff)
    if llm_recovery == "FORM_SUCCESS":
        return "FORM_SUCCESS"
    if llm_recovery == "NEED_RECOVERY":
        return "NEED_RECOVERY"

    if payload and "ACCOUNT" in payload and "PASSWORD" in payload:
        ctx.cred_store.mark_failed(ctx.aut_name, payload["ACCOUNT"])
        _think(f"Marked credential '{payload['ACCOUNT']}' as FAILED")
        return "NEED_RECOVERY"
    return "CONTINUE"


def _scan_all_dynamic_messages(ctx: 'AgentContext') -> List[Dict[str, Any]]:
    """Scan ALL visible dynamic messages on the current page.

    Uses BrowserSnapshotDriver.scan_all_dynamic_messages() which is fully generic —
    it detects error/warning/success/info messages via CSS framework selectors,
    with DOM position information for each message.
    """
    loop_ctx = getattr(ctx, '_loop_ctx', None)
    if not loop_ctx:
        return []
    sd = getattr(loop_ctx, 'snapshot_driver', None)
    if not sd:
        return []
    try:
        return sd.scan_all_dynamic_messages()
    except Exception:
        return []


def _llm_interpret_post_submit_error(
    ctx: 'AgentContext', p: Perception,
    payload: Optional[Dict[str, str]],
    dynamic_messages: List[Dict[str, Any]],
    dom_diff: Optional[DOMDiff],
) -> Optional[str]:
    """Ask LLM to interpret post-submit error messages and execute recovery.

    This is FULLY GENERIC — it reads whatever messages the page shows and asks
    the LLM to reason about them. No page-specific or AUT-specific logic.

    Returns "FORM_SUCCESS" if recovery succeeded, "NEED_RECOVERY" if LLM says
    to escalate/try_admin, or None to fall through to default handling.
    """
    if not ctx.enable_llm_diagnostic:
        return None
    loop_ctx = getattr(ctx, '_loop_ctx', None)
    if not loop_ctx or not loop_ctx.llm_service:
        return None
    llm = loop_ctx.llm_service

    # Gather error texts from multiple sources
    error_texts = []
    if dom_diff and dom_diff.new_error_texts:
        error_texts.extend(dom_diff.new_error_texts)
    if p.error_signals:
        error_texts.extend(e.message for e in p.error_signals)

    # Skip if no messages at all
    if not dynamic_messages and not error_texts:
        return None

    # Determine form purpose from URL and field roles
    form_purpose = ""
    if payload:
        roles = sorted(payload.keys())
        if "ACCOUNT" in roles and "PASSWORD" in roles:
            url_lower = (p.url or "").lower()
            if "register" in url_lower or "signup" in url_lower:
                form_purpose = "registration"
            elif "login" in url_lower or "signin" in url_lower:
                form_purpose = "login"
            else:
                form_purpose = "authentication (login or registration)"

    # Submitted field names (not values — security)
    submitted_fields = sorted(payload.keys()) if payload else None

    # Available known credentials (for LLM to suggest trying)
    available_creds: List[Dict[str, str]] = []
    vault = getattr(ctx, 'vault', None)
    if vault:
        for role in ("admin", "user", "default"):
            secret = vault.reveal_secret(ctx.aut_name, role)
            if secret:
                available_creds.append({"role": role, "username": secret.get("username", "?")})

    _log("PostSubmitLLM", f"═══ Requesting LLM interpretation: {len(dynamic_messages)} messages, "
         f"{len(error_texts)} errors, purpose={form_purpose or 'unknown'} ═══")

    plan = llm.interpret_post_submit(
        page_url=p.url,
        page_title=str(getattr(p, 'title', '')),
        dynamic_messages=dynamic_messages,
        submitted_fields=submitted_fields,
        form_purpose=form_purpose,
        error_messages=error_texts,
        available_credentials=available_creds if available_creds else None,
    )

    if not plan:
        _log("PostSubmitLLM", "LLM returned no plan — falling through")
        return None

    # --- Log the full LLM reasoning (CoT) ---
    _log("PostSubmitLLM", f"Diagnosis: {plan.get('diagnosis', '')}")
    _log("PostSubmitLLM", f"Strategy: {plan.get('recovery_strategy', '?')}")
    _log("PostSubmitLLM", f"Reasoning (CoT): {plan.get('reasoning', '')}")
    for ma in plan.get("message_analysis", []):
        _log("PostSubmitLLM", f"  Message: \"{ma.get('text','')[:80]}\" → "
             f"{ma.get('meaning','')} [{ma.get('severity','')}]")
    for act in plan.get("actions", []):
        _log("PostSubmitLLM", f"  Action: {act.get('type','')} sel={act.get('selector','')} "
             f"val={act.get('value','')!r} ({act.get('reason','')})")

    strategy = plan.get("recovery_strategy", "")

    # --- Execute based on recovery strategy ---
    if strategy == "accept_and_continue":
        _log("PostSubmitLLM", "LLM says non-critical → accepting and continuing")
        return None  # fall through to default

    if strategy == "try_admin" or strategy == "escalate":
        _log("PostSubmitLLM", f"LLM recommends {strategy} — signaling NEED_RECOVERY for admin creds")
        return "NEED_RECOVERY"

    if strategy == "try_login":
        if form_purpose not in ("registration", "login", "authentication (login or registration)"):
            _log("PostSubmitLLM", "Ignoring try_login — form purpose is not authentication")
            return None
        # LLM says the account already exists — try switching to login
        _log("PostSubmitLLM", "LLM says account exists → attempting login redirect")
        result = _execute_post_submit_llm_actions(ctx, plan)
        if result == "CONTINUE":
            return None  # actions executed, let main loop re-perceive
        return result

    if strategy == "retry_with_fix":
        _log("PostSubmitLLM", "LLM suggests retry with fix — executing actions")
        result = _execute_post_submit_llm_actions(ctx, plan)
        return result

    if strategy == "navigate_away":
        _log("PostSubmitLLM", "LLM suggests navigating away from this page")
        result = _execute_post_submit_llm_actions(ctx, plan)
        if result == "CONTINUE":
            return None
        return result

    _log("PostSubmitLLM", f"Unknown strategy '{strategy}' — falling through")
    return None


def _execute_post_submit_llm_actions(
    ctx: 'AgentContext', plan: Dict[str, Any],
) -> Optional[str]:
    """Execute the action plan from LLM post-submit interpretation.

    Returns "FORM_SUCCESS" if a form submission succeeds after recovery,
    "CONTINUE" if actions were executed, or None if nothing worked.
    """
    from main import _execute_llm_plan
    result = _execute_llm_plan(ctx, plan)
    if result == "CONTINUE":
        _log("PostSubmitLLM", "Recovery actions executed — checking result")
        # Re-perceive to see if recovery worked
        try:
            state = ctx.runtime.browser.observe_state()
            p_new = ctx.perceptor.perceive(state)
            # Check if errors are gone
            if not p_new.has_errors and not p_new.error_signals:
                _log("PostSubmitLLM", "Recovery SUCCESS — no errors after LLM actions")
                return "FORM_SUCCESS"
            # Log the result
            new_msgs = _scan_all_dynamic_messages(ctx)
            error_count = sum(1 for m in new_msgs if m.get("category") == "error")
            success_count = sum(1 for m in new_msgs if m.get("category") == "success")
            _log("PostSubmitLLM", f"After recovery: {error_count} errors, "
                 f"{success_count} success messages")
            if success_count > 0 and error_count == 0:
                _log("PostSubmitLLM", "Recovery SUCCESS — success messages present")
                return "FORM_SUCCESS"
        except Exception as e:
            _log("PostSubmitLLM", f"Error re-perceiving after recovery: {e}")
    _log("PostSubmitLLM", "Recovery did NOT resolve errors")
    return None


def _handle_post_submit_success(
    ctx: AgentContext, p: Perception,
    payload: Optional[Dict[str, str]],
    old_hash: Optional[str], new_hash: Optional[str],
    state_changed: bool, dom_diff: Optional[DOMDiff],
) -> str:
    """Handle post-submit success path: graph recording, verification,
    adversarial analysis, credential persistence."""
    from main import (
        _persist_graph,
        _record_family_value_event,
        _record_state_transition_after_submit,
        _shutdown_requested,
    )
    ctx._last_post_submit_duplicate_conflict = False
    ctx._last_post_submit_nonblocking_warning = False
    _think(f"Post-submit success: state_changed={state_changed}, "
           f"success_signals={p.success_signals}, dom_diff_ok={dom_diff.is_success if dom_diff else 'N/A'}")

    # --- Log ALL dynamic messages on success page ---
    all_messages = _scan_all_dynamic_messages(ctx)
    if all_messages:
        _log("DynMsg", f"═══ Post-submit success: dynamic messages ({len(all_messages)}) ═══")
        for msg in all_messages:
            pos = msg.get("position", {})
            _log("DynMsg", f"  [{msg['category']}] \"{msg['text'][:120]}\" "
                 f"(sel={msg['selector']}, tag={pos.get('tag','')}, "
                 f"top={pos.get('top','')}, id={pos.get('id','')}, "
                 f"class={pos.get('className','')[:60]})")

    site_map: DirectedGraph = ctx.runtime.site_map
    origin_node = site_map.states.get(old_hash) if old_hash else None
    origin_url = origin_node.url if origin_node and getattr(origin_node, "url", "") else ""
    strict_verify_required = bool(payload and origin_url and _requires_bidirectional_confirmation(payload, origin_url))
    verified_ok = True
    if payload and origin_url and old_hash and not _shutdown_requested:
        verified_ok = _verify_bidirectional(ctx, payload, origin_url)

    trusted_success = not strict_verify_required or verified_ok
    if strict_verify_required and not verified_ok:
        _log(
            "Verify",
            f"Success side-effects skipped for unverified post-submit state on {origin_url}",
        )

    if payload and old_hash and new_hash and state_changed and trusted_success:
        site_map.record_payload(old_hash, new_hash, payload)
        _log("Memory", f"Recorded payload on edge {old_hash[:8]}→{new_hash[:8]}: {sorted(payload.keys())}")
        _persist_graph(ctx)

    # --- InteractionTree + DataRecorder: record successful submission ---
    fsh = getattr(ctx, '_last_form_state_hash', '')
    if ctx.enable_interaction_tree and payload and trusted_success:
        ctx._interaction_tree.record_submission(
            url=p.url, form_state_hash=fsh,
            input_values=payload, success=True,
            created_resource_id=new_hash,
        )
        _log("InterTree", f"Recorded success: hash={fsh}, resource={new_hash[:8] if new_hash else '?'}")
    if payload:
        ctx._data_recorder.record_form_test_case(
            form_state_hash=fsh, url=p.url,
            input_values=payload, result="success" if trusted_success else "unverified_success",
        )

    if old_hash and trusted_success:
        if origin_node and not origin_node.success_captured:
            origin_node.success_captured = True
            _log("Saturation", f"success_captured=True for node {old_hash[:8]}")

    if (
        trusted_success
        and origin_url
        and _normalize_url(origin_url) != _normalize_url(p.url or "")
        and _MUTATING_FORM_ROUTE_RE.search(_normalize_url(origin_url))
    ):
        _mark_consumed_workflow_redirect(
            ctx,
            origin_url,
            p.url,
            reason="post_submit_success",
        )

    if payload and old_hash and not _shutdown_requested and trusted_success:
        from main import _get_active_workflow_replay_cooldown
        cooldown_entry = _get_active_workflow_replay_cooldown(ctx, origin_url) if origin_url else None
        if cooldown_entry and _normalize_url(p.url or "") != _normalize_url(origin_url or ""):
            _log(
                "PostSubmitGuard",
                f"Skipping success-driven replay for cooled workflow {origin_url} while on {p.url}",
            )
        else:
            _run_adversarial_variants(ctx, payload, old_hash, p)

    # Accept common account field names so emails/usernames are recorded.
    account_field = None
    for key_name in ("ACCOUNT", "EMAIL", "USERNAME", "USER"):
        if payload and key_name in payload:
            account_field = key_name
            break
    if payload and account_field and "PASSWORD" in payload:
        username = payload[account_field]
        password = payload["PASSWORD"]
        form_url = ""
        if old_hash:
            origin_sn = site_map.states.get(old_hash)
            if origin_sn:
                form_url = origin_sn.url or ""
        origin = "registration" if "/register" in form_url.lower() else "login"
        if (username, password) not in getattr(ctx, "_ephemeral_credential_pairs", set()):
            ctx.cred_store.add(ctx.aut_name, username, password)
            ctx.cred_store.mark_verified(
                ctx.aut_name, username,
                verified_url=p.url,
                origin=origin,
            )
        ctx.runtime.resource_pool.add(
            Resource(type="VALID_ACCOUNT", value={"username": username})
        )
        _think(f"Credential verified for current run (origin={origin}, url={p.url})")

    if trusted_success:
        _record_family_value_event(ctx, p.url, "post_submit_success")
        # World-state change is proven by the COMMIT, not the visible page. A submit
        # that created/mutated a resource (e.g. an input-diversity round, or any create
        # that lands back on the same-looking form) leaves the page fingerprint
        # unchanged → state_changed=False → the "suppressing false transition" path would
        # starve replay of a genuine mutation. When the commit ledger recorded a write
        # for this submit, force state_changed=True so the distinct new state drives
        # replay + refresh — same principle as the widget path in main.py.
        _committed_write = bool(getattr(ctx, "_last_submit_committed", False))
        _effective_state_changed = bool(state_changed) or _committed_write
        try:
            _record_state_transition_after_submit(
                ctx,
                origin_url=origin_url,
                current_url=p.url,
                payload=payload,
                messages=all_messages,
                success_signals=list(getattr(p, "success_signals", []) or []),
                state_changed=_effective_state_changed,
                old_hash=old_hash,
                new_hash=new_hash,
                trusted_success=trusted_success,
            )
        except Exception as exc:
            _log("StateTransition", f"post-submit transition recording failed: {exc}")

    # --- P43: Post-submit action discovery ---
    # After a successful form submission, the result page may show new action
    # buttons (approve, reject, cancel, confirm, etc.) that trigger untested
    # server-side logic.  Scan and interact with these generically.
    from main import _shutdown_requested as _sd_flag, _awaken_cold_storage
    if not _sd_flag:
        _discover_post_submit_actions(ctx, p)

    # --- DeepAudit V2: CRUD Expectation Injection ---
    # After a successful Create, scan the result page for edit/delete/update
    # elements and enqueue them as high-priority expectations.
    if ctx.enable_deep_audit_v2 and payload:
        from core.classifiers import _CREATE_PATTERNS, _UPDATE_PATTERNS, _DELETE_PATTERNS
        # Determine if this was a Create action (from form URL or payload context)
        _form_url = ""
        if old_hash:
            _origin_sn = ctx.runtime.site_map.states.get(old_hash)
            if _origin_sn:
                _form_url = _origin_sn.url or ""
        _was_create = _CREATE_PATTERNS.search(f"{_form_url} {p.url}")
        if _was_create:
            page = getattr(ctx.runtime.browser, 'page', None)
            if page:
                try:
                    # Scan for edit/delete/update buttons on result page
                    _crud_btns = page.evaluate("""() => {
                        const btns = document.querySelectorAll('a, button, [role="button"]');
                        const results = [];
                        const re = /\\b(edit|update|delete|remove|save|modify|cancel|revoke|archive)\\b/i;
                        for (const b of btns) {
                            const text = (b.textContent || '').trim().substring(0, 50);
                            if (re.test(text)) {
                                let sel = b.tagName.toLowerCase();
                                if (b.id) sel = '#' + b.id;
                                else if (b.name) sel = sel + '[name="' + b.name + '"]';
                                results.push({text: text, selector: sel});
                            }
                        }
                        return results;
                    }""")
                    if _crud_btns:
                        from core.classifiers import normalize_url as _nurl
                        _crud_url = _nurl(p.url)
                        for cb in _crud_btns[:10]:  # cap at 10
                            ctx._crud_expectations.append({
                                "url": _crud_url,
                                "selector": cb["selector"],
                                "text": cb["text"],
                                "step": ctx._current_step,
                            })
                        _log("CRUDExpect", f"Injected {len(_crud_btns[:10])} CRUD expectations after Create on {p.url[:60]}")
                except Exception:
                    pass

    # --- Cold Storage: Awaken shelved paths on major state change ---
    # A successful form submission (login, registration, data creation) may
    # unblock previously stalled paths.
    _awaken_cold_storage(ctx, reason=f"form_success@{p.url[:60]}")

    return "FORM_SUCCESS"


# ---------------------------------------------------------------------------
# P43: Post-submit action discovery — after successful form submission,
# scan the result page for workflow action buttons and interact with them.
# This is fully generic: no hardcoded app-specific text.  It uses the same
# CRUD_ACTION_PATTERNS from core/classifiers.py that the idle strategy uses.
# ---------------------------------------------------------------------------

# Action-like button text that indicates a workflow continuation (generic).
_POST_SUBMIT_ACTION_RE = re.compile(
    r'\b(approve|reject|cancel|revoke|confirm|deny|close|reopen|'
    r'complete|archive|activate|deactivate|publish|unpublish|'
    r'accept|decline|resolve|escalate|assign|unassign|'
    r'lock|unlock|suspend|resume|release|book|request)\b',
    re.IGNORECASE,
)


def _discover_post_submit_actions(ctx: AgentContext, p: Perception) -> int:
    """After successful form submission, scan the result page for
    workflow-action buttons/links and click up to N of them.

    This addresses the coverage gap where creating an entity (leave request,
    ticket, user) shows a result page with action buttons the agent never
    interacts with.

    Returns the number of actions exercised.
    """
    from main import _track_coverage
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return 0
    page = browser.page
    site_map: DirectedGraph = ctx.runtime.site_map

    # Wait for the result page to settle
    try:
        page.wait_for_timeout(500)
    except Exception:
        return 0

    # Scan for actionable buttons/links on the result page
    MAX_ACTIONS = 3
    exercised = 0

    try:
        elements = page.query_selector_all("button, a.btn, a[class*='btn'], input[type='button']")
    except Exception:
        return 0

    for el in elements:
        if exercised >= MAX_ACTIONS:
            break
        try:
            if not el.is_visible():
                continue
            text = (el.text_content() or el.get_attribute("value") or "").strip()
            if not text or len(text) > 60:
                continue
            if not _POST_SUBMIT_ACTION_RE.search(text):
                continue

            # Skip elements that look like navigation/save (already handled)
            text_lower = text.lower()
            if any(skip in text_lower for skip in ("save", "submit", "login", "sign in", "sign up", "register")):
                continue

            # Dedup: skip if already interacted on this URL
            current_url = _normalize_url(str(page.url))
            dedup_key = f"P43|{current_url}|{text_lower[:40]}"
            if dedup_key in ctx._interacted_url_selectors:
                continue
            ctx._interacted_url_selectors.add(dedup_key)

            _log("P43-PostAction", f"Exercising workflow action: '{text}' on {current_url}")

            # Snapshot state before clicking for rollback awareness
            pre_url = page.url

            el.click()
            exercised += 1

            try:
                page.wait_for_timeout(800)
            except Exception:
                pass

            # Check for modals/confirmations after clicking
            from core.overlay import overlay_has_form_fields as _has_form
            if _has_form(page):
                _log("P43-PostAction", "Action opened a confirmation modal — filling")
                from strategies.exploration import _idle_fill_modal_if_present
                _idle_fill_modal_if_present(ctx)

            # Track coverage after each action
            try:
                _track_coverage(ctx, browser.observe_state())
            except Exception:
                pass

            # If action caused navigation away from result page, stop
            try:
                post_url = page.url
                if _normalize_url(post_url) != _normalize_url(pre_url):
                    _log("P43-PostAction", f"Action navigated away: {pre_url} → {post_url}")
                    break
            except Exception:
                break
        except Exception:
            continue

    if exercised:
        _log("P43-PostAction", f"Exercised {exercised} workflow action(s) on result page")
    return exercised
