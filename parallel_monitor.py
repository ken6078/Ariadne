from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable


RefreshAliases = Callable[[Path], None]


def load_json(path: Path) -> dict[str, Any] | list[Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def resolve_latest_dir(results_root: Path, refresh_aliases: RefreshAliases, aut: str) -> Path | None:
    refresh_aliases(results_root)
    alias = results_root / f"latest_{aut}"
    if alias.exists():
        try:
            return alias.resolve()
        except OSError:
            return alias
    return None


def resolve_run_dir(
    results_root: Path,
    refresh_aliases: RefreshAliases,
    aut: str,
    run_started_at: float | None = None,
) -> Path | None:
    latest_dir = resolve_latest_dir(results_root, refresh_aliases, aut)
    if latest_dir and run_started_at is not None:
        status = load_json(latest_dir / "logs" / "agent_status.json")
        status_started = None
        if isinstance(status, dict):
            status_started = status.get("started_at_epoch")
        if isinstance(status_started, (int, float)) and status_started >= (run_started_at - 5):
            return latest_dir

    aut_roots = [path for path in results_root.glob(f"*/{aut}") if path.is_dir()]
    recent_runs: list[Path] = []
    for aut_root in aut_roots:
        recent_runs.extend(path for path in aut_root.iterdir() if path.is_dir())
    recent_runs.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    for candidate in recent_runs:
        if run_started_at is None:
            return candidate
        if candidate.stat().st_mtime >= (run_started_at - 5):
            return candidate

    if run_started_at is not None:
        return None
    return latest_dir


def format_duration(seconds: float | int | None) -> str:
    if seconds is None:
        return "-"
    total = int(seconds)
    minutes, sec = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{sec:02d}"


def render_row(columns: list[tuple[str, int]]) -> str:
    return " ".join(str(value)[:width].ljust(width) for value, width in columns)


def collect_snapshot(
    aut: str,
    proc: subprocess.Popen[str],
    previous_cov: dict[str, tuple[float, float]],
    *,
    results_root: Path,
    refresh_aliases: RefreshAliases,
    run_started_at: float | None = None,
    cov_key: str | None = None,
) -> dict[str, Any]:
    latest_dir = resolve_run_dir(
        results_root,
        refresh_aliases,
        aut,
        run_started_at=run_started_at,
    )
    status = None
    history = None
    if latest_dir:
        status = load_json(latest_dir / "logs" / "agent_status.json")
        history = load_json(latest_dir / "logs" / "coverage_history.json")
        coverage_payload = load_json(latest_dir / "logs" / "coverage.json")
    else:
        coverage_payload = None
    if not isinstance(status, dict):
        status = {}

    line_pct = branch_pct = None
    line_delta = branch_delta = None
    trust_tier = "-"
    covered_lines = total_lines = None
    covered_branches = total_branches = None
    coverage_key = str(cov_key or aut)
    if status.get("coverage"):
        line_pct = float(status["coverage"].get("line_pct", 0.0))
        branch_pct = float(status["coverage"].get("branch_pct", 0.0))
        prev_line, prev_branch = previous_cov.get(coverage_key, (line_pct, branch_pct))
        line_delta = line_pct - prev_line
        branch_delta = branch_pct - prev_branch
        previous_cov[coverage_key] = (line_pct, branch_pct)
    if isinstance(coverage_payload, dict):
        summary = coverage_payload.get("summary") or {}
        if isinstance(summary, dict):
            trust = summary.get("coverage_trust") or coverage_payload.get("coverage_trust") or {}
            if isinstance(trust, dict):
                trust_tier = str(trust.get("tier") or "-")
                covered_lines = trust.get("covered_lines")
                total_lines = trust.get("total_lines")
                covered_branches = trust.get("covered_branches")
                total_branches = trust.get("total_branches")

    return {
        "aut": aut,
        "pid": proc.pid,
        "exit_code": proc.poll(),
        "results_dir": str(latest_dir) if latest_dir else "",
        "run_name": latest_dir.name if latest_dir else "",
        "status": status,
        "history_points": len(history) if isinstance(history, list) else 0,
        "line_pct": line_pct,
        "branch_pct": branch_pct,
        "line_delta": line_delta,
        "branch_delta": branch_delta,
        "trust_tier": trust_tier,
        "covered_lines": covered_lines,
        "total_lines": total_lines,
        "covered_branches": covered_branches,
        "total_branches": total_branches,
    }


def print_dashboard(group_id: str, started_at: float, snapshots: list[dict[str, Any]]) -> None:
    if sys.stdout.isatty():
        print("\033[2J\033[H", end="")
    print(f"Parallel Launcher | group={group_id} | elapsed={format_duration(time.time() - started_at)}")
    print("RUN LABEL                PID    EXIT STEP  ELAPSED  REMAIN   LINE   BRANCH  TRUST dLINE  dBR   STALL PAGES STATE PHASE  STAGE                 TERM")
    print("-" * 159)
    for snap in snapshots:
        status = snap["status"]
        term = status.get("termination_reason") or "-"
        trust_tier = str(snap.get("trust_tier") or "-")
        trust_short = {
            "comparable": "COMP",
            "partial": "PART",
            "experimental": "EXPR",
            "unavailable": "NONE",
        }.get(trust_tier, trust_tier[:4].upper() if trust_tier != "-" else "-")
        label = str(snap.get("label") or snap.get("display_name") or snap["aut"])
        row = [
            (label, 24),
            (snap["pid"], 8),
            ("RUN" if snap["exit_code"] is None else snap["exit_code"], 4),
            (status.get("step", "-"), 5),
            (status.get("elapsed", "-"), 8),
            (status.get("remaining", "-"), 8),
            (f"{snap['line_pct']:.2f}" if snap["line_pct"] is not None else "-", 6),
            (f"{snap['branch_pct']:.2f}" if snap["branch_pct"] is not None else "-", 7),
            (trust_short, 5),
            (f"{snap['line_delta']:+.2f}" if snap["line_delta"] is not None else "-", 6),
            (f"{snap['branch_delta']:+.2f}" if snap["branch_delta"] is not None else "-", 5),
            (status.get("stall", "-"), 5),
            (status.get("pages", "-"), 5),
            (status.get("raw_states", "-"), 5),
            (status.get("phase", "-"), 6),
            (status.get("stage", "-"), 20),
            (term, 14),
        ]
        print(render_row(row))
    print()
    for snap in snapshots:
        result_dir = snap["results_dir"] or "-"
        label = str(snap.get("label") or snap.get("display_name") or snap["aut"])
        print(f"{label}: result={result_dir} history={snap['history_points']}")


def write_snapshot_log(path: Path, snapshots: list[dict[str, Any]]) -> None:
    payload = {
        "timestamp": time.time(),
        "auts": snapshots,
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=True) + "\n")


def finalize_summary(group_dir: Path, snapshots: list[dict[str, Any]]) -> None:
    summary = {}
    for snap in snapshots:
        key = str(snap.get("run_key") or snap["aut"])
        summary[key] = {
            "aut": snap["aut"],
            "label": snap.get("label") or snap.get("display_name") or snap["aut"],
            "profile": snap.get("profile"),
            "repeat_index": snap.get("repeat_index"),
            "repeat_total": snap.get("repeat_total"),
            "pid": snap["pid"],
            "exit_code": snap["exit_code"],
            "results_dir": snap["results_dir"],
            "status": snap["status"],
            "history_points": snap["history_points"],
            "trust_tier": snap.get("trust_tier", "-"),
            "line_pct": snap.get("line_pct"),
            "branch_pct": snap.get("branch_pct"),
            "line_delta": snap.get("line_delta"),
            "branch_delta": snap.get("branch_delta"),
            "covered_lines": snap.get("covered_lines"),
            "total_lines": snap.get("total_lines"),
            "covered_branches": snap.get("covered_branches"),
            "total_branches": snap.get("total_branches"),
        }
    (group_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=True), encoding="utf-8")
