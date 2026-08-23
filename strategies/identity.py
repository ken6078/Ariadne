"""P41: Multi-account workflow — identity pool & account switching."""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, TYPE_CHECKING
from urllib.parse import urljoin

from core.logging import _log
from core.overlay import dismiss_overlays as _dismiss_overlays
from agent_framework import (
    ActionCommand, PageType, Resource, ResourcePool,
)

if TYPE_CHECKING:
    from main import AgentContext

# Cross-module strategy imports
from strategies.form_ops import _build_injector, _fill_form_fields, _submit_form
from core.page_settle import settle as _settle


# ---------------------------------------------------------------------------
# P41: Multi-Account Workflow — identity pool & account switching
# ---------------------------------------------------------------------------

def _load_identities() -> List[Dict[str, str]]:
    """Load identity pool from environment variable.

    Format: ``AUT_IDENTITIES=user1:pass1,user2:pass2``
    Returns a list of ``{"username": ..., "password": ...}`` dicts.
    """
    raw = os.environ.get("AUT_IDENTITIES", "")
    if not raw:
        return []
    identities = []
    for pair in raw.split(","):
        pair = pair.strip()
        if ":" in pair:
            user, pw = pair.split(":", 1)
            identities.append({"username": user.strip(), "password": pw.strip()})
    return identities


