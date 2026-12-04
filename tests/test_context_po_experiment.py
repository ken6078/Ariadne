"""Small real-browser integration audit; full 10-trial collection is retained separately."""
from experiments.context_po.evaluate import run
from experiments.context_po.analyze import analyze


def test_paired_fault_framework_uses_independent_oracle(tmp_path):
    output=tmp_path/'experiment'
    rows=run(output,trials=1,seed=20261204)
    metrics,audit=analyze(output)
    assert audit['runs']==27
    assert audit['all_fault_effects_verified']
    assert audit['generator_and_analyzer_AST_unchanged']
    improved=[r for r in rows if r['group']=='C']
    assert all(not r['false_acceptance'] and not r['false_rejection'] and not r['quarantined'] for r in improved)
    persistence=[r for r in rows if r['scenario']=='persistence_failure']
    assert all(r['database_final']=='Todo' for r in persistence)
    assert next(r for r in persistence if r['group']=='C')['outcome']['persistence']=='uncertain'
    assert all(r['false_acceptance'] for r in persistence if r['group']!='C')
