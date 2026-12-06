"""Launch a production planned task against a separately discovered instance."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from experiments.po_reuse.evaluate import Environment, request, write
from experiments.application_exploration.run import full_state


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--phase',default='replay');p.add_argument('--compiled',default='compiled');p.add_argument('--source',default='natural');p.add_argument('--workflow',choices=['project','board','list'],default='project');p.add_argument('--parent-project');p.add_argument('--target-board');p.add_argument('--fault',choices=['optimistic-list-ack']);a=p.parse_args();root=a.root.resolve()
    fixture=json.loads((root/'fixture.json').read_text());seed=json.loads((root/'seed.json').read_text())
    env=Environment(fixture['docker'],fixture['port'],fixture['prefix'])
    out=root/a.phase
    if out.exists():raise SystemExit('Refusing to overwrite replay evidence')
    out.mkdir();shutil.copytree(root/a.compiled,out/'po')
    write(out/'initial-full-state.json',full_state(env))
    from core.page_objects import PORepository
    definitions=PORepository(out/'po').search(component_type='multi-step-form')
    # Experiment adapters identify the entity; all interaction steps/labels come from the PO.
    candidates=[d for d in definitions if (d.get('completion',{}).get('form_state')=='open-reset' if a.workflow=='list' else d.get('completion',{}).get('destination_template','').startswith('/'+a.workflow+'s/'))]
    if len(candidates)!=1:raise ValueError('Expected exactly one generated contract for selected workflow')
    definition=candidates[0]
    if a.workflow=='list':
        from urllib.parse import urlsplit
        path=urlsplit(definition['completion']['context_url']).path
        if a.target_board:path='/boards/'+a.target_board
    elif a.workflow=='board':
        source_trace=json.loads((root/a.compiled/'traces'/(definition['source_trace_id']+'.json')).read_text())
        parent=source_trace['independent_evidence']['matches'][0]['sql_row']['project_id']
        path='/projects/'+str(a.parent_project or parent)
    else:path='/boards/'+seed['boards'][1]
    task=dict(goal='Beta '+a.workflow+' creation',start_url=env.base+path,opener=definition['steps'][0]['label'],
              data={step['label']:'Trace PO '+a.phase+' '+step['parameter'] for step in definition['steps'] if step['action']=='fill'},
              submit_label=definition['steps'][-1]['label'],readback_kind=a.workflow+'-creation')
    write(out/'tasks.json',[task])
    config=json.loads((root/a.source/'configuration.json').read_text())
    config.update(AUT_ROOT_URL=env.base+'/',PO_DIRECTORY=str(out/'po'),RESULTS_ROOT_DIR=str(out/'agent'),FORM_TASK_FILE=str(out/'tasks.json'),
                  TRACE_PO_REPLAY_OUTPUT=str(out),PO_CAPTURE_SYNTHETIC_VALUES='1',FORM_EXPERIMENT_GROUP='D',
                  MAX_AGENT_STEPS='5',TIMEOUT_MIN='1',BLACKBOX_COVERAGE_OUTPUT=str(out/'coverage-agent.json'))
    write(out/'configuration.json',config)
    settings=dict(os.environ,**config,OPENAI_API_KEY='',GEMINI_API_KEY='',GOOGLE_API_KEY='',DROPDOWN_TASK_FILE='')
    if a.fault:settings['TRACE_PO_REPLAY_FAULT']=a.fault
    settings['PO_EVAL_AUTH_TOKEN']=request(env.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
    with (out/'agent.log').open('w') as log:
        result=subprocess.run([sys.executable,'-m','experiments.trace_to_po.replay'],env=settings,stdout=log,stderr=subprocess.STDOUT,timeout=150)
    final=full_state(env);write(out/'final-full-state.json',final)
    initial=json.loads((out/'initial-full-state.json').read_text());ids={r['id'] for r in initial[a.workflow]}
    new=[r for r in final[a.workflow] if r['id'] not in ids and r['name'] in task['data'].values()]
    report=json.loads((out/'task.json').read_text()) if (out/'task.json').exists() else {}
    api_rows=[row for readback in report.get('readbacks',[]) for row in readback.get('matched_resources',readback.get('matched_projects',[]))]
    agreement=len(new)==1 and any(str(row['id'])==str(new[0]['id']) for row in api_rows)
    parent_evidence=None
    if a.workflow=='list':
        target_board=path.split('/')[-1]
        source_board=definition['completion']['context_url'].rstrip('/').split('/')[-1]
        parents=[r for r in initial['board'] if str(r['id']) in {source_board,target_board}]
        parent_evidence=dict(source_board=source_board,target_board=target_board,sql_parents=parents,
                             explicit_target=task['start_url'])
        agreement=bool(agreement and str(new[0].get('board_id'))==target_board and
                       {str(r['id']) for r in parents}=={source_board,target_board})
    verified=agreement and result.returncode==0 and report.get('po_outcome',{}).get('replayed') is True and not report.get('po_outcome',{}).get('fallback') and len(new)==1
    write(out/'independent-verification.json',dict(verified=verified,sql_rows=new,table=a.workflow,exit_code=result.returncode,parent_evidence=parent_evidence,**({'sql_projects':new} if a.workflow=='project' else {})))
    if a.fault:
        fault=json.loads((out/'fault.json').read_text()) if (out/'fault.json').exists() else {}
        outcome=report.get('po_outcome',{})
        confirmed=bool(result.returncode==0 and fault.get('blocked')==1 and not new and not report.get('completed')
                       and outcome.get('attempted') and not outcome.get('replayed') and not outcome.get('fallback')
                       and outcome.get('failure')=='persistence_uncertain')
        write(out/'negative-verification.json',dict(confirmed=confirmed,fault=fault,outcome=outcome,sql_rows=new))
        if not confirmed:raise SystemExit(1)
        return
    print(json.dumps(dict(verified=verified,task=report)))
    if not verified:raise SystemExit(1)
if __name__=='__main__':main()
