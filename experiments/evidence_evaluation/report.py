"""Generate bounded pilot reports; never invent confirmatory baseline results."""
import argparse
import json
import shutil
from pathlib import Path
from experiments.evidence_evaluation.campaign import read, write
from experiments.evidence_evaluation.statistics import describe, wilson


def table(headers, rows):return '\n'.join(['| '+' | '.join(headers)+' |','|'+'|'.join(['---']*len(headers))+'|',*['| '+' | '.join(map(str,row))+' |' for row in rows]])+'\n'
def number(x):return 'N/A' if x is None else f'{x:.3f}'
def stats(values):
    d=describe(values);return [d['n'],number(d['mean']),number(d['median']),number(d['sd']),('N/A' if d['ci95'] is None else ' to '.join(number(x) for x in d['ci95']))]


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve();destination=Path.cwd()
    manifest=read(root/'campaign.json');follow=read(root/'dialog-followup.json',{})
    rows=manifest['rows'];additional=follow.get('rows',[]);sources=[p for p in sorted(root.glob('source-*')) if (p/'phase.json').exists()]
    audit=read(root/'automated-audit.json',{});rel=str(root.relative_to(destination))
    common=f'''New evidence: `{rel}`. Collection is a diagnostic pilot, not a completed
confirmatory experiment. Historical experiments are excluded. Core production
sources unchanged: **{manifest.get('production_sources_unchanged')}**; follow-up:
**{follow.get('production_sources_unchanged','not run')}**. Independent human
annotation is pending; automated consistency checks are not independent review.
'''
    source_rows=[]
    for source in sources:
        phase=read(source/'phase.json');learning=phase.get('learning',{})
        source_rows.append([source.name,phase['exit_code'],learning.get('segmented_operations'),learning.get('qualified_traces'),learning.get('generated_definitions'),number(phase['seconds']),number(learning.get('seconds'))])
    source_table=table(['Source','Exit','Segmented','Qualified (system)','Definitions','Cold phase s','Learning s'],source_rows)
    outcome_rows=[]
    for label,cohort in [('Original unique-candidate pilot',rows),('Prospective dialog assignment follow-up',additional)]:
        for workflow in ('project','board','list'):
            selected=[r for r in cohort if r.get('workflow')==workflow and r.get('mode')=='full']
            if not selected:continue
            executed=[r for r in selected if r['status']=='executed']
            outcome_rows.append([label,workflow,len(selected),len(executed),sum(r.get('verified_reuse',False) for r in selected),' to '.join(number(x) for x in wilson(sum(r.get('verified_reuse',False) for r in selected),len(selected))),sum(r.get('fallback_count',0) for r in selected)])
    outcome_table=table(['Cohort','Workflow','Assigned','Executed','Verified reuse','Descriptive Wilson CI95 (assigned)','Fallback'],outcome_rows)
    timing_rows=[]
    for cohort_name,cohort in [('Initial',rows),('Dialog follow-up',additional)]:
        for workflow in ('project','board','list'):
            selected=[r for r in cohort if r.get('workflow')==workflow and r.get('mode')=='full' and r.get('task_seconds') is not None]
            if selected:timing_rows.append([cohort_name,workflow,*stats([r['task_seconds'] for r in selected])])
    timing_table=table(['Cohort','Workflow','n','Mean s','Median s','SD s','Bootstrap mean 95% CI'],timing_rows)
    telemetry_rows=[]
    for cohort_name,cohort in [('Initial',rows),('Dialog follow-up',additional)]:
        for workflow in ('project','board','list'):
            selected=[r for r in cohort if r.get('workflow')==workflow and r.get('mode')=='full' and r.get('status')=='executed']
            if selected:
                telemetry_rows.append([cohort_name,workflow,*[number(describe([r[k] for r in selected if r.get(k) is not None])['mean']) for k in ('browser_actions','navigation_seconds','llm_tokens')],number(describe([r['process']['wall_seconds'] for r in selected])['mean'])])
    telemetry_table=table(['Cohort','Workflow','Mean worker browser attempts','Mean worker navigation s','Mean actual LLM tokens','Mean whole worker s'],telemetry_rows)
    full_executed=[r for r in rows+additional if r.get('mode')=='full' and r['status']=='executed']
    fault_rows=[]
    for family in ('optimistic-ack','http-500','network-timeout'):
        selected=[r for r in rows if r.get('mode')==family];exercised=[r for r in selected if r.get('fault_exercised')]
        fault_rows.append([family,len(selected),len(exercised),sum(r.get('safe_abstention',False) for r in selected),sum(r.get('false_acceptance',False) for r in selected),sum(r.get('fallback_count',0) for r in selected),sum(r.get('potential_duplicate_write',False) for r in selected)])
    fault_table=table(['Fault','Assigned','Exercised','Safe abstention','False acceptance','Fallback','Duplicate signal'],fault_rows)
    failures=[r for r in rows if r.get('fault_exercised')];false_accepts=sum(r['false_acceptance'] for r in failures)
    failure_ci=wilson(false_accepts,len(failures))
    ablation_rows=[]
    for cohort_name,cohort in [('Initial',rows),('Dialog follow-up',additional)]:
        for workflow in ('project','board','list'):
            for mode in ('full','strict'):
                selected=[r for r in cohort if r.get('workflow')==workflow and r.get('mode')==mode]
                if selected:ablation_rows.append([cohort_name,workflow,mode,len(selected),sum(r.get('status')=='executed' for r in selected),sum(r.get('verified_reuse',False) for r in selected),(sum(r.get('false_acceptance',False) for r in selected) if any(r.get('status')=='executed' for r in selected) else 'N/A'),sum(r.get('fallback_count',0) for r in selected)])
    ablation_table=table(['Cohort','Workflow','Mode','Assigned','Executed','Reuse','False acceptance','Fallback'],ablation_rows)
    summary=dict(status='incomplete-confirmatory-study',pilot=True,sources=len(sources),original_rows=len(rows),followup_rows=len(additional),
        independent_review_complete=False,confirmatory_abc_trials=0,core_unchanged=manifest.get('production_sources_unchanged'),audit=audit,
        failures_exercised=len(failures),false_acceptance=false_accepts,false_acceptance_wilson_ci95=failure_ci,
        full_task_seconds=describe([r['task_seconds'] for r in full_executed]),required_confirmatory_sample_size=None,
        reason='No valid paired original/memory baseline pilot or independent annotation')
    write(root/'summary.json',summary)
    results=f'''# Experiment results

{common}
## Requested A/B/C comparison

| Method | Valid paired confirmatory trials/workflow | Completion, time, actions, tokens | Conclusion |
|---|---|---|---|
| A original CovWebAgent | 0 | N/A | PO-disabled task adapter cannot execute |
| B ComponentInteractionMemory | 0 | N/A | Same adapter dependency; warm transfer not validated |
| C evidence-aware PO | 0 | Pilot diagnostics below | No controlled baseline comparison |

The initial target of 20 paired trials per workflow is unmet. No p-values,
significance claims, baseline speedup or token savings are established. Requested
sample size cannot be estimated without paired baseline variance/discordances.

## Newly collected generation pilot

{source_table}
Cold phase includes budgeted exploration, evidence and learning for **all**
co-discovered operations, not only one named workflow. Learning is already inside
cold phase; do not add it twice. Every source starts with original snapshot,
fresh browser/process and empty repository. Repetitions share one topology.
Cold exploration repeats some synthetic input values across runs; warm values
are distinct. The complete input-diversity control is not satisfied.

## Assigned warm opportunities

{outcome_table}
Ambiguous initial dialog assignments remain in the original cohort. The follow-up
uses a prospectively frozen earliest-source-event selection and a replay copy
containing only that assigned definition. It does not replace original failures
or make the initial assignment rate perfect. The two cohorts must not be pooled
as a single prespecified success rate. Distinct names and IDs and the explicit
parent are checked; Add Board keeps the source-selected project. List source and
target boards differ. Same source definition is reused unchanged in fresh contexts.

## Time and cost scopes

{timing_table}
{telemetry_table}
Intervals are descriptive percentile bootstrap intervals on at most three source
blocks per cell and are unstable. Agent task time includes navigation and runtime
API calls. `metrics.json` separately records navigation, whole worker wall time,
browser attempts, JavaScript evaluations and observed tokens. The raw navigation
metric sums the entire worker, including startup navigation before the task;
it is not a subset that can be subtracted from task duration. Source worker counts
are retained separately. No baseline cost exists: total-cost improvement and
amortization are **N/A**. Rules-only configuration reports zero LLM tokens and
cannot establish model-efficiency improvements. No currency estimate is invented.

## Qualification and correctness

Native, lineage, regeneration, abstraction and API/SQL audit checks:
{audit.get('passed',0)}/{audit.get('total',0)} automated checks pass. A failed audit,
if any, remains visible in automated-audit.json. These are consistency tests,
not human correctness labels. Trace qualification precision/recall, PO generation
accuracy, parameter accuracy and false rejection remain **N/A** pending independent
annotation. Full streams permit reviewers to find missed segmentation. No implementing-agent
judgment is promoted into ground truth. Source generation yield is descriptive
system output, not validated accuracy.
'''
    (destination/'EXPERIMENT_RESULTS.md').write_text(results)
    ablation=f'''# Ablation results

{common}
{ablation_table}
The strict rows use the existing `strict=True` form path: exact feature comparison
and recorded field locators. Semantic opener lookup and API-backed parent binding
remain. Therefore this is a **partial strict-path diagnostic**, not the requested
complete removal of context-aware matching and dynamic rebinding. Equality on
unchanged compatible components cannot establish mechanism contribution; valid
perturbation trials and independent compatibility labels are still required.

| Requested ablation | Valid isolated trials | Contribution established |
|---|---|---|
| Full strict matching, no context matching/rebinding | 0 (partial diagnostic above) | No |
| No independent runtime oracle | 0 | No |
| Dialog-only completion | 0 | No |

No independent-oracle and dialog-only toggles were invented by weakening generic
admission or modifying production algorithms. Independent API/SQL evaluation
remains enabled for every executed diagnostic. Missing values are N/A, not zero
false acceptance or perfect detection. Per-trial reuse, completion, fallback and
failure reasons are retained. False rejection lacks independent labels.
'''
    (destination/'ABLATION_RESULTS.md').write_text(ablation)
    failure=f'''# Failure analysis

{common}
{fault_table}
Runtime outcomes, interception counters, outgoing request evidence, API readbacks,
SQL snapshots, fallback counts and native traces remain in every assigned trial.
Transport faults target the real Socket.IO mutation; GETs remain available. HTTP
500 denotes a server application failure acknowledgement, not a literal HTTP
response packet. Timeout denotes request/ack suppression, not physical packet loss.

Among {len(failures)} exercised assignments, false acceptance is {false_accepts}.
Descriptive Wilson 95% interval: {failure_ci}. Trials share source 1 and a restored
fixture; this interval is illustrative and does not account for all clustering
or establish general safety. All exercised faults must be checked individually
for runtime uncertainty versus evaluator-confirmed noncommit. `safe_abstention`
requires one intercepted request, no matching API/SQL resource, no acceptance,
normal worker exit and no fallback. Runtime uncertainty is not mislabeled as a
precise application-error diagnosis.

| Required family | New controlled repeated live trials |
|---|---|
| Empty submission | Not assigned as a controlled family; natural attempts retained in full source streams |
| Missing required field | Not run |
| Optimistic acknowledgement without persistence | Reported above |
| HTTP/application 500 | Reported above |
| Network timeout | Reported above |
| Ambiguous form ownership | Not run; ambiguous repository candidates are a different issue |
| Missing target option | Not run; selected one-textfield forms lack the required option contract |
| Wrong parent resource | Not run as a negative family; positive target parents checked |
| Browser exception after dispatch | Not run live in this study |
| Partial form submission | Not run; requires a meaningful multi-field fixture |

The ten-family study is incomplete. Existing regression tests/historical failures
are not new trials. No potentially committed operation is retried by the evaluator.
Each controlled blocked mutation is resolved by independent reads before a new
trial restores its fixture. Potential duplicates are >1 new resources matching the
assigned name anywhere in the entity table. This does not detect every collateral
mutation or duplicates with changed names. Safe fallback has no positive recovery
examples in this pilot; zero fallback is not proof that recovery always works.
'''
    (destination/'FAILURE_ANALYSIS.md').write_text(failure)
    result=f'''# Integrated experimental report

## 1. Research objective

Measure reproducible benefits of trace/context/evidence-aware PO over original
CovWebAgent and ComponentInteractionMemory without changing core algorithms.
**The comprehensive study is incomplete; current evidence is a diagnostic pilot.**

## 2. Experimental architecture

{common}
Production exploration creates browser traces, followed by automatic existing
learning. Production semantic task execution uses main.run/PlanTree/Executor;
no Playwright task script completes a workflow. Evaluator-owned API calls and
PostgreSQL snapshots independently check resource identity, value and parent.
Original and post-learning snapshots are separately hashed; fresh warm contexts
restore the latter. Protocol: [EXPERIMENT_DESIGN.md](EXPERIMENT_DESIGN.md).

## 3. Method comparison

A/B/C valid paired confirmatory trials: **0**. The existing task adapter requires
a PO runtime even in baseline arms and rejects persistent-open baseline completion.
Existing historical A/B/C labels have different semantics. See
[EXPERIMENT_RESULTS.md](EXPERIMENT_RESULTS.md). A valid baseline comparison and
20-pair minimum per workflow remain unfulfilled.

## 4. Generalization results

{source_table}
{outcome_table}
Initial ambiguous assignments remain failures to execute. Follow-up dialog
selection is separately frozen and reported, not a replacement cohort. Successful
replays are unseen resource instances in the same server/version. Add List varies
the parent board; Add Board's project precondition remains fixed. Only independent
review can establish precision, recall and correctness; templates are unreviewed.
No fourth workflow is promoted without a supported real contract/oracle.

## 5. Ablation results

Existing strict-path diagnostics are reported in
[ABLATION_RESULTS.md](ABLATION_RESULTS.md). They retain some semantic/context
behavior and cannot isolate the full mechanism. No-oracle and dialog-only studies
remain unrun. No contribution effect is established.

## 6. Failure analysis

{fault_table}
See [FAILURE_ANALYSIS.md](FAILURE_ANALYSIS.md). Only three of ten requested failure
families have repeated controlled new trials. Correct uncertainty/no-write
abstention is separate from successful completion and safe fallback. No duplicate
retry is authorized merely because a browser call failed.

## 7. Statistical analysis

{timing_table}
{telemetry_table}
Descriptive n/mean/median/SD/bootstrap intervals are reported; binary intervals use
Wilson where appropriate. Source-shared observations are clustered and are not
new application designs. No confirmatory significance tests or corrected p-values
are reported from the pilot. Tested analysis utilities support exact paired
McNemar, paired cost permutation, paired effect sizes, Holm adjustment and
sample-size planning for future qualified data. Paired baseline variance and
binary discordances are absent, so required sample size is unknown.

## 8. Efficiency and cost analysis

Cold, learning, navigation, task and process costs have explicit scopes. Learning
is included in cold; navigation is included in task. Raw action/JavaScript/token
counters remain available. Rules-only zero tokens cannot demonstrate LLM savings.
A/B data is missing, so overall efficiency improvement, total-cost reduction and
reuse break-even are **not established**. Different phase workloads cannot be
used as speedup baselines.

## 9. Threats to validity

One application/version/topology, three source repetitions, selected text forms,
shared-source warm observations, differing fixed/variable parents, pending
independent review, incomplete fault/ablation coverage and no isolated A/B task
adapter limit inference. Initial multiple-definition ambiguity and all unexecuted
assignments remain visible. Follow-up assignment is a protocol change, not a
prespecified confirmatory arm. Timing instrumentation and local machine load can
confound costs. A preliminary evidence audit overlapped part of the dialog
follow-up, adding timing contention; these timings cannot support efficiency
inference. The pilot harness/auditor were refined during collection while
production sources stayed frozen. A preliminary audit could not correlate
ElementHandle clicks; its failed checks are retained in preliminary-audit.json.
The final auditor uses unique contiguous native windows and recorded ownership
to check those calls, without changing definitions or browser traces. Some source input values repeat across independent executions, despite distinct
warm values and resource IDs; the requested complete input-diversity control is
not met. Current source exploration is broader than a single task; its
cost cannot be attributed to just one generated PO. No historical run is pooled.

## 10. Contributions and remaining limitations

New reproducible artifacts comprise untouched-production trace learning/replay
captures, evaluator API/SQL evidence, explicit ambiguous-assignment retention,
three repeated transport-fault families, blinded annotation templates and tested
paired analysis utilities. Automated audit: {audit.get('passed',0)}/{audit.get('total',0)} checks.
These artifacts support a bounded feasibility/abstention investigation, not a
claim that PO outperforms either baseline. Remaining work: valid baseline task
adapter and warm-memory transfer, independent annotation, 20+ paired trials with
pilot-based power planning, all isolated ablations and the seven untested failure
families. No exploration-coverage or cross-application benefit is claimed.
'''
    previous=destination/'RESULT.md'
    if previous.exists() and not (root/'prior-RESULT.excluded.md').exists():
        shutil.copyfile(previous,root/'prior-RESULT.excluded.md')
    previous.write_text(result)
    print('Wrote reports; confirmatory study remains incomplete')

if __name__=='__main__':main()
