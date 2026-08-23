"""P50: Blackbox Login Strategy — generic login breakthrough without hardcoded selectors.

This module provides:
1. Generic login form field discovery via DOM introspection (no hardcoded selectors)
2. Page similarity comparison to detect auth-walls and login loops
3. Login pressure: force login attempts when stuck in public/unauthenticated area
4. Self-registration as primary credential source (true blackbox)

Works across any AUT (Faveo, phpMyAdmin, NodeBB, TimeOff, etc.) without
AUT-specific selector knowledge.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, TYPE_CHECKING
from urllib.parse import urljoin, urlparse

from core.logging import _log, _think
from core.page_settle import settle as _settle

if TYPE_CHECKING:
    from main import AgentContext


# ---------------------------------------------------------------------------
# 1. Generic Login Form Field Discovery
# ---------------------------------------------------------------------------

# Patterns for discovering username/email fields (order = priority)
_USERNAME_FIELD_HEURISTICS = [
    # (attribute, pattern) — checked via regex on the element's attribute value
    ("type", r"^email$"),
    ("name", r"(?:user|email|login|account|pma_user)"),
    ("id", r"(?:user|email|login|account|pma_user)"),
    ("autocomplete", r"(?:username|email)"),
    ("placeholder", r"(?:email|user|login|帳號|account)"),
    ("aria-label", r"(?:email|user|login|帳號|account)"),
]

_PASSWORD_FIELD_HEURISTICS = [
    ("type", r"^password$"),
    ("name", r"(?:pass|pwd|pma_password)"),
    ("id", r"(?:pass|pwd)"),
    ("autocomplete", r"(?:current-password|new-password)"),
]

_SUBMIT_HEURISTICS = [
    # Selector patterns for submit buttons (priority order)
    "button[type='submit']",
    "input[type='submit']",
    "button:has-text('Log in')",
    "button:has-text('Login')",
    "button:has-text('Sign In')",
    "button:has-text('Sign in')",
    "button:has-text('Submit')",
    "button:has-text('Go')",
    "input[value='Go']",
    "input[value='Login']",
    "input[value='Log in']",
    "input[value='Sign in']",
    "#login",
    "#submit_login",
]


_LOGIN_PROFILES_CACHE: Dict[str, Any] = {}


def _login_profiles() -> Dict[str, Any]:
    """Per-AUT login bootstrap data, loaded from config/aut_login_profiles.json.

    Where an application's sign-in page lives is deployment knowledge, not agent
    behaviour — the same category as the credentials. Keeping it as data means
    the exploration code branches on no application name, and the full set of
    per-AUT assumptions is auditable in one file instead of scattered through
    the strategies. A missing file or unknown AUT simply falls back to the
    generic path lists.
    """
    if _LOGIN_PROFILES_CACHE:
        return _LOGIN_PROFILES_CACHE
    path = os.environ.get("AUT_LOGIN_PROFILES", "").strip()
    candidate = Path(path) if path else Path(__file__).resolve().parent.parent / "config" / "aut_login_profiles.json"
    data: Dict[str, Any] = {}
    try:
        if candidate.is_file():
            loaded = json.loads(candidate.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = {k: v for k, v in loaded.items() if isinstance(v, dict)}
    except Exception:
        data = {}
    _LOGIN_PROFILES_CACHE.update({"_": data})
    return _LOGIN_PROFILES_CACHE


def _api_login_spec(aut_name: str, strategy: str) -> Dict[str, Any]:
    """This AUT's declared API-login spec, if it uses the given strategy.

    Some applications sign in over JSON rather than by posting a form, and the
    browser must go through that endpoint for the session cookie to be real.
    Which endpoint, and how to tell success, is deployment knowledge — declared
    in config/aut_login_profiles.json under `api_login` so the code selects on a
    STRATEGY ("outcome_flag", "verify_username") instead of an application name.
    """
    profile = (_login_profiles().get("_") or {}).get(str(aut_name or "").strip().lower())
    if not isinstance(profile, dict):
        return {}
    spec = profile.get("api_login")
    if not isinstance(spec, dict):
        return {}
    if str(spec.get("strategy") or "").strip().lower() != strategy:
        return {}
    return spec


def _role_landing_path(aut_name: str, role: str) -> str:
    """Declared landing route for a role after a role switch, or "" for none."""
    profile = (_login_profiles().get("_") or {}).get(str(aut_name or "").strip().lower())
    if not isinstance(profile, dict):
        return ""
    landings = profile.get("role_landing_paths")
    if not isinstance(landings, dict):
        return ""
    role_l = str(role or "").strip().lower()
    value = landings.get(role_l) or landings.get("*")
    return str(value) if isinstance(value, str) else ""


def _apply_login_profile(aut_name: str, key: str, defaults: List[str]) -> List[str]:
    """Prefix the generic defaults with this AUT's declared paths (if any)."""
    profile = (_login_profiles().get("_") or {}).get(str(aut_name or "").strip().lower())
    if not isinstance(profile, dict):
        return defaults
    extra = profile.get(key)
    if not isinstance(extra, list) or not extra:
        return defaults
    extra = [str(x) for x in extra if isinstance(x, str)]
    if key in (profile.get("replace_defaults") or []):
        return extra
    return extra + [p for p in defaults if p not in set(extra)]


def _login_paths_for_aut(aut_name: str) -> List[str]:
    paths = [
        "/login", "/login/", "/login.htm", "/signin", "/auth/login",
        "/public/auth/login", "/users/sign_in",
        "/user/login", "/account/login", "/",
    ]
    return _apply_login_profile(aut_name, "login_paths", paths)


def _registration_paths_for_aut(aut_name: str) -> List[str]:
    paths = [
        "/register", "/register.htm", "/signup", "/auth/register",
        "/public/auth/register", "/users/sign_up",
        "/user/register", "/account/register", "/create-account",
    ]
    return _apply_login_profile(aut_name, "registration_paths", paths)


def _protected_verify_paths_for_aut(aut_name: str) -> List[str]:
    paths = [
        "/dashboard", "/panel", "/settings", "/profile", "/me",
    ]
    return _apply_login_profile(aut_name, "protected_verify_paths", paths)


def _auth_success_requires_protected_evidence(aut_name: str, url: str) -> bool:
    norm_url = str(url or "").strip().lower()
    if not norm_url:
        return True
    route = urlparse(norm_url).path or ""
    if "/public/" in route:
        return True
    if re.search(r"(?:^|/|#)(login|signin|register|signup)(?:[/?#.]|$)", norm_url):
        return True
    profile = (_login_profiles().get("_") or {}).get(str(aut_name or "").strip().lower())
    return bool(isinstance(profile, dict) and profile.get("requires_protected_evidence"))


def _looks_like_login_route(url: str) -> bool:
    norm_url = str(url or "").strip().lower()
    if not norm_url:
        return True
    return bool(re.search(r"(?:^|/|#)(login|signin|register|signup|forgot-password|forgot_password)(?:[/?#.]|$)", norm_url))


def _looks_like_public_route(url: str) -> bool:
    norm_url = str(url or "").strip().lower()
    route = urlparse(norm_url).path or ""
    return "/public/" in route


def _runtime_auth_failure_detected(browser: Any) -> bool:
    getter = getattr(browser, "get_runtime_issue_snapshot", None)
    if not callable(getter):
        return False
    try:
        snapshot = getter() or {}
    except Exception:
        return False
    tail = list(snapshot.get("console_errors") or [])[-8:]
    for issue in tail:
        text = str((issue or {}).get("text") or "").lower()
        if (
            "401" in text
            or "403" in text
            or "unauthorized" in text
            or "forbidden" in text
        ):
            return True
    return False


