"""Form filling, submission, P40 multi-section, P42 file upload."""
from __future__ import annotations

import datetime as _dt
import os
import re
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from core.logging import _log, _think
from core.classifiers import (
    normalize_url as _normalize_url,
)
from core.overlay import (
    detect_form_sections as _detect_form_sections_raw,
    dismiss_overlays as _dismiss_overlays,
)
from agent_framework import (
    ActionCommand, CredentialStore, DirectedGraph, FormField, PageType,
    FuzzyMatcher, Perception, Resource, ResourcePool,
    SemanticResourceViewport,
)
from agent_framework.resource_injector import (
    GenericResourceInjector, InjectedValue, ResourcePoolProvider,
    SyntheticDataGenerator, canonicalize_semantic_role,
)
from core.browser_driver import DiffVerdict, _VALIDATION_ERROR_PATTERNS
from core.component_memory import (
    build_component_signature,
    normalize_recipe_type,
)
from core.input_strategy import (
    InputStrategyManager, FieldMetadata,
    extract_field_metadata, distinguish_same_role_fields,
)
from core.llm_service import LLMFormService
from core.page_settle import settle as _settle

if TYPE_CHECKING:
    from main import AgentContext


def _filter_visible_form_fields(page: Any, fields: List[FormField]) -> List[FormField]:
    """Keep only fields that are visible in the live DOM.

    `_fill_form_fields()` re-perceives the page from raw HTML, which can
    re-introduce hidden fields that the main loop already filtered out.
    That is especially harmful on apps that keep login and signup forms in
    the DOM at the same time behind CSS toggles.
    """
    if not fields or page is None:
        return fields

    selectors = [ff.selector for ff in fields]
    try:
        visible_flags = page.evaluate("""(selectors) => {
            return selectors.map(sel => {
                try {
                    const el = document.querySelector(sel);
                    if (!el) return false;
                    if (el.offsetParent === null && el.type !== 'hidden') return false;
                    const rect = el.getBoundingClientRect();
                    return rect.width > 0 && rect.height > 0;
                } catch {
                    return false;
                }
            });
        }""", selectors)
    except Exception:
        return fields

    return [
        ff for ff, vis in zip(fields, visible_flags)
        if vis or ff.field_type in ("button", "submit")
    ]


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


def _builtin_recipe_for_field(ff: FormField) -> str:
    if getattr(ff, "code_editor", "") == "ace":
        return "code_editor_ace"
    if getattr(ff, "code_editor", "") == "codemirror":
        return "code_editor_codemirror"
    if ff.field_type == "select":
        return "native_select"
    return "native_fill"


def _should_infer_interaction_recipe(ff: FormField, fm: Optional[FieldMetadata]) -> bool:
    if getattr(ff, "code_editor", "") or ff.field_type == "select":
        return False
    if ff.field_type not in ("text", "search", "textarea", "url", "tel"):
        return False
    signals = " ".join([
        ff.selector,
        ff.name,
        ff.placeholder,
        ff.label,
        getattr(fm, "context_text", "") if fm else "",
    ]).lower()
    trigger_words = (
        "tag", "tags", "chip", "chips", "token", "tokens",
        "press enter", "hit enter", "add item", "comma separated",
        "topic", "topics", "keyword", "keywords", "slug",
    )
    if any(word in signals for word in trigger_words):
        return True
    return ff.semantic_role == "UNKNOWN"


def _is_page_wide_validation_message(text: str) -> bool:
    """Return True for dependency/global messages that should not bind to one field."""
    low = (text or "").lower()
    if not low:
        return False
    page_wide_markers = (
        "manager must confirm",
        "approval step",
        "duplicate key",
        "mongoerror",
        "already exists",
        "already in use",
        "permission",
        "not authorized",
        "access denied",
        # Cross-field / business-dependency messages: they describe a requirement
        # on ANOTHER resource (pick an existing account, transfer funds), not the
        # current field's own format — binding them to a field (esp. a <select>)
        # produces an unsatisfiable constraint that loops SubmitBlock forever
        # (parabank openaccount "A minimum of $100 must be deposited... choose an
        # existing account to transfer funds into").
        "choose an existing",
        "select an existing",
        "transfer funds into",
    )
    return any(marker in low for marker in page_wide_markers)


def _looks_like_identity_reference_field(ff: FormField) -> bool:
    role = canonicalize_semantic_role(getattr(ff, "semantic_role", ""))
    if role in {"ACCOUNT", "USERNAME", "EMAIL"}:
        return True
    signals = " ".join([
        getattr(ff, "selector", "") or "",
        getattr(ff, "name", "") or "",
        getattr(ff, "placeholder", "") or "",
        getattr(ff, "label", "") or "",
        getattr(ff, "label_text", "") or "",
    ]).lower()
    markers = (
        "employee",
        "user",
        "username",
        "account",
        "member",
        "staff",
        "owner",
        "manager",
        "assignee",
    )
    return any(marker in signals for marker in markers)


def _pick_meaningful_select_value(
    ff: FormField,
    proposed_value: str,
) -> str:
    options = [
        str(opt).strip()
        for opt in (getattr(ff, "options", None) or [])
        if str(opt).strip()
    ]
    if not options:
        return proposed_value

    if proposed_value:
        for opt in options:
            if opt == proposed_value or opt.lower() == proposed_value.lower():
                return opt

    def _is_placeholder(opt: str) -> bool:
        low = opt.lower().strip().strip("-–—*").strip()
        return (
            low in {"", "select", "choose", "please select", "all", "none", "n/a", "na", "any", "0"}
            or low.startswith("select")
            or low.startswith("choose")
            or low.startswith("please ")
            or low.startswith("all ")
            or low.startswith("-- ")
        )

    viable = [opt for opt in options if not _is_placeholder(opt)] or options

    if _looks_like_identity_reference_field(ff):
        numeric = [opt for opt in viable if re.fullmatch(r"\d+", opt)]
        if numeric:
            return numeric[0]

    return viable[0]


# Amount/money-like numeric fields reject tiny defaults ("1") via server-side
# minimums (e.g. parabank "A minimum of $100.00 must be deposited"). Give those a
# sensible positive default so the real transaction handler actually runs; keep
# "1" for plain quantity/count fields.
_AMOUNT_FIELD_RE = re.compile(
    r"amount|deposit|balance|price|money|total|payment|\bpay\b|fund|salary|cost|"
    r"\bfee\b|\bsum\b|budget|credit|debit|transfer",
    re.IGNORECASE,
)


def _rule_based_number_value(ff: FormField) -> str:
    haystack = " ".join(
        str(getattr(ff, attr, "") or "")
        for attr in ("semantic_role", "name", "label", "placeholder", "selector")
    )
    return "100" if _AMOUNT_FIELD_RE.search(haystack) else "1"


def _rule_based_select_value(ff: FormField) -> str:
    """Pick a real, non-placeholder <option> so required selects aren't left empty."""
    return _pick_meaningful_select_value(ff, "")


# ── Concept-keyed field-value memory + confirm/verify mirroring ──────────────
# A "database-like" per-run store of known-good field values keyed by a normalized
# concept (semantic tokens from name/label/placeholder). It (a) mirrors a
# confirm/verify field onto its base field ("Verify Account" == "Account",
# "Confirm Password" == "Password") so those forms stop failing the match check,
# and (b) reuses a higher-confidence value for a later similar field. Single-run
# in-memory; dumped to logs/field_value_store.json for inspection.
_CONFIRM_TOKEN_RE = re.compile(
    r"(?:confirm(?:ation)?|verify|verification|repeat|re-?enter|re-?type|retype|reenter|again)",
    re.IGNORECASE,
)
_CONCEPT_STOPWORDS = frozenset({
    "input", "field", "the", "your", "please", "enter", "new", "txt", "form",
    "value", "box", "text", "type", "here",
})
# Confidence ranking so the store keeps the best value for a concept and only
# overrides a weaker one on reuse.
_FIELD_SOURCE_RANK = {
    # eq_rotate is a DELIBERATE partition probe (diversity/boundary value) — it must
    # outrank stored repair values or the later store-reuse pass silently reverts the
    # rotation to a known-good value and the campaign never leaves the happy path.
    "vault": 4, "confirm_mirror": 4, "eq_rotate": 4, "select_option": 3,
    "llm": 3, "resource_reuse": 3, "strategy": 2, "store_reuse": 2,
    "type_fallback": 1, "unknown_fallback": 1, "number_floor": 1, "synthetic": 1,
}


def _field_concept(ff: FormField, *, strip_confirm: bool = False) -> str:
    raw = " ".join(
        str(getattr(ff, a, "") or "") for a in ("name", "label", "placeholder", "selector")
    ).lower()
    if strip_confirm:
        raw = _CONFIRM_TOKEN_RE.sub(" ", raw)
    toks = [t for t in re.findall(r"[a-z]{2,}", raw) if t not in _CONCEPT_STOPWORDS]
    return ".".join(sorted(set(toks)))


def _confirm_mirror_lookup(base_concept: str, filled_by_concept: Dict[str, str]) -> Optional[str]:
    """Value of the base field a confirm field should mirror. Exact concept match
    first, then PREFIX match on a core token — a confirm field's stripped core token
    ('account' from verifyAccount) is often a prefix of the base field's camelCase/
    compound concept token ('accountnumber' from payee.accountNumber), which exact
    equality misses. Prefix (not substring) avoids mirroring the wrong account:
    'accountnumber' startswith 'account' ✓ but 'fromaccountid' does not."""
    if base_concept in filled_by_concept:
        return filled_by_concept[base_concept]
    core = [t for t in base_concept.split(".") if len(t) >= 4]
    if not core:
        return None
    best, best_score, tie = None, 0, False
    for concept_str, val in filled_by_concept.items():
        toks = concept_str.split(".")
        score = sum(len(c) for c in core for t in toks if t == c or t.startswith(c))
        if score > best_score:
            best, best_score, tie = val, score, False
        elif score == best_score and score > 0 and val != best:
            tie = True
    # Ambiguous (two different base fields match equally) → don't guess.
    return None if tie else best


def _is_confirm_field(ff: FormField) -> bool:
    hay = " ".join(str(getattr(ff, a, "") or "") for a in ("name", "label", "placeholder"))
    return bool(_CONFIRM_TOKEN_RE.search(hay))


def _boundary_probe_values(error_texts: List[str]) -> List[str]:
    """Dynamic ISP refinement: the app's own validation messages NAME the partition
    boundaries ('A minimum of $100' → the interesting inputs are 99 and 100; 'between
    X and Y' → X-1 and Y+1). Extract every number mentioned in the current errors and
    probe just below / at / just above each — no guessing, no per-AUT tables."""
    seen: List[str] = []
    for text in error_texts or []:
        for tok in re.findall(r"\d+(?:\.\d+)?", str(text or ""))[:4]:
            try:
                n = float(tok)
            except ValueError:
                continue
            is_int = "." not in tok
            for probe in ((n - 1), n, (n + 1)):
                v = str(int(probe)) if is_int else f"{probe:g}"
                if v not in seen:
                    seen.append(v)
    return seen[:6]   # bound fan-out


def _number_equivalence_classes(
    ff: FormField,
    rich: bool = False,
    error_texts: Optional[List[str]] = None,
    html_type: str = "",
) -> List[str]:
    """Ordered equivalence-class values for a numeric field: valid first (happy path
    = big coverage), then variations that exercise other validation branches. Used on
    form re-attempts (input fuzzing / boundary-value analysis, coverage-guided).

    rich=True (active input-diversity campaign only — normal retries keep the stable
    3-class baseline): full ISP for the field. Boundary values extracted from the live
    error messages come first (most informative — the app told us where the branch is),
    then sign/zero/precision classes, then a type-violation probe ('abc' → server-side
    parse/exception branch) for legacy text-typed inputs only (a real <input type=number>
    would swallow it client-side and waste the round)."""
    base = _rule_based_number_value(ff)  # "100" for amount-like, else "1"
    hay = " ".join(
        str(getattr(ff, a, "") or "")
        for a in ("semantic_role", "name", "label", "placeholder", "selector")
    )
    is_amount = bool(_AMOUNT_FIELD_RE.search(hay))
    if not rich:
        # valid → excessive (limit / insufficient-funds branch) → tiny (below-minimum branch)
        return [base, "1000000", "1"] if is_amount else [base]
    classes = [base]
    classes += [b for b in _boundary_probe_values(error_texts or []) if b not in classes]
    for v in (["1000000", "0", "-1", "0.01", "1"] if is_amount else ["0", "-1"]):
        if v not in classes:
            classes.append(v)
    if (html_type or "").lower() not in ("number", "range") and "abc" not in classes:
        classes.append("abc")
    return classes


# ── Cross-form real resource-ID reuse (resource dependency, rule-based) ──────
# Forms that reference an *existing* resource (parabank transfer/billpay from/to
# account, an owner/assignee id, a payee account #) reject synthetic values with
# "account not found". A <select> for the reference already exposes the real ids
# as options; a free-text reference field does not. We harvest the real ids we
# actually used (identity <select> option / vault) into a per-run pool keyed by
# the reference's semantic role, then feed them into later identity text fields
# instead of a synthetic "test". Generalizes to any app with foreign-key-like
# fields; no LLM, no per-AUT hardcoding. Kill switch: RESOURCE_ID_REUSE=0.
_SYNTHETIC_FILL_VALUES = frozenset({
    "", "test", "test note", "test@example.com", "1", "0", "n/a", "na",
})
# Sources whose value is a real backend id (not synthetic): don't override these,
# and harvest from them into the resource pool.
_TRUSTED_REAL_SOURCES = frozenset({
    "vault", "llm", "select_option", "confirm_mirror", "resource_reuse",
})
# Foreign-key / reference terminal tokens: the field POINTS AT an existing resource
# (parabank fromAccountId/toAccountId, a payee account, an owner/assignee id). These
# are matched against the field's TERMINAL token only (last path segment) — so object
# ATTRIBUTE fields that merely share an object namespace ("customer.firstName",
# "customer.address.city", "customer.username") are NOT mistaken for references and
# never draw from / pollute the pool. This was the 2139-run regression.
_REFERENCE_TERMINAL_TOKENS = ("payee", "owner", "assignee", "assignedto", "recipient")


def _terminal_token(ff: FormField) -> str:
    raw = (getattr(ff, "name", "") or "") or (getattr(ff, "selector", "") or "")
    segs = [s for s in re.split(r"[.\[\]_/\s>#()-]+", raw.strip()) if s]
    return segs[-1].lower() if segs else ""


def _identity_role_key(ff: FormField) -> Optional[str]:
    """Bucket a *reference* field (a foreign key to an existing resource) into a
    stable role key so a <select> exposing real ids and a later text field that
    consumes one share a pool (parabank fromAccountId select → billpay payee account
    text). Keyed off the TERMINAL token, so object-attribute fields under a shared
    namespace (customer.firstName / customer.username) return None and are left alone."""
    term = _terminal_token(ff)
    if "account" in term or term in ("acct", "acctid"):
        return "ACCOUNT"
    for tok in _REFERENCE_TERMINAL_TOKENS:
        if term == tok or term.endswith(tok):
            return tok.upper()
    return None


def _is_real_resource_id(value: str) -> bool:
    """A value worth harvesting as a real backend id: non-synthetic, contains a digit,
    and has no whitespace (an id token like 13455 / ACC-1023 / a@b.com) — this rejects
    free-text attributes that slipped through role bucketing (Springfield, John,
    '123 Elm St')."""
    v = str(value or "").strip()
    if not v or v.lower() in _SYNTHETIC_FILL_VALUES or len(v) < 3:
        return False
    if re.search(r"\s", v):
        return False
    return bool(re.search(r"\d", v)) or "@" in v


def _resource_pool_add(ctx: AgentContext, key: Optional[str], value: str,
                       *, validate: bool = True) -> None:
    if not key:
        return
    if validate and not _is_real_resource_id(value):
        return
    pool = getattr(ctx, "_resource_id_pool", None)
    if not isinstance(pool, dict):
        ctx._resource_id_pool = pool = {}
    bucket = pool.setdefault(key, [])
    v = str(value).strip()
    if v in bucket:
        bucket.remove(v)
    bucket.insert(0, v)          # most-recently-seen first
    del bucket[8:]               # cap per role


def _resource_pool_get(ctx: AgentContext, key: Optional[str], exclude: str = "") -> Optional[str]:
    if not key:
        return None
    pool = getattr(ctx, "_resource_id_pool", None)
    if not isinstance(pool, dict):
        return None
    for v in pool.get(key, []):
        if v and v != str(exclude):
            return v
    return None


# ── Rule-based real-domain-id harvester (feeds the Phase 2 LLM matcher) ──────
# Domain objects are referenced by a "<noun>Id" convention (storyId=42,
# project_id=7, /backlogItem/12). The "Id" suffix is a *universal* identifier
# signal — unlike open-ended domain nouns, it generalizes without a marker table.
# We scrape these real ids from navigational URLs (page URL + href/action query
# strings) into the resource pool keyed by the noun (STORY, PROJECT…). This is the
# HARVEST half only: matching a pooled id to a generic reference field (agilefant
# #objectIdInput) is left to the Phase 2 LLM escalation, which already receives the
# pool. Rules can't know which type a generic field wants — that needs the page
# context, so we deliberately don't guess it here. Kill switch: RESOURCE_ID_REUSE=0.
_ID_PARAM_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9]{1,30}?)[_-]?[Ii][Dd]\s*[:=]\s*([A-Za-z0-9._-]{1,40})")
_ID_PATH_RE = re.compile(r"/([A-Za-z]{3,30})/(\d{1,18})(?=[/?#]|$)")
# Restrict HTML scraping to navigational contexts so CSS/JS "…id:" noise is ignored.
_URLISH_RE = re.compile(
    r"""(?:href|action|src|data-url|url)\s*=\s*["']([^"'<> ]+)["']|(\?[^\s"'<>]+)""",
    re.I,
)
# UI/session/framework nouns that are not domain objects.
_ID_REF_STOP_NOUNS = frozenset({
    "session", "jsession", "phpsess", "aspsession", "csrf", "cf", "cs", "gu", "uu",
    "tab", "row", "grid", "node", "tree", "panel", "div", "dom", "el", "page",
    "form", "field", "input", "widget", "menu", "icon", "btn", "button", "col",
    "cell", "th", "td", "ui", "js", "css", "img", "val", "client", "vo",
})


