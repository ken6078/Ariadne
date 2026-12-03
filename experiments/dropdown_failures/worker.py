"""Evaluation-only fault hooks; production generation/replay are untouched."""
import json
import os
from pathlib import Path
import time
from dataclasses import asdict
from experiments.po_reuse.evaluate import Environment, write

# MutationObserver runs before the click API returns, including newly mounted portals.
MUTATE = r'''scenario => {
 window.__fault = {scenario, changes:[], blocked:0, active:true};
 const title=[...document.querySelectorAll('svg > title')].find(e=>e.textContent.trim()==='Move Card To List');
 const trigger=title.parentElement.parentElement;
 if(scenario==='dom_structure') {
   const e=document.createElement('span'); e.textContent=''; trigger.appendChild(e);
   window.__fault.changes.push('trigger-span-added');
 }
 const mutate=()=>{
   const control=trigger.parentElement.querySelector('[aria-controls]');
   const menu=control && document.getElementById(control.getAttribute('aria-controls'));
   if(!menu)return;
   if(scenario==='selector_change' && menu.getAttribute('role')!=='menu') {
     menu.setAttribute('role','menu'); window.__fault.changes.push('dialog-role-to-menu');
   }
   if(scenario==='missing_option') {
     for(const e of [...menu.children])if(e.getAttribute('name')==='Done') {
       window.__fault.changes.push({removed:e.outerHTML}); e.remove();
     }
   }
 };
 const observer=new MutationObserver(mutate); observer.observe(document.body,{childList:true,subtree:true});
 document.addEventListener('click', e=>{
   if(scenario==='postcondition_failure' && window.__fault.active && e.target.closest('[name="Done"]')) {
     e.preventDefault();e.stopImmediatePropagation();window.__fault.blocked++;
   }
 },true);
 return {trigger:trigger.outerHTML, fault:window.__fault};
}'''


