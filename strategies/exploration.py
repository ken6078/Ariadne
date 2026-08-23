"""Navigation, element registration, idle strategy."""
from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, List, Optional, TYPE_CHECKING
from urllib.parse import urljoin, urlparse

from agent_framework.page_perception import PagePerceptor
from core.logging import _log, _think
from core.classifiers import (
    classify_crud_intent as _classify_crud_intent,
    is_logout_url,
    normalize_url as _normalize_url,
    form_fingerprint as _form_fingerprint,
    classify_link_tier as _classify_link_tier,
    _SAVE_BUTTON_SELECTORS,
    _SAVE_BUTTON_TEXT_PATTERNS,
    _SKIP_ELEMENT_PATTERNS,
    _SKIP_LINK_PATTERNS,
    _CRUD_ACTION_PATTERNS,
)
from core.overlay import (
    dismiss_overlays as _dismiss_overlays,
    overlay_has_form_fields as _overlay_has_form_fields,
    has_visible_overlay as _has_visible_overlay,
)
from core.bdd_workflow_planner import plan_bdd_workflows
from agent_framework import (
    ActionCommand, CRUDIntent, DirectedGraph, InteractiveElement,
    Perception, PlanningNode, SemanticResourceViewport,
)
from infrastructure.browser_drivers import CapturedRequest

if TYPE_CHECKING:
    from main import AgentContext

# Cross-module strategy imports
from strategies.testing import _handle_generic_form


_HOVER_PROBE_TAGS = {"div", "span", "li", "nav", "ul"}
_HOVER_PROBE_SELECTORS_TRIED: set = set()
_NAV_TARGET_SELECTOR_RE = re.compile(r"^(#|\.|\[|[a-zA-Z]+\[)")
_NAV_TARGET_HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_WORKFLOW_ADD_RE = re.compile(
    r"\b(add|new|create|invite|request|apply|open|start|ajouter|nouveau|cr[eé]er)\b",
    re.IGNORECASE,
)
_WORKFLOW_EDIT_RE = re.compile(r"\b(edit|detail|view|manage|modify|update|open)\b", re.IGNORECASE)
_WORKFLOW_COMMIT_RE = re.compile(
    r"\b(save|submit|create|add|update|send|apply|confirm|approve|reject|accept)\b",
    re.IGNORECASE,
)
# Multi-step wizards advance with "Continue"/"Next", which is a commit of the
# current step even though it is not a save verb. Deliberately kept OUT of
# _WORKFLOW_COMMIT_RE: that regex also scores frontier affordances, where a
# pagination "Next page" must not read as a commit. Used only right after a
# successful widget interaction on the same page.
_WIZARD_ADVANCE_RE = re.compile(r"\b(continue|next|proceed|forward)\b", re.IGNORECASE)
_WORKFLOW_NEGATIVE_RE = re.compile(
    r"\b(toggle navigation|navbar|menu|cancel|back|close|delete|remove|reset|clear|logout|sign out|sign in|login)\b",
    re.IGNORECASE,
)
_IDLE_MODAL_HINT_RE = re.compile(
    r"\b(modal|dialog|popup|drawer|overlay|wizard|sheet)\b"
    r"|data-(?:bs-)?toggle\s*=\s*[\"'](?:modal|dropdown|popover)[\"']",
    re.IGNORECASE,
)
_IDLE_BUTTONISH_SELECTOR_RE = re.compile(
    r"\b(btn|button|clickable|action|trigger|menuitem|dropdown|option|tab|toggle|switch|"
    r"checkbox|radio|dialog|modal|popup|drawer|card|row|item|tile|avatar|icon|fab)\b"
    r"|role\s*=\s*[\"'](?:button|menuitem|option|tab|switch|checkbox|radio)[\"']",
    re.IGNORECASE,
)
_IDLE_GENERIC_CONTAINER_TAGS = frozenset({"div", "span", "section", "article", "li"})

# ---------------------------------------------------------------------------
# Navigation handlers
# ---------------------------------------------------------------------------


def _sanitize_llm_navigation_target(current_url: str, target: str) -> Optional[str]:
    raw = str(target or "").strip()
    if not raw:
        return None
    if _NAV_TARGET_SELECTOR_RE.match(raw):
        return None
    href_match = _NAV_TARGET_HREF_RE.search(raw)
    if href_match:
        raw = href_match.group(1).strip()
    if raw.startswith(("javascript:", "data:", "mailto:", "tel:", "phpstorm:")):
        return None
    return urljoin(current_url, raw)

def _handle_navigate_to_login(ctx: AgentContext, p: Perception) -> str:
    from main import _log_plan
    link = p.login_link
    assert link is not None
    nav_url = urljoin(p.url, link.href)
    _think(f"Not on a form page. Found login link: '{link.text}'")
    _log("Decision", f"Navigate -> {nav_url}")

    ctx.plan = [PlanningNode(goal="navigate_to_login", motivation=f"Page has login link '{link.text}'")]
    _log_plan(ctx)

    ctx.runtime.browser.execute(ActionCommand(
        goal_id="navigate_to_login", action_name="navigate", params={"url": nav_url},
    ))
    return "CONTINUE"


def _handle_fallback(ctx: AgentContext, p: Perception) -> str:
    from main import _log_plan
    fallback_url = urljoin(ctx.aut_url, "/login")
    _think(f"Unknown page type ({p.page_type.value}). No form or login link detected.")
    _log("Decision", f"Fallback navigate -> {fallback_url}")

    ctx.plan = [PlanningNode(goal="fallback_login", motivation="No form or login link found, try /login")]
    _log_plan(ctx)

    ctx.runtime.browser.execute(ActionCommand(
        goal_id="fallback", action_name="navigate", params={"url": fallback_url},
    ))
    return "CONTINUE"


# ---------------------------------------------------------------------------
# Exploration — visit unvisited navigation links to build coverage
# (URL normalization, form fingerprint, skip patterns → core/classifiers.py)
# ---------------------------------------------------------------------------


def _navigate_next_seed_url(ctx: AgentContext) -> str:
    """Try to navigate to the next unvisited seed URL from the knowledge base.

    Seed URLs are preconfigured admin/feature pages that the agent might
    not discover through natural link following (e.g. deep admin sections).

    Returns "CONTINUE" if navigated, "DONE" if all seed URLs exhausted.
    """
    from main import _log_plan
    seed_list = getattr(ctx, '_seed_url_list', [])
    if not seed_list:
        return "DONE"

    for seed_url in seed_list:
        from main import _is_action_on_cooldown, _is_actionability_route_on_cooldown, _is_blacklisted_page_family, _is_similarity_route_on_cooldown, _planned_navigation_block_reason, _role_allows_navigation
        norm = _normalize_url(seed_url)
        if not _role_allows_navigation(ctx, seed_url):
            ctx._seed_urls_visited.add(norm)
            _log("SeedURL", f"Skip role-blocked seed URL -> {seed_url}")
            continue
        if norm in ctx._seed_urls_visited:
            continue
        if norm in ctx._visited_links:
            ctx._seed_urls_visited.add(norm)
            continue
        if _is_blacklisted_page_family(ctx, seed_url):
            ctx._seed_urls_visited.add(norm)
            _log("BFS", f"Skip blacklisted family seed URL -> {seed_url}")
            continue
        block_reason = _planned_navigation_block_reason(ctx, seed_url)
        if block_reason:
            ctx._seed_urls_visited.add(norm)
            _log("SeedURL", f"Skip blocked seed URL ({block_reason}) -> {seed_url}")
            continue
        if _is_action_on_cooldown(ctx, action_type="navigate", source_url=ctx.aut_url, target=seed_url):
            ctx._seed_urls_visited.add(norm)
            _log("FailureMemory", f"Skip cooled seed URL -> {seed_url}")
            continue
        if _is_similarity_route_on_cooldown(ctx, seed_url):
            ctx._seed_urls_visited.add(norm)
            _log("SimRoute", f"Skip high-similarity cooled seed URL -> {seed_url}")
            continue
        if _is_actionability_route_on_cooldown(ctx, seed_url):
            ctx._seed_urls_visited.add(norm)
            _log("ActAware", f"Skip low-actionability cooled seed URL -> {seed_url}")
            continue

        ctx._seed_urls_visited.add(norm)
        ctx._visited_links.add(norm)
        _log("SeedURL", f"Navigate to seed URL -> {seed_url}")
        ctx.plan = [PlanningNode(
            goal="seed_url_explore",
            motivation=f"Visit preconfigured seed page: {seed_url}",
        )]
        _log_plan(ctx)
        from main import _begin_action_attempt
        _begin_action_attempt(
            ctx,
            action_type="navigate",
            source_url=ctx.runtime.browser.observe_state().get("url", ctx.aut_url),
            target=seed_url,
            reason="seed_url_explore",
        )
        ctx.runtime.browser.execute(ActionCommand(
            goal_id="seed_explore", action_name="navigate", params={"url": seed_url},
        ))
        return "CONTINUE"

    return "DONE"


# ---------------------------------------------------------------------------
# P44: Tab/Sub-section Exploration — discover and click through page tabs
# so that hidden content (and its links/forms) is revealed before BFS scans.
# Uses generic selectors: [role="tab"], .nav-tabs a, [data-toggle="tab"], etc.
# ---------------------------------------------------------------------------

# Generic CSS selectors that identify tab navigation elements
_TAB_SELECTORS = [
    '[role="tab"]',
    '.nav-tabs a',
    '.nav-tabs button',
    '.nav-pills a',
    '.nav-pills button',
    '[data-toggle="tab"]',
    '[data-bs-toggle="tab"]',
    '[data-toggle="pill"]',
    '[data-bs-toggle="pill"]',
    '.tab-nav a',
    '.tabs a',
]


def _explore_page_tabs(ctx: AgentContext) -> int:
    """Detect tab-like navigation on the current page and click each tab
    to reveal its content.  This ensures BFS link scanning picks up links
    hidden under inactive tabs (settings sub-pages, user profile sections, etc.).

    Fully generic — uses standard ARIA/Bootstrap/common CSS patterns.

    Returns the number of tabs clicked.
    """
    from main import _track_coverage
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return 0
    page = browser.page

    current_url = _normalize_url(str(page.url))
    tab_dedup_key = f"P44-tabs|{current_url}"
    if tab_dedup_key in ctx._interacted_url_selectors:
        return 0  # already explored tabs on this page

    # Collect all tab elements
    tab_elements = []
    seen_texts: set = set()
    for sel in _TAB_SELECTORS:
        try:
            els = page.query_selector_all(sel)
            for el in els:
                if not el.is_visible():
                    continue
                text = (el.text_content() or "").strip()
                if not text or len(text) > 60:
                    continue
                # Dedup by text to avoid re-clicking aliased selectors
                text_key = text.lower()
                if text_key in seen_texts:
                    continue
                seen_texts.add(text_key)
                tab_elements.append((el, text))
        except Exception:
            continue

    if len(tab_elements) < 2:
        # Not a tabbed page (need at least 2 tabs to be meaningful)
        return 0

    ctx._interacted_url_selectors.add(tab_dedup_key)
    _log("P44-Tabs", f"Detected {len(tab_elements)} tab(s) on {current_url}: "
         f"{[t for _, t in tab_elements]}")

    clicked = 0
    for el, text in tab_elements:
        try:
            # Skip the currently active tab
            aria_selected = el.get_attribute("aria-selected")
            classes = el.get_attribute("class") or ""
            if aria_selected == "true" or "active" in classes:
                continue

            _log("P44-Tabs", f"Clicking tab: '{text}'")
            el.click()
            clicked += 1

            # Wait for tab content to load
            try:
                page.wait_for_timeout(500)
            except Exception:
                pass

            new_state = _harvest_revealed_links(ctx, "P44-Tabs", f"Tab '{text}'")

            # Track coverage after each tab click
            try:
                _track_coverage(ctx, new_state)
            except Exception:
                pass
        except Exception:
            continue

    if clicked:
        _log("P44-Tabs", f"Explored {clicked} tab(s) on {current_url}")
    return clicked


# ---------------------------------------------------------------------------
# 4-Tier BFS helpers
# ---------------------------------------------------------------------------

def _bfs_enqueue(ctx: AgentContext, url: str, tier: int) -> None:
    """Push a URL into the appropriate tier queue."""
    from main import (
        _best_unfinished_workflow_url,
        _estimate_url_actionability_score,
        _is_actionability_route_on_cooldown,
        _is_blacklisted_page_family,
        _planned_navigation_block_reason,
        _role_allows_navigation,
        _is_similarity_route_on_cooldown,
        _unfinished_workflow_score,
        _workflow_same_entity_chain_block_reason,
        _workflow_commitment_url,
        _workflow_commitment_stage,
    )
    if is_logout_url(url):
        # Never let a logout route into the frontier — navigating to it ends the
        # session and triggers a re-auth loop (parabank: 222 Session-expired in one
        # run after early_breadth BFS'd to logout.htm). The idle/link filters catch
        # it elsewhere; this closes the BFS-enqueue path they missed.
        _log("BFS", f"Skip enqueue logout URL (ends the session) -> {url}")
        return
    if _is_blacklisted_page_family(ctx, url):
        _log("BFS", f"Skip enqueue blacklisted family -> {url}")
        return
    if not _role_allows_navigation(ctx, url):
        _log("BFS", f"Skip enqueue role-blocked route -> {url}")
        return
    block_reason = _planned_navigation_block_reason(ctx, url)
    if block_reason:
        _log("BFS", f"Skip enqueue blocked navigation ({block_reason}) -> {url}")
        return
    if _is_similarity_route_on_cooldown(ctx, url):
        _log("SimRoute", f"Skip enqueue cooled family -> {url}")
        return
    if _is_actionability_route_on_cooldown(ctx, url):
        _log("ActAware", f"Skip enqueue cooled low-actionability family -> {url}")
        return
    same_entity_block = _workflow_same_entity_chain_block_reason(ctx, url)
    if same_entity_block:
        _log("WorkflowChain", f"Skip enqueue cooled same-entity route ({same_entity_block}) -> {url}")
        return
    commit_url = _workflow_commitment_url(ctx)
    commit_stage = _workflow_commitment_stage(ctx, commit_url) if commit_url else ""
    unfinished_score = _unfinished_workflow_score(ctx, url)
    actionability_score = _estimate_url_actionability_score(url)
    if actionability_score <= -2 and tier < 3:
        tier += 1
        _log("ActAware", f"Demote low-actionability URL -> {url} (score={actionability_score}, tier={tier})")
    if commit_url and commit_stage in {"locked", "llm"}:
        normalized = _normalize_url(url)
        if normalized == commit_url and tier > 1:
            tier -= 1
            _log("WorkflowCommit", f"Promote committed workflow URL -> {url} ({commit_stage}, tier={tier})")
        elif unfinished_score <= 0 and tier < 3:
            tier += 1
            _log("WorkflowCommit", f"Defer URL while workflow is active -> {url} ({commit_url}:{commit_stage}, tier={tier})")
    elif unfinished_score >= 2.5 and tier > 1:
        tier -= 1
        _log("WorkflowCommit", f"Promote unfinished workflow URL -> {url} (score={unfinished_score:.2f}, tier={tier})")
    if tier <= 1:
        ctx._bfs_tier1.append(url)
    elif tier == 2:
        ctx._bfs_tier2.append(url)
    else:
        ctx._bfs_tier3.append(url)


def _bfs_dequeue(ctx: AgentContext, *, new_family_only: bool = False) -> Optional[str]:
    """Pop the highest-priority URL: Tier 1 → Tier 2 → Tier 3.

    Returns None if all queues are empty.
    """
    from main import (
        _best_unfinished_workflow_url,
        _frontier_url_rank,
        _page_family_key,
        _unfinished_workflow_score,
        _workflow_commitment_url,
        _workflow_commitment_stage,
    )
    visited_families = {
        _page_family_key(url)
        for url in getattr(ctx, "_visited_links", set()) or set()
        if url
    }

    commit_url = _workflow_commitment_url(ctx)
    commit_stage = _workflow_commitment_stage(ctx, commit_url) if commit_url else ""
    if commit_url and commit_stage in {"locked", "llm"}:
        committed_candidate = None
        committed_queue = None
        for q in (ctx._bfs_tier1, ctx._bfs_tier2, ctx._bfs_tier3):
            for candidate in list(q):
                if _normalize_url(candidate) != commit_url:
                    continue
                committed_candidate = candidate
                committed_queue = q
                break
            if committed_candidate:
                break
        if committed_candidate and committed_queue is not None:
            committed_queue.remove(committed_candidate)
            ctx._bfs_tier1.appendleft(committed_candidate)
    else:
        unfinished_url = _best_unfinished_workflow_url(ctx)
        if unfinished_url:
            unfinished_candidate = None
            unfinished_queue = None
            for q in (ctx._bfs_tier1, ctx._bfs_tier2, ctx._bfs_tier3):
                for candidate in list(q):
                    if _normalize_url(candidate) != unfinished_url:
                        continue
                    unfinished_candidate = candidate
                    unfinished_queue = q
                    break
                if unfinished_candidate:
                    break
            if unfinished_candidate and unfinished_queue is not None:
                unfinished_queue.remove(unfinished_candidate)
                ctx._bfs_tier1.appendleft(unfinished_candidate)

    for q in (ctx._bfs_tier1, ctx._bfs_tier2, ctx._bfs_tier3):
        while q:
            from main import (
                _consume_supervisor_recovery_candidate,
                _is_action_on_cooldown,
                _is_actionability_route_on_cooldown,
                _is_blacklisted_page_family,
                _is_write_saturated,
                _planned_navigation_block_reason,
                _role_allows_navigation,
                _is_similarity_route_on_cooldown,
                _is_supervisor_recovery_candidate,
                _supervisor_recovery_candidate_blocked,
                _workflow_same_entity_chain_block_reason,
            )

            commit_active = bool(commit_url and commit_stage in {"locked", "llm"})
            live_commit_present = False
            if commit_active:
                live_commit_present = any(
                    _normalize_url(candidate) == commit_url
                    for candidate in list(ctx._bfs_tier1) + list(ctx._bfs_tier2) + list(ctx._bfs_tier3)
                )

            survivors = []
            best_url = None
            best_score = float("-inf")
            best_idx = -1
            # Diagnostic: the best candidate whose route family has never been
            # entered, tracked alongside the winner. The novelty boost is capped
            # at +4.5 while live-workflow scoring reaches +8, so a never-seen
            # feature area can lose every single time without leaving a trace —
            # gadael queued all 12 Admin menu routes and visited 3 of them.
            best_novel_url = None
            best_novel_score = float("-inf")

            for idx, url in enumerate(list(q)):
                normalized = _normalize_url(url)
                if _supervisor_recovery_candidate_blocked(ctx, normalized):
                    _log("Supervisor", f"Skip blocked recovery candidate -> {url}")
                    continue
                supervisor_candidate = _is_supervisor_recovery_candidate(ctx, normalized)
                unfinished_score = _unfinished_workflow_score(ctx, url)
                if normalized in ctx._visited_links and unfinished_score <= 0 and not supervisor_candidate:
                    continue
                if normalized in ctx._error_page_memory:
                    continue
                # Saturation-aware frontier: a URL whose write path is exhausted has no
                # productive work left — the action layer already skips it, so the
                # navigation layer must stop routing there (else the agent bounces:
                # frontier → saturated form → action-skip → dead-end → frontier). Single
                # productivity signal shared by both layers. (Supervisor recovery exempt.)
                if not supervisor_candidate and _is_write_saturated(ctx, url):
                    continue
                if _is_blacklisted_page_family(ctx, url):
                    _log("BFS", f"Skip dequeue blacklisted family -> {url}")
                    continue
                if not _role_allows_navigation(ctx, url):
                    _log("BFS", f"Skip dequeue role-blocked route -> {url}")
                    continue
                block_reason = _planned_navigation_block_reason(ctx, url)
                if block_reason:
                    _log("BFS", f"Skip dequeue blocked navigation ({block_reason}) -> {url}")
                    continue
                if _is_similarity_route_on_cooldown(ctx, url) and not supervisor_candidate:
                    _log("SimRoute", f"Skip cooled BFS family -> {url}")
                    continue
                if _is_actionability_route_on_cooldown(ctx, url) and not supervisor_candidate:
                    _log("ActAware", f"Skip cooled BFS low-actionability family -> {url}")
                    continue
                same_entity_block = _workflow_same_entity_chain_block_reason(ctx, url)
                if same_entity_block and not supervisor_candidate:
                    _log("WorkflowChain", f"Skip dequeue cooled same-entity route ({same_entity_block}) -> {url}")
                    continue
                if (
                    _is_action_on_cooldown(ctx, action_type="navigate", source_url=ctx.aut_url, target=url)
                    and not supervisor_candidate
                ):
                    _log("FailureMemory", f"Skip cooled BFS URL -> {url}")
                    continue
                survivors.append(url)
                if new_family_only and _page_family_key(normalized) in visited_families:
                    continue
                if commit_active and live_commit_present and normalized != commit_url:
                    continue
                candidate_score = _frontier_url_rank(ctx, url)
                try:
                    from main import _frontier_unvisited_family_novelty_boost
                    if _frontier_unvisited_family_novelty_boost(ctx, url) > 0.0 \
                            and candidate_score > best_novel_score:
                        best_novel_url = url
                        best_novel_score = candidate_score
                except Exception:
                    pass
                if (
                    candidate_score > best_score
                    or (candidate_score == best_score and (best_idx < 0 or idx < best_idx))
                ):
                    best_url = url
                    best_score = candidate_score
                    best_idx = idx

            q.clear()
            q.extend(survivors)

            if best_url and best_novel_url and best_novel_url != best_url:
                _log(
                    "FrontierRank",
                    f"passed over never-entered family {best_novel_url} "
                    f"(score={best_novel_score:.2f}) for {best_url} (score={best_score:.2f}, "
                    f"margin={best_score - best_novel_score:.2f})",
                )

            if best_url:
                try:
                    q.remove(best_url)
                except ValueError:
                    pass
                consumed = _consume_supervisor_recovery_candidate(ctx, best_url)
                if consumed:
                    _log(
                        "Supervisor",
                        f"BFS accepted recovery candidate -> {best_url} "
                        f"(kind={consumed.get('target_kind')}, score={consumed.get('score')}, "
                        f"reason={consumed.get('reason')})",
                    )
                return best_url

            if commit_active and live_commit_present:
                # The committed URL no longer looks viable, so don't let stale
                # commitment gating starve the rest of the frontier forever.
                commit_url = ""
                commit_stage = ""
                continue
            break
    return None


def _bfs_total_size(ctx: AgentContext) -> int:
    return len(ctx._bfs_tier1) + len(ctx._bfs_tier2) + len(ctx._bfs_tier3)


def _bfs_higher_tiers_pending(ctx: AgentContext, than_tier: int) -> bool:
    """Return True if any tier < than_tier still has pending URLs."""
    for t, q in [(1, ctx._bfs_tier1), (2, ctx._bfs_tier2)]:
        if t >= than_tier:
            break
        if q:
            return True
    return False


