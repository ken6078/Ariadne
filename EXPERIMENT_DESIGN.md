# Evidence-aware page object evaluation

Status: prospective protocol plus a newly collected diagnostic pilot. The requested
confirmatory comparison is **not complete**. Pilot observations must not be
pooled with future confirmatory trials or historical reports. Study version:
2026-12-06; application: 4gaBoards 3.1.9-coverage. Exact image, commit, source and
SQL hashes are retained in `RAW_RESULTS/evidence_evaluation_20261206/`.

## Research questions and estimands

RQ1: Can unchanged generic TraceAnalyzer/POGenerator represent and replay Add
Project, Add Board and Add List on unseen compatible component instances?
RQ2: Does learned reuse improve verified completion or reduce total execution
cost relative to original CovWebAgent and ComponentInteractionMemory?
RQ3: What changes when semantic matching/rebinding, runtime persistence evidence,
or persistent-open completion is removed?
RQ4: Does the system abstain safely when UI acknowledgement and persistence disagree?

Primary outcomes: paired verified warm task completion and cold-plus-warm total
wall time. Secondary outcomes: reuse, fallback, browser attempts, JavaScript
calls, navigation, learning, replay, actual provider token usage, false acceptance,
false rejection, and safety classifications. No coverage or cross-application
claim is an estimand of this study.

## Methods and necessary isolation checks

| Group | ComponentInteractionMemory | PO recording/generation/reuse | Exploration |
|---|---|---|---|
| A original | Off, including reads and writes | All off | Original production policy |
| B memory | Existing suggestions and step plans | All off | Same original policy |
| C proposed | Existing fallback memory retained | All on, context/rebinding/lifecycle/API evidence | Same original fallback |

A/B/C must invoke production `main.run`, Observer, PlanTree and Executor. Task
files specify semantic goals and data; no Playwright workflow may complete a task.
Audit actual runtime and events, not environment labels alone. Prove A has zero
memory reads/writes and zero PO activity; prove B has no PO runtime and warm
memory hits when available; preserve zero-hit trials. Cold B/C sessions transfer
only the assigned learned artifact into a fresh warm browser. A performs the same
cold and warm goals with no transfer. Repositories start empty for each independent
pair, not each warm phase. Memory persistence/transfer must be verified explicitly.

Current blocking evidence: `strategies/form_tasks.py` unconditionally dereferences
`driver.page_objects.form`; all three PO flags off makes `create_runtime` return
None. Its baseline completion predicate additionally requires a closed form,
which incorrectly rejects successful persistent-open Add List. Setting
`COMPONENT_MEMORY_ENABLED` only controls the dropdown task adapter; it does not
disable the form-task or general exploration memory paths.
Existing experiment instrumentation can suppress memory calls, but the natural
exploration worker fixes its instrumentation group to C. Prior experiment A/B/C
labels denote different methods and cannot be reused. These facts preclude
reporting the existing task harness as a valid requested A/B/C comparison.
Correcting experiment task adapters and demonstrating parity would be needed
before confirmatory collection; core PO algorithms must remain frozen.

## Workflow evidence and generalization boundaries

| Workflow | Source lifecycle | Unseen instance and context | Current limit |
|---|---|---|---|
| Add Project | Dialog closes, new project route | New browser, different name and new resource ID | One application/version |
| Add Board | Dialog closes, new board route | New browser/name/resource ID | Source-selected project is fixed; no arbitrary-parent transfer claim |
| Add List | Owned form stays open and resets | New browser/name/resource ID; explicit different board | API verifies both parents; SQL verifies board relationship |

Inspected real source/replay captures, retained workflow inventory, and the
application source copied from the fresh Docker image. Historical inventory
`docs/experiments/application_exploration/WORKFLOW_INVENTORY.md` shows successful
Add Card and project settings edits. Add Card is another persistent-open creation
form, not a new lifecycle. Project settings is structurally distinct (always
exposed Save/PATCH), but the existing POST/new-ID learning bridge and persistence
adapters do not support its benchmark oracle/contract. Profile forms include
sensitive fields. None is promoted to a fourth benchmark without new qualification
and oracle evidence. No workflow or supporting algorithm is invented.

## Experiment A: generation and generalization

Each source: restore original SQL, empty PO/memory, fresh process/context, normal
admin/root exploration, identical 3-minute/80-step ceiling, passive native trace,
automatic existing `learn_phase`. Retain every segmented trace and the full action
stream so unsegmented positives can be annotated. Audit generated schema, steps,
lineage, parameter placeholders, native execution and API/SQL correlation. Source exploration chooses its own values; some fixed synthetic boundary values
repeat across source runs. Warm values are distinct by assignment. Thus the
requested across-trial input-diversity control is not fully met in this pilot. No
manual repair of generated definitions. Each selected contract replays on an
unseen instance using different data. Target board is explicit; board parent
selection remains the observed fixed precondition.

