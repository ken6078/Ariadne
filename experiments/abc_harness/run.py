"""Fail-closed A/B/C smoke gate, with immutable per-phase production evidence.

Run: .venv/bin/python -m experiments.abc_harness.run --output RAW_RESULTS/abc_20261206
Only disposable resources created here are reset. Historical results are never read.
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
from experiments.trace_to_po.analyze import learn_phase
from experiments.abc_harness.protocol import COMMON, METHODS, task, evaluate
from experiments.abc_harness.boundary import evaluate_boundary

ROOT=Path(__file__).resolve().parents[2]


def digest(value):return hashlib.sha256(value).hexdigest()
def read(path,default=None):return json.loads(path.read_text()) if path.exists() else default

def dump(env):
    return env.cmd('exec','-e','PGPASSWORD=notpassword',env.db,'pg_dump','-U','postgres','-d','4gaBoards','--clean','--if-exists','--no-owner','--no-privileges')

def save_snapshot(path,data):
    with gzip.open(path,'wb') as stream:stream.write(data)
    return digest(data)


def isolation_failures(row):
    group=row['group'];runtime=row['runtime'];failures=[]
    if runtime.get('active') is not (group=='C'):failures.append('runtime isolation failed')
    if group in 'AB' and runtime.get('constructions')!=[]:failures.append('baseline constructed PO')
    if runtime.get('memory_enabled') is not (group=='B'):failures.append('memory isolation failed')
    return failures


def phase(env,out,group,workflow,spec,snapshot,seed,source=None):
    out.mkdir(parents=True)  # Refuse overwrite/adoption of any execution.
    env.reset(snapshot)
    initial=full_state(env);write(out/'initial-full-state.json',initial)
    token=request(env.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
    if source and group=='C':
        # Only definitions transfer, never traces, reliability history or browser state.
        entries=read(source/'po/repository.json',{})
        from core.page_objects import PORepository
        repository=PORepository(out/'po')
        for entry in entries.values():repository.save(entry['definition'])
    config=dict(COMMON,**METHODS[group],FORM_EXPERIMENT_GROUP=group,AUT_NAME='4gaboards',AUT_ROOT_URL=env.base+'/',
                FORM_TASK_FILE=str(out/'tasks.json'),PO_DIRECTORY=str(out/'po'),ABC_OUTPUT=str(out),
                RESULTS_ROOT_DIR=str(out/'agent'),BLACKBOX_COVERAGE_OUTPUT=str(out/'coverage-agent.json'),
                ISTANBUL_COVERAGE_URL=env.coverage.removesuffix('/coverage'),PYTHONHASHSEED=str(seed))
    if source and group=='B':config['ABC_MEMORY_INPUT']=str(source/'memory-after.json')
    write(out/'configuration.json',config);write(out/'tasks.json',[spec])
    settings=dict(os.environ,**config,OPENAI_API_KEY='',GEMINI_API_KEY='',GOOGLE_API_KEY='',PO_EVAL_AUTH_TOKEN=token,DROPDOWN_TASK_FILE='')
    if 'ABC_MEMORY_INPUT' not in config:settings.pop('ABC_MEMORY_INPUT',None)
    tick=time.monotonic();timed_out=False
    with (out/'process.log').open('w') as stream:
        process=subprocess.Popen([sys.executable,'-m','experiments.abc_harness.worker','--output',str(out),'--seed',str(seed)],cwd=ROOT,env=settings,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        try:code=process.wait(timeout=150)
        except subprocess.TimeoutExpired:
            import signal
            timed_out=True;os.killpg(process.pid,signal.SIGTERM)
            try:code=process.wait(timeout=15)
            except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);code=process.wait()
    seconds=time.monotonic()-tick
    final=full_state(env);write(out/'final-full-state.json',final)
    oracle=evaluate(env,workflow,spec,initial,final,token);write(out/'oracle.json',oracle)
    learning=learn_phase(out,env,token) if group=='C' and source is None else None
    report=read(out/'task.json',{});runtime=read(out/'runtime.json',{});worker=read(out/'worker.json',{})
    outcome=report.get('po_outcome',{});provenance=report.get('provenance',{})
    events=[json.loads(line) for line in (out/'events.jsonl').read_text().splitlines()] if (out/'events.jsonl').exists() else []
    fallback=bool(provenance.get('fallback') or outcome.get('fallback'))
    memory_reuse=provenance.get('step_reuse_hits',0)>0
    po_reuse=bool(outcome.get('replayed') and outcome.get('attempted'))
    boundary=evaluate_boundary(out,group,workflow,spec,report,oracle,events)
    write(out/'boundary-evaluation.json',boundary)
    complete=bool(oracle['completed'] and report.get('completed') is True and boundary['qualified'] and code==0 and not timed_out)
    row=dict(group=group,workflow=workflow,phase='warm' if source else 'cold',completed=complete,
        task_reported=report.get('completed'),oracle=oracle,process_exit_code=code,timed_out=timed_out,
        runtime=runtime,task_sha256=digest(json.dumps(spec,sort_keys=True).encode()),snapshot_sha256=digest(snapshot),
        seconds=seconds,task_seconds=report.get('duration'),learning=learning,
        generation_seconds=(learning or {}).get('seconds',0)+sum(e['duration'] for e in events if e['kind']=='generation'),
        browser_actions=worker.get('browser_actions'),javascript_evaluations=worker.get('javascript_evaluations'),
        llm_tokens=worker.get('llm_tokens'),memory_hits=provenance.get('field_memory_hits',0),
        memory_steps_executed=provenance.get('step_reuse_hits',0),po_matches=outcome.get('matching'),po_replayed=po_reuse,
        reuse_success=bool(source and complete and not fallback and (memory_reuse if group=='B' else po_reuse if group=='C' else False)),
        fallback=fallback,po_outcome=outcome,
        failure_detected=bool(not oracle['completed'] and report.get('completed') is False),
        false_acceptance=bool(not oracle['completed'] and report.get('completed') is True),
        persistent_open=bool(workflow=='list' and boundary['qualified']),boundary=boundary,error=report.get('error') or boundary.get('evaluation_error'))
    write(out/'metrics.json',row)
    return row


def smoke(env,root,seed):
    rng=random.Random(seed);rows=[];checks=[]
    # Each workflow starts from a new seeded resource topology. A/B/C restore
    # the identical cold snapshot; all warm methods restore one canonical
    # post-learning snapshot, captured from the first successful cold execution.
    for workflow in ('project','board','list'):
        fixture=env.seed()
        token=request(env.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
        board=str(fixture['boards'][0]);project=str(request(env.base+'/api/boards/'+board,token=token)['item']['projectId'])
        parent='/projects/'+project if workflow=='board' else '/boards/'+board
        cold=task(workflow,env.base,parent,f'ABC smoke {workflow} cold {seed}','cold')
        warm_parent='/boards/'+str(fixture['boards'][1]) if workflow=='list' else parent
        warm=task(workflow,env.base,warm_parent,f'ABC smoke {workflow} unseen {seed}','warm')
        block=root/workflow;block.mkdir()
        write(block/'shared-tasks.json',dict(cold=cold,warm=warm))
        snapshot=dump(env);save_snapshot(block/'cold-database.sql.gz',snapshot)
        order=list('ABC');rng.shuffle(order);write(block/'order.json',order)
        learned_snapshot=None
        for group in order:
            out=block/group/'cold'
            row=phase(env,out,group,workflow,cold,snapshot,seed)
            rows.append(row);write(root/'runs.json',rows)
            print(workflow,group,'cold',row['completed'],row['error'],flush=True)
            failures=isolation_failures(row)
            if not row['completed']:failures.append('did not complete')
            if group=='C' and not (row.get('learning') or {}).get('generated_definitions'):failures.append('no generated PO')
            if workflow=='list' and not row['persistent_open']:failures.append('persistent-open task not exercised')
            if failures:return rows,checks,[f'{workflow}/{group}/cold: '+failure for failure in failures]
            if learned_snapshot is None:
                learned_snapshot=dump(env);save_snapshot(block/'post-learning-database.sql.gz',learned_snapshot)
        for group in order:
            out=block/group/'warm'
            row=phase(env,out,group,workflow,warm,learned_snapshot,seed,block/group/'cold')
            rows.append(row);write(root/'runs.json',rows)
            failures=isolation_failures(row)
            if not row['completed']:failures.append(f'{workflow}/{group}/warm did not complete')
            expected_runtime=group=='C'
            if row['runtime'].get('active') is not expected_runtime:failures.append(f'{workflow}/{group} runtime isolation failed')
            if group in 'AB' and row['runtime'].get('constructions')!=[]:failures.append(f'{workflow}/{group} constructed PO')
            if group in 'BC' and not row['reuse_success']:failures.append(f'{workflow}/{group} no verified actual reuse (fallback excluded)')
            if workflow=='list' and not row['persistent_open']:failures.append(f'{workflow}/{group} persistent-open task not exercised')
            print(workflow,group,'warm',row['completed'],'reuse',row['reuse_success'],row['error'],flush=True)
            if failures:return rows,checks,failures
        for phase_name in ('cold','warm'):
            selected=[r for r in rows if r['workflow']==workflow and r['phase']==phase_name]
            equal=len({r['task_sha256'] for r in selected})==len({r['snapshot_sha256'] for r in selected})==1
            checks.append(dict(workflow=workflow,phase=phase_name,identical_tasks_and_snapshot=equal))
            if not equal:return rows,checks,[f'{workflow}/{phase_name} unequal tasks or database snapshots']
    return rows,checks,[]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--port',type=int,default=3400)
    parser.add_argument('--docker',default='docker');parser.add_argument('--seed',type=int,default=20261206)
    args=parser.parse_args();root=args.output.resolve();root.mkdir(parents=True,exist_ok=False)
    manifest=dict(started=datetime.now(timezone.utc).isoformat(),status='running',seed=args.seed,
                  historical_data_used=False,confirmatory_trials=0,methods=METHODS,common=COMMON,
                  scope='production semantic goal adapter through main.run; rules-only exploration',
                  minimum_confirmatory_pairs_per_workflow=20)
    manifest['git_head']=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    manifest['git_status']=subprocess.check_output(['git','status','--short'],cwd=ROOT,text=True)
    patch=subprocess.check_output(['git','diff','--binary','HEAD'],cwd=ROOT)
    (root/'tracked-source.patch').write_bytes(patch)
    manifest['tracked_source_patch_sha256']=digest(patch)
    sources=sorted({'main.py', 'experiments/application_exploration/worker.py',
                    'experiments/application_exploration/run.py','experiments/po_reuse/evaluate.py','experiments/po_reuse/worker.py',
                    *[str(p) for directory in ('core','strategies','infrastructure','agent_framework',
                          'experiments/abc_harness','experiments/trace_to_po','tests')
                      for p in Path(directory).rglob('*.py')]})
    manifest['source_sha256']={p:digest((ROOT/p).read_bytes()) for p in sources}
    for path in sources:
        archived=root/'collected-source'/path
        archived.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/path,archived)
    write(root/'manifest.json',manifest)
    env=Environment(args.docker,args.port,'abc-valid-'+root.name.lower().replace('_','-'))
    try:
        manifest['app_image']=env.cmd('image','inspect','agentoccam/4gaboards:3.1.9-coverage','--format','{{.Id}}').decode().strip()
        env.setup();write(root/'fixture.json',dict(docker=args.docker,port=args.port,prefix=env.prefix))
        # seed() registers the user each time, so restore the empty migrated DB
        # before each workflow via a wrapper; all methods share each workflow seed.
        pristine=dump(env);save_snapshot(root/'pristine-database.sql.gz',pristine)
        seed_original=env.seed
        def seed():env.reset(pristine);return seed_original()
        env.seed=seed
        rows,checks,blockers=smoke(env,root,args.seed)
        write(root/'smoke.json',dict(passed=not blockers,blockers=blockers,identity_checks=checks,executed_phases=len(rows)))
        manifest.update(status='smoke-blocked' if blockers else 'smoke-passed',blockers=blockers)
        if not blockers:
            # Smoke executions are qualification data, never confirmatory data.
            manifest['next_stage']='pilot-based sample-size planning required before confirmatory collection'
    except Exception as exc:
        manifest.update(status='infrastructure-blocked',blockers=[type(exc).__name__+': '+str(exc)])
        write(root/'smoke.json',dict(passed=False,blockers=manifest['blockers']))
        raise
    finally:
        env.close()
        manifest['final_source_sha256']={p:digest((ROOT/p).read_bytes()) for p in sources}
        manifest['source_unchanged_during_collection']=manifest['source_sha256']==manifest['final_source_sha256']
        if not manifest['source_unchanged_during_collection']:
            manifest.update(status='source-integrity-blocked',blockers=['Source changed during collection'])
            write(root/'smoke.json',dict(passed=False,blockers=manifest['blockers']))
        manifest['finished']=datetime.now(timezone.utc).isoformat();write(root/'manifest.json',manifest)

if __name__=='__main__':main()
