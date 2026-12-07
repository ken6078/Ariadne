# Automatic workflow observation and independent creation evidence

**Ordinary-crawler status:** the [new natural integration acceptance](workflow_evidence/20261207-natural-integration/README.md)
passes the browser-observed profile: one live-model workflow, controlled qualification,
and two corroborated normal-planner reuses. DOM-only still fails. The feature remains
experimental and off by default; this is scoped evidence for isolated 4gaBoards,
not a general-site, general-function or performance claim. The earlier
[natural exploration failure](workflow_evidence/20261207-natural-crawler/README.md)
is retained as historical evidence.

This optional path reduces the business-specific setup needed by workflow learning.
Ordinary `PlaywrightDriver.execute` commands and opted-in direct browser calls are recorded without task-provided
workflow aliases, result facts, reader factories or per-function generators. The
runtime discovers a restricted creation contract from actual JSON traffic.

The [real 4gaBoards/live-model evidence](workflow_evidence/20261207-auto-readback/README.md)
uses no `ProjectCreationPersistence`, `ListCreationPersistence`, `readback_kind`,
`project_created` or `list_created` configuration in its learning path. SQL appears
only in the separate evaluation oracle. AUT navigation and exploratory target
selection still belong to the existing task/agent, not to generated code.

## Enable

```bash
export PO_GENERATION_ENABLED=1
export PO_REUSE_ENABLED=1
export PO_GENERATOR_MODE=llm
export PO_AUTO_WORKFLOW_ENABLED=1
export PO_DIRECTORY=output/new-auto-workflow-run
```

`PO_AUTO_WORKFLOW_ENABLED` defaults off. This first automatic path requires `llm`
mode; `rules` and `hybrid` retain their established paths. Existing strict/context
runtime policy selection, component sensitive guards and explicit workflow APIs
remain available. Setting generation off prevents model calls/PO storage even if
observation remains enabled. Actual replay always requires an explicit matching
permit. Generating a candidate never starts replay.

The existing driver entry points attach observation before navigation. Browser hooks
cover ordinary Page/Locator/ElementHandle, keyboard/mouse and supported evaluate
operations, suppressing nested duplicates; see the [integration approach](NATURAL_WORKFLOW_APPROACH.md). They record
normal actions and finalize proof during action completion/`observe_state()`.
`fill_many` reports each actual inner fill/select through the same recorder; it is
executed once, not rewritten into an invented trace. Subgoals such as
`open_form`, `fill_form`, `submit_form` may remain in one scope when they act on the
same observed form. Newly opened forms are distinguished from other visible
forms. Flows without forms may use a shared task goal. Unrelated tasks, unsupported
actions, explicit component/workflow execution and origin changes end the scope.

No model call is made while only an uncertain mutation/UI result is available.
The original authorized browser action still executes once and keeps its result
contract. Model failure cannot trigger an automatic retry of the browser actions.

## How a result is discovered

`core/observed_readback.py` implements JSON HTTP and Socket.IO/Sails transport
observation. It has no business entity names or application-specific endpoints.

1. Observe successful same-origin GET responses containing arrays of objects with
   unique `id` fields. Capture collection snapshots and authorization in memory.
2. Refresh already observed GET bindings and freeze the resulting baseline before the scope's first action. Same-origin SPA navigation retains the bounded read catalogue; another origin clears it.
3. Observe one successful POST and its correlated returned object/ID. Socket.IO
   responses must match both connection and acknowledgement ID.
4. Map each observed input parameter to one unique string field in the actual
   submitted JSON. Nested bodies, sensitive fields, ambiguous mappings and input
   transformations are unsupported.
5. Independently repeat an **already observed** GET and inspect its learned JSON
   array path. Do not invent a route from a returned ID or mutation endpoint.
6. Require one new matching row, the same acknowledged ID, matching parameters and
   matching submitted/ownership fields. Missing fields, duplicate matching rows,
   old IDs, failed reads and multiple mutations cannot prove completion.

Embedded arrays are supported: a POST to a nested collection can be checked
against that collection in an observed parent GET. Candidate collection labels
come from observed JSON keys/REST resource paths; they are not manually configured
business facts. On the live AUT, the runtime learned `projects` and `lists` and
produced `projects_created` / `lists_created` evidence respectively.

The LLM receives only the existing privacy index: ordered action/target/parameter
references, structural target contracts and verified boolean evidence. It names
and describes the workflow, selects source steps and condition references, and
explains input purposes. Existing schema/grounding/lifecycle checks still apply.
The program's independent read, not the model's prose, establishes the fact.

