"""Read-only payload builder for the ``/pds/*`` endpoints.

Normative source: ``docs/PDS_BREAK_INTEGRATION_SPEC.md`` sections 3.2, 3.4, 3.5, 4 and 8.

The router in ``backend/routers/signals.py`` is a thin shell over this module: it does
auth, path parsing and status codes, and nothing else. Every payload is assembled here so
there is exactly one place where the mandatory flags are attached and exactly one place a
test has to check.

Three invariants are structural rather than reviewed:

* :func:`_flags` is the only producer of the section 3.2 flag block, and every public
  builder in this module routes through :func:`_envelope`. There is no payload shape that
  can omit the flags, because there is no other way to build one.
* ``band_width_pp`` is read from the single module constant
  ``bands.BAND_WIDTH_PP_AT_BOUND``. Nothing in this file recomputes it, per stratum or
  per endpoint — acceptance test 5 exists to catch that specific mistake.
* A non-citable stratum returns 200 with a ``refusal`` block. The refusal is generated
  from the row, so a row cannot become servable as a headline by being requested through a
  different path.
"""
from __future__ import annotations

from typing import Any

from . import bands, nulls, store
from .spec import (
    BIAS_DIRECTIONS,
    BIAS_SUMMARY,
    CROSS_CORPUS_JOIN_POLICY,
    DENOMINATOR_HONESTY_STATEMENT,
    DOSED_PATIENTS_IN_INDEX_TRIAL,
    FORBIDDEN_OPERATIONS,
    GOVERNING_SENTENCE,
    INDEX_TRIAL,
    IS_CONTROL_ARM,
    MANDATORY_FLAG_KEYS,
    MSI_MATCHED,
    POPULATION_UNSELECTED_FOR_DEFINING_VARIABLE,
    READ_LEVEL_SENSITIVITY,
    RETIRED_LABELS,
)

DEFAULT_READ_LEVEL = "central"


class StratumNotFound(KeyError):
    """Unknown stratum id. Distinct from a refusal: a refusal is a known, withheld row."""


def _flags(landmark_selected: bool, read_level: str = DEFAULT_READ_LEVEL) -> dict[str, Any]:
    """The section 3.2 flag block. The only producer of these keys in the codebase."""
    if read_level not in ("central", "investigator"):
        raise ValueError(f"read_level must be 'central' or 'investigator', got {read_level!r}")
    return {
        # Structural constants. Not computed, so there is no expression whose value could
        # drift to the wrong side of the contract.
        "msi_matched": MSI_MATCHED,
        "population_unselected_for_defining_variable": POPULATION_UNSELECTED_FOR_DEFINING_VARIABLE,
        "is_control_arm": IS_CONTROL_ARM,
        "dosed_patients_in_index_trial": DOSED_PATIENTS_IN_INDEX_TRIAL,
        # Payload-dependent.
        "landmark_selected": bool(landmark_selected),
        "read_level": read_level,
    }


def _envelope(payload: dict[str, Any], landmark_selected: bool,
              read_level: str = DEFAULT_READ_LEVEL) -> dict[str, Any]:
    """Attach the mandatory flags at the TOP LEVEL and guard against shadowing.

    Flags go last so a payload key can never overwrite one, and a collision raises rather
    than being silently resolved: if a builder ever produces its own ``read_level``, that
    is a second source of truth and it should stop the response, not win or lose it.
    """
    collisions = [k for k in MANDATORY_FLAG_KEYS if k in payload]
    if collisions:
        raise RuntimeError(
            f"payload tried to define mandatory flag(s) {collisions}; flags have exactly "
            "one producer (_flags) and may not be shadowed"
        )
    out = dict(payload)
    out.update(_flags(landmark_selected, read_level))
    out["governing_sentence"] = GOVERNING_SENTENCE
    out["index_trial"] = INDEX_TRIAL
    out["read_level_sensitivity"] = READ_LEVEL_SENSITIVITY
    out["two_arm_composition"] = {
        "permitted": False,
        "rule": (
            "no response from this API may be composed with a BreAK arm into a single "
            "two-arm figure, a hazard ratio, or any treatment-effect estimate"
        ),
    }
    return out


# --- band math ---------------------------------------------------------------------------


