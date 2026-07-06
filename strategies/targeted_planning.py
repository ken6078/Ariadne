"""Coverage-directed targeted task planning and execution.

When rule-based BFS exploration plateaus, this module turns the fresh observed
state map into a short targeted task window:

  Phase 1 — Coverage Task Planning:
    • Summarizer: converts page states (from DirectedGraph) into NL descriptions
    • Reviser:    analyses coverage gaps + state descriptions → test tasks

  Phase 2 — Grounded Task Execution:
    • Navigator:  finds shortest path in STG to the target state
    • Executor:   grounds semantic actions onto live widgets and verifies outcome
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, List, Optional, TYPE_CHECKING
from urllib.parse import urlparse

from core.logging import _log, _think
from core import prompts as _prompts
from core.classifiers import normalize_url as _normalize_url
from core.structured_observer import capture_structured_observer_snapshot
from core.widget_matcher import WidgetMatcher
from agent_framework import (
    ActionCommand,
    DirectedGraph,
    PlanningNode,
    StateNode,
)

if TYPE_CHECKING:
    from main import AgentContext


_LOCATOR_PREFIX_RE = re.compile(r"^\s*(?:#|\.|//|xpath\b|css=)", re.IGNORECASE)
_LOCATOR_COMPOUND_RE = re.compile(
    r"^\s*(?:[a-z][\w-]*\s*)?(?:[#.\[]|:[\w-]+|\s*>|\s*\+|\s*~)",
    re.IGNORECASE,
)
_TASK_ACTION_TYPES = {"click", "fill", "select", "navigate"}
_NAVIGATION_TASK_RE = re.compile(
    r"\b(navigat\w*|browse|switch|go to|open page|visit page|view|tab|section|categories|recent|tags|popular|unread|groups|home|dashboard)\b",
    re.IGNORECASE,
)
_WORKFLOW_TASK_RE = re.compile(
    r"\b(create|add|new|edit|save|submit|update|delete|remove|fill|form|compose|reply|post|employee|absence|leave|department|settings)\b",
    re.IGNORECASE,
)


def _env_enabled(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _looks_like_locator(text: str) -> bool:
    cleaned = str(text or "").strip()
    if not cleaned:
        return False
    if _LOCATOR_PREFIX_RE.search(cleaned) or _LOCATOR_COMPOUND_RE.search(cleaned):
        return True
    return any(token in cleaned.lower() for token in ("[name=", "[aria-", ":nth-", "button#", "input#"))


def _semantic_action_target(action: Dict[str, Any]) -> str:
    """Return a semantic target only when the planner did not emit a locator."""
    semantic = str(
        action.get("target_description")
        or action.get("widget_description")
        or action.get("semantic_target")
        or ""
    ).strip()
    if semantic and not _looks_like_locator(semantic):
        return " ".join(semantic.split())[:240]

    raw_target = str(action.get("target") or "").strip()
    if raw_target and not _looks_like_locator(raw_target) and not raw_target.startswith("http"):
        return " ".join(raw_target.split())[:240]
    return ""


def _normalize_planned_actions(actions: Any) -> List[Dict[str, Any]]:
    """Keep semantic task actions and discard planner-invented selectors."""
    normalized: List[Dict[str, Any]] = []
    for action in actions or []:
        if not isinstance(action, dict):
            continue
        action_type = str(action.get("type") or action.get("action_type") or "click").strip().lower()
        if action_type == "type":
            action_type = "fill"
        if action_type not in _TASK_ACTION_TYPES:
            continue

        item: Dict[str, Any] = {"type": action_type}
        if action_type == "navigate":
            target_url = str(
                action.get("target_url")
                or action.get("url")
                or action.get("target")
                or action.get("value")
                or ""
            ).strip()
            if not target_url:
                continue
            item["target_url"] = target_url[:500]
        else:
            semantic_target = _semantic_action_target(action)
            if not semantic_target:
                continue
            item["target_description"] = semantic_target
            if action_type in {"fill", "select"}:
                item["value"] = str(action.get("value") or action.get("input_text") or "").strip()[:500]
        intent = str(action.get("intent") or "").strip()
        if intent:
            item["intent"] = " ".join(intent.split())[:240]
        normalized.append(item)
    return normalized


def _select_diverse_planned_tasks(tasks: List[Dict[str, Any]], *, per_family_cap: int = 2) -> List[Dict[str, Any]]:
    """Keep a short window from spending all tasks on one similar route family."""
    selected: List[Dict[str, Any]] = []
    family_counts: Dict[str, int] = {}
    semantic_signatures: set[tuple[str, tuple[str, ...]]] = set()
    for task in tasks:
        family = _url_family(str(task.get("target_url") or ""))
        action_signature = tuple(
            f"{action.get('type', '')}:{action.get('target_description', action.get('target_url', ''))}".lower()
            for action in task.get("actions") or []
            if isinstance(action, dict)
        )
        signature = (family, action_signature)
        if signature in semantic_signatures:
            _log("TaskPlanner", f"Discard duplicate semantic task on {family}")
            continue
        if family_counts.get(family, 0) >= max(1, per_family_cap):
            _log("TaskPlanner", f"Defer extra similar-family task on {family}")
            continue
        semantic_signatures.add(signature)
        family_counts[family] = family_counts.get(family, 0) + 1
        selected.append(task)
    return selected


def _task_action_class(task: Dict[str, Any]) -> str:
    """Classify task value after planner normalization."""
    actions = [action for action in task.get("actions") or [] if isinstance(action, dict)]
    action_types = {str(action.get("type") or "").strip().lower() for action in actions}
    if not action_types:
        return "empty"
    if action_types <= {"navigate"}:
        return "navigate_only"
    if action_types <= {"click"}:
        task_text = " ".join(
            str(value or "")
            for value in (
                task.get("description"),
                task.get("reasoning"),
                task.get("target_url"),
                *(
                    " ".join(
                        str(action.get(key) or "")
                        for key in ("target_description", "intent", "target_url")
                    )
                    for action in actions
                ),
            )
        )
        if _NAVIGATION_TASK_RE.search(task_text) and not _WORKFLOW_TASK_RE.search(task_text):
            return "navigation_click"
    if action_types & {"click", "fill", "select"}:
        return "interaction"
    return "weak"


def _opportunity_task_scope(ctx: "AgentContext" | None) -> Dict[str, Any]:
    """Return the current live opportunity family for locally scoped task windows."""
    if ctx is None or not getattr(ctx, "enable_targeted_opportunity_trigger", False):
        return {}
    if not _env_enabled("TARGETED_OPPORTUNITY_LOCAL_SCOPE", True):
        return {}
    opportunity = getattr(ctx, "_targeted_opportunity_latest", {}) or {}
    if not opportunity.get("ready"):
        return {}
    snapshot = getattr(ctx, "_structured_observer_latest", {}) or {}
    url = str(snapshot.get("url") or "")
    family = str(opportunity.get("current_family") or _url_family(url) or "")
    if not family:
        return {}
    widgets: List[Dict[str, str]] = []
    for element in snapshot.get("elements") or []:
        if not isinstance(element, dict) or element.get("disabled"):
            continue
        widgets.append({
            "tag": str(element.get("tag") or "")[:32],
            "type": str(element.get("type") or "")[:32],
            "role": str(element.get("role") or "")[:32],
            "text": str(element.get("text") or "")[:80],
            "placeholder": str(element.get("placeholder") or "")[:80],
            "name": str(element.get("name") or "")[:64],
        })
        if len(widgets) >= 24:
            break
    return {
        "family": family,
        "url": url,
        "widgets": widgets,
        "score": opportunity.get("score", 0.0),
    }


def _state_hash_for_url(ctx: "AgentContext", url: str) -> str:
    target_norm = _normalize_url(str(url or ""))
    if not target_norm:
        return ""
    try:
        for uid, state in (ctx.runtime.site_map.states or {}).items():
            if _normalize_url(str(getattr(state, "url", "") or "")) == target_norm:
                return str(uid)
    except Exception:
        return ""
    return ""


def _stuck_virtual_role_reachability_score(ctx: "AgentContext", entry: Dict[str, Any]) -> float:
    url = _normalize_url(str(entry.get("url") or ""))
    if not url:
        return -100.0
    score = float(entry.get("priority", 9.0) or 9.0)
    fill_values = entry.get("fill_values") if isinstance(entry.get("fill_values"), dict) else {}
    if fill_values:
        score += 5.0
    else:
        score -= 8.0
    if _state_hash_for_url(ctx, url):
        score += 8.0
    current_url = ""
    try:
        current_url = _normalize_url(str(ctx.runtime.browser.observe_state().get("url") or ""))
    except Exception:
        current_url = ""
    if current_url and current_url == url:
        score += 20.0
    try:
        from main import _planned_navigation_block_reason
        if (
            _planned_navigation_block_reason(ctx, url)
            and not _env_enabled("STUCK_VIRTUAL_ROLE_IGNORE_NAV_COOLDOWN", True)
        ):
            score -= 20.0
    except Exception:
        pass
    route = str(entry.get("route") or _url_family(url))
    if "invitation-edit" in route:
        score -= 1.0
    if "department-edit" in route:
        score += 1.0
    return score


def _stuck_virtual_role_tasks(ctx: "AgentContext") -> List[Dict[str, Any]]:
    """Turn admin-stuck virtual role memory into executable targeted tasks."""
    memory = getattr(ctx, "_stuck_virtual_role_memory", []) or []
    tasks: List[Dict[str, Any]] = []
    candidates = [
        entry for entry in memory
        if isinstance(entry, dict) and str(entry.get("status") or "queued") in {"queued", "pending"}
    ]
    candidates.sort(
        key=lambda entry: (
            -_stuck_virtual_role_reachability_score(ctx, entry),
            int(entry.get("step", 0) or 0),
        )
    )
    max_tasks = max(1, int(os.environ.get("STUCK_VIRTUAL_ROLE_WINDOW_MAX_TASKS", "8") or 8))
    for idx, entry in enumerate(candidates[:max_tasks], start=1):
        if not isinstance(entry, dict):
            continue
        url = _normalize_url(str(entry.get("url") or ""))
        if not url:
            continue
        actions: List[Dict[str, Any]] = []
        for field in entry.get("form_fields") or []:
            if not isinstance(field, dict):
                continue
            role = str(field.get("semantic_role") or "FIELD").strip()
            label = str(field.get("label") or role).strip()
            field_type = str(field.get("field_type") or "").lower()
            value = str(field.get("value") or "")
            selector_hint = str(field.get("selector") or "").strip()
            label_low = label.lower()
            if any(token in label_low for token in ("calendar", "nonworking", "non-working", "search", "filter")):
                continue
            if role == "TOGGLE" and (not label or re.fullmatch(r"\d+", label)):
                continue
            clean_label = re.sub(r"^[#.]", "", label).replace("_", " ").replace("-", " ").strip()
            if not clean_label or re.fullmatch(r"\d+", clean_label):
                clean_label = role
            if clean_label and clean_label.upper() != role:
                target_description = f"{clean_label[:100]} {field_type or role} field"
            else:
                target_description = f"{role} {field_type or 'field'}"
            if field_type == "select":
                if value:
                    actions.append({
                        "type": "select",
                        "target_description": target_description,
                        "selector_hint": selector_hint,
                        "value": value,
                        "intent": f"Select a valid {role} value for stuck workflow",
                    })
                continue
            if field_type in {"checkbox", "radio"}:
                if not _env_enabled("STUCK_VIRTUAL_ROLE_INCLUDE_OPTIONAL_TOGGLES", False):
                    continue
                if not selector_hint.startswith("#") and "name=" not in selector_hint:
                    continue
                actions.append({
                    "type": "click",
                    "target_description": target_description,
                    "selector_hint": selector_hint,
                    "intent": f"Toggle {role} if needed for stuck workflow",
                })
                continue
            if value:
                actions.append({
                    "type": "fill",
                    "target_description": target_description,
                    "selector_hint": selector_hint,
                    "value": value,
                    "intent": f"Fill {role} for stuck workflow",
                })
        commit_hint = str(entry.get("commit_hint") or "primary submit/save button").strip()
        actions.append({
            "type": "click",
            "target_description": commit_hint if commit_hint else "primary submit/save button",
            "intent": "Commit the stuck admin workflow after filling required fields",
        })
        tasks.append({
            "id": f"stuck-{idx}",
            "target_url": url,
            "description": (
                f"Resolve stuck admin workflow as virtual role "
                f"{entry.get('virtual_role', 'admin_focus')}: {entry.get('route', url)}"
            ),
            "actions": actions,
            "reasoning": (
                f"Recorded while admin exploration was stalled. Reason={entry.get('reason', '')}; "
                "the second-stage task window should prioritize this workflow with explicit fill values."
            ),
            "target_state_hash": _state_hash_for_url(ctx, url),
            "source": "stuck_virtual_role_memory",
            "priority": float(entry.get("priority", 9.0) or 9.0),
            "stuck_memory_id": entry.get("id", ""),
            "virtual_role": entry.get("virtual_role", ""),
            "reachability_score": round(_stuck_virtual_role_reachability_score(ctx, entry), 3),
        })
    if tasks:
        _log("TargetedTasks", f"Prepared {len(tasks)} stuck virtual-role task(s) from memory")
    return tasks


def _mark_stuck_virtual_role_task_result(
    ctx: "AgentContext",
    task: Dict[str, Any],
    result: Dict[str, Any],
) -> None:
    memory_id = str(task.get("stuck_memory_id") or "")
    if not memory_id:
        return
    memory = getattr(ctx, "_stuck_virtual_role_memory", []) or []
    updated = False
    for entry in memory:
        if not isinstance(entry, dict) or str(entry.get("id") or "") != memory_id:
            continue
        attempts = int(entry.get("attempts", 0) or 0) + 1
        entry["attempts"] = attempts
        entry["updated_at_step"] = int(getattr(ctx, "_current_step", 0) or 0)
        entry["last_result"] = str(result.get("result") or "")
        entry["line_delta"] = float(result.get("line_delta", 0.0) or 0.0)
        entry["branch_delta"] = float(result.get("branch_delta", 0.0) or 0.0)
        entry["status"] = "completed" if result.get("success") else ("attempted" if attempts < 2 else "failed")
        updated = True
        break
    if updated and getattr(ctx, "results_dir", None):
        try:
            try:
                from aiguide_standalone.main import _persist_stuck_virtual_role_memory
            except Exception:
                from main import _persist_stuck_virtual_role_memory
            _persist_stuck_virtual_role_memory(ctx)
        except Exception:
            pass


def _family_in_opportunity_scope(task_family: str, local_family: str) -> bool:
    task = "/" + str(task_family or "").strip("/")
    local = "/" + str(local_family or "").strip("/")
    if task == local:
        return True
    if task == "/" or local == "/":
        return task == local
    return task.startswith(local + "/") or local.startswith(task + "/")


def _prepare_targeted_tasks(
    tasks: List[Dict[str, Any]],
    *,
    ctx: "AgentContext" | None = None,
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Filter low-value planner tasks before the task window spends browser time."""
    if not _env_enabled("ENABLE_TARGETED_TASK_FILTER", True):
        return tasks, []

    allow_navigate_only = _env_enabled("TARGETED_ALLOW_NAVIGATE_ONLY", False)
    reject_nav_clicks = _env_enabled("TARGETED_REJECT_NAV_TASKS", True)
    opportunity_scope = _opportunity_task_scope(ctx)
    local_family = str(opportunity_scope.get("family") or "")
    prepared: List[Dict[str, Any]] = []
    filtered: List[Dict[str, Any]] = []
    for task in tasks:
        task_family = _url_family(str(task.get("target_url") or ""))
        is_stuck_memory = str(task.get("source") or "") == "stuck_virtual_role_memory"
        if local_family and not is_stuck_memory and not _family_in_opportunity_scope(task_family, local_family):
            filtered.append({
                "id": task.get("id", "?"),
                "target_url": task.get("target_url", ""),
                "task_class": _task_action_class(task),
                "reason": f"outside_opportunity_family:{local_family}",
            })
            _log(
                "TaskPlanner",
                f"Filter task #{task.get('id', '?')}: {task_family} outside live opportunity {local_family}",
            )
            continue
        task_class = _task_action_class(task)
        if task_class == "navigate_only" and not allow_navigate_only and not is_stuck_memory:
            filtered.append({
                "id": task.get("id", "?"),
                "target_url": task.get("target_url", ""),
                "task_class": task_class,
                "reason": "navigate_only",
            })
            _log("TaskPlanner", f"Filter task #{task.get('id', '?')}: navigate-only task belongs to navigator")
            continue
        if task_class == "navigation_click" and reject_nav_clicks and not is_stuck_memory:
            filtered.append({
                "id": task.get("id", "?"),
                "target_url": task.get("target_url", ""),
                "task_class": task_class,
                "reason": "navigation_click",
            })
            _log("TaskPlanner", f"Filter task #{task.get('id', '?')}: one-click navigation belongs to BFS/frontier")
            continue
        item = dict(task)
        item["task_class"] = task_class
        prepared.append(item)

    prepared.sort(key=lambda task: 0 if task.get("task_class") == "interaction" else 1)
    return prepared, filtered


