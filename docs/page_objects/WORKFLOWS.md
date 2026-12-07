# Grounded workflow POs (workflow/1)

**Ordinary-crawler status:** the [new natural integration acceptance](workflow_evidence/20261207-natural-integration/README.md)
passes the browser-observed profile: one live-model workflow, controlled qualification,
and two corroborated normal-planner reuses. DOM-only still fails. The feature remains
experimental and off by default; this is scoped evidence for isolated 4gaBoards,
not a general-site, general-function or performance claim. The earlier
[natural exploration failure](workflow_evidence/20261207-natural-crawler/README.md)
is retained as historical evidence.

The optional workflow path uses one generator, validator, repository and executor
for different linear operations. The model proposes complete contiguous scopes,
names/descriptions, input purposes, ordered source action/target references and
observed condition references. It can return zero or multiple candidates. It does
not emit selectors, URLs, executable code, lifecycle status or confidence scores.

The opt-in [automatic observation path](AUTOMATIC_WORKFLOWS.md) can now discover
restricted JSON creation evidence from normal driver traffic without a configured
business readback adapter. It has separate bounds and abstains outside that contract.

`PO_GENERATOR_MODE=rules` is the default. Existing component definitions and
sensitive guards remain supported. This is an explicit task/adapter integration,
not autonomous discovery of business-result oracles on arbitrary websites.

## Configuration

```bash
export PO_TRACE_ENABLED=1
export PO_GENERATION_ENABLED=1
export PO_REUSE_ENABLED=1
export PO_GENERATOR_MODE=llm       # rules | llm | hybrid; default rules
export PO_RUNTIME_POLICY=context  # strict remains supported
export PO_DIRECTORY=output/my-new-workflow-run
export LLM_PROVIDER=openai        # existing openai / gemini backend
export LLM_MODEL=gpt-4o-mini      # choose the provider's configured model
export PO_LLM_TIMEOUT=20          # caller wall-clock seconds; maximum 120
export PO_LLM_RETRIES=1           # at most 2 retries
export PO_LLM_MAX_CALLS=8          # total attempts per runtime; maximum 100
```

Use the existing provider credentials (`OPENAI_API_KEY` or `GEMINI_API_KEY`). The
workflow service initializes the shared `_build_backend()` independently from
`LLM_CLASSIFY`, `LLM_FILL`, `LLM_DIAGNOSTIC`, and `LLM_PLANNING`. All may remain off.
Inject `WorkflowGenerator(backend)` for offline tests; the backend implements the
existing `chat(system, user, temperature=..., max_tokens=...)` interface.

`PO_GENERATION_ENABLED=0` prevents generation calls and candidate storage.
Generation never initiates replay. `PO_REUSE_ENABLED` gates scheduler retrieval;
explicit `workflow.replay()` is a controlled validation API requiring a permit.
In hybrid mode an unavailable/invalid model can fall back only when actual legacy
component evidence qualifies. A workflow index alone cannot qualify a legacy
form. Repository `generation_sources` records whether each generated definition
came from rules or the model; the workflow report also records fallback.

The in-memory cache key includes the sanitized index (excluding its per-recording
UUID), workflow schema content, prompt version, provider and model configuration.
Equivalent recordings keep new source lineage without another model call. A
runtime allows one in-flight backend request; a timed-out request is not cancelled
inside the provider SDK and no further worker is created while it is outstanding.
Completed provider errors/invalid JSON have bounded retries. No raw response,
exception message or prompt log is persisted; diagnostics retain only error type
and HTTP status. Reuse reads repository definitions
and makes no model call. Storage is single-worker, as for existing component POs.

## Production path and interfaces

Existing semantic form tasks in `PO_GENERATOR_MODE=llm` also record their real
exploration through `WorkflowRuntime.dispatch` and an independent readback adapter,
bypassing the old form qualification/template. Already-open forms are covered by
a scheduler regression. This path discovers source aliases as targets are observed.
Rules mode and existing hybrid component fallback keep the original form path;
explicit workflow tasks provide controlled workflow reuse.

The existing path was inspected through `main._reason_and_act`, semantic form and
dropdown task scheduling, `TaskOrchestrator` / `TaskGraph` / `ResourcePool`,
`capture_structured_observer_snapshot`, `observe_and_fingerprint`,
`PlaywrightDriver.execute`, `PageObjectRuntime` and the component runtimes. Form
observation compilation also feeds the post-run `experiments/trace_to_po` bridge.
The component generators require their particular validated shapes; the new
workflow entry deliberately does not invoke `FormAnalyzer.qualifies`.

New production tasks use `strategies.workflow_tasks.submit_workflow_goal` with:

- An already authorized exploration callback, issuing real driver commands.
- Factories for fresh observed target bindings, runtime parameters and adapters.
- A stable AUT/environment identity, plus an explicit replay permit when needed.
- An optional learned workflow name for repository retrieval.

