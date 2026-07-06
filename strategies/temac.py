"""Compatibility shim for the renamed targeted planning strategy.

New runtime code should import :mod:`strategies.targeted_planning`.
This module remains so older experiment scripts and notebooks can still load
historical symbols without changing their archived commands.
"""

from .targeted_planning import *  # noqa: F401,F403
from .targeted_planning import run_targeted_phase as run_temac_phase
