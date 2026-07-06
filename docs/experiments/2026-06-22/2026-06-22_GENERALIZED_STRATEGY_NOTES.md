# 2026-06-22 Generalized Strategy Notes

## Goal

Record the cross-AUT patterns seen while validating the newer Gadael breakout work, and note which fixes were generalized instead of AUT-specific.

## Changes made

### 1. Earlier generalized role switch on real cross-role backlog

Updated [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py) so `role-value` can switch earlier when all of these are true:

1. cross-role follow-ups or role-blocked workflow todos are already present
2. the switch score is clearly above threshold
3. the signal is stronger than normal warm-up / stall guards

This is meant to help cases like Gadael where the agent already discovered valid follow-up work for another role, but waits too long before cashing it in.

### 2. Earlier demotion for repeat-sensitive pages

Also updated [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py) so low-yield workflow-page demotion triggers earlier for route families that are structurally prone to looping:

- edit/detail pages
- entity-detail routes ending in dynamic ids
- root shells that keep recycling the same navigation surface

This is a generic anti-loop adjustment, not a 4ga-only patch.

## Cross-AUT patterns observed

### Gadael

Current strong/weak split still exists.

- Strong path:
  - [20260622_2113 coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2113_gadael_role-value/logs/coverage_history.json)
  - [20260622_2224 coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2224_gadael_role-value/logs/coverage_history.json)
- Weak path:
  - [20260622_1824 coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_1824_gadael_role-value/logs/coverage_history.json)
  - [20260622_2244 coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/20260622/gadael/20260622_2244_gadael_role-value/logs/coverage_history.json)

Interpretation:

- when Gadael successfully creates cross-role backlog, the new earlier-switch logic is relevant
- when it never creates that backlog, the switch override does not fire, which is correct
- so Gadael still has an earlier path-divergence problem before role-switch logic even becomes the bottleneck

### Timeoff

Latest run inspected:

- [latest_timeoff coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/latest_timeoff/logs/coverage_history.json)

Observed pattern:

- late-stage replay around `/users/edit/1`
- repeated cooling / low-actionability messages
- idle strategy keeps circling edit-heavy family members

Interpretation:

- this is a classic repeat-sensitive edit/detail sink
- the earlier demotion rule is directly aimed at this shape

### 4gaboards

Latest run inspected:

- [latest_4gaboards coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/latest_4gaboards/logs/coverage_history.json)

Observed pattern:

- repeated similarity loops on `/projects/:id`
- repeated drift into `/settings/profile`, `/settings/account`, `/settings/authentication`
- idle stage survives, but a lot of effort burns inside detail-shell pages

Interpretation:

- 4ga is not only a modal problem
- it also has a generic entity-detail shell problem
- the new `entity_detail` repeat-sensitive demotion is designed for exactly this pattern

### Realworld

Latest run inspected:

- [latest_realworld coverage_history.json](/home/maple/AgentOccam/aiguide_standalone/results/latest_realworld/logs/coverage_history.json)

Observed pattern:

- similarity loops still exist across a few banking/account routes
- but coverage remains relatively strong

Interpretation:

- Realworld shows the same family of symptoms, just with a healthier frontier and better conversion rate
- this makes it a good guardrail AUT: we want generalized anti-loop logic to reduce waste without collapsing useful detail exploration here

## Validation

Targeted tests added / updated:

- [test_gadael_role_workflow_targets.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_gadael_role_workflow_targets.py)
- [test_bfs_temac.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_bfs_temac.py)

Verified:

- role-value can override elapsed / stall guards when cross-role backlog is genuinely strong
- repeat-sensitive entity-detail pages can demote earlier under low-yield conditions

## Current conclusion

These two changes are reasonably generalized:

1. earlier role switching when cross-role backlog is already real
2. earlier cooling for structurally repetitive edit/detail/root shells

But they do not solve every weak run by themselves.

The remaining Gadael gap is earlier than the role switch:

- some runs create actionable cross-role momentum
- some runs never produce it

So the next likely win is improving how workflow opportunity converts early admin discoveries into durable cross-role frontier, not just switching faster once that frontier already exists.
