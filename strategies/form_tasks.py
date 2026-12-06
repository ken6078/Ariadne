"""Semantic multi-field goals through production Observer/PlanTree/Executor/feedback.

Targets, input order and enable/submit transitions come from live observations.
Task files contain desired data and semantic button names, never action scripts.
"""
from __future__ import annotations
import json
import os
import time
from agent_framework import ActionCommand, PlanningNode, PlanningStatus, Resource
from core.component_memory import build_component_signature
from core.structured_observer import capture_structured_observer_snapshot
from core.form_objects import probe, field, button, root
from core.form_persistence import TimerPersistence

PREFIX='form-task:'


def submit_form_goal(runtime,*,goal,start_url,opener,data,submit_label='Save',readback_kind='timer'):
    spec=dict(start_url=start_url,opener=opener,data=data,submit_label=submit_label,readback_kind=readback_kind)
    key='FORM_GOAL:'+goal
    runtime.orchestrator.resource_pool.add(Resource(type=key,value=spec))
    node=PlanningNode(goal=goal,pre_conditions=[key],motivation=PREFIX+json.dumps(spec),post_conditions=['FORM_SUBMITTED'])
    runtime.planning_tree.add_node(node);runtime.orchestrator.plan(goal)
    return node


def task_nodes(runtime):
    return [n for n in runtime.planning_tree.iter_nodes() if n.motivation.startswith(PREFIX)]


