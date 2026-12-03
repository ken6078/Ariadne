"""Audit raw evidence and derive tables, paired statistics, costs and CSVs."""
from __future__ import annotations
import argparse
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path
import random
from statistics import mean, median, stdev
from core.page_objects import TraceAnalyzer, validate_po
from experiments.po_reuse.evaluate import write


def stats(values):
    return dict(n=len(values), mean=mean(values), median=median(values),
                sd=stdev(values) if len(values)>1 else 0.0)


def paired(values, seed=20261203):
    """Exact sign-flip test for paired mean; percentile paired bootstrap CI."""
    n = len(values)
    observed = abs(mean(values))
    p = sum(abs(mean(x*s for x,s in zip(values, signs))) >= observed-1e-12
            for signs in itertools.product((-1,1), repeat=n)) / 2**n
    rng = random.Random(seed)
    samples = sorted(mean(rng.choices(values, k=n)) for _ in range(10000))
    return dict(stats(values), mean_difference_ci95=[samples[249], samples[9749]],
                exact_two_sided_p=p)


def analyze(root):
    runs = json.loads((root/'runs.json').read_text())
    manifest = json.loads((root/'manifest.json').read_text())
    seed = json.loads((root/'seed.json').read_text())
    assert len(runs) == 3*manifest['trials']
    assert manifest['implementation_unchanged']
    assert hashlib.sha256(__import__('gzip').decompress((root/'initial-database.sql.gz').read_bytes())).hexdigest() == manifest['snapshot_sha256']
    assert len({r['initial_state_sha256'] for r in runs}) == 1
    rows, audits = [], []
    for r in runs:
        directory = root / f"trial-{r['trial']}" / r['group']
        load = lambda name: json.loads((directory/name).read_text())
        events = [json.loads(line) for line in (directory/'events.jsonl').read_text().splitlines()]
        initial = load('initial-state.json')
        assert [e['entries'] for e in events if e['kind']=='initial_repository'] == [0]
        assert [e['memory_entries'] for e in events if e['kind']=='initial_repository'] == [0]
        assert sum(e['kind']=='initial_authenticated_context' for e in events) == 1
        assert (directory/'browser-trace.zip').stat().st_size > 0
        cold, warm = r['phases']
        phases = dict(cold=cold, warm=warm)
        row = dict(trial=r['trial'], group=r['group'], task_complete=r['successful'],
                   database_verified=all(r['database_verified']), process_seconds=r['execution_seconds'],
                   browser_actions=r['browser_action_count'], executor_commands=r['executor_commands'],
                   javascript_evaluations=r['javascript_evaluations'], llm_tokens=r['llm_tokens'],
                   llm_calls=r['llm_calls'], generation_attempts=r['generation_attempts'],
                   generated=r['generated'], po_attempts=r['reuse_attempts'], po_successes=r['reuse_successes'],
                   memory_attempts=r['memory_attempts'], memory_successes=r['memory_successes'],
                   fallback_count=r['fallback_count'])
        row['total_task_seconds'] = cold['duration']+warm['duration']
        for phase,e in phases.items():
            row[phase+'_seconds'] = e['duration']
            row[phase+'_navigation_seconds'] = e['navigation_seconds']
            row[phase+'_operation_seconds'] = e['operation_seconds']
            row[phase+'_actions'] = e['browser_actions']
            row[phase+'_mechanism'] = e['provenance']['mechanism']
            within = [x for x in events if e['seconds']-e['duration'] <= x['seconds'] <= e['seconds']]
            row[phase+'_generation_seconds'] = sum(x['duration'] for x in within if x['kind']=='dropdown_generation')
            # Outer repository methods include flush; never add nested flush twice.
            row[phase+'_repository_seconds'] = sum(x['duration'] for x in within if x['kind']=='overhead' and x['owner']=='PORepository' and x['method']!='flush')
            row[phase+'_repository_io_seconds'] = sum(x['duration'] for x in within if x['kind']=='overhead' and x['owner']=='PORepository' and x['method']=='flush')
            row[phase+'_trace_io_seconds'] = sum(x['duration'] for x in within if x['kind']=='overhead' and x['owner']=='TraceRecorder')
            row[phase+'_memory_seconds'] = sum(x['duration'] for x in within if x['kind']=='overhead' and x['owner']=='ComponentInteractionMemory')
        row['total_operation_seconds'] = row['cold_operation_seconds']+row['warm_operation_seconds']
        row['po_artifact_bytes'] = sum(p.stat().st_size for p in (directory/'po').rglob('*') if p.is_file())
        # DB evidence: Alpha moved alone in cold; Beta moved in warm; both start Todo.
        by_id = lambda state: {c['id']:c for c in state['cards']}
        before, alpha, beta = map(by_id, (initial,load('Alpha-database.json'),load('Beta-database.json')))
        a,b = seed['cards']
        targets = [t['target_list_id'] for t in seed['tasks'] if t['family']=='Dropdown']
        db_ok = (before[a]['list_id'] != targets[0] and before[b]['list_id'] != targets[1]
                 and alpha[a]['list_id']==targets[0] and alpha[b]['list_id']==before[b]['list_id']
                 and beta[a]['list_id']==targets[0] and beta[b]['list_id']==targets[1])
        audit = dict(trial=r['trial'],group=r['group'],database_sequence_valid=db_ok,
                     mechanism_valid=r['mechanism_valid'])
        memory = load('Alpha-memory.json')
        repo = load('Beta-repository.json')
        if r['group']=='A':
            assert not memory and not repo and not r['memory_attempts'] and not r['reuse_attempts']
        else:
            assert len(memory)==1 and next(iter(memory.values()))['recipe']['steps']
        if r['group']=='B':
            assert [(e['hit'], e['recipe']) for e in events if e['kind']=='memory_suggestion'] == [(False,None),(True,'step_plan')]
            assert sum(e['kind']=='memory_remember_success' and not e['disabled'] for e in events)==2
            assert r['memory_attempts']==1 and r['memory_successes']==1 and not repo
            assert warm['provenance']['memory_evidence']['api_evidence']
        if r['group']=='C':
            assert r['generated']==r['reuse_attempts']==r['reuse_successes']==len(repo)==1
            assert r['memory_attempts']==0
            assert [(e['hit'],e['recipe']) for e in events if e['kind']=='memory_suggestion']==[(False,None)]
            entry = next(iter(repo.values()))
            validate_po(entry['definition'])
            traces = [json.loads(p.read_text()) for p in (directory/'po/traces').glob('*.json')]
            traces = [t for t in traces if t.get('component_type')=='dropdown']
            assert len(traces)==2 and all(TraceAnalyzer.qualifies(t) and t['accepted'] for t in traces)
            cold_trace = next(t for t in traces if not t['replay'])
            warm_trace = next(t for t in traces if t['replay'])
            assert cold_trace['id']==entry['definition']['source_trace_id']
            assert cold_trace['actions'][0]['component_id']!=warm_trace['actions'][0]['component_id']
            dispatched = {x['sequence']:x for x in map(json.loads,(directory/'po/actions.jsonl').read_text().splitlines())}
            assert all(x==dispatched[x['sequence']] for t in traces for x in t['actions'])
            assert entry['successes']==1 and entry['failures']==0 and not entry['unreliable']
            audit.update(cold_trace_id=cold_trace['id'],warm_trace_id=warm_trace['id'],definition_id=entry['definition']['id'])
        assert db_ok and r['successful'] and r['mechanism_valid']
        audits.append(audit)
        rows.append(row)
    with (root/'per-trial.csv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    write(root/'per-trial.json',rows)
    write(root/'evidence-audit.json',audits)
    summary={}
    metrics=[k for k,v in rows[0].items() if isinstance(v,(float,int)) and not isinstance(v,bool) and k not in ('trial',)]
    for g in 'ABC':
        group=[r for r in rows if r['group']==g]
        summary[g]={k:stats([r[k] for r in group]) for k in metrics}
        for name,successes,attempts in [('generation','generated','generation_attempts'),('po_reuse','po_successes','po_attempts'),('memory_reuse','memory_successes','memory_attempts')]:
            a=sum(r[attempts] for r in group);s=sum(r[successes] for r in group)
            summary[g][name+'_rate']=dict(successes=s,attempts=a,rate=s/a if a else None)
        attempts=sum(r['memory_attempts']+r['po_attempts'] for r in group)
        summary[g]['fallback_rate']=sum(r['fallback_count'] for r in group)/attempts if attempts else None
        summary[g]['task_completion_rate']=sum(r['task_complete'] for r in group)/len(group)
    pairs={}
    indexed={(r['trial'],r['group']):r for r in rows}
    for baseline in 'AB':
        pairs['C-'+baseline]={k:paired([indexed[t,'C'][k]-indexed[t,baseline][k] for t in range(manifest['trials'])])
                              for k in ('cold_operation_seconds','warm_operation_seconds','total_operation_seconds','total_task_seconds','process_seconds','browser_actions')}
    # Holm adjustment across all 12 exploratory comparisons.
    tests=sorted((v['exact_two_sided_p'],name,k) for name,group in pairs.items() for k,v in group.items())
    adjusted=0.0
    for i,(p,name,k) in enumerate(tests):
        adjusted=max(adjusted,min(1.0,p*(len(tests)-i)))
        pairs[name][k]['holm_adjusted_p']=adjusted
    amortization={}
    for baseline in 'AB':
        extra=summary['C']['cold_operation_seconds']['mean']-summary[baseline]['cold_operation_seconds']['mean']
        saving=summary[baseline]['warm_operation_seconds']['mean']-summary['C']['warm_operation_seconds']['mean']
        amortization[baseline]=dict(extra_cold_seconds=extra,saving_per_warm_seconds=saving,
                                  reuses_to_amortize=max(0,math.ceil(extra/saving)) if saving>0 else None)
    write(root/'summary.json',summary)
    write(root/'paired-statistics.json',pairs)
    write(root/'amortization.json',amortization)
    print(json.dumps(dict(summary=summary,paired=pairs,amortization=amortization),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    analyze(parser.parse_args().root)
