"""Portable reviewed projections; complete native/browser/SQL captures stay in raw/."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from statistics import mean
from experiments.inline_forms.audit import read
from experiments.po_reuse.evaluate import write


def export(root,dest):
    trials=read(root/'inline-pairs-1-5.json');audits=read(root/'inline-audit.json')
    dest.mkdir(parents=True,exist_ok=True)
    rows=[]
    for trial,audit in zip(trials,audits):
        example=dest/'examples'/str(trial['number']);example.mkdir(parents=True,exist_ok=True)
        source=root/trial['source'];replay=root/trial['replay']
        entries=read(source/'po/repository.json')
        definitions=[v['definition'] for v in entries.values() if v['definition'].get('completion',{}).get('form_state')=='open-reset']
        row=dict(number=trial['number'],source=trial['source'],replay=trial['replay'],inline_candidates=len(definitions),qualified_inline_source_traces=0,audit=audit,
                 source_result=trial['source_result'],replay_result=trial['replay_result'],learning=trial['learning'])
        if len(definitions)==1:
            po=definitions[0];trace=read(source/'po/traces'/(po['source_trace_id']+'.json'))
            row['qualified_inline_source_traces']=int(trace['accepted'])
            write(example/'generated-po.json',po);write(example/'source-trace.json',trace)
            events=list(map(json.loads,(source/'events.jsonl').read_text().splitlines()))
            indices={a['source_reference']['event_index'] for a in trace['actions']}
            match=trace['independent_evidence']['matches'][0]
            selected=[e for i,e in enumerate(events) if i in indices or e==match['request'] or e==match['acknowledgement']]
            write(example/'source-events.json',selected)
            snapshots={s['id']:s for s in map(json.loads,(source/'snapshots.jsonl').read_text().splitlines())}
            ids={a['source_reference'][key] for a in trace['actions'] for key in ('before_snapshot','after_snapshot','settled_after_snapshot')}
            write(example/'source-snapshots.json',[{k:snapshots[n][k] for k in ('id','url','text','po_form')} for n in sorted(ids)])
        if (replay/'task.json').exists():
            task=read(replay/'task.json');row['task']=task
            for f in ('task.json','independent-verification.json','plan-tree.json'):
                shutil.copyfile(replay/f,example/f)
            outcome=task.get('po_outcome',{})
            if outcome.get('trace_id'):
                shutil.copyfile(replay/'po/traces'/(outcome['trace_id']+'.json'),example/'replay-trace.json')
        rows.append(row)
    write(dest/'trials.json',rows);write(dest/'audit.json',audits)
    costs=[r for r in rows if r['audit']['verified']]
    def average(values):
        values=list(values)
        return mean(values) if values else None
    write(dest/'metrics.json',dict(final_pairs=len(trials),audited_pairs=sum(a['verified'] for a in audits),
        source_operations=sum(bool(r['inline_candidates']) for r in rows),qualified_inline_source_traces=sum(r['qualified_inline_source_traces'] for r in rows),
        generated_inline_definitions=sum(r['inline_candidates'] for r in rows),reuse_successes=sum(r.get('task',{}).get('po_outcome',{}).get('replayed',False) for r in rows),
        fallbacks=sum(r.get('task',{}).get('po_outcome',{}).get('fallback',False) for r in rows),
        source_process_mean_seconds=average(r['source_result']['seconds'] for r in rows),
        source_exploration_and_learning_mean_seconds=average(r['audit']['source_seconds'] for r in costs),
        automatic_learning_mean_seconds=average(r['learning']['seconds'] for r in rows if 'seconds' in r['learning']),
        replay_process_mean_seconds=average(r['replay_result']['seconds'] for r in rows if 'seconds' in r['replay_result']),
        replay_task_mean_seconds=average(r['task']['duration'] for r in rows if 'task' in r),
        negative=read(root/'negative-optimistic/negative-verification.json')['confirmed']))
    # Strip auth headers from an early diagnostic fault record. Browser archives
    # contain authentication and are retained locally, never projected into Git.
    def redact(value):
        if isinstance(value,dict):return {k:redact(v) for k,v in value.items() if k.lower() not in {'headers','password','token','accesstoken','access_token'}}
        if isinstance(value,list):return [redact(v) for v in value]
        return value
    negative=root/'negative-optimistic';task=read(negative/'task.json')
    write(dest/'negative.json',redact(dict(verification=read(negative/'negative-verification.json'),task=task,
        trace=read(negative/'po/traces'/(task['po_outcome']['trace_id']+'.json')))))
    pilots=[]
    for phase in ('pilot-1','pilot-root'):
        learning=read(root/phase/'learning.json');analysis=read(root/phase/'po/analysis.json')
        repo=read(root/phase/'po/repository.json')
        pilots.append(dict(phase=phase,phase_result=read(root/phase/'phase.json'),learning=learning,analysis=analysis,
            inline_candidates=sum(v['definition'].get('completion',{}).get('form_state')=='open-reset' for v in repo.values())))
    write(dest/'pilots.json',pilots)
    write(dest/'pilot-replay.json',dict(task=read(root/'pilot-replay/task.json'),verification=read(root/'pilot-replay/independent-verification.json')))
    attempts=[]
    for phase in ['pilot-1','pilot-root',*[t['source'] for t in trials]]:
        events=list(map(json.loads,(root/phase/'events.jsonl').read_text().splitlines()))
        snapshots={s['id']:s for s in map(json.loads,(root/phase/'snapshots.jsonl').read_text().splitlines())}
        previous=-1
        for i,e in enumerate(events):
            if e['kind']!='assessment_browser_action':continue
            target=e.get('element') or {}
            if target.get('name')=='Add list' and target.get('type')=='submit':
                requests=[x for x in events[previous+1:i] if x['kind']=='socket_request' and x.get('operation')=='post' and x.get('route','').endswith('/lists')]
                attempts.append(dict(phase=phase,event_index=i,browser_event=e,requests=requests,
                    before_form=snapshots[e['before']].get('po_form'),after_form=snapshots[e['after']].get('po_form'),
                    outcome='correlated-create-request' if requests else 'no-correlated-create-request',reuse_credit=False))
            previous=i
    write(dest/'source-submit-attempts.json',attempts)
    # Hash full source/replay archives and evidence so projections retain lineage.
    paths=[p for p in root.rglob('*') if p.is_file() and (p.name.startswith('browser-trace') or p.name in
        {'events.jsonl','snapshots.jsonl','initial-full-state.json','final-full-state.json','application-readbacks.json','repository.json','learning.json'})]
    write(dest/'manifest.json',{str(p.relative_to(root)):dict(bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('destination',type=Path);a=p.parse_args();export(a.root,a.destination)
