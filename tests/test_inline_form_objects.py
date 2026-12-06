"""Generic inline contracts. Browser fixtures are regressions, not AUT trials."""
import copy
import json
from pathlib import Path
import pytest
from core.form_objects import FormGenerator, probe, button, field
from core.page_objects import POConfig, PageObjectRuntime, POGenerator, TraceAnalyzer, validate_po
from infrastructure.browser_drivers import PlaywrightDriver


@pytest.fixture
def observations():
    source=json.loads((Path(__file__).parent/'fixtures/creation_exploration_trace.json').read_text())
    actions=copy.deepcopy(source['actions'])
    opened=copy.deepcopy(actions[0]['after'])
    opened['root_role']=''
    for a in actions:
        a.pop('binding',None);a.pop('parameters',None)
        a['page_before']=a['page_after']='same-context'
        a['page_url_before']=a['page_url_after']='http://forms.test/parent/7'
        for s in (a['before'],a['after']):
            if s.get('open'):s['root_role']=''
    actions[-1]['after']=opened
    actions[-1]['after']['input_reset']=True
    return actions


def analyze(obs,status='verified'):
    return TraceAnalyzer.analyze_observations(obs,lambda _:dict(status=status))


@pytest.mark.parametrize('enter',[False,True])
def test_inline_observation_preserves_order_ownership_and_parameters(observations,enter):
    if enter:
        observations[-1].update(action='press',key='Enter',actual_target=copy.deepcopy(observations[1]['actual_target']))
    traces=analyze(observations)
    assert len(traces)==1 and traces[0]['accepted']
    po=POGenerator.generate(traces[0]);validate_po(po)
    assert po['completion']==dict(form_state='open-reset',context_url='http://forms.test/parent/7')
    assert po['parameters']==['field_0']
    assert [s['action'] for s in po['steps']]==['click','fill','press' if enter else 'click']
    assert 'owned-form-open-reset' in po['postconditions']
    assert 'observed-page-context' in po['preconditions']
    assert po['features']['root_role']==''


@pytest.mark.parametrize('mutation',['no-reset','uncertain','failed','browser-failure','error','owner','task','unowned','cancel','context','ambiguous','missing-fill','missing-submit','application-failure'])
def test_inline_rejects_incomplete_ambiguous_or_unverified(observations,mutation):
    status='verified'
    if mutation=='no-reset':observations[-1]['after']['input_reset']=False
    elif mutation in {'uncertain','failed'}:status=mutation
    elif mutation=='browser-failure':observations[-1]['execution_success']=False
    elif mutation=='error':observations[-1]['after']['errors']=True
    elif mutation=='owner':observations[1]['after']['component_id']='other'
    elif mutation=='task':observations[1]['task_id']='other'
    elif mutation=='unowned':observations[-1]['actual_target']['form_id']='other'
    elif mutation=='cancel':observations[-1]['actual_target']['type']='button'
    elif mutation=='context':observations[-1]['page_url_after']='http://forms.test/parent/8'
    elif mutation=='ambiguous':observations[-1]['after']['ambiguous']=True
    elif mutation=='missing-fill':observations.pop(1)
    elif mutation=='missing-submit':observations.pop()
    elif mutation=='application-failure':observations[-1]['application_failure']=True
    traces=analyze(observations,status)
    assert not any(t['accepted'] for t in traces)
    assert not any(POGenerator.generate(t) for t in traces)


HTML='''<button onclick="document.querySelector('form').hidden=false">Reveal</button>
<form hidden onsubmit="event.preventDefault();document.querySelector('#created').textContent=this.title.value;this.reset()">
<input name="title" placeholder="Title"><button type="submit">Commit</button></form><p id="created"></p>'''


@pytest.fixture
def browser(tmp_path):
    d=PlaywrightDriver(headless=True,timeout_ms=1000)
    d._wait_networkidle=lambda *a,**k:None
    d.page_objects=PageObjectRuntime(d,POConfig(True,True,True,str(tmp_path)))
    d.page.route('http://forms.test/**',lambda r:r.fulfill(body=HTML,content_type='text/html'))
    d.page.goto('http://forms.test/parent/7')
    yield d
    d.close()


def learn(browser):
    f=browser.page_objects.form
    def operation():
        f.dispatch('cold','click',button(browser.page,'Reveal',False))
        f.dispatch('cold','fill',field(browser.page,'Title'),'Alpha')
        f.dispatch('cold','click',button(browser.page,'Commit'))
    t=f.operation('cold',operation,lambda:'verified',completion=dict(form_state='open-reset',context_url=browser.page.url))
    assert t['accepted']
    browser.page_objects.repository.save(FormGenerator.generate(t))
    browser.page.reload()
    return f


