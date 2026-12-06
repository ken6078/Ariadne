"""Component interaction memory for learned field interaction recipes.

Stores lightweight per-session knowledge about *how* a component should be
interacted with, keyed by a structural signature rather than a raw selector.
"""

from __future__ import annotations

import re
import os
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple

from agent_framework.resource_injector import canonicalize_semantic_role

_TOKEN_RE = re.compile(r"[a-z0-9_#-]{3,}")
_STOPWORDS = {
    "input", "field", "enter", "value", "label", "select", "textarea",
    "text", "form", "placeholder", "with", "your", "this", "that",
}


def normalize_recipe_type(recipe_type: str) -> str:
    value = (recipe_type or "").strip().upper().replace("-", "_").replace(" ", "_")
    mapping = {
        "NATIVE_FILL": "native_fill",
        "FILL": "native_fill",
        "NATIVE_SELECT": "native_select",
        "SELECT": "native_select",
        "TYPE_ENTER": "type_enter",
        "PRESS_ENTER": "type_enter",
        "CODE_EDITOR_ACE": "code_editor_ace",
        "ACE_EDITOR": "code_editor_ace",
        "ACE": "code_editor_ace",
        "CODE_EDITOR_CODEMIRROR": "code_editor_codemirror",
        "CODEMIRROR_EDITOR": "code_editor_codemirror",
        "CODEMIRROR": "code_editor_codemirror",
    }
    return mapping.get(value, value.lower() if value else "")


def _tokenize(parts: Iterable[str]) -> Tuple[str, ...]:
    seen = []
    for part in parts:
        for token in _TOKEN_RE.findall((part or "").lower()):
            if token in _STOPWORDS:
                continue
            if token not in seen:
                seen.append(token)
    return tuple(seen[:10])


@dataclass(frozen=True)
class ComponentSignature:
    kind: str
    semantic_role: str
    tokens: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def key(self) -> str:
        token_blob = ",".join(self.tokens[:6])
        return f"{self.kind}|{self.semantic_role}|{token_blob}"


@dataclass
class ComponentRecipe:
    recipe_type: str
    confidence: float = 0.7
    source: str = "memory"
    success_count: int = 0
    failure_count: int = 0
    notes: str = ""
    # Executable step-plan for widgets the closed recipe_type vocabulary can't express
    # (e.g. agilefant's dynamictable inline edit: click cell -> type spawned editor ->
    # blur). JSON-able so it can be LLM-synthesized, persisted, and replayed. When
    # present, recipe_type is "step_plan" and the executor runs these instead of a
    # native fill. Each step: {"op": ..., optional "sel"/"val"/"ms"}; "{anchor}" and
    # "{value}" in sel/val are substituted at execution time.
    steps: Optional[List[dict]] = None


# Step ops the interaction-step executor understands. Kept small and generic so a
# synthesized plan is auditable and safe.
_STEP_OPS = frozenset({
    "click_anchor",    # JS-click the perceived component element (the anchor)
    "click",           # JS-click sel
    "await",           # wait for a fixed sel to be visible (a spawned inline editor)
    "await_new_input", # GENERIC: wait for ANY editable element that appeared after the
                       # click (DOM-diff) — no framework-specific selector. Portable
                       # across inline-edit widgets (agilefant dynamictable / x-editable
                       # / contenteditable / React inline edit).
    "type",            # set value on sel (or last-active) + fire input/change
    "type_spawned",    # GENERIC: type into the element found by await_new_input
    "press",           # keyboard press val (e.g. Enter/Tab) on sel/active
    "blur",            # dispatch change + blur on sel/active/spawned (framework commit)
    "wait",            # wait ms
})


def validate_step_plan(steps: Optional[List[dict]]) -> bool:
    """A step-plan is usable only if every step has a known op (guards against
    malformed LLM output before we execute anything against a live page)."""
    if not steps or not isinstance(steps, list):
        return False
    return all(isinstance(s, dict) and s.get("op") in _STEP_OPS for s in steps)


@dataclass
class ComponentMemoryEntry:
    signature: ComponentSignature
    recipe: ComponentRecipe


@dataclass
class MemorySuggestion:
    signature: ComponentSignature
    recipe_type: str
    confidence: float
    source: str
    steps: Optional[List[dict]] = None


def build_component_signature(
    *,
    field_type: str,
    semantic_role: str,
    name_attr: str = "",
    id_attr: str = "",
    label_text: str = "",
    placeholder: str = "",
    context_text: str = "",
    selector: str = "",
    code_editor: str = "",
) -> ComponentSignature:
    kind = (code_editor or field_type or "text").strip().lower() or "text"
    role = canonicalize_semantic_role(semantic_role)
    tokens = _tokenize([
        name_attr, id_attr, label_text, placeholder, context_text, selector,
    ])
    return ComponentSignature(kind=kind, semantic_role=role, tokens=tokens)


