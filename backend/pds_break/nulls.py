"""The receipted nulls served by ``GET /pds/nulls``.

Normative source: ``docs/PDS_BREAK_INTEGRATION_SPEC.md`` sections 3.2 and 4.

A null here is a *measured* absence with a denominator attached, not "we did not find it".
The distinction is the whole point: an unmeasured absence licenses a guess, because nobody
can say how hard anyone looked. A measured absence with a search denominator does not — and
each entry below therefore carries what was searched, how much of it was searched, and how
many candidate hits survived adjudication.

Three further rules are enforced by construction rather than by review:

* Every entry carries ``admits_estimate: false`` and a ``reason_code``. There is no field
  anywhere in this module that a consumer could read as a prevalence, a rate, or an
  imputable quantity.
* The MSI entry states explicitly that it does **not** establish MMR was never measured,
  only that it was not deposited. Over-claiming a null is the mirror image of inventing a
  value and is just as wrong.
* Nothing here is cross-referenced into a joint estimate. Two independent nulls in two
  corpora corroborate each other's *absence*; they do not combine into a number.
"""
from __future__ import annotations

from typing import Any

SPEC_SECTION = "docs/PDS_BREAK_INTEGRATION_SPEC.md sections 3.2 and 4"

MSI_NULL: dict[str, Any] = {
    "field": "MSI / MMR status",
    "corpus": "PDS deposited clinical-trial corpus",
    "reason_code": "not_deposited_in_corpus",
    "search": {
        "deposits_searched": 94,
        "columns_searched": 45_949,
        "character_columns_searched": 27_872,
        "distinct_values_searched": 614_738,
        "high_cardinality_where_probes": {"first_pass": 750, "second_pass": 2_334, "total": 3_084},
        "unscanned": 0,
        "raw_value_hits": 53,
        "surviving_adjudication": 0,
    },
    "corroboration": {
        "independent_corpus": "AACR GENIE R20 CRC",
        "finding": (
            "MSI_STATUS non-null 0 of 24,109 samples; the column is structurally absent "
            "rather than sparsely populated"
        ),
        "artifact": "datasets/genie_r20/MSI_ABSENT.md",
        "audit_finding": "AUDIT_2026-08_HEX S-1",
        "note": (
            "two corpora, independently searched, both null. That corroborates the "
            "absence. It does not combine into an estimate — there is no denominator on "
            "which a prevalence could be computed, because the variable was never "
            "recorded, not recorded-and-missing."
        ),
    },
    "admits_estimate": False,
    "admits_imputation": False,
    "admits_proxy": False,
    "rejected_proxies": [
        "TMB / mutation-density threshold as an MSI surrogate",
        "propensity-score matching to balance MSI (spec section 7.2: MSI here is a "
        "population-definition mismatch, not a covariate imbalance)",
    ],
    "does_not_establish": (
        "that MMR status was never measured — only that it was not deposited. The trials "
        "predate routine universal MMR testing in some settings and the deposit schema "
        "carries no field for it; neither fact licenses an inference about what was done "
        "at the sites."
    ),
    "consequence": (
        "the comparator population is unselected for the defining variable of BreAK Arm "
        "2A-1 (MSS/pMMR). That mismatch is handled as a band, never as an adjustment — "
        "see /pds/contamination_band."
    ),
    "open_access_request": "dac_requests/msi_mss_scrna_egas50000000830.md",
}

IRECIST_NULL: dict[str, Any] = {
    "field": "iRECIST / irRC immune-response assessment",
    "corpus": "PDS deposited clinical-trial corpus",
    "reason_code": "not_present_in_corpus",
    "search": {
        "tables_searched": 1_517,
        "caslibs_searched": 82,
        "hits": 0,
    },
    "admits_estimate": False,
    "admits_imputation": False,
    "admits_proxy": False,
    "consequence": (
        "no deposited comparator can be scored on immune-response criteria. A RECIST 1.1 "
        "comparator read against an iRECIST index arm is a criteria mismatch, and "
        "pseudoprogression handling differs between the two, so the mismatch is not "
        "sign-neutral. It must be declared on any figure that pairs them, not silently "
        "absorbed."
    ),
    "source": SPEC_SECTION,
}

DTH_NULL: dict[str, Any] = {
    "field": "delayed-type hypersensitivity (DTH) / vaccine immune readout",
    "corpus": "PDS deposited clinical-trial corpus",
    "reason_code": "only_placebo_arm_deposited",
    "search": {
        "vaccine_deposits_in_corpus": 1,
        "arms_deposited": "placebo arm only",
        "subjects": 507,
    },
    "admits_estimate": False,
    "admits_imputation": False,
    "admits_proxy": False,
    "consequence": (
        "the corpus contains no deposited active-vaccine arm, so there is no external "
        "immunologic-response distribution to compare an STC-1010 readout against. A "
        "placebo arm bounds background rates; it is not a vaccine comparator, and using "
        "it as one would understate the active-arm distribution by construction."
    ),
    "source": SPEC_SECTION,
}

NULLS: list[dict[str, Any]] = [MSI_NULL, IRECIST_NULL, DTH_NULL]

SUMMARY = (
    "Three measured nulls, each with a search denominator. None of them admits an "
    "estimate, an imputation, or a proxy. Where a null is load-bearing for a comparison "
    "(MSI), the mismatch is carried as a band on the comparator, not repaired."
)


def payload() -> dict[str, Any]:
    return {
        "nulls": NULLS,
        "count": len(NULLS),
        "summary": SUMMARY,
        "rule": (
            "a null with a denominator is evidence of absence; a null without one is "
            "absence of evidence. Every entry here carries its denominator."
        ),
    }
