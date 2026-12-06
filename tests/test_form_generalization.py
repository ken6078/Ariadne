"""Generic admission and automatic bridge tests; not additional AUT trials."""
import copy
import json
from pathlib import Path
import pytest
from core.form_objects import FormAnalyzer, FormGenerator, compare_form
from core.page_objects import TraceAnalyzer, POGenerator, PORepository
from experiments.trace_to_po.analyze import learn_phase


@pytest.fixture
def source():
    return json.loads((Path(__file__).parent/'fixtures/creation_exploration_trace.json').read_text())


def normalize(trace):
    result=copy.deepcopy(trace['actions'])
    for action in result:
        action.pop('binding',None)
        action.pop('parameters',None)
    return result


@pytest.mark.parametrize('count',[1,2,4])
@pytest.mark.parametrize('enter',[False,True])
def test_different_input_counts_labels_and_submission(source,count,enter):
    obs=normalize(source)
    fields=[]
    for i in range(count):
        f=copy.deepcopy(obs[0]['after']['fields'][0]);f.update(label=f'Arbitrary {i}',selector=f'[name="v{i}"]')
        fields.append(f)
    fills=[]
    for i in range(count):
        action=copy.deepcopy(obs[1]);action['actual_target']['field_selector']=fields[i]['selector']
        fills.append(action)
    obs=obs[:1]+fills+obs[-1:]
    for action in obs:
        for state in (action['before'],action['after']):
            if state.get('open'):state['fields']=copy.deepcopy(fields)
    if enter:
        obs[-1].update(action='press',key='Enter')
        obs[-1]['actual_target']=copy.deepcopy(obs[-2]['actual_target'])
    traces=TraceAnalyzer.analyze_observations(obs,lambda t:dict(status='verified',completion={'destination_template':'/unfamiliar/{{resource_id}}'}))
    assert len(traces)==1 and traces[0]['accepted']
    po=POGenerator.generate(traces[0])
    assert po['parameters']==[f'field_{i}' for i in range(count)]
    assert po['steps'][-1]['action']==('press' if enter else 'click')
    assert po['completion']['destination_template']=='/unfamiliar/{{resource_id}}'


def auxiliary():
    return dict(label='Empty',tag='input',type='text',selector=None,disabled=False,
                sensitive=False,expanded='false',popup='dialog',value='')


@pytest.mark.parametrize('mutation',['unchanged','selection','expanded','sensitive','missing'])
def test_auxiliary_controls_are_preserved_and_must_remain_unchanged(source,mutation):
    source.pop('completion');source.pop('navigation_verified')
    page=source['actions'][0]['page_before']
    for action in source['actions']:
        action['page_before']=action['page_after']=page
        for state in (action['before'],action['after']):
            if state.get('open'):state['auxiliary_fields']=[auxiliary()]
    live=copy.deepcopy(source['actions'][0]['after'])
    if mutation=='selection':live['auxiliary_fields'][0]['label']='Other'
    elif mutation=='expanded':live['auxiliary_fields'][0]['expanded']='true'
    elif mutation=='sensitive':live['auxiliary_fields'][0]['sensitive']=True
    elif mutation=='missing':live.pop('auxiliary_fields')
    recorded=copy.deepcopy(source['actions'][0]['after'])
    source['actions'][1]['after']=live
    assert FormAnalyzer.qualifies(source)==(mutation=='unchanged')
    assert compare_form({k:recorded[k] for k in ('root_tag','root_role','shape','fields','buttons','auxiliary_fields')},live).allowed==(mutation=='unchanged')


def test_incomplete_and_ambiguous_observations_do_not_generate(source):
    obs=normalize(source)
    assert TraceAnalyzer.analyze_observations(obs[:-1],lambda _:dict(status='verified'))==[]
    obs[0]['before']['ambiguous']=True
    assert not any(t['accepted'] for t in TraceAnalyzer.analyze_observations(obs,lambda _:dict(status='verified',completion=source['completion'])))


def test_post_run_learning_reports_missing_capture_as_failure(tmp_path):
    result=learn_phase(tmp_path,None,None)
    assert result['status']=='failed'
    assert json.loads((tmp_path/'learning.json').read_text())==result
    assert not (tmp_path/'po/repository.json').exists()


