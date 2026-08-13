from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Optional

from .line_branch_coverage import ITelemetryCollector


@dataclass
class ResourceMilestone:
    resource_type: str
    step: int
    token_consumed: int


class BlackBoxCoverageTracker:
    def __init__(
        self,
        output_path: str = "/app/output/coverage.json",
        telemetry_collector: Optional[ITelemetryCollector] = None,
    ) -> None:
        self.output_path = output_path
        self._telemetry_collector = telemetry_collector
        self._states: Dict[str, Dict[str, Any]] = {}
        self._actions_by_state: Dict[str, set[str]] = {}
        self._edges: set[tuple[str, str]] = set()
        self._action_attempts = 0

        self._resource_milestones: Dict[str, ResourceMilestone] = {}
        self._known_resource_types: set[str] = set()

        self._step_counter = 0
        self._token_consumed = 0
        self._causal_chain_depth = 0
        self._line_vector_covered: list[bool] = []
        self._branch_vector_covered: list[bool] = []
        self._state_coverage_map: Dict[str, Dict[str, Any]] = {}

        # --- Coverage-diff tracking: record which actions cause coverage growth ---
        self._productive_actions: list[Dict[str, Any]] = []  # actions that caused line/branch growth
        self._pre_action_line_pct: float = 0.0   # snapshot before current step
        self._pre_action_branch_pct: float = 0.0
        self._pending_action_desc: str = ""  # action desc for deferred diff recording
        self._pending_action_url: str = ""

    def record_visit(self, url: str, dom_content: str) -> str:
        self._step_counter += 1
        simplified_dom = self._simplify_dom(dom_content)
        state_hash = hashlib.sha256(simplified_dom.encode("utf-8")).hexdigest()
        interactive_count = self._count_interactive_elements(simplified_dom)

        if state_hash not in self._states:
            self._states[state_hash] = {
                "url": url,
                "interactive_count": interactive_count,
            }
        else:
            self._states[state_hash]["interactive_count"] = max(
                int(self._states[state_hash].get("interactive_count", 0)),
                interactive_count,
            )

        self._token_consumed += max(1, len(simplified_dom) // 4)
        return state_hash

    def log_action(self, state_hash: str, element_xpath: str) -> bool:
        self._action_attempts += 1
        if not state_hash or not element_xpath:
            return False

        edge = (state_hash, element_xpath)
        if edge in self._edges:
            return False

        self._edges.add(edge)
        if state_hash not in self._actions_by_state:
            self._actions_by_state[state_hash] = set()
        self._actions_by_state[state_hash].add(element_xpath)
        self._token_consumed += max(1, len(element_xpath) // 4)
        return True

    def observe_resource_pool(self, resource_pool: Any) -> None:
        if resource_pool is None:
            return

        all_resources = getattr(resource_pool, "all", None)
        if not callable(all_resources):
            return

        for resource in all_resources():
            resource_type = str(getattr(resource, "type", "") or "")
            if not resource_type:
                continue
            if resource_type in self._known_resource_types:
                continue

            self._known_resource_types.add(resource_type)
            self._resource_milestones[resource_type] = ResourceMilestone(
                resource_type=resource_type,
                step=self._step_counter,
                token_consumed=self._token_consumed,
            )

    def on_signal(self, source: str, signal_type: str, payload: Dict[str, Any]) -> None:
        if source == "auditor" and signal_type == "audit_completed":
            browser_state = payload.get("browser_state") or {}
            url = str(browser_state.get("url") or "")
            dom_content = str(
                browser_state.get("html")
                or browser_state.get("page_text")
                or browser_state.get("text")
                or ""
            )
            state_hash = self.record_visit(url=url, dom_content=dom_content)

            clicked = (
                browser_state.get("clicked_locator")
                or browser_state.get("clicked_component")
                or browser_state.get("clicked_element")
                or ""
            )
            if clicked:
                self.log_action(state_hash=state_hash, element_xpath=str(clicked))

            self.collect_whitebox_for_state(state_hash=state_hash)
            return

        if source == "orchestrator":
            if signal_type == "node_status_changed":
                self.observe_resource_pool(payload.get("resource_pool"))
                return

            if signal_type == "causal_repair_succeeded":
                self._causal_chain_depth += 1

    def generate_summary(self) -> Dict[str, Any]:
        total_pages = len(self._states)
        total_interactive = sum(int(state.get("interactive_count", 0)) for state in self._states.values())
        triggered_edges = len(self._edges)

        if total_interactive <= 0:
            functionality_trigger_rate = 0.0
        else:
            functionality_trigger_rate = (triggered_edges / total_interactive) * 100.0

        milestone_depth = len(self._resource_milestones)
        causal_chain_depth = max(self._causal_chain_depth, milestone_depth)

        line_rate = self._coverage_rate(self._line_vector_covered)
        branch_rate = self._coverage_rate(self._branch_vector_covered)
        covered_lines, total_lines = self.line_counts()
        covered_branches, total_branches = self.branch_counts()
        statement_per_action = (line_rate / self._action_attempts) if self._action_attempts else 0.0
        coverage_trust = self._coverage_trust_metadata(
            line_rate=line_rate,
            branch_rate=branch_rate,
            covered_lines=covered_lines,
            total_lines=total_lines,
            covered_branches=covered_branches,
            total_branches=total_branches,
        )
        server_source = self._server_source_scope_metrics()

        behavior_vs_code = {
            "behavior_coverage": {
                "total_explored_pages": total_pages,
                "functionality_trigger_rate": round(functionality_trigger_rate, 2),
            },
            "code_coverage": {
                "line_coverage_rate": round(line_rate, 2),
                "branch_coverage_rate": round(branch_rate, 2),
                "covered_lines": covered_lines,
                "total_lines": total_lines,
                "covered_branches": covered_branches,
                "total_branches": total_branches,
                "coverage_trust": coverage_trust,
            },
        }

        return {
            "total_explored_pages": total_pages,
            "functionality_trigger_rate": round(functionality_trigger_rate, 2),
            "causal_chain_depth": causal_chain_depth,
            "total_edges": triggered_edges,
            "total_interactive_elements": total_interactive,
            "line_coverage_rate": round(line_rate, 2),
            "branch_coverage_rate": round(branch_rate, 2),
            "covered_lines": covered_lines,
            "total_lines": total_lines,
            "covered_branches": covered_branches,
            "total_branches": total_branches,
            "statement_coverage_per_action": round(statement_per_action, 2),
            "coverage_comparison": behavior_vs_code,
            "coverage_trust": coverage_trust,
            "resource_milestones": {
                resource_type: {
                    "step": milestone.step,
                    "token_consumed": milestone.token_consumed,
                }
                for resource_type, milestone in sorted(self._resource_milestones.items())
            },
            **({"server_source_scope": server_source} if server_source else {}),
        }

    def _server_source_scope_metrics(self) -> Dict[str, Any]:
        """Compute a server-source-only coverage scope (e.g. excluding browser
        ``public/js`` assets) when ``AUT_COVERAGE_SERVER_SOURCE_EXCLUDE`` is set,
        by filtering the collector's per-file union payload. Directly comparable
        to server-source benchmarks (e.g. TEMAC) for merged full-app AUTs.
        Best-effort: returns {} when no pattern or no per-file payload."""
        pattern = str(os.environ.get("AUT_COVERAGE_SERVER_SOURCE_EXCLUDE", "") or "").strip()
        if not pattern:
            return {}
        collector = getattr(self, "_telemetry_collector", None)
        scope_fn = getattr(collector, "scope_counts", None)
        if not callable(scope_fn):
            return {}
        try:
            counts = scope_fn(pattern)
        except Exception:
            return {}
        if not counts or not counts.get("total_lines"):
            return {}
        cl, tl = counts["covered_lines"], counts["total_lines"]
        cb, tb = counts.get("covered_branches", 0), counts.get("total_branches", 0)
        return {
            "scope": "server-source-only",
            "exclude_pattern": pattern,
            "line_coverage_rate": round(100.0 * cl / tl, 2) if tl else 0.0,
            "branch_coverage_rate": round(100.0 * cb / tb, 2) if tb else 0.0,
            "covered_lines": cl,
            "total_lines": tl,
            "covered_branches": cb,
            "total_branches": tb,
        }

    def save_to_disk(self) -> str:
        output_path = self._resolve_writable_output_path()
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        payload = {
            "states": self._states,
            "actions_by_state": {
                state_hash: sorted(actions)
                for state_hash, actions in self._actions_by_state.items()
            },
            "summary": self.generate_summary(),
            "code_coverage": {
                "line_vector": self._line_vector_covered,
                "branch_vector": self._branch_vector_covered,
            },
            "state_coverage_map": self._state_coverage_map,
            "token_consumed": self._token_consumed,
            "steps": self._step_counter,
            "action_attempts": self._action_attempts,
        }
        payload["coverage_trust"] = payload["summary"].get("coverage_trust", {})
        with open(output_path, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
        self._dump_raw_istanbul_payload(output_path)
        return output_path

    def _dump_raw_istanbul_payload(self, coverage_path: str) -> None:
        """Persist the collector's per-file union payload next to coverage.json so
        any coverage scope (full-app / server-source-only) can be recomputed or
        audited after the run without re-running the AUT. Best-effort/no-op when
        the collector carries only aggregate vector data."""
        collector = getattr(self, "_telemetry_collector", None)
        getter = getattr(collector, "get_merged_payload", None)
        if not callable(getter):
            return
        try:
            merged = getter()
            if not merged:
                return
            raw_path = os.path.join(os.path.dirname(coverage_path), "coverage_raw_istanbul.json")
            with open(raw_path, "w", encoding="utf-8") as file:
                json.dump(merged, file, ensure_ascii=False)
        except Exception:
            return

    def load_code_coverage_baseline(self, path: str) -> Optional[Dict[str, Any]]:
        """Seed accumulated line/branch coverage from a prior coverage.json.

        This is used when a later exploration stage should inherit the coverage
        union discovered by an earlier stage, while still keeping behavioral
        state local to the current process.
        """
        with open(path, "r", encoding="utf-8") as file:
            payload = json.load(file)

        code_coverage = payload.get("code_coverage") if isinstance(payload, dict) else None
        if not isinstance(code_coverage, dict):
            return None

        line_vector = self._coerce_bool_vector(code_coverage.get("line_vector"))
        branch_vector = self._coerce_bool_vector(code_coverage.get("branch_vector"))
        if not line_vector and not branch_vector:
            return None

        self._line_vector_covered = self._merge_coverage(self._line_vector_covered, line_vector)
        self._branch_vector_covered = self._merge_coverage(self._branch_vector_covered, branch_vector)
        covered_lines, total_lines = self.line_counts()
        covered_branches, total_branches = self.branch_counts()
        return {
            "covered_lines": covered_lines,
            "total_lines": total_lines,
            "covered_branches": covered_branches,
            "total_branches": total_branches,
            "line_coverage_rate": round(self.current_line_pct(), 2),
            "branch_coverage_rate": round(self.current_branch_pct(), 2),
        }

    def _simplify_dom(self, dom_content: str) -> str:
        dom = dom_content or ""
        dom = re.sub(r"<script.*?>.*?</script>", "", dom, flags=re.IGNORECASE | re.DOTALL)
        dom = re.sub(r"<style.*?>.*?</style>", "", dom, flags=re.IGNORECASE | re.DOTALL)
        dom = re.sub(r"<!--.*?-->", "", dom, flags=re.DOTALL)
        dom = re.sub(r">\s+<", "><", dom)
        dom = re.sub(r"\s+", " ", dom).strip()
        return dom

    def _resolve_writable_output_path(self) -> str:
        desired_dir = os.path.dirname(self.output_path) or "."
        try:
            os.makedirs(desired_dir, exist_ok=True)
            test_path = os.path.join(desired_dir, ".write_test")
            with open(test_path, "w", encoding="utf-8") as file:
                file.write("ok")
            os.remove(test_path)
            return self.output_path
        except OSError:
            fallback = os.path.join(os.getcwd(), "output", "coverage.json")
            return fallback

    def _count_interactive_elements(self, simplified_dom: str) -> int:
        patterns = [
            r"<input\b",
            r"<button\b",
            r"<select\b",
            r"<textarea\b",
            r"<a\b[^>]*href=",
            r"role=['\"]button['\"]",
            r"role=['\"]link['\"]",
            r"onclick=",
        ]
        count = 0
        for pattern in patterns:
            count += len(re.findall(pattern, simplified_dom, flags=re.IGNORECASE))
        return count

    def _coerce_bool_vector(self, value: Any) -> list[bool]:
        if not isinstance(value, list):
            return []
        return [bool(item) for item in value]

    def collect_whitebox_for_state(self, state_hash: str) -> None:
        if self._telemetry_collector is None:
            return
        try:
            new_data = self._telemetry_collector.fetch_coverage_data()
            self._telemetry_collector.merge_coverage(new_data)
            snapshot = self._telemetry_collector.get_merged_snapshot()
            # P35: Do NOT reset Istanbul — let counters accumulate naturally.
            # The reset endpoint is unreliable and causes the run script's
            # final query to see only the baseline instead of the true total.
        except Exception:
            return
        self._apply_whitebox_snapshot(state_hash=state_hash, snapshot=snapshot)

    def merge_browser_whitebox_payload(self, state_hash: str, payload: Dict[str, Any]) -> bool:
        if self._telemetry_collector is None or not isinstance(payload, dict) or not payload:
            return False
        merge_payload = getattr(self._telemetry_collector, "merge_external_payload", None)
        if not callable(merge_payload):
            return False
        try:
            merge_payload(payload)
            snapshot = self._telemetry_collector.get_merged_snapshot()
        except Exception:
            return False
        self._apply_whitebox_snapshot(state_hash=state_hash, snapshot=snapshot)
        return True

    def _apply_whitebox_snapshot(self, state_hash: str, snapshot: Any) -> None:
        self._line_vector_covered = self._merge_coverage(
            self._line_vector_covered,
            list(snapshot.line_vector),
        )
        self._branch_vector_covered = self._merge_coverage(
            self._branch_vector_covered,
            list(snapshot.branch_vector),
        )
        self._state_coverage_map[state_hash] = {
            "line_coverage_rate": round(self._coverage_rate(self._line_vector_covered), 2),
            "branch_coverage_rate": round(self._coverage_rate(self._branch_vector_covered), 2),
            "step": self._step_counter,
        }

    def _merge_coverage(self, accumulated: list[bool], latest: list[bool]) -> list[bool]:
        size = max(len(accumulated), len(latest))
        merged: list[bool] = []
        for index in range(size):
            old_value = accumulated[index] if index < len(accumulated) else False
            new_value = latest[index] if index < len(latest) else False
            merged.append(bool(old_value or new_value))
        return merged

    def _coverage_rate(self, vector: list[bool]) -> float:
        if not vector:
            return 0.0
        covered = sum(1 for value in vector if value)
        return (covered / len(vector)) * 100.0

    def current_line_pct(self) -> float:
        """Return the current accumulated line coverage percentage."""
        return self._coverage_rate(self._line_vector_covered)

    def current_branch_pct(self) -> float:
        """Return the current accumulated branch coverage percentage."""
        return self._coverage_rate(self._branch_vector_covered)

    def line_counts(self) -> tuple:
        """Return (covered_lines, total_lines)."""
        v = self._line_vector_covered
        return (sum(1 for x in v if x), len(v)) if v else (0, 0)

    def branch_counts(self) -> tuple:
        """Return (covered_branches, total_branches)."""
        v = self._branch_vector_covered
        return (sum(1 for x in v if x), len(v)) if v else (0, 0)

    def _coverage_trust_metadata(
        self,
        *,
        line_rate: float,
        branch_rate: float,
        covered_lines: int,
        total_lines: int,
        covered_branches: int,
        total_branches: int,
    ) -> Dict[str, Any]:
        tool = str(os.environ.get("AUT_COVERAGE_TOOL", "") or "").strip()
        scope = str(os.environ.get("AUT_COVERAGE_SCOPE", "full-app") or "full-app").strip()
        experimental = str(os.environ.get("AUT_COVERAGE_EXPERIMENTAL", "0")).strip() == "1"
        benchmark_comparable = str(os.environ.get("AUT_BENCHMARK_COMPARABLE", "1")).strip() == "1"

        if experimental:
            tier = "experimental"
        elif not benchmark_comparable:
            tier = "partial"
        elif total_lines or total_branches:
            tier = "comparable"
        else:
            tier = "unavailable"

        return {
            "tier": tier,
            "coverage_tool": tool,
            "coverage_scope": scope,
            "benchmark_comparable": benchmark_comparable,
            "experimental": experimental,
            "comparable_line_coverage_rate": round(line_rate, 2) if tier == "comparable" else None,
            "comparable_branch_coverage_rate": round(branch_rate, 2) if tier == "comparable" else None,
            "raw_line_coverage_rate": round(line_rate, 2),
            "raw_branch_coverage_rate": round(branch_rate, 2),
            "covered_lines": covered_lines,
            "total_lines": total_lines,
            "covered_branches": covered_branches,
            "total_branches": total_branches,
        }

    # --- Coverage-Diff Tracking (Black-Box) ---

    def snapshot_pre_action(self) -> None:
        """Call BEFORE an action to snapshot current coverage for diff."""
        self._pre_action_line_pct = self._coverage_rate(self._line_vector_covered)
        self._pre_action_branch_pct = self._coverage_rate(self._branch_vector_covered)

    def record_action_diff(self, action_desc: str, url: str) -> Optional[Dict[str, Any]]:
        """Call AFTER an action + coverage collection.  If coverage grew,
        record it as a productive action and return the diff record.
        Returns None if no growth."""
        cur_line = self._coverage_rate(self._line_vector_covered)
        cur_branch = self._coverage_rate(self._branch_vector_covered)
        line_delta = cur_line - self._pre_action_line_pct
        branch_delta = cur_branch - self._pre_action_branch_pct
        if line_delta > 0.005 or branch_delta > 0.005:
            record = {
                "step": self._step_counter,
                "action": action_desc[:200],
                "url": url,
                "line_delta": round(line_delta, 3),
                "branch_delta": round(branch_delta, 3),
                "line_after": round(cur_line, 2),
            }
            self._productive_actions.append(record)
            # Keep only the most recent 50
            if len(self._productive_actions) > 50:
                self._productive_actions = self._productive_actions[-50:]
            return record
        return None

    def get_productive_actions(self) -> list[Dict[str, Any]]:
        """Return list of actions that caused coverage growth."""
        return list(self._productive_actions)

    def set_pending_action(self, action_desc: str, url: str) -> None:
        """Store action info for deferred coverage diff recording (next step)."""
        self._pending_action_desc = action_desc[:200]
        self._pending_action_url = url

    def record_deferred_diff(self) -> Optional[Dict[str, Any]]:
        """Call AFTER _track_coverage() in the next step to record the diff
        from the pending action.  Returns the diff record or None."""
        if not self._pending_action_desc:
            return None
        result = self.record_action_diff(self._pending_action_desc, self._pending_action_url)
        self._pending_action_desc = ""
        self._pending_action_url = ""
        return result

    def get_behavioral_gap_summary(
        self,
        visited_urls: Iterable[str],
        site_map_urls: Iterable[str],
        interacted_selectors: Iterable[str],
        current_page_elements: Optional[list[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """Build a black-box behavioral gap summary for LLM reasoning.

        This is purely observational — no source code knowledge needed.
        It tells the LLM what types of actions the agent HAS and HASN'T tried.
        """
        visited = set(visited_urls)
        all_known = set(site_map_urls)
        unvisited = sorted(all_known - visited)[:15]

        # Categorise productive actions by type
        action_types_tried: Dict[str, int] = {}
        for pa in self._productive_actions:
            # Extract action verb (e.g. "fill:form", "click:button", "navigate:...")
            act = pa["action"].split(":")[0] if ":" in pa["action"] else pa["action"]
            action_types_tried[act] = action_types_tried.get(act, 0) + 1

        # Coverage growth timeline: first/last productive step
        growth_timeline = []
        if self._productive_actions:
            for pa in self._productive_actions[-10:]:
                growth_timeline.append({
                    "step": pa["step"],
                    "action": pa["action"][:100],
                    "url": pa["url"],
                    "line_delta": pa["line_delta"],
                })

        # Untried element types on current page
        untried_elements = []
        if current_page_elements:
            interacted = set(interacted_selectors)
            for el in current_page_elements:
                sel = el.get("selector", "")
                if sel and sel not in interacted:
                    untried_elements.append({
                        "selector": sel[:120],
                        "type": el.get("type", "?"),
                        "text": el.get("text", "")[:60],
                    })

        return {
            "unvisited_pages": unvisited,
            "productive_action_types": action_types_tried,
            "recent_productive_actions": growth_timeline,
            "untried_current_page_elements": untried_elements[:20],
            "total_productive_actions": len(self._productive_actions),
            "steps_since_last_growth": (
                self._step_counter - self._productive_actions[-1]["step"]
                if self._productive_actions else self._step_counter
            ),
        }
