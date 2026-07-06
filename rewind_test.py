#!/usr/bin/env python3
"""Build and optionally execute small rewind tests from an AI Guide run.

The tool reads a run's logs, extracts grounded targeted-task actions and
verified-probe clicks, and writes a deterministic replay plan. With --execute it
uses Playwright against an already-running AUT to replay the plan and measure
coverage deltas from the AUT coverage endpoint.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse
from urllib.request import urlopen


AUT_BASE_URLS = {
    "timeoff": "http://localhost:3001",
    "nodebb": "http://localhost:4567",
    "petclinic": "http://localhost:8080",
    "keystonejs": "http://localhost:3002",
    "faveo": "http://localhost:3003",
    "mern": "http://localhost:3004",
    "phpmyadmin": "http://localhost:3100",
}


def _load_json(path: Path, default: Any) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _logs_dir(run_dir: Path) -> Path:
    return run_dir if run_dir.name == "logs" else run_dir / "logs"


def infer_aut_name(run_dir: Path) -> str:
    text = " ".join(part.lower() for part in run_dir.parts)
    for aut in AUT_BASE_URLS:
        if aut in text:
            return aut
    return "unknown"


def default_base_url(run_dir: Path) -> str:
    aut = infer_aut_name(run_dir)
    return AUT_BASE_URLS.get(aut, "http://localhost:3000")


def _coverage_rates_from_istanbul(payload: Dict[str, Any]) -> Dict[str, float]:
    line_values: List[Any] = []
    branch_values: List[Any] = []
    for filename in sorted((payload or {}).keys()):
        file_cov = payload.get(filename) or {}
        if not isinstance(file_cov, dict):
            continue
        statements = file_cov.get("s") or {}
        if isinstance(statements, dict):
            for key in sorted(statements.keys(), key=lambda item: int(item) if str(item).isdigit() else str(item)):
                line_values.append(statements.get(key))
        branches = file_cov.get("b") or {}
        if isinstance(branches, dict):
            for key in sorted(branches.keys(), key=lambda item: int(item) if str(item).isdigit() else str(item)):
                branch_values.extend(_flatten(branches.get(key)))

    def rate(values: List[Any]) -> float:
        if not values:
            return 0.0
        covered = 0
        for value in values:
            try:
                covered += 1 if int(value) != 0 else 0
            except Exception:
                pass
        return round((covered / len(values)) * 100.0, 3)

    return {"line": rate(line_values), "branch": rate(branch_values)}


def _flatten(value: Any) -> List[Any]:
    if isinstance(value, list):
        result: List[Any] = []
        for item in value:
            result.extend(_flatten(item))
        return result
    return [value]


def fetch_coverage(base_url: str, *, timeout: float = 2.0) -> Dict[str, float]:
    with urlopen(base_url.rstrip("/") + "/coverage/object", timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return _coverage_rates_from_istanbul(payload)


def reset_coverage(base_url: str, *, timeout: float = 2.0) -> None:
    try:
        with urlopen(base_url.rstrip("/") + "/coverage/reset", timeout=timeout) as response:
            response.read()
    except Exception:
        return


def _normalize_action(action: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    action_type = str(action.get("type") or action.get("action_name") or "").strip().lower()
    if action_type == "type":
        action_type = "fill"
    if action_type not in {"click", "fill", "select", "navigate"}:
        return None
    target = str(action.get("target") or action.get("selector") or action.get("target_url") or action.get("url") or "").strip()
    if not target:
        return None
    item = {
        "type": action_type,
        "target": target,
        "value": str(action.get("value") or action.get("input_text") or ""),
    }
    if action.get("observer_id"):
        item["observer_id"] = str(action.get("observer_id"))
    if action.get("target_description"):
        item["target_description"] = str(action.get("target_description"))
    return item


def _logic_test_entries(logs: Path, *, include_unproductive: bool) -> List[Dict[str, Any]]:
    payload = _load_json(logs / "logic_test_cases.json", {})
    entries = payload.get("test_cases") if isinstance(payload, dict) else []
    replays: List[Dict[str, Any]] = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        result = str(entry.get("result") or "")
        productive = result in {"success", "coverage_gain", "meaningful_change"} or (
            float(entry.get("line_delta", 0.0) or 0.0) > 0.0
            or float(entry.get("branch_delta", 0.0) or 0.0) > 0.0
        )
        if not productive and not include_unproductive:
            continue
        grounded = ((entry.get("metadata") or {}).get("grounded_actions") or [])
        actions = [_normalize_action(action) for action in grounded if isinstance(action, dict)]
        actions = [action for action in actions if action]
        if not actions:
            actions = [_normalize_action(action) for action in (entry.get("actions") or []) if isinstance(action, dict)]
            actions = [action for action in actions if action]
        if not actions:
            continue
        replays.append({
            "id": f"logic:{entry.get('task_id', len(replays) + 1)}",
            "source": "logic_test_cases",
            "start_url": entry.get("target_url") or entry.get("evidence_url") or "",
            "description": entry.get("description", ""),
            "expected": {
                "result": result,
                "line_delta": float(entry.get("line_delta", 0.0) or 0.0),
                "branch_delta": float(entry.get("branch_delta", 0.0) or 0.0),
            },
            "actions": actions,
        })
    return replays


def _verified_probe_entries(logs: Path, *, include_unproductive: bool) -> List[Dict[str, Any]]:
    reports = _load_json(logs / "verified_probe_reports.json", [])
    replays: List[Dict[str, Any]] = []
    for report in reports or []:
        if not isinstance(report, dict):
            continue
        candidate = report.get("candidate") or {}
        if not isinstance(candidate, dict):
            continue
        micro = report.get("micro_deep_delta") or {}
        gain = float(micro.get("line", 0.0) or 0.0) + float(micro.get("branch", 0.0) or 0.0)
        productive = bool(report.get("verified")) and (gain > 0.0 or bool(report.get("useful_scout")))
        if not productive and not include_unproductive:
            continue
        action = _normalize_action({
            "type": candidate.get("action_name") or "click",
            "selector": candidate.get("selector"),
        })
        if not action:
            continue
        replays.append({
            "id": f"probe:{report.get('call', len(replays) + 1)}",
            "source": "verified_probe_reports",
            "start_url": report.get("url") or candidate.get("url") or "",
            "description": str(candidate.get("label") or candidate.get("kind") or "verified probe"),
            "expected": {
                "verified": bool(report.get("verified")),
                "micro_gain": round(gain, 3),
                "line_delta": float(micro.get("line", 0.0) or 0.0),
                "branch_delta": float(micro.get("branch", 0.0) or 0.0),
            },
            "actions": [action],
        })
    return replays


def build_rewind_plan(
    run_dir: Path,
    *,
    base_url: Optional[str] = None,
    source: str = "all",
    include_unproductive: bool = False,
) -> Dict[str, Any]:
    logs = _logs_dir(run_dir)
    entries: List[Dict[str, Any]] = []
    if source in {"all", "logic"}:
        entries.extend(_logic_test_entries(logs, include_unproductive=include_unproductive))
    if source in {"all", "probe"}:
        entries.extend(_verified_probe_entries(logs, include_unproductive=include_unproductive))

    base = (base_url or default_base_url(run_dir)).rstrip("/")
    for entry in entries:
        if not entry.get("start_url"):
            entry["start_url"] = base
    return {
        "run_dir": str(run_dir),
        "logs_dir": str(logs),
        "aut": infer_aut_name(run_dir),
        "base_url": base,
        "source": source,
        "include_unproductive": include_unproductive,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(entries),
        "replays": entries,
    }


def execute_rewind_plan(
    plan: Dict[str, Any],
    *,
    headed: bool = False,
    reset_before_each: bool = False,
    wait_ms: int = 500,
) -> Dict[str, Any]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover - depends on optional runtime dependency
        raise SystemExit(f"Playwright is required for --execute: {exc}") from exc

    base_url = str(plan.get("base_url") or "").rstrip("/")
    results: List[Dict[str, Any]] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not headed)
        page = browser.new_page()
        for replay in plan.get("replays") or []:
            if reset_before_each and base_url:
                reset_coverage(base_url)
            before = fetch_coverage(base_url) if base_url else {"line": 0.0, "branch": 0.0}
            error = ""
            actions_done = 0
            try:
                page.goto(str(replay.get("start_url") or base_url), wait_until="domcontentloaded", timeout=30_000)
                for action in replay.get("actions") or []:
                    action_type = action.get("type")
                    target = str(action.get("target") or "")
                    if action_type == "navigate":
                        page.goto(target if target.startswith("http") else base_url + "/" + target.lstrip("/"), wait_until="domcontentloaded", timeout=30_000)
                    elif action_type == "fill":
                        page.locator(target).first.fill(str(action.get("value") or "test"))
                    elif action_type == "select":
                        page.locator(target).first.select_option(str(action.get("value") or ""))
                    else:
                        page.locator(target).first.click(timeout=10_000)
                    actions_done += 1
                    page.wait_for_timeout(max(0, wait_ms))
            except Exception as exc:
                error = str(exc)
            after = fetch_coverage(base_url) if base_url else {"line": 0.0, "branch": 0.0}
            results.append({
                "id": replay.get("id"),
                "source": replay.get("source"),
                "start_url": replay.get("start_url"),
                "actions_done": actions_done,
                "line_before": before["line"],
                "branch_before": before["branch"],
                "line_after": after["line"],
                "branch_after": after["branch"],
                "line_delta": round(after["line"] - before["line"], 3),
                "branch_delta": round(after["branch"] - before["branch"], 3),
                "error": error,
            })
        browser.close()
    return {
        "base_url": base_url,
        "executed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(results),
        "results": results,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build or execute replayable rewind tests from AI Guide logs.")
    parser.add_argument("run_dir", type=Path, help="Run directory or its logs directory.")
    parser.add_argument("--base-url", default=None, help="AUT base URL. Defaults from run path AUT name.")
    parser.add_argument("--source", choices=["all", "logic", "probe"], default="all")
    parser.add_argument("--include-unproductive", action="store_true", help="Include no-effect/failed entries too.")
    parser.add_argument("--output", type=Path, default=None, help="Where to write rewind_plan.json.")
    parser.add_argument("--execute", action="store_true", help="Replay the generated plan against a running AUT.")
    parser.add_argument("--headed", action="store_true", help="Show browser while executing.")
    parser.add_argument("--reset-before-each", action="store_true", help="Call /coverage/reset before every replay entry.")
    parser.add_argument("--wait-ms", type=int, default=500, help="Delay after each action during execution.")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    plan = build_rewind_plan(
        args.run_dir,
        base_url=args.base_url,
        source=args.source,
        include_unproductive=args.include_unproductive,
    )
    output = args.output or (_logs_dir(args.run_dir) / "rewind_plan.json")
    _write_json(output, plan)
    print(f"[rewind] wrote {plan['count']} replay(s) to {output}")
    if not args.execute:
        return 0
    report = execute_rewind_plan(
        plan,
        headed=args.headed,
        reset_before_each=args.reset_before_each,
        wait_ms=args.wait_ms,
    )
    report_path = output.with_name("rewind_report.json")
    _write_json(report_path, report)
    print(f"[rewind] executed {report['count']} replay(s); report={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