def _looks_like_id_value(v: str) -> bool:
    """An identifier value: a small integer id, or a digit-bearing token (UUID/slug).
    Looser than _is_real_resource_id because the '<noun>Id=' context already proves
    it's an id, so short numeric ids (story 42) must pass."""
    v = str(v or "").strip()
    if not v or " " in v or v == "0":
        return False
    if v.isdigit():
        return 1 <= len(v) <= 18
    return len(v) >= 3 and any(c.isdigit() for c in v)


def _harvest_ids_from_url(ctx: AgentContext, url: str) -> int:
    n = 0
    for rx, val_ok in ((_ID_PARAM_RE, _looks_like_id_value),
                       (_ID_PATH_RE, lambda x: True)):
        for m in rx.finditer(url or ""):
            noun, val = m.group(1).lower(), m.group(2)
            if noun in _ID_REF_STOP_NOUNS or "session" in noun:
                continue
            if val_ok(val):
                _resource_pool_add(ctx, noun.upper(), val, validate=False)
                n += 1
    return n


def _harvest_real_ids_from_page(ctx: AgentContext, url: str, html: str = "") -> int:
    """Harvest real domain ids from the page URL and its navigational links."""
    n = _harvest_ids_from_url(ctx, url)
    blob = str(html or "")[:300000]
    for m in _URLISH_RE.finditer(blob):
        cand = m.group(1) or m.group(2) or ""
        if cand:
            n += _harvest_ids_from_url(ctx, cand)
    return n


# ── Generic inline-edit widget (form logic via learned step-plan) ────────────
# Many apps show record fields as read-only "data cells" that spawn an inline editor
# when clicked (agilefant dynamictable, x-editable, contenteditable grids, React
# inline edit). There are no <input>s to fill and the visible Save is often hidden,
# so the normal fill+submit path commits nothing. We treat such a widget as FORM
# LOGIC: each editable cell is a field whose fill recipe is the generic step-plan
# below (click cell → editor spawns → type → blur → per-cell AJAX commit). Detection
# is behaviour-based (probe a candidate, keep only cells that actually commit a POST),
# so it needs no per-app class list. The recipe is learned into ComponentInteractionMemory.
_INLINE_EDIT_GENERIC_RECIPE = [
    {"op": "click_anchor"},
    {"op": "await_new_input", "ms": 1500},
    {"op": "type_spawned", "val": "{value}"},
    {"op": "blur"},
]
# Candidate leaf data-cells: broad structural hint; the probe (does a click spawn an
# editor + commit a POST?) is what actually confirms — false positives cost only a
# harmless JS click on a non-interactive node.
_INLINE_CELL_SEL = (
    "[class*='cell'],[class*='field'],[class*='value'],[class*='property'],"
    "[class*='editable'],td,dd"
)
# A real commit is a *write* request. Reads that fire on cell click (agilefant's
# retrieveSubBacklogs / *Data / *Load / get* / list*) must NOT count as a commit,
# else the effect-gate false-positives on a page it never actually saved to.
_SAVE_ENDPOINT_RE = re.compile(
    r"(store|save|create|update|delete|remove|add|edit|submit|insert|persist|set)",
    re.IGNORECASE,
)
_READ_ENDPOINT_RE = re.compile(
    r"(retrieve|load|list|get|fetch|data|tree|search|lookup|view|render|poll|status)",
    re.IGNORECASE,
)

# Auth pages/endpoints: login POSTs are writes mechanically but not resource
# production; they must stay out of the commit ledger (which drives saturation,
# diversity targeting and the refresh counter), and out of diversity targets
# (rotating a LOGIN form risks lockout; navigating to login.htm while logged in
# bounces -> infinite navigate churn, the 0553-run failure). Register is NOT here --
# it creates a customer.
_AUTH_URL_RE = re.compile(
    r"/(?:login|logout|signin|signout|j_security_check)(?:\.[a-z]+)?(?:[?#]|$)", re.I,
)

# Measurement and telemetry traffic the HARNESS generates, which is not the
# application doing anything. The browser-side coverage collector POSTs to
# /coverage/browser on a timer, so a submit that changed nothing still looked
# like "committed 5 write(s): ['browser','browser',…]" — the effect gate then
# reported success for a form that never reached the server, which is exactly
# the silent-no-op it exists to catch.
_TELEMETRY_URL_RE = re.compile(
    r"/(?:coverage|__coverage__|istanbul|jacoco|telemetry|metrics|analytics|beacon)(?:/|[?#]|$)",
    re.I,
)


def _route_submits_without_writing_local(ctx: Any, url: str) -> bool:
    """This route has submitted at least once and never written.

    The evidence that the form is being filled in a way the application refuses.
    Local copy of main's predicate so form filling does not import main.
    """
    if not url:
        return False
    try:
        from core import workflow_funnel as _wf

        entry = (getattr(ctx, "_workflow_funnel", None) or {}).get(_wf._route_of(url))
        if not isinstance(entry, dict):
            return False
        stages = entry.get("stages") or {}
        return bool(stages.get("submitted", 0)) and not stages.get("committed", 0)
    except Exception:
        return False


_DATE_VALUE_RE = re.compile(r"^\s*(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s*$")


def _repair_stale_llm_date(ctx: Any, semantic_role: str, value: str) -> str:
    """Replace an LLM date that fell in the past with the field's own generator value.

    An LLM answers date questions from its training data, so it happily fills a
    scheduling form with "2023-11-01" — a date two years before the run. The
    form accepts it, the widget selects a period, the wizard advances, and the
    server then rejects the whole thing: a funnel of 20 visits reached
    `advanced` seven times and `committed` zero times entirely for this reason.

    The rule needs no list of "future-ish" fields. The deterministic generator
    already encodes each role's semantics (START_DATE → today+2), so a past LLM
    value is only overridden when the generator itself yields a future date —
    which keeps birth-date style roles, whose generators produce past dates,
    untouched.

    Returns the replacement, or "" to keep the original.
    """
    m = _DATE_VALUE_RE.match(str(value or ""))
    if not m:
        return ""
    try:
        given = _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return ""
    today = _dt.date.today()
    if given >= today:
        return ""
    generator = getattr(ctx, "generator", None)
    if generator is None:
        return ""
    try:
        candidate = str(generator.generate(semantic_role) or "")
    except Exception:
        return ""
    gm = _DATE_VALUE_RE.match(candidate)
    if not gm:
        return ""
    try:
        generated = _dt.date(int(gm.group(1)), int(gm.group(2)), int(gm.group(3)))
    except ValueError:
        return ""
    return candidate if generated >= today else ""


def _is_save_request(req: Any) -> bool:
    """True for a write/commit request (not a read that fired on the click).

    REST semantics: PUT/PATCH/DELETE are inherently writes; a POST is a write UNLESS
    its endpoint is clearly a read (retrieve/list/get/data/…). This catches mutation
    endpoints whose names carry NO save-verb — parabank's billpay / transfer /
    requestLoan / LoanProcessor — without a per-AUT marker list. (A save-verb name is
    sufficient but not necessary.)"""
    method = getattr(req, "method", "")
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return False
    url = str(getattr(req, "url", "") or "")
    # Harness traffic is never an application write. The browser-side coverage
    # collector POSTs on a timer, so without this a submit that changed nothing
    # still read as "committed 5 write(s): ['browser','browser',…]" and the
    # effect gate reported success for a form that never reached the server.
    if _TELEMETRY_URL_RE.search(url):
        return False
    if method in ("PUT", "PATCH", "DELETE"):
        return True
    if _READ_ENDPOINT_RE.search(url):
        # a read that happens to also contain a save-verb (e.g. .../getSavedItems) stays a read
        return False
    return True


def _inline_cell_selector(handle: Any) -> str:
    """A stable-ish CSS selector for an arbitrary element (prefers #id)."""
    try:
        return handle.evaluate(
            """e => {
                if (e.id) return '#' + CSS.escape(e.id);
                let parts=[], n=e;
                for (let i=0;i<5 && n && n.nodeType===1 && n.tagName!=='BODY'; i++){
                  let idx=1, sib=n;
                  while((sib=sib.previousElementSibling)) if(sib.tagName===n.tagName) idx++;
                  parts.unshift(n.tagName.toLowerCase()+':nth-of-type('+idx+')');
                  if(n.parentElement && n.parentElement.id){
                    parts.unshift('#'+CSS.escape(n.parentElement.id)); break; }
                  n=n.parentElement;
                }
                return parts.join(' > ');
            }"""
        ) or ""
    except Exception:
        return ""


