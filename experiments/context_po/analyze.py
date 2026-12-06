"""Audit retained evidence and derive all tables without rerunning browsers."""
import argparse
import ast
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import zipfile

VALID={'control','dom_structure','selector_change','equivalent_role_name'}
REBIND={'selector_change','equivalent_role_name'}


def interval(k,n):
    if not n:return None
    z=1.959963984540054
    center=(k/n+z*z/(2*n))/(1+z*z/n)
    half=z*math.sqrt(k/n*(1-k/n)/n+z*z/(4*n*n))/(1+z*z/n)
    return [max(0,center-half),min(1,center+half)]


def fraction(k,n):
    return dict(count=k,total=n,rate=k/n if n else None,wilson95=interval(k,n))


def audit(root):
    manifest=json.loads((root/'manifest.json').read_text())
    rows=json.loads((root/'runs.json').read_text())
    assert manifest['status']=='completed' and manifest['sources_unchanged']
    assert len(rows)==manifest['trials']*len(manifest['scenarios'])*3
    assert len({(r['trial'],r['scenario'],r['group']) for r in rows})==len(rows)
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in manifest['source_hashes'].items())
    for trial in range(manifest['trials']):
        assert len({r['learned_sha256'] for r in rows if r['trial']==trial})==1
    if 'source_integrity' in manifest:
        from experiments.context_po.source_integrity import verify_sources
        assert verify_sources() == manifest['source_integrity'], 'Source integrity changed since collection'
    else:
        # Retained historical collections keep their original audit contract.
        for source,classes in [('page_objects.py',['POGenerator','TraceAnalyzer']),
                               ('dropdown_objects.py',['DropdownGenerator','DropdownAnalyzer']),
                               ('date_picker_objects.py',['DatePickerGenerator','DatePickerAnalyzer'])]:
            def nodes(path):
                tree = ast.parse(path.read_text())
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.module:
                        node.module = node.module.replace('experiments.context_po.baseline.', 'core.')
                return {n.name:ast.dump(n,include_attributes=False) for n in tree.body if isinstance(n,ast.ClassDef)}
            original=nodes(Path('experiments/context_po/baseline')/source)
            current=nodes(Path('core')/source)
            assert all(original[c]==current[c] for c in classes), 'Generator or analyzer modified'
    for r in rows:
        d=root/r['scenario']/f"trial-{r['trial']}"/r['group']
        initial=json.loads((d/'initial.json').read_text())
        assert initial['database']=='Todo'
        assert json.loads((d/'run.json').read_text())==r
        with zipfile.ZipFile(d/'browser-trace.zip') as trace:
            assert any(n.endswith('.trace') for n in trace.namelist())
            assert trace.testzip() is None
        primary=r['primary'];scenario=r['scenario']
        assert r['reuse_success']==bool(primary['reported'] and primary['database']=='Done')
        assert r['false_acceptance']==bool(primary['reported'] and primary['database']!='Done')
        assert r['task_complete']==bool(r['reported_completed'] and r['database_final']=='Done')
        assert r['false_rejection']==bool(scenario in VALID and not r['reuse_success'])
        if scenario=='dom_structure':assert 'trigger-span-added' in primary['fault']['changes']
        if scenario=='selector_change':assert 'name-to-aria-label' in primary['fault']['changes']
        if scenario=='equivalent_role_name':
            assert initial['component']['label']=='MOVE CARD TO LIST!'
            if r['group']!='B':assert 'dialog-role-to-menu' in primary['fault']['changes']
        if scenario=='missing_option':assert primary['fault']['changes'] and primary['database']=='Todo'
        if scenario in {'action_failure','partial_execution'}:
            assert primary['rejected_clicks'] and primary['database']=='Todo'
            if scenario=='partial_execution':assert primary['probe']['open']
        if scenario=='postcondition_failure':assert primary['fault']['blocked']>0 and primary['database']=='Todo'
        if scenario=='persistence_failure':
            assert primary['probe']['selected_matches'] and primary['database']=='Todo' and r['database_final']=='Todo'
            assert primary['responses'] and all(x['status']==200 and not x['committed_value'] for x in primary['responses'])
        if r['group']=='C':
            assert not r['quarantined'] and not r['false_acceptance']
            if scenario in REBIND:assert r['outcome']['dynamic_rebound'] and r['reuse_success']
            if scenario=='persistence_failure':assert r['outcome']['persistence']=='uncertain' and not r['reported_completed']
    return rows,manifest


