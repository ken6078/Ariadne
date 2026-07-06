"""GenericResourceInjector + SyntheticDataGenerator.

Zero hardcoded form values.  The injector resolves a value for any
semantic role by:
  1. Asking the ResourcePool (env vars, credential store, etc.)
  2. Falling back to SyntheticDataGenerator for on-the-fly synthesis.
"""

from __future__ import annotations

import secrets
import string
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Protocol


# ---------------------------------------------------------------------------
# ResourcePool protocol — anything that can answer "do you have X?"
# ---------------------------------------------------------------------------

class ResourceProvider(Protocol):
    def get(self, resource_type: str) -> Optional[str]: ...  # noqa: E704


# ---------------------------------------------------------------------------
# Semantic-role canonicalization
# ---------------------------------------------------------------------------

_ROLE_ALIASES: Dict[str, str] = {
    # Login / identity aliases
    "LOGIN": "ACCOUNT",
    "LOGIN_ID": "ACCOUNT",
    "ACCOUNT_ID": "ACCOUNT",
    "USER": "ACCOUNT",
    "USER_ID": "ACCOUNT",
    "HANDLE": "USERNAME",
    "SCREEN_NAME": "USERNAME",
    "NICK": "USERNAME",
    "NICKNAME": "USERNAME",
    "ALIAS": "USERNAME",
    "SLUG": "USERNAME",
    # Content / text aliases
    "SUBJECT": "TITLE",
    "TOPIC": "TITLE",
    "HEADING": "TITLE",
    "DETAIL": "DESCRIPTION",
    "DETAILS": "DESCRIPTION",
    "SUMMARY": "DESCRIPTION",
    "BODY": "DESCRIPTION",
    "MESSAGE": "DESCRIPTION",
    "CONTENT": "DESCRIPTION",
    # Contact / company aliases
    "TEL": "PHONE",
    "PHONE_NUMBER": "PHONE",
    "MOBILE": "PHONE",
    "CELLPHONE": "PHONE",
    "ORGANIZATION": "COMPANY",
    "BUSINESS": "COMPANY",
    # Structured input aliases
    "SEARCH": "SEARCH_QUERY",
    "QUERY": "SEARCH_QUERY",
    "KEYWORD": "SEARCH_QUERY",
    "FILTER_TERM": "SEARCH_QUERY",
    "URL": "URL_FIELD",
    "LINK": "URL_FIELD",
    "URI": "URL_FIELD",
    "WEBSITE": "URL_FIELD",
    "HOMEPAGE": "URL_FIELD",
    "ENDPOINT": "URL_FIELD",
    "NUMBER_INPUT": "NUMBER",
    "DATE_INPUT": "DATE",
    "SELECT_OPTION": "SELECT",
}


def canonicalize_semantic_role(semantic_role: str) -> str:
    """Normalize role aliases so fill/generation logic is less brittle."""
    role = (semantic_role or "").strip().upper().replace("-", "_").replace(" ", "_")
    if not role:
        return "UNKNOWN"
    return _ROLE_ALIASES.get(role, role)


# ---------------------------------------------------------------------------
# Synthetic data generator — produces plausible data per semantic role
# ---------------------------------------------------------------------------