def _default_inline_value(cell_text: str) -> str:
    """A type-aware-ish value to write into a data cell (keep it valid where obvious)."""
    t = (cell_text or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", t):        # date-like → a valid date
        return "2025-01-15"
    if re.fullmatch(r"[\d.,]+.*", t):                  # numeric-ish → a number
        return "42"
    return "edit" + secrets_token()


def secrets_token() -> str:
    import secrets
    return secrets.token_hex(3)


# Create recipe: same shape as edit but real-click the "Create X" action (ExtJS
# caption-actions need a trusted click, which the executor's click_anchor now does)
# and commit the new row with Enter → createStory/createTask/... POST. Reuses the
# framework-agnostic await_new_input/type_spawned ops.
_INLINE_CREATE_GENERIC_RECIPE = [
    {"op": "click_anchor"},
    {"op": "await_new_input", "ms": 1500},
    {"op": "type_spawned", "val": "{value}"},
    {"op": "press", "val": "Enter"},
]
_CREATE_ACTION_RE = re.compile(r"^(create|new|add)\b[\w ]{0,20}$", re.IGNORECASE)


def _execute_widget_plan(driver, memory, signature, selector, value, default_steps):
    """Consult existing component memory before a generic inline probe."""
    remembered = memory.suggest(signature) if memory is not None else None
    remembered = remembered if remembered and remembered.steps else None
    steps = remembered.steps if remembered else default_steps
    try:
        result = driver.execute_interaction_steps(selector, value, steps)
        extra = getattr(result, "extra", {}) or {}
        failed = not result.success or extra.get("step_errors") or extra.get("has_api_failure")
    except Exception:
        if not remembered:
            raise
        failed = True
    if remembered and failed:
        memory.remember_failure(signature, remembered.recipe_type)
        result = driver.execute_interaction_steps(selector, value, default_steps)
        steps = default_steps
    return result, steps


def _scan_create_actions(driver: Any, memory: Any, *, max_probes: int = 6,
                         max_creates: int = 3) -> int:
    """Probe 'Create/New/Add X' action affordances (agilefant's Create-story caption,
    generic create links/buttons). Real-click → a new editable row spawns → type →
    Enter → create POST. Higher value than edit (new objects open new pages/frontier).
    Behaviour-based + effect-gated (only real save/create POSTs count)."""
    page = getattr(driver, "page", None)
    if page is None or not hasattr(driver, "execute_interaction_steps"):
        return 0
    # Same auth/account/config guard as edit: don't create junk users/roles/etc there.
    try:
        if _EDIT_UNSAFE_URL_RE.search(str(getattr(page, "url", "") or "")):
            return 0
    except Exception:
        pass
    try:
        cands = page.query_selector_all(
            "li[class*='caption'],[class*='captionaction'],[class*='create'],"
            "[class*='add'],a,button")
    except Exception:
        return 0
    created = 0
    probes = 0
    for c in cands:
        if created >= max_creates or probes >= max_probes:
            break
        if created == 0 and probes >= 4:
            break  # not a create-action page
        try:
            if not c.is_visible():
                continue
            txt = (c.inner_text() or "").strip()
            if "\n" in txt or "»" in txt or not _CREATE_ACTION_RE.match(txt):
                continue
            sel = _inline_cell_selector(c)
            if not sel:
                continue
        except Exception:
            continue
        probes += 1
        try:
            sig = build_component_signature(field_type="create_action", semantic_role="UNKNOWN",
                                            selector=sel, label_text=txt[:20])
            res, used_steps = _execute_widget_plan(driver, memory, sig, sel,
                                                   "New" + secrets_token(), _INLINE_CREATE_GENERIC_RECIPE)
        except Exception:
            continue
        saves = [r for r in ((getattr(res, "extra", {}) or {}).get("api_requests") or [])
                 if _is_save_request(r)]
        if getattr(res, "success", False) and saves:
            created += 1
            _ep = str(getattr(saves[0], "url", "") or "").rsplit("/", 1)[-1][:40]
            _log("InlineEdit", f"created object via '{txt}' (save: {_ep})")
            if memory is not None:
                try:
                    sig = build_component_signature(
                        field_type="create_action", semantic_role="UNKNOWN",
                        selector=sel, label_text=txt[:20])
                    memory.remember_success(sig, "step_plan", source="probe",
                                            steps=used_steps,
                                            notes="create action: real-click->new row->type->Enter")
                except Exception:
                    pass
    return created


# NEVER inline-EDIT existing records on auth/account/config pages: overwriting the
# logged-in admin's own user fields with garbage (storeUser) changed the credentials
# and locked the agent out → login loop, coverage frozen at ~12% (0516 run). Editing
# an existing record is also low-value (re-hits an already-covered save path); the
# real lever is CREATE (new objects), which stays enabled.
_EDIT_UNSAFE_URL_RE = re.compile(
    r"(user|account|profile|password|login|logout|auth|credential|permission|"
    r"role|member|admin|setting|config|preference|security)",
    re.IGNORECASE,
)

# Login/registration ENTRY paths (query string stripped): the only pages where filling
# email/password is legitimate. Path-based on purpose — a redirect like
# "/keystone/signin?from=/keystone/users/<id>" must still read as a login page, so the
# "user" in the query must not confuse it.
_LOGIN_REGISTER_PATH_RE = re.compile(
    r"(sign[_-]?in|sign[_-]?up|/login|/signin|/signup|/register|"
    r"auth/(login|register)|create[-_]account|sign_(in|up))",
    re.IGNORECASE,
)


def _credential_field_kind(ff: 'FormField') -> Optional[str]:
    """Classify a field as a credential of the account: 'password', 'identity'
    (email/username), or None. Deliberately NARROW on identity — 'ACCOUNT' role is
    overloaded (parabank's bank-account-number field), so identity keys only on
    email / explicit username signals, never on the ACCOUNT role."""
    ft = (getattr(ff, "field_type", "") or "").lower()
    role = (getattr(ff, "semantic_role", "") or "").upper()
    blob = " ".join([
        getattr(ff, "name", "") or "", getattr(ff, "selector", "") or "",
        getattr(ff, "label", "") or "", getattr(ff, "placeholder", "") or "",
    ]).lower()
    if ft == "password" or role == "PASSWORD" or "password" in blob or "passwd" in blob or "pwd" in blob:
        return "password"
    if ft == "email" or role == "EMAIL" or "email" in blob or "e-mail" in blob \
            or "username" in blob or "user name" in blob or "userid" in blob:
        return "identity"
    return None


def _guard_credential_edit_fields(ctx: 'AgentContext', state: Dict[str, Any],
                                  fields: List['FormField'], live_page: Any) -> List['FormField']:
    """Stop the agent from mutating the credentials of the account it is logged in as.

    Editing the logged-in user's own email/password on a profile / admin-user page (e.g.
    KeystoneJS ``/keystone/users``) silently changes the login credential and locks the
    agent out of the AUT for the rest of the run (self-sabotage — observed capping
    KeystoneJS coverage). Rule: login/register entry pages always allow credential fill;
    on an account/user/profile/admin edit surface (``_EDIT_UNSAFE_URL_RE``) every
    credential field is dropped; on any other page a password is dropped and an
    email/username is dropped only when already pre-filled (so a blank contact-form email
    stays fillable). Deliberately NOT gated on authentication — the sabotage fires during
    the pre-login registration window. Kill switch CREDENTIAL_EDIT_GUARD=0."""
    if os.environ.get("CREDENTIAL_EDIT_GUARD", "1").strip().lower() in ("0", "false", "no", "off"):
        return fields
    url = str(state.get("url", "") or "")
    path = url.split("?", 1)[0].split("#", 1)[0]
    if _LOGIN_REGISTER_PATH_RE.search(path):
        return fields  # login / registration entry — credential fill is the whole point
    # NOT gated on ctx._has_authenticated: the observed KeystoneJS lockout happens DURING
    # the pre-login registration window — the admin user-management page (/keystone/users)
    # is perceived as a REGISTER_FORM and its email/password are overwritten BEFORE the
    # formal login flow sets _has_authenticated. An auth gate let that first sabotage
    # through. Instead we key on the page being an account/user/profile/admin edit surface.
    edit_unsafe = bool(_EDIT_UNSAFE_URL_RE.search(url))
    kept: List['FormField'] = []
    dropped: List['FormField'] = []
    for ff in fields:
        kind = _credential_field_kind(ff)
        if kind is None:
            kept.append(ff)
            continue
        if kind == "password":
            # A password is only legitimately typed on a login/register entry (allowed
            # above). Elsewhere protect it on account/user/profile/admin/settings pages; a
            # stray password on an ordinary page has no existing credential to clobber, so
            # keep it (avoids breaking an odd login form that isn't on a known path).
            if not edit_unsafe:
                kept.append(ff)
                continue
        else:  # identity (email / username)
            # On an account/user/profile/admin edit surface, protect the identity
            # unconditionally (the existing record's email). On an ordinary page, protect
            # it only when already pre-filled — a blank email (e.g. a contact form) stays
            # fillable so ordinary-form coverage is unaffected.
            if not edit_unsafe:
                prefilled = False
                try:
                    if live_page is not None:
                        v = live_page.input_value(ff.selector, timeout=500)
                        prefilled = bool((v or "").strip())
                except Exception:
                    prefilled = False
                if not prefilled:
                    kept.append(ff)
                    continue
        dropped.append(ff)
    if dropped:
        _log("CredentialGuard",
             f"Skipped {len(dropped)} credential field(s) on non-login "
             f"{'account/edit ' if edit_unsafe else ''}page (avoid self-lockout): "
             f"{', '.join(str(getattr(f, 'selector', '')) for f in dropped)}")
    return kept


def _scan_dialog_create_actions(driver: Any, memory: Any, *, max_creates: int = 5) -> int:
    """Create top-level objects (project/product/iteration/team/user) via agilefant's
    'Create new' menu → jQuery-UI dialog flow, which the inline-caption scan can't reach:
    real-click the menu, real-click a `a[id^=createNew]` trigger, fill the dialog's Name
    editor, satisfy each required parent combobox (toggle → pick first item), click Ok.
    Effect-gated on a real create/store POST. Returns objects created."""
    page = getattr(driver, "page", None)
    if page is None:
        return 0
    try:
        trigger_ids = page.evaluate(
            "() => Array.from(document.querySelectorAll('a[id^=createNew]'))"
            ".map(a => a.id).filter(id => id !== 'createNewMenuLink')")
    except Exception:
        return 0
    if not trigger_ids:
        return 0
    created = 0
    _base = str(getattr(driver, "base_url", "") or "").rstrip("/")
    for tid in trigger_ids:
        if created >= max_creates:
            break
        try:
            # Re-land on a stable page with the global nav menu — a prior create may
            # have navigated away, leaving the menu/trigger in a stale state.
            if _base:
                try:
                    page.goto(f"{_base}/dailyWork.action", wait_until="domcontentloaded")
                    page.wait_for_timeout(500)
                except Exception:
                    pass
            # Open the "Create new" menu, then the trigger (both need a trusted click).
            menu = page.query_selector("a#createNewMenuLink, a:has-text('Create new')")
            if menu:
                try:
                    menu.click(timeout=1500)
                    page.wait_for_timeout(300)
                except Exception:
                    pass
            page.click(f"#{tid}", timeout=1500)
            page.wait_for_selector(".ui-dialog", state="visible", timeout=1500)
            page.wait_for_timeout(400)
            # Name / text editors (not the combobox inputs)
            for ed in page.query_selector_all(
                    ".ui-dialog input.dynamics-editor-element[type='text']"):
                try:
                    if not ed.is_visible():
                        continue
                    in_combo = ed.evaluate("e => !!e.closest('.autocomplete-custom-combobox')")
                    if in_combo:
                        continue
                    ed.fill("New" + secrets_token())
                    ed.dispatch_event("change")
                except Exception:
                    pass
            # Required parent combobox: toggle open, pick the first real item.
            for tog in page.query_selector_all(".ui-dialog .autocomplete-custom-combobox-toggle"):
                try:
                    if not tog.is_visible():
                        continue
                    tog.click(timeout=1000)
                    page.wait_for_timeout(800)
                    item = next(
                        (li for li in page.query_selector_all(
                            "ul.ui-autocomplete li, .ui-autocomplete .ui-menu-item")
                         if li.is_visible() and (li.inner_text() or "").strip()),
                        None)
                    if item is not None:
                        item.click()
                        page.wait_for_timeout(300)
                except Exception:
                    pass
            # Ok
            ok = None
            for btn in page.query_selector_all(".ui-dialog-buttonpane button, .ui-dialog button"):
                try:
                    if btn.is_visible() and (btn.inner_text() or "").strip().lower() in ("ok", "save", "create"):
                        ok = btn
                        break
                except Exception:
                    continue
            if ok is None:
                continue
            drainer = getattr(driver, "drain_captured_requests", None)
            if drainer:
                driver.drain_captured_requests()  # clear
            ok.click()
            page.wait_for_timeout(1800)
            saves = [r for r in (drainer() if drainer else [])
                     if _is_save_request(r)]
            if saves:
                created += 1
                _ep = str(getattr(saves[0], "url", "") or "").rsplit("/", 1)[-1][:40]
                _log("InlineEdit", f"created object via dialog '{tid}' (save: {_ep})")
                if memory is not None:
                    try:
                        sig = build_component_signature(
                            field_type="dialog_create", semantic_role="UNKNOWN",
                            selector="#" + tid, label_text=tid)
                        memory.remember_success(sig, "step_plan", source="probe",
                                                steps=[{"op": "click", "sel": "#" + tid}],
                                                notes="dialog create: menu->trigger->fill->combobox->Ok")
                    except Exception:
                        pass
            else:
                # close the dialog if it stayed open (validation failed) to not block
                try:
                    cancel = page.query_selector(".ui-dialog-titlebar-close")
                    if cancel and cancel.is_visible():
                        cancel.click()
                except Exception:
                    pass
        except Exception:
            continue
    return created


def _scan_inline_edit_widget(driver: Any, memory: Any, *, value_fn=None,
                             max_probes: int = 8, max_commits: int = 4) -> int:
    """Probe the page for an inline-edit widget and, for cells that actually commit
    (POST), apply the generic step-plan + learn it into ComponentInteractionMemory.
    Returns the number of cells committed. Behaviour-based, no per-app selectors."""
    page = getattr(driver, "page", None)
    if page is None or not hasattr(driver, "execute_interaction_steps"):
        return 0
    # Guard: don't mutate existing auth/account/config records (breaks login/state).
    try:
        if _EDIT_UNSAFE_URL_RE.search(str(getattr(page, "url", "") or "")):
            return 0
    except Exception:
        pass
    try:
        cands = page.query_selector_all(_INLINE_CELL_SEL)
    except Exception:
        return 0
    committed = 0
    probes = 0
    for c in cands:
        if committed >= max_commits or probes >= max_probes:
            break
        # Early bail: if the first few probes commit nothing, this isn't an inline-edit
        # widget — stop wasting await timeouts on a normal page.
        if committed == 0 and probes >= 3:
            break
        try:
            if not c.is_visible():
                continue
            txt = (c.inner_text() or "").strip()
            if not txt or len(txt) > 80:
                continue
            if c.query_selector("input,textarea,select,button,a"):
                continue  # a container, not a leaf value cell
            sel = _inline_cell_selector(c)
            if not sel:
                continue
        except Exception:
            continue
        probes += 1
        val = (value_fn(txt) if value_fn else _default_inline_value(txt))
        try:
            sig = build_component_signature(field_type="inline_edit_cell", semantic_role="UNKNOWN",
                                            selector=sel, label_text=txt[:20])
            res, used_steps = _execute_widget_plan(driver, memory, sig, sel, val, _INLINE_EDIT_GENERIC_RECIPE)
        except Exception:
            continue
        saves = [r for r in ((getattr(res, "extra", {}) or {}).get("api_requests") or [])
                 if _is_save_request(r)]
        if getattr(res, "success", False) and saves:
            committed += 1
            _ep = str(getattr(saves[0], "url", "") or "").rsplit("/", 1)[-1][:40]
            _log("InlineEdit", f"committed cell {sel} -> '{val}' (save: {_ep})")
            if memory is not None:
                try:
                    sig = build_component_signature(
                        field_type="inline_edit_cell", semantic_role="UNKNOWN",
                        selector=sel, label_text=txt[:20])
                    memory.remember_success(sig, "step_plan", source="probe",
                                            steps=used_steps,
                                            notes="inline-edit: click cell->spawned editor->blur")
                except Exception:
                    pass
    return committed


def _fill_code_editor_pairs(page: Any, ce_pairs: List[Dict[str, str]]) -> None:
    for cep in ce_pairs:
        sel, val, ce_type = cep["selector"], cep["value"], cep["code_editor"]
        if ce_type == "ace":
            page.evaluate(
                """([sel, val]) => {
                    const el = document.querySelector(sel);
                    if (!el) return;
                    let ed = null;
                    if (el.classList && el.classList.contains('ace_editor')) {
                        ed = el;
                    } else {
                        ed = el.closest('.ace_editor')
                            || (el.parentElement && el.parentElement.querySelector('.ace_editor'))
                            || (el.nextElementSibling && el.nextElementSibling.classList
                                && el.nextElementSibling.classList.contains('ace_editor')
                                ? el.nextElementSibling : null);
                    }
                    if (ed && typeof ace !== 'undefined') {
                        ace.edit(ed).setValue(val, -1);
                    } else if (el.tagName === 'TEXTAREA') {
                        el.value = val;
                    }
                }""",
                [sel, val],
            )
        else:
            page.evaluate(
                """([sel, val]) => {
                    const el = document.querySelector(sel);
                    if (!el) return;
                    let cm = null;
                    if (el.CodeMirror) {
                        cm = el.CodeMirror;
                    } else if (el.nextElementSibling && el.nextElementSibling.CodeMirror) {
                        cm = el.nextElementSibling.CodeMirror;
                    }
                    if (cm) {
                        cm.setValue(val);
                    } else if (el.tagName === 'TEXTAREA') {
                        el.value = val;
                    }
                }""",
                [sel, val],
            )
        _log("CodeEditor", f"Filled {ce_type} editor: {sel}")


def _apply_date_picker_recipe(ctx: 'AgentContext', selector: str, value: str, explore) -> bool:
    """Offer an already chosen calendar task to PO reuse, then exploration.

    The strategy keeps its observer, plan, resource value and original routine.
    `explore(task_id)` dispatches the actual operations via browser.execute;
    this adapter supplies no calendar actions or application-specific selectors.
    """
    plan = getattr(ctx, "plan", None) or []
    task_id = str(getattr(ctx, "_po_task_id", "") or
                  (getattr(plan[0], "goal", "") if plan else "") or "fill_form")
    browser = ctx.runtime.browser
    runtime = getattr(browser, "page_objects", None)
    if runtime is not None:
        return runtime.date_picker.select_date(selector, value, task_id, lambda: explore(task_id))
    explore(task_id)
    return browser.page.locator(selector).input_value() == value


def _apply_type_enter_recipes(ctx: 'AgentContext', enter_pairs: List[Dict[str, str]]) -> None:
    if not enter_pairs:
        return
    page = getattr(ctx.runtime.browser, "page", None)
    if page is None:
        return
    for pair in enter_pairs:
        sel, val = pair["selector"], pair["value"]
        po_runtime = getattr(ctx.runtime.browser, "page_objects", None)
        if po_runtime is not None:
            # Keep planning and data selection with the original strategy. The PO
            # owns only this local interaction; failure returns to the old recipe.
            plan = getattr(ctx, "plan", None) or []
            task_id = str(getattr(ctx, "_po_task_id", "") or
                          (getattr(plan[0], "goal", "") if plan else "") or "fill_form")
            resource_refs = pair.get("resource_refs", [])
            if po_runtime.try_reuse(sel, val, task_id, resource_refs):
                _log("PO", f"validated type-and-commit reuse for {sel}")
                continue
            for action_name, params in (("fill", {"selector": sel, "value": val, "commit_events": False}),
                                        ("press", {"selector": sel, "key": "Enter"})):
                params["resource_refs"] = resource_refs
                result = ctx.runtime.browser.execute(ActionCommand(task_id, action_name, params))
                if not result.success:
                    raise RuntimeError(f"type-and-Enter {action_name} failed")
        else:
            page.fill(sel, val)
            page.press(sel, "Enter")
        _log("CompMem", f"type+Enter recipe executed for {sel}")
    try:
        waiter = getattr(ctx.runtime.browser, "_wait_networkidle", None)
        if callable(waiter):
            waiter(timeout_ms=3000)
    except Exception:
        pass

# ---------------------------------------------------------------------------
# Resource seeding — push credentials into ResourcePool (no goal inference)
# ---------------------------------------------------------------------------

def _seed_resources(ctx: AgentContext) -> None:
    """Push any available credentials into the ResourcePool.

    Zero goal-specific logic — just makes ACCOUNT/PASSWORD available
    if known from the credential store.  No env var cheating.
    """
    pool: ResourcePool = ctx.runtime.resource_pool

    # Already seeded?
    has_account = any(r.type == "ACCOUNT" and r.is_available() for r in pool.all())
    if has_account:
        return

    # 1. Vault credentials. For generic blackbox flows we still prefer
    #    registration-first, but launcher-provided bootstrap accounts are
    #    explicit test fixtures and may be seeded immediately.
    _reg_attempted = getattr(ctx, '_registration_attempted', False)
    _allow_bootstrap_now = bool(getattr(ctx, "enable_auth_bootstrap", False))
    vault = getattr(ctx, 'vault', None)
    if vault and (_reg_attempted or _allow_bootstrap_now):
        secret = vault.reveal_secret(ctx.aut_name, "admin")
        if secret:
            _think(
                f"Vault has admin credential for {ctx.aut_name} — seeding into resource pool "
                f"({'auth-bootstrap' if _allow_bootstrap_now and not _reg_attempted else 'post-registration-attempt'})"
            )
            pool.add(Resource(type="ACCOUNT", value={"value": secret["username"]}))
            pool.add(Resource(type="EMAIL",   value={"value": secret["username"]}))
            pool.add(Resource(type="USERNAME", value={"value": secret["username"]}))
            pool.add(Resource(type="PASSWORD", value={"value": secret["password"]}))
            return

    # 2. Credential store — agent-discovered accounts (may be stale across Docker restarts)
    stored = ctx.cred_store.get_best(ctx.aut_name)
    if stored:
        _think(f"CredentialStore has a usable entry (status={stored.status})")
        pool.add(Resource(type="ACCOUNT", value={"value": stored.username}))
        pool.add(Resource(type="EMAIL", value={"value": stored.username}))
        pool.add(Resource(type="USERNAME", value={"value": stored.username}))
        pool.add(Resource(type="PASSWORD", value={"value": stored.password}))
        return

    # 3. No credentials — agent must discover them from the page
    _think("No credentials in store or vault — agent must discover login/register from page content")


# ---------------------------------------------------------------------------
# Resource-driven form filling — zero hardcoded values
# ---------------------------------------------------------------------------

def _build_injector(ctx: AgentContext, overlay: Optional[Dict[str, str]] = None) -> GenericResourceInjector:
    """Build an injector with the current ResourcePool + optional overlay."""
    provider = ResourcePoolProvider(ctx.runtime.resource_pool, overlay=overlay or {})
    return GenericResourceInjector(provider=provider, generator=ctx.generator)


def _fill_form_fields(ctx: AgentContext, state: Dict[str, Any],
                      injector: GenericResourceInjector) -> Dict[str, str]:
    """Fill every field in the form — driven entirely by semantic roles.

    Returns a dict mapping semantic_role → filled_value (for graph recording).
    Includes post-fill silence (networkidle wait) and field dependency tracking.
    Uses InputStrategyManager for de-ambiguation and adaptive value selection.
    """
    perception = ctx.perceptor.perceive(state)
    _live_page = getattr(ctx.runtime.browser, "page", None)

    # ── Fix 21: Enrich with live DOM fields (ACE/CodeMirror editors, dynamic
    #    inputs) so that code-editor textareas hidden behind JS overlays are
    #    discovered and filled via the existing code_editor path below. ──
    try:
        if _live_page:
            from agent_framework.page_perception import PagePerceptor
            PagePerceptor.enrich_form_fields_from_dom(perception, _live_page)
            perception.form_fields = _filter_visible_form_fields(_live_page, perception.form_fields)
    except Exception:
        pass

    # Credential self-lockout guard: never edit the logged-in account's own email/password
    # on a non-login page (KeystoneJS /keystone/users/<id> self-edit changed the admin's
    # login email and locked the agent out). Runs before any fill path sees the fields.
    perception.form_fields = _guard_credential_edit_fields(
        ctx, state, perception.form_fields, _live_page)

    pairs: List[Dict[str, str]] = []
    filled_selectors: set[str] = set()
    payload: Dict[str, str] = {}
    site_map: DirectedGraph = ctx.runtime.site_map

    # Concept-keyed value memory: within-form map (for confirm/verify mirroring) and
    # the run-level store (for reuse across forms/pages). See _field_concept above.
    _form_filled_by_concept: Dict[str, str] = {}
    _value_store = getattr(ctx, "_field_value_store", None)
    if not isinstance(_value_store, dict):
        ctx._field_value_store = {}
        _value_store = ctx._field_value_store
    # Cross-form real resource-ID reuse (rule-based; kill switch RESOURCE_ID_REUSE=0).
    _resource_reuse = os.environ.get("RESOURCE_ID_REUSE", "1").strip().lower() not in (
        "0", "false", "no", "off",
    )
    # Harvest real domain ids from this page's URL + navigational links (rule half).
    if _resource_reuse:
        _harvested = _harvest_real_ids_from_page(
            ctx, str(state.get("url", "")), str(state.get("html", "")))
        if _harvested:
            _log("ResourceHarvest", f"scraped {_harvested} real id(s) from page URLs/links")

    # How many times this exact form has been filled — drives equivalence-class
    # rotation (Phase 1.5) and the LLM value escalation trigger (Phase 2).
    _form_sig = _normalize_url(str(state.get("url", ""))) + "|" + ",".join(
        sorted(str(getattr(ff, "selector", "")) for ff in perception.form_fields)
    )
    _attempts_map = getattr(ctx, "_form_fill_attempts", None)
    if not isinstance(_attempts_map, dict):
        ctx._form_fill_attempts = {}
        _attempts_map = ctx._form_fill_attempts
    _form_attempt = int(_attempts_map.get(_form_sig, 0) or 0)
    _attempts_map[_form_sig] = _form_attempt + 1

    # --- InteractionTree: check failure history for this form ---
    _failure_context: List[Dict[str, Any]] = []
    if ctx.enable_interaction_tree:
        from agent_framework.interaction_tree import FormStateHash as _FSH
        ff_dicts = [
            {"name": ff.selector, "id": getattr(ff, 'id_attr', ''),
             "placeholder": getattr(ff, 'placeholder', ''),
             "label": getattr(ff, 'label_text', ''),
             "field_type": ff.field_type}
            for ff in perception.form_fields
        ]
        _fsh = _FSH.compute(ff_dicts)
        if ctx._interaction_tree.has_failure(_fsh.hash_value):
            _failure_context = ctx._interaction_tree.get_failures(_fsh.hash_value)
            _log("InterTree", f"Found {len(_failure_context)} prior failure(s) for hash={_fsh.hash_value}")

    # --- De-ambiguation: distinguish same-role fields ---
    _strategy: Optional[InputStrategyManager] = None
    _categories = {}
    _field_meta_map: Dict[str, FieldMetadata] = {}  # selector → FieldMetadata
    try:
        _loop_ctx = getattr(ctx, '_loop_ctx', None)
        _strategy = getattr(_loop_ctx, 'input_strategy', None) if _loop_ctx else None
        if _strategy:
            raw_html = str(state.get("html") or "")
            browser_page = getattr(ctx.runtime.browser, 'page', None)
            field_metas = extract_field_metadata(raw_html, perception.form_fields, browser_page)
            _categories = distinguish_same_role_fields(field_metas)
            _field_meta_map = {fm.selector: fm for fm in field_metas}
            if _categories:
                for sel, cat in _categories.items():
                    if cat.category != "generic":
                        _log("DeAmbig", f"{sel} → {cat.category} (confidence={cat.confidence:.2f})")
    except Exception:
        pass  # mock browser compatibility — fall back to standard path

    for ff in perception.form_fields:
        if ff.selector not in _field_meta_map:
            _field_meta_map[ff.selector] = FieldMetadata(
                selector=ff.selector,
                html_type=ff.field_type,
                name_attr=ff.name,
                id_attr=ff.selector[1:] if ff.selector.startswith("#") else "",
                placeholder=ff.placeholder,
                label_text=ff.label or "",
                context_text="",
                semantic_role=ff.semantic_role,
            )

    # --- LLM classification for UNKNOWN fields (ablation: LLM_CLASSIFY) ---
    _llm_svc: Optional[LLMFormService] = None
    try:
        _loop_ctx_tmp = getattr(ctx, '_loop_ctx', None)
        _llm_svc = getattr(_loop_ctx_tmp, 'llm_service', None) if _loop_ctx_tmp else None
    except Exception:
        pass

    if _llm_svc and _llm_svc.classify_enabled:
        unknown_fields = [
            ff for ff in perception.form_fields
            if ff.semantic_role == "UNKNOWN"
            and ff.field_type not in ("button", "submit", "hidden", "checkbox", "radio", "file")
        ]
        if unknown_fields:
            batch = []
            for ff in unknown_fields:
                fm = _field_meta_map.get(ff.selector)
                batch.append({
                    "selector": ff.selector,
                    "html_type": ff.field_type,
                    "name_attr": ff.name,
                    "id_attr": ff.selector[1:] if ff.selector.startswith("#") else "",
                    "placeholder": ff.placeholder,
                    "label_text": fm.label_text if fm else (ff.label or ""),
                    "context_text": fm.context_text if fm else "",
                })
            llm_roles = _llm_svc.classify_fields_batch(batch)
            for ff in unknown_fields:
                new_role = canonicalize_semantic_role(llm_roles.get(ff.selector, ""))
                if new_role and new_role != "UNKNOWN":
                    _log("LLM-Classify", f"{ff.selector}: UNKNOWN → {new_role}")
                    ff.semantic_role = new_role

    # --- LLM batch value generation (ablation: LLM_FILL) ---
    # Phase 2: escalate to the LLM for value repair only AFTER rule-based attempts have
    # failed — a submit error is visible or the equivalence-class rotation is spent — and
    # only when a backend is live. Mirrors the logic-sensing template→LLM escalation
    # pattern; works even with LLM_FILL off (that switch is the always-on mode).
    #
    # Diversity flag: an active input-diversity campaign DELIBERATELY rotates the numeric
    # field into invalid/boundary/negative equivalence classes to hit validation branches.
    # We do NOT blanket-suppress LLM escalation — the OTHER fields on the same form
    # (account, payee, …) still need the LLM's valid/repair values so the submit reaches
    # the branch we are targeting instead of failing on a trivial required-field error.
    # Instead the override is SCOPED to the number-field rotation below: under diversity,
    # the rule rotation wins over an LLM value for THAT field only.
    def _sat_key(u: str) -> str:   # mirror main._write_saturation_key: path w/o query/fragment
        return (u or "").split("?")[0].split("#")[0].rstrip("/")
    _diversity_form = _sat_key(str(state.get("url", "")) or "")
    _under_diversity = bool(_diversity_form) and _diversity_form == _sat_key(
        str(getattr(ctx, "_diversity_active", "") or "")
    )
    _llm_escalate = (
        bool(getattr(ctx, "enable_llm_value_escalation", False))
        and bool(getattr(_llm_svc, "backend_available", False))
        and (bool(getattr(perception, "error_signals", None)) or _form_attempt >= 2)
    )
    _llm_values: Dict[str, str] = {}
    if _llm_svc and (_llm_svc.fill_enabled or _llm_escalate):
        fillable = [
            ff for ff in perception.form_fields
            if ff.field_type not in ("button", "submit", "hidden", "checkbox", "radio", "file")
            and canonicalize_semantic_role(ff.semantic_role) != "SEARCH_QUERY"
        ]
        if fillable:
            error_constraints = _strategy.get_error_constraints() if _strategy else []
            if _llm_escalate:
                # Let the LLM classify which known-good stored value to reuse, or
                # synthesize a new one, given the concrete submit errors.
                for _concept, _entry in list(_value_store.items())[:20]:
                    if isinstance(_entry, dict) and _entry.get("value"):
                        error_constraints.append(
                            f"Known-good value for concept '{_concept}': {_entry.get('value')}"
                        )
                for _es in (getattr(perception, "error_signals", None) or [])[:4]:
                    _msg = getattr(_es, "message", "") or getattr(_es, "error_type", "")
                    if _msg:
                        error_constraints.append(f"Prior submit error: {_msg}")
                # Real resource ids harvested this run (account/payee/…). Critical for
                # "account not found": the LLM must pick an id that actually EXISTS
                # instead of inventing one. concept-store values above are often
                # synthetic; this pool is real.
                _pool = getattr(ctx, "_resource_id_pool", None)
                _pool_fed = 0
                if isinstance(_pool, dict):
                    for _role, _ids in list(_pool.items())[:8]:
                        _real = [str(i) for i in (_ids or []) if str(i).strip()][:6]
                        if _real:
                            error_constraints.append(
                                f"Real existing {_role} ids you may reuse (pick one "
                                f"that exists; do NOT invent): {', '.join(_real)}"
                            )
                            _pool_fed += len(_real)
                _log("LLMValueEscalation",
                     f"Escalating form value fill (attempt={_form_attempt}, "
                     f"real_ids_fed={_pool_fed})")
            # Inject InteractionTree failure history as additional constraints
            if _failure_context:
                for fc in _failure_context[-3:]:
                    err = fc.get("error_msg", "")
                    vals = fc.get("input_values", {})
                    error_constraints.append(
                        f"Prior attempt with {vals} got error: {err}"
                    )
            field_descs = []
            for ff in fillable:
                fm = _field_meta_map.get(ff.selector)
                field_descs.append({
                    "selector": ff.selector,
                    "semantic_role": canonicalize_semantic_role(ff.semantic_role),
                    "html_type": ff.field_type,
                    "name_attr": ff.name,
                    "label_text": fm.label_text if fm else (ff.label or ""),
                    "placeholder": ff.placeholder,
                    "context_text": fm.context_text if fm else "",
                })
            _budget_check(ctx, "before LLM generate_form_values")
            _budget_pause(ctx)
            _llm_values = _llm_svc.generate_form_values(
                field_descs,
                error_constraints=error_constraints,
                page_url=str(state.get("url", "")),
                page_title=str(state.get("title", "")),
                force=_llm_escalate,
            )
            _budget_resume(ctx)

    _component_memory = getattr(_loop_ctx, "component_memory", None) if '_loop_ctx' in locals() else None
    _recipe_audit: Dict[str, Dict[str, Any]] = {}
    _llm_recipe_fields: List[Dict[str, str]] = []
    _llm_recipe_signatures: Dict[str, Any] = {}

    for ff in perception.form_fields:
        fm = _field_meta_map.get(ff.selector)
        signature = build_component_signature(
            field_type=ff.field_type,
            semantic_role=ff.semantic_role,
            name_attr=ff.name,
            id_attr=fm.id_attr if fm else "",
            label_text=fm.label_text if fm else (ff.label or ""),
            placeholder=ff.placeholder,
            context_text=fm.context_text if fm else "",
            selector=ff.selector,
            code_editor=getattr(ff, "code_editor", ""),
        )
        builtin_recipe = _builtin_recipe_for_field(ff)
        if builtin_recipe in ("code_editor_ace", "code_editor_codemirror", "native_select"):
            _recipe_audit[ff.selector] = {
                "signature": signature,
                "recipe_type": builtin_recipe,
                "source": "builtin",
            }
            continue
        if _component_memory:
            remembered = _component_memory.suggest(signature)
            if remembered:
                _recipe_audit[ff.selector] = {
                    "signature": signature,
                    "recipe_type": normalize_recipe_type(remembered.recipe_type),
                    "source": remembered.source,
                    "steps": remembered.steps,
                }
                _log("CompMem", f"{ff.selector}: reuse {remembered.recipe_type} (conf={remembered.confidence:.2f})")
                continue
        if _llm_svc and _should_infer_interaction_recipe(ff, fm):
            _llm_recipe_fields.append({
                "selector": ff.selector,
                "semantic_role": canonicalize_semantic_role(ff.semantic_role),
                "html_type": ff.field_type,
                "name_attr": ff.name,
                "label_text": fm.label_text if fm else (ff.label or ""),
                "placeholder": ff.placeholder,
                "context_text": fm.context_text if fm else "",
            })
            _llm_recipe_signatures[ff.selector] = signature
        else:
            _recipe_audit[ff.selector] = {
                "signature": signature,
                "recipe_type": builtin_recipe,
                "source": "builtin",
            }

    if _llm_svc and hasattr(_llm_svc, "infer_interaction_recipes") and _llm_recipe_fields:
        _budget_check(ctx, "before LLM infer_interaction_recipes")
        _budget_pause(ctx)
        _llm_recipes = _llm_svc.infer_interaction_recipes(
            _llm_recipe_fields,
            page_url=str(state.get("url", "")),
            page_title=str(state.get("title", "")),
        )
        _budget_resume(ctx)
        for field_desc in _llm_recipe_fields:
            sel = field_desc["selector"]
            recipe_type = normalize_recipe_type(_llm_recipes.get(sel, "native_fill"))
            _recipe_audit[sel] = {
                "signature": _llm_recipe_signatures[sel],
                "recipe_type": recipe_type or "native_fill",
                "source": "llm",
            }
            _log("CompMem", f"{sel}: LLM taught recipe {recipe_type or 'native_fill'}")

    # Producer-in-situ: seed the resource pool from real ids exposed by reference-role
    # <select> options ON THIS PAGE (e.g. billpay/transfer's own #fromAccountId dropdown
    # lists real account numbers) BEFORE filling, so a reference *text* field on the
    # same form (payee account, verify account) can reuse a real id without depending on
    # having filled an account select on an earlier page. Makes producer→consumer
    # order-independent — the fragile part of the resource-dependency chain.
    if _resource_reuse:
        for _ff in perception.form_fields:
            if getattr(_ff, "field_type", "") != "select":
                continue
            _rk = _identity_role_key(_ff)
            if not _rk:
                continue
            for _opt in (getattr(_ff, "options", None) or []):
                if _is_real_resource_id(str(_opt)):
                    _resource_pool_add(ctx, _rk, str(_opt))   # first real id is enough
                    break

    _preserve_prefilled_on_route = _route_submits_without_writing_local(
        ctx, str(state.get("url", "") or "")
    )

    for ff in perception.form_fields:
        ff.semantic_role = canonicalize_semantic_role(ff.semantic_role)
        if ff.selector in filled_selectors:
            continue
        if ff.field_type in ("button", "submit", "hidden", "checkbox", "radio"):
            continue
        # P42: Skip file inputs here — handled separately below
        if ff.field_type == "file":
            continue
        # P-Search: Skip global search fields during form testing — they
        # are navigation helpers, not form fields to validate.
        if ff.semantic_role == "SEARCH_QUERY":
            continue

        # UNKNOWN fields: try LLM value first, then use type-based fallback
        # instead of skipping entirely (they may be valid fields with unusual names)
        _unknown_field = ff.semantic_role == "UNKNOWN"

        # Preserve values the APPLICATION computed, on routes where our submits
        # are landing as nothing.
        #
        # Some fields are not blanks to fill but results the app already derived
        # from earlier input — a distribution quantity, a total, a balance. The
        # agent's default is "a field exists, so fill it", which overwrites the
        # computation and invalidates the form: observed on a leave wizard, where
        # filling the pre-computed quantity flipped the form back to incomplete
        # and disabled its own Save, so the submit reached the server as nothing.
        #
        # Rather than classify fields up front (many prefilled values SHOULD be
        # replaced — a select's placeholder, a default date range), this is gated
        # on evidence: only a route that has already submitted without writing
        # preserves what it finds. Routes whose submits commit are untouched, and
        # the read costs nothing on them.
        if _preserve_prefilled_on_route:
            try:
                _existing = _live_page.input_value(ff.selector, timeout=400) if _live_page is not None else ""
            except Exception:
                _existing = ""
            if str(_existing or "").strip():
                _log(
                    "FormFill",
                    f"{ff.semantic_role} {ff.selector} already holds {_existing!r} and this "
                    f"route's submits are not writing — leaving the application's value alone",
                )
                continue

        # Strategy-aware value selection: use InputStrategyManager if available
        value = ""
        source = "synthetic"
        recipe_type = _recipe_audit.get(ff.selector, {}).get("recipe_type", _builtin_recipe_for_field(ff))

        # Priority -1: a confirm/verify field must equal its base field. Mirror the
        # value already filled for the base concept ("Verify Account" -> "Account",
        # "Confirm Password" -> "Password"); fall back to the run-level store.
        concept = _field_concept(ff)
        if _is_confirm_field(ff):
            base_concept = _field_concept(ff, strip_confirm=True)
            mirror = _confirm_mirror_lookup(base_concept, _form_filled_by_concept)
            if not mirror:
                _entry = _value_store.get(base_concept)
                mirror = _entry.get("value") if isinstance(_entry, dict) else None
            if mirror:
                value = mirror
                source = "confirm_mirror"

        # Priority 0: On LOGIN forms, use vault creds once registration has
        # been attempted or when a launcher-provided bootstrap account exists.
        _CREDENTIAL_ROLES = {"EMAIL", "PASSWORD", "ACCOUNT", "USERNAME"}
        if perception.has_login_form and ff.semantic_role in _CREDENTIAL_ROLES:
            _reg_attempted = getattr(ctx, '_registration_attempted', False)
            _allow_bootstrap_now = bool(getattr(ctx, "enable_auth_bootstrap", False))
            if _reg_attempted or _allow_bootstrap_now:
                _vault = getattr(ctx, 'vault', None)
                if _vault:
                    _secret = _vault.reveal_secret(ctx.aut_name, "admin")
                    if _secret:
                        if ff.semantic_role in ("EMAIL", "ACCOUNT", "USERNAME"):
                            value = _secret["username"]
                        elif ff.semantic_role == "PASSWORD":
                            value = _secret["password"]
                        if value:
                            source = "vault"

        # Priority 1: LLM-generated value (if LLM_FILL enabled)
        if not value and ff.selector in _llm_values:
            value = _llm_values[ff.selector]
            source = "llm"
            repaired = _repair_stale_llm_date(ctx, ff.semantic_role, value)
            if repaired:
                _log(
                    "FormFill",
                    f"{ff.semantic_role}: LLM gave a past date {value!r}; using {repaired!r} "
                    f"— the field's generator produces a future date, so the model is "
                    f"answering from its training data rather than this run's clock",
                )
                value = repaired
                source = "llm+date_repair"

        # Priority 2: InputStrategyManager (adaptive, constraint-aware)
        if not value and _strategy and ff.selector in _field_meta_map:
            fm = _field_meta_map[ff.selector]
            cat = _categories.get(ff.selector)
            try:
                value = _strategy.get_value_for_field(
                    fm, cat, existing_generator=ctx.generator,
                )
                source = "strategy"
            except Exception:
                pass  # fall through to injector

        # Priority 3: ResourcePool + SyntheticDataGenerator
        if not value and not _unknown_field:
            injected = injector.inject(ff.semantic_role)
            if not injected.value:
                # For select fields: pick a real, non-placeholder option value
                if ff.field_type == "select" and getattr(ff, 'options', None):
                    value = _rule_based_select_value(ff)
                    source = "select_option"
                # Fallback: use type-based value instead of skipping
                elif ff.field_type in ("text", "search", "url", "tel"):
                    value = "test"
                    source = "type_fallback"
                elif ff.field_type == "email":
                    value = "test@example.com"
                    source = "type_fallback"
                elif ff.field_type == "number":
                    value = _rule_based_number_value(ff)
                    source = "type_fallback"
                elif ff.field_type == "textarea":
                    value = "test note"
                    source = "type_fallback"
                elif ff.field_type == "date":
                    value = ctx.generator.generate("DATE") or "2025-01-15"
                    source = "type_fallback"
                else:
                    continue
            else:
                value = injected.value
                source = injected.source

        # Priority 4: type-based fallback for UNKNOWN fields
        if not value and _unknown_field:
            if ff.field_type == "select" and getattr(ff, 'options', None):
                value = _rule_based_select_value(ff)
                source = "select_option"
            elif ff.field_type in ("text", "search", "url", "tel"):
                value = "test"
                source = "unknown_fallback"
            elif ff.field_type == "email":
                value = "test@example.com"
                source = "unknown_fallback"
            elif ff.field_type == "number":
                value = _rule_based_number_value(ff)
                source = "unknown_fallback"
            elif ff.field_type == "textarea":
                value = "test note"
                source = "unknown_fallback"
            elif ff.field_type == "date":
                value = ctx.generator.generate("DATE")
                if not value:
                    value = "2025-01-15"
                source = "unknown_fallback"
            else:
                continue  # truly unhandleable (color, range, etc.)

        # Source-agnostic constraint pass. ~all values arrive from the strategy /
        # injector path, so enforcing constraints ONLY in the fallback is useless
        # (that path rarely runs). Whoever produced the value: a required <select>
        # must land on a real option (not an empty placeholder) and amount-like
        # numeric fields must clear common server minimums. This is what actually
        # fixes parabank's "is required" / "A minimum of $100" validation storms.
        if (recipe_type == "native_select" or ff.field_type == "select") and getattr(ff, 'options', None):
            # Diversity select sweep: each <option> is its own partition — account TYPE,
            # loan TERM etc. drive different server branches. Under an active campaign,
            # walk the full option list round-by-round instead of pinning one value.
            _sweep_opts = [str(o) for o in (getattr(ff, "options", None) or []) if str(o or "").strip()]
            if _under_diversity and _form_attempt > 0 and len(_sweep_opts) > 1 and source != "confirm_mirror":
                swept = _sweep_opts[_form_attempt % len(_sweep_opts)]
                if swept != str(value):
                    _log("DynSelect", f"{ff.selector}: diversity sweep option '{value}' -> '{swept}' "
                         f"(attempt={_form_attempt}, {len(_sweep_opts)} options)")
                    value = swept
                source = "select_option"
            else:
                coerced = _pick_meaningful_select_value(ff, str(value or ""))
                if coerced and coerced != str(value):
                    _log("DynSelect", f"{ff.selector}: coerced select value '{value}' -> '{coerced}'")
                    source = "select_option"
                    value = coerced
                    # Seed the resource pool with the REAL id this reference <select>
                    # resolves to. A reference select's option VALUE is often an opaque
                    # token (parabank #fromAccountId option 'ag4y88sj'); only the coerced
                    # value is the real account number ('13677'). Pooling it lets a sibling
                    # reference *text* field (billpay payee.accountNumber / verifyAccount)
                    # reuse a real id instead of a synthetic one — the parabank reuse-break
                    # that left transaction forms failing "Account is required".
                    if _resource_reuse:
                        _rk_sel = _identity_role_key(ff)
                        if _rk_sel and _is_real_resource_id(str(coerced)):
                            _resource_pool_add(ctx, _rk_sel, str(coerced))
            # Record the final enumerated value pending submit: if a later COMMIT of
            # this form carries a different enum value than its previous commit, that
            # is a possible mode switch (see _record_submit_write_effect).
            if str(value or "").strip():
                if not isinstance(getattr(ctx, "_pending_enum_payload", None), dict):
                    ctx._pending_enum_payload = {}
                ctx._pending_enum_payload.setdefault(
                    _sat_key(str(state.get("url", ""))), {})[ff.selector] = str(value)
        elif (
            ff.field_type == "number"
            or str(getattr(ff, "semantic_role", "")).upper() == "NUMBER"
        ):
            # Gate on the SEMANTIC role, not just the HTML type: legacy apps (parabank
            # JSP) render every numeric field as <input type="text">, so an html-type
            # gate alone left the whole eq-class rotation + number-floor subsystem dead
            # there (0 EqRotate / 0 DynNumber across entire runs — the 050015 finding).
            floor = _rule_based_number_value(ff)
            _fm_ht = getattr(_field_meta_map.get(ff.selector), "html_type", "") or ""
            eq_classes = _number_equivalence_classes(
                ff,
                rich=_under_diversity,
                error_texts=[
                    str(getattr(e, "message", "") or "")
                    for e in (getattr(perception, "error_signals", None) or [])
                ] if _under_diversity else None,
                html_type=_fm_ht,
            )
            # On re-attempts, rotate through equivalence classes (valid → excessive →
            # tiny) to exercise other validation branches; attempt 0 stays on the
            # valid value so the happy path (big coverage) is tried first.
            #
            # Normally rotation yields to an LLM value (source=="llm") — the LLM's repair
            # is trusted over the rule guess. But under an ACTIVE input-diversity campaign
            # the rotation is the whole point: it must own THIS numeric field even when the
            # LLM supplied a (valid) value, or the campaign never leaves the happy path.
            # This is scoped to the rotated field only — the LLM still fills every other
            # field on the form, so the submit still reaches this field's validation branch.
            # confirm_mirror is always respected (rotating a mirror would break its pair).
            _rotate_blocked = "confirm_mirror" if source == "confirm_mirror" else (
                "llm" if (source == "llm" and not _under_diversity) else "")
            if _form_attempt > 0 and len(eq_classes) > 1 and not _rotate_blocked:
                rotated = eq_classes[_form_attempt % len(eq_classes)]
                if rotated != str(value):
                    _log("EqRotate", f"{ff.selector}: rotating number '{value}' -> '{rotated}' "
                         f"(attempt={_form_attempt}{', diversity-override' if (source == 'llm' and _under_diversity) else ''})")
                    value = rotated
                    source = "eq_rotate"
            else:
                try:
                    too_small = (not str(value).strip()) or float(str(value)) < float(floor)
                except (TypeError, ValueError):
                    too_small = True
                if too_small and floor and str(value) != floor:
                    _log("DynNumber", f"{ff.selector}: coerced number '{value}' -> '{floor}'")
                    value = floor
                    source = "number_floor"
        elif _resource_reuse and ff.field_type in ("text", "search", "tel"):
            # Free-text field that references an existing resource (account #, payee,
            # owner…) needs a REAL id the backend knows, not a synthetic "test". Reuse
            # one harvested this run from an identity <select> option / vault. Only
            # override weak (synthetic / strategy) values — never LLM / vault / mirror.
            role_key = _identity_role_key(ff)
            if role_key:
                # A foreign-key field must hold a REAL *produced* id — one harvested into
                # the resource pool from this run's actual data. The current value is valid
                # ONLY if it is itself a known pooled id; an id-SHAPED value that isn't in
                # the pool breaks the resource association and must be replaced. This is the
                # counterexample that kept reuse from firing: the LLM fills payee.accountNumber
                # with a plausible-looking number ('88888') that _is_real_resource_id() accepts
                # as "already an id", so it was never swapped for the real pooled account.
                _pool_ids = set((getattr(ctx, "_resource_id_pool", {}) or {}).get(role_key, []))
                _known_fk = str(value).strip() in _pool_ids
                real = _resource_pool_get(ctx, role_key, exclude=str(value))
                if real and not _known_fk:
                    _log("ResourceReuse",
                         f"{ff.selector}: reuse real {role_key} id '{value}' -> '{real}'")
                    value = real
                    source = "resource_reuse"
                # Diversity FK partition: a reference field has exactly two interesting
                # classes — an id that EXISTS (pool, above) and one that DOESN'T. The
                # not-found branch ('account not found' handler) is unreachable by any
                # valid-value strategy, so on alternate campaign rounds probe a synthetic
                # id far outside the pool. Even rounds keep the pooled id so the form
                # still commits (both partitions get exercised across the campaign).
                if _under_diversity and _form_attempt > 0 and (_form_attempt % 2) == 1:
                    _nf = "99999999"
                    if str(value) != _nf:
                        _log("EqRotate", f"{ff.selector}: FK {role_key} '{value}' -> '{_nf}' "
                             f"(not-found probe, attempt={_form_attempt})")
                        value = _nf
                        source = "eq_rotate"

        # Field-value store: reuse a higher-confidence value for this concept when the
        # current one is weak/empty, then record the (concept -> value) for later
        # similar fields. Selects/confirms keep their own value (already constrained).
        if concept and ff.field_type != "select" and source != "confirm_mirror":
            _entry = _value_store.get(concept)
            if isinstance(_entry, dict) and _entry.get("value"):
                _cur_rank = _FIELD_SOURCE_RANK.get(source, 1)
                _st_rank = _FIELD_SOURCE_RANK.get(str(_entry.get("source")), 1)
                if (not str(value).strip() or _cur_rank <= 1) and _st_rank > _cur_rank:
                    value = _entry["value"]
                    source = "store_reuse"
        if concept and str(value).strip():
            _form_filled_by_concept.setdefault(concept, value)
            _prev = _value_store.get(concept)
            if (
                not isinstance(_prev, dict)
                or _FIELD_SOURCE_RANK.get(source, 1) >= _FIELD_SOURCE_RANK.get(str(_prev.get("source")), 1)
            ):
                _value_store[concept] = {
                    "value": value,
                    "source": source,
                    "semantic_role": ff.semantic_role,
                }

        # Harvest real resource ids we actually used (identity <select> option that
        # exposes a real id, a vault credential, or an already-reused real id) so a
        # later identity text field on another form can reuse them. select values are
        # excluded from the concept store above, so this is their only capture path.
        if _resource_reuse and source in _TRUSTED_REAL_SOURCES:
            _resource_pool_add(ctx, _identity_role_key(ff), value)

        pair: Dict[str, str] = {"selector": ff.selector, "value": value}
        if source == "resource_reuse":
            # Trace resource types, never pool contents or credential values.
            pair["resource_refs"] = [canonicalize_semantic_role(ff.semantic_role)]
        if recipe_type == "native_select" or ff.field_type == "select":
            pair["type"] = "select"
        if recipe_type == "step_plan":
            pair["steps"] = _recipe_audit.get(ff.selector, {}).get("steps") or []
        if recipe_type == "type_enter":
            pair["press_enter"] = True
        if recipe_type == "code_editor_ace":
            pair["code_editor"] = "ace"
        elif recipe_type == "code_editor_codemirror":
            pair["code_editor"] = "codemirror"
        elif getattr(ff, 'code_editor', ''):
            pair["code_editor"] = ff.code_editor
        pairs.append(pair)
        filled_selectors.add(ff.selector)
        payload_key = ff.semantic_role if ff.semantic_role != "UNKNOWN" else ff.selector
        payload[payload_key] = value
        _log("Action", f"fill {ff.semantic_role} -> {ff.selector} (source={source})")
        try:
            from core import workflow_funnel as _funnel

            _funnel.mark(ctx, str(state.get("url", "") or ""), "filled")
        except Exception:
            pass

        # Mark this element as interacted in the graph
        if ctx.last_state_hash:
            site_map.mark_element_interacted(ctx.last_state_hash, ff.selector)

    if pairs:
        # Input-awareness: capture page state before fill for diff analysis
        _loop_ctx = getattr(ctx, '_loop_ctx', None)
        _sd = None
        if getattr(ctx, 'enable_input_awareness', True):
            _sd = _loop_ctx.snapshot_driver if _loop_ctx else None
        _snap_before = None
        if _sd:
            try:
                _snap_before = _sd.take_snapshot()
            except Exception:
                _sd = None  # page not accessible (mock driver), skip

        # Separate special interaction recipes from ordinary fill_many.
        step_pairs = [p for p in pairs if "steps" in p]
        failed_recipe_selectors = set()
        step_api_requests = []
        for pair in step_pairs:
            try:
                step_result = ctx.runtime.browser.execute_interaction_steps(pair["selector"], pair["value"], pair["steps"])
                step_extra = getattr(step_result, "extra", {}) or {}
                step_api_requests.extend(step_extra.get("api_requests", []))
                if not pair["steps"] or not step_result.success or step_extra.get("step_errors") or step_extra.get("has_api_failure"):
                    raise ValueError("Learned interaction plan failed")
            except Exception:
                failed_recipe_selectors.add(pair["selector"])
                audit = _recipe_audit[pair["selector"]]
                if _component_memory:
                    _component_memory.remember_failure(audit["signature"], audit["recipe_type"])
        fill_many_pairs = [p for p in pairs if not p.get("code_editor")
                           and ("steps" not in p or p["selector"] in failed_recipe_selectors)]
        enter_pairs = [p for p in fill_many_pairs if p.get("press_enter")]
        fill_many_pairs = [p for p in fill_many_pairs if not p.get("press_enter")]
        ce_pairs = [p for p in pairs if p.get("code_editor") and "steps" not in p]

        _budget_check(ctx, "before fill_many")
        result = ctx.runtime.browser.execute(ActionCommand(
            goal_id="fill_form", action_name="fill_many",
            params={"pairs": fill_many_pairs},
        )) if fill_many_pairs else type('R', (), {'extra': {}})()
        if step_api_requests:
            result.extra.setdefault("api_requests", []).extend(step_api_requests)
            result.extra["has_api_failure"] = result.extra.get("has_api_failure", False) or any(
                getattr(cr, "failed", False) or getattr(cr, "status", 0) >= 400 for cr in step_api_requests
            )

        try:
            if enter_pairs:
                _apply_type_enter_recipes(ctx, enter_pairs)
                extra_req = []
                drainer = getattr(ctx.runtime.browser, "drain_captured_requests", None)
                if callable(drainer):
                    extra_req = drainer() or []
                result.extra.setdefault("api_requests", [])
                result.extra["api_requests"].extend(extra_req)
                if extra_req:
                    result.extra["has_api_failure"] = result.extra.get("has_api_failure", False) or any(
                        getattr(cr, "failed", False) or getattr(cr, "status", 0) >= 400 for cr in extra_req
                    )
        except Exception as e:
            _log("CompMem", f"type+Enter recipe failed: {e}")
            if _component_memory:
                for pair in enter_pairs:
                    failed_recipe_selectors.add(pair["selector"])
                    audit = _recipe_audit.get(pair["selector"])
                    if audit:
                        _component_memory.remember_failure(audit["signature"], audit["recipe_type"])

        if ce_pairs:
            page = ctx.runtime.browser.page
            for cep in ce_pairs:
                try:
                    _fill_code_editor_pairs(page, [cep])
                except Exception as e:
                    failed_recipe_selectors.add(cep["selector"])
                    _log("CodeEditor", f"Failed to fill {cep['code_editor']} editor {cep['selector']}: {e}")
                    if _component_memory:
                        audit = _recipe_audit.get(cep["selector"])
                        if audit:
                            _component_memory.remember_failure(audit["signature"], audit["recipe_type"])

        # Angular datepickers just filled as plain text still have an unset ng-model
        # (a Date object), so a 'Continue'/submit gate stays ng-disabled. Correct the
        # model through the framework right after the text fill — no-op unless real
        # Angular date inputs are present, so non-Angular date fields are unaffected.
        if fill_many_pairs:
            _sweep_angular_datepickers(ctx)

        if _component_memory:
            for pair in pairs:
                if pair["selector"] in failed_recipe_selectors:
                    continue
                audit = _recipe_audit.get(pair["selector"])
                if not audit:
                    continue
                if audit["recipe_type"] == "native_fill" and audit["source"] == "builtin":
                    continue
                _component_memory.remember_success(
                    audit["signature"],
                    audit["recipe_type"],
                    source=audit["source"],
                    steps=audit.get("steps"),
                )

        # Input-awareness: lightweight diff analysis for fill actions.
        # Detects live-validation errors without misinterpreting DOM churn
        # (autocomplete, character counters, tip text) as state transitions.
        if _sd and _snap_before:
            try:
                _sd._settle_input(_sd._get_page())
                _snap_after = _sd.take_snapshot()
                _fill_diff = _sd._analyse_input_diff(_snap_before, _snap_after)
                if _fill_diff.verdict == DiffVerdict.INPUT_ERROR:
                    _log("InputAware", f"Validation error during fill: {_fill_diff.diff_text[:200]}")
                    # Record failure in constraint memory for adaptive retry. Skip when
                    # the message is a page-wide business/dependency rule (binds to no
                    # field) and skip <select> fields (no length/format failure mode) —
                    # otherwise an unsatisfiable per-field constraint loops SubmitBlock.
                    if _strategy and _fill_diff.diff_text and not _is_page_wide_validation_message(_fill_diff.diff_text):
                        _select_sels = {p["selector"] for p in pairs if p.get("type") == "select"}
                        for sel in filled_selectors:
                            if sel in _select_sels:
                                continue
                            val_used = next(
                                (p["value"] for p in pairs if p["selector"] == sel), ""
                            )
                            _ht = next((ff.field_type for ff in perception.form_fields
                                        if ff.selector == sel), "")
                            _strategy.on_input_error(sel, val_used, _fill_diff.diff_text[:200], _ht)
                elif _fill_diff.verdict == DiffVerdict.SUCCESS_NAVIGATED:
                    _log("InputAware", f"Unexpected navigation during fill: {_snap_before.url} → {_snap_after.url}")
                    ctx._fill_navigated = True
                else:
                    _log("InputAware", "Fill completed — DOM churn from input (expected)")
                    # Clear active errors for filled selectors on success
                    if _strategy:
                        for sel in filled_selectors:
                            _strategy.memory.clear_error(sel)
            except Exception:
                pass

            # P-Diag: Per-field scoped diff — check each field's neighbourhood
            # for live-validation errors that the global diff might miss
            try:
                if _sd and _strategy and getattr(ctx, 'enable_scoped_diff', True):
                    for p_item in pairs:
                        sel = p_item["selector"]
                        # A <select> chooses from server-provided options; it has no
                        # length/format failure mode, so a validation message near it is
                        # always a business/dependency rule about another field. Binding
                        # it as a per-field constraint (e.g. TOO_SHORT via "minimum") is
                        # unsatisfiable and loops SubmitBlock — skip select fields.
                        if p_item.get("type") == "select":
                            continue
                        scoped_text = _sd.scoped_text_near(sel)
                        if scoped_text and _VALIDATION_ERROR_PATTERNS.search(scoped_text):
                            # Extract just the error portion
                            for line in scoped_text.splitlines():
                                line_s = line.strip()
                                if line_s and _VALIDATION_ERROR_PATTERNS.search(line_s):
                                    if _is_page_wide_validation_message(line_s):
                                        _log("ScopedDiff", f"{sel}: page-wide validation → '{line_s[:120]}'")
                                        break
                                    _log("ScopedDiff", f"{sel}: live error → '{line_s[:120]}'")
                                    _ht = next((ff.field_type for ff in perception.form_fields
                                                if ff.selector == sel), "")
                                    _strategy.on_input_error(sel, p_item["value"], line_s[:200], _ht)
                                    break
            except Exception:
                pass

        # --- Network side-effect monitoring on fills ---
        api_requests = result.extra.get("api_requests", [])
        has_api_failure = result.extra.get("has_api_failure", False)
        if api_requests:
            _log("Network", f"Fill triggered {len(api_requests)} API call(s)")
            for cr in api_requests:
                _log("Network", f"  {cr.method} {cr.url} -> status={cr.status} failed={cr.failed}")
        if has_api_failure:
            _log("Network", "WARNING: API failure detected after fill — marking UNSUCCESSFUL")

        # --- Field dependency awareness ---
        # Re-perceive after fill to detect new errors or new fields
        post_fill_state = ctx.runtime.browser.observe_state()
        post_perception = ctx.perceptor.perceive(post_fill_state)

        # A create/submit that navigates often redirects to the new object's page
        # (…?storyId=42) — harvest that real id so a later reference form can use it.
        if _resource_reuse:
            _harvest_ids_from_url(ctx, str(post_fill_state.get("url", "")))

        # Check for new error signals after filling (page-level awareness only)
        if post_perception.error_signals:
            for err in post_perception.error_signals:
                _log("FieldDep", f"Error after fill: '{err.message}' (type={err.error_type})")
            # NOTE: Do NOT record page-level error_signals in per-field
            # ConstraintMemory — they are page-wide (e.g. account_locked,
            # captcha, rate-limit) and not attributable to individual fields.
            # Field-level errors are already captured by the diff-based
            # INPUT_ERROR path above.
            # Record causal relationship: filling these fields caused errors
            if ctx.last_state_hash:
                for sel in filled_selectors:
                    site_map.mark_element_interacted(ctx.last_state_hash, sel)

        # Check for new fields appearing after fill (dynamic form expansion)
        pre_selectors = {ff.selector for ff in perception.form_fields}
        post_selectors = {ff.selector for ff in post_perception.form_fields}
        new_fields = post_selectors - pre_selectors
        if new_fields:
            _log("FieldDep", f"New fields appeared after fill: {new_fields}")
            # Re-register elements to capture newly appeared fields
            from strategies.exploration import _register_page_elements
            _register_page_elements(ctx, post_fill_state)

    # --- P42: File Upload Handling ---
    _handle_file_inputs(ctx, perception, site_map)

    # Track last filled selector so _submit_form P40-Auto can find parent <form>
    # Prefer PASSWORD/EMAIL/NAME fields as the anchor (most likely in target form)
    if pairs:
        _anchor_sel = None
        _role_priority = {"PASSWORD": 4, "CONFIRM_PASSWORD": 3, "EMAIL": 2, "NAME": 1}
        _best_prio = -1
        for p_item in pairs:
            role = next((ff.semantic_role for ff in perception.form_fields
                         if ff.selector == p_item["selector"]), "")
            prio = _role_priority.get(role, 0)
            if prio > _best_prio:
                _best_prio = prio
                _anchor_sel = p_item["selector"]
        ctx._last_filled_selector = _anchor_sel or pairs[-1]["selector"]
        _log("P40-Anchor", f"Anchor selector for form-context submit: {ctx._last_filled_selector}")
    else:
        # Nothing was filled on this form — clear the anchor so the submit's P40-Auto
        # form-context lookup doesn't chase a PRIOR page's field (agilefant kept
        # hunting #changeToSelection / #objectIdInput on pages that don't have them).
        ctx._last_filled_selector = None

    return payload


# ---------------------------------------------------------------------------
# P42: File Upload Interaction — detect file inputs and inject test files
# ---------------------------------------------------------------------------

# Map of MIME accept patterns to test fixture files
_FILE_TYPE_MAP = {
    ".csv": "test.csv",
    "text/csv": "test.csv",
    ".txt": "test.csv",
    "text/plain": "test.csv",
}

_RESOURCES_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources")


def _get_test_file_for_input(accept_attr: str) -> Optional[str]:
    """Given an ``accept`` attribute value, find a matching test fixture file."""
    if not accept_attr:
        # Default: provide CSV (most common import format)
        csv_path = os.path.join(_RESOURCES_DIR, "test.csv")
        return csv_path if os.path.exists(csv_path) else None

    for pattern, filename in _FILE_TYPE_MAP.items():
        if pattern in accept_attr.lower():
            path = os.path.join(_RESOURCES_DIR, filename)
            if os.path.exists(path):
                return path
    return None


def _handle_file_inputs(
    ctx: AgentContext, perception: Perception, site_map: DirectedGraph,
) -> int:
    """Detect input[type='file'] and inject test files via Playwright.

    Returns count of file inputs handled.
    """
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return 0
    page = browser.page
    handled = 0

    # Re-auth/login/register flows should never inherit uploads from a stale modal.
    if getattr(perception, "page_type", None) in (PageType.LOGIN_FORM, PageType.REGISTER_FORM):
        return 0

    # Check perception for file inputs
    file_fields = [ff for ff in perception.form_fields if ff.field_type == "file"]

    # Also scan DOM directly for file inputs not found by perception
    try:
        dom_file_inputs = page.query_selector_all("input[type='file']")
        seen_selectors = {ff.selector for ff in file_fields}
        for el in dom_file_inputs:
            try:
                if not el.is_visible():
                    continue
            except Exception:
                continue
            el_id = el.get_attribute("id") or ""
            el_name = el.get_attribute("name") or ""
            sel = f"#{el_id}" if el_id else (f"input[name='{el_name}']" if el_name else "")
            if sel and sel not in seen_selectors:
                seen_selectors.add(sel)
                file_fields.append(FormField(
                    selector=sel, field_type="file",
                    name=el_name, semantic_role="FILE_UPLOAD",
                ))
    except Exception:
        pass

    for ff in file_fields:
        accept = ""
        try:
            el = page.query_selector(ff.selector)
            if el:
                accept = el.get_attribute("accept") or ""
        except Exception:
            pass

        test_file = _get_test_file_for_input(accept)
        if not test_file:
            _log("P42-Upload", f"No test file available for {ff.selector} (accept={accept})")
            continue

        _log("P42-Upload", f"Injecting file '{os.path.basename(test_file)}' into {ff.selector}")
        result = browser.execute(ActionCommand(
            goal_id="file_upload", action_name="set_input_files",
            params={"selector": ff.selector, "files": [test_file]},
        ))
        if result.success:
            handled += 1
            if ctx.last_state_hash:
                site_map.mark_element_interacted(ctx.last_state_hash, ff.selector)

    if handled > 0:
        _log("P42-Upload", f"Injected {handled} test file(s)")

    return handled


# ── Form completeness: fill required fields the main loop left empty ─────────
# The per-perception fill loop can leave a required field empty (perception miss,
# namespaced ids collapsing to a shared selector like customer.address.* -> #address,
# or a spent re-attempt). Submitting then hits an "is required" wall the one-field-at-
# a-time error repair can never clear. This pre-submit sweep works on the LIVE DOM, so
# it fixes the symptom regardless of the cause and generalises across AUTs.
# NB: we deliberately do NOT gate on the HTML `required` attribute — server-side
# validated apps (Parabank/Struts, most Java/PHP forms) mark nothing `required` in
# the DOM yet still reject "is required" from the server. We instead fill every empty
# fillable control *within the target <form>* (the form of the just-filled field, else
# the form with the most empty controls), excluding search/filter boxes.
_SWEEP_FIND_EMPTY_JS = r"""
(hintSel) => {
  const searchy = (el) => {
    const s = ((el.name||'')+' '+(el.id||'')+' '+(el.placeholder||'')+' '+
               (el.getAttribute('aria-label')||'')).toLowerCase();
    return el.type === 'search' || el.getAttribute('role') === 'search' ||
           /(^|[^a-z])search([^a-z]|$)|(^|[^a-z])query([^a-z]|$)|(^|[^a-z])filter([^a-z]|$)/.test(s);
  };
  const fillable = (el) => {
    const t = ((el.type || el.tagName) + '').toLowerCase();
    if (['hidden','submit','button','reset','image','file','checkbox','radio'].includes(t)) return false;
    if (el.disabled || el.readOnly) return false;
    const st = window.getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return false;
    if (searchy(el)) return false;
    const isSel = el.tagName.toLowerCase() === 'select';
    return isSel ? (el.value === '' || el.value == null)
                 : (el.value == null || (el.value + '').trim() === '');
  };
  let form = null;
  if (hintSel) { try { const h = document.querySelector(hintSel); if (h) form = h.closest('form'); } catch (e) {} }
  if (!form) {
    // Pages can carry several <form>s (parabank billpay.htm has 4: payee form + nav/search).
    // Prefer a SUBMITTABLE form (one with a submit control) that still has empty fillable
    // fields — that is the form about to be posted — over a stray nav/search form that would
    // otherwise win the raw max-empty tiebreak and leave the real form's required fields blank.
    const forms = [...document.querySelectorAll('form')];
    const submittable = forms.filter((f) => f.querySelector(
      'input[type=submit],button[type=submit],button:not([type]),input[type=image]'));
    const pool = submittable.length ? submittable : forms;
    let best = -1;
    for (const f of pool) {
      const n = [...f.querySelectorAll('input,select,textarea')].filter(fillable).length;
      if (n > best) { best = n; form = f; }
    }
  }
  if (!form) return [];   // no <form> scope → don't touch stray page inputs
  const out = [];
  for (const el of form.querySelectorAll('input, select, textarea')) {
    if (!fillable(el)) continue;
    let sel = '';
    if (el.id) { try { sel = '#' + CSS.escape(el.id); } catch (e) { sel = ''; } }
    if (!sel && el.name) sel = el.tagName.toLowerCase() + '[name="' + el.name + '"]';
    if (!sel) continue;
    const t = ((el.type || el.tagName) + '').toLowerCase();
    const opts = el.tagName.toLowerCase() === 'select' ? [...el.options].map(o => o.value) : [];
    out.push({selector: sel, type: t, name: el.name || '', id: el.id || '',
              placeholder: el.placeholder || '', options: opts});
  }
  return out;
}
"""


class _PoolFieldShim:
    """Minimal FormField-like carrier so a live-DOM field dict can reuse
    _identity_role_key / _terminal_token (which read .name / .selector)."""
    __slots__ = ("name", "selector")

    def __init__(self, name: str, selector: str) -> None:
        self.name = name
        self.selector = selector


def _completeness_value(field: Dict[str, Any]) -> str:
    """A type-appropriate value to satisfy a required field's presence check. Kept
    generic (by input TYPE, not domain nouns) — enough to clear "is required" so the
    form can commit; format/equivalence refinement happens on later attempts."""
    t = str(field.get("type") or "text")
    if t == "select":
        for o in (field.get("options") or []):
            if o and str(o).strip() and str(o).strip() not in ("0", "-1"):
                return str(o)
        opts = [o for o in (field.get("options") or []) if o and str(o).strip()]
        return str(opts[-1]) if opts else ""
    if t == "email":
        return "test@example.com"
    if t == "number":
        return "100"
    if t == "date":
        return "2025-01-15"
    if t == "tel":
        return "5551234567"
    if t == "password":
        return "Passw0rd!42"
    if t == "url":
        return "http://example.com"
    return "Test"


_ANGULAR_DATEPICKER_SWEEP_JS = r"""() => {
  if (!window.angular) return 0;
  let $parse;
  try { $parse = angular.element(document).injector().get('$parse'); } catch (e) { return 0; }
  const now = new Date();
  const begin = new Date(now.getTime() + 7 * 864e5); begin.setHours(9, 0, 0, 0);
  const end = new Date(now.getTime() + 9 * 864e5); end.setHours(17, 0, 0, 0);
  let n = 0;
  const inputs = Array.prototype.slice.call(document.querySelectorAll('input[ng-model]')).filter(function (e) {
    const ng = e.getAttribute('ng-model') || '';
    return e.offsetParent && !e.disabled &&
      (e.hasAttribute('bs-datepicker') || /date/i.test(e.id) || /date/i.test(ng)) &&
      !((e.value || '').trim());
  });
  inputs.forEach(function (el) {
    try {
      const expr = el.getAttribute('ng-model');
      const sc = angular.element(el).scope();
      if (!sc || !expr) return;
      const sig = (expr + ' ' + (el.id || '') + ' ' + (el.name || ''));
      const val = /end|until|fin|stop|to\b/i.test(sig) ? end : begin;
      sc.$apply(function () { $parse(expr).assign(sc, val); });
      n++;
    } catch (e) {}
  });
  return n;
}"""


def _sweep_angular_datepickers(ctx: AgentContext) -> int:
    """Fill Angular datepicker inputs (e.g. AngularStrap bs-datepicker) that native text
    fill cannot drive: typing sets the DOM value but not the ng-model Date object, so a
    downstream 'next'/'continue' button stays ng-disabled and the (often multi-step) form
    can never be submitted. Detected by the widget signature (bs-datepicker attribute or a
    date-typed ng-model), not by AUT — the recipe applies to any Angular date widget. Each
    empty date input's ng-model is set to a valid future Date through the framework
    ($parse assign). Returns the count filled. Kill switch ANGULAR_DATEPICKER_SWEEP=0."""
    if os.environ.get("ANGULAR_DATEPICKER_SWEEP", "1").strip().lower() in ("0", "false", "no", "off"):
        return 0
    driver = getattr(ctx.runtime, "browser", None)
    page = getattr(driver, "page", None)
    if page is None:
        return 0
    try:
        n = int(page.evaluate(_ANGULAR_DATEPICKER_SWEEP_JS) or 0)
    except Exception:
        return 0
    if n:
        _log("DatepickerSweep", f"filled {n} Angular datepicker field(s) via ng-model")
    return n


def _sweep_required_empty_fields(ctx: AgentContext, scope_selector: str = "") -> int:
    """Fill every visible, enabled, empty fillable control in the target <form> just
    before submit (server-validated forms don't set HTML `required`, so we can't gate
    on it). Returns the count filled. Kill switch FORM_COMPLETENESS_SWEEP=0.

    scope_selector: anchor of the form being submitted (e.g. the submit container). When
    given it pins the sweep to THAT form instead of _last_filled_selector's form — the
    fix for multi-form pages (parabank billpay.htm has 4 forms) where the stale
    last-filled hint or the max-empty tiebreak scoped to the wrong form and the real
    payee form was posted empty ('Payee name is required')."""
    if os.environ.get("FORM_COMPLETENESS_SWEEP", "1").strip().lower() in ("0", "false", "no", "off"):
        return 0
    driver = getattr(ctx.runtime, "browser", None)
    page = getattr(driver, "page", None)
    if page is None:
        return 0
    try:
        url = str(page.url or "")
    except Exception:
        url = ""
    # Never sweep-fill auth/account/config records (editing the logged-in admin's own
    # fields broke login once — same guard the inline-edit/create scans use).
    if url and _EDIT_UNSAFE_URL_RE.search(url):
        return 0
    hint = str(scope_selector or "") or str(getattr(ctx, "_last_filled_selector", "") or "")
    try:
        fields = page.evaluate(_SWEEP_FIND_EMPTY_JS, hint) or []
    except Exception:
        return 0
    filled = 0
    for f in fields[:25]:
        sel = str(f.get("selector") or "")
        if not sel:
            continue
        # A reference (foreign-key) field — account number, payee, owner — must get a
        # REAL id the backend knows (producer→consumer reuse), never a synthetic "Test".
        # Fill it only if the resource pool already holds one; otherwise leave it (a
        # junk id fails validation just as an empty one does, and pollutes the pool).
        _role = _identity_role_key(_PoolFieldShim(str(f.get("name") or ""), sel))
        if _role:
            val = _resource_pool_get(ctx, _role) or ""
            if not val:
                continue
        else:
            val = _completeness_value(f)
        if not val:
            continue
        try:
            if str(f.get("type")) == "select":
                page.select_option(sel, val)
            else:
                page.fill(sel, val)
            try:
                driver._commit_field_events(page, sel)
            except Exception:
                pass
            filled += 1
            _src = f"pool:{_role}" if _role else str(f.get("type"))
            _log("FormComplete", f"swept empty field {sel} <- {val!r} ({_src})")
        except Exception:
            continue
    if filled:
        _log("FormComplete", f"completeness sweep filled {filled} empty form field(s)")
    return filled


# ── Confirm-field final sync ─────────────────────────────────────────────────
# A confirm/verify/repeat field must equal its base field's FINAL value. The base
# field can change AFTER the confirm was first mirrored (e.g. resource-reuse swaps
# payee.accountNumber to a real id in the main fill loop, but verifyAccount already
# mirrored the pre-swap value → mismatch → server rejects). So just before submit we
# re-read the live DOM and re-sync every confirm field to its base's current value.
_CONFIRM_MARKER_RE = re.compile(r"verif|confirm|repeat|retype|again", re.IGNORECASE)
_SWEEP_ALL_INPUTS_JS = r"""
(hintSel) => {
  let form = null;
  if (hintSel) { try { const h = document.querySelector(hintSel); if (h) form = h.closest('form'); } catch (e) {} }
  if (!form) { let best = -1; for (const f of document.querySelectorAll('form')) {
      const n = f.querySelectorAll('input,select,textarea').length; if (n > best) { best = n; form = f; } } }
  if (!form) return [];
  const out = [];
  for (const el of form.querySelectorAll('input, textarea')) {
    const t = ((el.type || el.tagName) + '').toLowerCase();
    if (['hidden','submit','button','reset','image','file','checkbox','radio'].includes(t)) continue;
    let sel = ''; if (el.id) { try { sel = '#' + CSS.escape(el.id); } catch (e) {} }
    if (!sel && el.name) sel = el.tagName.toLowerCase() + '[name="' + el.name + '"]';
    out.push({key: ((el.name || el.id || '') + '').toLowerCase(), selector: sel, value: el.value || ''});
  }
  return out;
}
"""


def _is_confirm_key(key: str) -> bool:
    return bool(_CONFIRM_MARKER_RE.search(key or ""))


def _confirm_base_token(key: str) -> str:
    """Base concept token a confirm field mirrors: 'verifyAccount'->'account',
    'repeatedPassword'->'password', 'confirmEmail'->'email'."""
    s = re.sub(r"verif(y|ied|ication)?|confirm(ation)?|repeated|repeat|retype|again", " ", key or "", flags=re.I)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    parts = [p for p in s.split() if p]
    return parts[-1] if parts else ""


def _sync_confirm_fields(ctx: AgentContext) -> int:
    """Re-sync every confirm/verify/repeat field to its base field's CURRENT DOM value,
    just before submit. Generic (no per-AUT names). Kill switch shares the sweep's."""
    if os.environ.get("FORM_COMPLETENESS_SWEEP", "1").strip().lower() in ("0", "false", "no", "off"):
        return 0
    driver = getattr(ctx.runtime, "browser", None)
    page = getattr(driver, "page", None)
    if page is None:
        return 0
    try:
        url = str(page.url or "")
    except Exception:
        url = ""
    if url and _EDIT_UNSAFE_URL_RE.search(url):
        return 0
    hint = str(getattr(ctx, "_last_filled_selector", "") or "")
    try:
        inputs = page.evaluate(_SWEEP_ALL_INPUTS_JS, hint) or []
    except Exception:
        return 0
    bases = [f for f in inputs if not _is_confirm_key(f.get("key", ""))]
    synced = 0
    for f in inputs:
        k = f.get("key", "")
        if not _is_confirm_key(k):
            continue
        bt = _confirm_base_token(k)
        if not bt:
            continue
        base = next((b for b in bases if b.get("key", "").endswith(bt) or bt in b.get("key", "")), None)
        sel = f.get("selector") or ""
        if not base or not sel:
            continue
        bv = str(base.get("value", "") or "")
        if not bv or f.get("value", "") == bv:
            continue
        try:
            page.fill(sel, bv)
            try:
                driver._commit_field_events(page, sel)
            except Exception:
                pass
            synced += 1
            _log("FormComplete", f"synced confirm {sel} <- base '{base.get('key')}' = {bv[:16]!r}")
        except Exception:
            continue
    return synced


def _debug_dump_billpay_submit(ctx: AgentContext, phase: str, captured: Any = None) -> None:
    """TEMP agent-context instrumentation — REMOVE after billpay diagnosis. Observation
    only (no behavior change): when the AGENT submits billpay, log the actual field
    values it holds (PRE) and the requests fired + server response (POST). Kill switch
    BILLPAY_DEBUG=0."""
    if os.environ.get("BILLPAY_DEBUG", "1").strip().lower() in ("0", "false", "off"):
        return
    try:
        page = ctx.runtime.browser.page
        url = str(page.url or "")
    except Exception:
        return
    if "billpay" not in url.lower():
        return
    if phase == "pre":
        try:
            vals = page.evaluate(
                "() => { const o={}; const f=document.querySelector('form');"
                " for (const el of (f||document).querySelectorAll('input,select,textarea')) {"
                "   const t=((el.type||el.tagName)+'').toLowerCase();"
                "   if(['hidden','submit','button','reset'].includes(t)) continue;"
                "   o[el.name||el.id||'?'] = (el.value||''); } return o; }"
            )
            _log("BillpayDbg", f"PRE-SUBMIT field values: {vals}")
        except Exception as e:
            _log("BillpayDbg", f"pre dump err: {e}")
    else:
        reqs = [f"{getattr(r,'method','')} {(getattr(r,'url','') or '').split('/parabank')[-1][:130]}"
                for r in (captured or [])]
        _log("BillpayDbg", f"POST-SUBMIT requests: {reqs}")
        try:
            body = page.inner_text("body")
            hits = [l.strip() for l in body.split("\n") if l.strip() and any(
                k in l.lower() for k in ("required", "error", "complete", "invalid", "sent to", "not found"))][:6]
            _log("BillpayDbg", f"POST-SUBMIT page result: {hits}")
        except Exception:
            pass


def _record_submit_write_effect(ctx: AgentContext, from_result: Any = None) -> None:
    """Record whether the submit that just fired produced a real write side-effect
    (a create/save/update POST), so the post-submit checker can distinguish a
    genuine commit from a *silent no-op* (a submit that changed nothing).

    Generic and AUT-agnostic: it reuses the write-vs-read effect gate
    (`_is_save_request`) over the driver's captured XHR/fetch traffic.  When the
    submit went through the driver's ``execute`` path the requests are already
    drained into ``from_result.extra``; for the direct-click paths we drain the
    driver's rolling capture buffer here."""
    try:
        if from_result is not None:
            captured = (getattr(from_result, "extra", {}) or {}).get("api_requests") or []
        else:
            captured = ctx.runtime.browser.drain_captured_requests()
    except Exception:
        captured = []
    _debug_dump_billpay_submit(ctx, "post", captured)   # TEMP billpay diagnosis
    writes = [
        r for r in captured
        if _is_save_request(r) and not _AUTH_URL_RE.search(str(getattr(r, "url", "") or ""))
    ]
    ctx._last_submit_committed = bool(writes)
    try:
        from core import workflow_funnel as _wf

        _cur = str(getattr(getattr(ctx.runtime, "browser", None), "page", None).url or "")
        # "submitted" = a submit attempt was evaluated; "committed" = a write
        # landed. Keeping them apart is the whole point: they used to share
        # one name, so "submitted but nothing happened" read as "advanced".
        _wf.mark(ctx, _cur, "submitted")
        if writes:
            _wf.mark(ctx, _cur, "committed")
    except Exception:
        pass
    ctx._last_submit_write_effects = [getattr(r, "url", "") for r in writes]
    if writes:
        names = [((getattr(r, "url", "") or "").split("?")[0].rsplit("/", 1)[-1]) for r in writes]
        _log("SubmitEffect", f"Submit committed {len(writes)} write(s): {names[:4]}")
        # Breadth-first: remember this form's write path is being exercised so the
        # decision layer can stop resurrecting it once saturated.
        try:
            cur_url = ctx.runtime.browser.page.url
        except Exception:
            cur_url = ""
        key = (cur_url or "").split("?")[0].split("#")[0].rstrip("/")
        # The ledger key is the PAGE url at commit time -- a write that fires while the
        # agent stands on an auth page must not enter the ledger either (login.htm got
        # keyed this way in the 0553 run -> diversity targeted it -> navigate-bounce loop).
        if key and _AUTH_URL_RE.search(key):
            key = ""
        if key:
            ctx._committed_write_urls[key] = ctx._committed_write_urls.get(key, 0) + 1
            _log("SubmitEffect", f"Write-path commits on {key.rsplit('/',1)[-1]}: "
                 f"{ctx._committed_write_urls[key]}")
            # Coverage-aware saturation bookkeeping (generalizes the raw count cap): track
            # how many consecutive commits on this form added NO coverage. A form whose
            # commits keep paying off (agilefant story-create rendering new backlog code)
            # never saturates; one that stopped (parabank's 2nd+ createAccount) does. No
            # per-AUT limit — the coverage signal decides.
            try:
                _cov_now = float(ctx.runtime.blackbox_coverage_tracker.current_line_pct())
            except Exception:
                _cov_now = 0.0
            _prog = getattr(ctx, "_write_cov_progress", None)
            if not isinstance(_prog, dict):
                ctx._write_cov_progress = {}
                _prog = ctx._write_cov_progress
            _st = _prog.get(key) or {"no_gain": 0, "cov_at_gain": -1.0}
            if _st["cov_at_gain"] < 0 or _cov_now > _st["cov_at_gain"] + 1e-6:
                _st["no_gain"] = 0                 # this commit advanced coverage
                _st["cov_at_gain"] = _cov_now
            else:
                _st["no_gain"] = int(_st.get("no_gain", 0)) + 1
            _prog[key] = _st
            _detect_config_mode_switch(ctx, key)
    else:
        _log("SubmitEffect", "Submit produced no write side-effect (candidate silent no-op)")


def _detect_config_mode_switch(ctx: AgentContext, key: str) -> None:
    """Config-mode-switch detection (generalized, no per-AUT markers): when a COMMITTED
    form's enumerated field (a <select>) carries a different value than that form's
    previous commit, the app may have switched an operating MODE — parabank admin.htm's
    loan processor (local/JMS/WS) or data-access mode (SOAP/REST/JDBC) swap in entire
    parallel implementation stacks. Two reactions, both aimed at re-executing known
    flows under the new mode: (1) reset write-saturation on every OTHER committed form
    so transfer/billpay/… may commit again down the new stack; (2) schedule an immediate
    fresh-context refresh so re-rendering + replay run against the new mode. Evidence
    discipline is preserved — this only fires on a real committed enum-value delta.
    Kill switch CONFIG_SWITCH_RESATURATION=0 (default OFF; online-attention forces on)."""
    pend = (getattr(ctx, "_pending_enum_payload", {}) or {}).get(key) or {}
    if not pend:
        return
    # Config-affordance recording (always on, for the agentic lever selector): a committed
    # form whose enum (select) options are SYMBOLIC constants (non-numeric, e.g. jms/ws,
    # SOAP/REST) is a mode selector — the agent can vary it to reach a parallel stack.
    # Numeric values (account ids) are data references, not modes. No per-AUT markers.
    if any(not str(v or "").strip().isdigit() and str(v or "").strip() for v in pend.values()):
        forms = getattr(ctx, "_config_capable_forms", None)
        if not isinstance(forms, set):
            ctx._config_capable_forms = set()
            forms = ctx._config_capable_forms
        forms.add(key)
    # Externalized config MODE state (parallel to _current_role, ALWAYS tracked): the
    # currently-committed symbolic-enum values + per-selector the set of modes exercised.
    # Lets the agent (and launcher) SEE the active mode and which remain untried, so the
    # agentic lever cycles modes systematically. Independent of the resaturation reaction.
    cur_mode = getattr(ctx, "_current_config_mode", None)
    if not isinstance(cur_mode, dict):
        ctx._current_config_mode = {}
        cur_mode = ctx._current_config_mode
    seen = getattr(ctx, "_config_modes_seen", None)
    if not isinstance(seen, dict):
        ctx._config_modes_seen = {}
        seen = ctx._config_modes_seen
    for sel, val in pend.items():
        v = str(val or "").strip()
        if not v or v.isdigit():          # only symbolic values are "modes"
            continue
        prev_v = cur_mode.get(sel)
        cur_mode[sel] = v
        seen.setdefault(sel, set()).add(v)
        if prev_v is not None and prev_v != v:
            _log("ConfigMode", f"{sel.split('.')[-1].lstrip('#')}: {prev_v} -> {v} "
                 f"(modes tried: {sorted(seen[sel])})")
    if os.environ.get("CONFIG_SWITCH_RESATURATION", "0").strip().lower() not in ("1", "true", "yes", "on"):
        return
    if not isinstance(getattr(ctx, "_committed_enum_payload", None), dict):
        ctx._committed_enum_payload = {}
    prev = ctx._committed_enum_payload.get(key)
    if isinstance(prev, dict) and prev:
        # Mode/data discriminator (generic): a MODE enum's options are symbolic
        # constants (jms/ws, SOAP/REST, a role name); a DATA enum's options are entity
        # ids (account 13344). A delta between two pure-numeric values is a data-
        # reference change (diversity's FK select sweep produces these every round) --
        # not a mode switch, and must not reset saturation or burn a refresh.
        def _is_entity_id(v: str) -> bool:
            return str(v or "").strip().isdigit()
        changed = [
            s for s, v in pend.items()
            if s in prev and prev.get(s) != v
            and not (_is_entity_id(v) and _is_entity_id(prev.get(s, "")))
        ]
        if changed:
            for other in list(ctx._committed_write_urls.keys()):
                if other != key:
                    ctx._committed_write_urls[other] = 0
            # keep the refresh write-counter consistent with the shrunken ledger
            ctx._ctx_refresh_seen_writes = sum(ctx._committed_write_urls.values())
            ctx._pending_context_refresh = True
            _log("ConfigSwitch",
                 f"enum field(s) {', '.join(changed[:3])} changed on committed "
                 f"{key.rsplit('/', 1)[-1]} — possible mode switch: write-saturation reset, "
                 f"fresh context scheduled (re-exercise flows under new mode)")
    ctx._committed_enum_payload[key] = dict(pend)


def _submit_form(ctx: AgentContext, state: Dict[str, Any],
                 container_selector: Optional[str] = None) -> bool:
    """Click the SUBMIT-like button found on the page.

    P40: When *container_selector* is provided, restrict the search to
    buttons within that container (e.g. a specific ``<form>`` element).
    This enables container-bound submission for multi-section pages.
    """
    _budget_check(ctx, "before submit_form")
    # Reset write-effect awareness for this submit attempt (None = unknown).
    ctx._last_submit_committed = None
    ctx._last_submit_write_effects = []
    # Angular datepicker widgets: native text fill leaves the ng-model (a Date object)
    # unset, so a 'continue'/'next' gate stays ng-disabled — set them through the
    # framework first (widget-type recipe, applies to any Angular date input).
    _sweep_angular_datepickers(ctx)
    # Form completeness: fill any required field the per-perception fill loop left
    # empty (namespaced-id selector collapse, perception miss, spent re-attempt) so we
    # don't submit into an "is required" wall the one-field-at-a-time repair can't clear.
    # Pass the submit container so the sweep pins the form being posted (multi-form pages).
    _sweep_required_empty_fields(ctx, scope_selector=container_selector or "")
    # ...then re-sync confirm/verify fields to their base's FINAL value (resource-reuse
    # may have swapped the base after the confirm first mirrored it → mismatch rejection).
    _sync_confirm_fields(ctx)
    _debug_dump_billpay_submit(ctx, "pre")   # TEMP billpay diagnosis
    site_map: DirectedGraph = ctx.runtime.site_map

    # --- Submit blocking: refuse to submit if unresolved INPUT_ERRORs exist ---
    try:
        _loop_ctx = getattr(ctx, '_loop_ctx', None)
        _strategy = getattr(_loop_ctx, 'input_strategy', None) if _loop_ctx else None
        if _strategy and isinstance(_strategy, InputStrategyManager) and _strategy.should_block_submit():
            constraints = _strategy.get_error_constraints()
            _log("SubmitBlock", f"Blocking submit — {len(constraints)} unresolved error(s):")
            for c in constraints[:5]:
                _log("SubmitBlock", f"  {c}")
            try:
                if _attempt_error_guided_refill(ctx, state, _strategy):
                    _log("SubmitBlock", "Applied adaptive refill for errored fields before retry")
            except Exception as refill_exc:
                _log("SubmitBlock", f"Adaptive refill skipped: {refill_exc}")
            return False
    except Exception:
        pass

    # P40: Container-bound submit — search within a specific form section
    if container_selector and hasattr(ctx.runtime.browser, 'page'):
        page = ctx.runtime.browser.page
        try:
            container = page.query_selector(container_selector)
            if container:
                btn, label, idx, total = _pick_rotating_form_action(
                    ctx, container, f"{_rotation_route_key(ctx)}|{container_selector}"
                )
                if btn:
                    full_sel = f"{container_selector} [{label}]"
                    _log("Action", f"click container-bound SUBMIT -> {full_sel}"
                                   + (f" (action {idx + 1}/{total})" if total > 1 else ""))
                    if ctx.last_state_hash:
                        site_map.mark_element_interacted(ctx.last_state_hash, full_sel)
                    btn.click()
                    try:
                        _settle(page, 5000)
                    except Exception:
                        pass
                    _record_submit_write_effect(ctx)
                    return True
        except Exception:
            pass
        # Fall through to global search if container search failed

    # P40-Auto: Auto-detect parent <form> of the last filled input and
    # submit within that form to avoid hitting a sibling form's button
    # (e.g. global search form vs registration form on the same page).
    _last_filled = getattr(ctx, '_last_filled_selector', None)
    if not container_selector and _last_filled and hasattr(ctx.runtime.browser, 'page'):
        page = ctx.runtime.browser.page
        try:
            # Locate the last filled element and walk up to its parent <form>
            _filled_el = page.query_selector(_last_filled)
            if _filled_el:
                _parent_form = _filled_el.evaluate("el => { const f = el.closest('form'); return f ? true : false; }")
                if _parent_form:
                    _form_handle = _filled_el.evaluate_handle("el => el.closest('form')")
                    if _form_handle:
                        btn, label, idx, total = _pick_rotating_form_action(
                            ctx, _form_handle.as_element(), _rotation_route_key(ctx)
                        )
                        if btn:
                            _log("Action", f"click form-context SUBMIT -> {_last_filled} >> [{label}]"
                                           + (f" (action {idx + 1}/{total})" if total > 1 else ""))
                            if ctx.last_state_hash:
                                site_map.mark_element_interacted(
                                    ctx.last_state_hash, f"form-of({_last_filled}) [{label}]")
                            btn.click()
                            try:
                                _settle(page, 5000)
                            except Exception:
                                pass
                            _record_submit_write_effect(ctx)
                            return True
                        # No standard submit control — try a JS/onclick commit button
                        # inside the form (parabank <input type="button" value="Send…">).
                        _commit_btn = _pick_form_commit_button(_form_handle.as_element())
                        if _commit_btn:
                            _log("Action", f"click form-context COMMIT -> {_last_filled} (js/onclick button)")
                            if ctx.last_state_hash:
                                site_map.mark_element_interacted(ctx.last_state_hash, f"form-of({_last_filled}) commit")
                            _commit_btn.click()
                            try:
                                _settle(page, 5000)
                            except Exception:
                                pass
                            _record_submit_write_effect(ctx)
                            return True
                    _log("P40-Auto", f"Form found for {_last_filled} but no visible submit button inside")
                else:
                    _log("P40-Auto", f"No parent <form> for {_last_filled}")
            else:
                _log("P40-Auto", f"Could not find element: {_last_filled}")
        except Exception as e:
            _log("P40-Auto", f"Exception in form-context submit: {e}")

    raw_html = str(state.get("html") or "")
    candidates = ctx.viewport.get_actionable_elements(raw_html, required_resources=[])
    explicit_submit_candidates = [
        candidate for candidate in candidates
        if _is_explicit_submit_candidate(candidate)
    ]
    match_target = "SUBMIT"
    if not explicit_submit_candidates:
        # Nothing on this page commits a record. Before giving up, look for a
        # control that produces an artifact instead — an export, a generated
        # report. Strictly a fallback: where a real Save exists it has already
        # been chosen above, so this cannot steal the submit slot from it.
        explicit_submit_candidates = [
            candidate for candidate in candidates
            if _is_artifact_producing_candidate(candidate)
        ]
        if explicit_submit_candidates:
            # Scored as EXPORT, not SUBMIT. Under SUBMIT these candidates match
            # none of its hints and, being often anchors, take the -2 link
            # penalty, so best_match returned None every time — measured at 15
            # fallbacks and 0 clicks in a 30-minute agilefant run, after which
            # the flow fell through to clicking the first button on the page.
            match_target = "EXPORT"
            _log("Action", f"no commit control here — trying {len(explicit_submit_candidates)} "
                           f"artifact-producing control(s) (export/report)")
    submit_match = ctx.matcher.best_match(explicit_submit_candidates, semantic_targets=[match_target])
    if submit_match:
        _log("Action", f"click SUBMIT -> {submit_match.selector} (score={submit_match.score})")
        if ctx.last_state_hash:
            site_map.mark_element_interacted(ctx.last_state_hash, submit_match.selector)

        # Input-awareness: snapshot before submit for diff analysis
        _loop_ctx = getattr(ctx, '_loop_ctx', None)
        _sd = _loop_ctx.snapshot_driver if _loop_ctx else None
        _snap_before = None
        _pre_errors = []
        if _sd:
            try:
                _snap_before = _sd.take_snapshot()
                if getattr(ctx, 'enable_error_scan', True):
                    _pre_errors = _sd.scan_error_containers()
            except Exception:
                _sd = None

        result = ctx.runtime.browser.execute(ActionCommand(
            goal_id="submit_form", action_name="click", params={"selector": submit_match.selector},
        ))

        # Input-awareness: full diff analysis after submit
        if _sd and _snap_before:
            try:
                _snap_after = _sd.take_snapshot()
                _submit_diff = _sd._analyse_diff(_snap_before, _snap_after)
                _log("InputAware", f"Submit verdict: {_submit_diff.verdict.value}")

                # P-Diag: Post-submit error container scan (toast / alert)
                if _submit_diff.verdict == DiffVerdict.FAILED_WITH_ERROR:
                    new_error = _sd.post_submit_error_scan(_pre_errors)
                    if new_error:
                        _log("PostSubmit", f"New error container: {new_error[:200]}")
                        if _submit_diff.diff_text:
                            _submit_diff = type(_submit_diff)(
                                verdict=_submit_diff.verdict,
                                before=_submit_diff.before,
                                after=_submit_diff.after,
                                diff_text=f"{_submit_diff.diff_text}\n{new_error}",
                            )
                        else:
                            _submit_diff = type(_submit_diff)(
                                verdict=_submit_diff.verdict,
                                before=_submit_diff.before,
                                after=_submit_diff.after,
                                diff_text=new_error,
                            )

                # P-Diag: text node count delta logging
                node_delta = _snap_after.visible_text_node_count - _snap_before.visible_text_node_count
                if node_delta != 0:
                    _log("TextNodes", f"Visible text node delta: {node_delta:+d} ({_snap_before.visible_text_node_count}→{_snap_after.visible_text_node_count})")

                if _loop_ctx and _submit_diff.verdict in (DiffVerdict.SUCCESS_NAVIGATED, DiffVerdict.SUCCESS_CONTENT_CHANGE):
                    from core.agent_logic import route_diff_result
                    route_diff_result(_loop_ctx, _submit_diff,
                        action_selector=submit_match.selector,
                        before_fp=_loop_ctx.graph.current_fingerprint or "")
                    # Clear constraint memory on successful navigation
                    _strat = getattr(_loop_ctx, 'input_strategy', None)
                    if _strat:
                        _strat.on_navigation_success()
            except Exception:
                pass

        _record_submit_write_effect(ctx, from_result=result)
        return result.success

    # Fallback: direct Playwright query for standard submit buttons.
    # Page-scoped rather than form-scoped, so it rotates too — this is the path
    # that fires when the page has no <form> around its controls, and it was
    # equally stuck on whichever button happened to come first in the document.
    if hasattr(ctx.runtime.browser, 'page'):
        page = ctx.runtime.browser.page
        try:
            btn, label, idx, total = _pick_rotating_form_action(
                ctx, page, f"page|{_rotation_route_key(ctx)}"
            )
            if btn:
                _log("Action", f"click SUBMIT (Playwright fallback) -> [{label}]"
                               + (f" (action {idx + 1}/{total})" if total > 1 else ""))
                if ctx.last_state_hash:
                    site_map.mark_element_interacted(ctx.last_state_hash, f"page [{label}]")
                btn.click()
                try:
                    _settle(page, 5000)
                except Exception:
                    pass
                # Was missing: this path returned without evaluating the submit,
                # so its clicks never reached the write-effect gate and never
                # appeared in the funnel as `submitted`. Five such clicks in a
                # 464-step round were invisible to every downstream check.
                _record_submit_write_effect(ctx)
                return True
        except Exception:
            pass

    # Fallback: look for any button/submit in perception
    perception = ctx.perceptor.perceive(state)
    for ff in perception.form_fields:
        if ff.field_type in ("submit", "button") and ff.selector:
            label = str(getattr(ff, "name", "") or "").strip().lower()
            if any(hint in label for hint in ("toggle navigation", "cancel", "back", "close", "delete", "remove")):
                continue
            _log("Action", f"click button -> {ff.selector} '{ff.name}'")
            if ctx.last_state_hash:
                site_map.mark_element_interacted(ctx.last_state_hash, ff.selector)

            # Input-awareness: snapshot before fallback submit
            _loop_ctx = getattr(ctx, '_loop_ctx', None)
            _sd = _loop_ctx.snapshot_driver if _loop_ctx else None
            _snap_before = None
            _pre_errors = []
            if _sd:
                try:
                    _snap_before = _sd.take_snapshot()
                    if getattr(ctx, 'enable_error_scan', True):
                        _pre_errors = _sd.scan_error_containers()
                except Exception:
                    _sd = None

            result = ctx.runtime.browser.execute(ActionCommand(
                goal_id="submit_form", action_name="click", params={"selector": ff.selector},
            ))

            # Input-awareness: full diff analysis after submit
            if _sd and _snap_before:
                try:
                    _snap_after = _sd.take_snapshot()
                    _submit_diff = _sd._analyse_diff(_snap_before, _snap_after)
                    _log("InputAware", f"Submit verdict: {_submit_diff.verdict.value}")

                    # P-Diag: Post-submit error container scan
                    if _submit_diff.verdict == DiffVerdict.FAILED_WITH_ERROR:
                        new_error = _sd.post_submit_error_scan(_pre_errors)
                        if new_error:
                            _log("PostSubmit", f"New error container: {new_error[:200]}")

                    # P-Diag: text node count delta
                    node_delta = _snap_after.visible_text_node_count - _snap_before.visible_text_node_count
                    if node_delta != 0:
                        _log("TextNodes", f"Visible text node delta: {node_delta:+d} ({_snap_before.visible_text_node_count}→{_snap_after.visible_text_node_count})")
                except Exception:
                    pass

            return result.success
    _think("SUBMIT button not found")
    return False


def _attempt_error_guided_refill(
    ctx: AgentContext,
    state: Dict[str, Any],
    strategy: InputStrategyManager,
) -> bool:
    active = strategy.memory.active_errors
    if not active:
        return False

    perception = ctx.perceptor.perceive(state)
    page = getattr(ctx.runtime.browser, "page", None)
    field_metas = extract_field_metadata(str(state.get("html") or ""), perception.form_fields, page)
    meta_map = {fm.selector: fm for fm in field_metas}
    categories = distinguish_same_role_fields(field_metas) if field_metas else {}

    pairs: List[Dict[str, str]] = []
    for ff in perception.form_fields:
        if ff.selector not in active:
            continue
        if ff.field_type in ("button", "submit", "hidden", "checkbox", "radio", "file"):
            continue
        fm = meta_map.get(ff.selector)
        if not fm:
            continue
        value = strategy.get_value_for_field(
            fm,
            categories.get(ff.selector),
            existing_generator=ctx.generator,
        )
        if not value:
            continue
        pair: Dict[str, str] = {"selector": ff.selector, "value": value}
        if ff.field_type == "select":
            pair["type"] = "select"
        pairs.append(pair)

    if not pairs:
        return False

    ctx.runtime.browser.execute(ActionCommand(
        goal_id="submit_block_refill",
        action_name="fill_many",
        params={"pairs": pairs},
    ))
    for pair in pairs:
        _log("SubmitRepair", f"refill {pair['selector']} with adaptive format-aware value")
    return True


# Commit/negative word sets for finding a form's submit control when it isn't a
# standard <input type=submit> (parabank uses <input type="button" onclick="…"
# value="Send Payment">). Positive words cover transaction verbs across apps;
# negatives exclude destructive / navigation buttons.
_COMMIT_BTN_POSITIVE = (
    "submit", "save", "confirm", "done", "next", "create", "add", "update",
    "send", "apply", "open", "transfer", "pay", "login", "log in", "sign in",
    "register", "continue", "proceed", "finish", "get", "find", "go", "book",
)
_COMMIT_BTN_NEGATIVE = (
    "cancel", "back", "close", "delete", "remove", "reset", "clear",
    "logout", "log out", "sign out", "toggle navigation", "menu", "navbar",
)


_FORM_ACTION_SELECTORS = ("button[type='submit']", "input[type='submit']", "button:not([type])")


def _rotation_route_key(ctx: AgentContext) -> str:
    """Route the rotation counter is scoped to. Falls back to a constant so a
    driver without a live page still rotates rather than freezing on button 0."""
    try:
        from core import workflow_funnel as _wf

        return _wf._route_of(str(ctx.runtime.browser.page.url or ""))
    except Exception:
        return "?"


def _form_action_buttons(form_element: Any) -> List[Any]:
    """Every visible control in this form that commits it, in DOM order.

    The submit paths used to resolve a form's button with `query_selector`, which
    returns the FIRST match — so a form offering several actions only ever had
    one of them pressed, on every visit, for the whole run, with no mechanism
    that could reach the others. Agilefant's timesheet form is the clean example:
    an `input[type=submit]` renders the report and `#generateTree_generateExcel`
    exports it, and across three rounds the export button was perceived 31, 39
    and 54 times and clicked zero times.

    Measured payoff on that form, however, is zero. A causal replay
    (scripts/verify_form_action_rotation.py) confirms rotation reaches the button
    and that it downloads a real agilefantTimesheet.xls — and then that the
    export adds +0 statements, because it re-runs the path the report button
    already covered (+18). It was also agilefant's only multi-action form. So
    this closes a structural hole in how forms are driven; it is not, on the
    evidence so far, a coverage win. Do not cite it as one.

    Destructive and abort controls are excluded: rotating onto a Cancel or Delete
    would throw the filled form away, or worse.
    """
    out: List[Any] = []
    for sel in _FORM_ACTION_SELECTORS:
        try:
            found = form_element.query_selector_all(sel) or []
        except Exception:
            continue
        for btn in found:
            try:
                if not btn.is_visible():
                    continue
                blob = " ".join([
                    str(btn.get_attribute("value") or ""),
                    str(btn.inner_text() or ""),
                    str(btn.get_attribute("aria-label") or ""),
                    str(btn.get_attribute("id") or ""),
                    str(btn.get_attribute("name") or ""),
                ]).lower()
            except Exception:
                continue
            if any(n in blob for n in _COMMIT_BTN_NEGATIVE):
                continue
            if any(prev is btn for prev in out):
                continue                    # the selectors overlap
            out.append(btn)
    return out


def _describe_action_button(btn: Any) -> str:
    for attr in ("id", "name", "value"):
        try:
            text = str(btn.get_attribute(attr) or "").strip()
        except Exception:
            text = ""
        if text:
            return text[:40]
    try:
        return (str(btn.inner_text() or "").strip() or "?")[:40]
    except Exception:
        return "?"


def _pick_rotating_form_action(ctx: AgentContext, form_element: Any, route_key: str):
    """Choose which of the form's action buttons to press this time.

    Index 0 on first contact, so single-action forms and the common case are
    untouched, and the primary Save is still what a form sees first. Each
    subsequent submit of the same form advances one place, so a form with three
    actions has exercised all three by its third visit. These pages are revisited
    8-39 times a run, so the rotation completes many times over.

    Returns (element, label, index, total) or (None, "", 0, 0).
    """
    if str(os.environ.get("DISABLE_FORM_ACTION_ROTATION", "")).strip().lower() in {"1", "true", "yes"}:
        buttons = _form_action_buttons(form_element)
        return (buttons[0], _describe_action_button(buttons[0]), 0, len(buttons)) if buttons else (None, "", 0, 0)

    buttons = _form_action_buttons(form_element)
    if not buttons:
        return None, "", 0, 0
    # Keyed by route plus the shape of the button set, so two different forms on
    # one page rotate independently and a re-rendered form keeps its place.
    key = f"{route_key}|{len(buttons)}|{_describe_action_button(buttons[0])}"
    state = getattr(ctx, "_form_action_rotation", None)
    if not isinstance(state, dict):
        state = {}
        ctx._form_action_rotation = state
    idx = int(state.get(key, 0)) % len(buttons)
    state[key] = idx + 1
    return buttons[idx], _describe_action_button(buttons[idx]), idx, len(buttons)


def _pick_form_commit_button(form_element: Any) -> Any:
    """Within a <form>, find a commit button that the strict submit selectors miss —
    a JS/onclick <input type="button">, <button type="button">, image submit, or a
    button-styled link. Returns a visible ElementHandle or None. Excludes cancel/
    reset/logout-style controls; prefers commit-word matches, else the sole candidate."""
    try:
        cands = form_element.query_selector_all(
            "input[type='button'], button[type='button'], input[type='image'], "
            "a.button, a.btn, [role='button']"
        )
    except Exception:
        return None
    fallback = None
    seen = 0
    for b in cands or []:
        try:
            if not b.is_visible():
                continue
            blob = " ".join([
                str(b.get_attribute("value") or ""),
                str(b.inner_text() or ""),
                str(b.get_attribute("aria-label") or ""),
                str(b.get_attribute("id") or ""),
                str(b.get_attribute("name") or ""),
            ]).lower()
        except Exception:
            continue
        if any(n in blob for n in _COMMIT_BTN_NEGATIVE):
            continue
        if any(pw in blob for pw in _COMMIT_BTN_POSITIVE):
            return b
        seen += 1
        if fallback is None:
            fallback = b
    # Only fall back to an unlabelled button if it's the single candidate (avoid
    # guessing among several).
    return fallback if seen == 1 else None


def _is_explicit_submit_candidate(candidate: Dict[str, str]) -> bool:
    """Return True only for controls that are explicitly submit-like."""
    tag = str(candidate.get("tag") or "").strip().lower()
    input_type = str(candidate.get("type") or "").strip().lower()
    text_blob = " ".join(
        [
            str(candidate.get("text") or ""),
            str(candidate.get("value") or ""),
            str(candidate.get("aria_label") or ""),
            str(candidate.get("name") or ""),
            str(candidate.get("id") or ""),
        ]
    ).lower()

    negative_hints = (
        "toggle navigation", "menu", "navbar", "cancel", "back", "close",
        "delete", "remove", "reset", "clear", "search", "filter",
    )
    if any(hint in text_blob for hint in negative_hints):
        return False
    positive_hints = (
        "submit", "save", "confirm", "done", "next", "create", "add",
        "update", "send", "apply",
    )
    if tag == "button":
        return input_type == "submit" or any(hint in text_blob for hint in positive_hints)
    if tag == "input" and input_type in {"submit", "button", "image"}:
        return True
    if tag == "a" and any(hint in text_blob for hint in ("submit", "save", "confirm", "done", "next")):
        return True
    return False


# Verbs for controls whose outcome is a produced artifact rather than a saved
# record. They are NOT in positive_hints above, because on a form that also has
# a Save they must never win the submit slot.
_ARTIFACT_VERB_HINTS = ("export", "download", "generate", "report", "timesheet")


def _is_artifact_producing_candidate(candidate: Dict[str, str]) -> bool:
    """A control that yields a file or a rendered report, not a saved record.

    These sit in a blind spot. `_is_explicit_submit_candidate` asks whether the
    text looks like a commit — submit, save, create, update — so a button reading
    `action:generateExcel` matches nothing and never becomes a candidate at all.
    Measured across three agilefant rounds, `#generateTree_generateExcel` was
    perceived 31/39/54 times and clicked exactly 0 times, while the code behind
    it (ExportIterationBusinessImpl, 276 statements) stayed at 1%.

    Used only as a fallback, after the conventional submit search comes up empty,
    so on any form that has a real Save this changes nothing.
    """
    tag = str(candidate.get("tag") or "").strip().lower()
    input_type = str(candidate.get("type") or "").strip().lower()
    if tag not in {"button", "a", "input"}:
        return False
    if tag == "input" and input_type not in {"submit", "button", "image"}:
        return False
    text_blob = " ".join([
        str(candidate.get("text") or ""),
        str(candidate.get("value") or ""),
        str(candidate.get("aria_label") or ""),
        str(candidate.get("name") or ""),
        str(candidate.get("id") or ""),
    ]).lower()
    # "print" is left out on purpose: window.print() opens a modal the driver
    # cannot dismiss, which costs the rest of the step budget.
    if "print" in text_blob:
        return False
    return any(hint in text_blob for hint in _ARTIFACT_VERB_HINTS)


# ---------------------------------------------------------------------------
# P40: Multi-Section Form Handler
# ---------------------------------------------------------------------------

def _fill_form_section(ctx: AgentContext, page: Any,
                       form_selector: str) -> Dict[str, str]:
    """Fill fields within a specific <form> container using Playwright.

    Returns a dict of semantic_role → filled_value for fields in this section.
    """
    payload: Dict[str, str] = {}
    try:
        container = page.query_selector(form_selector)
        if not container:
            return payload

        for tag in ("input", "select", "textarea"):
            for el in container.query_selector_all(
                f"{tag}:not([type='hidden']):not([type='submit'])"
                f":not([type='button']):not([type='checkbox'])"
                f":not([type='radio'])"
            ):
                if not el.is_visible():
                    continue
                name = el.get_attribute("name") or el.get_attribute("id") or ""
                if not name:
                    continue
                field_type = el.get_attribute("type") or tag
                semantic_role = name.upper().replace("-", "_").replace(" ", "_")

                injector = _build_injector(ctx)
                injected = injector.inject(semantic_role)
                if not injected.value:
                    continue

                selector = f"#{el.get_attribute('id')}" if el.get_attribute("id") else f"{form_selector} [name='{name}']"
                _log("P40-Fill", f"fill {semantic_role} -> {selector} (source={injected.source})")

                if tag == "select" or field_type == "select":
                    try:
                        page.select_option(selector, injected.value)
                    except Exception:
                        pass
                else:
                    try:
                        page.fill(selector, injected.value)
                    except Exception:
                        pass
                payload[semantic_role] = injected.value

    except Exception as exc:
        _log("P40-Fill", f"Error filling section {form_selector}: {exc}")

    return payload


def _handle_multi_section_forms(ctx: AgentContext, state: Dict[str, Any]) -> str:
    """P40: Handle pages with multiple <form> sections independently.

    Detects multiple forms, fills each one with appropriate data, and clicks
    the container-bound submit button for each section.
    Returns "CONTINUE" if any section was processed.
    """
    from main import _track_coverage
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return "SKIP"
    page = browser.page

    sections = _detect_form_sections_raw(page)
    if not sections:
        return "SKIP"

    _log("P40-Multi", f"Detected {len(sections)} form section(s) on page")

    processed_any = False
    for section in sections:
        form_sel = section["form_selector"]
        dedup_key = f"P40|{_normalize_url(str(state.get('url', '')))}|{form_sel}"
        if dedup_key in ctx._filled_states:
            _log("P40-Multi", f"Section {form_sel} already processed — skipping")
            continue

        ctx._filled_states.add(dedup_key)
        _log("P40-Multi", f"Processing section: {form_sel} (fields={section['field_count']}, has_submit={section['has_submit']})")

        # Fill fields in this section
        payload = _fill_form_section(ctx, page, form_sel)
        if not payload:
            _log("P40-Multi", f"No fields filled in {form_sel} — skipping submit")
            continue

        # Submit using the section's own button
        state_for_submit = browser.observe_state()
        _submit_form(ctx, state_for_submit, container_selector=form_sel)

        # Track coverage after each section
        _track_coverage(ctx, browser.observe_state())
        processed_any = True

        # Dismiss any overlays from the submission
        _dismiss_overlays(ctx)

        _log("P40-Multi", f"Section {form_sel} processed with {len(payload)} field(s)")

    return "CONTINUE" if processed_any else "SKIP"
