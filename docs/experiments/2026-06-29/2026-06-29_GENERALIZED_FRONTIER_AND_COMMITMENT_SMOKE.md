# 2026-06-29 Generalized Frontier and Commitment Smoke

Date: 2026-06-29  
Author: Codex  
Goal: test whether the next fixes can be framed as generalized agent-core strategies rather than AUT-specific patches.

---

## Hypothesis

Two recent failures looked cross-AUT enough to justify a generalized fix:

1. Low-value document/service surfaces can leak into frontier or idle navigation and waste budget.
2. Pages that just exposed high-value business targets are not always sticky enough unless they look like classic fill+submit forms.

This experiment therefore changed only shared decision logic, not AUT-specific adapters.

---

## Code Changes

### 1. Generic low-value surface blocking

Added shared blocking/penalty for routes detected by `_plateau_low_value_target_reason(...)`, including:

- `api-docs`
- `swagger`
- `wsdl`
- `wadl`
- service endpoint style routes

Applied in:

- planned navigation blocking
- URL actionability scoring

Expected effect:

- keep Parabank from drifting into service/docs surfaces
- preserve more budget for business workflows

### 2. Generalized workflow commitment support for non-form productive pages

Added `_workflow_page_supports_commitment(...)`.

New behavior:

- classic fill+submit pages still qualify
- pages with strong recent `business_target_hits` or `post_submit_successes` can also qualify
- these pages can now queue unfinished workflow follow-up even when they are not traditional forms

Expected effect:

- help Agilefant-style pages where value appears through materialized targets and local continuation, not only through form submission

---

## Unit Checks

Executed:

- targeted `test_bfs_temac.py` checks for:
  - low-value docs/service navigation blocking
  - productive non-form page unfinished-workflow queuing
- `test_frontier_priority.py`
- `py_compile` for modified files

Result:

- pass

---

## Smoke Protocol

To avoid memory pressure, validation was run one AUT at a time.

Protocol:

- profile: `role-value`
- rule phase: 5 min
- planning phase: 5 min
- deep phase: 0
- max steps: 1200
- launch mode: sequential

---

## Smoke 1: Parabank

Run:

- result dir: `results/20260629/parabank/20260629_1401_parabank_role-value`
- target: `33.00%` line
- final: `21.27%` line / `60.34%` branch

Behavioral evidence:

- `run_python.log` shows frontier blocking:
  - `Skip enqueue blocked navigation (low_value_surface:service_endpoint_route) -> http://localhost:3202/parabank/services/ParaBank?wsdl`
  - `Skip enqueue blocked navigation (low_value_surface:service_endpoint_route) -> http://localhost:3202/parabank/services/bank?_wadl&_type=xml`
- idle weighting repeatedly skipped Swagger:
  - `Skipping low-score idle navigation target 'SWAGGER' -> http://localhost:3202/parabank/api-docs/index.html`

Important interpretation:

- The generalized low-value-surface policy **did work behaviorally**.
- In this smoke run, the agent did **not** show direct live navigation into `api-docs` / `wsdl` / `wadl` pages.
- However, coverage still plateaued far below target.

Current bottleneck after this generalized fix:

- Parabank is still mainly constrained by workflow prerequisite / retry-loop behavior around:
  - `openaccount`
  - `requestloan`
  - `billpay`

So the docs/service leak was real, but it was not the only thing holding Parabank down.

---

## Smoke 2: Agilefant

Run:

- result dir: `results/20260629/agilefant/20260629_1417_agilefant_role-value`
- target: `38.67%` line
- final: `30.50%` line / `62.92%` branch

Behavioral evidence:

- mid-run focus moved into productive edit/project pages earlier:
  - `editProject.action?projectId=6`
  - `editBacklog.action?backlogId=5`
  - `editProduct.action?productId=5`
- workflow reflection/todo creation showed concrete materialized targets on these pages

Coverage shape:

- `00:02:30`: `20.42%`
- `00:08:30`: `24.11%`
- `00:09:00`: `30.50%`
- finish: `30.50%`

Important interpretation:

- The non-form commitment idea looks **behaviorally plausible**:
  - it helped the run settle into productive edit/project neighborhoods earlier
- But this smoke run does **not** show decisive coverage improvement over prior short Agilefant runs
  - it is still around the historical `~30.6%` short-run band

So this part is promising, but not yet enough to claim successful generalized coverage gain.

---

## Overall Conclusion

This experiment gives a split result:

### What seems genuinely generalizable

1. **Generic low-value surface blocking**
   - clearly helped Parabank avoid known docs/service drift
   - this is good candidate generalized strategy

2. **Broader workflow commitment eligibility**
   - behaviorally changed Agilefant exploration
   - also reasonable as a shared strategy

### What is still not enough

1. Parabank still needs stronger generalized prerequisite/retry control.
2. Agilefant still needs stronger generalized local completion pressure after entering productive edit/project flows.

---

## Conservative Research Claim

After this round, the honest statement is:

> We now have stronger evidence that some of the remaining fixes can be formulated as generalized agent-core strategies, especially low-value surface blocking.  
> But the current smoke results do not yet prove that these generalized fixes alone are sufficient to close the remaining coverage gap on Parabank or Agilefant.

---

## Suggested Next Generalized Step

If we continue to insist on generalization rather than AUT-specific repair, the next best candidate is:

### Prerequisite-Satisfied Retry Promotion

Idea:

- when a workflow repeatedly fails because a prerequisite is missing, do not just keep retrying
- remember the blocked workflow
- once relevant prerequisite evidence appears, temporarily promote the blocked workflow back into frontier with urgency

Why this is still generalized:

- Parabank needs it for account/loan/payment chains
- Agilefant can use the same idea for object-creation -> edit/detail follow-up chains
- Gadael can likely use the same structure for role/frontier reactivation

