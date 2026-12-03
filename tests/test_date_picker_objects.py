"""Calendar trace boundaries, parameter evidence and schema rejection."""
import copy

import pytest
from jsonschema import ValidationError

from core.date_picker_objects import DatePickerAnalyzer, parts
from core.page_objects import POGenerator, PORepository, TraceAnalyzer, validate_po


@pytest.fixture
def date_trace():
    state = dict(features=dict(tag='input', type='text', role='', root_tag='fieldset', root_role='',
                               shape=['input:', 'button:', 'div:dialog', 'select:', 'select:', 'div:grid']),
                 visible=True, enabled=True, errors=False, open=False, year_matches=False,
                 month_matches=False, selected_matches=False, valid=True)
    actions = []
    for n, kind in enumerate(('anchor', 'year', 'month', 'date'), 1):
        before = copy.deepcopy(state)
        if kind == 'anchor':
            state['open'] = True
        elif kind in ('year', 'month'):
            state[kind+'_matches'] = True
        else:
            state.update(open=False, selected_matches=True)
        actions.append(dict(sequence=n, action='select_option' if kind in ('year', 'month') else 'click',
                            binding={'kind': kind}, parameters={'value': '{{'+kind+'}}'} if kind in ('year', 'month') else
                            ({'date': '{{date}}'} if kind == 'date' else {}),
                            before=before, after=copy.deepcopy(state), page_before='p', page_after='p',
                            component_id='calendar-1', task_id='task', execution_success=True, validated=True, sensitive=False))
    return dict(id='source-calendar', component_type='date-picker', actions=actions)


def test_generate_ordered_parameterized_definition(date_trace, tmp_path):
    assert TraceAnalyzer.qualifies(date_trace)
    po = POGenerator.generate(date_trace)
    validate_po(po)
    assert po['source_trace_id'] == date_trace['id']
    assert po['parameters'] == ['date']
    assert [s['target'] for s in po['steps']] == ['anchor', 'year', 'month', 'date']
    assert 'calendar' in po['tags']
    repo = PORepository(tmp_path)
    repo.save(po)
    assert repo.match(po['features']) is None  # separate TypeAndCommit lookup
    assert repo.match(po['features'], 'date-picker') == po


@pytest.mark.parametrize('mutation', [
    lambda t: t['actions'].pop(),
    lambda t: t['actions'].pop(0),
    lambda t: t['actions'][2].update(sequence=12),
    lambda t: t['actions'][2].update(task_id='other'),
    lambda t: t['actions'][2].update(component_id='other'),
    lambda t: t['actions'][2].update(page_after='other'),
    lambda t: t['actions'][2].update(execution_success=False),
    lambda t: t['actions'][2].update(validated=False),
    lambda t: t['actions'][2].update(sensitive=True),
    lambda t: t['actions'][2].update(action='fill'),
    lambda t: t['actions'][2].update(parameters={'value': '12'}),
    lambda t: t['actions'][2]['binding'].update(kind='invented'),
    lambda t: t['actions'][0]['before'].update(open=True),
    lambda t: t['actions'][0]['before'].update(selected_matches=True),
    lambda t: t['actions'][1]['before'].update(open=False),
    lambda t: t['actions'][1]['after'].update(year_matches=False),
    lambda t: t['actions'][-1]['after'].update(selected_matches=False),
    lambda t: t['actions'][-1]['after'].update(open=True),
    lambda t: t['actions'][-1]['after'].update(valid=False),
    lambda t: t['actions'][-1]['after'].update(errors=True),
    lambda t: t['actions'][2]['before']['features'].update(type='password'),
])
def test_reject_incomplete_failed_unrelated_or_unsupported(date_trace, mutation):
    mutation(date_trace)
    assert not DatePickerAnalyzer.qualifies(date_trace)
    assert POGenerator.generate(date_trace) is None


@pytest.mark.parametrize('mutation', [
    lambda p: p['steps'].append({'action': 'evaluate', 'target': 'date'}),
    lambda p: p['steps'][1].update(value='2026'),
    lambda p: p['locators'].update(date='#application-date'),
    lambda p: p.update(parameters=['year', 'password']),
    lambda p: p['steps'].reverse(),
])
def test_schema_rejects_unobserved_steps_and_selectors(date_trace, mutation):
    po = POGenerator.generate(date_trace)
    mutation(po)
    with pytest.raises(ValidationError):
        validate_po(po)


@pytest.mark.parametrize('value', ['2026-02-29', '2026-2-3', 'tomorrow', '2026-12-03T00:00:00'])
def test_invalid_date_rejected(value):
    with pytest.raises(ValueError):
        parts(value)


def test_leap_date_parameterization():
    assert parts('2028-02-29') == {'date': '2028-02-29', 'year': '2028', 'month': '2'}
