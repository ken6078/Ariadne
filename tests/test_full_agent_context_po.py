"""Integration boundaries that would otherwise invalidate arm comparisons."""
from types import SimpleNamespace
import pytest
from core.application_persistence import FourGaBoardsPersistence
from core.po_runtime import create_runtime


@pytest.mark.parametrize('policy', ['strict','context'])
def test_explicit_runtime_policy_loads_actual_implementation(monkeypatch,tmp_path,policy):
    for flag in ['PO_TRACE_ENABLED','PO_GENERATION_ENABLED','PO_REUSE_ENABLED']:
        monkeypatch.setenv(flag,'1')
    monkeypatch.setenv('PO_RUNTIME_POLICY',policy)
    monkeypatch.setenv('PO_DIRECTORY',str(tmp_path))
    runtime=create_runtime(SimpleNamespace())
    prefix='experiments.context_po.baseline' if policy=='strict' else 'core'
    assert type(runtime).__module__==prefix+'.page_objects'
    assert type(runtime.dropdown).__module__==prefix+'.dropdown_objects'
    assert runtime.repository.entries=={}


def test_disabled_po_has_no_runtime_or_repository(monkeypatch,tmp_path):
    for flag in ['PO_TRACE_ENABLED','PO_GENERATION_ENABLED','PO_REUSE_ENABLED']:
        monkeypatch.setenv(flag,'0')
    monkeypatch.setenv('PO_DIRECTORY',str(tmp_path))
    assert create_runtime(SimpleNamespace()) is None
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('actual,expected', [('Done','verified'),('Todo','uncertain')])
def test_server_readback_ignores_optimistic_ui(actual,expected):
    calls=[]
    def get(url,**kwargs):
        calls.append(url)
        return SimpleNamespace(ok=True,status=200,json=lambda:dict(
            item=dict(id='123',listId='list'),included=dict(lists=[dict(id='list',name=actual)])))
    page=SimpleNamespace(url='http://4gaboards/cards/123',context=SimpleNamespace(
        cookies=lambda origins:[dict(name='accessToken',value='test')],request=SimpleNamespace(get=get)))
    verifier=FourGaBoardsPersistence(SimpleNamespace(page=page),'123','Done')
    # Even accepted UI action evidence is insufficient when the server disagrees.
    assert verifier([dict(validated=True)])==expected
    assert calls==['http://4gaboards/api/cards/123']
    assert verifier.evidence[-1]['result']==expected


def test_readback_transport_error_abstains():
    def get(*a,**kw):raise RuntimeError('offline')
    page=SimpleNamespace(url='http://4gaboards/cards/123',context=SimpleNamespace(
        cookies=lambda origins:[dict(name='accessToken',value='test')],request=SimpleNamespace(get=get)))
    verifier=FourGaBoardsPersistence(SimpleNamespace(page=page),'123','Done')
    assert verifier([])=='uncertain'