def _harvest_revealed_links(ctx: AgentContext, tag: str, what: str) -> Dict[str, Any]:
    """Re-observe the page and queue whatever links just became reachable.

    Shared by the two disclosure controls — tabs and menu roots — because the
    reason for clicking either is the same: their contents do not exist in the
    DOM until they are opened, so no link-following path can see them.
    """
    browser = ctx.runtime.browser
    new_state = browser.observe_state()
    _register_page_elements(ctx, new_state)

    aut_origin = urlparse(ctx.aut_url).netloc
    new_html = str(new_state.get("html") or "")
    # PagePerceptor, not the viewport: get_actionable_elements never emits an
    # href key at all — the URL survives only inside the selector string — so the
    # `c.get("href")` this used to read was empty for every candidate and nothing
    # was ever queued. P44-Tabs appears in 234 run logs and "revealed N new
    # link(s)" in none of them: the tab handler has been clicking tabs and
    # discarding everything they revealed for the whole life of the project.
    enqueued = 0
    for link in PagePerceptor()._extract_links(new_html):
        href = link.href
        if not href:
            continue
        full_url = urljoin(str(new_state.get("url", "")), href)
        if urlparse(full_url).netloc != aut_origin:
            continue
        if _normalize_url(full_url) in ctx._visited_links:
            continue
        _bfs_enqueue(ctx, full_url, _classify_link_tier(link.text, href))
        enqueued += 1
    if enqueued:
        _log(tag, f"{what} revealed {enqueued} new link(s)")
    return new_state


# A menu root discloses navigation rather than performing it, and its entries do
# not exist in the DOM until it is opened. Measured on gadael: the Admin menu is
# `<a href="" bs-dropdown="menu.admin">`, its items are rendered by the directive
# on click, and a 30-minute run opened it zero times — leaving 74 of the app's 90
# routes unvisited, 50 of them under that one menu. agilefant's `Actions` button
# and 4gaboards' board menus have the same shape, so this is matched structurally
# and names no application.
_MENU_ROOT_SELECTORS = (
    '[data-toggle="dropdown"]',
    '[data-bs-toggle="dropdown"]',
    '[bs-dropdown]',
    'a.dropdown-toggle',
    'button.dropdown-toggle',
    '[aria-haspopup="true"]',
    '[aria-haspopup="menu"]',
)


def _explore_menu_roots(ctx: AgentContext) -> int:
    """Open each unopened menu root once per route, to reveal what it hides."""
    if str(os.environ.get("DISABLE_MENU_ROOT_REVEAL", "")).strip().lower() in {"1", "true", "yes"}:
        return 0
    page = getattr(ctx.runtime.browser, "page", None)
    if page is None:
        return 0

    # A menu root is often `<a href="">`. Where the framework calls
    # preventDefault (gadael's bs-dropdown does) the click is inert; where it
    # does not, the anchor reloads the page — which would discard a part-filled
    # wizard. Cheap to avoid: leave routes alone while a workflow is in flight.
    url = str(getattr(page, "url", "") or "")
    try:
        from core import workflow_funnel as _wf

        entry = (getattr(ctx, "_workflow_funnel", None) or {}).get(_wf._route_of(url))
        stages = entry.get("stages") or {} if isinstance(entry, dict) else {}
        if (stages.get("filled", 0) or stages.get("widget", 0)) and not stages.get("committed", 0):
            return 0
    except Exception:
        pass

    route = _logical_route_path(url)
    opened_before = getattr(ctx, "_menu_roots_opened", None)
    if not isinstance(opened_before, set):
        opened_before = set()
        ctx._menu_roots_opened = opened_before

    budget = max(0, int(os.environ.get("MENU_ROOT_REVEAL_MAX", "4") or 0))

    # One element commonly matches several of the selectors — gadael's roots are
    # both `[bs-dropdown]` and `a.dropdown-toggle` — so gather first and dedupe
    # on the element itself. Keying on the selector string instead opened every
    # such menu twice, and against the real application that spent the whole
    # 4-click budget on 2 menus.
    candidates = []
    marks: set = set()
    for selector in _MENU_ROOT_SELECTORS:
        try:
            found = page.query_selector_all(selector)
        except Exception:
            continue
        for el in found:
            try:
                mark = el.evaluate("e => e.outerHTML")[:400]
            except Exception:
                continue
            if mark in marks:
                continue
            marks.add(mark)
            candidates.append(el)

    clicked = 0
    seen: set = set()
    for el in candidates:
        if clicked >= budget:
            break
        try:
            label = (el.inner_text() or el.get_attribute("aria-label") or "").strip()[:40]
            key = f"{route}|{label}"
            if key in opened_before or key in seen:
                continue
            seen.add(key)
            # Already-open menus have nothing left to disclose.
            if (el.get_attribute("aria-expanded") or "").lower() == "true":
                continue
            if not el.is_visible():
                continue
            el.click(timeout=2000)
            page.wait_for_timeout(400)
        except Exception:
            continue
        opened_before.add(key)
        clicked += 1
        _log("MenuReveal", f"opened menu root '{label or '(unlabelled)'}' on {route}")
        try:
            _harvest_revealed_links(ctx, "MenuReveal", f"Menu '{label or '(unlabelled)'}'")
        except Exception:
            pass
        # Leave the page as it was found: an open menu overlays the content
        # and would make the next perception snapshot describe the menu
        # rather than the page.
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(120)
        except Exception:
            pass

    if clicked:
        _log("MenuReveal", f"opened {clicked} menu root(s) on {route}")
    return clicked


def _enqueue_current_page_links(ctx: AgentContext, p: Perception, state: Dict[str, Any]) -> int:
    """Discover one page's same-origin links and add them to BFS once."""
    from main import (
        _page_cluster_scan_budget,
        _record_page_cluster_observation,
        _similarity_route_family_key,
    )

    aut_origin = urlparse(ctx.aut_url).netloc
    _explore_page_tabs(ctx)
    _explore_menu_roots(ctx)
    _record_page_cluster_observation(ctx, state, p)

    current_norm = _normalize_url(p.url)
    if current_norm in ctx._bfs_scanned_pages:
        return 0

    ctx._bfs_scanned_pages.add(current_norm)
    scan_budget, near_duplicate_mode = _page_cluster_scan_budget(ctx, state, p)
    tier_counts = {1: 0, 2: 0, 3: 0, 4: 0}
    sampled_families: set[str] = set()
    for link in p.links:
        combined = f"{link.href} {link.text}".lower()
        if any(pat in combined for pat in _SKIP_LINK_PATTERNS):
            continue
        full_url = urljoin(p.url, link.href)
        if is_logout_url(full_url):  # e.g. "?logout=1" that token skip-list misses
            continue
        if full_url.startswith("webcal://"):
            full_url = "http://" + full_url[len("webcal://"):]
        if urlparse(full_url).netloc != aut_origin:
            continue
        normalized = _normalize_url(full_url)
        if normalized in ctx._visited_links or normalized in ctx._error_page_memory:
            continue
        nav_key = f"{current_norm}|{link.href}"
        if nav_key in ctx._explored_nav:
            continue
        if near_duplicate_mode:
            link_family = _similarity_route_family_key(full_url)
            if link_family in sampled_families:
                continue
        ctx._explored_nav.add(nav_key)
        tier = _classify_link_tier(link.text, link.href)
        _bfs_enqueue(ctx, full_url, tier)
        tier_counts[tier] += 1
        if near_duplicate_mode:
            sampled_families.add(_similarity_route_family_key(full_url))
            if sum(tier_counts.values()) >= scan_budget:
                break

    total_enqueued = sum(tier_counts.values())
    if total_enqueued:
        duplicate_note = " [near-duplicate cap]" if near_duplicate_mode else ""
        _log("BFS", f"Enqueued {total_enqueued} link(s) from {p.url} "
             f"(T1={tier_counts[1]} T2={tier_counts[2]} T3={tier_counts[3]} T4={tier_counts[4]}) "
             f"(queue total: {_bfs_total_size(ctx)}){duplicate_note}")
    return total_enqueued


def _canonical_frontier_url(current_url: str, raw_url: str) -> str:
    url = urljoin(current_url, str(raw_url or "").strip())
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc and not parsed.path and parsed.fragment:
        return f"{parsed.scheme}://{parsed.netloc}/#{parsed.fragment}"
    return url


def _graph_frontier_priority_url(ctx: AgentContext, p: Perception) -> Optional[str]:
    from main import _role_allows_navigation

    graph = getattr(ctx, "_graph_plan_context_latest", {}) or {}
    hints = graph.get("frontier_hints") or []
    if not isinstance(hints, list):
        return None

    seen = getattr(ctx, "_frontier_priority_graph_seen", None)
    if not isinstance(seen, set):
        seen = set()
        setattr(ctx, "_frontier_priority_graph_seen", seen)

    current_norm = _normalize_url(p.url)
    aut_origin = urlparse(ctx.aut_url).netloc
    for hint in hints:
        if not isinstance(hint, dict):
            continue
        url = _canonical_frontier_url(p.url, str(hint.get("url") or ""))
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.netloc and parsed.netloc != aut_origin:
            continue
        norm = _normalize_url(url)
        if norm == current_norm or norm in seen or norm in getattr(ctx, "_error_page_memory", set()):
            continue
        if not _role_allows_navigation(ctx, norm):
            continue
        if norm in getattr(ctx, "_visited_links", set()):
            continue
        seen.add(norm)
        return url
    return None


def _logical_route_path(url: str) -> str:
    parsed = urlparse(str(url or ""))
    if parsed.fragment:
        return parsed.fragment if parsed.fragment.startswith("/") else f"/{parsed.fragment}"
    return parsed.path or "/"


def _funnel_mark(ctx: AgentContext, p: Any, stage: str) -> None:
    """Record workflow progress without letting instrumentation break a run."""
    try:
        from core import workflow_funnel as _wf

        _wf.mark(ctx, str(getattr(p, "url", "") or ""), stage)
    except Exception:
        pass


def _widget_teacher_cooldown_reason(ctx: AgentContext, *keys: str) -> str:
    cooldowns = getattr(ctx, "_widget_teacher_cooldowns", None)
    if not isinstance(cooldowns, dict) or not keys:
        return ""
    current_step = int(getattr(ctx, "_current_step", 0) or 0)
    expired: List[str] = []
    for key in keys:
        clean = str(key or "").strip()
        if not clean:
            continue
        entry = cooldowns.get(clean)
        if not isinstance(entry, dict):
            continue
        until_step = int(entry.get("until_step", 0) or 0)
        if until_step <= current_step:
            expired.append(clean)
            continue
        return str(entry.get("reason") or clean)
    for key in expired:
        cooldowns.pop(key, None)
    return ""


def _graph_frontier_hint_url(
    ctx: AgentContext,
    p: Perception,
    *,
    prefer_admin: bool = False,
) -> Optional[str]:
    from main import _role_allows_navigation

    """Return a graph frontier URL without consuming the frontier-priority cursor.

    Widget recovery uses this as a conservative escape hatch.  When an admin
    form is stalled, navigating to another known frontier is usually safer than
    clicking a Cancel/Back control that may leave the authenticated workflow.
    """
    graph = getattr(ctx, "_graph_plan_context_latest", {}) or {}
    hints = graph.get("frontier_hints") or []
    if not isinstance(hints, list):
        return None

    current_norm = _normalize_url(p.url)
    aut_origin = urlparse(ctx.aut_url).netloc
    scored: List[tuple[int, str]] = []
    for hint in hints:
        if not isinstance(hint, dict):
            continue
        url = _canonical_frontier_url(p.url, str(hint.get("url") or ""))
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.netloc and parsed.netloc != aut_origin:
            continue
        norm = _normalize_url(url)
        if norm == current_norm or norm in getattr(ctx, "_error_page_memory", set()):
            continue
        if not _role_allows_navigation(ctx, norm):
            continue
        route = _logical_route_path(url)
        current_role = str(getattr(ctx, "_current_role", "") or "").strip().lower()
        if current_role and current_role not in {"primary", "admin"} and "/admin" in route:
            continue
        if _widget_teacher_cooldown_reason(ctx, f"admin_frontier|{route}", f"admin_frontier_target|{norm}"):
            continue
        score = 0
        if prefer_admin and "/admin" in route:
            score += 50
        elif prefer_admin and any("/admin" in _logical_route_path(str(item.get("url") or "")) for item in hints if isinstance(item, dict)):
            continue
        score += min(int(hint.get("max_element_count") or 0), 30) * 2
        score -= int(hint.get("state_count") or 0) * 6
        score -= int(hint.get("dead_end_count") or 0) * 100
        if norm in getattr(ctx, "_visited_links", set()):
            score -= 8
        scored.append((score, url))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def _handle_frontier_priority(
    ctx: AgentContext,
    p: Perception,
    state: Dict[str, Any],
    *,
    reason: str,
) -> str:
    """Navigate to an unvisited route family before local work consumes budget."""
    from main import _begin_action_attempt, _log_plan

    _enqueue_current_page_links(ctx, p, state)
    next_url = _bfs_dequeue(ctx, new_family_only=True)
    source = "bfs"
    if not next_url:
        next_url = _graph_frontier_priority_url(ctx, p)
        source = "graph"
    if not next_url:
        return "DONE"
    next_url = _canonical_frontier_url(p.url, next_url)

    from main import _is_write_saturated
    if is_logout_url(next_url):
        # A logout route reached here via the graph-frontier path (bypassing enqueue);
        # navigating to it would log the agent out. Mark visited and skip.
        ctx._visited_links.add(_normalize_url(next_url))
        _log("FrontierPolicy", f"{reason}: skipping logout URL {next_url}")
        return "CONTINUE"
    if _is_write_saturated(ctx, next_url):
        # Belt for the graph-frontier path: don't navigate to a write-saturated form
        # (the action layer would skip it → dead-end bounce). Mark visited so it isn't
        # re-selected, and let the next step pick an unsaturated target.
        ctx._visited_links.add(_normalize_url(next_url))
        _log("FrontierPolicy", f"{reason}: skipping write-saturated URL {next_url}")
        return "CONTINUE"

    ctx._visited_links.add(_normalize_url(next_url))
    _log("FrontierPolicy", f"{reason}: navigate {source} frontier -> {next_url} "
         f"(queue remaining: {_bfs_total_size(ctx)})")
    ctx.plan = [PlanningNode(
        goal="frontier_priority_explore",
        motivation=f"{reason}: prefer unvisited route family frontier before local work",
    )]
    _log_plan(ctx)
    _begin_action_attempt(
        ctx,
        action_type="navigate",
        source_url=p.url,
        target=next_url,
        reason=f"frontier_priority:{reason}",
    )
    ctx.runtime.browser.execute(ActionCommand(
        goal_id="frontier_priority", action_name="navigate", params={"url": next_url},
    ))
    return "CONTINUE"


def _widget_text(element: Dict[str, Any]) -> str:
    return " ".join(
        str(element.get(key) or "")
        for key in ("text", "aria_label", "title", "placeholder", "name", "id", "selector")
    ).strip()


def _widget_teacher_option_value(ctx: AgentContext, selector: str) -> str:
    page = getattr(ctx.runtime.browser, "page", None)
    if page is None:
        return ""
    try:
        value = page.evaluate(
            """(selector) => {
                const el = document.querySelector(selector);
                if (!el || String(el.tagName || '').toLowerCase() !== 'select') {
                    return '';
                }
                const current = String(el.value || '');
                const options = Array.from(el.options || []).filter((option) => {
                    if (option.disabled) return false;
                    const value = String(option.value || '').trim();
                    const text = String(option.textContent || '').trim();
                    if (!value && !text) return false;
                    return value !== current;
                });
                const preferred = options.find((option) => String(option.value || '').trim());
                const chosen = preferred || options[0];
                return chosen ? String(chosen.value || chosen.textContent || '').trim() : '';
            }""",
            selector,
        )
        return str(value or "").strip()
    except Exception as exc:
        _log("WidgetTeacher", f"option scan failed for {selector}: {exc}")
        return ""


def _failure_repair_enabled(ctx: AgentContext) -> bool:
    return bool(getattr(ctx, "enable_failure_abstraction", True)) and bool(
        getattr(ctx, "enable_failure_repair_policy", True)
    )


def _record_failure_repair(
    ctx: AgentContext,
    *,
    abstraction: str,
    recipe: str,
    target: str,
    success: bool,
    action: str,
    detail: str = "",
) -> None:
    ctx._failure_repair_attempts = int(getattr(ctx, "_failure_repair_attempts", 0) or 0) + 1
    if success:
        ctx._failure_repair_successes = int(getattr(ctx, "_failure_repair_successes", 0) or 0) + 1
    ctx._failure_repair_last = {
        "step": int(getattr(ctx, "_current_step", 0) or 0),
        "abstraction": abstraction,
        "recipe": recipe,
        "target": target[:240],
        "action": action,
        "success": bool(success),
        "detail": detail[:240],
    }
    _log(
        "FailureRepair",
        f"{'success' if success else 'failed'} {abstraction} via {action} "
        f"recipe={recipe} target={target[:80]}",
    )


def _repair_overlay_intercepted(ctx: AgentContext, recipe: str, target: str) -> bool:
    if not _failure_repair_enabled(ctx):
        return False
    page = getattr(ctx.runtime.browser, "page", None)
    if page is None:
        return False
    repair_action = ""
    detail = ""
    try:
        candidates = [
            ".modal.show button:has-text('Cancel')",
            ".modal.show button:has-text('Close')",
            ".modal.show .close",
            "[role='dialog'] button:has-text('Cancel')",
            "[role='dialog'] button:has-text('Close')",
            "[role='dialog'] .close",
        ]
        for selector in candidates:
            try:
                loc = page.locator(selector).first
                if loc.count() and loc.is_visible(timeout=500):
                    loc.click(timeout=2500)
                    page.wait_for_timeout(500)
                    repair_action = f"click:{selector}"
                    _record_failure_repair(
                        ctx,
                        abstraction="overlay_intercepted",
                        recipe=recipe,
                        target=target,
                        success=True,
                        action=repair_action,
                    )
                    return True
            except Exception:
                continue
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        repair_action = "press:Escape"
        _record_failure_repair(
            ctx,
            abstraction="overlay_intercepted",
            recipe=recipe,
            target=target,
            success=True,
            action=repair_action,
        )
        return True
    except Exception as exc:
        detail = str(exc)
        _record_failure_repair(
            ctx,
            abstraction="overlay_intercepted",
            recipe=recipe,
            target=target,
            success=False,
            action=repair_action or "overlay_repair",
            detail=detail,
        )
        return False


def _commit_after_widget_change(ctx: AgentContext, recipe: str, target: str) -> bool:
    """After a successful local widget change, commit it if a visible save/apply button exists."""
    if not _failure_repair_enabled(ctx):
        return False
    page = getattr(ctx.runtime.browser, "page", None)
    if page is None:
        return False
    try:
        buttons = page.query_selector_all("button, input[type='submit'], input[type='button']")
        for btn in buttons:
            try:
                if not btn.is_visible():
                    continue
                text = (btn.text_content() or btn.get_attribute("value") or "").strip()
                if not text or _WORKFLOW_NEGATIVE_RE.search(text):
                    continue
                if not (_WORKFLOW_COMMIT_RE.search(text) or _WIZARD_ADVANCE_RE.search(text)):
                    continue
                _log("FailureRepair", f"commit-after-widget: clicking '{text}' after {recipe}")
                try:
                    from core import workflow_funnel as _wf
                    _wf.mark(ctx, str(getattr(page, "url", "") or ""), "clicked_advance")
                except Exception:
                    pass
                btn.click()
                page.wait_for_timeout(700)
                _record_failure_repair(
                    ctx,
                    abstraction="toggle_no_commit" if recipe == "toggle_control" else "state_unchanged",
                    recipe=recipe,
                    target=target,
                    success=True,
                    action=f"commit:{text[:60]}",
                )
                return True
            except Exception:
                continue
    except Exception as exc:
        _record_failure_repair(
            ctx,
            abstraction="toggle_no_commit" if recipe == "toggle_control" else "state_unchanged",
            recipe=recipe,
            target=target,
            success=False,
            action="commit_after_widget",
            detail=str(exc),
        )
    return False


def _select_after_open_chooser(ctx: AgentContext, target: str, expected_url: str = "") -> bool:
    if not _failure_repair_enabled(ctx):
        return False
    page = getattr(ctx.runtime.browser, "page", None)
    if page is None:
        return False
    try:
        # Re-sync to the page that actually holds the widget. The teacher decides from a
        # perception snapshot, but the live browser page can have moved on (frontier
        # navigation) before we act — so if the live URL differs from the perceived one,
        # navigate back and wait for the control to render before opening it.
        if expected_url:
            try:
                if str(getattr(page, "url", "") or "").rstrip("/") != str(expected_url).rstrip("/"):
                    page.goto(expected_url, wait_until="networkidle", timeout=8000)
            except Exception:
                pass
            try:
                page.wait_for_selector(".Select-control", timeout=3000)
            except Exception:
                pass
    except Exception:
        pass
    try:
        # react-select (KeystoneJS admin) exposes only a click-intercepted value-item span to
        # the observer; its menu opens on a REAL click of the .Select-control (a synthetic
        # mousedown does not work). Open the control that owns the target (else the first
        # control) with a Playwright click before looking for options.
        try:
            ctrl = None
            try:
                handle = page.query_selector(target)
                if handle is not None:
                    eh = handle.evaluate_handle(
                        "e => e.closest('.Select-control') || "
                        "(e.closest('.Select') && e.closest('.Select').querySelector('.Select-control'))"
                    )
                    ctrl = eh.as_element() if eh else None
            except Exception:
                ctrl = None
            if ctrl is None:
                ctrl = page.query_selector(".Select-control")
            if ctrl is not None:
                # force=True: the control is under a click-intercepting overlay in-agent, so
                # bypass the actionability check (which made the plain click fail → menu never
                # opened → no options).
                ctrl.click(timeout=2000, force=True)
                page.wait_for_timeout(400)
        except Exception:
            pass
        # MENU options first. react-select's *current value* span also carries
        # role=option (#react-select-N--value-item) even when closed, so a bare
        # "[role=option]" clicks the value display and never the menu — target the menu
        # container explicitly and exclude value-items from the generic role selector.
        # Current value — pick an option DIFFERENT from it. Selecting the value already
        # shown ("Draft" when the field is Draft) changes nothing and exercises no new
        # onChange/save code, so it must be skipped to get a real state transition.
        current_val = ""
        try:
            _cv = page.query_selector(".Select-value-label, .Select-value, .Select-placeholder")
            current_val = ((_cv.inner_text(timeout=500) if _cv else "") or "").strip().lower()
        except Exception:
            current_val = ""
        selectors = [
            ".Select-menu-outer .Select-option",  # react-select v1 (KeystoneJS admin)
            ".Select-menu .Select-option",
            ".Select-option",
            ".dropdown-menu li:not(.disabled) a",
            ".dropdown-menu button:not([disabled])",
            "ul[role='listbox'] li",
            "[role='option']:not([id*='value'])",
        ]
        for selector in selectors:
            loc = page.locator(selector)
            count = min(8, loc.count())
            for idx in range(count):
                item = loc.nth(idx)
                try:
                    if not item.is_visible(timeout=500):
                        continue
                    text = (item.inner_text(timeout=500) or "").strip()
                    if not text or _WORKFLOW_NEGATIVE_RE.search(text):
                        continue
                    # Skip the option that is already selected — picking it changes nothing
                    # and exercises no onChange/save code. react-select marks the current
                    # option with .is-selected / aria-selected; the value-text match is a
                    # backup for other dropdown libs.
                    try:
                        _cls = (item.get_attribute("class") or "")
                        _asel = (item.get_attribute("aria-selected") or "").lower()
                    except Exception:
                        _cls, _asel = "", ""
                    if "is-selected" in _cls or _asel == "true":
                        continue
                    if current_val and text.strip().lower() == current_val:
                        continue  # skip the already-selected value → force a real change
                    item.click(timeout=2500, force=True)
                    page.wait_for_timeout(500)
                    _record_failure_repair(
                        ctx,
                        abstraction="requires_open_then_select",
                        recipe="open_chooser",
                        target=target,
                        success=True,
                        action=f"choose:{text[:60]}",
                    )
                    return True
                except Exception:
                    continue
    except Exception as exc:
        _record_failure_repair(
            ctx,
            abstraction="requires_open_then_select",
            recipe="open_chooser",
            target=target,
            success=False,
            action="select_after_open_chooser",
            detail=str(exc),
        )
    return False


