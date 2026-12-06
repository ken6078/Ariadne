"""Admission and ownership regressions; these tests are not application trials."""
import copy
import json
from pathlib import Path
import pytest
from core.page_objects import TraceAnalyzer, POGenerator, POConfig, PageObjectRuntime
from core.form_objects import FormValidationError, probe, button, field
from infrastructure.browser_drivers import PlaywrightDriver


@pytest.fixture
def trace():
    return json.loads((Path(__file__).parent/'fixtures/creation_exploration_trace.json').read_text())


def test_real_exploration_trace_generates_single_parameter_navigation_po(trace):
    po=POGenerator.generate(trace)
    assert po['parameters']==['field_0']
    assert [s['action'] for s in po['steps']]==['click','fill','click']
    assert po['completion']=={'destination_template':'/projects/{{resource_id}}'}
    assert 'observed-navigation-verified' in po['postconditions']
    assert 'Agent Tester' not in json.dumps(po)
    assert all(a['source_reference']['event_index'] for a in trace['actions'])


@pytest.mark.parametrize('corruption',['unverified-navigation','no-oracle','failed-api','missing-owner','wrong-owner','task-switch','wrong-parameter'])
def test_never_accept_browser_success_as_operation_success(trace,corruption):
    if corruption=='unverified-navigation':trace['navigation_verified']=False
    elif corruption=='no-oracle':trace['persistence']='uncertain'
    elif corruption=='failed-api':trace['actions'][-1]['application_failure']=True
    elif corruption=='missing-owner':
        for a in trace['actions']:a['component_id']=None
    elif corruption=='wrong-owner':trace['actions'][1]['component_id']='other'
    elif corruption=='task-switch':trace['actions'][1]['task_id']='other'
    elif corruption=='wrong-parameter':trace['actions'][1]['parameters']={'value':'{{wrong}}'}
    assert POGenerator.generate(trace) is None


def observations(trace):
    # The normalized observer format carries actual targets and raw test values.
    result=copy.deepcopy(trace['actions'])
    for a in result:
        a.pop('binding',None);a.pop('parameters',None)
    return result


def test_segmentation_and_parameter_abstraction_do_not_depend_on_app_labels(trace):
    obs=observations(trace)
    obs[0]['actual_target']['name']='Create sample'
    obs[-1]['actual_target']['name']='Commit sample'
    for a in obs:
        for state in [a['before'],a['after']]:
            for f in state.get('fields',[]):f['label']='Sample title'
    compiled=TraceAnalyzer.analyze_observations(obs,lambda t:dict(status='verified',completion=trace['completion']))
    po=POGenerator.generate(compiled[0])
    assert po['steps'][0]['label']=='Create sample'
    assert po['steps'][1]['label']=='Sample title'
    assert po['steps'][-1]['label']=='Commit sample'


@pytest.mark.parametrize('mutation',['outside-owner','interleaved-navigation','cancel','owner-changed-after-fill','input-not-set','oracle-unavailable'])
def test_observation_boundaries_reject_unrelated_or_unfinished_actions(trace,mutation):
    obs=observations(trace)
    if mutation=='outside-owner':obs[1]['actual_target']['form_id']='unrelated'
    elif mutation=='interleaved-navigation':obs.insert(1,dict(action='navigate'))
    elif mutation=='cancel':obs[-1]['actual_target']['type']='button'
    elif mutation=='owner-changed-after-fill':obs[1]['after']['component_id']='unrelated'
    elif mutation=='input-not-set':obs[1]['value_matches']=False
    oracle=lambda t:dict(status='uncertain' if mutation=='oracle-unavailable' else 'verified',completion=trace['completion'])
    assert not any(t['accepted'] for t in TraceAnalyzer.analyze_observations(obs,oracle))


HTML='''<button title="Create" onclick="document.querySelector('#popup').hidden=false">Create</button>
<div id="popup" role="dialog" hidden><form onsubmit="return false">
<input placeholder="Title" name="title"><button type="submit" title="Commit" onclick="document.querySelector('#popup').hidden=true">Commit</button>
<button type="button" title="Cancel" onclick="document.querySelector('#popup').hidden=true">Cancel</button></form></div>'''


@pytest.fixture
def browser(tmp_path):
    driver=PlaywrightDriver(headless=True,timeout_ms=1000)
    driver._wait_networkidle=lambda *a,**k:None
    driver.page_objects=PageObjectRuntime(driver,POConfig(True,True,True,str(tmp_path)))
    driver.page.set_content(HTML)
    yield driver
    driver.close()


def test_runtime_records_actual_target_and_opt_in_values(browser,tmp_path,monkeypatch):
    monkeypatch.setenv('PO_CAPTURE_SYNTHETIC_VALUES','1')
    form=browser.page_objects.form
    def explore():
        form.dispatch('task','click',button(browser.page,'Create',False))
        form.dispatch('task','fill',field(browser.page,'Title'),'Synthetic title')
        form.dispatch('task','click',button(browser.page,'Commit'))
    trace=form.operation('task',explore,lambda:'verified')
    assert trace['accepted']
    records=[json.loads(x) for x in (tmp_path/'actions.jsonl').read_text().splitlines()]
    assert records[1]['input_value']=='Synthetic title'
    assert records[-1]['actual_target']['type']=='submit'
    assert records[1]['target_owned'] is True


def test_cancel_is_not_submission_even_when_oracle_claims_verified(browser):
    form=browser.page_objects.form
    def explore():
        form.dispatch('task','click',button(browser.page,'Create',False))
        form.dispatch('task','fill',field(browser.page,'Title'),'Synthetic title')
        form.dispatch('task','click',button(browser.page,'Cancel'))
    with pytest.raises(FormValidationError):form.operation('task',explore,lambda:'verified')
    assert not form.last_trace['accepted']


@pytest.mark.parametrize('persistence',['verified','uncertain'])
def test_post_submit_failure_does_not_retry_a_possible_write(browser,persistence):
    form=browser.page_objects.form
    def explore():
        form.dispatch('task','click',button(browser.page,'Create',False))
        form.dispatch('task','fill',field(browser.page,'Title'),'Synthetic title')
        form.dispatch('task','click',button(browser.page,'Commit'))
    trace=form.operation('task',explore,lambda:'verified')
    po=POGenerator.generate(trace)
    po['completion']={'destination_template':'/created/{{resource_id}}'}
    po['postconditions']=[p if p!='same-page' else 'observed-navigation-verified' for p in po['postconditions']]
    browser.page_objects.repository.save(po)
    class Readback:
        resource_id='new-id'
        evidence=[]
        def __call__(self):return persistence
    def forbidden_fallback():raise AssertionError('A possible committed create must not be retried')
    assert not form.submit({'Title':'Another title'},'replay',forbidden_fallback,Readback(),identity={'opener':'Create','submit':'Commit'})
    assert form.last_outcome['attempted'] and not form.last_outcome['fallback']
    assert len(form.last_trace['actions'])==3
