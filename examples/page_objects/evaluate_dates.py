"""Actual Chromium calendar evaluation. Steps come from fixture exploration."""
from __future__ import annotations
import argparse
import json
import statistics
from pathlib import Path
import time
from types import SimpleNamespace

from agent_framework import ActionCommand
from core.page_objects import POConfig, PageObjectRuntime
from core.structured_observer import capture_structured_observer_snapshot
from infrastructure.browser_drivers import PlaywrightDriver
from strategies.form_ops import _apply_date_picker_recipe

FIXTURE = Path(__file__).with_name('date_pickers.html').resolve()
DATES = ('2026-12-03', '2027-08-19')


def explore(driver, selector, value, task_id):
    """Original fixture task routine, independent of the learned definition.

    The observer supplies the anchor. The task routine uses the fixture's public
    accessibility contract and dispatches every step through the normal executor.
    """
    root = driver.page.locator(selector).locator('xpath=ancestor::fieldset')
    def issue(action, target, **params):
        # An exploration-only locator, deliberately different from replay binding.
        token = 'explore-'+str(time.monotonic_ns())
        target.evaluate('(e,t)=>e.setAttribute("data-explore-target",t)', token)
        try:
            return driver.execute(ActionCommand(task_id, action, {'selector': '[data-explore-target="'+token+'"]', **params}))
        finally:
            driver.page.locator('[data-explore-target="'+token+'"]').evaluate_all('(es)=>es.forEach(e=>e.removeAttribute("data-explore-target"))')
    issue('click', driver.page.locator(selector))
    issue('select_option', root.get_by_label('Year', exact=True), value=value[:4])
    issue('select_option', root.get_by_label('Month', exact=True), value=str(int(value[5:7])))
    issue('click', root.get_by_role('gridcell', name=value, exact=True))


def select(driver, selector, value, task_id):
    ctx = SimpleNamespace(runtime=SimpleNamespace(browser=driver), _po_task_id=task_id)
    return _apply_date_picker_recipe(ctx, selector, value,
                                     lambda goal: explore(driver, selector, value, goal))


def run(directory, enabled, fail=False):
    driver = PlaywrightDriver(headless=True, timeout_ms=1500)
    driver._wait_networkidle = lambda *a, **kw: None
    driver.page_objects = PageObjectRuntime(driver, POConfig(True, True, True, str(directory))) if enabled else None
    try:
        driver.page.goto(FIXTURE.as_uri())
        observed = capture_structured_observer_snapshot(driver.page)
        selectors = [e['selector'] for e in observed['elements'] if e['tag'] == 'input']
        outcomes = []
        start = time.perf_counter()
        for i, (selector, value) in enumerate(zip(selectors, DATES)):
            if fail and i == 1:
                driver.page.locator(selector).evaluate("e=>e.closest('fieldset').dataset.fail='once'")
            step_start = time.perf_counter()
            completed = select(driver, selector, value, 'calendar-task-'+str(i))
            outcomes.append({'selector': selector, 'target_date': value, 'completed': completed,
                             'seconds': time.perf_counter()-step_start,
                             'outcome': driver.page_objects.date_picker.last_outcome if enabled else 'original'})
        elapsed = time.perf_counter()-start
        entries = list(driver.page_objects.repository.entries.values()) if enabled else []
        report = {'enabled': enabled, 'tasks': outcomes, 'execution_seconds': elapsed,
                  'completed': sum(t['completed'] for t in outcomes), 'task_count': 2,
                  'generated': len(entries), 'generation_opportunities': 1 if enabled else 0,
                  'reuse_successes': sum(e['successes'] for e in entries),
                  'reuse_failures': sum(e['failures'] for e in entries),
                  'counters': driver.page.evaluate('calendarCoverage')}
        if fail:
            entry = entries[0]
            previous = entry['failures']
            report['next_operation_completed'] = select(driver, selectors[1], '2028-02-29', 'after-failure')
            report['quarantined'] = entry['unreliable']
            report['failed_po_not_retried'] = entry['failures'] == previous == 1
            report['after_failure_counters'] = driver.page.evaluate('calendarCoverage')
        directory.mkdir(parents=True, exist_ok=True)
        (directory/'run.json').write_text(json.dumps(report, indent=2)+'\n')
        return report
    finally:
        driver.close()


def evaluate(output, trials=5):
    if output.exists() and any(output.iterdir()):
        raise ValueError('Use an empty output directory')
    runs = []
    for trial in range(trials):
        for enabled in ((False, True) if trial%2 == 0 else (True, False)):
            result = run(output/f'trial-{trial}'/('po' if enabled else 'baseline'), enabled)
            result['trial'] = trial
            runs.append(result)
    learned = [r for r in runs if r['enabled']]
    reused = sum(r['reuse_successes'] for r in learned)
    attempts = reused + sum(r['reuse_failures'] for r in learned)
    summary = {'generation_success_rate': sum(r['generated'] > 0 for r in learned)/trials,
               'reuse_success_rate': reused/attempts if attempts else None,
               'reuse_attempts': attempts}
    for enabled, name in ((False, 'baseline'), (True, 'po')):
        paired = [r for r in runs if r['enabled'] == enabled]
        summary[name] = {'completed': sum(r['completed'] for r in paired),
                         'task_count': 2*trials,
                         'task_completion_rate': sum(r['completed'] for r in paired)/(2*trials),
                         'mean_execution_seconds': statistics.mean(r['execution_seconds'] for r in paired),
                         'mean_second_task_seconds': statistics.mean(r['tasks'][1]['seconds'] for r in paired)}
    report = {'runs': runs, 'summary': summary, 'failure_demo': run(output/'failure-demo', True, True),
              'scope': 'Two instances of one semantic fixture widget, different selectors and target dates; no cross-library generalization claim.'}
    (output/'metrics.json').write_text(json.dumps(report, indent=2)+'\n')
    return report

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=Path('results/date_picker_objects'))
    parser.add_argument('--trials', type=int, default=5)
    args=parser.parse_args()
    if args.trials<1:
        parser.error('--trials must be positive')
    print(json.dumps(evaluate(args.output,args.trials),indent=2))
