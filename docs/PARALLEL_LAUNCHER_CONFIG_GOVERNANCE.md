# Parallel Launcher Config Governance

This note records the first cleanup pass for `parallel_launcher.py`.

## Problem

The parallel launcher had grown into one file that owns GUI layout, CLI parsing,
env generation, Docker launch, monitoring, and summary writing. That made
experiments hard to read because a knob could exist in one layer but not another.

The most visible failure mode was Supervisor Recovery: the UI could show TTL /
Max settings while `ENABLE_SUPERVISOR_TOOL=0`, so the run looked configured but
the module was inactive.

## Cleanup Passes

Added `aiguide_standalone/launcher_config.py` as a config registry.

The registry now owns Supervisor Recovery defaults:

- safe vs aggressive presets
- per-kind candidate defaults
- outcome guard defaults
- budget guard defaults
- dependency metadata, such as "this setting only matters when Supervisor Tool is ON"

`parallel_launcher.py` now uses the registry to apply Supervisor env defaults
instead of hardcoding the guardrail variables in multiple places.

The process/container and result-monitoring code has also been split out:

- `parallel_processes.py`: finds/stops launcher processes and AUT containers.
- `parallel_monitor.py`: resolves latest run directories, reads status/history,
  renders CLI monitor rows, and writes monitor summaries.
- `parallel_env.py`: converts launcher settings into environment variables and
  builds the per-AUT run command.

`parallel_launcher.py` keeps thin wrappers around those helpers so the CLI and
GUI paths share the same behavior while the main file becomes more about launch
flow and UI orchestration.

## What Changed In The UI

The command preview now prints config-health warnings when settings are inactive.
This is meant to prevent misleading runs where advanced knobs are set but their
parent tool is OFF.

The GUI is now ordered closer to the run flow:

1. `Setup`: AUT selection, run budget, and profile presets
2. `Modules`: DepthProbe, VerifiedProbe, and Supervisor Recovery
3. `Advanced`: low-level ablation toggles
4. `Monitor`: live run cards and command preview

The probe parameter rows are wrapped into smaller grids so they fit narrower
screens better.

## Structured Observer V1

Added `core/structured_observer.py` as the first ScenGen-style layer.  When
`ENABLE_STRUCTURED_OBSERVER=1`, every agent step writes:

- `logs/structured_observer_latest.json`
- `logs/structured_observer_history.jsonl`

The snapshot contains actionable DOM elements with stable observer ids,
selectors, semantic attributes, text, and viewport bounding boxes.  This is
observation-only; it does not change action selection yet.

## Widget Matcher V1

Added `core/widget_matcher.py` as a pure ranking layer over Structured Observer
snapshots.  It accepts a semantic target description and action type, then
returns ranked element candidates with:

- stable observer id
- selector
- score and reasons
- center click point derived from the bounding box

This is still side-effect-free.  The next layer can use it to decouple an LLM's
logical decision from concrete DOM/coordinate targeting.

## Semantic Decider V1

Added `core/semantic_decider.py` as a pure logical planning layer.  It turns the
current structured snapshot, goal, page summary, and recent action history into
a normalized `LogicalAction`:

- action type: `click`, `fill`, `scroll`, `navigate`, `back`, `wait`, or `skip`
- natural-language intent
- semantic target description
- optional fill text or scroll direction
- confidence and short rationale

This layer explicitly forbids selectors, XPath, pixels, coordinates, bounding
boxes, and observer ids in its output.  Concrete targeting remains the Widget
Matcher's job.  The current implementation is tested but not wired into the
main browser loop yet.

## GraphPlan Context V1

Added `core/graph_plan_context.py` as a working-memory compression layer over
Webgraph and Plantree.  When `ENABLE_GRAPH_PLAN_CONTEXT=1`, the main loop writes:

- `logs/graph_plan_context_latest.json`
- `logs/graph_plan_context_history.jsonl`

The context summarizes the current family, loop risk, productive families,
dead-end families, frontier hints, pending plan nodes, and short attention
notes.  It does not execute actions.  `SemanticDecider` can now receive this
summary as prompt context, so future dry-runs can compare decisions with and
without graph/plan memory.

## Early Frontier Priority

`ENABLE_FRONTIER_PRIORITY_POLICY=1` adds an opt-in short-run breadth policy.
During the bounded early window it lets an unvisited route family frontier run
before local form, idle, and recovery work.  Outside that window it only wakes
again when coverage stalls long enough to request a frontier escape.

The launcher exposes the policy toggle plus four ablation knobs:

- `FRONTIER_PRIORITY_EARLY_SECONDS`
- `FRONTIER_PRIORITY_EARLY_STEPS`
- `FRONTIER_PRIORITY_STALL_STEPS`
- `FRONTIER_PRIORITY_COOLDOWN_STEPS`

This is intentionally not a permanent breadth override.  Long runs can keep
the policy off or use a short early window while retaining their normal family
depth and probe behavior afterward.

## Task Plan Window

The Setup budget row now names `Planning (min)` as `Task Plan (min)`.  That
budget is a current-run targeted execution window: it summarizes the fresh
Webgraph/Plantree state through the Targeted Task Planner and executes grounded
tasks before the run times out.

This window is independent from `Deep (min)`.  A short experiment such as
`Rule=20`, `Task Plan=10`, `Deep=0` now spends the last ten minutes on targeted
tasks instead of remaining crawler-only just because no final DeepAudit window
was reserved.

## Next Cleanup Pass

1. Move DepthProbe and VerifiedProbe env definitions into `launcher_config.py`.
2. Generate CLI flags from the registry instead of manually maintaining argparse.
3. Use Structured Observer + Widget Matcher as input for:
   - Transition Verifier
4. Add `SemanticDecider` dry-run logging gated by an explicit env flag.
5. Split the remaining launcher orchestration into:
   - `parallel_gui.py`
   - `parallel_runner.py`
6. Add an Advanced/Ablation table generated from the registry.
7. Mark each option as `stable`, `experimental`, or `deprecated`.

The goal is not fewer features; it is fewer hidden ways to misconfigure an experiment.
