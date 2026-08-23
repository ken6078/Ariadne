"""Smart Delete Commander — late-stage topological deletion of created resources.

Collects delete/trash/remove elements discovered during exploration scanning.
15 minutes before timeout:
1. LLM reads InteractionTree + Delete_Operations
2. Topological sort: children first (考慮資料完整性約束，優先刪除沒有子資源的項目)
3. Rule engine executes the delete queue using InteractionTree paths
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from core.logging import _log, _think
from core.page_settle import settle as _settle

if TYPE_CHECKING:
    from main import AgentContext
    from agent_framework.interaction_tree import InteractionTree
    from core.llm_service import LLMFormService


# ---------------------------------------------------------------------------
# DeleteOperation — a discovered delete element
# ---------------------------------------------------------------------------

@dataclass
class DeleteOperation:
    """A delete/trash/remove element discovered during scanning."""
    url: str                    # page URL where the element was found
    selector: str               # CSS selector
    text: str                   # visible text of the element
    resource_hint: str = ""     # hint about what resource this deletes
    discovered_step: int = 0    # step when discovered

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "selector": self.selector,
            "text": self.text,
            "resource_hint": self.resource_hint,
            "discovered_step": self.discovered_step,
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "DeleteOperation":
        return DeleteOperation(
            url=d["url"],
            selector=d["selector"],
            text=d.get("text", ""),
            resource_hint=d.get("resource_hint", ""),
            discovered_step=d.get("discovered_step", 0),
        )


# Patterns that indicate a delete/remove action
_DELETE_PATTERNS = re.compile(
    r'\b(delete|remove|trash|destroy|cancel|revoke|reject)\b',
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# DeleteCommander — collects and executes delete operations
# ---------------------------------------------------------------------------

class DeleteCommander:
    """Manages late-stage deletion of created resources."""

    def __init__(self) -> None:
        self._operations: List[DeleteOperation] = []
        self._executed: List[Dict[str, Any]] = []
        self._seen_selectors: set = set()  # dedup: "url|selector"

    # ── Collection (during scanning) ───────────────────────────────────

    def record_delete_element(
        self,
        url: str,
        selector: str,
        text: str,
        resource_hint: str = "",
        step: int = 0,
    ) -> bool:
        """Record a delete element found during scanning. Returns True if new."""
        key = f"{url}|{selector}"
        if key in self._seen_selectors:
            return False
        self._seen_selectors.add(key)
        self._operations.append(DeleteOperation(
            url=url, selector=selector, text=text,
            resource_hint=resource_hint, discovered_step=step,
        ))
        return True

    # ── Queue building ─────────────────────────────────────────────────

    def build_delete_queue(
        self,
        interaction_tree: Optional["InteractionTree"] = None,
        llm_service: Optional["LLMFormService"] = None,
    ) -> List[Dict[str, Any]]:
        """Build a topologically sorted delete queue.

        If LLM is available, uses it to match delete ops to InteractionTree
        resources and sort by dependency. Otherwise, uses simple heuristic
        (reverse chronological order — last created first).
        """
        if not self._operations:
            _log("DeleteCmd", "No delete operations recorded")
            return []

        # If we have an InteractionTree, use topological sort
        if interaction_tree and len(interaction_tree) > 0:
            sorted_nodes = interaction_tree.topological_sort_for_deletion()
            queue = []

            # Try to match delete ops to InteractionTree nodes by URL
            node_urls = {n.url: n for n in sorted_nodes}
            used_ops = set()

            for node in sorted_nodes:
                # Find a delete operation on the same or parent URL
                for i, op in enumerate(self._operations):
                    if i in used_ops:
                        continue
                    if op.url == node.url or _urls_related(op.url, node.url):
                        queue.append({
                            "operation": op.to_dict(),
                            "resource_id": node.created_resource_id,
                            "node_id": node.node_id,
                            "parent_node": node.parent_node,
                            "creation_url": node.url,
                        })
                        used_ops.add(i)
                        break

            # Add remaining unmatched delete ops at the end
            for i, op in enumerate(self._operations):
                if i not in used_ops:
                    queue.append({
                        "operation": op.to_dict(),
                        "resource_id": None,
                        "node_id": None,
                        "parent_node": None,
                        "creation_url": None,
                    })

            _log("DeleteCmd", f"Built topological queue: {len(queue)} operations "
                 f"({len(used_ops)} matched to InteractionTree)")
            return queue

        # Fallback: reverse chronological order
        queue = []
        for op in reversed(self._operations):
            queue.append({
                "operation": op.to_dict(),
                "resource_id": None,
                "node_id": None,
                "parent_node": None,
                "creation_url": None,
            })
        _log("DeleteCmd", f"Built simple queue: {len(queue)} operations (reverse chronological)")
        return queue

    # ── Execution ──────────────────────────────────────────────────────

    def execute_delete_queue(
        self,
        ctx: "AgentContext",
        queue: List[Dict[str, Any]],
        time_budget_seconds: int = 600,
    ) -> int:
        """Execute the delete queue. Returns count of successful deletions."""
        from agent_framework import ActionCommand
        from core.classifiers import normalize_url as _normalize_url

        browser = ctx.runtime.browser
        start_time = time.time()
        success_count = 0

        _log("DeleteCmd", f"═══ Starting Smart Delete Commander ({len(queue)} operations, "
             f"budget={time_budget_seconds}s) ═══")
        _log("DeleteCmd", "請考慮資料完整性約束，優先刪除沒有子資源的項目")

        for i, item in enumerate(queue):
            elapsed = time.time() - start_time
            if elapsed > time_budget_seconds:
                _log("DeleteCmd", f"Time budget exhausted after {i} operations")
                break

            op = item["operation"]
            url = op["url"]
            selector = op["selector"]
            text = op.get("text", "")
            resource_id = item.get("resource_id", "")

            _log("DeleteCmd", f"  [{i+1}/{len(queue)}] Deleting: '{text}' at {url} "
                 f"(resource={resource_id or 'unknown'})")

            try:
                # Navigate to the page
                current_state = browser.observe_state()
                current_url = _normalize_url(str(current_state.get("url", "")))
                target_url = _normalize_url(url)
                if current_url != target_url:
                    browser.execute(ActionCommand(
                        goal_id="delete_nav", action_name="navigate",
                        params={"url": url},
                    ))

                # Click the delete element
                browser.execute(ActionCommand(
                    goal_id="delete_click", action_name="click",
                    params={"selector": selector},
                ))

                # Handle confirmation dialog/modal
                _handle_delete_confirmation(ctx)

                # Track coverage after deletion
                from main import _track_coverage
                post_state = browser.observe_state()
                _track_coverage(ctx, post_state)

                success_count += 1
                self._executed.append({
                    "operation": op,
                    "success": True,
                    "timestamp": time.time(),
                })
                _log("DeleteCmd", f"  ✓ Deleted successfully")

            except Exception as e:
                _log("DeleteCmd", f"  ✗ Delete failed: {e}")
                self._executed.append({
                    "operation": op,
                    "success": False,
                    "error": str(e),
                    "timestamp": time.time(),
                })

        _log("DeleteCmd", f"═══ Delete Commander complete: {success_count}/{len(queue)} successful ═══")
        return success_count

    # ── Persistence ────────────────────────────────────────────────────

    def save_operations(self, path: str) -> None:
        """Save discovered delete operations to JSON."""
        data = {
            "operations": [op.to_dict() for op in self._operations],
            "executed": self._executed,
        }
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @property
    def operation_count(self) -> int:
        return len(self._operations)

    @property
    def executed_count(self) -> int:
        return len(self._executed)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _urls_related(url1: str, url2: str) -> bool:
    """Check if two URLs are related (same base path)."""
    from urllib.parse import urlparse
    p1 = urlparse(url1)
    p2 = urlparse(url2)
    if p1.netloc != p2.netloc:
        return False
    # Check if one is a parent path of the other
    path1 = p1.path.rstrip("/")
    path2 = p2.path.rstrip("/")
    return path1.startswith(path2) or path2.startswith(path1)


def _handle_delete_confirmation(ctx: "AgentContext") -> None:
    """Handle confirmation dialogs that appear after clicking delete."""
    from agent_framework import ActionCommand
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return

    page = browser.page
    time.sleep(0.5)  # brief wait for modal/dialog

    # Check for browser dialog (window.confirm)
    # This is handled by Playwright's dialog handler if set up

    # Check for modal confirmation buttons
    confirm_selectors = [
        "button.btn-danger",
        "button.btn-warning",
        ".modal .btn-primary",
        ".modal .btn-danger",
        "button[data-action='confirm']",
        ".confirmation-dialog .confirm",
        ".modal-footer .btn-danger",
        "button:has-text('Yes')",
        "button:has-text('Confirm')",
        "button:has-text('OK')",
        "button:has-text('Delete')",
    ]
    for sel in confirm_selectors:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                browser.execute(ActionCommand(
                    goal_id="delete_confirm", action_name="click",
                    params={"selector": sel},
                ))
                try:
                    _settle(page, 5000)
                except Exception:
                    pass
                _log("DeleteCmd", f"  Confirmed deletion via {sel}")
                return
        except Exception:
            continue


def scan_for_delete_elements(ctx: "AgentContext", state: Dict[str, Any]) -> List[Dict[str, str]]:
    """Scan the current page for delete/trash/remove elements.

    Returns list of {url, selector, text} for each found element.
    """
    results = []
    browser = ctx.runtime.browser
    if not hasattr(browser, 'page'):
        return results

    page = browser.page
    url = str(state.get("url", ""))

    # Scan clickable elements for delete-like text/attributes
    try:
        elements = page.evaluate("""() => {
            const results = [];
            const deletePattern = /\\b(delete|remove|trash|destroy|cancel|revoke|reject)\\b/i;
            const selectors = 'a, button, input[type="button"], input[type="submit"], [role="button"], [onclick]';
            document.querySelectorAll(selectors).forEach((el, idx) => {
                const text = (el.textContent || '').trim();
                const title = el.getAttribute('title') || '';
                const ariaLabel = el.getAttribute('aria-label') || '';
                const className = el.className || '';
                const combined = text + ' ' + title + ' ' + ariaLabel + ' ' + className;
                if (deletePattern.test(combined)) {
                    // Build a selector
                    let sel = '';
                    if (el.id) {
                        sel = '#' + el.id;
                    } else if (el.getAttribute('data-action')) {
                        sel = `[data-action="${el.getAttribute('data-action')}"]`;
                    } else {
                        const tag = el.tagName.toLowerCase();
                        const cls = (el.className || '').split(' ').filter(c => c).slice(0, 2).join('.');
                        sel = cls ? `${tag}.${cls}` : `${tag}:nth-of-type(${idx + 1})`;
                    }
                    results.push({
                        selector: sel,
                        text: text.substring(0, 100),
                        title: title.substring(0, 100),
                    });
                }
            });
            return results;
        }""")
        for el_info in (elements or []):
            results.append({
                "url": url,
                "selector": el_info.get("selector", ""),
                "text": el_info.get("text", "") or el_info.get("title", ""),
            })
    except Exception:
        pass

    return results
