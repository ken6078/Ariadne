"""Known statistical cases, independent of collected experimental outcomes."""
import pytest
from experiments.form_po.analyze import exact_p,holm,wilson


def test_exact_paired_binomial_cases():
    assert exact_p(0,0)==1
    assert exact_p(10,0)==pytest.approx(0.001953125)
    assert exact_p(0,10)==exact_p(10,0)
    assert exact_p(5,5)==1


def test_wilson_extremes_and_undefined_denominator():
    assert wilson(0,0) is None
    assert wilson(10,10)==pytest.approx([.7224672,1],abs=1e-6)
    assert wilson(0,10)==pytest.approx([0,.2775328],abs=1e-6)


def test_holm_monotonic_step_down_correction():
    items=[dict(p=.04),dict(p=.01),dict(p=.03)]
    holm(items)
    assert [r['holm_p'] for r in items]==pytest.approx([.06,.03,.06])
