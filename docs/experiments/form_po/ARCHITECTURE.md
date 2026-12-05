# Form extension of trace-based context-aware POs

`main.run` submits semantic FORM_GOAL resources and PlanTree nodes. The production
reasoning dispatcher invokes `strategies.form_tasks`, observes the live application,
plans the pending resource-backed goal, dispatches ActionCommands through the real
PlaywrightDriver, reobserves state/Sitemap, publishes FORM_SUBMITTED only after
verification, and notifies success/failure feedback. This is task-conditioned,
rules-only exploration, like the retained Dropdown experiment. It is not an LLM
planner experiment or a claim about arbitrary discovery. Task specifications carry
starting URLs, semantic opener/submit names and desired data; no action arrays or
application selectors. The generic generator contains no Timer or 4gaBoards names.

| Mechanism | Reused implementation | Form-specific extension |
| --- | --- | --- |
| Action evidence | TraceRecorder, production driver, native Playwright tracing | Owned form/field/button probes and validated edit transitions |
| Segmentation | Contiguous action sequence, task/page continuity | Closed→open→closed windows; all observed fields filled once |
| Parameters | Placeholder representation | Field-index parameters mapped to observed labels; three values here |
| Generation | POGenerator dispatch, validate_po, shared schema | FormGenerator derives action order, preparation keys and field mapping from records |
| Repository | PORepository, source lineage, reuse history, context exclusions | New component_type; form-specific candidate compatibility |
| Matching | Compatibility/Match result types; conservative abstention | Form inventory, types, disabled/readonly/required constraints, buttons, root role |
| Rebinding | Unique scoped locator binding through driver | Label identity within unique owned form; passive wrappers and changed selectors |
| Failures | classify_failure, Failure enum, SemanticMismatch | Missing fields/changed form contract reject before editing; submit failure checks closure |
| Validation | Trace validation and independent application readback pattern | Input equality, enabled edit state, same form identity, popup closure, timer readback adapter |
| Recovery | Original production executor and same exploration callback | Resume current editable form; prohibit retry after uncertain successful-looking submission |

Dropdown's `core/dropdown_objects.py`, `core/po_context.py`, and experimental v2
matcher are unchanged. `core/page_objects.py` adds opt-in form dispatch; it does
not alter matching for an existing type. TraceRecorder admits two fixed preparation
keys (ControlOrMeta+A and Backspace) as well as Enter. `po.schema.json` adds one
schema branch. The schema does not replace or relax any Dropdown branch.

The form policy follows the v2 pattern, rather than running a Dropdown comparison
on form features: (1) locate a unique semantic opener on the closed page; (2) open
without submitting; (3) compare the now-visible form contract; (4) bind fields and
buttons inside its unique dialog form; (5) preserve generated preparation/fill/save
order; (6) validate transitions and read back persisted state. Strict C uses the
same generated definition and validation with exact structure/selector matching.
D permits only passive tag wrappers and changed selectors with equal field/button
contracts. Both reject changed input types, duplicate/missing fields, changed
required/editability state and extra native interactive elements. Instance identity is
required within an operation, not across separate replays.

The supported boundary is one unique visible form inside one dialog. Forms using
unresolved labels, sensitive fields, multiple simultaneous dialogs, conditional
fields or navigation between pages abstain. UI validity is observed, but a positive
trace cannot infer hidden application validation such as minutes<=60. Empty and
99-minute values therefore reach the real submit validator and must fail the
transition. Required replay inputs mean the complete observed field inventory;
they do not falsely assert that React marked the inputs with HTML `required`.

The application adapter lives separately in `core/form_persistence.py`. It reads
`GET /api/cards/{id}` using the browser's normal authentication. It knows timer
arithmetic and stopped-state semantics. Generic generation/matching never sees SQL
or application routes. The evaluator independently reads PostgreSQL at initial,
cold, primary-before-fallback, warm and final boundaries, including observed
collateral card fields. An optimistic Socket.IO acknowledgement cannot satisfy
that oracle. SQL covers card fields only, not all application tables.

A uses unmodified ComponentInteractionMemory native-fill suggestions; the shared
explorer discovers opening/enabling/submitting and clears masked fields. B learns
three separate existing single-value step plans (select all, Backspace, type) and
runs the unchanged interaction-step executor with one current value per field.
Neither baseline acquires a generated multi-input contract. Their UI-reported
primary outcome and independently verified task outcome are separate. C/D use
empty repositories and no baseline memory reuse, keeping generated replay causal.
Cold learning is repeated independently for each randomized arm/trial.

These additions demonstrate both reusable infrastructure and a necessary semantic
extension. A form-specific probe/analyzer/binder is still code. This experiment
cannot establish a universal contract-free generator, nor cross-application
transfer from a single form workflow.

The probe covers the observed native form controls and field roles. It does not
model every ARIA role on wrapper/button nodes or infer event-handler behavior.
Changed custom ARIA semantics are outside the validated contract and should not
be inferred safe from this experiment's passive-wrapper results.

The generated-PO arms record individually dispatched preparation/fill actions.
Baseline B's command-level recorder treats each existing field recipe as a fill,
while its native Playwright ZIP retains the internal preparation steps. Those
compound baseline records are not used as generation evidence. General generation
from opaque compound executors is not validated by this experiment.
