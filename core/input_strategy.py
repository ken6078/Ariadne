"""Field Constraint Memory + Input Strategy Manager.

Responsibilities
----------------
- **FieldMetadata**: Enhanced feature extraction per form field — label,
  placeholder, id, name, nearby context text, HTML type attribute.
- **FieldConstraintMemory**: Records per-selector failure history and
  classifies the failure reason (TOO_LONG, TOO_SHORT, BAD_FORMAT, …).
- **InputStrategyManager**: Selects concrete values for form fields based
  on semantic features + constraint memory.  Adapts strategy after errors.
- **SemanticDistinguisher**: When multiple fields share the same semantic
  role, uses label/placeholder/type features to assign distinct data
  categories (identity vs contact vs freetext).

Design
------
- Page-agnostic — no site-specific heuristics.
- Works with the existing ``FormField`` dataclass (selector, field_type,
  name, placeholder, label, semantic_role).
- Stateful per-session (lives inside ``AgentLoopContext``).
"""

from __future__ import annotations

import re
import secrets
import string
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from core.logging import _log, _think


# ---------------------------------------------------------------------------
# FieldMetadata — enriched per-field feature vector
# ---------------------------------------------------------------------------

@dataclass
class FieldMetadata:
    """All the signals we can extract for a single form field."""
    selector: str
    html_type: str          # input type attribute: text, email, password, …
    name_attr: str          # name attribute
    id_attr: str            # id attribute
    placeholder: str        # placeholder attribute
    label_text: str         # <label> text or aria-label
    context_text: str = ""  # nearby DOM text (siblings, parent spans)
    semantic_role: str = "UNKNOWN"  # from the classifier

    @property
    def all_signals(self) -> str:
        """Combined lowercase string of all textual signals."""
        return " ".join([
            self.html_type, self.name_attr, self.id_attr,
            self.placeholder, self.label_text, self.context_text,
        ]).lower()


def extract_field_metadata(
    html: str,
    form_fields: list,  # List[FormField]
    browser_page: Any = None,
) -> List[FieldMetadata]:
    """Build enriched FieldMetadata for every form field.

    1. Copies basic attributes from the FormField.
    2. Extracts <label> text via `for=` attribute matching.
    3. Optionally uses the live browser page to read nearby DOM text.
    """
    # Pre-build label map: for_attr → label text
    label_map: Dict[str, str] = {}
    for m in re.finditer(
        r'<label[^>]*\bfor=["\']?([^"\'>\s]+)["\']?[^>]*>(.*?)</label>',
        html, re.IGNORECASE | re.DOTALL,
    ):
        for_attr = m.group(1)
        label_text = re.sub(r'<[^>]+>', '', m.group(2)).strip()
        if label_text:
            label_map[for_attr] = label_text

    results: List[FieldMetadata] = []
    for ff in form_fields:
        if ff.field_type in ("button", "submit", "hidden"):
            continue

        id_attr = ""
        if ff.selector.startswith("#"):
            id_attr = ff.selector[1:]

        label_text = ff.label or label_map.get(id_attr, "") or label_map.get(ff.name, "")

        context_text = ""
        if browser_page and id_attr:
            context_text = _read_nearby_text(browser_page, ff.selector)

        results.append(FieldMetadata(
            selector=ff.selector,
            html_type=ff.field_type,
            name_attr=ff.name,
            id_attr=id_attr,
            placeholder=ff.placeholder,
            label_text=label_text,
            context_text=context_text,
            semantic_role=ff.semantic_role,
        ))

    return results


def _read_nearby_text(page: Any, selector: str) -> str:
    """Read text from the closest parent container (up to 2 levels)."""
    try:
        text: str = page.evaluate("""(sel) => {
            const el = document.querySelector(sel);
            if (!el) return '';
            // Walk up to grandparent to capture nearby labels/hints
            let ctx = el.parentElement;
            if (ctx && ctx.parentElement) ctx = ctx.parentElement;
            if (!ctx) return '';
            return (ctx.innerText || '').substring(0, 200);
        }""", selector)
        return (text or "").strip()
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Failure classification
# ---------------------------------------------------------------------------

