"""Disposable real 4gaBoards workflow evaluation, with independent API/SQL.

No historical artifacts/baselines are edited. Output must not exist. --live-model
uses the shared provider backend; otherwise the model is explicitly offline.
The baseline is a scripted observation callback, NOT autonomous agent exploration.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time
import traceback
import uuid

from agent_framework import ActionCommand
from core.page_objects import POConfig, PageObjectRuntime
from core.workflow_objects import WorkflowGenerator, ReplayPermit, digest
from core.workflow_persistence import ReadbackEvidence
from core.form_persistence import ProjectCreationPersistence, ListCreationPersistence
from examples.page_objects.workflow_fixtures import ReferenceBackend
from experiments.po_reuse.evaluate import Environment, request, write, DEFAULT_DOCKER
from infrastructure.browser_drivers import PlaywrightDriver


def sql_rows(env, family, title=None):
    table = {'project': 'project', 'list': 'list'}[family]
    parent = 'board_id::text' if family == 'list' else 'NULL'
    where = " WHERE name='" + title.replace("'", "''") + "'" if title is not None else ''
    return env.sql("SELECT COALESCE(json_agg(json_build_object('id',id::text,'name',name,'parent'," + parent + ")), '[]'::json) FROM " + table + where)


def prepare_task(driver, env, fixture, family, title, counters, *, board=0, expected=None):
    """AUT-specific live binding/evidence adapter, outside the generic generator."""
    page = driver.page
    start = env.base if family == 'project' else env.base + '/boards/' + str(fixture['boards'][board])
    page.goto(start)
    if family == 'project':
        # Home has TWO equally named buttons (sidebar and project region).
        # Scope to the actual observed project-region control; never choose first().
        opener = page.get_by_role('button', name='Add Project', exact=True).and_(
            page.locator('button[class*="Projects_addButton"]'))
        bindings = {'t0': opener, 't1': page.locator('form input[name="name"]'),
                    't2': page.locator('form button[type="submit"]')}
        recipe = [('click', 't0', None), ('fill', 't1', 'p0'), ('click', 't2', None)]
        reader = ProjectCreationPersistence
    else:
        opener = page.get_by_role('button', name=re.compile(r'^Add list$', re.I)).and_(
            page.locator('button[class*="Board_addListButton"]'))
        bindings = {'t0': opener, 't1': page.locator('form[class*="ListAdd_wrapper"] textarea[name="name"]:visible')}
        recipe = [('click', 't0', None), ('fill', 't1', 'p0'), ('press', 't1', None)]
        reader = ListCreationPersistence
    opener.wait_for()
    assert opener.count() == 1, 'Ambiguous observed task owner'

    def explore():
        counters['exploration_invocations'] += 1
        for action, target, ref in recipe:
            counters.setdefault('binding_observations',[]).append(dict(action=action,target=target,
                candidates=[e.evaluate('(e)=>({tag:e.tagName.toLowerCase(),type:e.type,visible:!!e.getClientRects().length})') for e in bindings[target].all()]))
            params = {'workflow_target': target}
            if ref:
                params['workflow_parameter'] = ref
            if action == 'press':
                params['key'] = 'Enter'
            assert driver.execute(ActionCommand('isolated-creation', action, params)).success

    adapter = ReadbackEvidence(lambda: reader(driver, start, {'name': expected or title}),
                               result_fact=family + '_created')
    return explore, dict(bindings=bindings, parameters={'p0': title}, aut=env.base,
                         adapters={'application': adapter}), adapter


def oracle(env, family, title, adapter, board_id=None):
    """Separate evaluation-only SQL plus an authenticated application readback."""
    rows = sql_rows(env, family, title)
    before = adapter.reader.initial_ids
    api = [r for r in adapter.reader._read() or [] if r.get('name') == title and str(r['id']) not in before]
    agreed = (len(rows) == len(api) == 1 and rows[0]['id'] == str(api[0]['id'])
              and rows[0]['id'] not in before and (family != 'list' or rows[0]['parent'] == str(board_id)))
    assert agreed, 'Independent API/SQL result mismatch or duplicate mutation'
    return dict(api_sql_agree=True, matched=rows, newly_created_count=1)


def run(output, docker='docker', port=3432, live_model=False, warm_runs=3, families=('project', 'list'), record_llm=False):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    env = Environment(docker, port, 'workflow-' + uuid.uuid4().hex[:10])
    driver = None
    stage = 'setup'
    results = {}
    manifest_files = ['core/workflow_objects.py', 'core/workflow_persistence.py', 'core/page_objects.py',
                      'core/form_persistence.py', 'infrastructure/browser_drivers.py', __file__]
    if record_llm:
        manifest_files.append('examples/page_objects/workflow_llm_audit.py')
    write(output / 'manifest.json', dict(record_llm=record_llm, model='live-provider' if live_model else 'offline-reference-backend',
        provider=os.getenv('LLM_PROVIDER', 'openai'), model_name=os.getenv('LLM_MODEL', 'provider-default'),
        families=list(families), warm_runs=warm_runs, baseline='scripted observation, not autonomous exploration',
        source_sha256={str(Path(f)): hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in manifest_files}))
    try:
        env.setup()
        stage = 'seed'
        fixture = env.seed()
        stage = 'bootstrap-authentication'
        token = request(env.base + '/api/access-tokens',
                        {'emailOrUsername': 'po-evaluation@selab.test', 'password': 'Evaluation!234'})['item']
        stage = 'browser-authentication'
        driver = PlaywrightDriver(headless=True, timeout_ms=8000)
        driver.page.context.add_cookies([
            dict(name='accessToken', value=token, url=env.base, sameSite='Strict'),
            dict(name='accessTokenVersion', value='1', url=env.base)])
        permit = ReplayPermit(digest(env.base), isolated=True)
        for family in families:
            folder = output / family
            config = POConfig(True, True, True, str(folder / 'po'), 'llm')
            owner = PageObjectRuntime(driver, config)
            driver.page_objects = owner
            backend = None if live_model else ReferenceBackend()
            if record_llm:
                from examples.page_objects.workflow_llm_audit import WorkflowAuditBackend
                if backend is None:
                    from core.llm_service import _build_backend
                    backend = _build_backend()
                backend = WorkflowAuditBackend(backend, folder / 'llm')
            owner.workflow.generator = WorkflowGenerator(backend)
            generator = owner.workflow.generator
            counters = {'exploration_invocations': 0}
            initial_ids = {r['id'] for r in sql_rows(env, family)}
            expected_titles = []
            events = []
            cold_title = 'Workflow ' + family + ' cold'
            stage = family + ':cold'
            explore, args, adapter = prepare_task(driver, env, fixture, family, cold_title, counters)
            tick = time.perf_counter()
            definitions = owner.workflow.operation(explore, **args)
            cold_seconds = time.perf_counter() - tick
            write(folder / 'cold-generation.json', dict(owner.workflow.last_report, model_calls=generator.calls,
                  seconds=cold_seconds))
            assert definitions, 'No grounded candidate'
            po = definitions[0]
            assert not owner.repository.match_workflow(po['name'], aut=env.base)
            events.append(dict(phase='cold', seconds=cold_seconds, model_calls=generator.calls,
                **oracle(env, family, cold_title, adapter, fixture['boards'][0])))
            expected_titles.append(cold_title)
            stage = family + ':controlled-validation'
            title = 'Workflow ' + family + ' validation'
            _, args, adapter = prepare_task(driver, env, fixture, family, title, counters)
            before_callbacks = counters['exploration_invocations']
            assert owner.workflow.replay(po, permit=permit, **args), owner.workflow.last_report
            assert owner.repository.entries[po['id']]['successes'] == 0
            assert counters['exploration_invocations'] == before_callbacks
            events.append(dict(phase='validation', **oracle(env, family, title, adapter, fixture['boards'][0])))
            expected_titles.append(title)
            pairs = []
            for trial in range(warm_runs):
                pair = {'trial': trial}
                # Alternate order; both arms navigate outside the measured scope,
                # execute the same 3 browser actions and use the same API/SQL oracle.
                for arm in (('baseline', 'reuse') if trial % 2 == 0 else ('reuse', 'baseline')):
                    stage = family + ':' + arm + ':' + str(trial)
                    title = 'Workflow ' + family + ' ' + arm + ' ' + str(trial)
                    board = trial % 2
                    explore, args, adapter = prepare_task(driver, env, fixture, family, title, counters, board=board)
                    if arm == 'baseline':
                        baseline = PageObjectRuntime(driver, POConfig(True, False, False, str(folder / 'baseline'), 'rules'))
                        driver.page_objects = baseline
                        tick = time.perf_counter()
                        baseline.workflow.operation(explore, **args)
                        seconds = time.perf_counter() - tick
                        assert baseline.workflow.last_report.get('observed_result')
                        assert baseline.workflow.generator.calls == 0
                        action_count = 3
                    else:
                        # Reload the actual persisted repository and retrieve by
                        # model-chosen semantic name. No in-memory candidate shortcut.
                        owner = PageObjectRuntime(driver, config)
                        driver.page_objects = owner
                        found = owner.repository.match_workflow(po['name'], aut=env.base)
                        assert len(found) == 1
                        po = found[0]
                        before_callbacks = counters['exploration_invocations']
                        tick = time.perf_counter()
                        assert owner.workflow.replay(po, permit=permit, **args), owner.workflow.last_report
                        seconds = time.perf_counter() - tick
                        assert counters['exploration_invocations'] == before_callbacks
                        assert owner.workflow.generator.calls == 0
                        action_count = len(po['steps'])
                    row = dict(phase=arm, trial=trial, seconds=seconds, browser_actions=action_count,
                        model_calls=0, **oracle(env, family, title, adapter, fixture['boards'][board]))
                    events.append(row)
                    pair[arm] = row
                    expected_titles.append(title)
                    write(folder / 'events.json', events)
                pairs.append(pair)
            # Negative: missing/incompatible binding must never create a resource.
            driver.page_objects = owner
            stage = family + ':negative-binding'
            before_rows = sql_rows(env, family)
            title = 'Workflow ' + family + ' forbidden-binding'
            _, args, _ = prepare_task(driver, env, fixture, family, title, counters)
            args['bindings']['t1'] = driver.page.locator('body')
            before_callbacks = counters['exploration_invocations']
            assert not owner.workflow.replay(po, permit=permit, **args)
            assert sql_rows(env, family) == before_rows
            assert counters['exploration_invocations'] == before_callbacks
            write(folder / 'negative-binding.json', dict(owner.workflow.last_report, mutation_count=0,
                  fallback_invocations=0))
            # Negative: browser/API mutation succeeds but the expected business
            # result does not correlate. It must not become successful reuse.
            stage = family + ':negative-result'
            title = 'Workflow ' + family + ' result-negative'
            _, args, _ = prepare_task(driver, env, fixture, family, title, counters, expected='Absent expected resource')
            before_successes = owner.repository.entries[po['id']]['successes']
            assert not owner.workflow.replay(po, permit=permit, **args)
            actual_rows = sql_rows(env, family, title)
            assert len(actual_rows) == 1
            assert owner.repository.entries[po['id']]['successes'] == before_successes
            assert counters['exploration_invocations'] == before_callbacks
            trace = json.loads((folder / 'po/traces' / (owner.workflow.last_report['source_trace_id'] + '.json')).read_text())
            assert all(a['execution_success'] for a in trace['actions'])
            assert any(e['kind'] == 'business' and e['phase'] == 'after' and not e['value'] for e in trace['evidence'])
            write(folder / 'negative-result.json', dict(owner.workflow.last_report, actual_rows=actual_rows,
                  all_actions_succeeded=True, false_success_rejected=True, fallback_invocations=0))
            expected_titles.append(title)
            final_rows = [r for r in sql_rows(env, family) if r['id'] not in initial_ids]
            assert sorted(r['name'] for r in final_rows) == sorted(expected_titles)
            assert owner.repository.entries[po['id']]['successes'] == warm_runs
            write(folder / 'example.workflow.json', po)
            result = dict(status='passed', po_name=po['name'], po_id=po['id'],
                source_actions=[a['action'] for a in po['source_index']['actions']],
                cold_model_calls=generator.calls, warm_model_calls=0, controlled_validations=1,
                successful_reuses=warm_runs, failed_reuses=2, successful_baselines=warm_runs,
                exploration_invocations=counters['exploration_invocations'],
                extra_or_duplicate_mutations=0, negative_result_rejected=True,
                baseline_mean_seconds=statistics.mean(p['baseline']['seconds'] for p in pairs),
                reuse_mean_seconds=statistics.mean(p['reuse']['seconds'] for p in pairs),
                cold_seconds=cold_seconds, browser_actions_per_task=len(po['steps']), pairs=pairs,
                limitation='Scripted baseline; no autonomous exploration speedup established')
            write(folder / 'result.json', result)
            results[family] = result
        report = dict(status='passed', aut='4gaBoards', model='live-provider' if live_model else 'offline-reference-backend',
            model_name=os.getenv('LLM_MODEL', 'provider-default'), independent_api_sql_agree=True, results=results,
            claim='Real workflow generation, persisted retrieval, parameterized reuse and failure rejection verified',
            limitation='No claim of autonomous planning speedup; same browser action count in baseline and reuse')
    except Exception as exc:
        report = dict(status='not-completed', aut='4gaBoards', exception_type=type(exc).__name__, stage=stage,
            model='live-provider' if live_model else 'offline-reference-backend', completed_families=results,
            stack=[dict(file=Path(f.filename).name, function=f.name, line=f.lineno) for f in traceback.extract_tb(exc.__traceback__)],
            browser_error_codes=re.findall(r'net::[A-Z_]+', str(exc)),
            strict_locator_ambiguity='strict mode violation' in str(exc))
        if 'counters' in locals(): report['binding_observations']=counters.get('binding_observations',[])
        if driver is not None and driver.page_objects is not None:
            report['workflow_report'] = dict(driver.page_objects.workflow.last_report)
            report['model_report'] = dict(driver.page_objects.workflow.generator.report)
        if isinstance(exc, subprocess.CalledProcessError):
            report['infrastructure_stderr'] = exc.stderr.decode(errors='replace')[-2000:]
    finally:
        if driver:
            driver.close()
        env.close()
    write(output / 'result.json', report)
    print(json.dumps({k: v for k, v in report.items() if k not in {'results', 'completed_families'}}, ensure_ascii=False))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--docker', default=DEFAULT_DOCKER if Path(DEFAULT_DOCKER).exists() else 'docker')
    parser.add_argument('--port', type=int, default=3432)
    parser.add_argument('--live-model', action='store_true')
    parser.add_argument('--record-llm', action='store_true', help='Save safe workflow messages and exact backend reply text')
    parser.add_argument('--warm-runs', type=int, default=3, choices=range(1, 11))
    parser.add_argument('--families', nargs='+', choices=['project', 'list'], default=['project', 'list'])
    args = parser.parse_args()
    raise SystemExit(0 if run(args.output, args.docker, args.port, args.live_model, args.warm_runs, args.families, args.record_llm)['status'] == 'passed' else 2)