def execute_pending_form_goal(ctx):
    runtime=ctx.runtime;driver=runtime.browser
    nodes=[n for n in task_nodes(runtime) if n.status==PlanningStatus.PENDING]
    if not nodes:return None
    plan=runtime.orchestrator.plan(nodes[0].goal)
    node=next((n for n in plan if n in nodes and all(runtime.orchestrator.resource_pool.has(r) for r in n.pre_conditions)),None)
    if node is None:return None
    resources=[r for r in runtime.orchestrator.resource_pool.all() if r.type in node.pre_conditions and r.is_available()]
    spec=resources[0].value;runtime.planning_tree.update_node_status(node.goal,PlanningStatus.ACTIVE)
    started=time.perf_counter();completed=False;error=None;provenance={'field_memory_hits':0,'step_reuse_hits':0,'fallback':False}
    po=driver.page_objects;form=po.form
    if spec.get('readback_kind','timer')=='timer':
        readback=TimerPersistence(driver,spec['start_url'].rstrip('/').split('/')[-1],spec['data'])
    elif spec['readback_kind']=='project-creation':
        from core.form_persistence import ProjectCreationPersistence
        readback=ProjectCreationPersistence(driver,spec['start_url'],spec['data'])
    elif spec['readback_kind']=='board-creation':
        from core.form_persistence import BoardCreationPersistence
        readback=BoardCreationPersistence(driver,spec['start_url'],spec['data'])
    elif spec['readback_kind']=='list-creation':
        from core.form_persistence import ListCreationPersistence
        readback=ListCreationPersistence(driver,spec['start_url'],spec['data'])
    else:
        raise ValueError('Unsupported application readback adapter')
    group=os.environ.get('FORM_EXPERIMENT_GROUP','D')
    boundary=getattr(ctx,'_form_primary_boundary',None)
    warm='Beta' in node.goal
    def capture(success,outcome):
        if warm and boundary:boundary(success,outcome,ctx)
    try:
        nav=driver.execute(ActionCommand(node.goal,'navigate',{'url':spec['start_url']}))
        if not nav.success:raise ValueError('Task start unavailable')
        from core.agent_logic import observe_and_fingerprint
        def observe():
            snap=capture_structured_observer_snapshot(driver.page)
            observe_and_fingerprint(ctx._loop_ctx,driver.observe_state())
            return snap
        snapshot=observe()
        memory=ctx._loop_ctx.component_memory
        def explore():
            state=probe(driver.page)
            if not state['open']:
                form.dispatch(node.goal,'click',button(driver.page,spec['opener'],False));observe()
            state=probe(driver.page)
            if not state['fields'] or any(f['disabled'] for f in state['fields']):
                # Enable control is semantically named by the same component goal.
                # Reject unsupported multi-stage forms rather than guessing another action.
                form.dispatch(node.goal,'click',button(driver.page,spec['opener']));observe()
            state=probe(driver.page)
            if {f['label'] for f in state['fields']}!=set(spec['data']):
                raise ValueError('Desired data does not match unique form fields')
            for f in state['fields']:
                label=f['label'];value=str(spec['data'][label]);target=field(driver.page,label)
                signature=build_component_signature(field_type=f['type'],semantic_role='UNKNOWN',label_text=label)
                suggestion=memory.suggest(signature) if group in {'A','B'} else None
                if group=='A' and suggestion:
                    provenance['field_memory_hits']+=1
                if group=='B' and suggestion and suggestion.steps:
                    # The original step executor has ONE dynamic value. Reuse each
                    # field's observed plan independently, without adding a form API.
                    token='[data-po-field-reuse="current"]'
                    target.evaluate('e=>e.setAttribute("data-po-field-reuse","current")')
                    command=ActionCommand(node.goal,'fill',{'selector':token,'value':value})
                    try:
                        result=form.execute(command,lambda _:driver.execute_interaction_steps(token,value,suggestion.steps))
                        if not result.success or not form.context['actions'][-1]['validated']:
                            memory.remember_failure(signature,'step_plan')
                            raise RuntimeError('Existing field step reuse failed')
                        provenance['step_reuse_hits']+=1
                    finally:
                        driver.page.locator(token).evaluate_all('(es)=>es.forEach(e=>e.removeAttribute("data-po-field-reuse"))')
                else:
                    form.dispatch(node.goal,'press',target,key='ControlOrMeta+A')
                    form.dispatch(node.goal,'press',target,key='Backspace')
                    form.dispatch(node.goal,'fill',target,value)
                observe()
                if group=='A':memory.remember_success(signature,'native_fill',source='exploration')
                if group=='B':memory.remember_success(signature,'step_plan',source='exploration',steps=[{'op':'press','sel':'{anchor}','val':'ControlOrMeta+A'},{'op':'press','sel':'{anchor}','val':'Backspace'},{'op':'type','sel':'{anchor}','val':'{value}'}])
            form.dispatch(node.goal,'click',button(driver.page,spec['submit_label']));observe()
        if group in {'C','D'}:
            completed=form.submit(spec['data'],node.goal,explore,readback,strict=group=='C',boundary=capture,identity={'opener':spec['opener'],'submit':spec['submit_label']})
            provenance['fallback']=form.last_outcome.get('fallback',False)
        else:
            try:trace=form.operation(node.goal,explore,readback)
            except Exception as exc:
                error=type(exc).__name__+': '+str(exc);trace=form.last_trace or {}
            actions=trace.get('actions',[])
            ui=bool(actions and not probe(driver.page)['open'] and all(a['validated'] for a in actions))
            form.last_outcome=dict(replayed=False,completed=ui and trace.get('persistence')=='verified',
                                  reported_ui_success=ui,persistence=trace.get('persistence'))
            capture(ui,form.last_outcome)
            completed=form.last_outcome['completed']
            if warm and not ui and probe(driver.page)['open']:
                form.last_outcome['fallback']=True
                try:
                    recovery=form.operation(node.goal,explore,readback)
                    completed=bool(not probe(driver.page)['open'] and recovery['persistence']=='verified' and recovery['actions'] and all(a['validated'] for a in recovery['actions']))
                except Exception:completed=False
                form.last_outcome['completed']=completed
    except Exception as exc:
        error=type(exc).__name__+': '+str(exc)
        capture(False,dict(failure=error))
    ctx._form_last_result=dict(goal=node.goal,completed=completed,error=error,provenance=provenance,
        duration=time.perf_counter()-started,po_outcome=form.last_outcome,
        readbacks=readback.evidence,planner_goals=[n.goal for n in plan],resource_types=[r.type for r in resources])
    if completed:runtime.orchestrator.resource_pool.add(Resource(type='FORM_SUBMITTED',value={'goal':node.goal}))
    else:
        if not hasattr(ctx._loop_ctx,'_error_feedback'):ctx._loop_ctx._error_feedback=[]
        ctx._loop_ctx._error_feedback.append('Form failed: '+node.goal+': '+str(error or form.last_outcome.get('failure')))
    runtime.planning_tree.update_node_status(node.goal,PlanningStatus.SUCCESS if completed else PlanningStatus.FAILED)
    runtime.orchestrator.notify_node_status_changed(node)
    return completed