@pytest.mark.parametrize('status',['verified','uncertain','failed'])
def test_runtime_open_form_replay_and_no_blind_retry(browser,status):
    form=learn(browser)
    def fallback():raise AssertionError('A submitted operation must not be retried')
    completed=form.submit({'Title':'Beta'},'warm',fallback,lambda:status,identity=dict(opener='Reveal',submit='Commit'))
    assert completed==(status=='verified')
    assert form.last_outcome['replayed']==(status=='verified')
    assert form.last_outcome['fallback'] is False
    assert probe(browser.page)['open'] and probe(browser.page)['input_reset']
    assert browser.page.locator('#created').inner_text()=='Beta'
    if status=='uncertain':assert form.last_outcome['failure']=='persistence_uncertain'


def test_context_mismatch_prevents_editing(browser):
    f=learn(browser)
    browser.page.goto('http://forms.test/parent/8')
    # Existing fallback policy may run before a submit; no reuse credit.
    completed=f.submit({'Title':'Beta'},'warm',lambda:None,lambda:'uncertain',identity=dict(opener='Reveal',submit='Commit'))
    assert not completed and not f.last_outcome['replayed']
    assert browser.page.locator('#created').inner_text()==''


def test_multiple_inline_owners_are_ambiguous(browser):
    browser.page.evaluate("document.querySelector('form').hidden=false;document.body.append(document.querySelector('form').cloneNode(true))")
    assert probe(browser.page)['ambiguous'] and not probe(browser.page)['open']


def test_runtime_requires_verified_explicit_binding(browser):
    f=learn(browser)
    browser.page.goto('http://forms.test/parent/8')
    class Readback:
        def __call__(self):return 'verified'
        def bind_context(self,source_url,target_url):
            return dict(status='verified',source_url=source_url,target_url=target_url)
    assert f.submit({'Title':'Beta'},'warm',lambda:None,Readback(),identity=dict(opener='Reveal',submit='Commit'))
    assert f.last_trace['completion']['context_url']=='http://forms.test/parent/8'
    assert f.last_trace['context_binding']['source_url']=='http://forms.test/parent/7'
    assert f.runtime.repository.search(component_type='multi-step-form')[0]['completion']['context_url']=='http://forms.test/parent/7'


@pytest.mark.parametrize('mutation',['origin','route','target','source-missing','target-missing','no-baseline'])
def test_application_parent_binding_fails_closed(mutation):
    from types import SimpleNamespace
    from core.form_persistence import ListCreationPersistence
    calls=[]
    def get(url,**kw):
        calls.append(url)
        identifier=url.rsplit('/',1)[-1]
        item=dict(id=identifier,projectId='10')
        if mutation=='source-missing' and identifier=='1':item={}
        if mutation=='target-missing' and identifier=='2':item={}
        return SimpleNamespace(ok=True,status=200,json=lambda:dict(item=item))
    context=SimpleNamespace(cookies=lambda _: [{'name':'accessToken','value':'fixture'}],request=SimpleNamespace(get=get))
    adapter=object.__new__(ListCreationPersistence)
    adapter.driver=SimpleNamespace(page=SimpleNamespace(context=context))
    adapter.base='http://forms.test';adapter.parent_id='2';adapter.initial=[];adapter.evidence=[]
    source='http://forms.test/boards/1';target='http://forms.test/boards/2'
    if mutation=='origin':source='http://elsewhere.test/boards/1'
    elif mutation=='route':source='http://forms.test/projects/1'
    elif mutation=='target':target='http://forms.test/boards/3'
    elif mutation=='no-baseline':adapter.initial=None
    assert adapter.bind_context(source,target)['status']=='uncertain'


def test_actual_list_trace_generates_without_closure():
    trace=json.loads((Path(__file__).parent/'fixtures/list_creation_trace.json').read_text())
    assert trace['actions'][-1]['after']['open'] and trace['actions'][-1]['after']['input_reset']
    po=POGenerator.generate(trace)
    assert po['id']=='30b107b6928f88cb'
    assert po['features']['shape']==['textarea','div','button','button']
    assert [a['action'] for a in po['steps']]==['click','fill','click']
    assert trace['independent_evidence']['matches'][0]['api_readbacks']


