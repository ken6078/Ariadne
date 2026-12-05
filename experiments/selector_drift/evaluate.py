"""Randomized paired production main.run trials against disposable Docker 4gaBoards."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time
from experiments.po_reuse.evaluate import Environment, request, write, coverage_summary
from experiments.selector_drift.worker import SCENARIOS, VALID, REBIND

ROOT = Path(__file__).resolve().parents[2]


class TrialEnvironment(Environment):
    def cmd(self, *args, data=None):
        # Only the disposable app is stopped. Its entire database is restored
        # after shutdown, so a long graceful-exit window has no validity benefit.
        if args == ('stop', self.app):
            args = ('stop', '--time', '1', self.app)
        return super().cmd(*args, data=data)



def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--trials', type=int, default=10)
    p.add_argument('--groups', nargs='+', choices=list('ABCD'), default=list('ABCD'))
    p.add_argument('--scenarios', nargs='+', choices=SCENARIOS, default=SCENARIOS)
    p.add_argument('--shared-fixture', type=Path, help='Reuse a retained SQL snapshot and seed.json')
    p.add_argument('--pilot', action='store_true', help='Exclude from confirmatory results')
    p.add_argument('--seed', type=int, default=20261204)
    p.add_argument('--port', type=int, default=3370)
    p.add_argument('--docker', default='docker')
    p.add_argument('--prefix', default='covweb-selector-drift')
    args = p.parse_args()
    if args.trials < 10 and not args.pilot:
        p.error('At least 10 paired trials are required; use --pilot for diagnostics')
    if args.groups != list('ABCD') and not args.pilot:
        p.error('Confirmatory collection requires all four arms')
    out = args.output.resolve()
    if out.exists() and any(out.iterdir()):
        p.error('Use an empty output directory')
    out.mkdir(parents=True, exist_ok=True)
    environment = TrialEnvironment(args.docker, args.port, args.prefix)
    source_paths = sorted(set([Path('main.py'), *Path('core').glob('*.py'),
        *Path('agent_framework').glob('*.py'), *Path('infrastructure').glob('*.py'),
        Path('strategies/dropdown_tasks.py'), *[Path('experiments/selector_drift') / name for name in ['__init__.py','evaluate.py','worker.py','runtime.py']],
        *Path('experiments/selector_drift').glob('*.json'),
        *Path('experiments/context_po/baseline').glob('*.py'),
        Path('experiments/po_reuse/worker.py'), Path('experiments/dropdown_po/worker.py')]))
    manifest = dict(status='preflight', started_utc=datetime.now(timezone.utc).isoformat(),
        application='Docker 4gaBoards 3.1.9-coverage', pipeline='main.run task-conditioned rules planner',
        pilot=args.pilot, trials=args.trials, disposable_app_stop_timeout_seconds=1, scenarios=args.scenarios, seed=args.seed,
        order=[], source_hashes={str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in source_paths},
        unchanged_policy_sources={str(p): hashlib.sha256(p.read_bytes()).hexdigest()==hashlib.sha256(
            subprocess.run(['git','show','HEAD:'+str(p)],check=True,capture_output=True).stdout).hexdigest()
            for p in map(Path,['core/po_context.py','core/dropdown_objects.py','core/page_objects.py','core/date_picker_objects.py','core/component_memory.py'])},
        groups={g:json.loads((Path(__file__).parent/(g+'.json')).read_text()) for g in args.groups})
    write(out/'manifest.json', manifest)
    runs = []
    try:
        manifest['image'] = environment.cmd('image','inspect','agentoccam/4gaboards:3.1.9-coverage',
                                          '--format','{{.Id}}').decode().strip()
        environment.setup()
        if args.shared_fixture:
            spec = json.loads((args.shared_fixture/'seed.json').read_text())
            with gzip.open(args.shared_fixture/'initial-database.sql.gz','rb') as f:
                dump = f.read()
        else:
            spec = environment.seed()
            dump = environment.cmd('exec','-e','PGPASSWORD=notpassword',environment.db,'pg_dump',
                '-U','postgres','-d','4gaBoards','--clean','--if-exists','--no-owner','--no-privileges')
        write(out/'seed.json', spec)
        with gzip.open(out/'initial-database.sql.gz','wb') as f:
            f.write(dump)
        manifest['snapshot_sha256'] = hashlib.sha256(dump).hexdigest()
        tasks = [dict(goal='Move '+label+' seed card to Done', start_url=environment.base+'/cards/'+card,
                      component_label='Move Card To List', option='Done')
                 for label,card in zip(('Alpha','Beta'),spec['cards'])]
        write(out/'goals.json', tasks)
        targets = {t['card_id']:t['target_list_id'] for t in spec['tasks'] if t['family']=='Dropdown'}
        rng = random.Random(args.seed)
        pairs = [(s,t) for s in args.scenarios for t in range(args.trials)]
        rng.shuffle(pairs)
        manifest['status'] = 'running'
        for scenario, trial in pairs:
            order = list(args.groups); rng.shuffle(order)
            manifest['order'].append(dict(scenario=scenario,trial=trial,groups=order))
            write(out/'manifest.json', manifest)
            for group in order:
                directory = out/scenario/f'trial-{trial}'/group
                directory.mkdir(parents=True)
                environment.reset(dump)
                initial = environment.state()
                write(directory/'initial-state.json', initial)
                token = request(environment.base+'/api/access-tokens',
                    {'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item']
                settings = dict(AUT_NAME='4gaboards', AUT_ROOT_URL=environment.base,
                    MAX_AGENT_STEPS='20', TIMEOUT_MIN='5', ENABLE_PLAYWRIGHT='1',
                    PLAYWRIGHT_HEADLESS='1', SHOW_BROWSER='0', HEADED_MODE='0', PY_AGENT_HEADLESS='1',
                    PLAYWRIGHT_TIMEOUT_MS='3000', PLAYWRIGHT_SLOW_MO='0',
                    ENABLE_KNOWLEDGE_PERSISTENCE='0', ENABLE_SEED_URLS='0', ENABLE_AUTH_BOOTSTRAP='0',
                    LLM_CLASSIFY='0', LLM_FILL='0', ENABLE_LLM_DIAGNOSTIC='0', ENABLE_LLM_ISP='0',
                    LLM_PROVIDER='openai', EXPERIMENT_GROUP=group, PYTHONHASHSEED=str(args.seed+trial),
                    PO_DIRECTORY=str(directory/'po'), RESULTS_ROOT_DIR=str(directory/'agent'),
                    RESULTS_RUN_BASENAME='evaluation', RESULTS_DAY='trial', RESULTS_ALIAS_SCOPE='none',
                    BLACKBOX_COVERAGE_OUTPUT=str(directory/'coverage-agent.json'),
                    ISTANBUL_COVERAGE_URL=environment.coverage.removesuffix('/coverage'),
                    DROPDOWN_TASK_FILE=str(out/'goals.json'), DROPDOWN_EVAL_OUTPUT=str(directory),
                    DROPDOWN_EVAL_DOCKER=args.docker, DROPDOWN_EVAL_PREFIX=args.prefix,
                    TRIAL=str(trial), CAPTURE_STEP_SCREENSHOTS='0', FAULT_SCENARIO=scenario,
                    **manifest['groups'][group]['environment'])
                write(directory/'configuration.json', settings)
                env = dict(os.environ, **settings, PO_EVAL_AUTH_TOKEN=token,
                           OPENAI_API_KEY='',GEMINI_API_KEY='')
                tick = time.perf_counter()
                timed_out = False
                with (directory/'agent.log').open('w') as log:
                    try:
                        process = subprocess.run([sys.executable,'-m','experiments.selector_drift.worker'],
                            cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=180)
                        code = process.returncode
                    except subprocess.TimeoutExpired:
                        code = None; timed_out = True
                elapsed = time.perf_counter()-tick
                final = environment.state()
                write(directory/'final-state.json', final)
                coverage = request(environment.coverage+'/object')
                browser = directory/'browser-coverage.json.gz'
                if browser.exists():
                    with gzip.open(browser,'rt') as f:
                        coverage.update({'browser/'+k:v for k,v in json.load(f).items()})
                with gzip.open(directory/'coverage.json.gz','wt') as f:
                    json.dump(coverage,f)
                def load(name, default):
                    path = directory/name
                    return json.loads(path.read_text()) if path.exists() else default
                events = [json.loads(x) for x in (directory/'events.jsonl').read_text().splitlines()] if (directory/'events.jsonl').exists() else []
                phases = [e for e in events if e['kind']=='dropdown_task']
                worker = load('worker.json',{})
                boundary = load('primary-boundary.json',{})
                beta = spec['cards'][1]
                def correct(state, card):
                    return any(c['id']==card and c['list_id']==targets[card] for c in state.get('cards',[]))
                db_phases = [correct(load(label+'-database.json',{}),card)
                             for label,card in zip(('Alpha','Beta'),spec['cards'])]
                primary_db = correct(boundary.get('database',{}), beta)
                reported = boundary.get('reported_success',False)
                valid = scenario in VALID
                outcome = phases[1].get('po_outcome') or {} if len(phases)>1 else {}
                repo = load('Beta-repository.json',{})
                row = dict(scenario=scenario,trial=trial,group=group,exit_code=code,timed_out=timed_out,
                    phases=phases, database_verified=db_phases,
                    final_database_verified=[correct(final,card) for card in spec['cards']],
                    task_complete=bool(len(phases)==2 and all(db_phases) and
                        all(correct(final,card) for card in spec['cards']) and all(x['completed'] for x in phases)),
                    cold_complete=bool(phases and phases[0]['completed'] and db_phases[0]),
                    reuse_attempts=sum(e['kind']=='po_replay' for e in events),
                    primary_reported=reported, primary_database_correct=primary_db,
                    primary_success=bool(reported and primary_db and valid),
                    po_reuse_success=bool(group!='A' and reported and primary_db and valid),
                    false_acceptance=bool(reported and (not primary_db or not valid)),
                    sql_false_acceptance=bool(reported and not primary_db),
                    semantic_false_acceptance=bool(reported and not valid and scenario!='persistence_failure'),
                    false_rejection=bool(valid and not reported),
                    failure_detected=bool(not valid and not reported),
                    fallback_attempted=bool(len(phases)>1 and (outcome.get('fallback') or
                        phases[1]['provenance'].get('memory_fallback') or
                        (group!='A' and not reported and outcome.get('persistence')!='uncertain'))),
                    fallback_recovered=bool(not reported and len(phases)>1 and phases[1]['completed'] and db_phases[1]),
                    dynamic_rebound=bool(outcome.get('dynamic_rebound') and reported and primary_db),
                    global_quarantines=sum(bool(e.get('unreliable')) for e in repo.values()),
                    scoped_exclusions=sum(bool(b.get('retry_after')) for e in repo.values() for b in e.get('bindings',{}).values()),
                    browser_actions=worker.get('browser_actions'), executor_commands=worker.get('executor_commands'),
                    llm_calls=worker.get('llm_calls'), llm_tokens=worker.get('llm_tokens'),
                    execution_seconds=elapsed, coverage=coverage_summary(coverage),
                    planner_calls=sum(e['kind']=='planner' for e in events),
                    feedback_calls=sum(e['kind']=='feedback' for e in events),
                    initial_state_sha256=hashlib.sha256(json.dumps(initial,sort_keys=True).encode()).hexdigest())
                write(directory/'metrics.json',row)
                runs.append(row); write(out/'runs.json',runs)
                print(json.dumps({k:row[k] for k in ['scenario','trial','group','exit_code','cold_complete','task_complete','primary_success','execution_seconds']}),flush=True)
                if code != 0 or len(phases)!=2 or not row['cold_complete']:
                    raise RuntimeError('Invalid integration run; retained evidence at '+str(directory))
        manifest['status'] = 'collected'
    except Exception as exc:
        manifest.update(status='blocked' if not runs else 'integration-failed',
                        error=type(exc).__name__+': '+str(exc))
        raise
    finally:
        manifest['source_unchanged'] = all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h
                                          for p,h in manifest['source_hashes'].items())
        manifest['finished_utc'] = datetime.now(timezone.utc).isoformat()
        environment.close()
        write(out/'manifest.json',manifest)


if __name__ == '__main__':
    main()
