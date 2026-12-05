"""Safety invariants for the experimental semantic gate, separate from AUT trials."""
import copy
from types import SimpleNamespace
import pytest
from experiments.selector_drift.runtime import ContextAwarePOv2


@pytest.fixture
def contract():
    # Observed cold 4gaBoards Dropdown inventory; transient portal IDs are immaterial.
    return dict(portal_id='cold', owner_count=1,owner_tag='div',owner_role='',portal_role='dialog',
        options=[dict(name=n,role='option',disabled=False,nested=False) for n in ['Todo','Done']])


def match(contract, live):
    runtime=ContextAwarePOv2(SimpleNamespace())
    runtime.contracts['cold-trace']=contract
    po=dict(source_trace_id='cold-trace',features=dict(menu_structure={}))
    return runtime.semantic_compatibility(po,dict(semantic_contract=live,menu_structure={}))


def test_equivalent_role_and_name_formatting_preserve_inventory(contract):
    live=copy.deepcopy(contract);live.update(portal_role='menu',portal_id='new-live-id')
    live['options'][1]['name']='  DONE! '
    assert match(contract,live).allowed


@pytest.mark.parametrize('change', ['owner','owner_role','role','missing','extra','duplicate','collision','disabled','nested','unsupported_portal','conflicting_accessible_name'])
def test_semantic_gate_rejects_unsafe_contracts(contract,change):
    live=copy.deepcopy(contract)
    if change=='conflicting_accessible_name':live['options'][1]['name_consistent']=False
    if change=='owner':live['owner_count']=2
    if change=='owner_role':live['owner_role']='checkbox'
    if change=='role':live['options'][1]['role']='checkbox'
    if change=='missing':live['options'].pop()
    if change=='extra':live['options'].append(dict(name='Delete',role='option',disabled=False,nested=False))
    if change=='duplicate':live['options'].append(copy.deepcopy(live['options'][1]))
    if change=='collision':live['options'][0]['name']='DONE!'
    if change=='disabled':live['options'][1]['disabled']=True
    if change=='nested':live['options'][1]['nested']=True
    if change=='unsupported_portal':live['portal_role']='alertdialog'
    assert not match(contract,live).allowed


def test_missing_cold_semantics_never_guesses(contract):
    runtime=ContextAwarePOv2(SimpleNamespace())
    assert not runtime.semantic_compatibility(dict(source_trace_id='absent'),dict(semantic_contract=contract)).allowed
