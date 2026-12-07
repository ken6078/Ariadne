"""Automatic production-boundary capture and discovered independent evidence."""
import json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import threading
from urllib.parse import urlsplit,parse_qs

import pytest
from agent_framework import ActionCommand
from core.page_objects import POConfig,PageObjectRuntime,PORepository
from core.workflow_objects import WorkflowGenerator,ReplayPermit,digest
from core.observed_readback import ObservedNetwork,Read,safe_url
from examples.page_objects.workflow_fixtures import ReferenceBackend
from infrastructure.browser_drivers import PlaywrightDriver


class Server:
    def __init__(self,mode='normal'):
        self.rows={'widgets':[],'notes':[]};self.mode=mode
        self.reads=0;self.posts=0
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,status,body):
                self.send_response(status);self.send_header('Content-Type','application/json');self.end_headers()
                self.wfile.write(json.dumps(body).encode())
            def do_GET(self):
                path=urlsplit(self.path).path
                if path.startswith('/api/'):
                    owner.reads+=1
                    if owner.mode=='unreadable' and owner.posts:return self.reply(503,{})
                    return self.reply(200,{'items':owner.rows[path.split('/')[-1]]})
                resource=parse_qs(urlsplit(self.path).query).get('resource',['widgets'])[0]
                html='''<button id="open" onclick="document.querySelector('form').hidden=false">Open</button>
                <form hidden onsubmit="event.preventDefault();create()"><input name="name" aria-label="Title"><button>Create</button></form>
                <output id="status">loading</output><script>
                const route='/api/RESOURCE';
                fetch(route).then(r=>r.json()).then(()=>document.querySelector('#status').textContent='ready');
                async function create(){await fetch(route,{method:'POST',headers:{'Content-Type':'application/json'},
                  body:JSON.stringify({name:document.querySelector('input').value})});document.querySelector('#status').textContent='done';}
                </script>'''.replace('RESOURCE',resource)
                self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers();self.wfile.write(html.encode())
            def do_POST(self):
                owner.posts+=1
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                resource=self.path.split('/')[-1]
                item=dict(id=str(owner.posts),**data)
                if owner.mode!='ack-only':owner.rows[resource].append(item)
                if owner.mode=='duplicate':owner.rows[resource].append(dict(item,id='duplicate-'+item['id']))
                return self.reply(201,{'item':item})
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.base='http://127.0.0.1:'+str(self.server.server_port)
        self.worker=threading.Thread(target=self.server.serve_forever,daemon=True)
    def __enter__(self):self.worker.start();return self
    def __exit__(self,*args):self.server.shutdown();self.server.server_close();self.worker.join()


def navigate(driver,server,resource):
    driver.page.goto(server.base+'/?resource='+resource)
    driver.page.wait_for_function("document.querySelector('#status').textContent==='ready'")


def act(driver,value,goal='normal-task'):
    # Ordinary production commands: no workflow aliases, callback scopes,
    # result_fact, route reader or business adapter is configured by the task.
    for action,params in [('click',{'selector':'#open'}),('fill',{'selector':'input','value':value}),
                          ('click',{'selector':'form button'})]:
        assert driver.execute(ActionCommand(goal,action,params)).success
    driver.page.wait_for_function("document.querySelector('#status').textContent==='done'")
    driver.page_objects.automatic.flush()