# ---------------------------------------------------------------------------
# Helper: extract per-file coverage from raw Istanbul data
# ---------------------------------------------------------------------------

def _fetch_per_file_coverage(ctx: "AgentContext") -> List[Dict[str, Any]]:
    """Fetch raw Istanbul coverage and compute per-file line coverage %.

    Returns a list of dicts sorted by coverage ascending (least-covered first):
        [{"file": str, "line_pct": float, "branch_pct": float,
          "total_stmts": int, "covered_stmts": int}, ...]
    """
    tracker = ctx.runtime.blackbox_coverage_tracker
    collector = getattr(tracker, '_collector', None)
    if not collector:
        return []

    try:
        raw = collector._get_json(f"{collector.base_url}{collector.object_path}")
    except Exception as e:
        _log("TargetedTasks", f"Failed to fetch raw coverage: {e}")
        return []

    if not isinstance(raw, dict):
        return []

    results = []
    for filepath, file_cov in raw.items():
        if not isinstance(file_cov, dict):
            continue

        # Statement coverage
        stmts = file_cov.get("s", {})
        total_s = len(stmts)
        covered_s = sum(1 for v in stmts.values() if v)

        # Branch coverage
        branches = file_cov.get("b", {})
        branch_values = []
        for bv in branches.values():
            if isinstance(bv, list):
                branch_values.extend(bv)
            else:
                branch_values.append(bv)
        total_b = len(branch_values)
        covered_b = sum(1 for v in branch_values if v)

        line_pct = (covered_s / total_s * 100) if total_s else 100.0
        branch_pct = (covered_b / total_b * 100) if total_b else 100.0

        results.append({
            "file": filepath,
            "line_pct": round(line_pct, 1),
            "branch_pct": round(branch_pct, 1),
            "total_stmts": total_s,
            "covered_stmts": covered_s,
        })

    results.sort(key=lambda x: x["line_pct"])
    return results


