"""Run the actual crawler with declared information profiles and no fixed flows."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

from experiments.po_reuse.evaluate import Environment,request,write,DEFAULT_DOCKER


def configuration(out,base,steps=40,minutes=2,network=False,llm_assistance=False):
    config = dict(AUT_NAME='4gaboards',AUT_ROOT_URL=base+'/',TIMEOUT_MIN=str(minutes),MAX_AGENT_STEPS=str(steps),
        ENABLE_PLAYWRIGHT='1',PLAYWRIGHT_HEADLESS='1',SHOW_BROWSER='0',HEADED_MODE='0',PY_AGENT_HEADLESS='1',
        PLAYWRIGHT_TIMEOUT_MS='2500',PLAYWRIGHT_SLOW_MO='0',ENABLE_KNOWLEDGE_PERSISTENCE='0',ENABLE_SEED_URLS='0',
        ENABLE_AUTH_BOOTSTRAP='0',ENABLE_VAULT_CREDENTIALS='0',ENABLE_ROLE_CYCLE_EXPLORATION='0',
        LLM_CLASSIFY='0',LLM_FILL='0',LLM_PLANNING='0',LLM_DIAGNOSTIC='0',ENABLE_LLM_DIAGNOSTIC='0',ENABLE_LLM_ISP='0',
        ENABLE_SUPERVISOR_LLM_ESCALATION='0',ENABLE_LLM_EXPLORATION_RESCUE='0',
        LLM_PROVIDER='openai',LLM_MODEL=os.getenv('LLM_MODEL','gpt-4o-mini'),
        PO_TRACE_ENABLED='1',PO_GENERATION_ENABLED='1',PO_REUSE_ENABLED='1',PO_GENERATOR_MODE='llm',
        PO_AUTO_WORKFLOW_ENABLED='1' if network else '0',
        PO_AUTO_REPLAY_ORIGIN=base if network else '',PO_AUTO_REPLAY_ISOLATED='1' if network else '0',
        PO_RUNTIME_POLICY='context',PO_PERSISTENCE_ADAPTER='',
        PO_CAPTURE_SYNTHETIC_VALUES='0',PO_DIRECTORY=str(out/'po'),
        FORM_TASK_FILE='',DROPDOWN_TASK_FILE='',ENABLE_FORM_PO='0',COMPONENT_MEMORY_ENABLED='1',
        RESULTS_ROOT_DIR=str(out/'agent'),RESULTS_RUN_BASENAME='natural',RESULTS_DAY='crawl',RESULTS_ALIAS_SCOPE='none',
        SCREENSHOT_DIR=str(out/'screenshots'),CAPTURE_STEP_SCREENSHOTS='0',
        BLACKBOX_COVERAGE_OUTPUT=str(out/'coverage-agent.json'),ISTANBUL_COVERAGE_URL='',
        ENABLE_SELF_TEARDOWN='0',PYTHONHASHSEED='20261207')
    if llm_assistance:
        config.update({key: '1' for key in (
            'LLM_PLANNING', 'LLM_FILL', 'LLM_DIAGNOSTIC', 'ENABLE_LLM_DIAGNOSTIC',
            'ENABLE_SUPERVISOR_LLM_ESCALATION', 'ENABLE_LLM_EXPLORATION_RESCUE')})
    return config


def database_counts(env):
    # Evaluator-only aggregate, never supplied to the crawler or generation.
    return env.sql("SELECT json_build_object('projects',(SELECT count(*) FROM project),'boards',(SELECT count(*) FROM board),"
                   "'lists',(SELECT count(*) FROM list),'cards',(SELECT count(*) FROM card),'tasks',(SELECT count(*) FROM task))")


def run(output,docker,port=3462,steps=40,minutes=2,profile="both",llm_assistance=False):
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    env=Environment(docker,port,'crawler-po-'+uuid.uuid4().hex[:10])
    results={}
    manifest=dict(information_contract=dict(
        supplied=['root URL','isolated authenticated browser session','normal observer DOM/links/forms','existing planner/executor results'],
        not_supplied=['AUT source','database records','API route catalogue','expected workflow','target selectors','action scripts','success facts','business adapter','previous knowledge','prelearned PO']),
        profiles={'dom-only':'normal crawler interface; no additional network evidence adapter',
                  'browser-observed':'same crawler plus the optional passive network/observed-GET feature being evaluated'},
        source_sha256={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in [
            'main.py','infrastructure/browser_drivers.py','core/automatic_workflows.py','core/observed_readback.py',
            'core/workflow_objects.py','core/workflow_capture.py','core/workflow_journal.py',
            'strategies/workflow_tasks.py','strategies/observed_exploration.py','experiments/crawler_po/acceptance.py',
            'experiments/crawler_po/worker.py','experiments/crawler_po/run.py']})
    write(root/'manifest.json',manifest)
    try:
        env.setup();env.seed()
        env.sql("UPDATE user_account SET is_admin=false WHERE email='po-evaluation@selab.test'; SELECT '{}'::json")
        snapshot=env.cmd('exec','-e','PGPASSWORD=notpassword',env.db,'pg_dump','-U','postgres','-d','4gaBoards',
            '--clean','--if-exists','--no-owner','--no-privileges')
        for name,network in (('dom-only',False),('browser-observed',True)):
            if profile not in {'both',name}: continue
            out=root/name;out.mkdir()
            env.reset(snapshot)
            token=request(env.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
            config=configuration(out,env.base,steps,minutes,network,llm_assistance)
            write(out/'configuration.json',config)
            before=database_counts(env)
            settings=dict(os.environ,**config,CRAWLER_FIXTURE_TOKEN=token)
            tick=time.monotonic();timed_out=False
            print('Starting ordinary crawler:',name,flush=True)
            with (out/'process-status.log').open('w') as log:
                child=subprocess.Popen([sys.executable,'-m','experiments.crawler_po.worker','--output',str(out)],
                    env=settings,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                try:code=child.wait(timeout=minutes*60+60)
                except subprocess.TimeoutExpired:
                    timed_out=True;os.killpg(child.pid,signal.SIGTERM)
                    try:code=child.wait(timeout=30)
                    except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);code=child.wait()
            worker=json.loads((out/'worker.json').read_text()) if (out/'worker.json').exists() else {}
            after=database_counts(env)
            report=dict(profile=name,exit_code=code,timed_out=timed_out,seconds=time.monotonic()-tick,
                before_counts=before,after_counts=after,worker=worker,
                practical_reuse_demonstrated=worker.get('successful_reuses',0)>0,
                no_prescribed_workflows=True)
            write(out/'result.json',report)
            from experiments.crawler_po.acceptance import assess
            report['acceptance']=assess(out)
            report['practical_reuse_demonstrated']=report['acceptance']['passed']
            write(out/'result.json',report);results[name]=report
            print('Finished',name,'definitions',worker.get('definitions'),'successful_reuses',worker.get('successful_reuses'),flush=True)
        result=dict(status='measured',results=results,
            practical_reuse_demonstrated=any(r['practical_reuse_demonstrated'] for r in results.values()),
            interpretation='Fixed-task demonstrations are insufficient; only naturally reached, verified PO reuse counts here')
    except Exception as exc:
        result=dict(status='measurement-failed',error_type=type(exc).__name__,completed=results)
        if isinstance(exc,subprocess.CalledProcessError):result['infrastructure_stderr']=exc.stderr.decode(errors='replace')[-1500:]
    finally:env.close()
    write(root/'result.json',result)
    print(json.dumps(dict(status=result['status'],practical_reuse_demonstrated=result.get('practical_reuse_demonstrated'))))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path)
    p.add_argument('--docker',default=DEFAULT_DOCKER if Path(DEFAULT_DOCKER).exists() else 'docker')
    p.add_argument('--port',type=int,default=3462);p.add_argument('--steps',type=int,default=40);p.add_argument('--minutes',type=int,default=2)
    p.add_argument('--profile',choices=['both','dom-only','browser-observed'],default='both')
    p.add_argument('--llm-assistance',action='store_true',help='Enable LLM planning, fill, diagnostic/supervisor escalation and exploration rescue')
    a=p.parse_args();raise SystemExit(0 if run(a.output,a.docker,a.port,a.steps,a.minutes,a.profile,a.llm_assistance)['status']=='measured' else 2)