`main._reason_and_act` dispatches these pending nodes through the existing planner.
The outcome updates the same planning tree and resource pool. Successful task
completion comes from independent observed business evidence, even when the
model is unavailable; candidates themselves never count as task completion or
successful PO reuse. Failed/uncertain replay does not automatically rerun the
exploration callback, avoiding duplicate writes.

The lower-level interface is `driver.page_objects.workflow.operation(...)`:

```python
from agent_framework import ActionCommand
from core.workflow_objects import ReplayPermit, digest

bindings = {
    't0': page.get_by_label('Title', exact=True),
    't1': page.get_by_role('button', name='Create', exact=True),
}

def explore():
    driver.execute(ActionCommand('task', 'fill', {
        'workflow_target': 't0', 'workflow_parameter': 'p0'}))
    driver.execute(ActionCommand('task', 'click', {'workflow_target': 't1'}))

candidates = driver.page_objects.workflow.operation(
    explore, bindings=bindings, parameters={'p0': 'New record'},
    adapters={'application': independent_adapter}, aut='isolated-fixture-instance')

# Separate, explicitly controlled validation. Obtain fresh bindings, parameters
# and a fresh adapter/baseline for the next task before calling replay.
permit = ReplayPermit(digest('isolated-fixture-instance'), isolated=True)
# workflow.replay(candidate, bindings=..., parameters=..., adapters=...,
#                 aut='isolated-fixture-instance', permit=permit)
```

Bindings are trusted task-supplied Locators (or Locator factories) from current
observations. They resolve uniquely at each actual step, including controls that
only exist after a popup opens. The runtime checks the recorded tag/type/role and
sensitivity contract, visibility and enabled state, pins the observed node with a
temporary attribute, then calls the existing driver `_execute`. Fill/select also
check the actual resulting input value in memory. Unknown actions and command
fields are rejected before dispatch. Task adapters own semantic target assignment;
this version does not infer field identity from opaque aliases or repair locators.

Unscoped legacy exploration keeps its existing component recording behavior.
Workflow scopes require explicit parameter aliases (`pN`) and target aliases
(`tN`); raw historical traces lacking these safe references cannot be recovered by
asking the model to guess. Inside explicit WorkflowRuntime scopes, direct Playwright calls still require
`driver.execute` to become source actions. The separate opt-in automatic path
now captures supported direct APIs and JavaScript operations through browser hooks;
see [the integration approach](NATURAL_WORKFLOW_APPROACH.md). Callback and adapter implementations are
trusted Python application integration, never code returned by the model.

`POGenerator.generate_many` is the formal gated dispatch used by current component
runtimes and workflows. `POGenerator.generate` remains the existing pure rule
compiler API. Strict policy uses the retained strict executor and a repository
adapter that preserves strict matching/quarantine for legacy entries while safely
skipping workflows. Frozen baseline files and historical experiment results were
not edited.

## Evidence, privacy and validation

The core index is an allowlisted projection built at the driver boundary **before**
legacy recording. It contains source action IDs, supported action types, observed
structural target contracts, parameter IDs with secret/nonsecret types, and
boolean adapter facts with exact action boundaries and coverage. It contains no
input values, credentials, secret handles, labels, page text, selectors, HTML,
URLs, request bodies, screenshots, model error strings or arbitrary metadata.
Page-controlled labels can themselves contain secrets or prompt injection, so they
are omitted rather than passed through an unreliable text-redaction heuristic.
The system prompt also explicitly treats all supplied data as untrusted data.
Prompt v2 exposes only true adapter facts eligible for the restricted condition
contract, while the persisted source retains all observations. Unsupported
predicates remain rejected.

The model may select only existing actions in original contiguous order, with the
same source target/parameter bindings. Conditions have only the `is_true`
predicate and a supplied evidence reference. No JavaScript/Python/eval, arbitrary
expressions, invented predicates or unobserved success facts are accepted. A
business fact must cover exactly the selected source scope, at its final action;
a precondition must be observed before its first action. The schema and semantic
grounding are rerun when saving/loading/executing a definition. IDs, source digest,
step counts, observed-result measures and lifecycle are computed in core.

Adapters declare static fact identifiers with these distinct kinds:

| Kind | Meaning | Sufficient for verified/reusable? |
| --- | --- | --- |
| Action execution | Driver succeeded; input assignments also matched | No |
| `ui` | A separately observed UI state changed | No |
| `business` | Independent, correlated result readback | Required |
| `precondition` | State required before the operation | Required |

An adapter exposes `facts`, `before()` and `after()`. Both methods return the
complete declared map of booleans. `before()` establishes a fresh baseline;
`after()` correlates expected inputs and resource/account identity against an
independent read. The adapter is the trust boundary: a reader returning true just
because of HTTP 2xx, a click, a closed dialog or a success toast is invalid.
`core/workflow_persistence.ReadbackEvidence` adapts existing independent creation
readers in `core/form_persistence.py`. AUT routes remain outside the generator.

