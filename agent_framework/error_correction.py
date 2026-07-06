"""ErrorCorrectionEngine — Minimal-Change Diagnosis & Ablation Probing.

Post-submit analysis:
1. DOM diff (before/after) — detect new .is-invalid, aria-invalid, error text
2. Map errors to fields — proximity-based, DOM structure-based
3. Minimal correction — only modify problematic fields
4. Ablation probing — one-by-one when ambiguous
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class DOMSnapshot:
    """Captured state of error-related DOM elements."""
    text_content: str = ""
    invalid_selectors: List[str] = field(default_factory=list)
    aria_invalid_selectors: List[str] = field(default_factory=list)
    error_texts: List[str] = field(default_factory=list)


@dataclass
class DOMDiff:
    """Delta between two DOM snapshots."""
    new_error_texts: List[str] = field(default_factory=list)
    new_invalid_selectors: List[str] = field(default_factory=list)
    new_aria_invalid_selectors: List[str] = field(default_factory=list)
    is_success: bool = False
    is_failure: bool = False

    @property
    def has_new_errors(self) -> bool:
        return bool(
            self.new_error_texts
            or self.new_invalid_selectors
            or self.new_aria_invalid_selectors
        )


@dataclass
class ErrorFieldMapping:
    """Links an error message to the field(s) it relates to."""
    error_text: str
    field_selectors: List[str] = field(default_factory=list)
    field_roles: List[str] = field(default_factory=list)
    source: str = "dom"  # dom | proximity | ablation


@dataclass
class CorrectionResult:
    """Result of a correction attempt."""
    corrected_payload: Dict[str, str]
    modified_fields: List[str]
    static_fields: List[str]
    strategy: str  # targeted | ablation_needed


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_SUCCESS_PHRASES = [
    "settings were saved", "welcome back", "successfully", "saved successfully",
    "has been created", "has been updated", "has been deleted",
    "logged in", "signed in", "thank you",
]


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class ErrorCorrectionEngine:
    """Diagnose form errors and produce minimal corrections."""

    # ---- DOM snapshot capture ----

    def capture_snapshot(self, page: Any) -> DOMSnapshot:
        """Capture current error-relevant DOM state.

        Args:
            page: Playwright page object (or mock with query_selector_all).
        """
        snap = DOMSnapshot()
        try:
            snap.text_content = page.text_content("body") or ""
        except Exception:
            snap.text_content = ""

        # .is-invalid elements
        try:
            for el in page.query_selector_all(".is-invalid"):
                name = el.get_attribute("name") or el.get_attribute("id") or ""
                if name:
                    snap.invalid_selectors.append(name)
        except Exception:
            pass

        # [aria-invalid="true"] elements
        try:
            for el in page.query_selector_all("[aria-invalid='true']"):
                name = el.get_attribute("name") or el.get_attribute("id") or ""
                if name:
                    snap.aria_invalid_selectors.append(name)
        except Exception:
            pass

        # Visible error text — CSS framework patterns + ARIA/HTML5 standards
        for sel in (".alert-danger", ".invalid-feedback", ".error-message",
                     ".field-error", ".help-block", "[role='alert']"):
            try:
                for el in page.query_selector_all(sel):
                    if el.is_visible():
                        text = (el.text_content() or "").strip()
                        if text and len(text) < 500:
                            snap.error_texts.append(text)
            except Exception:
                pass

        return snap

    # ---- Diff computation ----

    def compute_diff(self, before: DOMSnapshot, after: DOMSnapshot) -> DOMDiff:
        """Compare two snapshots and return the delta."""
        diff = DOMDiff()
        before_errors = set(before.error_texts)
        diff.new_error_texts = [t for t in after.error_texts if t not in before_errors]

        before_invalid = set(before.invalid_selectors)
        diff.new_invalid_selectors = [
            s for s in after.invalid_selectors if s not in before_invalid
        ]

        before_aria = set(before.aria_invalid_selectors)
        diff.new_aria_invalid_selectors = [
            s for s in after.aria_invalid_selectors if s not in before_aria
        ]

        after_lower = after.text_content.lower()
        before_lower = before.text_content.lower()
        diff.is_success = any(
            s in after_lower and s not in before_lower for s in _SUCCESS_PHRASES
        )
        diff.is_failure = diff.has_new_errors
        return diff

    # ---- Error → field mapping ----

    def map_errors_to_fields(
        self,
        page: Any,
        error_texts: List[str],
        form_fields: List[Dict[str, str]],
    ) -> List[ErrorFieldMapping]:
        """Map error messages to specific form fields.

        Strategy:
        1. DOM — .is-invalid / aria-invalid direct match with sibling feedback
        2. Text — error message mentions field name
        """
        mappings: List[ErrorFieldMapping] = []

        # 1. DOM direct match
        if page is not None:
            try:
                for el in page.query_selector_all(
                    ".is-invalid, [aria-invalid='true']"
                ):
                    name = el.get_attribute("name") or el.get_attribute("id") or ""
                    if not name:
                        continue
                    selector = (
                        f"#{name}" if el.get_attribute("id")
                        else f"[name='{name}']"
                    )
                    # Find sibling feedback text
                    feedback = ""
                    try:
                        feedback = el.evaluate(
                            """el => {
                            let n = el.nextElementSibling;
                            if (n && (n.classList.contains('invalid-feedback') ||
                                      n.classList.contains('help-block')))
                                return n.textContent.trim();
                            let p = el.parentElement;
                            if (p) {
                                let fb = p.querySelector(
                                    '.invalid-feedback,.help-block,.error-message');
                                if (fb) return fb.textContent.trim();
                            }
                            return '';
                        }"""
                        )
                    except Exception:
                        pass
                    role = self._selector_to_role(name, form_fields)
                    mappings.append(ErrorFieldMapping(
                        error_text=feedback or "(is-invalid)",
                        field_selectors=[selector],
                        field_roles=[role] if role else [],
                        source="dom",
                    ))
            except Exception:
                pass

        # 2. Text-based match
        if not mappings and error_texts:
            for error in error_texts:
                el = error.lower()
                for ff in form_fields:
                    fname = (ff.get("name") or "").lower()
                    frole = (ff.get("semantic_role") or "").lower()
                    if (fname and fname in el) or (frole and frole in el):
                        mappings.append(ErrorFieldMapping(
                            error_text=error,
                            field_selectors=[ff.get("selector", "")],
                            field_roles=[ff.get("semantic_role", "")],
                            source="proximity",
                        ))
                        break

        return mappings

    # ---- Minimal correction ----

    def diagnose_and_fix(
        self,
        last_payload: Dict[str, str],
        error_mappings: List[ErrorFieldMapping],
        generator: Any,
    ) -> CorrectionResult:
        """Apply Minimal Change Principle — only modify error-related fields."""
        new_payload = dict(last_payload)
        target_roles: set[str] = set()
        for m in error_mappings:
            target_roles.update(m.field_roles)

        modified: List[str] = []
        static: List[str] = []

        if target_roles:
            for role in last_payload:
                if role in target_roles:
                    new_payload[role] = generator.generate(role)
                    modified.append(role)
                else:
                    static.append(role)
            return CorrectionResult(new_payload, modified, static, "targeted")

        return CorrectionResult(
            new_payload, [], list(last_payload.keys()), "ablation_needed"
        )

    def ablation_probe_order(self, payload: Dict[str, str]) -> List[str]:
        """Return fields in order for one-by-one ablation probing."""
        return list(payload.keys())

    # ---- Helpers ----

    @staticmethod
    def _selector_to_role(name: str, form_fields: List[Dict[str, str]]) -> str:
        """Map field name/id back to its semantic role."""
        for ff in form_fields:
            if ff.get("name") == name or ff.get("id") == name:
                return ff.get("semantic_role", "")
            sel = ff.get("selector", "")
            if name and name in sel:
                return ff.get("semantic_role", "")
        return ""