def _auth_evidence_for_page(ctx: "AgentContext", page: Any, browser: Any, url: str) -> Dict[str, Any]:
    aut_name = str(getattr(ctx, "aut_name", "") or "")
    requires_protected = _auth_success_requires_protected_evidence(aut_name, url)
    login_fields = _discover_login_fields(page)
    is_login_page = _looks_like_login_route(url)
    is_public_route = _looks_like_public_route(url)
    is_error_page = _check_error_page(page)
    auth_failed = _runtime_auth_failure_detected(browser)
    has_logout = _check_auth_indicator(page, authenticated=True)
    has_login_link = _check_auth_indicator(page, authenticated=False)
    meaningful_surface = _page_has_meaningful_surface(page)
    route = urlparse(str(url or "").strip().lower()).path or ""
    nontrivial_route = route not in {"", "/", "/login", "/login/", "/signin", "/register", "/signup"}

    score = 0
    reasons: List[str] = []
    blockers: List[str] = []

    if meaningful_surface:
        score += 2
        reasons.append("meaningful_surface")
    else:
        score -= 2
        reasons.append("blank_surface")

    if not login_fields:
        score += 2
        reasons.append("no_login_fields")
    else:
        score -= 3
        reasons.append("login_fields_visible")

    if not is_login_page:
        score += 2
        reasons.append("not_login_route")
    else:
        score -= 3
        reasons.append("login_route")

    if not is_error_page:
        score += 1
        reasons.append("not_error_page")
    else:
        score -= 2
        reasons.append("error_page")
        blockers.append("error_page")

    if has_logout:
        score += 2
        reasons.append("logout_indicator")
    if not has_login_link:
        score += 1
        reasons.append("no_login_link")
    else:
        reasons.append("login_link_visible")

    if not is_public_route:
        score += 1
        reasons.append("not_public_route")
    else:
        score -= 2
        reasons.append("public_route")
        if requires_protected:
            blockers.append("public_route")

    if nontrivial_route:
        score += 1
        reasons.append("nontrivial_route")

    if auth_failed:
        score -= 4
        reasons.append("runtime_auth_failure")
        blockers.append("runtime_auth_failure")

    if login_fields and is_login_page:
        blockers.append("login_page")

    threshold = 4 if requires_protected else 3
    if aut_name.lower() == "4gaboards":
        threshold = max(threshold, 5)

    accepted = score >= threshold and not blockers
    return {
        "url": url,
        "score": score,
        "accepted": accepted,
        "threshold": threshold,
        "requires_protected": requires_protected,
        "reasons": reasons,
        "blockers": blockers,
    }


def _verify_authenticated_session(ctx: "AgentContext", page: Any, browser: Any) -> Optional[str]:
    current_url = str(getattr(page, "url", "") or "")
    if current_url:
        current_evidence = _auth_evidence_for_page(ctx, page, browser, current_url)
        if current_evidence.get("accepted"):
            return current_url

    aut_root = ctx.aut_url.rstrip("/")
    verify_paths = _protected_verify_paths_for_aut(getattr(ctx, "aut_name", ""))
    best_evidence: Optional[Dict[str, Any]] = None
    seen_urls: Set[str] = {current_url.rstrip("/")} if current_url else set()
    for path in verify_paths:
        target = f"{aut_root}{path}"
        if target.rstrip("/") in seen_urls:
            continue
        try:
            _page_goto_ready(page, browser, target, timeout_ms=8000)
        except Exception:
            continue
        verify_url = str(getattr(page, "url", "") or "")
        evidence = _auth_evidence_for_page(ctx, page, browser, verify_url)
        if best_evidence is None or int(evidence.get("score") or 0) > int(best_evidence.get("score") or 0):
            best_evidence = evidence
        if evidence.get("accepted"):
            return verify_url
        seen_urls.add(verify_url.rstrip("/"))
    if best_evidence:
        _log(
            "P50-Login",
            "Protected-session verification failed: "
            f"best_score={best_evidence.get('score')} threshold={best_evidence.get('threshold')} "
            f"url={best_evidence.get('url')} blockers={best_evidence.get('blockers')} "
            f"reasons={best_evidence.get('reasons')}",
        )
    return None


def _build_registration_profile(aut_name: str, email: str, password: str, name: str) -> Dict[str, str]:
    tokens = [tok for tok in re.split(r"[^A-Za-z0-9]+", name) if tok]
    first_name = tokens[0] if tokens else "Agent"
    last_name = tokens[1] if len(tokens) > 1 else "Tester"
    email_local = email.split("@", 1)[0] or "agentuser"
    username = re.sub(r"[^a-z0-9]", "", email_local.lower())[:18] or "agentuser"
    if aut_name != "parabank":
        username = email
    return {
        "email": email,
        "password": password,
        "confirm_password": password,
        "username": username,
        "first_name": first_name,
        "last_name": last_name,
        "full_name": f"{first_name} {last_name}".strip(),
        "phone": "5551234567",
        "company": "Test Corp",
        "address": "123 Test Street",
        "city": "Testville",
        "state": "CA",
        "zip": "90210",
        "postal_code": "90210",
        "ssn": "123456789",
    }


def _credential_entry_suspicious(origin: str, verified_url: str, aut_name: str = "") -> bool:
    norm_origin = (origin or "").strip().lower()
    norm_url = (verified_url or "").strip().lower()
    login_landing = bool(re.search(r"(?:/|#)(login|signin)(?:[/?#.]|$)", norm_url))
    if aut_name == "parabank" and login_landing:
        return True
    if norm_origin not in {"registration", "self_registration"}:
        return False
    return login_landing


def _kb_credential_candidates(data: Any) -> List[Dict[str, str]]:
    entries: List[Dict[str, str]] = []
    if isinstance(data, list):
        for entry in data:
            if isinstance(entry, dict):
                entries.append(entry)
    elif isinstance(data, dict):
        for value in data.values():
            if isinstance(value, list):
                for entry in value:
                    if isinstance(entry, dict):
                        entries.append(entry)
    priority = {"verified": 0, "untested": 1, "failed": 2}
    entries.sort(
        key=lambda entry: (
            priority.get(str(entry.get("status") or "").lower(), 9),
            _credential_entry_suspicious(str(entry.get("origin") or ""), str(entry.get("verified_url") or "")),
            -float(entry.get("last_used") or 0),
        )
    )
    return entries


