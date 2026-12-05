"""Instrument main.run; browser targets and actions remain production decisions."""
import json
import os
import time
from pathlib import Path
from experiments.po_reuse.evaluate import Environment, write
from experiments.po_reuse.worker import instrument as base_instrument
from experiments.dropdown_po import worker as production_worker

LEGACY_SCENARIOS = ['control', 'dom_structure', 'selector_change', 'equivalent_role_name',
             'missing_option', 'action_failure', 'partial_execution',
             'postcondition_failure', 'persistence_failure']

SCENARIOS = ['control','selector_change','passive_attributes','wrapper_elements',
 'equivalent_role_name','name_formatting','changed_role','missing_option',
 'ambiguous_options','ambiguous_owner','different_behavior','persistence_failure']
VALID = {'control','selector_change','passive_attributes','wrapper_elements','equivalent_role_name','name_formatting'}
REBIND = VALID - {'control','passive_attributes'}

MUTATE = r"""scenario => {
 window.__fault={scenario,changes:[],blocked:0,active:true};
 const title=[...document.querySelectorAll('svg > title')].find(e=>e.textContent.trim()==='Move Card To List');
 if(!title)throw Error('Production Dropdown not found');
 const trigger=title.parentElement.parentElement;
 const mark=s=>{if(!window.__fault.changes.includes(s))window.__fault.changes.push(s)};
 if(scenario==='passive_attributes'){
  trigger.setAttribute('data-drift-revision','2');trigger.setAttribute('data-description','passive');mark('passive-attributes-added');
 }
 const mutate=()=>{
  const owner=trigger.parentElement.querySelector('[aria-controls]');
  const menu=owner&&document.getElementById(owner.getAttribute('aria-controls'));
  if(!menu)return;
  if(scenario==='equivalent_role_name'&&menu.getAttribute('role')==='dialog'){
   menu.setAttribute('role','menu');mark('equivalent-portal-role');
  }
  if(scenario==='ambiguous_owner'&&!trigger.parentElement.querySelector('[data-second-owner]')){
   const duplicate=document.createElement('div');duplicate.setAttribute('data-second-owner','1');
   duplicate.setAttribute('aria-expanded','true');duplicate.setAttribute('aria-controls',menu.id);
   trigger.parentElement.appendChild(duplicate);mark('second-portal-owner');
  }
  for(const e of [...menu.children]){
   if(e.getAttribute('name')!=='Done'||e.hasAttribute('data-drift-mutated'))continue;
   e.setAttribute('data-drift-mutated','1');
   if(scenario==='selector_change'){
    e.removeAttribute('name');e.setAttribute('role','option');e.setAttribute('aria-label','Done');mark('option-name-to-role-and-aria-label');
   }
   if(scenario==='wrapper_elements'){
    const wrapper=document.createElement('div');e.before(wrapper);wrapper.appendChild(e);mark('passive-option-wrapper');
   }
   if(scenario==='name_formatting'){
    e.removeAttribute('name');e.setAttribute('role','option');e.setAttribute('aria-label','  DONE!  ');mark('option-name-formatting');
   }
   if(scenario==='changed_role'){
    e.setAttribute('role','checkbox');e.setAttribute('aria-checked','false');mark('option-role-checkbox');
   }
   if(scenario==='missing_option'){e.remove();mark('required-option-removed')}
   if(scenario==='ambiguous_options'){
    const clone=e.cloneNode(true);menu.appendChild(clone);mark('duplicate-required-option');
   }
   if(scenario==='different_behavior'){mark('selection-handler-blocked')}
  }
 };
 new MutationObserver(mutate).observe(document.body,{childList:true,subtree:true});
 document.addEventListener('click',e=>{
  if(scenario==='different_behavior'&&e.target.closest('[name="Done"]')){
   e.preventDefault();e.stopImmediatePropagation();window.__fault.blocked++;
  }
 },true);
 return window.__fault;
}"""

# Real 4gaBoards sends its mutations through Sails/Socket.IO, not HTTP PATCH.
# Drop only Beta's card movement event and acknowledge it without a server write.
# No fabricated application or alternate component is used.
SOCKET_FAULT = r'''() => {
 const send=WebSocket.prototype.send;
 WebSocket.prototype.send=function(payload){
  if(window.__fault?.scenario==='persistence_failure'&&typeof payload==='string'){
   const match=payload.match(/^42(\d+)(\[.*)$/s);
   if(match){
    const [method,request]=JSON.parse(match[2]);
    if(method==='patch'&&/\/api\/cards\/\d+$/.test(request.url)&&request.data?.listId){
     window.__fault.blocked++;
     window.__fault.changes.push('socket-card-patch-acknowledged-without-forwarding');
     const item={...window.__fault.card,...request.data};
     const ack='43'+match[1]+JSON.stringify([{body:{item},statusCode:200,headers:{}}]);
     setTimeout(()=>this.dispatchEvent(new MessageEvent('message',{data:ack})),0);
     return;
    }
   }
  }
  return send.call(this,payload);
 };
}'''