def band_for_row(row: dict[str, Any]) -> dict[str, Any]:
    """Section 3.4: the band drawn against this stratum's own sampling CI, with the ratio.

    Never against a generic CI, and never alone. The band on its own reads as the dominant
    uncertainty; next to a sampling interval that is 2-3x wider it reads as what it is.
    """
    band_pp = bands.BAND_WIDTH_PP_AT_BOUND  # single constant. Do not recompute here.

    lo, hi = row.get("s365_ci_low"), row.get("s365_ci_high")
    if lo is None or hi is None:
        return {
            "band_width_pp": band_pp,
            "band_source": "pds_break.bands.BAND_WIDTH_PP_AT_BOUND",
            "sampling_ci_width_pp": None,
            "ratio_sampling_to_band": None,
            "unavailable_because": (
                "this row carries no survival interval, so there is nothing to draw the "
                "band against. The band is not rendered alone."
            ),
            "contamination_band": bands.CONTAMINATION_BAND.as_dict(),
            "bias_directions": BIAS_DIRECTIONS,
            "bias_summary": BIAS_SUMMARY,
            "denominator_honesty": DENOMINATOR_HONESTY_STATEMENT,
        }

    sampling_pp = (float(hi) - float(lo)) * 100.0
    out: dict[str, Any] = {
        "band_width_pp": band_pp,
        "band_source": "pds_break.bands.BAND_WIDTH_PP_AT_BOUND",
        "band_is_rate_and_endpoint_independent": True,
        "sampling_ci": {"low": float(lo), "high": float(hi), "method": "log-log (exponential Greenwood), two-sided 95%"},
        "sampling_ci_width_pp": sampling_pp,
        "ratio_sampling_to_band": sampling_pp / band_pp,
        "which_dominates": "sampling" if sampling_pp > band_pp else "contamination",
        "contamination_band": bands.CONTAMINATION_BAND.as_dict(),
        "bias_directions": BIAS_DIRECTIONS,
        "bias_summary": BIAS_SUMMARY,
        "denominator_honesty": DENOMINATOR_HONESTY_STATEMENT,
        "render_as": "interval",
        "render_rule": (
            "the band renders as an interval against the sampling interval. There is no "
            "code path here that emits a single MSI-adjusted rate."
        ),
    }
    if row.get("s365") is not None:
        out["identification_interval"] = bands.identification_interval(float(row["s365"]))
    return out


# --- refusals ------------------------------------------------------------------------------


def _refusal_for(row: dict[str, Any]) -> dict[str, Any] | None:
    if row.get("may_be_cited_as_a_benchmark"):
        return None
    ref: dict[str, Any] = {
        "may_be_cited_as_a_benchmark": False,
        "renderable_as_headline": False,
        "reason": row.get("refusal_reason"),
        "http_status_rationale": (
            "200, not 404. A 404 invites the consumer to recompute the number from raw "
            "data, which is the failure mode the withdrawal was meant to prevent."
        ),
        "permitted_uses": [
            "displaying the refusal reason",
            "displaying the filter chain that produced the selection",
        ],
        "forbidden_uses": [
            "a headline number",
            "a benchmark in a comparison against BreAK",
            "an input to any effect estimate",
        ],
    }
    if row.get("withdrawn"):
        ref.update(
            {
                "withdrawn": True,
                "withdrawn_on": row.get("withdrawn_on"),
                "withdrawn_witnesses": row.get("withdrawn_witnesses"),
                "withdrawn_quantity": row.get("withdrawn_quantity"),
                "numerator_deliberately_absent": True,
                "numerator_absent_because": (
                    "the withdrawn rate is not reachable as a number from this payload. A "
                    "consumer who wants to plot it has to type it in by hand, at which "
                    "point it is their assertion and not this API's."
                ),
            }
        )
    if row.get("not_recomputable_here"):
        ref["not_recomputable_here"] = row["not_recomputable_here"]
        ref["not_recomputable_policy"] = (
            "declared from the spec and flagged non-citable. Not reconstructed, not "
            "approximated from an adjacent stratum, not imputed."
        )
    return ref


def _public_row(row: dict[str, Any], include_receipt: bool = False) -> dict[str, Any]:
    keep = (
        "stratum_id", "n", "events", "median_pfs_days", "s365", "s365_ci_low",
        "s365_ci_high", "time_col_label", "event_col_label", "read_level",
        "may_be_cited_as_a_benchmark", "derivation", "landmark_selected",
        "discrepancy_note", "withdrawn",
    )
    out = {k: row.get(k) for k in keep}
    if include_receipt:
        out["filter_chain"] = row.get("filter_chain")
        if row.get("discrepancy"):
            out["discrepancy"] = row["discrepancy"]
        if row.get("receipt"):
            out["derivation_receipt"] = row["receipt"]
        if row.get("requires"):
            out["requires"] = row["requires"]
    return out


# --- endpoint payloads ------------------------------------------------------------------------


