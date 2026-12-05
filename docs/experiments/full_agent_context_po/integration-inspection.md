# Inspection and integration boundaries

The prior component report is preserved in
`experiments/full_agent_context_po/PREVIOUS_RESULT.md`. Its local HTTP/SQLite
application is not imported by the new runner or worker.

The original agent enters `main.run`, builds `AppRuntime` through
`infrastructure/dependency_injector.py`, observes browser state, and dispatches
`main._reason_and_act`. The existing `strategies/dropdown_tasks.py` branch supplies
the task-conditioned production interface used by the earlier full-agent Dropdown
experiments. It accepts semantic goals and starting URLs, discovers live controls,
and uses the production browser driver; the evaluator never supplies movement
selectors or click sequences.

The existing task branch called TaskOrchestrator but selected the first pending
goal independently. Integration now selects a pending goal from the planner's
returned path, requires its goal resource, reads task parameters from that resource,
updates the production Sitemap before and after the task, publishes an outcome
resource, records PlanTree status feedback, and appends unsuccessful task evidence
to the existing feedback buffer. These operations are shared by all three groups.
This remains a constrained goal interface, not unrestricted agent task discovery.

`ComponentInteractionMemory` stores the actual observed two-step recipe. Group A
keeps this implementation and its original browser/JavaScript executor. The earlier
`experiments/po_reuse/worker.instrument('A')` disabled memory, so the new worker
uses that instrumentation with its memory-disabling ablation turned off. A's PO
flags are all zero; actual cold learning and warm memory attempts are audited.

Strict PO uses the retained `experiments/context_po/baseline` runtime and repository,
including exact feature matching and global unreliable flags after failed replay.
Current PO uses `core/page_objects.py`, `core/dropdown_objects.py` and
`core/po_context.py`, including bounded compatibility, live binding, causal failure
classes, scoped exclusions and persistence uncertainty. `core/po_runtime.py` selects
the runtime explicitly through `PO_RUNTIME_POLICY`; it introduces no PO algorithm.
The matching, generation, analysis and original memory sources are unchanged from
HEAD, with hashes recorded in every collection manifest.

For C, the existing optional persistence contract receives a 4gaBoards application
adapter. The adapter performs authenticated HTTP reads of the card and its board's
lists and checks the selected list name. Unknown or failed readback returns
uncertain. It never calls the evaluation SQL helpers. A/B preserve their original
UI acceptance behavior; their task status can therefore disagree with independent
SQL under the optimistic fault. Evaluation marks such tasks unsuccessful.

The prior full-agent harness supplied the existing Environment API seeding,
PostgreSQL snapshot/restore, coverage collection, task-goal submission and native
browser tracing. The new harness retains those mechanisms. Frozen Strict PO also
receives generation/replay instrumentation, and all groups record planner calls,
structured observations, resource changes, Sitemap fingerprints, status feedback,
executor calls and public browser API attempts.

The production path for C is:

```mermaid
flowchart TD
    P[TaskOrchestrator + PlanTree + goal resources] --> O[Production Observer + Sitemap]
    O --> M[PO candidate matching]
    M --> C[Existing compatibility decision]
    C --> B[Live binding and conditional rebinding]
    B --> E[Production browser Executor]
    E --> V[DOM postcondition validation]
    V --> R[Application API persistence readback]
    R --> F[Repository history + PlanTree feedback]
    C --> X[Original memory / live exploration fallback]
    V --> X
    R --> U[Uncertain mutation: abstain without repeat]
    X --> E
```

Independent PostgreSQL reads occur at the primary boundary, after each task, and
after the worker exits. They score outcomes and do not route runtime decisions.

Fault injection reuses the previous MutationObserver and event-suppression approach
on the actual production DOM. Browser exceptions affect the actual Page/Locator and
JavaScript click APIs reached by replay. The production application sends card
updates through Socket.IO; a WebSocket send interceptor drops the real warm card
PATCH and fabricates its protocol acknowledgement for the persistence condition.
The excluded development pilot initially failed to execute the init script, which
was caught by database/fault evidence checks and fixed before confirmatory runs.

Equivalent portal-role adaptation is tested in the real app. Semantic title
formatting remains component-level evidence because the existing production task
observer uses exact semantic goal discovery. The real selector mutation also adds
an option role where the application originally had none; rejection under the
unchanged interactive-shape policy is an experimental result, not a reason to
weaken the policy or replace the app with the old component fixture.

The initial collection also exposed a fallback confound: the strategy borrowed the selected PO runtime's binder and validation. All of that collection was stopped and retained under `pilots/excluded-treatment-coupled-fallback`. The final strategy uses the same live production binder in every arm and validates successful exploration through task-level action evidence and the shared live postcondition, while honoring C's persistence uncertainty. A failed PO trace never becomes a successful reuse when exploration recovers.
