"""Step time-budget exception and checker, in a separate module to avoid
the __main__ vs. 'main' dual-import identity problem.

The budget tracks only *browser interaction time* (reaction time after
sending actions to the browser), NOT LLM thinking/reasoning time.
Use ``pause_step_budget`` / ``resume_step_budget`` around LLM calls so
that their latency is excluded from the budget.
"""

import os
import time

_STEP_TIME_BUDGET = float(os.environ.get("STEP_TIME_BUDGET", "20"))


class StepTimeBudgetExceeded(Exception):
    """Raised when a single step exceeds its time budget."""
    pass


def check_step_budget(ctx, label: str = "") -> None:
    """Raise StepTimeBudgetExceeded if accumulated browser-interaction time
    exceeds _STEP_TIME_BUDGET.  Time spent inside pause/resume blocks
    (LLM calls) is excluded."""
    start = getattr(ctx, '_step_start_time', 0)
    if not isinstance(start, (int, float)) or start <= 0:
        return
    paused = getattr(ctx, '_step_pause_accumulated', 0.0)
    if not isinstance(paused, (int, float)):
        paused = 0.0
    elapsed = time.time() - start - paused
    # If currently paused (inside an LLM call), subtract ongoing pause too
    pause_start = getattr(ctx, '_step_pause_start', 0)
    if isinstance(pause_start, (int, float)) and pause_start > 0:
        elapsed -= (time.time() - pause_start)
    if elapsed > _STEP_TIME_BUDGET:
        raise StepTimeBudgetExceeded(
            f"Step {ctx._current_step} exceeded {_STEP_TIME_BUDGET}s budget "
            f"(browser_time={elapsed:.1f}s, at={label})"
        )


def pause_step_budget(ctx) -> None:
    """Pause the step budget timer (call before LLM / non-browser work)."""
    start = getattr(ctx, '_step_start_time', 0)
    pause = getattr(ctx, '_step_pause_start', 0)
    if isinstance(start, (int, float)) and start > 0 and isinstance(pause, (int, float)) and pause <= 0:
        ctx._step_pause_start = time.time()


def resume_step_budget(ctx) -> None:
    """Resume the step budget timer (call after LLM work finishes)."""
    pause = getattr(ctx, '_step_pause_start', 0)
    if isinstance(pause, (int, float)) and pause > 0:
        ctx._step_pause_accumulated += time.time() - pause
        ctx._step_pause_start = 0.0
