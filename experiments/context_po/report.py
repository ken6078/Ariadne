"""Render the report from audited retained measurements."""
import argparse
from pathlib import Path
from experiments.context_po.analyze import analyze


def render(root):
    metrics,audit=analyze(root)
    def f(value):return f"{value['count']}/{value['total']}" if value['total'] else 'N/A'
    aggregate=[m for m in metrics if m['scenario']=='ALL']
    text='''# Context-aware Generated PO matching, validation and failure management

Completed **270 real-Chromium runs: 10 paired trials per condition, three groups, eight requested injection scenarios plus a control**. In this local component experiment C reused all 40 valid cases, compared with A's 20 and B's 10. C withheld success in all 10 optimistic-UI/database failures, reporting **persistence uncertain**. These measurements support reduced unnecessary rejection on the tested changes; they do not establish general production reliability.

## Previous limitations and implementation inspection

The referenced `RESULT(5).md` was not present in the workspace. The root report and retained `docs/experiments/dropdown_failures` evidence supplied the prior findings. The original report is preserved at [PREVIOUS_RESULT.md](experiments/context_po/PREVIOUS_RESULT.md).

`PORepository.match` required exact feature equality; DropdownRuntime separately compared all closed-component features and the opened portal structure. Dropdown binding already followed live aria-controls ownership, but required named direct children. All runtimes used `replay_result`, which marked an entire definition unreliable after one failure using the combined reason `execution-or-postcondition-failed`. TypeAndCommit and DatePicker inherited exact repository matching. Action-level validation was stronger than this causal failure model: visibility, component continuity, action order, state transitions, page continuity and API failures were already checked.

The prior study demonstrated harmless-span rejection, selector/role drift rejection and global quarantine caused by environmental injections. It explicitly did not test optimistic UI/database divergence.

## Modified architecture

- `core/po_context.py` supplies typed compatibility decisions, causal failure classification, hashed context identity, operation-scoped network metadata and a persistence-evidence contract.
- `PORepository` retains definitions and source lineage separately from binding exclusions. Matching admits exact candidates first, then bounded semantic adaptations. Reuse histories retain failure reasons, source-trace IDs and replay evidence. Definitions, schema, PO types and generator/analyzer algorithms are unchanged; AST equality is audited after normalizing baseline import paths.
- DropdownRuntime checks closed semantic/structural evidence, opens through the learned action, validates available options and portal ownership, binds a unique live option, and validates the actual selection transition. TypeAndCommit and DatePicker share tolerant matching and scoped failure management while retaining their existing binding contracts.
- The task strategy has a narrow integration fix: exploration dispatches through a temporary attribute on its uniquely bound element, so an option-attribute change does not leave exploration with a fabricated stale selector. A memory fallback cannot override an uncertain PO persistence result. CovWebAgent and PO generation were not rewritten.

## Matching strategy

**Compatible** means the stored signature matches the discovered component. **Adaptable** admits only documented equivalences: case/punctuation/spacing changes in the recorded semantic name, passive wrapper/span changes, or dialog/menu/listbox container roles with the same live option contract. A changed named attribute can rebind through a unique role=option and exact accessible name/text. Existing tag/type/root-role and interactive-shape disagreements still reject. Arbitrary synonyms, removed required controls, ambiguous options and unsupported portal roles are not accepted.

Signals include observed semantic labels, roles, attributes, root/trigger hierarchy, component shapes, named options and the source execution contract. The system does not use a learned embedding or synonym model. Label/placeholder-only generalization for arbitrary widgets is not implemented. The existing supported component observers remain the boundary; the policy does not invent new component types or search the whole page for a guessed equivalent control.

Adaptation permits an attempt, never functional success by itself. Preconditions retain visibility, editable/enabled state, absence of visible errors, closed popup and differing target value. Opening must expose exactly one requested option. Binding follows the unique owner's aria-controls relation, rather than a page-wide option search. Actual replay actions must remain contiguous, within the same component and page, and satisfy action-specific and final postconditions. Dynamic binding evidence and matching changes are retained with the trace.

## Failure classification

| Reason | Runtime evidence | Response |
| --- | --- | --- |
| locator_binding_failure | Missing/ambiguous owner or target; binding exception | Exclude affected context temporarily; fallback |
| missing_required_option | Portal opened, requested option count is zero | Preserve definition; exclude parameter/context; fallback may remain unavailable |
| browser_execution_failure | Opening dispatch fails or browser exception occurs before a validated step | Temporary context exclusion and fallback |
| partial_execution_failure | A preceding step validated; later dispatch fails | Resume fallback from live state |
| postcondition_failure | Browser action executed but its expected DOM transition failed | Reject replay and retain action evidence |
| application_network_failure | Request failed, HTTP error, or executor API-failure signal | Reject completion; context-scoped failure |
| semantic_incompatibility | Required portal/interaction contract differs | Reject reuse in that context |
| persistence_uncertain | UI transition and possibly HTTP 2xx, but no sufficient persistence acknowledgement | Withhold success; do not automatically repeat the mutation |

Raw action success, UI validation and application persistence are separate. The trace analyzer's `accepted` field still describes the learned UI interaction contract; repository replay success and `last_outcome` apply the additional persistence gate. A 2xx response alone is insufficient for a mutation. An optional application adapter receives operation evidence and returns verified/failed/uncertain; exceptions or unknown returns become uncertain. Operation-scoped network listeners cover memory callbacks that bypass the PO action recorder. Response bodies, URLs and arbitrary headers are not persisted by the generic runtime.

For DOM-only operations without an observed mutation, the existing UI-operation contract remains usable and is explicitly labelled `ui_only`; it is not a claim of durable backend persistence. Delayed/unobserved effects remain a limitation.

## Scoped quarantine and revalidation

Context keys hash page identity, the observed component binding, structural features and requested parameter. Failures exclude only that context for 30 seconds. Another component/application/parameter context remains eligible. Changed structural context can be tried immediately; an environment observer can call `revalidate_context` to end the exclusion, recording its reason. Success clears the exclusion. Tests verify reload persistence, expiration, explicit environment revalidation, subsequent successful reuse and retained source lineage.

A global definition flag requires explicit causal diagnostic evidence identifying a definition invariant defect, reproduced in **three distinct contexts**. Repeated ordinary browser failures cannot meet that condition. This is a conservative diagnostic API, not an automatic proof of intrinsic defect. Legacy global flags with no definition-defect evidence are retained as `legacy_unreliable` history and allowed to revalidate. Regeneration does not erase failures or source-trace lineage.

## Experimental design and oracle

A = existing ComponentInteractionMemory and its actual browser/JavaScript executor. B = frozen strict Generated PO runtime. C = context-aware runtime. The previous report used different group letters. Frozen source is under `experiments/context_po/baseline`; only imports and the schema path were relocated.

Each paired trial learns one actual two-action trace. All groups receive the same byte-identical definition/history and an identical memory plan derived from those observed actions. Before each group, the SQLite state resets to Todo and the application reloads. The seed is 20261204; both scenario order and within-pair execution order are randomized. No runs are excluded. No LLM is used. Source hashes remained unchanged during collection.

The prior framework's MutationObserver and event-suppression hooks are reused directly; browser API/JavaScript rejection follows its replay-only fault lifecycle. Transient faults release after the replay-boundary oracle read and before fallback. Missing options and persistence failures remain active. Selector drift replaces option name with aria-label while preserving role and exact text. The equivalence condition changes dialog to menu and reformats the accessible semantic title.

This is a **local HTTP component application**, not a rerun of the previous 4gaBoards Docker experiment. It uses the actual component runtimes and memory executor, with their runtime-specific validation and a supplied exploration callback. It does not run the full agent planner or the previous task harness's extra memory-before-exploration fallback. This isolates component reuse, but limits external validity and comparability to previous timings.

SQLite reads are an **independent evaluation oracle**, outside runtime routing. The HTTP server commits normal selections before returning a correlated `X-Commit-Ack: Done` header. The fixture-specific runtime adapter recognizes that acknowledgement using browser response evidence only. Under the optimistic fault, the UI selects Done and the server returns HTTP 200 with a success body, but never commits or acknowledges persistence. C cannot prove the backend defect from this evidence and correctly abstains as uncertain. A lying commit acknowledgement would require another independent runtime verification mechanism.

## Metrics and results

Reuse success requires reported primary success **and** Done in SQLite before fallback. Task completion separately requires reported completion and final database correctness. False rejection concerns only the four functionally valid conditions; a harmless DOM change is not a functional failure. Failure-detection/false-acceptance denominators concern the five injected functional failure conditions. The persistence detection count includes a safe uncertainty abstention, not a confirmed causal diagnosis.

Pooled totals below summarize this fixed, equally weighted scenario mix; scenario-specific results remain primary.

| Metric | A: memory | B: strict PO | C: context-aware PO |
| --- | --- | --- | --- |
'''
    for label,key in [('Reuse success','reuse_success'),('Failure detection / abstention','failure_detection'),
                      ('False acceptance','false_acceptance'),('False rejection on valid UI','false_rejection'),
                      ('Dynamic rebinding success','dynamic_rebinding'),('Fallback recovery','fallback_recovery'),
                      ('Global quarantine precision','quarantine_precision'),('Task completion','task_completion')]:
        text+='| '+label+' | '+' | '.join(f(m[key]) for m in aggregate)+' |\n'
    text+='| Global definition quarantines | '+' | '.join(str(m['global_quarantines']) for m in aggregate)+' |\n'
    text+='| Scoped binding exclusions | '+' | '.join(str(m['scoped_exclusions']) for m in aggregate)+' |\n'
    text+='| Mean / median / SD operation seconds | '+' | '.join(f"{m['seconds']['mean']:.4f} / {m['seconds']['median']:.4f} / {m['seconds']['sd']:.4f}" for m in aggregate)+' |\n'
    text+='''
All source definitions passed initial learning. Thus B's 50 global quarantines are false positives for intrinsic definition defects. C's global quarantine precision is **undefined (zero quarantines)**, not 100%; this experiment cannot estimate sensitivity to defective definitions. Unit tests separately exercise the causal multi-context global-flag threshold. Scoped exclusion counts include uncertainty exclusions and are not claims of defective bindings.

| Condition | Group | Correct reuse | Detect failure/uncertainty | False acceptance | False rejection | Fallback recovery | Final task correct | Mean seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
'''
    for m in metrics:
        if m['scenario']=='ALL':continue
        text+=f"| {m['scenario']} | {m['group']} | "+' | '.join(f(m[k]) for k in ['reuse_success','failure_detection','false_acceptance','false_rejection','fallback_recovery','task_completion'])+f" | {m['seconds']['mean']:.4f} |\n"
    text+='''
## False rejection and failure analysis

The empty span is structurally different and functionally harmless. A and C reuse 10/10; B declines all 10 and recovers through exploration. On option attribute drift A's stored selector fails, and B's named-option validation fails; C binds the unique role/name option and validates 10/10 selections. The retained strict exploration binder also cannot handle the changed attribute, so final completion differs here; that improvement cannot be attributed to initial candidate matching alone.

The equivalent role/title condition yields 10/10 C reuses. A's learned dialog selector fails and fallback recovers. B declines the reformatted closed label before replay and fallback recovers. Because both role and title formatting change in this condition, its between-group results do not isolate the contribution of each signal; browser tests additionally exercise them separately.

All groups detect the four non-persistence functional fault families in 40/40 runs. The three released transient families recover 30/30 per group. Missing Done remains unavailable in 10/10 per group. The new advantage on optimistic persistence is abstention: C reports uncertainty 10/10, while A and B falsely report primary replay success 10/10 despite Todo in SQLite. No group completes that application task. Faster or recovered browser work is never substituted for database correctness.

## Statistics and validation

[metrics.json](docs/experiments/context_po/raw/metrics.json) retains all rate denominators and Wilson 95% intervals. With ten deterministic repetitions per condition, 10/10 has approximately 72.2%–100% and 0/10 approximately 0%–27.8% intervals. Repetition measures repeatability, not ten independent fault families. [paired-statistics.json](docs/experiments/context_po/raw/paired-statistics.json) retains exact paired binary tests with Holm correction across 72 comparisons. No speed optimization or statistical timing superiority is claimed; timings include instrumentation, primary operation and fallback, and exclude initial learning/reset/navigation.

[The evidence audit](docs/experiments/context_po/raw/evidence-audit.json) verifies all 270 runs, identical learned source per trial, equal initial state, actual injection effects, valid native browser trace archives, unchanged collection sources, and unchanged generator/analyzer ASTs. Regression validation covers repository policy, all supported PO runtimes, memory, the task integration, independent persistence oracle and the reproducible experiment. See [validation.json](docs/experiments/context_po/validation.json) for the executed test command and result.

## Remaining limitations

- One controlled Dropdown application and deterministic faults; there is no new real-4gaBoards or multi-application reliability estimate. TypeAndCommit and DatePicker have regression coverage, not the full A/B/C injection matrix.
- Semantic adaptation is deliberately bounded. Arbitrary equivalent labels, placeholder-only matching, reparented controls, custom interaction models, multi-select and unknown widgets still require exploration or fresh learning. No new PO type was added.
- Persistence verification depends on an application contract and correlated evidence. HTTP success alone is insufficient. DOM-only outcomes remain UI contracts; late requests after the observation window, suppressed network visibility and dishonest acknowledgements need additional verification. The fixture adapter is an example, not a universal backend verifier.
- Full-agent task completion, multiple concurrent operations, long-running service outages and non-idempotent recovery were not evaluated. An uncertain mutation is not automatically repeated by Dropdown/DatePicker; other callers must respect exposed uncertainty.
- Global defect sensitivity is unmeasured; three-context diagnostic evidence is a conservative policy threshold. Single-process JSON repository storage and a fixed 30-second cooldown remain implementation constraints.
- The baseline preserves strict runtime-specific fallback validation. The component experiment omits the prior full-task memory fallback layer, and instrumented timings are not comparable directly with the previous report.
- Evidence review is automated and performed by the implementing agent, not independently blinded.

## Reproduction and retained evidence

See [README](docs/experiments/context_po/README.md), [runner](experiments/context_po/evaluate.py), [audit/analysis](experiments/context_po/analyze.py), [manifest](docs/experiments/context_po/raw/manifest.json), [raw records](docs/experiments/context_po/raw/runs.json), [per-trial CSV](docs/experiments/context_po/raw/per-trial.csv) and the per-run directories for complete browser/PO traces and repository/source lineage. The prior implementation and report are preserved under `experiments/context_po`.

```sh
.venv/bin/python -m experiments.context_po.evaluate --output /tmp/context-po-reproduction --trials 10 --seed 20261204
.venv/bin/python -m experiments.context_po.analyze /tmp/context-po-reproduction
.venv/bin/python -m experiments.context_po.report docs/experiments/context_po/raw --output RESULT.md
```
'''
    return text


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.write_text(render(a.root))
