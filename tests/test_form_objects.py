"""Contract regressions based on a retained real 4gaBoards browser trace."""
import copy
import json
from pathlib import Path
import pytest
from core.form_objects import FormAnalyzer, compare_form, FormGenerator
from core.page_objects import POGenerator, PORepository, TraceAnalyzer
from core.po_context import Compatibility

@pytest.fixture
def trace():
    return json.loads((Path(__file__).parent/'fixtures/form_real_trace.json').read_text())


def test_real_trace_dispatch_and_lineage(trace,tmp_path):
    assert TraceAnalyzer.qualifies(trace)
    po=POGenerator.generate(trace)
    assert po['source_trace_id']==trace['id']
    assert [s['action'] for s in po['steps']]==[a['action'] for a in trace['actions']]
    assert po['parameters']==['field_0','field_1','field_2']
    assert [s['value'] for s in po['steps'] if s['action']=='fill']==['{{field_0}}','{{field_1}}','{{field_2}}']
    repository=PORepository(tmp_path);repository.save(po)
    assert PORepository(tmp_path).search(component_type='multi-step-form')==[po]


@pytest.mark.parametrize('corruption',['gap','task','page','owner','failure','unvalidated','persistence','parameter','missing','duplicate','sensitive'])
def test_generation_rejects_incomplete_or_unsafe_evidence(trace,corruption):
    a=trace['actions'][3]
    if corruption=='gap':a['sequence']+=10
    elif corruption=='task':a['task_id']='other'
    elif corruption=='page':a['page_after']='other'
    elif corruption=='owner':a['component_id']='other'
    elif corruption=='failure':a['execution_success']=False
    elif corruption=='unvalidated':a['validated']=False
    elif corruption=='persistence':trace['persistence']='uncertain'
    elif corruption=='parameter':next(x for x in trace['actions'] if x['action']=='fill')['binding']['parameter']='field_99'
    elif corruption=='missing':trace['actions']=[x for x in trace['actions'] if x['binding'].get('label')!='Minutes']
    elif corruption=='duplicate':trace['actions'][0]['after']['fields'][1]['label']='Hours'
    elif corruption=='sensitive':trace['actions'][0]['after']['fields'][1]['sensitive']=True
    assert not FormAnalyzer.qualifies(trace)
    assert POGenerator.generate(trace) is None


def test_automatic_windows_and_unrelated_actions(trace):
    actions=trace['actions'];nav=copy.deepcopy(actions[0]);nav.update(action='navigate',before={},after={},sequence=actions[0]['sequence']-1)
    assert FormAnalyzer.segment([nav]+actions)==[actions]
    assert FormAnalyzer.segment(actions[:-1])==[]


@pytest.mark.parametrize('mutation',['wrapper','selector','passive'])
def test_only_context_form_policy_accepts_supported_drift(trace,mutation):
    old=copy.deepcopy(trace['actions'][0]['after']);live=copy.deepcopy(old)
    if mutation=='wrapper':live['shape'].append('div')
    elif mutation=='selector':live['fields'][0]['selector']='input[aria-label="Hours"]'
    # Passive attributes are deliberately absent from the feature projection.
    expected=Compatibility.COMPATIBLE if mutation=='passive' else Compatibility.ADAPTABLE
    assert compare_form(FormGenerator.generate(trace)['features'],live).classification==expected
    assert compare_form(FormGenerator.generate(trace)['features'],live,strict=True).allowed==(mutation=='passive')


@pytest.mark.parametrize('mutation',['missing','duplicate','type','required','disabled','nested_control','ambiguous','sensitive'])
def test_form_semantic_contract_rejects_incompatibility(trace,mutation):
    po=POGenerator.generate(trace);live=copy.deepcopy(trace['actions'][0]['after'])
    if mutation=='missing':live['fields'].pop()
    elif mutation=='duplicate':live['fields'].append(copy.deepcopy(live['fields'][0]))
    elif mutation=='type':live['fields'][0]['type']='checkbox'
    elif mutation=='required':live['fields'][0]['required']=True
    elif mutation=='disabled':live['fields'][0]['disabled']=False
    elif mutation=='nested_control':live['shape'].append('button')
    elif mutation=='ambiguous':live['ambiguous']=True
    elif mutation=='sensitive':live['fields'][0]['sensitive']=True
    assert not compare_form(po['features'],live).allowed
