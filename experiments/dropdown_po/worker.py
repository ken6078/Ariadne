"""Instrument the production main.run task interface; no browser action scripts."""

import json
from dataclasses import asdict
import os
from pathlib import Path
import time
from experiments.po_reuse.worker import instrument
from experiments.po_reuse.evaluate import Environment, write


def main():
    out = Path(os.environ["DROPDOWN_EVAL_OUTPUT"])
    out.mkdir(parents=True, exist_ok=True)
    counters, event, stream = instrument(os.environ.get("EXPERIMENT_GROUP", "C"), out, int(os.environ.get("TRIAL", "0")))
    from core.page_objects import PORepository, TraceRecorder
    from core.component_memory import ComponentInteractionMemory
    import functools
    # Timings are inclusive API durations; nested repository writes are identified.
    for cls, names in ((PORepository, ("search", "save", "replay_result", "flush")),
                       (TraceRecorder, ("save",)),
                       (ComponentInteractionMemory, ("suggest", "remember_success", "remember_failure"))):
        for name in names:
            if not hasattr(cls, name):
                continue
            original_method = getattr(cls, name)
            def timed(original_method, cls_name, method):
                @functools.wraps(original_method)
                def wrapper(*a, **kw):
                    tick = time.perf_counter()
                    try:
                        return original_method(*a, **kw)
                    finally:
                        event("overhead", owner=cls_name, method=method,
                              duration=time.perf_counter()-tick)
                return wrapper
            setattr(cls, name, timed(original_method, cls.__name__, name))
    from core.dropdown_objects import DropdownGenerator

    generate = DropdownGenerator.generate

    def measured(trace):
        start = time.perf_counter()
        po = generate(trace)
        event(
            "dropdown_generation",
            trace_id=trace["id"],
            generated=po is not None,
            duration=time.perf_counter() - start,
        )
        return po

    DropdownGenerator.generate = staticmethod(measured)
    import strategies.dropdown_tasks as tasks

    execute = tasks.execute_pending_dropdown_goal

    def observed(ctx):
        start = time.perf_counter()
        before = dict(counters)
        result = execute(ctx)
        if result is not None:
            record = dict(
                ctx._dropdown_last_result, duration=time.perf_counter() - start,
                browser_actions=counters["browser_actions"]-before["browser_actions"],
                javascript_evaluations=counters["javascript_evaluations"]-before["javascript_evaluations"],
                executor_commands=counters["executor_commands"]-before["executor_commands"]
            )
            event("dropdown_task", **record)
            phase = "Alpha" if "Alpha" in record["goal"] else "Beta"
            env = Environment(
                os.environ["DROPDOWN_EVAL_DOCKER"],
                3330,
                os.environ["DROPDOWN_EVAL_PREFIX"],
            )
            write(out / (phase + "-database.json"), env.state())
            po = ctx.runtime.browser.page_objects
            write(out / (phase + "-repository.json"), po.repository.entries if po else {})
            memory = ctx._loop_ctx.component_memory
            write(out / (phase + "-memory.json"), {k: asdict(v) for k,v in memory._entries.items()})
            write(out / (phase + "-task.json"), record)
        return result

    tasks.execute_pending_dropdown_goal = observed
    from infrastructure.browser_drivers import PlaywrightDriver
    driver_start = PlaywrightDriver.start
    driver_close = PlaywrightDriver.close
    def traced_start(driver):
        result = driver_start(driver)
        if not getattr(driver, "_comparison_tracing", False):
            driver._handles.page.context.tracing.start(screenshots=True, snapshots=True, sources=True)
            driver._comparison_tracing = True
        return result
    def traced_close(driver):
        if getattr(driver, "_comparison_tracing", False) and driver._handles:
            driver._handles.page.context.tracing.stop(path=str(out / "browser-trace.zip"))
            driver._comparison_tracing = False
        return driver_close(driver)
    PlaywrightDriver.start = traced_start
    PlaywrightDriver.close = traced_close
    import main as agent

    agent.KNOWLEDGE_BASE_DIR = str(out / "knowledge")
    original = agent._build_context

    def context():
        ctx = original()
        event(
            "initial_repository",
            entries=len(ctx.runtime.browser.page_objects.repository.entries) if ctx.runtime.browser.page_objects else 0,
            memory_entries=len(ctx._loop_ctx.component_memory._entries),
        )
        ctx._has_authenticated = True
        ctx._current_role = "admin"
        return ctx

    agent._build_context = context
    tick = time.perf_counter()
    code = None
    try:
        code = agent.run()
    finally:
        counters.update(execution_seconds=time.perf_counter() - tick, exit_code=code)
        write(out / "worker.json", counters)
        stream.close()
    return code or 0


if __name__ == "__main__":
    raise SystemExit(main())
