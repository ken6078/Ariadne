"""Regression guards for method isolation and independent functional scoring."""
from types import SimpleNamespace
import pytest
from core.component_memory import ComponentInteractionMemory,build_component_signature
from experiments.abc_harness.protocol import evaluate,task,METHODS


def signature():return build_component_signature(field_type='text',semantic_role='UNKNOWN',label_text='Title')


def test_disabled_memory_has_no_reads_writes_or_transfer(monkeypatch):
    monkeypatch.setenv('COMPONENT_MEMORY_ENABLED','0')
    memory=ComponentInteractionMemory()
    memory.remember_success(signature(),'native_fill')
    assert memory.suggest(signature()) is None
    assert memory.export_entries()==[]
    with pytest.raises(ValueError):memory.import_entries([{}])


def test_memory_round_trip_transfers_actual_steps_not_live_object(monkeypatch):
    monkeypatch.setenv('COMPONENT_MEMORY_ENABLED','1')
    cold=ComponentInteractionMemory();steps=[dict(op='type',sel='{anchor}',val='{value}')]
    cold.remember_success(signature(),'step_plan',steps=steps,source='exploration')
    warm=ComponentInteractionMemory();warm.import_entries(cold.export_entries())
    assert warm.suggest(signature()).steps==steps
    assert warm._entries is not cold._entries


@pytest.mark.parametrize('mutation',['valid','duplicate','old-id','wrong-parent','wrong-name','api-disagree','api-error'])
def test_oracle_rejects_api_success_without_matching_new_sql_state(monkeypatch,mutation):
    spec=task('list','http://example.test','/boards/7','Unseen','warm')
    initial={'list':[dict(id='1',name='existing',board_id='7')]}
    row=dict(id='2',name='Unseen',board_id='7')
    api=dict(id='2',name='Unseen',boardId='7')
    if mutation=='old-id':row['id']=api['id']='1'
    if mutation=='wrong-parent':row['board_id']=api['boardId']='8'
    if mutation=='wrong-name':row['name']='Other'
    if mutation=='api-disagree':api['id']='3'
    final={'list':[row]+([dict(row,id='4')] if mutation=='duplicate' else [])}
    def request(*args,**kwargs):
        if mutation=='api-error':raise RuntimeError('readback unavailable')
        return dict(included=dict(lists=[api]))
    monkeypatch.setattr('experiments.abc_harness.protocol.request',request)
    assert evaluate(SimpleNamespace(base='http://example.test'),'list',spec,initial,final,'token')['completed']==(mutation=='valid')


@pytest.mark.parametrize('group',['A','B'])
@pytest.mark.parametrize('commit',[True,False])
@pytest.mark.parametrize('late_observation_error',[True,False])
def test_persistent_open_task_without_po_runtime(tmp_path,monkeypatch,group,commit,late_observation_error):
    from agent_framework import TaskGraph,ResourcePool,TaskOrchestrator
    from infrastructure.browser_drivers import PlaywrightDriver
    from core.page_objects import PageObjectRuntime
    import strategies.form_tasks as tasks
    for key,value in METHODS[group].items():monkeypatch.setenv(key,value)
    monkeypatch.setenv('FORM_EXPERIMENT_GROUP',group)
    monkeypatch.setattr(PageObjectRuntime,'__init__',lambda *a,**k:pytest.fail('baseline constructed PO runtime'))
    driver=PlaywrightDriver(headless=True,timeout_ms=1000)
    assert driver.page_objects is None
    driver.start()
    html='''<button onclick="document.querySelector('form').hidden=false">Add List</button>
    <form hidden onsubmit="event.preventDefault();COMMIT;this.reset()">
    <input name="name" placeholder="Name"><button type="submit">Add list</button></form>'''.replace('COMMIT',"window.created=this.name.value" if commit else 'window.created=null')
    driver.page.route('http://task.test/**',lambda route:route.fulfill(content_type='text/html',body=html))
    graph=TaskGraph();pool=ResourcePool()
    runtime=SimpleNamespace(browser=driver,planning_tree=graph,orchestrator=TaskOrchestrator(planning_tree=graph,resource_pool=pool))
    ctx=SimpleNamespace(runtime=runtime,_loop_ctx=SimpleNamespace(component_memory=ComponentInteractionMemory()))
    monkeypatch.setattr('core.agent_logic.observe_and_fingerprint',lambda *args:None)
    def capture(page):
        if late_observation_error and page.evaluate('()=>!!window.created'):
            raise RuntimeError('Observation failed after commit')
        return {}
    monkeypatch.setattr(tasks,'capture_structured_observer_snapshot',capture)
    class Oracle:
        def __init__(self,driver,*args):self.evidence=[]
        def __call__(self):
            verified=driver.page.evaluate("()=>window.created==='Unseen'")
            self.evidence.append(dict(verified=verified))
            return 'verified' if verified else 'uncertain'
    monkeypatch.setattr(tasks,'TimerPersistence',Oracle)
    try:
        tasks.submit_form_goal(runtime,goal='Create',start_url='http://task.test/board/7',opener='Add List',data={'Name':'Unseen'},submit_label='Add list')
        assert tasks.execute_pending_form_goal(ctx) is commit
        assert driver.page.locator('form').is_visible()
        assert ctx._form_last_result['completed'] is commit
        if group=='B' and commit:
            assert ctx._loop_ctx.component_memory.export_entries()
            # A new browser is covered by AUT smoke; here verify that the real
            # executor consumes a transferred step plan on another task instance.
            artifact=ctx._loop_ctx.component_memory.export_entries()
            ctx._loop_ctx.component_memory=ComponentInteractionMemory()
            ctx._loop_ctx.component_memory.import_entries(artifact)
            tasks.submit_form_goal(runtime,goal='Create unseen again',start_url='http://task.test/board/8',opener='Add List',data={'Name':'Unseen'},submit_label='Add list')
            assert tasks.execute_pending_form_goal(ctx)
            assert ctx._form_last_result['provenance']['step_reuse_hits']==1
    finally:driver.close()


