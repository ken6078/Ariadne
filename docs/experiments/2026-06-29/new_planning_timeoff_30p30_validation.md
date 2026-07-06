# New Planning Stage Timeoff 30+30 Validation

Date: 2026-06-29

## Summary

The new planning-stage fallback was validated on Timeoff with a single-AUT 30 minute algorithm phase plus 30 minute planning phase run.

Result: PASS for the Timeoff line-coverage target.

- Target: Timeoff line coverage 60.30%.
- Final monitor coverage: 60.71% line, 47.20% branch.
- Final output coverage: 60.71% line, 47.20% branch.
- Final covered items: 1638/2698 lines, 489/1036 branches.
- Exit code: 0.
- Termination: shutdown_requested at the 60 minute timeout.
- Scope: one AUT only; no parallel AUTs were launched.

Important caveat: this run did not validate LLM-generated planning tasks. The role-value profile reported `llm_unavailable=true`, `tasks_generated=0`, and planning coverage came through deterministic fallback / plateau workflow target injection.

## Command

```bash
cd /home/maple/AgentOccam/aiguide_standalone
source /home/maple/AgentOccam/key.sh
/home/maple/AgentOccam/.venv/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile role-value \
  --rule-min 30 \
  --planning-min 30 \
  --deep-min 0 \
  --max-steps 3000 \
  --refresh-sec 30 \
  --group-id verify_new_planning_timeoff_30p30_20260629 \
  timeoff
```

## Artifacts

- Run group: `verify_new_planning_timeoff_30p30_20260629`
- Result dir: `results/20260629/timeoff/20260629_0013_timeoff_role-value`
- Output dir: `output_runs/verify_new_planning_timeoff_30p30_20260629_timeoff`
- Monitor snapshots: `parallel_runs/verify_new_planning_timeoff_30p30_20260629/monitor_snapshots.jsonl`
- Memory samples: `tmp_run_logs/verify_new_planning_timeoff_30p30_20260629_timeoff/memory_samples.log`
- Final status: `results/20260629/timeoff/20260629_0013_timeoff_role-value/logs/agent_status.json`
- Deterministic rescue history: `results/20260629/timeoff/20260629_0013_timeoff_role-value/logs/deterministic_history_rescue_history.json`

## Timeline

| Elapsed | Step | Line | Branch | Notes |
| --- | ---: | ---: | ---: | --- |
| 29:53 | 354 | 56.86 | 43.63 | End of algorithm phase, before timed planning trigger. |
| 30:50 | 377 | 57.34 | 44.11 | Planning stage triggered; fallback injected targets. |
| 31:22 | 382 | 57.64 | 44.98 | Early fallback gain. |
| 32:52 | 406 | 58.04 | 45.37 | Continued planning-phase gain. |
| 33:28 | 417 | 59.75 | 46.33 | Large planning-phase jump. |
| 35:29 | 446 | 60.34 | 46.72 | First point above the 60.30 target. |
| 39:30 | 512 | 60.71 | 47.20 | Final coverage plateau reached. |
| 59:59 | 927 | 60.71 | 47.20 | Final monitor value; exit 0. |

## Planning Trigger Evidence

Final `targeted_logic`:

```json
{
  "enabled": true,
  "executed": true,
  "budget_seconds": 1800,
  "tasks_generated": 0,
  "tasks_executed": 0,
  "line_delta": 0.0,
  "branch_delta": 0.0,
  "reason": "timed_targeted_logic",
  "fallback_kind": "plateau_workflow",
  "fallback_reason": "timed_targeted_logic:llm_unavailable",
  "fallback_injected": 5,
  "llm_unavailable": true
}
```

Deterministic history rescue:

```json
{
  "step": 355,
  "reason": "timed_targeted_logic:llm_unavailable:deterministic_history",
  "action": "queued_history",
  "role": "admin",
  "switched_role": false,
  "injected": 5,
  "before": {"tier1": 0, "tier2": 0, "tier3": 0},
  "after": {"tier1": 5, "tier2": 0, "tier3": 0}
}
```

Interpretation: the new planning-stage fallback path is live and useful. It injected 5 deterministic/history workflow targets when the timed planning stage could not get LLM tasks. The run crossed the target after the planning trigger, but this should be credited to fallback target activation and workflow exploration, not to LLM task generation.

## Resource / Hang Check

No persistent memory hang was observed.

- Agent/browser memory stayed moderate during most of the run.
- Around the end of the run, agent RSS showed a cleanup/export spike near 1.1 GB, then the process exited.
- `pgrep` after completion did not show the agent PID still alive.
- `docker ps` after completion showed no Timeoff container left running; only pre-existing snipeit/mysql containers remained.

This suggests the Timeoff single-AUT run is not being wedged by the new planning fallback. The final memory spike should still be watched in future long runs, but it did not leave a stuck process.

## Remaining Bottlenecks

The final plateau diagnostics still show route suppression pressure:

- `calendar/feeds` was rejected as `low_value_target`, which is expected and desirable.
- High-scoring `/users/edit/:id` targets were repeatedly rejected by blacklist rules, including `repeated_success_message` earlier and `repeated_error_message` later.
- `productive_suppression.relaxations=8`, so the relaxation path is active, but the `/users/edit/:id` family can still become too broadly suppressed.

Recommended next change: refine suppression keys for high-value materialized workflow targets, especially `/users/edit/:id/...`, so schedule/absence/edit variants are not all suppressed as one generic family after mixed outcomes.

## Conclusion

Under the requested 30 minute algorithm plus 30 minute planning condition, current Timeoff performance can reach the target:

- Required: 60.30% line.
- Observed: 60.71% line.

The evidence supports the new planning fallback implementation. It does not yet prove that LLM planning itself improves coverage under the `role-value` profile, because this profile had LLM planning unavailable and produced zero LLM tasks.