@pytest.mark.parametrize('resource',['widgets','notes'])
def test_auto_observation_generation_rebinding_and_reuse(tmp_path,monkeypatch,resource):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            backend=ReferenceBackend();owner.workflow.generator=WorkflowGenerator(backend)
            navigate(driver,server,resource)
            act(driver,'Initial synthetic value')
            report=owner.automatic.last_report
            assert report['status']=='generated',report
            assert report['configured_business_adapter'] is False
            po_id=report['generated_ids'][0];po=owner.repository.entries[po_id]['definition']
            assert po['name']==resource+'_created'
            assert po['lifecycle']['status']=='validated'
            assert owner.repository.entries[po_id]['successes']==0
            assert len(backend.inputs)==1
            model_text=backend.inputs[0][1]
            assert 'Initial synthetic value' not in model_text and server.base not in model_text
            permit=ReplayPermit(digest(server.base),isolated=True)
            navigate(driver,server,resource)
            assert owner.automatic.replay(po_id,{'p0':'Validated replacement'},permit),owner.automatic.last_report
            assert owner.repository.entries[po_id]['successes']==0
            # New runtime/repository and fresh observed GET bindings; no reader factory.
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.automatic.attach(driver.page)
            navigate(driver,server,resource)
            assert owner.automatic.replay(po_id,{'p0':'Warm replacement'},permit),owner.automatic.last_report
            entry=PORepository(tmp_path).entries[po_id]
            assert entry['successes']==1 and len(entry['reuse_history'])==1
            assert owner.workflow.generator.calls==0
            assert len(server.rows[resource])==3
            serialized='\n'.join(p.read_text() for p in tmp_path.rglob('*') if p.is_file())
            assert 'Initial synthetic value' not in serialized
            assert 'Warm replacement' not in serialized and server.base not in serialized
            assert 'Authorization' not in serialized
        finally:driver.close()


@pytest.mark.parametrize('mode',['ack-only','duplicate','unreadable'])
def test_ack_and_ui_success_do_not_establish_business_result(tmp_path,monkeypatch,mode):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server(mode) as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            backend=ReferenceBackend();owner.workflow.generator=WorkflowGenerator(backend)
            navigate(driver,server,'widgets');act(driver,'Expected value')
            assert server.posts==1
            assert owner.automatic.last_report['generated_ids']==[]
            assert not backend.inputs and not owner.repository.entries
        finally:driver.close()


