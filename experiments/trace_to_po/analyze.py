"""Compile enriched real exploration observations; SQL is an evaluation oracle."""
import argparse
import hashlib
import json
from pathlib import Path
from core.page_objects import POGenerator, PORepository, TraceRecorder, TraceAnalyzer
from experiments.po_reuse.evaluate import write, request
import time
import re


def compile_phase(phase, destination):
    snapshots={s['id']:s for s in map(json.loads,(phase/'snapshots.jsonl').read_text().splitlines())}
    events=list(map(json.loads,(phase/'events.jsonl').read_text().splitlines()))
    final=json.loads((phase/'final-full-state.json').read_text())
    initial_path=phase/'initial-full-state.json'
    initial=json.loads(initial_path.read_text()) if initial_path.exists() else {}
    initial_ids={str(row['id']) for rows in initial.values() for row in rows}
    readback_path=phase/'application-readbacks.json'
    readbacks=json.loads(readback_path.read_text()) if readback_path.exists() else None
    observations=[]
    for index,e in enumerate(events):
        if e['kind']!='assessment_browser_action':continue
        b=snapshots.get(e.get('before'),{});a=snapshots.get(e.get('after'),{})
        target=e.get('element') or {};action=e['api'].split('.')[-1];args=e.get('args',[])
        if action in {'click','press'} and b.get('po_form',{}).get('open') and (
                not a.get('po_form',{}).get('open') or target.get('type')=='submit' or
                (action=='press' and args and args[-1]=='Enter')):
            following=events[index+1:]
            boundary=next((i for i,x in enumerate(following) if x['kind']=='assessment_browser_action'),len(following))
            stable=[x for x in following[:boundary] if x['kind']=='assessment_observer']
            if stable:a=snapshots.get(stable[-1].get('snapshot'),a)
            if boundary<len(following):
                # Before the next action is still passive evidence of this
                # submission's settled destination, never that action's effects.
                a=snapshots.get(following[boundary].get('before'),a)
        # Page API includes a selector argument; Locator/ElementHandle does not.
        value=args[1] if e['api']=='Page.fill' and len(args)>1 else args[0] if action=='fill' and args else None
        prior=[x for x in b.get('elements',[]) if x.get('name')==target.get('name') and x.get('tag')==target.get('tag') and x.get('value')==target.get('value')]
        live=[x for x in a.get('elements',[]) if len(prior)==1 and x['selector']==prior[0]['selector']]
        observations.append(dict(action=action,task_id=e['task_id'],source_goal=e.get('source_goal'),
            page_before=hashlib.sha256(b.get('url','').encode()).hexdigest()[:16],page_after=hashlib.sha256(a.get('url','').encode()).hexdigest()[:16],
            before=b.get('po_form',{}),after=a.get('po_form',{}),actual_target=target,page_url_before=b.get('url',''),page_url_after=a.get('url',''),
            locator=args[0] if e['api'].startswith('Page.') and args else e['target'],
            execution_success=e['success'],input_value=value,key=args[-1] if action=='press' and args else '',value_matches=len(live)==1 and live[0].get('value')==value,
            source_reference=dict(events=str(phase/'events.jsonl'),event_index=index,before_snapshot=e.get('before'),after_snapshot=e.get('after'),settled_after_snapshot=a.get('id'))))
    def verify(trace):
        if not initial_path.exists() or set(initial)!=set(final):return dict(status='uncertain',reason='missing-independent-baseline')
        if readbacks is None:return dict(status='uncertain',reason='missing-application-readbacks')
        last=trace['actions'][-1]['source_reference']['event_index'];prev=trace['actions'][-2]['source_reference']['event_index']
        # Socket request happens during the submit API, before its completion event.
        requests=[e for e in events[prev:last] if e['kind']=='socket_request' and e.get('operation')=='post']
        matches=[];failed_submissions=[]
        end=next((i for i in range(last+1,len(events)) if events[i]['kind']=='assessment_browser_action'),len(events))
        for request in requests:
            ack=next((e for e in events[prev:end] if e['kind']=='socket_ack' and e.get('ack')==request.get('ack') and e.get('connection')==request.get('connection')),None)
            if not ack:continue
            response=ack.get('response',[{}])[0];body=response.get('body',{});item=body.get('item') or {}
            data=request.get('data') or {};values=[a['input_value'] for a in trace['actions'] if a['action']=='fill']
            # Independent full-table SQL row must match the actual submitted values
            # AND the acknowledged resource ID. No workflow names in the analyzer.
            rows=[r for rows in final.values() for r in rows if isinstance(r,dict) and str(r.get('id'))==str(item.get('id'))]
            if not data or not all(v in data.values() for v in values):continue
            if response.get('statusCode',200)>=400:
                failed_submissions.append(dict(request=request,acknowledgement=ack));continue
            if str(item.get('id')) in initial_ids:continue
            def agrees(row):
                snake=lambda k:re.sub(r'(?<!^)(?=[A-Z])','_',k).lower()
                return (all(value in row.values() for value in values) and
                        all(row.get(k,row.get(snake(k)))==v for k,v in data.items()
                            if k!='position' and (k in row or snake(k) in row)) and
                        all(str(row.get(k,row.get(snake(k))))==str(v) for k,v in item.items() if k.endswith('Id')))
            api=[r for r in readbacks or [] if r.get('ack')==request.get('ack') and r.get('connection')==request.get('connection') and str(r.get('item',{}).get('id'))==str(item.get('id')) and agrees(r['item'])]
            if readbacks is not None and len(api)!=1:continue
            if len(rows)==1 and agrees(rows[0]):
                matches.append(dict(request=request,acknowledgement=ack,sql_row=rows[0],sql_source=str(phase/'final-full-state.json'),api_readbacks=api))
        result=dict(status='failed' if failed_submissions else 'verified' if len(matches)==1 else 'uncertain',matches=matches)
        if failed_submissions:result['failed_submissions']=failed_submissions
        if len(matches)==1:
            from urllib.parse import urlsplit
            last_action=trace['actions'][-1];identifier=str(matches[0]['sql_row']['id']);path=urlsplit(last_action['page_url_after']).path
            if last_action['page_before']!=last_action['page_after'] and identifier in path.split('/'):
                result['completion']={'destination_template':'/'.join('{{resource_id}}' if segment==identifier else segment for segment in path.split('/'))}
        return result
    traces=TraceAnalyzer.analyze_observations(observations,verify)
    recorder=TraceRecorder(destination);repo=PORepository(destination)
    generated_ids=set()
    for t in traces:
        recorder.save(t)
        po=POGenerator.generate(t)
        if po:
            repo.save(po);generated_ids.add(po['id'])
    write(destination/'analysis.json',dict(observed_browser_actions=len(observations),segmented_operations=len(traces),qualified_traces=sum(t['accepted'] for t in traces),generated_definitions=len(generated_ids),generated_ids=sorted(generated_ids),repository_definitions=len(repo.entries)))
    return traces,repo



