"""Instrumentation only; production main.run performs every task action."""
import functools
import json
import os
import time
from pathlib import Path
from experiments.po_reuse.worker import instrument
from experiments.po_reuse.evaluate import write
from experiments.selector_drift.evaluate import TrialEnvironment
from experiments.selector_drift.worker import SOCKET_FAULT
from experiments.form_po.faults import MUTATE


def sql_state(environment):
    return environment.sql("""SELECT json_build_object('cards',COALESCE((SELECT json_agg(json_build_object(
      'id',id::text,'board_id',board_id::text,'list_id',list_id::text,'name',name,
      'description',description,'due_date',due_date,'timer',timer) ORDER BY id) FROM card),'[]'::json))""")


def main():
    out=Path(os.environ['FORM_EVAL_OUTPUT']);group=os.environ['FORM_EXPERIMENT_GROUP'];scenario=os.environ['FAULT_SCENARIO']
    counters,event,stream=instrument('B',out,int(os.environ.get('TRIAL','0')))
    env=TrialEnvironment(os.environ['FORM_EVAL_DOCKER'],0,os.environ['FORM_EVAL_PREFIX'])
    from infrastructure.browser_drivers import PlaywrightDriver
    from core.form_objects import FormGenerator
    from agent_framework.use_cases import TaskOrchestrator
    from agent_framework.core import ResourcePool
    import strategies.form_tasks as tasks
    def wrap(cls,name,fn):
        original=getattr(cls,name)
        @functools.wraps(original)
        def call(*a,**kw):return fn(original,*a,**kw)
        setattr(cls,name,call)
    def planner(original,obj,goal):
        result=original(obj,goal);event('planner',goal=goal,plan=[n.goal for n in result]);return result
    wrap(TaskOrchestrator,'plan',planner)
    def feedback(original,obj,node):
        event('feedback',goal=node.goal,status=node.status.value);return original(obj,node)
    wrap(TaskOrchestrator,'notify_node_status_changed',feedback)
    def resource(original,obj,item):
        event('resource_add',resource_type=item.type);return original(obj,item)
    wrap(ResourcePool,'add',resource)
    original_capture=tasks.capture_structured_observer_snapshot
    def observation(page):
        result=original_capture(page);event('observer_snapshot',element_count=result['element_count']);return result
    tasks.capture_structured_observer_snapshot=observation
    generate=FormGenerator.generate
    def generation(trace):
        tick=time.perf_counter();po=generate(trace)
        event('form_generation',trace_id=trace['id'],generated=po is not None,duration=time.perf_counter()-tick)
        return po
    FormGenerator.generate=staticmethod(generation)
    def start(original,driver):
        result=original(driver)
        if not getattr(driver,'_form_eval',False):
            driver._form_eval=True;page=driver._handles.page
            page.context.tracing.start(screenshots=True,snapshots=True,sources=True)
            script=SOCKET_FAULT.replace('window.__fault','window.__formFault').replace('request.data?.listId','request.data?.timer')
            page.add_init_script('('+script+')()')
        return result
    wrap(PlaywrightDriver,'start',start)
    def close(original,driver):
        if getattr(driver,'_form_eval',False) and driver._handles:
            driver._handles.page.context.tracing.stop(path=str(out/'browser-trace.zip'));driver._form_eval=False
        return original(driver)
    wrap(PlaywrightDriver,'close',close)
    state={'warm':False,'captured':False}
    def execute(original,driver,command):
        result=original(driver,command)
        if command.action_name=='navigate' and 'Beta' in command.goal_id and not state['warm']:
            state['warm']=True
            write(out/'learned-before-fault.json',driver.page_objects.repository.entries)
            event('fault_installed',scenario=scenario,evidence=driver.page.evaluate(MUTATE,scenario))
            if scenario=='persistence_failure':
                page=driver.page;token=next(c['value'] for c in page.context.cookies() if c['name']=='accessToken')
                card=page.context.request.get(os.environ['AUT_ROOT_URL']+'/api/cards/'+page.url.rstrip('/').split('/')[-1],headers={'Authorization':'Bearer '+token}).json()['item']
                page.evaluate('(c)=>window.__formFault.card=c',card)
        return result
    wrap(PlaywrightDriver,'execute',execute)
    execute_task=tasks.execute_pending_form_goal
    def observed(ctx):
        tick=time.perf_counter();before=dict(counters)
        def boundary(success,outcome,ctx):
            if state['captured']:return
            write(out/'primary-boundary.json',dict(reported_success=success,outcome=outcome,database=sql_state(env),
                fault=ctx.runtime.browser.page.evaluate('()=>window.__formFault')))
            state['captured']=True;event('primary_boundary',reported_success=success,outcome=outcome)
            # Identical transient submit fault release, only AFTER primary evidence.
            ctx.runtime.browser.page.evaluate('()=>{if(window.__formFault)window.__formFault.active=false}')
        ctx._form_primary_boundary=boundary
        result=execute_task(ctx)
        if result is not None:
            record=dict(ctx._form_last_result,elapsed=time.perf_counter()-tick,
                browser_actions=counters['browser_actions']-before['browser_actions'],
                executor_commands=counters['executor_commands']-before['executor_commands'],
                javascript_evaluations=counters['javascript_evaluations']-before['javascript_evaluations'])
            phase='Alpha' if 'Alpha' in record['goal'] else 'Beta'
            write(out/(phase+'-task.json'),record);write(out/(phase+'-database.json'),sql_state(env))
            po=ctx.runtime.browser.page_objects
            write(out/(phase+'-repository.json'),po.repository.entries)
            event('form_task',**record)
        return result
    tasks.execute_pending_form_goal=observed
    import main as agent
    agent.KNOWLEDGE_BASE_DIR=str(out/'knowledge');build=agent._build_context
    def context():
        ctx=build();ctx._has_authenticated=True;ctx._current_role='admin'
        event('initial_repository',entries=len(ctx.runtime.browser.page_objects.repository.entries),memory_entries=len(ctx._loop_ctx.component_memory._entries))
        return ctx
    agent._build_context=context
    tick=time.perf_counter();code=None
    try:code=agent.run()
    finally:
        counters.update(execution_seconds=time.perf_counter()-tick,exit_code=code)
        write(out/'worker.json',counters);stream.close()
    return code or 0

if __name__=='__main__':raise SystemExit(main())