# Repeated, similarly sized sibling shapes inside an SVG are how the web draws a
# SELECTABLE GRID: timeline day columns, calendar cells, gantt bars, heat-map
# tiles. They carry click handlers but expose NO form control, so field-filling
# and the select/checkbox/chooser recipes can never reach them — the agent sees
# only the surrounding text inputs and buttons.
#
# The detection below is deliberately structural (shape repetition + size
# similarity) rather than app-specific: it names no framework, class or route,
# so any AUT drawing a selectable grid is covered by the same rule.
_GRAPHIC_GRID_PROBE = r"""() => {
  const SHAPES = ['rect', 'path', 'circle', 'polygon', 'ellipse'];
  const groups = new Map();
  for (const svg of document.querySelectorAll('svg')) {
    for (const node of svg.querySelectorAll(SHAPES.join(','))) {
      const b = node.getBoundingClientRect();
      if (b.width < 5 || b.height < 5) continue;                 // decoration
      if (b.width * b.height < 120) continue;                    // too small to aim at
      if (b.bottom < 0 || b.top > innerHeight) continue;          // off-screen
      // Bucket by drawn identity + coarse size: members of one grid are drawn by
      // the same code path and share dimensions.
      const cls = node.getAttribute('class') || '';
      const key = [node.tagName, cls,
                   Math.round(b.width / 5), Math.round(b.height / 5)].join('|');
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push({x: b.x, y: b.y, w: b.width, h: b.height, cls: cls});
    }
  }
  const out = [];
  for (const [key, cells] of groups) {
    if (cells.length < 4) continue;                              // not a grid
    cells.sort((a, b) => (a.x - b.x) || (a.y - b.y));
    out.push({key: key, count: cells.length, classed: !!cells[0].cls,
              area: Math.round(cells[0].w * cells[0].h),
              cells: cells.slice(0, 40)});
  }
  // Ranking, in order, and each key earned by a wrong pick observed on a real
  // timeline widget:
  //   classed — an unclassed shape is the backdrop the meaningful cells are
  //     painted on. The full-height day columns (29x250) are the largest thing
  //     on screen and mean nothing.
  //   area    — among styled grids, a thin strip is an axis/ruler/legend; the
  //     region a user points at is the large one. Ranking by count instead put
  //     a 78-cell day-label ruler (30x20) ahead of the 44 selectable time
  //     blocks (29x77).
  //   count   — breaks the remaining tie: a 4-cell selection overlay is exactly
  //     the size of the blocks it covers but is not the thing to click.
  // Getting this wrong is not merely slow: committing after a wrong pick
  // advances a wizard before anything has been selected.
  out.sort((a, b) =>
      (b.classed - a.classed) || (b.area - a.area) || (b.count - a.count));
  return out.slice(0, 3);
}"""


def _graphic_grid_candidates(ctx: AgentContext, current_url: str, route_path: str) -> List[Dict[str, Any]]:
    """Candidates for selectable graphic grids (timelines, calendars, charts)."""
    page = getattr(getattr(ctx.runtime, "browser", None), "page", None)
    if page is None:
        return []
    try:
        groups = page.evaluate(_GRAPHIC_GRID_PROBE) or []
    except Exception:
        return []
    out: List[Dict[str, Any]] = []
    for group in groups:
        cells = group.get("cells") or []
        if len(cells) < 4:
            continue
        selector = f"svg-grid:{group.get('key')}"
        if selector in getattr(ctx, "_widget_teacher_tried", set()):
            continue
        cooldown_key = f"graphic_region_select|{route_path}|{selector}"
        family_key = f"graphic_region_select|{route_path}"
        if _widget_teacher_cooldown_reason(ctx, cooldown_key, family_key):
            continue
        out.append({
            "selector": selector,
            "recipe": "graphic_region_select",
            "score": 78 if group.get("classed") else 70,
            "reason": f"selectable graphic grid ({group.get('count')} cells)",
            "text": "",
            "cells": cells,
            "cooldown_keys": [cooldown_key, family_key],
            "url": current_url,
        })
    return out


def _select_graphic_region(ctx: AgentContext, candidate: Dict[str, Any]) -> bool:
    """Click two cells of a graphic grid to establish a range.

    Range-over-a-grid is the dominant interaction for these widgets (from/to on a
    timeline, start/end on a calendar), and a two-click range degrades to a
    harmless double selection on single-pick widgets. Clicking near the top of
    the first cell and the bottom of the last also sweeps the within-cell axis
    (e.g. hour of day) where the widget has one.
    """
    page = getattr(getattr(ctx.runtime, "browser", None), "page", None)
    cells = candidate.get("cells") or []
    if page is None or len(cells) < 2:
        return False
    first = cells[0]
    last = cells[min(2, len(cells) - 1)]
    try:
        page.mouse.click(first["x"] + first["w"] / 2, first["y"] + min(4, first["h"] / 4))
        page.wait_for_timeout(700)
        page.mouse.click(last["x"] + last["w"] / 2, last["y"] + last["h"] - min(4, last["h"] / 4))
        page.wait_for_timeout(900)
    except Exception as exc:
        _log("WidgetTeacher", f"graphic_region_select failed: {exc}")
        return False
    if ctx.last_state_hash:
        try:
            ctx.runtime.site_map.mark_element_interacted(ctx.last_state_hash, str(candidate.get("selector") or ""))
        except Exception:
            pass
    _log("WidgetTeacher", f"graphic_region_select clicked 2 cells -> {candidate.get('reason')}")
    return True


def _widget_teacher_candidates(ctx: AgentContext, p: Perception) -> List[Dict[str, Any]]:
    snapshot = getattr(ctx, "_structured_observer_latest", {}) or {}
    elements = snapshot.get("elements") or []
    if not isinstance(elements, list):
        return []

    current_url = _normalize_url(p.url)
    current_route_path = _logical_route_path(p.url)
    stall = int(getattr(ctx, "_coverage_stall_count", 0) or 0)
    min_stall = max(1, int(getattr(ctx, "_widget_teacher_min_stall_steps", 3) or 3))
    graph = getattr(ctx, "_graph_plan_context_latest", {}) or {}
    frontier_count = len(graph.get("frontier_hints") or []) if isinstance(graph, dict) else 0
    candidates: List[Dict[str, Any]] = []

    for element in elements:
        if not isinstance(element, dict) or element.get("disabled"):
            continue
        selector = str(element.get("selector") or "").strip()
        if not selector:
            continue
        tag = str(element.get("tag") or "").strip().lower()
        role = str(element.get("role") or "").strip().lower()
        input_type = str(element.get("type") or "").strip().lower()
        text = _widget_text(element)
        lower = text.lower()
        if getattr(ctx, "_has_authenticated", False) and any(
            token in lower
            for token in ("sign in", "signin", "log in", "login", "register", "forgot password", "forget your password")
        ):
            continue

        recipe = ""
        score = 0
        reason = ""
        if tag == "select" or role in {"combobox", "listbox"}:
            recipe, score, reason = "select_alternative", 92, "select/combobox widget"
        elif input_type in {"checkbox", "radio"} or role in {"checkbox", "radio"}:
            recipe, score, reason = "toggle_control", 74, "checkbox/radio widget"
        elif tag == "button" or role in {"button", "menuitem", "option"}:
            if "photo" in lower or "upload" in lower:
                continue
            if any(token in lower for token in ("choose", "among", "department", "select")):
                recipe, score, reason = "open_chooser", 86, "chooser-like button"
            elif "cancel" in lower or "back" in lower:
                if stall < (min_stall * 2):
                    continue
                if frontier_count and "/admin" in current_route_path:
                    continue
                recipe, score, reason = "escape_form", 25, "last-resort escape from stalled form"
            elif "save" in lower or "submit" in lower:
                continue

        # Custom div-based dropdowns / comboboxes (react-select, select2, chosen, …) that
        # native select_option / fill cannot drive. Detected STRUCTURALLY (selector / role),
        # never by prompt text: a react-select renders its CURRENT VALUE ("Draft", an author
        # name), so the "choose/select" text test above always misses it. This is the
        # generic "an interactive widget the rules can't fill -> open it and learn" path so
        # unseen widgets are engaged, not skipped.
        if not recipe and (
            role == "option"
            or re.search(
                r"(react-select|select-control|select__|\bselect2\b|\bchosen\b|"
                r"combobox|multiselect|\bchooser\b|dropdown-toggle)",
                f"{selector} {lower}",
            )
        ):
            recipe, score, reason = "open_chooser", 80, "custom dropdown/chooser widget"

        # A navigation menu root, as decided by the observer from the attributes
        # the selector and the text do not carry. Ranked above the other choosers
        # because opening one does not just fill a field — it is the only way the
        # routes behind it ever enter the DOM, and until it is opened they are
        # invisible to every link-following path the run has. In gadael this is
        # the difference between 18 reachable routes and 90.
        if not recipe and element.get("menu_root"):
            recipe, score, reason = "open_chooser", 88, "navigation menu root (reveals hidden routes)"

        if not recipe:
            continue
        key = f"{current_url}|{selector}|{recipe}"
        if key in getattr(ctx, "_widget_teacher_tried", set()):
            continue
        cooldown_key = f"{recipe}|{current_route_path}|{selector}"
        family_cooldown_key = f"{recipe}|{current_route_path}"
        if _widget_teacher_cooldown_reason(ctx, cooldown_key, family_cooldown_key):
            continue
        if stall < min_stall and recipe not in {"select_alternative", "open_chooser"}:
            continue
        candidates.append({
            "selector": selector,
            "recipe": recipe,
            "score": score,
            "reason": reason,
            "text": text[:120],
            "cooldown_keys": [cooldown_key, family_cooldown_key],
        })

    # Graphic grids are not in the structured-observer element list at all (they
    # are SVG shapes, not form controls), so they are probed from the live DOM
    # instead of the perceived-element loop above.
    candidates.extend(_graphic_grid_candidates(ctx, current_url, current_route_path))

    candidates.sort(key=lambda item: int(item.get("score", 0)), reverse=True)
    return candidates


def _maybe_run_widget_teacher(ctx: AgentContext, p: Perception, state: Dict[str, Any]) -> str:
    """Try one taught interaction for non-text widgets on stalled structured pages."""
    if not getattr(ctx, "enable_widget_interaction_teacher", False):
        return "DONE"
    if not getattr(ctx, "enable_structured_observer", False):
        return "DONE"

    stall = int(getattr(ctx, "_coverage_stall_count", 0) or 0)
    min_stall = max(1, int(getattr(ctx, "_widget_teacher_min_stall_steps", 3) or 3))
    graph = getattr(ctx, "_graph_plan_context_latest", {}) or {}
    frontier_count = len(graph.get("frontier_hints") or []) if isinstance(graph, dict) else 0
    # Engage novel, never-tried non-text widgets (react-select & other custom dropdowns)
    # PROACTIVELY: the teacher exists to LEARN an unseen widget, which should not require
    # first burning min_stall steps of zero coverage on it. _widget_teacher_candidates
    # already excludes tried/cooled widgets, so a returned open_chooser/select/toggle
    # candidate is genuinely novel and worth one probe now.
    _preview_candidates = _widget_teacher_candidates(ctx, p)
    has_novel_widget = any(
        str(c.get("recipe")) in {
            "open_chooser", "select_alternative", "toggle_control", "graphic_region_select",
        }
        for c in _preview_candidates
    )
    # A submit that produced no write is the strongest possible evidence that the
    # page holds a control the rules cannot drive — the fields were filled and the
    # button was pressed, yet nothing reached the server. Waiting for min_stall
    # here wastes the one moment the teacher is most likely to help, and the flag
    # was previously set and never read by anyone.
    silent_noop = bool(getattr(ctx, "_last_post_submit_silent_noop", False))
    if silent_noop and _preview_candidates:
        _log(
            "WidgetTeacher",
            f"engaging after silent no-op submit ({len(_preview_candidates)} candidate(s)) "
            f"— stall={stall} would otherwise have gated this",
        )
    if stall < min_stall and not frontier_count and not has_novel_widget and not silent_noop:
        return "DONE"

    from main import (
        _begin_action_attempt,
        _log_plan,
        _record_action_failure,
        _record_failure_abstraction,
        _supervisor_recovery_snapshot,
    )

    current_url = _normalize_url(p.url)
    tried = getattr(ctx, "_widget_teacher_tried", None)
    if not isinstance(tried, set):
        tried = set()
        setattr(ctx, "_widget_teacher_tried", tried)

    candidates = _widget_teacher_candidates(ctx, p)
    has_non_escape = any(str(candidate.get("recipe")) != "escape_form" for candidate in candidates)
    if (
        not has_non_escape
        and frontier_count
        and "/admin" in _logical_route_path(p.url)
        and str(getattr(ctx, "_current_role", "") or "").strip().lower() in {"primary", "admin"}
        and stall >= min_stall
    ):
        next_url = _graph_frontier_hint_url(ctx, p, prefer_admin=True)
        if next_url:
            next_norm = _normalize_url(next_url)
            next_route = _logical_route_path(next_url)
            key = f"{current_url}|{next_norm}|admin_frontier"
            cooldown_keys = [f"admin_frontier|{next_route}", f"admin_frontier_target|{next_norm}"]
            if _widget_teacher_cooldown_reason(ctx, *cooldown_keys):
                return "DONE"
            if key not in tried:
                tried.add(key)
                ctx._current_stage = "Widget Teacher"
                ctx._widget_teacher_attempts = int(getattr(ctx, "_widget_teacher_attempts", 0) or 0) + 1
                ctx._widget_teacher_last_recipe = f"admin_frontier:{next_url}"
                _log(
                    "WidgetTeacher",
                    f"admin_frontier: prefer graph frontier over form escape -> {next_url} "
                    f"stall={stall} frontier={frontier_count}",
                )
                ctx.plan = [PlanningNode(
                    goal="widget_teacher_probe",
                    motivation="admin_frontier: prefer graph frontier over Cancel/Back escape",
                )]
                _log_plan(ctx)
                _begin_action_attempt(
                    ctx,
                    action_type="navigate",
                    source_url=p.url,
                    target=next_url,
                    reason="widget_teacher:admin_frontier",
                )
                ctx._widget_teacher_pending = {
                    "accepted_step": int(getattr(ctx, "_current_step", 0) or 0),
                    "recipe": "admin_frontier",
                    "target": next_url,
                    "baseline": _supervisor_recovery_snapshot(ctx),
                    "cooldown_keys": cooldown_keys,
                    "candidate": {
                        "selector": next_url,
                        "text": next_url,
                        "reason": "prefer graph frontier over form escape",
                    },
                }
                ctx.runtime.browser.execute(ActionCommand(
                    goal_id="widget_teacher",
                    action_name="navigate",
                    params={"url": next_url},
                ))
                ctx._recent_actions.append(f"WidgetTeacher:admin_frontier {next_url}")
                return "CONTINUE"

    if not candidates:
        return "DONE"

    for candidate in candidates[:6]:
        selector = str(candidate["selector"])
        recipe = str(candidate["recipe"])
        key = f"{current_url}|{selector}|{recipe}"
        if key in tried:
            continue
        tried.add(key)

        params: Dict[str, Any] = {"selector": selector}
        action_name = "click"
        if recipe == "select_alternative":
            value = _widget_teacher_option_value(ctx, selector)
            if not value:
                continue
            action_name = "select_option"
            params["value"] = value

        ctx._current_stage = "Widget Teacher"
        ctx._widget_teacher_attempts = int(getattr(ctx, "_widget_teacher_attempts", 0) or 0) + 1
        ctx._widget_teacher_last_recipe = f"{recipe}:{selector}"
        _log(
            "WidgetTeacher",
            f"{recipe}: {candidate.get('reason')} -> {selector} "
            f"text={candidate.get('text')!r} stall={stall} frontier={frontier_count}",
        )
        ctx.plan = [PlanningNode(
            goal="widget_teacher_probe",
            motivation=f"{recipe}: {candidate.get('reason')}",
        )]
        _log_plan(ctx)
        _begin_action_attempt(
            ctx,
            action_type=action_name,
            source_url=p.url,
            target=selector,
            reason=f"widget_teacher:{recipe}",
        )
        ctx._widget_teacher_pending = {
            "accepted_step": int(getattr(ctx, "_current_step", 0) or 0),
            "recipe": recipe,
            "target": selector,
            "baseline": _supervisor_recovery_snapshot(ctx),
            "cooldown_keys": list(candidate.get("cooldown_keys") or []),
            "candidate": {
                "selector": selector,
                "text": str(candidate.get("text") or ""),
                "reason": str(candidate.get("reason") or ""),
            },
        }
        # For a custom-dropdown chooser, open+select directly on the CURRENT live page
        # FIRST. The generic browser.execute(click) on the value-item span is intercepted,
        # and its failure recovery navigates back to the list view — so doing it first
        # leaves the page stale (no .Select-control) by the time we look for the menu.
        if recipe == "open_chooser" and _select_after_open_chooser(
            ctx, selector, expected_url=str(getattr(p, "url", "") or "")
        ):
            _funnel_mark(ctx, p, "widget")
            ctx._recent_actions.append(f"WidgetTeacher:open_chooser {selector}")
            _log("WidgetTeacher", f"open_chooser direct open+select -> {selector}")
            return "CONTINUE"

        # A graphic grid has no selector the generic click action can target: the
        # cells are SVG shapes addressed by viewport coordinates, so drive the
        # live page directly rather than through ActionCommand.
        if recipe == "graphic_region_select":
            if _select_graphic_region(ctx, candidate):
                # Commit the selection before anything else re-plans this page.
                # A graphic selection lives only in the widget's scope: the
                # generic form planner sees the same page still carrying text
                # inputs, schedules fill_form + submit_form, and the re-fill
                # wipes the selection — which is why the timeline was clicked
                # successfully and the wizard still never advanced.
                _commit_after_widget_change(ctx, recipe, selector)
                _funnel_mark(ctx, p, "widget")
                ctx._recent_actions.append(f"WidgetTeacher:graphic_region_select {selector}")
                return "CONTINUE"
            ctx._widget_teacher_pending = {}
            return "DONE"

        result = ctx.runtime.browser.execute(ActionCommand(
            goal_id="widget_teacher",
            action_name=action_name,
            params=params,
        ))
        if getattr(result, "success", True):
            if recipe == "toggle_control":
                _commit_after_widget_change(ctx, recipe, selector)
            elif recipe == "open_chooser":
                _select_after_open_chooser(ctx, selector, expected_url=str(getattr(p, "url", "") or ""))
            ctx._recent_actions.append(f"WidgetTeacher:{recipe} {selector}")
            return "CONTINUE"
        _record_action_failure(ctx, reason=f"widget_teacher_{recipe}_failed")
        _record_failure_abstraction(
            ctx,
            tool="widget_teacher",
            event="execute_failed",
            recipe=recipe,
            target=selector,
            useful=False,
            error=str(getattr(result, "error", "") or ""),
            candidate={
                "selector": selector,
                "text": str(candidate.get("text") or ""),
                "reason": str(candidate.get("reason") or ""),
            },
        )
        if _repair_overlay_intercepted(ctx, recipe, selector):
            ctx._recent_actions.append(f"FailureRepair:overlay_intercepted {selector}")
            return "CONTINUE"
        ctx._widget_teacher_pending = {}
        _log("WidgetTeacher", f"{recipe} failed for {selector}: {getattr(result, 'error', '')}")
    return "DONE"


def _workflow_opportunity_cooldown_reason(ctx: AgentContext, *keys: str) -> str:
    cooldowns = getattr(ctx, "_workflow_opportunity_cooldowns", None)
    if not isinstance(cooldowns, dict) or not keys:
        return ""
    current_step = int(getattr(ctx, "_current_step", 0) or 0)
    expired: List[str] = []
    for key in keys:
        clean = str(key or "").strip()
        if not clean:
            continue
        entry = cooldowns.get(clean)
        if not isinstance(entry, dict):
            continue
        until_step = int(entry.get("until_step", 0) or 0)
        if until_step <= current_step:
            expired.append(clean)
            continue
        return str(entry.get("reason") or clean)
    for key in expired:
        cooldowns.pop(key, None)
    return ""


def _bdd_workflow_cooldown_reason(ctx: AgentContext, *keys: str) -> str:
    cooldowns = getattr(ctx, "_bdd_workflow_cooldowns", None)
    if not isinstance(cooldowns, dict) or not keys:
        return ""
    current_step = int(getattr(ctx, "_current_step", 0) or 0)
    expired: List[str] = []
    for key in keys:
        clean = str(key or "").strip()
        if not clean:
            continue
        entry = cooldowns.get(clean)
        if not isinstance(entry, dict):
            continue
        until_step = int(entry.get("until_step", 0) or 0)
        if until_step <= current_step:
            expired.append(clean)
            continue
        return str(entry.get("reason") or clean)
    for key in expired:
        cooldowns.pop(key, None)
    return ""


