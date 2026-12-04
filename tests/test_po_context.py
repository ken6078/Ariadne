import copy
import json
from types import SimpleNamespace

import pytest

from core.po_context import (compare_features, Compatibility, classify_failure, Failure,
                             SemanticMismatch, context_key, persistence_outcome)
from core.page_objects import PORepository, POGenerator
from tests.test_page_objects import trace


@pytest.mark.parametrize('old,new,expected', [
    ({'shape':['input']},{'shape':['input']},Compatibility.COMPATIBLE),
    ({'shape':['input']},{'shape':['span','input']},Compatibility.ADAPTABLE),
    ({'shape':['input']},{'shape':['button','input']},Compatibility.INCOMPATIBLE),
    ({'shape':['input']},{'shape':['textarea']},Compatibility.INCOMPATIBLE),
    ({'role':'dialog'},{'role':'menu'},Compatibility.ADAPTABLE),
    ({'role':'dialog'},{'role':'alertdialog'},Compatibility.INCOMPATIBLE),
    ({'semantic_label':'Choose destination'},{'semantic_label':'CHOOSE DESTINATION!'},Compatibility.ADAPTABLE),
    ({'semantic_label':'Choose destination'},{'semantic_label':'Delete destination'},Compatibility.INCOMPATIBLE),
    ({'type':'text'},{'type':'password'},Compatibility.INCOMPATIBLE),
])
def test_multiple_signals(old,new,expected):
    match=compare_features(old,new)
    assert match.classification==expected
    assert match.allowed==(expected in {Compatibility.COMPATIBLE,Compatibility.ADAPTABLE})


def action(**kwargs):
    return dict(execution_success=True, validated=True, **kwargs)


@pytest.mark.parametrize('actions,error,expected', [
    ([],ValueError(),Failure.LOCATOR),
    ([],RuntimeError(),Failure.BROWSER),
    ([action()],RuntimeError(),Failure.PARTIAL),
    ([],SemanticMismatch(),Failure.SEMANTIC),
    ([dict(execution_success=False)],None,Failure.BROWSER),
    ([action(),dict(execution_success=False)],None,Failure.PARTIAL),
    ([dict(execution_success=True,validated=False,binding={'kind':'anchor'},after={'open':True,'option_matches':0})],None,Failure.OPTION),
    ([dict(execution_success=True,validated=False)],None,Failure.POSTCONDITION),
    ([action(api_evidence=[dict(status=503)])],None,Failure.APPLICATION),
])
def test_causal_failure_classification(actions,error,expected):
    assert classify_failure(actions,error)==expected


def test_context_exclusion_expires_and_can_revalidate(tmp_path,trace,monkeypatch):
    clock=[100.0]
    monkeypatch.setattr('core.page_objects.time.time',lambda:clock[0])
    repo=PORepository(tmp_path);po=POGenerator.generate(trace);repo.save(po)
    repo.replay_result(po['id'],False,'task',Failure.BROWSER.value,context='one',evidence={'trace_id':'replay'})
    assert not repo.available(po['id'],'one')
    assert repo.available(po['id'],'two')
    assert not repo.entries[po['id']]['unreliable']
    restored=PORepository(tmp_path)
    assert not restored.available(po['id'],'one')
    restored.revalidate_context('one')
    assert restored.available(po['id'],'one')
    restored.replay_result(po['id'],False,'task',Failure.OPTION.value,context='one')
    clock[0]+=31
    assert restored.available(po['id'],'one')
    restored.save(po)
    assert len(restored.entries[po['id']]['reuse_history'])==2
    assert restored.entries[po['id']]['generation_history']==['trace-1']


def test_global_quarantine_requires_causal_multi_context_evidence(tmp_path,trace):
    repo=PORepository(tmp_path);po=POGenerator.generate(trace);repo.save(po)
    for i in range(6):
        repo.replay_result(po['id'],False,'task',Failure.BROWSER.value,context=str(i),definition_defect=True)
    assert not repo.entries[po['id']]['unreliable']
    for c in ['a','a','b']:
        repo.replay_result(po['id'],False,'task',Failure.SEMANTIC.value,context=c,
                           definition_defect=True,evidence={'definition_invariant':'invalid-step-contract'})
    assert not repo.entries[po['id']]['unreliable']
    repo.replay_result(po['id'],False,'task',Failure.SEMANTIC.value,context='c',
                       definition_defect=True,evidence={'definition_invariant':'invalid-step-contract'})
    assert PORepository(tmp_path).entries[po['id']]['unreliable']


def test_legacy_global_failure_preserves_history_and_revalidates(tmp_path,trace):
    repo=PORepository(tmp_path);po=POGenerator.generate(trace);repo.save(po)
    repo.entries[po['id']]['unreliable']=True;repo.flush()
    restored=PORepository(tmp_path)
    assert restored.available(po['id'])
    assert restored.entries[po['id']]['legacy_unreliable']


def test_context_is_parameter_and_component_specific_and_private():
    a=context_key('page','component',{'role':'menu'},'secret')
    assert 'secret' not in a
    assert a!=context_key('page','other',{'role':'menu'},'secret')
    assert a!=context_key('page','component',{'role':'menu'},'changed')


def test_network_success_is_not_persistence():
    actions=[action(api_evidence=[dict(method='PATCH',status=200,failed=False)])]
    assert persistence_outcome(SimpleNamespace(),actions)=='uncertain'
    assert persistence_outcome(SimpleNamespace(po_persistence_evidence=lambda a:'verified'),actions)=='verified'
    assert persistence_outcome(SimpleNamespace(po_persistence_evidence=lambda a:'yes'),actions)=='uncertain'
    def unavailable(a):raise RuntimeError()
    assert persistence_outcome(SimpleNamespace(po_persistence_evidence=unavailable),actions)=='uncertain'
    actions[0]['api_evidence'][0]['status']=500
    assert persistence_outcome(SimpleNamespace(po_persistence_evidence=lambda a:'verified'),actions)=='failed'
