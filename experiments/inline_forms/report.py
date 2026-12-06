"""Write the experiment report from audited source/replay artifacts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from experiments.inline_forms.audit import read
from experiments.po_reuse.evaluate import write


def report(dest):
    m=read(dest/'metrics.json');a=read(dest/'audit.json');v=read(dest/'validation.json')
    assert len(a)==5 and all(x['verified'] for x in a)
    definitions=[read(dest/'examples'/str(n)/'generated-po.json') for n in range(1,6)]
    normalized=[]
    for po in definitions:
        copy=json.loads(json.dumps(po));copy.pop('id');copy.pop('source_trace_id');copy['completion']['context_url']='{{explicit_parent_context}}'
        normalized.append(json.dumps(copy,sort_keys=True))
    assert len(set(normalized))==1
    write(dest/'manual-review.json',dict(reviewer='Implementing agent, not independent or blinded',
        correct_definition_instances=5,audited_definition_instances=5,correct_semantic_classes=1,reviewed_semantic_classes=1,
        first_trace=a[0]['source_trace_id'],definition_ids=[p['id'] for p in definitions],
        normalized_class_sha256=hashlib.sha256(normalized[0].encode()).hexdigest(),
        annotations=[
            'Actual opener Add List is a visible button with the captured opener features. It reveals a unique non-dialog form.',
            'The owned textarea Enter list name... is filled once, with the observed value replaced by field_0.',
            'The actual owned Add list submit button follows fill; no close or invented confirmation action is generated.',
            'The same form remains visible, with the input reset. That UI evidence is insufficient without a correlated request/ack, fresh resource ID, API GET and SQL match.',
            'The observed source board remains an explicit context. The application adapter binds an explicitly supplied target board only after checking both parent GETs; replay checks the live form before editing.',
            'All five definitions differ only by explicit source-parent context, identity and source lineage. Repeated trials do not represent five different form designs.']))
    attempts=read(dest/'source-submit-attempts.json')
    final_attempts=[x for x in attempts if x['phase'].startswith('source-')]
    noops=[x for x in final_attempts if not x['requests']]
    assert len(final_attempts)==10 and len(noops)==5
    m.update(trace_capture=dict(captured=10,selected_actual_operations=10),qualified_inline_replay_traces=5,
        generation_accuracy=dict(correct_instances=5,audited_instances=5,manual_correct_classes=1,manual_reviewed_classes=1),
        false_acceptance=dict(controlled_count=0,controlled_trials=1,natural_empty_submit_count=0,natural_empty_submit_attempts=5),
        false_rejection=dict(count=0,compatible_replay_opportunities=5),
        task_completion=dict(selected_creations=10,selected_operations=10,all_add_list_submit_attempts=15,persisted_creations=10),
        natural_source_noop_submissions=5,semantic_definition_classes=1)
    write(dest/'metrics.json',m)
    table='\n'.join(f"| {r['number']} | `{r['source_resource_id']}` | `{r['replay_resource_id']}` | {r['source_seconds']:.3f} | {r['learning_seconds']:.3f} | {r['replay_seconds']:.3f} | pass / 0 |" for r in a)
    po=definitions[0]
    example=json.dumps({k:po[k] for k in ('id','component_type','parameters','steps','preconditions','postconditions','completion','source_trace_id')},indent=2)
    content=f'''# Trace-based Inline Form PO generation

Five independent restored-fixture Add List source/replay pairs passed. Each source used ordinary CovWebAgent exploration and automatic post-run learning. Each fresh-browser replay ran the generated definition through production `main.run`, PlanTree and Executor on a different, explicitly supplied board. All ten selected creations have correlated API evidence and independent PostgreSQL verification. Warm fallback count: **0**. This is bounded evidence for one inline form class in 4gaBoards, alongside the existing dialog contracts.

## Existing architecture and preserved boundaries

`TraceRecorder` retains browser actions and operation traces. `TraceAnalyzer` delegates owned forms to `FormObservationAnalyzer`; `FormAnalyzer` enforces operation continuity and admission. `POGenerator` delegates the existing `multi-step-form` type to `FormGenerator`. The JSON schema validates definitions; `PORepository` stores definitions, source lineage and reuse results. The context-aware runtime exposes the observed form, compares its owned control contract, binds fields and executes stored steps through the existing browser Executor. PlanTree receives operation completion independently from browser API return values.

There is no Add List generator, new workflow executor, or application selector in the generic analyzer. [Architecture preservation](architecture-preservation.json) verifies that `main.py`, TraceRecorder/TraceAnalyzer/POGenerator/PORepository in `core/page_objects.py`, `core/po_runtime.py`, ComponentInteractionMemory, Dropdown, DatePicker, browser driver and exploration strategy are byte-identical to Git HEAD. Only the existing form contract/runtime, its schema, the application persistence adapters, form task adapter and evidence runners changed.

The old Add Project **`2a85f29ac021fbf0`**, Add Board **`0eb34ea578a41273`**, and timer form **`64416d21df28d0e1`** outputs are identical to the pre-change generator, including IDs. The exact legacy Add Project definition also passed an additional real production replay with API/SQL verification and zero fallback: [legacy evidence](legacy-project-replay.json). Historical dialog results remain in [the previous report](../form_generalization/RESULT.md).

## Actual inline lifecycle

Inspected the retained real Add List trace and DOM snapshots before implementation, plus the shipped `Board/ListAdd.jsx`; fresh production exploration then reproduced the lifecycle. The opener is **Add List**. Its revealed owner is an actual `<form>` outside a dialog, with one labelled textarea and Cancel / Add list buttons. The captured owner was `form-4`; this transient ID identifies the source instance and is not a reusable global locator. Filling the textarea changes its value. Clicking the owned **Add list** button submits it. The observed form remains visible, with the same owner and empty textarea, while a new list appears on the board. The source also supports Enter, but the five real inline source/replay pairs use observed click submission; Enter is regression-tested rather than claimed as another live experiment.

The shipped component resets/refocuses after calling `onCreate`; empty submission sets an error and does not call creation. Reset is therefore supporting UI evidence, not persistence proof. Application API readback uses `GET /api/boards/:id` and its included lists because there is no individual list GET endpoint. Correlated Socket.IO POST/ack, a fresh ID, submitted name, expected parent, API readback and independent PostgreSQL rows establish creation. The successful source/replay trace and before/after snapshot projections for each pair are in [examples](examples/); full native DOM snapshots, screenshots and trace ZIPs are in [raw captures](raw/).

## Implementation

- The generic probe supports a unique visible inline form when no dialog form is active. Multiple eligible owners remain ambiguous and are rejected. It captures reset metadata without embedding raw field values in the reusable contract.
- Segmentation can finish at an owned submit attempt while the form stays open. Click and Enter are submission candidates; neither establishes success. Open/reset completion requires independent verified persistence, owner/task/page continuity, ordered validated fills, complete safe field inventory, unchanged auxiliary controls and absence of observed ambiguity/errors. Incomplete, foreign-owner and failed submissions cannot generate a PO.
- Inline completion records `open-reset` and the explicit observed page context. Dialog closure/navigation contracts retain their original schema restrictions. Schema conditionals prevent mixing inline and dialog postconditions. The existing generator derives parameters, steps, labels and locators from the trace; it invents no interaction.
- The production form runtime checks the live form before editing and validates readback after submission. It can infer the inline contract during cold runtime learning too. A submitted inline operation does not automatically retry, including when persistence is uncertain or a browser exception happens after dispatch but before the action record is written. Attempt metadata is distinct from successful operation evidence.
- `ListCreationPersistence` is application-specific. Cross-board binding requires an explicitly supplied target board, the same origin, exact board routes, successful API reads identifying both source and target parents, and a valid target baseline. The generic runtime then checks the exposed form. The source PO retains its original context; the replay trace records the effective target context and binding evidence. Independent SQL checks both parent IDs/project relationships and the new list's target board. This binding does not generalize Add Board's fixed project selection.
- The existing `application_exploration.run --po` post-run bridge collects application GET evidence and initial/final SQL, correlates Socket.IO request/ack by connection and acknowledgement ID, requires new resource IDs and matching parent fields, analyzes qualified traces, validates definitions and saves them in the existing repository. No separate analysis command is needed. Zero and failed-generation reports remain available and regression-tested. Unavailable API evidence fails closed.

## Generated definition example

Pair 1's [complete definition](examples/1/generated-po.json) includes semantic description, observed component features and ownership, field locators and opener characteristics in addition to this abbreviated contract:

```json
{example}
```

The conceptual operation is `inline_form.create_list(name)`. The existing framework expresses that through parameter `field_0` and its form `submit` API; no application-specific Python PO class is necessary. Actual source values are absent from the definition. The target board is an explicit runtime precondition, with any cross-board binding separately recorded and verified.

## Experiment and all outcomes

Each final source restores the original SQL fixture, uses admin/root entry, starts with empty repository/memory and a fresh browser, and runs unchanged normal exploration with a three-minute / 80-step ceiling. Source discovery uses no browser workflow script. Each replay starts a separate process/browser, loads that source repository, supplies a different list name and explicitly targets seeded board `1923422248803238927`. Source boards are independently created by exploration and have different IDs. Restores make repetitions independent executions of the same fixture, not different application designs.

| Pair | Source list ID | Replay list ID | Source phase s | Learning s | Replay task s | Audit / fallback |
| --- | --- | --- | ---: | ---: | ---: | --- |
{table}

Source phase duration includes the exploration worker, evidence collection and learning, excluding the initial restore/setup portion of the wrapper. Learning time covers all co-generated definitions, not Add List alone. Mean source phase: **{m['source_exploration_and_learning_mean_seconds']:.3f} s**; mean whole source process including restore/setup: **{m['source_process_mean_seconds']:.3f} s**. Mean automatic learning: **{m['automatic_learning_mean_seconds']:.3f} s**. Mean replay task: **{m['replay_task_mean_seconds']:.3f} s**; mean whole replay/evaluation process: **{m['replay_process_mean_seconds']:.3f} s**. These scopes are separate. Concurrent regression processes during parts of the batch also confound timings. Database stack preparation is excluded. Rules-only configuration has no LLM usage; it cannot establish LLM token savings.

| Metric | Final paired result |
| --- | --- |
| Trace Capture Success | 10/10 selected source + replay operations; native browser order audited |
| Qualified Trace Count | 5 inline source traces; 5 replay traces separately |
| PO Generation Success | 5/5 qualified inline source traces |
| PO Generation Accuracy | 5/5 audited outputs; 1/1 semantic definition class manually reviewed |
| PO Reuse Success | 5/5; successful application completion required |
| False Acceptance | 0/1 controlled persistence replay; separately 0/5 natural empty submit attempts accepted |
| False Rejection | 0/5 compatible warm opportunities |
| Task Completion | 10/10 selected paired creations; 10/15 when counting all Add List submit attempts in final phases |
| Fallback Count | 0 across final warm replays and the controlled negative |
| Execution Time | Source, learning, replay-task and replay-process costs separated above |

Each final source segmented 12 form operations across the application, qualified six and generated six definitions, including one Add List PO. These totals are not six inline forms. Five inline identities differ because their fixed source-board contexts differ; after removing identity/lineage and normalizing that explicit parent context they represent one semantic class. [Manual review](manual-review.json) was performed by the implementing agent, not an independent blinded reviewer. Per-trace schema, native-order, parameter, lineage and API/SQL checks are automated. [Audit](audit.json), [metrics](metrics.json) and [trials](trials.json) retain denominators and timings.

All final sources also contained one additional empty **Add list** click after the successful creation. Each browser call returned, but no list POST or additional persistence followed; none supplied a qualified new operation. These five failed/no-op submissions are retained in [all source submit attempts](source-submit-attempts.json) and receive no completion or generation credit. The 10/10 selected-creation rate is not a 100% success rate over every exploration click.

The earlier manager/board pilot (`pilot-1`) reached no Add List submit: zero inline candidates, despite three unrelated dialog definitions (four segmented operations / three qualified). It is retained as a zero-target-candidate run. The admin/root pilot (`pilot-root`) produced one inline candidate (12 segmented / six qualified / six definitions overall), followed by a successful cross-board pilot replay. It also had an uncredited empty no-op submit. See [pilots](pilots.json) and [pilot replay](pilot-replay.json). No source/replay trial was repeated until success; no failed trial was dropped. Docker was initially unavailable; after the user enabled it, the isolated fixture was prepared normally.

Small safety and reporting improvements landed during the batch, including the post-dispatch exception guard. [Final admission reanalysis](final-reanalysis.json) rechecks every complete original source capture with the final compiler: all stored repository IDs remain unchanged. This audit does not replace the original automatic-learning reports or count as another source experiment.

## Controlled negative and failure analysis

The [controlled negative](negative.json) intercepts a real outgoing list POST and returns an optimistic Socket.IO acknowledgement containing a fabricated resource ID, without forwarding the write. The application can display/reset as though submission succeeded. Exactly one request was intercepted. API readback found no matching resource; independent SQL found no matching list. The runtime reports **`persistence_uncertain`**, `completed=false`, `replayed=false`, and `fallback=false`. The trace is rejected and cannot generate a PO. The evaluator retains unsuccessful reuse in `independent-verification.json`; the separate negative verdict confirms correct abstention. Fallback is never credited as reuse.

The observed empty submissions demonstrate why browser API return and input reset cannot be completion criteria. The controlled optimistic acknowledgement demonstrates why even a resource ID and successful-looking DOM are insufficient. The additional post-dispatch exception regression demonstrates that a missing final action record must not imply permission to repeat a potentially committed write. Only the optimistic acknowledgement family was tested against the live backend; HTTP timeout/500 families and live transport exceptions are not separately measured.

## Comparison with dialog forms

| Contract | Observed real submission | UI after successful submit | Independent completion | Repeated reuse |
| --- | --- | --- | --- | --- |
| Add Project | Historical click; repeated comparison also used Enter | Dialog closes, resource navigation | API + SQL + observed destination | Historical 5/5; exact legacy click definition additionally passed here |
| Add Board | Enter | Dialog closes, board navigation | API + SQL + fixed project context | Historical 5/5; definition unchanged here |
| Add List | Click | Same owned form remains open, input resets | API + SQL + fresh ID + explicit/bound board context | 5/5 here |

All use the same TraceAnalyzer dispatch, FormObservationAnalyzer, FormGenerator, schema family, repository and production form runtime. Lifecycle completion and parent evidence differ. The historical dialog experiment used a shorter manager exploration budget and averaged 60.402 source-process seconds, 0.091 learning seconds, and 1.455 / 1.344 replay-task seconds for Project / Board. The current root/admin exploration and extra parent GETs have different scopes and workloads. These observations do not establish a speedup or controlled timing comparison.

## Regression, limitations and research implications

Focused regressions: **{v['focused']}**. Coverage includes legacy Project/Board and dialog completion, Type-and-Commit, DatePicker, Dropdown, ContextAwarePO-v2 and ComponentInteractionMemory/step plans, plus 44 inline tests covering actual captured traces, ownership/order, reset/context, schema separation, parent binding, missing/contradictory API/SQL evidence, failed acknowledgement, cold learning, uncertain persistence and exceptions after dispatch. Existing zero-candidate and failed-learning reports remain tested.

Complete suite baseline: **{v['baseline']['summary']}**. Final complete suite: **{v['full']}**. The same 35 failing IDs occur in both; **no new failures**. The initial unaliased run had 30 collection errors because historical tests import `aiguide_standalone`; an external temporary namespace alias allowed both complete runs. No repository import or unrelated failing test was changed to make the suite green. Exact failure lists, hashes and commands/context are in [validation](validation.json); complete logs are in `raw/validation/`.

Evidence is limited to one application/version, one inline form class, five repetitions of one restored topology, one explicit replay board, and accessible admin-owned board contexts. This is component-instance reuse within one application server, not cross-deployment or cross-application transfer. Enter support is regression evidence only. Ambiguous simultaneous forms, owner replacement, inline forms that close, complex controls, arbitrary parent types, conditional workflows, and generalized resource-parent discovery remain unsupported. Parent GETs prove accessible identity, not every possible write permission; successful target readback and independent SQL supply the observed write evidence. SQL checks the expected resource and parents, not every possible collateral effect.

The result supports the narrow research claim: the existing generic trace-to-form generation framework can represent and reuse both dialog closure/navigation and persistent-open inline completion, provided independent operation evidence is available. Browser-action success and lifecycle closure are inadequate universal completion predicates. Application persistence/parent adapters remain necessary and separate from generic generation. Five repetitions establish repeatability for this form class; they do not establish arbitrary-form generalization or population safety from a single controlled negative.

Reproduction: [runner README](../../../experiments/inline_forms/README.md). Full captures and SQL baselines are retained under [raw](raw/), with portable projections and archive hashes in [manifest](manifest.json). The disposable port-3330 resources were removed after verification; the existing port-3200 stack remains running. The prior dialog report and definitions are preserved.
'''
    (dest/'RESULT.md').write_text(content)
    # The requested workspace RESULT mirrors the tracked report with root-relative links.
    def root_link(match):
        target=match.group(1)
        if target.startswith(('http:','https:','#','/')):return match.group(0)
        return ']('+os.path.normpath(str(dest/target))+')'
    Path('RESULT.md').write_text(re.sub(r'\]\(([^)]+)\)',root_link,content))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('destination',type=Path);a=p.parse_args();report(a.destination)
