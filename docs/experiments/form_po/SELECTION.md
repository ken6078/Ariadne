# Selection before implementation

Selected application: real Docker 4gaBoards 3.1.9-coverage. Task candidate:
set a stopped card timer through its timer popup, enable editing, fill hours,
minutes and seconds, then Save. No synthetic application will substitute for it.

Inspection: existing exploration targets include 4gaBoards, TimeOff and Gadael
(see config/aut_login_profiles.json and docs/experiments). The prior PO evaluator
already seeds two real cards on independent boards and exposes a disposable
PostgreSQL reset facility. Existing form_ops fills perceived form fields; the
Dropdown task strategy demonstrates the production task-conditioned
Observer/PlanTree/Executor/feedback interface. ComponentInteractionMemory stores
single-value recipes or step plans; it does not define a multi-parameter submit
contract. TraceRecorder, PORepository, failure classes and context exclusions are
reusable; Dropdown's option inventory and portal-selection postconditions are not.

Source inspected: client/src/components/TimerEditStep/TimerEditStep.jsx and
server/api/models/Card.js in AUTZIPS/extracted/4gaBoards/4gaBoards. Timer editing
has three named inputs, an edit toggle, Save, explicit NaN checks, and minutes /
seconds >60 rejection. Successful Save closes the popup and updates card.timer.
The data schema and action order must still be confirmed by real browser traces.
No numeric bounds will be claimed as inferred from a successful trace alone.

Rationale: multiple meaningful operations, observable disabled/editable states,
field values and popup closure; repeatable updates on the same card and on a
second card; independent database timer verification. Non-idempotent creation is
avoided. Project/list/card creation forms mostly contain only one text field;
user administration introduces credentials or personal fields. Board creation
mixes Dropdown semantics with form semantics. Timer isolates a different contract.
This is a multi-operation form, not a multi-page wizard; conclusions must retain
that limitation.

Prespecified arms: A original field ComponentInteractionMemory; B existing
interaction-step reuse without a Generated PO (only where its single-value
contract applies); C trace-generated strict form PO; D context-aware form PO.
All use the same task-conditioned production pipeline and shared live exploration.
Prespecified conditions: different values on same card, second card instance,
passive attributes, passive wrappers, selector changes preserving field labels,
missing field, empty required value, out-of-range value, blocked submission,
optimistic UI without persistence. At least 10 randomized paired trials each,
fresh contexts/processes, identical restored database and empty repositories.
Cold learning and warm reuse must be reported separately. Statistical comparisons
use paired exact tests and Holm correction; no timing advantage without evidence.
