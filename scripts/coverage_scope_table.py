#!/usr/bin/env python3
"""Coverage under three scopes, so the six AUTs are counted the same way.

full            everything the instrumentation reports
server-source   drop code delivered to the browser, matching the scope TEMAC
                reports for gadael (its `^js/` exclusion) applied to every AUT
reachable       server-source, minus code with no entry point from the UI at all

The `reachable` exclusions are only the two that were checked against the runs
rather than assumed:

  parabank  com/parasoft/bookstore, bookstore2 — a SOAP demo bundled in the same
            WAR. Across three rounds the agent explored 855 states and not one
            URL contained "bookstore".
  4gaboards db/migrations/, utils/migrations.js — knex migrations run at
            container start, before the agent connects. Exactly 0/588 in all
            three rounds.

Anything merely hard to reach stays in: gadael's manager queue is empty because
our own bootstrap sets require_approval=False, and export endpoints are reachable
by clicking. Those are agent-coverage gaps, not scope errors.
"""
from __future__ import annotations

import glob
import json
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agent_framework.line_branch_coverage import (  # noqa: E402
    _file_excluded, _stable_key, flatten_istanbul_values,
    looks_like_istanbul_file_coverage,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (aut, launcher group letter, is-browser-code, has-no-ui-entry)
AUTS = [
    ("realworld", "a",
     lambda k: "/realworld/src/" in k,
     lambda k: False),
    ("timeoff", "t",
     lambda k: "/public/" in k or "/js/" in k,
     lambda k: False),
    ("gadael", "g",
     lambda k: k.startswith("js/"),
     lambda k: False),
    ("4gaboards", "a",
     lambda k: k.startswith("/app/client/"),
     lambda k: k.startswith("db/migrations") or k == "utils/migrations.js"),
    ("agilefant", "a",
     lambda k: False,
     lambda k: False),
    ("parabank", "a",
     lambda k: False,
     lambda k: "/bookstore/" in k or "/bookstore2/" in k),
]
BASELINE = {"realworld": 84.31, "timeoff": 64.95, "gadael": 43.82,
            "4gaboards": 41.84, "agilefant": 39.50, "parabank": 39.82}


def per_file(run_dir: str):
    """{path: (total, covered)} for one run, from the run's MERGED coverage.

    The raw payload is only the final snapshot. For a SPA whose counters live in
    the browser, a page reload throws earlier hits away — realworld's snapshot
    reads 75.59% where the run actually reached 86.10%. The merged truth is
    coverage.json's `code_coverage.line_vector`, a flat bool vector laid out in
    exactly the order istanbul_payload_to_snapshot walks the payload, so walking
    the payload the same way splits that vector back up per file.
    """
    raw = os.path.join(run_dir, "coverage_raw_istanbul.json")
    if not os.path.exists(raw):
        return None
    try:
        payload = json.load(open(raw))
    except Exception:
        return None                       # truncated payload (disk-full round)
    cov = json.load(open(os.path.join(run_dir, "coverage.json")))
    vec = cov["code_coverage"]["line_vector"]

    out, i = {}, 0
    for fname in sorted(payload):
        fc = payload.get(fname) or {}
        if not isinstance(fc, dict) or not looks_like_istanbul_file_coverage(fc):
            continue
        if _file_excluded(fname, fc, None):
            continue
        sd = fc.get("s") or {}
        n = 0
        for k in sorted(sd, key=_stable_key):
            v = sd.get(k)
            n += len(flatten_istanbul_values(v)) if isinstance(v, list) else 1
        if n:
            out[fname] = (n, sum(1 for x in vec[i:i + n] if x))
        i += n
    if i != len(vec):                     # layout drifted; refuse to guess
        return None
    return out


def rate(files, drop) -> tuple[float, int, int]:
    tot = cov = 0
    for k, (t, c) in files.items():
        if drop(k):
            continue
        tot += t
        cov += c
    return (100 * cov / tot if tot else 0.0), cov, tot


def main() -> int:
    hdr = (f"{'AUT':<11}{'full':>18}{'server-source':>20}{'reachable':>20}"
           f"{'baseline(full)':>16}")
    print(hdr)
    print("-" * len(hdr))
    rows, avgs = [], {"full": [], "srv": [], "reach": []}
    for aut, g, is_browser, no_ui in AUTS:
        vals = {"full": [], "srv": [], "reach": []}
        scope_n = {}
        for r in (1, 2, 3):
            hits = glob.glob(os.path.join(BASE, f"output_runs/n4r{r}{g}_run*_{aut}_*"))
            if not hits:
                continue
            files = per_file(sorted(hits)[0])
            if not files:
                continue
            f_, _, ft = rate(files, lambda k: False)
            s_, _, stt = rate(files, is_browser)
            r_, _, rt = rate(files, lambda k: is_browser(k) or no_ui(k))
            vals["full"].append(f_)
            vals["srv"].append(s_)
            vals["reach"].append(r_)
            scope_n = {"full": ft, "srv": stt, "reach": rt}
        if not vals["full"]:
            continue
        m = {k: st.mean(v) for k, v in vals.items()}
        for k in avgs:
            avgs[k].append(m[k])
        rows.append((aut, m, scope_n, len(vals["full"])))
        print(f"{aut:<11}"
              f"{m['full']:>10.2f} ({scope_n['full']:>5})"
              f"{m['srv']:>13.2f} ({scope_n['srv']:>5})"
              f"{m['reach']:>13.2f} ({scope_n['reach']:>5})"
              f"{BASELINE[aut]:>16.2f}")
    print("-" * len(hdr))
    bavg = st.mean([BASELINE[a] for a, *_ in rows])
    print(f"{'平均':<10}{st.mean(avgs['full']):>11.2f}        "
          f"{st.mean(avgs['srv']):>13.2f}        "
          f"{st.mean(avgs['reach']):>13.2f}{bavg:>16.2f}")

    print("\n括號內 = 該 scope 的語句總數（分母）。")
    print("⚠ baseline 只有 full scope 的數字，且沒有留下 raw payload，無法用另兩個 scope")
    print("  重算，所以「換 scope 後贏 baseline 多少」這種比較做不出來 —— 只有 full 欄")
    print("  能跟 baseline 直接對照。scoped 欄位的用途是：把六個 AUT 放在同一把尺上互比。")
    for aut, m, n, k in rows:
        if k < 3:
            print(f"  ⚠ {aut} 只有 {k} 輪有效（其餘 raw payload 損毀）")

    print("\n各 scope 排除掉的語句數：")
    print(f"  {'AUT':<11}{'瀏覽器端':>10}{'無UI入口':>10}{'留下':>8}")
    for aut, m, n, _ in rows:
        print(f"  {aut:<11}{n['full'] - n['srv']:>10}{n['srv'] - n['reach']:>10}{n['reach']:>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
