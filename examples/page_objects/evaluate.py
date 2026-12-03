"""Real Chromium paired fixture evaluation, not a full AUT coverage benchmark.

Run from repository root: python -m examples.page_objects.evaluate --trials 5
"""
from __future__ import annotations
import argparse
import json
import time
from pathlib import Path
from types import SimpleNamespace

from core.page_objects import POConfig, PageObjectRuntime
from core.structured_observer import capture_structured_observer_snapshot
from infrastructure.browser_drivers import PlaywrightDriver
from strategies.form_ops import _apply_type_enter_recipes

FIXTURE = Path(__file__).with_name('components.html').resolve()


def run_trial(directory: Path, enabled: bool, budget: float = 30) -> dict:
    driver = PlaywrightDriver(headless=True, timeout_ms=3000)
    # Both variants use the same existing executor and network settle policy.
    # Local file fixture has no server requests; avoid waiting 500ms per key.
    driver._wait_networkidle = lambda *args, **kwargs: None
    driver.page_objects = PageObjectRuntime(driver, POConfig(True, True, True, str(directory))) if enabled else None
    ctx = SimpleNamespace(runtime=SimpleNamespace(browser=driver), _po_task_id='fixture-task')
    start = time.perf_counter()
    completed = 0
    observer_selectors = []
    try:
        # Use the same V8 precise-coverage protocol as docker/v8_coverage_adapter.py.
        cdp = driver.page.context.new_cdp_session(driver.page)
        cdp.send('Profiler.enable')
        cdp.send('Profiler.startPreciseCoverage', {'callCount': True, 'detailed': True})
        driver.page.goto(FIXTURE.as_uri())
        for index, value in enumerate(('alpha-example', 'beta-example')):
            if time.perf_counter() - start > budget:
                break
            snapshot = capture_structured_observer_snapshot(driver.page)
            inputs = [el for el in snapshot['elements'] if el['tag'] == 'input']
            selector = inputs[index]['selector']
            observer_selectors.append(selector)
            _apply_type_enter_recipes(ctx, [{'selector': selector, 'value': value}])
            if driver.page.locator('output').nth(index).inner_text() == value:
                completed += 1
        coverage = driver.page.evaluate('window.fixtureCoverage')
        raw_coverage = [script for script in cdp.send('Profiler.takePreciseCoverage')['result']
                        if script['url'] == FIXTURE.as_uri()]
        cdp.send('Profiler.stopPreciseCoverage')
        functions = [fn for script in raw_coverage for fn in script['functions']]
        ranges = [r for fn in functions for r in fn['ranges']]
        code_coverage = {'functions_total': len(functions),
                         'functions_covered': sum(fn['ranges'][0]['count'] > 0 for fn in functions),
                         'ranges_total': len(ranges),
                         'ranges_covered': sum(r['count'] > 0 for r in ranges)}
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'v8-coverage.json').write_text(json.dumps(raw_coverage, indent=2) + '\n')
        runtime = driver.page_objects
        entries = list(runtime.repository.entries.values()) if runtime else []
        successes = sum(e['successes'] for e in entries)
        failures = sum(e['failures'] for e in entries)
        return {'mode': 'po' if enabled else 'baseline', 'task_limit': 2,
                'budget_seconds': budget, 'completed': completed,
                'task_completion_rate': completed / 2, 'execution_seconds': time.perf_counter() - start,
                'po_generation_count': len(entries), 'reuse_successes': successes,
                'reuse_failures': failures, 'reuse_success_rate': successes / (successes + failures) if successes + failures else None,
                'observer_selectors': observer_selectors, 'llm_tokens': 0,
                'fixture_behavior_counters': coverage, 'fixture_code_coverage': code_coverage,
                'aut_code_coverage': None}
    finally:
        driver.close()


def evaluate(output: Path, trials: int) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    runs = []
    for trial in range(trials):
        # Alternate order to reduce systematic browser-start/cache bias.
        for enabled in ((False, True) if trial % 2 == 0 else (True, False)):
            result = run_trial(output / f'trial-{trial}' / ('po' if enabled else 'baseline'), enabled)
            result['trial'] = trial
            runs.append(result)
    failure_demo = run_failure_demo(output / 'failure-demo')
    report = {'fixture': 'components.html', 'trials': trials, 'runs': runs,
              'failure_demo': failure_demo,
              'manual_generation_accuracy': None,
              'limitations': 'Deterministic local fixture with V8 function/range coverage; no LLM, full planner or AUT/server coverage.'}
    (output / 'metrics.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def run_failure_demo(directory: Path) -> dict:
    driver = PlaywrightDriver(headless=True, timeout_ms=3000)
    driver._wait_networkidle = lambda *a, **kw: None
    driver.page_objects = PageObjectRuntime(driver, POConfig(True, True, True, str(directory)))
    ctx = SimpleNamespace(runtime=SimpleNamespace(browser=driver), _po_task_id='failure-demo-task')
    try:
        driver.page.goto(FIXTURE.as_uri())
        _apply_type_enter_recipes(ctx, [{'selector': '#tags-one', 'value': 'learn-value'}])
        driver.page.locator('#tags-two').evaluate("e => e.dataset.fail='once'")
        _apply_type_enter_recipes(ctx, [{'selector': '#tags-two', 'value': 'fallback-value'}])
        fallback_verified = driver.page.locator('#second output').inner_text() == 'fallback-value'
        entry = next(iter(driver.page_objects.repository.entries.values()))
        failures_before = entry['failures']
        _apply_type_enter_recipes(ctx, [{'selector': '#tags-two', 'value': 'next-value'}])
        return {'fallback_verified': fallback_verified, 'po_quarantined': entry['unreliable'],
                'replay_failures': entry['failures'],
                'failed_po_not_retried': entry['failures'] == failures_before == 1,
                'next_operation_verified': driver.page.locator('#second output').inner_text() == 'next-value',
                'fixture_behavior_counters': driver.page.evaluate('fixtureCoverage')}
    finally:
        driver.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--trials', type=int, default=5)
    parser.add_argument('--output', type=Path, default=Path('results/page_objects'))
    args = parser.parse_args()
    if args.trials < 1:
        parser.error('--trials must be positive')
    if args.output.exists() and any(args.output.iterdir()):
        parser.error('--output must be empty so previous POs cannot contaminate trials')
    report = evaluate(args.output, args.trials)
    print(json.dumps(report, indent=2))
