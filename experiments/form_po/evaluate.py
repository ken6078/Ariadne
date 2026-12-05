"""Paired randomized real-application form trials using production main.run."""
import argparse
from datetime import datetime,timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time
from experiments.selector_drift.evaluate import TrialEnvironment
from experiments.po_reuse.evaluate import request,write
from experiments.form_po.faults import SCENARIOS,VALID,REBIND
from experiments.form_po.worker import sql_state

ROOT=Path(__file__).resolve().parents[2]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--trials',type=int,default=10)
    p.add_argument('--groups',nargs='+',choices=list('ABCD'),default=list('ABCD'))
    p.add_argument('--scenarios',nargs='+',choices=SCENARIOS,default=SCENARIOS)
    p.add_argument('--pilot',action='store_true');p.add_argument('--seed',type=int,default=20261205)
    p.add_argument('--port',type=int,default=3390);p.add_argument('--prefix',default='covweb-form')
    p.add_argument('--shared-fixture',type=Path);p.add_argument('--docker',default='docker')
    args=p.parse_args()
    if not args.pilot and (args.trials<10 or args.groups!=list('ABCD')):p.error('Confirmatory collection requires 10+ paired trials and all four arms')
    out=args.output.resolve()
    if out.exists() and any(out.iterdir()):p.error('Output must be empty')
    out.mkdir(parents=True)
    frozen=['core/dropdown_objects.py','core/po_context.py','core/component_memory.py','experiments/selector_drift/runtime.py']
    source=[Path('main.py'),Path('core/page_objects.py'),Path('core/form_objects.py'),Path('core/form_persistence.py'),Path('strategies/form_tasks.py'),Path('resources/page_objects/po.schema.json'),*[Path('experiments/form_po')/n for n in ['__init__.py','evaluate.py','worker.py','faults.py']]]
    manifest=dict(status='preflight',application='4gaBoards 3.1.9-coverage',pilot=args.pilot,scenarios=args.scenarios,trials=args.trials,
        seed=args.seed,started_utc=datetime.now(timezone.utc).isoformat(),order=[],pipeline='production main.run task-conditioned rules',
        groups={'A':'Original field ComponentInteractionMemory','B':'Existing single-field interaction-step reuse without PO','C':'Generated strict form PO','D':'Generated context-aware form PO'},
        source_hashes={str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in source},
        unchanged_dropdown_sources={f:subprocess.run(['git','show','HEAD:'+f],capture_output=True,check=True).stdout==Path(f).read_bytes() for f in frozen})
    write(out/'manifest.json',manifest)
    environment=TrialEnvironment(args.docker,args.port,args.prefix);rows=[]
    try:
        environment.setup()
        if args.shared_fixture:
            spec=json.loads((args.shared_fixture/'seed.json').read_text())
            with gzip.open(args.shared_fixture/'initial-database.sql.gz','rb') as f:dump=f.read()
        else:
            spec=environment.seed();dump=environment.cmd('exec','-e','PGPASSWORD=notpassword',environment.db,'pg_dump','-U','postgres','-d','4gaBoards','--clean','--if-exists','--no-owner','--no-privileges')
        write(out/'seed.json',spec)
        with gzip.open(out/'initial-database.sql.gz','wb') as f:f.write(dump)
        manifest['snapshot_sha256']=hashlib.sha256(dump).hexdigest()
        manifest['image']=environment.cmd('image','inspect','agentoccam/4gaboards:3.1.9-coverage','--format','{{.Id}}').decode().strip()
        rng=random.Random(args.seed);pairs=[(s,t) for s in args.scenarios for t in range(args.trials)];rng.shuffle(pairs)
        manifest['status']='running'
        for scenario,trial in pairs:
            order=list(args.groups);rng.shuffle(order);manifest['order'].append(dict(scenario=scenario,trial=trial,groups=order));write(out/'manifest.json',manifest)
            for group in order:
                d=out/scenario/f'trial-{trial}'/group;d.mkdir(parents=True)
                environment.reset(dump);write(d/'initial-state.json',sql_state(environment))
                cold=dict(Hours='1',Minutes='2',Seconds='3');warm=dict(Hours='2',Minutes='4',Seconds='6')
                if scenario=='missing_value':warm['Minutes']=''
                if scenario=='invalid_input':warm['Minutes']='99'
                warm_card=spec['cards'][1] if scenario=='different_instance' else spec['cards'][0]
                goals=[dict(goal='Alpha set stopped timer',start_url=environment.base+'/cards/'+spec['cards'][0],opener='Edit Timer',data=cold),
                       dict(goal='Beta set stopped timer',start_url=environment.base+'/cards/'+warm_card,opener='Edit Timer',data=warm)]
                write(d/'goals.json',goals)
                flags=dict(PO_TRACE_ENABLED='1',PO_GENERATION_ENABLED=str(int(group in 'CD')),PO_REUSE_ENABLED=str(int(group in 'CD')))
                settings=dict(AUT_NAME='4gaboards',AUT_ROOT_URL=environment.base,MAX_AGENT_STEPS='12',TIMEOUT_MIN='3',ENABLE_PLAYWRIGHT='1',PLAYWRIGHT_HEADLESS='1',SHOW_BROWSER='0',HEADED_MODE='0',PY_AGENT_HEADLESS='1',
                    PLAYWRIGHT_TIMEOUT_MS='2000',PLAYWRIGHT_SLOW_MO='0',ENABLE_KNOWLEDGE_PERSISTENCE='0',ENABLE_SEED_URLS='0',ENABLE_AUTH_BOOTSTRAP='0',LLM_CLASSIFY='0',LLM_FILL='0',ENABLE_LLM_DIAGNOSTIC='0',ENABLE_LLM_ISP='0',LLM_PROVIDER='openai',
                    PO_RUNTIME_POLICY='context',PYTHONHASHSEED=str(args.seed+trial),PO_DIRECTORY=str(d/'po'),RESULTS_ROOT_DIR=str(d/'agent'),RESULTS_RUN_BASENAME='evaluation',RESULTS_DAY='trial',RESULTS_ALIAS_SCOPE='none',BLACKBOX_COVERAGE_OUTPUT=str(d/'coverage-agent.json'),
                    ISTANBUL_COVERAGE_URL=environment.coverage.removesuffix('/coverage'),FORM_TASK_FILE=str(d/'goals.json'),FORM_EVAL_OUTPUT=str(d),FORM_EVAL_DOCKER=args.docker,FORM_EVAL_PREFIX=args.prefix,
                    FORM_EXPERIMENT_GROUP=group,EXPERIMENT_GROUP=group,TRIAL=str(trial),CAPTURE_STEP_SCREENSHOTS='0',FAULT_SCENARIO=scenario,**flags)
                write(d/'configuration.json',settings)
                token=request(environment.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
                env=dict(os.environ,**settings,PO_EVAL_AUTH_TOKEN=token,OPENAI_API_KEY='',GEMINI_API_KEY='',DROPDOWN_TASK_FILE='')
                tick=time.perf_counter()
                with (d/'agent.log').open('w') as log:
                    try:code=subprocess.run([sys.executable,'-m','experiments.form_po.worker'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=120).returncode
                    except subprocess.TimeoutExpired:code=None
                def load(name,default=None):
                    path=d/name;return json.loads(path.read_text()) if path.exists() else (default or {})
                final=sql_state(environment);write(d/'final-state.json',final)
                def correct(state,card,total):
                    return any(c['id']==card and (c.get('timer') or {}).get('total')==total and (c.get('timer') or {}).get('startedAt') is None for c in state.get('cards',[]))
                alpha=load('Alpha-task.json');beta=load('Beta-task.json');boundary=load('primary-boundary.json')
                primary_sql=correct(boundary.get('database',{}),warm_card,7446)
                valid=scenario in VALID;reported=bool(boundary.get('reported_success'));outcome=boundary.get('outcome',{})
                repo=load('Alpha-repository.json');definitions=[e['definition'] for e in repo.values()]
                traces=list((d/'po'/'traces').glob('*.json')) if (d/'po'/'traces').exists() else []
                row=dict(scenario=scenario,trial=trial,group=group,exit_code=code,compatible=valid,
                    reported_primary=reported,primary_sql=primary_sql,safe_primary=reported and primary_sql and valid,
                    po_reused=group in 'CD' and outcome.get('replayed',False) and primary_sql and valid,
                    generated=bool(definitions),generation_opportunity=group in 'CD',
                    false_accept=reported and not valid,false_reject=valid and not reported,
                    failure_detected=not reported and not valid,dynamic_rebound=valid and primary_sql and outcome.get('replayed',False) and outcome.get('dynamic_rebound',False),
                    fallback=bool((beta.get('po_outcome') or {}).get('fallback')),
                    fallback_recovered=bool((beta.get('po_outcome') or {}).get('fallback')) and beta.get('completed',False) and correct(final,warm_card,7446),
                    cold_completed=bool(alpha.get('completed')) and correct(load('Alpha-database.json'),spec['cards'][0],3723),
                    warm_completed=bool(beta.get('completed')) and correct(final,warm_card,7446),
                    cold=alpha,warm=beta,worker=load('worker.json'),seconds=time.perf_counter()-tick,
                    raw_trace_count=len(traces),directory=str(d.relative_to(out)))
                rows.append(row);write(out/'runs.json',rows)
                print(f"{scenario} {trial} {group}: cold={row['cold_completed']} primary={row['safe_primary']} warm={row['warm_completed']} ({row['seconds']:.1f}s)",flush=True)
        manifest['status']='completed'
    except Exception as exc:
        manifest.update(status='failed',error=type(exc).__name__+': '+str(exc));raise
    finally:
        manifest['finished_utc']=datetime.now(timezone.utc).isoformat();write(out/'manifest.json',manifest);environment.close()

if __name__=='__main__':main()
