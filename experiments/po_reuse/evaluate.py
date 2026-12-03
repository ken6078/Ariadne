"""Controlled three-arm real-AUT evaluation, using disposable Docker resources.

python -m experiments.po_reuse.evaluate --output docs/experiments/po_reuse/raw
The named production benchmark containers are inspected, never reset or stopped.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
IMPLEMENTATIONS = ['main.py', 'core/component_memory.py', 'core/page_objects.py',
                   'core/date_picker_objects.py', 'strategies/form_ops.py',
                   'infrastructure/browser_drivers.py']
DEFAULT_DOCKER = '/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe'


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True)+'\n')


def request(url, data=None, token=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer '+token
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers=headers)
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.load(response)


def ready(url, timeout=90):
    deadline = time.monotonic()+timeout
    last = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except Exception as exc:
            last = type(exc).__name__
        time.sleep(1)
    raise RuntimeError('AUT not ready: '+str(last))


def coverage_summary(data):
    result = {}
    # Server/browser scopes remain separate and a combined result is also saved.
    for scope, files in [('combined', list(data.values())),
                         ('server', [v for k, v in data.items() if not k.startswith('browser/')]),
                         ('browser', [v for k, v in data.items() if k.startswith('browser/')])]:
        lines = {}
        statements, branches, functions = [], [], []
        for index, file in enumerate(files):
            for key, hits in file.get('s', {}).items():
                statements.append(hits)
                line = file['statementMap'][key]['start']['line']
                lines[index, line] = max(lines.get((index, line), 0), hits)
            branches.extend(hit for hits in file.get('b', {}).values() for hit in hits)
            functions.extend(file.get('f', {}).values())
        result[scope] = {name: dict(covered=sum(v > 0 for v in values), total=len(values),
                                   rate=sum(v > 0 for v in values)/len(values) if values else None)
                         for name, values in [('statements', statements), ('lines', list(lines.values())),
                                               ('branches', branches), ('functions', functions)]}
    return result


class Environment:
    def __init__(self, docker, port, prefix):
        self.docker, self.port, self.prefix = docker, port, prefix
        self.db, self.app, self.network = prefix+'-db', prefix+'-app', prefix+'-net'
        self.base = f'http://localhost:{port}'
        self.coverage = f'http://localhost:{port+5}/coverage'
        self.created = []

    def cmd(self, *args, data=None):
        return subprocess.run([self.docker, *args], input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=True, timeout=120).stdout

    def sql(self, query):
        raw = self.cmd('exec', '-e', 'PGPASSWORD=notpassword', self.db, 'psql', '-U',
                       'postgres', '-d', '4gaBoards', '-At', '-c', query)
        return json.loads(raw.decode().strip().splitlines()[-1])

    def setup(self):
        # Never adopt or remove a preexisting named resource.
        existing = self.cmd('ps', '-a', '--format', '{{.Names}}').decode().splitlines()
        if self.app in existing or self.db in existing:
            raise RuntimeError('Resource prefix already exists; choose another prefix')
        self.cmd('network', 'create', self.network)
        self.created.append(('network', self.network))
        self.cmd('run', '-d', '--name', self.db, '--network', self.network,
                 '--network-alias', 'db', '--tmpfs', '/var/lib/postgresql/data',
                 '-e', 'POSTGRES_DB=4gaBoards', '-e', 'POSTGRES_PASSWORD=notpassword',
                 'postgres:16-alpine')
        self.created.append(('container', self.db))
        for _ in range(45):
            try:
                self.cmd('exec', self.db, 'pg_isready', '-U', 'postgres', '-d', '4gaBoards')
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        self.cmd('run', '-d', '--name', self.app, '--network', self.network,
                 '-p', f'{self.port}:1337', '-p', f'{self.port+5}:6969',
                 '-e', 'BASE_URL='+self.base, '-e', 'SECRET_KEY=po-evaluation-local-test-secret',
                 '-e', 'DATABASE_URL=postgresql://postgres:notpassword@db/4gaBoards',
                 '-e', 'NODE_ENV=production', '-e', 'SOURCE_COVERAGE_PORT=6969',
                 'agentoccam/4gaboards:3.1.9-coverage')
        self.created.append(('container', self.app))
        # The shipped image's legacy default-user seed references a removed
        # column. Migrations finish before that seed fails. Starting again uses
        # the initialized schema and the existing startup script skips seeding.
        self.initialization_log = ''
        deadline = time.monotonic()+90
        restarted = False
        while time.monotonic() < deadline:
            status = self.cmd('inspect', self.app, '--format', '{{.State.Status}}').decode().strip()
            if status == 'exited' and not restarted:
                logs = subprocess.run([self.docker, 'logs', self.app], capture_output=True,
                                      check=True, timeout=30)
                self.initialization_log = (logs.stdout+logs.stderr).decode(errors='replace')
                self.cmd('start', self.app)
                restarted = True
            try:
                ready(self.base, timeout=2)
                break
            except RuntimeError:
                pass
        else:
            raise RuntimeError('Disposable AUT failed initialization')

    def seed(self):
        # Public API is setup only; the agent receives no routes, recipes or plans.
        token = request(self.base+'/api/register',
                        {'email': 'po-evaluation@selab.test', 'password': 'Evaluation!234',
                         'name': 'PO Evaluation', 'policy': True})['item']
        self.sql("UPDATE user_account SET is_admin=true WHERE email='po-evaluation@selab.test'; SELECT '{}'::json")
        boards, cards, tasks = [], [], []
        for label in ('Alpha', 'Beta'):
            project = request(self.base+'/api/projects', {'name': 'Evaluation '+label}, token)['item']
            board = request(self.base+f"/api/projects/{project['id']}/boards",
                            {'name': label, 'position': 65535, 'isGithubConnected': False}, token)['item']
            lists = [request(self.base+f"/api/boards/{board['id']}/lists",
                             {'name': name, 'position': (i+1)*65535, 'isCollapsed': False}, token)['item']
                     for i, name in enumerate(('Todo', 'Done'))]
            card = request(self.base+f"/api/lists/{lists[0]['id']}/cards",
                           {'name': label+' evaluation card', 'position': 65535}, token)['item']
            boards.append(board['id'])
            cards.append(card['id'])
            tasks.extend([
                dict(id='date-'+label, family='DatePicker', card_id=card['id'],
                     criterion='Seeded card has a persisted non-null dueDate'),
                dict(id='dropdown-'+label, family='Dropdown', card_id=card['id'],
                     target_list_id=lists[1]['id'], criterion='Seeded card persisted in Done list'),
                dict(id='form-'+label, family='Multi-step Form', board_id=board['id'],
                     seed_card_id=card['id'], criterion='New card with nonempty description on this board'),
            ])
        return dict(boards=boards, cards=cards, tasks=tasks)

    def state(self):
        return self.sql('''SELECT json_build_object(
          'cards',COALESCE((SELECT json_agg(json_build_object('id',id::text,
            'board_id',board_id::text,'list_id',list_id::text,'due_date',due_date,
            'has_description',length(COALESCE(description,''))>0)) FROM card),'[]'::json),
          'boards',COALESCE((SELECT json_agg(id::text ORDER BY id) FROM board),'[]'::json))''')

    def reset(self, dump):
        self.cmd('stop', self.app)
        self.cmd('exec', '-i', '-e', 'PGPASSWORD=notpassword', self.db,
                 'psql', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', '-d', '4gaBoards', data=dump)
        self.cmd('start', self.app)
        ready(self.base)
        ready(self.coverage+'/object')
        # Reset after readiness so each run starts with the same zero counters.
        request(self.coverage+'/reset')

    def close(self):
        for kind, name in reversed(self.created):
            try:
                self.cmd('rm' if kind == 'container' else 'network',
                         '-f' if kind == 'container' else 'rm', name)
            except Exception:
                pass


def score(tasks, final):
    cards = {c['id']: c for c in final['cards']}
    result = []
    for task in tasks:
        card = cards.get(task.get('card_id'))
        if task['family'] == 'DatePicker':
            success = bool(card and card['due_date'])
        elif task['family'] == 'Dropdown':
            success = bool(card and card['list_id'] == task['target_list_id'])
        else:
            success = any(c['board_id'] == task['board_id'] and c['id'] != task['seed_card_id']
                          and c['has_description'] for c in cards.values())
        result.append(dict(task_id=task['id'], completed=success))
    return result


def run_arm(environment, directory, group, trial, budget, task_spec, shared_env):
    directory.mkdir(parents=True)
    env = dict(os.environ)
    # All overrides are explicit and equal except the three PO flags and arm.
    env.update(shared_env)
    # Equivalent authenticated initial conditions; no login/credential discovery
    # is part of these widget tasks. The token is never written to the manifest.
    env['PO_EVAL_AUTH_TOKEN'] = request(environment.base+'/api/access-tokens',
        {'emailOrUsername': shared_env['AUTH_BOOTSTRAP_USERNAME'],
         'password': shared_env['AUTH_BOOTSTRAP_PASSWORD']})['item']
    request(environment.coverage+'/reset')
    env.update(AUT_NAME='4gaboards', AUT_ROOT_URL=environment.base,
               ISTANBUL_COVERAGE_URL=environment.coverage.removesuffix('/coverage'),
               RESULTS_ROOT_DIR=str(directory/'agent'), RESULTS_RUN_BASENAME='evaluation',
               RESULTS_DAY='trial', RESULTS_ALIAS_SCOPE='none',
               BLACKBOX_COVERAGE_OUTPUT=str(directory/'coverage-agent.json'),
               PO_DIRECTORY=str(directory/'po'),
               PO_TRACE_ENABLED=str(int(group == 'C')),
               PO_GENERATION_ENABLED=str(int(group == 'C')),
               PO_REUSE_ENABLED=str(int(group == 'C')),
               PYTHONHASHSEED=str(trial), TIMEOUT_MIN=str(max(1, budget//60)))
    before = environment.state()
    write(directory/'initial-state.json', before)
    deadline_hit = False
    tick = time.perf_counter()
    with (directory/'agent.log').open('w') as log:
        process = subprocess.Popen([sys.executable, '-m', 'experiments.po_reuse.worker',
                                   '--group', group, '--seed', str(trial), '--output', str(directory)],
                                  cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                  start_new_session=True)
        try:
            process.wait(timeout=budget)
        except subprocess.TimeoutExpired:
            deadline_hit = True
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    elapsed = time.perf_counter()-tick
    final = environment.state()
    write(directory/'final-state.json', final)
    coverage = request(environment.coverage+'/object')
    browser_path = directory/'browser-coverage.json.gz'
    if browser_path.exists():
        with gzip.open(browser_path, 'rt') as stream:
            coverage.update({'browser/'+key: value for key, value in json.load(stream).items()})
    with gzip.open(directory/'coverage.json.gz', 'wt') as stream:
        json.dump(coverage, stream)
    events_path = directory/'events.jsonl'
    events = [json.loads(line) for line in events_path.read_text().splitlines()] if events_path.exists() else []
    counts = Counter(e['kind'] for e in events)
    worker_path = directory/'worker.json'
    worker = json.loads(worker_path.read_text()) if worker_path.exists() else {}
    results = score(task_spec['tasks'], final)
    repository = directory/'po/repository.json'
    repo = json.loads(repository.read_text()) if repository.exists() else {}
    write(directory/'repository-snapshot.json', repo)
    replay = [e for e in events if e['kind'] == 'po_replay']
    generation = [e for e in events if e['kind'] == 'generation']
    summary = dict(group=group, trial=trial, task_results=results,
                   completed=sum(t['completed'] for t in results), task_count=len(results),
                   task_completion_rate=sum(t['completed'] for t in results)/len(results),
                   execution_seconds=elapsed, deadline_hit=deadline_hit, process_exit_code=process.returncode,
                   worker=worker, event_counts=dict(counts), coverage=coverage_summary(coverage),
                   generated=sum(e['generated'] for e in generation),
                   generation_seconds=sum(e['duration'] for e in generation),
                   po_lookup_seconds=sum(e['duration'] for e in events if e['kind'] == 'po_lookup'),
                   reuse_attempts=len(replay), reuse_successes=sum(e['success'] for e in replay),
                   reuse_success_rate=sum(e['success'] for e in replay)/len(replay) if replay else None,
                   po_generation_accuracy=None,
                   initial_state_sha256=hashlib.sha256(json.dumps(before, sort_keys=True).encode()).hexdigest(),
                   failure_events=sum(e.get('success') is False for e in events),
                   fallback_events=sum(e.get('fallback_expected', False) for e in replay))
    write(directory/'metrics.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--trials', type=int, default=3)
    parser.add_argument('--budget', type=int, default=60)
    parser.add_argument('--port', type=int, default=3320)
    parser.add_argument('--docker', default=DEFAULT_DOCKER if Path(DEFAULT_DOCKER).exists() else 'docker')
    parser.add_argument('--prefix', default='covweb-po-evaluation')
    args = parser.parse_args()
    if args.trials < 1 or args.budget < 1:
        parser.error('positive trials and budget required')
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error('output must be empty')
    output.mkdir(parents=True, exist_ok=True)
    hashes = {file: hashlib.sha256((ROOT/file).read_bytes()).hexdigest() for file in IMPLEMENTATIONS}
    shared = dict(MAX_AGENT_STEPS='1000', ENABLE_PLAYWRIGHT='1', PLAYWRIGHT_HEADLESS='1',
                  SHOW_BROWSER='0', HEADED_MODE='0', PY_AGENT_HEADLESS='1',
                  PLAYWRIGHT_TIMEOUT_MS='3000', PLAYWRIGHT_SLOW_MO='0',
                  ENABLE_KNOWLEDGE_PERSISTENCE='0', ENABLE_SEED_URLS='0',
                  ENABLE_AUTH_BOOTSTRAP='0', AUTH_BOOTSTRAP_USERNAME='po-evaluation@selab.test',
                  AUTH_BOOTSTRAP_PASSWORD='Evaluation!234', LLM_CLASSIFY='0', LLM_FILL='0',
                  ENABLE_LLM_DIAGNOSTIC='0', ENABLE_LLM_ISP='0',
                  LLM_PROVIDER='openai', OPENAI_API_KEY='', GEMINI_API_KEY='',
                  ENABLE_ISP='1', ENABLE_GRAPH_MEMORY='1', ENABLE_ERROR_CORRECTION='1',
                  ENABLE_COVERAGE_STALL='1', ENABLE_INPUT_AWARENESS='1', ENABLE_MULTI_SECTION='1',
                  ENABLE_CONTROL_TESTING='1', ENABLE_PLANTREE='1', CAUSAL_RECOVERY_MODE='1')
    metadata = dict(started=datetime.now(timezone.utc).isoformat(),
                    source_run='parallel_runs/parallel_20261202_175730',
                    trials=args.trials, budget_seconds=args.budget, shared_environment=shared,
                    implementation_sha256=hashes,
                    git_head=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                    orders=[list('ABC'), list('BCA'), list('CAB')],
                    notes='rules-only full exploration; task criteria are passive independent database oracles')
    write(output/'manifest.json', metadata)
    environment = Environment(args.docker, args.port, args.prefix)
    runs = []
    try:
        metadata['app_image'] = environment.cmd('image', 'inspect', 'agentoccam/4gaboards:3.1.9-coverage', '--format', '{{.Id}}').decode().strip()
        metadata['db_image'] = environment.cmd('image', 'inspect', 'postgres:16-alpine', '--format', '{{.Id}}').decode().strip()
        environment.setup()
        (output/'initialization.txt').write_text(environment.initialization_log)
        task_spec = environment.seed()
        write(output/'tasks.json', task_spec)
        dump = environment.cmd('exec', '-e', 'PGPASSWORD=notpassword', environment.db,
                               'pg_dump', '-U', 'postgres', '-d', '4gaBoards',
                               '--clean', '--if-exists', '--no-owner', '--no-privileges')
        metadata['database_snapshot_sha256'] = hashlib.sha256(dump).hexdigest()
        # DB contains only disposable benchmark test data; keep it reproducible.
        with gzip.open(output/'initial-database.sql.gz', 'wb') as stream:
            stream.write(dump)
        for trial in range(args.trials):
            for group in metadata['orders'][trial % 3]:
                print(f'trial={trial} group={group}', flush=True)
                environment.reset(dump)
                result = run_arm(environment, output/f'trial-{trial}'/group, group, trial,
                                 args.budget, task_spec, shared)
                runs.append(result)
                write(output/'runs.json', runs)
        metadata['status'] = 'completed'
    except Exception as exc:
        metadata.update(status='failed', failure_type=type(exc).__name__, failure=str(exc))
        raise
    finally:
        environment.close()
        metadata['implementation_unchanged'] = all(hashlib.sha256((ROOT/file).read_bytes()).hexdigest() == value
                                                    for file, value in hashes.items())
        metadata['finished'] = datetime.now(timezone.utc).isoformat()
        write(output/'manifest.json', metadata)
    print(json.dumps({'runs': len(runs), 'output': str(output)}))


if __name__ == '__main__':
    main()
