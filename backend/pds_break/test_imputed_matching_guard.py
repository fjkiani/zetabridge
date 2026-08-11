"""Tests for imputed_matching_guard.

Discipline (same as test_tmb_normalize.py): no pytest.skip, fixtures are
self-constructed, and each remedy test is preceded by a test asserting that the
defect it fixes actually exists. A test that cannot fail is not a validation.
"""

import math

import pytest

from pds_break.imputed_matching_guard import (
    ImputedMatchingRefused,
    assert_imputed_matching_within_budget,
    operating_point_from_auroc,
    required_auroc_for_budget,
    residual_bias_after_imputed_matching,
)

GAP_PP = 7.0          # GENIE r20 CRC, >=400-gene panels, top within-assay quintile
PREV_PANEL = 0.1868   # TMB-high share on reliable panels
PREV_MSI = 0.05       # Venderbosch 2014 pooled dMMR share in mCRC


def test_operating_point_is_monotone_and_bounded():
    assert operating_point_from_auroc(0.51) < operating_point_from_auroc(0.96)
    assert 0.5 < operating_point_from_auroc(0.96) < 1.0
    assert math.isclose(operating_point_from_auroc(0.96), 0.8921, abs_tol=5e-4)
    for bad in (0.5, 1.0, 0.2, 1.4):
        with pytest.raises(ValueError):
            operating_point_from_auroc(bad)


def test_defect_perfect_matching_would_be_assumed_zero_residual():
    """The defect: treating an imputed match as if it were a measured match.

    A measured marker gives PPV 1.0 and residual 0. Asserting this FIRST means
    the remedy test below is not vacuous - it shows the two cases differ.
    """
    r = residual_bias_after_imputed_matching(GAP_PP, PREV_PANEL, sensitivity=1.0, specificity=1.0)
    assert r["ppv"] == 1.0
    assert r["residual_bias"] == 0.0


def test_imputed_match_leaves_residual_proportional_to_one_minus_ppv():
    r = residual_bias_after_imputed_matching(GAP_PP, PREV_PANEL, auroc=0.960)
    assert math.isclose(r["ppv"], 0.6551, abs_tol=1e-3)
    assert math.isclose(r["residual_bias"], GAP_PP * (1 - r["ppv"]), rel_tol=1e-12)
    assert math.isclose(r["residual_bias"], 2.41, abs_tol=0.02)
    assert r["true_positive_fraction_trial_arm"] == 1.0
    assert r["true_positive_fraction_comparator"] == r["ppv"]


def test_residual_grows_as_prevalence_falls():
    hi = residual_bias_after_imputed_matching(GAP_PP, PREV_PANEL, auroc=0.960)["residual_bias"]
    lo = residual_bias_after_imputed_matching(GAP_PP, PREV_MSI, auroc=0.960)["residual_bias"]
    assert lo > hi
    assert math.isclose(lo, 4.88, abs_tol=0.03)


def test_gate_fires_at_the_claimed_accuracy():
    with pytest.raises(ImputedMatchingRefused) as exc:
        assert_imputed_matching_within_budget(GAP_PP, PREV_MSI, bias_budget=1.0, auroc=0.960)
    msg = str(exc.value)
    assert "not estimable post hoc" in msg
    assert "Measure the marker in the comparator" in msg


def test_gate_passes_when_the_marker_is_measured():
    r = assert_imputed_matching_within_budget(
        GAP_PP, PREV_MSI, bias_budget=1.0, sensitivity=1.0, specificity=1.0
    )
    assert r["within_budget"] is True
    assert r["residual_bias"] == 0.0


def test_required_auroc_is_extreme_and_prevalence_dependent():
    a_panel = required_auroc_for_budget(GAP_PP, PREV_PANEL, 1.0)
    a_msi = required_auroc_for_budget(GAP_PP, PREV_MSI, 1.0)
    assert math.isclose(a_panel, 0.994279, abs_tol=1e-5)
    assert math.isclose(a_msi, 0.999615, abs_tol=1e-5)
    assert a_msi > a_panel > 0.960
    # and the returned AUROC actually meets the budget it was solved for
    assert residual_bias_after_imputed_matching(GAP_PP, PREV_MSI, auroc=a_msi)["residual_bias"] <= 1.0 + 1e-9


def test_budget_can_be_unattainable():
    assert required_auroc_for_budget(GAP_PP, 1e-6, 0.001) is None


def test_missing_accuracy_inputs_raise_rather_than_default():
    with pytest.raises(ValueError):
        residual_bias_after_imputed_matching(GAP_PP, PREV_PANEL)
    with pytest.raises(ValueError):
        residual_bias_after_imputed_matching(GAP_PP, PREV_PANEL, sensitivity=0.9)
