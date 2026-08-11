"""O78: assay-normalized TMB.

Absolute tumour mutational burden is not comparable across sequencing panels.
In GENIE r20 CRC, two assays from the SAME centre on the SAME disease give
median TMB 0.2991 (VHIO-300, 435 genes) and 146.028 (VHIO-COLORECTAL-V01,
60 genes) - a 488x ratio. 37.4% of "TMB-high" membership is explained by
SEQ_ASSAY_ID alone. Within-assay percentile rank reduces that to 0.97%.

This module is the ONLY sanctioned way to read TMB across assays. It refuses
rather than degrades: an unusable input yields NULL plus a reason code, never
a default, an imputed value, or a silently-dropped row.

Receipt: fjkiani/Brenus artifacts/tmb_gate_feasibility_and_real_covariate_model_v1.json
sha256 4cf551538f26891ae39d4e502ca8329b8eba13efa3b401e68540e3095c9016b1
"""

from __future__ import annotations

import pandas as pd

TMB_VALUE_COL = "tmb_mut_per_mb"
ASSAY_COL = "SEQ_ASSAY_ID"

#: Below this many samples on an assay, a within-assay percentile is not
#: estimable. Cost argument (O10 v2): at n < 30 the top-20% cut is decided by
#: fewer than 6 samples, so a single outlier moves membership. Refusing costs
#: the rows on small assays; accepting costs a rank that is noise. We refuse.
MIN_SAMPLES_PER_ASSAY = 30

#: Sanctioned high-TMB definition: top quintile WITHIN the assay.
TOP_QUANTILE = 0.80


class RawTMBAccessError(RuntimeError):
    """Raised when a consumer tries to read TMB in a cross-assay-unsafe way."""


def _reason(df: pd.DataFrame, counts: pd.Series) -> pd.Series:
    r = pd.Series(pd.NA, index=df.index, dtype="object")
    r[df[ASSAY_COL].isna()] = "NO_ASSAY_ID"
    r[df[TMB_VALUE_COL].isna() & r.isna()] = "NO_TMB_VALUE"
    small = df[ASSAY_COL].map(counts).fillna(0) < MIN_SAMPLES_PER_ASSAY
    r[small & r.isna()] = "ASSAY_COHORT_TOO_SMALL_LT_%d" % MIN_SAMPLES_PER_ASSAY
    return r


def add_assay_normalized_tmb(df: pd.DataFrame) -> pd.DataFrame:
    """Add tmb_pct_within_assay, tmb_top20_within_assay, tmb_norm_reason.

    Rows that cannot be normalized get NULL in both value columns and a
    non-null reason code. No row is dropped and no value is imputed.
    """
    for col in (TMB_VALUE_COL, ASSAY_COL):
        if col not in df.columns:
            raise KeyError(
                "O78 requires column %r. Column names are case-sensitive: the "
                "GENIE builder defect was reading 'TMB'/'pTMB' when the real "
                "columns are 'tmb'/'tmb_mut_per_mb', which wrote 0 rows and "
                "exited 0." % col
            )

    out = df.copy()
    counts = out.dropna(subset=[TMB_VALUE_COL]).groupby(ASSAY_COL)[TMB_VALUE_COL].size()
    reason = _reason(out, counts)

    usable = reason.isna()
    pct = pd.Series(pd.NA, index=out.index, dtype="Float64")
    pct[usable] = (
        out.loc[usable]
        .groupby(ASSAY_COL)[TMB_VALUE_COL]
        .rank(pct=True, method="average")
        .astype("Float64")
    )

    out["tmb_pct_within_assay"] = pct
    out["tmb_top20_within_assay"] = pd.Series(
        pd.NA, index=out.index, dtype="boolean"
    ).mask(usable, pct >= TOP_QUANTILE)
    out["tmb_norm_reason"] = reason
    return out


def assert_no_raw_tmb_consumption(df: pd.DataFrame) -> None:
    """Guard: refuse to emit a frame that exposes raw TMB without the normalized pair.

    Call this at every builder exit and every serving boundary. A frame that
    carries tmb_bin or tmb_mut_per_mb but not tmb_pct_within_assay lets a
    downstream consumer threshold an assay artifact.
    """
    raw = {"tmb_bin", "tmb_mut_per_mb", "tmb"} & set(df.columns)
    if raw and "tmb_pct_within_assay" not in df.columns:
        raise RawTMBAccessError(
            "Frame exposes raw TMB %s without tmb_pct_within_assay. Absolute "
            "mut/Mb is not comparable across SEQ_ASSAY_ID (488x same-centre "
            "ratio observed). Call add_assay_normalized_tmb() first."
            % sorted(raw)
        )


def prohibited_uses() -> list[str]:
    """Machine-readable prohibitions. Carried, not deleted - see path_b_status."""
    return [
        "enrolment gate for any single-arm trial whose external control has no "
        "TMB measured (imports ~7.0 pp of unmatched prognostic advantage, which "
        "exceeds the 6.18 pp MSI contamination band and points the same way)",
        "primary efficacy gate of any kind - the source cohort has no treatment arm",
        "any claim of predictive validity for a specific agent",
        "imputation of TMB where it was not measured",
    ]