Restore the *post-source* SQL dump before each independent warm trial so learned
parents still exist; this is not the original pre-cold snapshot. Hash both. Within
a future A/B/C block, pre-cold bytes must match across methods and warm fixtures
must be constructed symmetrically. API and PostgreSQL checks must agree on new
ID, intended values and parent. Count incomplete, missing and zero candidates.

Annotation packet: complete action streams and trace/definition packets plus two
separate unreviewed templates. Two independent human reviewers should label
eligible windows before seeing predictions; implementing agent is not gold.
Review definitions for trace fidelity, input abstraction, ownership, context and
completion. Freeze separate reviews, calculate agreement/kappa, adjudicate and
retain originals. Recall denominator includes manually identified unsegmented
windows. No independent labels currently exist; precision, recall and accuracy
are N/A until reviews arrive.

| Metric | Numerator / denominator |
|---|---|
| Trace capture | Readable native/evidence captures / all launched sources and replays (separate scopes) |
| Qualification precision | Independently eligible predicted windows / all predicted windows |
| Qualification recall | Predicted independently eligible windows / all independently eligible windows, including missed segmentation |
| Generation success | Schema-valid generated contracts / qualified source opportunities, with deduplication reported separately |
| Generation accuracy | Independently correct definitions / all generated definitions reviewed |
| Parameter accuracy | Correct parameter mappings / all required mappings annotated |
| Reuse success | Replay succeeded AND evaluator API/SQL match / all assigned warm opportunities; also report per attempt |
| False acceptance | Runtime accepts but evaluator contradicts / exercised invalid opportunities; report unknown oracle separately |
| False rejection | Independently compatible and feasible opportunity rejected / independently valid opportunities |

Do not use generator predictions as ground truth. UI reset alone is not success.
Fallback completion never becomes successful PO reuse.

## Experiment B: randomized paired comparison

Initial target: 20 independent paired blocks per workflow, each with A/B/C and
cold/warm phases (360 phase executions minimum). Fix task names, desired fields,
parent topology, browser version/configuration, account role and equal step/time
budgets within each block. Names differ across blocks and cold/warm phases;
methods within a paired task receive identical names after snapshot restoration.
Use explicit parent IDs and independent context checks. Fresh seeded fixture
IDs can differ across independent blocks; hash the block snapshot and restore
those identical bytes across all methods. No concurrently shared writable DB.

Random seed 20261206; permute block order and method order, balancing six method
permutations as closely as possible. Retain allocation before running. Abort
confirmatory analysis on method isolation failure, not ordinary task failures.
All task failures, timeouts and zero candidates remain intention-to-treat failures.
Infrastructure failures are separately classified, retained, and never silently
replaced; sensitivity analysis may distinguish them under a frozen rule.

Record setup, navigation, browser task, post-run learning, oracle and end-to-end
wall time separately. Use monotonic clocks. Task duration includes navigation;
never add navigation twice. Total cold includes learning and incurred orchestration
cost. Also report whole experiment wall time including restoration, keeping this
scope separate from agent efficiency. JavaScript evaluations are separate from
public browser action attempts; nested/native instrumentation is not a count of
unique physical gestures. Unknown provider usage is null, not zero. Rules-only
zero tokens cannot support LLM savings.

Pilot paired time differences determine SD. Prespecify a smallest meaningful
relative total-cost reduction (10% of original pilot mean is a proposed planning
value, not an observed effect), alpha .05 and power .80. Normal planning estimate:
N >= ((z_(1-alpha/2)+z_power)*SD_difference/delta)^2, at least 20; adjust alpha for
co-primary/multiple comparisons, validate by simulation. Binary completion power
requires pilot discordance probabilities and exact McNemar simulation; marginal
rates alone are insufficient. A valid A/B pilot is absent, so required N is unknown.
Do not manufacture SD or expected improvement from PO-only replay times.

Break-even reuses = ceil((cold_C-cold_baseline)/(warm_baseline-warm_C)), floored
at zero, only for positive measured warm saving. Calculate separately for wall
seconds, actions, tokens and monetary cost; include uncertainty by resampling
whole pairs. If total cost is higher at observed reuse volume, claim no efficiency
improvement. If warm saving <= 0, no finite amortization point is established.

## Experiment C: isolated ablations

Compare full C with: (1) strict matching and original locators, disabling semantic
adaptation/dynamic field rebinding; (2) UI-only runtime completion with runtime
API/SQL evidence removed but evaluator API/SQL retained; (3) dialog-only completion,
disabling persistent-open acceptance. Freeze every unrelated behavior. Run paired
restored-state trials on compatible and incompatible contexts, including failures.
Log attempted and successful reuse, false acceptance/rejection, detection,
completion and fallback at pre-fallback boundary and final boundary separately.

