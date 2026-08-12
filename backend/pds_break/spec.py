"""Normative constants for the PDS -> BreAK integration.

Every value here is traceable to ``docs/PDS_BREAK_INTEGRATION_SPEC.md``. Nothing in this
module is a display string; these are locked identifiers and contract values.

The governing sentence, section 0, reproduced because it is the reason every other
constraint in this package exists:

    Zero patients have been dosed with STC-1010. BreAK CRC-001 (NCT06934538) is a
    first-in-human, non-randomized, single-arm, sequential n=90 study. Nothing in this
    system may emit a hazard ratio, a treatment effect, or any two-arm contrast
    attributed to BreAK.
"""
from __future__ import annotations

from typing import Any

# --- Section 0 -------------------------------------------------------------------------
INDEX_TRIAL = {
    "name": "BreAK CRC-001",
    "nct_id": "NCT06934538",
    "agent": "STC-1010",
    "design": "first-in-human, non-randomized, single-arm, sequential",
    "planned_n": 90,
    "dosed_patients": 0,
}

GOVERNING_SENTENCE = (
    "Zero patients have been dosed with STC-1010. BreAK CRC-001 (NCT06934538) is a "
    "first-in-human, non-randomized, single-arm, sequential n=90 study. Nothing in this "
    "system may emit a hazard ratio, a treatment effect, or any two-arm contrast "
    "attributed to BreAK. The PDS-derived quantities are comparator distributions, not "
    "a control arm."
)

# --- Section 3.2: the mandatory flags --------------------------------------------------
# Returned at the TOP LEVEL of every /pds/* response. Not nested. A flag a consumer has
# to go looking for is a flag a consumer will not find.
MANDATORY_FLAG_KEYS = (
    "msi_matched",
    "population_unselected_for_defining_variable",
    "landmark_selected",
    "read_level",
    "is_control_arm",
    "dosed_patients_in_index_trial",
)

# msi_matched is false STRUCTURALLY. It is a module constant, not a runtime computation,
# specifically so that there is no expression anywhere whose value could become True.
MSI_MATCHED = False
POPULATION_UNSELECTED_FOR_DEFINING_VARIABLE = True
IS_CONTROL_ARM = False
DOSED_PATIENTS_IN_INDEX_TRIAL = 0

# --- Section 2: retired labels ---------------------------------------------------------
# Present here as *data describing what is forbidden*, consumed by the CI grep test.
# These are not assertions about a quantity; they are the withdrawal record.
RETIRED_LABELS: list[dict[str, str]] = [
    {
        "token": "57.3",
        "label": "pooled 1L ETS >=20% = 57.3% (n=3,138)",
        "status": "dead everywhere; no successor point estimate may be created",
    },
    {
        "token": "0.732",
        "label": "pooled anti-EGFR PFS HR 0.732",
        "status": "withdrawn; still live in 9 files in the sibling repo including a test that pins it",
    },
    {
        "token": "21.25",
        "label": "trial-level 21.25% on n=80",
        "status": "withdrawn as a benchmark",
    },
    {
        "token": "TRUE_DENOMINATOR",
        "label": "TRUE_DENOMINATOR = 40",
        "status": "withdrawn",
    },
    {
        "token": "PRIME has no KRAS",
        "label": '"PRIME has no KRAS"',
        "status": "false",
    },
    {
        "token": "263 = PEAK",
        "label": '"263 = PEAK"',
        "status": "false; 263 is 20050181, Peeters 2L FOLFIRI",
    },
]

# --- Section 3.1: stratum identifiers ---------------------------------------------------
PRIMARY_STRATUM_ID = "PRIME_309_KRASMUT_FOLFOX_RANDOMISED"
WITHDRAWN_ETS_STRATUM_ID = "PRIME_309_R1_INDEPENDENT_EVALUABLE_KRASMUT_ETS30_D56"

TIME_COL_LABEL = "PFS Day (Central, RECIST)"
EVENT_COL_LABEL = "PD on Study (Central, RECIST) or Death"

PRIMARY_DISCREPANCY_NOTE = "176 vs 177 unresolved; see order O20"
PRIMARY_DISCREPANCY_DETAIL = {
    "this_table": {"n": 176, "events": 160, "median_pfs_days": 273.0},
    "independent_resolution": {"n": 177, "events": 161, "median_pfs_days": 273.0},
    "status": "unresolved",
    "resolution_required": "publish the symmetric difference by subject ID",
    "order": "O20",
    "carried_as": "data on the row, not smoothed away",
    # The note alone is a caveat with no size attached. `pds_break.discrepancy` enumerates
    # every one-subject resolution consistent with the independent 177/161/273.0 triple and
    # publishes the range of S(365) they span, so the row carries a *bounded* unknown rather
    # than an open-ended one. Numbers deliberately live in that receipt, not duplicated here.
    "bound": "pds_break.discrepancy.receipt()",
    "bound_artifact": "backend/resources/pds_break/discrepancy_176_vs_177.json",
}