class ComponentInteractionMemory:
    """Per-session learned interaction recipes for form components."""

    def __init__(self) -> None:
        self.enabled = os.environ.get("COMPONENT_MEMORY_ENABLED", "1").lower() not in {"0", "false", "no"}
        self._entries: dict[str, ComponentMemoryEntry] = {}

    def remember_success(
        self,
        signature: ComponentSignature,
        recipe_type: str,
        *,
        source: str = "memory",
        notes: str = "",
        steps: Optional[List[dict]] = None,
    ) -> None:
        if not self.enabled:
            return
        # A step-plan recipe (steps present) is stored under recipe_type "step_plan";
        # reject a malformed plan so we never persist/replay something unexecutable.
        if steps is not None:
            if not validate_step_plan(steps):
                return
            normalized = "step_plan"
        else:
            normalized = normalize_recipe_type(recipe_type)
        if not normalized:
            return
        key = signature.key
        entry = self._entries.get(key)
        if entry and entry.recipe.recipe_type == normalized:
            entry.recipe.success_count += 1
            entry.recipe.confidence = min(0.98, entry.recipe.confidence + 0.08)
            if notes and not entry.recipe.notes:
                entry.recipe.notes = notes
            if steps is not None:
                entry.recipe.steps = steps
            return
        self._entries[key] = ComponentMemoryEntry(
            signature=signature,
            recipe=ComponentRecipe(
                recipe_type=normalized,
                confidence=0.78 if source == "llm" else 0.72,
                source=source,
                success_count=1,
                notes=notes,
                steps=steps,
            ),
        )

    def remember_failure(self, signature: ComponentSignature, recipe_type: str) -> None:
        if not self.enabled:
            return
        normalized = normalize_recipe_type(recipe_type)
        entry = self._entries.get(signature.key)
        if not entry or entry.recipe.recipe_type != normalized:
            return
        entry.recipe.failure_count += 1
        entry.recipe.confidence = max(0.1, entry.recipe.confidence - 0.18)

    def suggest(self, signature: ComponentSignature) -> Optional[MemorySuggestion]:
        if not self.enabled:
            return None
        exact = self._entries.get(signature.key)
        if exact and exact.recipe.confidence >= 0.45:
            return MemorySuggestion(
                signature=signature,
                recipe_type=exact.recipe.recipe_type,
                confidence=exact.recipe.confidence,
                source="memory",
                steps=exact.recipe.steps,
            )

        best: Optional[tuple[float, ComponentMemoryEntry]] = None
        for entry in self._entries.values():
            if entry.signature.kind != signature.kind:
                continue
            score = self._similarity(signature, entry.signature)
            # A step-plan is knowledge about HOW to operate a widget *kind* (all
            # dynamictable cells interact identically regardless of which field), so
            # it generalizes across instances of the same kind even when the volatile
            # per-instance tokens (cell-2 vs cell-8) don't overlap. Native fills stay
            # token-specific.
            if entry.recipe.steps:
                score = max(score, 0.9)
            if score < 0.62:
                continue
            if best is None or score > best[0]:
                best = (score, entry)

        if best is None:
            return None

        score, entry = best
        if entry.recipe.confidence < 0.45:
            return None
        return MemorySuggestion(
            signature=signature,
            recipe_type=entry.recipe.recipe_type,
            confidence=min(0.95, (entry.recipe.confidence + score) / 2.0),
            source="memory",
            steps=entry.recipe.steps,
        )

    def export_entries(self):
        from dataclasses import asdict
        return [asdict(entry) for entry in self._entries.values()] if self.enabled else []

    def import_entries(self, entries):
        if not self.enabled and entries:
            raise ValueError('Cannot transfer memory to a disabled method')
        for item in entries:
            sig = dict(item['signature'])
            sig['tokens'] = tuple(sig['tokens'])
            signature = ComponentSignature(**sig)
            recipe = ComponentRecipe(**item['recipe'])
            if recipe.steps is not None and not validate_step_plan(recipe.steps):
                raise ValueError('Invalid transferred interaction steps')
            self._entries[signature.key] = ComponentMemoryEntry(signature, recipe)

    @staticmethod
    def _similarity(a: ComponentSignature, b: ComponentSignature) -> float:
        if a.kind != b.kind:
            return 0.0
        a_tokens = set(a.tokens)
        b_tokens = set(b.tokens)
        token_score = 0.0
        if a_tokens or b_tokens:
            token_score = len(a_tokens & b_tokens) / max(1, len(a_tokens | b_tokens))
        role_bonus = 0.25 if a.semantic_role == b.semantic_role else 0.0
        return min(1.0, token_score + role_bonus)