# ---------------------------------------------------------------------------
# Helper: build a compact state transition graph summary for LLM context
# ---------------------------------------------------------------------------

def _build_stg_summary(site_map: DirectedGraph) -> str:
    """Build a text summary of the state transition graph for LLM context."""
    lines = []
    for uid, sn in site_map.states.items():
        if sn.is_virtual:
            continue
        el_count = len(sn.elements)
        form_el = sum(1 for e in sn.elements if e.element_type in ("input", "textarea", "select"))
        interacted = sum(1 for e in sn.elements if e.interacted)
        lines.append(f"  [{uid[:8]}] {sn.url} — {el_count} elements ({form_el} form, {interacted} interacted)")

    edges_by_src: Dict[str, List[str]] = {}
    for from_hash, neighbours in site_map._adjacency.items():
        for edge, to_hash in neighbours:
            src_node = site_map.states.get(from_hash)
            dst_node = site_map.states.get(to_hash)
            if src_node and dst_node:
                src_label = src_node.url or from_hash[:8]
                dst_label = dst_node.url or to_hash[:8]
                edges_by_src.setdefault(src_label, []).append(
                    f"{dst_label} ({edge.action_type})"
                )

    edge_lines = []
    for src, dsts in list(edges_by_src.items())[:30]:
        for dst in dsts[:5]:
            edge_lines.append(f"  {src} → {dst}")

    return (
        f"States ({len(site_map.states)}):\n" + "\n".join(lines[:50]) + "\n"
        f"Transitions ({sum(len(v) for v in site_map._adjacency.values())}):\n"
        + "\n".join(edge_lines[:50])
    )


def _family_segment(segment: str) -> str:
    if not segment:
        return segment
    if re.fullmatch(r"\d+", segment):
        return ":id"
    if re.fullmatch(r"[0-9a-fA-F]{8,}", segment):
        return ":id"
    if re.fullmatch(r"[0-9a-fA-F-]{16,}", segment):
        return ":id"
    return segment


def _url_family(url: str) -> str:
    parsed = urlparse(url or "")
    route_path = parsed.path or "/"
    fragment = parsed.fragment or ""
    if fragment.startswith("!"):
        fragment = fragment[1:]
    if fragment.startswith("/"):
        route_path = fragment.split("?", 1)[0] or "/"
    segments = [_family_segment(seg) for seg in route_path.split("/") if seg]
    if not segments:
        return "/"
    return "/" + "/".join(segments[:2])


