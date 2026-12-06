"""Instrumentation around main.run and its existing form-task path; no browser workflow."""
import json
import os
from pathlib import Path
from experiments.po_reuse.evaluate import write
from experiments.po_reuse.worker import instrument


def main():
    out=Path(os.environ['TRACE_PO_REPLAY_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    counters,event,stream=instrument('B',out,20261205)
    from infrastructure.browser_drivers import PlaywrightDriver
    from agent_framework.use_cases import TaskOrchestrator
    import strategies.form_tasks as tasks
    original_start=PlaywrightDriver.start
    def start(driver):
        result=original_start(driver)
        if not getattr(driver,'_trace_po_recording',False):
            driver._trace_po_recording=True
            driver._handles.page.context.tracing.start(screenshots=True,snapshots=True,sources=True)
        return result
    PlaywrightDriver.start=start
    original_close=PlaywrightDriver.close
    def close(driver):
        if driver._handles and getattr(driver,'_trace_po_recording',False):
            driver._handles.page.context.tracing.stop(path=str(out/'browser-trace.zip'))
            driver._trace_po_recording=False
        return original_close(driver)
    PlaywrightDriver.close=close
    original_plan=TaskOrchestrator.plan
    def plan(obj,goal):
        result=original_plan(obj,goal);event('planner',goal=goal,plan=[n.goal for n in result]);return result
    TaskOrchestrator.plan=plan
    original_feedback=TaskOrchestrator.notify_node_status_changed
    def feedback(obj,node):
        event('feedback',goal=node.goal,status=node.status.value)
        return original_feedback(obj,node)
    TaskOrchestrator.notify_node_status_changed=feedback
    execute=tasks.execute_pending_form_goal
    def observed(ctx):
        result=execute(ctx)
        if result is not None:
            write(out/'task.json',ctx._form_last_result)
            write(out/'plan-tree.json',[dict(goal=n.goal,status=n.status.value,motivation=n.motivation) for n in ctx.runtime.planning_tree.iter_nodes()])
            write(out/'repository-after.json',ctx.runtime.browser.page_objects.repository.entries)
        return result
    tasks.execute_pending_form_goal=observed
    import main as agent
    build=agent._build_context
    def context():
        ctx=build();ctx._has_authenticated=True;ctx._current_role='admin';return ctx
    agent._build_context=context;agent.KNOWLEDGE_BASE_DIR=str(out/'knowledge')
    try:return agent.run()
    finally:write(out/'worker.json',counters);stream.close()

if __name__=='__main__':raise SystemExit(main())
