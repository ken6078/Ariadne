"""Real Playwright integration tests. Chromium must be installed and launchable."""
import json
from types import SimpleNamespace

import pytest

from agent_framework import ActionCommand
from core.page_objects import POConfig, PageObjectRuntime, validate_po
from core.structured_observer import capture_structured_observer_snapshot
from examples.page_objects.evaluate import FIXTURE
from infrastructure.browser_drivers import PlaywrightDriver
from strategies.form_ops import _apply_type_enter_recipes


@pytest.fixture
def browser(tmp_path):
    driver = PlaywrightDriver(headless=True, timeout_ms=1500)
    driver._wait_networkidle = lambda *a, **kw: None
    driver.page_objects = PageObjectRuntime(driver, POConfig(True, True, True, str(tmp_path)))
    driver.page.goto(FIXTURE.as_uri())
    yield driver
    driver.close()


def recipe(driver, selector, value):
    ctx = SimpleNamespace(runtime=SimpleNamespace(browser=driver), _po_task_id='test-task')
    _apply_type_enter_recipes(ctx, [{'selector': selector, 'value': value}])


def learn(driver):
    snapshot = capture_structured_observer_snapshot(driver.page)
    inputs = [e for e in snapshot['elements'] if e['tag'] == 'input']
    assert [e['selector'] for e in inputs] == ['#tags-one', '#tags-two']
    recipe(driver, inputs[0]['selector'], 'first-test-value')
    entries = list(driver.page_objects.repository.entries.values())
    assert len(entries) == 1
    validate_po(entries[0]['definition'])
    return entries[0]


def test_explore_record_generate_rebind_replay_validate(browser, tmp_path):
    entry = learn(browser)
    recipe(browser, '#tags-two', 'second-distinct-value')
    assert browser.page.locator('#second output').inner_text() == 'second-distinct-value'
    assert entry['successes'] == 1 and entry['failures'] == 0
    traces = [json.loads(p.read_text()) for p in (tmp_path / 'traces').glob('*.json')]
    assert len(traces) == 2
    assert all(all(a['validated'] for a in t['actions']) for t in traces)
    serialized = '\n'.join(p.read_text() for p in tmp_path.rglob('*') if p.is_file())
    assert 'first-test-value' not in serialized
    assert 'second-distinct-value' not in serialized
    assert '<html' not in serialized


def test_replay_failure_falls_back_and_other_parameter_can_revalidate(browser):
    entry = learn(browser)
    browser.page.locator('#tags-two').evaluate("e => e.dataset.fail='once'")
    recipe(browser, '#tags-two', 'fallback-value')
    assert browser.page.locator('#second output').inner_text() == 'fallback-value'
    assert entry['failures'] == 1 and not entry['unreliable']
    recipe(browser, '#tags-two', 'next-value')
    assert entry['failures'] == 1 and entry['successes'] == 1
    assert browser.page.locator('#second output').inner_text() == 'next-value'
    assert browser.page.evaluate('fixtureCoverage') == {'fill': 4, 'commit': 3, 'rejected': 1}


def test_reuse_only_loads_persisted_definition(browser, tmp_path):
    learn(browser)
    browser.page.goto(FIXTURE.as_uri())
    browser.page_objects = PageObjectRuntime(browser, POConfig(False, False, True, str(tmp_path)))
    recipe(browser, '#tags-two', 'fresh-session-value')
    entry = next(iter(browser.page_objects.repository.entries.values()))
    assert entry['successes'] == 1
    assert len(entry['generation_history']) == 1


def test_record_only_does_not_generate(browser, tmp_path):
    browser.page_objects = PageObjectRuntime(browser, POConfig(True, False, False, str(tmp_path)))
    recipe(browser, '#tags-one', 'record-only-value')
    assert not browser.page_objects.repository.entries
    assert len(list((tmp_path / 'traces').glob('*.json'))) == 1


def test_secret_fields_and_sibling_secrets_are_never_parameters(browser, tmp_path):
    browser.page.locator('#tags-one').evaluate("e => { e.type='password'; e.name='password'; }")
    browser.page.locator('#second').evaluate("e => e.insertAdjacentHTML('beforeend', '<input type=password>')")
    recipe(browser, '#tags-one', 'very-private-value')
    recipe(browser, '#tags-two', 'another-private-value')
    assert not browser.page_objects.repository.entries
    data = (tmp_path / 'actions.jsonl').read_text()
    assert 'very-private-value' not in data and 'another-private-value' not in data
    assert '#tags-one' not in data and '#tags-two' not in data
    assert all(not a['parameters'] and a['sensitive'] for a in map(json.loads, data.splitlines()))


def test_failed_action_breaks_trace(browser):
    browser.execute(ActionCommand('test-task', 'fill', {'selector': '#tags-one', 'value': 'pending-value'}))
    result = browser.execute(ActionCommand('test-task', 'fill', {'selector': '#missing', 'value': 'bad-value'}))
    assert not result.success
    browser.execute(ActionCommand('test-task', 'press', {'selector': '#tags-one', 'key': 'Enter'}))
    assert not browser.page_objects.repository.entries


def test_noop_and_unrelated_components_are_not_combined(browser):
    browser.execute(ActionCommand('test-task', 'fill', {'selector': '#tags-one', 'value': 'same-value'}))
    browser.execute(ActionCommand('test-task', 'fill', {'selector': '#tags-one', 'value': 'same-value'}))
    browser.execute(ActionCommand('test-task', 'press', {'selector': '#tags-one', 'key': 'Enter'}))
    assert not browser.page_objects.repository.entries
    browser.execute(ActionCommand('test-task', 'fill', {'selector': '#tags-one', 'value': 'different-value'}))
    browser.execute(ActionCommand('test-task', 'press', {'selector': '#tags-two', 'key': 'Enter'}))
    assert not browser.page_objects.repository.entries


def test_error_postcondition_prevents_generation(browser):
    browser.page.locator('#first').evaluate("e => e.insertAdjacentHTML('beforeend', '<div role=alert>Error</div>')")
    recipe(browser, '#tags-one', 'invalid-value')
    assert not browser.page_objects.repository.entries


def test_trace_records_current_plan_goal_and_resource_types(browser, tmp_path):
    ctx = SimpleNamespace(runtime=SimpleNamespace(browser=browser),
                          plan=[SimpleNamespace(goal='tag-workflow-task')])
    _apply_type_enter_recipes(ctx, [{'selector': '#tags-one', 'value': 'resource-value',
                                   'resource_refs': ['TAG', 'PASSWORD', 'raw-resource-value']}])
    trace = json.loads(next((tmp_path / 'traces').glob('*.json')).read_text())
    assert all(a['task_id'] == 'tag-workflow-task' for a in trace['actions'])
    assert all(a['resource_refs'] == ['TAG'] for a in trace['actions'])
    assert trace['actions'][0]['component_id'] == trace['actions'][1]['component_id']


def test_ambiguous_locator_is_ineligible(browser):
    # Both observed inputs match this locator. It must never be guessed into a PO.
    assert browser.page_objects.probe('input') is None
    assert not browser.page_objects.try_reuse('input', 'ambiguous-value', 'task')


def test_baseline_does_not_create_po_artifacts(tmp_path, monkeypatch):
    for flag in ('PO_TRACE_ENABLED', 'PO_GENERATION_ENABLED', 'PO_REUSE_ENABLED'):
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setenv('PO_DIRECTORY', str(tmp_path / 'baseline'))
    driver = PlaywrightDriver()
    assert driver.page_objects is None
    assert not (tmp_path / 'baseline').exists()