# --- Section 3.1: the three strata that CANNOT be recomputed here -----------------------
# These require lesion-level RECIST / lesion-ladder tables that are not present in any
# artifact available to this repository. They are seeded as spec-declared values and
# carry derivation='spec_declared' so that no consumer can mistake a declared value for
# a recomputed one. They are also, and this is not a coincidence, exactly the strata with
# may_be_cited_as_a_benchmark = false.
SPEC_DECLARED_STRATA: list[dict[str, Any]] = [
    {
        "stratum_id": "PRIME_309_KRASMUT_FOLFOX_IMAGINGCOHORT",
        "n": 92,
        "events": 82,
        "median_pfs_days": 237.0,
        "s365": 0.207437,
        "s365_ci_low": 0.128657,
        "s365_ci_high": 0.299234,
        "landmark_selected": False,
        "may_be_cited_as_a_benchmark": False,
        "filter_chain": [
            {"step": "PRIME_309_KRASMUT_FOLFOX_RANDOMISED", "n_after": 176},
            {"step": "has central imaging record (lesion-level table)", "n_after": 92},
        ],
        "requires": "lesion-level RECIST table",
        "refusal_reason": (
            "imaging-cohort membership is a disease-phenotype selection, not a random "
            "subsample: in-ladder S(365) 0.2074 vs not-in-ladder 0.3841 (-17.66 pp, n=84). "
            "Citing it as a benchmark imports that selection into the comparator."
        ),
    },
    {
        "stratum_id": "PRIME_309_KRASMUT_FOLFOX_R1EVALUABLE_D56",
        "n": 80,
        "events": 73,
        "median_pfs_days": 246.0,
        "s365": 0.214220,
        "s365_ci_low": 0.130370,
        "s365_ci_high": 0.311866,
        "landmark_selected": True,
        "may_be_cited_as_a_benchmark": False,
        "filter_chain": [
            {"step": "PRIME_309_KRASMUT_FOLFOX_IMAGINGCOHORT", "n_after": 92},
            {"step": "response evaluable at day 56 (independent read)", "n_after": 80},
        ],
        "requires": "lesion-level RECIST table + day-56 assessment window",
        "refusal_reason": (
            "day-56 landmark selection on top of imaging-cohort selection. Net effect on "
            "S(365) is -7.83 pp at n=80 (-17.66 pp ladder membership, +2.76 pp landmark). "
            "A worse-prognosis phenotype, not a survivor-enriched subset."
        ),
    },
    {
        "stratum_id": "PRIME_309_KRASMUT_FOLFOX_PAIRED_D56",
        "n": 79,
        "events": 72,
        "median_pfs_days": 237.0,
        "s365": 0.217325,
        "s365_ci_low": 0.132373,
        "s365_ci_high": 0.315959,
        "landmark_selected": True,
        "may_be_cited_as_a_benchmark": False,
        "filter_chain": [
            {"step": "PRIME_309_KRASMUT_FOLFOX_R1EVALUABLE_D56", "n_after": 80},
            {"step": "baseline and day-56 measurements both present (paired)", "n_after": 79},
        ],
        "requires": "lesion-level RECIST table + paired baseline/day-56 measurements",
        "refusal_reason": (
            "pairing requirement adds a third selection layer on top of imaging-cohort "
            "membership and the day-56 landmark. Same direction, same reason."
        ),
    },
]

