"""Explicit runtime selection; the strict arm is the retained, frozen baseline."""
import os
from core.page_objects import POConfig, PageObjectRuntime


def create_runtime(driver):
    config = POConfig.from_env()
    policy = os.environ.get('PO_RUNTIME_POLICY', 'context')
    if policy not in {'strict', 'context'}:
        raise ValueError('PO_RUNTIME_POLICY must be strict or context')
    if not config.active:
        return None
    runtime = PageObjectRuntime
    if policy == 'strict':
        from experiments.context_po.baseline.page_objects import PageObjectRuntime as runtime
    return runtime(driver, config)
