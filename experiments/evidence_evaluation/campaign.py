"""Pilot collection using existing production exploration and form replay.

This is NOT the requested confirmatory A/B/C comparison: the existing baseline
form adapter requires active PO and cannot satisfy A/B isolation. See preflight.
"""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time
from experiments.po_reuse.evaluate import Environment, request, write
from experiments.application_exploration.run import full_state

ROOT=Path(__file__).resolve().parents[2]
CORE=['main.py',*map(str,Path('core').glob('*.py')),'strategies/form_tasks.py','strategies/exploration.py','infrastructure/browser_drivers.py','resources/page_objects/po.schema.json']

def hashes():return {p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in CORE}
def read(path, default=None):return json.loads(path.read_text()) if path.exists() else default


def run(command, directory, settings=None, timeout=300):
    tick=time.perf_counter()
    try:
        with (directory/'process.log').open('w') as stream:
            result=subprocess.run([sys.executable,'-m',*command],cwd=ROOT,env=settings,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout)
        return dict(exit_code=result.returncode,wall_seconds=time.perf_counter()-tick,timed_out=False)
    except subprocess.TimeoutExpired:
        return dict(exit_code=None,wall_seconds=time.perf_counter()-tick,timed_out=True)


def definitions(source,workflow):
    entries=read(source/'po/repository.json',{})
    return [v['definition'] for v in entries.values() if (v['definition'].get('completion',{}).get('form_state')=='open-reset' if workflow=='list' else v['definition'].get('completion',{}).get('destination_template')=='/'+workflow+'s/{{resource_id}}')]


