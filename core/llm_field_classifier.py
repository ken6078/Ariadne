"""LLM-based fallback classifier for unknown fields and pages.

When the static regex-based classifier returns UNKNOWN for a field's semantic
role, this module calls the LLM to determine:
  1. The semantic role (e.g., "DEPARTMENT", "LEAVE_TYPE", "PRIORITY")
  2. Appropriate fill values (valid + invalid sets)

The classification cache is **per-run** — cleared at the start of each agent run
so that stale LLM inferences do not carry over.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from core.logging import _log

if TYPE_CHECKING:
    from core.llm_service import LLMFormService


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class FieldClassification:
    """LLM-inferred classification for an unknown field."""
    semantic_role: str          # e.g., "DEPARTMENT", "LEAVE_TYPE"
    description: str = ""       # Human-readable description
    valid_values: List[str] = field(default_factory=list)   # Plausible valid values
    invalid_values: List[str] = field(default_factory=list)  # Edge-case / boundary values
    fill_value: str = ""        # Default fill value for normal form submission
    source: str = "llm"         # "llm" or "heuristic"


@dataclass
class PageClassification:
    """LLM-inferred classification for an unknown page type."""
    page_type: str              # e.g., "SETTINGS_FORM", "APPROVAL_FORM"
    description: str = ""
    has_form: bool = True
    suggested_actions: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_FIELD_CLASSIFY_PROMPT = """You are a QA automation expert. Classify the following form fields that could not be identified by static rules.

For each field, determine:
1. semantic_role: A short UPPER_CASE name for what this field represents  
   (e.g., DEPARTMENT, LEAVE_TYPE, PRIORITY, EMPLOYEE_ID, ALLOWANCE, APPROVAL_STATUS)
2. description: Brief explanation of the field's purpose
3. valid_values: 2-3 plausible valid values (strings)
4. invalid_values: 2-3 edge-case/boundary values for ISP testing
5. fill_value: A sensible default value for normal form submission

Context:
- AUT URL: {aut_url}
- Page URL: {page_url}
- Page title: {page_title}
- Other known fields on this page: {known_fields}

Unknown fields to classify:
{unknown_fields}

Output ONLY a JSON array of objects, each with: field_key, semantic_role, description, valid_values, invalid_values, fill_value.
No explanations outside the JSON."""


_PAGE_CLASSIFY_PROMPT = """You are a QA automation expert. Classify the following web page that could not be identified by static rules.

Page info:
- URL: {page_url}
- Title: {page_title}
- Visible text snippet: {text_snippet}
- Form fields present: {field_summary}

Determine:
1. page_type: A short UPPER_CASE name (e.g., SETTINGS_FORM, APPROVAL_FORM, REPORT_PAGE, SEARCH_FORM)
2. description: Brief explanation of the page's purpose
3. has_form: true/false — does this page contain a submittable form?
4. suggested_actions: 2-3 strings describing what a QA tester should try on this page