# --- Section 3.1: the withdrawn row ------------------------------------------------------
# Seeded on purpose. A 404 here would invite a consumer to recompute the number from raw
# data, which is the exact failure mode the withdrawal was meant to prevent.
#
# Note what this row does NOT contain: no `rate`, no `proportion`, no `x/n` field that
# could be divided. The withdrawn quantity is described in prose in `withdrawn_quantity`
# and is not available as a number anywhere in the payload. A consumer who wants to plot
# it has to type it in by hand, at which point it is their assertion, not the API's.
WITHDRAWN_ETS_STRATUM: dict[str, Any] = {
    "stratum_id": WITHDRAWN_ETS_STRATUM_ID,
    "n": 80,
    "events": None,
    "median_pfs_days": None,
    "s365": None,
    "s365_ci_low": None,
    "s365_ci_high": None,
    "landmark_selected": True,
    "may_be_cited_as_a_benchmark": False,
    "filter_chain": [
        {"step": "PRIME_309_KRASMUT_FOLFOX_R1EVALUABLE_D56", "n_after": 80},
        {"step": "ETS >=30% at day 56, independent read", "n_after": 80},
    ],
    "withdrawn": True,
    "withdrawn_on": "2026-08-09",
    "withdrawn_witnesses": 2,
    "withdrawn_quantity": (
        "a trial-level early-tumour-shrinkage rate on a denominator of 80, withdrawn as "
        "a benchmark on 2026-08-09 under two independent witnesses"
    ),
    "refusal_reason": (
        "the trial-level label was withdrawn on 2026-08-09 under two independent "
        "witnesses. The row is retained so that a request for it returns a reasoned "
        "refusal rather than a 404 that invites recomputation from raw data. The "
        "numerator and rate are deliberately absent from this payload."
    ),
}

# --- Section 3.5: direction of bias -------------------------------------------------------
BIAS_DIRECTIONS: list[dict[str, Any]] = [
    {
        "bias": "residual MSI-H contamination",
        "magnitude_pp": None,
        "magnitude_note": "~6 pp band (see contamination_band)",
        "direction": "depresses the comparator",
        "mechanism": (
            "pre-immunotherapy dMMR mCRC had worse outcomes (PFS HR 1.33 [1.12-1.57], "
            "OS HR 1.35 [1.13-1.61]), BRAF-driven"
        ),
        "flatters_index_arm": True,
    },
    {
        "bias": "lesion-ladder membership",
        "magnitude_pp": -17.66,
        "magnitude_note": "S(365) in-ladder 0.2074 vs not-in-ladder 0.3841, n=84",
        "direction": "depresses the comparator",
        "mechanism": "measurable disease at baseline is an eligibility correlate",
        "flatters_index_arm": True,
        "caveat": (
            "raw unadjusted contrast. It bounds the selection effect; it does not "
            "attribute it."
        ),
    },
    {
        "bias": "day-56 landmark alone",
        "magnitude_pp": 2.76,
        "magnitude_note": "net -7.83 pp at n=80 when combined with ladder membership",
        "direction": "raises the comparator",
        "mechanism": "conditioning on survival to day 56",
        "flatters_index_arm": False,
    },
]

BIAS_SUMMARY = (
    "Both known biases point the same way and both flatter STC-1010. The selection "
    "effect is roughly 3x the contamination effect, so any view that surfaces the "
    "contamination band without the selection caveat understates the problem by the "
    "larger of the two terms."
)

DENOMINATOR_HONESTY_STATEMENT = (
    "The correct primary denominator (176) narrows the margin to 2.23x from the 2.94x "
    "that the n=80 figure implied. The bigger denominator buys precision and therefore "
    "reduces the headroom the contamination argument leaned on."
)

# --- Section 5: read level ----------------------------------------------------------------
# Read bias is endpoint-directional. Recorded as a measured pair so the sensitivity limb
# is a lookup, never a choice.
READ_LEVEL_SENSITIVITY = {
    "deposit": "Colorec_Amgen_2006_262 (PACCE)",
    "n": 842,
    "central": {"events": 620, "median_pfs_days": 344.0, "s365": 0.4596},
    "investigator": {"events": 671, "median_pfs_days": 321.0, "s365": 0.3999},
    "direction": (
        "investigators are more optimistic on ORR and more pessimistic on PFS; the read "
        "bias is endpoint-directional, so there is no globally conservative choice"
    ),
    "rule": (
        "Match the comparator's read level to BreAK's protocol and ship the other as a "
        "declared sensitivity bound. Choosing the more favourable read is not permitted. "
        "Reader choice is a protocol lookup, never a computation."
    ),
}

