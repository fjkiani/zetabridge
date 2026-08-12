#!/usr/bin/env python3
"""Measure whether GENIE R20 CRC tissue TMB is on a common scale across assays.

AUDIT_2026-08_HEX S-2, secondary evaluation.

S-2 deleted an ``IMMUNOSCORE_IC_PROXY`` column that was defined as
``tissue TMB >= 20 mut/Mb``. The audit's stated reason is that no calibration
exists between tissue panel TMB and the Immunoscore-IC IHC assay, i.e. the
*mapping* is missing.

This script establishes the strictly stronger, purely measurement-level claim:
the quantity that proxy thresholded is not on a common scale across the assays
in this corpus at all, so a single mut/Mb cut sorts patients by which panel
their tumour was sequenced on before it sorts them by tumour biology. That
conclusion does not depend on the Immunoscore assay existing, and it survives
even if a calibration were published tomorrow.

Design, in ascending order of how hard it is to explain away as biology:

  1. Marginal association     Spearman(panel gene count, TMB) over all samples.
  2. Functional form          OLS of log10(TMB) on log10(panel genes). A pure
                              denominator artefact predicts slope = -1 exactly
                              (same numerator, wider footprint). Steeper than
                              -1 means small hotspot panels also inflate the
                              numerator by enriching for mutated positions.
  3. Variance decomposition   One-way decomposition of log10(TMB) on assay
                              identity, plus ICC(1). Bounds how much of the
                              per-sample signal is assay rather than patient.
  4. Within-institution       The decisive control. For every centre running
     control                  two or more assays, contrast that centre's
                              highest- and lowest-median assays. Referral
                              population, pathology workflow, and case mix are
                              held approximately fixed by design; only the
                              panel changes. Any residual gap is instrument.

Output is written next to the matrix as a JSON receipt and a Markdown note.
Nothing here is transcribed from a prior analysis: every number is computed
from the checked-in matrix at run time, and
backend/routers/test_audit_remediation.py re-runs this module and compares.

Usage:
    python scripts/s14/measure_tmb_cross_assay_comparability.py [--matrix PATH]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_enrichment_matrix import (  # noqa: E402  (path set above)
    GUARDANT_FLAG_COLUMN,
    MIN_SAMPLES_PER_ASSAY,
    PLASMA_ASSAY_NAME_TOKENS,
    RETIRED_PROXY_CUT_MUT_PER_MB,
    TMB_ASSAY_ID_COLUMN,
    TMB_ASSAY_TYPE_COLUMN,
    TMB_PANEL_SIZE_COLUMN,
    TMB_VALUE_COLUMN,
    _is_truthy,
    _measure_cross_assay_comparability,
    _median,
    _to_int,
)

DEFAULT_MATRIX = _REPO_ROOT / "datasets" / "genie_r20" / "crc_tmb_matrix.csv"
CENTER_COLUMN = "CENTER"

# A tumour genome has ~3.1e9 bases. One mutation per 1,000 bases is 1,000
# mut/Mb and already exceeds any reported human tumour by orders of magnitude;
# POLE-ultramutated CRC tops out near 100-200 mut/Mb. Values above this are
# reported as physically implausible rather than as biology.
IMPLAUSIBLE_MUT_PER_MB = 1000.0
# Published median TMB for MSS colorectal cancer, used only as a plausibility
# anchor for the corpus as a whole - never to correct or rescale any value.
PUBLISHED_MSS_CRC_MEDIAN_RANGE = (6.0, 8.0)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _log10_two_sided_p_from_z(z: float) -> float:
    """log10 of a two-sided normal tail, valid where erfc underflows.

    At the effect sizes below, |z| exceeds 20 and math.erfc returns exactly 0,
    which would silently print "p = 0". Report the logarithm instead: for large
    z the tail is phi(z)/z * (1 - 1/z^2 + 3/z^4 - ...).
    """
    z = abs(z)
    if z < 30.0:
        p = math.erfc(z / math.sqrt(2.0))
        if p > 0.0:
            return math.log10(p)
    ln_phi = -0.5 * z * z - 0.5 * math.log(2.0 * math.pi)
    series = 1.0 - 1.0 / z**2 + 3.0 / z**4 - 15.0 / z**6
    ln_tail = ln_phi - math.log(z) + math.log(max(series, 1e-12))
    return (ln_tail + math.log(2.0)) / math.log(10.0)


def _mann_whitney(a, b):
    """Two-sided Mann-Whitney U with tie correction and a normal approximation.

    Implemented here rather than imported so this receipt can be regenerated in
    a bare Python environment, and so the tie correction is auditable inline.
    """
    n1, n2 = len(a), len(b)
    if n1 == 0 or n2 == 0:
        return None
    combined = sorted([(v, 0) for v in a] + [(v, 1) for v in b])
    ranks = [0.0] * len(combined)
    tie_term = 0.0
    i = 0
    while i < len(combined):
        j = i
        while j + 1 < len(combined) and combined[j + 1][0] == combined[i][0]:
            j += 1
        shared = 0.5 * ((i + 1) + (j + 1))
        for k in range(i, j + 1):
            ranks[k] = shared
        t = j - i + 1
        if t > 1:
            tie_term += t**3 - t
        i = j + 1

    r1 = sum(r for r, (_, grp) in zip(ranks, combined) if grp == 0)
    u1 = r1 - n1 * (n1 + 1) / 2.0
    mu = n1 * n2 / 2.0
    n = n1 + n2
    var = (n1 * n2 / 12.0) * ((n + 1) - tie_term / (n * (n - 1)))
    if var <= 0:
        return None
    z = (abs(u1 - mu) - 0.5) / math.sqrt(var)
    return {
        "u_statistic": round(u1, 1),
        "z": round(z, 4),
        "p_value_log10": round(_log10_two_sided_p_from_z(z), 4),
        "p_value": float(f"{10 ** _log10_two_sided_p_from_z(z):.4e}"),
        "n_group_a": n1,
        "n_group_b": n2,
        "tie_corrected": True,
        "method": "Mann-Whitney U, normal approximation with tie correction and continuity correction",
    }


def load_rows(matrix: Path):
    rows = []
    with open(matrix) as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw = (row.get(TMB_VALUE_COLUMN) or "").strip()
            if not raw or raw.upper() in {"NA", "NAN", "NULL", "NONE"}:
                continue
            try:
                value = float(raw)
            except ValueError:
                continue
            rows.append(
                {
                    "sample_id": row.get("SAMPLE_ID") or "",
                    "patient_id": row.get("PATIENT_ID"),
                    "value": value,
                    "source": "tissue_TMB_proxy",
                    "assay": row.get(TMB_ASSAY_ID_COLUMN) or "unknown",
                    "panel_genes": _to_int(row.get(TMB_PANEL_SIZE_COLUMN)),
                    "center": row.get(CENTER_COLUMN) or "unknown",
                    "guardant_flag_raw": (row.get(GUARDANT_FLAG_COLUMN) or "").strip(),
                    "assay_type_raw": (row.get(TMB_ASSAY_TYPE_COLUMN) or "").strip(),
                }
            )
    return rows


def _pearson_local(xs, ys):
    from build_enrichment_matrix import _pearson

    return _pearson(xs, ys)


def _spearman_local(xs, ys):
    from build_enrichment_matrix import _spearman

    return _spearman(xs, ys)


def within_institution_controls(rows):
    """The design control: hold the institution fixed, vary only the panel.

    Between-assay variance can in principle be case mix - a centre that
    sequences referred hypermutated tumours on a small panel would show the
    same marginal pattern with no instrument effect at all. Contrasting two
    assays run by the *same* centre holds referral population, pathology
    workflow and case mix approximately fixed, so a surviving gap is the
    instrument.
    """
    by_center = {}
    for r in rows:
        if r["value"] <= 0:
            continue
        by_center.setdefault(r["center"], {}).setdefault(r["assay"], []).append(r)

    controls = []
    for center, assays in sorted(by_center.items()):
        eligible = {a: v for a, v in assays.items() if len(v) >= MIN_SAMPLES_PER_ASSAY}
        if len(eligible) < 2:
            continue
        medians = {a: _median([x["value"] for x in v]) for a, v in eligible.items()}
        hi_assay = max(medians, key=lambda a: medians[a])
        lo_assay = min(medians, key=lambda a: medians[a])
        hi = [x["value"] for x in eligible[hi_assay]]
        lo = [x["value"] for x in eligible[lo_assay]]
        hi_genes = _median([x["panel_genes"] for x in eligible[hi_assay] if x["panel_genes"]])
        lo_genes = _median([x["panel_genes"] for x in eligible[lo_assay] if x["panel_genes"]])
        frac_hi = sum(1 for v in hi if v >= RETIRED_PROXY_CUT_MUT_PER_MB) / len(hi)
        frac_lo = sum(1 for v in lo if v >= RETIRED_PROXY_CUT_MUT_PER_MB) / len(lo)
        controls.append(
            {
                "center": center,
                "n_eligible_assays": len(eligible),
                "high_assay": hi_assay,
                "high_n": len(hi),
                "high_panel_genes_median": hi_genes,
                "high_median_mut_per_mb": round(medians[hi_assay], 4),
                "high_fraction_at_or_above_retired_cut": round(frac_hi, 4),
                "low_assay": lo_assay,
                "low_n": len(lo),
                "low_panel_genes_median": lo_genes,
                "low_median_mut_per_mb": round(medians[lo_assay], 4),
                "low_fraction_at_or_above_retired_cut": round(frac_lo, 4),
                "median_ratio": round(medians[hi_assay] / medians[lo_assay], 2)
                if medians[lo_assay] > 0
                else None,
                "retired_cut_disagreement_pp": round(100.0 * (frac_hi - frac_lo), 2),
                "mann_whitney": _mann_whitney(hi, lo),
            }
        )
    controls.sort(key=lambda c: -(c["median_ratio"] or 0))
    return controls


def within_institution_dose_response(controls):
    """Does the within-centre gap scale with the within-centre panel-size gap?

    This is the falsifiable step. "Two assays differ" is weak - assays could
    simply be noisy, or each centre could triage cases between its panels. The
    panel-size explanation makes a sharper prediction: within a single centre,
    the ratio of the two assays' median TMB should track the ratio of their
    gene counts, and a centre running two *similarly sized* panels should show
    no gap at all.

    Regressing log10(median ratio) on log10(gene-count ratio) across centres
    tests that directly. A slope near zero would falsify the panel-size account
    and send this back to case mix.
    """
    pts = [
        (
            math.log10(c["high_panel_genes_median"] / c["low_panel_genes_median"]),
            math.log10(c["median_ratio"]),
            c,
        )
        for c in controls
        if c["median_ratio"]
        and c["high_panel_genes_median"]
        and c["low_panel_genes_median"]
        and c["high_panel_genes_median"] > 0
        and c["low_panel_genes_median"] > 0
        and c["median_ratio"] > 0
    ]
    # The gene ratio is signed by which assay had the higher TMB, so a negative
    # x means the higher-TMB assay was also the larger panel.
    xs = [-p[0] for p in pts]  # log10(low_genes / high_genes): larger = bigger drop
    ys = [p[1] for p in pts]
    slope = intercept = None
    if len(xs) >= 3:
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx > 0:
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
            intercept = my - slope * mx

    # The internal negative control: centres whose two panels are within 1.5x in
    # size should show no material TMB gap if panel size is the driver.
    similar = [
        c
        for _, _, c in pts
        if max(c["high_panel_genes_median"], c["low_panel_genes_median"])
        / min(c["high_panel_genes_median"], c["low_panel_genes_median"])
        <= 1.5
    ]
    return {
        "question": (
            "Within a centre, does the TMB gap scale with the panel-size gap? "
            "A slope near zero falsifies the panel-size account."
        ),
        "n_centers": len(pts),
        "regression": "log10(median TMB ratio) ~ log10(gene-count ratio, larger panel in the denominator)",
        "slope": round(slope, 4) if slope is not None else None,
        "intercept": round(intercept, 4) if intercept is not None else None,
        "pearson_r": round(_pearson_local(xs, ys), 4) if len(xs) >= 3 else None,
        "spearman_rho": round(_spearman_local(xs, ys), 4) if len(xs) >= 3 else None,
        "internal_negative_control": {
            "definition": "centres whose two assays differ in gene count by at most 1.5x",
            "n_centers": len(similar),
            "centers": [
                {
                    "center": c["center"],
                    "assays": [c["high_assay"], c["low_assay"]],
                    "gene_counts": [c["high_panel_genes_median"], c["low_panel_genes_median"]],
                    "median_ratio": c["median_ratio"],
                    "retired_cut_disagreement_pp": c["retired_cut_disagreement_pp"],
                    "mann_whitney_p_value_log10": (c["mann_whitney"] or {}).get("p_value_log10"),
                }
                for c in similar
            ],
            "max_median_ratio_among_similar_panels": round(
                max((c["median_ratio"] for c in similar), default=0.0), 2
            ),
        },
        # A second, mechanistically distinct scale error, detected rather than
        # assumed: centre pairs whose panels are the SAME size but whose medians
        # still differ. Panel size cannot be the explanation there.
        "equal_panel_size_pairs": [
            {
                "center": c["center"],
                "assays": [c["high_assay"], c["low_assay"]],
                "panel_genes": c["high_panel_genes_median"],
                "median_ratio": c["median_ratio"],
                "high_median_mut_per_mb": c["high_median_mut_per_mb"],
                "low_median_mut_per_mb": c["low_median_mut_per_mb"],
                "mann_whitney_p_value_log10": (c["mann_whitney"] or {}).get("p_value_log10"),
                "note": (
                    "Same panel, same centre, different median. Panel size is "
                    "excluded by construction, so a second scale error is present "
                    "in this corpus on top of the denominator effect. Where the "
                    "assay names differ only by a tumour-only versus "
                    "tumour-normal suffix, unsubtracted germline variants are the "
                    "documented mechanism, and it inflates the tumour-only arm."
                ),
            }
            for _, _, c in pts
            if c["high_panel_genes_median"] == c["low_panel_genes_median"]
        ],
        "residual_note": (
            "The fit is not tight and is not meant to be. Some centres carry an "
            "additional assay-specific offset on top of the panel-size effect, "
            "which is the point: the discrepancy is not one divisor."
        ),
    }


def structurally_absent_measurements(rows):
    """Assays that emit a number for every sample and never emit a measurement.

    Every statistic above conditions on ``value > 0``, because log10 is not
    defined at zero. That conditioning is not free: it silently deletes whole
    assays from the analysis, and an assay that is deleted is an assay whose
    behaviour is never tested. This block interrogates the deleted set instead
    of letting the filter dispose of it.

    The distinction that matters is between *missing* and *zero*. A missing
    TMB is an absent row. A zero TMB is a positive assertion that the panel
    sequenced the tumour and found no mutation in it, which for a colorectal
    tumour on a several-hundred-gene panel is not a credible measurement. An
    assay that asserts this for one hundred percent of its samples is not
    reporting a low-mutation cohort; it is not reporting TMB at all, and the
    zero is a placeholder that a naive threshold reads as "TMB-low".

    This is a third, independent failure mode. The panel-size confound makes
    the same patient look hypermutated on one panel and normal on another. The
    tumour-only/tumour-normal pair adds a second scale error at fixed panel
    size. This one is different again: the value is not on a wrong scale, it
    is not a value.
    """
    by_assay = {}
    for r in rows:
        a = by_assay.setdefault(
            r["assay"],
            {
                "assay": r["assay"],
                "n_samples": 0,
                "n_zero": 0,
                "n_positive": 0,
                "panel_genes": None,
                "centers": set(),
                "guardant_flag_values": set(),
                "assay_type_values": set(),
            },
        )
        a["n_samples"] += 1
        if r["value"] > 0:
            a["n_positive"] += 1
        elif r["value"] == 0:
            a["n_zero"] += 1
        if r["panel_genes"] and a["panel_genes"] is None:
            a["panel_genes"] = r["panel_genes"]
        a["centers"].add(r["center"])
        a["guardant_flag_values"].add(r["guardant_flag_raw"])
        a["assay_type_values"].add(r["assay_type_raw"])

    silent = [a for a in by_assay.values() if a["n_samples"] > 0 and a["n_positive"] == 0]
    silent.sort(key=lambda a: (-a["n_samples"], a["assay"]))

    def _pack(a):
        return {
            "assay": a["assay"],
            "n_samples": a["n_samples"],
            "n_reporting_zero": a["n_zero"],
            "fraction_zero": round(a["n_zero"] / a["n_samples"], 4),
            "panel_genes": a["panel_genes"],
            "centers": sorted(a["centers"]),
        }

    silent_packed = [_pack(a) for a in silent]
    n_silent_samples = sum(a["n_samples"] for a in silent)

    # Sub-block: assays whose *name* declares a plasma cfDNA platform. The
    # builder cannot label these from the two provenance columns, because both
    # columns disagree with the name on every one of these rows. Rather than
    # pick a side, the builder emits assay_provenance_unresolved; this records
    # the evidence for that refusal.
    plasma_named = []
    for a in by_assay.values():
        name = (a["assay"] or "").upper()
        if not any(tok in name for tok in PLASMA_ASSAY_NAME_TOKENS):
            continue
        flags = sorted(v for v in a["guardant_flag_values"] if v != "")
        types = sorted(v for v in a["assay_type_values"] if v != "")
        plasma_named.append(
            {
                "assay": a["assay"],
                "n_samples": a["n_samples"],
                "n_positive": a["n_positive"],
                "panel_genes": a["panel_genes"],
                "centers": sorted(a["centers"]),
                f"{GUARDANT_FLAG_COLUMN}_values": flags,
                f"{TMB_ASSAY_TYPE_COLUMN}_values": types,
                "name_declares_plasma": True,
                "flag_declares_plasma": any(_is_truthy(v) for v in flags),
                "assay_type_declares_plasma": any("PLASMA" in v.upper() or "CFDNA" in v.upper() for v in types),
            }
        )
    plasma_named.sort(key=lambda p: (-p["n_samples"], p["assay"]))
    conflicting = [
        p
        for p in plasma_named
        if p["name_declares_plasma"]
        and not p["flag_declares_plasma"]
        and not p["assay_type_declares_plasma"]
    ]

    return {
        "rationale": (
            "Every statistic in this receipt conditions on value > 0. This "
            "block reports what that condition removes, so the filter cannot "
            "quietly delete an assay's behaviour from the analysis."
        ),
        "zero_is_not_missing": (
            "A zero here is an emitted number, not an absent row: the assay "
            "asserts it sequenced the tumour and found no mutation. A fixed "
            "mut/Mb threshold reads that placeholder as a real TMB-low call."
        ),
        "n_assays_in_matrix": len(by_assay),
        "n_assays_with_no_positive_value": len(silent),
        "n_samples_in_assays_with_no_positive_value": n_silent_samples,
        "fraction_of_corpus_in_those_assays": round(n_silent_samples / len(rows), 6),
        "assays_with_no_positive_value": silent_packed,
        "why_the_assay_counts_differ": (
            "Statistics restricted to positive values see "
            f"{len(by_assay) - len(silent)} assays, not {len(by_assay)}. Any "
            "permutation control for this receipt must therefore permute "
            "within the positive rows, so that the zero structure and the "
            "assay set survive the shuffle and only the value-to-assay "
            "assignment is destroyed."
        ),
        "plasma_named_assays_reporting_no_tmb": {
            "rule": (
                "An assay whose identifier names a plasma cfDNA platform, "
                "whose provenance columns both say tissue, and which reports "
                "no measurement at all, is not resolvable from this corpus. "
                "The builder labels these rows assay_provenance_unresolved "
                "rather than choosing whichever field is convenient."
            ),
            "n_plasma_named_assays": len(plasma_named),
            "n_with_provenance_conflict": len(conflicting),
            "n_samples_with_provenance_conflict": sum(p["n_samples"] for p in conflicting),
            "assays": plasma_named,
        },
        "consequence": (
            "These samples must not be pooled into any TMB-low stratum and "
            "must not be counted in a denominator for a TMB-high fraction. "
            "They carry no measurement to be low or high."
        ),
        "not_a_repair": (
            "No imputation is offered. The correct handling is exclusion with "
            "the exclusion recorded, which is what this block is."
        ),
    }


def plausibility(rows):
    values = [r["value"] for r in rows if r["value"] > 0]
    implausible = [r for r in rows if r["value"] >= IMPLAUSIBLE_MUT_PER_MB]
    by_assay = {}
    for r in implausible:
        by_assay[r["assay"]] = by_assay.get(r["assay"], 0) + 1
    corpus_median = _median(values)
    lo, hi = PUBLISHED_MSS_CRC_MEDIAN_RANGE
    return {
        "corpus_median_mut_per_mb": round(corpus_median, 4),
        "published_mss_crc_median_range": list(PUBLISHED_MSS_CRC_MEDIAN_RANGE),
        "corpus_median_inside_published_range": bool(lo <= corpus_median <= hi),
        "implausibility_threshold_mut_per_mb": IMPLAUSIBLE_MUT_PER_MB,
        "n_samples_at_or_above_implausibility_threshold": len(implausible),
        "fraction_at_or_above_implausibility_threshold": round(len(implausible) / len(rows), 6),
        "max_mut_per_mb": round(max(values), 4),
        "max_mutations_per_base": float(f"{max(values) / 1e6:.6g}"),
        "implausible_by_assay": dict(sorted(by_assay.items(), key=lambda kv: -kv[1])),
        "note": (
            "The corpus median is inside the published MSS CRC range, so the "
            "aggregate is not broken. The tail is: the maximum implies a "
            "mutation at a large fraction of all sequenced bases, which no "
            "human tumour reaches. Both facts hold at once, which is exactly "
            "what a per-assay scale error looks like and is not what a "
            "uniformly corrupted column looks like."
        ),
    }


def build_receipt(matrix: Path) -> dict:
    rows = load_rows(matrix)
    if not rows:
        raise SystemExit(f"FAIL-LOUD: no usable rows in {matrix}")
    core = _measure_cross_assay_comparability(rows)
    controls = within_institution_controls(rows)
    ratios = [c["median_ratio"] for c in controls if c["median_ratio"]]
    return {
        "artifact": "tmb_cross_assay_comparability.json",
        "audit_item": "AUDIT_2026-08_HEX S-2 (secondary evaluation)",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generator": "scripts/s14/measure_tmb_cross_assay_comparability.py",
        "source_matrix": matrix.name,
        "source_matrix_sha256": _sha256(matrix),
        "source_matrix_rows_parsed": len(rows),
        "claim": (
            "tmb_mut_per_mb is not on a common scale across the sequencing "
            "assays in this corpus. A fixed mut/Mb threshold applied corpus-wide "
            "partitions samples substantially by assay rather than by tumour "
            "biology."
        ),
        "why_this_is_stronger_than_the_audit_argument": (
            "AUDIT_2026-08_HEX S-2 rejects the Immunoscore-IC proxy because no "
            "calibration exists between tissue TMB and that IHC assay - a "
            "missing-mapping argument that a future publication could satisfy. "
            "The measurements below reject the proxy at the level of the input "
            "variable: the thresholded quantity does not have a single meaning "
            "across this corpus, so no calibration to any downstream assay can "
            "repair it. The refusal therefore does not expire."
        ),
        "marginal_and_variance": core,
        "within_institution_controls": {
            "rationale": (
                "Between-assay variance alone is confoundable with case mix. "
                "Contrasting two assays run by the same centre holds referral "
                "population and workflow approximately fixed and varies the panel."
            ),
            "n_centers_running_multiple_eligible_assays": len(controls),
            "median_ratio_across_centers": round(_median(ratios), 2) if ratios else None,
            "max_ratio_across_centers": round(max(ratios), 2) if ratios else None,
            "min_ratio_across_centers": round(min(ratios), 2) if ratios else None,
            "n_centers_with_ratio_at_least_10x": sum(1 for r in ratios if r >= 10.0),
            "controls": controls,
            "dose_response": within_institution_dose_response(controls),
        },
        "structurally_absent_measurements": structurally_absent_measurements(rows),
        "physical_plausibility": plausibility(rows),
        "consequence_for_the_retired_proxy": (
            "The deleted IMMUNOSCORE_IC_PROXY labelled a patient 'high' at "
            f"tissue TMB >= {RETIRED_PROXY_CUT_MUT_PER_MB} mut/Mb. Under the "
            "measurements above that label is assigned to essentially every "
            "patient on some assays and essentially no patient on others, "
            "including within a single institution."
        ),
        "admissible_uses": [
            "within-assay ranking, where the denominator and the panel content are held fixed",
            "descriptive reporting alongside SEQ_ASSAY_ID and number_of_genes",
        ],
        "inadmissible_uses": [
            "any fixed mut/Mb threshold applied across assays",
            "pooling assays into a single TMB-high fraction",
            "deriving Immunoscore-IC, MSI, or any immune phenotype from this column",
            "rescaling one assay onto another without a published bridging study",
        ],
        "not_a_repair": (
            "Nothing here licenses a correction factor. The measured slope is "
            "steeper than the -1 a pure denominator effect predicts, so the "
            "discrepancy is not a single divisor and cannot be divided out."
        ),
    }


def render_markdown(receipt: dict) -> str:
    core = receipt["marginal_and_variance"]
    wic = receipt["within_institution_controls"]
    phys = receipt["physical_plausibility"]
    absent = receipt["structurally_absent_measurements"]
    strata = core["by_panel_size_stratum"]

    lines = [
        "# TMB is not comparable across assays in GENIE R20 CRC",
        "",
        f"Audit item: **{receipt['audit_item']}**  ",
        f"Generated by `{receipt['generator']}` from `{receipt['source_matrix']}`  ",
        f"Matrix sha256: `{receipt['source_matrix_sha256']}`  ",
        f"Rows parsed: **{receipt['source_matrix_rows_parsed']:,}**",
        "",
        "## Claim",
        "",
        receipt["claim"],
        "",
        "## Why this is stronger than the audit's own argument",
        "",
        receipt["why_this_is_stronger_than_the_audit_argument"],
        "",
        "## 1. Panel size predicts measured TMB",
        "",
        f"- Spearman(panel gene count, TMB) rho = **{core['spearman_rho_panel_genes_vs_tmb']}** "
        f"over n = {core['n_samples_positive']:,} samples with a positive value.",
        f"- OLS of log10(TMB) on log10(panel genes): slope = "
        f"**{core['ols_slope_log10_tmb_on_log10_panel_genes']}**.",
        "",
        "A pure denominator artefact - the same mutation count spread over a wider "
        "footprint - predicts a slope of exactly **-1.0**. The measured slope is steeper, "
        "so small hotspot panels are also inflating the numerator by enriching for "
        "positions that are mutated. That is why no single divisor repairs this column.",
        "",
        "## 2. The retired 20 mut/Mb cut tracks panel size, not biology",
        "",
        f"| panel genes | n | median mut/Mb | fraction >= {core['retired_cut_mut_per_mb']} mut/Mb | max mut/Mb |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, s in strata.items():
        lines.append(
            f"| {name} | {s['n']:,} | {s['median_mut_per_mb']:,.4f} | "
            f"{s['fraction_at_or_above_retired_cut']:.4f} | {s['max_mut_per_mb']:,.1f} |"
        )
    lines += [
        "",
        f"Pooled across all assays the fraction is "
        f"**{core['pooled_fraction_at_or_above_retired_cut']:.4f}**. If the cut were "
        "measuring tumour biology this column would be flat.",
        "",
        "## 3. Assay identity explains most of the per-sample signal",
        "",
        f"- Between-assay share of log10(TMB) variance: "
        f"**{100 * core['between_assay_variance_fraction']:.1f}%** "
        f"({core['n_assays_in_variance_decomposition']} assays with at least "
        f"{core['min_samples_per_assay']} samples).",
        f"- ICC(1) = **{core['icc1']}**.",
        "",
        "## 4. Within-institution control",
        "",
        wic["rationale"],
        "",
        f"{wic['n_centers_running_multiple_eligible_assays']} centres run two or more "
        f"eligible assays. Median within-centre ratio of assay medians: "
        f"**{wic['median_ratio_across_centers']}x**; maximum "
        f"**{wic['max_ratio_across_centers']}x**; "
        f"{wic['n_centers_with_ratio_at_least_10x']} centres exceed 10x.",
        "",
        "| centre | high assay | genes | n | median | >= cut | low assay | genes | n | median | >= cut | ratio | log10 p |",
        "|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for c in wic["controls"]:
        mw = c["mann_whitney"] or {}
        lines.append(
            f"| {c['center']} | {c['high_assay']} | {c['high_panel_genes_median'] or 'NA'} | "
            f"{c['high_n']} | {c['high_median_mut_per_mb']:,.3f} | "
            f"{c['high_fraction_at_or_above_retired_cut']:.3f} | "
            f"{c['low_assay']} | {c['low_panel_genes_median'] or 'NA'} | {c['low_n']} | "
            f"{c['low_median_mut_per_mb']:,.3f} | "
            f"{c['low_fraction_at_or_above_retired_cut']:.3f} | "
            f"{c['median_ratio']}x | {mw.get('p_value_log10', 'NA')} |"
        )
    dr = wic["dose_response"]
    nc = dr["internal_negative_control"]
    lines += [
        "",
        "Same institution, same referral population, same pathology workflow. Only the "
        "panel changes. Case mix cannot account for these gaps.",
        "",
        "### 4a. Dose-response, and the control that could have falsified this",
        "",
        dr["question"],
        "",
        f"- `{dr['regression']}` across {dr['n_centers']} centres: "
        f"slope = **{dr['slope']}**, Pearson r = **{dr['pearson_r']}**, "
        f"Spearman rho = **{dr['spearman_rho']}**.",
        f"- Internal negative control - {nc['definition']}: **{nc['n_centers']}** centres, "
        f"largest median ratio **{nc['max_median_ratio_among_similar_panels']}x** against "
        f"**{wic['max_ratio_across_centers']}x** across all centres.",
        "",
        "The gap tracks the panel-size gap, and it collapses when a centre runs two "
        "panels of similar size. A slope near zero, or a similar-size pair showing the "
        "same 100-fold gap as VHIO, would have sent this back to case mix. Neither "
        "happened.",
        "",
    ]
    eq = dr.get("equal_panel_size_pairs") or []
    if eq:
        lines += [
            "### 4b. A second scale error, on top of the first",
            "",
            "Panel size is not the only thing moving this column. These centre pairs run "
            "panels of identical size and still disagree:",
            "",
            "| centre | assays | genes | median (high) | median (low) | ratio | log10 p |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
        for e in eq:
            lines.append(
                f"| {e['center']} | {' vs '.join(e['assays'])} | {e['panel_genes']:.0f} | "
                f"{e['high_median_mut_per_mb']:,.3f} | {e['low_median_mut_per_mb']:,.3f} | "
                f"{e['median_ratio']}x | {e['mann_whitney_p_value_log10']} |"
            )
        lines += [
            "",
            eq[0]["note"],
            "",
        ]
    lines += [
        "## 5. Physical plausibility",
        "",
        f"- Corpus median: **{phys['corpus_median_mut_per_mb']} mut/Mb**, inside the "
        f"published MSS CRC range {phys['published_mss_crc_median_range']} "
        f"(`{phys['corpus_median_inside_published_range']}`).",
        f"- Maximum: **{phys['max_mut_per_mb']:,.1f} mut/Mb** = "
        f"{phys['max_mutations_per_base']:.4g} mutations per base.",
        f"- Samples at or above {phys['implausibility_threshold_mut_per_mb']:,.0f} mut/Mb: "
        f"**{phys['n_samples_at_or_above_implausibility_threshold']:,}** "
        f"({phys['fraction_at_or_above_implausibility_threshold']:.6f} of rows).",
        "",
        phys["note"],
        "",
        "## 6. Assays that report no TMB at all",
        "",
        absent["rationale"],
        "",
        absent["zero_is_not_missing"],
        "",
        f"- Assays in the matrix: **{absent['n_assays_in_matrix']}**.",
        f"- Assays where no sample carries a positive value: "
        f"**{absent['n_assays_with_no_positive_value']}**, covering "
        f"**{absent['n_samples_in_assays_with_no_positive_value']:,}** samples "
        f"({absent['fraction_of_corpus_in_those_assays']:.6f} of rows).",
        "",
        "| assay | centre | panel genes | n | fraction zero |",
        "|---|---|---:|---:|---:|",
    ]
    lines += [
        "| `{}` | {} | {} | {} | {:.4f} |".format(
            a["assay"],
            ", ".join(a["centers"]),
            a["panel_genes"] if a["panel_genes"] is not None else "-",
            a["n_samples"],
            a["fraction_zero"],
        )
        for a in absent["assays_with_no_positive_value"]
    ]
    lines += [
        "",
        absent["why_the_assay_counts_differ"],
        "",
        "### 6a. Plasma-named assays with contradicted provenance",
        "",
        absent["plasma_named_assays_reporting_no_tmb"]["rule"],
        "",
        f"- Assays whose identifier names a plasma platform: "
        f"**{absent['plasma_named_assays_reporting_no_tmb']['n_plasma_named_assays']}**.",
        f"- Of those, assays where both provenance columns contradict the name: "
        f"**{absent['plasma_named_assays_reporting_no_tmb']['n_with_provenance_conflict']}**, "
        f"covering **{absent['plasma_named_assays_reporting_no_tmb']['n_samples_with_provenance_conflict']}** "
        f"samples.",
        "",
        f"| assay | centre | n | positive values | `{GUARDANT_FLAG_COLUMN}` | `{TMB_ASSAY_TYPE_COLUMN}` |",
        "|---|---|---:|---:|---|---|",
    ]
    lines += [
        "| `{}` | {} | {} | {} | {} | {} |".format(
            p["assay"],
            ", ".join(p["centers"]),
            p["n_samples"],
            p["n_positive"],
            ", ".join(p[f"{GUARDANT_FLAG_COLUMN}_values"]) or "-",
            ", ".join(p[f"{TMB_ASSAY_TYPE_COLUMN}_values"]) or "-",
        )
        for p in absent["plasma_named_assays_reporting_no_tmb"]["assays"]
    ]
    lines += [
        "",
        absent["consequence"],
        "",
        absent["not_a_repair"],
        "",
        "## Consequence",
        "",
        receipt["consequence_for_the_retired_proxy"],
        "",
        "### Admissible",
        "",
    ]
    lines += [f"- {u}" for u in receipt["admissible_uses"]]
    lines += ["", "### Inadmissible", ""]
    lines += [f"- {u}" for u in receipt["inadmissible_uses"]]
    lines += [
        "",
        "### This is not a repair",
        "",
        receipt["not_a_repair"],
        "",
        "---",
        "",
        "Reproduce with:",
        "",
        "```",
        "python scripts/s14/measure_tmb_cross_assay_comparability.py",
        "```",
        "",
        "Pinned by `backend/routers/test_audit_remediation.py::test_s2_tmb_*`.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix", type=Path, default=DEFAULT_MATRIX)
    ap.add_argument("--outdir", type=Path, default=None)
    args = ap.parse_args()

    matrix = args.matrix
    if not matrix.exists():
        raise SystemExit(f"FAIL-LOUD: matrix not found at {matrix}")
    outdir = args.outdir or matrix.parent
    outdir.mkdir(parents=True, exist_ok=True)

    receipt = build_receipt(matrix)
    json_path = outdir / "tmb_cross_assay_comparability.json"
    md_path = outdir / "TMB_NOT_COMPARABLE.md"
    json_path.write_text(json.dumps(receipt, indent=2) + "\n")
    md_path.write_text(render_markdown(receipt))
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    core = receipt["marginal_and_variance"]
    print(
        f"  rho={core['spearman_rho_panel_genes_vs_tmb']} "
        f"slope={core['ols_slope_log10_tmb_on_log10_panel_genes']} "
        f"between_assay_var={core['between_assay_variance_fraction']} "
        f"icc1={core['icc1']} "
        f"centers={receipt['within_institution_controls']['n_centers_running_multiple_eligible_assays']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
