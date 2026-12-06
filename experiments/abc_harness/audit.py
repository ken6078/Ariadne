"""Offline evidence audit; incomplete smoke runs can never become eligible."""
import argparse
import hashlib
import gzip
import json
from pathlib import Path
import subprocess
from experiments.po_reuse.evaluate import write
from experiments.abc_harness.boundary import evaluate_boundary


def audit(root):
    from experiments.context_po.source_integrity import verify_sources
    integrity=verify_sources()
    manifest=json.loads((root/'manifest.json').read_text())
    smoke=json.loads((root/'smoke.json').read_text())
    rows=json.loads((root/'runs.json').read_text())
    identity=[];isolation=[];reuse=[];bindings=[];functional=[];initial_states=[];boundaries=[]
    for workflow in ('project','board','list'):
        for phase in ('cold','warm'):
            selected=[r for r in rows if r['workflow']==workflow and r['phase']==phase]
            actual_tasks=[];actual_snapshots=[];states=[]
            shared=json.loads((root/workflow/'shared-tasks.json').read_text()) if selected else {}
            for row in selected:
                directory=root/workflow/row['group']/phase
                spec=json.loads((directory/'tasks.json').read_text())[0]
                actual_tasks.append(spec==shared[phase] and hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()==row['task_sha256'])
                state=json.loads((directory/'initial-full-state.json').read_text())
                states.append({table:sorted(values,key=lambda item:json.dumps(item,sort_keys=True)) for table,values in state.items()})
                snapshot=root/workflow/('cold-database.sql.gz' if phase=='cold' else 'post-learning-database.sql.gz')
                actual_snapshots.append(hashlib.sha256(gzip.decompress(snapshot.read_bytes())).hexdigest()==row['snapshot_sha256'])
            initial_states.append(dict(workflow=workflow,phase=phase,verified=len(states)==3 and states[0]==states[1]==states[2]))
            identity.append(dict(workflow=workflow,phase=phase,groups=[r['group'] for r in selected],
                actual_task_files_match_hashes=all(actual_tasks) if selected else None,
                actual_database_dumps_match_hashes=all(actual_snapshots) if selected else None,
                verified=len(selected)==3 and all(actual_tasks) and all(actual_snapshots)
                    and len({r['task_sha256'] for r in selected})==1 and len({r['snapshot_sha256'] for r in selected})==1))
    for row in rows:
        directory=root/row['workflow']/row['group']/row['phase']
        task_report=json.loads((directory/'task.json').read_text())
        spec=json.loads((directory/'tasks.json').read_text())[0]
        events=[json.loads(line) for line in (directory/'events.jsonl').read_text().splitlines()]
        boundary=evaluate_boundary(directory,row['group'],row['workflow'],spec,task_report,json.loads((directory/'oracle.json').read_text()),events)
        boundaries.append(dict(workflow=row['workflow'],group=row['group'],phase=row['phase'],verified=boundary['qualified'],evidence=boundary))
        semantic=task_report.get('semantic_bindings',[])
        bindings.append(dict(workflow=row['workflow'],group=row['group'],phase=row['phase'],
            verified=bool(semantic) and all(b.get('adapter')=='live-semantic-v2' and b.get('selected') is not None for b in semantic)))
        oracle=json.loads((directory/'oracle.json').read_text())
        functional.append(dict(workflow=row['workflow'],group=row['group'],phase=row['phase'],
            verified=row['completed'] and oracle['completed'] and oracle['api_sql_agree'] and not row['fallback'] and not row['error']
                and (row['workflow']!='list' or row['persistent_open'])))
        if row['group'] in 'AB':
            isolation.append(dict(workflow=row['workflow'],group=row['group'],phase=row['phase'],
                verified=row['runtime'].get('active') is False and row['runtime'].get('constructions')==[]
                    and not (directory/'po/repository.json').exists()
                    and row['runtime'].get('memory_enabled') is (row['group']=='B'),
                memory_enabled=row['runtime'].get('memory_enabled')))
        if row['phase']=='warm' and row['group']=='B':
            cold=directory.parent/'cold'
            transferred=json.loads((directory/'memory-before.json').read_text())==json.loads((cold/'memory-after.json').read_text())
            events=[json.loads(line) for line in (directory/'events.jsonl').read_text().splitlines()]
            executed=any(e['kind']=='executor' and e.get('action')=='interaction_steps' and e.get('success') for e in events)
            reuse.append(dict(workflow=row['workflow'],group='B',transferred=transferred,executor_steps_executed=executed,verified=row['reuse_success'] and transferred and executed and not row['fallback']))
        if row['phase']=='warm' and row['group']=='C':
            repository=json.loads((directory/'po/repository.json').read_text())
            history=[h for entry in repository.values() for h in entry['reuse_history']]
            reuse.append(dict(workflow=row['workflow'],group='C',actual_successful_replay_events=sum(h['success'] for h in history),verified=row['reuse_success'] and any(h['success'] for h in history) and not row['fallback'],fallback=row['fallback']))
    frozen=['main.py','core/page_objects.py','core/form_objects.py','core/po_context.py','core/dropdown_objects.py','core/date_picker_objects.py','core/po_runtime.py']
    unchanged={}
    for path in frozen:
        before=subprocess.check_output(['git','show','HEAD:'+path])
        unchanged[path]=hashlib.sha256(before).hexdigest()==hashlib.sha256(Path(path).read_bytes()).hexdigest()
    # This repair explicitly authorizes only canonical form candidate lookup.
    # Keep reporting the real HEAD comparison; verify the exact allowed delta
    # independently instead of claiming the modified runtime is unchanged.
    original=subprocess.check_output(['git','show','HEAD:core/form_objects.py'],text=True)
    expected=original.replace('from agent_framework import ActionCommand\n',
        'from agent_framework import ActionCommand\nfrom core.semantic_identity import form_candidate_identity\n').replace(
        "and p['steps'][0]['label']==identity['opener'] and p['steps'][-1]['label']==identity['submit']),None)",
        "and form_candidate_identity(p['steps'][0]['label'],p['steps'][-1]['label'])\n"
        "                ==form_candidate_identity(identity['opener'],identity['submit'])),None)")
    authorized={'core/form_objects.py':Path('core/form_objects.py').read_text()==expected}
    archived={path:hashlib.sha256((root/'collected-source'/path).read_bytes()).hexdigest()==expected
              for path,expected in manifest['source_sha256'].items()}
    current={path:hashlib.sha256(Path(path).read_bytes()).hexdigest()==expected
             for path,expected in manifest['source_sha256'].items()}
    qualified=bool(smoke['passed'] and len(rows)==18 and all(x['verified'] for x in identity+initial_states+isolation+reuse+bindings+functional+boundaries)
                   and len(isolation)==12 and len(reuse)==6
                   and all(ok or authorized.get(path,False) for path,ok in unchanged.items())
                   and all(archived.values()) and all(current.values()) and manifest.get('source_unchanged_during_collection'))
    return dict(smoke_passed=smoke['passed'],smoke_qualified=qualified,confirmatory_eligible=False,
                identity=identity,equivalent_initial_sql_states=initial_states,baseline_isolation=isolation,
                reuse_evidence=reuse,shared_semantic_bindings=bindings,functional_checks=functional,task_boundary_checks=boundaries,
                frozen_production_sources_unchanged=unchanged,archived_source_hashes_verified=archived,
                authorized_candidate_lookup_delta_verified=authorized,
                revision_source_integrity=integrity,
                current_source_matches_collection=current,
                confirmatory_trials=manifest['confirmatory_trials'],historical_data_used=False,
                note='Qualification permits pilot-based sample-size planning only. Confirmatory collection was not requested or launched.')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args()
    write(args.root/'evidence-audit.json',audit(args.root))
