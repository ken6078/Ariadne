"""Conservative, observed ARIA calendar operations alongside TypeAndCommit.

Supports component-local dialogs, native year/month selects and ISO-labelled
calendar cells. Unsupported semantics are left to the caller's exploration.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
import uuid

from agent_framework import ActionCommand

# No instance selectors, IDs or application data enter the structural signature.
PROBE = r'''(el, value) => {
 const root=el.closest('fieldset,[role="group"]');
 if(!root || !el.matches('input[aria-haspopup="dialog"]')) return null;
 const visible=e=>!!e && e.checkVisibility() && !!(e.offsetWidth||e.offsetHeight);
 const dialogs=root.querySelectorAll('[role="dialog"]');
 if(dialogs.length!==1) return null;
 const dialog=dialogs[0];
 const year=dialog.querySelector('select[aria-label="Year"]');
 const month=dialog.querySelector('select[aria-label="Month"]');
 const errors=[...root.querySelectorAll('[role="alert"],[aria-invalid="true"]')].some(visible);
 const sensitive=[...root.querySelectorAll('input')].some(e=>/password|passwd|secret|token|auth|credential|api.?key|credit.?card|ssn|email|phone|address|username|account/i.test([e.type,e.id,e.name,e.autocomplete,e.getAttribute('aria-label')].join(' ')));
 const parts=value.split('-');
 return {features:{tag:el.tagName.toLowerCase(),type:el.type,role:el.getAttribute('role')||'',
  root_tag:root.tagName.toLowerCase(),root_role:root.getAttribute('role')||'',
  shape:[...root.querySelectorAll('*')].filter(e=>!dialog.contains(e)||e===dialog||e===year||e===month||e.getAttribute('role')==='grid').map(e=>e.tagName.toLowerCase()+':'+(e.getAttribute('role')||''))},
  visible:visible(el),enabled:!el.disabled,errors,sensitive,open:visible(dialog),
  year_matches:!!year && year.value===parts[0],month_matches:!!month && Number(month.value)===Number(parts[1]),
  selected_matches:el.value===value,valid:el.validity.valid,
  component_id:(root.__poDateId ||= 'date-'+(window.__poDateSeq=(window.__poDateSeq||0)+1))};
}'''

BINDING = r'''(el, anchor) => {
 const root=anchor.closest('fieldset,[role="group"]');
 if(!root || !root.contains(el)) return null;
 if(el===anchor) return {kind:'anchor'};
 const dialog=root.querySelector('[role="dialog"]');
 if(!dialog || !dialog.contains(el)) return null;
 if(el.matches('select[aria-label="Year"]')) return {kind:'year'};
 if(el.matches('select[aria-label="Month"]')) return {kind:'month'};
 if(el.getAttribute('role')==='gridcell') return {kind:'date',label:el.getAttribute('aria-label')};
 return null;
}'''


def parts(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError('Expected ISO date YYYY-MM-DD')
    return {'date': value, 'year': str(parsed.year), 'month': str(parsed.month)}


class DatePickerAnalyzer:
    @staticmethod
    def qualifies(trace):
        actions = trace.get('actions', [])
        if not 3 <= len(actions) <= 32:
            return False
        kinds = [a.get('binding', {}).get('kind') for a in actions]
        if kinds[0] != 'anchor' or kinds[-1] != 'date' or any(k not in ('year', 'month') for k in kinds[1:-1]):
            return False
        first = actions[0]
        if first.get('before', {}).get('open') is not False or first['before'].get('selected_matches') is not False:
            return False
        for i, a in enumerate(actions):
            b, end = a.get('before', {}), a.get('after', {})
            kind = kinds[i]
            if (not a.get('execution_success') or not a.get('validated') or a.get('sensitive')
                or not first.get('component_id') or a.get('component_id') != first['component_id']
                or a.get('task_id') != first.get('task_id')
                or a.get('page_before') != first.get('page_before') or a.get('page_after') != first.get('page_before')
                or a.get('sequence') != first['sequence'] + i
                or b.get('errors') is not False or end.get('errors') is not False
                or b.get('visible') is not True or b.get('enabled') is not True
                or end.get('visible') is not True
                or b.get('features') != first['before'].get('features')
                or end.get('features') != first['before'].get('features')):
                return False
            if i and b != actions[i-1]['after']:
                return False
            if kind == 'anchor':
                if a.get('action') != 'click' or not end.get('open') or a.get('parameters') != {}:
                    return False
            elif kind in ('year', 'month'):
                if (a.get('action') != 'select_option' or not b.get('open') or not end.get('open')
                    or not end.get(kind+'_matches') or a.get('parameters') != {'value': '{{'+kind+'}}'}):
                    return False
            elif (a.get('action') != 'click' or not b.get('open') or end.get('open') is not False
                  or not end.get('selected_matches') or not end.get('valid')
                  or a.get('parameters') != {'date': '{{date}}'}):
                return False
        return True


class DatePickerGenerator:
    @staticmethod
    def generate(trace):
        if not DatePickerAnalyzer.qualifies(trace):
            return None
        from core.page_objects import validate_po
        steps = []
        for a in trace['actions']:
            step = {'action': a['action'], 'target': a['binding']['kind']}
            if a['action'] == 'select_option':
                step['value'] = a['parameters']['value']
            steps.append(step)
        features = trace['actions'][0]['before']['features']
        identity = json.dumps({'features': features, 'steps': steps}, sort_keys=True)
        po = dict(id=hashlib.sha256(identity.encode()).hexdigest()[:16], name='DatePicker',
                  component_type='date-picker', tags=['date-picker', 'calendar', 'select-date'],
                  description='Replay an observed calendar selection with an ISO date parameter.',
                  features=features, parameters=['date'],
                  locators={'anchor': ':scope', 'year': 'semantic-year', 'month': 'semantic-month', 'date': 'semantic-date'},
                  steps=steps, preconditions=['anchor-visible', 'component-compatible', 'calendar-closed', 'date-differs', 'no-visible-errors'],
                  postconditions=['selected-date-matches', 'calendar-closed', 'same-page', 'no-visible-errors'],
                  source_trace_id=trace['id'], confidence=0.95)
        validate_po(po)
        return po


class DatePickerRuntime:
    def __init__(self, runtime):
        self.runtime = runtime
        self.context = None
        self.last_outcome = None

    def probe(self, selector, value):
        try:
            anchor = self.runtime.driver.page.locator(selector)
            return anchor.evaluate(PROBE, value) if anchor.count() == 1 else None
        except Exception:
            return None

    def execute(self, command, execute):
        """Record every command within an explicitly scoped calendar task."""
        ctx, rt = self.context, self.runtime
        before = self.probe(ctx['selector'], ctx['date'])
        page_before = rt.page_id()
        selector = str(command.params.get('selector', ''))
        binding = None
        try:
            anchor = rt.driver.page.locator(ctx['selector']).element_handle()
            target = rt.driver.page.locator(selector)
            if target.count() == 1:
                binding = target.evaluate(BINDING, anchor)
        except Exception:
            pass
        result = execute(command)
        after = self.probe(ctx['selector'], ctx['date'])
        kind = (binding or {}).get('kind')
        parameters = {}
        parameter_ok = True
        if kind in ('year', 'month'):
            parameters = {'value': '{{'+kind+'}}'}
            supplied = str(command.params.get('value', ''))
            parameter_ok = supplied == parts(ctx['date'])[kind]
        elif kind == 'date':
            parameters = {'date': '{{date}}'}
            parameter_ok = binding.pop('label', None) == ctx['date']
        extra = getattr(result, 'extra', {}) or {}
        requests_ok = not extra.get('has_api_failure') and not any(
            getattr(r, 'failed', False) or getattr(r, 'status', 0) >= 400 for r in extra.get('api_requests', []))
        from core.page_objects import _SECRET
        sensitive = bool(_SECRET.search(selector) or _SECRET.search(ctx['selector'])
                         or not before or not after or before.get('sensitive') or after.get('sensitive'))
        valid = bool(not sensitive and binding and parameter_ok and result.success and requests_ok
                     and page_before == rt.page_id() and not before['errors'] and not after['errors']
                     and before['component_id'] == after['component_id']
                     and before['visible'] and after['visible'] and before['enabled']
                     and command.goal_id == ctx['task_id'])
        action = command.action_name.lower()
        if kind == 'anchor':
            valid = bool(valid and action == 'click' and not before['open'] and after['open']
                         and not before['selected_matches'])
        elif kind in ('year', 'month'):
            valid = bool(valid and action == 'select_option' and before['open'] and after['open']
                         and after[kind+'_matches'])
        elif kind == 'date':
            valid = bool(valid and action == 'click' and before['open'] and not after['open']
                         and after['selected_matches'] and after['valid'])
        record = rt.recorder.action(action=command.action_name.lower(), task_id=ctx['safe_task'],
            selector=selector.replace(ctx['date'], '{{date}}'), before=before, after=after,
            page_before=page_before, page_after=rt.page_id(), success=result.success, validated=valid,
            parameterized=False, sensitive=bool(sensitive), resource_refs=[],
            component_id=hashlib.sha256((page_before+str((before or {}).get('component_id', ''))).encode()).hexdigest()[:16],
            binding=binding, parameters=parameters,
            api_evidence=[dict(method=getattr(r, 'method', ''), status=getattr(r, 'status', 0),
                failed=getattr(r, 'failed', False)) for r in extra.get('api_requests', [])],
            application_failure=bool(extra.get('has_api_failure')))
        ctx['actions'].append(record)
        return result

    def _operation(self, selector, value, task_id, callback):
        self.runtime._pending = None  # component operations are sequence boundaries
        self.context = dict(selector=selector, date=value, task_id=task_id,
                            safe_task=task_id.replace(value, '{{date}}'), actions=[])
        trace = {'id': uuid.uuid4().hex, 'component_type': 'date-picker', 'actions': self.context['actions']}
        from core.po_context import NetworkEvidence
        network = NetworkEvidence(self.runtime.driver.page)
        try:
            with network:
                callback()
        finally:
            trace['network_evidence'] = network.requests
            self.context = None
            self.runtime._pending = None
            trace['accepted'] = DatePickerAnalyzer.qualifies(trace)
            self.last_trace = trace
            self.runtime.recorder.save(trace)  # retain rejected attempts as well
        return trace

    def _bind(self, selector, kind, value):
        page = self.runtime.driver.page
        anchor = page.locator(selector)
        root = anchor.locator('xpath=ancestor::*[self::fieldset or @role="group"][1]')
        if kind == 'anchor':
            target = anchor
        elif kind in ('year', 'month'):
            target = root.get_by_role('dialog').get_by_label(kind.title(), exact=True)
        else:
            target = root.get_by_role('dialog').get_by_role('gridcell', name=value, exact=True)
        if target.count() != 1:
            raise ValueError('Ambiguous or missing semantic calendar target')
        # Driver commands need a selector. A transient attribute is assigned to
        # the uniquely bound live element; no saved definition contains it.
        token = uuid.uuid4().hex
        target.evaluate('(e,t)=>e.setAttribute("data-po-live-binding",t)', token)
        return '[data-po-live-binding="'+token+'"]'

    def select_date(self, selector, value, task_id, explore):
        """Try learned PO; on failure run the original supplied exploration.

        `explore` must issue its actual steps through driver.execute. No actions
        are synthesized for learning, recovery, or initial exploration.
        """
        parts(value)
        rt = self.runtime
        if self.context is not None:
            raise RuntimeError('Nested DatePicker operations are unsupported')
        before = self.probe(selector, value)
        from core.po_context import context_key, classify_failure, persistence_outcome, Failure
        context = context_key(rt.page_id(), selector, before['features'] if before else {}, value)
        po = rt.repository.match(before['features'], component_type='date-picker', context=context) if before else None
        from core.page_objects import _SECRET
        eligible = bool(not _SECRET.search(selector) and before and not before['sensitive']
                        and before['visible'] and before['enabled']
                        and not before['errors'] and not before['open'] and not before['selected_matches'])
        replayed = False
        if rt.config.reuse and eligible and po:
            def replay():
                for step in po['steps']:
                    bound = self._bind(selector, step['target'], value)
                    try:
                        params = {'selector': bound}
                        if 'value' in step:
                            params['value'] = parts(value)[step['target']]
                        result = rt.driver.execute(ActionCommand(task_id, step['action'], params))
                        if not result.success or not self.context['actions'][-1]['validated']:
                            break
                    finally:
                        rt.driver.page.locator(bound).evaluate_all('(els)=>els.forEach(e=>e.removeAttribute("data-po-live-binding"))')
            error = None
            self.last_trace = None
            try:
                trace = self._operation(selector, value, task_id, replay)
                replayed = trace['accepted']
            except Exception as exc:
                error = exc
                replayed = False
            actions = (self.last_trace or {}).get('actions', [])
            persistence = persistence_outcome(rt.driver, actions + [{'api_evidence': (self.last_trace or {}).get('network_evidence', [])}])
            reason = 'postconditions-passed' if replayed else classify_failure(actions, error).value
            if replayed and persistence in {'failed', 'uncertain'}:
                replayed = False
                reason = Failure.APPLICATION.value if persistence == 'failed' else Failure.UNCERTAIN.value
            rt.repository.replay_result(po['id'], replayed, task_id.replace(value, '{{date}}'), reason,
                context=context, evidence=dict(trace_id=(self.last_trace or {}).get('id'), persistence=persistence,
                    exception_type=type(error).__name__ if error else None))
        if rt.config.reuse and eligible and po and reason == Failure.UNCERTAIN.value:
            self.last_outcome = dict(replayed=False, fallback=False, completed=False,
                                     failure=reason, persistence=persistence)
            return False
        if replayed:
            self.last_outcome = {'replayed': True, 'fallback': False, 'completed': True}
            return True
        trace = self._operation(selector, value, task_id, explore)
        if trace['accepted'] and rt.config.generate:
            from core.page_objects import POGenerator
            for definition in POGenerator.generate_many(trace, config=rt.config):
                rt.repository.save(definition)
        after = self.probe(selector, value)
        completed = bool(after and after['selected_matches'] and after['valid'] and not after['open'] and not after['errors']
                         and persistence_outcome(rt.driver, trace['actions'] + [{'api_evidence': trace.get('network_evidence', [])}]) not in {'failed', 'uncertain'})
        self.last_outcome = {'replayed': False, 'fallback': bool(rt.config.reuse and eligible and po), 'completed': completed}
        return completed
