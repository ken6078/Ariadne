# Application and pipeline inspection

The available login-profile registry contains Gadael, Parabank, 4gaBoards,
KeystoneJS/Keystone and RealWorld. Retained exploration reports additionally
cover TimeOff, NodeBB and other configured AUTs. No second application is needed:
4gaBoards already supplies a distinct, repeatable multi-field contract. Results
from other applications or the historical Dropdown study are not pooled here.

4gaBoards source candidates examined before implementation include:

- `TimerEditStep`: three masked inputs, disabled/edit state, explicit Save,
  application-level empty/range checks and persisted `card.timer`. Selected.
- `BoardAddPopup`: a name field plus project/template Dropdowns, optional import
  steps. Less clean evidence because it combines the existing Dropdown contract.
- `TextFileAddModal`: one filename input and externally supplied content, not a
  clean multi-field form.
- `Tasks/TaskAdd` and attachment name editing: mostly one editable string.
- Project information editing: one name field.
- User information editing: name, phone and organization; introduces personal
  fields outside the existing privacy eligibility policy.

The real browser confirmed the timer form has labels Hours/Minutes/Seconds,
initially disabled inputs, a scoped Edit Timer control and a Save button after
editing. The source route is a seeded card URL; no route is encoded in the generic
form generator. The stopped timer persisted as `{startedAt:null,total:seconds}`.

Existing paths inspected:

- `core/page_objects.py`: TraceRecorder.action/save, TraceAnalyzer, POGenerator,
  JSON Schema validation, PORepository lineage/history/context exclusions,
  PageObjectRuntime dispatch.
- `core/dropdown_objects.py` and `experiments/selector_drift/runtime.py`: production
  Dropdown and ContextAwarePO-v2 two-stage owned-portal matching and validation.
- `core/po_context.py`: compatibility classes, context hashing, failure classes,
  semantic mismatch and persistence/network evidence.
- `core/component_memory.py`: structural field signatures, native recipes,
  single-value interaction step plans, success/failure confidence updates.
- `strategies/form_ops.py`: existing perceived form filling and recipe selection.
- `strategies/dropdown_tasks.py` and `main.py`: resource-backed task goals,
  PlanTree/orchestrator planning, structured observations, browser ActionCommands,
  Sitemap updates and feedback.
- `experiments/po_reuse`, `full_agent_context_po` and `selector_drift`: disposable
  real AUT creation, SQL snapshots, authentication fixtures, paired resets,
  native browser tracing, source hashes and independent database boundaries.

The new runtime uses repository search followed by a form contract comparison;
it does not feed form features through the unchanged Dropdown feature matcher.
The application readback adapter and SQL evaluator remain separate capabilities.