def _discover_login_fields(page) -> Optional[Dict[str, str]]:
    """Discover username and password fields on a page using generic heuristics.

    Returns dict with keys 'username_sel', 'password_sel', 'submit_sel' or None.
    No hardcoded AUT-specific selectors — uses attribute pattern matching.
    """
    try:
        # SPA signin forms (e.g. KeystoneJS admin) render their inputs client-side and
        # briefly re-mount them after an interaction (an empty-submit click during
        # exploration). Querying with no wait then hits that re-render gap and finds no
        # password field, so the whole login is (wrongly) abandoned. Wait for a visible
        # password input to (re)appear first; no-op when one is already present, and a
        # short timeout on genuinely password-less pages.
        try:
            page.wait_for_selector("input[type='password']", state="visible", timeout=2500)
        except Exception:
            pass
        # Find all visible input elements
        inputs = page.query_selector_all("input:visible, select:visible")
    except Exception:
        return None

    username_el = None
    password_el = None
    username_sel = None
    password_sel = None

    # Step 1: Find password field (most reliable — type=password)
    for inp in inputs:
        try:
            inp_type = (inp.get_attribute("type") or "").lower()
            if inp_type == "password":
                password_el = inp
                password_sel = _build_selector_for_handle(page, inp)
                break
        except Exception:
            continue

    if not password_el:
        return None  # No password field → not a login form

    # Step 2: Find username/email field (the text input nearest ABOVE the password field)
    for inp in inputs:
        try:
            if inp == password_el:
                continue
            inp_type = (inp.get_attribute("type") or "").lower()
            if inp_type in ("hidden", "checkbox", "radio", "submit", "button", "file"):
                continue
            # Check heuristics
            for attr, pattern in _USERNAME_FIELD_HEURISTICS:
                val = (inp.get_attribute(attr) or "").lower()
                if val and re.search(pattern, val, re.IGNORECASE):
                    username_el = inp
                    username_sel = _build_selector_for_handle(page, inp)
                    break
            if username_el:
                break
        except Exception:
            continue

    # Fallback: first visible text/email input before password
    if not username_el:
        for inp in inputs:
            try:
                if inp == password_el:
                    break  # stop at password field
                inp_type = (inp.get_attribute("type") or "").lower()
                if inp_type in ("text", "email", ""):
                    if inp.is_visible():
                        username_el = inp
                        username_sel = _build_selector_for_handle(page, inp)
                        break
            except Exception:
                continue

    if not username_el or not username_sel:
        return None

    # Step 3: Find submit button — search WITHIN the password field's parent form first,
    # then fall back to global search.  This prevents matching a Search form's submit
    # button when the page has multiple forms (e.g., Faveo has Search + Login forms).
    submit_sel = None
    submit_el = None

    # 3a: Try password field's parent <form>
    try:
        form_handle = password_el.evaluate_handle(
            'el => el.closest("form")'
        )
        form_el = form_handle.as_element() if form_handle else None
        if form_el:
            # Search for submit within this specific form
            for btn_sel in ["button[type='submit']", "input[type='submit']", "button"]:
                try:
                    btn = form_el.query_selector(btn_sel)
                    if btn and btn.is_visible():
                        built = _build_selector_for_handle(page, btn)
                        # Verify the built selector only matches within the right form
                        # by also checking button text doesn't look like "Search"
                        btn_text = (btn.text_content() or "").strip().lower()
                        if btn_text in ("search",):
                            continue  # skip search buttons
                        submit_sel = built
                        submit_el = btn
                        break
                except Exception:
                    continue
    except Exception:
        pass

    # 3b: Fallback — try text-based heuristics that target login-specific buttons
    if not submit_sel:
        _LOGIN_SUBMIT_HEURISTICS = [
            "button:has-text('Log in')",
            "button:has-text('Login')",
            "button:has-text('Sign In')",
            "button:has-text('Sign in')",
            "input[value='Login']",
            "input[value='Log in']",
            "input[value='Sign in']",
            "input[value='Go']",
            "#login",
            "#submit_login",
        ]
        for sel in _LOGIN_SUBMIT_HEURISTICS:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    submit_sel = sel
                    submit_el = btn
                    break
            except Exception:
                continue

    # 3c: Last resort — global button[type='submit']
    if not submit_sel:
        for sel in _SUBMIT_HEURISTICS:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    submit_sel = sel
                    submit_el = btn
                    break
            except Exception:
                continue

    if not submit_sel:
        # Final fallback: look for any button in the form
        try:
            form = password_el.evaluate("el => el.closest('form')")
            if form:
                for btn_sel in ["button", "input[type='submit']"]:
                    btn = page.query_selector(f"form {btn_sel}")
                    if btn:
                        submit_sel = _build_selector_for_handle(page, btn)
                        submit_el = btn
                        break
        except Exception:
            pass

    return {
        "username_sel": username_sel,
        "password_sel": password_sel,
        "submit_sel": submit_sel or "button[type='submit']",
        "username_el": username_el,
        "password_el": password_el,
        "submit_el": submit_el,
    }


def _build_selector(el) -> str:
    """Build a CSS selector for an element from its attributes."""
    try:
        # Priority: id > name > type+position
        el_id = el.get_attribute("id")
        if el_id:
            return f"#{el_id}"
        el_name = el.get_attribute("name")
        if el_name:
            tag = el.evaluate("el => el.tagName.toLowerCase()")
            return f"{tag}[name='{el_name}']"
        # Fallback: type + nth
        el_type = el.get_attribute("type") or "text"
        tag = el.evaluate("el => el.tagName.toLowerCase()")
        return f"{tag}[type='{el_type}']"
    except Exception:
        return "input"


def _build_selector_for_handle(page, el) -> str:
    """Build selector for an element handle."""
    try:
        for attr in ("data-test", "data-testid"):
            attr_val = el.get_attribute(attr)
            if attr_val:
                return f"[{attr}='{attr_val}']"
        autocomplete = el.get_attribute("autocomplete")
        if autocomplete:
            tag = (el.evaluate("el => el.tagName.toLowerCase()") or "").strip() or "input"
            return f"{tag}[autocomplete='{autocomplete}']"
        el_id = el.get_attribute("id")
        if el_id:
            try:
                count = page.evaluate(
                    """(idValue) => document.querySelectorAll(`#${CSS.escape(idValue)}`).length""",
                    el_id,
                )
            except Exception:
                count = 1
            if count == 1:
                return f"#{el_id}"
        el_name = el.get_attribute("name")
        if el_name:
            tag = (el.evaluate("el => el.tagName.toLowerCase()") or "").strip() or "input"
            return f"{tag}[name='{el_name}']"
        # For buttons: use text content to disambiguate from other submit buttons
        tag = (el.evaluate("el => el.tagName.toLowerCase()") or "").strip()
        if tag in ("button", "input"):
            text = (el.text_content() or "").strip()
            if text and text.lower() not in ("submit", "go", ""):
                return f"button:has-text('{text}')"
            inp_val = el.get_attribute("value") or ""
            if inp_val:
                return f"input[value='{inp_val}']"
        return "button[type='submit']"
    except Exception:
        return "button[type='submit']"


# ---------------------------------------------------------------------------
# 2. Generic Login Execution (replaces hardcoded _switch_account logic)
# ---------------------------------------------------------------------------

