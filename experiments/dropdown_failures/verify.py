"""Audit fault effects directly from raw evidence, independently of metric labels."""
import argparse
import csv
import json
from pathlib import Path
import zipfile
from experiments.po_reuse.evaluate import write


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    args=p.parse_args(); root=args.root
    def read(path):return json.loads(path.read_text())
    seed=read(root/'seed.json'); beta=seed['cards'][1]; alpha=seed['cards'][0]
    targets={t['card_id']:t['target_list_id'] for t in seed['tasks'] if t['family']=='Dropdown'}
    rows=[]
    for run in read(root/'runs.json'):
        s,g,t=run['scenario'],run['group'],run['trial']
        d=root/s/f'trial-{t}'/g
        initial=read(d/'initial-state.json'); final=read(d/'final-state.json')
        cold=read(d/'Alpha-database.json')
        events=[json.loads(line) for line in (d/'fault-events.jsonl').read_text().splitlines()]
        boundaries=[e for e in events if e['kind']=='reuse_boundary']
        ends=[e for e in events if e['kind']=='reuse_end']
        starts=[e for e in events if e['kind']=='reuse_start']
        def card(state,key):return next(c for c in state['cards'] if c['id']==key)
        todo=card(initial,beta)['list_id']
        checks={
            'cold_alpha_done':card(cold,alpha)['list_id']==targets[alpha],
            'cold_beta_todo':card(cold,beta)['list_id']==todo,
            'final_alpha_done':card(final,alpha)['list_id']==targets[alpha],
            'final_beta_expected':card(final,beta)['list_id']==(todo if s=='missing_option' else targets[beta]),
            'worker_exit_zero':run['exit_code']==0,
            'learned_memory':bool(read(d/'Alpha-memory.json')),
        }
        with zipfile.ZipFile(d/'browser-trace.zip') as z:
            checks['native_trace_intact']=z.testzip() is None and any(n.endswith('.trace') for n in z.namelist())
        production_events=[json.loads(line) for line in (d/'events.jsonl').read_text().splitlines()]
        initial_repositories=[e for e in production_events if e['kind']=='initial_repository']
        checks['empty_initial_learning']=bool(initial_repositories) and all(e['entries']==0 and e['memory_entries']==0 for e in initial_repositories)
        installed=next(e for e in events if e['kind']=='installed')
        boundary=boundaries[0] if boundaries else None
        end=ends[0] if ends else None
        if s=='dom_structure' and g=='C':
            checks['fault_effect']=installed['evidence']['fault']['changes']==['trigger-span-added'] and not boundaries
            checks['no_primary_replay']=not starts
            component=next(e for e in events if e['kind']=='component')
            checks['shape_mismatch_observed']=component['features']['shape'][-1]=='span:'
            why='Changed closed shape; C declines replay; memory fallback persists Done.'
        else:
            checks['single_primary_replay']=len(starts)==len(ends)==len(boundaries)==1
            if boundary:
                probe=boundary['probe']; fault=boundary['fault']
                expected_replay=s in ('control','dom_structure')
                checks['replay_database_expected']=card(boundary['database'],beta)['list_id']==(targets[beta] if expected_replay else todo)
                checks['reported_replay_expected']=end['reported_success']==expected_replay
                checks['replay_alpha_unchanged']=card(boundary['database'],alpha)['list_id']==targets[alpha]
                if s in ('control','dom_structure'):
                    checks['fault_effect']=probe['selected_matches'] and not probe['open'] and (s=='control' or bool(fault['changes']))
                    why='Valid replay selects Done and closes; PostgreSQL agrees.'
                elif s=='selector_change':
                    checks['fault_effect']=fault['changes']==['dialog-role-to-menu'] and probe['menu_structure']['role']=='menu' and probe['open'] and not probe['selected_matches']
                    checks['failure_evidence']=end.get('error')=='Portal structure changed' if g=='C' else bool(end['step_errors'])
                    why='Changed role invalidates reuse; live fallback persists Done.'
                elif s=='missing_option':
                    checks['fault_effect']=bool(fault['changes']) and probe['open'] and probe['option_matches']==0 and not probe['selected_matches']
                    why='Done removed; replay and fallback leave original Todo; no wrong option accepted.'
                elif s=='action_failure':
                    checks['fault_effect']=any(e['kind']=='click_rejected' for e in events) and not probe['open'] and not probe['selected_matches']
                    why='Click rejection leaves closed Todo at replay boundary; fallback persists Done.'
                elif s=='postcondition_failure':
                    checks['fault_effect']=fault['blocked']>0 and probe['open'] and not probe['selected_matches']
                    if g=='C':
                        actions=end['trace']['actions']
                        checks['successful_click_failed_validation']=actions[-1]['execution_success'] and not actions[-1]['validated'] and actions[-1]['binding']['kind']=='option'
                    else:
                        checks['executor_success_task_rejected']=end['executor_success'] and not end['step_errors'] and not end['reported_success']
                    why='Selection event intercepted after click; Todo at replay boundary; fallback persists Done.'
                else:
                    checks['fault_effect']=any(e['kind']=='click_rejected' and e['name']=='Done' for e in events) and probe['open'] and probe['option_matches']==1 and not probe['selected_matches']
                    why='Open succeeds, selection rejected; fallback resumes from open menu and persists Done.'
            else:
                checks['missing_required_boundary']=False; why='Missing required raw replay evidence.'
        if g=='C':
            before=read(d/'learned-before-fault.json')['repository']; after=read(d/'Beta-repository.json')
            checks['source_definition_healthy']=len(before)==1 and all(not e['unreliable'] for e in before.values())
            expected_quarantine=s not in ('control','dom_structure')
            checks['quarantine_expected']=all(after[k]['unreliable']==expected_quarantine for k in before)
            checks['quarantine_history']=all(bool(after[k]['failures'])==expected_quarantine for k in before)
        rows.append(dict(scenario=s,trial=t,group=g,passed=all(checks.values()),checks=checks,
                         expected_and_observed=why,evidence=str(d.relative_to(root))))
    write(root/'fault-effect-audit.json',rows)
    with (root/'fault-review.csv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=['scenario','trial','group','passed','expected_and_observed','evidence'])
        writer.writeheader();writer.writerows({k:v for k,v in r.items() if k!='checks'} for r in rows)
    summary=dict(runs=len(rows),all_passed=all(r['passed'] for r in rows),
                 failures=[r for r in rows if not r['passed']])
    write(root/'fault-effect-summary.json',summary)
    print(json.dumps(summary,indent=2))
    if not summary['all_passed']:raise SystemExit(1)

if __name__=='__main__':main()
