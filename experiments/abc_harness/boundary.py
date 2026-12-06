"""Method-independent terminal notification capture and fail-closed evaluation.

The notification runs synchronously after the terminal status assignment and
before the task adapter returns control to exploration. Never select a final or
nearest observer snapshot as a substitute.
"""
from datetime import datetime, timezone
import json
from urllib.parse import urlsplit


class TerminalCapture:
    def __init__(self, out, method, capture):
        self.out, self.method, self.capture = out, method, capture
        self.seen = set()
        self.records = {}

    def record(self, node):
        if not node.motivation.startswith('form-task:'):
            return
        status = node.status.value
        if status not in ('SUCCESS', 'FAILED'):
            return
        if node.goal in self.seen:
            raise RuntimeError('Duplicate terminal task notification: ' + node.goal)
        self.seen.add(node.goal)
        spec = json.loads(node.motivation[len('form-task:'):])
        workflow = spec['readback_kind'].removesuffix('-creation')
        metadata = dict(trial_id=str(self.out.resolve()), method=self.method,
                        workflow=workflow, task_id=node.goal, terminal_status=status,
                        task_completed_at=datetime.now(timezone.utc).isoformat())
        snapshot_id = self.capture('task_boundary', boundary=metadata)
        if snapshot_id is None:
            raise RuntimeError('Missing task-boundary snapshot: ' + node.goal)
        self.records[node.goal] = dict(metadata, snapshot_id=snapshot_id)


def evaluate_boundary(out, method, workflow, spec, report, oracle, events):
    path = out / 'task-boundaries.jsonl'
    boundaries = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    selected = [s for s in boundaries if s.get('task_boundary', {}).get('task_id') == spec['goal']]
    errors = []
    if len(selected) != 1:
        return dict(qualified=False, evaluation_error='Expected exactly one explicit task-boundary snapshot', checks={})
    snapshot = selected[0]
    meta = snapshot['task_boundary']
    checks = dict(identity=all(meta.get(k) == v for k, v in dict(
        trial_id=str(out.resolve()), method=method, workflow=workflow,
        task_id=spec['goal'], snapshot_id=snapshot.get('id'), page_url=snapshot.get('url')).items()),
        terminal=meta.get('terminal_status') == 'SUCCESS' and report.get('completed') is True,
        completion_timestamp=bool(meta.get('task_completed_at')),
        persistence=oracle.get('completed') is True and oracle.get('api_sql_agree') is True)
    if not checks['identity'] or not checks['completion_timestamp']:
        errors.append('Invalid task-boundary identity or completion timestamp')
    if workflow == 'list':
        form = snapshot.get('po_form', {})
        fields = [e for e in snapshot.get('elements', []) if e.get('name') in spec['data'] and e.get('tag') in ('input', 'textarea')]
        checks.update(
            board_context=urlsplit(snapshot.get('url', ''))._replace(fragment='', query='') == urlsplit(spec['start_url'])._replace(fragment='', query=''),
            inline_form=form.get('open') is True and not form.get('ambiguous') and form.get('root_tag') == 'form' and not form.get('root_role') and not form.get('errors'),
            expected_fields={f.get('label') for f in form.get('fields', [])} == set(spec['data']),
            input_reset=form.get('input_reset') is True and len(fields) == len(spec['data']) and all(e.get('value') == '' and e.get('owner') == 'FORM' and not e.get('disabled') for e in fields),
            submit=any(e.get('kind') == 'assessment_browser_action' and e.get('success') is True
                and e.get('source_goal') == spec['goal'] and e.get('api', '').endswith('.click')
                and e.get('element', {}) is not None
                and e['element'].get('name') == spec['submit_label'] and e['element'].get('type') == 'submit'
                and e['element'].get('form_id') == form.get('component_id') and bool(form.get('component_id'))
                and isinstance(e.get('after'), int) and e['after'] < snapshot['id'] for e in events))
    return dict(qualified=all(checks.values()) and not errors, checks=checks,
                evaluation_error='; '.join(errors) or None, boundary=meta)
