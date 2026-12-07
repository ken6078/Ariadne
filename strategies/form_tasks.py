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
from core.task_forms import inventory, forms, button, dispatch, shared_bindings
from core.form_persistence import TimerPersistence

PREFIX='form-task:'


def submit_form_goal(runtime,*,goal,start_url,opener,data,submit_label='Save',readback_kind='timer',binding_context=None):
    spec=dict(start_url=start_url,opener=opener,data=data,submit_label=submit_label,readback_kind=readback_kind,binding_context=binding_context)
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
    group=os.environ.get('FORM_EXPERIMENT_GROUP','D')
    po=driver.page_objects
    if group in {'A','B'} and po is not None:
        raise RuntimeError('Baseline task must not initialize PO Runtime')
    if group=='C' and po is None:
        raise RuntimeError('Proposed PO requires PO Runtime')
    form=po.form if po is not None else None
    workflow=po.workflow if po is not None and po.config.generator_mode=="llm" else None
    outcome={}
    learned=[]
    bindings=[]
    binding_context=dict(spec.get('binding_context') or {}, start_url=spec['start_url'])
    def bind(label, opened=True):
        return button(driver.page,label,opened,context=binding_context,evidence=bindings)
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
        observe()
        memory=ctx._loop_ctx.component_memory
        def act(action,target,value=None,key=None,steps=None):
            if workflow is not None and workflow.scope is not None:
                return workflow.dispatch(action,target,value,key)
            if form is not None:
                return form.dispatch(node.goal,action,target,value,key)
            return dispatch(driver,node.goal,action,target,value,key,steps)
        def explore():
            if not forms(driver.page):
                act('click',bind(spec['opener'],False));observe()
            fields=inventory(driver.page)
            if not fields or any(f['disabled'] for _,f in fields):
                act('click',bind(spec['opener']));observe()
            fields=inventory(driver.page)
            labels=[f['label'] for _,f in fields]
            if len(labels)!=len(set(labels)) or set(labels)!=set(spec['data']):
                raise ValueError('Desired data does not match unique form fields')
            for target,f in fields:
                label=f['label'];value=str(spec['data'][label])
                signature=build_component_signature(field_type=f['type'],semantic_role='UNKNOWN',label_text=label)
                suggestion=memory.suggest(signature) if group=='B' else None
                if suggestion and suggestion.steps:
                    provenance['field_memory_hits']+=1
                    try:
                        act('interaction_steps',target,value,steps=suggestion.steps)
                        if target.input_value()!=value:
                            raise RuntimeError('Learned steps did not set desired value')
                        provenance['step_reuse_hits']+=1
                    except Exception:
                        memory.remember_failure(signature,'step_plan')
                        provenance['fallback']=True
                        act('fill',target,value)
                else:
                    act('fill',target,value)
                    if target.input_value()!=value:
                        raise RuntimeError('Exploration did not set desired value')
                    # Translate the successful observed actions to the existing
                    # memory step vocabulary. No PO validator is involved.
                    learned.append((signature,[
                        {'op':'type','sel':'{anchor}','val':'{value}'}]))
                observe()
            act('click',bind(spec['submit_label']));observe()
        if workflow is not None:
            from core.workflow_persistence import CallableReadbackEvidence
            workflow.operation(explore, bindings={}, parameters={},
                adapters={'application':CallableReadbackEvidence(readback)}, aut=spec['start_url'])
            outcome=dict(workflow.last_report, attempted=False, replayed=False, fallback=False)
        elif form is not None:
            with shared_bindings(driver.page,binding_context,bindings):
                form.submit(spec['data'],node.goal,explore,readback,strict=False,boundary=capture,identity={'opener':spec['opener'],'submit':spec['submit_label']})
            outcome=dict(form.last_outcome)
            provenance['fallback']=outcome.get('fallback',False)
        else:
            explore()
    except Exception as exc:
        error=type(exc).__name__+': '+str(exc)
    # Run the same application-state oracle even after an execution/observation
    # error: a mutation may already have committed. No retry is inferred here.
    try:
        completed=readback()=='verified'
    except Exception as exc:
        completed=False
        error=error or type(exc).__name__+': '+str(exc)
    if completed and group=='B':
        for signature,steps in learned:
            memory.remember_success(signature,'step_plan',source='exploration',steps=steps)
    capture(completed,outcome)
    ctx._form_last_result=dict(goal=node.goal,completed=completed,error=error,provenance=provenance,
        duration=time.perf_counter()-started,po_outcome=outcome,
        readbacks=readback.evidence,semantic_bindings=bindings,planner_goals=[n.goal for n in plan],resource_types=[r.type for r in resources])
    if completed:runtime.orchestrator.resource_pool.add(Resource(type='FORM_SUBMITTED',value={'goal':node.goal}))
    else:
        if not hasattr(ctx._loop_ctx,'_error_feedback'):ctx._loop_ctx._error_feedback=[]
        ctx._loop_ctx._error_feedback.append('Form failed: '+node.goal+': '+str(error or outcome.get('failure')))
    runtime.planning_tree.update_node_status(node.goal,PlanningStatus.SUCCESS if completed else PlanningStatus.FAILED)
    runtime.orchestrator.notify_node_status_changed(node)
    return completed
