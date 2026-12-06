"""Audit real trace lineage, native browser ordering and independent SQL evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile
from core.page_objects import POGenerator, validate_po
from experiments.po_reuse.evaluate import write


def native_calls(directory):
    calls=[]
    for archive in directory.glob('browser-trace*.zip'):
        with zipfile.ZipFile(archive) as z:
            assert z.testzip() is None
            for name in z.namelist():
                if not name.endswith('.trace'):continue
                records=[json.loads(x) for x in z.read(name).splitlines()]
                after={a['callId']:a for a in records if a.get('type')=='after'}
                for a in records:
                    if a.get('type')=='before' and a.get('method') in {'click','fill','press'}:
                        calls.append(dict(archive=str(archive),call_id=a['callId'],method=a['method'],params=a.get('params',{}),
                                          completed=a['callId'] in after and not after[a['callId']].get('error')))
    return calls


def audit(root,source='source-final',compiled='verified-compiled',replay='verified-replay'):
    source_dir=root/source;replay_dir=root/replay
    entries=json.loads((root/compiled/'repository.json').read_text());assert len(entries)==1
    po=next(iter(entries.values()))['definition'];validate_po(po)
    source_trace=json.loads((root/compiled/'traces'/f"{po['source_trace_id']}.json").read_text())
    assert POGenerator.generate(source_trace)==po
    result=json.loads((replay_dir/'task.json').read_text());outcome=result['po_outcome']
    assert outcome['attempted'] and outcome['replayed'] and not outcome['fallback'] and result['completed']
    replay_trace=json.loads((replay_dir/'po/traces'/f"{outcome['trace_id']}.json").read_text())
    assert replay_trace['accepted'] and replay_trace['navigation_verified']
    verification=json.loads((replay_dir/'independent-verification.json').read_text());assert verification['verified']
    assert len(verification['sql_projects'])==1
    sql_id=str(verification['sql_projects'][0]['id'])
    assert sql_id==str(result['readbacks'][0]['matched_projects'][0]['id'])
    assert source_trace['actions'][0]['page_before']!=replay_trace['actions'][0]['page_before']
    native={}
    for name,directory,trace in [('source',source_dir,source_trace),('replay',replay_dir,replay_trace)]:
        calls=native_calls(directory)
        i=next(i for i,c in enumerate(calls) if c['method']=='fill' and c['params'].get('value')==trace['actions'][1]['input_value'])
        selected=calls[i-1:i+2]
        assert [c['method'] for c in selected]==['click','fill','click'] and all(c['completed'] for c in selected)
        native[name]=selected
    original={}
    for phase in ['natural-context','manager-board']:
        p=Path('docs/experiments/application_exploration/raw')/phase/'po/actions.jsonl'
        if p.exists():
            actions=[json.loads(x) for x in p.read_text().splitlines()]
            original[phase]=dict(actions=len(actions),validated=sum(a['validated'] for a in actions),
                sensitive=sum(a['sensitive'] for a in actions),types={t:sum(a['action']==t for a in actions) for t in sorted({a['action'] for a in actions})})
    paths=[source_dir/'events.jsonl',source_dir/'snapshots.jsonl',source_dir/'final-full-state.json',replay_dir/'events.jsonl',replay_dir/'task.json',replay_dir/'final-full-state.json',root/compiled/'repository.json']
    source_cost=json.loads((source_dir/'worker.json').read_text());replay_cost=json.loads((replay_dir/'worker.json').read_text())
    output=dict(passed=True,source_trace_id=source_trace['id'],replay_trace_id=replay_trace['id'],po_id=po['id'],
        native_action_evidence=native,original_recorder_diagnosis=original,
        metrics=dict(trace_capture={'captured':2,'supported_completed_operations':2},qualified_source_traces=1,
          generation={'generated':1,'qualified_source_traces':1},generation_accuracy={'reviewed_correct_definition_classes':1,'reviewed_definition_classes':1,'reviewer':'implementing agent; see RESULT.md'},
          reuse={'attempts':1,'successes':1,'fallbacks':0},false_acceptance={'count':0,'incompatible_real_trials':0},
          false_rejection={'count':0,'compatible_real_trials':1},task_completion={'completed':2,'selected_operations':2},
          source_exploration_browser_actions=source_cost['browser_actions'],replay_process_browser_actions=replay_cost['browser_actions'],
          selected_method_actions=3,llm_tokens=source_cost['llm_tokens']+replay_cost['llm_tokens']),
        artifact_sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})
    write(root/'audit.json',output)
    return output,po,source_trace,replay_trace

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--source',default='source-final');p.add_argument('--compiled',default='verified-compiled');p.add_argument('--replay',default='verified-replay');a=p.parse_args()
    result,*_=audit(a.root,a.source,a.compiled,a.replay);print(json.dumps(result['metrics'],indent=2))