Output ONLY a single JSON object with: page_type, description, has_form, suggested_actions."""


# ---------------------------------------------------------------------------
# LLMFieldClassifier
# ---------------------------------------------------------------------------

class LLMFieldClassifier:
    """LLM-based fallback classifier for unknown fields and pages.

    Cache is per-run — call ``clear()`` at the start of each agent run.
    """

    def __init__(self) -> None:
        self._field_cache: Dict[str, FieldClassification] = {}
        self._page_cache: Dict[str, PageClassification] = {}
        self._call_count: int = 0

    def clear(self) -> None:
        """Clear all LLM-generated classifications (called at run start)."""
        n_fields = len(self._field_cache)
        n_pages = len(self._page_cache)
        self._field_cache.clear()
        self._page_cache.clear()
        self._call_count = 0
        if n_fields or n_pages:
            _log("LLMClassifier", f"Cleared {n_fields} field + {n_pages} page classifications from prior run")

    @property
    def stats(self) -> Dict[str, int]:
        return {
            "cached_fields": len(self._field_cache),
            "cached_pages": len(self._page_cache),
            "llm_calls": self._call_count,
        }

    # ── Field key normalization ──────────────────────────────────────

    @staticmethod
    def _field_key(field_name: str, field_type: str) -> str:
        """Normalize field identifier for cache lookup."""
        name = field_name.lstrip('#').lower().strip()
        name = re.sub(r'[\[\]"\']', '', name)
        return f"{name}|{field_type.lower()}"

    # ── Field Classification ─────────────────────────────────────────

    def classify_fields(
        self,
        unknown_fields: List[Dict[str, str]],
        page_url: str,
        page_title: str,
        known_fields: List[str],
        llm_service: Optional["LLMFormService"],
        aut_url: str = "",
    ) -> Dict[str, FieldClassification]:
        """Classify multiple unknown fields in one LLM call.

        Args:
            unknown_fields: List of dicts with keys: name, type, label, placeholder
            page_url: The URL of the page containing the fields
            page_title: Page title for context
            known_fields: List of already-classified field roles on this page
            llm_service: LLM backend service
            aut_url: Application Under Test root URL

        Returns:
            Dict mapping field_key → FieldClassification
        """
        results: Dict[str, FieldClassification] = {}

        # Check cache first — return cached classifications
        uncached = []
        for uf in unknown_fields:
            key = self._field_key(uf.get("name", ""), uf.get("type", ""))
            if key in self._field_cache:
                results[key] = self._field_cache[key]
            else:
                uncached.append(uf)

        if not uncached:
            return results

        # Heuristic fallback if no LLM
        if not llm_service or not getattr(llm_service, '_backend', None):
            for uf in uncached:
                key = self._field_key(uf.get("name", ""), uf.get("type", ""))
                cls = self._heuristic_classify(uf)
                self._field_cache[key] = cls
                results[key] = cls
            return results

        # Build LLM prompt
        fields_desc = json.dumps(uncached, indent=2, ensure_ascii=False)
        prompt = _FIELD_CLASSIFY_PROMPT.format(
            aut_url=aut_url,
            page_url=page_url,
            page_title=page_title,
            known_fields=", ".join(known_fields) if known_fields else "(none)",
            unknown_fields=fields_desc,
        )

        try:
            raw = llm_service._backend.chat(
                prompt,
                "Classify these unknown form fields.",
                temperature=0.3,
                max_tokens=2048,
            )
            llm_service._call_count += 1
            self._call_count += 1

            from core.llm_service import _extract_json
            data = _extract_json(raw)

            if isinstance(data, dict):
                data = list(data.values())
                if data and isinstance(data[0], list):
                    data = data[0]

            if isinstance(data, list):
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    fname = item.get("field_key", "") or item.get("name", "")
                    # Try to match back to uncached fields
                    matched_uf = None
                    for uf in uncached:
                        if uf.get("name", "") == fname or self._field_key(fname, "") in self._field_key(uf.get("name", ""), uf.get("type", "")):
                            matched_uf = uf
                            break
                    if not matched_uf:
                        # Fall back: match by index
                        idx = data.index(item) if item in data else -1
                        if 0 <= idx < len(uncached):
                            matched_uf = uncached[idx]
                    if not matched_uf:
                        continue

                    key = self._field_key(matched_uf.get("name", ""), matched_uf.get("type", ""))
                    cls = FieldClassification(
                        semantic_role=str(item.get("semantic_role", "CUSTOM")).upper(),
                        description=str(item.get("description", "")),
                        valid_values=item.get("valid_values", []),
                        invalid_values=item.get("invalid_values", []),
                        fill_value=str(item.get("fill_value", "")),
                        source="llm",
                    )
                    self._field_cache[key] = cls
                    results[key] = cls
                    _log("LLMClassifier", f"  Classified '{matched_uf.get('name', '')}' → {cls.semantic_role} (fill='{cls.fill_value}')")

        except Exception as e:
            _log("LLMClassifier", f"LLM field classification failed: {e}")

        # Heuristic fallback for any fields still unclassified
        for uf in uncached:
            key = self._field_key(uf.get("name", ""), uf.get("type", ""))
            if key not in results:
                cls = self._heuristic_classify(uf)
                self._field_cache[key] = cls
                results[key] = cls

        return results

    def get_cached(self, field_name: str, field_type: str) -> Optional[FieldClassification]:
        """Look up a cached field classification."""
        key = self._field_key(field_name, field_type)
        return self._field_cache.get(key)

    # ── Page Classification ──────────────────────────────────────────

    def classify_page(
        self,
        page_url: str,
        page_title: str,
        text_snippet: str,
        field_summary: str,
        llm_service: Optional["LLMFormService"],
    ) -> Optional[PageClassification]:
        """Classify an unknown page type using LLM."""
        from urllib.parse import urlparse
        # Use URL path as cache key (strip query/fragment)
        parsed = urlparse(page_url)
        cache_key = re.sub(r'/\d+(/|$)', r'/{id}\1', parsed.path.rstrip('/'))

        if cache_key in self._page_cache:
            return self._page_cache[cache_key]

        if not llm_service or not getattr(llm_service, '_backend', None):
            return None

        prompt = _PAGE_CLASSIFY_PROMPT.format(
            page_url=page_url,
            page_title=page_title,
            text_snippet=text_snippet[:500],
            field_summary=field_summary,
        )

        try:
            raw = llm_service._backend.chat(
                prompt,
                "Classify this unknown page.",
                temperature=0.3,
                max_tokens=1024,
            )
            llm_service._call_count += 1
            self._call_count += 1

            from core.llm_service import _extract_json
            data = _extract_json(raw)

            if isinstance(data, dict):
                cls = PageClassification(
                    page_type=str(data.get("page_type", "UNKNOWN")).upper(),
                    description=str(data.get("description", "")),
                    has_form=bool(data.get("has_form", True)),
                    suggested_actions=data.get("suggested_actions", []),
                )
                self._page_cache[cache_key] = cls
                _log("LLMClassifier", f"Page '{page_url}' → {cls.page_type}: {cls.description}")
                return cls

        except Exception as e:
            _log("LLMClassifier", f"LLM page classification failed: {e}")

        return None

    # ── Heuristic fallback ───────────────────────────────────────────

    @staticmethod
    def _heuristic_classify(field_info: Dict[str, str]) -> FieldClassification:
        """Simple heuristic fallback when LLM is unavailable."""
        name = field_info.get("name", "").lower()
        ftype = field_info.get("type", "").lower()
        label = field_info.get("label", "").lower()
        placeholder = field_info.get("placeholder", "").lower()
        combined = f"{name} {label} {placeholder}"

        # Use field type if no other hints
        if ftype == "select":
            return FieldClassification(
                semantic_role="SELECT_OPTION",
                description=f"Select field: {name}",
                valid_values=["option1", "option2"],
                invalid_values=["", "invalid_option_xyz"],
                fill_value="option1",
                source="heuristic",
            )
        if ftype == "number":
            return FieldClassification(
                semantic_role="NUMBER_INPUT",
                description=f"Number field: {name}",
                valid_values=["1", "5", "10"],
                invalid_values=["", "-1", "99999", "abc"],
                fill_value="5",
                source="heuristic",
            )
        if ftype in ("date", "datetime-local"):
            return FieldClassification(
                semantic_role="DATE_INPUT",
                description=f"Date field: {name}",
                valid_values=["2025-06-15", "2025-01-01"],
                invalid_values=["", "not-a-date", "9999-99-99"],
                fill_value="2025-06-15",
                source="heuristic",
            )
        if "color" in combined or ftype == "color":
            return FieldClassification(
                semantic_role="COLOR",
                description=f"Color field: {name}",
                valid_values=["#ff0000", "#00ff00"],
                invalid_values=["", "not-a-color"],
                fill_value="#336699",
                source="heuristic",
            )

        # Generic text fallback
        return FieldClassification(
            semantic_role="TEXT_INPUT",
            description=f"Text field: {name}",
            valid_values=["TestValue", "Sample Data 123"],
            invalid_values=["", "A" * 500, "<script>alert(1)</script>"],
            fill_value="TestValue",
            source="heuristic",
        )


# ---------------------------------------------------------------------------
# Singleton accessor — one instance per process, cleared per run
# ---------------------------------------------------------------------------

_instance: Optional[LLMFieldClassifier] = None


def get_llm_field_classifier() -> LLMFieldClassifier:
    """Get the global per-run classifier instance."""
    global _instance
    if _instance is None:
        _instance = LLMFieldClassifier()
    return _instance


def clear_llm_field_classifier() -> None:
    """Clear the global classifier cache (call at run start)."""
    global _instance
    if _instance is not None:
        _instance.clear()
    else:
        _instance = LLMFieldClassifier()
