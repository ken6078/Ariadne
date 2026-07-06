"""InteractionTree — tracks form submissions and resource creation chains.

Records every successful form submission as a node in a tree structure:
  resource_id → {url, input_values, created_resource_id, parent_node}

Provides:
- FormStateHash: deterministic hash from form field names/ids/placeholders/labels
- Failure history per FormStateHash to avoid retrying known-bad payloads
- Topological sort for deletion (leaves-first ordering)
- JSON persistence for cross-run knowledge
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set


# ---------------------------------------------------------------------------
# FormStateHash — deterministic hash from form structure
# ---------------------------------------------------------------------------

@dataclass
class FormStateHash:
    """Computed from sorted input field features (name, id, placeholder, label)."""
    hash_value: str
    field_count: int
    field_names: List[str]

    @staticmethod
    def compute(form_fields: List[Dict[str, str]]) -> "FormStateHash":
        """Compute a FormStateHash from a list of form field descriptors.

        Each field dict should have keys: selector, name, id, placeholder, label.
        Fields of type button/submit/hidden are excluded.
        """
        features = []
        for ff in form_fields:
            f_type = ff.get("field_type", ff.get("html_type", ""))
            if f_type in ("button", "submit", "hidden"):
                continue
            parts = [
                ff.get("name", ff.get("name_attr", "")),
                ff.get("id", ff.get("id_attr", "")),
                ff.get("placeholder", ""),
                ff.get("label", ff.get("label_text", "")),
            ]
            # Normalize: lowercase, strip
            parts = [p.strip().lower() for p in parts]
            features.append("|".join(parts))

        features.sort()
        raw = "\n".join(features)
        h = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        names = [f.split("|")[0] for f in features if f.split("|")[0]]
        return FormStateHash(hash_value=h, field_count=len(features), field_names=names)


# ---------------------------------------------------------------------------
# InteractionNode — one form submission record
# ---------------------------------------------------------------------------

@dataclass
class InteractionNode:
    """A single form submission record in the InteractionTree."""
    node_id: str                        # unique id (auto-generated)
    url: str                            # page URL where form was submitted
    form_state_hash: str                # FormStateHash of the form
    input_values: Dict[str, str]        # semantic_role → value filled
    created_resource_id: Optional[str] = None  # if a new resource was created
    parent_node: Optional[str] = None   # parent node_id (for hierarchical resources)
    success: bool = True                # whether submission succeeded
    error_msg: Optional[str] = None     # error message if failed
    timestamp: float = 0.0              # time of recording

    def to_dict(self) -> Dict[str, Any]:
        return {
            "node_id": self.node_id,
            "url": self.url,
            "form_state_hash": self.form_state_hash,
            "input_values": self.input_values,
            "created_resource_id": self.created_resource_id,
            "parent_node": self.parent_node,
            "success": self.success,
            "error_msg": self.error_msg,
            "timestamp": self.timestamp,
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "InteractionNode":
        return InteractionNode(
            node_id=d["node_id"],
            url=d["url"],
            form_state_hash=d.get("form_state_hash", ""),
            input_values=d.get("input_values", {}),
            created_resource_id=d.get("created_resource_id"),
            parent_node=d.get("parent_node"),
            success=d.get("success", True),
            error_msg=d.get("error_msg"),
            timestamp=d.get("timestamp", 0.0),
        )


# ---------------------------------------------------------------------------
# InteractionTree — the main data structure
# ---------------------------------------------------------------------------

class InteractionTree:
    """Tracks form submissions and resource creation chains."""

    def __init__(self) -> None:
        self._nodes: Dict[str, InteractionNode] = {}  # node_id → InteractionNode
        self._failure_history: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        # form_state_hash → list of {input_values, error_msg}
        self._next_id: int = 0
        self._resource_to_node: Dict[str, str] = {}  # created_resource_id → node_id

    def _gen_id(self) -> str:
        self._next_id += 1
        return f"itn_{self._next_id:04d}"

    # ── Recording ──────────────────────────────────────────────────────

    def record_submission(
        self,
        url: str,
        form_state_hash: str,
        input_values: Dict[str, str],
        success: bool = True,
        created_resource_id: Optional[str] = None,
        parent_node: Optional[str] = None,
        error_msg: Optional[str] = None,
    ) -> str:
        """Record a form submission. Returns the node_id."""
        import time
        node_id = self._gen_id()
        node = InteractionNode(
            node_id=node_id,
            url=url,
            form_state_hash=form_state_hash,
            input_values=dict(input_values),
            created_resource_id=created_resource_id,
            parent_node=parent_node,
            success=success,
            error_msg=error_msg,
            timestamp=time.time(),
        )
        self._nodes[node_id] = node
        if created_resource_id:
            self._resource_to_node[created_resource_id] = node_id
        if not success and error_msg:
            self._failure_history[form_state_hash].append({
                "input_values": dict(input_values),
                "error_msg": error_msg,
            })
        return node_id

    def record_failure(self, form_state_hash: str, input_values: Dict[str, str],
                       error_msg: str) -> None:
        """Record a form submission failure without creating a full node."""
        self._failure_history[form_state_hash].append({
            "input_values": dict(input_values),
            "error_msg": error_msg,
        })

    # ── Query ──────────────────────────────────────────────────────────

    def has_failure(self, form_state_hash: str) -> bool:
        """Check if this form hash has any recorded failures."""
        return bool(self._failure_history.get(form_state_hash))

    def get_failures(self, form_state_hash: str) -> List[Dict[str, Any]]:
        """Get all recorded failures for a form hash."""
        return list(self._failure_history.get(form_state_hash, []))

    def get_children(self, node_id: str) -> List[str]:
        """Get child node IDs of a given node."""
        return [n.node_id for n in self._nodes.values() if n.parent_node == node_id]

    def get_all_resource_ids(self) -> Set[str]:
        """Get all created resource IDs."""
        return {n.created_resource_id for n in self._nodes.values()
                if n.created_resource_id and n.success}

    def get_node_by_resource(self, resource_id: str) -> Optional[InteractionNode]:
        """Get the InteractionNode that created a given resource."""
        nid = self._resource_to_node.get(resource_id)
        return self._nodes.get(nid) if nid else None

    def get_successful_submissions(self) -> List[InteractionNode]:
        """Get all successful submission nodes."""
        return [n for n in self._nodes.values() if n.success]

    # ── Topological sort (leaves first) ────────────────────────────────

    def topological_sort_for_deletion(self) -> List[InteractionNode]:
        """Return nodes in reverse-dependency order (leaves first).

        Children are deleted before their parents. Nodes without
        created_resource_id are excluded (nothing to delete).
        """
        # Build adjacency: parent → children
        children_map: Dict[str, List[str]] = defaultdict(list)
        deletable: Dict[str, InteractionNode] = {}

        for nid, node in self._nodes.items():
            if not node.success or not node.created_resource_id:
                continue
            deletable[nid] = node
            if node.parent_node and node.parent_node in self._nodes:
                children_map[node.parent_node].append(nid)

        # Kahn's algorithm for reverse topological order
        in_degree: Dict[str, int] = {nid: 0 for nid in deletable}
        for parent, kids in children_map.items():
            if parent in in_degree:
                for kid in kids:
                    if kid in in_degree:
                        in_degree[parent] += 1  # parent waits for children

        queue = [nid for nid, deg in in_degree.items() if deg == 0]
        result: List[InteractionNode] = []
        while queue:
            nid = queue.pop(0)
            result.append(deletable[nid])
            node = deletable[nid]
            if node.parent_node and node.parent_node in in_degree:
                in_degree[node.parent_node] -= 1
                if in_degree[node.parent_node] == 0:
                    queue.append(node.parent_node)

        return result

    # ── Persistence ────────────────────────────────────────────────────

    def save_to_file(self, path: str) -> None:
        """Save InteractionTree to JSON file."""
        data = {
            "nodes": {nid: n.to_dict() for nid, n in self._nodes.items()},
            "failure_history": dict(self._failure_history),
            "next_id": self._next_id,
            "resource_to_node": dict(self._resource_to_node),
        }
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @classmethod
    def load_from_file(cls, path: str) -> "InteractionTree":
        """Load InteractionTree from JSON file."""
        tree = cls()
        if not os.path.exists(path):
            return tree
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for nid, nd in data.get("nodes", {}).items():
            tree._nodes[nid] = InteractionNode.from_dict(nd)
        tree._failure_history = defaultdict(list, data.get("failure_history", {}))
        tree._next_id = data.get("next_id", len(tree._nodes))
        tree._resource_to_node = data.get("resource_to_node", {})
        return tree

    def __len__(self) -> int:
        return len(self._nodes)

    def __repr__(self) -> str:
        succ = sum(1 for n in self._nodes.values() if n.success)
        fail = len(self._nodes) - succ
        return f"InteractionTree(nodes={len(self._nodes)}, success={succ}, fail={fail})"
