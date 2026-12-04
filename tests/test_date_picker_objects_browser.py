"""Actual Chromium end-to-end calendar evidence, failure and reuse tests."""
import json

import pytest

from agent_framework import ActionCommand
from core.page_objects import POConfig, PageObjectRuntime
from examples.page_objects.evaluate_dates import FIXTURE, DATES, explore, select
from infrastructure.browser_drivers import PlaywrightDriver


@pytest.fixture
def browser(tmp_path):
    driver = PlaywrightDriver(headless=True, timeout_ms=600)
    driver._wait_networkidle = lambda *a, **kw: None
    driver.page_objects = PageObjectRuntime(driver, POConfig(True, True, True, str(tmp_path)))
    driver.page.goto(FIXTURE.as_uri())
    yield driver
    driver.close()


def learn(browser):
    assert select(browser, '#depart-on', DATES[0], 'learn')
    entries = list(browser.page_objects.repository.entries.values())
    assert len(entries) == 1
    return entries[0]


def test_generate_discover_rebind_replay_and_validate(browser, tmp_path):
    entry = learn(browser)
    assert select(browser, '#homecoming', DATES[1], 'reuse')
    assert browser.page_objects.date_picker.last_outcome['replayed']
    assert browser.page.locator('#homecoming').input_value() == DATES[1]
    assert entry['successes'] == 1
    assert [s['target'] for s in entry['definition']['steps']] == ['anchor', 'year', 'month', 'date']
    data = '\n'.join(p.read_text() for p in tmp_path.rglob('*') if p.is_file())
    assert all(d not in data for d in DATES)
    assert '#depart-on' not in json.dumps(entry['definition'])
    assert '#homecoming' not in json.dumps(entry['definition'])
    assert browser.page.locator('[data-po-live-binding]').count() == 0
    traces = [json.loads(p.read_text()) for p in (tmp_path/'traces').glob('*.json')]
    assert len(traces) == 2 and all(t['accepted'] for t in traces)
    assert all(a['validated'] for t in traces for a in t['actions'])


def test_failed_selection_falls_back_and_quarantine_survives_reload(browser, tmp_path):
    entry = learn(browser)
    browser.page.locator('#return').evaluate("e=>e.dataset.fail='once'")
    assert select(browser, '#homecoming', DATES[1], 'fail')
    assert browser.page_objects.date_picker.last_outcome['fallback']
    assert entry['failures'] == 1 and not entry['unreliable']
    traces = [json.loads(p.read_text()) for p in (tmp_path/'traces').glob('*.json')]
    rejected = [t for t in traces if not t['accepted']]
    assert len(rejected) == 1 and not rejected[0]['actions'][-1]['validated']
    browser.page_objects = PageObjectRuntime(browser, POConfig(False, False, True, str(tmp_path)))
    assert select(browser, '#homecoming', '2028-02-29', 'next')
    entry = next(iter(browser.page_objects.repository.entries.values()))
    assert entry['failures'] == 1 and entry['successes'] == 1


def test_reuse_only_reloads_and_binds(browser, tmp_path):
    learn(browser)
    browser.page.goto(FIXTURE.as_uri())
    browser.page_objects = PageObjectRuntime(browser, POConfig(False, False, True, str(tmp_path)))
    assert select(browser, '#homecoming', '2029-11-23', 'persisted')
    entry = next(iter(browser.page_objects.repository.entries.values()))
    assert entry['successes'] == 1 and len(entry['generation_history']) == 1


def test_record_only_and_incomplete_task_boundaries(browser, tmp_path):
    browser.page_objects = PageObjectRuntime(browser, POConfig(True, False, False, str(tmp_path)))
    runtime = browser.page_objects.date_picker
    def incomplete():
        browser.execute(ActionCommand('partial', 'click', {'selector': '#depart-on'}))
    assert not runtime.select_date('#depart-on', DATES[0], 'partial', incomplete)
    assert not browser.page_objects.repository.entries
    traces = [json.loads(p.read_text()) for p in (tmp_path/'traces').glob('*.json')]
    assert len(traces) == 1 and not traces[0]['accepted']
    # A new task cannot inherit the unfinished opening from the previous task.
    assert select(browser, '#depart-on', DATES[0], 'next-task')
    assert not browser.page_objects.repository.entries


def test_ambiguous_component_and_sensitive_sibling_never_generate(browser):
    learn(browser)
    rt = browser.page_objects.date_picker
    assert rt.probe('input', DATES[1]) is None
    browser.page.locator('#return').evaluate("e=>e.insertAdjacentHTML('beforeend','<input type=password>')")
    assert select(browser, '#homecoming', DATES[1], 'private')
    assert not rt.last_outcome['replayed']
    assert next(iter(browser.page_objects.repository.entries.values()))['successes'] == 0


def test_missing_replay_target_falls_back_without_invented_recovery(browser):
    entry = learn(browser)
    # Structure still matches, but the current component cannot bind one observed
    # parameter. Original exploration supplies the only recovery behavior.
    browser.page.locator('#return select[aria-label=Year] option[value="2027"]').evaluate('e=>e.remove()')
    calls = []
    def original():
        calls.append(True)
        browser.page.locator('#return select[aria-label=Year]').evaluate("e=>e.add(new Option('2027','2027'))")
        explore(browser, '#homecoming', DATES[1], 'fallback')
    assert browser.page_objects.date_picker.select_date('#homecoming', DATES[1], 'fallback', original)
    assert calls == [True] and entry['failures'] == 1


def test_unrelated_action_and_task_mismatch_are_rejected(browser):
    runtime = browser.page_objects.date_picker
    def mixed():
        explore(browser, '#homecoming', DATES[1], 'other-task')
    assert not runtime.select_date('#depart-on', DATES[0], 'expected-task', mixed)
    assert not browser.page_objects.repository.entries


def test_failed_api_evidence_prevents_generation(browser, monkeypatch, tmp_path):
    from types import SimpleNamespace
    execute = browser._execute
    def with_failed_request(command):
        result = execute(command)
        if command.action_name == 'select_option':
            result.extra = {'api_requests': [SimpleNamespace(failed=False, status=500)]}
        return result
    monkeypatch.setattr(browser, '_execute', with_failed_request)
    # The visible date alone cannot make a failed execution trace eligible.
    assert not select(browser, '#depart-on', DATES[0], 'api-error')
    assert not browser.page_objects.repository.entries
    trace = json.loads(next((tmp_path/'traces').glob('*.json')).read_text())
    assert not trace['accepted']
    assert not trace['actions'][1]['validated']


def test_harmless_structural_addition_reuses_after_validation(browser):
    entry = learn(browser)
    browser.page.locator('#return').evaluate("e=>e.insertAdjacentHTML('beforeend','<span>Extra structure</span>')")
    assert select(browser, '#homecoming', DATES[1], 'different')
    assert browser.page_objects.date_picker.last_outcome['replayed']
    assert not browser.page_objects.date_picker.last_outcome['fallback']
    assert entry['successes'] == 1 and entry['failures'] == 0