def _maybe_bridge_workflow_overlay_intercepted(
    ctx: AgentContext,
    p: Perception,
    candidate: Dict[str, Any],
    *,
    error_text: str = "",
) -> bool:
    """Treat intercepted workflow clicks as modal/overlay continuation, not dead failure.

    Some flows open a modal or dialog fast enough that the original background
    button becomes unclickable before Playwright finishes the action. In that
    case we should stop retrying the background trigger in the same step and
    let the next perception step continue from the newly opened overlay.
    """
    text = str(error_text or "").lower()
    if not any(token in text for token in ("intercepts pointer events", "receives pointer", "overlay", "modal", "dialog")):
        return False
    if not _has_visible_overlay(ctx):
        return False

    from main import _arm_frontier_followup_window, _workflow_opportunity_set_cooldown

    kind = str(candidate.get("kind") or "")
    target = str(candidate.get("target") or candidate.get("selector") or "")
    current_step = int(getattr(ctx, "_current_step", 0) or 0)
    cooldown_steps = max(
        6,
        int(getattr(ctx, "_workflow_opportunity_no_gain_cooldown_steps", 40) or 40) // 3,
    )
    cooldown_keys = [
        str(key) for key in (candidate.get("cooldown_keys") or []) if str(key or "").strip()
    ]
    if cooldown_keys:
        _workflow_opportunity_set_cooldown(
            ctx,
            cooldown_keys,
            reason="overlay_modal_bridge",
            steps=cooldown_steps,
        )

    plan = candidate.get("bdd_plan") if isinstance(candidate.get("bdd_plan"), dict) else {}
    bdd_keys = []
    scenario = str(plan.get("scenario") or "")
    feature = str(plan.get("feature") or "")
    if scenario:
        bdd_keys.append(f"scenario|{scenario}")
    if feature:
        bdd_keys.append(f"feature|{feature}")
    if target:
        bdd_keys.append(f"target|{target}")
    if bdd_keys:
        cooldowns = getattr(ctx, "_bdd_workflow_cooldowns", None)
        if not isinstance(cooldowns, dict):
            ctx._bdd_workflow_cooldowns = {}
            cooldowns = ctx._bdd_workflow_cooldowns
        until_step = current_step + max(
            6,
            int(getattr(ctx, "_bdd_workflow_no_gain_cooldown_steps", 80) or 80) // 4,
        )
        for key in bdd_keys:
            cooldowns[key] = {"until_step": until_step, "reason": "overlay_modal_bridge"}
        _log(
            "BDDWorkflow",
            f"Cooldown overlay-bridged scenario={scenario!r} target={target} until_step={until_step}",
        )

    _arm_frontier_followup_window(
        ctx,
        target_url=str(getattr(p, "url", "") or ""),
        reason="workflow_overlay_bridge",
        source=kind or "workflow_opportunity",
    )
    ctx._workflow_opportunity_pending = {}
    ctx._recent_actions.append(f"WorkflowOverlayBridge:{kind} {target}")
    _log(
        "WorkflowOpportunity",
        f"{kind} bridged to visible overlay after intercepted click -> {target}",
    )
    return True


def _bdd_plan_cooldown_keys(plan: Dict[str, Any]) -> List[str]:
    keys: List[str] = []
    scenario = str(plan.get("scenario") or "").strip()
    feature = str(plan.get("feature") or "").strip()
    if scenario:
        keys.append(f"scenario|{scenario}")
    if feature:
        keys.append(f"feature|{feature}")
    return keys


def _workflow_element_text(element: Dict[str, Any]) -> str:
    return " ".join(
        str(element.get(key) or "")
        for key in ("text", "aria_label", "title", "placeholder", "name", "id", "selector", "href")
    ).strip()


def _workflow_route_kind(url: str) -> str:
    route = _logical_route_path(url).lower()
    if re.search(r"(?:^|/|-)edit(?:/|$)|(?:^|/)(new|create|add)(?:/|$)", route):
        return "form"
    if any(token in route for token in ("request", "approval", "invite", "invitation")):
        return "workflow"
    return "list"


def _workflow_shell_text_key(text: str) -> str:
    tokens = [
        tok for tok in re.findall(r"[a-z0-9]+", str(text or "").lower())
        if tok not in {"button", "div", "span", "href", "http", "https", "type"}
    ]
    return "_".join(tokens[:4])[:64]


def _workflow_shell_guard_keys(
    current_url: str,
    *,
    kind: str,
    text: str,
    target: str,
    route_kind: str,
    has_fillable_fields: bool,
) -> List[str]:
    from main import _route_family_traits, _similarity_route_family_key

    if kind not in {"open_create", "commit_form", "bdd_commit", "bdd_logic_commit"}:
        return []
    if not _WORKFLOW_ADD_RE.search(str(text or "")):
        return []

    family = _similarity_route_family_key(current_url)
    if not family:
        return []
    traits = _route_family_traits(current_url)
    shell_like = bool(
        (
            route_kind != "form"
            and not has_fillable_fields
            and (traits & {"root", "entity_detail"})
        )
        or "/settings" in family
        or route_kind == "list"
    )
    if not shell_like:
        return []

    keys = [f"shell_family|{kind}|{family}"]
    text_key = _workflow_shell_text_key(text)
    if text_key:
        keys.append(f"shell_label|{kind}|{family}|{text_key}")
    if target:
        keys.append(f"shell_target_kind|{kind}|{family}|{_workflow_route_kind(target)}")
    return keys


def _workflow_opportunity_candidates(
    ctx: AgentContext,
    p: Perception,
    *,
    has_fillable_fields: bool,
    form_dedup_key: str,
) -> List[Dict[str, Any]]:
    from main import (
        _blank_render_shell_block_reason,
        _frontier_url_rank,
        _role_allows_navigation,
        _workflow_refresh_score_floor,
        _workflow_same_entity_chain_block_reason,
    )

    snapshot = getattr(ctx, "_structured_observer_latest", {}) or {}
    elements = snapshot.get("elements") or []
    if not isinstance(elements, list):
        return []
    route = _logical_route_path(p.url)
    route_kind = _workflow_route_kind(p.url)
    form_already_tried = form_dedup_key in getattr(ctx, "_filled_states", set())
    stall = int(getattr(ctx, "_coverage_stall_count", 0) or 0)
    min_stall = max(1, int(getattr(ctx, "_workflow_opportunity_min_stall_steps", 2) or 2))
    current_norm = _normalize_url(p.url)
    candidates: List[Dict[str, Any]] = []

    for element in elements:
        if not isinstance(element, dict) or element.get("disabled"):
            continue
        selector = str(element.get("selector") or "").strip()
        href = str(element.get("href") or "").strip()
        tag = str(element.get("tag") or "").strip().lower()
        role = str(element.get("role") or "").strip().lower()
        input_type = str(element.get("type") or "").strip().lower()
        text = _workflow_element_text(element)
        if not selector and not href:
            continue
        if _WORKFLOW_NEGATIVE_RE.search(text):
            continue
        is_button = tag == "button" or role == "button" or input_type in {"button", "submit"}
        is_link = tag == "a" and bool(href)

        kind = ""
        score = 0
        reason = ""
        action_name = "click"
        target = selector
        if is_link and (_WORKFLOW_ADD_RE.search(text) or _WORKFLOW_ADD_RE.search(href)):
            kind, score, reason = "open_create", 96, "create/add/request affordance"
            action_name = "navigate"
            target = _canonical_frontier_url(p.url, href)
        elif is_button and _WORKFLOW_ADD_RE.search(text):
            kind, score, reason = "open_create", 92, "create/add/request button"
        elif is_link and (_WORKFLOW_EDIT_RE.search(text) or _WORKFLOW_EDIT_RE.search(href)):
            kind, score, reason = "open_detail", 84, "detail/edit/manage affordance"
            action_name = "navigate"
            target = _canonical_frontier_url(p.url, href)
        elif (
            is_button
            and _WORKFLOW_COMMIT_RE.search(text)
            and route_kind in {"form", "workflow"}
            and (form_already_tried or not has_fillable_fields or stall >= min_stall)
        ):
            kind, score, reason = "commit_form", 82, "commit control after form work"

        if not kind:
            continue
        route_score = None
        route_floor = None
        if action_name == "navigate" and target:
            if not _role_allows_navigation(ctx, target):
                continue
            if kind == "open_detail":
                same_entity_block = _workflow_same_entity_chain_block_reason(ctx, target)
                if same_entity_block:
                    continue
            route_score = _frontier_url_rank(ctx, target)
            route_floor = _workflow_refresh_score_floor(ctx, reason=f"workflow_opportunity:{kind}")
            if kind != "open_create" and route_score < route_floor:
                continue
            score += max(-10, min(10, int(round(route_score * 1.6))))
        if kind in {"open_create", "open_detail"} and route_kind == "form":
            score -= 20
        route_key = f"{kind}|{route}"
        target_key = f"{kind}|{current_norm}|{target}"
        shell_keys = _workflow_shell_guard_keys(
            current_norm,
            kind=kind,
            text=text,
            target=target,
            route_kind=route_kind,
            has_fillable_fields=has_fillable_fields,
        )
        if shell_keys:
            shell_block = _blank_render_shell_block_reason(ctx, p.url)
            if shell_block:
                _log("WorkflowOpportunity", f"Skip shell-like candidate ({shell_block}) -> {target or selector}")
                continue
        if _workflow_opportunity_cooldown_reason(ctx, route_key, target_key, *shell_keys):
            continue
        candidates.append({
            "kind": kind,
            "score": score,
            "reason": reason,
            "selector": selector,
            "target": target,
            "action_name": action_name,
            "text": text[:120],
            "cooldown_keys": [route_key, target_key, *shell_keys],
            "route_score": route_score,
            "route_floor": route_floor,
        })

    candidates.sort(key=lambda item: int(item.get("score", 0)), reverse=True)
    return candidates


def _bdd_workflow_candidates(ctx: AgentContext, p: Perception) -> List[Dict[str, Any]]:
    from main import _blank_render_shell_block_reason, _role_allows_navigation, _workflow_same_entity_chain_block_reason

    if not getattr(ctx, "enable_bdd_workflow_planner", False):
        return []
    if not getattr(ctx, "enable_graph_plan_context", False):
        return []
    if not getattr(ctx, "enable_structured_observer", False):
        return []
    stall = int(getattr(ctx, "_coverage_stall_count", 0) or 0)
    min_stall = max(0, int(getattr(ctx, "_bdd_workflow_min_stall_steps", 2) or 0))
    min_elapsed = max(0, int(getattr(ctx, "_bdd_workflow_min_elapsed_seconds", 120) or 0))
    elapsed = time.time() - float(getattr(ctx, "_run_start_time", 0.0) or time.time())
    if stall < min_stall and elapsed < min_elapsed:
        return []

    recent_failures = getattr(ctx, "_failure_abstractions", []) or []
    plans = plan_bdd_workflows(
        graph_context=getattr(ctx, "_graph_plan_context_latest", {}) or {},
        structured_snapshot=getattr(ctx, "_structured_observer_latest", {}) or {},
        current_url=p.url,
        recent_failures=recent_failures,
        current_role=str(getattr(ctx, "_current_role", "") or ""),
        enable_logic_templates=bool(getattr(ctx, "enable_logic_sensing_templates", True)),
        max_scenarios=max(1, int(getattr(ctx, "_bdd_workflow_max_scenarios", 3) or 3)),
    )
    if not plans:
        if bool(getattr(ctx, "enable_logic_sensing_llm_escalation", False)):
            return _bdd_llm_escalation_candidates(ctx, p, reason="no_bdd_template_candidates")
        return []

    raw_plan_dicts = [plan.to_dict() for plan in plans]
    candidates: List[Dict[str, Any]] = []
    viable_plan_dicts: List[Dict[str, Any]] = []
    has_fillable_fields = any(
        getattr(field, "field_type", "") not in ("button", "submit")
        for field in (getattr(p, "form_fields", None) or [])
    )
    current_route_kind = _workflow_route_kind(p.url)
    for plan_index, plan in enumerate(raw_plan_dicts):
        if _bdd_workflow_cooldown_reason(ctx, *_bdd_plan_cooldown_keys(plan)):
            continue
        plan_has_candidate = False
        for action in plan.get("next_actions") or []:
            if not isinstance(action, dict):
                continue
            kind = str(action.get("kind") or "bdd_workflow")
            target = str(action.get("target") or "")
            if not target:
                continue
            selector = str(action.get("selector") or "")
            action_name = str(action.get("action_name") or ("navigate" if target.startswith(("http://", "https://")) else "click"))
            if action_name == "navigate" and target and not _role_allows_navigation(ctx, target):
                continue
            if kind == "bdd_open_detail" and action_name == "navigate":
                same_entity_block = _workflow_same_entity_chain_block_reason(ctx, target)
                if same_entity_block:
                    continue
            action_text = str(action.get("text") or plan.get("scenario") or "")
            shell_keys = _workflow_shell_guard_keys(
                _normalize_url(p.url),
                kind=kind,
                text=action_text,
                target=target,
                route_kind=current_route_kind,
                has_fillable_fields=has_fillable_fields,
            )
            if shell_keys:
                shell_block = _blank_render_shell_block_reason(ctx, p.url)
                if shell_block:
                    continue
            cooldown_keys = list(action.get("cooldown_keys") or [f"{kind}|{target}"]) + shell_keys
            bdd_keys = _bdd_plan_cooldown_keys(plan) + [f"target|{target}"]
            if _workflow_opportunity_cooldown_reason(ctx, *cooldown_keys):
                continue
            if _bdd_workflow_cooldown_reason(ctx, *bdd_keys):
                continue
            plan_has_candidate = True
            candidates.append({
                "kind": kind,
                "score": int(action.get("score") or 75) + max(0, 3 - plan_index),
                "reason": str(action.get("reason") or plan.get("scenario") or "BDD workflow next action"),
                "selector": selector,
                "target": target,
                "action_name": action_name,
                "text": str(action.get("text") or plan.get("scenario") or "")[:120],
                "cooldown_keys": cooldown_keys,
                "bdd_plan": {
                    "feature": plan.get("feature", ""),
                    "scenario": plan.get("scenario", ""),
                    "confidence": plan.get("confidence", 0.0),
                    "testcase_steps": list(plan.get("testcase_steps") or []),
                },
            })
        if plan_has_candidate:
            viable_plan_dicts.append(plan)
    if not candidates or not viable_plan_dicts:
        if bool(getattr(ctx, "enable_logic_sensing_llm_escalation", False)):
            return _bdd_llm_escalation_candidates(ctx, p, reason="no_viable_bdd_actions")
        return []

    ctx._bdd_workflow_attempts = int(getattr(ctx, "_bdd_workflow_attempts", 0) or 0) + 1
    ctx._bdd_workflow_plans = (getattr(ctx, "_bdd_workflow_plans", []) or []) + viable_plan_dicts
    if len(ctx._bdd_workflow_plans) > 100:
        ctx._bdd_workflow_plans = ctx._bdd_workflow_plans[-100:]
    ctx._bdd_workflow_last = {
        "step": int(getattr(ctx, "_current_step", 0) or 0),
        "scenario": viable_plan_dicts[0].get("scenario", ""),
        "feature": viable_plan_dicts[0].get("feature", ""),
        "confidence": viable_plan_dicts[0].get("confidence", 0.0),
        "motivation": viable_plan_dicts[0].get("motivation", ""),
        "actions": len(viable_plan_dicts[0].get("next_actions") or []),
        "testcase_steps": len(viable_plan_dicts[0].get("testcase_steps") or []),
        "logic_templates": bool(getattr(ctx, "enable_logic_sensing_templates", True)),
    }
    if getattr(ctx, "results_dir", None):
        try:
            from main import _write_json_atomic
            _write_json_atomic(
                f"{ctx.results_dir}/logs/bdd_workflow_plans.json",
                ctx._bdd_workflow_plans,
            )
        except Exception:
            pass
    if candidates:
        _log(
            "BDDWorkflow",
            f"Generated {len(viable_plan_dicts)} viable scenario(s), {len(candidates)} candidate action(s); "
            f"top={candidates[0].get('kind')} {candidates[0].get('target')}",
        )
    return candidates


def _bdd_llm_escalation_candidates(ctx: AgentContext, p: Perception, *, reason: str) -> List[Dict[str, Any]]:
    """Ask the existing LLM completeness checker for one grounded BDD candidate.

    This is intentionally conservative: it only runs when enabled and when the
    rule/template planner cannot produce a viable candidate.  The returned
    action still goes through workflow-opportunity outcome guards.
    """
    try:
        from main import _role_allows_navigation
    except Exception:
        def _role_allows_navigation(_ctx, _url):  # type: ignore
            return True

    loop_ctx = getattr(ctx, "_loop_ctx", None)
    llm_svc = getattr(loop_ctx, "llm_service", None) if loop_ctx is not None else None
    if llm_svc is None or not hasattr(llm_svc, "check_exploration_completeness"):
        return []

    count = int(getattr(ctx, "_logic_sensing_llm_calls", 0) or 0)
    max_calls = int(os.environ.get("LOGIC_SENSING_LLM_MAX_CALLS", "2") or 2)
    if count >= max(0, max_calls):
        return []
    setattr(ctx, "_logic_sensing_llm_calls", count + 1)

    structured = getattr(ctx, "_structured_observer_latest", {}) or {}
    elements = [
        {
            "tag": str((el or {}).get("tag") or ""),
            "selector": str((el or {}).get("selector") or ""),
            "text": str((el or {}).get("text") or (el or {}).get("aria_label") or "")[:120],
            "type": str((el or {}).get("type") or ""),
            "href": str((el or {}).get("href") or ""),
        }
        for el in (structured.get("elements") or [])[:30]
        if isinstance(el, dict)
    ]
    visited = list(getattr(ctx, "_visited_links", set()) or [])[-30:]
    recent_actions = list(getattr(ctx, "_recent_actions", []) or [])[-12:]
    try:
        result = llm_svc.check_exploration_completeness(
            page_url=p.url,
            page_title=str(getattr(p, "title", "") or ""),
            visible_text=str(getattr(p, "text", "") or "")[:2000],
            visited_urls=visited,
            links_on_page=[{"href": item.get("href", ""), "text": item.get("text", "")} for item in elements if item.get("href")],
            interactive_elements=elements,
            recent_actions=recent_actions,
            stall_reason=f"bdd_logic_sensing:{reason}",
            coverage_line_pct=float(getattr(ctx.runtime.blackbox_coverage_tracker, "current_line_pct", lambda: 0.0)() or 0.0),
            coverage_branch_pct=float(getattr(ctx.runtime.blackbox_coverage_tracker, "current_branch_pct", lambda: 0.0)() or 0.0),
        )
    except Exception as exc:
        _log("BDDWorkflow", f"Logic LLM escalation failed: {exc}")
        return []

    suggestions = (result or {}).get("suggestions") if isinstance(result, dict) else []
    if not isinstance(suggestions, list):
        return []
    current_url = _normalize_url(p.url)
    candidates: List[Dict[str, Any]] = []
    for suggestion in suggestions[:4]:
        if not isinstance(suggestion, dict):
            continue
        s_type = str(suggestion.get("type") or "").lower()
        target = str(suggestion.get("target") or "").strip()
        if not target:
            continue
        if s_type == "navigate":
            nav_target = _sanitize_llm_navigation_target(current_url, target)
            if not nav_target or not _role_allows_navigation(ctx, nav_target):
                continue
            candidates.append({
                "kind": "bdd_logic_llm_nav",
                "score": 86,
                "reason": str(suggestion.get("reason") or "LLM suggested a missing workflow route"),
                "selector": "",
                "target": nav_target,
                "action_name": "navigate",
                "text": target[:120],
                "cooldown_keys": [f"bdd_logic_llm_nav|{nav_target}", f"bdd_logic_llm|{_workflow_route_kind(nav_target)}"],
                "bdd_plan": {
                    "feature": "LLM-escalated logic sensing",
                    "scenario": "Ask LLM for a missing workflow path after rule templates stall",
                    "confidence": 0.55,
                    "testcase_steps": [],
                },
            })
        elif s_type == "click":
            candidates.append({
                "kind": "bdd_logic_llm_click",
                "score": 82,
                "reason": str(suggestion.get("reason") or "LLM suggested a missing workflow click"),
                "selector": target,
                "target": target,
                "action_name": "click",
                "text": target[:120],
                "cooldown_keys": [f"bdd_logic_llm_click|{current_url}|{target}"],
                "bdd_plan": {
                    "feature": "LLM-escalated logic sensing",
                    "scenario": "Ask LLM for a missing workflow action after rule templates stall",
                    "confidence": 0.50,
                    "testcase_steps": [],
                },
            })
    if candidates:
        ctx._bdd_workflow_last = {
            "step": int(getattr(ctx, "_current_step", 0) or 0),
            "scenario": "LLM-escalated logic sensing",
            "feature": "LLM-escalated logic sensing",
            "confidence": candidates[0].get("bdd_plan", {}).get("confidence", 0.0),
            "motivation": f"Logic templates stalled; LLM suggested {candidates[0].get('kind')}",
            "actions": len(candidates),
            "testcase_steps": 0,
            "logic_templates": bool(getattr(ctx, "enable_logic_sensing_templates", True)),
            "logic_llm_escalation": True,
        }
        _log("BDDWorkflow", f"Logic LLM escalation produced {len(candidates)} candidate(s)")
    return candidates


def _workflow_candidate_target_key(candidate: Dict[str, Any]) -> str:
    target = str(candidate.get("target") or "").strip()
    if target:
        return target
    return str(candidate.get("selector") or "").strip()


def _workflow_candidate_label_key(candidate: Dict[str, Any]) -> str:
    visible_text = str(candidate.get("text") or "").strip()
    raw = visible_text or " ".join(
        str(candidate.get(key) or "")
        for key in ("reason", "kind")
    )
    raw = raw.lower()
    tokens = re.findall(r"[\w\u4e00-\u9fff]+", raw)
    generic = {
        "a", "button", "btn", "div", "span", "form", "type", "submit",
        "nth", "of", "child", "buttonish", "workflow", "bdd", "commit",
        "control", "current", "scenario", "visible", "input", "dependencies",
        "before", "after", "create", "request", "affordance",
    }
    meaningful = [tok for tok in tokens if tok and tok not in generic and not tok.isdigit()]
    if not meaningful:
        return ""
    return "_".join(meaningful[:3])[:80]


def _workflow_source_family_key(url: str) -> str:
    route = _logical_route_path(url).lower()
    route = re.sub(r"\b\d{4,}\b", ":id", route)
    route = re.sub(r"/+", "/", route)
    return route.rstrip("/") or "/"


def _workflow_candidate_history_penalty(
    ctx: AgentContext,
    current_url: str,
    candidate: Dict[str, Any],
) -> int:
    """Demote exact same-page workflow actions that already paid off recently."""
    source_url = _normalize_url(current_url or "")
    source_family = _workflow_source_family_key(source_url)
    target = _workflow_candidate_target_key(candidate)
    label_key = _workflow_candidate_label_key(candidate)
    if not source_url or not target:
        return 0

    penalty = 0
    for outcome in getattr(ctx, "_workflow_opportunity_outcomes", []) or []:
        if not isinstance(outcome, dict):
            continue
        outcome_source = _normalize_url(str(outcome.get("source_url") or ""))
        same_source = outcome_source == source_url
        same_family = _workflow_source_family_key(outcome_source) == source_family
        same_target = str(outcome.get("target") or "").strip() == target
        same_label = bool(label_key and str(outcome.get("label_key") or "") == label_key)
        if not (same_source and same_target) and not (same_family and same_label):
            continue
        useful = bool(outcome.get("useful"))
        if same_source and same_target:
            penalty += 45 if useful else 18
        elif same_family and same_label:
            penalty += 26 if useful else 10

    for todo in getattr(ctx, "_workflow_widget_todos", []) or []:
        if not isinstance(todo, dict):
            continue
        if _normalize_url(str(todo.get("source_url") or "")) != source_url:
            continue
        if str(todo.get("selector") or "").strip() != target:
            continue
        status = str(todo.get("status") or "")
        attempts = int(todo.get("attempts") or 0)
        if status in {"completed", "expired", "attempted", "failed"} or attempts > 0:
            penalty += 30

    if f"{source_url}|{target}" in getattr(ctx, "_interacted_url_selectors", set()):
        penalty += 14

    return min(penalty, 80)


