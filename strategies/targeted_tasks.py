"""Public entrypoint for coverage-directed targeted task windows.

The implementation currently keeps compatibility with the older strategy
module while new launch and runtime paths should import this module.
"""

from .targeted_planning import run_targeted_task_window

__all__ = ["run_targeted_task_window"]