class SyntheticDataGenerator:
    """Generates plausible values for any semantic role.  No hardcoded
    website-specific data — only role-driven heuristics.

    ISP (Input Space Partitioning): Each semantic role defines a VALID_SET
    and an INVALID_SET for negative testing.

    Heuristic Ranking: Fields are classified as HIGH_POTENTIAL or LOW_POTENTIAL
    based on their type.  HIGH_POTENTIAL fields (dates, numbers, selects,
    toggles) get full ISP combos.  LOW_POTENTIAL fields (text, textarea)
    get basic edge cases only (empty + one boundary)."""

    # ---- Heuristic Ranking: field importance classification ----
    HIGH_POTENTIAL_TYPES: set[str] = {
        "date", "number", "select", "checkbox", "radio", "toggle",
        "START_DATE", "END_DATE", "DATE", "NUMBER", "SELECT",
    }
    LOW_POTENTIAL_TYPES: set[str] = {
        "text", "textarea", "email", "password", "tel",
        "NAME", "COMPANY", "DESCRIPTION", "COMMENT", "REASON", "PHONE",
        "SEARCH_QUERY", "TITLE", "URL_FIELD", "CODE_CONTENT", "COLOR",
        "IMAGE_URL", "CSS_CLASS",
    }

    # ---- ISP: Valid and Invalid sets per semantic role ----
    VALID_SET: Dict[str, list[str]] = {
        "ACCOUNT": ["valid_user@test.local"],
        "EMAIL": ["valid_user@test.local"],
        "USERNAME": ["agent_tester"],
        "PASSWORD": ["Test@SecurePass1"],
        "CONFIRM_PASSWORD": ["Test@SecurePass1"],
        "NAME": ["Agent Tester"],
        "COMPANY": ["TestCorp Ltd"],
        "PHONE": ["+1234567890"],
        "START_DATE": [],  # filled dynamically
        "END_DATE": [],    # filled dynamically
        "DATE": [],        # filled dynamically
        "REASON": ["General"],
        "DESCRIPTION": ["Valid description"],
        "COMMENT": ["Valid comment"],
        "NUMBER": ["3"],
        "SEARCH_QUERY": ["test search"],
        "TITLE": ["Test Title"],
        "URL_FIELD": ["https://example.com/test"],
        "CODE_CONTENT": ["/* test content */"],
        "COLOR": ["#3366cc"],
        "IMAGE_URL": ["https://example.com/test-image.png"],
        "CSS_CLASS": ["test-class"],
        "TOGGLE": ["true"],
        "SELECT": [""],
    }

    INVALID_SET: Dict[str, list[str]] = {
        "ACCOUNT": ["", "not-an-email", "@missing.local", "a" * 260],
        "EMAIL": ["", "not-an-email", "@missing.local", "a" * 260],
        "USERNAME": ["", "a" * 260, "@invalid", "ab"],
        "PASSWORD": ["", "x", "no_special_chars", "a" * 260],
        "CONFIRM_PASSWORD": ["", "mismatch_password", "x"],
        "NAME": ["", "a" * 260, "<script>alert(1)</script>"],
        "COMPANY": ["", "a" * 260],
        "PHONE": ["", "abc", "123"],
        "START_DATE": ["", "invalid-date", "9999-99-99"],
        "END_DATE": ["", "invalid-date", "1900-01-01"],
        "DATE": ["", "invalid-date"],
        "REASON": [""],
        "DESCRIPTION": [""],
        "COMMENT": [""],
        "NUMBER": ["", "-1", "abc", "99999"],
        "SEARCH_QUERY": [""],
        "TITLE": ["", "a" * 260],
        "URL_FIELD": ["", "not-a-url", "javascript:alert(1)"],
        "CODE_CONTENT": [""],
        "COLOR": ["", "not-a-color"],
        "IMAGE_URL": ["", "not-a-url"],
        "CSS_CLASS": ["", "a" * 260],
        "TOGGLE": ["false"],
        "SELECT": [""],
    }

    def __init__(self) -> None:
        self._password_cache: Optional[str] = None

    def generate(self, semantic_role: str) -> str:
        role = canonicalize_semantic_role(semantic_role)
        gen = self._GENERATORS.get(role)
        if gen is not None:
            return gen(self)
        return ""

    def get_valid_set(self, semantic_role: str) -> list[str]:
        """Return VALID_SET values for a semantic role."""
        role = canonicalize_semantic_role(semantic_role)
        static = self.VALID_SET.get(role, [])
        if static:
            return list(static)
        # Dynamic fallback: generate one valid value
        val = self.generate(role)
        return [val] if val else []

    def get_invalid_set(self, semantic_role: str) -> list[str]:
        """Return INVALID_SET values for a semantic role."""
        role = canonicalize_semantic_role(semantic_role)
        return list(self.INVALID_SET.get(role, []))

    def classify_field(self, semantic_role: str, field_type: str = "") -> str:
        """Classify a field as 'high' or 'low' potential for ISP testing.

        HIGH_POTENTIAL → date, number, select, toggle — likely to have
        validation logic with interesting edge cases.
        LOW_POTENTIAL  → text, textarea — usually accept arbitrary strings.
        """
        role_upper = canonicalize_semantic_role(semantic_role)
        ftype = field_type.lower()
        if role_upper in self.HIGH_POTENTIAL_TYPES or ftype in {"date", "number", "select", "checkbox", "radio"}:
            return "high"
        return "low"

    def get_basic_edge_cases(self, semantic_role: str) -> list[str]:
        """Return a minimal set of edge cases for LOW_POTENTIAL fields.

        Only empty string + one boundary value → avoids wasting combos
        on fields unlikely to have validation logic.
        """
        invalids = self.get_invalid_set(semantic_role)
        # Pick at most: empty string + first non-empty value
        basics: list[str] = []
        for v in invalids:
            if v == "":
                basics.append(v)
                break
        for v in invalids:
            if v != "" and len(basics) < 2:
                basics.append(v)
                break
        return basics if basics else invalids[:1]

    def get_invalid_combinations(
        self, roles: list[str], *, max_combinations: int = 8,
        field_types: Optional[Dict[str, str]] = None,
    ) -> list[Dict[str, str]]:
        """Generate invalid input combinations with Heuristic Ranking.

        HIGH_POTENTIAL fields get full INVALID_SET.
        LOW_POTENTIAL fields get basic edge cases only (empty + 1 boundary).

        Returns a list of combo dicts, each tagged with
        ``_isp_tier`` = 'logic' | 'basic' for log differentiation.
        """
        ft = field_types or {}
        combos: list[Dict[str, str]] = []
        valid_defaults: Dict[str, str] = {}
        for r in roles:
            vs = self.get_valid_set(r)
            valid_defaults[r] = vs[0] if vs else self.generate(r)

        # Partition roles by potential
        high_roles = [r for r in roles if self.classify_field(r, ft.get(r, "")) == "high"]
        low_roles = [r for r in roles if self.classify_field(r, ft.get(r, "")) == "low"]

        # HIGH_POTENTIAL: full INVALID_SET per role
        for target_role in high_roles:
            invalids = self.get_invalid_set(target_role)
            for inv_val in invalids:
                combo = dict(valid_defaults)
                combo[target_role] = inv_val
                combo["_isp_tier"] = "logic"
                combos.append(combo)
                if len(combos) >= max_combinations:
                    return combos

        # LOW_POTENTIAL: basic edge cases only
        for target_role in low_roles:
            basics = self.get_basic_edge_cases(target_role)
            for inv_val in basics:
                combo = dict(valid_defaults)
                combo[target_role] = inv_val
                combo["_isp_tier"] = "basic"
                combos.append(combo)
                if len(combos) >= max_combinations:
                    return combos

        return combos

    def generate_adversarial_variants(
        self, success_payload: Dict[str, str],
    ) -> list[Dict[str, str]]:
        """Given a *success_payload* that was accepted, generate adversarial
        variants designed to trigger logic errors.

        Strategies:
        - Date inversion: swap START_DATE / END_DATE
        - Boundary shift: push NUMBER to 0, negative, very large
        - Text overflow: push any text field past typical max length

        Each returned combo has ``_isp_tier`` = 'logic'.
        """
        variants: list[Dict[str, str]] = []
        base = dict(success_payload)

        # 1. Date inversion: if both START_DATE and END_DATE present, swap them
        start = base.get("START_DATE")
        end = base.get("END_DATE")
        if start and end and start != end:
            variant = dict(base)
            variant["START_DATE"] = end
            variant["END_DATE"] = start
            variant["_isp_tier"] = "logic"
            variants.append(variant)

        # 2. Past dates: set START_DATE to yesterday
        if start:
            from datetime import date as _d, timedelta as _td
            yesterday = (_d.today() - _td(days=1)).strftime("%Y-%m-%d")
            variant = dict(base)
            variant["START_DATE"] = yesterday
            variant["_isp_tier"] = "logic"
            variants.append(variant)

        # 3. Number boundary: if NUMBER present, try 0 and negative
        num_val = base.get("NUMBER")
        if num_val is not None:
            for boundary in ["0", "-1", "99999"]:
                variant = dict(base)
                variant["NUMBER"] = boundary
                variant["_isp_tier"] = "logic"
                variants.append(variant)

        return variants

    # ------------------------------------------------------------------ #
    # Layered Causal Inference Protocol
    # ------------------------------------------------------------------ #

    # Canonical semantic-pair patterns
    _CAUSAL_PAIR_PATTERNS: list[tuple[str, str]] = [
        ("START_DATE", "END_DATE"),
        ("DATE", "END_DATE"),
        ("PASSWORD", "CONFIRM_PASSWORD"),
        ("NUMBER", "NUMBER"),  # min/max if two NUMBER fields
    ]

    # Keyword-based heuristic pair detection
    _PAIR_KEYWORDS: list[tuple[set[str], set[str]]] = [
        ({"start", "from", "begin", "min"}, {"end", "to", "finish", "max"}),
        ({"password"}, {"confirm", "repeat", "verify"}),
        ({"category", "parent"}, {"sub", "child", "type"}),
    ]

    def causal_stage1_perception(
        self, field_roles: list[str],
    ) -> list[tuple[str, str]]:
        """Stage 1: Relational Perception — identify field pairs with
        potential logical relationships.

        Scans roles for semantic keywords (Start/End, From/To, Min/Max,
        Password/Confirm) and returns matched pairs.
        """
        pairs: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        roles_upper = [r.upper() for r in field_roles]

        # Check canonical pairs
        for a, b in self._CAUSAL_PAIR_PATTERNS:
            if a in roles_upper and b in roles_upper and a != b:
                pair = (a, b)
                if pair not in seen:
                    seen.add(pair)
                    pairs.append(pair)

        # Keyword-based detection on original role names
        role_lower = {r: r.lower() for r in field_roles}
        for kw_a, kw_b in self._PAIR_KEYWORDS:
            matches_a = [r for r, rl in role_lower.items() if any(k in rl for k in kw_a)]
            matches_b = [r for r, rl in role_lower.items() if any(k in rl for k in kw_b)]
            for a in matches_a:
                for b in matches_b:
                    if a != b:
                        pair = (a.upper(), b.upper())
                        if pair not in seen:
                            seen.add(pair)
                            pairs.append(pair)

        return pairs

    def causal_stage2_constraints(
        self, pairs: list[tuple[str, str]],
    ) -> list[Dict[str, str]]:
        """Stage 2: Constraint Modeling — define the mathematical/logical
        constraint for each identified pair.

        Returns a list of constraint dicts:
          {field_a, field_b, constraint_type, description}
        """
        constraints: list[Dict[str, str]] = []
        for a, b in pairs:
            au, bu = a.upper(), b.upper()
            # temporal ordering
            if ("DATE" in au or "START" in au) and ("DATE" in bu or "END" in bu):
                constraints.append({
                    "field_a": a, "field_b": b,
                    "constraint_type": "temporal_order",
                    "description": f"{b} MUST be >= {a}",
                })
            # equality (password confirm)
            elif "PASSWORD" in au and ("CONFIRM" in bu or "REPEAT" in bu or "VERIFY" in bu):
                constraints.append({
                    "field_a": a, "field_b": b,
                    "constraint_type": "equality",
                    "description": f"{b} MUST equal {a}",
                })
            # hierarchical (category/sub)
            elif any(k in au for k in ("CATEGORY", "PARENT")) and any(k in bu for k in ("SUB", "CHILD", "TYPE")):
                constraints.append({
                    "field_a": a, "field_b": b,
                    "constraint_type": "hierarchy",
                    "description": f"{b} must be a valid child of {a}",
                })
            # generic ordering
            elif "MIN" in au and "MAX" in bu:
                constraints.append({
                    "field_a": a, "field_b": b,
                    "constraint_type": "numeric_order",
                    "description": f"{b} MUST be >= {a}",
                })
            else:
                constraints.append({
                    "field_a": a, "field_b": b,
                    "constraint_type": "unknown",
                    "description": f"Potential relationship between {a} and {b}",
                })
        return constraints

    def causal_stage3_adversarial(
        self,
        constraints: list[Dict[str, str]],
        valid_payload: Dict[str, str],
    ) -> list[Dict[str, str]]:
        """Stage 3: Adversarial ISP Generation — produce test combos that
        deliberately violate each constraint.

        Returns combos tagged ``_isp_tier`` = 'logic' and
        ``_causal_constraint`` = constraint description.
        """
        combos: list[Dict[str, str]] = []
        base = dict(valid_payload)

        for c in constraints:
            ctype = c["constraint_type"]
            a, b = c["field_a"], c["field_b"]
            desc = c["description"]

            if ctype == "temporal_order":
                # Adversarial: end < start (swap or set end to yesterday)
                val_a = base.get(a, "")
                val_b = base.get(b, "")
                if val_a and val_b:
                    # Swap: end becomes start, start becomes end
                    combo = dict(base)
                    combo[a] = val_b
                    combo[b] = val_a
                    combo["_isp_tier"] = "logic"
                    combo["_causal_constraint"] = desc
                    combos.append(combo)
                # Set end to far past
                combo2 = dict(base)
                combo2[b] = "1900-01-01"
                combo2["_isp_tier"] = "logic"
                combo2["_causal_constraint"] = desc
                combos.append(combo2)

            elif ctype == "equality":
                # Adversarial: mismatch
                combo = dict(base)
                combo[b] = "DELIBERATE_MISMATCH_VALUE"
                combo["_isp_tier"] = "logic"
                combo["_causal_constraint"] = desc
                combos.append(combo)

            elif ctype == "numeric_order":
                # Adversarial: max < min
                val_a = base.get(a, "5")
                combo = dict(base)
                try:
                    combo[b] = str(int(val_a) - 10)
                except (ValueError, TypeError):
                    combo[b] = "-1"
                combo["_isp_tier"] = "logic"
                combo["_causal_constraint"] = desc
                combos.append(combo)

            elif ctype == "hierarchy":
                combo = dict(base)
                combo[b] = "NONEXISTENT_CHILD_OPTION"
                combo["_isp_tier"] = "logic"
                combo["_causal_constraint"] = desc
                combos.append(combo)

            else:
                # Unknown relationship — try swapping values
                val_a = base.get(a, "")
                val_b = base.get(b, "")
                if val_a and val_b and val_a != val_b:
                    combo = dict(base)
                    combo[a] = val_b
                    combo[b] = val_a
                    combo["_isp_tier"] = "logic"
                    combo["_causal_constraint"] = desc
                    combos.append(combo)

        return combos

    # ---- generators per role ----

    def _gen_account(self) -> str:
        suffix = self._random_alphanum(6)
        return f"agent_{suffix}@test.local"

    def _gen_password(self) -> str:
        if self._password_cache is None:
            self._password_cache = (
                "Test@"
                + self._random_mixed(10)
            )
        return self._password_cache

    def _gen_confirm_password(self) -> str:
        return self._gen_password()

    def _gen_name(self) -> str:
        return "Agent " + self._random_alpha(5).capitalize()

    def _gen_company(self) -> str:
        return self._random_alpha(6).capitalize() + " Ltd"

    def _gen_phone(self) -> str:
        digits = "".join(secrets.choice(string.digits) for _ in range(10))
        return f"+1{digits}"

    def _gen_email(self) -> str:
        return self._gen_account()

    def _gen_username(self) -> str:
        """Short alphanumeric username (no email format)."""
        suffix = self._random_alphanum(6)
        return f"agent_{suffix}"

    def _gen_start_date(self) -> str:
        d = date.today() + timedelta(days=secrets.randbelow(7) + 1)
        return d.strftime("%Y-%m-%d")

    def _gen_end_date(self) -> str:
        d = date.today() + timedelta(days=secrets.randbelow(7) + 3)
        return d.strftime("%Y-%m-%d")

    def _gen_date(self) -> str:
        return self._gen_start_date()

    def _gen_reason(self) -> str:
        reasons = ["General", "Testing", "Verification", "Review"]
        return secrets.choice(reasons)

    def _gen_description(self) -> str:
        return "Auto-generated by agent"

    def _gen_comment(self) -> str:
        return "Agent test comment"

    def _gen_select(self, options: Optional[List[str]] = None) -> str:
        # If option values are provided, pick the first non-empty one
        if options:
            return options[0]
        return ""

    def _gen_number(self) -> str:
        return str(secrets.randbelow(5) + 1)

    # ---- generators for extended roles (P-NodeBB) ----

    def _gen_search_query(self) -> str:
        return "test search"

    def _gen_title(self) -> str:
        return f"Test Title {self._random_alphanum(4)}"

    def _gen_url_field(self) -> str:
        return "https://example.com/test"

    def _gen_code_content(self) -> str:
        return "/* auto-generated test content */"

    def _gen_color(self) -> str:
        return "#3366cc"

    def _gen_image_url(self) -> str:
        return "https://example.com/test-image.png"

    def _gen_css_class(self) -> str:
        return "test-class"

    # ---- lookup table ----

    _GENERATORS: Dict[str, Any] = {}  # populated below

    # ---- helpers ----

    @staticmethod
    def _random_alphanum(n: int) -> str:
        return "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(n))

    @staticmethod
    def _random_alpha(n: int) -> str:
        return "".join(secrets.choice(string.ascii_lowercase) for _ in range(n))

    @staticmethod
    def _random_mixed(n: int) -> str:
        return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