class FailureType:
    TOO_LONG = "TOO_LONG"        # string too long (characters)
    TOO_SHORT = "TOO_SHORT"      # string too short (characters)
    TOO_SMALL = "TOO_SMALL"      # numeric magnitude too small (e.g. "minimum of $100")
    BAD_FORMAT = "BAD_FORMAT"      # e.g. "not a valid email"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    REQUIRED = "REQUIRED"
    GENERIC = "GENERIC"


# "minimum" / "at least" / "maximum" are semantically overloaded: they can mean a
# STRING length, a NUMERIC magnitude, or a COUNT. Classifying every "minimum" as
# TOO_SHORT (whose only remedy is a longer string) mis-handles amount fields
# ("minimum of $100" needs a bigger number, not a longer string) and count/selection
# rules ("select at least one"). We disambiguate by looking for length vs numeric
# cues in the message and the field's html_type.
_LENGTH_CUE_RE = re.compile(r"character|length|too short|too long|min.?length|max.?length", re.I)
_NUMERIC_CUE_RE = re.compile(
    r"\$|£|€|amount|deposit|balance|\bfund|quantity|price|payment|"
    r"greater than|less than|value must|at least \$?\d|minimum of \$?\d",
    re.I,
)


def classify_failure(error_text: str, html_type: str = "") -> str:
    """Classify an error message into a FailureType.

    ``html_type`` (the field's input type) disambiguates length-vs-magnitude
    minimums: a "minimum" on a number field is TOO_SMALL, not TOO_SHORT.
    """
    t = error_text or ""
    low = t.lower()
    numeric_ctx = str(html_type).lower() == "number" or bool(_NUMERIC_CUE_RE.search(t))

    if re.search(r"too long|太長|maximum|max.?length|exceed", low):
        # A numeric maximum isn't a string-length problem; no length cue → GENERIC.
        if numeric_ctx and not _LENGTH_CUE_RE.search(t):
            return FailureType.GENERIC
        return FailureType.TOO_LONG
    if re.search(r"too short|太短|min.?length|at least|minimum", low):
        if _LENGTH_CUE_RE.search(t):
            return FailureType.TOO_SHORT           # explicitly about characters/length
        if numeric_ctx:
            return FailureType.TOO_SMALL           # numeric/currency minimum → bigger number
        # Bare "minimum"/"at least" with neither cue (e.g. "select at least one") is
        # ambiguous — don't guess "longer string".
        return FailureType.GENERIC
    if re.search(r"invalid|not valid|無效|格式|format|must be.*email|not.*valid", low):
        return FailureType.BAD_FORMAT
    if re.search(r"already|taken|exists|已.?存在|已.?使用", low):
        return FailureType.ALREADY_EXISTS
    if re.search(r"required|必填|cannot be empty|不可.?空", low):
        return FailureType.REQUIRED
    return FailureType.GENERIC


# ---------------------------------------------------------------------------
# FieldConstraintMemory
# ---------------------------------------------------------------------------

@dataclass
class FieldFailureRecord:
    """One recorded failure for a selector."""
    value_used: str
    failure_type: str
    error_text: str


class FieldConstraintMemory:
    """Per-session memory of field-level failures.

    Maps selector → list of FieldFailureRecord.
    The InputStrategyManager queries this to avoid repeating mistakes.
    """

    def __init__(self) -> None:
        self._records: Dict[str, List[FieldFailureRecord]] = defaultdict(list)
        # Track which selectors have active (unresolved) errors
        self._active_errors: Dict[str, str] = {}  # selector → last error text

    def record_failure(
        self, selector: str, value_used: str, error_text: str, html_type: str = "",
    ) -> str:
        """Record a failure and return the classified failure type."""
        ftype = classify_failure(error_text, html_type)
        self._records[selector].append(FieldFailureRecord(
            value_used=value_used, failure_type=ftype, error_text=error_text,
        ))
        self._active_errors[selector] = error_text
        _log("ConstraintMem", f"Recorded {ftype} for {selector}: {error_text[:80]}")
        return ftype

    def clear_error(self, selector: str) -> None:
        """Mark an active error as resolved (fill succeeded)."""
        self._active_errors.pop(selector, None)

    def clear_all_errors(self) -> None:
        """Clear all active errors (e.g. after successful navigation)."""
        self._active_errors.clear()

    def get_failures(self, selector: str) -> List[FieldFailureRecord]:
        return self._records.get(selector, [])

    def get_dominant_failure(self, selector: str) -> Optional[str]:
        """Return the most recent failure type for a selector."""
        recs = self._records.get(selector, [])
        return recs[-1].failure_type if recs else None

    def has_active_errors(self) -> bool:
        return bool(self._active_errors)

    @property
    def active_errors(self) -> Dict[str, str]:
        return dict(self._active_errors)

    def get_failed_values(self, selector: str) -> Set[str]:
        """Return all values that previously failed for this selector."""
        return {r.value_used for r in self._records.get(selector, [])}