@pytest.mark.parametrize('corruption',[None,'api','sql','api-parent','sql-parent','old-id','missing-ack','server-failure','no-reset'])
def test_automatic_inline_learning_requires_api_sql_parent_and_reset(tmp_path,monkeypatch,corruption):
    from types import SimpleNamespace
    import experiments.trace_to_po.analyze as bridge
    from core.page_objects import PORepository
    bundle=json.loads((Path(__file__).parent/'fixtures/list_capture_bundle.json').read_text())
    identifier=str(bundle['readback']['item']['id'])
    if corruption=='api':bundle['readback']['item']['name']='Unrelated'
    elif corruption=='sql':bundle['final']['list']=[r for r in bundle['final']['list'] if str(r['id'])!=identifier]
    elif corruption=='api-parent':bundle['readback']['item']['boardId']='123'
    elif corruption=='sql-parent':
        next(r for r in bundle['final']['list'] if str(r['id'])==identifier)['board_id']=123
    elif corruption=='old-id':bundle['initial']['list']=copy.deepcopy(bundle['final']['list'])
    elif corruption=='missing-ack':bundle['events']=[e for e in bundle['events'] if e['kind']!='socket_ack']
    elif corruption=='server-failure':
        next(e for e in bundle['events'] if e['kind']=='socket_ack')['response'][0]['statusCode']=500
    elif corruption=='no-reset':
        last=max(s['id'] for s in bundle['snapshots']);next(s for s in bundle['snapshots'] if s['id']==last)['po_form']['input_reset']=False
    for file,key in [('events.jsonl','events'),('snapshots.jsonl','snapshots')]:
        (tmp_path/file).write_text(''.join(json.dumps(x)+'\n' for x in bundle[key]))
    for file,key in [('initial-full-state.json','initial'),('final-full-state.json','final')]:
        (tmp_path/file).write_text(json.dumps(bundle[key]))
    routes=[]
    def request(url,**kw):
        routes.append(url)
        return dict(included=dict(lists=[bundle['readback']['item']]))
    monkeypatch.setattr(bridge,'request',request)
    result=bridge.learn_phase(tmp_path,SimpleNamespace(base='http://fixture.invalid'),'fixture')
    assert result['status']=='complete'
    assert result['generated_definitions']==result['qualified_traces']==(1 if corruption is None else 0)
    assert len(PORepository(tmp_path/'po').entries)==(1 if corruption is None else 0)
    if corruption not in {'missing-ack'}:assert all('/api/boards/' in route for route in routes)


@pytest.mark.parametrize('mutation',['inline-with-closure','inline-no-context','dialog-with-inline-completion','dialog-with-inline-postcondition'])
def test_schema_keeps_lifecycle_contracts_distinct(mutation):
    from jsonschema import ValidationError
    file='list_creation_trace.json' if mutation.startswith('inline') else 'creation_exploration_trace.json'
    po=POGenerator.generate(json.loads((Path(__file__).parent/'fixtures'/file).read_text()))
    if mutation=='inline-with-closure':po['postconditions'][1]='form-closed'
    elif mutation=='inline-no-context':po.pop('completion')
    elif mutation=='dialog-with-inline-completion':po['completion']=dict(form_state='open-reset',context_url='http://forms.test/parent/1')
    elif mutation=='dialog-with-inline-postcondition':po['postconditions'][1]='owned-form-open-reset'
    with pytest.raises(ValidationError):validate_po(po)


def test_existing_runtime_cold_learning_infers_inline_completion(browser):
    form=browser.page_objects.form
    def explore():
        form.dispatch('cold','click',button(browser.page,'Reveal',False))
        form.dispatch('cold','fill',field(browser.page,'Title'),'Alpha')
        form.dispatch('cold','click',button(browser.page,'Commit'))
    assert form.submit({'Title':'Alpha'},'cold',explore,lambda:'verified',identity=dict(opener='Reveal',submit='Commit'))
    definitions=form.runtime.repository.search(component_type='multi-step-form')
    assert len(definitions)==1
    assert definitions[0]['completion']==dict(form_state='open-reset',context_url=browser.page.url)
    assert not form.last_outcome['attempted']


def test_exception_after_inline_dispatch_does_not_retry(browser,monkeypatch):
    form=learn(browser)
    original=form.execute
    def interrupted(command,execute):
        def apply(c):
            result=execute(c)
            if c.action_name=='click' and browser.page.locator(c.params['selector']).inner_text()=='Commit':
                raise RuntimeError('Browser transport failed after dispatch')
            return result
        return original(command,apply)
    monkeypatch.setattr(form,'execute',interrupted)
    fallback=[]
    assert not form.submit({'Title':'Beta'},'warm',lambda:fallback.append(True),lambda:'uncertain',identity=dict(opener='Reveal',submit='Commit'))
    assert not fallback and not form.last_outcome['fallback']
    assert form.last_outcome['failure']=='persistence_uncertain'
    assert form.last_trace['submission_attempted']
    assert form.last_trace['actions'][-1]['action']=='fill'
    assert browser.page.locator('#created').inner_text()=='Beta'
