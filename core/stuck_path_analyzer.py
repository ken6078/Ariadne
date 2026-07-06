"""Stuck Path Analyzer — detect, record, LLM-analyse and report problematic paths.

When an action step exceeds the time budget (default 10s) or the 3-state machine
reaches ABANDON, the stuck context is captured here.  At the end of the run the
analyzer:
1. Sends each stuck record to the LLM for root-cause diagnosis
2. Writes a human-readable Markdown report into the results logs/ directory
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.logging import _log


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class StuckRecord:
    """One instance of the agent getting stuck."""
    step: int
    url: str
    page_title: str = ""
    trigger: str = ""            # "TIMEOUT" | "ABANDON" | "DEAD_END" | "FORM_RETRY_EXCEEDED"
    elapsed_s: float = 0.0       # how long the stuck step took
    recent_actions: List[str] = field(default_factory=list)
    form_fields: List[str] = field(default_factory=list)       # field selectors on the page
    error_messages: List[str] = field(default_factory=list)     # visible errors at stuck time
    rule_failures: List[Dict[str, Any]] = field(default_factory=list)  # from SM rule log
    llm_attempts: int = 0        # how many LLM diagnoses were tried
    state_hash: str = ""
    timestamp: float = field(default_factory=time.time)
    # Filled by LLM analysis
    llm_diagnosis: str = ""
    llm_suggestions: List[str] = field(default_factory=list)
    llm_root_cause: str = ""


class StuckPathAnalyzer:
    """Collects stuck-path records and generates an LLM-analyzed report."""

    def __init__(self) -> None:
        self.records: List[StuckRecord] = []
        self._llm_backend = None
        self._llm_initialized = False

    def _ensure_llm(self) -> bool:
        """Lazy-init LLM backend (reuses the same env vars as the main LLM service)."""
        if self._llm_initialized:
            return self._llm_backend is not None
        self._llm_initialized = True
        try:
            from core.llm_service import _build_backend
            self._llm_backend = _build_backend()
            return True
        except Exception as e:
            _log("StuckAnalyzer", f"LLM backend unavailable: {e}")
            return False

    def record(self, rec: StuckRecord) -> None:
        """Add a stuck record."""
        self.records.append(rec)
        _log("StuckAnalyzer",
             f"Recorded stuck path #{len(self.records)}: "
             f"step={rec.step} trigger={rec.trigger} url={rec.url[:80]}")

    def analyze_record(self, rec: StuckRecord) -> None:
        """Send a single stuck record to LLM for diagnosis."""
        if not self._ensure_llm():
            rec.llm_diagnosis = "(LLM unavailable)"
            return

        system = (
            "You are a web test automation diagnostic expert. "
            "Analyse why the automated agent got stuck on a web page and could not make progress. "
            "Identify the root cause and suggest what the agent should do differently.\n\n"
            "Reply with ONLY a JSON object:\n"
            "{\n"
            '  "root_cause": "one-sentence root cause",\n'
            '  "diagnosis": "detailed explanation (2-3 sentences)",\n'
            '  "suggestions": ["suggestion 1", "suggestion 2", ...],\n'
            '  "category": "FORM_VALIDATION|NAVIGATION_LOOP|AUTH_REQUIRED|DYNAMIC_CONTENT|TIMEOUT|MISSING_DATA|OTHER"\n'
            "}"
        )

        user_parts = [
            f"URL: {rec.url}",
            f"Page title: {rec.page_title}" if rec.page_title else "",
            f"Trigger: {rec.trigger}",
            f"Time spent: {rec.elapsed_s:.1f}s",
            f"LLM attempts tried: {rec.llm_attempts}",
        ]

        if rec.form_fields:
            user_parts.append(f"Form fields on page: {', '.join(rec.form_fields[:20])}")

        if rec.error_messages:
            user_parts.append("Error messages:")
            for em in rec.error_messages[:10]:
                user_parts.append(f"  - {em[:200]}")

        if rec.recent_actions:
            user_parts.append("Recent actions before stuck:")
            for ra in rec.recent_actions[-10:]:
                user_parts.append(f"  - {ra[:150]}")

        if rec.rule_failures:
            user_parts.append("Rule engine failures:")
            for rf in rec.rule_failures[-5:]:
                user_parts.append(f"  - step={rf.get('step')}: {rf.get('action', '')[:100]} | errors={rf.get('errors', [])}")

        user = "\n".join(p for p in user_parts if p)

        try:
            raw = self._llm_backend.chat(system, user, temperature=0.3, max_tokens=512)
            from core.llm_service import _extract_json
            data = _extract_json(raw)
            rec.llm_root_cause = data.get("root_cause", "")
            rec.llm_diagnosis = data.get("diagnosis", "")
            rec.llm_suggestions = data.get("suggestions", [])
            _log("StuckAnalyzer",
                 f"LLM diagnosis for step {rec.step}: {rec.llm_root_cause[:80]}")
        except Exception as e:
            rec.llm_diagnosis = f"(LLM analysis failed: {e})"
            _log("StuckAnalyzer", f"LLM analysis failed for step {rec.step}: {e}")

    def analyze_all(self) -> None:
        """Run LLM analysis on all unanalyzed records."""
        for rec in self.records:
            if not rec.llm_diagnosis:
                self.analyze_record(rec)

    def generate_report(self, logs_dir: str) -> str:
        """Generate a Markdown report and write to logs_dir/stuck_paths_report.md.

        Returns the report path.
        """
        if not self.records:
            return ""

        # Run LLM analysis on any unanalyzed records
        self.analyze_all()

        lines = [
            "# Stuck Path Analysis Report",
            "",
            f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"Total stuck incidents: {len(self.records)}",
            "",
            "---",
            "",
        ]

        # Summary table
        lines.append("## Summary")
        lines.append("")
        lines.append("| # | Step | Trigger | URL | Time | Root Cause |")
        lines.append("|---|------|---------|-----|------|------------|")
        for i, rec in enumerate(self.records, 1):
            url_short = rec.url.split("//", 1)[-1][:40] if rec.url else "?"
            root_short = (rec.llm_root_cause or "N/A")[:50]
            lines.append(
                f"| {i} | {rec.step} | {rec.trigger} | {url_short} | "
                f"{rec.elapsed_s:.1f}s | {root_short} |"
            )
        lines.append("")

        # Category breakdown
        categories: Dict[str, int] = {}
        for rec in self.records:
            cat = rec.trigger
            categories[cat] = categories.get(cat, 0) + 1
        lines.append("## Breakdown by Trigger")
        lines.append("")
        for cat, count in sorted(categories.items(), key=lambda x: -x[1]):
            lines.append(f"- **{cat}**: {count} incident(s)")
        lines.append("")

        # Detailed records
        lines.append("## Detailed Records")
        lines.append("")
        for i, rec in enumerate(self.records, 1):
            lines.append(f"### #{i} — Step {rec.step} ({rec.trigger})")
            lines.append("")
            lines.append(f"- **URL**: {rec.url}")
            lines.append(f"- **Time spent**: {rec.elapsed_s:.1f}s")
            lines.append(f"- **LLM attempts**: {rec.llm_attempts}")
            lines.append(f"- **State hash**: {rec.state_hash[:12]}")
            lines.append("")

            if rec.error_messages:
                lines.append("**Error messages**:")
                for em in rec.error_messages[:10]:
                    lines.append(f"- {em[:200]}")
                lines.append("")

            if rec.recent_actions:
                lines.append("**Recent actions**:")
                for ra in rec.recent_actions[-8:]:
                    lines.append(f"- {ra[:150]}")
                lines.append("")

            if rec.llm_root_cause:
                lines.append(f"**Root cause**: {rec.llm_root_cause}")
                lines.append("")

            if rec.llm_diagnosis:
                lines.append(f"**Diagnosis**: {rec.llm_diagnosis}")
                lines.append("")

            if rec.llm_suggestions:
                lines.append("**Suggestions**:")
                for s in rec.llm_suggestions:
                    lines.append(f"1. {s}")
                lines.append("")

            lines.append("---")
            lines.append("")

        report_text = "\n".join(lines)

        # Write report
        report_path = os.path.join(logs_dir, "stuck_paths_report.md")
        os.makedirs(logs_dir, exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(report_text)

        # Also write raw JSON for machine consumption
        json_path = os.path.join(logs_dir, "stuck_paths.json")
        json_records = []
        for rec in self.records:
            json_records.append({
                "step": rec.step,
                "url": rec.url,
                "page_title": rec.page_title,
                "trigger": rec.trigger,
                "elapsed_s": round(rec.elapsed_s, 2),
                "recent_actions": rec.recent_actions[-10:],
                "form_fields": rec.form_fields[:20],
                "error_messages": rec.error_messages[:10],
                "llm_attempts": rec.llm_attempts,
                "state_hash": rec.state_hash,
                "llm_root_cause": rec.llm_root_cause,
                "llm_diagnosis": rec.llm_diagnosis,
                "llm_suggestions": rec.llm_suggestions,
            })
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(json_records, f, indent=2, ensure_ascii=False)

        _log("StuckAnalyzer",
             f"Report generated: {report_path} ({len(self.records)} records)")

        return report_path