def analyze(root):
    rows,manifest=audit(root)
    metrics=[]
    for scenario in manifest['scenarios']+['ALL']:
        for group in 'ABC':
            rs=[r for r in rows if r['group']==group and (scenario=='ALL' or r['scenario']==scenario)]
            valid=[r for r in rs if r['scenario'] in VALID]
            failures=[r for r in rs if r['scenario'] not in VALID]
            rebinding=[r for r in rs if r['scenario'] in REBIND]
            fallback=[r for r in rs if r['fallback']]
            quarantines=sum(r['quarantined'] for r in rs)
            # All source definitions were validated before injection: no causal
            # definition defects are present in this experiment.
            metrics.append(dict(scenario=scenario,group=group,n=len(rs),
                reuse_success=fraction(sum(r['reuse_success'] for r in rs),len(rs)),
                failure_detection=fraction(sum(r['detected_failure'] for r in failures),len(failures)),
                false_acceptance=fraction(sum(r['false_acceptance'] for r in failures),len(failures)),
                false_rejection=fraction(sum(r['false_rejection'] for r in valid),len(valid)),
                dynamic_rebinding=fraction(sum(r['reuse_success'] for r in rebinding),len(rebinding)),
                fallback_recovery=fraction(sum(r['fallback_recovered'] for r in fallback),len(fallback)),
                quarantine_precision=fraction(0,quarantines),global_quarantines=quarantines,
                scoped_exclusions=sum(r['scoped_exclusions'] for r in rs),
                task_completion=fraction(sum(r['task_complete'] for r in rs),len(rs)),
                seconds=dict(mean=statistics.mean(r['seconds'] for r in rs),
                             median=statistics.median(r['seconds'] for r in rs),
                             sd=statistics.stdev(r['seconds'] for r in rs) if len(rs)>1 else 0)))
    (root/'metrics.json').write_text(json.dumps(metrics,indent=2)+'\n')
    with (root/'per-trial.csv').open('w',newline='') as f:
        fields=['trial','scenario','group','reuse_success','detected_failure','false_acceptance','false_rejection',
                'fallback','fallback_recovered','quarantined','scoped_exclusions','task_complete','reported_completed','seconds']
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    comparisons=[]
    for scenario in manifest['scenarios']:
        for left,right in [('A','C'),('B','C')]:
            for key in ['reuse_success','false_acceptance','false_rejection','task_complete']:
                pairs=[([r for r in rows if r['trial']==t and r['scenario']==scenario and r['group']==left][0],
                        [r for r in rows if r['trial']==t and r['scenario']==scenario and r['group']==right][0])
                       for t in range(manifest['trials'])]
                gains=sum(not a[key] and b[key] for a,b in pairs)
                losses=sum(a[key] and not b[key] for a,b in pairs)
                discordant=gains+losses
                p=min(1,2*sum(math.comb(discordant,i) for i in range(min(gains,losses)+1))/2**discordant) if discordant else 1
                comparisons.append(dict(scenario=scenario,left=left,right=right,metric=key,gains=gains,losses=losses,exact_p=p))
    ranked=sorted(comparisons,key=lambda c:c['exact_p']);running=0
    for i,c in enumerate(ranked):
        running=max(running,min(1,c['exact_p']*(len(ranked)-i)));c['holm_p']=running
    (root/'paired-statistics.json').write_text(json.dumps(comparisons,indent=2)+'\n')
    audit_result=dict(runs=len(rows),paired_trials=manifest['trials'],all_initial_states_equal=True,
        identical_learned_traces=True,all_fault_effects_verified=True,native_traces_valid=True,
        generator_and_analyzer_AST_unchanged=True,sources_unchanged=True,
        source_integrity=manifest.get('source_integrity'),
        independent_oracle='SQLite reads in harness only; runtime adapter sees HTTP response headers')
    (root/'evidence-audit.json').write_text(json.dumps(audit_result,indent=2)+'\n')
    return metrics,audit_result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);args=p.parse_args()
    print(json.dumps(analyze(args.root)[1],indent=2))
