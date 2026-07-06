"""Data Recorder — async logging of form test cases, RCA reports, and delete results.

Outputs:
- form_test_cases.json: All form submission records with outcomes
- rca_insights.md: Human-readable RCA analysis report
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from core.logging import _log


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


def _page_family(url: str) -> str:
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


class DataRecorder:
    """Records form test cases and RCA insights for output."""

    def __init__(self) -> None:
        self._form_test_cases: List[Dict[str, Any]] = []
        self._logic_test_cases: List[Dict[str, Any]] = []
        self._feature_catalog: List[Dict[str, Any]] = []
        self._rca_insights: List[Dict[str, Any]] = []
        self._delete_results: List[Dict[str, Any]] = []
        self._remaining_resources: List[str] = []

    # ── Form Test Cases ────────────────────────────────────────────────

    def record_form_test_case(
        self,
        form_state_hash: str,
        url: str,
        input_values: Dict[str, str],
        result: str,
        error_msg: Optional[str] = None,
        source: str = "rule_engine",
    ) -> None:
        """Record a form submission test case."""
        self._form_test_cases.append({
            "form_state_hash": form_state_hash,
            "url": url,
            "page_family": _page_family(url),
            "input_values": input_values,
            "result": result,  # "success" | "validation_error" | "no_change" | "timeout"
            "error_msg": error_msg,
            "source": source,  # "rule_engine" | "cot_primary" | "cot_edge_case" | "isp"
            "timestamp": time.time(),
        })

    # ── Logic Test Cases ───────────────────────────────────────────────

    def record_logic_test_case(
        self,
        *,
        task_id: Any,
        target_url: str,
        description: str,
        actions: List[Dict[str, Any]],
        result: str,
        reasoning: str = "",
        source: str = "pre_deep_logic",
        line_delta: float = 0.0,
        branch_delta: float = 0.0,
        error_msg: Optional[str] = None,
        evidence_url: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        url = evidence_url or target_url
        record = {
            "task_id": task_id,
            "target_url": target_url,
            "evidence_url": url,
            "page_family": _page_family(url),
            "description": description,
            "actions": actions,
            "result": result,
            "reasoning": reasoning,
            "source": source,
            "line_delta": line_delta,
            "branch_delta": branch_delta,
            "error_msg": error_msg,
            "timestamp": time.time(),
        }
        if metadata:
            record["metadata"] = metadata
        self._logic_test_cases.append(record)

    # ── Feature Catalog ────────────────────────────────────────────────

    def set_feature_catalog(self, features: List[Dict[str, Any]]) -> None:
        """Replace the current discovered feature catalog."""
        self._feature_catalog = list(features or [])

    # ── RCA Insights ───────────────────────────────────────────────────

    def record_rca_insight(
        self,
        form_state_hash: str,
        diagnosis: str,
        actions_tried: List[Dict[str, str]],
        outcome: str,
        error_msg: Optional[str] = None,
    ) -> None:
        """Record an RCA insight for the report."""
        self._rca_insights.append({
            "form_state_hash": form_state_hash,
            "diagnosis": diagnosis,
            "actions_tried": actions_tried,
            "outcome": outcome,
            "error_msg": error_msg,
            "timestamp": time.time(),
        })

    # ── Delete Results ─────────────────────────────────────────────────

    def record_delete_result(
        self,
        url: str,
        selector: str,
        success: bool,
        resource_id: Optional[str] = None,
        error_msg: Optional[str] = None,
    ) -> None:
        """Record a delete operation result."""
        self._delete_results.append({
            "url": url,
            "selector": selector,
            "success": success,
            "resource_id": resource_id,
            "error_msg": error_msg,
            "timestamp": time.time(),
        })

    # ── Remaining Resources ────────────────────────────────────────────

    def set_remaining_resources(self, resource_ids: List[str]) -> None:
        """Record resource IDs that couldn't be deleted before timeout."""
        self._remaining_resources = list(resource_ids)

    # ── Output ─────────────────────────────────────────────────────────

    def save_form_test_cases(self, path: str) -> None:
        """Save form test cases to JSON."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        data = {
            "total": len(self._form_test_cases),
            "success": sum(1 for tc in self._form_test_cases if tc["result"] == "success"),
            "failures": sum(1 for tc in self._form_test_cases if tc["result"] != "success"),
            "test_cases": self._form_test_cases,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        _log("DataRecorder", f"Saved {len(self._form_test_cases)} form test cases to {path}")

    def save_logic_test_cases(self, path: str) -> None:
        """Save logic-generated interactive test cases to JSON."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        data = {
            "total": len(self._logic_test_cases),
            "success": sum(
                1 for tc in self._logic_test_cases
                if tc["result"] in {"success", "coverage_gain", "meaningful_change"}
            ),
            "failures": sum(
                1 for tc in self._logic_test_cases
                if tc["result"] not in {"success", "coverage_gain", "meaningful_change"}
            ),
            "test_cases": self._logic_test_cases,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        _log("DataRecorder", f"Saved {len(self._logic_test_cases)} logic test cases to {path}")

    def save_rca_insights(self, path: str) -> None:
        """Save RCA insights as Markdown report."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        lines = [
            "# RCA Insights Report",
            "",
            f"Generated at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            f"Total insights: {len(self._rca_insights)}",
            "",
        ]

        if self._rca_insights:
            lines.append("## Form Analysis")
            lines.append("")
            for i, insight in enumerate(self._rca_insights, 1):
                lines.append(f"### Insight #{i}")
                lines.append(f"- **Form Hash**: `{insight['form_state_hash']}`")
                lines.append(f"- **Diagnosis**: {insight['diagnosis']}")
                lines.append(f"- **Outcome**: {insight['outcome']}")
                if insight.get("error_msg"):
                    lines.append(f"- **Error**: {insight['error_msg']}")
                if insight.get("actions_tried"):
                    lines.append("- **Actions Tried**:")
                    for action in insight["actions_tried"]:
                        lines.append(f"  - {json.dumps(action, ensure_ascii=False)}")
                lines.append("")

        if self._delete_results:
            lines.append("## Delete Operations")
            lines.append("")
            success = sum(1 for d in self._delete_results if d["success"])
            lines.append(f"- Total: {len(self._delete_results)}")
            lines.append(f"- Successful: {success}")
            lines.append(f"- Failed: {len(self._delete_results) - success}")
            lines.append("")

        if self._remaining_resources:
            lines.append("## Remaining Resources (not deleted)")
            lines.append("")
            for rid in self._remaining_resources:
                lines.append(f"- `{rid}`")
            lines.append("")

        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        _log("DataRecorder", f"Saved RCA insights to {path}")

    def _build_feature_coverage_rows(self) -> List[Dict[str, Any]]:
        rows: Dict[str, Dict[str, Any]] = {}

        for feature in self._feature_catalog:
            feature_id = feature.get("feature_id") or f"{feature.get('page_family', '/')}"
            rows[feature_id] = {
                "feature_id": feature_id,
                "feature": feature.get("feature", "Observed functionality"),
                "page_family": feature.get("page_family", "/"),
                "representative_url": feature.get("representative_url", ""),
                "description": feature.get("description", ""),
                "observed": True,
                "tested": False,
                "test_sources": [],
                "test_results": [],
                "evidence_urls": [u for u in [feature.get("representative_url", "")] if u],
            }

        for tc in self._form_test_cases:
            family = tc.get("page_family") or _page_family(tc.get("url", ""))
            feature_id = f"form:{family}"
            row = rows.setdefault(feature_id, {
                "feature_id": feature_id,
                "feature": f"Form workflow on {family}",
                "page_family": family,
                "representative_url": tc.get("url", ""),
                "description": "Observed via generic form submission coverage.",
                "observed": True,
                "tested": False,
                "test_sources": [],
                "test_results": [],
                "evidence_urls": [],
            })
            row["tested"] = True
            row["test_sources"].append(tc.get("source", "rule_engine"))
            row["test_results"].append(tc.get("result", "unknown"))
            if tc.get("url"):
                row["evidence_urls"].append(tc["url"])
            for existing in rows.values():
                if existing["page_family"] == family:
                    existing["tested"] = True
                    existing["test_sources"].append(tc.get("source", "rule_engine"))
                    existing["test_results"].append(tc.get("result", "unknown"))
                    if tc.get("url"):
                        existing["evidence_urls"].append(tc["url"])

        for tc in self._logic_test_cases:
            family = tc.get("page_family") or _page_family(tc.get("evidence_url", "") or tc.get("target_url", ""))
            feature_id = f"logic:{family}:{tc.get('task_id')}"
            row = rows.setdefault(feature_id, {
                "feature_id": feature_id,
                "feature": tc.get("description") or f"Interactive workflow on {family}",
                "page_family": family,
                "representative_url": tc.get("target_url", ""),
                "description": tc.get("reasoning", ""),
                "observed": True,
                "tested": False,
                "test_sources": [],
                "test_results": [],
                "evidence_urls": [],
            })
            row["tested"] = True
            row["test_sources"].append(tc.get("source", "pre_deep_logic"))
            row["test_results"].append(tc.get("result", "unknown"))
            if tc.get("evidence_url"):
                row["evidence_urls"].append(tc["evidence_url"])
            for existing in rows.values():
                if existing["page_family"] == family:
                    existing["tested"] = True
                    existing["test_sources"].append(tc.get("source", "pre_deep_logic"))
                    existing["test_results"].append(tc.get("result", "unknown"))
                    if tc.get("evidence_url"):
                        existing["evidence_urls"].append(tc["evidence_url"])

        final_rows = []
        for row in rows.values():
            row["test_sources"] = sorted({s for s in row["test_sources"] if s})
            row["test_results"] = sorted({r for r in row["test_results"] if r})
            row["evidence_urls"] = sorted({u for u in row["evidence_urls"] if u})
            final_rows.append(row)

        final_rows.sort(key=lambda r: (not r["tested"], r["page_family"], r["feature"]))
        return final_rows

    def save_feature_coverage_matrix_json(self, path: str) -> None:
        """Save the discovered and tested functionality catalog to JSON."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        rows = self._build_feature_coverage_rows()
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"total": len(rows), "rows": rows}, f, indent=2, ensure_ascii=False)
        _log("DataRecorder", f"Saved feature coverage matrix JSON to {path}")

    def save_feature_coverage_matrix(self, path: str) -> None:
        """Save a human-readable feature coverage matrix."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        rows = self._build_feature_coverage_rows()
        lines = [
            "# Feature Coverage Matrix",
            "",
            f"Generated at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "| Tested | Feature | Page Family | Representative URL | Evidence Sources | Results |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for row in rows:
            tested = "yes" if row["tested"] else "no"
            sources = ", ".join(row["test_sources"]) if row["test_sources"] else "state_map"
            results = ", ".join(row["test_results"]) if row["test_results"] else "observed"
            url = row["representative_url"] or (row["evidence_urls"][0] if row["evidence_urls"] else "")
            lines.append(
                f"| {tested} | {row['feature']} | {row['page_family']} | {url} | {sources} | {results} |"
            )
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        _log("DataRecorder", f"Saved feature coverage matrix to {path}")

    def save_all(self, results_dir: str) -> None:
        """Save all recorded data to the results directory."""
        logs_dir = os.path.join(results_dir, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        self.save_form_test_cases(os.path.join(logs_dir, "form_test_cases.json"))
        self.save_logic_test_cases(os.path.join(logs_dir, "logic_test_cases.json"))
        self.save_feature_coverage_matrix_json(os.path.join(logs_dir, "feature_coverage_matrix.json"))
        self.save_feature_coverage_matrix(os.path.join(logs_dir, "feature_coverage_matrix.md"))
        self.save_rca_insights(os.path.join(logs_dir, "rca_insights.md"))
