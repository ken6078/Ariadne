"""Mutation checks for protected algorithms and the exact retrieval-only delta."""
from pathlib import Path
import pytest
from experiments.context_po.source_integrity import verify_sources


def test_revision_and_historical_controls_are_distinct():
    report = verify_sources()
    assert report['protected_sources_verified']
    assert report['original_memory_algorithms_unchanged']
    assert not report['historical_generator_analyzer_equality']['POGenerator']
    assert not report['historical_generator_analyzer_equality']['TraceAnalyzer']


@pytest.mark.parametrize('path', [
    'core/page_objects.py', 'core/dropdown_objects.py', 'core/date_picker_objects.py',
    'core/form_objects.py', 'core/po_context.py', 'core/po_runtime.py',
    'core/component_memory.py', 'core/semantic_identity.py',
    'experiments/context_po/baseline/page_objects.py',
])
def test_protected_source_mutation_is_rejected(path):
    with pytest.raises(AssertionError):
        verify_sources({path: Path(path).read_text()+'\n# unauthorized delta\n'})


def test_broader_live_name_normalization_is_rejected():
    path = 'core/form_objects.py'
    source = Path(path).read_text()
    # Even another canonical call outside the candidate comparison is forbidden.
    with pytest.raises(AssertionError):
        verify_sources({path: source.replace("identity['opener']", "identity['opener'].casefold()")})
