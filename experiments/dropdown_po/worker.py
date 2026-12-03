"""Instrument the production main.run task interface; no browser action scripts."""

import json
import os
from pathlib import Path
import time
from experiments.po_reuse.worker import instrument
from experiments.po_reuse.evaluate import Environment, write


def main():
    out = Path(os.environ["DROPDOWN_EVAL_OUTPUT"])
    out.mkdir(parents=True, exist_ok=True)
    counters, event, stream = instrument("C", out, int(os.environ.get("TRIAL", "0")))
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
        result = execute(ctx)
        if result is not None:
            record = dict(
                ctx._dropdown_last_result, duration=time.perf_counter() - start
            )
            event("dropdown_task", **record)
            phase = "Alpha" if "Alpha" in record["goal"] else "Beta"
            env = Environment(
                os.environ["DROPDOWN_EVAL_DOCKER"],
                3330,
                os.environ["DROPDOWN_EVAL_PREFIX"],
            )
            write(out / (phase + "-database.json"), env.state())
            repo = ctx.runtime.browser.page_objects.repository
            write(out / (phase + "-repository.json"), repo.entries)
            write(out / (phase + "-task.json"), record)
        return result

    tasks.execute_pending_dropdown_goal = observed
    import main as agent

    agent.KNOWLEDGE_BASE_DIR = str(out / "knowledge")
    original = agent._build_context

    def context():
        ctx = original()
        event(
            "initial_repository",
            entries=len(ctx.runtime.browser.page_objects.repository.entries),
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
