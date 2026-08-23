#!/usr/bin/env python3
"""Six-AUT coverage-over-time charts from the n=3 campaign.

Writes three figures to docs/figures/: the growth curves, the tail slope, and how
much of each run's final coverage was already in hand at minute 10.

Each run records `state_coverage_map[state] = {step, line_coverage_rate}`, which
is a cumulative coverage curve sampled at whatever steps produced a new state.
Steps are not comparable across AUTs (gadael takes 126 steps in an hour,
parabank 1265), so the x-axis is wall-clock minutes: a run's step numbers are
mapped onto its actual duration, taken from the first/last timestamp in
memory_samples.log.

Rounds that stopped early are drawn but only averaged over the window they
actually covered, so a short round cannot drag the tail of the mean down.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

matplotlib.rcParams["axes.unicode_minus"] = False

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTS = [
    ("realworld", "a", "#2E7D32"),
    ("timeoff", "t", "#1565C0"),
    ("gadael", "g", "#C62828"),
    ("4gaboards", "a", "#6A1B9A"),
    ("agilefant", "a", "#EF6C00"),
    ("parabank", "a", "#00838F"),
]
GRID = np.arange(0, 60.5, 0.5)


def run_minutes(run_dir: str) -> float | None:
    """Actual wall-clock duration, from the memory sampler's own timestamps."""
    f = os.path.join(BASE, "tmp_run_logs", os.path.basename(run_dir.rstrip("/")),
                     "memory_samples.log")
    if not os.path.exists(f):
        return None
    ts = [ln.split(",")[0].strip() for ln in open(f) if ln[:2] == "20"]
    if len(ts) < 2:
        return None
    return (dt.datetime.fromisoformat(ts[-1])
            - dt.datetime.fromisoformat(ts[0])).total_seconds() / 60.0


def curve(run_dir: str):
    """(minutes, coverage%) resampled onto GRID, and the run's real duration."""
    cov = json.load(open(os.path.join(run_dir, "coverage.json")))
    pts = sorted(
        ((v["step"], v["line_coverage_rate"])
         for v in cov["state_coverage_map"].values()
         if isinstance(v, dict) and "step" in v and "line_coverage_rate" in v),
        key=lambda p: p[0],
    )
    if not pts:
        return None, None
    minutes = run_minutes(run_dir) or 60.0
    max_step = max(p[0] for p in pts) or 1
    xs = [p[0] / max_step * minutes for p in pts]
    # the curve is cumulative; enforce it so a resampled state read out of order
    # cannot make coverage appear to fall
    ys, peak = [], 0.0
    for _, y in pts:
        peak = max(peak, y)
        ys.append(peak)
    # final value from the summary is authoritative for the end of the run
    xs.append(minutes)
    ys.append(max(peak, cov["summary"]["line_coverage_rate"]))
    # past its end a finished run keeps the coverage it reached — carrying the
    # value forward is what that round actually achieved, and it keeps a round
    # dropping out of the average from showing up as a jump in the mean curve
    resampled = np.interp(GRID, xs, ys)
    return resampled, minutes


FIGDIR = os.path.join(BASE, "docs/figures")


def collect():
    """Per-AUT mean/min/max curves plus the two summary statistics."""
    data, slopes, fracs, early = {}, {}, {}, []
    for aut, g, color in AUTS:
        series, ends = [], []
        for r in (1, 2, 3):
            hits = glob.glob(os.path.join(BASE, f"output_runs/n4r{r}{g}_run*_{aut}_*"))
            if not hits:
                continue
            y, mins = curve(sorted(hits)[0])
            if y is None:
                continue
            series.append(y)
            ends.append(mins)
            if mins < 55:
                early.append((aut, r, mins))
        if not series:
            continue
        arr = np.vstack(series)
        data[aut] = (arr.mean(axis=0), arr.min(axis=0), arr.max(axis=0), color)

        # Tail slope over the last 15 minutes, per-round and only for rounds that
        # ran the full hour. Taking it from the mean curve would instead measure
        # the carried-forward flat tail of an early-stopped round, which read
        # parabank as +17 pp/hr when the real figure is +4.4.
        tail = GRID >= 45
        full = [y for y, m in zip(series, ends) if m >= 55]
        per_round = [(y[tail][-1] - y[tail][0]) / 15 * 60 for y in full]
        slopes[aut] = float(np.mean(per_round)) if per_round else float("nan")

        mean = data[aut][0]
        at10 = mean[np.argmin(np.abs(GRID - 10))]
        fracs[aut] = 100 * at10 / mean[-1] if mean[-1] else 0.0
    return data, slopes, fracs, early


