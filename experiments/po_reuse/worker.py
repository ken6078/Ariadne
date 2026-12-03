"""Run the unchanged exploration loop with process-local reuse ablations.

Invoked by evaluate.py, not by the normal launcher. No implementation files are
patched on disk. Events deliberately omit values, prompts, selectors and tokens.
"""
from __future__ import annotations

import argparse
import functools
import gzip
import hashlib
import json
import os
from pathlib import Path
import random
import time


def instrument(group, directory, seed):
    from core.component_memory import ComponentInteractionMemory
    from core.page_objects import PORepository, POGenerator, PageObjectRuntime
    from core.date_picker_objects import DatePickerGenerator
    from infrastructure.browser_drivers import PlaywrightDriver
    from playwright.sync_api import Page, Locator, ElementHandle, Keyboard, Mouse

    random.seed(seed)
    started = time.perf_counter()
    counters = {"browser_actions": 0, "javascript_evaluations": 0,
                "executor_commands": 0, "llm_calls": 0, "llm_tokens": 0}
    stream = (directory / 'events.jsonl').open('w', buffering=1)

    def event(kind, **fields):
        stream.write(json.dumps(dict(kind=kind, seconds=time.perf_counter()-started, **fields))+'\n')

    def wrap(cls, name, callback):
        original = getattr(cls, name)
        @functools.wraps(original)
        def call(*args, **kwargs):
            return callback(original, *args, **kwargs)
        setattr(cls, name, call)

    # Observe public browser API attempts in every arm. JS evaluations are a
    # separate count: some existing recipes mutate DOM via evaluate() and cannot
    # honestly be counted as one click/fill without changing their code.
    for cls in (Page, Locator, ElementHandle, Keyboard, Mouse):
        for name in ('click', 'dblclick', 'fill', 'type', 'press', 'select_option',
                     'check', 'uncheck', 'set_checked', 'goto', 'go_back', 'reload',
                     'drag_to', 'hover', 'insert_text', 'down', 'up', 'move', 'wheel'):
            if not hasattr(cls, name):
                continue
            def action(original, *args, _name=name, _cls=cls.__name__, **kwargs):
                counters['browser_actions'] += 1
                try:
                    result = original(*args, **kwargs)
                except Exception as exc:
                    event('browser_action', api=_cls+'.'+_name, success=False,
                          error_type=type(exc).__name__)
                    raise
                event('browser_action', api=_cls+'.'+_name, success=True)
                return result
            wrap(cls, name, action)
        for name in ('evaluate', 'evaluate_all', 'eval_on_selector', 'eval_on_selector_all'):
            if hasattr(cls, name):
                def javascript(original, *args, **kwargs):
                    counters['javascript_evaluations'] += 1
                    return original(*args, **kwargs)
                wrap(cls, name, javascript)

    def execute(original, driver, command):
        counters['executor_commands'] += 1
        tick = time.perf_counter()
        result = original(driver, command)
        event('executor', action=command.action_name, success=bool(result.success),
              duration=time.perf_counter()-tick)
        return result
    wrap(PlaywrightDriver, 'execute', execute)
    def start(original, driver):
        result = original(driver)
        token = os.environ.get('PO_EVAL_AUTH_TOKEN')
        if token and not getattr(driver, '_evaluation_authenticated', False):
            driver._handles.page.context.add_cookies([
                dict(name='accessToken', value=token, url=os.environ['AUT_ROOT_URL'], sameSite='Strict'),
                dict(name='accessTokenVersion', value='1', url=os.environ['AUT_ROOT_URL'])])
            driver._evaluation_authenticated = True
            event('initial_authenticated_context')
        return result
    wrap(PlaywrightDriver, 'start', start)

    browser_coverage = {}
    def close(original, driver):
        handles = getattr(driver, '_handles', None)
        if handles is not None:
            try:
                payload = handles.page.evaluate('() => window.__coverage__ || {}')
                for key, file in payload.items():
                    old = browser_coverage.setdefault(key, file)
                    for category in ('s', 'f'):
                        for counter, hits in file.get(category, {}).items():
                            old[category][counter] = max(old[category].get(counter, 0), hits)
                    for counter, hits in file.get('b', {}).items():
                        old['b'][counter] = [max(a, b) for a, b in zip(old['b'].get(counter, [0]*len(hits)), hits)]
                with gzip.open(directory/'browser-coverage.json.gz', 'wt') as output:
                    json.dump(browser_coverage, output)
                event('browser_version', version=handles.page.context.browser.version)
            except Exception as exc:
                event('coverage_capture_failure', error_type=type(exc).__name__)
        return original(driver)
    wrap(PlaywrightDriver, 'close', close)

    def suggest(original, memory, signature):
        result = None if group == 'A' else original(memory, signature)
        event('memory_suggestion', hit=result is not None,
              component_kind=signature.kind, recipe=result.recipe_type if result else None)
        return result
    wrap(ComponentInteractionMemory, 'suggest', suggest)
    for name in ('remember_success', 'remember_failure'):
        def remember(original, memory, signature, recipe, *args, _name=name, **kwargs):
            event('memory_'+_name, component_kind=signature.kind, recipe=recipe,
                  disabled=group == 'A')
            if group != 'A':
                return original(memory, signature, recipe, *args, **kwargs)
        wrap(ComponentInteractionMemory, name, remember)

    def generation(original, trace):
        tick = time.perf_counter()
        result = original(trace)
        event('generation', trace_id=trace.get('id'), generated=result is not None,
              duration=time.perf_counter()-tick)
        return result
    # DatePicker dispatch invokes its own generator; count only that inner call.
    type_generate = POGenerator.generate
    def generate(trace):
        if trace.get('component_type') == 'date-picker':
            return type_generate(trace)
        return generation(type_generate, trace)
    POGenerator.generate = staticmethod(generate)
    DatePickerGenerator.generate = staticmethod(functools.partial(generation, DatePickerGenerator.generate))

    def replay(original, repository, po_id, success, *args, **kwargs):
        event('po_replay', po_id=po_id, success=bool(success), fallback_expected=not success)
        return original(repository, po_id, success, *args, **kwargs)
    wrap(PORepository, 'replay_result', replay)
    def reuse(original, runtime, *args, **kwargs):
        tick = time.perf_counter()
        success = original(runtime, *args, **kwargs)
        event('po_lookup', success=bool(success), duration=time.perf_counter()-tick)
        return success
    wrap(PageObjectRuntime, 'try_reuse', reuse)

    # Count provider-reported usage, never character/token estimates. The current
    # experiment runs rules-only; this hook also supports subsequent OpenAI runs.
    from openai.resources.chat.completions import Completions
    def completion(original, *args, **kwargs):
        counters['llm_calls'] += 1
        response = original(*args, **kwargs)
        usage = getattr(response, 'usage', None)
        if usage is None:
            counters['llm_tokens'] = None
        elif counters['llm_tokens'] is not None:
            counters['llm_tokens'] += usage.total_tokens
        event('llm_usage', total_tokens=getattr(usage, 'total_tokens', None))
        return response
    wrap(Completions, 'create', completion)
    return counters, event, stream


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--group', choices=['A', 'B', 'C'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    counters, event, stream = instrument(args.group, args.output, args.seed)
    import main as agent
    # Keep global knowledge files out of every trial, including seed URLs.
    agent.KNOWLEDGE_BASE_DIR = str(args.output / 'knowledge')
    build_context = agent._build_context
    def authenticated_context():
        ctx = build_context()
        # Authentication is an initial-state fixture, equal in every arm. Avoid
        # asking the login discovery strategy to log in an already signed-in user.
        if os.environ.get('PO_EVAL_AUTH_TOKEN'):
            ctx._has_authenticated = True
            ctx._current_role = 'admin'
        return ctx
    agent._build_context = authenticated_context
    start = time.perf_counter()
    exit_code = None
    try:
        exit_code = agent.run()
    finally:
        event('worker_end', exit_code=exit_code)
        counters.update(execution_seconds=time.perf_counter()-start, exit_code=exit_code)
        (args.output/'worker.json').write_text(json.dumps(counters, indent=2)+'\n')
        stream.close()
    return exit_code or 0


if __name__ == '__main__':
    raise SystemExit(main())