def _rank_workflow_opportunity_candidates(
    ctx: AgentContext,
    current_url: str,
    candidates: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    ranked: List[Dict[str, Any]] = []
    for index, candidate in enumerate(candidates):
        item = dict(candidate)
        base_score = int(item.get("score") or 0)
        penalty = _workflow_candidate_history_penalty(ctx, current_url, item)
        item["_history_penalty"] = penalty
        item["_adjusted_score"] = base_score - penalty
        item["_rank_index"] = index
        ranked.append(item)
    ranked.sort(
        key=lambda item: (
            int(item.get("_adjusted_score") or 0),
            int(item.get("score") or 0),
            -int(item.get("_rank_index") or 0),
        ),
        reverse=True,
    )
    return ranked


def _maybe_run_workflow_opportunity(
    ctx: AgentContext,
    p: Perception,
    state: Dict[str, Any],
    *,
    has_fillable_fields: bool,
    form_dedup_key: str,
) -> str:
    """Run one small, generic workflow action when broad exploration is likely to stall."""
    if not getattr(ctx, "enable_workflow_opportunity_actions", False):
        return "DONE"
    if not getattr(ctx, "enable_structured_observer", False):
        return "DONE"
    if getattr(p, "has_login_form", False) and not getattr(ctx, "_has_authenticated", False):
        return "DONE"

    stall = int(getattr(ctx, "_coverage_stall_count", 0) or 0)
    min_stall = max(1, int(getattr(ctx, "_workflow_opportunity_min_stall_steps", 2) or 2))
    min_elapsed = max(0, int(getattr(ctx, "_workflow_opportunity_min_elapsed_seconds", 60) or 0))
    elapsed = time.time() - float(getattr(ctx, "_run_start_time", 0.0) or time.time())
    route_kind = _workflow_route_kind(p.url)
    urgent = route_kind in {"form", "workflow"} and form_dedup_key in getattr(ctx, "_filled_states", set())
    if stall < min_stall and elapsed < min_elapsed and not urgent:
        return "DONE"

    try:
        from main import _workflow_widget_todo_candidates
        widget_candidates = _workflow_widget_todo_candidates(ctx, p.url)
    except Exception:
        widget_candidates = []

    bdd_candidates = _bdd_workflow_candidates(ctx, p)
    candidates = bdd_candidates + _workflow_opportunity_candidates(
        ctx,
        p,
        has_fillable_fields=has_fillable_fields,
        form_dedup_key=form_dedup_key,
    )
    if widget_candidates:
        candidates = widget_candidates + candidates
    if not candidates:
        return "DONE"
    candidates = _rank_workflow_opportunity_candidates(ctx, p.url, candidates)

    from main import (
        _begin_action_attempt,
        _log_plan,
        _record_action_failure,
        _supervisor_recovery_snapshot,
        _workflow_widget_todo_mark_attempt,
    )

    current_url = _normalize_url(p.url)
    tried = getattr(ctx, "_workflow_opportunity_tried", None)
    if not isinstance(tried, set):
        tried = set()
        setattr(ctx, "_workflow_opportunity_tried", tried)

    for candidate in candidates[:6]:
        kind = str(candidate.get("kind") or "")
        target = str(candidate.get("target") or "")
        action_name = str(candidate.get("action_name") or "click")
        key = f"{current_url}|{target}|{kind}"
        if key in tried:
            continue
        cooldown_keys = [str(key) for key in (candidate.get("cooldown_keys") or []) if str(key or "").strip()]
        bdd_plan = candidate.get("bdd_plan") if isinstance(candidate.get("bdd_plan"), dict) else {}
        bdd_cooldown_keys = _bdd_plan_cooldown_keys(bdd_plan) + [f"target|{target}"]
        if _workflow_opportunity_cooldown_reason(ctx, *cooldown_keys):
            continue
        if _bdd_workflow_cooldown_reason(ctx, *bdd_cooldown_keys):
            continue
        tried.add(key)

        ctx._current_stage = "Workflow Opportunity"
        ctx._workflow_opportunity_attempts = int(getattr(ctx, "_workflow_opportunity_attempts", 0) or 0) + 1
        ctx._workflow_opportunity_last_action = f"{kind}:{target}"
        _log(
            "WorkflowOpportunity",
            f"{kind}: {candidate.get('reason')} -> {target} "
            f"text={candidate.get('text')!r} stall={stall} elapsed={elapsed:.0f}s "
            f"score={candidate.get('_adjusted_score', candidate.get('score'))}"
            f"/{candidate.get('score')} penalty={candidate.get('_history_penalty', 0)}",
        )
        ctx.plan = [PlanningNode(
            goal="workflow_opportunity_action",
            motivation=f"{kind}: {candidate.get('reason')}",
        )]
        _log_plan(ctx)
        _begin_action_attempt(
            ctx,
            action_type=action_name,
            source_url=p.url,
            target=target,
            reason=f"workflow_opportunity:{kind}",
        )
        ctx._workflow_opportunity_pending = {
            "accepted_step": int(getattr(ctx, "_current_step", 0) or 0),
            "kind": kind,
            "target": target,
            "source_url": current_url,
            "baseline": _supervisor_recovery_snapshot(ctx),
            "cooldown_keys": cooldown_keys,
            "bdd_plan": bdd_plan,
            "widget_todo_id": str(candidate.get("widget_todo_id") or ""),
            "text": str(candidate.get("text") or ""),
            "label_key": _workflow_candidate_label_key(candidate),
        }
        _workflow_widget_todo_mark_attempt(ctx, str(candidate.get("widget_todo_id") or ""))
        params = {"url": target} if action_name == "navigate" else {"selector": str(candidate.get("selector") or target)}
        result = ctx.runtime.browser.execute(ActionCommand(
            goal_id="workflow_opportunity",
            action_name=action_name,
            params=params,
        ))
        if getattr(result, "success", True):
            ctx._recent_actions.append(f"WorkflowOpportunity:{kind} {target}")
            return "CONTINUE"
        error_text = str(getattr(result, "error", "") or "")
        _record_action_failure(ctx, reason=f"workflow_opportunity_{kind}_failed")
        if _maybe_bridge_workflow_overlay_intercepted(
            ctx,
            p,
            candidate,
            error_text=error_text,
        ):
            return "CONTINUE"
        ctx._workflow_opportunity_pending = {}
        _log("WorkflowOpportunity", f"{kind} failed for {target}: {error_text}")
    return "DONE"


def _handle_exploration(ctx: AgentContext, p: Perception, state: Dict[str, Any]) -> str:
    """Navigate to an unvisited link on the current page.

    Returns "CONTINUE" if navigated somewhere new, "DONE" if exhausted.
    """
    from main import (
        _begin_action_attempt,
        _is_action_on_cooldown,
        _log_plan,
        _run_workflow_cycle_refresh,
        _track_coverage,
    )
    _enqueue_current_page_links(ctx, p, state)

    # --- BFS Step 2: Dequeue next unvisited URL (tier-prioritized) ---
    next_url = _bfs_dequeue(ctx)
    if next_url:
        ctx._visited_links.add(_normalize_url(next_url))
        link_intent = _classify_crud_intent("", "a", next_url)
        intent_val = link_intent.value if hasattr(link_intent, 'value') else link_intent
        intent_prefix = f"[{intent_val}] " if link_intent != CRUDIntent.UNKNOWN else ""
        _log("BFS", f"Navigate -> {next_url} (queue remaining: {_bfs_total_size(ctx)})")
        ctx.plan = [PlanningNode(goal="bfs_explore", motivation=f"{intent_prefix}BFS: visit queued link")]
        _log_plan(ctx)

        _begin_action_attempt(
            ctx,
            action_type="navigate",
            source_url=p.url,
            target=next_url,
            reason="bfs_explore",
        )
        ctx.runtime.browser.execute(ActionCommand(
            goal_id="bfs_explore", action_name="navigate", params={"url": next_url},
        ))
        return "CONTINUE"

    # --- BFS Step 3: Fallback — check site-map for states not yet visited ---
    site_map: DirectedGraph = ctx.runtime.site_map
    best_sitemap_url = None
    best_sitemap_score = float("-inf")
    best_sitemap_idx = -1
    for idx, (ui_hash, sn) in enumerate(site_map.states.items()):
        if sn.url and _normalize_url(sn.url) not in ctx._visited_links:
            from main import _frontier_url_rank, _is_actionability_route_on_cooldown, _is_blacklisted_page_family, _is_similarity_route_on_cooldown, _planned_navigation_block_reason, _role_allows_navigation, _workflow_refresh_score_floor
            if _is_blacklisted_page_family(ctx, sn.url):
                continue
            if not _role_allows_navigation(ctx, sn.url):
                continue
            block_reason = _planned_navigation_block_reason(ctx, sn.url)
            if block_reason:
                continue
            if _is_similarity_route_on_cooldown(ctx, sn.url):
                continue
            if _is_actionability_route_on_cooldown(ctx, sn.url):
                continue
            if _is_action_on_cooldown(ctx, action_type="navigate", source_url=p.url, target=sn.url):
                continue
            candidate_score = _frontier_url_rank(ctx, sn.url)
            if (
                candidate_score > best_sitemap_score
                or (candidate_score == best_sitemap_score and (best_sitemap_idx < 0 or idx < best_sitemap_idx))
            ):
                best_sitemap_url = sn.url
                best_sitemap_score = candidate_score
                best_sitemap_idx = idx

    sitemap_floor = -999.0
    if best_sitemap_url:
        sitemap_floor = _workflow_refresh_score_floor(ctx, reason="bfs_sitemap")
        if best_sitemap_score < sitemap_floor:
            _log("BFS", f"Skip site-map fallback low-score candidate -> {best_sitemap_url} (score={best_sitemap_score:.2f}, floor={sitemap_floor:.2f})")
            best_sitemap_url = None

    if best_sitemap_url:
        ctx._visited_links.add(_normalize_url(best_sitemap_url))
        _log("BFS", f"Navigate via site-map -> {best_sitemap_url} (score={best_sitemap_score:.2f})")
        _begin_action_attempt(
            ctx,
            action_type="navigate",
            source_url=p.url,
            target=best_sitemap_url,
            reason="bfs_sitemap",
        )
        ctx.runtime.browser.execute(ActionCommand(
            goal_id="bfs_sitemap", action_name="navigate", params={"url": best_sitemap_url},
        ))
        return "CONTINUE"

    # --- BFS Step 4: Seed URL Navigation ---
    seed_result = _navigate_next_seed_url(ctx)
    if seed_result == "CONTINUE":
        return "CONTINUE"

    # --- BFS Step 4.5: Generic workflow-cycle refresh ---
    refreshed = _run_workflow_cycle_refresh(
        ctx,
        reason="bfs_exhausted",
        bootstrap_limit=8,
        graph_limit=18,
    )
    if refreshed:
        next_url = _bfs_dequeue(ctx)
        if next_url:
            ctx._visited_links.add(_normalize_url(next_url))
            _log("WorkflowCycle", f"Navigate -> {next_url} (queue remaining: {_bfs_total_size(ctx)})")
            ctx.plan = [PlanningNode(
                goal="workflow_cycle_explore",
                motivation="Workflow cycle refresh: bootstrap new create/register/discovered paths",
            )]
            _log_plan(ctx)
            _begin_action_attempt(
                ctx,
                action_type="navigate",
                source_url=p.url,
                target=next_url,
                reason="workflow_cycle",
            )
            ctx.runtime.browser.execute(ActionCommand(
                goal_id="workflow_cycle", action_name="navigate", params={"url": next_url},
            ))
            return "CONTINUE"

    _think("BFS: All reachable links have been visited — exploration complete")

    # --- BFS Step 5: LLM Exploration Completeness Check ---
    rescue = _llm_exploration_rescue(ctx, p, stall_reason="bfs_complete")
    if rescue == "CONTINUE":
        return "CONTINUE"

    return "DONE"


# ---------------------------------------------------------------------------
# Dynamic mounting detection — probe hover to discover hidden menus
# ---------------------------------------------------------------------------

_HOVER_PROBE_TAGS = {"div", "span", "li", "nav", "ul"}
_HOVER_PROBE_SELECTORS_TRIED: set = set()  # global dedup for hover probing


def _probe_dynamic_elements(ctx: AgentContext, state: Dict[str, Any]) -> int:
    """Hover over container elements (div/span/nav/li) to discover dynamically
    mounted menus or dropdowns. Returns count of newly discovered elements."""
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return 0

    page = browser.page
    raw_html = str(state.get("html") or "")
    current_url = str(state.get("url") or "")

    # Find hoverable container elements with text (potential menu triggers)
    candidates = ctx.viewport.get_actionable_elements(raw_html, required_resources=[])
    hover_targets = []
    for c in candidates:
        tag = c.get("tag", "").lower()
        selector = c.get("selector", "")
        text = c.get("text", "").strip()
        if not selector or not text:
            continue
        # Only probe elements that could be menu triggers
        if tag in _HOVER_PROBE_TAGS or "dropdown" in selector.lower() or "menu" in selector.lower():
            dedup_key = f"{current_url}|{selector}"
            if dedup_key not in _HOVER_PROBE_SELECTORS_TRIED:
                hover_targets.append(selector)
                _HOVER_PROBE_SELECTORS_TRIED.add(dedup_key)

    if not hover_targets:
        return 0

    # Get pre-hover element count
    pre_elements = set()
    pre_candidates = ctx.viewport.get_actionable_elements(raw_html, required_resources=[])
    for c in pre_candidates:
        if c.get("selector"):
            pre_elements.add(c["selector"])

    new_elements_found = 0
    # Probe up to 5 hover targets per page visit to avoid slowdown
    for selector in hover_targets[:5]:
        try:
            browser.execute(ActionCommand(
                goal_id="probe_hover", action_name="hover", params={"selector": selector},
            ))
            # Re-read DOM after hover
            post_html = page.content()
            post_candidates = ctx.viewport.get_actionable_elements(post_html, required_resources=[])
            post_selectors = {c["selector"] for c in post_candidates if c.get("selector")}
            newly_visible = post_selectors - pre_elements
            if newly_visible:
                _log("Hover", f"Hover on '{selector}' revealed {len(newly_visible)} new element(s)")
                new_elements_found += len(newly_visible)
                pre_elements.update(newly_visible)
        except Exception:
            pass

    return new_elements_found


# ---------------------------------------------------------------------------
# CRUD classifier → now in core/classifiers.py
# _classify_crud_intent, _normalize_url, _form_fingerprint,
# _CREATE/_READ/_UPDATE/_DELETE_PATTERNS, _CRUD_ACTION_PATTERNS,
# _SKIP_LINK_PATTERNS, _SKIP_ELEMENT_PATTERNS, _NOISE_QUERY_PARAMS,
# _SUCCESS_PHRASES, _SAVE_BUTTON_SELECTORS, _SAVE_BUTTON_TEXT_PATTERNS
# are imported from core.classifiers at top of file.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Element registration — register all interactive elements on each page
# ---------------------------------------------------------------------------

def _register_page_elements(ctx: AgentContext, state: Dict[str, Any]) -> None:
    """Extract all interactive elements from the current page and register
    them to the DirectedGraph under the current state.
    Also probes for dynamically mounted elements via hover."""
    site_map: DirectedGraph = ctx.runtime.site_map
    ui_hash = ctx.last_state_hash
    if not ui_hash or ui_hash not in site_map.states:
        return

    # Probe hover for dynamic elements first
    new_from_hover = _probe_dynamic_elements(ctx, state)
    if new_from_hover > 0:
        # Re-read state after hover probing may have revealed new elements
        state = ctx.runtime.browser.observe_state()

    raw_html = str(state.get("html") or "")
    candidates = list(ctx.viewport.get_actionable_elements(raw_html, required_resources=[]))
    viewport_candidate_count = len(candidates)

    # When the semantic viewport misses SPA controls, fall back to the live DOM
    # observer used by the structured snapshot path. This keeps the graph's
    # element registry populated even when STRUCTURED=OFF in the ablation.
    live_dom_added = 0
    live_dom_seen = 0
    live_dom_error = ""
    page = getattr(ctx.runtime.browser, "page", None)
    if page is not None:
        try:
            from core.structured_observer import capture_structured_observer_snapshot

            snapshot = capture_structured_observer_snapshot(
                page,
                state=state,
                step=int(getattr(ctx, "_current_step", 0) or 0),
                max_elements=int(getattr(ctx, "_structured_observer_max_elements", 80) or 80),
            )
            live_dom_seen = len(snapshot.get("elements") or [])
            seen_selectors = {
                str(c.get("selector") or "").strip()
                for c in candidates
                if str(c.get("selector") or "").strip()
            }
            for item in snapshot.get("elements") or []:
                if not isinstance(item, dict):
                    continue
                selector = str(item.get("selector") or "").strip()
                if not selector or selector in seen_selectors:
                    continue
                seen_selectors.add(selector)
                live_dom_added += 1
                candidates.append(
                    {
                        "tag": str(item.get("tag") or ""),
                        "selector": selector,
                        "text": str(item.get("text") or ""),
                        "aria_label": str(item.get("aria_label") or ""),
                        "name": str(item.get("name") or ""),
                        "type": str(item.get("type") or ""),
                        "value": "",
                        "href": str(item.get("href") or ""),
                        "title": str(item.get("title") or ""),
                        "role": str(item.get("role") or ""),
                    }
                )
        except Exception:
            live_dom_error = "capture_failed"
    else:
        live_dom_error = "browser_page_unavailable"

    elements: List[InteractiveElement] = []
    for c in candidates:
        tag = c.get("tag", "")
        selector = c.get("selector", "")
        if not selector:
            continue
        # Classify element type
        if tag == "a":
            etype = "link"
        elif tag in ("button",) or c.get("type", "") in ("submit", "button"):
            etype = "button"
        elif tag == "select":
            etype = "select"
        elif tag in ("input", "textarea"):
            etype = "input"
        else:
            etype = tag

        text = c.get("text", "")[:80]  # limit text length
        intent = _classify_crud_intent(text, tag, _normalize_url(str(state.get("url", ""))))
        semantic_role = (
            c.get("aria_label", "")
            or c.get("name", "")
            or c.get("title", "")
            or c.get("role", "")
            or ("LINK" if etype == "link" else "")
            or "UNKNOWN"
        )
        elements.append(InteractiveElement(
            selector=selector,
            tag=tag,
            text=text,
            element_type=etype,
            semantic_role=semantic_role,
            crud_intent=intent,
        ))

    if elements:
        site_map.register_elements(ui_hash, elements)
        if live_dom_added:
            _log(
                "Elements",
                f"Registered {len(elements)} interactive elements on {ui_hash[:8]} "
                f"(live-dom fallback +{live_dom_added})",
            )
        else:
            _log("Elements", f"Registered {len(elements)} interactive elements on {ui_hash[:8]}")
    elif viewport_candidate_count or live_dom_seen or live_dom_error:
        _log(
            "Elements",
            f"No graph elements registered on {ui_hash[:8]} "
            f"(viewport={viewport_candidate_count}, live_dom_seen={live_dom_seen}, "
            f"live_dom_added={live_dom_added}, error={live_dom_error or 'none'})",
        )


# ---------------------------------------------------------------------------
# P1: Modal Form-Filler — fill+submit modals opened by idle clicks
# ---------------------------------------------------------------------------

def _idle_fill_modal_if_present(ctx: AgentContext) -> bool:
    """After an idle click opens a modal with form fields, fill and submit it.

    When an element click triggers a modal/overlay that contains fillable
    form fields, the agent perceives, deduplicates, and fills the modal
    using the generic form handler.

    Uses polling (up to 2s) instead of a fixed wait to reliably detect
    AJAX-loaded modal content.

    Returns True if a modal form was detected and processed.
    """
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return False
    page = browser.page

    # Poll for modal with form fields (covers animation + AJAX load)
    modal_found = False
    for _poll in range(10):  # 10 × 200ms = 2s max
        page.wait_for_timeout(200)
        if _overlay_has_form_fields(page):
            modal_found = True
            break
    if not modal_found:
        return False

    _log("P1-Modal", "Modal with form fields detected after idle click — filling")

    # Re-perceive the page state (now with modal visible)
    state = ctx.runtime.browser.observe_state()
    perception = ctx.perceptor.perceive(state)

    # Enrich with live DOM fields (modal content may not be in raw HTML)
    from agent_framework.page_perception import PagePerceptor
    PagePerceptor.enrich_form_fields_from_dom(perception, page)

    # Check if this modal form was already filled (dedup).
    # Use a "MODAL|" prefix so that modal forms are in a separate dedup
    # namespace from the main page forms filled by _reason_and_act.
    form_dedup_key = f"MODAL|{_normalize_url(perception.url)}|{_form_fingerprint(perception)}"
    if form_dedup_key in ctx._filled_states:
        _log("P1-Modal", f"Modal form already filled (fingerprint match) — dismissing")
        _dismiss_overlays(ctx, force_dismiss=True)
        return False

    ctx._filled_states.add(form_dedup_key)

    # Use _handle_generic_form to fill and submit
    result = _handle_generic_form(ctx, perception, state)
    _log("P1-Modal", f"Modal form handling result: {result}")

    # Dismiss modal if still open after form submission
    _dismiss_overlays(ctx, force_dismiss=True)

    return True


# ---------------------------------------------------------------------------
# P2: Save-Button Affinity — click Save after idle interactions
# (_SAVE_BUTTON_SELECTORS, _SAVE_BUTTON_TEXT_PATTERNS → core/classifiers.py)
# ---------------------------------------------------------------------------


def _idle_click_save_if_present(ctx: AgentContext, uid: str) -> bool:
    """After idle interaction (toggle/checkbox/select), look for a Save button
    on the current page and click it.  Returns True if a save button was found
    and clicked."""
    from main import _role_allows_navigation, _track_coverage
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return False
    page = browser.page
    if not _role_allows_navigation(ctx, page.url):
        _log("IdleRole", f"Skip save click on role-blocked current URL -> {_normalize_url(page.url)}")
        return False
    site_map: DirectedGraph = ctx.runtime.site_map

    # 1. Text-based discovery — find any visible button with save-like text
    #    (generic: works on any framework without hardcoded element IDs)
    try:
        buttons = page.query_selector_all("button, input[type='submit']")
        for btn in buttons:
            if not btn.is_visible():
                continue
            btn_text = (btn.text_content() or btn.get_attribute("value") or "").strip()
            if _SAVE_BUTTON_TEXT_PATTERNS.search(btn_text):
                _log("P2-Save", f"Clicking save button by text: '{btn_text}'")
                btn.click()
                page.wait_for_timeout(500)
                _track_coverage(ctx, ctx.runtime.browser.observe_state())
                return True
    except Exception:
        pass

    # 2. Generic submit-type selectors (HTML standard)
    for sel in _SAVE_BUTTON_SELECTORS:
        try:
            btn = page.query_selector(sel)
            if btn and btn.is_visible():
                _log("P2-Save", f"Clicking save button: {sel}")
                btn.click()
                page.wait_for_timeout(500)
                site_map.mark_element_interacted(uid, sel)
                _track_coverage(ctx, ctx.runtime.browser.observe_state())
                return True
        except Exception:
            continue

    return False


# ---------------------------------------------------------------------------
# P8: Dropdown/popup follow-through — click revealed elements after trigger
# ---------------------------------------------------------------------------

_IDLE_REVEAL_MAX = 5  # max newly revealed elements to interact with per trigger


def _idle_explore_revealed_elements(
    ctx: AgentContext,
    site_map: DirectedGraph,
    trigger_uid: str,
    trigger_selector: str = "",
) -> int:
    """After clicking a trigger element (e.g. Filter button), re-scan the DOM
    for newly appeared interactive elements and click up to _IDLE_REVEAL_MAX
    of them.  This ensures dropdown/popup content is exercised.

    When clicking a revealed option (like a filter category "Name") opens
    a sub-panel with text inputs, this function fills the input and submits
    (Enter key) to complete the filter workflow.

    When the dropdown closes after clicking an option, re-clicks the trigger
    to re-open it for the next option instead of stopping.

    Returns the number of newly revealed elements interacted with.
    """
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return 0
    page = browser.page
    from main import _role_allows_navigation

    if not _role_allows_navigation(ctx, page.url):
        _log("IdleRole", f"Skip reveal chain on role-blocked current URL -> {_normalize_url(page.url)}")
        return 0

    # Give popup/dropdown animation time to render
    try:
        page.wait_for_timeout(400)
    except Exception:
        pass

    # Snapshot visible inputs BEFORE the trigger click so we can detect new ones
    pre_inputs = _snapshot_visible_inputs(page)

    # Re-read DOM and detect new actionable elements
    post_html = page.content()
    post_elements = ctx.viewport.get_actionable_elements(post_html, required_resources=[])

    # Compare selectors with what's already registered on this state
    known_selectors: set = set()
    state_node = site_map.states.get(trigger_uid)
    if state_node:
        for ie in state_node.elements:
            known_selectors.add(ie.selector)

    # Find genuinely new elements (not already registered)
    new_elements = []
    for el in post_elements:
        sel = el.get("selector", "")
        text = el.get("text", "").strip()
        if not sel or not text:
            continue
        if sel in known_selectors:
            continue
        dedup_key = f"{_normalize_url(state_node.url if state_node else '')}|{sel}"
        if dedup_key in ctx._interacted_url_selectors:
            continue
        new_elements.append(el)

    if not new_elements:
        return 0

    _log("P8-Reveal", f"Trigger click revealed {len(new_elements)} new element(s) — interacting with up to {_IDLE_REVEAL_MAX}")

    interacted = 0
    for el in new_elements[:_IDLE_REVEAL_MAX]:
        sel = el["selector"]
        text = el.get("text", "").strip()
        tag = el.get("tag", "")
        # Skip noise elements
        if any(pat in f"{text} {sel}".lower() for pat in _SKIP_ELEMENT_PATTERNS):
            continue
        try:
            _log("P8-Reveal", f"Click revealed <{tag}> '{text[:40]}' → {sel}")
            browser.execute(ActionCommand(
                goal_id="idle_reveal", action_name="click", params={"selector": sel},
            ))
            # Mark interacted so idle strategy doesn't retry
            dedup_key = f"{_normalize_url(state_node.url if state_node else '')}|{sel}"
            ctx._interacted_url_selectors.add(dedup_key)
            if trigger_uid in site_map.states:
                site_map.mark_element_interacted(trigger_uid, sel)
            interacted += 1

            # Wait for sub-panel animation (React components need more time)
            try:
                page.wait_for_timeout(800)
            except Exception:
                pass

            # --- P8-Filter: Detect & fill newly appeared inputs ---
            # After clicking a filter option (e.g. "Name"), a sub-panel
            # with text input may appear.  Fill it and submit so the
            # filter actually fires a search request.
            _p8_fill_revealed_inputs(ctx, page, pre_inputs)

            # If click navigated away, stop — the main loop will handle new page
            current_url = page.url
            if not _role_allows_navigation(ctx, current_url):
                _log("IdleRole", f"Stopping reveal chain after role-blocked navigation -> {_normalize_url(current_url)}")
                break
            # P8-Guard: if click navigated to an external URL, go back immediately
            _aut_origin = urlparse(ctx.aut_url).netloc if hasattr(ctx, 'aut_url') else ""
            _cur_origin = urlparse(current_url).netloc
            if _aut_origin and _cur_origin and _cur_origin != _aut_origin:
                _log("P8-Reveal", f"External URL detected: {current_url[:60]} — navigating back")
                try:
                    page.goto(ctx.aut_url, wait_until="domcontentloaded", timeout=10000)
                except Exception:
                    pass
                break
            if state_node and _normalize_url(current_url) != _normalize_url(state_node.url):
                _log("P8-Reveal", f"Click navigated to {current_url} — stopping reveal chain")
                break

            # Check if dropdown/popup is still open for next option
            if interacted < min(len(new_elements), _IDLE_REVEAL_MAX):
                try:
                    check_html = page.content()
                    check_els = ctx.viewport.get_actionable_elements(check_html, required_resources=[])
                    check_sels = {e.get("selector", "") for e in check_els}
                    next_sel = new_elements[interacted]["selector"] if interacted < len(new_elements) else None
                    if next_sel and next_sel not in check_sels:
                        # Dropdown closed — re-click trigger to re-open
                        _log("P8-Reveal", "Dropdown closed — re-clicking trigger to re-open")
                        _reopen = _p8_reopen_trigger(browser, page, trigger_selector, state_node)
                        if not _reopen:
                            _log("P8-Reveal", "Could not re-open trigger — stopping reveal chain")
                            break
                        # Re-snapshot inputs after re-open
                        pre_inputs = _snapshot_visible_inputs(page)
                except Exception:
                    break

        except Exception as exc:
            _log("P8-Reveal", f"Error clicking '{sel}': {exc}")

    return interacted


def _snapshot_visible_inputs(page) -> set:
    """Return a set of (selector-like) identifiers for currently visible input fields.
    
    Includes standard inputs AND React-style contenteditable/role=textbox elements.
    """
    try:
        return set(page.evaluate("""() => {
            const results = [];
            // Standard form inputs
            const inputs = document.querySelectorAll('input, textarea, select');
            for (const el of inputs) {
                if (el.offsetParent !== null && el.offsetWidth > 0) {
                    const id = el.id ? '#' + el.id : '';
                    const name = el.name ? '[name=' + el.name + ']' : '';
                    results.push(el.tagName + id + name + '|' + el.type);
                }
            }
            // React-style contenteditable / role=textbox
            const ce = document.querySelectorAll('[contenteditable="true"], [role="textbox"], [role="searchbox"]');
            for (const el of ce) {
                if (el.offsetParent !== null && el.offsetWidth > 0) {
                    const id = el.id ? '#' + el.id : '';
                    const cls = el.className ? '.' + el.className.split(' ')[0] : '';
                    results.push('CE' + id + cls + '|contenteditable');
                }
            }
            return results;
        }"""))
    except Exception:
        return set()


def _p8_fill_revealed_inputs(ctx: AgentContext, page, pre_inputs: set) -> bool:
    """After clicking a filter option, detect newly appeared text inputs,
    fill them with a test value, and press Enter to submit the filter.

    Returns True if inputs were filled and submitted.
    """
    post_inputs = _snapshot_visible_inputs(page)
    new_input_sigs = post_inputs - pre_inputs
    if not new_input_sigs:
        return False

    _log("P8-Filter", f"Detected {len(new_input_sigs)} new input(s) after filter option click: {list(new_input_sigs)[:5]}")

    # Find the actual new input elements and fill them
    filled = False
    try:
        # --- Standard HTML inputs ---
        inputs = page.query_selector_all("input:visible, textarea:visible")
        for inp in inputs:
            try:
                if not inp.is_visible():
                    continue
                inp_type = (inp.get_attribute("type") or "text").lower()
                if inp_type in ("hidden", "submit", "button", "checkbox", "radio", "file"):
                    continue
                # Build a signature to check if this is a NEW input
                inp_id = inp.get_attribute("id") or ""
                inp_name = inp.get_attribute("name") or ""
                tag = inp.evaluate("el => el.tagName")
                sig = f"{tag}{'#' + inp_id if inp_id else ''}{'[name=' + inp_name + ']' if inp_name else ''}|{inp_type}"
                if sig not in new_input_sigs:
                    continue
                # Choose a fill value based on type
                placeholder = (inp.get_attribute("placeholder") or "").lower()
                if inp_type == "email" or "email" in placeholder:
                    value = "test@example.com"
                elif inp_type == "number":
                    value = "1"
                elif inp_type == "date":
                    value = "2024-01-01"
                else:
                    value = "test"
                _log("P8-Filter", f"Filling new input ({inp_type}) with '{value}'")
                inp.fill(value)
                filled = True
                # Press Enter to submit the filter
                try:
                    page.wait_for_timeout(200)
                    inp.press("Enter")
                    _log("P8-Filter", "Pressed Enter to submit filter")
                    page.wait_for_timeout(500)
                except Exception:
                    pass
                break  # Fill one input per filter option click
            except Exception:
                continue

        # --- Select dropdowns (e.g. "Can access Keystone" boolean filter) ---
        if not filled:
            select_sigs = {s for s in new_input_sigs if s.startswith("SELECT")}
            if select_sigs:
                for sel_el in page.query_selector_all("select:visible"):
                    try:
                        if not sel_el.is_visible():
                            continue
                        sel_id = sel_el.get_attribute("id") or ""
                        sel_name = sel_el.get_attribute("name") or ""
                        sig = f"SELECT{'#' + sel_id if sel_id else ''}{'[name=' + sel_name + ']' if sel_name else ''}|select-one"
                        if sig not in select_sigs:
                            continue
                        # Pick the second option (first is usually "—" placeholder)
                        options = sel_el.query_selector_all("option")
                        if len(options) >= 2:
                            val = options[1].get_attribute("value") or ""
                            label = options[1].text_content() or val
                            _log("P8-Filter", f"Selecting option '{label}' in filter dropdown")
                            sel_el.select_option(index=1)
                            filled = True
                            page.wait_for_timeout(500)
                            break
                    except Exception:
                        continue

        # --- React-style contenteditable / role=textbox ---
        if not filled:
            ce_sigs = {s for s in new_input_sigs if s.startswith("CE")}
            if ce_sigs:
                for ce_el in page.query_selector_all('[contenteditable="true"]:visible, [role="textbox"]:visible, [role="searchbox"]:visible'):
                    try:
                        if not ce_el.is_visible():
                            continue
                        _log("P8-Filter", "Filling React contenteditable/textbox with 'test'")
                        ce_el.click()
                        page.keyboard.type("test")
                        filled = True
                        try:
                            page.wait_for_timeout(200)
                            page.keyboard.press("Enter")
                            _log("P8-Filter", "Pressed Enter to submit filter")
                            page.wait_for_timeout(500)
                        except Exception:
                            pass
                        break
                    except Exception:
                        continue

    except Exception as exc:
        _log("P8-Filter", f"Error filling revealed inputs: {exc}")

    return filled


def _p8_reopen_trigger(browser, page, trigger_selector: str, state_node) -> bool:
    """Re-click the trigger element to re-open the dropdown/popup.

    Returns True if the trigger was successfully re-clicked.
    """
    if not trigger_selector:
        return False
    try:
        page.wait_for_timeout(300)
        el = page.query_selector(trigger_selector)
        if el and el.is_visible():
            browser.execute(ActionCommand(
                goal_id="idle_reopen", action_name="click",
                params={"selector": trigger_selector},
            ))
            page.wait_for_timeout(400)
            return True
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Idle strategy — interact with unvisited elements for coverage
# (_SKIP_ELEMENT_PATTERNS, _CRUD_ACTION_PATTERNS → core/classifiers.py)
# ---------------------------------------------------------------------------

import re as _re_search

# Selectors / names that identify global search bars.  These appear on every
# page and navigating through them interferes with real form testing.
_SEARCH_INPUT_RE = _re_search.compile(
    r'input\[name=["\']?s["\']?\]'           # input[name="s"] — Faveo, WordPress, etc.
    r'|input\[name=["\']?(?:q|query|search|keyword|term)["\']?\]'
    r'|\[role=["\']?search["\']?\]'
    r'|\.search-input|#search-input|\.search-box|#search-box'
    r'|\[type=["\']?search["\']?\]',
    _re_search.IGNORECASE,
)


def _is_search_input(el) -> bool:
    """Return True if the element looks like a global search field."""
    sel = getattr(el, 'selector', '') or ''
    if not isinstance(sel, str):
        sel = ""
    if _SEARCH_INPUT_RE.search(sel):
        return True
    role = getattr(el, 'semantic_role', '') or ''
    if role == 'SEARCH_QUERY':
        return True
    return False


def _idle_action_token(element: Any) -> str:
    """Build a stable token for anti-repeat tracking across similar pages."""
    text = " ".join(str(getattr(element, "text", "") or "").strip().lower().split())
    selector = " ".join(str(getattr(element, "selector", "") or "").strip().lower().split())
    if text:
        return text[:40]
    if selector:
        return selector[:60]
    return str(getattr(element, "element_type", "unknown") or "unknown")


def _idle_url_action_key(url: str, element: Any) -> str:
    return f"{_normalize_url(url)}|{_idle_action_token(element)}"


def _idle_family_action_key(url: str, element: Any) -> str:
    from main import _page_family_key
    return f"{_page_family_key(url)}|{_idle_action_token(element)}"


def _idle_repeat_penalty(ctx: AgentContext, url: str, element: Any) -> int:
    """Return 1 when an action has already repeated too often locally or by family."""
    norm_url = _normalize_url(url)
    url_key = _idle_url_action_key(norm_url, element)
    family_key = _idle_family_action_key(norm_url, element)
    url_hits = getattr(ctx, "_action_exec_count", {}).get(url_key, 0)
    family_hits = getattr(ctx, "_action_family_exec_count", {}).get(family_key, 0)
    family_cap = getattr(ctx, "_ACTION_FAMILY_REPEAT_CAP", getattr(ctx, "_ACTION_REPEAT_CAP", 3))
    if url_hits >= getattr(ctx, "_ACTION_REPEAT_CAP", 3):
        return 1
    if family_hits >= family_cap:
        return 1
    return 0


def _is_low_yield_idle_element(ctx: AgentContext, state_node: Any, element: Any) -> bool:
    """Detect stale filter/search actions that are unlikely to unlock new behavior."""
    url = _normalize_url(getattr(state_node, "url", "") or "")
    if not url:
        return False

    combined_text = f"{getattr(element, 'text', '')} {getattr(element, 'selector', '')}"
    is_toolbarish = bool(_TOOLBAR_ACTION_PATTERNS.search(combined_text))
    is_select = getattr(element, "element_type", "") == "select"
    if not (is_toolbarish or is_select or _is_search_input(element)):
        return False

    page_stalls = getattr(ctx, "_page_stall_count", {}).get(url, 0)
    visit_count = int(getattr(state_node, "visit_count", 0) or 0)
    url_hits = getattr(ctx, "_action_exec_count", {}).get(_idle_url_action_key(url, element), 0)
    family_hits = getattr(ctx, "_action_family_exec_count", {}).get(_idle_family_action_key(url, element), 0)

    return (
        page_stalls >= 2
        or visit_count >= 4
        or url_hits >= 2
        or family_hits >= getattr(ctx, "_ACTION_FAMILY_REPEAT_CAP", getattr(ctx, "_ACTION_REPEAT_CAP", 3))
    )


def _idle_element_target_url(base_url: str, element: Any) -> str:
    """Return the URL a link-like idle element would navigate to, if known."""
    selector = str(getattr(element, "selector", "") or "")
    href_match = _NAV_TARGET_HREF_RE.search(selector)
    if href_match:
        return _normalize_url(urljoin(base_url, href_match.group(1).strip()))
    href = str(getattr(element, "href", "") or "").strip()
    if href:
        return _normalize_url(urljoin(base_url, href))
    return ""


def _click_target_url_from_selector(base_url: str, target: str) -> str:
    """Return the href target embedded in an LLM click selector, if present."""
    href_match = _NAV_TARGET_HREF_RE.search(str(target or ""))
    if not href_match:
        return ""
    href = href_match.group(1).strip()
    if not href or href.startswith(("javascript:", "data:", "mailto:", "tel:")):
        return ""
    return _normalize_url(urljoin(base_url, href))


def _weighted_route_score_floor(ctx: AgentContext, *, reason: str, hint_text: str = "") -> float:
    from main import _workflow_refresh_score_floor

    floor = _workflow_refresh_score_floor(ctx, reason=reason)
    hint = str(hint_text or "")
    if _WORKFLOW_NEGATIVE_RE.search(hint):
        return max(floor, 0.75)
    if (
        _WORKFLOW_ADD_RE.search(hint)
        or _WORKFLOW_EDIT_RE.search(hint)
        or _WORKFLOW_COMMIT_RE.search(hint)
    ):
        return min(floor, -0.25)
    return floor


def _weighted_route_score_snapshot(
    ctx: AgentContext,
    candidate_url: str,
    *,
    reason: str,
    hint_text: str = "",
) -> tuple[float, float]:
    from main import _frontier_url_rank

    normalized = _normalize_url(candidate_url or "")
    if not normalized:
        return -999.0, -999.0
    floor = _weighted_route_score_floor(ctx, reason=reason, hint_text=hint_text)
    score = _frontier_url_rank(ctx, normalized)
    return score, floor


def _weighted_route_penalty_bucket(score: float, floor: float) -> int:
    if score >= max(1.5, floor + 1.0):
        return 0
    if score >= max(0.0, floor):
        return 1
    if score >= floor:
        return 2
    return 3


def _idle_target_is_demoted_workflow(ctx: AgentContext, base_url: str, element: Any) -> bool:
    target_url = _idle_element_target_url(base_url, element)
    if not target_url:
        return False
    try:
        from main import _workflow_page_is_demoted
        return bool(_workflow_page_is_demoted(ctx, target_url))
    except Exception:
        return False


def _idle_workflow_signal_penalty(
    ctx: AgentContext,
    source_url: str,
    element: Any,
    *,
    source_score: float,
    source_floor: float,
) -> int:
    """Rank idle elements by likely workflow value.

    Lower is better. This is intentionally generic: prefer submit / modal /
    create-edit controls and demote textless generic containers that tend to
    consume steps without opening real product flows.
    """
    normalized = _normalize_url(source_url or "")
    selector = str(getattr(element, "selector", "") or "")
    selector_lower = selector.lower()
    text = str(getattr(element, "text", "") or "").strip()
    semantic_role = str(getattr(element, "semantic_role", "") or "")
    crud_intent = str(getattr(element, "crud_intent", "") or "")
    element_type = str(getattr(element, "element_type", "") or "").lower()
    tag = str(getattr(element, "tag", "") or "").lower()
    combined = " ".join(
        part for part in (text, selector, semantic_role, crud_intent) if part
    )

    stats = (getattr(ctx, "_workflow_page_stats", {}) or {}).get(normalized)
    recent_actionable = float((stats or {}).get("recent_actionable_form_hits", 0.0) or 0.0)
    recent_submit = float((stats or {}).get("recent_submit_intent_hits", 0.0) or 0.0)
    recent_success = float((stats or {}).get("recent_post_submit_successes", 0.0) or 0.0)
    page_has_live_work = (
        recent_actionable >= 1.0
        or recent_submit >= 1.0
        or recent_success >= 0.5
    )

    has_submit_selector = (
        "type='submit'" in selector_lower
        or 'type="submit"' in selector_lower
        or "input[type='submit']" in selector_lower
        or 'input[type="submit"]' in selector_lower
        or any(token in selector_lower for token in ("save", "submit", "confirm", "apply"))
    )
    has_commit_hint = bool(
        has_submit_selector
        or _SAVE_BUTTON_TEXT_PATTERNS.search(combined)
        or _WORKFLOW_COMMIT_RE.search(combined)
    )
    has_workflow_open_hint = bool(
        _WORKFLOW_ADD_RE.search(combined)
        or _WORKFLOW_EDIT_RE.search(combined)
    )
    has_modal_hint = bool(_IDLE_MODAL_HINT_RE.search(combined))
    has_api_history = bool(
        getattr(element, "triggered_api_requests", False)
        or int(getattr(element, "api_request_count", 0) or 0) > 0
    )
    meaningful_role = semantic_role.strip().lower() not in ("", "unknown")
    buttonish_selector = bool(_IDLE_BUTTONISH_SELECTOR_RE.search(selector))
    generic_container = element_type in _IDLE_GENERIC_CONTAINER_TAGS or tag in _IDLE_GENERIC_CONTAINER_TAGS
    actionable_control = element_type in ("button", "input", "select", "textarea")
    blank_generic = (
        generic_container
        and not text
        and not meaningful_role
        and not buttonish_selector
        and not has_api_history
        and not has_commit_hint
        and not has_workflow_open_hint
        and not has_modal_hint
        and crud_intent in ("", "UNKNOWN")
    )

    if has_commit_hint or (page_has_live_work and (has_modal_hint or has_workflow_open_hint)):
        return 0
    if (
        has_modal_hint
        or has_workflow_open_hint
        or crud_intent in ("CREATE", "UPDATE")
        or has_api_history
    ):
        return 1
    if actionable_control or (buttonish_selector and text):
        return 2
    if text or meaningful_role or buttonish_selector:
        return 3
    if blank_generic and source_score < max(source_floor, 0.0):
        return 5
    if blank_generic:
        return 4
    return 3 if generic_container else 2


def _filter_idle_elements(
    ctx: AgentContext,
    site_map: DirectedGraph,
    all_uninteracted: List[tuple],
) -> List[tuple]:
    """Filter out logout-like, virtual, already-interacted, and error-page elements."""
    from main import (
        _action_failure_penalty,
        _is_action_on_cooldown,
        _is_actionability_route_on_cooldown,
        _is_off_target_documentation_page,
        _role_allows_navigation,
        _is_similarity_route_on_cooldown,
    )
    error_urls = set(getattr(ctx, '_error_page_memory', {}).keys())
    filtered = []
    # Anti-starvation: candidates rejected ONLY for scoring below the idle floor.
    # If every target is below floor we must not skip them all and idle forever
    # (livelock) — we re-admit the single least-bad one so the agent keeps moving
    # and can retry routes the newer form fixes now make winnable.
    below_floor: List[tuple] = []
    for uid, el in all_uninteracted:
        if any(pat in f"{el.text} {el.selector}".lower() for pat in _SKIP_ELEMENT_PATTERNS):
            site_map.mark_element_interacted(uid, el.selector)
            continue
        # Skip global search inputs — they navigate to search results and
        # interfere with real form filling (login/register/create-ticket).
        if _is_search_input(el):
            site_map.mark_element_interacted(uid, el.selector)
            continue
        sn = site_map.states.get(uid)
        if not sn or not sn.url:
            site_map.mark_element_interacted(uid, el.selector)
            continue
        if sn.is_virtual:
            site_map.mark_element_interacted(uid, el.selector)
            continue
        dedup_key = f"{_normalize_url(sn.url)}|{el.selector}"
        if not _role_allows_navigation(ctx, sn.url):
            _log("IdleRole", f"Skip role-blocked idle state -> {_normalize_url(sn.url)}")
            continue
        if _is_off_target_documentation_page(sn.url):
            site_map.mark_element_interacted(uid, el.selector)
            ctx._interacted_url_selectors.add(dedup_key)
            _log("IdlePrune", f"Pruned documentation/manual page element on {_normalize_url(sn.url)}")
            continue
        # Skip elements on known error pages
        if _normalize_url(sn.url) in error_urls:
            site_map.mark_element_interacted(uid, el.selector)
            continue
        # Skip logout/session-destroying targets. The element skip-list above matches
        # text/selector, missing a "Log out" link whose target is a query param
        # (agilefant login.jsp?logout=1) — that self-logout causes endless re-auth
        # loops. Vet the target URL here.
        if is_logout_url(sn.url):
            site_map.mark_element_interacted(uid, el.selector)
            _log("IdlePrune", f"Skip logout/session-destroying target -> {_normalize_url(sn.url)}")
            continue
        if dedup_key in ctx._interacted_url_selectors:
            site_map.mark_element_interacted(uid, el.selector)
            continue
        combined_text = f"{getattr(el, 'text', '')} {getattr(el, 'selector', '')}"
        target_url = _idle_element_target_url(sn.url, el)
        # Third logout path: an idle element whose TARGET is a logout route (a "Log Out"
        # link) on an otherwise-normal page. The check above only vetted the source
        # page's URL; vet the element's destination too so idle-click can't self-logout.
        if target_url and is_logout_url(target_url):
            site_map.mark_element_interacted(uid, el.selector)
            ctx._interacted_url_selectors.add(dedup_key)
            _log("IdlePrune", f"Skip logout affordance (target ends session) -> {_normalize_url(target_url)}")
            continue
        source_score, source_floor = _weighted_route_score_snapshot(
            ctx,
            sn.url,
            reason="idle_source",
            hint_text=combined_text,
        )
        source_penalty = _weighted_route_penalty_bucket(source_score, source_floor)
        if target_url:
            target_score, target_floor = _weighted_route_score_snapshot(
                ctx,
                target_url,
                reason="idle_target",
                hint_text=combined_text,
            )
            if target_score < target_floor:
                _log(
                    "IdleWeight",
                    f"Skipping low-score idle navigation target '{el.text[:40]}' -> {target_url} "
                    f"(score={target_score:.2f}, floor={target_floor:.2f})",
                )
                below_floor.append((target_score, uid, el, sn, source_penalty))
                continue
            source_penalty = min(source_penalty, _weighted_route_penalty_bucket(target_score, target_floor))
        elif source_score < source_floor and _WORKFLOW_NEGATIVE_RE.search(combined_text):
            site_map.mark_element_interacted(uid, el.selector)
            ctx._interacted_url_selectors.add(dedup_key)
            _log(
                "IdleWeight",
                f"Pruned negative idle action '{el.text[:40]}' on low-score page {_normalize_url(sn.url)} "
                f"(score={source_score:.2f}, floor={source_floor:.2f})",
            )
            continue
        if _is_similarity_route_on_cooldown(ctx, sn.url):
            _log("SimRoute", f"Cooling idle family '{el.text[:40]}' on {_normalize_url(sn.url)}")
            continue
        if _is_actionability_route_on_cooldown(ctx, sn.url):
            _log("ActAware", f"Cooling idle low-actionability family '{el.text[:40]}' on {_normalize_url(sn.url)}")
            continue
        if _is_action_on_cooldown(ctx, action_type="click", source_url=sn.url, target=el.selector):
            _log("FailureMemory", f"Cooling idle element '{el.text[:40]}' on {_normalize_url(sn.url)}")
            continue
        if _idle_target_is_demoted_workflow(ctx, sn.url, el):
            _log(
                "WorkflowDemote",
                f"Skipping idle link to demoted workflow target '{el.text[:40]}' from {_normalize_url(sn.url)}",
            )
            continue
        if _is_low_yield_idle_element(ctx, sn, el):
            site_map.mark_element_interacted(uid, el.selector)
            ctx._interacted_url_selectors.add(dedup_key)
            _log("IdlePrune", f"Pruned stale low-yield element '{el.text[:40]}' on {_normalize_url(sn.url)}")
            continue
        workflow_signal_penalty = _idle_workflow_signal_penalty(
            ctx,
            sn.url,
            el,
            source_score=source_score,
            source_floor=source_floor,
        )
        if workflow_signal_penalty >= 5:
            site_map.mark_element_interacted(uid, el.selector)
            ctx._interacted_url_selectors.add(dedup_key)
            _log(
                "IdlePrune",
                f"Pruned blank low-signal idle container '{el.selector[:60]}' on {_normalize_url(sn.url)}",
            )
            continue
        el._failure_penalty = _action_failure_penalty(
            ctx,
            action_type="click",
            source_url=sn.url,
            target=el.selector,
        )
        el._route_score_penalty = source_penalty
        el._workflow_signal_penalty = workflow_signal_penalty
        if _TOOLBAR_ACTION_PATTERNS.search(f"{getattr(el, 'text', '')} {getattr(el, 'selector', '')}"):
            el._actionability_penalty = 1
        else:
            el._actionability_penalty = 0
        filtered.append((uid, el))

    # Anti-starvation fallback: everything was rejected purely on the idle score
    # floor. Rather than skip all and livelock (idling on the landing page to the
    # timeout), re-admit the single least-bad target so the agent keeps exploring.
    if not filtered and below_floor and str(
        os.environ.get("IDLE_ANTI_STARVATION", "1")
    ).strip().lower() in {"1", "true", "yes", "on"}:
        below_floor.sort(key=lambda t: t[0], reverse=True)
        target_score, uid, el, sn, source_penalty = below_floor[0]
        el._failure_penalty = _action_failure_penalty(
            ctx, action_type="click", source_url=sn.url, target=el.selector,
        )
        el._route_score_penalty = source_penalty
        el._workflow_signal_penalty = 0
        el._actionability_penalty = (
            1 if _TOOLBAR_ACTION_PATTERNS.search(f"{getattr(el, 'text', '')} {getattr(el, 'selector', '')}") else 0
        )
        filtered.append((uid, el))
        _log(
            "IdleFallback",
            f"All idle targets below floor — re-admitting least-bad '{el.text[:40]}' "
            f"(score={target_score:.2f}) to avoid livelock",
        )
    return filtered


import re as _re

_TOOLBAR_ACTION_PATTERNS = _re.compile(
    r'\b(filter|search|column|sort|download|upload|toolbar)\b'
    r'|listHeader(Filter|Column|Sort|Download)Button',
    _re.IGNORECASE,
)


def _idle_element_sort_key(item: tuple) -> tuple:
    """Sort key for idle strategy element prioritization.

    Tuple: (repeat_penalty, api_score, action_score, type_priority_val)
      - lower = higher priority.
      repeat_penalty = 1 if action has been executed >= _ACTION_REPEAT_CAP times.
      action_score = 0 if CRUD or Toolbar pattern matches (both are high value).
    """
    _, el = item
    # Repeat penalty — computed later in _handle_idle_strategy where ctx is available
    repeat_penalty = getattr(el, '_repeat_penalty', 0)
    failure_penalty = getattr(el, '_failure_penalty', 0)
    route_score_penalty = getattr(el, '_route_score_penalty', 0)
    workflow_signal_penalty = getattr(el, '_workflow_signal_penalty', 3)
    actionability_penalty = getattr(el, '_actionability_penalty', 0)
    api_score = 0 if el.triggered_api_requests else 1
    combined_text = f"{el.text} {el.selector}"
    # CRUD operations (create/edit/delete) and toolbar actions (filter/sort/search)
    # share the same priority — both open valuable UI paths.
    action_score = 0 if (
        _CRUD_ACTION_PATTERNS.search(combined_text)
        or _TOOLBAR_ACTION_PATTERNS.search(combined_text)
    ) else 1
    sel_lower = el.selector.lower()
    is_checkbox = "checkbox" in sel_lower or "toggle" in sel_lower or "switch" in sel_lower
    is_select = el.element_type == "select"
    if is_checkbox or is_select:
        type_priority_val = 0
    else:
        type_priority = {"button": 1, "input": 2, "textarea": 2, "link": 3}
        type_priority_val = type_priority.get(el.element_type, 4)

    # DeepAudit V2: shadow observer bonus — elements that are in shadow_observed
    # but never interacted with get a priority boost via _shadow_priority (attached by caller)
    shadow_bonus = getattr(el, '_shadow_priority', 1)  # 0 = shadow-unseen (high), 1 = normal

    # DeepAudit V2: ΔElements yield score — pages that produced more new elements
    # get higher priority.  _delta_yield (attached by caller): 0 = high yield, 1 = normal
    delta_yield = getattr(el, '_delta_yield', 1)

    return (
        failure_penalty,
        repeat_penalty,
        route_score_penalty,
        workflow_signal_penalty,
        actionability_penalty,
        shadow_bonus,
        delta_yield,
        api_score,
        action_score,
        type_priority_val,
    )


def _idle_process_api_side_effects(
    ctx: AgentContext, site_map: DirectedGraph,
    uid: str, element: Any, result: Any,
) -> None:
    """Process network side-effects (API calls) after an idle interaction."""
    api_requests = result.extra.get("api_requests", [])
    url_changed = result.extra.get("url_changed", False)

    if not api_requests:
        return

    _log("Network", f"Click triggered {len(api_requests)} API call(s)")
    for cr in api_requests:
        _log("Network", f"  {cr.method} {cr.url} -> status={cr.status} failed={cr.failed}")

    site_map.mark_element_api_triggered(uid, element.selector, len(api_requests))

    if not url_changed:
        api_urls = [cr.url for cr in api_requests]
        virtual_hash = site_map.add_virtual_state(uid, element.selector, api_urls)
        _log("SiteMap", f"Virtual state {virtual_hash[:16]} created for API-only action")


def _try_shadow_candidates(
    ctx: AgentContext,
    candidates: List[Dict[str, Any]],
    *,
    label: str,
) -> str:
    """Try a bounded list of shadow-observed candidates and stop on first success."""
    if not candidates:
        return "DONE"

    current_url = _normalize_url(str(ctx.runtime.browser.observe_state().get("url", "")))
    for item in candidates:
        target_url = _normalize_url(str(item.get("url", "")))
        selector = str(item.get("selector", "") or "")
        seen_count = int(item.get("seen_count", 0) or 0)
        if not target_url or not selector:
            continue

        dedup_key = f"{target_url}|{selector}"
        if dedup_key in ctx._interacted_url_selectors:
            continue
        from main import _begin_action_attempt, _is_action_on_cooldown, _is_actionability_route_on_cooldown, _role_allows_navigation, _is_similarity_route_on_cooldown
        if not _role_allows_navigation(ctx, target_url):
            _log(label, f"Skip role-blocked shadow candidate -> {target_url}")
            continue
        if _is_action_on_cooldown(ctx, action_type="click", source_url=target_url, target=selector):
            continue
        if _is_similarity_route_on_cooldown(ctx, target_url):
            continue
        if _is_actionability_route_on_cooldown(ctx, target_url):
            continue

        if current_url != target_url:
            try:
                _begin_action_attempt(
                    ctx,
                    action_type="navigate",
                    source_url=current_url,
                    target=target_url,
                    reason="shadow_interact_nav",
                )
                ctx.runtime.browser.execute(ActionCommand(
                    goal_id="shadow_interact", action_name="navigate",
                    params={"url": target_url},
                ))
                current_url = target_url
            except Exception as exc:
                from main import _record_action_failure
                _record_action_failure(ctx, reason="shadow_nav_exception")
                _log(label, f"Navigate failed for shadow candidate {selector} on {target_url[:60]}: {exc}")
                continue

        try:
            _begin_action_attempt(
                ctx,
                action_type="click",
                source_url=target_url,
                target=selector,
                reason="shadow_interact_click",
            )
            ctx.runtime.browser.execute(ActionCommand(
                goal_id="shadow_interact", action_name="click",
                params={"selector": selector},
            ))
            ctx._interacted_url_selectors.add(dedup_key)
            extra = f" (seen {seen_count}x)" if seen_count else ""
            _log(label, f"Clicked shadow element: {selector} on {target_url[:60]}{extra}")
            return "CONTINUE"
        except Exception as exc:
            from main import _record_action_failure
            _record_action_failure(ctx, reason="shadow_click_exception")
            _log(label, f"Click failed for shadow candidate {selector} on {target_url[:60]}: {exc}")
            try:
                current_url = _normalize_url(str(ctx.runtime.browser.observe_state().get("url", "")))
            except Exception:
                current_url = target_url
            continue

    return "DONE"


# ---------------------------------------------------------------------------
# LLM Exploration Rescue — ask LLM before accepting "DONE"
# ---------------------------------------------------------------------------

def _llm_exploration_rescue(
    ctx: "AgentContext",
    perception: Optional[Any],
    stall_reason: str = "",
) -> str:
    """Ask the LLM to verify exploration completeness before declaring DONE.

    Rate-limited: max ctx._llm_done_check_max calls per run.
    Returns "CONTINUE" if the LLM found new paths to explore, "DONE" otherwise.
    """
    from main import (
        _attempt_last_chance_family_acquisition,
        _allow_tiny_graph_same_origin_breakout,
        _begin_action_attempt,
        _is_action_on_cooldown,
        _is_actionability_route_on_cooldown,
        _is_similarity_route_on_cooldown,
        _log_plan,
        _maybe_switch_for_role_blocked_frontier,
        _p46_heuristic_navigate,
        _prime_runtime_graph_queue,
        _recover_from_early_exploration_done,
        _run_workflow_cycle_refresh,
        _should_reject_early_exploration_done,
        _tiny_graph_breakout_mode,
        _track_coverage,
    )

    def _cov_snapshot() -> tuple[float, float]:
        try:
            return (
                float(ctx.runtime.blackbox_coverage_tracker.current_line_pct()),
                float(ctx.runtime.blackbox_coverage_tracker.current_branch_pct()),
            )
        except Exception:
            return 0.0, 0.0

    def _maybe_continue_false_done(source: str, *, line_pct: float, branch_pct: float) -> bool:
        elapsed_s = max(
            0.0,
            time.time() - float(getattr(ctx, "_run_start_time", 0.0) or time.time()),
        )
        reject_done, reject_reason = _should_reject_early_exploration_done(
            ctx,
            step=int(getattr(ctx, "_current_step", 0) or 0),
            elapsed_s=elapsed_s,
            line_pct=float(line_pct),
            branch_pct=float(branch_pct),
        )
        if not reject_done:
            return False
        _recover_from_early_exploration_done(ctx, reason=f"{source}: {reject_reason}")
        _log("LLM-Rescue", f"Rejected DONE acceptance ({source}) — {reject_reason}")
        return True

    def _current_browser_url() -> str:
        try:
            state = ctx.runtime.browser.observe_state()
            return str(state.get("url", "") or "")
        except Exception:
            return ""

    def _maybe_continue_deterministic(
        source: str,
        *,
        line_pct: float,
        branch_pct: float,
        current_url: str = "",
        allow_role_switch: bool = True,
    ) -> bool:
        if allow_role_switch and _maybe_switch_for_role_blocked_frontier(ctx, reason=source):
            _log("LLM-Rescue", f"Deterministic rescue switched role ({source})")
            return True
        refreshed = _run_workflow_cycle_refresh(
            ctx,
            reason=source,
            bootstrap_limit=6,
            graph_limit=16,
        )
        if refreshed:
            _log("LLM-Rescue", f"Deterministic rescue refreshed {refreshed} path(s) ({source})")
            return True
        acquired = _attempt_last_chance_family_acquisition(
            ctx,
            reason=source,
            current_url=current_url or _current_browser_url(),
        )
        if acquired:
            _log("LLM-Rescue", f"Deterministic rescue acquired last-chance family ({source})")
            return True
        if _maybe_continue_false_done(
            source,
            line_pct=line_pct,
            branch_pct=branch_pct,
        ):
            return True
        return False

    # Rate-limit: don't call LLM endlessly
    done_check_count = int(getattr(ctx, "_llm_done_check_count", 0) or 0)
    done_check_max = int(getattr(ctx, "_llm_done_check_max", 0) or 0)
    if done_check_count >= done_check_max:
        if _maybe_switch_for_role_blocked_frontier(ctx, reason="llm_rescue_rate_limit"):
            _log("LLM-Rescue", f"Rate limit reached ({done_check_count}/{done_check_max}) — switched role for blocked frontier")
            return "CONTINUE"
        cov_line, cov_branch = _cov_snapshot()
        if _maybe_continue_deterministic(
            "llm_rescue_rate_limit",
            line_pct=cov_line,
            branch_pct=cov_branch,
            current_url=_current_browser_url(),
            allow_role_switch=False,
        ):
            return "CONTINUE"
        _log("LLM-Rescue", f"Rate limit reached ({done_check_count}/{done_check_max}) — accepting DONE")
        return "DONE"

    # Get the LLM service
    llm_svc = ctx._loop_ctx.llm_service if ctx._loop_ctx else None
    if not llm_svc:
        cov_line, cov_branch = _cov_snapshot()
        if _maybe_continue_deterministic(
            "llm_rescue_no_service",
            line_pct=cov_line,
            branch_pct=cov_branch,
            current_url=_current_browser_url(),
        ):
            return "CONTINUE"
        return "DONE"

    ctx._llm_done_check_count += 1
    _log("LLM-Rescue", f"Checking exploration completeness ({ctx._llm_done_check_count}/{ctx._llm_done_check_max}): {stall_reason}")

    # Gather context for the LLM
    browser = ctx.runtime.browser
    state = browser.observe_state()
    current_url = str(state.get("url", ""))
    visible_text = str(state.get("text", ""))[:2000]
    page_title = str(state.get("title", ""))

    # Gather links on page
    links_on_page = []
    if perception and hasattr(perception, 'links'):
        for lnk in perception.links:
            links_on_page.append({"href": lnk.href or "", "text": lnk.text or ""})

    # Gather interactive elements on page
    interactive_elements = []
    raw_html = str(state.get("html") or "")
    if raw_html:
        try:
            candidates = ctx.viewport.get_actionable_elements(raw_html, required_resources=[])
            for c in candidates[:30]:
                interactive_elements.append({
                    "tag": c.get("tag", ""),
                    "selector": c.get("selector", ""),
                    "text": c.get("text", "")[:60],
                    "type": c.get("type", ""),
                })
        except Exception:
            pass

    grounded_selectors = {
        str(item.get("selector") or "").strip().lower()
        for item in interactive_elements
        if str(item.get("selector") or "").strip()
    }

    def _selector_grounded(selector: str) -> bool:
        norm = str(selector or "").strip().lower()
        if not norm or not grounded_selectors:
            return False
        for candidate in grounded_selectors:
            if norm == candidate or norm in candidate or candidate in norm:
                return True
        return False

    # Coverage stats
    try:
        cov_line = ctx.runtime.blackbox_coverage_tracker.current_line_pct()
        cov_branch = ctx.runtime.blackbox_coverage_tracker.current_branch_pct()
    except Exception:
        cov_line = cov_branch = 0.0

    # Call LLM
    result = llm_svc.check_exploration_completeness(
        page_url=current_url,
        page_title=page_title,
        visible_text=visible_text,
        visited_urls=sorted(ctx._visited_links)[-50:],
        links_on_page=links_on_page,
        interactive_elements=interactive_elements,
        recent_actions=list(ctx._recent_actions)[-10:],
        stall_reason=stall_reason,
        coverage_line_pct=cov_line,
        coverage_branch_pct=cov_branch,
    )

    if not result:
        if _maybe_continue_deterministic(
            "llm_rescue_empty_result",
            line_pct=cov_line,
            branch_pct=cov_branch,
            current_url=current_url,
        ):
            return "CONTINUE"
        _log("LLM-Rescue", "LLM returned no result — accepting DONE")
        return "DONE"

    truly_done = result.get("truly_done", True)
    suggestions = result.get("suggestions", [])
    new_categories = result.get("new_categories", [])
    category_mappings = result.get("category_mappings", [])
    reasoning = result.get("reasoning", "")

    # Register new dynamic categories
    if new_categories and ctx._isp_planner:
        for cat in new_categories:
            ctx._isp_planner.add_dynamic_category(cat)
            _log("LLM-Rescue", f"New dynamic category: {cat}")

    # Log category mappings
    for mapping in category_mappings:
        _log("LLM-Rescue", f"Category mapping: {mapping.get('page_pattern','')} -> "
             f"{mapping.get('suggested_category','')} (conf={mapping.get('confidence',0):.2f})")

    if truly_done or not suggestions:
        if _maybe_switch_for_role_blocked_frontier(ctx, reason="llm_rescue_truly_done"):
            _log("LLM-Rescue", "LLM claimed complete, but switched role for blocked frontier")
            return "CONTINUE"
        if _maybe_continue_deterministic(
            "llm_rescue_truly_done",
            line_pct=cov_line,
            branch_pct=cov_branch,
            current_url=current_url,
            allow_role_switch=False,
        ):
            return "CONTINUE"
        _log("LLM-Rescue", f"LLM confirms exploration complete: {reasoning}")
        return "DONE"

    # Execute LLM suggestions
    _log("LLM-Rescue", f"LLM found {len(suggestions)} unexplored path(s): {reasoning}")

    for suggestion in suggestions[:3]:  # execute up to 3 suggestions
        s_type = suggestion.get("type", "")
        target = suggestion.get("target", "")
        value = suggestion.get("value")
        reason = suggestion.get("reason", "")

        if not target:
            continue

        _log("LLM-Rescue", f"  Executing: {s_type} -> {target} (reason: {reason})")

        try:
            if s_type == "navigate":
                # Resolve relative URLs
                full_url = _sanitize_llm_navigation_target(current_url, target)
                if not full_url:
                    _log("LLM-Rescue", f"  Rejecting invalid navigate target: {target}")
                    continue
                target_score, target_floor = _weighted_route_score_snapshot(
                    ctx,
                    full_url,
                    reason="llm_rescue_nav",
                    hint_text=f"{reason} {target}",
                )
                allow_breakout = _allow_tiny_graph_same_origin_breakout(
                    ctx,
                    full_url,
                    current_url=current_url,
                    reason="llm_rescue_nav",
                )
                if target_score < target_floor and not allow_breakout:
                    _log(
                        "LLM-Rescue",
                        f"  Skipping low-score navigate target: {full_url} "
                        f"(score={target_score:.2f}, floor={target_floor:.2f})",
                    )
                    continue
                if target_score < target_floor and allow_breakout:
                    _log(
                        "LLM-Rescue",
                        f"  Allowing breakout navigate target despite low score: {full_url} "
                        f"(score={target_score:.2f}, floor={target_floor:.2f})",
                    )
                if _is_similarity_route_on_cooldown(ctx, full_url) and not allow_breakout:
                    _log("SimRoute", f"Skip cooled LLM rescue family -> {full_url}")
                    continue
                if _is_actionability_route_on_cooldown(ctx, full_url) and not allow_breakout:
                    _log("ActAware", f"Skip cooled LLM rescue low-actionability family -> {full_url}")
                    continue
                if _is_action_on_cooldown(ctx, action_type="navigate", source_url=current_url, target=full_url):
                    _log("FailureMemory", f"Skip cooled LLM rescue navigate -> {full_url}")
                    continue
                ctx._visited_links.add(_normalize_url(full_url))
                ctx.plan = [PlanningNode(goal="llm_rescue_nav", motivation=f"LLM rescue: {reason}")]
                _log_plan(ctx)
                _begin_action_attempt(
                    ctx,
                    action_type="navigate",
                    source_url=current_url,
                    target=full_url,
                    reason="llm_rescue_nav",
                )
                browser.execute(ActionCommand(
                    goal_id="llm_rescue", action_name="navigate", params={"url": full_url},
                ))
                _track_coverage(ctx, browser.observe_state())
                return "CONTINUE"

            elif s_type == "click":
                if not _selector_grounded(target):
                    _log("LLM-Rescue", f"  Skipping ungrounded click target: {target}")
                    continue
                click_target_url = _click_target_url_from_selector(current_url, target)
                cooldown_url = click_target_url or current_url
                if click_target_url:
                    target_score, target_floor = _weighted_route_score_snapshot(
                        ctx,
                        click_target_url,
                        reason="llm_rescue_click",
                        hint_text=f"{reason} {target}",
                    )
                    if target_score < target_floor:
                        _log(
                            "LLM-Rescue",
                            f"  Skipping low-score click target: {click_target_url} "
                            f"(score={target_score:.2f}, floor={target_floor:.2f})",
                        )
                        continue
                if _is_similarity_route_on_cooldown(ctx, cooldown_url):
                    _log("SimRoute", f"Skip cooled LLM rescue click family -> {cooldown_url}")
                    continue
                if _is_actionability_route_on_cooldown(ctx, cooldown_url):
                    _log("ActAware", f"Skip cooled LLM rescue click family -> {cooldown_url}")
                    continue
                if _is_action_on_cooldown(ctx, action_type="click", source_url=current_url, target=target):
                    _log("FailureMemory", f"Skip cooled LLM rescue click -> {target}")
                    continue
                ctx.plan = [PlanningNode(goal="llm_rescue_click", motivation=f"LLM rescue: {reason}")]
                _log_plan(ctx)
                _begin_action_attempt(
                    ctx,
                    action_type="click",
                    source_url=current_url,
                    target=target,
                    reason="llm_rescue_click",
                )
                browser.execute(ActionCommand(
                    goal_id="llm_rescue", action_name="click", params={"selector": target},
                ))
                _track_coverage(ctx, browser.observe_state())
                return "CONTINUE"

            elif s_type == "fill":
                if not _selector_grounded(target):
                    _log("LLM-Rescue", f"  Skipping ungrounded fill target: {target}")
                    continue
                ctx.plan = [PlanningNode(goal="llm_rescue_fill", motivation=f"LLM rescue: {reason}")]
                _log_plan(ctx)
                browser.execute(ActionCommand(
                    goal_id="llm_rescue", action_name="fill",
                    params={"selector": target, "value": str(value or "")},
                ))
                _track_coverage(ctx, browser.observe_state())
                return "CONTINUE"

            elif s_type == "search":
                # Search = navigate to search page + fill input + submit
                ctx.plan = [PlanningNode(goal="llm_rescue_search", motivation=f"LLM rescue: {reason}")]
                _log_plan(ctx)
                # If target looks like a URL, navigate first then find search input
                _is_url_like = target.startswith("/") or target.startswith("http")
                if _is_url_like:
                    nav_url = urljoin(current_url, target)
                    nav_score, nav_floor = _weighted_route_score_snapshot(
                        ctx,
                        nav_url,
                        reason="llm_rescue_search",
                        hint_text=f"{reason} {target}",
                    )
                    allow_breakout = _allow_tiny_graph_same_origin_breakout(
                        ctx,
                        nav_url,
                        current_url=current_url,
                        reason="llm_rescue_search",
                    )
                    if nav_score < nav_floor and not allow_breakout:
                        _log(
                            "LLM-Rescue",
                            f"  Skipping low-score search navigation: {nav_url} "
                            f"(score={nav_score:.2f}, floor={nav_floor:.2f})",
                        )
                        continue
                    if nav_score < nav_floor and allow_breakout:
                        _log(
                            "LLM-Rescue",
                            f"  Allowing breakout search navigation despite low score: {nav_url} "
                            f"(score={nav_score:.2f}, floor={nav_floor:.2f})",
                        )
                    _log("LLM-Rescue", f"  Navigating to search page: {nav_url}")
                    browser.execute(ActionCommand(
                        goal_id="llm_rescue", action_name="navigate", params={"url": nav_url},
                    ))
                    # Find the first text input on the page to fill
                    if hasattr(browser, 'page'):
                        _search_input = None
                        for _sel in ["input[type='text']", "input[type='search']", "input:not([type])", "#lastName"]:
                            try:
                                _el = browser.page.query_selector(_sel)
                                if _el and _el.is_visible():
                                    _search_input = _sel
                                    break
                            except Exception:
                                continue
                        if _search_input and value:
                            browser.page.fill(_search_input, str(value))
                            browser.page.keyboard.press("Enter")
                            browser.page.wait_for_timeout(1000)
                        elif _search_input:
                            # Empty search to get all results
                            browser.page.fill(_search_input, "")
                            browser.page.keyboard.press("Enter")
                            browser.page.wait_for_timeout(1000)
                else:
                    # Target is a CSS selector — fill directly
                    if not _selector_grounded(target):
                        _log("LLM-Rescue", f"  Skipping ungrounded search target: {target}")
                        continue
                    browser.execute(ActionCommand(
                        goal_id="llm_rescue", action_name="fill",
                        params={"selector": target, "value": str(value or "")},
                    ))
                    if hasattr(browser, 'page'):
                        browser.page.keyboard.press("Enter")
                        browser.page.wait_for_timeout(1000)
                _track_coverage(ctx, browser.observe_state())
                return "CONTINUE"

        except Exception as e:
            from main import _record_action_failure
            _record_action_failure(ctx, reason=f"llm_rescue_{s_type}_exception")
            _log("LLM-Rescue", f"  Suggestion failed: {e}")
            continue

    if _maybe_continue_deterministic(
        "llm_rescue_suggestions_failed",
        line_pct=cov_line,
        branch_pct=cov_branch,
        current_url=current_url,
    ):
        return "CONTINUE"
    if _tiny_graph_breakout_mode(ctx):
        escaped = _p46_heuristic_navigate(ctx)
        if escaped == "CONTINUE":
            _log("LLM-Rescue", "All suggestions failed — continuing with heuristic tiny-graph breakout")
            return "CONTINUE"
    _log("LLM-Rescue", "All suggestions failed — accepting DONE")
    return "DONE"


def _handle_idle_strategy(ctx: AgentContext) -> str:
    """When all links are explored, interact with unvisited elements
    to increase code coverage.

    Strategy:
    1. Get all uninteracted elements across the graph
    2. Prioritize elements that previously triggered API requests
    3. Then: buttons > non-link elements > links  (buttons often
       trigger new server-side logic = higher coverage potential)
    4. Navigate to the page that owns the element
    5. Click/interact with the element
    6. Monitor network side-effects → create virtual state nodes
    7. Mark as interacted and observe result

    Returns "CONTINUE" if interacted, "DONE" if nothing left.
    """
    from main import (
        _begin_action_attempt,
        _maybe_gadael_home_deterministic_breakout,
        _log_plan,
        _maybe_switch_for_role_blocked_frontier,
        _remember_role_blocked_idle_frontier,
        _role_allows_navigation,
    )
    site_map: DirectedGraph = ctx.runtime.site_map

    if ctx.enable_deep_audit_v2:
        from main import (
            _SHADOW_FORCE_INTERACTION_BUDGET,
            _is_stuck_form_followup_state,
            _shadow_get_forced_candidates,
        )
        current_url = _normalize_url(str(ctx.runtime.browser.observe_state().get("url", "")))
        current_state = ctx.runtime.browser.observe_state()
        current_p = ctx.perceptor.perceive(current_state)
        if _is_stuck_form_followup_state(ctx, current_p):
            _log("StuckForm", f"Suppressing ShadowForce on repeated form state: {current_url}")
        else:
            forced_candidates = _shadow_get_forced_candidates(
                ctx,
                current_url=current_url,
                limit=_SHADOW_FORCE_INTERACTION_BUDGET,
            )
            if forced_candidates:
                _log(
                    "ShadowForce",
                    f"{len(forced_candidates)} repeatedly observed shadow elements exceed threshold — spending forced budget first",
                )
                forced_result = _try_shadow_candidates(
                    ctx,
                    forced_candidates,
                    label="ShadowForce",
                )
                if forced_result == "CONTINUE":
                    return "CONTINUE"

    all_uninteracted = site_map.get_all_uninteracted()

    if not all_uninteracted:
        # --- DeepAudit V2: Try shadow observer uninteracted elements ---
        if ctx.enable_deep_audit_v2:
            from main import _shadow_get_uninteracted
            shadow_uninteracted = _shadow_get_uninteracted(ctx)
            if shadow_uninteracted:
                _log("ShadowObs", f"{len(shadow_uninteracted)} shadow-observed elements never interacted — trying first")
                shadow_result = _try_shadow_candidates(
                    ctx,
                    shadow_uninteracted[:5],
                    label="ShadowObs",
                )
                if shadow_result == "CONTINUE":
                    return "CONTINUE"
        # --- DeepAudit V2: Try CRUD expectations ---
        if ctx.enable_deep_audit_v2 and ctx._crud_expectations:
            return _try_crud_expectation(ctx)
        if _maybe_gadael_home_deterministic_breakout(
            ctx,
            reason="idle_no_uninteracted",
            immediate=True,
        ):
            return "CONTINUE"
        _think("Idle strategy: no uninteracted elements remain — trying seed URLs")
        seed_result = _navigate_next_seed_url(ctx)
        if seed_result == "CONTINUE":
            return "CONTINUE"
        rescue = _llm_exploration_rescue(ctx, None, stall_reason="no_uninteracted_elements")
        if rescue == "CONTINUE":
            return "CONTINUE"
        return "DONE"

    blocked_summary = _remember_role_blocked_idle_frontier(
        ctx,
        site_map,
        all_uninteracted,
        source="idle_uninteracted",
    )
    filtered = _filter_idle_elements(ctx, site_map, all_uninteracted)

    if not filtered:
        if blocked_summary.get("total") and _maybe_switch_for_role_blocked_frontier(
            ctx,
            reason="idle_all_filtered",
        ):
            _think("Idle strategy: pending elements belong to another role — switched role instead of DONE")
            return "CONTINUE"
        # --- DeepAudit V2: Try CRUD expectations before giving up ---
        if ctx.enable_deep_audit_v2 and ctx._crud_expectations:
            return _try_crud_expectation(ctx)
        if _maybe_gadael_home_deterministic_breakout(
            ctx,
            reason="idle_all_filtered",
            immediate=True,
        ):
            _think("Idle strategy: Gadael /home looked exhausted — forcing deterministic breakout")
            return "CONTINUE"
        _think("Idle strategy: all remaining elements already handled — done")
        rescue = _llm_exploration_rescue(ctx, None, stall_reason="all_elements_handled")
        if rescue == "CONTINUE":
            return "CONTINUE"
        return "DONE"

    # --- Anti-loop: annotate repeat penalty before sorting ---
    for _uid, _el in filtered:
        _sn = site_map.states.get(_uid)
        _base_url = _normalize_url(_sn.url) if _sn and _sn.url else ""
        _el._repeat_penalty = _idle_repeat_penalty(ctx, _base_url, _el)

    # --- DeepAudit V2: Annotate shadow priority + ΔElements yield ---
    if ctx.enable_deep_audit_v2:
        # Build per-URL delta yield map: URLs that recently produced more new elements
        # get higher priority (lower score).
        _url_delta_map: Dict[str, int] = {}
        for _rec in ctx._delta_elements_history[-20:]:  # recent 20 entries
            _u = _rec.get("url", "")
            _url_delta_map[_u] = _url_delta_map.get(_u, 0) + _rec.get("delta", 0)

        for _uid, _el in filtered:
            _sn = site_map.states.get(_uid)
            _el_url = _normalize_url(_sn.url) if _sn and _sn.url else ""
            _el_key = f"{_el_url}|{_el.selector}"

            # Shadow priority: elements seen by shadow observer but never interacted
            # get score 0 (high priority). Already-interacted or unseen = 1.
            if _el_key in ctx._shadow_observed and _el_key not in ctx._interacted_url_selectors:
                _el._shadow_priority = 0
            else:
                _el._shadow_priority = 1

            # Delta yield: pages that discovered many new elements get priority.
            _yield = _url_delta_map.get(_el_url, 0)
            _el._delta_yield = 0 if _yield > 2 else 1

    filtered.sort(key=_idle_element_sort_key)

    uid, element = filtered[0]
    state_node = site_map.states.get(uid)

    # If the best candidate is already over-repeated, skip it entirely
    if getattr(element, '_repeat_penalty', 0):
        _base_url = _normalize_url(state_node.url) if state_node and state_node.url else ""
        _action_key = _idle_url_action_key(_base_url, element)
        _count = ctx._action_exec_count.get(_action_key, 0)
        _log("AntiLoop", f"Skipping over-repeated action ({_count}x): '{element.text}' on {_base_url}")
        site_map.mark_element_interacted(uid, element.selector)
        dedup_key = f"{_normalize_url(state_node.url)}|{element.selector}"
        ctx._interacted_url_selectors.add(dedup_key)
        return "CONTINUE"  # try next element on next iteration

    # --- P7: Defer destructive actions during growth phase ---
    if not ctx._destruction_phase and element.crud_intent == CRUDIntent.DELETE:
        ctx._deferred_destructive.append({
            "uid": uid,
            "selector": element.selector,
            "text": element.text,
            "url": state_node.url,
        })
        site_map.mark_element_interacted(uid, element.selector)
        dedup_key = f"{_normalize_url(state_node.url)}|{element.selector}"
        ctx._interacted_url_selectors.add(dedup_key)
        _log("P7-Defer", f"Deferred destructive action: '{element.text}' on {state_node.url}")
        return "CONTINUE"  # skip execution, try next element

    # Track by URL+selector so we never repeat
    dedup_key = f"{_normalize_url(state_node.url)}|{element.selector}"
    ctx._interacted_url_selectors.add(dedup_key)
    site_map.mark_element_interacted(uid, element.selector)

    # Motivation Labels: prefix with CRUD intent
    intent_label = ""
    if element.crud_intent and element.crud_intent != CRUDIntent.UNKNOWN:
        intent_val = element.crud_intent.value if hasattr(element.crud_intent, 'value') else element.crud_intent
        intent_label = f"[{intent_val}] "

    motivation = (
        f"{intent_label}Idle strategy: interact with <{element.tag}> '{element.text}' "
        f"(type={element.element_type}) on {state_node.url} — "
        f"potential untested code path"
    )
    if element.triggered_api_requests:
        motivation += f" [prev API triggers: {element.api_request_count}]"
    _think(motivation)

    ctx.plan = [PlanningNode(
        goal="idle_interact",
        motivation=motivation,
    )]
    _log_plan(ctx)

    # Navigate to the page if not already there
    current_url = _normalize_url(ctx.runtime.browser.observe_state().get("url", ""))
    target_url = _normalize_url(state_node.url)
    if not _role_allows_navigation(ctx, target_url):
        _log("IdleRole", f"Skip selected role-blocked idle state -> {target_url}")
        site_map.mark_element_interacted(uid, element.selector)
        ctx._interacted_url_selectors.add(dedup_key)
        return "CONTINUE"
    if current_url != target_url:
        _log("Action", f"Navigate to {state_node.url} for idle interaction")
        _begin_action_attempt(
            ctx,
            action_type="navigate",
            source_url=current_url,
            target=state_node.url,
            reason="idle_nav",
        )
        ctx.runtime.browser.execute(ActionCommand(
            goal_id="idle_nav", action_name="navigate", params={"url": state_node.url},
        ))

    # Interact with the element — capture network side-effects
    _log("Action", f"Click {element.selector} ('{element.text}')")
    _begin_action_attempt(
        ctx,
        action_type="click",
        source_url=state_node.url,
        target=element.selector,
        reason="idle_interact",
    )
    result = ctx.runtime.browser.execute(ActionCommand(
        goal_id="idle_interact", action_name="click", params={"selector": element.selector},
    ))

    # --- Anti-loop: track execution count ---
    _base_url = _normalize_url(state_node.url) if state_node and state_node.url else ""
    _action_key = _idle_url_action_key(_base_url, element)
    _family_action_key = _idle_family_action_key(_base_url, element)
    ctx._action_exec_count[_action_key] = ctx._action_exec_count.get(_action_key, 0) + 1
    ctx._action_family_exec_count[_family_action_key] = ctx._action_family_exec_count.get(_family_action_key, 0) + 1

    # --- P1: Modal Form-Filler (BEFORE P8-Reveal) ---
    # After ANY click (button, link, row, etc.), check if a modal with
    # form fields appeared and fill it.  Many apps open modals from links,
    # table rows, or icon buttons — not just <button> elements.
    # Run BEFORE P8-Reveal: if a button opens a modal, we must fill it
    # before P8-Reveal clicks revealed elements (which may navigate away
    # and destroy the modal).
    modal_handled = _idle_fill_modal_if_present(ctx)

    # --- P8: Dropdown/popup follow-through ---
    # After clicking a trigger element (Filter, Columns, sort buttons, etc.),
    # new interactive elements may appear (dropdown options, popup menus).
    # Re-scan DOM and interact with up to N newly revealed elements so that
    # dropdown filter options actually get exercised.
    # P44-broadened: Also trigger for links and other elements that may open
    # dropdowns/popovers (not just buttons).
    # Skip if a modal was already handled (modal filled = page may have changed).
    if element.element_type in ("button", "link") and not modal_handled:
        _idle_explore_revealed_elements(ctx, site_map, uid, trigger_selector=element.selector)

    # --- P2: Save-Button Affinity ---
    # After any non-link idle interaction, look for a Save/Submit button
    # on the same page and click it to persist the change server-side.
    # Buttons (e.g. "Import holidays"), checkboxes, selects, and inputs
    # all benefit from an explicit save afterward.
    if element.element_type != "link":
        _idle_click_save_if_present(ctx, uid)

    # --- Action-Network Side Effects ---
    _idle_process_api_side_effects(ctx, site_map, uid, element, result)

    # --- Batch processing: interact with more elements on the SAME page ---
    # Instead of returning after one element, process up to IDLE_BATCH_SIZE
    # total elements on the same target URL to improve coverage rate.
    IDLE_BATCH_SIZE = max(1, int(getattr(ctx, "_IDLE_BATCH_SIZE", 5) or 5))
    _batch_count = 1  # already processed one above
    for _b_uid, _b_el in filtered[1:]:
        if _batch_count >= IDLE_BATCH_SIZE:
            break
        # Only elements on the same target URL (avoids navigation overhead)
        _b_sn = site_map.states.get(_b_uid)
        if not _b_sn or _normalize_url(_b_sn.url) != target_url:
            continue
        # Skip already-repeated
        if getattr(_b_el, '_repeat_penalty', 0):
            continue
        # Skip destructive in growth phase
        if not ctx._destruction_phase and _b_el.crud_intent == CRUDIntent.DELETE:
            continue
        _b_dedup = f"{_normalize_url(_b_sn.url)}|{_b_el.selector}"
        if _b_dedup in ctx._interacted_url_selectors:
            continue
        # Verify we're still on the same page (previous click may have navigated)
        _cur = _normalize_url(str(ctx.runtime.browser.observe_state().get("url", "")))
        if _cur != target_url:
            break
        if not _role_allows_navigation(ctx, _cur):
            _log("IdleRole", f"Stopping idle batch on role-blocked current URL -> {_cur}")
            break
        ctx._interacted_url_selectors.add(_b_dedup)
        site_map.mark_element_interacted(_b_uid, _b_el.selector)
        _log("Action", f"[Batch {_batch_count+1}/{IDLE_BATCH_SIZE}] Click {_b_el.selector} ('{_b_el.text}')")
        try:
            _begin_action_attempt(
                ctx,
                action_type="click",
                source_url=_b_sn.url,
                target=_b_el.selector,
                reason="idle_batch",
            )
            ctx.runtime.browser.execute(ActionCommand(
                goal_id="idle_batch", action_name="click",
                params={"selector": _b_el.selector},
            ))
        except Exception:
            from main import _record_action_failure
            _record_action_failure(ctx, reason="idle_batch_click_exception")
            continue
        _b_action_key = _idle_url_action_key(_base_url, _b_el)
        _b_family_action_key = _idle_family_action_key(_base_url, _b_el)
        ctx._action_exec_count[_b_action_key] = ctx._action_exec_count.get(_b_action_key, 0) + 1
        ctx._action_family_exec_count[_b_family_action_key] = ctx._action_family_exec_count.get(_b_family_action_key, 0) + 1
        _b_modal = _idle_fill_modal_if_present(ctx)
        if _b_el.element_type in ("button", "link") and not _b_modal:
            _idle_explore_revealed_elements(ctx, site_map, _b_uid, trigger_selector=_b_el.selector)
        if _b_el.element_type != "link":
            _idle_click_save_if_present(ctx, _b_uid)
        _batch_count += 1

    if _batch_count > 1:
        _log("IdleBatch", f"Processed {_batch_count} elements in batch on {target_url[:60]}")

    return "CONTINUE"


# ---------------------------------------------------------------------------
# DeepAudit V2: CRUD Expectation Consumer
# ---------------------------------------------------------------------------

def _try_crud_expectation(ctx: AgentContext) -> str:
    """Try to execute next CRUD expectation from the queue.

    After a successful Create, edit/delete/update buttons were enqueued.
    Navigate to the target URL and click the expected element.

    Returns "CONTINUE" if executed, "DONE" if queue empty or all failed.
    """
    from main import _log_plan

    while ctx._crud_expectations:
        expectation = ctx._crud_expectations.popleft()
        url = expectation["url"]
        selector = expectation["selector"]
        text = expectation.get("text", "")

        # Check if already interacted
        dedup_key = f"{url}|{selector}"
        if dedup_key in ctx._interacted_url_selectors:
            continue

        _log("CRUDExpect", f"Executing expectation: '{text}' ({selector}) on {url[:60]}")

        browser = ctx.runtime.browser
        current_url = _normalize_url(str(browser.observe_state().get("url", "")))

        # Navigate to target if needed
        if current_url != url:
            browser.execute(ActionCommand(
                goal_id="crud_expect", action_name="navigate",
                params={"url": url},
            ))

        # Click the expected element
        try:
            browser.execute(ActionCommand(
                goal_id="crud_expect", action_name="click",
                params={"selector": selector},
            ))
            ctx._interacted_url_selectors.add(dedup_key)
            ctx.plan = [PlanningNode(
                goal="crud_expectation",
                motivation=f"CRUD follow-up: click '{text}' after Create success",
            )]
            _log_plan(ctx)
            return "CONTINUE"
        except Exception as e:
            _log("CRUDExpect", f"Failed to click '{text}': {e}")
            continue

    return "DONE"