def instrument(group, directory, seed):
    # Previous instrument('A') disables memory. Here A is explicitly original
    # memory; ask only for instrumentation with memory enabled in every group.
    counters, event, stream = base_instrument('B' if group == 'A' else group, directory, seed)
    from infrastructure.browser_drivers import PlaywrightDriver
    from core.dropdown_objects import DropdownRuntime
    from experiments.context_po.baseline.dropdown_objects import DropdownRuntime as StrictDropdown
    from experiments.context_po.baseline.page_objects import PORepository as StrictRepository
    from experiments.context_po.baseline.dropdown_objects import DropdownGenerator as StrictGenerator
    from agent_framework.use_cases import TaskOrchestrator
    from agent_framework.core import ResourcePool
    from playwright.sync_api import Page, Locator
    import strategies.dropdown_tasks as tasks
    import functools
    scenario = os.environ['FAULT_SCENARIO']
    environment = Environment(os.environ['DROPDOWN_EVAL_DOCKER'], 0, os.environ['DROPDOWN_EVAL_PREFIX'])
    state = dict(warm=False, primary=False, captured=False, driver=None, component=None)

    def wrap(cls, name, callback):
        original = getattr(cls, name)
        @functools.wraps(original)
        def call(*a, **kw):
            return callback(original, *a, **kw)
        setattr(cls, name, call)

    def planner(original, orchestrator, goal):
        result = original(orchestrator, goal)
        event('planner', goal=goal, plan=[n.goal for n in result],
              resources=[r.type for r in orchestrator.resource_pool.all()])
        return result
    wrap(TaskOrchestrator, 'plan', planner)
    def feedback(original, orchestrator, node):
        event('feedback', goal=node.goal, status=node.status.value,
              resources=[r.type for r in orchestrator.resource_pool.all()])
        return original(orchestrator, node)
    wrap(TaskOrchestrator, 'notify_node_status_changed', feedback)
    def resource(original, pool, item):
        event('resource_add', resource_type=item.type)
        return original(pool, item)
    wrap(ResourcePool, 'add', resource)
    capture = tasks.capture_structured_observer_snapshot
    def observation(page):
        result = capture(page)
        event('observer_snapshot', element_count=result['element_count'])
        return result
    tasks.capture_structured_observer_snapshot = observation
    import core.agent_logic as logic
    fingerprint = logic.observe_and_fingerprint
    def sitemap(loop, browser_state):
        result = fingerprint(loop, browser_state)
        event('sitemap', fingerprint=result[0], new=result[2], nodes=len(loop.graph.nodes))
        return result
    logic.observe_and_fingerprint = sitemap
    def strict_replay(original, repository, po_id, success, *a, **kw):
        event('po_replay', po_id=po_id, success=success, fallback_expected=not success)
        return original(repository, po_id, success, *a, **kw)
    wrap(StrictRepository, 'replay_result', strict_replay)
    strict_generate = StrictGenerator.generate
    def generate(trace):
        result = strict_generate(trace)
        event('dropdown_generation', generated=result is not None, trace_id=trace['id'])
        return result
    StrictGenerator.generate = staticmethod(generate)

    def boundary(reported_success, mechanism, **extra):
        if state['captured']:
            return
        driver = state['driver']
        from core.dropdown_objects import PROBE
        probe = driver.page.locator(state['component']['selector']).evaluate(PROBE, 'Done')
        write(directory/'primary-boundary.json', dict(reported_success=reported_success,
            mechanism=mechanism, database=environment.state(), probe=probe,
            fault=driver.page.evaluate('() => window.__fault'), **extra))
        event('primary_boundary', reported_success=reported_success, mechanism=mechanism)
        state['captured'] = True
        driver.page.evaluate('() => {window.__fault.active=false}')
        state['primary'] = False

    def start(original, driver):
        result = original(driver)
        if not getattr(driver, '_full_eval_init', False):
            driver._full_eval_init = True
            driver._handles.page.add_init_script("(" + SOCKET_FAULT + ")()")
            def websocket(ws):
                def sent(payload):
                    # Retain protocol and route only, never the auth headers.
                    import re
                    m = re.match(r'^42(\d*)(\[.*)$', payload) if isinstance(payload, str) else None
                    if m:
                        try:
                            operation, request = json.loads(m[2])
                            event('socket_request', operation=operation, route=request.get('url'),
                                  acknowledgement_id=m[1])
                        except (ValueError, TypeError, AttributeError):
                            pass
                ws.on('framesent', sent)
            driver._handles.page.on('websocket', websocket)
        return result
    wrap(PlaywrightDriver, 'start', start)
    def execute(original, driver, command):
        result = original(driver, command)
        if command.action_name == 'navigate' and 'Beta' in command.goal_id and not state['warm']:
            state.update(warm=True, driver=driver)
            write(directory/'learned-before-fault.json', dict(
                repository=driver.page_objects.repository.entries if driver.page_objects else {}))
            event('fault_installed', scenario=scenario, evidence=driver.page.evaluate(MUTATE, scenario))
            if scenario == 'persistence_failure':
                card_id = driver.page.url.rstrip('/').split('/')[-1]
                # Setup of the simulated acknowledgement uses an application read,
                # never SQL or the final oracle; no action/movement is performed.
                cookie = next(c['value'] for c in driver.page.context.cookies() if c['name']=='accessToken')
                card = driver.page.context.request.get(os.environ['AUT_ROOT_URL']+'/api/cards/'+card_id,
                    headers={'Authorization':'Bearer '+cookie}).json()['item']
                driver.page.evaluate('(card)=>window.__fault.card=card', card)
            driver.page.screenshot(path=str(directory/'fault-before.png'))
        return result
    wrap(PlaywrightDriver, 'execute', execute)

    from experiments.selector_drift.runtime import ContextAwarePOv2
    if group == 'D':
        from core.page_objects import PageObjectRuntime
        original_init = PageObjectRuntime.__init__
        def v2_init(runtime, *args, **kw):
            original_init(runtime, *args, **kw)
            runtime.dropdown = ContextAwarePOv2(runtime)
        PageObjectRuntime.__init__ = v2_init
    for cls in (DropdownRuntime, StrictDropdown, ContextAwarePOv2):
        def select(original, runtime, component, value, task, explore):
            if not state['warm']:
                return original(runtime, component, value, task, explore)
            state.update(component=component, primary=True)
            event('observer_component', component=component, policy=os.environ['PO_RUNTIME_POLICY'])
            def fallback():
                if group != 'A':
                    outcome = getattr(runtime, 'replay_evidence', {})
                    boundary(False, 'generated_po', outcome=outcome)
                return explore()
            try:
                result = original(runtime, component, value, task, fallback)
                if group != 'A':
                    boundary(bool(runtime.last_outcome.get('replayed')), 'generated_po',
                             outcome=runtime.last_outcome)
                return result
            finally:
                state['primary'] = False
        wrap(cls, 'select_option', select)

    def memory(original, driver, anchor, value, plan):
        if not state['warm'] or group != 'A' or state['captured']:
            return original(driver, anchor, value, plan)
        from core.dropdown_objects import observe_dropdowns, PROBE
        state.update(component=next(c for c in observe_dropdowns(driver.page)
                                    if c['label']=='Move Card To List'), primary=True)
        try:
            result = original(driver, anchor, value, plan)
            extra = result.extra or {}
            probe = driver.page.locator(state['component']['selector']).evaluate(PROBE, value)
            success = bool(result.success and not extra.get('step_errors') and not extra.get('has_api_failure')
                           and probe['selected_matches'] and not probe['open'] and not probe['errors'])
            boundary(success, 'component_memory')
            return result
        except Exception:
            boundary(False, 'component_memory')
            raise
    wrap(PlaywrightDriver, 'execute_interaction_steps', memory)

    def reject(target):
        if not (state['warm'] and state['primary'] and scenario in {'action_failure','partial_execution'}):
            return
        name = target.get_attribute('name', timeout=500) if target.count()==1 else None
        if scenario=='action_failure' or name=='Done':
            counters['browser_actions'] += 1
            event('fault_action_rejected', scenario=scenario, name=name)
            raise RuntimeError('Controlled '+scenario+' browser rejection')
    def click(original, obj, *a, **kw):
        reject(obj.locator(a[0]) if isinstance(obj, Page) else obj)
        return original(obj, *a, **kw)
    wrap(Page, 'click', click)
    wrap(Locator, 'click', click)
    def javascript(original, page, selector, expression, *a, **kw):
        if 'e.click()' in expression:
            reject(page.locator(selector))
        return original(page, selector, expression, *a, **kw)
    wrap(Page, 'eval_on_selector', javascript)

    return counters, event, stream


def main():
    production_worker.instrument = instrument
    return production_worker.main()


if __name__ == '__main__':
    raise SystemExit(main())
