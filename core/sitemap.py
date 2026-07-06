"""State fingerprinting & graph-based web map with deduplication.

Responsibilities
----------------
- ``get_fingerprint(html, url)`` — structure-only DOM fingerprint that filters
  dynamic noise (timestamps, random IDs, usernames, CSRF tokens).
- ``StateNode`` — a *page state* node in the web map, holding the fingerprint,
  URL, and an ordered list of discovered actions.
- ``GraphManager`` — a dictionary-backed graph ``{fingerprint: StateNode}``
  with loop-back edge detection (``check_equivalence``).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse


# ---------------------------------------------------------------------------
# Dynamic-content noise filters
# ---------------------------------------------------------------------------

# Attributes whose *values* are almost always dynamic and should be ignored.
_DYNAMIC_ATTR_NAMES = frozenset({
    "value", "data-id", "data-reactid", "data-react-checksum",
    "nonce", "data-nonce", "data-csrf", "data-token",
    "style",                   # inline styles may change on resize
})

# HTML tags that carry timestamped / session-specific content.
_SKIP_TAGS = frozenset({"script", "noscript", "style", "svg", "path", "meta", "link"})

# Regex for text that is almost certainly dynamic.
_DYNAMIC_TEXT_RE = re.compile(
    r"""
    \d{4}[-/]\d{1,2}[-/]\d{1,2}            |  # dates  2024-03-30
    \d{1,2}:\d{2}(:\d{2})?                 |  # times  14:05  /  14:05:30
    \b[0-9a-f]{8,}\b                        |  # hex IDs / tokens
    \b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9]{8,}\b  |  # mixed letter+digit, 8+ chars (e.g. "xyz987abc654")
    \b[A-Za-z0-9_-]{20,}\b                 |  # long random strings (JWTs, nonces)
    \bcsrf[_-]?\w+\b                        |  # csrf tokens
    \b\d{6,}\b                                 # numeric IDs 6+ digits
    """,
    re.VERBOSE | re.IGNORECASE,
)

# Maximum text length to include in fingerprint — longer text is likely
# dynamic content (user posts, descriptions, etc.) rather than structure.
_MAX_TEXT_LEN_FOR_FINGERPRINT = 40


# ---------------------------------------------------------------------------
# HTML → tag-structure collector  (lightweight, no 3rd-party dep)
# ---------------------------------------------------------------------------

class _TagStructureCollector(HTMLParser):
    """Walk the HTML and collect a normalised tag-structure string.

    Only structural tags are kept (``<div>``, ``<form>``, ``<input>``, …).
    Dynamic text / attribute values are stripped so that the same *page
    layout* always yields the same fingerprint, regardless of user-specific
    or time-specific content.
    """

    def __init__(self) -> None:
        super().__init__()
        self.parts: List[str] = []
        self._skip_depth: int = 0           # > 0 → inside a skipped tag

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        # Keep tag + stable attribute *names* + selected stable values
        stable_attrs: List[str] = []
        for name, val in attrs:
            if name in _DYNAMIC_ATTR_NAMES:
                continue
            # For some attributes the *value* is structural (type, role, name, id …)
            if name in ("type", "role", "name", "id", "for", "aria-label",
                        "placeholder", "href", "action", "method"):
                safe_val = _DYNAMIC_TEXT_RE.sub("", val or "").strip()
                stable_attrs.append(f"{name}={safe_val}" if safe_val else name)
            else:
                stable_attrs.append(name)

        attr_str = " ".join(sorted(stable_attrs))
        self.parts.append(f"<{tag} {attr_str}>" if attr_str else f"<{tag}>")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth > 0:
            return
        self.parts.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        # Strip known-dynamic tokens from visible text
        cleaned = _DYNAMIC_TEXT_RE.sub("", data).strip()
        # Only keep short text (labels, button names, headings); discard
        # long running text that is more likely to be dynamic user content.
        if cleaned and len(cleaned) <= _MAX_TEXT_LEN_FOR_FINGERPRINT:
            self.parts.append(cleaned)


# ---------------------------------------------------------------------------
# Public API — fingerprint
# ---------------------------------------------------------------------------

def _normalize_url_for_fingerprint(url: str) -> str:
    """Strip query string, fragment, and trailing slash for fingerprinting."""
    parsed = urlparse(url)
    clean = urlunparse((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", "", ""))
    return clean


def get_fingerprint(html: str, url: str) -> str:
    """Compute a *structure-only* fingerprint of a web page.

    The fingerprint ignores:
    - Timestamps, random IDs, CSRF tokens in text and attributes.
    - ``<script>``, ``<style>``, ``<svg>``, ``<meta>`` contents.
    - Query strings and fragments in the URL.

    Returns a 16-char hex digest (SHA-256 truncated).
    """
    norm_url = _normalize_url_for_fingerprint(url)

    collector = _TagStructureCollector()
    try:
        collector.feed(html or "")
    except Exception:
        pass  # malformed HTML — use whatever was collected

    structure = " ".join(collector.parts)
    raw = f"{norm_url}|{structure}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# StateNode — a page state in the web map
# ---------------------------------------------------------------------------

@dataclass
class PageAction:
    """An action available on a page state."""
    selector: str
    action_type: str          # "click", "fill", "navigate", …
    label: str = ""           # visible text / aria-label
    crud_intent: str = ""     # CREATE / READ / UPDATE / DELETE / UNKNOWN
    tried: bool = False
    result_fingerprint: Optional[str] = None  # target state after execution


@dataclass
class SitemapStateNode:
    """A node in the web graph representing a unique page state."""
    fingerprint: str
    url: str
    actions: List[PageAction] = field(default_factory=list)
    visit_count: int = 0
    # Metadata
    page_title: str = ""
    has_form: bool = False

    def mark_visited(self) -> None:
        self.visit_count += 1


# ---------------------------------------------------------------------------
# Edge — a transition between two page states
# ---------------------------------------------------------------------------

@dataclass
class SitemapEdge:
    """Directed edge in the web map."""
    from_fp: str                    # source fingerprint
    to_fp: str                      # target fingerprint
    action_selector: str = ""       # which element was interacted with
    action_type: str = ""           # click / fill / navigate
    is_loopback: bool = False       # True when to_fp == existing node (dedup)
    payload: Dict[str, str] = field(default_factory=dict)  # form data that triggered the transition


# ---------------------------------------------------------------------------
# GraphManager — the web map
# ---------------------------------------------------------------------------

class GraphManager:
    """Dictionary-backed directed graph for web-state deduplication.

    ``nodes[fingerprint] → SitemapStateNode``

    When ``check_equivalence`` detects that a new fingerprint already exists,
    a loop-back edge is created instead of a new node — this prevents the
    state space from exploding.
    """

    def __init__(self) -> None:
        self.nodes: Dict[str, SitemapStateNode] = {}
        self.edges: List[SitemapEdge] = []
        self._current_fp: Optional[str] = None   # pointer to "where the agent is now"

    @property
    def current_fingerprint(self) -> Optional[str]:
        return self._current_fp

    @property
    def current_node(self) -> Optional[SitemapStateNode]:
        if self._current_fp and self._current_fp in self.nodes:
            return self.nodes[self._current_fp]
        return None

    # -- Core operations ---------------------------------------------------

    def check_equivalence(self, new_fp: str) -> bool:
        """Return *True* if ``new_fp`` already exists in the graph.

        When it exists the caller should create a loop-back edge rather
        than a new node.
        """
        return new_fp in self.nodes

    def visit_state(self, fingerprint: str, url: str, *,
                    page_title: str = "", has_form: bool = False) -> Tuple[SitemapStateNode, bool]:
        """Register a page visit; return ``(node, is_new)``.

        If the fingerprint already exists, the existing node is reused and
        ``is_new`` is *False*.
        """
        is_new = fingerprint not in self.nodes
        if is_new:
            node = SitemapStateNode(
                fingerprint=fingerprint,
                url=url,
                page_title=page_title,
                has_form=has_form,
            )
            self.nodes[fingerprint] = node
        else:
            node = self.nodes[fingerprint]
            # Update URL if it changed (redirects, canonical)
            if url and url != node.url:
                node.url = url

        node.mark_visited()

        # If there was a previous position, record the transition edge
        prev_fp = self._current_fp
        if prev_fp and prev_fp != fingerprint:
            self.edges.append(SitemapEdge(
                from_fp=prev_fp,
                to_fp=fingerprint,
                is_loopback=not is_new,
            ))

        self._current_fp = fingerprint
        return node, is_new

    def add_edge(self, from_fp: str, to_fp: str, *,
                 action_selector: str = "",
                 action_type: str = "",
                 payload: Optional[Dict[str, str]] = None,
                 is_loopback: bool = False) -> SitemapEdge:
        """Explicitly add a transition edge (e.g. after a form submit)."""
        edge = SitemapEdge(
            from_fp=from_fp,
            to_fp=to_fp,
            action_selector=action_selector,
            action_type=action_type,
            is_loopback=is_loopback,
            payload=payload or {},
        )
        self.edges.append(edge)
        return edge

    def register_actions(self, fingerprint: str, actions: List[PageAction]) -> None:
        """Register discoverable actions for a state node (dedup by selector)."""
        node = self.nodes.get(fingerprint)
        if not node:
            return
        existing = {a.selector for a in node.actions}
        for a in actions:
            if a.selector not in existing:
                node.actions.append(a)
                existing.add(a.selector)

    def get_untried_actions(self, fingerprint: str) -> List[PageAction]:
        """Return actions on a node that haven't been tried yet."""
        node = self.nodes.get(fingerprint)
        if not node:
            return []
        return [a for a in node.actions if not a.tried]

    def mark_action_tried(self, fingerprint: str, selector: str,
                          result_fp: Optional[str] = None) -> None:
        """Mark an action as tried and optionally record where it led."""
        node = self.nodes.get(fingerprint)
        if not node:
            return
        for a in node.actions:
            if a.selector == selector:
                a.tried = True
                a.result_fingerprint = result_fp
                break

    # -- Query helpers -----------------------------------------------------

    def unvisited_nodes(self) -> List[SitemapStateNode]:
        """Return nodes with ``visit_count == 0``."""
        return [n for n in self.nodes.values() if n.visit_count == 0]

    def loopback_edges(self) -> List[SitemapEdge]:
        """Return all loop-back (dedup) edges."""
        return [e for e in self.edges if e.is_loopback]

    def stats(self) -> Dict[str, int]:
        return {
            "total_nodes": len(self.nodes),
            "total_edges": len(self.edges),
            "loopback_edges": len(self.loopback_edges()),
            "nodes_with_forms": sum(1 for n in self.nodes.values() if n.has_form),
        }
