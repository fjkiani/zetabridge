#!/usr/bin/env python3
"""
=============================================================================
QUARANTINE GUARD — SCAFFOLD ONLY. DO NOT USE OUTPUT FOR PREDICTIVE CLAIMS.
=============================================================================
This script writes patient_selection_enrichment_v1.QUARANTINED.csv only.

Measured poison on prior v1 artifact (n=8708):
  - LIVER_MET_BURDEN=unknown: 8708/8708 (100%)
  - IMMUNOSCORE_IS_PROXY=True: 8708/8708 (100%)  <- REMEDIATED (AUDIT_2026-08_HEX S-2):
    the TMB>=20.0 imputation is deleted; the axis now emits null +
    reason_code="no_validated_assay_in_corpus" and the feed null_contract is enforced.
  - TMB_SOURCE=pTMB_assay: 8707/8708 — FALSE LABEL: crc_tmb_matrix
    pTMB column equals tissue TMB (20342/20342 non-empty); not GuardantOMNI.

Honest enrichment path (do not invent numbers):
  backend/data/features/genie_crc/bayesian_prior_enrichment_feed_v3_psm.json
  IPTW n=236 + CO.26 published priors labeled NOT fitted.

Do not rename output to patient_selection_enrichment_v1.csv until real axes exist:
  liver-met burden, HalioDx/AtezoTRIBE Immunoscore-IC, GuardantOMNI plasma pTMB.
=============================================================================
"""
import os
import json
import math
import csv
import logging
from pathlib import Path

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("enrichment_builder")

# AUDIT_2026-08_HEX S-3: was hardcoded to one laptop, so neither this builder nor its
# FAIL-LOUD gates could run on CI, on Render, or on any other machine.
_REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_DIR = Path(
    os.environ.get(
        "GENIE_DATA_DIR", _REPO_ROOT / "backend" / "data" / "features" / "genie_crc"
    )
)

# AUDIT_2026-08_HEX S-2 — the Immunoscore-IC axis is refused, never imputed.
IMMUNOSCORE_REASON_CODE = "no_validated_assay_in_corpus"


# AUDIT_2026-08_HEX S-2. The TMB read is pinned to named constants so that a
# renamed upstream column fails the build instead of silently zeroing the table.
# `tmb` in this matrix is mutations per BASE; `tmb_mut_per_mb` is mutations per
# MEGABASE. They differ by exactly 1e6 and are not interchangeable.
TMB_VALUE_COLUMN = "tmb_mut_per_mb"
TMB_ASSAY_ID_COLUMN = "SEQ_ASSAY_ID"
TMB_PANEL_SIZE_COLUMN = "number_of_genes"
GUARDANT_FLAG_COLUMN = "IS_GUARDANT_PTMB"
TMB_ASSAY_TYPE_COLUMN = "TMB_ASSAY_TYPE"
# Assay-name tokens that identify a plasma cfDNA assay regardless of what the
# boolean flag says. In R20 the flag and the assay name disagree: SEQ_ASSAY_ID
# values PROV-GUARDANT360-V1 / -CDX / -V2 carry IS_GUARDANT_PTMB=False and
# TMB_ASSAY_TYPE=tissue_panel_TMB. Gating the plasma label on the flag alone
# would therefore mislabel plasma as tissue, which is the same class of defect
# as the original tissue-labelled-as-plasma bug running in reverse. Rows where
# the two sources disagree get their own source value and are never given
# either label.
PLASMA_ASSAY_NAME_TOKENS = ("GUARDANT",)
SOURCE_PLASMA = "pTMB_assay"
SOURCE_TISSUE = "tissue_TMB_proxy"
SOURCE_UNRESOLVED = "assay_provenance_unresolved"
REQUIRED_TMB_COLUMNS = (
    "PATIENT_ID",
    "SAMPLE_ID",
    TMB_VALUE_COLUMN,
    TMB_ASSAY_ID_COLUMN,
    TMB_PANEL_SIZE_COLUMN,
    GUARDANT_FLAG_COLUMN,
    TMB_ASSAY_TYPE_COLUMN,
)