Pilot uses existing form `strict=True` path via FORM_EXPERIMENT_GROUP=C, compared
with D/full. This retains explicit API-backed parent binding and semantic opener
lookup. It is a **partial strict-path diagnostic**, not proof that all semantic
matching/dynamic rebinding was disabled. No-independent-oracle and dialog-only
ablations currently have no validated isolated switch; absent results stay N/A.
Setting readback to 'verified' would confound navigation and safety guards and is
not a valid implementation of those ablations.

## Experiment D: failures and recovery

| Family | Controlled injection / required evidence |
|---|---|
| Empty form | Empty all values; real submit, validation and no mutation |
| Missing required | Omit a required field; distinguish pre-dispatch contract rejection from application validation |
| Optimistic ack | Intercept actual list Socket.IO POST, return fabricated success without forwarding |
| HTTP/application 500 | Intercept same request, return statusCode 500 failure ack; labelled application transport fault |
| Network timeout | Withhold mutation acknowledgement and forwarding; leave GET/SQL oracles available |
| Ambiguous owner | Expose two genuine eligible owners or a verified controlled duplicate; check pre-fill rejection |
| Missing option | Use a real select-bearing contract and remove desired option; not applicable to one-textfield list form |
| Wrong parent | Supply mismatching explicit context; check no wrong-parent mutation |
| Exception after dispatch | Throw after proven outgoing dispatch, resolve possible commit by API/SQL before recovery |
| Partial submission | Use a genuine multi-required-field contract; distinguish from empty single-field submission |

New pilot exercises only the three implemented transport families, three repeats
each, all against Add List from source 1. They do not estimate population safety
or full-system failure coverage. HTTP 500 is a Socket.IO application response,
not an HTTP response packet. A withheld request/ack is a deterministic timeout
simulation, not a live packet-loss distribution. Fault is exercised only if its
counter is exactly one. Record non-exercised assignments and injector failures.

Classify correct rejection (confirmed noncommit), correct uncertainty (cannot
resolve persistence), false acceptance, false rejection, safe fallback and
potential duplicate write. SQL/API absence plus suppression allows evaluator
noncommit classification even if runtime remains uncertain. Never retry uncertain
writes; restore only after both evaluator reads resolve state. More than one new
matching resource is a duplicate signal, not success. A no-write check is scoped
to the assigned operation, not proof of no collateral changes.

## Statistical analysis and units

Report n, numerator/denominator, mean, median, sample SD and 95% intervals per
workflow/method/phase. Wilson CIs for proportions; paired bootstrap CIs for risk
and cost differences, resampling independent blocks (not actions/definitions).
Exact McNemar for paired binary completion; paired sign permutation for mean
cost difference where exchangeability is defensible, with paired median/Wilcoxon
sensitivity under its assumptions. Cohen dz and absolute/relative paired cost
changes supplement p-values. Holm correction within each prespecified family
(workflows x A/C and B/C contrasts; ablations separately). Report missingness,
intention-to-treat timeouts at execution ceiling and successful-only timing as a
clearly selected sensitivity analysis. Do not infer efficiency by dropping failures.

Pilot n=3 allows descriptive SD/intervals but unstable variance estimates. A
zero-width bootstrap interval on identical outcomes is not proof of no uncertainty;
report Wilson intervals too. No confirmatory p-values are reported from this pilot.
Different executions are independent run units, different resources are component
instances, three workflows are contracts, and the single application/version is
one design. Shared-source warm replays/fault repetitions are clustered. Do not
present generated duplicate definitions or repeated fixtures as new application designs.

## Reproduction and integrity

Prepare disposable fixture and collect pilot:

```sh
.venv/bin/python -m experiments.application_exploration.prepare \
  --output RAW_RESULTS/new-study --port 3390 --prefix evidence-new-study
.venv/bin/python -m experiments.evidence_evaluation.campaign \
  RAW_RESULTS/new-study --sources 3 --failure-repeats 3
.venv/bin/python -m experiments.evidence_evaluation.dialog_followup RAW_RESULTS/new-study
.venv/bin/python -m experiments.evidence_evaluation.review RAW_RESULTS/new-study
.venv/bin/python -m experiments.evidence_evaluation.audit RAW_RESULTS/new-study
.venv/bin/python -m experiments.evidence_evaluation.report RAW_RESULTS/new-study
.venv/bin/python -m experiments.application_exploration.cleanup RAW_RESULTS/new-study
```

Use a new empty destination and unique prefix/free port. Never reset an existing
user stack. Preserve native ZIPs, actions/snapshots, failed phases, configurations,
SQL dumps, API and SQL reads, process exit/timeout, seed/order, browser version,
image digest, source hashes and annotation history. Full raw data is local and
contains synthetic fixture values. Historical evidence remains background only. The diagnostic driver/auditor were
refined during collection; this is an additional reason to exclude this pilot
from confirmatory inference. All production hashes remained frozen.