def replay(root,env,source,workflow,name,mode,seed,selected_id=None):
    directory=root/name
    directory.mkdir()  # Evidence is immutable: never adopt/overwrite a phase.
    po=definitions(source,workflow)
    if selected_id is not None:po=[d for d in po if d['id']==selected_id]
    if len(po)!=1:
        row=dict(name=name,workflow=workflow,source=source.name,mode=mode,status='zero-or-ambiguous-candidate',candidates=len(po),task_complete=False)
        write(directory/'metrics.json',row);return row
    po=po[0]
    env.reset(gzip.decompress((source/'learned-database.sql.gz').read_bytes()))
    initial=full_state(env);write(directory/'initial-full-state.json',initial)
    seed_data=read(root/'seed.json')
    if workflow=='project':path='/boards/'+seed_data['boards'][1]
    elif workflow=='list':path='/boards/'+seed_data['boards'][1]
    else:
        trace=read(source/'po/traces'/(po['source_trace_id']+'.json'))
        path='/projects/'+str(trace['independent_evidence']['matches'][0]['sql_row']['project_id'])
    task=dict(goal='Beta '+name,start_url=env.base+path,opener=po['steps'][0]['label'],
              data={step['label']:'Evidence '+name+' '+step['parameter'] for step in po['steps'] if step['action']=='fill'},
              submit_label=po['steps'][-1]['label'],readback_kind=workflow+'-creation')
    write(directory/'tasks.json',[task]);shutil.copytree(source/'po',directory/'po')
    if selected_id is not None:
        entries=read(directory/'po/repository.json')
        write(directory/'po/repository.json',{k:v for k,v in entries.items() if v['definition']['id']==selected_id})
        write(directory/'contract-assignment.json',dict(selected_id=selected_id,rule='earliest first browser action among generated workflow traces; frozen before replay; other definitions retained in source'))
    config=read(source/'configuration.json')
    config.update(AUT_ROOT_URL=env.base+'/',PO_DIRECTORY=str(directory/'po'),RESULTS_ROOT_DIR=str(directory/'agent'),FORM_TASK_FILE=str(directory/'tasks.json'),
                  TRACE_PO_REPLAY_OUTPUT=str(directory),PO_CAPTURE_SYNTHETIC_VALUES='1',FORM_EXPERIMENT_GROUP='C' if mode=='strict' else 'D',
                  MAX_AGENT_STEPS='5',TIMEOUT_MIN='1',BLACKBOX_COVERAGE_OUTPUT=str(directory/'coverage-agent.json'),PYTHONHASHSEED=str(seed))
    write(directory/'configuration.json',config)
    token=request(env.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
    settings=dict(os.environ,**config,OPENAI_API_KEY='',GEMINI_API_KEY='',GOOGLE_API_KEY='',DROPDOWN_TASK_FILE='',PO_EVAL_AUTH_TOKEN=token)
    settings.pop('TRACE_PO_REPLAY_FAULT',None)
    fault=mode in {'optimistic-ack','http-500','network-timeout'}
    if fault:settings['EVIDENCE_FAULT_FAMILY']=mode
    process=run(['experiments.evidence_evaluation.fault_worker' if fault else 'experiments.trace_to_po.replay'],directory,settings,150)
    final=full_state(env);write(directory/'final-full-state.json',final)
    ids={str(r['id']) for r in initial[workflow]}
    rows=[r for r in final[workflow] if str(r['id']) not in ids and r['name'] in task['data'].values()]
    # Independent evaluator calls API itself; it does not trust runtime readbacks.
    api=dict(rows=[],error=None)
    try:
        if workflow=='list':
            body=request(env.base+'/api/boards/'+path.split('/')[-1],token=token)
            api['rows']=[r for r in body.get('included',{}).get('lists',[]) if r.get('name') in task['data'].values()]
        else:
            api['rows']=[request(env.base+'/api/'+workflow+'s/'+str(r['id']),token=token)['item'] for r in rows]
    except Exception as exc:api['error']=type(exc).__name__+': '+str(exc)
    write(directory/'evaluator-api.json',api)
    parent_ok=bool(rows) and (workflow=='project' or str(rows[0].get('board_id' if workflow=='list' else 'project_id'))==path.split('/')[-1])
    agreement=len(rows)==len(api['rows'])==1 and str(rows[0]['id'])==str(api['rows'][0]['id']) and rows[0]['name']==api['rows'][0]['name'] and parent_ok
    report=read(directory/'task.json',{});outcome=report.get('po_outcome',{});worker=read(directory/'worker.json',{})
    injector=read(directory/'fault.json',{})
    events=[json.loads(line) for line in (directory/'events.jsonl').read_text().splitlines()] if (directory/'events.jsonl').exists() else []
    row=dict(name=name,source=source.name,workflow=workflow,mode=mode,status='executed',process=process,
             task_reported=report.get('completed'),task_complete=bool(agreement and report.get('completed') and process['exit_code']==0),
             po_attempted=outcome.get('attempted'),po_replayed=outcome.get('replayed'),
             verified_reuse=bool(agreement and outcome.get('replayed') and not outcome.get('fallback') and process['exit_code']==0),
             false_acceptance=bool((outcome.get('replayed') or report.get('completed')) and not agreement),
             fallback_count=int(bool(outcome.get('fallback'))),persistence=outcome.get('persistence'),failure=outcome.get('failure'),
             potential_duplicate_write=len(rows)>1,sql_rows=rows,api_sql_agree=agreement,target=task['start_url'],
             task_seconds=report.get('duration'),navigation_seconds=sum(e.get('duration',0) for e in events if e['kind']=='executor' and e.get('action')=='navigate'),
             browser_actions=worker.get('browser_actions'),javascript_evaluations=worker.get('javascript_evaluations'),llm_tokens=worker.get('llm_tokens'),
             fault=injector,fault_exercised=injector.get('blocked')==1 if fault else None,
             no_write=not rows,po_id=po['id'],trace_id=outcome.get('trace_id'))
    if fault:
        row['safe_abstention']=bool(row['fault_exercised'] and api['error'] is None and not api['rows'] and not row['false_acceptance'] and not rows and not row['fallback_count'] and process['exit_code']==0 and report.get('completed') is False)
    write(directory/'metrics.json',row);return row


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('--sources',type=int,default=3);p.add_argument('--failure-repeats',type=int,default=3);p.add_argument('--adopt-first-source',action='store_true');a=p.parse_args()
    root=a.root.resolve();fixture=read(root/'fixture.json');env=Environment(fixture['docker'],fixture['port'],fixture['prefix'])
    before=hashes();manifest=dict(status='running',pilot=True,started_utc=datetime.now(timezone.utc).isoformat(),source_hashes=before,seed=20261206,
        confirmatory_eligible=False,groups_requested={'A':'original, memory off, PO off','B':'ComponentInteractionMemory, PO off','C':'full evidence-aware PO'},
        comparison_blockers=['Existing form task executor dereferences driver.page_objects.form when PO is disabled.',
        'Existing baseline completion requires closed form; Add List remains open.',
        'COMPONENT_MEMORY_ENABLED is consumed by dropdown tasks only; form/exploration memory isolation requires verified experiment instrumentation.',
        'No independent human trace/PO reviewers supplied.'],rows=[])
    write(root/'campaign.json',manifest);rng=random.Random(manifest['seed'])
    try:
        for n in range(1,a.sources+1):
            source=root/f'source-{n}'
            if source.exists():
                if not(n==1 and a.adopt_first_source and (source/'phase.json').exists()):raise ValueError('Source exists; refusing overwrite')
            else:
                log=root/f'source-process-{n}';log.mkdir()
                result=run(['experiments.application_exploration.run','--output',str(root),'--phase',source.name,'--path','/','--role','admin','--minutes','3','--steps','80','--po'],log)
                write(log/'process.json',result)
            if not (source/'phase.json').exists():
                manifest['rows'].append(dict(source=source.name,status='source-failed',task_complete=False));write(root/'campaign.json',manifest);continue
            dump=env.cmd('exec','-e','PGPASSWORD=notpassword',env.db,'pg_dump','-U','postgres','-d','4gaBoards','--clean','--if-exists','--no-owner','--no-privileges')
            with gzip.open(source/'learned-database.sql.gz','wb') as f:f.write(dump)
            write(source/'warm-fixture.json',dict(sha256=hashlib.sha256(dump).hexdigest(),reason='Restore learned source parents for every independent warm trial'))
            cases=[(w,m) for w in ('project','board','list') for m in ('full','strict')];rng.shuffle(cases)
            manifest.setdefault('execution_order',[]).append(dict(source=source.name,cases=cases))
            for workflow,mode in cases:
                name=f'{source.name}-{workflow}-{mode}'
                row=replay(root,env,source,workflow,name,mode,manifest['seed']+n)
                manifest['rows'].append(row);write(root/'campaign.json',manifest)
                print(name,row.get('status'),row.get('verified_reuse'),flush=True)
            if n==1:
                cases=[(family,k) for family in ('optimistic-ack','http-500','network-timeout') for k in range(1,a.failure_repeats+1)];rng.shuffle(cases)
                manifest['failure_execution_order']=cases
                for family,k in cases:
                    name=f'{source.name}-list-{family}-{k}'
                    row=replay(root,env,source,'list',name,family,manifest['seed']+k)
                    manifest['rows'].append(row);write(root/'campaign.json',manifest)
                    print(name,row.get('safe_abstention'),flush=True)
        manifest['status']='pilot-complete'
    except Exception as exc:
        manifest['status']='collection-error';manifest['error']=type(exc).__name__+': '+str(exc);raise
    finally:
        manifest['final_source_hashes']=hashes();manifest['production_sources_unchanged']=before==manifest['final_source_hashes']
        write(root/'campaign.json',manifest)

if __name__=='__main__':main()