def collect_readbacks(phase, env, token):
    """Application-specific evidence collection, outside the generic analyzer."""
    events=list(map(json.loads,(phase/'events.jsonl').read_text().splitlines()))
    results=[]
    for index,event in enumerate(events):
        if event['kind']!='socket_request' or event.get('operation')!='post':continue
        ack=next((e for e in events[index+1:] if e['kind']=='socket_ack' and e.get('ack')==event.get('ack') and e.get('connection')==event.get('connection')),None)
        response=(ack or {}).get('response') or [{}]
        item=response[0].get('body',{}).get('item') or {}
        if not item.get('id'):continue
        route='/api/'+event['route'].rstrip('/').split('/')[-1]+'/'+str(item['id'])
        # Lists have no individual GET endpoint; read through the owning board.
        list_parent=event['route'].split('/')[-2] if event['route'].endswith('/lists') else None
        if list_parent:route='/api/boards/'+str(list_parent)
        record=dict(ack=event.get('ack'),connection=event.get('connection'),route=route,resource_id=str(item['id']))
        try:
            body=request(env.base+route,token=token)
            if list_parent:
                found=[r for r in body.get('included',{}).get('lists',[]) if str(r.get('id'))==str(item['id']) and str(r.get('boardId'))==str(list_parent)]
                record['item']=found[0] if len(found)==1 else {}
            else:record['item']=body.get('item') or {}
        except Exception as exc:record['error']=type(exc).__name__
        results.append(record)
    write(phase/'application-readbacks.json',results)
    return results


def learn_phase(phase, env, token):
    """Fail closed and retain a report, including zero-candidate and failed runs."""
    started=time.monotonic()
    try:
        collect_readbacks(phase,env,token)
        traces,repo=compile_phase(phase,phase/'po')
        result=dict(status='complete',qualified_traces=sum(t['accepted'] for t in traces),
                    generated_definitions=json.loads((phase/'po/analysis.json').read_text())['generated_definitions'],segmented_operations=len(traces))
    except Exception as exc:
        result=dict(status='failed',error=type(exc).__name__+': '+str(exc))
    result['seconds']=time.monotonic()-started
    write(phase/'learning.json',result)
    return result


def compile_workflow_index(index, destination, generator=None):
    """Post-run bridge for the core privacy index, independent of form templates.

    Raw legacy observations are not accepted here: sensitive values/targets lost
    in old recordings cannot safely be reconstructed after the fact.
    """
    from core.workflow_objects import validate_index, WorkflowGenerator
    from core.page_objects import POConfig
    validate_index(index)
    destination=Path(destination)
    recorder=TraceRecorder(destination);repo=PORepository(destination)
    recorder.save(index)
    generator=generator or WorkflowGenerator()
    definitions=POGenerator.generate_many({'workflow_index':index},config=POConfig.from_env(),backend_generator=generator)
    for definition in definitions:repo.save(definition)
    write(destination/'analysis.json',dict(generator.report,generated_definitions=len(definitions),
          source_trace_id=index['id'],replay_attempted=False))
    return definitions,repo


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('phase',type=Path);p.add_argument('destination',type=Path)
    p.add_argument('--workflow-index',action='store_true',help='phase is a safe workflow trace JSON, not raw observations')
    a=p.parse_args()
    if a.workflow_index:
        definitions,repo=compile_workflow_index(json.loads(a.phase.read_text()),a.destination)
        print(json.dumps(dict(generated=len(definitions),replay_attempted=False)))
    else:
        traces,repo=compile_phase(a.phase,a.destination)
        print(json.dumps(dict(segments=len(traces),qualified=sum(t['accepted'] for t in traces),generated=len(repo.entries))))