# ---------------------------------------------------------------------------
# SemanticDistinguisher — de-ambiguate same-role fields
# ---------------------------------------------------------------------------

# Feature categories with keyword sets — used to split same-role fields
_IDENTITY_KEYWORDS = {"user", "username", "account", "nick", "handle", "帳號", "用戶", "login"}
_CONTACT_KEYWORDS = {"email", "mail", "e-mail", "電子", "郵件", "contact"}
_DISPLAY_KEYWORDS = {"display", "full", "real", "first", "last", "姓", "名", "暱稱"}


@dataclass
class FieldCategory:
    """Assigned category for a field after de-ambiguation."""
    selector: str
    category: str  # "identity", "contact", "display", "generic"
    confidence: float


def distinguish_same_role_fields(
    fields: List[FieldMetadata],
) -> Dict[str, FieldCategory]:
    """When multiple fields share a semantic_role, assign distinct categories.

    Uses weighted signal matching:
    - html_type="email" → contact (weight 3)
    - label/placeholder keywords → identity/contact/display (weight 2)
    - name/id keywords → identity/contact (weight 1)
    """
    result: Dict[str, FieldCategory] = {}

    # Group by role
    by_role: Dict[str, List[FieldMetadata]] = defaultdict(list)
    for fm in fields:
        by_role[fm.semantic_role].append(fm)

    for role, group in by_role.items():
        if len(group) <= 1:
            # Single field — no disambiguation needed
            if group:
                result[group[0].selector] = FieldCategory(
                    selector=group[0].selector, category="generic", confidence=1.0,
                )
            continue

        # Multiple fields with the same role — disambiguate
        for fm in group:
            scores: Dict[str, float] = {"identity": 0, "contact": 0, "display": 0}
            signals = fm.all_signals

            # HTML type is strongest signal
            if fm.html_type == "email":
                scores["contact"] += 3.0
            elif fm.html_type == "text":
                scores["identity"] += 0.5  # slight identity bias for text

            # Label + placeholder (weight 2)
            label_pl = f"{fm.label_text} {fm.placeholder}".lower()
            for kw in _IDENTITY_KEYWORDS:
                if kw in label_pl:
                    scores["identity"] += 2.0
            for kw in _CONTACT_KEYWORDS:
                if kw in label_pl:
                    scores["contact"] += 2.0
            for kw in _DISPLAY_KEYWORDS:
                if kw in label_pl:
                    scores["display"] += 2.0

            # Name/id attributes (weight 1)
            name_id = f"{fm.name_attr} {fm.id_attr}".lower()
            for kw in _IDENTITY_KEYWORDS:
                if kw in name_id:
                    scores["identity"] += 1.0
            for kw in _CONTACT_KEYWORDS:
                if kw in name_id:
                    scores["contact"] += 1.0

            best_cat = max(scores, key=lambda k: scores[k])
            best_score = scores[best_cat]
            total = sum(scores.values()) or 1.0

            result[fm.selector] = FieldCategory(
                selector=fm.selector,
                category=best_cat if best_score > 0 else "generic",
                confidence=best_score / total if best_score > 0 else 0.0,
            )

    return result


# ---------------------------------------------------------------------------
# InputStrategyManager — the brain
# ---------------------------------------------------------------------------