# Panel-size strata used to expose the denominator confound. Edges in gene count.
PANEL_SIZE_EDGES = ((0, 60), (60, 150), (150, 350), (350, 600), (600, None))
# The mut/Mb cut the deleted proxy applied to every assay in the corpus at once.
RETIRED_PROXY_CUT_MUT_PER_MB = 20.0
# Minimum samples for an assay to enter the between-assay variance decomposition.
MIN_SAMPLES_PER_ASSAY = 20


def _is_truthy(value) -> bool:
    """Parse a CSV boolean without treating the string 'False' as true."""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "t", "1", "yes", "y"}


def _resolve_tmb_source(row):
    """Decide plasma vs tissue from two sources that disagree in this corpus.

    Returns (source, conflict). A conflict is not silently resolved in either
    direction: the row is marked unresolved so that no downstream consumer can
    read a provenance claim the corpus does not support.
    """
    flag_says_plasma = _is_truthy(row.get(GUARDANT_FLAG_COLUMN))
    assay_id = (row.get(TMB_ASSAY_ID_COLUMN) or "").upper()
    name_says_plasma = any(tok in assay_id for tok in PLASMA_ASSAY_NAME_TOKENS)
    if flag_says_plasma and name_says_plasma:
        return SOURCE_PLASMA, False
    if not flag_says_plasma and not name_says_plasma:
        return SOURCE_TISSUE, False
    return SOURCE_UNRESOLVED, True


