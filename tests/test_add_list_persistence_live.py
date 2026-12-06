"""Opt-in real AUT/API/PostgreSQL preflight, run before full smoke collection.

ABC_LIVE_OUTPUT must name a new directory. Only disposable fixtures are touched.
"""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments.abc_harness.protocol import COMMON, METHODS, evaluate, task
from experiments.abc_harness.run import dump, save_snapshot
from experiments.application_exploration.run import full_state
from experiments.po_reuse.evaluate import Environment, request, write


@pytest.fixture(scope='module')
def fixture():
    destination = os.environ.get('ABC_LIVE_OUTPUT')
    if not destination:
        pytest.skip('Set ABC_LIVE_OUTPUT to run disposable AUT persistence preflight')
    root = Path(destination).resolve()
    root.mkdir(parents=True, exist_ok=False)
    env = Environment('docker', 3410, 'abc-list-preflight-' + root.name.lower().replace('_', '-'))
    try:
        env.setup()
        seeded = env.seed()
        snapshot = dump(env)
        save_snapshot(root / 'database.sql.gz', snapshot)
        yield env, root, seeded, snapshot
    finally:
        env.close()


@pytest.mark.parametrize('group', ['A', 'B', 'C'])
@pytest.mark.parametrize('persist', [True, False], ids=['persisted', 'backend-rejected'])
def test_real_persistent_open_completion(fixture, monkeypatch, group, persist):
    from agent_framework import TaskGraph, ResourcePool, TaskOrchestrator
    from core.component_memory import ComponentInteractionMemory
    from core.task_forms import forms
    from infrastructure.browser_drivers import PlaywrightDriver
    import strategies.form_tasks as tasks

    env, root, seeded, snapshot = fixture
    out = root / group / ('persisted' if persist else 'backend-rejected')
    out.mkdir(parents=True)
    env.reset(snapshot)
    if not persist:
        # Reject at PostgreSQL, covering both HTTP and websocket submissions.
        env.sql("""CREATE OR REPLACE FUNCTION preflight_reject_list() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN RAISE EXCEPTION 'preflight persistence rejected'; END; $$;
          CREATE TRIGGER preflight_reject_list BEFORE INSERT ON list
          FOR EACH ROW EXECUTE FUNCTION preflight_reject_list(); SELECT '{}'::json""")
    for key, value in dict(COMMON, **METHODS[group], FORM_EXPERIMENT_GROUP=group,
                           PO_DIRECTORY=str(out / 'po'), AUT_ROOT_URL=env.base + '/').items():
        monkeypatch.setenv(key, value)
    spec = task('list', env.base, '/boards/' + str(seeded['boards'][0]), 'Preflight ' + group, 'cold')
    write(out / 'task-spec.json', spec)
    initial = full_state(env)
    token = request(env.base + '/api/access-tokens',
                    {'emailOrUsername': 'po-evaluation@selab.test', 'password': 'Evaluation!234'})['item']
    driver = PlaywrightDriver(headless=True, timeout_ms=2500)
    driver.start()
    context = driver.page.context
    context.add_cookies([dict(name='accessToken', value=token, url=env.base, sameSite='Strict'),
                         dict(name='accessTokenVersion', value='1', url=env.base)])
    context.tracing.start(screenshots=True, snapshots=True, sources=True)
    responses = []
    def socket(ws):
        ws.on('framereceived', lambda payload: responses.append(payload))
    driver.page.on('websocket', socket)
    graph = TaskGraph()
    runtime = SimpleNamespace(browser=driver, planning_tree=graph,
                              orchestrator=TaskOrchestrator(planning_tree=graph, resource_pool=ResourcePool()))
    ctx = SimpleNamespace(runtime=runtime, _loop_ctx=SimpleNamespace(component_memory=ComponentInteractionMemory()))
    # The full main.run path is exercised separately by smoke. This focused test
    # isolates the existing task adapter with real driver and persistence oracles.
    monkeypatch.setattr('core.agent_logic.observe_and_fingerprint', lambda *args: None)
    # Exercise the same terminal capture and shared gate on successes and real
    # PostgreSQL rejections; successful click return values cannot override SQL.
    from experiments.abc_harness.boundary import TerminalCapture, evaluate_boundary
    from experiments.application_exploration.worker import SNAPSHOT
    from core.form_objects import probe
    from playwright.sync_api import Page
    import json
    snapshots=[]; events=[]
    def capture(reason, boundary=None):
        snap=driver.page.evaluate(SNAPSHOT)
        snap.update(id=len(snapshots),reason=reason,po_form=probe(driver.page))
        if boundary is not None:
            snap['task_boundary']=dict(boundary,snapshot_id=snap['id'],page_url=snap['url'])
            with (out/'task-boundaries.jsonl').open('a') as stream:stream.write(json.dumps(snap)+'\n')
        snapshots.append(snap)
        return snap['id']
    terminal=TerminalCapture(out,group,capture)
    notify=runtime.orchestrator.notify_node_status_changed
    def notification(node):
        terminal.record(node)
        return notify(node)
    monkeypatch.setattr(runtime.orchestrator,'notify_node_status_changed',notification)
    click=Page.click
    def clicked(page,selector,*args,**kwargs):
        element=page.locator(selector).evaluate("e=>({name:e.innerText.trim(),type:e.type,form_id:e.closest('form')?.__poFormId})")
        result=click(page,selector,*args,**kwargs)
        events.append(dict(kind='assessment_browser_action',success=True,source_goal=spec['goal'],api='Page.click',
                           after=capture('after_browser_action'),element=element))
        return result
    monkeypatch.setattr(Page,'click',clicked)
    try:
        driver.page.goto(spec['start_url'])
        driver.page.get_by_role('button', name='Add list', exact=True).wait_for()
        (out / 'dom.html').write_text(driver.page.content())
        (out / 'accessibility.txt').write_text(driver.page.locator('body').aria_snapshot())
        assert driver.page.get_by_role('button', name='Add List', exact=True).count() == 0
        tasks.submit_form_goal(runtime, **spec)
        completed = tasks.execute_pending_form_goal(ctx)
        final = full_state(env)
        oracle = evaluate(env, 'list', spec, initial, final, token)
        write(out / 'initial-full-state.json', initial)
        write(out / 'final-full-state.json', final)
        write(out / 'task.json', ctx._form_last_result)
        write(out / 'oracle.json', oracle)
        write(out / 'backend-rejections.json', dict(postgres_insert_rejection_enabled=not persist,
                                                    socket_responses=responses))
        opened = len(forms(driver.page)) == 1
        write(out / 'result.json', dict(completed=completed, expected=persist, persistent_open=opened,
                                       po_active=driver.page_objects is not None))
        boundary=evaluate_boundary(out,group,'list',spec,ctx._form_last_result,oracle,events)
        write(out/'boundary-evaluation.json',boundary)
        assert boundary['qualified'] is persist
        assert completed is persist
        assert ctx._form_last_result['completed'] is persist
        assert oracle['completed'] is persist
        assert opened
        assert (driver.page_objects is not None) is (group == 'C')
        if persist:
            assert len(oracle['all_new_sql_rows']) == 1
            assert not oracle['duplicates']
        else:
            assert any('"statusCode":500' in str(response) for response in responses)
            trigger = env.sql("SELECT json_build_object('enabled', EXISTS(SELECT 1 FROM pg_trigger WHERE tgname='preflight_reject_list' AND tgenabled='O'))")
            write(out / 'postgres-rejection-trigger.json', trigger)
            assert trigger['enabled']
            assert initial['list'] == final['list']
            assert not oracle['all_new_sql_rows']
    finally:
        context.tracing.stop(path=str(out / 'browser-trace.zip'))
        driver.close()