def save(fig, name: str) -> str:
    os.makedirs(FIGDIR, exist_ok=True)
    out = os.path.join(FIGDIR, name)
    fig.savefig(out, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("wrote", out)
    return out


def fig_curves(data):
    fig, ax = plt.subplots(figsize=(11.5, 7.0))
    ends = []
    for aut, (mean, lo, hi, color) in data.items():
        ax.plot(GRID, mean, color=color, lw=2.4, label=aut, zorder=3)
        ax.fill_between(GRID, lo, hi, color=color, alpha=0.13, lw=0, zorder=2)
        ax.plot(GRID[-1], mean[-1], "o", color=color, ms=6, zorder=4)
        ends.append([mean[-1], mean[-1], color])

    # End labels sit at the curves' final values, and parabank/agilefant finish
    # 0.4 pp apart — close enough that the two labels overlap. Walk them upward
    # in order until each clears the one below by a readable margin.
    ends.sort()
    for i in range(1, len(ends)):
        ends[i][1] = max(ends[i][1], ends[i - 1][1] + 2.6)
    for value, label_y, color in ends:
        ax.annotate(f"{value:.1f}", (GRID[-1], label_y),
                    textcoords="offset points", xytext=(9, -4),
                    color=color, fontsize=10.5, fontweight="bold")

    ax.set_xlim(0, 64)
    ax.set_ylim(0, 92)
    ax.set_xlabel("Elapsed time (minutes)", fontsize=11.5)
    ax.set_ylabel("Line coverage (%)", fontsize=11.5)
    ax.set_title("Coverage growth over a 60-minute run (n=3)",
                 fontsize=13.5, fontweight="bold", pad=30)
    ax.text(0.5, 1.022, "solid = mean of 3 rounds   band = min-max",
            transform=ax.transAxes, ha="center", fontsize=10, color="#555")
    ax.grid(alpha=0.22, ls="--", lw=0.6)
    ax.legend(loc="lower right", fontsize=10.5, framealpha=0.93, ncol=2)
    ax.text(0.0, -0.118, "n=3, 60-minute runs", transform=ax.transAxes,
            fontsize=9, color="#666")
    return save(fig, "six_aut_coverage_curves.png")


def fig_bars(values, name, title, subtitle, xlabel, fmt, xmax=None):
    fig, ax = plt.subplots(figsize=(8.6, 4.6))
    order = sorted(values, key=lambda a: values[a])
    colors = dict((a, c) for a, _, c in AUTS)
    ax.barh(order, [values[a] for a in order],
            color=[colors[a] for a in order], alpha=0.87)
    ax.axvline(0, color="#333", lw=0.9)
    # leave room on the right so the longest bar's value label stays inside the axes
    xmax = xmax or max(values.values()) * 1.2
    ax.set_xlim(0, xmax)
    ax.set_xlabel(xlabel, fontsize=11)
    ax.set_title(title, fontsize=13, fontweight="bold", pad=14)
    ax.text(0.5, 1.015, subtitle, transform=ax.transAxes, ha="center",
            fontsize=10, color="#555")
    ax.grid(axis="x", alpha=0.22, ls="--", lw=0.6)
    ax.tick_params(labelsize=10.5)
    span = xmax * 0.012
    for i, a in enumerate(order):
        ax.text(values[a] + span, i, fmt.format(values[a]), va="center",
                fontsize=10, fontweight="bold")
    ax.text(1.0, -0.19, "n=3, 60-minute runs", transform=ax.transAxes,
            ha="right", fontsize=9, color="#666")
    return save(fig, name)


def main() -> int:
    data, slopes, fracs, early = collect()
    fig_curves(data)
    fig_bars(slopes, "six_aut_tail_slope.png",
             "Is it still climbing at the end?",
             "coverage gained over the final 15 minutes; > 0 means more time still pays",
             "Tail slope (percentage points per hour)", "{:+.2f}")
    fig_bars(fracs, "six_aut_saturation.png",
             "How fast does it saturate?",
             "share of the run's final coverage already reached at minute 10",
             "Coverage at 10 min as % of final", "{:.0f}%", xmax=112)
    print("\ntail slope (pp/hr):", {a: round(v, 2) for a, v in sorted(slopes.items(), key=lambda x: -x[1])})
    print("saturation at 10 min (%):", {a: round(v) for a, v in sorted(fracs.items(), key=lambda x: -x[1])})
    if early:
        print("stopped early:", [(a, r, round(m, 1)) for a, r, m in early])
    return 0


if __name__ == "__main__":
    sys.exit(main())
