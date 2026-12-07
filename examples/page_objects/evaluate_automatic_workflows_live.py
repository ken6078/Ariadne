"""Real-AUT automatic result discovery; no business readback adapter configuration.

SQL is evaluation-only. Learning receives ordinary driver commands plus observed
HTTP/Socket.IO traffic; no project/list success fact or API reader is supplied.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import traceback
import uuid

from core.page_objects import POConfig,PageObjectRuntime
from core.workflow_objects import WorkflowGenerator,ReplayPermit,digest
from core.task_forms import dispatch
from core.llm_service import _build_backend
from examples.page_objects.workflow_llm_audit import WorkflowAuditBackend
from experiments.po_reuse.evaluate import Environment,request,write,DEFAULT_DOCKER
from infrastructure.browser_drivers import PlaywrightDriver


def rows(env,family,title):
    table={'project':'project','list':'list'}[family]
    return env.sql("SELECT COALESCE(json_agg(json_build_object('id',id::text,'name',name)), '[]'::json) FROM "+table+" WHERE name='"+title.replace("'","''")+"'")


def prepare(driver,env,fixture,family,board=0):
    page=driver.page
    page.goto(env.base if family=='project' else env.base+'/boards/'+str(fixture['boards'][board]))
    opener=page.locator('button[class*="Projects_addButton"]') if family=='project' else page.locator('button[class*="Board_addListButton"]')
    opener.wait_for()
    assert opener.count()==1
    return opener


def run(output,docker,port=3452):
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    os.environ['PO_AUTO_WORKFLOW_ENABLED']='1'
    env=Environment(docker,port,'autolearn-'+uuid.uuid4().hex[:10])
    driver=None;stage='setup';reports={}
    sources=['core/automatic_workflows.py','core/observed_readback.py','core/workflow_objects.py',
        'core/page_objects.py','core/po_runtime.py','infrastructure/browser_drivers.py',__file__]
    write(output/'manifest.json',dict(model=os.getenv('LLM_MODEL','provider-default'),configured_business_adapter=False,
        source_sha256={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in sources}))
    try:
        env.setup();fixture=env.seed()
        token=request(env.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
        driver=PlaywrightDriver(headless=True,timeout_ms=6000)
        driver._capture_step_screenshots=False
        driver.page.context.add_cookies([dict(name='accessToken',value=token,url=env.base),dict(name='accessTokenVersion',value='1',url=env.base)])
        for family in ('project','list'):
            stage=family+':observe'
            folder=output/family
            config=POConfig(True,True,True,str(folder/'po'),'llm')
            owner=PageObjectRuntime(driver,config);driver.page_objects=owner
            owner.automatic.attach(driver.page)
            owner.workflow.generator=WorkflowGenerator(WorkflowAuditBackend(_build_backend(),folder/'llm'))
            opener=prepare(driver,env,fixture,family)
            title='Automatic '+family+' cold'
            # Existing task dispatch: ordinary selectors; different strategy
            # subgoal IDs; fill_many reports its actual inner browser operations.
            dispatch(driver,'open_form','click',opener)
            field=driver.page.locator('form input[name="name"]:visible' if family=='project' else 'form[class*="ListAdd_wrapper"] textarea[name="name"]:visible')
            field.wait_for()
            from agent_framework import ActionCommand
            mark='auto-'+uuid.uuid4().hex
            field.evaluate('(e,t)=>e.setAttribute("data-observed-field",t)',mark)
            assert driver.execute(ActionCommand('fill_form','fill_many',{'pairs':[dict(selector='[data-observed-field="'+mark+'"]',value=title)]})).success
            if family=='project':dispatch(driver,'submit_form','click',driver.page.locator('form button[type="submit"]:visible'))
            else:dispatch(driver,'submit_form','press',field,key='Enter')
            driver.observe_state()
            learned=owner.automatic.last_report
            write(folder/'learning.json',learned)
            assert learned['status']=='generated',learned
            po_id=learned['generated_ids'][0]
            po=owner.repository.entries[po_id]['definition']
            assert po['lifecycle']['status']=='validated'
            cold_rows=rows(env,family,title)
            assert len(cold_rows)==1
            assert digest(cold_rows[0]['id'])==learned['receipt']['acknowledged_id_digest']
            database_checks=[dict(phase='cold',rows=cold_rows,api_sql_id_agree=True)]
            cold_calls=owner.workflow.generator.calls
            proof=owner.repository.entries[po_id]['automatic_contract']
            assert proof['collection'] in {'projects','lists'}
            assert learned['receipt']['transport']=='socket.io'
            results=[]
            permit=ReplayPermit(digest(env.base),isolated=True)
            for i in range(3):
                stage=family+':replay:'+str(i)
                # Fresh runtime and catalog; no old URL/selector or result adapter.
                owner=PageObjectRuntime(driver,config);driver.page_objects=owner
                owner.automatic.attach(driver.page)
                prepare(driver,env,fixture,family,board=i%2)
                title='Automatic '+family+' replay '+str(i)
                assert owner.automatic.replay(po_id,{'p0':title},permit),owner.automatic.last_report
                actual_rows=rows(env,family,title)
                assert len(actual_rows)==1
                assert digest(actual_rows[0]['id'])==owner.automatic.last_report['receipt']['acknowledged_id_digest']
                database_checks.append(dict(phase='replay-'+str(i),rows=actual_rows,api_sql_id_agree=True))
                assert owner.workflow.generator.calls==0
                results.append(dict(index=i,independent_sql_new_rows=1,**owner.automatic.last_report))
            entry=owner.repository.entries[po_id]
            assert entry['successes']==2 # first replay is controlled verification
            write(folder/'database-checks.json',database_checks)
            write(folder/'replays.json',results)
            write(folder/'example.workflow.json',entry['definition'])
            reports[family]=dict(status='passed',po_name=po['name'],cold_model_calls=cold_calls,warm_model_calls=0,
                controlled_verifications=1,successful_reuses=2,configured_business_adapter=False,
                discovered_collection=proof['collection'],source_actions=[a['action'] for a in po['source_index']['actions']],
                independent_sql_checks=4)
            write(folder/'result.json',reports[family])
        report=dict(status='passed',model=os.getenv('LLM_MODEL','provider-default'),results=reports,
            configured_business_adapter=False,observed_transport='socket.io')
    except Exception as exc:
        report=dict(status='failed',stage=stage,error_type=type(exc).__name__,completed=reports,
            stack=[dict(file=Path(t.filename).name,function=t.name,line=t.lineno) for t in traceback.extract_tb(exc.__traceback__)])
        if driver and driver.page_objects:
            auto=getattr(driver.page_objects,'automatic',None)
            if auto:
                report['automatic_report']=auto.last_report
                if auto.network:
                    report['network_summary']=dict(collections=[dict(name=r.collection,path=list(r.path),rows=len(r.rows)) for r in auto.network.reads.values()],
                        writes=[dict(method=w['method'],ok=w['ok'],transport=w['transport'],has_record=w['item'] is not None) for w in auto.network.writes])
        if isinstance(exc,subprocess.CalledProcessError):report['infrastructure_stderr']=exc.stderr.decode(errors='replace')[-1500:]
    finally:
        if driver:driver.close()
        env.close()
    write(output/'result.json',report)
    print(json.dumps(report,ensure_ascii=False))
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path)
    p.add_argument('--docker',default=DEFAULT_DOCKER if Path(DEFAULT_DOCKER).exists() else 'docker')
    p.add_argument('--port',type=int,default=3452);args=p.parse_args()
    raise SystemExit(0 if run(args.output,args.docker,args.port)['status']=='passed' else 2)