def _switch_account(ctx: AgentContext, username: str, password: str,
                    *, preserve_session: bool = True,
                    _allow_context_reset: bool = True) -> bool:
    """Login with the given credentials via direct Playwright calls (avoids
    LLM/observe_state interference). Returns True if login succeeded.

    preserve_session (default True): do NOT clear cookies first. Clearing cookies then
    re-submitting login makes some server-validated apps reject the attempt outright —
    parabank returned 'ParaBank | Error' and the agent fell into a re-auth loop (93
    session-deaths / 92 failed re-logins in one run). Re-auth (same account) must keep
    the session; only a genuine switch to a DIFFERENT account passes preserve_session=False.
    """
    import time as _time
    browser = ctx.runtime.browser
    _log("P41-Switch", "Switching account")

    # Get Playwright page handle
    try:
        if hasattr(browser, 'page'):
            pw_page = browser.page
        elif hasattr(browser, '_get_page'):
            pw_page = browser._get_page()
        else:
            _log("P41-Switch", "No Playwright page handle available")
            return False
    except Exception as e:
        _log("P41-Switch", f"Cannot get page handle: {e}")
        return False

    # Step 1: Only clear cookies for a genuine account switch. For re-auth (same
    # account) clearing the session makes parabank reject the re-login → loop.
    if not preserve_session:
        try:
            pw_page.context.clear_cookies()
            _log("P41-Switch", "Cleared browser cookies (account switch)")
        except Exception as e:
            _log("P41-Switch", f"Cookie clear failed: {e}")

    # Stale SPA modals can survive session expiry and block login clicks.
    try:
        _dismiss_overlays(ctx, force_dismiss=True)
    except Exception:
        pass

    def _fallback_login_selectors() -> Optional[Dict[str, str]]:
        """Generic selector fallback when structural discovery is unavailable."""
        candidate_usernames = [
            "input[type='email']",
            "input[name='email']",
            "input[name='username']",
            "input[name='user']",
            "input[autocomplete='username']",
            "#username",
            "#email",
            "input[type='text']",
        ]
        candidate_passwords = [
            "input[type='password']",
            "input[name='password']",
            "input[name='pass']",
            "input[autocomplete='current-password']",
            "#password",
        ]
        candidate_submits = [
            "button[type='submit']",
            "input[type='submit']",
            "#login",
            "#submit_login",
            "button:has-text('Sign In')",
            "button:has-text('Sign in')",
            "button",
        ]

        username_sel = None
        password_sel = None
        submit_sel = None

        for sel in candidate_usernames:
            try:
                el = pw_page.query_selector(sel)
                if el:
                    username_sel = sel
                    break
            except Exception:
                continue

        for sel in candidate_passwords:
            try:
                el = pw_page.query_selector(sel)
                if el:
                    password_sel = sel
                    break
            except Exception:
                continue

        if not username_sel or not password_sel:
            return None

        for sel in candidate_submits:
            try:
                el = pw_page.query_selector(sel)
                if el:
                    submit_sel = sel
                    break
            except Exception:
                continue

        return {
            "username_sel": username_sel,
            "password_sel": password_sel,
            "submit_sel": submit_sel or "button[type='submit']",
        }

    # Step 2: Navigate to login page (pure Playwright)
    # Use P50 generic field discovery first — no hardcoded selectors.
    from strategies.blackbox_login import (
        _discover_login_fields,
        _try_gadael_rest_browser_login,
        _try_realworld_browser_api_login,
    )
    # API sign-in when the AUT declares one (config/aut_login_profiles.json);
    # the helper self-selects on the declared strategy, so no name test here.
    from strategies.blackbox_login import _api_login_spec

    _landing = str(
        (_api_login_spec(getattr(ctx, "aut_name", ""), "outcome_flag") or {}).get("preferred_landing") or ""
    )
    _api_url = _try_gadael_rest_browser_login(
        ctx,
        pw_page,
        username,
        password,
        browser=browser,
        preferred_landing=f"{ctx.aut_url.rstrip('/')}{_landing}" if _landing else "",
    )
    if _api_url:
        _log("P41-Switch", f"API session login succeeded at {_api_url}")
        ctx._has_authenticated = True
        try:
            from main import _unlock_authenticated_landing_context
            _unlock_authenticated_landing_context(ctx, _api_url)
        except Exception:
            pass
        return True

    _on_login = False
    # Same declared list the black-box login uses, so the two paths cannot drift
    # apart and neither hard-codes an application name.
    from strategies.blackbox_login import _login_paths_for_aut

    login_paths = _login_paths_for_aut(str(getattr(ctx, "aut_name", "") or ""))
    # The agent is already standing on a login form (re-auth is triggered by
    # p.has_login_form), so the current page IS the login page — try it (and the AUT
    # base) FIRST. Guards two ways the /login-style guesses miss: (a) apps whose login
    # lives at a context path like /parabank/index.htm (a leading-slash urljoin would
    # drop /parabank/), and (b) session-token URLs (strip ;jsessionid=...).
    login_targets: List[str] = []
    try:
        _here = str(pw_page.url or "").split(";jsessionid")[0]
        if _here and _here.lower() not in ("about:blank",):
            login_targets.append(_here)
    except Exception:
        pass
    if ctx.aut_url:
        login_targets.append(ctx.aut_url)
    for _p in login_paths:
        login_targets.append(urljoin(ctx.aut_url, _p))
    _seen_targets: set = set()
    for login_url in login_targets:
        if not login_url or login_url in _seen_targets:
            continue
        _seen_targets.add(login_url)
        try:
            pw_page.goto(login_url, wait_until="networkidle", timeout=10000)
            try:
                _dismiss_overlays(ctx, force_dismiss=True)
            except Exception:
                pass
            _discovered = _discover_login_fields(pw_page)
            if not _discovered:
                _discovered = _fallback_login_selectors()
            if _discovered:
                _log("P41-Switch", f"Login form discovered at {login_url} (url={pw_page.url})")
                _on_login = True
                break
        except Exception:
            continue

    realworld_url = _try_realworld_browser_api_login(
        ctx,
        pw_page,
        username,
        password,
        browser=browser,
    )
    if realworld_url:
        _log("P41-Switch", f"API session login (verify_username) succeeded at {realworld_url}")
        ctx._has_authenticated = True
        try:
            from main import _unlock_authenticated_landing_context
            _unlock_authenticated_landing_context(ctx, realworld_url)
        except Exception:
            pass
        return True

    if not _on_login:
        _log("P41-Switch", "Could not find login form via generic discovery")
        return False

    # Step 3: Fill credentials using discovered fields (generic — no hardcoded selectors)
    _discovered = _discover_login_fields(pw_page)
    if not _discovered:
        _discovered = _fallback_login_selectors()
        if _discovered:
            _log("P41-Switch", "Falling back to generic login selectors")
        else:
            _log("P41-Switch", "Field discovery failed on login page")
            return False
    try:
        pw_page.fill(_discovered["username_sel"], username)
        pw_page.fill(_discovered["password_sel"], password)
        _log("P41-Switch", f"Filled {_discovered['username_sel']} via generic discovery")
    except Exception as e:
        _log("P41-Switch", f"Fill failed: {e}")
        return False

    # Step 4: Submit (use discovered submit selector, then keyboard / form fallbacks)
    _submit_candidates = []
    _primary_submit_sel = _discovered.get("submit_sel", "button[type='submit']")
    if _primary_submit_sel:
        _submit_candidates.append(_primary_submit_sel)
    for submit_sel in [
        "button[type='submit']",
        "input[type='submit']",
        "button:has-text('Login')",
        "button:has-text('Sign In')",
        "button:has-text('Sign in')",
        "button:has-text('Log in')",
        "input[value='Go']",
    ]:
        if submit_sel not in _submit_candidates:
            _submit_candidates.append(submit_sel)

    submitted = False
    for submit_sel in _submit_candidates:
        try:
            btn = pw_page.query_selector(submit_sel)
            if not btn:
                continue
            try:
                visible = btn.is_visible()
            except Exception:
                visible = True
            if not visible:
                continue
            btn.click()
            _log("P41-Switch", f"Clicked {submit_sel}")
            submitted = True
            break
        except Exception as e:
            _log("P41-Switch", f"Click failed on {submit_sel}: {e}")

    if not submitted:
        try:
            pw_page.press(_discovered["password_sel"], "Enter")
            _log("P41-Switch", f"Pressed Enter on {_discovered['password_sel']}")
            submitted = True
        except Exception as e:
            _log("P41-Switch", f"Enter-submit failed: {e}")

    if not submitted:
        try:
            pw_page.eval_on_selector(
                _discovered["password_sel"],
                """
                el => {
                  const form = el && el.closest ? el.closest("form") : null;
                  if (form) {
                    if (typeof form.requestSubmit === "function") {
                      form.requestSubmit();
                    } else {
                      form.submit();
                    }
                    return "form";
                  }
                  if (el && typeof el.dispatchEvent === "function") {
                    el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
                    el.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", bubbles: true }));
                    return "enter";
                  }
                  return "none";
                }
                """,
            )
            _log("P41-Switch", "Submitted via form fallback")
            submitted = True
        except Exception as e:
            _log("P41-Switch", f"Form-submit fallback failed: {e}")

    if not submitted:
        _log("P41-Switch", "No working submit action found on login form")
        return False

    try:
        _time.sleep(2)
        _settle(pw_page, 8000)
    except Exception:
        pass

    # Step 5: Check result
    post_url = pw_page.url
    post_title = pw_page.title()
    _log("P41-Switch", f"After submit: url={post_url}, title={post_title}")

    # If still on login page and form still present → failed
    still_has_form = (
        _discover_login_fields(pw_page) is not None
        or _fallback_login_selectors() is not None
    )
    if still_has_form:
        # AJAX signin (e.g. KeystoneJS admin) keeps the login form mounted on the same URL
        # even after a SUCCESSFUL login, so a present form is not proof of failure — and a
        # more reliable field discovery makes this misfire more often. Confirm against a
        # protected page first; only fall through to failure when no session exists.
        try:
            from strategies.blackbox_login import _verify_authenticated_session
            _verified_url = _verify_authenticated_session(ctx, pw_page, browser)
        except Exception:
            _verified_url = None
        if _verified_url:
            _log("P41-Switch", f"Login form still present, but protected session confirmed at {_verified_url}")
            post_url = _verified_url
            still_has_form = False

    if still_has_form:
        # Check for error messages
        try:
            err_text = pw_page.inner_text(".alert-danger") if pw_page.query_selector(".alert-danger") else ""
            _log("P41-Switch", f"Login FAILED — still on login, error: {err_text or 'none'}")
        except Exception:
            _log("P41-Switch", "Login FAILED — still on login form")
        # A server-validated app can reject a re-login on a context that held a now-dead
        # session (parabank returns 'ParaBank | Error' → 130-deep re-auth loop). A FRESH
        # context always logs in. Hard-reset and retry exactly once.
        if _allow_context_reset:
            try:
                browser.hard_reset_context()
                _log("P41-Switch", "Login failed — hard-reset to a fresh context, retrying once")
            except Exception as e:
                _log("P41-Switch", f"Context reset failed: {e}")
                return False
            return _switch_account(ctx, username, password,
                                   preserve_session=preserve_session,
                                   _allow_context_reset=False)
        return False

    # If login form disappeared → login succeeded (AJAX or redirect)
    if "/login" in post_url:
        # Form gone but URL still /login → navigate to home to confirm
        try:
            pw_page.goto(urljoin(ctx.aut_url, "/"), wait_until="networkidle", timeout=5000)
            post_url = pw_page.url
            post_title = pw_page.title()
            _log("P41-Switch", f"Navigated home: url={post_url}, title={post_title}")
        except Exception:
            pass

    _log("P41-Switch", f"Successfully logged in (at {post_url})")

    # Mark that we've authenticated at least once (prevents tier-defer from
    # skipping re-login after session expiry)
    ctx._has_authenticated = True
    try:
        from main import _unlock_authenticated_landing_context
        _unlock_authenticated_landing_context(ctx, post_url)
    except Exception:
        pass

    # Update resource pool
    pool: ResourcePool = ctx.runtime.resource_pool
    pool._resources = [r for r in pool._resources
                       if r.type not in ("ACCOUNT", "PASSWORD", "EMAIL", "USERNAME")]
    pool.add(Resource(type="ACCOUNT", value={"value": username}))
    pool.add(Resource(type="EMAIL", value={"value": username}))
    pool.add(Resource(type="USERNAME", value={"value": username}))
    pool.add(Resource(type="PASSWORD", value={"value": password}))

    # Launcher-injected accounts are scoped to one run and must not become knowledge.
    if (username, password) not in getattr(ctx, "_ephemeral_credential_pairs", set()):
        ctx.cred_store.add(ctx.aut_name, username, password)
        ctx.cred_store.mark_verified(ctx.aut_name, username, verified_url=post_url, origin="identity_pool")
    return True


def _reset_exploration_state(ctx: AgentContext) -> None:
    """Reset exploration tracking so a new account can re-explore pages."""
    ctx._filled_states.clear()
    ctx._visited_links.clear()
    ctx._explored_nav.clear()
    ctx._interacted_url_selectors.clear()
    ctx._isp_tested_states.clear()
    ctx._tested_control_urls.clear()
    for queue_name in ("_bfs_tier1", "_bfs_tier2", "_bfs_tier3", "_bfs_tier4"):
        queue = getattr(ctx, queue_name, None)
        if hasattr(queue, "clear"):
            queue.clear()
    if hasattr(ctx, "_graph_plan_context_latest"):
        ctx._graph_plan_context_latest = {}
    ctx._consecutive_no_progress = 0
    ctx._coverage_stall_count = 0
    ctx._deep_interaction_mode = False
    _log("P41-Switch", "Exploration state reset for new account")