def test_no_observed_baseline_no_guessing_and_secret_guard(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            backend=ReferenceBackend();owner.workflow.generator=WorkflowGenerator(backend)
            navigate(driver,server,'widgets')
            owner.automatic.network.drain()
            owner.automatic.network.reads.clear()
            act(driver,'No baseline')
            assert not owner.repository.entries and not backend.inputs
            assert server.reads==1 # no invented read URL, only the browser's original GET
            navigate(driver,server,'widgets')
            driver.page.locator('input').evaluate('(e)=>{e.type="password";e.name="password"}')
            driver.execute(ActionCommand('private','click',{'selector':'#open'}))
            driver.execute(ActionCommand('private','fill',{'selector':'input','value':'do-not-record-this-password'}))
            assert 'do-not-record-this-password' not in '\n'.join(p.read_text() for p in tmp_path.rglob('*') if p.is_file())
            assert not backend.inputs
        finally:driver.close()


def test_safe_read_policy():
    base='https://local.test/view'
    assert safe_url(base,'/api/widgets')=='https://local.test/api/widgets'
    assert safe_url(base,'/api/widgets?subscribe=true')=='https://local.test/api/widgets?subscribe=true'
    assert safe_url(base,'/api/widgets?subscribe=true&token=private') is None
    for url in ('https://other.test/api/widgets','/api/widgets?token=private','/api/users/me','/api/reset','/api/import-getting-started'):
        assert safe_url(base,url) is None


def test_existing_fill_many_and_submit_subgoals_share_observed_form(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'widgets')
            driver.page.evaluate('''()=>{
                const unrelated=document.createElement('form');unrelated.id='unrelated';unrelated.innerHTML='<button>Search</button>';document.body.append(unrelated);
                const input=document.createElement('input');input.name='description';input.setAttribute('aria-label','Description');document.querySelector('form').prepend(input);
                window.create=async()=>{await fetch('/api/widgets',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:document.querySelector('[name=name]').value,description:document.querySelector('[name=description]').value})});document.querySelector('#status').textContent='done';};
            }''')
            assert driver.execute(ActionCommand('open_form','click',{'selector':'#open'})).success
            assert driver.execute(ActionCommand('fill_form','fill_many',{'pairs':[
                {'selector':'[name=name]','value':'Batch name'},
                {'selector':'[name=description]','value':'Batch description'}]})).success
            assert driver.execute(ActionCommand('submit_form','click',{'selector':'form:not(#unrelated) button'})).success
            driver.page.wait_for_function("document.querySelector('#status').textContent==='done'")
            owner.automatic.flush()
            assert owner.automatic.last_report['status']=='generated',owner.automatic.last_report
            po=next(iter(owner.repository.entries.values()))['definition']
            assert [a['action'] for a in po['source_index']['actions']]==['click','fill','fill','click']
            assert len(po['parameters'])==2 and server.posts==1
        finally:driver.close()


def test_socketio_ack_correlation_and_embedded_parent_collection():
    class Events:
        def __init__(self):self.callbacks={}
        def on(self,event,callback):self.callbacks[event]=callback
        def remove_listener(self,event,callback):self.callbacks.pop(event,None)
    page=Events();page.url='http://fixture.test/boards/7';page.main_frame=object()
    network=ObservedNetwork(page);ws=Events();ws.url='ws://fixture.test/socket.io/';network.websocket(ws)
    ws.callbacks['framesent']('420'+json.dumps(['get',{'url':'/api/boards/7?subscribe=true','headers':{'Authorization':'private-header'}}]))
    ws.callbacks['framereceived']('430'+json.dumps([{'statusCode':200,'body':{'included':{'labels':[],'resources':[]}}}]))
    baseline=network.snapshot();assert len(baseline)==2
    ws.callbacks['framesent']('421'+json.dumps(['post',{'url':'/api/boards/7/resources','data':{'name':'Expected'}}]))
    # An unrelated ack does not count as mutation evidence.
    ws.callbacks['framereceived']('439'+json.dumps([{'statusCode':200,'body':{'item':{'id':'new','name':'Expected'}}}]))
    assert network.sequence==0
    ws.callbacks['framereceived']('431'+json.dumps([{'statusCode':200,'body':{'item':{'id':'new','name':'Expected','boardId':'7'}}}]))
    called=[]
    def fresh(read):
        called.append(read.collection)
        return [{'id':'new','name':'Expected','boardId':'7'}] if read.collection=='resources' else []
    network.fresh=fresh
    proof,reason=network.creation(baseline,0,{'p0':'Expected'})
    assert proof and reason=='independent-readback-passed'
    assert proof['fact']=='resources_created' and called==['resources']
    assert proof['receipt']['transport']=='socket.io'
    assert 'private-header' not in json.dumps(proof['receipt'])
    replacement=ObservedNetwork(page)
    assert not network.reads and not network.pending
    assert page._po_observed_network is replacement


def test_incomplete_independent_record_cannot_prove_submitted_fields():
    class Page:
        url='http://fixture.test/'
        main_frame=None
        def on(self,*args):pass
    network=ObservedNetwork(Page())
    network.observe('GET','/api/resources',None,{'items':[]},200)
    baseline=network.snapshot()
    network.observe('POST','/api/resources',{'name':'Expected','permission':'admin'},
        {'item':{'id':'new','name':'Expected','permission':'admin'}},201)
    network.fresh=lambda read:[{'id':'new','name':'Expected'}]
    proof,reason=network.creation(baseline,0,{'p0':'Expected'})
    assert proof is None and reason=='missing-or-ambiguous-readback'


def test_linear_flow_without_form_or_open_step(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'notes')
            driver.page.evaluate('''()=>{
              const form=document.querySelector('form');form.replaceWith(...form.childNodes);
              document.querySelector('#open').remove();document.querySelector('button').onclick=()=>create();
            }''')
            assert driver.page.locator('form').count()==0
            assert driver.execute(ActionCommand('linear','fill',{'selector':'input','value':'Without form'})).success
            assert driver.execute(ActionCommand('linear','click',{'selector':'button'})).success
            driver.page.wait_for_function("document.querySelector('#status').textContent==='done'")
            owner.automatic.flush()
            assert owner.automatic.last_report['status']=='generated',owner.automatic.last_report
            po=next(iter(owner.repository.entries.values()))['definition']
            assert [a['action'] for a in po['source_index']['actions']]==['fill','click']
        finally:driver.close()


def test_repeated_uncertain_readback_has_bounded_probe_budget(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server('ack-only') as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'widgets');act(driver,'No persistence')
            for _ in range(10):owner.automatic.flush()
            assert server.reads<=5 # browser GET + refreshed pre-action baseline + at most three result probes
            assert owner.automatic.last_report['reason']=='readback-attempt-limit'
            assert server.posts==1 and not owner.repository.entries
        finally:driver.close()


def test_string_input_cannot_be_verified_as_json_null():
    class Page:
        url='http://fixture.test/'
        main_frame=None
        def on(self,*args):pass
    network=ObservedNetwork(Page())
    network.observe('GET','/api/resources',None,{'items':[]},200)
    baseline=network.snapshot()
    network.observe('POST','/api/resources',{'name':None},{'item':{'id':'new','name':None}},201)
    network.fresh=lambda read:[{'id':'new','name':None}]
    proof,reason=network.creation(baseline,0,{'p0':'None'})
    assert proof is None and reason=='uncorrelated-parameters'


def test_production_task_scheduler_needs_no_binding_or_result_adapter(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from agent_framework import TaskGraph,ResourcePool,TaskOrchestrator,PlanningStatus
    from strategies.workflow_tasks import submit_workflow_goal,execute_pending_workflow_goal
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            graph=TaskGraph();runtime=SimpleNamespace(browser=driver,planning_tree=graph,orchestrator=TaskOrchestrator(graph,ResourcePool()))
            ctx=SimpleNamespace(runtime=runtime)
            navigate(driver,server,'widgets')
            node=submit_workflow_goal(runtime,goal='Observe unknown resource',explore=lambda:act(driver,'First'),
                parameters=lambda:{},aut=server.base)
            assert execute_pending_workflow_goal(ctx)
            assert node.status==PlanningStatus.SUCCESS
            po_id=owner.automatic.last_report['generated_ids'][0]
            permit=ReplayPermit(digest(server.base),isolated=True)
            navigate(driver,server,'widgets')
            assert owner.automatic.replay(po_id,{'p0':'Controlled'},permit)
            name=owner.repository.entries[po_id]['definition']['name']
            navigate(driver,server,'widgets')
            def forbidden():raise AssertionError('A matched replay must not rerun exploration')
            node=submit_workflow_goal(runtime,goal='Reuse observed resource',name=name,permit=permit,
                explore=forbidden,parameters=lambda:{'p0':'Warm'},aut=server.base)
            assert execute_pending_workflow_goal(ctx)
            assert node.status==PlanningStatus.SUCCESS
            assert owner.repository.entries[po_id]['successes']==1 and server.posts==3
        finally:driver.close()


def test_new_observed_binding_requires_controlled_revalidation(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'widgets');act(driver,'First')
            po_id=owner.automatic.last_report['generated_ids'][0]
            name=owner.repository.entries[po_id]['definition']['name']
            navigate(driver,server,'widgets')
            assert owner.automatic.replay(po_id,{'p0':'Controlled'},ReplayPermit(digest(server.base),isolated=True))
            assert owner.repository.match_workflow(name,aut=server.base)
            navigate(driver,server,'widgets')
            driver.page.locator('#open').evaluate('(e)=>e.className="new-observed-button"')
            act(driver,'Changed binding')
            assert owner.automatic.last_report['generated_ids']==[po_id]
            entry=owner.repository.entries[po_id]
            assert entry['definition']['lifecycle']['status']=='validated'
            assert not owner.repository.match_workflow(name,aut=server.base)
            assert len(entry['binding_revalidations'])==1 and len(entry['generation_history'])==2
        finally:driver.close()


def test_automatic_capture_respects_generation_disabled(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,False,True,str(tmp_path),'llm'));driver.page_objects=owner
            backend=ReferenceBackend();owner.workflow.generator=WorkflowGenerator(backend)
            navigate(driver,server,'widgets');act(driver,'Observed only')
            assert owner.automatic.last_report['status']=='generation-disabled'
            assert owner.automatic.last_report['receipt']['fresh_read']
            assert not owner.repository.entries and not backend.inputs
        finally:driver.close()


def test_legacy_rule_reuse_remains_valid_with_automatic_capture(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    driver=PlaywrightDriver(headless=True,timeout_ms=1000)
    try:
        driver._wait_networkidle=lambda *a,**k:None
        original=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'rules'));driver.page_objects=original
        driver.page.set_content('''<fieldset><input><div id="result"></div></fieldset>
        <script>document.querySelector('input').onkeydown=e=>{if(e.key==='Enter')document.querySelector('#result').textContent=e.target.value}</script>''')
        assert driver.execute(ActionCommand('legacy','fill',{'selector':'input','value':'First'})).success
        assert driver.execute(ActionCommand('legacy','press',{'selector':'input','key':'Enter'})).success
        assert len(original.repository.entries)==1 and original.automatic is None
        owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
        assert owner.automatic is not None
        assert owner.try_reuse('input','Replacement','legacy')
        assert next(iter(owner.repository.entries.values()))['successes']==1
    finally:driver.close()


