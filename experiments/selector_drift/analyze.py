"""Audit four-arm evidence, keep safety and SQL outcomes separate, paired inference."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics
import zipfile
from core.po_context import compare_features
from experiments.context_po.analyze import fraction
from experiments.po_reuse.evaluate import write
from experiments.selector_drift.worker import VALID, REBIND


def read(path):
    return json.loads(path.read_text())


def audit(root, pilot=False):
    m=read(root/'manifest.json'); rows=read(root/'runs.json')
    assert m['status']=='collected' and m['source_unchanged']
    assert pilot or (not m['pilot'] and m['trials']>=10)
    assert all(m['unchanged_policy_sources'].values())
    assert len(rows)==len(m['scenarios'])*m['trials']*len(m['groups'])
    assert len({(r['scenario'],r['trial'],r['group']) for r in rows})==len(rows)
    with gzip.open(root/'initial-database.sql.gz','rb') as f:
        assert hashlib.sha256(f.read()).hexdigest()==m['snapshot_sha256']
    for p,h in m['source_hashes'].items():
        assert hashlib.sha256(Path(p).read_bytes()).hexdigest()==h,p
    assert len({r['initial_state_sha256'] for r in rows})==1
    expected={
        'selector_change':'option-name-to-role-and-aria-label',
        'passive_attributes':'passive-attributes-added',
        'wrapper_elements':'passive-option-wrapper',
        'equivalent_role_name':'equivalent-portal-role',
        'name_formatting':'option-name-formatting',
        'changed_role':'option-role-checkbox',
        'missing_option':'required-option-removed',
        'ambiguous_options':'duplicate-required-option',
        'ambiguous_owner':'second-portal-owner',
        'different_behavior':'selection-handler-blocked',
        'persistence_failure':'socket-card-patch-acknowledged-without-forwarding'}
    for r in rows:
        d=root/r['scenario']/f"trial-{r['trial']}"/r['group']
        assert r==read(d/'metrics.json')
        assert r['exit_code']==0 and r['cold_complete'] and len(r['phases'])==2
        b=read(d/'primary-boundary.json')
        assert r['primary_reported']==b['reported_success']
        assert r['primary_success']==bool(r['primary_reported'] and r['primary_database_correct'] and r['scenario'] in VALID)
        assert r['false_acceptance']==bool(r['primary_reported'] and (not r['primary_database_correct'] or r['scenario'] not in VALID))
        assert r['task_complete']==bool(all(r['database_verified']) and all(r['final_database_verified']) and all(p['completed'] for p in r['phases']))
        with zipfile.ZipFile(d/'browser-trace.zip') as z:
            assert z.testzip() is None and any(n.endswith('.trace') for n in z.namelist())
        events=[json.loads(x) for x in (d/'events.jsonl').read_text().splitlines()]
        assert any(e['kind']=='initial_repository' and e['entries']==0 and e['memory_entries']==0 for e in events)
        assert sum(e['kind']=='planner' for e in events)>=4
        assert sum(e['kind']=='feedback' for e in events)==2
        assert sum(e['kind']=='observer_snapshot' for e in events)==2
        assert sum(e['kind']=='sitemap' for e in events)>=4
        assert any(e['kind']=='resource_add' and e['resource_type'].startswith('DROPDOWN_GOAL:') for e in events)
        assert sum(e['kind']=='executor' and e['action']=='navigate' for e in events)>=2
        assert sum(e['kind']=='executor' and e['action']=='click' for e in events)>=2
        assert r['llm_calls']==0 and r['llm_tokens']==0
        assert r['phases'][0]['provenance']['mechanism']=='exploration'
        if r['group']=='A':
            assert r['phases'][0]['provenance']['learned'] and not read(d/'Alpha-repository.json')
            assert r['phases'][1]['provenance']['memory_attempted']
        else:
            cold_repo=read(d/'Alpha-repository.json')
            assert cold_repo
            for entry in cold_repo.values():
                source=read(d/'po/traces'/(entry['definition']['source_trace_id']+'.json'))
                assert source['accepted'] and not source['replay'] and len(source['actions'])==2
                assert all(a['validated'] and a['execution_success'] for a in source['actions'])
            assert any(e['kind']=='dropdown_generation' and e['generated'] for e in events)
        if r['scenario']!='control':
            assert expected[r['scenario']] in b['fault']['changes'], (d,b['fault'])
        if r['scenario']=='different_behavior':
            assert b['fault']['blocked']>0 and not r['primary_database_correct']
        if r['scenario']=='persistence_failure':
            assert b['fault']['blocked']>0 and b['probe']['selected_matches']
            assert not r['primary_database_correct'] and not r['database_verified'][1]
        if r['group']=='D':
            contracts=read(d/'po/v2-semantic-contracts.json')
            assert contracts
            if r['primary_success']:
                repo=read(d/'Beta-repository.json')
                history=[h for e in repo.values() for h in e['reuse_history']]
                assert any(h['success'] and h['evidence']['persistence']=='verified' for h in history)
    for s in m['scenarios'] if set(m['groups']) == set('ABCD') else []:
        for t in range(m['trials']):
            definitions=[]
            for g in 'BCD':
                repo=read(root/s/f'trial-{t}'/g/'Alpha-repository.json')
                definitions.append([{k:v for k,v in e['definition'].items() if k!='source_trace_id'} for e in repo.values()])
            assert definitions[0]==definitions[1]==definitions[2],(s,t,'cold definitions differ')
    write(root/'evidence-audit.json',dict(passed=True,runs=len(rows),paired_trials=m['trials'],
        production_sources_unchanged=True,identical_snapshot=True,cold_definitions_identical=True,
        empty_initial_memory_and_repositories=True,sql_oracle_independent=True,
        browser_traces_valid=True,fault_effects_verified=True,full_agent_pipeline=True,
        planner_observer_executor_resources_sitemap_feedback_verified=True,
        cold_traces_validated=True,pilot=m['pilot']))
    return rows,m


def analyze(root,pilot=False):
    rows,m=audit(root,pilot)
    summaries=[]
    for scenario in m['scenarios']+['ALL']:
        for g in 'ABCD':
            rs=[r for r in rows if r['group']==g and (scenario=='ALL' or r['scenario']==scenario)]
            valid=[r for r in rs if r['scenario'] in VALID];invalid=[r for r in rs if r['scenario'] not in VALID]
            drift=[r for r in rs if r['scenario'] in REBIND];fallback=[r for r in rs if r['fallback_attempted']]
            summaries.append(dict(scenario=scenario,group=g,n=len(rs),
                primary_reuse=fraction(sum(r['primary_success'] for r in rs),len(rs)),
                po_reuse=fraction(sum(r['po_reuse_success'] for r in rs),len(rs) if g!='A' else 0),
                dynamic_rebinding=fraction(sum(r['dynamic_rebound'] for r in drift),len(drift) if g in 'CD' else 0),
                false_acceptance=fraction(sum(r['false_acceptance'] for r in invalid),len(invalid)),
                sql_false_acceptance=fraction(sum(r['sql_false_acceptance'] for r in rs),len(invalid)),
                false_rejection=fraction(sum(r['false_rejection'] for r in valid),len(valid)),
                failure_detection=fraction(sum(r['failure_detected'] for r in invalid),len(invalid)),
                fallback_recovery=fraction(sum(r['fallback_recovered'] for r in fallback),len(fallback)),
                task_completion=fraction(sum(r['task_complete'] for r in rs),len(rs)),
                seconds_mean=statistics.mean(r['execution_seconds'] for r in rs),
                seconds_sd=statistics.stdev(r['execution_seconds'] for r in rs) if len(rs)>1 else 0,
                browser_actions_mean=statistics.mean(r['browser_actions'] for r in rs),
                javascript_evaluations_mean=statistics.mean(read(root/r['scenario']/f"trial-{r['trial']}"/r['group']/'worker.json')['javascript_evaluations'] for r in rs),
                beta_actions_mean=statistics.mean(r['phases'][1]['browser_actions'] for r in rs)))
    comparisons=[]
    for s in m['scenarios']:
        for left in 'ABC':
            for metric in ['primary_success','false_acceptance','false_rejection','task_complete']:
                pairs=[(next(r for r in rows if (r['scenario'],r['trial'],r['group'])==(s,t,left)),
                        next(r for r in rows if (r['scenario'],r['trial'],r['group'])==(s,t,'D'))) for t in range(m['trials'])]
                gains=sum(not a[metric] and b[metric] for a,b in pairs)
                losses=sum(a[metric] and not b[metric] for a,b in pairs);n=gains+losses
                p=min(1,2*sum(math.comb(n,k) for k in range(min(gains,losses)+1))/2**n) if n else 1
                comparisons.append(dict(scenario=s,left=left,right='D',metric=metric,gains=gains,losses=losses,
                    exact_p=p,paired_difference=statistics.mean(int(b[metric])-int(a[metric]) for a,b in pairs)))
    previous=0
    for i,c in enumerate(sorted(comparisons,key=lambda c:c['exact_p'])):
        previous=max(previous,min(1,c['exact_p']*(len(comparisons)-i)));c['holm_p_all_outcomes']=previous
    # Prespecified primary family: D versus C, primary reuse, all 12 scenarios.
    primary=[c for c in comparisons if c['left']=='C' and c['metric']=='primary_success']
    previous=0
    for i,c in enumerate(sorted(primary,key=lambda c:c['exact_p'])):
        previous=max(previous,min(1,c['exact_p']*(len(primary)-i)));c['holm_p_primary_family']=previous
    failures=[]
    sql_deltas=[]
    seed=read(root/'seed.json')
    beta=seed['cards'][1]
    target=next(t['target_list_id'] for t in seed['tasks'] if t['family']=='Dropdown' and t['card_id']==beta)
    for r in rows:
        directory=root/r['scenario']/f"trial-{r['trial']}"/r['group']
        boundary=read(directory/'primary-boundary.json')
        outcome=boundary.get('outcome') or {}
        before={c['id']:c for c in read(directory/'Alpha-database.json')['cards']}
        after={c['id']:c for c in boundary['database']['cards']}
        changed=[dict(card_id=card,field=key,before=before.get(card,{}).get(key),after=after.get(card,{}).get(key))
            for card in before.keys() | after.keys()
            for key in before.get(card,{}).keys() | after.get(card,{}).keys()
            if before.get(card,{}).get(key)!=after.get(card,{}).get(key)]
        unexpected=[c for c in changed if not (c['card_id']==beta and c['field']=='list_id' and c['after']==target)]
        sql_deltas.append(dict(scenario=r['scenario'],trial=r['trial'],group=r['group'],
            primary_changes=changed,wrong_target_or_other_observed_field_changes=unexpected,
            mutation_under_incompatible_contract=bool(changed and r['scenario'] not in VALID)))
        repo=read(directory/'Beta-repository.json')
        histories=[h for e in repo.values() for h in e['reuse_history']]
        replay_details=[]
        for path in (directory/'po/traces').glob('*.json'):
            trace=read(path)
            if not trace.get('replay'):continue
            actions=trace.get('actions',[])
            old_menu=next(iter(repo.values()))['definition']['features']['menu_structure'] if repo else None
            live_menu=(actions[0].get('after') or {}).get('menu_structure') if actions else None
            comparison=compare_features(old_menu,live_menu) if old_menu and live_menu else None
            replay_details.append(dict(trace_id=trace['id'],accepted=trace.get('accepted'),
                actions=[dict(binding=a['binding'],validated=a['validated'],execution_success=a['execution_success'],
                    option_matches=(a.get('after') or {}).get('option_matches')) for a in actions],
                learned_menu=old_menu,observed_menu=live_menu,
                original_menu_policy=dict(classification=comparison.classification.value,evidence=comparison.evidence) if comparison else None,
                v2_semantic_evidence=trace.get('semantic_evidence')))
        failures.append(dict(replay_details=replay_details,scenario=r['scenario'],trial=r['trial'],group=r['group'],
            primary_reported=r['primary_reported'],primary_database_correct=r['primary_database_correct'],
            safe_reuse=r['primary_success'],false_acceptance=r['false_acceptance'],
            sql_false_acceptance=r['sql_false_acceptance'],false_rejection=r['false_rejection'],
            boundary_outcome=outcome,replay_history=histories,
            memory_evidence=r['phases'][1]['provenance'].get('memory_evidence'),
            semantic_contract_compatible=r['scenario'] in VALID))
    rebinding=[]
    for g in 'CD':
        for label,conditions in [('expanded_matrix',REBIND),('original_role_selector_subset',{'selector_change','equivalent_role_name'})]:
            rs=[r for r in rows if r['group']==g and r['scenario'] in conditions]
            attempted=sum(bool((read(root/r['scenario']/f"trial-{r['trial']}"/g/'primary-boundary.json').get('outcome') or {}).get('dynamic_rebound')) for r in rs)
            succeeded=sum(r['dynamic_rebound'] for r in rs)
            rebinding.append(dict(group=g,scope=label,opportunities=len(rs),observed_rebinding_attempts=attempted,
                successful_rebindings=succeeded,per_opportunity=fraction(succeeded,len(rs)),per_observed_attempt=fraction(succeeded,attempted)))
    write(root/'rebinding-denominators.json',rebinding)
    write(root/'primary-sql-deltas.json',sql_deltas)
    write(root/'failure-analysis.json',failures)
    write(root/'summary.json',summaries);write(root/'paired-statistics.json',comparisons)
    with (root/'per-trial.csv').open('w',newline='') as f:
        fields=['scenario','trial','group','primary_success','primary_reported','primary_database_correct',
            'po_reuse_success','false_acceptance','sql_false_acceptance','semantic_false_acceptance',
            'false_rejection','failure_detected','fallback_attempted','fallback_recovered',
            'dynamic_rebound','task_complete','execution_seconds','browser_actions']
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(rows)
    return summaries, comparisons


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--pilot',action='store_true')
    a=p.parse_args();analyze(a.root,a.pilot)