def list_strata() -> dict[str, Any]:
    reg = store.registry()
    rows = [_public_row(r) for r in reg.values()]
    refusals = {
        sid: _refusal_for(r) for sid, r in reg.items() if not r["may_be_cited_as_a_benchmark"]
    }
    payload = {
        "strata": rows,
        "count": len(rows),
        "citable": sum(1 for r in rows if r["may_be_cited_as_a_benchmark"]),
        "non_citable": len(refusals),
        "refusals": refusals,
        "citability_is_mandatory": (
            "every row declares may_be_cited_as_a_benchmark; the registry refuses to build "
            "if any row leaves it null"
        ),
    }
    # The collection contains landmark-selected rows, so the collection is flagged as
    # carrying landmark selection. Flagging it False because the *set* is not itself a
    # landmark would hand a consumer a clean flag over dirty contents.
    any_landmark = any(bool(r.get("landmark_selected")) for r in reg.values())
    return _envelope(payload, landmark_selected=any_landmark)


def get_stratum(stratum_id: str) -> dict[str, Any]:
    row = store.get(stratum_id)
    if row is None:
        raise StratumNotFound(stratum_id)
    payload: dict[str, Any] = {
        "stratum": _public_row(row, include_receipt=True),
        "column_labels_verbatim": {
            "time": row.get("time_col_label"),
            "event": row.get("event_col_label"),
        },
    }
    refusal = _refusal_for(row)
    if refusal is not None:
        payload["refusal"] = refusal
    return _envelope(
        payload,
        landmark_selected=bool(row.get("landmark_selected")),
        read_level=row.get("read_level", DEFAULT_READ_LEVEL),
    )


def get_stratum_band(stratum_id: str) -> dict[str, Any]:
    row = store.get(stratum_id)
    if row is None:
        raise StratumNotFound(stratum_id)
    payload: dict[str, Any] = {
        "stratum_id": stratum_id,
        "n": row.get("n"),
        "s365": row.get("s365"),
        "band": band_for_row(row),
    }
    refusal = _refusal_for(row)
    if refusal is not None:
        payload["refusal"] = refusal
    return _envelope(
        payload,
        landmark_selected=bool(row.get("landmark_selected")),
        read_level=row.get("read_level", DEFAULT_READ_LEVEL),
    )


def contamination_band() -> dict[str, Any]:
    payload = {
        "contamination_band": bands.CONTAMINATION_BAND.as_dict(),
        "band_width_pp": bands.BAND_WIDTH_PP_AT_BOUND,
        "render_as": "interval",
        "single_adjusted_rate": {
            "permitted": False,
            "reason": (
                "an adjustment implies the contaminating stratum's rate is known. It is "
                "not identified; only the width of the interval it induces is."
            ),
        },
        "per_stratum_ratios": [
            {
                "stratum_id": sid,
                "n": r.get("n"),
                "sampling_ci_width_pp": (
                    None
                    if r.get("s365_ci_low") is None or r.get("s365_ci_high") is None
                    else (float(r["s365_ci_high"]) - float(r["s365_ci_low"])) * 100.0
                ),
                "ratio_sampling_to_band": (
                    None
                    if r.get("s365_ci_low") is None or r.get("s365_ci_high") is None
                    else (float(r["s365_ci_high"]) - float(r["s365_ci_low"]))
                    * 100.0
                    / bands.BAND_WIDTH_PP_AT_BOUND
                ),
                "may_be_cited_as_a_benchmark": r.get("may_be_cited_as_a_benchmark"),
            }
            for sid, r in store.registry().items()
        ],
        "bias_directions": BIAS_DIRECTIONS,
        "bias_summary": BIAS_SUMMARY,
        "denominator_honesty": DENOMINATOR_HONESTY_STATEMENT,
    }
    return _envelope(payload, landmark_selected=False)


def receipted_nulls() -> dict[str, Any]:
    return _envelope(nulls.payload(), landmark_selected=False)


def policy() -> dict[str, Any]:
    """Not a spec-mandated endpoint. The machine-readable form of what is forbidden.

    Section 7 is the part of the spec most likely to be violated by someone who never read
    it, so it is served rather than left in a markdown file.
    """
    payload = {
        "forbidden_operations": FORBIDDEN_OPERATIONS,
        "retired_labels": RETIRED_LABELS,
        "cross_corpus_join_policy": CROSS_CORPUS_JOIN_POLICY,
        "read_level_rule": READ_LEVEL_SENSITIVITY["rule"],
    }
    return _envelope(payload, landmark_selected=False)