# Wire up after class body (avoids forward-reference issues)
# Ensure dynamic date VALID_SET entries are populated
from datetime import date as _date, timedelta as _td
SyntheticDataGenerator.VALID_SET["START_DATE"] = [(_date.today() + _td(days=2)).strftime("%Y-%m-%d")]
SyntheticDataGenerator.VALID_SET["END_DATE"] = [(_date.today() + _td(days=5)).strftime("%Y-%m-%d")]
SyntheticDataGenerator.VALID_SET["DATE"] = [(_date.today() + _td(days=2)).strftime("%Y-%m-%d")]

SyntheticDataGenerator._GENERATORS = {
    "ACCOUNT": SyntheticDataGenerator._gen_account,
    "EMAIL": SyntheticDataGenerator._gen_email,
    "USERNAME": SyntheticDataGenerator._gen_username,
    "PASSWORD": SyntheticDataGenerator._gen_password,
    "CONFIRM_PASSWORD": SyntheticDataGenerator._gen_confirm_password,
    "NAME": SyntheticDataGenerator._gen_name,
    "COMPANY": SyntheticDataGenerator._gen_company,
    "PHONE": SyntheticDataGenerator._gen_phone,
    "START_DATE": SyntheticDataGenerator._gen_start_date,
    "END_DATE": SyntheticDataGenerator._gen_end_date,
    "DATE": SyntheticDataGenerator._gen_date,
    "REASON": SyntheticDataGenerator._gen_reason,
    "DESCRIPTION": SyntheticDataGenerator._gen_description,
    "COMMENT": SyntheticDataGenerator._gen_comment,
    "SELECT": SyntheticDataGenerator._gen_select,
    "NUMBER": SyntheticDataGenerator._gen_number,
    # Extended roles (P-NodeBB)
    "SEARCH_QUERY": SyntheticDataGenerator._gen_search_query,
    "TITLE": SyntheticDataGenerator._gen_title,
    "URL_FIELD": SyntheticDataGenerator._gen_url_field,
    "CODE_CONTENT": SyntheticDataGenerator._gen_code_content,
    "COLOR": SyntheticDataGenerator._gen_color,
    "IMAGE_URL": SyntheticDataGenerator._gen_image_url,
    "CSS_CLASS": SyntheticDataGenerator._gen_css_class,
}