## Replay and production task scheduling

The repository entry stores a versioned `automatic_contract` alongside the
standard `workflow/1` definition. It contains structural/hash target identities,
the collection/JSON-array path and parameter-to-payload field mapping. It contains
no old URL, selector, input value, authorization header or credential.

Replay binds unique current controls by the learned structural/hash identity.
Controls that appear after opening a popup resolve at their actual step. Its read
adapter binds to **freshly observed** collection reads in the current page. It
cannot simply reuse an old site's URL. A new observed binding invalidates its
previous replay qualification and requires controlled revalidation; history is
retained. Ambiguous/missing controls and read contracts fail closed.

The lower-level API is:

```python
from core.workflow_objects import ReplayPermit, digest

# Navigate/observe the current environment before requesting a replay.
automatic = driver.page_objects.automatic
permit = ReplayPermit(digest(current_origin), isolated=True)
automatic.replay(po_id, parameters={'p0': 'New input'}, permit=permit)
```

The production `strategies.workflow_tasks.submit_workflow_goal` also supports this
path by omitting `bindings` and `adapters`:

```python
submit_workflow_goal(
    runtime, goal='Authorized observation task', aut=current_origin,
    explore=ordinary_exploration, parameters=lambda: {},
)

# After controlled verification, a subsequent task may match the learned name.
submit_workflow_goal(
    runtime, goal='Authorized reuse task', aut=current_origin,
    name=learned_po_name, permit=permit,
    parameters=lambda: {'p0': 'New input'}, explore=ordinary_exploration,
)
```

The existing PlanTree scheduler updates task status/resources using independently
observed results. Matched replay does not invoke exploration as a fallback after
partial effects. First controlled verification does not count as successful reuse.
The explicit task API still supplies its task, desired values and replay permission.
The optional normal-crawler policy now also considers uniquely visible learned
entry controls and fresh read bindings, creates a PlanTree input-variation task,
and attempts controlled qualification before a later reuse. It is bounded to two
opportunities per learned method and stops after failure. Matching an ordinary
already executed prefix can instead complete only its final planned action.
Neither path invents selectors or uses the model's name as execution authority.
Both require an origin-bound `PO_AUTO_REPLAY_ORIGIN` plus either
`PO_AUTO_REPLAY_ISOLATED=1` or `PO_AUTO_REPLAY_AUTHORIZED=1`; generation alone
never grants that permit. See the linked approach for scope and limitations.

## Safety, budgets and limits

Socket connections must also be same-origin before their frames or authorization
headers can contribute evidence. Observed GETs must be same-origin, have no userinfo/fragment and not target
sensitive or known mutating endpoints. Unknown query strings are rejected; the
observed Socket.IO/Sails `subscribe=true|false` flag is preserved exactly. Redirects
are disabled during independent reads, preventing forwarding authorization to
another origin. This supports collection APIs whose GET operations are reads;
it is not a verifier for arbitrary server-side GET semantics.

In the learning/runtime path, headers, bodies, route instances and values stay in
bounded process memory; evaluation-only SQL reports separately retain synthetic
resource names and IDs. No
sensitive automatic workflow is learned. Login, account operations and password
changes retain the explicit isolated-secret/adaptor path. Unknown outcomes abstain;
there is no success-toast, closed-form or HTTP-2xx shortcut.

Bounds include 16 read bindings, 32 completed mutations, 64 pending responses/acks,
8 socket listeners, 256 KiB JSON bodies, 256 rows per collection, nesting depth 4,
128 source actions, four GET probes per verification attempt, at most three
attempts per observed mutation and two seconds per GET. Replay passively waits at
most one second for the write acknowledgement. Model timeout/retry/cache/call caps
remain those of `WorkflowGenerator`. Replacing a runtime detaches previous network
listeners. New automatic scopes never bridge an unrecorded component replay.

This version automatically proves **single-POST creation** for flat JSON/string
input fields with `id`-based readback. PATCH/update, DELETE, authentication, file
uploads, GraphQL POST reads, binary/custom socket protocols, `_id`-only records,
branches/loops, arbitrary transformations, automatic rollback and general oracle
invention are unsupported. Native supported actions remain click/fill/press/select;
DOM/class changes that alter learned identity require re-observation/revalidation.

See the linked evidence for HTTP browser fixtures, actual Socket.IO AUT tests,
model transcripts, independent SQL ID checks and retained failures.