def test_cross_origin_socket_cannot_supply_local_read_headers():
    class Events:
        def __init__(self):self.callbacks={}
        def on(self,event,callback):self.callbacks[event]=callback
    page=Events();page.url='https://local.test/';page.main_frame=None
    network=ObservedNetwork(page)
    foreign=Events();foreign.url='wss://other.test/socket.io/'
    network.websocket(foreign)
    assert foreign.callbacks=={} and network.pending=={} and network.reads=={}


def test_mixed_strategy_apis_and_javascript_keep_complete_source(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            backend=ReferenceBackend();owner.workflow.generator=WorkflowGenerator(backend)
            navigate(driver,server,'widgets')
            driver.page.get_by_role('button',name='Open').click()
            driver.page.evaluate("() => {document.querySelector('input').value='Journal private value'}")
            driver.page.query_selector('form button').click()
            driver.page.wait_for_function("document.querySelector('#status').textContent==='done'")
            owner.automatic.flush()
            assert owner.automatic.last_report['status']=='generated',owner.automatic.last_report
            po=next(iter(owner.repository.entries.values()))['definition']
            assert [a['action'] for a in po['source_index']['actions']]==['click','fill','click']
            assert server.posts==1
            assert 'Journal private value' not in '\n'.join(p.read_text() for p in tmp_path.rglob('*') if p.is_file())
            assert 'Journal private value' not in backend.inputs[0][1]
        finally:driver.close()


def test_normal_planned_commands_validate_then_reuse_without_extra_writes(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        monkeypatch.setenv('PO_AUTO_REPLAY_ORIGIN',server.base)
        monkeypatch.setenv('PO_AUTO_REPLAY_ISOLATED','1')
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            backend=ReferenceBackend();owner.workflow.generator=WorkflowGenerator(backend)
            for value in ('Discovered','Validated','Reused'):
                navigate(driver,server,'widgets')
                # These are ordinary strategy calls; no PO name, replay call,
                # alias, business success fact or independent reader is supplied.
                driver.page.get_by_role('button',name='Open').click()
                assert driver.execute(ActionCommand('fill_form','fill',{'selector':'input','value':value})).success
                driver.page.query_selector('form button').click()
                driver.page.wait_for_function("document.querySelector('#status').textContent==='done'")
                owner.automatic.flush()
            entry=next(iter(owner.repository.entries.values()))
            assert entry['definition']['lifecycle']['status']=='replay-verified'
            assert entry['successes']==1 and len(backend.inputs)==1
            assert owner.automatic.last_report['selection']=='ordinary-planner-observed-prefix'
            assert server.posts==3 and [r['name'] for r in server.rows['widgets']]==['Discovered','Validated','Reused']
        finally:driver.close()


def test_uncertain_planned_replay_is_not_retried_by_original_click(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        monkeypatch.setenv('PO_AUTO_REPLAY_ORIGIN',server.base)
        monkeypatch.setenv('PO_AUTO_REPLAY_ISOLATED','1')
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'widgets');act(driver,'Discovery')
            server.mode='ack-only'
            navigate(driver,server,'widgets')
            driver.execute(ActionCommand('normal-task','click',{'selector':'#open'}))
            driver.execute(ActionCommand('normal-task','fill',{'selector':'input','value':'Uncertain'}))
            result=driver.execute(ActionCommand('normal-task','click',{'selector':'form button'}))
            assert not result.success
            assert server.posts==2 and len(server.rows['widgets'])==1
            assert next(iter(owner.repository.entries.values()))['successes']==0
        finally:driver.close()


def test_production_planner_selects_only_current_observed_learned_entry(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from agent_framework import TaskGraph,ResourcePool,TaskOrchestrator,PlanningStatus
    from strategies.workflow_tasks import execute_observed_workflow_opportunity
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        monkeypatch.setenv('PO_AUTO_REPLAY_ORIGIN',server.base)
        monkeypatch.setenv('PO_AUTO_REPLAY_ISOLATED','1')
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            backend=ReferenceBackend();owner.workflow.generator=WorkflowGenerator(backend)
            graph=TaskGraph();runtime=SimpleNamespace(browser=driver,planning_tree=graph,orchestrator=TaskOrchestrator(graph,ResourcePool()))
            ctx=SimpleNamespace(runtime=runtime)
            navigate(driver,server,'widgets')
            assert execute_observed_workflow_opportunity(ctx) is None
            act(driver,'Discovered')
            for _ in range(2):
                navigate(driver,server,'widgets')
                assert execute_observed_workflow_opportunity(ctx)
                assert ctx._workflow_last_result['selection']=='planner-visible-learned-workflow'
            navigate(driver,server,'widgets')
            assert execute_observed_workflow_opportunity(ctx) is None
            assert len(backend.inputs)==1 and server.posts==3
            assert next(iter(owner.repository.entries.values()))['successes']==1
            assert all(n.status==PlanningStatus.SUCCESS for n in graph.iter_nodes())
        finally:driver.close()


def test_spa_navigation_keeps_observed_reads_but_refreshes_baseline(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'widgets')
            owner.automatic.network.drain()
            driver.page.evaluate("() => history.pushState({},'', '/cached-view')")
            assert owner.automatic.network.reads
            driver.page.locator('#open').click()
            driver.page.eval_on_selector('input',"e=>e.value='SPA value'")
            driver.page.locator('input').focus()
            driver.page.keyboard.press('Enter')
            driver.page.wait_for_function("document.querySelector('#status').textContent==='done'")
            owner.automatic.flush()
            assert owner.automatic.last_report['status']=='generated',owner.automatic.last_report
            po=next(iter(owner.repository.entries.values()))['definition']
            assert [a['action'] for a in po['source_index']['actions']]==['click','fill','press']
            assert server.posts==1
        finally:driver.close()


def test_cached_old_collection_cannot_make_existing_record_look_new(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server('ack-only') as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            backend=ReferenceBackend();owner.workflow.generator=WorkflowGenerator(backend)
            navigate(driver,server,'widgets')
            owner.automatic.network.drain()
            # The cached browser GET is stale. A POST acknowledging an existing
            # row must not qualify as creation, even if its contents match.
            server.rows['widgets'].append({'id':'1','name':'Already exists'})
            act(driver,'Already exists')
            assert not backend.inputs and not owner.repository.entries
            assert server.posts==1 and len(server.rows['widgets'])==1
        finally:driver.close()


def test_opening_form_with_same_origin_navigation_retains_entry_action(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'widgets')
            driver.page.evaluate("()=>document.querySelector('#open').onclick=()=>{history.pushState({},'', '/modal-route');document.querySelector('form').hidden=false}")
            act(driver,'Navigated modal')
            po=next(iter(owner.repository.entries.values()))['definition']
            assert [a['action'] for a in po['source_index']['actions']]==['click','fill','click']
            assert server.posts==1
        finally:driver.close()


def test_async_popup_mount_keeps_opening_action_before_waiting_fill(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'widgets')
            driver.page.evaluate("()=>document.querySelector('#open').onclick=()=>{history.pushState({},'', '/async-modal');setTimeout(()=>document.querySelector('form').hidden=false,150)}")
            act(driver,'Delayed popup')
            po=next(iter(owner.repository.entries.values()))['definition']
            assert [a['action'] for a in po['source_index']['actions']]==['click','fill','click']
        finally:driver.close()


def test_page_api_first_match_is_observed_without_weakening_locator_strictness(tmp_path,monkeypatch):
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED','1')
    with Server() as server:
        driver=PlaywrightDriver(headless=True,timeout_ms=1000)
        try:
            driver._wait_networkidle=lambda *a,**k:None
            owner=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path),'llm'));driver.page_objects=owner
            owner.workflow.generator=WorkflowGenerator(ReferenceBackend())
            navigate(driver,server,'widgets')
            driver.page.evaluate("()=>{const b=document.querySelector('#open').cloneNode(true);b.id='other';b.className='distinct-second-control';document.body.append(b)}")
            # Page.click selects the first match, while Locator.click is strict.
            driver.page.click('button:has-text("Open")')
            driver.page.fill('input','First match')
            driver.page.click('form button')
            driver.page.wait_for_function("document.querySelector('#status').textContent==='done'")
            owner.automatic.flush()
            po=next(iter(owner.repository.entries.values()))['definition']
            assert [a['action'] for a in po['source_index']['actions']]==['click','fill','click']
            with pytest.raises(Exception): driver.page.locator('button:has-text("Open")').click()
            assert owner.automatic.pending is None
            assert server.posts==1
        finally:driver.close()


def test_observed_exploration_completes_local_form_without_task_hints(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from strategies.observed_exploration import explore_observed_controls
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED', '1')
    with Server() as server:
        monkeypatch.setenv('PO_AUTO_REPLAY_ORIGIN', server.base)
        monkeypatch.setenv('PO_AUTO_REPLAY_ISOLATED', '1')
        driver = PlaywrightDriver(headless=True, timeout_ms=1000)
        try:
            owner = PageObjectRuntime(driver, POConfig(True, True, True, str(tmp_path), 'llm'))
            driver.page_objects = owner
            owner.workflow.generator = WorkflowGenerator(ReferenceBackend())
            navigate(driver, server, 'notes')
            ctx = SimpleNamespace(runtime=SimpleNamespace(browser=driver))
            # The browser actually reveals the local form; the policy receives
            # no workflow name, selector or expected resource.
            driver.page.locator('#open').click()
            assert explore_observed_controls(ctx) is True
            assert server.posts == 1
            assert owner.repository.entries
            explore_observed_controls(ctx)
            assert server.posts == 1
        finally:
            driver.close()


def test_observed_entry_budget_and_write_permission(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from strategies.observed_exploration import explore_observed_controls
    monkeypatch.setenv('PO_AUTO_WORKFLOW_ENABLED', '1')
    with Server() as server:
        driver = PlaywrightDriver(headless=True, timeout_ms=1000)
        try:
            owner = PageObjectRuntime(driver, POConfig(True, True, True, str(tmp_path), 'llm'))
            driver.page_objects = owner
            owner.workflow.generator = WorkflowGenerator(ReferenceBackend())
            navigate(driver, server, 'widgets')
            driver.page.locator('#open').evaluate("e=>e.textContent='New item'")
            ctx = SimpleNamespace(runtime=SimpleNamespace(browser=driver))
            monkeypatch.setenv('PO_AUTO_REPLAY_ORIGIN', server.base)
            monkeypatch.delenv('PO_AUTO_REPLAY_ISOLATED', raising=False)
            monkeypatch.delenv('PO_AUTO_REPLAY_AUTHORIZED', raising=False)
            assert explore_observed_controls(ctx) is None
            assert not driver.page.locator('form').is_visible()
            monkeypatch.setenv('PO_AUTO_REPLAY_ISOLATED', '1')
            assert explore_observed_controls(ctx) is True
            assert driver.page.locator('form').is_visible()
            assert explore_observed_controls(ctx) is True
            assert server.posts == 1
            assert explore_observed_controls(ctx) is None
            assert server.posts == 1
        finally:
            driver.close()