Lifecycle:

1. `proposed`: schema/grounding valid, but lacks complete independent outcome
   evidence. Stored for inspection, not eligible for replay or matching.
2. `validated`: source has true precondition and scoped independent business
   result evidence. Eligible only for explicit controlled replay, not reuse lookup.
3. `replay-verified`: controlled replay passes all operations and fresh independent
   postconditions. Only then can `match_workflow` retrieve it in that environment.

First validation and first verification in a new AUT do not increment successful
reuse. A later successful replay in an already verified environment does. Histories
and replay trace IDs are retained separately. `match_workflow` uses canonical
semantic name discovery plus verified context, never legacy feature/confidence
assumptions. A different AUT has no automatic match: supply fresh observed
bindings, matching structural contracts, independent adapters and a matching
permit, then verify there. Definitions carry no old selector or URL to reuse.

For login/password operations, supply `SecretRef()` instances and an in-memory
resolver keyed by the generated handles. Handles are generated independently of
the secret and never serialized. Only the action executor resolves the value when
needed; its command/result errors are not exposed to the recorder/model. Sensitive
workflow observation **and** replay require a matching `ReplayPermit(...,
isolated=True)`. An authorized-task permit without isolation is insufficient for
secret inputs. Existing component sensitive guards remain unchanged. Do not put
credentials in goal names, adapter fact identifiers or application logs.

The fixture login adapter independently reads the authenticated identity. Password
verification uses a disposable test account and detached HTTP cookie jars: the new
credential must authenticate as the expected account and the old credential must
fail. Those checks do not replace cookies in the active browser session. The
server/account is destroyed after each test. Production password adapters must
provide equivalent isolation; no generic toast-based password verifier exists.

## Reproduction and observed results

Run offline contract and real browser tests (Playwright Chromium installed):

```bash
.venv/bin/python -m pytest tests/test_workflow_objects.py tests/test_workflow_objects_browser.py -q

# Choose a fresh directory; the artifact-producing cases refuse to overwrite it.
WORKFLOW_FIXTURE_OUTPUT=/tmp/workflow-fixtures-new \
  .venv/bin/python -m pytest tests/test_workflow_objects_browser.py::test_generation_controlled_validation_and_reuse -q

# Safe post-run index bridge. This generates candidates; it never replays.
PO_GENERATION_ENABLED=1 PO_GENERATOR_MODE=llm \
  .venv/bin/python -m experiments.trace_to_po.analyze \
  /path/to/safe-workflow-trace.json /tmp/workflow-bridge-new --workflow-index

# Disposable real AUT; new directory required. Default injects an offline model.
.venv/bin/python -m examples.page_objects.evaluate_workflow_live \
  --output /tmp/workflow-aut-new
# Add --live-model to test the configured provider instead of the offline model.
```

The initial [2026-12-07 evidence](workflow_evidence/20261207/README.md) distinguishes
offline model contract tests, actual HTTP/Chromium fixture execution, and its
unsuccessful real AUT setup attempt. The subsequent [real 4gaBoards evaluation](workflow_evidence/20261207-real-aut/README.md)
passed Project and List generation with actual gpt-4o-mini, persisted retrieval,
three warm reuses per function, independent API/SQL results and negative cases.
It establishes functional reuse; task latency was approximately the same as a
prewritten three-action script. No autonomous planning speedup is established.
The fixture has three distinct operation shapes through one generator: creation
with native select/date inputs; login with Enter; password change with an opening
Settings click. Each case substitutes parameters, rebinds live targets, validates
once, then reuses once without another model call.

Full sanitized examples, including source indices and provenance:

- [Creation PO](workflow_evidence/20261207/browser-fixtures/create/example.workflow.json)
- [Login PO](workflow_evidence/20261207/browser-fixtures/login/example.workflow.json)
- [Password change PO](workflow_evidence/20261207/browser-fixtures/change/example.workflow.json)

## Boundaries

`workflow/1` supports linear contiguous workflows using `click`, `fill`,
`select_option`, and `press` (Enter, Tab, Escape, ArrowDown, ArrowUp), subject to
unique live bindings and allowlisted structural contracts. Native date inputs
are fills; a custom dropdown/calendar is supported only if its observed operations
use those actions and targets. Branches, loops, navigation commands, arbitrary key
chords, uploads, batch fill, executable predicates, automatic rollback, concurrent
repository writers, oracle discovery beyond the supported observed-creation contract and autonomous cross-AUT locator
repair are unsupported. Source traces are limited to 128 actions and candidates
to 8 per response. The model's semantic prose is annotation; it cannot authorize
execution or prove a business fact. API and test-adapter correctness remains an
integration responsibility. Offline model tests establish the validation contract,
not the semantic quality of an actual provider on arbitrary applications.
