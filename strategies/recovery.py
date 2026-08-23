"""Causal recovery, error correction, dead-end detection."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, TYPE_CHECKING
from urllib.parse import urljoin, urlparse

from core.logging import _log, _think
from core import prompts as _prompts
from core.classifiers import normalize_url as _normalize_url
from core.overlay import (
    dismiss_overlays as _dismiss_overlays,
    capture_dom_snapshot as _capture_dom_snapshot,
    store_error_field_mappings as _store_error_field_mappings,
)
from agent_framework import (
    ActionCommand, DirectedGraph, PagePerceptor, Perception, PlanningNode,
    PlanningStatus, Resource, ResourcePool, TaskGraph,
)
from agent_framework.error_correction import (
    DOMSnapshot, DOMDiff, ErrorCorrectionEngine, ErrorFieldMapping,
)
from agent_framework.resource_injector import (
    GenericResourceInjector, ResourcePoolProvider, SyntheticDataGenerator,
)

if TYPE_CHECKING:
    from main import AgentContext

# Cross-module strategy imports
from strategies.form_ops import _build_injector, _fill_form_fields, _submit_form


_VERIFY_IGNORE_ROLES = frozenset({"SEARCH_QUERY", "NUMBER", "SELECT"})
_VERIFY_GENERIC_VALUES = frozenset({
    "enabled", "disabled", "active", "inactive",
    "true", "false", "yes", "no", "on", "off",
    "all", "any", "none", "null",
})
_STRICT_VERIFY_URL_HINTS = (
    "/manage", "/search", "/filter", "/list", "/index", "/browse", "/report",
)


# ---------------------------------------------------------------------------
# P45: Login Strategy — Registration First
# When encountering a login page, try to find and navigate to a registration
# page BEFORE using stored/vault credentials.  This has three layers:
#   1. Perception-based: check if Perception already found a register link
#   2. DOM scan: look for registration-related links via generic patterns
#   3. LLM scan: ask LLM to identify registration entry points on the page
# Only if all three fail does the agent fall back to vault credentials.
# ---------------------------------------------------------------------------

import re as _re
from core.page_settle import settle as _settle

# Generic patterns that identify registration links (case-insensitive)
_REGISTER_LINK_PATTERNS = _re.compile(
    r'\b(sign\s*up|register|create\s*(?:an?\s+)?account|join|get\s*started|'
    r'new\s*(?:user|account|member))\b',
    _re.IGNORECASE,
)


def _try_registration_before_login(ctx: "AgentContext", p: Perception) -> str:
    """On a login page, attempt to find and navigate to a registration page
    BEFORE using vault/stored credentials.

    Strategy (3 layers):
      1. Check perception.register_link (already parsed by PagePerceptor)
      2. DOM scan: look for any link/button matching registration patterns
      3. LLM scan: ask LLM to identify registration entry points

    Sets ctx._registration_attempted = True regardless of outcome.
    Sets ctx._registration_found = True if a registration page was found.

    Returns:
      "CONTINUE"         — navigated to registration page
      "NO_REGISTRATION"  — no registration found, caller should proceed with login
    """
    from main import _log_plan
    from core.classifiers import normalize_url as _norm

    _think("=== P45: Login detected — searching for registration BEFORE using credentials ===")

    # ---- Layer 1: Perception already found a register link ----
    if p.register_link:
        reg_url = urljoin(p.url, p.register_link.href)
        _log("P45-RegFirst", f"Layer 1: Perception found register link: "
             f"'{p.register_link.text}' -> {reg_url}")
        ctx._registration_attempted = True
        ctx._registration_found = True
        ctx.plan = [PlanningNode(
            goal="navigate_to_register",
            motivation=f"P45: Register first — '{p.register_link.text}'",
        )]
        _log_plan(ctx)
        ctx.runtime.browser.execute(ActionCommand(
            goal_id="p45_register", action_name="navigate",
            params={"url": reg_url},
        ))
        return "CONTINUE"

    # ---- Layer 2: DOM scan for registration-like links ----
    browser = ctx.runtime.browser
    if hasattr(browser, 'page'):
        page = browser.page
        try:
            links = page.query_selector_all("a, button")
            for el in links:
                try:
                    if not el.is_visible():
                        continue
                    text = (el.text_content() or "").strip()
                    if not text or len(text) > 80:
                        continue
                    if _REGISTER_LINK_PATTERNS.search(text):
                        href = el.get_attribute("href") or ""
                        if href and not href.startswith("#") and not href.startswith("javascript:"):
                            reg_url = urljoin(p.url, href)
                            _log("P45-RegFirst", f"Layer 2: DOM scan found register link: "
                                 f"'{text}' -> {reg_url}")
                            ctx._registration_attempted = True
                            ctx._registration_found = True
                            ctx.plan = [PlanningNode(
                                goal="navigate_to_register",
                                motivation=f"P45: Register first (DOM) — '{text}'",
                            )]
                            _log_plan(ctx)
                            browser.execute(ActionCommand(
                                goal_id="p45_register", action_name="navigate",
                                params={"url": reg_url},
                            ))
                            return "CONTINUE"
                        else:
                            # Button without href — click it directly
                            _log("P45-RegFirst", f"Layer 2: DOM scan found register button: '{text}' — clicking")
                            ctx._registration_attempted = True
                            ctx._registration_found = True
                            el.click()
                            try:
                                page.wait_for_timeout(1000)
                            except Exception:
                                pass
                            return "CONTINUE"
                except Exception:
                    continue
        except Exception:
            pass

    # ---- Layer 3: LLM scan for registration entry points ----
    llm_svc = ctx._loop_ctx.llm_service if ctx._loop_ctx else None
    if llm_svc and getattr(llm_svc, '_backend', None):
        _log("P45-RegFirst", "Layer 3: Asking LLM to find registration entry point")
        try:
            from core.llm_service import _extract_json

            state = browser.observe_state()
            visible_text = str(state.get("text", ""))[:2000]
            raw_html = str(state.get("html") or "")

            # Gather all links and buttons for LLM analysis
            candidates = ctx.viewport.get_actionable_elements(raw_html, required_resources=[])
            elements_desc = []
            for c in candidates[:30]:
                elements_desc.append({
                    "tag": c.get("tag", ""),
                    "text": c.get("text", "")[:60],
                    "href": c.get("href", ""),
                    "selector": c.get("selector", ""),
                })

            system_prompt = _prompts.REGISTRATION_FINDER_SYSTEM
            user_prompt = (
                f"Current URL: {p.url}\n"
                f"Visible text:\n{visible_text[:1500]}\n\n"
                f"Interactive elements ({len(elements_desc)}):\n" +
                "\n".join(
                    f"  <{e['tag']}> text='{e['text']}' href='{e.get('href','')}' sel='{e['selector']}'"
                    for e in elements_desc
                )
            )

            raw = llm_svc._backend.chat(system_prompt, user_prompt, temperature=0.2, max_tokens=512)
            result = _extract_json(raw)

            if isinstance(result, dict) and result.get("has_registration"):
                target = result.get("target", "")
                method = result.get("method", "link")
                reasoning = result.get("reasoning", "")
                _log("P45-RegFirst", f"Layer 3: LLM found registration: "
                     f"method={method}, target={target}, reason={reasoning}")

                ctx._registration_attempted = True
                ctx._registration_found = True

                if method == "link" and target.startswith(("http", "/")):
                    reg_url = urljoin(p.url, target)
                    ctx.plan = [PlanningNode(
                        goal="navigate_to_register",
                        motivation=f"P45: Register first (LLM) — {reasoning}",
                    )]
                    _log_plan(ctx)
                    browser.execute(ActionCommand(
                        goal_id="p45_register", action_name="navigate",
                        params={"url": reg_url},
                    ))
                    return "CONTINUE"
                elif target:
                    # Click the element by selector
                    try:
                        browser.execute(ActionCommand(
                            goal_id="p45_register", action_name="click",
                            params={"selector": target},
                        ))
                        return "CONTINUE"
                    except Exception:
                        pass
            else:
                _log("P45-RegFirst", f"Layer 3: LLM says no registration available: "
                     f"{result.get('reasoning', '') if isinstance(result, dict) else 'no response'}")
        except Exception as e:
            _log("P45-RegFirst", f"Layer 3: LLM call failed: {e}")

    # ---- No registration found — mark attempted and fall back to credentials ----
    ctx._registration_attempted = True
    _log("P45-RegFirst", "No registration found (3 layers exhausted) — falling back to vault/credential login")
    return "NO_REGISTRATION"


# ---------------------------------------------------------------------------
# Causal recovery — query TaskGraph for resource producers
# ---------------------------------------------------------------------------

def _find_producer_for_resource(ctx: AgentContext, resource_type: str) -> Optional[PlanningNode]:
    """Search the TaskGraph for any node whose post_conditions include
    *resource_type*.  This is the 'causal trace-back' step."""
    tree: TaskGraph = ctx.runtime.planning_tree
    for node in tree.iter_nodes():
        if resource_type in node.post_conditions:
            _think(f"TaskGraph: node '{node.goal}' can produce {resource_type}")
            return node
    _think(f"TaskGraph: no producer found for {resource_type}")
    return None


def _ensure_register_node_in_tree(ctx: AgentContext) -> None:
    """Make sure a 'register_account' node exists in the TaskGraph that
    produces VALID_ACCOUNT.  If not, create one dynamically."""
    tree: TaskGraph = ctx.runtime.planning_tree
    if "register_account" not in tree.nodes:
        register_node = PlanningNode(
            goal="register_account",
            pre_conditions=["PAGE_READY"],
            post_conditions=["VALID_ACCOUNT"],
            motivation="Dynamically inserted — no valid credentials available, must self-register",
        )
        tree.add_node(register_node)
        _think("Injected 'register_account' node into TaskGraph → produces VALID_ACCOUNT")


def _causal_search_for_credentials(ctx: AgentContext, p: Perception) -> str:
    """When no ACCOUNT resource exists and the form needs one,
    trace back through the TaskGraph to find a producer of VALID_ACCOUNT.

    Returns: "CONTINUE" if a recovery path was found, "FATAL" otherwise.
    """
    from main import _log_plan
    _think("=== CAUSAL TRACE-BACK: searching for a producer of VALID_ACCOUNT ===")

    _ensure_register_node_in_tree(ctx)
    producer = _find_producer_for_resource(ctx, "VALID_ACCOUNT")
    if producer is None:
        _think("FATAL: no producer for VALID_ACCOUNT in TaskGraph")
        return "FATAL"

    _think(f"Recovery plan: execute '{producer.goal}' to obtain VALID_ACCOUNT")

    # Find a registration entry point on the page
    reg_link = p.register_link
    if reg_link:
        register_url = urljoin(p.url, reg_link.href)
        _think(f"Page offers registration link: '{reg_link.text}' -> {register_url}")

        ctx.plan = [
            PlanningNode(
                goal="navigate_to_register",
                post_conditions=["REGISTER_PAGE_READY"],
                motivation=f"Causal recovery: navigate to registration ('{reg_link.text}')",
            ),
            PlanningNode(
                goal="register_account",
                pre_conditions=["REGISTER_PAGE_READY"],
                post_conditions=["VALID_ACCOUNT"],
                motivation="Causal recovery: fill & submit registration to produce VALID_ACCOUNT",
            ),
        ]
        _log_plan(ctx)

        ctx.runtime.browser.execute(ActionCommand(
            goal_id="navigate_to_register", action_name="navigate",
            params={"url": register_url},
        ))
        return "CONTINUE"

    # Check site-map for a known REGISTER state
    site_map: DirectedGraph = ctx.runtime.site_map
    if ctx.last_state_hash:
        path = site_map.shortest_path(ctx.last_state_hash, "REGISTER")
        if path:
            _think(f"SiteMap shows REGISTER is {len(path)} hop(s) away — following edges")
            for edge in path:
                _log("Action", f"navigate via site-map -> {edge.target_locator}")
                ctx.runtime.browser.execute(ActionCommand(
                    goal_id="navigate_sitemap", action_name="navigate",
                    params={"url": edge.target_locator},
                ))
            return "CONTINUE"

    # --- Vault elevation fallback: AUT has no registration (e.g. KeystoneJS) ---
    vault = getattr(ctx, 'vault', None)
    if vault:
        secret = vault.reveal_secret(ctx.aut_name, "admin")
        if secret:
            _think("No registration available — attempting vault elevation with admin credentials")
            from main import _system_elevate_and_return
            ok = _system_elevate_and_return(ctx, "admin", reason="no_registration_available")
            if ok:
                _think("Vault elevation succeeded — continuing with admin session")
                return "CONTINUE"
            _think("Vault elevation attempted but failed")

    _think("FATAL: no registration entry point found on page or in site-map")
    return "FATAL"


# ---------------------------------------------------------------------------
# Overlay, DOM Diff, Error Mapping → now in core/overlay.py
# _dismiss_overlays, _has_visible_overlay, _overlay_has_form_fields,
# _capture_dom_snapshot, _compute_and_log_diff, _store_error_field_mappings
# are imported from core.overlay at top of file.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Error Correction — Minimal Change + Ablation Probing (P33)
# ---------------------------------------------------------------------------

def _error_correction_loop(
    ctx: AgentContext,
    payload: Dict[str, str],
    origin_hash: str,
    p: Perception,
    dom_diff: Optional[DOMDiff],
) -> Optional[str]:
    """Apply ErrorCorrectionEngine to fix validation errors.

    Strategy:
    1. Targeted fix  — only modify fields identified as erroneous
    2. Ablation probe — one-by-one modification when ambiguous
    Logs: 'Expected fix: [Field A]; Keeping static: [Fields B, C, D]'
    """
    from main import _build_injector, _submit_form, _fill_form_fields
    from strategies.testing import _detect_validation_error
    engine = ctx._error_engine

    error_texts: List[str] = []
    if dom_diff and dom_diff.new_error_texts:
        error_texts = dom_diff.new_error_texts
    elif p.error_signals:
        error_texts = [e.message for e in p.error_signals]

    if not error_texts:
        return None

    mappings = _store_error_field_mappings(ctx, error_texts, p)
    correction = engine.diagnose_and_fix(payload, mappings, ctx.generator)

    if correction.strategy == "targeted" and correction.modified_fields:
        _log("Correction",
             f"Expected fix: {correction.modified_fields}; "
             f"Keeping static: {correction.static_fields}")
        origin = ctx.runtime.site_map.states.get(origin_hash)
        if origin and origin.url:
            ctx.runtime.browser.execute(ActionCommand(
                goal_id="correction_nav", action_name="navigate",
                params={"url": origin.url},
            ))
            state = ctx.runtime.browser.observe_state()
            if PagePerceptor.is_browser_error_url(str(state.get("url", ""))):
                _log("Correction", "Browser error page — AUT unreachable, aborting correction")
                return None
            p_fresh = ctx.perceptor.perceive(state)
            injector = _build_injector(ctx, overlay=correction.corrected_payload)
            ctx._fill_navigated = False
            _fill_form_fields(ctx, state, injector)
            if not ctx._fill_navigated:
                _submit_form(ctx, state)
            _dismiss_overlays(ctx)
            error = _detect_validation_error(ctx)
            if not error:
                _log("Correction", "Targeted fix succeeded!")
                return "FORM_SUCCESS"
            _log("Correction", f"Targeted fix failed: {error}")

    elif correction.strategy == "ablation_needed":
        _log("Correction", "Ambiguous error — starting ablation probing (one-by-one)")
        probe_order = engine.ablation_probe_order(payload)
        origin = ctx.runtime.site_map.states.get(origin_hash)
        if not origin or not origin.url:
            return None

        for field_role in probe_order:
            static = [r for r in payload if r != field_role]
            _log("Ablation",
                 f"Expected fix: [{field_role}]; Keeping static: {static}")
            probe_payload = dict(payload)
            probe_payload[field_role] = ctx.generator.generate(field_role)

            ctx.runtime.browser.execute(ActionCommand(
                goal_id="ablation_nav", action_name="navigate",
                params={"url": origin.url},
            ))
            state = ctx.runtime.browser.observe_state()
            if PagePerceptor.is_browser_error_url(str(state.get("url", ""))):
                _log("Ablation", "Browser error page — AUT unreachable, aborting ablation")
                return None
            p_fresh = ctx.perceptor.perceive(state)
            injector = _build_injector(ctx, overlay=probe_payload)
            ctx._fill_navigated = False
            _fill_form_fields(ctx, state, injector)
            if not ctx._fill_navigated:
                _submit_form(ctx, state)
            _dismiss_overlays(ctx)
            error = _detect_validation_error(ctx)
            if not error:
                _log("Ablation",
                     f"Field [{field_role}] was the culprit — ablation fix succeeded!")
                return "FORM_SUCCESS"
            _log("Ablation", f"Modifying [{field_role}] didn't help: {error}")

        _log("Ablation", "All fields probed — no single-field fix found")

    return None


# ---------------------------------------------------------------------------
# Bidirectional Consistency — verify data on list page after success (P33)
# ---------------------------------------------------------------------------

def _verify_bidirectional(
    ctx: AgentContext, payload: Dict[str, str], form_url: str,
) -> bool:
    """After form success, navigate to list page to verify data actually saved.

    Heuristic: list page URL = form URL without /add, /edit, /new suffix,
    or the parent path.
    """
    parsed = urlparse(form_url)
    path = parsed.path

    list_candidates: List[str] = []
    for suffix in ("/add", "/edit", "/new", "/create"):
        if path.endswith(suffix):
            list_path = path[: -len(suffix)]
            list_candidates.append(f"{parsed.scheme}://{parsed.netloc}{list_path}")

    parent = path.rsplit("/", 1)[0]
    if parent and parent != path:
        list_candidates.append(f"{parsed.scheme}://{parsed.netloc}{parent}")

    verify_values = _extract_bidirectional_values(payload)
    if not verify_values:
        _log("Verify", "Bidirectional SKIP: payload only had generic/filter-like values")
        return False

    if not list_candidates:
        return True  # can't determine list page

    for list_url in list_candidates:
        try:
            ctx.runtime.browser.execute(ActionCommand(
                goal_id="verify_list", action_name="navigate",
                params={"url": list_url},
            ))
            state = ctx.runtime.browser.observe_state()
            page_text = str(state.get("html", "")).lower()

            for value in verify_values:
                if value.lower() in page_text:
                    _log("Verify", f"Bidirectional OK: '{value}' found on {list_url}")
                    return True

            _log("Verify", f"Bidirectional WARNING: submitted values not found on {list_url}")
        except Exception:
            pass

    return False


def _requires_bidirectional_confirmation(payload: Dict[str, str], form_url: str) -> bool:
    """Return True when transient/search-like successes should be verified before persistence."""
    path = urlparse(form_url).path.lower()
    if any(hint in path for hint in _STRICT_VERIFY_URL_HINTS):
        return True

    roles = {str(role or "").upper() for role in payload.keys()}
    return bool(roles) and roles.issubset({
        "SEARCH_QUERY", "NUMBER", "SELECT", "EMAIL", "USERNAME", "ACCOUNT", "USER",
    })


def _extract_bidirectional_values(payload: Dict[str, str]) -> List[str]:
    """Return only strong payload values that are meaningful to look up on a list page."""
    values: List[str] = []
    seen = set()
    for role, raw_value in payload.items():
        role_upper = str(role or "").upper()
        if role_upper in _VERIFY_IGNORE_ROLES:
            continue
        value = str(raw_value or "").strip()
        normalized = value.lower()
        if len(value) <= 3:
            continue
        if normalized in _VERIFY_GENERIC_VALUES:
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        values.append(value)
    return values


# ---------------------------------------------------------------------------
# DEAD_END detection & recovery (P33)
# ---------------------------------------------------------------------------

def _detect_dead_end(ctx: AgentContext) -> bool:
    """Check if agent is stuck — no new states for 3+ consecutive steps."""
    site_map_count = len(ctx.runtime.site_map.states)
    if site_map_count == ctx._last_state_count:
        ctx._consecutive_no_progress += 1
    else:
        ctx._consecutive_no_progress = 0
        ctx._last_state_count = site_map_count
    return ctx._consecutive_no_progress >= 3


def _recover_from_dead_end(ctx: AgentContext) -> str:
    """Recover from DEAD_END — go back, refresh, or navigate to known state."""
    from main import _frontier_url_rank, _log_plan
    if ctx.last_state_hash:
        ctx._dead_ends.add(ctx.last_state_hash)
        sn = ctx.runtime.site_map.states.get(ctx.last_state_hash)
        if sn:
            sn.dead_end = True
        _log("DeadEnd",
             f"State {ctx.last_state_hash[:8]} marked DEAD_END "
             f"after {ctx._consecutive_no_progress} steps without progress")
    ctx._consecutive_no_progress = 0

    browser = ctx.runtime.browser

    # Try browser back
    if hasattr(browser, 'page'):
        try:
            browser.page.go_back()
            _settle(browser.page, 5000)
            _log("DeadEnd", "Recovered via browser back")
            return "CONTINUE"
        except Exception:
            pass

    # Navigate to a known unexplored state
    site_map: DirectedGraph = ctx.runtime.site_map
    best_candidate = None
    best_score = float("-inf")
    for uid, sn in site_map.states.items():
        if uid in ctx._dead_ends or not sn.url or sn.is_virtual:
            continue
        if _normalize_url(sn.url) in ctx._visited_links:
            continue
        candidate_score = _frontier_url_rank(ctx, sn.url)
        if candidate_score > best_score:
            best_candidate = (uid, sn)
            best_score = candidate_score
    if best_candidate:
        uid, sn = best_candidate
        browser.execute(ActionCommand(
            goal_id="deadend_escape", action_name="navigate",
            params={"url": sn.url},
        ))
        _log("DeadEnd", f"Escaped to unexplored state {uid[:8]}: {sn.url} (score={best_score:.2f})")
        return "CONTINUE"

    # Fallback: root URL
    browser.execute(ActionCommand(
        goal_id="deadend_root", action_name="navigate",
        params={"url": ctx.aut_url},
    ))
    _log("DeadEnd", "Escaped to AUT root URL")
    return "CONTINUE"
