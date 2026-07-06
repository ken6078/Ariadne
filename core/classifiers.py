"""Pure classification / normalization functions and constants.

No dependencies on AgentContext, browser, or runtime — pure logic only.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent_framework.page_perception import Perception

from agent_framework import CRUDIntent


# ── CRUD Regex Patterns ──────────────────────────────────────────────

_CREATE_PATTERNS = re.compile(
    r'\b(add|create|new|register|insert|book|import|invite|enroll|compose|upload)\b',
    re.IGNORECASE,
)
_READ_PATTERNS = re.compile(
    r'\b(view|show|list|details|report|export|download|search|filter|print|preview|display)\b',
    re.IGNORECASE,
)
_UPDATE_PATTERNS = re.compile(
    r'\b(edit|update|save|modify|change|rename|configure|settings|toggle|enable|disable|adjust)\b',
    re.IGNORECASE,
)
_DELETE_PATTERNS = re.compile(
    r'\b(delete|remove|cancel|revoke|destroy|clear|reset|unsubscribe|deactivate|archive)\b',
    re.IGNORECASE,
)

# Idle-strategy element priority — CRUD action patterns
_CRUD_ACTION_PATTERNS = re.compile(
    r'\b(add|create|new|delete|remove|edit|update|save|import|export|'
    r'approve|reject|cancel|revoke|book|submit|send|reset|regenerate|backup)\b',
    re.IGNORECASE,
)


def classify_crud_intent(text: str, tag: str = "", url_context: str = "") -> str:
    """Classify an element's CRUD intent from visible text, tag, and URL.

    Returns a CRUDIntent value string.
    """
    combined = f"{text} {url_context}"
    if _DELETE_PATTERNS.search(combined):
        return CRUDIntent.DELETE
    if _CREATE_PATTERNS.search(combined):
        return CRUDIntent.CREATE
    if _UPDATE_PATTERNS.search(combined):
        return CRUDIntent.UPDATE
    if _READ_PATTERNS.search(combined):
        return CRUDIntent.READ
    if tag == "a":
        return CRUDIntent.READ
    return CRUDIntent.UNKNOWN


# ── Link / Element Skip Patterns ─────────────────────────────────────

_SKIP_LINK_PATTERNS = {
    "logout", "signout", "sign-out", "log-out", "sign_out", "log_out",
    # PhpDebugBar / Symfony debug toolbar
    "phpdebugbar", "sf-dump", "sf-toolbar", "debug-bar", "debugbar",
}
_SKIP_ELEMENT_PATTERNS = {
    "logout", "signout", "sign-out", "log-out", "sign_out", "log_out",
    # PhpDebugBar / Symfony debug toolbar — noise elements that waste time
    "phpdebugbar", "sf-dump", "sf-toolbar", "debug-bar", "debugbar",
}

# A navigation target that destroys the session. The token skip-lists above match
# element TEXT/selector, which misses logout links whose target is a query param
# (agilefant "login.jsp?logout=1") or whose text is space-separated ("Log out").
# Matching the TARGET URL here stops the agent from self-logging-out into endless
# re-auth loops. Deliberately does NOT match "login" (needed for auth).
_LOGOUT_URL_RE = re.compile(
    r"(?:^|[/?&#._=-])(?:logout|logoff|signout|sign-?out|log-?out|log-?off|"
    r"j_spring_security_logout)(?:[/?&#=._-]|$)",
    re.IGNORECASE,
)


def is_logout_url(url: str) -> bool:
    """True if navigating to ``url`` would log the session out (path, query-param,
    or framework logout endpoint). Generalizes the path-only logout checks."""
    return bool(_LOGOUT_URL_RE.search(str(url or "")))

# ── URL Normalization ────────────────────────────────────────────────

_NOISE_QUERY_PARAMS = frozenset({
    "date", "page", "year", "month", "day",
    "start_date", "end_date", "sort", "order", "t", "_",
    # Server session tokens: identify a session, not a distinct page. Keeping them
    # explodes the graph into per-session duplicates and, worse, lets the agent
    # navigate to a stale-session URL (parabank/JSP ";jsessionid=" rewriting) which
    # lands on an unauthenticated page → endless "session expired" re-auth loops.
    "jsessionid", "sessionid", "phpsessid", "cfid", "cftoken",
})

# Path matrix-parameter session tokens, e.g. ".../index.htm;jsessionid=ABC123".
_SESSION_MATRIX_RE = re.compile(
    r";(?:jsessionid|sessionid|phpsessid|aspsessionid[a-z0-9]*|cfid|cftoken)=[^/?#;]*",
    re.IGNORECASE,
)


def normalize_url(url: str) -> str:
    """Normalize URL for dedup while preserving client-side application routes.

    Ordinary fragments identify an anchor on an existing document and are
    discarded.  Hash-router paths such as ``#/login`` or ``#!/settings`` are
    distinct navigable states for single-page applications and must remain in
    the frontier.
    """
    import html as _html_mod
    from urllib.parse import parse_qs, urlencode

    if not isinstance(url, str):
        url = str(url or "")
    url = _html_mod.unescape(url)
    # Drop path matrix-parameter session tokens (";jsessionid=..." etc.) so a page
    # collapses to a single node regardless of the per-visit session id.
    url = _SESSION_MATRIX_RE.sub("", url)
    base_url, separator, fragment = url.partition("#")
    spa_fragment = ""
    if separator and (fragment.startswith("/") or fragment.startswith("!/")):
        spa_fragment = f"#{fragment.rstrip('/') or '/'}"

    base_url = base_url.rstrip("/")
    if "?" not in base_url:
        return f"{base_url}{spa_fragment}"
    base, qs = base_url.split("?", 1)
    base = base.rstrip("/")
    params = parse_qs(qs, keep_blank_values=True)
    filtered = {}
    for k, values in params.items():
        if k.lower() in _NOISE_QUERY_PARAMS:
            continue
        cleaned = [v for v in values if str(v).strip() != ""]
        if cleaned:
            filtered[k] = cleaned
    if not filtered:
        return f"{base}{spa_fragment}"
    return f"{base}?{urlencode(filtered, doseq=True)}{spa_fragment}"


# ── Form Fingerprint ────────────────────────────────────────────────

def form_fingerprint(p: "Perception") -> str:
    """Create a fingerprint of the form fields on the current page.

    Allows the agent to distinguish multiple distinct forms at the same URL.
    Returns a stable string like ``'ACCOUNT|END_DATE|NAME|PASSWORD'``.
    """
    roles = sorted({
        ff.semantic_role for ff in p.form_fields
        if ff.field_type not in ("button", "submit", "hidden", "checkbox", "radio")
        and ff.semantic_role != "UNKNOWN"
    })
    return "|".join(roles) if roles else "EMPTY"


# ── Success Phrases ──────────────────────────────────────────────────

_SUCCESS_PHRASES = [
    "settings were saved", "welcome back", "successfully", "saved successfully",
    "has been created", "has been updated", "has been deleted",
    "logged in", "signed in", "thank you",
]

# ── Save Button Patterns ─────────────────────────────────────────────

_SAVE_BUTTON_SELECTORS = (
    "button[type='submit']",
    "input[type='submit']",
)

_SAVE_BUTTON_TEXT_PATTERNS = re.compile(
    r'\b(save|submit|apply|confirm|update)\b', re.IGNORECASE,
)


# ── 4-Tier Action/Link Priority ──────────────────────────────────────
# Tier 1: Read / Navigation (harmless)
# Tier 2: Create / Non-destructive (register, add, search)
# Tier 3: Login / Session transition (deferred until T1+T2 empty)
# Tier 4: Update / Delete (destructive — handled by P7 deferred)

_LOGIN_LINK_PATTERNS = re.compile(
    r'\b(login|log[\s_.-]?in|signin|sign[\s_.-]?in|authenticate)\b',
    re.IGNORECASE,
)
_REGISTER_LINK_PATTERNS_T2 = re.compile(
    r'\b(register|sign[\s_.-]?up|create[\s_.-]?account|join|get[\s_.-]?started'
    r'|new[\s_.-]?user|enrol|enroll)\b',
    re.IGNORECASE,
)


def classify_link_tier(text: str, href: str = "") -> int:
    """Classify a link/element into a 4-tier priority for BFS ordering.

    Returns 1–4 where lower = higher priority (explored first).
    """
    combined = f"{text} {href}".lower()
    # Tier 3: Login / session transition
    if _LOGIN_LINK_PATTERNS.search(combined):
        return 3
    # Tier 4: Destructive actions
    if _DELETE_PATTERNS.search(combined):
        return 4
    # Tier 2: Create / register / search (non-destructive but state-changing)
    if _REGISTER_LINK_PATTERNS_T2.search(combined):
        return 2
    if _CREATE_PATTERNS.search(combined):
        return 2
    # Everything else is Tier 1 (read/navigation)
    return 1
