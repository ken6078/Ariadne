"""Live accessibility evidence, separate from recorded interaction labels."""
import json
import re
import yaml
from contextlib import contextmanager
from contextvars import ContextVar

from core.semantic_identity import canonical_semantic_name

SOURCE_REFERENCE = ContextVar('po_binding_source', default=None)


@contextmanager
def source_reference(po, step):
    token = SOURCE_REFERENCE.set(dict(po_id=po['id'], source_trace_id=po.get('source_trace_id'),
                                      step=step, label_kind='recorded-interaction-label'))
    try:
        yield
    finally:
        SOURCE_REFERENCE.reset(token)


class SnapshotParseError(ValueError):
    def __init__(self, snapshot, diagnostics):
        self.snapshot = snapshot
        self.diagnostics = diagnostics
        super().__init__('Invalid accessibility snapshot: ' + str(diagnostics))


def parse_accessibility_snapshot(snapshot):
    """Decode emitted YAML, then the role/name grammar inside each scalar key.

    Top-level sequence items are independent recovery boundaries. Invalid items
    retain line-numbered diagnostics, never disappearing as an empty inventory.
    Names are JSON strings *inside* YAML strings: decode those layers separately.
    This consumes snapshots, not Playwright's regex/wildcard assertion templates.
    """
    elements, diagnostics = [], []
    def diagnostic(line, source, message):
        diagnostics.append(dict(line=line, source=source, message=message))

    def visit(items, depth, line):
        if not isinstance(items, list):
            raise ValueError('Expected accessibility sequence')
        for item in items:
            if isinstance(item, str):
                key, children = item, None
            elif isinstance(item, dict) and len(item) == 1:
                (key, children), = item.items()
            else:
                diagnostic(line, repr(item), 'Expected scalar or single-key accessibility element')
                continue
            if not isinstance(key, str):
                diagnostic(line, repr(key), 'Expected string accessibility key')
                continue
            # Text nodes and /url, /placeholder properties are not controls.
            if key == 'text' or key.startswith('/'):
                continue
            match = re.fullmatch(r'([a-z][a-z0-9-]*)(?: ("(?:[^"\\]|\\.)*"))?((?: \[[^\]\n]+\])*)', key)
            if not match:
                diagnostic(line, key, 'Invalid accessibility role/name/attributes')
                continue
            try:
                name = json.loads(match[2]) if match[2] else ''
            except ValueError as error:
                diagnostic(line, key, str(error))
                continue
            elements.append(dict(role=match[1], name=name, depth=depth))
            if isinstance(children, list):
                visit(children, depth + 1, line)
            elif children is not None and not isinstance(children, str):
                diagnostic(line, key, 'Expected children, inline text, or null')

    lines = snapshot.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith('- ')]
    if not starts or any(line.strip() for line in lines[:starts[0]]):
        diagnostic(1, snapshot, 'Expected top-level accessibility sequence')
    for start, end in zip(starts, starts[1:] + [len(lines)]):
        block = '\n'.join(lines[start:end])
        try:
            visit(yaml.safe_load(block), 0, start + 1)
        except (yaml.YAMLError, ValueError) as error:
            diagnostic(start + 1, block, str(error))
    return elements, diagnostics


def accessible_evidence(candidate):
    # Playwright computes this from the accessibility tree (including labelledby,
    # native roles and name precedence). Never approximate it using title/text.
    snapshot = candidate.aria_snapshot()
    elements, diagnostics = parse_accessibility_snapshot(snapshot)
    roots = [element for element in elements if element['depth'] == 0]
    if diagnostics or len(roots) != 1:
        raise SnapshotParseError(snapshot, diagnostics or [dict(message='Expected one candidate root')])
    role, name = roots[0]['role'], roots[0]['name']
    raw = candidate.evaluate('''e=>({visible_text:e.innerText||"",dom_title:e.getAttribute("title"),
      title_only_name:!!e.title && !(e.innerText||'').trim() &&
        !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') &&
        !e.querySelector('svg title,img[alt]') && !(e.tagName==='INPUT' && e.value)})''')
    return dict(raw_accessible_name=name, accessible_role=role,
                accessibility_snapshot=snapshot, parsing_diagnostics=diagnostics,
                canonical_identity=canonical_semantic_name(name), **raw)
