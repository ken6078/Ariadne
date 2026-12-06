"""Re-derive inline definitions and audit real native calls, ownership and parent rows."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile
from core.page_objects import POGenerator, TraceAnalyzer, validate_po
from experiments.po_reuse.evaluate import write


def read(path):return json.loads(path.read_text())


def native(directory,trace):
    paths=sorted(directory.glob('browser-trace*.zip'));records=[]
    for p in paths:
        with zipfile.ZipFile(p) as z:
            assert z.testzip() is None
            for name in z.namelist():
                if name.endswith('.trace'):records.extend(map(json.loads,z.read(name).splitlines()))
    calls=[r for r in records if r.get('type')=='before' and r.get('method') in {'click','fill','press'}]
    ends={r['callId']:r for r in records if r.get('type')=='after'}
    actions=trace['actions'];found=[]
    for start in range(len(calls)-len(actions)+1):
        selected=calls[start:start+len(actions)]
        def matches(a,c):
            p=c.get('params',{})
            if a['action']!=c['method']:return False
            if a['action']=='fill':return p.get('value')==a['input_value']
            if a['action']=='press':return p.get('key')==a['key']
            if p.get('selector'):return p['selector']==a['locator']
            # Native ElementHandle.click has no selector. Require the contiguous
            # three-action window plus independently recorded target ownership.
            return c.get('class')=='ElementHandle' and a['binding']['kind']=='submit' and a.get('actual_target',{}).get('form_id')==a['component_id']
        if all(matches(a,c) and c['callId'] in ends and not ends[c['callId']].get('error') for a,c in zip(actions,selected)):
            found.append(selected)
    assert len(found)==1,('native-window-count',len(found))
    return dict(calls=[dict(call_id=c['callId'],method=c['method'],start=c['startTime'],end=ends[c['callId']]['endTime']) for c in found[0]],
        archives={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})


def audit_trial(root,trial):
    result=dict(number=trial['number'],source=trial['source'],replay=trial['replay'])
    try:
        source=root/trial['source'];replay=root/trial['replay']
        phase=read(source/'phase.json');assert phase['experimental_po'] and phase['learning']['status']=='complete'
        entries=read(source/'po/repository.json')
        definitions=[v['definition'] for v in entries.values() if v['definition'].get('completion',{}).get('form_state')=='open-reset']
        assert len(definitions)==1
        po=definitions[0];validate_po(po)
        trace=read(source/'po/traces'/(po['source_trace_id']+'.json'))
        assert TraceAnalyzer.qualifies(trace) and POGenerator.generate(trace)==po
        assert len(trace['actions'])==len(po['steps'])==3
        source_match=trace['independent_evidence']['matches'][0];source_row=source_match['sql_row']
        assert source_row in read(source/'final-full-state.json')['list']
        assert str(source_row['id']) not in {str(r['id']) for r in read(source/'initial-full-state.json')['list']}
        assert source_match['api_readbacks'][0] in read(source/'application-readbacks.json')
        assert str(source_match['api_readbacks'][0]['item']['id'])==str(source_row['id'])
        assert str(source_row['board_id'])==po['completion']['context_url'].rsplit('/',1)[-1]
        task=read(replay/'task.json');outcome=task['po_outcome'];check=read(replay/'independent-verification.json')
        assert check['verified'] and task['completed'] and outcome['attempted'] and outcome['replayed'] and not outcome['fallback']
        replay_trace=read(replay/'po/traces'/(outcome['trace_id']+'.json'))
        assert TraceAnalyzer.qualifies(replay_trace)
        row=check['sql_rows'][0];api=[r for b in task['readbacks'] for r in b.get('matched_resources',[])]
        assert row in read(replay/'final-full-state.json')['list']
        assert str(row['id']) not in {str(r['id']) for r in read(replay/'initial-full-state.json')['list']}
        assert len(api)==1 and str(api[0]['id'])==str(row['id']) and api[0]['name']==row['name']
        assert str(api[0]['boardId'])==str(row['board_id'])
        binding=replay_trace['context_binding'];assert binding['status']=='verified'
        assert binding['source_url']==po['completion']['context_url']
        assert binding['target_url']==replay_trace['completion']['context_url']
        assert binding['source_url']!=binding['target_url']
        parents={str(r['id']):r for r in check['parent_evidence']['sql_parents']}
        for parent in binding['parents']:
            assert str(parents[parent['id']]['project_id'])==parent['project_id']
        assert str(source_row['id'])!=str(row['id']) and source_row['name']!=row['name']
        assert source_row['name'] not in json.dumps(po)
        assert any(n['status']=='SUCCESS' and n['goal']==task['goal'] for n in read(replay/'plan-tree.json'))
        history=read(replay/'repository-after.json')[po['id']]['reuse_history'];assert len(history)==1 and history[0]['success']
        result.update(source_native=native(source,trace),replay_native=native(replay,replay_trace),verified=True,
            po_id=po['id'],source_trace_id=trace['id'],replay_trace_id=replay_trace['id'],source_resource_id=str(source_row['id']),
            replay_resource_id=str(row['id']),source_board=str(source_row['board_id']),target_board=str(row['board_id']),
            source_seconds=phase['seconds'],learning_seconds=phase['learning']['seconds'],replay_seconds=task['duration'])
    except Exception as exc:result.update(verified=False,error=type(exc).__name__+': '+str(exc))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--pairs',default='inline-pairs-1-5.json');a=p.parse_args()
    results=[audit_trial(a.root,t) for t in read(a.root/a.pairs)]
    write(a.root/'inline-audit.json',results);print(json.dumps(dict(verified=sum(r['verified'] for r in results),trials=len(results))))
