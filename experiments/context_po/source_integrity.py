"""Revision-pinned audit: historical controls are evidence, not today's source oracle."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SPEC = Path(__file__).with_suffix('.json')


def digest(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def nodes(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            node.module = node.module.replace('experiments.context_po.baseline.', 'core.')
    return {n.name: ast.dump(n, include_attributes=False) for n in tree.body if isinstance(n, ast.ClassDef)}


def authorized_form(original):
    before = "and p['steps'][0]['label']==identity['opener'] and p['steps'][-1]['label']==identity['submit']),None)"
    assert original.count(before) == 1
    permitted = original.replace('from agent_framework import ActionCommand\n',
        'from agent_framework import ActionCommand\nfrom core.semantic_identity import form_candidate_identity\n').replace(before,
        "and form_candidate_identity(p['steps'][0]['label'],p['steps'][-1]['label'])\n"
        "                ==form_candidate_identity(identity['opener'],identity['submit'])),None)")

    permitted = permitted.replace('from core.semantic_identity import form_candidate_identity\n',
        'from core.semantic_identity import form_candidate_identity\nfrom core.live_semantics import source_reference\n')
    call = "                        self.dispatch(task,step['action'],button(page,step['label'],state.get('open',False),candidate.get('opener_features') if i==0 else None))"
    assert permitted.count(call) == 1
    return permitted.replace(call, "                        with source_reference(candidate, i):\n    " + call)



def verify_sources(sources=None):
    spec = json.loads(SPEC.read_text())
    revision = spec['starting_revision']
    def git(path):
        return subprocess.check_output(['git', 'show', revision+':'+path], cwd=ROOT, text=True)
    def current(path):
        return sources[path] if sources is not None and path in sources else (ROOT/path).read_text()
    historical = {}
    for path, expected in spec['historical_sources'].items():
        assert digest(current(path)) == expected, 'Historical baseline changed: '+path
    for path, expected in spec['head_sources'].items():
        original = git(path)
        assert digest(original) == expected, 'Starting revision hash mismatch: '+path
        actual = current(path)
        permitted = authorized_form(original) if path == 'core/form_objects.py' else original
        assert actual == permitted, 'Unauthorized source delta: '+path
        if path.endswith(('page_objects.py', 'dropdown_objects.py', 'date_picker_objects.py')):
            old = nodes(current('experiments/context_po/baseline/'+Path(path).name))
            new = nodes(original)
            historical.update({name: old[name] == new[name] for name in old
                               if name.endswith(('Generator', 'Analyzer'))})
    assert digest(current('core/semantic_identity.py')) == spec['identity_sha256'], 'Identity helper changed'
    for path, expected in spec.get('live_binding_sources', {}).items():
        assert digest(current(path)) == expected, 'Live binding source changed: '+path
    memory = current('core/component_memory.py')
    assert digest(memory) == spec['starting_memory_sha256'], 'Starting memory instrumentation changed'
    # Existing enable/transfer instrumentation is pinned above. Prove the original
    # memory algorithms still equal HEAD after removing only that instrumentation.
    tree = ast.parse(memory)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ComponentInteractionMemory')
    cls.body = [n for n in cls.body if not isinstance(n, ast.FunctionDef) or n.name not in {'export_entries','import_entries'}]
    for method in cls.body:
        if isinstance(method, ast.FunctionDef):
            method.body = [n for n in method.body if not (
                isinstance(n, ast.If) and ast.unparse(n.test) == 'not self.enabled') and not (
                isinstance(n, ast.Assign) and any(ast.unparse(t) == 'self.enabled' for t in n.targets))]
    assert ast.dump(cls, include_attributes=False) == nodes(git('core/component_memory.py'))['ComponentInteractionMemory'], 'Original memory algorithm changed'
    return dict(starting_revision=revision, historical_revision=spec['historical_revision'],
                historical_generator_analyzer_equality=historical,
                protected_sources_verified=True, authorized_candidate_delta_verified=True,
                original_memory_algorithms_unchanged=True,
                starting_memory_instrumentation_sha256=spec['starting_memory_sha256'])