def main():
    out = Path(os.environ['DROPDOWN_EVAL_OUTPUT'])
    out.mkdir(parents=True, exist_ok=True)
    scenario = os.environ['FAULT_SCENARIO']
    stream = (out/'fault-events.jsonl').open('w', buffering=1)
    state = dict(warm=False, reuse=False, component=None, driver=None, mechanism=None)
    env = Environment(os.environ['DROPDOWN_EVAL_DOCKER'], 0, os.environ['DROPDOWN_EVAL_PREFIX'])
    def event(kind, **fields):
        stream.write(json.dumps(dict(kind=kind, time=time.time(), **fields))+'\n')
    def evidence(label):
        driver = state['driver']
        from core.dropdown_objects import PROBE
        probe = driver.page.locator(state['component']['selector']).evaluate(PROBE, 'Done') if state['component'] else None
        payload = dict(database=env.state(), probe=probe,
                       fault=driver.page.evaluate('() => window.__fault || null'))
        event(label, **payload)
        return payload

    from infrastructure.browser_drivers import PlaywrightDriver
    from core.dropdown_objects import DropdownRuntime
    from playwright.sync_api import Page, Locator
    original_execute = PlaywrightDriver.execute
    def execute(driver, command):
        result = original_execute(driver, command)
        if command.action_name == 'navigate' and 'Beta' in command.goal_id and not state['warm']:
            state.update(warm=True, driver=driver)
            write(out/'learned-before-fault.json', dict(
                repository=driver.page_objects.repository.entries if driver.page_objects else {}))
            injected = driver.page.evaluate(MUTATE, scenario)
            event('installed', scenario=scenario, evidence=injected)
            driver.page.screenshot(path=str(out/'fault-before.png'))
            (out/'fault-before.html').write_text(driver.page.content())
        return result
    PlaywrightDriver.execute = execute

    select = DropdownRuntime.select_option
    def select_option(runtime, component, value, task, explore):
        if state['warm']:
            state['component'] = component
            event('component', features=component['features'], probe=runtime.probe(component, value),
                  repository=runtime.runtime.repository.entries)
        return select(runtime, component, value, task, explore)
    DropdownRuntime.select_option = select_option

    def begin(mechanism, component=None):
        state.update(reuse=True, mechanism=mechanism)
        if component:
            state['component'] = component
        state['driver'].page.evaluate('() => {window.__fault.active=true}')
        evidence('reuse_start')
    def end(success, **fields):
        evidence('reuse_boundary')
        event('reuse_end', mechanism=state['mechanism'], reported_success=success, **fields)
        # Release transient faults only after all replay effects have been captured.
        state['driver'].page.evaluate('() => {window.__fault.active=false}')
        state['reuse'] = False

    operation = DropdownRuntime.operation
    def op(runtime, component, value, task, callback, replay=False):
        if not state['warm'] or not replay:
            return operation(runtime, component, value, task, callback, replay)
        begin('generated_po', component)
        try:
            trace = operation(runtime, component, value, task, callback, replay)
        except Exception as exc:
            end(False, error=str(exc))
            raise
        end(trace['accepted'], trace=trace)
        return trace
    DropdownRuntime.operation = op

    memory_execute = PlaywrightDriver.execute_interaction_steps
    def steps(driver, anchor_selector, value, plan):
        if not state['warm']:
            return memory_execute(driver, anchor_selector, value, plan)
        # C may reach memory after PO failure; it is fallback, not another primary replay.
        primary = os.environ['EXPERIMENT_GROUP']=='B' and not (out/'primary-memory-done').exists()
        if not primary:
            event('fallback_memory_start')
            return memory_execute(driver, anchor_selector, value, plan)
        from core.dropdown_objects import observe_dropdowns, PROBE
        component = next(c for c in observe_dropdowns(driver.page) if c['label']=='Move Card To List')
        begin('component_memory', component)
        try:
            result = memory_execute(driver, anchor_selector, value, plan)
            extra = result.extra or {}
            probe = driver.page.locator(component['selector']).evaluate(PROBE, value)
            accepted = bool(result.success and not extra.get('step_errors') and not extra.get('has_api_failure')
                            and probe['selected_matches'] and not probe['open'] and not probe['errors'])
            end(accepted, executor_success=result.success, step_errors=extra.get('step_errors', []),
                has_api_failure=extra.get('has_api_failure', False))
            return result
        finally:
            (out/'primary-memory-done').touch()
    PlaywrightDriver.execute_interaction_steps = steps

    def inject(original, obj, selector=None, *args, **kwargs):
        if state['warm'] and state['reuse'] and scenario in ('action_failure','partial_execution'):
            target = obj.locator(selector) if selector is not None else obj
            name = target.get_attribute('name', timeout=500) if target.count()==1 else None
            reject = scenario=='action_failure' or name=='Done'
            if reject:
                event('click_rejected', mechanism=state['mechanism'], name=name, api=original.__name__)
                raise RuntimeError('Controlled '+scenario+' click rejection')
        if selector is None:
            return original(obj, *args, **kwargs)
        return original(obj, selector, *args, **kwargs)
    for cls in (Page, Locator):
        original = cls.click
        if cls is Page:
            def click(obj, selector, *a, _original=original, **kw):
                return inject(_original, obj, selector, *a, **kw)
        else:
            def click(obj, *a, _original=original, **kw):
                return inject(_original, obj, None, *a, **kw)
        cls.click = click
    js = Page.eval_on_selector
    def eval_selector(page, selector, expression, *a, **kw):
        if 'e.click()' in expression and state['reuse'] and scenario in ('action_failure','partial_execution'):
            target = page.locator(selector)
            if scenario=='action_failure' or (target.count()==1 and target.get_attribute('name')=='Done'):
                event('js_click_rejected', mechanism=state['mechanism'])
                raise RuntimeError('Controlled '+scenario+' JS rejection')
        return js(page, selector, expression, *a, **kw)
    Page.eval_on_selector = eval_selector

    # The normal production harness keeps native browser traces and task/DB evidence.
    from experiments.dropdown_po.worker import main as run
    try:
        return run()
    finally:
        stream.close()

if __name__ == '__main__':
    raise SystemExit(main())