def test_zero_candidate_run_is_reported_without_po(tmp_path):
    for name,value in [('events.jsonl',''),('snapshots.jsonl',''),('final-full-state.json','{}'),('initial-full-state.json','{}')]:
        (tmp_path/name).write_text(value)
    result=learn_phase(tmp_path,None,None)
    assert result['status']=='complete' and result['qualified_traces']==result['generated_definitions']==0
    assert json.loads((tmp_path/'application-readbacks.json').read_text())==[]
    assert PORepository(tmp_path/'po').entries=={}


def test_actual_board_trace_is_distinct_from_preserved_add_project(source):
    board=json.loads((Path(__file__).parent/'fixtures/board_creation_trace.json').read_text())
    po=POGenerator.generate(board)
    legacy=POGenerator.generate(source)
    assert po and po['id']!=legacy['id']
    assert po['completion']=={'destination_template':'/boards/{{resource_id}}'}
    assert [step['action'] for step in po['steps']]==['click','fill','press']
    assert po['steps'][-1]['key']=='Enter'
    assert len(po['features']['fields'])==1 and len(po['features']['auxiliary_fields'])==2
    assert all(a['component_id']==board['actions'][0]['component_id'] for a in board['actions'])
    assert legacy['id']=='2a85f29ac021fbf0'


@pytest.mark.parametrize('mutation',['extra-field','changed-type','owner','task','missing-fill','missing-ack','selection-change'])
def test_actual_board_trace_rejects_incomplete_or_different_contract(mutation):
    trace=json.loads((Path(__file__).parent/'fixtures/board_creation_trace.json').read_text())
    if mutation=='extra-field':trace['actions'][1]['after']['fields'].append(copy.deepcopy(trace['actions'][1]['after']['fields'][0]))
    elif mutation=='changed-type':trace['actions'][1]['before']['fields'][0]['type']='checkbox'
    elif mutation=='owner':trace['actions'][1]['component_id']='foreign-owner'
    elif mutation=='task':trace['actions'][1]['task_id']='different-task'
    elif mutation=='missing-fill':trace['actions'].pop(1)
    elif mutation=='missing-ack':trace['persistence']='uncertain'
    elif mutation=='selection-change':trace['actions'][1]['after']['auxiliary_fields'][1]['label']='Kanban'
    assert POGenerator.generate(trace) is None


@pytest.mark.parametrize('corruption',[None,'api','sql','old-resource','missing-ack','missing-baseline-table','ambiguous-live-target'])
def test_automatic_bridge_accepts_real_capture_only_with_both_oracles(tmp_path,monkeypatch,corruption):
    bundle=json.loads((Path(__file__).parent/'fixtures/board_capture_bundle.json').read_text())
    if corruption=='api':bundle['readback']['item']['name']='Unrelated'
    elif corruption=='sql':bundle['final']['board']=[]
    elif corruption=='old-resource':bundle['initial']['board']+=bundle['final']['board']
    elif corruption=='missing-ack':bundle['events']=[e for e in bundle['events'] if e['kind']!='socket_ack']
    elif corruption=='missing-baseline-table':bundle['initial']={}
    elif corruption=='ambiguous-live-target':
        for snapshot in bundle['snapshots']:
            if snapshot['elements']:
                other=copy.deepcopy(snapshot['elements'][0]);other['selector']='outside-form input'
                snapshot['elements'].append(other)
    for filename,key in [('events.jsonl','events'),('snapshots.jsonl','snapshots')]:
        (tmp_path/filename).write_text(''.join(json.dumps(x)+'\n' for x in bundle[key]))
    for filename,key in [('initial-full-state.json','initial'),('final-full-state.json','final')]:
        (tmp_path/filename).write_text(json.dumps(bundle[key]))
    from types import SimpleNamespace
    import experiments.trace_to_po.analyze as bridge
    monkeypatch.setattr(bridge,'request',lambda *a,**k:dict(item=bundle['readback']['item']))
    result=learn_phase(tmp_path,SimpleNamespace(base='http://fixture.invalid'),'synthetic-token')
    assert result['status']=='complete'
    assert result['qualified_traces']==result['generated_definitions']==(1 if corruption is None else 0)
    repository=PORepository(tmp_path/'po')
    assert len(repository.entries)==(1 if corruption is None else 0)
    if repository.entries:
        po=next(iter(repository.entries.values()))['definition']
        assert po['completion']=={'destination_template':'/boards/{{resource_id}}'}
        assert (tmp_path/'po/traces'/(po['source_trace_id']+'.json')).exists()