@pytest.mark.parametrize('extra',[{'step_errors':['type: timeout']},{'has_api_failure':True}])
def test_step_errors_are_not_successful_reuse(extra):
    from agent_framework import ActionResult
    from core.task_forms import dispatch
    cleanup=SimpleNamespace(evaluate_all=lambda *args:None)
    driver=SimpleNamespace(page=SimpleNamespace(locator=lambda *args:cleanup),
        execute=lambda command:ActionResult(success=True,observation='step_plan',extra=extra))
    target=SimpleNamespace(evaluate=lambda *args:None)
    with pytest.raises(RuntimeError,match='Task action failed'):
        dispatch(driver,'warm','interaction_steps',target,'Unseen',steps=[dict(op='type',val='{value}')])


def test_materialized_configurations_match_executable_protocol():
    import json
    from pathlib import Path
    from experiments.abc_harness.protocol import COMMON
    for group,flags in METHODS.items():
        config=json.loads((Path('experiments/abc_harness/configurations')/(group+'.json')).read_text())
        assert config==dict(COMMON,**flags,FORM_EXPERIMENT_GROUP=group)


def test_ambiguous_add_board_opener_is_preserved_as_a_failure(monkeypatch):
    from core.task_forms import button
    from infrastructure.browser_drivers import PlaywrightDriver
    for key,value in METHODS['A'].items():monkeypatch.setenv(key,value)
    driver=PlaywrightDriver(headless=True,timeout_ms=1000)
    try:
        driver.start()
        driver.page.set_content('<aside><button>Add Board</button></aside><main><button>Add Board</button></main>')
        with pytest.raises(ValueError,match='Missing or ambiguous task button: Add Board'):
            button(driver.page,'Add Board',False)
    finally:driver.close()


@pytest.mark.parametrize('group', ['A', 'B', 'C'])
def test_smoke_isolation_gate_checks_every_method(group):
    from experiments.abc_harness.run import isolation_failures
    runtime=dict(active=group=='C', constructions=['PageObjectRuntime'] if group=='C' else [], memory_enabled=group=='B')
    row=dict(group=group,runtime=runtime)
    assert isolation_failures(row)==[]
    runtime['memory_enabled']=not runtime['memory_enabled']
    assert 'memory isolation failed' in isolation_failures(row)


def test_oracle_rejects_an_extra_unrequested_creation(monkeypatch):
    spec=task('list','http://example.test','/boards/7','Unseen','warm')
    monkeypatch.setattr('experiments.abc_harness.protocol.request',lambda *a,**k:dict(included=dict(lists=[dict(id='2',name='Unseen',boardId='7')])))
    result=evaluate(SimpleNamespace(base='http://example.test'),'list',spec,{'list':[]},
                    {'list':[dict(id='2',name='Unseen',board_id='7'),dict(id='3',name='Unrequested',board_id='7')]},'token')
    assert not result['completed']
    assert result['unexpected_new_resources']