# --- Section 7: forbidden operations --------------------------------------------------------
FORBIDDEN_OPERATIONS: list[dict[str, Any]] = [
    {
        "id": "no_imputation",
        "rule": "No imputation of any tumour measurement or genotype. Emit null plus a reason code.",
        "rejected_methods": [
            {"method": "MICE", "status": "rejected"},
            {"method": "BRAF inference", "status": "rejected"},
            {
                "method": "RF/XGB genotype bridge",
                "status": "rejected",
                "auc": 0.5329,
                "null_auc": 0.4991,
                "p_value": 0.134,
                "note": "indistinguishable from chance",
            },
            {"method": "TMB / mutation-density proxy for MSI", "status": "rejected"},
            {
                "method": "Immunoscore-from-TMB proxy",
                "status": "deleted",
                "note": "AUDIT_2026-08_HEX S-2, this repository's own; threshold was 20.0 mut/Mb",
            },
        ],
    },
    {
        "id": "no_psm_for_msi",
        "rule": "No propensity-score matching to fix MSI.",
        "why": (
            "PSM balances measured covariates. MSI here is a population-definition "
            "mismatch, not a covariate imbalance, and sidedness is a correlate not a "
            "determinant. A PS-matched control in a single-arm, zero-dosed setting emits "
            "an object that reads as a treatment comparison and cannot be one."
        ),
    },
    {
        "id": "no_pooling",
        "rule": (
            "No pooling across line of therapy, across adjuvant and metastatic, or across "
            "deposits with different first scheduled assessment windows."
        ),
        "evidence": {
            "prime_week8_coverage": "88-91%",
            "pacce_week8_coverage": "~10% (12-week cadence, no week-8 window)",
            "window_shift_56_to_81_days": {
                "shrinkage_ge_20pct_rate_at_56d": 0.625,
                "shrinkage_ge_20pct_rate_at_81d": 0.664,
                "delta_pp": 3.9,
                "mechanism": "pure selection, measurements held fixed",
            },
            "patients_lost_in_56_81_window": {
                "median_week8_ets_lost": 2.92,
                "median_week8_ets_retained": -30.13,
                "test": "Mann-Whitney",
                "p_value": 8.77e-12,
            },
            "only_valid_estimand": "within-trial delta(56->81): PACCE +2.85 pp, PRIME +6.53 pp",
            "week12_vs_week8": "a week-12 benchmark is an upper bound, never interchangeable",
        },
    },
    {
        "id": "no_cross_trial_ets_bar",
        "rule": (
            "No cross-trial ETS bar. The PRIME-alone week-8 rate is namespaced to PRIME "
            "and is never rendered beside another trial's rate."
        ),
    },
    {
        "id": "no_2x2_concordance_as_corroboration",
        "rule": (
            "No 2x2 concordance cells presented as corroboration. Given the two marginals "
            "and the agreement statistic the cells are algebraically forced; they are "
            "decoration, not evidence."
        ),
    },
]

# --- Section 6 ------------------------------------------------------------------------------
CROSS_CORPUS_JOIN_POLICY = {
    "policy": "logged refusal, never a synthetic key",
    "ledger": "backend/federation/bridge_resolver.py",
    "precedent_declined_class": "synthetic foreign key mapping MSK patient -> PDS patient",
    "covers": "any attempt to link a PDS subject to a GENIE/MSK patient",
}

# --- DDL ---------------------------------------------------------------------------------------
STRATUM_DDL = """
CREATE SCHEMA IF NOT EXISTS pds_break;

CREATE TABLE IF NOT EXISTS pds_break.stratum (
    stratum_id                   text PRIMARY KEY,
    n                            integer,
    events                       integer,
    median_pfs_days              numeric,
    s365                         numeric,
    s365_ci_low                  numeric,
    s365_ci_high                 numeric,
    time_col_label               text    NOT NULL,
    event_col_label              text    NOT NULL,
    read_level                   text    NOT NULL CHECK (read_level IN ('central','investigator')),
    may_be_cited_as_a_benchmark  boolean NOT NULL,
    filter_chain                 jsonb   NOT NULL,
    derivation                   text    NOT NULL CHECK (derivation IN ('recomputed_from_ipd','spec_declared')),
    landmark_selected            boolean NOT NULL,
    discrepancy_note             text,
    refusal_reason               text,
    CONSTRAINT stratum_benchmark_needs_numbers CHECK (
        may_be_cited_as_a_benchmark IS FALSE OR (s365 IS NOT NULL AND events IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS pds_break.contamination_band (
    id                     integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    source                 text    NOT NULL,
    doi                    text    NOT NULL,
    pooled_trials          jsonb   NOT NULL,
    numerator              integer NOT NULL,
    denominator            integer NOT NULL,
    point_estimate         numeric NOT NULL,
    bound_lower            numeric NOT NULL,
    bound_upper            numeric NOT NULL,
    band_width_pp_at_bound numeric NOT NULL,
    method                 text    NOT NULL,
    rate_independent       boolean NOT NULL DEFAULT TRUE,
    endpoint_independent   boolean NOT NULL DEFAULT TRUE
);
""".strip()
