"""Explicit runtime policy; frozen strict code is used through a storage adapter."""
import os
from dataclasses import replace
from types import SimpleNamespace
from pathlib import Path
from core.page_objects import POConfig, PORepository, PageObjectRuntime


class StrictRepository(PORepository):
    """Keep strict matching/quarantine for old POs; safely skip workflow entries."""
    def __init__(self, directory):
        from experiments.context_po.baseline.page_objects import PORepository as BaselineRepository
        from core.page_objects import validate_po
        BaselineRepository.__init__(self, directory)
        for entry in self.entries.values():
            validate_po(entry['definition'])

    def match(self, features, component_type='type-and-commit'):
        for entry in self.entries.values():
            po = entry['definition']
            if po['component_type'] == 'workflow':
                continue
            if (not entry['unreliable'] and po['confidence'] >= .9
                    and po['features'] == features and po['component_type'] == component_type):
                return po
        return None

    def replay_result(self, po_id, success, task_id, reason, **kwargs):
        if self.entries[po_id]['definition']['component_type'] == 'workflow':
            return super().replay_result(po_id, success, task_id, reason, **kwargs)
        from experiments.context_po.baseline.page_objects import PORepository as BaselineRepository
        return BaselineRepository.replay_result(self, po_id, success, task_id, reason)


def create_runtime(driver):
    config = POConfig.from_env()
    policy = os.environ.get('PO_RUNTIME_POLICY', 'context')
    if policy not in {'strict', 'context'}:
        raise ValueError('PO_RUNTIME_POLICY must be strict or context')
    if not config.active:
        return None
    if policy == 'context':
        return PageObjectRuntime(driver, config)
    from experiments.context_po.baseline.page_objects import PageObjectRuntime as StrictRuntime
    instance = StrictRuntime(driver, replace(config, generate=config.generate and config.generator_mode != 'llm'))
    instance.repository = StrictRepository(Path(config.directory))
    from core.workflow_objects import WorkflowRuntime
    owner = SimpleNamespace(driver=driver, config=config, recorder=instance.recorder, repository=instance.repository)
    instance.workflow = WorkflowRuntime(owner)
    owner.workflow = instance.workflow
    from core.automatic_workflows import create_automatic
    instance.automatic = create_automatic(owner)
    return instance
