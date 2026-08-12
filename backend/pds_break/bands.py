"""Contamination-band arithmetic for the PDS -> BreAK comparator.

Normative source: ``docs/PDS_BREAK_INTEGRATION_SPEC.md`` section 3.3.

Three properties of this band are load-bearing and are enforced here rather than
documented:

1. **It is a width, not an adjustment.** A residual-MSI-H contamination fraction ``q``
   does not license shifting a comparator estimate; it licenses widening it. The width
   is exactly ``q / (1 - q)``, the odds of the contaminating fraction, expressed in
   percentage points.

2. **It is rate-independent and endpoint-independent.** ``q / (1 - q)`` contains no
   survival probability, no event count, and no follow-up horizon. The band on PFS-12
   is the same band as on PFS-6 or ORR. Any code that recomputes it per endpoint has
   introduced a dependency the algebra does not have, and acceptance test 5 exists to
   catch exactly that: one constant, every stratum, every endpoint.

3. **Only the Wilson upper limit may be called a bound.** ``153 / 3063`` is a point
   estimate. Rendering a point estimate as a bound is how a central tendency becomes a
   worst case in someone's slide.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from typing import Any

# Normal quantile for a two-sided 95% interval. Hardcoded rather than imported from
# scipy so this module has no scientific-stack dependency and can be imported by the
# API process, by CI, and by a test that must not need pandas.
Z_95 = 1.959963984540054

# --- Section 3.3, verbatim ------------------------------------------------------------
CONTAMINATION_SOURCE = {
    "citation": "Venderbosch et al., Clin Cancer Res 2014;20(20):5322-30",
    "doi": "10.1158/1078-0432.CCR-14-0332",
    # The spec is explicit that "three trials" is a citation defect. There are four.
    "pooled_trials": ["CAIRO", "CAIRO2", "COIN", "FOCUS"],
    "n_pooled_trials": 4,
    "numerator": 153,
    "denominator": 3063,
}

# The published, rounded 4-dp Wilson upper limit. This is the quantity every downstream
# figure cites, and it is what acceptance test 5 pins. See `rounding_receipt()` for why
# the rounded value rather than the raw one is canonical.
BOUND_UPPER = 0.0582
BOUND_LOWER = 0.0428
POINT_ESTIMATE = 0.0500

# Sensitivity analysis, computed and reported, deliberately NOT adopted.
SENSITIVITY_BRAF_WT = {"numerator": 100, "denominator": 2813}

# Rejected alternative, recorded so nobody re-proposes it.
REJECTED = {
    "source": "Lorenzi et al. 2020",
    "value": 0.13,
    "reason": (
        "wrong population - a ~2.6x inflation relative to the pooled first-line "
        "metastatic denominator this comparator actually draws from"
    ),
}


def wilson_interval(x: int, n: int, z: float = Z_95) -> tuple[float, float, float]:
    """Wilson score interval. Returns ``(lower, centre, upper)``.

    Wilson rather than Wald: at p ~= 0.05 the Wald interval is materially
    mis-centred and can run below zero, and the whole point of this quantity is the
    upper limit.
    """
    if n <= 0:
        raise ValueError("wilson_interval requires n > 0")
    if not (0 <= x <= n):
        raise ValueError(f"wilson_interval requires 0 <= x <= n, got x={x} n={n}")
    p = x / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return centre - half, centre, centre + half


def band_width_pp(q: float) -> float:
    """Contamination band **width** in percentage points: ``q / (1 - q) * 100``.

    ``q`` is a contaminating *fraction*, not a rate, not a survival probability, and
    not an endpoint. There is no second argument and there will not be one.

    Why ``q / (1 - q)`` and why it is a full width, directly comparable to a sampling
    CI width rather than to half of one — the mixture algebra, worked, because the
    rate-independence claim is the load-bearing one and it deserves a proof rather
    than an assertion:

        The observed comparator is a mixture of an MSS stratum and a residual MSI-H
        stratum in proportion ``(1 - q) : q``::

            S_obs = (1 - q) * S_mss + q * S_msi

        Solving for the quantity actually wanted::

            S_mss = (S_obs - q * S_msi) / (1 - q)

        ``S_msi`` is not identified. It is a survival probability, so the only thing
        known about it without further assumption is ``S_msi in [0, 1]``. That gives::

            S_msi = 1  ->  S_mss = (S_obs - q) / (1 - q)      [lower endpoint]
            S_msi = 0  ->  S_mss =  S_obs      / (1 - q)      [upper endpoint]

        and the width of the identification interval is their difference::

            S_obs/(1-q) - (S_obs - q)/(1-q) = q / (1 - q)

        ``S_obs`` cancels **exactly**. That cancellation is the whole content of
        "rate-independent and endpoint-independent": the width does not depend on the
        survival probability, so it is the same on PFS-6, PFS-12 and ORR. Code that
        recomputes it per endpoint has not found a subtlety, it has made an error.
    """
    if not (0.0 <= q < 1.0):
        raise ValueError(f"contamination fraction must be in [0, 1), got {q}")
    return q / (1.0 - q) * 100.0


def identification_interval(s_obs: float, q: float = None) -> dict[str, Any]:  # type: ignore[assignment]
    """Partial-identification interval for the MSS-only rate behind an observed rate.

    Returns the interval implied by the mixture algebra in :func:`band_width_pp`, plus
    the narrower sub-interval that the *directional* evidence in spec section 3.5
    admits. Both are reported. The wider one is canonical.

    The directional limb is not a tightening anyone may quietly adopt: it is only valid
    while ``S_msi < S_obs`` holds, which rests on pre-immunotherapy dMMR mCRC having had
    worse outcomes (PFS HR 1.33 [1.12-1.57]) and is BRAF-confounded. It is published
    because refusing to compute it is not the same as it being unknown, and because its
    width is a materially different number from the canonical band — a reader who is
    told "~6 pp" and separately reasons "but contamination only pushes one way" should
    find the arithmetic done for them here rather than doing it badly themselves.
    """
    if q is None:
        q = BOUND_UPPER
    if not (0.0 <= s_obs <= 1.0):
        raise ValueError(f"s_obs must be a probability, got {s_obs}")
    if not (0.0 <= q < 1.0):
        raise ValueError(f"contamination fraction must be in [0, 1), got {q}")

    lower = (s_obs - q) / (1.0 - q)
    upper = s_obs / (1.0 - q)
    width_pp = (upper - lower) * 100.0

    return {
        "observed": s_obs,
        "q": q,
        "worst_case": {
            "lower": lower,
            "upper": upper,
            "lower_clipped_to_zero": max(lower, 0.0),
            "width_pp": width_pp,
            "assumption": "S_msi in [0, 1] only",
            "equals_band_width_pp": abs(width_pp - band_width_pp(q)) < 1e-9,
        },
        "directional": {
            "lower": s_obs,
            "upper": upper,
            "width_pp": s_obs * q / (1.0 - q) * 100.0,
            "assumption": (
                "S_msi < S_obs, i.e. the contaminating dMMR fraction did worse — spec "
                "section 3.5, pre-immunotherapy dMMR mCRC PFS HR 1.33 [1.12-1.57]"
            ),
            "adopted": False,
            "why_not_adopted": (
                "it is conditional on a BRAF-confounded directional claim, and adopting "
                "the narrower limb as the headline would let a modelling assumption "
                "shrink a declared uncertainty. The canonical band stays the worst case."
            ),
        },
        "not_an_adjusted_rate": (
            "neither endpoint may be served, plotted or quoted as an MSI-adjusted rate. "
            "The output of this function is an interval; a single number taken out of it "
            "is an adjustment, which spec section 3.3 forbids."
        ),
    }


# The single canonical band width. Every endpoint reads this constant; nothing
# recomputes it from a stratum, an endpoint, or a follow-up horizon.
BAND_WIDTH_PP_AT_BOUND = band_width_pp(BOUND_UPPER)


def rounding_receipt() -> dict[str, Any]:
    """Show the gap between the raw Wilson upper limit and the published 4-dp one.

    The spec pins ``band_width_pp = 6.1797``, which is ``f(0.0582)`` — the *rounded*
    bound. Evaluating ``f`` at the raw Wilson upper limit gives a slightly different
    number. The difference is ~0.005 pp and is irrelevant to any decision, but it is
    published rather than smoothed over: a reader who recomputes Wilson from
    ``153/3063`` and gets a third decimal place that does not match should find the
    reconciliation here instead of filing a defect.
    """
    lo, ctr, hi = wilson_interval(
        CONTAMINATION_SOURCE["numerator"], CONTAMINATION_SOURCE["denominator"]
    )
    return {
        "wilson_lower_raw": lo,
        "wilson_centre_raw": ctr,
        "wilson_upper_raw": hi,
        "point_estimate_raw": CONTAMINATION_SOURCE["numerator"]
        / CONTAMINATION_SOURCE["denominator"],
        "published_bound_upper_4dp": BOUND_UPPER,
        "published_bound_lower_4dp": BOUND_LOWER,
        "published_point_estimate_4dp": POINT_ESTIMATE,
        "band_width_pp_at_published_bound": band_width_pp(BOUND_UPPER),
        "band_width_pp_at_raw_wilson_upper": band_width_pp(hi),
        "band_width_pp_delta_from_rounding": band_width_pp(hi) - band_width_pp(BOUND_UPPER),
        "canonical": "published_bound_upper_4dp",
        "why": (
            "the 4-dp bound is the quantity cited in every downstream figure; pinning "
            "the canonical band to it keeps the API, the front end and the slide deck "
            "on the same number"
        ),
    }


def sensitivity_receipt() -> dict[str, Any]:
    """BRAF-WT-restricted sensitivity. Reported, not adopted."""
    x = SENSITIVITY_BRAF_WT["numerator"]
    n = SENSITIVITY_BRAF_WT["denominator"]
    lo, _, hi = wilson_interval(x, n)
    return {
        "restriction": "BRAF wild-type",
        "numerator": x,
        "denominator": n,
        "point_estimate": x / n,
        "wilson_lower": lo,
        "wilson_upper": hi,
        "band_width_pp_at_upper": band_width_pp(hi),
        "adopted": False,
        "why_not_adopted": (
            "restricting to BRAF-WT removes the subgroup that carries most of the "
            "MSI-H signal, so it under-states the contamination the unrestricted "
            "comparator is exposed to; it is a lower sensitivity limb, not the estimate"
        ),
    }


@dataclass(frozen=True)
class ContaminationBand:
    """The section 3.3 row, verbatim, plus the arithmetic that generated it."""

    citation: str = CONTAMINATION_SOURCE["citation"]
    doi: str = CONTAMINATION_SOURCE["doi"]
    pooled_trials: tuple[str, ...] = tuple(CONTAMINATION_SOURCE["pooled_trials"])
    n_pooled_trials: int = CONTAMINATION_SOURCE["n_pooled_trials"]
    numerator: int = CONTAMINATION_SOURCE["numerator"]
    denominator: int = CONTAMINATION_SOURCE["denominator"]
    point_estimate: float = POINT_ESTIMATE
    bound_lower: float = BOUND_LOWER
    bound_upper: float = BOUND_UPPER
    band_width_pp_at_bound: float = BAND_WIDTH_PP_AT_BOUND
    method: str = "Wilson score interval, two-sided 95%"
    rate_independent: bool = True
    endpoint_independent: bool = True
    citation_defect_corrected: str = (
        "the source pools FOUR trials (CAIRO, CAIRO2, COIN, FOCUS); "
        "'three trials' as it appears in earlier write-ups is a citation defect"
    )
    point_estimate_is_not_a_bound: str = (
        "153/3063 = 0.0500 is a point estimate. Only bound_upper (0.0582, the Wilson "
        "upper limit) may be described as a bound."
    )
    do_not_recompute_per_endpoint: str = (
        "band_width_pp = q/(1-q) contains no rate and no endpoint. It does not widen "
        "on PFS-12. Code that recomputes it per endpoint is wrong."
    )
    worked_examples_pp: dict[str, float] = field(
        default_factory=lambda: {
            "0.04305": band_width_pp(0.04305),
            "0.0500": band_width_pp(0.0500),
            "0.0582": band_width_pp(0.0582),
        }
    )

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["pooled_trials"] = list(self.pooled_trials)
        d["rounding_receipt"] = rounding_receipt()
        d["sensitivity_braf_wt"] = sensitivity_receipt()
        d["rejected_alternative"] = dict(REJECTED)
        return d


CONTAMINATION_BAND = ContaminationBand()
