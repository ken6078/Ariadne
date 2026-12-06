"""Budgeted production exploration. Route entry points are explicit assessment seeds."""
import argparse
import gzip
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from experiments.po_reuse.evaluate import Environment,request,write,coverage_summary


def full_state(env):
 tables=['project','board','list','card','task','attachment','label','card_label','card_membership','board_membership','project_manager','user_account','user_prefs','core']
 return {table:env.sql("SELECT COALESCE(json_agg(to_jsonb(t)-'password'-'access_token'-'token'),'[]'::json) FROM "+table+" t") for table in tables}

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--phase',default='natural');p.add_argument('--path',default='/');p.add_argument('--minutes',type=int,default=3);p.add_argument('--steps',type=int,default=80);p.add_argument('--po',action='store_true');p.add_argument('--anonymous',action='store_true');p.add_argument('--role',choices=['admin','manager'],default='admin');a=p.parse_args()
 root=a.output.resolve();fixture=json.loads((root/'fixture.json').read_text());env=Environment(fixture['docker'],fixture['port'],fixture['prefix']);out=root/a.phase
 if out.exists():raise SystemExit('Refusing to overwrite phase')
 out.mkdir();env.reset(gzip.decompress((root/'initial-database.sql.gz').read_bytes()))
 if a.role=='manager':env.sql("UPDATE user_account SET is_admin=false WHERE email='po-evaluation@selab.test'; SELECT '{}'::json")
 write(out/'initial-state.json',env.state());write(out/'initial-full-state.json',full_state(env))
 config=dict(AUT_NAME='4gaboards',AUT_ROOT_URL=env.base+a.path,TIMEOUT_MIN=str(a.minutes),MAX_AGENT_STEPS=str(a.steps),ENABLE_PLAYWRIGHT='1',PLAYWRIGHT_HEADLESS='1',SHOW_BROWSER='0',HEADED_MODE='0',PY_AGENT_HEADLESS='1',PLAYWRIGHT_TIMEOUT_MS='2500',PLAYWRIGHT_SLOW_MO='0',ENABLE_KNOWLEDGE_PERSISTENCE='0',ENABLE_SEED_URLS='0',ENABLE_AUTH_BOOTSTRAP='0',ENABLE_ROLE_CYCLE_EXPLORATION='0',LLM_CLASSIFY='0',LLM_FILL='0',LLM_PLANNING='0',ENABLE_LLM_DIAGNOSTIC='0',LLM_DIAGNOSTIC='0',ENABLE_LLM_ISP='0',ENABLE_SUPERVISOR_LLM_ESCALATION='0',ENABLE_LLM_EXPLORATION_RESCUE='0',LLM_PROVIDER='openai',PYTHONHASHSEED='20261205',PO_DIRECTORY=str(out/'po'),RESULTS_ROOT_DIR=str(out/'agent'),RESULTS_RUN_BASENAME='exploration',RESULTS_DAY='assessment',RESULTS_ALIAS_SCOPE='none',BLACKBOX_COVERAGE_OUTPUT=str(out/'coverage-agent.json'),ISTANBUL_COVERAGE_URL=env.coverage.removesuffix('/coverage'),CAPTURE_STEP_SCREENSHOTS='0',ASSESSMENT_ROLE=a.role,COMPONENT_MEMORY_ENABLED='1',PO_RUNTIME_POLICY='context',PO_PERSISTENCE_ADAPTER='4gaboards',PO_TRACE_ENABLED=str(int(a.po)),PO_GENERATION_ENABLED=str(int(a.po)),PO_REUSE_ENABLED=str(int(a.po)),ENABLE_FORM_PO='0',ENABLE_STRUCTURED_OBSERVER='1',ENABLE_GRAPH_PLAN_CONTEXT='1',ENABLE_WORKFLOW_OPPORTUNITY_ACTIONS='1',ENABLE_BDD_WORKFLOW_PLANNER='1',ENABLE_WORKFLOW_COMMITMENT_POLICY='1',ENABLE_SELF_TEARDOWN='0')
 write(out/'configuration.json',config)
 settings=dict(os.environ,**config,OPENAI_API_KEY='',GEMINI_API_KEY='',GOOGLE_API_KEY='',DROPDOWN_TASK_FILE='',FORM_TASK_FILE='')
 if not a.anonymous:settings['PO_EVAL_AUTH_TOKEN']=request(env.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
 else:settings.pop('PO_EVAL_AUTH_TOKEN',None)
 started=time.monotonic()
 with (out/'agent.log').open('w') as f:
  process=subprocess.Popen([sys.executable,'-m','experiments.application_exploration.worker','--output',str(out)],stdout=f,stderr=subprocess.STDOUT,env=settings)
  try:code=process.wait(timeout=a.minutes*60+90)
  except subprocess.TimeoutExpired:
   process.send_signal(signal.SIGTERM)
   try:code=process.wait(timeout=45)
   except subprocess.TimeoutExpired:process.kill();code=process.wait()
 write(out/'final-state.json',env.state());write(out/'final-full-state.json',full_state(env))
 coverage=request(env.coverage+'/object')
 with gzip.open(out/'server-coverage.json.gz','wt') as f:json.dump(coverage,f)
 write(out/'coverage-summary.json',coverage_summary(coverage))
 # Learning is a post-run stage: strategies and the action loop are unchanged.
 learning=None
 if a.po:
  from experiments.trace_to_po.analyze import learn_phase
  learning=learn_phase(out,env,settings.get('PO_EVAL_AUTH_TOKEN'))
 write(out/'phase.json',dict(exit_code=code,seconds=time.monotonic()-started,path=a.path,anonymous=a.anonymous,role=a.role,experimental_po=a.po,learning=learning))
 print(a.phase,code,flush=True)
if __name__=='__main__':main()