def _compact_action_label(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not cleaned:
        return ""
    return cleaned[:40]


def _infer_state_hints(sn: StateNode) -> List[str]:
    hints = set()
    action_text = " ".join((el.text or "").lower() for el in sn.elements)
    if any(el.element_type in ("input", "textarea", "select") for el in sn.elements):
        hints.add("form workflow")
    if re.search(r"\b(create|add|new|register|invite)\b", action_text):
        hints.add("create workflow")
    if re.search(r"\b(edit|update|save|approve|submit)\b", action_text):
        hints.add("update workflow")
    if re.search(r"\b(delete|remove|archive)\b", action_text):
        hints.add("delete workflow")
    if re.search(r"\b(search|filter|sort|export)\b", action_text):
        hints.add("filter or query workflow")
    if any(el.element_type == "link" for el in sn.elements):
        hints.add("navigation workflow")
    return sorted(hints)


def simplify_state_map(site_map: DirectedGraph) -> List[Dict[str, Any]]:
    """Deduplicate raw visited states into reusable functional clusters."""
    clusters: Dict[str, Dict[str, Any]] = {}

    for uid, sn in site_map.states.items():
        if sn.is_virtual or not sn.url:
            continue

        family = _url_family(sn.url)
        form_roles = sorted({
            e.semantic_role for e in sn.elements
            if e.element_type in ("input", "textarea", "select")
            and e.semantic_role
            and e.semantic_role != "UNKNOWN"
        })
        action_labels = sorted({
            _compact_action_label(e.text)
            for e in sn.elements
            if e.element_type in ("button", "link") and _compact_action_label(e.text)
        })
        signature = json.dumps({
            "family": family,
            "form_roles": form_roles[:8],
            "actions": action_labels[:8],
            "has_table": any("table" in (e.selector or "").lower() for e in sn.elements),
            "has_form": any(e.element_type in ("input", "textarea", "select") for e in sn.elements),
        }, sort_keys=True)

        cluster = clusters.setdefault(signature, {
            "cluster_id": f"cluster_{len(clusters) + 1}",
            "page_family": family,
            "representative_url": sn.url,
            "state_hashes": [],
            "urls": [],
            "state_count": 0,
            "form_roles": set(),
            "action_labels": set(),
            "functionality_hints": set(),
            "form_field_count": 0,
            "button_count": 0,
            "link_count": 0,
            "max_elements": 0,
        })

        cluster["state_hashes"].append(uid)
        cluster["urls"].append(sn.url)
        cluster["state_count"] += 1
        cluster["form_roles"].update(form_roles)
        cluster["action_labels"].update(action_labels)
        cluster["functionality_hints"].update(_infer_state_hints(sn))
        cluster["form_field_count"] = max(
            cluster["form_field_count"],
            sum(1 for e in sn.elements if e.element_type in ("input", "textarea", "select")),
        )
        cluster["button_count"] = max(
            cluster["button_count"],
            sum(1 for e in sn.elements if e.element_type == "button"),
        )
        cluster["link_count"] = max(
            cluster["link_count"],
            sum(1 for e in sn.elements if e.element_type == "link"),
        )
        cluster["max_elements"] = max(cluster["max_elements"], len(sn.elements))

    simplified = []
    for cluster in clusters.values():
        simplified.append({
            "cluster_id": cluster["cluster_id"],
            "page_family": cluster["page_family"],
            "representative_url": cluster["representative_url"],
            "state_hashes": cluster["state_hashes"],
            "urls": sorted(set(cluster["urls"])),
            "state_count": cluster["state_count"],
            "form_roles": sorted(cluster["form_roles"]),
            "action_labels": sorted(cluster["action_labels"])[:10],
            "functionality_hints": sorted(cluster["functionality_hints"]),
            "form_field_count": cluster["form_field_count"],
            "button_count": cluster["button_count"],
            "link_count": cluster["link_count"],
            "max_elements": cluster["max_elements"],
        })

    simplified.sort(key=lambda item: (item["page_family"], item["representative_url"]))
    return simplified


def summarize_state_clusters(
    ctx: "AgentContext",
    simplified_states: List[Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Produce NL descriptions for simplified functional clusters."""
    llm_svc = ctx._loop_ctx.llm_service if ctx._loop_ctx else None
    backend = llm_svc._backend if llm_svc else None

    descriptions: Dict[str, Dict[str, Any]] = {}
    for cluster in simplified_states:
        cluster_id = cluster["cluster_id"]
        page_family = cluster["page_family"]
        rep_url = cluster["representative_url"]
        hints = cluster.get("functionality_hints", [])
        actions = cluster.get("action_labels", [])
        roles = cluster.get("form_roles", [])

        if backend:
            system = _prompts.PAGE_CLUSTER_ANALYST_SYSTEM
            user = (
                f"Representative URL: {rep_url}\n"
                f"Page family: {page_family}\n"
                f"State count: {cluster.get('state_count', 0)}\n"
                f"Form roles: {', '.join(roles) if roles else 'none'}\n"
                f"Action labels: {', '.join(actions) if actions else 'none'}\n"
                f"Hints: {', '.join(hints) if hints else 'none'}\n"
                f"Max elements: {cluster.get('max_elements', 0)}"
            )
            try:
                raw = backend.chat(system, user, temperature=0.2, max_tokens=384)
                if llm_svc:
                    llm_svc._call_count += 1
                from core.llm_service import _extract_json
                result = _extract_json(raw)
                if isinstance(result, dict):
                    descriptions[cluster_id] = {
                        "url": rep_url,
                        "page_family": page_family,
                        "description": result.get("description", ""),
                        "functionality": result.get("functionality", []) or hints,
                    }
                    continue
            except Exception as e:
                _log("TaskPlanner", f"Cluster LLM failed for {rep_url}: {e}")

        fallback_desc = (
            f"Cluster for {page_family} around {rep_url} with {cluster.get('state_count', 0)} similar states, "
            f"{cluster.get('form_field_count', 0)} form fields, {cluster.get('button_count', 0)} buttons, "
            f"and {cluster.get('link_count', 0)} links."
        )
        fallback_funcs = hints or [
            f"Form roles: {', '.join(roles)}" if roles else "Navigation and interaction workflow"
        ]
        descriptions[cluster_id] = {
            "url": rep_url,
            "page_family": page_family,
            "description": fallback_desc,
            "functionality": fallback_funcs,
        }

    _log("TaskPlanner", f"Described {len(descriptions)} simplified functional clusters")
    return descriptions


def _build_feature_catalog(
    simplified_states: List[Dict[str, Any]],
    state_descriptions: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Convert simplified cluster descriptions into a final feature catalog."""
    catalog: List[Dict[str, Any]] = []
    for cluster in simplified_states:
        cluster_id = cluster["cluster_id"]
        description = state_descriptions.get(cluster_id, {})
        functions = description.get("functionality", []) or cluster.get("functionality_hints", [])
        if not functions:
            functions = [f"Observed functionality on {cluster['page_family']}"]
        for idx, feature in enumerate(functions[:6], start=1):
            catalog.append({
                "feature_id": f"{cluster_id}:{idx}",
                "feature": str(feature),
                "page_family": cluster["page_family"],
                "representative_url": cluster["representative_url"],
                "description": description.get("description", ""),
            })
    return catalog


def _persist_targeted_task_artifacts(
    ctx: "AgentContext",
    *,
    stage_slug: str,
    simplified_states: List[Dict[str, Any]],
    state_descriptions: Dict[str, Dict[str, Any]],
    test_tasks: List[Dict[str, Any]],
    summary: Optional[Dict[str, Any]] = None,
) -> None:
    if not getattr(ctx, "results_dir", ""):
        return
    logs_dir = os.path.join(ctx.results_dir, "logs")
    os.makedirs(logs_dir, exist_ok=True)
    artifacts = {
        f"{stage_slug}_simplified_state_map.json": simplified_states,
        f"{stage_slug}_state_descriptions.json": state_descriptions,
        f"{stage_slug}_test_tasks.json": test_tasks,
    }
    if summary is not None:
        artifacts[f"{stage_slug}_summary.json"] = summary
    for filename, payload in artifacts.items():
        try:
            with open(os.path.join(logs_dir, filename), "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
        except Exception as e:
            _log("TargetedTasks", f"Failed to persist {filename}: {e}")


# ---------------------------------------------------------------------------
# Agent 1: Summarizer — convert page states to NL descriptions
# ---------------------------------------------------------------------------

def summarize_states(ctx: "AgentContext") -> Dict[str, Dict[str, Any]]:
    """Summarizer agent: produce NL descriptions for each visited state.

    Uses the LLM to convert page metadata + element lists into structured
    natural language descriptions of each page's functionality.

    Returns: {ui_hash: {"url": str, "description": str, "functionality": [str]}}
    """
    site_map: DirectedGraph = ctx.runtime.site_map
    llm_svc = ctx._loop_ctx.llm_service if ctx._loop_ctx else None
    backend = llm_svc._backend if llm_svc else None

    descriptions: Dict[str, Dict[str, Any]] = {}

    for uid, sn in site_map.states.items():
        if sn.is_virtual:
            continue
        if not sn.url:
            continue

        # Build element summary
        elements_text = []
        for el in sn.elements[:20]:
            el_desc = f"<{el.tag}> '{el.text}' (type={el.element_type}, role={el.semantic_role})"
            if el.interacted:
                el_desc += " [interacted]"
            if el.triggered_api_requests:
                el_desc += f" [API×{el.api_request_count}]"
            elements_text.append(el_desc)

        form_fields = [e for e in sn.elements if e.element_type in ("input", "textarea", "select")]
        buttons = [e for e in sn.elements if e.element_type == "button"]
        links = [e for e in sn.elements if e.element_type == "link"]

        # If we have an LLM backend, ask it for a description
        if backend:
            system = _prompts.PAGE_FUNCTIONALITY_ANALYST_SYSTEM
            user = (
                f"URL: {sn.url}\n"
                f"Form fields ({len(form_fields)}): {', '.join(e.semantic_role for e in form_fields[:10])}\n"
                f"Buttons ({len(buttons)}): {', '.join(e.text for e in buttons[:10])}\n"
                f"Links ({len(links)}): {', '.join(e.text for e in links[:10])}\n"
                f"All elements:\n" + "\n".join(elements_text)
            )
            try:
                raw = backend.chat(system, user, temperature=0.2, max_tokens=512)
                if llm_svc:
                    llm_svc._call_count += 1
                # Parse JSON response
                from core.llm_service import _extract_json
                result = _extract_json(raw)
                if isinstance(result, dict):
                    descriptions[uid] = {
                        "url": sn.url,
                        "description": result.get("description", ""),
                        "functionality": result.get("functionality", []),
                    }
                    continue
            except Exception as e:
                _log("TaskPlanner", f"LLM failed for {sn.url}: {e}")

        # Fallback: rule-based summary
        desc = f"Page at {sn.url} with {len(form_fields)} form fields, {len(buttons)} buttons, {len(links)} links."
        funcs = []
        if form_fields:
            roles = {e.semantic_role for e in form_fields if e.semantic_role != "UNKNOWN"}
            funcs.append(f"Form with fields: {', '.join(roles) if roles else 'unclassified'}")
        if buttons:
            funcs.extend(f"Button: {b.text}" for b in buttons[:5])
        descriptions[uid] = {
            "url": sn.url,
            "description": desc,
            "functionality": funcs,
        }

    _log("TaskPlanner", f"Described {len(descriptions)} page states")
    return descriptions


# ---------------------------------------------------------------------------
# Agent 2: Reviser — analyse coverage gaps → generate test tasks
# ---------------------------------------------------------------------------

def revise_test_tasks(
    ctx: "AgentContext",
    state_descriptions: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Reviser agent: analyse coverage gaps and generate targeted test tasks.

    Uses Chain-of-Thought reasoning:
      1. Functionality understanding (from state descriptions)
      2. Historical exploration analysis (visited URLs, interaction counts)
      3. Code coverage correlation (bottom 50 uncovered source files)
      4. Test task generation (specific actions to improve coverage)

    Returns: list of test task dicts:
        [{"id": int, "target_url": str, "description": str,
          "actions": [{"type": str, "target": str, "value": str}],
          "reasoning": str, "target_state_hash": str}, ...]
    """
    llm_svc = ctx._loop_ctx.llm_service if ctx._loop_ctx else None
    backend = llm_svc._backend if llm_svc else None
    if not backend:
        _log("TaskPlanner", "No LLM backend — skipping task generation")
        return []

    # Gather context pieces
    site_map: DirectedGraph = ctx.runtime.site_map
    stg_summary = _build_stg_summary(site_map)

    # Per-file coverage (bottom 50)
    file_coverage = _fetch_per_file_coverage(ctx)
    low_coverage_files = file_coverage[:50]
    coverage_text = "\n".join(
        f"  {fc['file']}: {fc['line_pct']}% line, {fc['branch_pct']}% branch "
        f"({fc['covered_stmts']}/{fc['total_stmts']} stmts)"
        for fc in low_coverage_files
    )

    # State descriptions (compact)
    states_text = "\n".join(
        f"  [{uid[:8]}] {sd['url']}: {sd['description']}"
        for uid, sd in list(state_descriptions.items())[:30]
    )

    # Visited URLs
    visited = sorted(ctx._visited_links)[-50:]
    visited_text = "\n".join(f"  {u}" for u in visited)

    # Overall coverage
    try:
        line_pct = ctx.runtime.blackbox_coverage_tracker.current_line_pct()
        branch_pct = ctx.runtime.blackbox_coverage_tracker.current_branch_pct()
    except Exception:
        line_pct = branch_pct = 0.0

    # App knowledge
    app_info = f"AUT: {ctx.aut_name} at {ctx.aut_url}"
    creds = ctx.cred_store.get_credentials(ctx.aut_name)
    if creds:
        app_info += f"\nCredentials available: {len(creds)} account(s)"
    opportunity_scope = _opportunity_task_scope(ctx)
    stuck_memory = [
        {
            "url": item.get("url", ""),
            "route": item.get("route", ""),
            "virtual_role": item.get("virtual_role", ""),
            "reason": item.get("reason", ""),
            "form_fields": [
                {
                    "role": field.get("semantic_role", ""),
                    "type": field.get("field_type", ""),
                    "label": field.get("label", ""),
                    "has_value_hint": bool(field.get("value")),
                }
                for field in item.get("form_fields", [])[:12]
                if isinstance(field, dict)
            ],
            "commit_hint": item.get("commit_hint", ""),
        }
        for item in (getattr(ctx, "_stuck_virtual_role_memory", []) or [])[:8]
        if isinstance(item, dict) and str(item.get("status") or "queued") in {"queued", "pending"}
    ]

    system = _prompts.COVERAGE_TASK_GENERATOR_SYSTEM
    if opportunity_scope:
        system += (
            "\n\nLive opportunity-local mode is active. The current task window was "
            "triggered by a promising live page. Generate tasks ONLY for the live "
            "opportunity URL family shown below. Do not switch to unrelated page "
            "families even if they have low coverage. Use visible live widgets as "
            "grounded evidence; if this family has no meaningful interaction task, "
            "return an empty tasks array."
        )

    user = (
        f"{app_info}\n"
        f"Current coverage: {line_pct:.1f}% line, {branch_pct:.1f}% branch\n\n"
        f"=== Page State Descriptions ===\n{states_text}\n\n"
        f"=== State Transition Graph ===\n{stg_summary}\n\n"
        f"=== Low-Coverage Source Files (bottom 50) ===\n{coverage_text}\n\n"
        f"=== Visited URLs (last 50) ===\n{visited_text}"
    )
    if stuck_memory:
        user += (
            "\n\n=== Admin Stuck Virtual Role Memory ===\n"
            + json.dumps(stuck_memory, ensure_ascii=True, indent=2)
        )
    if opportunity_scope:
        user += (
            "\n\n=== Live Opportunity Scope ===\n"
            f"Target URL: {opportunity_scope.get('url', '')}\n"
            f"Allowed URL family: {opportunity_scope.get('family', '')}\n"
            f"Opportunity score: {opportunity_scope.get('score', 0.0)}\n"
            "Visible live widgets:\n"
            + json.dumps(opportunity_scope.get("widgets") or [], ensure_ascii=True)
        )

    try:
        raw = backend.chat(system, user, temperature=0.4, max_tokens=4096)
        llm_svc._call_count += 1

        from core.llm_service import _extract_json
        result = _extract_json(raw)

        if not isinstance(result, dict):
            _log("TaskPlanner", f"LLM returned non-dict: {type(result)}")
            return []

        reasoning = result.get("reasoning", "")
        tasks = result.get("tasks", [])

        if reasoning:
            _log("TaskPlanner", f"CoT reasoning: {reasoning[:200]}")

        valid_tasks = []
        for i, task in enumerate(tasks):
            if not isinstance(task, dict):
                continue
            # Resolve target URL — ensure it's absolute
            target_url = task.get("target_url", "")
            if target_url and not target_url.startswith("http"):
                target_url = ctx.aut_url.rstrip("/") + "/" + target_url.lstrip("/")

            # Find closest state hash for the target URL
            target_hash = ""
            if target_url:
                target_norm = _normalize_url(target_url)
                for uid, sn in site_map.states.items():
                    if sn.url and _normalize_url(sn.url) == target_norm:
                        target_hash = uid
                        break

            normalized_actions = _normalize_planned_actions(task.get("actions", []))
            if not normalized_actions:
                _log("TaskPlanner", f"Discard task #{i + 1}: no grounded semantic actions")
                continue

            valid_tasks.append({
                "id": i + 1,
                "target_url": target_url,
                "description": task.get("description", ""),
                "actions": normalized_actions,
                "reasoning": task.get("reasoning", ""),
                "target_state_hash": target_hash,
            })

        selected_tasks = _select_diverse_planned_tasks(valid_tasks)
        _log("TaskPlanner", f"Generated {len(selected_tasks)} diverse test tasks from {len(valid_tasks)} candidates")
        return selected_tasks

    except Exception as e:
        _log("TaskPlanner", f"LLM call failed: {e}")
        return []


# ---------------------------------------------------------------------------
# Agent 3: Navigator — find shortest path to target state
# ---------------------------------------------------------------------------

def _shortest_path_to_state(site_map: DirectedGraph, start_hash: str, target_hash: str) -> List[Any]:
    if not start_hash or not target_hash or start_hash == target_hash:
        return []
    queue: List[tuple[str, List[Any]]] = [(start_hash, [])]
    visited = {start_hash}
    while queue:
        current_hash, path = queue.pop(0)
        for edge, next_hash in getattr(site_map, "_adjacency", {}).get(current_hash, []):
            if next_hash in visited:
                continue
            next_path = [*path, edge]
            if next_hash == target_hash:
                return next_path
            visited.add(next_hash)
            queue.append((next_hash, next_path))
    return []


def navigate_to_target(
    ctx: "AgentContext",
    target_url: str,
    target_state_hash: str = "",
    ignore_soft_blocks: bool = False,
) -> bool:
    """Navigator agent: bring the browser to the target URL/state.

    Strategy:
      1. If we have a target_state_hash and the DirectedGraph knows a path → follow edges
      2. Otherwise → direct navigation to target_url

    Returns True if navigation succeeded (browser is now at/near target).
    """
    from main import _planned_navigation_block_reason, _track_coverage

    browser = ctx.runtime.browser
    site_map: DirectedGraph = ctx.runtime.site_map
    current_hash = ctx.last_state_hash
    block_reason = _planned_navigation_block_reason(ctx, target_url) if target_url else ""
    if block_reason:
        if ignore_soft_blocks and block_reason in {
            "workflow_demoted",
            "actionability_cooldown",
            "similarity_cooldown",
        }:
            _log("TaskNavigator", f"Ignoring soft block ({block_reason}) for targeted memory -> {target_url}")
        else:
            _log("TaskNavigator", f"Skipping cooled target ({block_reason}) -> {target_url}")
            return False

    # Strategy 1: Graph-based shortest path to the exact observed target state.
    if target_state_hash and current_hash and current_hash != target_state_hash:
        path = _shortest_path_to_state(site_map, current_hash, target_state_hash)
        if path:
            _log("TaskNavigator", f"Found graph path ({len(path)} edges) to exact state {target_url}")
            for edge in path:
                try:
                    if edge.action_type == "navigate" and edge.target_locator:
                        browser.execute(ActionCommand(
                            goal_id="targeted_nav", action_name="navigate",
                            params={"url": edge.target_locator},
                        ))
                    elif edge.target_locator:
                        browser.execute(ActionCommand(
                            goal_id="targeted_nav", action_name="click",
                            params={"selector": edge.target_locator},
                        ))
                except Exception as e:
                    _log("TaskNavigator", f"Exact-state edge traversal failed: {e}")
                    break
            _track_coverage(ctx, browser.observe_state())
            return True

    # Strategy 2: Function-based graph path (legacy fallback).
    if target_state_hash and current_hash and current_hash != target_state_hash:
        # Find a function registered at the target state
        for func_name, hashes in site_map._function_targets.items():
            if target_state_hash in hashes:
                path = site_map.shortest_path(current_hash, func_name)
                if path:
                    _log("TaskNavigator", f"Found graph path ({len(path)} edges) to {target_url}")
                    for edge in path:
                        try:
                            if edge.action_type == "navigate" and edge.target_locator:
                                browser.execute(ActionCommand(
                                    goal_id="targeted_nav", action_name="navigate",
                                    params={"url": edge.target_locator},
                                ))
                            elif edge.target_locator:
                                browser.execute(ActionCommand(
                                    goal_id="targeted_nav", action_name="click",
                                    params={"selector": edge.target_locator},
                                ))
                        except Exception as e:
                            _log("TaskNavigator", f"Edge traversal failed: {e}")
                            break
                    _track_coverage(ctx, browser.observe_state())
                    return True

    # Strategy 3: Direct navigation
    if target_url:
        _log("TaskNavigator", f"Direct navigation -> {target_url}")
        try:
            browser.execute(ActionCommand(
                goal_id="targeted_nav", action_name="navigate",
                params={"url": target_url},
            ))
            _track_coverage(ctx, browser.observe_state())
            return True
        except Exception as e:
            _log("TaskNavigator", f"Direct navigation failed: {e}")

    return False


# ---------------------------------------------------------------------------
# Agent 4: Executor — execute a test task at the target state
# ---------------------------------------------------------------------------

def _capture_task_surface(ctx: "AgentContext") -> Dict[str, Any]:
    """Capture enough live state to ground and verify a targeted task."""
    browser = ctx.runtime.browser
    state: Dict[str, Any] = {}
    try:
        observed = browser.observe_state()
        if isinstance(observed, dict):
            state = observed
    except Exception:
        state = {}

    page = getattr(browser, "page", None)
    snapshot: Dict[str, Any] = {}
    if page is not None:
        try:
            snapshot = capture_structured_observer_snapshot(
                page,
                state=state,
                step=int(getattr(ctx, "_current_step", 0) or 0),
                max_elements=int(getattr(ctx, "_structured_observer_max_elements", 80) or 80),
            )
        except Exception as exc:
            _log("TaskGrounder", f"Live widget snapshot failed: {exc}")
    if not snapshot:
        latest = getattr(ctx, "_structured_observer_latest", {}) or {}
        current_url = str(state.get("url") or "")
        if latest and (not current_url or _normalize_url(str(latest.get("url") or "")) == _normalize_url(current_url)):
            snapshot = latest

    html = str(state.get("html") or "")
    if not html and page is not None and hasattr(page, "content"):
        try:
            html = str(page.content() or "")
        except Exception:
            html = ""

    return {
        "url": str(state.get("url") or snapshot.get("url") or getattr(page, "url", "") or ""),
        "html": html,
        "snapshot": snapshot or {},
    }


def _task_widget_inventory(snapshot: Dict[str, Any], *, max_widgets: int = 40) -> List[Dict[str, Any]]:
    """Give the live task planner a compact list of observed widgets."""
    widgets: List[Dict[str, Any]] = []
    matcher = WidgetMatcher(strict_action_types=True)
    for element in snapshot.get("elements") or []:
        if not isinstance(element, dict):
            continue
        observer_id = str(element.get("observer_id") or "").strip()
        selector = str(element.get("selector") or "").strip()
        if not observer_id or not selector:
            continue
        widgets.append({
            "observer_id": observer_id,
            "tag": str(element.get("tag") or "")[:40],
            "role": str(element.get("role") or "")[:40],
            "type": str(element.get("type") or "")[:40],
            "text": str(element.get("text") or "")[:120],
            "placeholder": str(element.get("placeholder") or "")[:120],
            "name": str(element.get("name") or "")[:80],
            "id": str(element.get("id") or "")[:80],
            "title": str(element.get("title") or "")[:120],
            "allowed_actions": [
                action_type
                for action_type in ("click", "fill", "select")
                if matcher.action_compatible(element, action_type=action_type)
            ],
        })
        if len(widgets) >= max(1, max_widgets):
            break
    return widgets


def _observer_action_history(grounded_actions: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    history: List[Dict[str, str]] = []
    for action in grounded_actions[-6:]:
        history.append({
            "type": str(action.get("type") or ""),
            "observer_id": str(action.get("observer_id") or ""),
            "target_description": str(action.get("target_description") or ""),
            "target": str(action.get("target") or "")[:120],
            "value": str(action.get("value") or "")[:120],
            "grounding": str(action.get("grounding") or "")[:80],
            "error": str(action.get("error") or "")[:160],
        })
    return history


def _live_task_planner_backend(ctx: "AgentContext") -> tuple[Any, Any]:
    llm_svc = ctx._loop_ctx.llm_service if getattr(ctx, "_loop_ctx", None) else None
    return llm_svc, llm_svc._backend if llm_svc else None


def _plan_live_task_action(
    ctx: "AgentContext",
    task: Dict[str, Any],
    surface: Dict[str, Any],
    grounded_actions: List[Dict[str, Any]],
) -> tuple[Dict[str, Any] | None, str]:
    """Choose one next task action from widgets visible on the current page."""
    llm_svc, backend = _live_task_planner_backend(ctx)
    if not backend:
        return None, "live task planner has no LLM backend"

    widgets = _task_widget_inventory(surface.get("snapshot") or {})
    if not widgets:
        return None, "live task planner has no observed widgets"

    system = _prompts.COVERAGE_TASK_EXECUTOR_SYSTEM
    user = json.dumps({
        "task": {
            "description": task.get("description", ""),
            "reasoning": task.get("reasoning", ""),
            "target_url": task.get("target_url", ""),
            "planned_semantic_hints": task.get("actions", []),
        },
        "current_url": surface.get("url", ""),
        "actions_already_taken": _observer_action_history(grounded_actions),
        "widgets": widgets,
    }, ensure_ascii=True)

    try:
        raw = backend.chat(system, user, temperature=0.1, max_tokens=512)
        if llm_svc:
            llm_svc._call_count += 1
        from core.llm_service import _extract_json
        result = _extract_json(raw)
    except Exception as exc:
        return None, f"live task planner failed: {exc}"

    if not isinstance(result, dict):
        return None, "live task planner returned non-dict JSON"
    status = str(result.get("status") or "").strip().lower()
    if status == "done":
        return None, "done"
    if status != "act":
        reason = str(result.get("reason") or "no visible observed widget can advance task").strip()
        return None, f"abort: {reason[:240]}"

    action = result.get("action")
    if not isinstance(action, dict):
        return None, "live task planner omitted action"
    action_type = str(action.get("type") or "").strip().lower()
    observer_id = str(action.get("observer_id") or "").strip()
    if action_type not in {"click", "fill", "select"}:
        return None, f"live task planner chose unsupported action '{action_type}'"
    if not observer_id or observer_id not in {widget["observer_id"] for widget in widgets}:
        return None, "live task planner chose unknown observer_id"
    planned = {
        "type": action_type,
        "observer_id": observer_id,
        "value": str(action.get("value") or "")[:500],
        "intent": str(result.get("reason") or "")[:240],
    }
    return planned, ""


def _widget_surface_signature(snapshot: Dict[str, Any]) -> set[str]:
    signature: set[str] = set()
    for element in snapshot.get("elements") or []:
        if not isinstance(element, dict):
            continue
        signature.add("|".join(
            str(element.get(key) or "").strip().lower()[:80]
            for key in ("tag", "role", "type", "text", "aria_label", "placeholder", "name")
        ))
    return signature


def _jaccard_similarity(a: set[str], b: set[str]) -> Optional[float]:
    if not a and not b:
        return None
    return len(a & b) / max(1, len(a | b))


def _html_structure_similarity(pre_html: str, post_html: str) -> Optional[float]:
    if not pre_html or not post_html:
        return None
    try:
        from strategies.form_success_detector import FormSuccessDetector
        detector = FormSuccessDetector()
        return float(detector._cosine_similarity(  # noqa: SLF001 - shared structural similarity helper
            detector._extract_vector(pre_html),  # noqa: SLF001
            detector._extract_vector(post_html),  # noqa: SLF001
        ))
    except Exception:
        return None


def _verify_task_outcome(
    *,
    pre_surface: Dict[str, Any],
    post_surface: Dict[str, Any],
    line_delta: float,
    branch_delta: float,
    actions_taken: int,
    error_msg: str,
    grounding_error: bool,
) -> Dict[str, Any]:
    """Classify targeted work by coverage and live-state change signals."""
    pre_url = _normalize_url(str(pre_surface.get("url") or ""))
    post_url = _normalize_url(str(post_surface.get("url") or ""))
    url_changed = bool(pre_url and post_url and pre_url != post_url)
    html_similarity = _html_structure_similarity(
        str(pre_surface.get("html") or ""),
        str(post_surface.get("html") or ""),
    )
    widget_similarity = _jaccard_similarity(
        _widget_surface_signature(pre_surface.get("snapshot") or {}),
        _widget_surface_signature(post_surface.get("snapshot") or {}),
    )
    coverage_gain = line_delta > 0.001 or branch_delta > 0.001
    structural_change = bool(
        url_changed
        or (html_similarity is not None and html_similarity < 0.92)
        or (widget_similarity is not None and widget_similarity < 0.85)
    )

    if grounding_error:
        result = "unmatched"
        success = False
    elif error_msg:
        result = "partial" if actions_taken else "failed"
        success = False
    elif not actions_taken:
        result = "failed"
        success = False
    elif coverage_gain:
        result = "coverage_gain"
        success = True
    elif structural_change:
        result = "meaningful_change"
        success = True
    else:
        result = "no_effect"
        success = False

    return {
        "result": result,
        "success": success,
        "coverage_gain": coverage_gain,
        "meaningful_change": structural_change,
        "url_changed": url_changed,
        "html_similarity": round(html_similarity, 4) if html_similarity is not None else None,
        "widget_similarity": round(widget_similarity, 4) if widget_similarity is not None else None,
    }


def _task_result_progress(result_label: str) -> tuple[bool, bool, bool]:
    """Separate coverage productivity from navigation/DOM progress."""
    label = str(result_label or "").strip().lower()
    coverage_productive = label == "coverage_gain"
    state_changed = label == "meaningful_change"
    return coverage_productive, state_changed, coverage_productive or state_changed


def _ground_task_action(
    ctx: "AgentContext",
    action: Dict[str, Any],
    surface: Dict[str, Any],
) -> tuple[Dict[str, Any] | None, str]:
    """Ground one semantic task action onto a live observed widget."""
    action_type = str(action.get("type") or "click").strip().lower()
    if action_type == "type":
        action_type = "fill"
    if action_type not in _TASK_ACTION_TYPES:
        return None, f"unsupported action type '{action_type}'"

    if action_type == "navigate":
        target_url = str(action.get("target_url") or action.get("url") or action.get("target") or "").strip()
        if not target_url:
            return None, "navigate action missing target URL"
        return {"type": "navigate", "target": target_url, "grounding": "url"}, ""

    selector_hint = str(action.get("selector_hint") or action.get("target_selector") or "").strip()
    if selector_hint and _looks_like_locator(selector_hint):
        matcher = WidgetMatcher(
            strict_action_types=_env_enabled("ENABLE_ACTION_TYPED_GROUNDING", True),
        )
        for element in (surface.get("snapshot") or {}).get("elements") or []:
            if not isinstance(element, dict):
                continue
            selector = str(element.get("selector") or "").strip()
            if selector != selector_hint:
                continue
            if matcher.strict_action_types and not matcher.action_compatible(element, action_type=action_type):
                return None, f"selector hint '{selector_hint}' cannot perform '{action_type}'"
            return {
                "type": action_type,
                "target": selector_hint,
                "value": str(action.get("value") or action.get("input_text") or ""),
                "target_description": str(action.get("target_description") or action.get("intent") or "")[:240],
                "match_confidence": "selector_hint",
                "grounding": "selector_hint",
            }, ""
        return None, f"selector hint '{selector_hint}' is not visible"

    observer_id = str(action.get("observer_id") or "").strip()
    if observer_id:
        matcher = WidgetMatcher(
            strict_action_types=_env_enabled("ENABLE_ACTION_TYPED_GROUNDING", True),
        )
        for element in (surface.get("snapshot") or {}).get("elements") or []:
            if not isinstance(element, dict) or str(element.get("observer_id") or "").strip() != observer_id:
                continue
            selector = str(element.get("selector") or "").strip()
            if not selector:
                return None, f"observed widget '{observer_id}' has no selector"
            if matcher.strict_action_types and not matcher.action_compatible(element, action_type=action_type):
                return None, f"observed widget '{observer_id}' cannot perform '{action_type}'"
            return {
                "type": action_type,
                "target": selector,
                "value": str(action.get("value") or action.get("input_text") or ""),
                "observer_id": observer_id,
                "target_description": str(action.get("intent") or "")[:240],
                "match_confidence": "observed",
                "grounding": "observer_id",
            }, ""
        return None, f"live widget '{observer_id}' is no longer visible"

    target_description = _semantic_action_target(action)
    if target_description:
        match = WidgetMatcher(
            strict_action_types=_env_enabled("ENABLE_ACTION_TYPED_GROUNDING", True),
        ).best(
            surface.get("snapshot") or {},
            target_description=target_description,
            action_type=action_type,
        )
        if not match:
            return None, f"no live widget match for '{target_description}'"
        if (
            _env_enabled("TARGETED_REJECT_WEAK_GROUNDING", True)
            and match.confidence == "weak"
        ):
            return None, f"weak live widget match for '{target_description}'"
        return {
            "type": action_type,
            "target": match.selector,
            "target_description": target_description,
            "value": str(action.get("value") or action.get("input_text") or ""),
            "observer_id": match.observer_id,
            "match_score": match.score,
            "match_confidence": match.confidence,
            "match_reasons": list(match.reasons),
            "grounding": "widget_matcher",
        }, ""

    # Backward-compatible escape hatch for existing explicit tests/scripts.
    legacy_target = str(action.get("target") or "").strip()
    if legacy_target and _looks_like_locator(legacy_target):
        return {
            "type": action_type,
            "target": legacy_target,
            "value": str(action.get("value") or ""),
            "grounding": "legacy_selector",
        }, ""
    return None, "action missing semantic target description"


def execute_test_task(
    ctx: "AgentContext",
    task: Dict[str, Any],
) -> Dict[str, Any]:
    """Executor agent: execute a single test task.

    Decoupled planner-actor pattern:
      - Planner: the task's action list (from Reviser) + LLM adaptation
      - Actor: browser execution engine

    Returns: {"success": bool, "actions_taken": int,
              "line_delta": float, "branch_delta": float, "error": str}
    """
    from main import _planned_navigation_block_reason, _track_coverage

    browser = ctx.runtime.browser
    actions = task.get("actions", [])
    description = task.get("description", "")
    tracker = ctx.runtime.blackbox_coverage_tracker

    # Snapshot coverage before task
    try:
        pre_line = tracker.current_line_pct()
        pre_branch = tracker.current_branch_pct()
    except Exception:
        pre_line = pre_branch = 0.0

    _log("TaskExecutor", f"Executing task #{task.get('id', '?')}: {description[:80]}")

    actions_taken = 0
    error_msg = ""
    grounding_error = False
    grounded_actions: List[Dict[str, Any]] = []
    failed_groundings: List[Dict[str, Any]] = []
    live_replans = 0
    pre_surface = _capture_task_surface(ctx)
    live_micro_planner = (
        _env_enabled("ENABLE_TARGETED_LIVE_MICRO_PLANNER", True)
        and _live_task_planner_backend(ctx)[1] is not None
    )
    if live_micro_planner:
        max_live_steps = max(1, int(os.environ.get("TARGETED_MICRO_MAX_STEPS", "4") or 4))
        action_source = range(max_live_steps)
        _log("TaskExecutor", f"Task #{task.get('id', '?')} using live widget micro-planner ({max_live_steps} steps)")
    else:
        action_source = actions

    stop_task = False
    for item in action_source:
        if stop_task:
            break
        repair_attempts = 0
        repair_enabled = _env_enabled("ENABLE_TARGETED_MICRO_REPAIR", True)
        max_repair_attempts = max(0, int(os.environ.get("TARGETED_MICRO_REPAIR_ATTEMPTS", "2") or 0)) if repair_enabled else 0
        action: Any = None
        grounded_action: Dict[str, Any] | None = None
        while True:
            if live_micro_planner:
                live_surface = _capture_task_surface(ctx)
                action, plan_error = _plan_live_task_action(
                    ctx,
                    task,
                    live_surface,
                    grounded_actions + failed_groundings,
                )
                if not action:
                    if plan_error == "done":
                        _log("TaskPlanner", f"Task #{task.get('id', '?')} live planner marked done")
                        stop_task = True
                        break
                    if actions_taken:
                        _log("TaskPlanner", f"Task #{task.get('id', '?')} live planner stopped after progress: {plan_error}")
                        stop_task = True
                        break
                    grounding_error = True
                    error_msg = f"Live planning stopped: {plan_error}"
                    _log("TaskPlanner", error_msg)
                    break
            else:
                action = item
            if not isinstance(action, dict):
                break

            live_surface = _capture_task_surface(ctx)
            grounded, ground_error = _ground_task_action(ctx, action, live_surface)
            if grounded:
                grounded_action = grounded
                break
            if live_micro_planner and repair_attempts < max_repair_attempts:
                failed_groundings.append({
                    "type": str(action.get("type") or ""),
                    "observer_id": str(action.get("observer_id") or ""),
                    "target_description": str(action.get("target_description") or action.get("intent") or ""),
                    "value": str(action.get("value") or "")[:120],
                    "grounding": "failed",
                    "error": str(ground_error or "")[:200],
                })
                repair_attempts += 1
                live_replans += 1
                _log(
                    "TaskGrounder",
                    f"Repairing live task plan after grounding failure "
                    f"({repair_attempts}/{max_repair_attempts}): {ground_error}",
                )
                continue
            grounding_error = True
            error_msg = f"Grounding failed: {ground_error}"
            _log("TaskGrounder", error_msg)
            break

        if not isinstance(action, dict) or not grounded_action:
            if error_msg or grounding_error:
                break
            continue

        grounded_actions.append(grounded_action)
        a_type = grounded_action["type"]
        target = grounded_action["target"]
        value = grounded_action.get("value", "")

        if not target:
            continue

        try:
            if a_type == "navigate":
                # Resolve relative URLs
                if not target.startswith("http"):
                    target = ctx.aut_url.rstrip("/") + "/" + target.lstrip("/")
                block_reason = _planned_navigation_block_reason(ctx, target)
                if block_reason:
                    error_msg = f"Navigation target blocked by {block_reason}: {target}"
                    _log("TaskExecutor", error_msg)
                    grounding_error = True
                    break
                browser.execute(ActionCommand(
                    goal_id="targeted_exec", action_name="navigate",
                    params={"url": target},
                ))
            elif a_type == "fill":
                browser.execute(ActionCommand(
                    goal_id="targeted_exec", action_name="fill",
                    params={"selector": target, "value": str(value or "test")},
                ))
            elif a_type == "select":
                browser.execute(ActionCommand(
                    goal_id="targeted_exec", action_name="select",
                    params={"selector": target, "value": str(value or "")},
                ))
            else:  # click
                browser.execute(ActionCommand(
                    goal_id="targeted_exec", action_name="click",
                    params={"selector": target},
                ))

            actions_taken += 1
            # Collect coverage after each action
            _track_coverage(ctx, browser.observe_state())

            # Small delay for page rendering
            if hasattr(browser, 'page'):
                try:
                    browser.page.wait_for_timeout(300)
                except Exception:
                    pass

        except Exception as e:
            error_msg = f"Action '{a_type}' on '{target}' failed: {e}"
            _log("TaskExecutor", error_msg)
            break

    # Measure coverage delta
    try:
        post_line = tracker.current_line_pct()
        post_branch = tracker.current_branch_pct()
    except Exception:
        post_line = post_branch = 0.0

    line_delta = post_line - pre_line
    branch_delta = post_branch - pre_branch
    post_surface = _capture_task_surface(ctx)
    outcome = _verify_task_outcome(
        pre_surface=pre_surface,
        post_surface=post_surface,
        line_delta=line_delta,
        branch_delta=branch_delta,
        actions_taken=actions_taken,
        error_msg=error_msg,
        grounding_error=grounding_error,
    )
    result_label = outcome["result"]
    result = {
        "success": outcome["success"],
        "result": result_label,
        "actions_taken": actions_taken,
        "line_delta": round(line_delta, 3),
        "branch_delta": round(branch_delta, 3),
        "error": error_msg,
        "grounded_actions": grounded_actions,
        "failed_groundings": failed_groundings,
        "live_replans": live_replans,
        "outcome": outcome,
    }

    evidence_url = task.get("target_url", "")
    try:
        observed = browser.observe_state()
        evidence_url = observed.get("url") or evidence_url
    except Exception:
        pass

    if hasattr(ctx, "_data_recorder") and ctx._data_recorder:
        try:
            ctx._data_recorder.record_logic_test_case(
                task_id=task.get("id", "?"),
                target_url=task.get("target_url", ""),
                description=description,
                actions=actions,
                result=result_label,
                reasoning=task.get("reasoning", ""),
                source=task.get("source", "pre_deep_logic"),
                line_delta=result["line_delta"],
                branch_delta=result["branch_delta"],
                error_msg=error_msg or None,
                evidence_url=evidence_url,
                metadata={
                    "grounded_actions": grounded_actions,
                    "failed_groundings": failed_groundings,
                    "live_replans": live_replans,
                    "outcome": outcome,
                },
            )
        except Exception as e:
            _log("TaskExecutor", f"Failed to record logic test case: {e}")

    _log("TaskExecutor",
         f"Task #{task.get('id', '?')} done: {actions_taken} actions, "
         f"result={result_label}, line Δ{line_delta:+.3f}% branch Δ{branch_delta:+.3f}%"
         f"{' ERROR: ' + error_msg if error_msg else ''}")

    return result


# ---------------------------------------------------------------------------
# Orchestrator: run the targeted task window
# ---------------------------------------------------------------------------

def run_targeted_task_window(
    ctx: "AgentContext",
    *,
    stage_slug: str = "targeted_tasks",
    stage_title: str = "Coverage Task Window",
    budget_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """Orchestrate a coverage-directed task-planning window.

    Phase 1: Knowledge-Base Construction
      1. Summarizer → state descriptions
      2. Reviser → test tasks

    Phase 2: Task Execution
      3. For each task: Navigator → Executor

    Returns summary: {"tasks_generated": int, "tasks_executed": int,
                       "total_line_delta": float, "total_branch_delta": float}
    """
    _log("TargetedTasks", "═" * 60)
    _log("TargetedTasks", f"  Starting {stage_title}")
    _log("TargetedTasks", "═" * 60)
    started_at = time.time()

    def _budget_exhausted() -> bool:
        return budget_seconds is not None and (time.time() - started_at) >= budget_seconds

    ctx._targeted_phase = "KNOWLEDGE"
    ctx._current_stage = f"{stage_title}: Simplify Map"

    # Phase 0: simplify and deduplicate the observed state space.
    _log("TargetedTasks", "Phase 0: Simplify state map — deduplicating observed pages")
    simplified_states = simplify_state_map(ctx.runtime.site_map)
    ctx._pre_deep_logic_summary = {
        "simplified_state_count": len(simplified_states),
        "raw_state_count": len(ctx.runtime.site_map.states),
        "stage_slug": stage_slug,
        "budget_seconds": budget_seconds,
    }

    # Phase 1a: Summarizer
    ctx._current_stage = f"{stage_title}: Summarizer"
    _log("TaskPlanner", "Phase 1a: Summarizer — building cluster descriptions")
    state_descriptions = summarize_state_clusters(ctx, simplified_states)
    ctx._targeted_state_descriptions = state_descriptions
    if hasattr(ctx, "_data_recorder") and ctx._data_recorder:
        ctx._data_recorder.set_feature_catalog(_build_feature_catalog(simplified_states, state_descriptions))

    # Phase 1b: Reviser
    ctx._current_stage = f"{stage_title}: Reviser"
    _log("TaskPlanner", "Phase 1b: Reviser — generating test tasks")
    stuck_tasks = _stuck_virtual_role_tasks(ctx)
    if bool(getattr(ctx, "_targeted_stuck_memory_only", False)):
        planned_test_tasks = stuck_tasks
        _log("TaskPlanner", "Memory-only task window active — skipping LLM reviser")
    else:
        planned_test_tasks = stuck_tasks + revise_test_tasks(ctx, state_descriptions)
    for task in planned_test_tasks:
        task.setdefault("source", stage_slug)
    test_tasks, filtered_tasks = _prepare_targeted_tasks(planned_test_tasks, ctx=ctx)
    ctx._targeted_test_tasks = test_tasks
    _persist_targeted_task_artifacts(
        ctx,
        stage_slug=stage_slug,
        simplified_states=simplified_states,
        state_descriptions=state_descriptions,
        test_tasks=test_tasks,
    )

    if not test_tasks:
        _log("TargetedTasks", "No test tasks generated — exiting task window")
        ctx._targeted_phase = "RULE"
        summary = {
            "tasks_generated": len(planned_test_tasks),
            "tasks_ready": 0,
            "tasks_filtered": len(filtered_tasks),
            "filtered_tasks": filtered_tasks,
            "tasks_executed": 0,
            "total_line_delta": 0.0,
            "total_branch_delta": 0.0,
            "simplified_state_count": len(simplified_states),
        }
        _persist_targeted_task_artifacts(
            ctx,
            stage_slug=stage_slug,
            simplified_states=simplified_states,
            state_descriptions=state_descriptions,
            test_tasks=test_tasks,
            summary=summary,
        )
        return summary

    # Phase 2: Task Execution
    ctx._targeted_phase = "EXECUTION"
    _log("TargetedTasks", f"Phase 2: Executing {len(test_tasks)} grounded tasks")

    total_line_delta = 0.0
    total_branch_delta = 0.0
    tasks_executed = 0
    tasks_productive = 0
    tasks_state_changed = 0
    tasks_no_effect = 0
    tasks_unmatched = 0
    unproductive_streak = 0

    for task in test_tasks:
        if _budget_exhausted():
            _log("TargetedTasks", f"Budget exhausted after {time.time() - started_at:.1f}s — stopping task execution")
            break
        task_id = task.get("id", "?")
        target_url = task.get("target_url", "")
        description = task.get("description", "")

        ctx._current_stage = f"{stage_title}: Task #{task_id}"
        _log("TargetedTasks", f"── Task #{task_id}: {description[:60]} ──")

        # Navigator: get to the target state
        nav_ok = navigate_to_target(
            ctx,
            target_url=target_url,
            target_state_hash=task.get("target_state_hash", ""),
            ignore_soft_blocks=(
                str(task.get("source") or "") == "stuck_virtual_role_memory"
                and _env_enabled("STUCK_VIRTUAL_ROLE_IGNORE_NAV_COOLDOWN", True)
            ),
        )
        if not nav_ok:
            _log("TargetedTasks", f"  Skipping task #{task_id} — navigation failed")
            continue

        # Executor: run the test task
        result = execute_test_task(ctx, task)
        if str(task.get("source") or "") == "stuck_virtual_role_memory":
            _mark_stuck_virtual_role_task_result(ctx, task, result)
        tasks_executed += 1
        total_line_delta += result["line_delta"]
        total_branch_delta += result["branch_delta"]
        result_label = str(result.get("result") or ("coverage_gain" if result.get("success") else "failed"))
        coverage_productive, state_changed, made_progress = _task_result_progress(result_label)
        if coverage_productive:
            tasks_productive += 1
        if state_changed:
            tasks_state_changed += 1
        if made_progress:
            unproductive_streak = 0
        else:
            unproductive_streak += 1
            if result_label == "no_effect":
                tasks_no_effect += 1
            if result_label == "unmatched":
                tasks_unmatched += 1
        if unproductive_streak >= 2:
            _log("TargetedTasks", "Two unproductive grounded tasks in a row — returning budget to exploration")
            break

    ctx._targeted_executed_tasks += tasks_executed

    summary = {
        "tasks_generated": len(planned_test_tasks),
        "tasks_ready": len(test_tasks),
        "tasks_filtered": len(filtered_tasks),
        "filtered_tasks": filtered_tasks,
        "tasks_executed": tasks_executed,
        "tasks_productive": tasks_productive,
        "tasks_state_changed": tasks_state_changed,
        "tasks_no_effect": tasks_no_effect,
        "tasks_unmatched": tasks_unmatched,
        "total_line_delta": round(total_line_delta, 3),
        "total_branch_delta": round(total_branch_delta, 3),
        "simplified_state_count": len(simplified_states),
        "budget_seconds": budget_seconds,
        "budget_exhausted": _budget_exhausted(),
    }
    _persist_targeted_task_artifacts(
        ctx,
        stage_slug=stage_slug,
        simplified_states=simplified_states,
        state_descriptions=state_descriptions,
        test_tasks=test_tasks,
        summary=summary,
    )

    _log("TargetedTasks", "═" * 60)
    _log("TargetedTasks", f"  Window complete: {tasks_executed}/{len(test_tasks)} tasks executed")
    _log("TargetedTasks", f"  Coverage impact: line Δ{total_line_delta:+.3f}%, branch Δ{total_branch_delta:+.3f}%")
    _log("TargetedTasks", "═" * 60)

    # Return to rule phase (BFS may find new links on newly visited pages)
    ctx._targeted_phase = "RULE"
    ctx._current_stage = "BFS Exploration"

    return summary


def run_targeted_phase(
    ctx: "AgentContext",
    *,
    stage_slug: str = "targeted_tasks",
    stage_title: str = "Coverage Task Window",
    budget_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """Compatibility alias for older callers."""
    return run_targeted_task_window(
        ctx,
        stage_slug=stage_slug,
        stage_title=stage_title,
        budget_seconds=budget_seconds,
    )
