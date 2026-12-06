"""Passive instrumentation and artifact transfer around production main.run."""
import json
import os
from pathlib import Path
from experiments.po_reuse.evaluate import write


def main():
    group=os.environ['FORM_EXPERIMENT_GROUP']
    out=Path(os.environ['ABC_OUTPUT'])
    from core.page_objects import PageObjectRuntime
    constructions=[]
    original=PageObjectRuntime.__init__
    def construct(self,*args,**kwargs):
        constructions.append(type(self).__name__)
        if group in 'AB':
            raise AssertionError('Baseline initialized PO Runtime')
        return original(self,*args,**kwargs)
    PageObjectRuntime.__init__=construct
    import strategies.form_tasks as tasks
    terminal_holder={}
    execute=tasks.execute_pending_form_goal
    def observed(ctx):
        memory=ctx._loop_ctx.component_memory
        if not getattr(ctx,'_abc_loaded',False):
            ctx._abc_loaded=True
            source=os.environ.get('ABC_MEMORY_INPUT')
            if source:
                if group!='B':raise AssertionError('Only B transfers component memory')
                memory.import_entries(json.loads(Path(source).read_text()))
            write(out/'memory-before.json',memory.export_entries())
        result=execute(ctx)
        if result is not None:
            ctx._form_last_result['task_boundary']=terminal_holder['recorder'].records.get(ctx._form_last_result['goal'])
            write(out/'task.json',ctx._form_last_result)
            write(out/'memory-after.json',memory.export_entries())
            write(out/'runtime.json',dict(group=group,constructions=constructions,
                  active=ctx.runtime.browser.page_objects is not None,memory_enabled=memory.enabled))
            write(out/'plan-tree.json',[dict(goal=n.goal,status=n.status.value,motivation=n.motivation)
                  for n in ctx.runtime.planning_tree.iter_nodes()])
        return result
    tasks.execute_pending_form_goal=observed
    # Reuse the same snapshot, executor, observer, planner and browser tracing
    # instrumentation for all groups. It does not choose task actions.
    from experiments.application_exploration.worker import main as run
    from experiments.abc_harness.boundary import TerminalCapture
    from agent_framework.use_cases import TaskOrchestrator
    def ready(capture):
        terminal=TerminalCapture(out, group, capture)
        terminal_holder['recorder']=terminal
        notify=TaskOrchestrator.notify_node_status_changed
        def notification(orchestrator,node):
            terminal.record(node)
            return notify(orchestrator,node)
        TaskOrchestrator.notify_node_status_changed=notification
    return run(task_boundary_ready=ready)

if __name__=='__main__':raise SystemExit(main())