# ---------------------------------------------------------------------------
# Resource-pool adapter — wraps our concrete ResourcePool as a provider
# ---------------------------------------------------------------------------

class ResourcePoolProvider:
    """Adapts ``ResourcePool`` + an optional dict overlay into a
    :class:`ResourceProvider`."""

    def __init__(self, resource_pool: Any, overlay: Optional[Dict[str, str]] = None) -> None:
        self._pool = resource_pool
        self._overlay = overlay or {}

    def get(self, resource_type: str) -> Optional[str]:
        # Overlay wins (e.g. credentials already resolved for this attempt)
        value = self._overlay.get(resource_type)
        if value:
            return value
        # Then check pool proper
        for resource in self._pool.all():
            if resource.type == resource_type and resource.is_available():
                raw = resource.value
                if isinstance(raw, dict):
                    return str(raw.get("value") or raw.get("data") or next(iter(raw.values()), ""))
                return str(raw)
        return None


# ---------------------------------------------------------------------------
# GenericResourceInjector
# ---------------------------------------------------------------------------

@dataclass
class InjectedValue:
    """What the injector resolved for a given semantic role."""
    role: str
    value: str
    source: str   # "pool" | "synthetic"


class GenericResourceInjector:
    """Resolves a concrete value for every semantic role that a form needs.

    Priority:
        1. ResourceProvider (pool / overlay)
        2. SyntheticDataGenerator
    """

    def __init__(
        self,
        provider: ResourceProvider,
        generator: Optional[SyntheticDataGenerator] = None,
    ) -> None:
        self._provider = provider
        self._generator = generator or SyntheticDataGenerator()

    def inject(self, semantic_role: str) -> InjectedValue:
        role = canonicalize_semantic_role(semantic_role)
        pool_value = self._provider.get(role)
        if not pool_value and role != semantic_role:
            pool_value = self._provider.get(semantic_role)
        if pool_value:
            return InjectedValue(role=role, value=pool_value, source="pool")

        synthetic = self._generator.generate(role)
        if synthetic:
            return InjectedValue(role=role, value=synthetic, source="synthetic")

        return InjectedValue(role=role, value="", source="empty")

    def inject_many(self, roles: list[str]) -> list[InjectedValue]:
        return [self.inject(role) for role in roles]
