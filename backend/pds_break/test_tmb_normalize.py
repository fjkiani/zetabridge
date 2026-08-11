"""O78 regression tests. Every test fails loudly on missing input - no pytest.skip.

23 of 25 skip sites in a sibling repo skipped on absent gate input, producing
green runs that meant nothing happened. These construct their own fixtures.
"""

import pandas as pd
import pytest

from backend.pds_break.tmb_normalize import (
    MIN_SAMPLES_PER_ASSAY,
    RawTMBAccessError,
    add_assay_normalized_tmb,
    assert_no_raw_tmb_consumption,
    prohibited_uses,
)


def _frame(spec):
    rows = []
    for assay, values in spec.items():
        rows += [{"SEQ_ASSAY_ID": assay, "tmb_mut_per_mb": v} for v in values]
    return pd.DataFrame(rows)


def _two_panel_frame():
    """Mimics the VHIO natural experiment: same centre, 488x median ratio."""
    return _frame({
        "BIG-PANEL-435": [0.1 * i for i in range(1, 101)],      # median ~5
        "SMALL-PANEL-60": [10.0 * i for i in range(1, 101)],    # median ~505
    })


def test_absolute_threshold_is_an_assay_readout():
    """The defect this module exists to prevent, asserted directly."""
    df = _two_panel_frame()
    rate = df.assign(hi=df.tmb_mut_per_mb >= 10).groupby("SEQ_ASSAY_ID").hi.mean()
    assert rate["BIG-PANEL-435"] == 0.0
    assert rate["SMALL-PANEL-60"] > 0.98


def test_percentile_equalizes_membership_across_panels():
    out = add_assay_normalized_tmb(_two_panel_frame())
    share = out.groupby("SEQ_ASSAY_ID").tmb_top20_within_assay.mean()
    for assay, s in share.items():
        assert 0.15 <= s <= 0.25, (assay, s)


def test_no_rows_are_dropped_and_nothing_is_imputed():
    df = _two_panel_frame()
    df.loc[0, "tmb_mut_per_mb"] = None
    out = add_assay_normalized_tmb(df)
    assert len(out) == len(df)
    assert pd.isna(out.loc[0, "tmb_pct_within_assay"])
    assert out.loc[0, "tmb_norm_reason"] == "NO_TMB_VALUE"


def test_small_assay_refuses_rather_than_degrades():
    df = _frame({"TINY": [1.0] * (MIN_SAMPLES_PER_ASSAY - 1),
                 "OK": [float(i) for i in range(MIN_SAMPLES_PER_ASSAY + 10)]})
    out = add_assay_normalized_tmb(df)
    tiny = out[out.SEQ_ASSAY_ID == "TINY"]
    assert tiny.tmb_pct_within_assay.isna().all()
    assert (tiny.tmb_norm_reason == "ASSAY_COHORT_TOO_SMALL_LT_%d" % MIN_SAMPLES_PER_ASSAY).all()
    assert out[out.SEQ_ASSAY_ID == "OK"].tmb_pct_within_assay.notna().all()


def test_missing_assay_id_is_a_reason_code_not_a_default():
    df = _two_panel_frame()
    df.loc[0, "SEQ_ASSAY_ID"] = None
    out = add_assay_normalized_tmb(df)
    assert out.loc[0, "tmb_norm_reason"] == "NO_ASSAY_ID"
    assert pd.isna(out.loc[0, "tmb_top20_within_assay"])


def test_guard_fires_on_raw_frame():
    with pytest.raises(RawTMBAccessError):
        assert_no_raw_tmb_consumption(_two_panel_frame())


def test_guard_passes_normalized_frame():
    assert_no_raw_tmb_consumption(add_assay_normalized_tmb(_two_panel_frame()))


def test_wrong_column_casing_raises_instead_of_writing_zero_rows():
    """The original builder read row['TMB'] and silently emitted 0 rows."""
    df = _two_panel_frame().rename(columns={"tmb_mut_per_mb": "TMB"})
    with pytest.raises(KeyError):
        add_assay_normalized_tmb(df)


def test_prohibitions_are_carried_not_deleted():
    p = prohibited_uses()
    assert any("single-arm" in x for x in p)
    assert any("imputation" in x for x in p)