class InputStrategyManager:
    """Selects concrete values for form fields, adapting after failures.

    Combines:
    - FieldConstraintMemory (what failed before)
    - SemanticDistinguisher (de-ambiguate same-role fields)
    - Weighted feature extraction (label, placeholder, type, context)
    """

    def __init__(self) -> None:
        self.memory = FieldConstraintMemory()
        self._attempt_counter: Dict[str, int] = defaultdict(int)  # selector → retry count

    # ---- Main entry point ----

    def get_value_for_field(
        self,
        fm: FieldMetadata,
        category: Optional[FieldCategory] = None,
        *,
        existing_generator: Any = None,
    ) -> str:
        """Return a concrete value for a form field.

        Strategy selection:
        1. Check constraint memory — if prior failures exist, adapt.
        2. Use category (from de-ambiguation) to pick the right generator.
        3. Fall back to role-based generation.
        """
        selector = fm.selector
        attempt = self._attempt_counter[selector]
        self._attempt_counter[selector] = attempt + 1

        dominant_failure = self.memory.get_dominant_failure(selector)
        failed_values = self.memory.get_failed_values(selector)
        format_hint = self._gen_format_aware_value(fm, category=category)

        # ─── Adaptive strategies based on prior failures ───
        if dominant_failure == FailureType.TOO_LONG:
            value = format_hint or self._gen_short_string(max_len=10)
            _think(f"[Strategy] {selector}: TOO_LONG history → short string ({value})")
            return value

        if dominant_failure == FailureType.TOO_SHORT:
            value = format_hint or self._gen_medium_string(min_len=6)
            _think(f"[Strategy] {selector}: TOO_SHORT history → medium string ({value})")
            return value

        if dominant_failure == FailureType.TOO_SMALL:
            # Numeric magnitude too small (e.g. "minimum of $100") — raise the NUMBER
            # (a longer string would not help). Clears common amount/deposit minimums.
            value = "1000"
            _think(f"[Strategy] {selector}: TOO_SMALL history → larger number ({value})")
            return value

        if dominant_failure == FailureType.BAD_FORMAT:
            if format_hint:
                value = format_hint
                _think(f"[Strategy] {selector}: BAD_FORMAT → metadata-aware value ({value})")
                return value
            value = self._gen_short_alphanum()
            _think(f"[Strategy] {selector}: BAD_FORMAT → short alphanum ({value})")
            return value

        if dominant_failure == FailureType.ALREADY_EXISTS:
            # Generate a fresh unique value
            value = self._gen_unique_variant(fm, category=category)
            _think(f"[Strategy] {selector}: ALREADY_EXISTS → fresh unique ({value})")
            return value

        if dominant_failure == FailureType.REQUIRED and format_hint:
            _think(f"[Strategy] {selector}: REQUIRED → metadata-aware value ({format_hint})")
            return format_hint

        # ─── Category-driven generation (from de-ambiguation) ───
        if category:
            if category.category == "contact":
                return self._gen_valid_email()
            if category.category == "identity":
                return self._gen_username()
            if category.category == "display":
                return self._gen_display_name()

        if format_hint and format_hint not in failed_values:
            return format_hint

        # ─── Role-driven fallback via existing generator ───
        if existing_generator:
            val = existing_generator.generate(fm.semantic_role)
            if val:
                return val

        return self._gen_short_alphanum()

    # ---- Error handling entry point ----

    def on_input_error(
        self,
        selector: str,
        value_used: str,
        error_text: str,
        html_type: str = "",
    ) -> str:
        """Record an INPUT_ERROR and return the classified failure type.

        The caller should then re-fill the field using ``get_value_for_field``
        which will now adapt based on the recorded failure.
        """
        return self.memory.record_failure(selector, value_used, error_text, html_type)

    def on_navigation_success(self) -> None:
        """Called after a successful form submission — clear active errors."""
        self.memory.clear_all_errors()
        self._attempt_counter.clear()

    # ---- Submit guard ----

    def should_block_submit(self) -> bool:
        """Return True if there are unresolved INPUT_ERRORs on the page.

        The caller should attempt to re-fill errored fields before submitting.
        Includes a safety valve: after 3 consecutive blocks, allow submit
        to prevent infinite re-fill loops.
        """
        if not self.memory.has_active_errors():
            self._block_count = 0
            return False
        self._block_count = getattr(self, '_block_count', 0) + 1
        if self._block_count > 3:
            _log("SubmitGuard", f"Safety valve: allowing submit after {self._block_count - 1} blocks")
            self._block_count = 0
            self.memory.clear_all_errors()
            return False
        return True

    def get_error_constraints(self) -> List[str]:
        """Return human-readable constraints from active errors.

        These can be injected into the LLM context as hard constraints.
        """
        constraints: List[str] = []
        for selector, error_text in self.memory.active_errors.items():
            ftype = self.memory.get_dominant_failure(selector)
            constraints.append(
                f"Field {selector}: {error_text} (type={ftype}) — "
                f"must fix before submit"
            )
        return constraints

    # ---- Value generators ----

    @staticmethod
    def _gen_short_string(max_len: int = 10) -> str:
        length = min(max_len, secrets.randbelow(5) + 4)
        return "".join(secrets.choice(string.ascii_lowercase) for _ in range(length))

    @staticmethod
    def _gen_medium_string(min_len: int = 6) -> str:
        length = min_len + secrets.randbelow(6)
        return "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(length))

    @staticmethod
    def _gen_short_alphanum() -> str:
        length = secrets.randbelow(6) + 4
        return "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(length))

    @staticmethod
    def _gen_unique_string() -> str:
        return "ag" + "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))

    def _gen_unique_variant(
        self,
        fm: FieldMetadata,
        *,
        category: Optional[FieldCategory] = None,
    ) -> str:
        signals = fm.all_signals
        if (category and category.category == "contact") or "email" in signals:
            return self._gen_valid_email()
        if "phone" in signals or "tel" in signals or fm.html_type == "tel":
            return self._gen_phone_number()
        if "zip" in signals or "postal" in signals:
            return self._gen_zip_code()
        return self._gen_unique_string()

    @staticmethod
    def _gen_valid_email() -> str:
        local = "agent" + "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(5))
        return f"{local}@test.local"

    @staticmethod
    def _gen_username() -> str:
        """Generate a short alphanumeric username (2-16 chars, no email)."""
        length = secrets.randbelow(8) + 4  # 4-11 chars
        return "ag" + "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(length))

    @staticmethod
    def _gen_display_name() -> str:
        return "Agent " + "".join(secrets.choice(string.ascii_uppercase) for _ in range(1)) + \
               "".join(secrets.choice(string.ascii_lowercase) for _ in range(4))

    @staticmethod
    def _gen_phone_number() -> str:
        return "09" + "".join(secrets.choice(string.digits) for _ in range(8))

    @staticmethod
    def _gen_zip_code() -> str:
        return "".join(secrets.choice(string.digits) for _ in range(5))

    @staticmethod
    def _gen_date_value() -> str:
        return "2026-06-16"

    @staticmethod
    def _gen_url_value() -> str:
        return "https://example.test"

    @staticmethod
    def _gen_number_value() -> str:
        return "1"

    def _gen_format_aware_value(
        self,
        fm: FieldMetadata,
        *,
        category: Optional[FieldCategory] = None,
    ) -> str:
        signals = fm.all_signals
        role = (fm.semantic_role or "").upper()
        if category and category.category == "contact":
            return self._gen_valid_email()
        if fm.html_type == "email" or "email" in signals or role == "EMAIL":
            return self._gen_valid_email()
        if fm.html_type == "tel" or any(k in signals for k in ("phone", "tel", "mobile")) or role == "PHONE":
            return self._gen_phone_number()
        if any(k in signals for k in ("zip", "zipcode", "postal")) or role in {"ZIP", "POSTAL_CODE"}:
            return self._gen_zip_code()
        if fm.html_type == "date" or "date" in signals:
            return self._gen_date_value()
        if fm.html_type == "url" or "website" in signals or "url" in signals:
            return self._gen_url_value()
        if fm.html_type == "number" or role in {"NUMBER", "QUANTITY", "AMOUNT"}:
            return self._gen_number_value()
        if role in {"USERNAME", "ACCOUNT"}:
            return self._gen_username()
        if role in {"NAME", "DISPLAY_NAME"} or "display" in signals or "full name" in signals:
            return self._gen_display_name()
        return ""
