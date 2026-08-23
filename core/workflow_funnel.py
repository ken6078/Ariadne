"""Per-route record of how far each form workflow actually gets.

Coverage tells you a workflow did not complete; it never tells you WHERE it
stopped. Five consecutive attempts to fix Gadael's leave request were each
reasoned backwards from one run's log, and each fixed something that then turned
out not to be on the critical path — because a single log shows one trajectory,
not the distribution over the ~20 visits a run makes to the same form.

Stages recorded per visit:

    reached         the route was observed with fillable fields
    filled          form fields were given values
    widget          a non-form control was engaged (chooser, toggle, graphic grid)
    clicked_advance an advance/commit button was actually clicked
    submitted       a submit attempt completed and its effects were evaluated
    committed       a write actually reached the server

Two properties are deliberate, both learned the hard way:

1. **Stages are recorded, never inferred.** An earlier version back-filled every
   skipped stage when a later one fired, so an ordinary form submit — no widget,
   no wizard — silently counted as `widget` and `advanced` too. The resulting
   "advanced=7, committed=0" read as "everything works except the last step" and
   sent an hour of debugging in the wrong direction. A stage now counts only
   where something observed it.

2. **`submitted` and `clicked_advance` are separate.** They used to share one
   name, so "a submit produced no write" was indistinguishable from "a wizard
   advanced". They answer different questions and come from different code.

Application-agnostic: routes are grouped by path, and no stage names an AUT.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List

STAGES: List[str] = ["reached", "filled", "widget", "clicked_advance", "submitted", "committed"]
_STAGE_SET = set(STAGES)


def _enabled(ctx: Any) -> bool:
    if str(os.environ.get("DISABLE_WORKFLOW_FUNNEL", "")).strip().lower() in {"1", "true", "yes"}:
        return False
    return getattr(ctx, "runtime", None) is not None or hasattr(ctx, "_workflow_funnel")


def _store(ctx: Any) -> Dict[str, Dict[str, Any]]:
    store = getattr(ctx, "_workflow_funnel", None)
    if not isinstance(store, dict):
        store = {}
        ctx._workflow_funnel = store
    return store


def _route_of(url: str) -> str:
    """Path-only route key, hash-route aware, ids collapsed."""
    text = str(url or "")
    for cut in ("?", "&"):
        text = text.split(cut)[0]
    if "#" in text:
        text = "#" + text.split("#", 1)[1]
    else:
        for scheme in ("http://", "https://"):
            if text.startswith(scheme):
                rest = text[len(scheme):]
                text = "/" + rest.split("/", 1)[1] if "/" in rest else "/"
                break
    parts = []
    for seg in text.replace("#", "").split("/"):
        if not seg:
            continue
        if len(seg) >= 12 and any(c.isdigit() for c in seg):
            parts.append(":id")
        else:
            parts.append(seg)
    return "/" + "/".join(parts) if parts else "/"


def _entry(ctx: Any, route: str) -> Dict[str, Any]:
    return _store(ctx).setdefault(
        route, {"visits": 0, "stages": {s: 0 for s in STAGES}, "_seen": set()}
    )


def visit(ctx: Any, url: str, *, has_form: bool = True) -> None:
    """Record that a form-bearing route was reached, starting a fresh visit."""
    if not has_form or not _enabled(ctx):
        return
    entry = _entry(ctx, _route_of(url))
    entry["visits"] += 1
    entry["stages"]["reached"] += 1
    entry["_seen"] = {"reached"}          # per-visit, so a stage counts once


def mark(ctx: Any, url: str, stage: str) -> None:
    """Record that the current visit to `url` reached `stage`.

    Counts only this stage — never the ones before it. Whether the earlier
    stages happened is exactly what the caller is trying to find out.
    """
    if stage not in _STAGE_SET or not _enabled(ctx):
        return
    entry = _entry(ctx, _route_of(url))
    if not entry["visits"]:
        entry["visits"] = 1
        entry["stages"]["reached"] += 1
        entry["_seen"] = {"reached"}
    seen = entry.setdefault("_seen", set())
    if stage in seen:
        return
    seen.add(stage)
    entry["stages"][stage] += 1


def summary(ctx: Any, *, min_visits: int = 2) -> List[Dict[str, Any]]:
    rows = []
    for route, entry in _store(ctx).items():
        if entry.get("visits", 0) < min_visits:
            continue
        stages = entry.get("stages", {})
        rows.append({
            "route": route,
            "visits": entry.get("visits", 0),
            **{s: stages.get(s, 0) for s in STAGES},
            # The last stage anything ever reached, and the first that never did.
            "deepest": next((s for s in reversed(STAGES) if stages.get(s, 0)), ""),
            "never_reached": [s for s in STAGES if not stages.get(s, 0)],
        })
    rows.sort(key=lambda r: -r["visits"])
    return rows


def dump(ctx: Any, results_dir: str, log=None) -> str:
    """Write the record next to the other run artifacts and log a short table.

    Says so out loud when there is nothing to write: an instrumentation layer
    that fails silently is worse than none, because the run still looks fine and
    the missing data is only noticed after the hour is spent.
    """
    rows = summary(ctx)
    if not rows:
        tracked = len(_store(ctx))
        if log:
            log("Funnel", "nothing to write (routes tracked=0) — instrumentation recorded no visits"
                if not tracked else f"nothing to write ({tracked} route(s), all below the min-visits threshold)")
        return ""
    path = os.path.join(results_dir, "workflow_funnel.json")
    try:
        os.makedirs(results_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=2)
    except Exception:
        return ""
    if log:
        head = "".join(f"{s[:9]:>11}" for s in STAGES)
        log("Funnel", f"{'route':<40}{'visits':>7}{head}")
        for r in rows[:12]:
            log(
                "Funnel",
                f"{r['route'][:40]:<40}{r['visits']:>7}"
                + "".join(f"{r[s]:>11}" for s in STAGES)
                + f"   deepest={r['deepest']}",
            )
    return path
