"""Re-derive definitions and check native action order plus independent API/SQL IDs."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile
from core.page_objects import POGenerator, TraceAnalyzer, validate_po
from experiments.po_reuse.evaluate import write


def read(path):
    return json.loads(path.read_text())


def native_sequence(directory, trace):
    files=sorted(directory.glob('browser-trace*.zip'))
    records=[]
    for path in files:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.endswith('.trace'):
                    records.extend(json.loads(line) for line in archive.read(name).decode().splitlines())
    after={r['callId']:r for r in records if r.get('type')=='after'}
    calls=[r for r in records if r.get('type')=='before']
    selected=[];cursor=0
    for action in trace['actions']:
        def matches(call):
            if call.get('method')!=action['action']:return False
            params=call.get('params',{})
            if action['action']=='fill':return params.get('value')==action.get('input_value')
            if action['action']=='press':return params.get('key')==action.get('key')
            return params.get('selector')==action['locator']
        index=next((i for i in range(cursor,len(calls)) if matches(calls[i])),None)
        if index is None:return dict(verified=False,missing_action=action['action'])
        call=calls[index];end=after.get(call['callId'])
        if not end or end.get('error'):return dict(verified=False,failed_call=call['callId'])
        selected.append(dict(call_id=call['callId'],method=call['method'],start=call['startTime'],end=end.get('endTime')))
        cursor=index+1
    return dict(verified=True,calls=selected,files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files})


def audit_trial(root, trial):
    source=root/trial['source'];replay=root/trial['replay'];workflow=trial['workflow']
    result=dict(number=trial['number'],workflow=workflow,source=trial['source'],replay=trial['replay'])
    try:
        phase=read(source/'phase.json')
        assert phase['experimental_po'] and phase['learning']['status']=='complete','automatic-learning-stage'
        repository=read(source/'po/repository.json')
        definitions=[e['definition'] for e in repository.values() if e['definition'].get('completion',{}).get('destination_template')=='/'+workflow+'s/{{resource_id}}']
        assert len(definitions)==1,'missing-or-ambiguous-definition'
        po=definitions[0];validate_po(po)
        trace=read(source/'po/traces'/(po['source_trace_id']+'.json'))
        assert TraceAnalyzer.qualifies(trace) and POGenerator.generate(trace)==po,'source-or-generation-fidelity'
        task=read(replay/'task.json');outcome=task['po_outcome']
        replay_trace=read(replay/'po/traces'/(outcome['trace_id']+'.json'))
        assert outcome.get('attempted') and outcome.get('replayed') and not outcome.get('fallback') and task['completed'],'replay-or-fallback'
        assert TraceAnalyzer.qualifies(replay_trace),'replay-admission'
        check=read(replay/'independent-verification.json');assert check['verified'],'sql-verification'
        row=check['sql_rows'][0]
        api=[r for b in task['readbacks'] for r in b.get('matched_resources',[])]
        assert len(api)==1 and str(api[0]['id'])==str(row['id']) and api[0]['name']==row['name'],'api-sql-agreement'
        if workflow=='board':assert str(api[0]['projectId'])==str(row['project_id']),'parent-agreement'
        histories=read(replay/'repository-after.json')[po['id']]['reuse_history']
        assert len(histories)==1 and histories[0]['success'],'repository-reuse-credit'
        assert any(n['status']=='SUCCESS' and n['goal']==task['goal'] for n in read(replay/'plan-tree.json')),'plan-tree'
        result.update(source_native=native_sequence(source,trace),replay_native=native_sequence(replay,replay_trace))
        assert result['source_native']['verified'] and result['replay_native']['verified'],'native-order'
        source_row=trace['independent_evidence']['matches'][0]['sql_row']
        assert str(source_row['id'])!=str(row['id']),'distinct-resource'
        result.update(verified=True,po_id=po['id'],source_trace_id=trace['id'],replay_trace_id=replay_trace['id'],
                      source_resource_id=str(source_row['id']),replay_resource_id=str(row['id']),source_page=trace['actions'][0]['page_before'],
                      replay_page=replay_trace['actions'][0]['page_before'],seconds=task['duration'],fallback=False)
    except Exception as exc:result.update(verified=False,error=type(exc).__name__+': '+str(exc))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('root',type=Path);parser.add_argument('--pairs',default='pairs-1-5.json');args=parser.parse_args()
    results=[audit_trial(args.root,trial) for trial in read(args.root/args.pairs)]
    write(args.root/'audit.json',results)
    print(json.dumps(dict(verified=sum(r['verified'] for r in results),trials=len(results))))
