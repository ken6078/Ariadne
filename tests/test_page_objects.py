"""Unit tests for the conservative trace-to-PO boundary."""
import copy
import json
from pathlib import Path

import pytest
from jsonschema import ValidationError

from core.page_objects import POConfig, POGenerator, PORepository, TraceAnalyzer, validate_po


@pytest.fixture
def trace():
    features = dict(tag='input', type='text', role='', root_tag='fieldset', root_role='group',
                    shape=['legend', 'label', 'input', 'output'])
    state = dict(features=features, editable=True, visible=True, errors=False, valid=True,
                 value_matches=False, committed_matches=False)
    actions = []
    for n, action in enumerate(('fill', 'press'), 1):
        item = dict(sequence=n, action=action, task_id='task', locator='#source',
                    component_id='component-1',
                    page_before='page', page_after='page', before=copy.deepcopy(state), after=copy.deepcopy(state),
                    execution_success=True, validated=True, sensitive=False,
                    parameters={'value': '{{value}}'} if action == 'fill' else {})
        actions.append(item)
    actions[0]['after']['value_matches'] = True
    actions[1]['before']['value_matches'] = True
    actions[1]['after']['committed_matches'] = True
    actions[1]['key'] = 'Enter'
    return dict(id='trace-1', actions=actions)


def test_generator_requires_actual_supported_trace(trace):
    po = POGenerator.generate(trace)
    validate_po(po)
    assert po['parameters'] == ['value']
    assert po['source_trace_id'] == trace['id']
    assert po['locators'] == {'anchor': ':scope'}
    assert po['steps'][0]['value'] == '{{value}}'


@pytest.mark.parametrize('mutation', [
    lambda t: t['actions'].pop(),
    lambda t: t['actions'][1].update(validated=False),
    lambda t: t['actions'][0].update(execution_success=False),
    lambda t: t['actions'][0].update(sensitive=True),
    lambda t: t['actions'][1].update(task_id='different-task'),
    lambda t: t['actions'][1].update(locator='#different-component'),
    lambda t: t['actions'][1].update(component_id='different-component'),
    lambda t: t['actions'][1].update(page_after='another-page'),
    lambda t: t['actions'][1].update(sequence=3),
    lambda t: t['actions'][1].update(action='click'),
    lambda t: t['actions'][1].update(key='Tab'),
    lambda t: t['actions'][1]['after'].update(committed_matches=False),
    lambda t: t['actions'][0].update(parameters={'value': 'concrete-test-data'}),
    lambda t: t['actions'][0]['after'].update(value_matches=False),
    lambda t: t['actions'][0]['before'].update(value_matches=True),
])
def test_reject_invalid_or_unrelated_sequences(trace, mutation):
    mutation(trace)
    assert not TraceAnalyzer.qualifies(trace)
    assert POGenerator.generate(trace) is None


@pytest.mark.parametrize('mutation', [
    lambda p: p.update(locators={'invented': '#not-in-dom'}),
    lambda p: p['steps'].append({'action': 'click', 'target': 'invented'}),
    lambda p: p.update(confidence=0.2),
    lambda p: p.update(parameters=['password']),
    lambda p: p.update(arbitrary_script='alert(1)'),
])
def test_schema_rejects_unobserved_or_unsupported_definitions(trace, mutation):
    po = copy.deepcopy(POGenerator.generate(trace))
    mutation(po)
    with pytest.raises(ValidationError):
        validate_po(po)


def test_repository_roundtrip_search_history_and_quarantine(tmp_path, trace):
    repo = PORepository(tmp_path)
    po = POGenerator.generate(trace)
    repo.save(po)
    repo.save(po)
    assert len(repo.search(tags=['type-and-commit'])) == 1
    assert repo.search(component_type='calendar') == []
    assert repo.match(po['features']) == po
    assert repo.match({**po['features'], 'type': 'number'}) is None
    repo.replay_result(po['id'], True, 'task-2', 'passed')
    repo.replay_result(po['id'], False, 'task-3', 'failed')
    repo.save(po)  # regeneration must not erase failure history
    restored = PORepository(tmp_path)
    assert restored.match(po['features']) == po
    assert not restored.entries[po['id']]['unreliable']
    entry = restored.entries[po['id']]
    assert (entry['successes'], entry['failures']) == (1, 1)
    assert len(entry['generation_history']) == 1
    assert len(entry['reuse_history']) == 2


def test_config_flags_independent_and_baseline_off(monkeypatch):
    for name in ('PO_TRACE_ENABLED', 'PO_GENERATION_ENABLED', 'PO_REUSE_ENABLED'):
        monkeypatch.delenv(name, raising=False)
    assert not POConfig.from_env().active
    monkeypatch.setenv('PO_GENERATION_ENABLED', '1')
    assert POConfig.from_env().generate and not POConfig.from_env().reuse
    monkeypatch.setenv('PO_GENERATION_ENABLED', '0')
    monkeypatch.setenv('PO_REUSE_ENABLED', '1')
    assert POConfig.from_env().reuse and not POConfig.from_env().generate
