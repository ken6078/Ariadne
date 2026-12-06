import pytest
from experiments.evidence_evaluation.statistics import (mcnemar, paired_cost, holm, break_even, continuous_sample_size, describe, wilson)


def test_paired_binary_uses_discordances_and_rejects_missing():
    assert mcnemar([True]*5,[False]*5)['p']==pytest.approx(.0625)
    assert mcnemar([True,False],[True,False])['p']==1
    with pytest.raises(ValueError):mcnemar([True],[None])
    with pytest.raises(ValueError):mcnemar([True],[])


def test_paired_cost_preserves_pairing_and_zero_variance():
    result=paired_cost([1,100,200],[2,101,201])
    assert result['difference']['mean']==1
    assert result['p']==.25
    assert result['cohen_dz'] is None
    with pytest.raises(ValueError):paired_cost([1,2],[1,float('nan')])


def test_correction_and_amortization():
    assert holm({'a':.01,'b':.04,'c':.03})==pytest.approx({'a':.03,'c':.06,'b':.06})
    assert break_even(1,11,3,1)['reuses']==5
    assert break_even(1,11,1,2)['reuses'] is None
    assert continuous_sample_size(10,2)>=196


def test_no_data_does_not_become_perfect_score():
    assert describe([])['mean'] is None
    assert describe([1])['sd'] is None
    assert wilson(0,0) is None
    lo,hi=wilson(3,3)
    assert 0<lo<1 and hi==pytest.approx(1)