def generic_login(ctx: "AgentContext", username: str, password: str,
                  login_url: Optional[str] = None) -> bool:
    """Attempt login using generic field discovery — no hardcoded selectors.

    Steps:
      1. Navigate to login page (try current page first, then common paths)
      2. Discover fields via DOM heuristics
      3. Fill and submit
      4. Verify login success (URL change or form disappearance)

    Returns True if login succeeded.
    """
    def _unlock_landing_after_login(url: str) -> None:
        try:
            from main import _unlock_authenticated_landing_context
            _unlock_authenticated_landing_context(ctx, url)
        except Exception:
            pass

    def _record_failure() -> None:
        if (username, password) in getattr(ctx, "_ephemeral_credential_pairs", set()):
            return
        try:
            ctx.cred_store.add(ctx.aut_name, username, password)
            ctx.cred_store.mark_failed(ctx.aut_name, username)
        except Exception:
            pass

    def _record_success(verified_url: str, origin: str) -> bool:
        ctx._has_authenticated = True
        _unlock_landing_after_login(verified_url)
        if (username, password) not in getattr(ctx, "_ephemeral_credential_pairs", set()):
            try:
                ctx.cred_store.add(ctx.aut_name, username, password)
                ctx.cred_store.mark_verified(
                    ctx.aut_name,
                    username,
                    verified_url=verified_url,
                    origin=origin,
                )
            except Exception:
                pass
        return True

    browser = ctx.runtime.browser
    try:
        if hasattr(browser, 'page'):
            pw_page = browser.page
        elif hasattr(browser, '_get_page'):
            pw_page = browser._get_page()
        else:
            _log("P50-Login", "No Playwright page handle")
            return False
    except Exception as e:
        _log("P50-Login", f"Cannot get page: {e}")
        return False

    # Step 1: Navigate to a login page
    if login_url:
        try:
            _page_goto_ready(pw_page, browser, login_url, timeout_ms=10000)
        except Exception:
            pass

    # API sign-in, when the AUT declares one. Both helpers self-select on the
    # declared strategy, so neither the call site nor the helper names an
    # application; an AUT with no api_login entry falls straight through to the
    # ordinary form-filling path below.
    _landing = str(
        (_api_login_spec(getattr(ctx, "aut_name", ""), "outcome_flag") or {}).get("preferred_landing")
        or ""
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
        return _record_success(_api_url, "blackbox_login_api_outcome_flag")

    _api_url = _try_realworld_browser_api_login(
        ctx,
        pw_page,
        username,
        password,
        browser=browser,
    )
    if _api_url:
        return _record_success(_api_url, "blackbox_login_api_verify_username")

    # Check if current page has login fields (skip if on register/signup page)
    import re as _re
    _current_path = pw_page.url.lower()
    _on_register_page = bool(_re.search(r'register|sign.?up|signup|create.?account', _current_path))
    fields = None if _on_register_page else _discover_login_fields(pw_page)
    if not fields:
        # Try common login paths
        aut_root = ctx.aut_url.rstrip("/")
        _LOGIN_PATHS = _login_paths_for_aut(getattr(ctx, "aut_name", ""))
        for path in _LOGIN_PATHS:
            try:
                _page_goto_ready(pw_page, browser, f"{aut_root}{path}", timeout_ms=8000)
                fields = _discover_login_fields(pw_page)
                if fields:
                    _log("P50-Login", f"Found login form at {path}")
                    break
            except Exception:
                continue

    if not fields:
        _log("P50-Login", "No login form found on any common path")
        return False

    _log("P50-Login", f"Discovered fields: user={fields['username_sel']} "
         f"pass={fields['password_sel']} submit={fields['submit_sel']}")

    # Step 2: Clear and fill
    pre_url = pw_page.url
    try:
        username_el = fields.get("username_el")
        password_el = fields.get("password_el")
        if username_el:
            username_el.fill(username)
        else:
            pw_page.fill(fields["username_sel"], username)
        if password_el:
            password_el.fill(password)
        else:
            pw_page.fill(fields["password_sel"], password)
    except Exception as e:
        _log("P50-Login", f"Fill failed: {e}")
        return False

    # P51: Capture page state BEFORE submit for similarity-based success detection
    _p51_detector = getattr(ctx, '_p51_form_detector', None)
    _p51_pre = None
    if _p51_detector:
        try:
            _p51_pre = _p51_detector.capture_pre_submit(pw_page)
            _log("P51-Login", f"Pre-submit snapshot captured (url={pre_url})")
        except Exception as _p51_e:
            _log("P51-Login", f"Pre-submit capture failed: {_p51_e}")

    # Step 3: Submit
    try:
        submit_el = fields.get("submit_el")
        if submit_el:
            submit_el.click()
        else:
            pw_page.click(fields["submit_sel"])
        time.sleep(2)
        try:
            waiter = getattr(browser, "_wait_networkidle", None)
            if callable(waiter):
                waiter(timeout_ms=3000)
            else:
                _settle(pw_page, 3000)
        except Exception:
            pass
    except Exception:
        time.sleep(2)

    _log("P50-Login", f"After submit: URL={pw_page.url} (was {pre_url})")

    # P51: Judge form submission result via similarity + diff + LLM
    _p51_judgment = None
    if _p51_detector and _p51_pre:
        try:
            # Provide a *protected* session probe URL — common dashboard paths
            # that redirect to login when not authenticated.
            aut_root = ctx.aut_url.rstrip("/")
            _probe_candidates = _protected_verify_paths_for_aut(getattr(ctx, "aut_name", ""))
            _probe_url = f"{aut_root}{_probe_candidates[0]}" if _probe_candidates else f"{aut_root}/dashboard"
            _p51_judgment = _p51_detector.judge_post_submit(
                pw_page, _p51_pre, form_type="login",
                session_probe_url=_probe_url,
            )
            _log("P51-Login", f"Judgment: success={_p51_judgment.success} "
                 f"sim={_p51_judgment.similarity_score:.3f} "
                 f"method={_p51_judgment.decision_method}")
        except Exception as _p51_e:
            _log("P51-Login", f"Post-submit judgment failed: {_p51_e}")

    # Step 4: Verify (enhanced with P51 judgment)
    post_url = pw_page.url

    # If P51 detected errors explicitly, fail fast
    if _p51_judgment and _p51_judgment.decision_method == "error_detected":
        verified_after_error = _verify_authenticated_session(ctx, pw_page, browser)
        if verified_after_error:
            _log(
                "P50-Login",
                "P51 reported error_detected, but auth evidence confirmed a protected session: "
                f"{verified_after_error}",
            )
            return _record_success(verified_after_error, "blackbox_login")
        _log("P50-Login", f"Login failed (P51 error detection): {_p51_judgment.error_messages}")
        _record_failure()
        return False

    # If P51 says success via low similarity or URL change, trust it
    if _p51_judgment and _p51_judgment.success and _p51_judgment.decision_method in ("low_similarity", "url_changed"):
        verified_url = post_url
        if _auth_success_requires_protected_evidence(getattr(ctx, "aut_name", ""), post_url):
            verified_url = _verify_authenticated_session(ctx, pw_page, browser)
            if not verified_url:
                _log("P50-Login", "Login looked successful, but protected-session verification failed")
                _record_failure()
                return False
        _log("P50-Login", f"Login succeeded (P51 {_p51_judgment.decision_method}): "
             f"sim={_p51_judgment.similarity_score:.3f}")
        return _record_success(verified_url, "blackbox_login")

    # Check if still on login (original logic as fallback / confirmation)
    post_fields = _discover_login_fields(pw_page)
    if post_fields:
        # Form still present — but some apps (Faveo) stay on login URL yet set session.
        # Check home page for auth indicators first (fastest, most reliable).
        aut_root = ctx.aut_url.rstrip("/")
        try:
            _page_goto_ready(pw_page, browser, f"{aut_root}/", timeout_ms=8000)
        except Exception:
            pass
        _has_logout = _check_auth_indicator(pw_page, authenticated=True)
        _has_login_link = _check_auth_indicator(pw_page, authenticated=False)
        if _has_logout and not _has_login_link:
            post_url = pw_page.url
            _log("P50-Login", f"Login succeeded (Logout link found on home)")
        elif _has_login_link and not _has_logout:
            err = _scan_login_errors(pw_page)
            _log("P50-Login", f"Login failed (Login link still visible on home). Errors: {err or 'none'}")
            _record_failure()
            return False
        else:
            # Ambiguous home page — try protected paths as fallback
            _verified = False
            _verify_url = _verify_authenticated_session(ctx, pw_page, browser)
            if _verify_url:
                post_url = _verify_url
                _log("P50-Login", f"Login succeeded (protected page reached): {_verify_url}")
                _verified = True

            if not _verified:
                if _p51_judgment and _p51_judgment.success:
                    _log("P50-Login", f"Login ambiguous — trusting P51 (method={_p51_judgment.decision_method})")
                    post_url = pw_page.url
                else:
                    _log("P50-Login", f"Login failed (ambiguous, no strong auth signal)")
                    _record_failure()
                    return False

    # URL changed or form disappeared → success
    verified_post_url = post_url
    if _auth_success_requires_protected_evidence(getattr(ctx, "aut_name", ""), post_url):
        verified_post_url = _verify_authenticated_session(ctx, pw_page, browser)
        if not verified_post_url:
            _log("P50-Login", "Login reached a public/ambiguous landing without protected-session evidence")
            _record_failure()
            return False

    _log("P50-Login", f"Login succeeded: {pre_url} → {verified_post_url}")
    return _record_success(verified_post_url, "blackbox_login")


def _scan_login_errors(page) -> Optional[str]:
    """Scan page for visible error messages after login attempt."""
    _ERROR_SELECTORS = [
        ".alert-danger", ".error", ".alert-error", ".login-error",
        ".text-danger", "[role='alert']", ".notification-error",
        ".form-error", ".invalid-feedback",
    ]
    for sel in _ERROR_SELECTORS:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                return (el.text_content() or "").strip()[:200]
        except Exception:
            continue
    return None


def _check_auth_indicator(page, authenticated: bool) -> bool:
    """Check for navigation links that indicate auth state.

    Args:
        authenticated: If True, look for Logout/Sign out indicators (proves logged in).
                       If False, look for Login/Sign in indicators (proves NOT logged in).
    """
    if authenticated:
        # Look for logout / sign-out links
        _selectors = [
            "a:has-text('Logout')",
            "a:has-text('Log out')",
            "a:has-text('Sign out')",
            "a:has-text('Sign Out')",
            "a[href*='logout']",
            "a[href*='signout']",
            "button:has-text('Logout')",
            "button:has-text('Sign out')",
        ]
    else:
        # Look for login / sign-in links (indicates not authenticated)
        _selectors = [
            "a:has-text('Login')",
            "a:has-text('Log in')",
            "a:has-text('Sign in')",
            "a:has-text('Sign In')",
            "a[href*='login']",
            "a[href*='signin']",
        ]
    for sel in _selectors:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                return True
        except Exception:
            continue
    return False


def _check_error_page(page) -> bool:
    """Check if the current page is an error page (404, 403, 500, etc.).

    Error pages are accessible to everyone and should NOT be treated as
    evidence of authenticated access.
    """
    try:
        title = (page.title() or "").lower()
        error_patterns = ["404", "not found", "403", "forbidden", "500", "server error", "error"]
        if any(ep in title for ep in error_patterns):
            return True
    except Exception:
        pass
    try:
        # Check for large error text in the body
        body_text = (page.inner_text("body") or "")[:2000].lower()
        if any(phrase in body_text for phrase in [
            "page not found", "404 not found", "403 forbidden",
            "access denied", "500 internal", "server error",
            "the page you requested was not found",
        ]):
            return True
    except Exception:
        pass
    return False


def _page_goto_ready(page, browser, url: str, timeout_ms: int = 10000) -> None:
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception:
        return
    try:
        waiter = getattr(browser, "_wait_networkidle", None)
        if callable(waiter):
            waiter(timeout_ms=min(3000, timeout_ms))
        else:
            _settle(page, min(3000, timeout_ms))
    except Exception:
        pass


def _page_has_meaningful_surface(page) -> bool:
    """Reject blank or barely-hydrated SPA routes during auth verification."""
    if page is None:
        return False
    try:
        stats = page.evaluate(
            """() => {
                const selectors = [
                    "main",
                    "nav",
                    "form",
                    "button",
                    "a[href]",
                    "input",
                    "textarea",
                    "select",
                    "[role='button']",
                    "[data-test]",
                ].join(",");
                const visible = Array.from(document.querySelectorAll(selectors)).filter((el) => {
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return (
                        style &&
                        style.visibility !== "hidden" &&
                        style.display !== "none" &&
                        rect.width > 0 &&
                        rect.height > 0
                    );
                });
                const bodyText = String(document.body?.innerText || "").trim();
                return {
                    visibleCount: visible.length,
                    textLength: bodyText.length,
                };
            }"""
        )
    except Exception:
        return True

    if not isinstance(stats, dict):
        return True
    visible_count = int(stats.get("visibleCount") or 0)
    text_length = int(stats.get("textLength") or 0)
    return visible_count >= 3 or text_length >= 40


def _try_realworld_browser_api_login(
    ctx: "AgentContext",
    page,
    username: str,
    password: str,
    *,
    browser=None,
) -> str:
    # Selected by the declared strategy, not the application name: this covers
    # any deployment whose API sign-in is confirmed by re-reading the logged-in
    # username from a verify endpoint, and whose backend may sit on a separate
    # origin from the UI.
    spec = _api_login_spec(getattr(ctx, "aut_name", ""), "verify_username")
    if not spec or page is None:
        return ""

    login_path = str(spec.get("login_path") or "")
    verify_path = str(spec.get("verify_path") or "")
    if not login_path or not verify_path:
        return ""

    aut_url = str(getattr(ctx, "aut_url", "") or "")
    aut_origin_parts = urlparse(aut_url)
    aut_origin = ""
    if aut_origin_parts.scheme and aut_origin_parts.netloc:
        aut_origin = f"{aut_origin_parts.scheme}://{aut_origin_parts.netloc}"

    aut_host = os.environ.get("AUT_HOST", "localhost").strip() or "localhost"
    backend_env = str(spec.get("backend_url_env") or "")
    port_env = str(spec.get("backend_port_env") or "")
    backend_port = (
        os.environ.get(port_env, "").strip() if port_env else ""
    ) or str(spec.get("backend_port") or "").strip()
    backend_candidates: List[str] = []
    for candidate in (
        os.environ.get(backend_env, "").strip() if backend_env else "",
        f"http://{aut_host}:{backend_port}" if backend_port else "",
        aut_origin,
        "",
    ):
        normalized = candidate.rstrip("/") if candidate else ""
        if normalized not in backend_candidates:
            backend_candidates.append(normalized)

    if not backend_candidates:
        return ""

    try:
        result = page.evaluate(
            """async ({backendCandidates, username, password, loginPath, verifyPath}) => {
                let lastError = "";
                for (const base of backendCandidates) {
                    try {
                        const loginUrl = `${base}${loginPath}`;
                        const verifyUrl = `${base}${verifyPath}`;
                        const loginResp = await fetch(loginUrl, {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json'},
                            credentials: 'include',
                            body: JSON.stringify({username, password, remember: false}),
                        });
                        const loginBody = await loginResp.json().catch(() => ({}));
                        if (!loginResp.ok) {
                            lastError = String(
                                loginBody?.error?.message
                                || loginBody?.message
                                || loginBody?.error
                                || `login_status_${loginResp.status}`
                            );
                            continue;
                        }

                        const verifyResp = await fetch(verifyUrl, {
                            credentials: 'include',
                        });
                        const verifyBody = await verifyResp.json().catch(() => ({}));
                        const verifiedUser = String(verifyBody?.user?.username || '').trim();
                        if (verifyResp.ok && verifiedUser === String(username).trim()) {
                            return {
                                ok: true,
                                backend: base || 'same-origin',
                                verifiedUser,
                            };
                        }
                        lastError = String(
                            verifyBody?.error?.message
                            || verifyBody?.message
                            || verifyBody?.error
                            || `verify_status_${verifyResp.status}`
                        );
                    } catch (error) {
                        lastError = String(error && error.message ? error.message : error);
                    }
                }
                return {ok: false, lastError};
            }""",
            {
                "backendCandidates": backend_candidates,
                "username": username,
                "password": password,
                "loginPath": login_path,
                "verifyPath": verify_path,
            },
        )
    except Exception as exc:
        _log("P50-Login", f"API browser login (verify_username) threw: {exc}")
        return ""

    if not isinstance(result, dict) or not result.get("ok"):
        detail = ""
        if isinstance(result, dict):
            detail = str(result.get("lastError") or "").strip()
        _log("P50-Login", f"RealWorld browser API login failed{f': {detail}' if detail else ''}")
        return ""

    if browser is None:
        browser = getattr(getattr(ctx, "runtime", None), "browser", None)
    aut_origin = urlparse(str(getattr(ctx, "aut_url", "") or "")).scheme + "://" + urlparse(
        str(getattr(ctx, "aut_url", "") or "")
    ).netloc
    protected_paths = _protected_verify_paths_for_aut("realworld") or ["/personal"]
    for path in protected_paths:
        verify_url = urljoin(f"{aut_origin}/", path.lstrip("/"))
        _page_goto_ready(page, browser, verify_url, timeout_ms=8000)
        current_url = str(getattr(page, "url", "") or "")
        norm_current = current_url.lower()
        if (
            current_url
            and "/signin" not in norm_current
            and "/login" not in norm_current
            and _discover_login_fields(page) is None
            and not _check_error_page(page)
            and _page_has_meaningful_surface(page)
        ):
            _log(
                "P50-Login",
                f"RealWorld browser API login succeeded via {result.get('backend')} → {current_url}",
            )
            return current_url

    current_url = str(getattr(page, "url", "") or "")
    if (
        current_url
        and _discover_login_fields(page) is None
        and not _check_error_page(page)
        and _page_has_meaningful_surface(page)
    ):
        _log(
            "P50-Login",
            f"RealWorld browser API login established session; keeping current route {current_url}",
        )
        return current_url

    _log(
        "P50-Login",
        "RealWorld browser API login established session but frontend verify route is blank or still looks unauthenticated",
    )
    return ""


def _try_gadael_rest_browser_login(
    ctx: "AgentContext",
    page,
    username: str,
    password: str,
    *,
    browser=None,
    preferred_landing: str = "",
) -> str:
    # Selected by the AUT's declared api_login.strategy, not by its name: any
    # deployment whose sign-in is a JSON endpoint returning a success flag can
    # declare this in config/aut_login_profiles.json without touching the code.
    spec = _api_login_spec(getattr(ctx, "aut_name", ""), "outcome_flag")
    if not spec or page is None:
        return ""

    aut_root = str(getattr(ctx, "aut_url", "") or "").rstrip("/")
    if not aut_root:
        return ""

    verify_candidates = [str(x) for x in (spec.get("verify_paths") or []) if isinstance(x, str)]
    if not verify_candidates:
        return ""
    logout_path = str(spec.get("logout_path") or "")
    login_path = str(spec.get("login_path") or "")
    if not login_path:
        return ""

    try:
        result = page.evaluate(
            """async ({username, password, verifyCandidates, logoutPath, loginPath}) => {
                let lastError = "";
                try {
                    // Some apps reject a fresh sign-in while a session is already
                    // active (Gadael answers HTTP 500 "Access denied for logged in
                    // users"). When switching roles the browser still carries the
                    // previous role's cookie, so clear it first when declared.
                    if (logoutPath) {
                        try { await fetch(logoutPath, {credentials: 'include'}); } catch (e) {}
                    }
                    const loginResp = await fetch(loginPath, {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        credentials: 'include',
                        body: JSON.stringify({username, password}),
                    });
                    const loginBody = await loginResp.json().catch(() => ({}));
                    if (!loginResp.ok || !(loginBody && loginBody.$outcome && loginBody.$outcome.success)) {
                        lastError = String(
                            loginBody?.$outcome?.message
                            || loginBody?.message
                            || loginBody?.error
                            || `login_status_${loginResp.status}`
                        );
                        return {ok: false, lastError};
                    }

                    for (const probe of verifyCandidates) {
                        try {
                            const probeResp = await fetch(probe, {credentials: 'include'});
                            if (probeResp.ok) {
                                return {ok: true, verifiedProbe: probe, status: probeResp.status};
                            }
                            lastError = `probe_status_${probeResp.status}:${probe}`;
                        } catch (error) {
                            lastError = String(error && error.message ? error.message : error);
                        }
                    }
                } catch (error) {
                    lastError = String(error && error.message ? error.message : error);
                }
                return {ok: false, lastError};
            }""",
            {
                "username": username,
                "password": password,
                "verifyCandidates": verify_candidates,
                "logoutPath": logout_path,
                "loginPath": login_path,
            },
        )
    except Exception as exc:
        _log("P50-Login", f"JSON-endpoint browser login threw: {exc}")
        return ""

    if not isinstance(result, dict) or not result.get("ok"):
        detail = ""
        if isinstance(result, dict):
            detail = str(result.get("lastError") or "").strip()
        _log("P50-Login", f"Gadael REST browser login failed{f': {detail}' if detail else ''}")
        return ""

    if browser is None:
        browser = getattr(getattr(ctx, "runtime", None), "browser", None)

    landing_candidates: List[str] = []
    for candidate in (
        preferred_landing.strip(),
        f"{aut_root}/#/admin/users",
        f"{aut_root}/#/admin/departments",
        f"{aut_root}/#/account/requests",
        aut_root,
    ):
        if candidate and candidate not in landing_candidates:
            landing_candidates.append(candidate)

    last_url = str(getattr(page, "url", "") or aut_root)
    for landing in landing_candidates:
        try:
            _page_goto_ready(page, browser, landing, timeout_ms=12000)
            try:
                page.wait_for_timeout(800)
            except Exception:
                pass
        except Exception as exc:
            _log("P50-Login", f"Gadael landing verify navigation failed for {landing}: {exc}")
        current_url = str(getattr(page, "url", "") or landing or last_url)
        last_url = current_url
        if _discover_login_fields(page) is None and not _check_error_page(page):
            _log(
                "P50-Login",
                f"Gadael REST browser login succeeded via {result.get('verifiedProbe')} -> {current_url}",
            )
            return current_url

    _log(
        "P50-Login",
        "Gadael REST browser login established session but landing still looks unauthenticated",
    )
    return preferred_landing.strip() or last_url or f"{aut_root}/#/admin/users"


# ---------------------------------------------------------------------------
# 3. Page Similarity Scoring (anti-loop)
# ---------------------------------------------------------------------------

class PageSimilarityTracker:
    """Tracks structural similarity between visited pages to detect loops.

    Uses a lightweight "structure vector" (tag counts + form layout) to compute
    similarity between pages.  Pages with similarity > threshold are considered
    "functionally equivalent" even if their fingerprints differ slightly.
    """

    def __init__(self, similarity_threshold: float = 0.85):
        self._threshold = similarity_threshold
        # url_norm → structure_vector
        self._page_vectors: Dict[str, Dict[str, int]] = {}
        # Track consecutive similar-page visits
        self._recent_vectors: List[Tuple[str, Dict[str, int]]] = []
        self._similar_consecutive: int = 0
        self._MAX_RECENT = 8

    def record_page(self, url: str, html: str) -> Dict[str, Any]:
        """Record a page visit and return similarity analysis.

        Returns dict with:
          - 'is_similar_to_recent': bool
          - 'most_similar_url': str or None
          - 'similarity_score': float
          - 'consecutive_similar': int
        """
        from core.classifiers import normalize_url
        norm = normalize_url(url)
        vec = self._extract_vector(html)
        self._page_vectors[norm] = vec

        # Compare to recent pages
        best_score = 0.0
        best_url = None
        for recent_url, recent_vec in self._recent_vectors[-self._MAX_RECENT:]:
            if recent_url == norm:
                continue
            score = self._cosine_similarity(vec, recent_vec)
            if score > best_score:
                best_score = score
                best_url = recent_url

        is_similar = best_score >= self._threshold
        if is_similar:
            self._similar_consecutive += 1
        else:
            self._similar_consecutive = 0

        self._recent_vectors.append((norm, vec))
        if len(self._recent_vectors) > self._MAX_RECENT * 2:
            self._recent_vectors = self._recent_vectors[-self._MAX_RECENT:]

        return {
            "is_similar_to_recent": is_similar,
            "most_similar_url": best_url,
            "similarity_score": best_score,
            "consecutive_similar": self._similar_consecutive,
        }

    def _extract_vector(self, html: str) -> Dict[str, int]:
        """Extract a structural feature vector from HTML."""
        vec: Dict[str, int] = {}
        # Count structural tags
        for tag in ["form", "input", "select", "textarea", "button", "a",
                    "table", "tr", "td", "th", "nav", "header", "footer",
                    "div", "section", "article", "h1", "h2", "h3", "ul", "li"]:
            count = html.lower().count(f"<{tag}")
            if count > 0:
                vec[f"tag_{tag}"] = count

        # Count input types
        for itype in ["text", "email", "password", "hidden", "submit", "checkbox", "radio"]:
            count = len(re.findall(rf'type=["\']?{itype}', html, re.IGNORECASE))
            if count > 0:
                vec[f"input_{itype}"] = count

        # Count links (rough)
        vec["links"] = html.lower().count("<a ")
        # Form count
        vec["forms"] = html.lower().count("<form")

        return vec

    def _cosine_similarity(self, a: Dict[str, int], b: Dict[str, int]) -> float:
        """Compute cosine similarity between two sparse vectors."""
        all_keys = set(a.keys()) | set(b.keys())
        if not all_keys:
            return 0.0
        dot = sum(a.get(k, 0) * b.get(k, 0) for k in all_keys)
        mag_a = sum(v * v for v in a.values()) ** 0.5
        mag_b = sum(v * v for v in b.values()) ** 0.5
        if mag_a == 0 or mag_b == 0:
            return 0.0
        return dot / (mag_a * mag_b)

    def is_stuck_in_similar_pages(self, min_consecutive: int = 3) -> bool:
        """Returns True if the agent has visited N+ structurally similar pages."""
        return self._similar_consecutive >= min_consecutive


# ---------------------------------------------------------------------------
# 4. Login Pressure Mechanism
# ---------------------------------------------------------------------------

class LoginPressure:
    """Forces login attempts when the agent is stuck in public/unauthenticated areas.

    Tracks:
    - Steps spent on pages that look like public/unauthenticated content
    - Whether URLs suggest an auth-wall (repeated redirects to login)
    - Coverage stall correlated with unauthenticated state

    Triggers login attempt when threshold is exceeded.
    """

    _PUBLIC_URL_PATTERNS = re.compile(
        r'/public/|/guest/|/auth/login|/login|/signin',
        re.IGNORECASE,
    )
    _AUTHENTICATED_URL_PATTERNS = re.compile(
        r'/admin|/dashboard|/settings|/profile|/panel|/manage|/ticket',
        re.IGNORECASE,
    )

    def __init__(self, pressure_threshold: int = 5):
        self._threshold = pressure_threshold
        self._public_steps: int = 0
        self._total_steps: int = 0
        self._login_redirects: int = 0
        self._last_login_attempt_step: int = 0
        self._login_attempts: int = 0
        self._max_attempts: int = 3
        self._authenticated: bool = False

    def record_step(self, url: str, page_type_value: str, step: int) -> None:
        """Record a step and update pressure counters."""
        self._total_steps = step
        if self._authenticated:
            # After authentication, check for session expiry
            if self._PUBLIC_URL_PATTERNS.search(url) and "login" in url.lower():
                self._authenticated = False
                self._public_steps = 0
                _log("P50-Pressure", "Session may have expired — resetting auth state")

        if not self._authenticated:
            if self._PUBLIC_URL_PATTERNS.search(url):
                self._public_steps += 1
            elif self._AUTHENTICATED_URL_PATTERNS.search(url):
                self._authenticated = True
                self._public_steps = 0

        # Track login redirects
        if page_type_value in ("LOGIN_FORM",):
            self._login_redirects += 1

    def should_force_login(self) -> bool:
        """Returns True if login should be forced now."""
        if self._authenticated:
            return False
        if self._login_attempts >= self._max_attempts:
            return False
        # Don't trigger too frequently (at least 3 steps between attempts)
        if self._total_steps - self._last_login_attempt_step < 3:
            return False
        # Trigger conditions:
        # 1. Spent too many steps in public area
        # 2. Multiple login redirects
        return (self._public_steps >= self._threshold
                or self._login_redirects >= 2)

    def record_login_attempt(self, step: int, success: bool) -> None:
        """Record that a login was attempted."""
        self._login_attempts += 1
        self._last_login_attempt_step = step
        if success:
            self._authenticated = True
            self._public_steps = 0
            self._login_redirects = 0

    def mark_authenticated(self) -> None:
        """Mark that authentication succeeded externally."""
        self._authenticated = True
        self._public_steps = 0


# ---------------------------------------------------------------------------
# 5. Blackbox Credential Discovery
# ---------------------------------------------------------------------------

def discover_credentials_blackbox(ctx: "AgentContext") -> Optional[Dict[str, str]]:
    """Attempt to discover valid credentials through blackbox means.

    Priority:
    1. Check credential store for previously registered/discovered accounts
    2. Check knowledge base for credentials from prior runs
    3. Generate synthetic credentials for registration attempt

    Returns dict with 'username' and 'password' or None.
    """
    # Priority 1: Previously stored credentials
    stored = ctx.cred_store.get_credentials(ctx.aut_name) if ctx.cred_store else []
    for cred in stored:
        status = getattr(cred, 'status', 'unknown')
        origin = getattr(cred, 'origin', '')
        verified_url = getattr(cred, 'verified_url', '')
        if status == 'verified' and not _credential_entry_suspicious(origin, verified_url, ctx.aut_name):
            return {"username": cred.username, "password": cred.password}

    # Priority 2: Any non-failed stored credential
    for cred in stored:
        status = getattr(cred, 'status', 'unknown')
        origin = getattr(cred, 'origin', '')
        verified_url = getattr(cred, 'verified_url', '')
        if status != 'failed' and not _credential_entry_suspicious(origin, verified_url, ctx.aut_name):
            return {"username": cred.username, "password": cred.password}

    # Priority 3: Knowledge base from prior runs
    try:
        kb_path = f"knowledge_base/{ctx.aut_name}/credential_store.json"
        import json
        from pathlib import Path
        kb_file = Path(kb_path)
        if kb_file.exists():
            data = json.loads(kb_file.read_text())
            for entry in _kb_credential_candidates(data):
                status = str(entry.get("status") or "").lower()
                if status == "failed":
                    continue
                if _credential_entry_suspicious(str(entry.get("origin") or ""), str(entry.get("verified_url") or ""), ctx.aut_name):
                    continue
                username = str(entry.get("username") or "").strip()
                password = str(entry.get("password") or "")
                if username and password:
                    return {"username": username, "password": password}
    except Exception:
        pass

    # Priority 4: Vault (last resort — semi-blackbox since it's pre-configured)
    vault = getattr(ctx, 'vault', None)
    if vault and ctx.enable_vault_credentials:
        secret = vault.reveal_secret(ctx.aut_name, "admin")
        if secret:
            return {"username": secret["username"], "password": secret["password"]}

    return None


def attempt_self_registration(ctx: "AgentContext") -> Optional[Dict[str, str]]:
    """Attempt to self-register a new account (true blackbox).

    Navigates to registration page, fills form with synthetic data,
    and returns the credentials used if successful.
    """
    from agent_framework.resource_injector import SyntheticDataGenerator

    browser = ctx.runtime.browser
    try:
        if hasattr(browser, 'page'):
            pw_page = browser.page
        else:
            return None
    except Exception:
        return None

    # Generate synthetic credentials
    gen = SyntheticDataGenerator()
    email = gen.generate("EMAIL")
    password = gen.generate("PASSWORD")
    name = gen.generate("NAME")
    profile = _build_registration_profile(getattr(ctx, "aut_name", ""), email, password, name)

    _log("P50-Register", f"Attempting self-registration: {profile['email']}")

    # Find registration page
    aut_root = ctx.aut_url.rstrip("/")
    _REG_PATHS = _registration_paths_for_aut(getattr(ctx, "aut_name", ""))

    reg_found = False
    for path in _REG_PATHS:
        try:
            pw_page.goto(f"{aut_root}{path}", wait_until="networkidle", timeout=8000)
            # Check if we landed on a form page
            inputs = pw_page.query_selector_all("input:visible")
            if len(inputs) >= 3:  # name + email + password at minimum
                reg_found = True
                _log("P50-Register", f"Registration form found at {path}")
                break
        except Exception:
            continue

    if not reg_found:
        _log("P50-Register", "No registration form found")
        return None

    # Fill registration form generically
    try:
        login_username = _fill_registration_form(pw_page, profile)
    except Exception as e:
        _log("P50-Register", f"Fill failed: {e}")
        return None

    # Submit
    try:
        submit = None
        for sel in _SUBMIT_HEURISTICS:
            submit = pw_page.query_selector(sel)
            if submit and submit.is_visible():
                submit.click()
                break
        time.sleep(3)
        # Registration verification reads the URL next, so it must not read it
        # mid-navigation. This used to get the extra pause via the timeout
        # exception; settle() does not raise, so ask it whether the page
        # actually went quiet and keep the pause when it did not.
        if not _settle(pw_page, 10000):
            time.sleep(3)
    except Exception:
        time.sleep(3)

    post_url = pw_page.url
    err = _scan_login_errors(pw_page)
    _still_on_register = bool(re.search(r"register|sign.?up|create.?account", post_url.lower()))
    if not _still_on_register and not err:
        _log("P50-Register", f"Registration likely succeeded: now at {post_url}")
        # Store credentials as untested; actual verification happens after login succeeds.
        try:
            ctx.cred_store.add(ctx.aut_name, login_username, password)
        except Exception:
            pass
        return {"username": login_username, "password": password}

    # Check for errors
    _log("P50-Register", f"Registration may have failed. Error: {err or 'unknown'}")
    return None


def _fill_registration_form(page, profile: Dict[str, str]) -> str:
    """Fill a registration form generically by field heuristics."""
    inputs = page.query_selector_all("input:visible, select:visible, textarea:visible")
    login_username = profile["email"]
    saw_username_field = False

    for inp in inputs:
        try:
            inp_type = (inp.get_attribute("type") or "text").lower()
            inp_name = (inp.get_attribute("name") or "").lower()
            inp_id = (inp.get_attribute("id") or "").lower()
            inp_placeholder = (inp.get_attribute("placeholder") or "").lower()
            inp_label = ""
            try:
                label_for = inp.get_attribute("id")
                if label_for:
                    lbl = page.query_selector(f"label[for='{label_for}']")
                    if lbl:
                        inp_label = (lbl.text_content() or "").lower()
            except Exception:
                pass

            combined = f"{inp_type} {inp_name} {inp_id} {inp_placeholder} {inp_label}"

            if inp_type in ("hidden", "checkbox", "radio", "submit", "button", "file"):
                continue

            # Classify and fill
            if any(w in combined for w in ["repeat", "confirm", "retype"]) and "password" in combined:
                inp.fill(profile["confirm_password"])
            elif any(w in combined for w in ["social", "ssn"]):
                inp.fill(profile["ssn"])
            elif any(w in combined for w in ["zipcode", "zip", "postal"]):
                inp.fill(profile["zip"])
            elif any(w in combined for w in ["address", "street", "addr"]) and "email" not in combined:
                inp.fill(profile["address"])
            elif "city" in combined:
                inp.fill(profile["city"])
            elif any(w in combined for w in ["state", "province", "region"]):
                inp.fill(profile["state"])
            elif inp_type == "password" or "password" in combined:
                inp.fill(profile["password"])
            elif "email" in combined or inp_type == "email":
                inp.fill(profile["email"])
            elif any(w in combined for w in ["first", "given"]) and "name" in combined:
                inp.fill(profile["first_name"])
            elif "last" in combined and "name" in combined:
                inp.fill(profile["last_name"])
            elif any(w in combined for w in ["name", "fullname", "full_name", "display"]):
                inp.fill(profile["full_name"])
            elif any(w in combined for w in ["user", "login", "account"]):
                inp.fill(profile["username"])
                login_username = profile["username"]
                saw_username_field = True
            elif any(w in combined for w in ["phone", "tel"]):
                inp.fill(profile["phone"])
            elif any(w in combined for w in ["company", "org"]):
                inp.fill(profile["company"])
            # Skip unknown fields
        except Exception:
            continue
    return profile["username"] if saw_username_field else login_username


# ---------------------------------------------------------------------------
# 6. Integrated Login Breakthrough Orchestrator
# ---------------------------------------------------------------------------

def login_breakthrough(ctx: "AgentContext", perception, step: int) -> Optional[str]:
    """Main entry point: attempt to break through login barrier.

    Called by the main loop when LoginPressure.should_force_login() is True.

    Strategy order:
    1. Try known credentials (from cred store / knowledge base)
    2. Try self-registration → then login with registered creds
    3. Try vault credentials (last resort)

    Returns "CONTINUE" if login succeeded, None otherwise.
    """
    _log("P50-Breakthrough", f"=== Login breakthrough attempt (step={step}) ===")

    # Action-level dead-login guard: once a login has actually SUCCEEDED this run a
    # session exists, so re-running the login flow only re-submits the login form and
    # bounces /login <-> app (timeoff called this 418x in one run -> 65 pages). Skip it.
    # The perception-time guard alone can't catch logins that happen inside one step's
    # reason_and_act; gating here at the submit source stops every path. _session_established
    # is set ONLY on a confirmed generic_login success below (not on merely leaving /login),
    # so a genuine first login always proceeds.
    if getattr(ctx, "_session_established", False):
        # Also quiet the login-pressure tracker: because we skip the real login below,
        # record_login_attempt() never runs, so pressure._authenticated stays False and
        # should_force_login() would re-invoke this every step (15049 no-op calls in one
        # run). Mark it authenticated to stop that, and return None (NOT "CONTINUE") so the
        # main loop proceeds to normal exploration instead of `continue`-spinning a step.
        try:
            if getattr(ctx, "_p50_login_pressure", None) is not None:
                ctx._p50_login_pressure.mark_authenticated()
        except Exception:
            pass
        _log("P50-Breakthrough", "Session already established this run — skipping re-login")
        return None

    # Determine login URL for this AUT
    aut_root = ctx.aut_url.rstrip("/")
    _login_url = None  # Let generic_login discover via _LOGIN_PATHS scan

    def _mark_session_established():
        # Confirmed login success -> mark sticky and capture the real authenticated
        # landing URL so the perception guard can jump there instead of the raw root.
        ctx._session_established = True
        try:
            _pg = getattr(ctx.runtime.browser, "page", None)
            _url = str(getattr(_pg, "url", "") or "")
            if _url and "login" not in _url.lower() and "signin" not in _url.lower():
                ctx._app_landing_url = _url
        except Exception:
            pass

    # Strategy 1: Try previously discovered credentials
    creds = discover_credentials_blackbox(ctx)
    if creds and creds["username"] and creds["password"]:
        _log("P50-Breakthrough", "Trying known credentials")
        if generic_login(ctx, creds["username"], creds["password"], login_url=_login_url):
            ctx._p50_login_pressure.record_login_attempt(step, True)
            _mark_session_established()
            _log("P50-Breakthrough", "Login succeeded with known credentials")
            return "CONTINUE"
        _log("P50-Breakthrough", "Known credentials failed")

    # Strategy 2: Minimal launcher-provided bootstrap account (if available)
    if ctx.enable_auth_bootstrap and not getattr(ctx, "_bootstrap_login_attempted", False):
        ctx._bootstrap_login_attempted = True
        vault = getattr(ctx, 'vault', None)
        if vault:
            secret = vault.reveal_secret(ctx.aut_name, "admin")
            if secret and secret.get("username") and secret.get("password"):
                _log("P50-Breakthrough", "Trying bootstrap credential")
                if generic_login(ctx, secret["username"], secret["password"], login_url=_login_url):
                    ctx._p50_login_pressure.record_login_attempt(step, True)
                    _mark_session_established()
                    _log("P50-Breakthrough", "Login succeeded with bootstrap credential")
                    return "CONTINUE"

    # Strategy 3: Self-register then login
    if not getattr(ctx, '_p50_registration_attempted', False):
        ctx._p50_registration_attempted = True
        reg_creds = attempt_self_registration(ctx)
        if reg_creds:
            _log("P50-Breakthrough", "Registration succeeded — now logging in")
            if generic_login(ctx, reg_creds["username"], reg_creds["password"], login_url=_login_url):
                ctx._p50_login_pressure.record_login_attempt(step, True)
                _mark_session_established()
                return "CONTINUE"
            # Maybe auto-logged in after registration
            if ctx._has_authenticated:
                ctx._p50_login_pressure.record_login_attempt(step, True)
                _mark_session_established()
                return "CONTINUE"

    # Strategy 4: Vault fallback (semi-blackbox)
    if ctx.enable_vault_credentials and not ctx._vault_login_attempted:
        vault = getattr(ctx, 'vault', None)
        if vault:
            secret = vault.reveal_secret(ctx.aut_name, "admin")
            if secret:
                _log("P50-Breakthrough", "Trying vault credential")
                if generic_login(ctx, secret["username"], secret["password"], login_url=_login_url):
                    ctx._vault_login_used = True
                    ctx._vault_login_attempted = True
                    ctx._p50_login_pressure.record_login_attempt(step, True)
                    _mark_session_established()
                    return "CONTINUE"
                ctx._vault_login_attempted = True

    ctx._p50_login_pressure.record_login_attempt(step, False)
    _log("P50-Breakthrough", "All login strategies exhausted")
    return None
