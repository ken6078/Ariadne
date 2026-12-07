"""Explicit generic workflow goals in the production PlanTree scheduler.

Trusted task integrations provide observation callbacks and independent adapters;
there are no business-specific generators or model-generated action scripts.
Callables stay in memory. Secret values must never be placed in goal strings.
"""
from agent_framework import PlanningNode, PlanningStatus, Resource

PREFIX = 'workflow-task:'


def submit_workflow_goal(runtime, *, goal, explore, parameters, aut, bindings=None, adapters=None,
                         name=None, permit=None, secrets=None):
    """Factories provide fresh task context. Omit bindings/adapters for opt-in
    observation-based discovery; explore then issues ordinary driver commands.
    """
    key = 'WORKFLOW_GOAL:' + goal
    runtime.orchestrator.resource_pool.add(Resource(type=key, value=dict(
        explore=explore, bindings=bindings, parameters=parameters, adapters=adapters,
        aut=aut, name=name, permit=permit, secrets=secrets)))
    node = PlanningNode(goal=goal, pre_conditions=[key], motivation=PREFIX,
                        post_conditions=['WORKFLOW_COMPLETED'])
    runtime.planning_tree.add_node(node)
    runtime.orchestrator.plan(goal)
    return node


def execute_pending_workflow_goal(ctx):
    runtime = ctx.runtime
    nodes = [n for n in runtime.planning_tree.iter_nodes()
             if n.motivation == PREFIX and n.status == PlanningStatus.PENDING]
    if not nodes:
        return None
    plan = runtime.orchestrator.plan(nodes[0].goal)
    node = next((n for n in plan if n in nodes and all(
        runtime.orchestrator.resource_pool.has(r) for r in n.pre_conditions)), None)
    if node is None:
        return None
    resource = next(r for r in runtime.orchestrator.resource_pool.all()
                    if r.type in node.pre_conditions and r.is_available())
    spec = resource.value
    runtime.planning_tree.update_node_status(node.goal, PlanningStatus.ACTIVE)
    owner = runtime.browser.page_objects
    completed = False
    report = {'status': 'runtime-unavailable'}
    if owner is not None:
        workflow = owner.workflow
        try:
            found = owner.repository.match_workflow(spec['name'], aut=spec['aut']) if spec['name'] and owner.config.reuse else []
            if spec['bindings'] is None and spec['adapters'] is None:
                automatic = getattr(owner, 'automatic', None)
                if automatic is None:
                    raise ValueError('automatic-workflows-not-enabled')
                if found and spec['permit'] is not None:
                    completed = automatic.replay(found[0]['id'], spec['parameters'](), spec['permit'])
                else:
                    spec['explore']()
                    automatic.flush()
                    completed = bool((automatic.last_report.get('receipt') or {}).get('fresh_read'))
                report = dict(automatic.last_report)
            else:
                args = dict(bindings=spec['bindings'](), parameters=spec['parameters'](),
                            adapters=spec['adapters'](), aut=spec['aut'], secrets=spec['secrets'])
                found = owner.repository.match_workflow(spec['name'], aut=spec['aut']) if spec['name'] and owner.config.reuse else []
                if found and spec['permit'] is not None:
                    completed = workflow.replay(found[0], permit=spec['permit'], **args)
                    # An uncertain write is not retried by exploration.
                else:
                    workflow.operation(spec['explore'], permit=spec['permit'], **args)
                    completed = workflow.last_report.get('observed_result', False)
                report = dict(workflow.last_report)
        except Exception:
            report = {'status': 'workflow-task-failed'}
    if completed:
        runtime.orchestrator.resource_pool.add(Resource(type='WORKFLOW_COMPLETED', value={'goal': node.goal}))
    runtime.planning_tree.update_node_status(node.goal, PlanningStatus.SUCCESS if completed else PlanningStatus.FAILED)
    runtime.orchestrator.notify_node_status_changed(node)
    ctx._workflow_last_result = dict(report, completed=completed)
    return completed


