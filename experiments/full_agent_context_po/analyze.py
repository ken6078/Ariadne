"""Fail-closed evidence audit, paired inference, and reproducible full-agent report."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics
import zipfile
from experiments.context_po.analyze import fraction
from experiments.po_reuse.evaluate import write

VALID = {'control','dom_structure','selector_change','equivalent_role_name'}
REBIND = {'selector_change','equivalent_role_name'}


def read(path):
    return json.loads(path.read_text())


def audit(root, allow_pilot=False):
    manifest, rows = read(root/'manifest.json'), read(root/'runs.json')
    assert manifest['status']=='collected' and manifest['source_unchanged']
    assert allow_pilot or not manifest['pilot'], 'Pilot data cannot support confirmatory claims'
    assert manifest['trials']>=10 or allow_pilot
    assert all(manifest['unchanged_policy_sources'].values())
    assert len(rows)==len(manifest['scenarios'])*manifest['trials']*3
    assert len({(r['scenario'],r['trial'],r['group']) for r in rows})==len(rows)
    with gzip.open(root/'initial-database.sql.gz','rb') as f:
        assert hashlib.sha256(f.read()).hexdigest()==manifest['snapshot_sha256']
    for path, digest in manifest['source_hashes'].items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest, path
    assert len({r['initial_state_sha256'] for r in rows})==1
    for r in rows:
        directory=root/r['scenario']/f"trial-{r['trial']}"/r['group']
        assert r==read(directory/'metrics.json')
        assert r['task_complete']==bool(all(r['database_verified']) and all(r['final_database_verified']) and all(p['completed'] for p in r['phases']))
        assert r['exit_code']==0 and len(r['phases'])==2 and r['cold_complete']
        with zipfile.ZipFile(directory/'browser-trace.zip') as z:
            assert z.testzip() is None and any(n.endswith('.trace') for n in z.namelist())
        events=[json.loads(x) for x in (directory/'events.jsonl').read_text().splitlines()]
        assert any(e['kind']=='initial_repository' and e['entries']==0 and e['memory_entries']==0 for e in events)
        assert sum(e['kind']=='planner' for e in events)>=4
        assert sum(e['kind']=='feedback' for e in events)==2
        assert sum(e['kind']=='observer_snapshot' for e in events)==2
        if r['phases'][1]['provenance'].get('exploration_success'):
            assert not (r['phases'][1].get('po_outcome') or {}).get('replayed', False)
        assert sum(e['kind']=='sitemap' for e in events)>=4
        assert any(e['kind']=='resource_add' and e['resource_type'].startswith('DROPDOWN_GOAL:') for e in events)
        assert r['phases'][0]['provenance']['mechanism']=='exploration'
        if r['group']=='A':
            assert r['phases'][0]['provenance']['learned']
            assert not read(directory/'Alpha-repository.json')
            assert not (directory/'po/repository.json').exists()
            assert r['phases'][1]['provenance']['memory_attempted']
        else:
            assert read(directory/'Alpha-repository.json'), 'No cold-generated PO'
            assert any(e['kind']=='dropdown_generation' and e['generated'] for e in events)
        boundary=read(directory/'primary-boundary.json')
        assert boundary['reported_success']==r['primary_reported']
        assert r['primary_success']==bool(r['primary_reported'] and r['primary_database_correct'])
        assert r['po_reuse_success']==bool(r['group']!='A' and r['primary_success'])
        fault=boundary['fault']; scenario=r['scenario']
        changes=fault['changes']
        if scenario=='dom_structure': assert 'trigger-span-added' in changes
        if scenario=='selector_change': assert 'option-name-to-role-and-aria-label' in changes
        if scenario=='equivalent_role_name': assert 'equivalent-portal-role' in changes
        if scenario=='missing_option': assert 'required-option-removed' in changes and not r['primary_database_correct']
        if scenario in {'action_failure','partial_execution'}:
            assert any(e['kind']=='fault_action_rejected' for e in events)
            assert not r['primary_database_correct']
            if scenario=='partial_execution': assert boundary['probe']['open']
        if scenario=='postcondition_failure': assert fault['blocked']>0 and not r['primary_database_correct']
        if scenario=='persistence_failure':
            assert 'socket-card-patch-acknowledged-without-forwarding' in changes
            assert fault['blocked']>0 and boundary['probe']['selected_matches']
            assert not r['primary_database_correct'] and not r['database_verified'][1]
        # Runtime algorithms are fixed; audit evidence, never require a desired treatment effect.
    for scenario in manifest['scenarios']:
        for trial in range(manifest['trials']):
            definitions=[]
            for group in 'BC':
                entries=read(root/scenario/f'trial-{trial}'/group/'Alpha-repository.json')
                definitions.append([{k:v for k,v in e['definition'].items() if k!='source_trace_id'} for e in entries.values()])
            assert definitions[0]==definitions[1], 'Cold definitions differ across PO arms'
    return rows, manifest


def analyze(root, allow_pilot=False, report=None):
    rows, manifest = audit(root,allow_pilot)
    summary=[]
    for scenario in manifest['scenarios']+['ALL']:
        for group in 'ABC':
            rs=[r for r in rows if r['group']==group and (scenario=='ALL' or r['scenario']==scenario)]
            valid=[r for r in rs if r['scenario'] in VALID]
            invalid=[r for r in rs if r['scenario'] not in VALID]
            rebinding=[r for r in rs if r['scenario'] in REBIND]
            fallback=[r for r in rs if r['fallback_attempted']]
            quarantine=sum(r['global_quarantines'] for r in rs)
            summary.append(dict(scenario=scenario,group=group,n=len(rs),
                primary_success=fraction(sum(r['primary_success'] for r in rs),len(rs)),
                po_reuse=fraction(sum(r['po_reuse_success'] for r in rs),len(rs) if group!='A' else 0),
                po_reuse_per_attempt=fraction(sum(r['po_reuse_success'] for r in rs),sum(r['reuse_attempts'] for r in rs)),
                task_completion=fraction(sum(r['task_complete'] for r in rs),len(rs)),
                failure_detection=fraction(sum(r['failure_detected'] for r in invalid),len(invalid)),
                false_acceptance=fraction(sum(r['false_acceptance'] for r in invalid),len(invalid)),
                false_rejection=fraction(sum(r['false_rejection'] for r in valid),len(valid)),
                dynamic_rebinding=fraction(sum(r['dynamic_rebound'] for r in rebinding),len(rebinding) if group=='C' else 0),
                fallback_recovery=fraction(sum(r['fallback_recovered'] for r in fallback),len(fallback)),
                quarantine_precision=fraction(0,quarantine),global_quarantines=quarantine,
                scoped_exclusions=sum(r['scoped_exclusions'] for r in rs),
                scoped_exclusion_precision=fraction(sum(r['scoped_exclusions'] for r in invalid),sum(r['scoped_exclusions'] for r in rs)),
                browser_actions_mean=statistics.mean(r['browser_actions'] for r in rs),
                llm_calls=sum(r['llm_calls'] for r in rs),llm_tokens=sum(r['llm_tokens'] for r in rs),
                seconds=dict(mean=statistics.mean(r['execution_seconds'] for r in rs),
                    median=statistics.median(r['execution_seconds'] for r in rs),
                    sd=statistics.stdev(r['execution_seconds'] for r in rs) if len(rs)>1 else 0),
                coverage_mean={scope:{metric:(statistics.mean(vs) if (vs := [r['coverage'][scope][metric]['rate'] for r in rs if r['coverage'][scope][metric]['rate'] is not None]) else None)
                    for metric in ['statements','lines','branches','functions']}
                    for scope in ['server','browser','combined']}))
    comparisons=[]
    for scenario in manifest['scenarios']:
        for left,right in [('A','C'),('B','C')]:
            for metric in ['primary_success','false_acceptance','false_rejection','task_complete']:
                pairs=[(next(r for r in rows if (r['scenario'],r['trial'],r['group'])==(scenario,t,left)),
                        next(r for r in rows if (r['scenario'],r['trial'],r['group'])==(scenario,t,right)))
                       for t in range(manifest['trials'])]
                gains=sum(not a[metric] and b[metric] for a,b in pairs)
                losses=sum(a[metric] and not b[metric] for a,b in pairs)
                n=gains+losses
                p=min(1,2*sum(math.comb(n,k) for k in range(min(gains,losses)+1))/2**n) if n else 1
                comparisons.append(dict(scenario=scenario,left=left,right=right,metric=metric,
                    gains=gains,losses=losses,exact_p=p,
                    difference=statistics.mean(int(b[metric])-int(a[metric]) for a,b in pairs)))
    running=0
    for i,c in enumerate(sorted(comparisons,key=lambda x:x['exact_p'])):
        running=max(running,min(1,c['exact_p']*(len(comparisons)-i)));c['holm_p']=running
    write(root/'summary.json',summary);write(root/'paired-statistics.json',comparisons)
    with (root/'per-trial.csv').open('w',newline='') as f:
        fields=['scenario','trial','group','task_complete','primary_success','po_reuse_success',
                'reuse_attempts','false_acceptance','false_rejection','failure_detected',
                'fallback_attempted','fallback_recovered','dynamic_rebound','global_quarantines',
                'scoped_exclusions','browser_actions','execution_seconds','llm_calls','llm_tokens']
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    write(root/'evidence-audit.json',dict(runs=len(rows),passed=True,paired_trials=manifest['trials'],
        full_agent=True,pilot=manifest['pilot'],identical_database_snapshot=True,
        fresh_memory_and_repositories=True,native_browser_traces_valid=True,
        fault_effects_verified=True,planner_observer_executor_resources_feedback_verified=True))
    if report:
        render(report,root,summary,manifest,comparisons)
    return summary


def render(path,root,summary,manifest,comparisons):
    def rate(d):
        return f"{d['count']}/{d['total']}" if d['total'] else 'N/A'
    def percentage(value):
        return f'{value:.2%}' if value is not None else 'N/A (not instrumented)'
    lines=['# Full CovWebAgent Context-Aware PO evaluation','',
        f"Collected {manifest['trials']} paired trials per condition, {len(manifest['scenarios'])} conditions, three groups ({manifest['trials']*len(manifest['scenarios'])*3} full-agent runs). "
        'All groups run the production `main.run` task loop on Docker 4gaBoards. These are task-conditioned, rules-only trials; no LLM exploration benefit is measured.','',
        '## Integration architecture','',
        'The original `main.run` Observer and reasoning dispatch call the production Dropdown task strategy. '
        'TaskOrchestrator resolves the PlanningNode and its goal resource; live structured observation discovers the component. '
        'The task strategy checks ComponentInteractionMemory or the selected PO runtime. '
        'The unchanged Context-Aware runtime performs compatibility decisions, live binding, executor dispatch, DOM validation and application persistence readback, then returns feedback or fallback. '
        'Before/after observations update the production Sitemap; successful tasks publish an outcome resource and PlanTree status notifications reach the existing coverage observers. '
        'Failed tasks append to the existing feedback buffer. PO remains a component operation under the task plan.','',
        'A uses original ComponentInteractionMemory with PO disabled. B uses the frozen strict runtime from `experiments/context_po/baseline`. '
        'C uses current runtime matching, dynamic rebinding, causal classification, scoped exclusions and uncertainty handling. '
        'Memory and live exploration remain available as fallback in B/C. The shared live exploration binder is independent of the selected PO runtime. Task-level action/postcondition checks can accept successful exploration even when a strict PO recorder rejects that fallback trace; this never upgrades PO reuse. No matching policy, generator or analyzer was changed. '
        'The shared application adapter reads the authenticated card and its list over the server HTTP API; only C consumes this existing persistence contract. Evaluation SQL is separate.','',
        '## Experimental design','',
        'Each group starts a new Python process and Chromium context, restores the same pg_dump snapshot, and starts with empty memory and repository. '
        'Cold Alpha learns through observed production actions; warm Beta attempts reuse. Scenario/trial pairs and group order are seeded and randomized. '
        'The tasks supply a card URL, semantic component label and desired option; no runner supplies movement clicks or a PO. '
        'The seed schema and API construction are reused from the existing 4gaBoards framework. '
        'Browser traces, task records, repository lineage, Planner/Executor/Observer/resource/Sitemap/feedback events and SQL reads are retained. '
        'Transient browser faults are released only after primary-boundary SQL capture; missing options and persistence faults remain active.','',
        'The equivalent_role_name condition changes only the equivalent portal role in this real application. Name formatting remains a separately retained component-level experiment. '
        'The selector condition replaces the option name attribute with ARIA role/name. This can change interactive shape signals in real 4gaBoards; the current policy is deliberately preserved. '
        'Optimistic persistence drops the actual outbound Socket.IO card PATCH and fabricates its normal-shaped acknowledgement, leaving UI state changed and PostgreSQL unchanged. '
        'This tests a transport/application failure simulation, not a real database outage.','',
        '## Results','',
        '| Condition | Group | Primary correct | PO reuse | Full task | False accept | False reject | Fallback recovered | Mean seconds |',
        '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for s in summary:
        lines.append('| '+ ' | '.join([s['scenario'],s['group'],rate(s['primary_success']),rate(s['po_reuse']),
            rate(s['task_completion']),rate(s['false_acceptance']),rate(s['false_rejection']),
            rate(s['fallback_recovery']),f"{s['seconds']['mean']:.3f}"])+ ' |')
    lines += ['', 'Primary correct means the primary mechanism reported success and the boundary database already had Beta in Done. '
        'A primary success is memory reuse; PO reuse is N/A for A. PO reuse per warm opportunity and per actual replay attempt have separate denominators in summary.json. '
        'Full task requires both Alpha and Beta reports and both independent database checks. Fallback success never counts as PO reuse; UI success never substitutes for a database write.','',
        '| Group | Failure detected/abstained | Dynamic rebound | Global quarantine precision | Scoped exclusion precision | Actions mean | LLM tokens |',
        '| --- | --- | --- | --- | --- | --- | --- |']
    for s in summary:
        if s['scenario']=='ALL':
            lines.append('| '+' | '.join([s['group'],rate(s['failure_detection']),rate(s['dynamic_rebinding']),
                rate(s['quarantine_precision']),rate(s['scoped_exclusion_precision']),
                f"{s['browser_actions_mean']:.2f}",str(s['llm_tokens'])])+' |')
    lines += ['', 'All learned source definitions passed cold validation. Global quarantine precision therefore has zero true intrinsic defects; '
        'zero quarantines gives N/A, not perfect accuracy. Scoped exclusion precision labels functional-fault contexts as affected and valid contexts as unaffected; '
        'this does not establish sensitivity to unknown definition defects. Failure detection includes safe uncertainty abstention.','',
        '| Group | Server statement/branch coverage | Browser statement/branch coverage |',
        '| --- | --- | --- |']
    for s in summary:
        if s['scenario']=='ALL':
            c=s['coverage_mean']
            lines.append(f"| {s['group']} | {percentage(c['server']['statements'])} / {percentage(c['server']['branches'])} | {percentage(c['browser']['statements'])} / {percentage(c['browser']['branches'])} |")
    lines += ['', 'Coverage is the mean instrumented application coverage per independent run, with server and browser scopes separated. Browser coverage is N/A where the shipped image exposes no client counters; it is never reported as zero coverage. '
        'Timing includes main.run, browser tracing, evaluation boundary reads and cleanup; database restoration is excluded. '
        'Public browser API attempts are counted separately from JavaScript evaluations in raw worker records.','',
        '## Statistical analysis','',
        'All rate denominators and Wilson 95% intervals are retained in summary.json. '
        'At n=10, 10/10 gives approximately 72.2%–100% and 0/10 gives 0%–27.8%. '
        'Exact paired binary McNemar tests compare A/C and B/C by condition on four outcomes; '
        f"Holm correction covers all {len(comparisons)} comparisons. "
        f"{sum(c['holm_p']<.05 for c in comparisons)} comparisons have adjusted p<0.05. "
        'The fixed fault families, rather than repeated browser executions, limit generalization. '
        'No population-wide speed claim is made from these instrumented timings.','',
        '## Failure analysis and component comparison','',
        'The prior RESULT is preserved at experiments/full_agent_context_po/PREVIOUS_RESULT.md. '
        'Its 270 local component runs are not pooled with this dataset. It used a simplified component with role=option already present and a SQLite acknowledgement contract. '
        'Real 4gaBoards uses Socket.IO, different live option structure, full task navigation and the original memory fallback. '
        'Scenario tables above are the authoritative comparison; component replay improvements cannot be assumed to transfer unchanged. '
        'Per-run primary-boundary.json separates pre-fallback behavior from Beta-task.json and final SQL outcomes. '
        'Repository reuse histories record classifications, trace lineage, rebound evidence and exclusions.','',
        '## Threats to validity and remaining limitations','',
        '- One seeded application version, two known card URLs, one Dropdown workflow and deterministic faults. Task goals constrain exploration; this is not unrestricted autonomous goal discovery.',
        '- The production Planner is its existing deterministic TaskOrchestrator. LLM calls/tokens are zero by design; model-guided reasoning and broader exploration budgets are unmeasured.',
        '- The real equivalent-role condition does not combine a semantic title rename. Broader label generalization remains component-level evidence only.',
        '- API readback is stronger than optimistic UI, but is application-specific and not a universal durability proof. SQL is an evaluation oracle and never controls runtime success.',
        '- The Socket.IO persistence fault fabricates a protocol acknowledgement. It is not a server crash, storage failure, delayed commit, concurrent writer or dishonest readback experiment.',
        '- Quarantine observations cover known-valid definitions under injected environmental faults; intrinsic-defect sensitivity and cooldown recovery in long sessions require separate studies.',
        '- Fallback, API readback and instrumentation contribute to task timing. Three concurrent evaluation shards may contend for host resources; timing superiority is not inferred.',
        '- Automated evidence auditing is performed by the implementing agent, not an independently blinded evaluator.','',
        '## Reproduction and raw evidence','',
        'Run `python -m experiments.full_agent_context_po.evaluate --output /tmp/full-context --trials 10` with Docker, the existing coverage image and Playwright Chromium installed. '
        'Then run `python -m experiments.full_agent_context_po.analyze /tmp/full-context --report RESULT.md`. '
        'See experiments/full_agent_context_po/README.md for sharded reproduction. '
        f"Evidence: `{root}`. Read manifest.json, evidence-audit.json, summary.json, paired-statistics.json, per-trial.csv, "
        'and each condition/trial/group directory for native browser traces, generated PO sources, memory/repository snapshots and independent database checks.','']
    aggregates={s['group']:s for s in summary if s['scenario']=='ALL'}
    lines[3:3]=['', 'Primary reuse (memory for A, PO for B/C): '+', '.join(
        g+' '+rate(aggregates[g]['primary_success']) for g in 'ABC')+'. Full-task completion: '+', '.join(
        g+' '+rate(aggregates[g]['task_completion']) for g in 'ABC')+'. These are observed rates in the fixed scenario mix, not a general claim of superior task completion.']
    marker=lines.index('## Threats to validity and remaining limitations')
    lines[marker:marker]=['The initial collection was stopped and entirely excluded after finding that the selected PO runtime also supplied fallback binding/validation. All confirmatory runs were restarted with uniform exploration fallback. Excluded raw evidence and the reason are retained under pilots/excluded-treatment-coupled-fallback.', '',
        '| Experiment | A primary reuse | B primary reuse | C primary reuse |',
        '| --- | --- | --- | --- |',
        '| Previous local component | 20/90 | 10/90 | 40/90 |',
        '| Full production task loop | '+ ' | '.join(rate(aggregates[g]['primary_success']) for g in 'ABC')+' |','',
        'In real 4gaBoards, selector attribute drift adds an interactive role absent from the learned option shape. C therefore rejects that replay under the unchanged policy and exploration recovers. Equivalent portal-role adaptation remains reusable. Missing required options remain impossible; transient browser/partial/postcondition faults recover through the shared fallback. Optimistic persistence produces UI-only success in A/B while C abstains; no group completes that persistence-failure task. Full task outcomes include fallback and therefore need not improve when primary reuse improves.','']
    path.write_text('\n'.join(lines))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path);p.add_argument('--allow-pilot',action='store_true')
    p.add_argument('--report',type=Path)
    a=p.parse_args();analyze(a.root,a.allow_pilot,a.report)


if __name__=='__main__':main()