def _to_int(value):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return None
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def _ranks(values):
    """Average ranks, ties shared - the rank transform Spearman requires."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        shared = 0.5 * ((i + 1) + (j + 1))
        for k in range(i, j + 1):
            ranks[order[k]] = shared
        i = j + 1
    return ranks


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def _spearman(xs, ys):
    if len(xs) < 3:
        return None
    return _pearson(_ranks(xs), _ranks(ys))


def _panel_stratum(genes):
    if genes is None:
        return "unknown"
    for lo, hi in PANEL_SIZE_EDGES:
        if genes >= lo and (hi is None or genes < hi):
            return f"{lo}-{hi - 1}" if hi is not None else f">={lo}"
    return "unknown"


def _measure_cross_assay_comparability(tmb_rows):
    """Quantify how much of the TMB signal is sequencing panel, not tumour.

    AUDIT_2026-08_HEX S-2 secondary evaluation. The audit killed the
    Immunoscore-from-TMB proxy because no calibration exists between tissue TMB
    and the Immunoscore-IC IHC assay. That argument is about a missing mapping.
    This function establishes the stronger, purely measurement-level claim: the
    quantity the proxy thresholded is not on a common scale across the assays in
    this corpus, so a fixed mut/Mb cut partitions patients by which panel their
    tumour happened to be sequenced on.

    Everything returned here is computed from the rows just parsed. Nothing is
    asserted from an earlier analysis.
    """
    positive = [r for r in tmb_rows if r["value"] > 0]
    with_panel = [r for r in positive if r["panel_genes"]]

    rho = _spearman(
        [float(r["panel_genes"]) for r in with_panel],
        [r["value"] for r in with_panel],
    )

    # OLS of log10(TMB) on log10(panel genes). A slope of -1 is what a pure
    # denominator effect predicts (same numerator, wider footprint); steeper
    # than -1 means the small panels also inflate the numerator by enriching
    # for hotspots.
    xs = [math.log10(float(r["panel_genes"])) for r in with_panel]
    ys = [math.log10(r["value"]) for r in with_panel]
    slope = None
    if len(xs) >= 3:
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx > 0:
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx

    # Between-assay variance of log10(TMB): a one-way decomposition on assays
    # with enough samples to have a stable mean.
    by_assay = {}
    for r in positive:
        by_assay.setdefault(r["assay"], []).append(math.log10(r["value"]))
    eligible = {a: v for a, v in by_assay.items() if len(v) >= MIN_SAMPLES_PER_ASSAY}
    between_fraction = None
    icc1 = None
    if len(eligible) >= 2:
        flat = [v for vals in eligible.values() for v in vals]
        grand = sum(flat) / len(flat)
        ss_total = sum((v - grand) ** 2 for v in flat)
        ss_between = sum(
            len(vals) * ((sum(vals) / len(vals)) - grand) ** 2 for vals in eligible.values()
        )
        if ss_total > 0:
            between_fraction = ss_between / ss_total
        k = len(eligible)
        n_tot = len(flat)
        df_b = k - 1
        df_w = n_tot - k
        if df_b > 0 and df_w > 0:
            ms_between = ss_between / df_b
            ms_within = (ss_total - ss_between) / df_w
            # Balanced-design group size for ICC(1).
            n0 = (
                n_tot
                - sum(len(v) ** 2 for v in eligible.values()) / n_tot
            ) / df_b
            if ms_between > 0 and n0 > 0:
                icc1 = (ms_between - ms_within) / (ms_between + (n0 - 1) * ms_within)

    # Per-stratum behaviour of the retired cut. If the cut were measuring
    # biology these fractions would be flat across panel size.
    strata = {}
    for r in positive:
        strata.setdefault(_panel_stratum(r["panel_genes"]), []).append(r["value"])
    stratum_report = {
        name: {
            "n": len(vals),
            "median_mut_per_mb": round(_median(vals), 4),
            "fraction_at_or_above_retired_cut": round(
                sum(1 for v in vals if v >= RETIRED_PROXY_CUT_MUT_PER_MB) / len(vals), 4
            ),
            "max_mut_per_mb": round(max(vals), 4),
        }
        # Ordered by lower gene-count edge, not lexically: "60-149" must not sort
        # after "350-599" in a table whose whole point is the monotone trend.
        for name, vals in sorted(
            strata.items(), key=lambda kv: int(kv[0].lstrip(">=").split("-")[0] or 0)
        )
        if vals
    }
    pooled_fraction = (
        sum(1 for r in positive if r["value"] >= RETIRED_PROXY_CUT_MUT_PER_MB) / len(positive)
        if positive
        else None
    )

    # The widest same-corpus split the retired cut would have produced.
    assay_medians = {
        a: _median(vals) for a, vals in by_assay.items() if len(vals) >= MIN_SAMPLES_PER_ASSAY
    }
    extremes = None
    if len(assay_medians) >= 2:
        hi = max(assay_medians.items(), key=lambda kv: kv[1])
        lo = min(assay_medians.items(), key=lambda kv: kv[1])
        hi_vals = [10 ** v for v in by_assay[hi[0]]]
        lo_vals = [10 ** v for v in by_assay[lo[0]]]
        extremes = {
            "highest_median_assay": hi[0],
            "highest_median_mut_per_mb": round(10 ** hi[1], 4),
            "highest_median_n": len(hi_vals),
            "highest_fraction_at_or_above_retired_cut": round(
                sum(1 for v in hi_vals if v >= RETIRED_PROXY_CUT_MUT_PER_MB) / len(hi_vals), 4
            ),
            "lowest_median_assay": lo[0],
            "lowest_median_mut_per_mb": round(10 ** lo[1], 4),
            "lowest_median_n": len(lo_vals),
            "lowest_fraction_at_or_above_retired_cut": round(
                sum(1 for v in lo_vals if v >= RETIRED_PROXY_CUT_MUT_PER_MB) / len(lo_vals), 4
            ),
            "median_ratio": round((10 ** hi[1]) / (10 ** lo[1]), 2) if lo[1] is not None else None,
        }

    return {
        "measured_by": "scripts/s14/build_enrichment_matrix.py::_measure_cross_assay_comparability",
        "value_column": TMB_VALUE_COLUMN,
        "unit": "mutations per megabase",
        "n_samples": len(tmb_rows),
        "n_samples_positive": len(positive),
        "n_assays": len(by_assay),
        "n_assays_in_variance_decomposition": len(eligible),
        "min_samples_per_assay": MIN_SAMPLES_PER_ASSAY,
        "spearman_rho_panel_genes_vs_tmb": round(rho, 4) if rho is not None else None,
        "ols_slope_log10_tmb_on_log10_panel_genes": round(slope, 4) if slope is not None else None,
        "pure_denominator_slope": -1.0,
        "between_assay_variance_fraction": round(between_fraction, 4)
        if between_fraction is not None
        else None,
        "icc1": round(icc1, 4) if icc1 is not None else None,
        "retired_cut_mut_per_mb": RETIRED_PROXY_CUT_MUT_PER_MB,
        "pooled_fraction_at_or_above_retired_cut": round(pooled_fraction, 4)
        if pooled_fraction is not None
        else None,
        "by_panel_size_stratum": stratum_report,
        "widest_same_corpus_split": extremes,
        "interpretation": (
            "The retired IMMUNOSCORE_IC proxy thresholded this column at "
            f"{RETIRED_PROXY_CUT_MUT_PER_MB} mut/Mb across every assay at once. The "
            "fractions above are not flat across panel size, so that cut sorts "
            "patients by sequencing assay before it sorts them by tumour biology. "
            "This is a measurement-level refusal and is independent of, and stronger "
            "than, the absence of a TMB-to-Immunoscore-IC calibration."
        ),
        "admits_threshold_across_assays": False,
    }


class NullContractViolation(RuntimeError):
    """Raised when a builder would populate a field its own feed declares null-only."""


def _enforce_null_contract(feed_meta: dict, field: str) -> None:
    """Turn the feed's prose null_contract into an executable guard.

    The v1/v2 feeds both carry a null_contract entry for ``immunoscore_ic`` that says,
    verbatim, not to invent it from tissue TMB. Before this guard existed the builder
    did exactly that. Now the contract fails the build instead of decorating it.
    """
    contract = (feed_meta.get("null_contract") or {}).get(field)
    if contract is None:
        raise NullContractViolation(
            f"feed declares no null_contract for {field!r}; refusing to guess a policy"
        )
    lowered = contract.lower()
    if "do not invent" not in lowered and "do not" not in lowered:
        raise NullContractViolation(
            f"null_contract for {field!r} no longer forbids imputation: {contract!r}"
        )
    logger.info("null_contract enforced for %s: %s", field, contract)

def build_matrix():
    logger.info("Initializing Patient-Selection Enrichment Matrix build (V1)")
    
    # 1. Load the Feed definition
    feed_file = BASE_DIR / "enrichment_model_v1_feed.json"
    if not feed_file.exists():
        # AUDIT_2026-08_HEX S-3. This used to `return`, which exits 0. A CI job
        # invoking this builder against an empty GENIE_DATA_DIR would then go
        # green without ever reaching `_enforce_null_contract` — the S-2 guard
        # would be shipped untested by a build that reported success. A missing
        # input is a failed build, not a no-op.
        raise SystemExit(
            f"FAIL-LOUD: feed not found at {feed_file}. Set GENIE_DATA_DIR to the "
            "directory holding enrichment_model_v1_feed.json (repo default is "
            "backend/data/features/genie_crc, the vendored feeds are in "
            "datasets/genie_r20). Refusing to exit 0 on a build that did nothing."
        )


    with open(feed_file) as f:
        feed_meta = json.load(f)
        
    logger.info(f"Loaded schema: {feed_meta['model']}")
    
    # 2. Extract Liver Met Status
    # Using existing cBioPortal / MSK data as fallback
    liver_met_data = {}
    cbioportal_file = BASE_DIR.parent / "cbioportal_crc_unified.csv"
    if cbioportal_file.exists():
        with open(cbioportal_file) as f:
            reader = csv.DictReader(f)
            for row in reader:
                # Naive mapping for demonstration of separate extraction
                patient_id = row.get("PATIENT_ID")
                # Look for metastatic site terms
                sites = str(row.get("METASTATIC_SITE", "")).lower()
                if "liver" in sites:
                    liver_met_data[patient_id] = "high" # Binary proxy
                elif sites and sites != "na" and sites != "none":
                    liver_met_data[patient_id] = "none" # Has mets, but not liver
                else:
                    liver_met_data[patient_id] = "unknown"
    
    # 3. Extract TMB
    #
    # AUDIT_2026-08_HEX S-2 (second defect, found while remediating the first).
    # This block used to read row["pTMB"] then row["TMB"]. Neither column exists
    # in crc_tmb_matrix.csv - the value columns are `tmb` (mutations per BASE)
    # and `tmb_mut_per_mb` (mutations per MEGABASE; the two differ by exactly
    # 1e6). csv.DictReader returns None for an absent key, so both branches were
    # dead, tmb_data stayed empty, and the builder wrote a 0-row file and exited
    # 0. Every "measured" count in the receipt below was then measured over zero
    # rows, which made `immunoscore_proxy_rows_measured: 0` true for the wrong
    # reason: there were no rows that could carry a proxy. A receipt that can
    # only ever report zero is the same unfalsifiable artefact S-2 deleted, so
    # the column read is pinned to a named constant and schema drift fails loud.
    #
    # The source label is fixed in the same pass. `pTMB_assay` (GuardantOMNI
    # plasma) is now asserted per row off IS_GUARDANT_PTMB, never off a value
    # merely being present. That flag is False on 100% of R20 rows, so this
    # corpus can only emit tissue_TMB_proxy.
    tmb_data = {}
    matrix_file = BASE_DIR / "crc_tmb_matrix.csv"
    if not matrix_file.exists():
        raise SystemExit(
            f"FAIL-LOUD: TMB matrix not found at {matrix_file}. This builder has no "
            "fallback TMB source; a missing matrix is a failed build, not an empty "
            "column. Set GENIE_DATA_DIR to the directory holding crc_tmb_matrix.csv."
        )

    tmb_rows = []
    with open(matrix_file) as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        missing = [c for c in REQUIRED_TMB_COLUMNS if c not in header]
        if missing:
            raise SystemExit(
                f"FAIL-LOUD: schema drift in {matrix_file.name}. Missing required "
                f"column(s) {missing}. Present: {sorted(header)}. Refusing to fall "
                f"back to a differently scaled column: `tmb` is mut/base while "
                f"`{TMB_VALUE_COLUMN}` is mut/Mb, so a silent substitution moves "
                "every value by a factor of 1e6."
            )
        for row in reader:
            raw = (row.get(TMB_VALUE_COLUMN) or "").strip()
            if not raw or raw.upper() in {"NA", "NAN", "NULL", "NONE"}:
                continue
            try:
                value = float(raw)
            except ValueError:
                continue
            tmb_rows.append(
                {
                    "sample_id": row.get("SAMPLE_ID") or "",
                    "patient_id": row.get("PATIENT_ID"),
                    "value": value,
                    # Per-row provenance. A plasma label is earned by the flag
                    # AND the assay name agreeing, never by a value being
                    # non-empty, and never by one source alone.
                    "source": _resolve_tmb_source(row)[0],
                    "assay": row.get(TMB_ASSAY_ID_COLUMN) or "unknown",
                    "panel_genes": _to_int(row.get(TMB_PANEL_SIZE_COLUMN)),
                }
            )

    if not tmb_rows:
        raise SystemExit(
            f"FAIL-LOUD: 0 usable rows parsed from {matrix_file.name} column "
            f"{TMB_VALUE_COLUMN!r}. The previous version of this builder reached "
            "exactly this state silently and exited 0."
        )

    # One row per patient, deterministically, and count what that collapse costs.
    # R20 carries more samples than patients, so "last row wins" was selecting a
    # value by file order. Sorting first makes the choice reproducible; the
    # counters below make it auditable - and because the value scale is
    # assay-dependent (see _measure_cross_assay_comparability), a patient whose
    # samples span two assays has no single TMB to collapse to.
    tmb_rows.sort(key=lambda r: (str(r["patient_id"]), r["sample_id"]))
    seen = {}
    for r in tmb_rows:
        pid = r["patient_id"]
        if pid in seen:
            seen[pid]["n"] += 1
            seen[pid]["assays"].add(r["assay"])
            continue
        seen[pid] = {"n": 1, "assays": {r["assay"]}}
        tmb_data[pid] = {
            "value": r["value"],
            "source": r["source"],
            "assay": r["assay"],
            "panel_genes": r["panel_genes"],
        }
    provenance_conflicts = sum(1 for r in tmb_rows if r["source"] == SOURCE_UNRESOLVED)
    conflicting_assays = sorted(
        {r["assay"] for r in tmb_rows if r["source"] == SOURCE_UNRESOLVED}
    )
    if provenance_conflicts:
        logger.warning(
            "%d row(s) across %d assay(s) have an assay name and a %s flag that "
            "disagree about plasma vs tissue: %s. They are emitted as %r and carry "
            "no provenance claim.",
            provenance_conflicts,
            len(conflicting_assays),
            GUARDANT_FLAG_COLUMN,
            conflicting_assays,
            SOURCE_UNRESOLVED,
        )
    multi_sample_patients = sum(1 for v in seen.values() if v["n"] > 1)
    discordant_assay_patients = sum(1 for v in seen.values() if len(v["assays"]) > 1)
    samples_discarded_by_collapse = len(tmb_rows) - len(tmb_data)
    logger.info(
        "TMB parsed: %d sample rows -> %d patients (%d multi-sample, %d spanning "
        "more than one assay, %d sample rows dropped by collapse)",
        len(tmb_rows),
        len(tmb_data),
        multi_sample_patients,
        discordant_assay_patients,
        samples_discarded_by_collapse,
    )

    # Cross-assay comparability, measured here rather than assumed downstream.
    comparability = _measure_cross_assay_comparability(tmb_rows)
    logger.warning(
        "TMB is not on a common scale across %d assays: %.1f%% of log10(TMB) "
        "variance is between assays (ICC=%.3f), Spearman(panel genes, TMB) rho=%.4f. "
        "A fixed mut/Mb cut partitions this corpus by assay, not by biology.",
        comparability["n_assays"],
        100.0 * comparability["between_assay_variance_fraction"],
        comparability["icc1"],
        comparability["spearman_rho_panel_genes_vs_tmb"],
    )

    # 4. Immunoscore-IC — REFUSED, not imputed.
    #
    # AUDIT_2026-08_HEX S-2. This block previously derived IMMUNOSCORE_IC_PROXY from
    # tissue TMB with a hard threshold of 20.0 mut/Mb and shipped it under a field name
    # that claims Immunoscore-IC, a specific validated IHC assay. No calibration between
    # tissue TMB and that assay exists anywhere in this repo or in the cited literature.
    #
    # The feed's own null_contract already forbade it, verbatim:
    #   immunoscore_ic: "If missing, do NOT invent from tissue TMB; leave null or use
    #                    HalioDx/AtezoTRIBE only"
    # so the builder was violating its own schema. That contract is now ENFORCED below
    # rather than documented, and the enforcement is covered by
    # backend/routers/test_audit_remediation.py::test_s2_*.
    #
    # It also inverts the biology it was standing in for: MSI-H mCRC is BRAF-enriched and
    # KRAS-depleted, so a mutation-density filter strips the population it claims to
    # describe. In the sibling PRIME deposit, 0/352 KRAS-mutant subjects carry a BRAF
    # result against 489/514 wild-types — the hotspot panel has an empty intersection
    # with the stratum of interest by assay design.
    #
    # A null with a reason code is a usable input. A proxy with an is_proxy flag is a
    # number that will be plotted.
    _enforce_null_contract(feed_meta, "immunoscore_ic")
    immunoscore_data = {
        pid: {
            "score": None,
            "reason_code": IMMUNOSCORE_REASON_CODE,
            "refused_method": "tissue_TMB_imputation",
        }
        for pid in tmb_data
    }

    # 5. Join and output
    joined_records = []
    patient_ids = set(list(liver_met_data.keys()) + list(tmb_data.keys()))
    
    for pid in patient_ids:
        record = {
            "PATIENT_ID": pid,
            "LIVER_MET_BURDEN": liver_met_data.get(pid, "unknown"),
            # AUDIT_2026-08_HEX S-2. This column was called `pTMB` while carrying
            # tissue panel TMB - the same false label the module docstring records
            # for TMB_SOURCE. The name now states the quantity and its unit, and
            # the assay context travels with the value because the value is only
            # interpretable conditional on the assay that produced it.
            "TMB_MUT_PER_MB": tmb_data.get(pid, {}).get("value", "NA"),
            "TMB_SOURCE": tmb_data.get(pid, {}).get("source", "unknown"),
            "TMB_ASSAY_ID": tmb_data.get(pid, {}).get("assay", "unknown"),
            "TMB_PANEL_GENES": tmb_data.get(pid, {}).get("panel_genes") or "NA",
            "TMB_CROSS_ASSAY_COMPARABLE": False,
            # Null + reason code. There is deliberately no IMMUNOSCORE_IS_PROXY column:
            # a boolean flag next to a populated value is what let the proxy survive.
            "IMMUNOSCORE_IC": None,
            "IMMUNOSCORE_IC_REASON_CODE": immunoscore_data.get(pid, {}).get(
                "reason_code", IMMUNOSCORE_REASON_CODE
            ),
        }
        joined_records.append(record)
        
    # Hard quarantine: never write a clean predictive filename until real axes exist.
    out_path = BASE_DIR / "patient_selection_enrichment_v1.QUARANTINED.csv"
    with open(out_path, 'w', newline='') as f:
        if joined_records:
            writer = csv.DictWriter(f, fieldnames=joined_records[0].keys())
            writer.writeheader()
            writer.writerows(joined_records)

    n = len(joined_records)
    liver_unk = sum(1 for r in joined_records if r.get("LIVER_MET_BURDEN") == "unknown")
    # AUDIT_2026-08_HEX S-2. This used to be the literal `0` with a comment saying
    # the proxy was gone. A hardcoded zero reports zero whether or not the proxy
    # came back, which makes it the same unfalsifiable artefact as the boolean
    # flag S-2 deleted. Count it off the rows that were actually written, so a
    # reintroduced proxy column shows up here instead of being asserted away.
    proxy_columns = sorted({k for r in joined_records for k in r if "PROXY" in k.upper()})
    proxy_true = sum(
        1
        for r in joined_records
        for k, v in r.items()
        if "PROXY" in k.upper() and v not in (None, "", False)
    )
    immunoscore_null = sum(1 for r in joined_records if r.get("IMMUNOSCORE_IC") is None)
    ptmb_label = sum(1 for r in joined_records if r.get("TMB_SOURCE") == "pTMB_assay")
    receipt = {
        "artifact": "patient_selection_enrichment_v1.csv",
        "quarantined_as": out_path.name,
        "status": "QUARANTINED",
        "fit_status": "NOT_FITTED",
        "do_not_use_for": [
            "predictive claims",
            "patient selection enrichment models",
            "pTMB ≥28 Guardant thresholds",
            "Immunoscore-IC interaction claims (the axis is null by refusal, not by absence of effort)",
            "liver-met burden stratification",
        ],
        "honest_path": "bayesian_prior_enrichment_feed_v3_psm.json",
        "measured_counts": {
            "n_rows": n,
            "LIVER_MET_BURDEN_unknown": liver_unk,
            # Measured, not declared. The retired column name is recorded in this
            # file's module docstring, which is where a withdrawal record belongs;
            # repeating it as a live dict key is how a dead axis stays reachable.
            "immunoscore_proxy_columns_present": proxy_columns,
            "immunoscore_proxy_rows_measured": proxy_true,
            "IMMUNOSCORE_IC_null": immunoscore_null,
            "IMMUNOSCORE_IC_reason_code": IMMUNOSCORE_REASON_CODE,
            "TMB_SOURCE_pTMB_assay": ptmb_label,
            "tmb_sample_rows_parsed": len(tmb_rows),
            "tmb_patients_after_collapse": len(tmb_data),
            "tmb_multi_sample_patients": multi_sample_patients,
            "tmb_patients_spanning_more_than_one_assay": discordant_assay_patients,
            "tmb_sample_rows_dropped_by_collapse": samples_discarded_by_collapse,
            "tmb_collapse_rule": "first sample per patient after sorting on (PATIENT_ID, SAMPLE_ID)",
            "tmb_assay_provenance_conflicts": provenance_conflicts,
            "tmb_assay_provenance_conflicting_assays": conflicting_assays,
            "tmb_assay_provenance_conflict_rule": (
                f"a row is labelled {SOURCE_PLASMA!r} only when {GUARDANT_FLAG_COLUMN} "
                "is truthy AND SEQ_ASSAY_ID names a plasma assay; disagreement emits "
                f"{SOURCE_UNRESOLVED!r} rather than picking a side"
            ),
        },
        # AUDIT_2026-08_HEX S-2, second defect. Withdrawal record for the read
        # that produced every prior version of this receipt.
        "retired_reads": {
            "columns_previously_read": ["pTMB", "TMB"],
            "columns_actually_present": [TMB_VALUE_COLUMN, "tmb"],
            "consequence": (
                "csv.DictReader returned None for both requested keys, so the "
                "extraction loop wrote nothing and this builder exited 0 with an "
                "empty table. n_rows and immunoscore_proxy_rows_measured were "
                "therefore vacuous."
            ),
            "fix": (
                "the value column is pinned to the module constant "
                f"{TMB_VALUE_COLUMN!r}; a missing required column now raises "
                "SystemExit instead of yielding an empty table."
            ),
        },
        "retired_columns": {
            "pTMB": (
                "renamed to TMB_MUT_PER_MB. The column carried tissue panel TMB "
                "while its name claimed GuardantOMNI plasma pTMB. The pTMB_assay "
                "source label is now asserted per row off IS_GUARDANT_PTMB, which "
                "is False on every row of this corpus."
            )
        },
        # Measured in this run, from the rows this run parsed.
        "cross_assay_comparability": comparability,
        "producer_script": "scripts/s14/build_enrichment_matrix.py",
        "producer_note": "Scaffold-only until real liver-met / Immunoscore-IC / GuardantOMNI pTMB axes exist.",
    }
    receipt_path = BASE_DIR / "patient_selection_enrichment_v1.QUARANTINE.json"
    with open(receipt_path, "w") as rf:
        json.dump(receipt, rf, indent=2)
        rf.write("\n")

    logger.error(
        "QUARANTINED scaffold written (NOT FITTED / not for predictive claims): %s (%d rows). "
        "liver_unknown=%d/%d immunoscore_proxy=%d/%d false_pTMB_assay_label=%d/%d. "
        "Honest path: bayesian_prior_enrichment_feed_v3_psm.json",
        out_path, n, liver_unk, n, proxy_true, n, ptmb_label, n,
    )

if __name__ == "__main__":
    build_matrix()