def execute_observed_workflow_opportunity(ctx):
    """Plan a bounded input variation through a method learned on this run.

    The normal crawler discovers both the method and its current entry control.
    Nothing is seeded by the evaluator. This policy needs an explicit replay
    permit and does not fall back to exploration after a replay has started.
    """
    import os
    import uuid
    from core.automatic_workflows import resolve
    from core.observed_readback import origin
    from core.workflow_objects import ReplayPermit, digest
    runtime=ctx.runtime
    owner=getattr(runtime.browser,'page_objects',None)
    automatic=getattr(owner,'automatic',None)
    if automatic is None or not owner.config.reuse: return None
    page=runtime.browser.page
    allowed=os.getenv('PO_AUTO_REPLAY_ORIGIN','')
    if allowed!=origin(page.url): return None
    permit=ReplayPermit(digest(allowed),isolated=os.getenv('PO_AUTO_REPLAY_ISOLATED','0')=='1',
                        authorized_task=os.getenv('PO_AUTO_REPLAY_AUTHORIZED','0')=='1')
    try: permit.check(digest(allowed))
    except ValueError: return None
    automatic.flush()
    # Do not interrupt a live form or an unfinished ordinary action sequence.
    if automatic.pending and automatic.pending['values']: return None
    candidates=[]
    for po_id,entry in owner.repository.entries.items():
        po=entry['definition'];contract=entry.get('automatic_contract')
        if (not contract or po['source_index']['aut']!=digest(allowed) or entry.get('planner_failed')
                or not owner.repository.available(po_id,digest(allowed))): continue
        attempts=entry.get('planner_attempts',0)
        if attempts>=2 or po['lifecycle']['status']=='proposed': continue
        # The normal exploration policy varies ordinary text inputs only.
        # It cannot synthesize credentials, dates, selections or arbitrary types.
        source=po['source_index']
        if any(source['targets'][s['target_ref']]['sensitive'] or
               source['targets'][s['target_ref']]['type'] not in {'','text','textarea','search'}
               for s in po['steps'] if 'parameter_ref' in s): continue
        first=po['steps'][0]
        if source['actions'][0]['action'] not in {'click','fill'}: continue
        try:
            target=resolve(page,contract['bindings'][first['target_ref']])
            if not target.is_enabled(): continue
            reads=automatic.network.snapshot()
            if len([r for r in reads if r.collection==contract['collection'] and list(r.path)==contract['record_path']])!=1: continue
        except Exception: continue
        candidates.append((attempts,po_id,entry))
    if not candidates: return None
    # Stable repository ordering, qualification before input-variation reuse.
    _,po_id,entry=min(candidates,key=lambda item:(item[0],item[1]))
    po=entry['definition']
    values={p['ref']:'Agent '+uuid.uuid4().hex[:12] for p in po['parameters']}
    goal='Explore learned workflow '+po_id[:16]+' variation '+str(entry.get('planner_attempts',0)+1)
    key='OBSERVED_WORKFLOW:'+po_id
    runtime.orchestrator.resource_pool.add(Resource(type=key,value={'po_id':po_id}))
    node=PlanningNode(goal=goal,pre_conditions=[key],motivation='observed-workflow-opportunity',
                      post_conditions=['WORKFLOW_COMPLETED'])
    runtime.planning_tree.add_node(node)
    plan=runtime.orchestrator.plan(goal)
    if node not in plan: return None
    runtime.planning_tree.update_node_status(goal,PlanningStatus.ACTIVE)
    entry['planner_attempts']=entry.get('planner_attempts',0)+1
    owner.repository.flush()
    success=automatic.replay(po_id,values,permit)
    if not success:
        entry['planner_failed']=True
        owner.repository.flush()
    report=dict(automatic.last_report,selection='planner-visible-learned-workflow',po_id=po_id)
    automatic.last_report=report
    from pathlib import Path
    from core.page_objects import _write
    _write(Path(owner.config.directory)/'automatic'/(report['source_trace_id']+'.json'),report)
    if success: runtime.orchestrator.resource_pool.add(Resource(type='WORKFLOW_COMPLETED',value={'goal':goal}))
    runtime.planning_tree.update_node_status(goal,PlanningStatus.SUCCESS if success else PlanningStatus.FAILED)
    runtime.orchestrator.notify_node_status_changed(node)
    ctx._workflow_last_result=dict(report,completed=success)
    return success
