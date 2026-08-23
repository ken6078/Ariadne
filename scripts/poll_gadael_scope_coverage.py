#!/usr/bin/env python
"""Poll gadael's Istanbul endpoint and log a per-scope coverage timeline.

`coverage_history.json` only records the full-app line percentage, so a run
cannot answer "does the server-source scope still gain after 60 minutes?".
This samples /coverage/object directly and writes both scopes to a JSONL.

The scope arithmetic is imported from the agent's own collector, so the numbers
are computed exactly the way the final coverage.json computes them.

    python scripts/poll_gadael_scope_coverage.py --out logs/scope_timeline.jsonl

Stops on SIGINT/SIGTERM, or after --max-minutes.
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent_framework.line_branch_coverage import (  # noqa: E402
    normalize_istanbul_payload,
    payload_scope_counts,
)

# gadael keys client (AngularJS) files as "js/<name>.js" and server files
# relative to /app, so "^js/" splits the two scopes. Matches the AUTS registry
# entry `coverage_server_source_exclude`.
CLIENT_KEY_PATTERN = r"^js/"

_stop = False


def _handle(signum, frame):  # noqa: ARG001
    global _stop
    _stop = True


def fetch(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sample(url: str, timeout: float) -> dict | None:
    try:
        payload = normalize_istanbul_payload(fetch(url, timeout))
    except Exception as exc:
        return {"error": f"{exc.__class__.__name__}: {exc}"}
    if not payload:
        return {"error": "empty payload"}

    full = payload_scope_counts(payload, exclude_pattern=None)
    server = payload_scope_counts(payload, exclude_pattern=CLIENT_KEY_PATTERN)
    if not full or not full.get("total_lines"):
        return {"error": "no line totals"}

    def pct(c: dict, key_c: str, key_t: str) -> float:
        return round(100.0 * c.get(key_c, 0) / c[key_t], 2) if c.get(key_t) else 0.0

    return {
        "files": len(payload),
        "full_line_pct": pct(full, "covered_lines", "total_lines"),
        "full_branch_pct": pct(full, "covered_branches", "total_branches"),
        "full_covered_lines": full.get("covered_lines", 0),
        "full_total_lines": full.get("total_lines", 0),
        "server_line_pct": pct(server, "covered_lines", "total_lines"),
        "server_branch_pct": pct(server, "covered_branches", "total_branches"),
        "server_covered_lines": server.get("covered_lines", 0),
        "server_total_lines": server.get("total_lines", 0),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default="http://localhost:3206/coverage/object")
    ap.add_argument("--out", required=True, help="JSONL output path")
    ap.add_argument("--interval", type=float, default=120.0, help="seconds between samples")
    ap.add_argument("--max-minutes", type=float, default=200.0)
    ap.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout seconds")
    args = ap.parse_args()

    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    n = 0

    # Wait for the endpoint to come up rather than recording errors for the
    # container's whole build/boot window.
    while not _stop and time.time() - started < args.max_minutes * 60:
        probe = sample(args.url, args.timeout)
        if probe and "error" not in probe:
            break
        time.sleep(5)

    while not _stop:
        elapsed = time.time() - started
        if elapsed > args.max_minutes * 60:
            break
        row = {"n": n, "elapsed_s": round(elapsed, 1), "wall": time.strftime("%H:%M:%S")}
        row.update(sample(args.url, args.timeout) or {"error": "no sample"})
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        if "error" not in row:
            print(
                f"[{row['wall']}] {elapsed/60:6.1f}min  "
                f"full={row['full_line_pct']:6.2f}%  server={row['server_line_pct']:6.2f}% "
                f"({row['server_covered_lines']}/{row['server_total_lines']})",
                flush=True,
            )
        else:
            print(f"[{row['wall']}] {elapsed/60:6.1f}min  {row['error']}", flush=True)
        n += 1

        deadline = time.time() + args.interval
        while not _stop and time.time() < deadline:
            time.sleep(1)

    print(f"poller stopped after {n} samples -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
