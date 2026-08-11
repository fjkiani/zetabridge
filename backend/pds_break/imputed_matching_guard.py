"""Refusal gate for imputed-covariate matching against an external comparator.

This module exists because a proxy that is accurate is not thereby sufficient.
When a trial arm is gated on a MEASURED marker and the external comparator is
matched on an IMPUTED one, the comparator group's true-positive fraction is its
positive predictive value, not 1.0. The residual unmatched bias is

    residual = prognostic_gap * (1 - PPV)

and it does not vanish at any attainable proxy accuracy. It is also NOT
estimable after the fact, because the true labels the PPV depends on are exactly
the labels that do not exist in the comparator.

Worked case: prognostic_gap 7.0 pp (GENIE r20 CRC, within-assay top quintile,
panels >=400 genes: 32.7% vs 39.7% mortality). A proxy at AUROC 0.960 leaves
2.41 pp at prevalence 0.187 and 4.88 pp at prevalence 0.05 - against a 6.18 pp
identification width already carried from contamination, in the same direction.
"""

from __future__ import annotations

from math import erf, sqrt
from typing import Optional


class ImputedMatchingRefused(RuntimeError):
    """Raised when imputed-covariate matching cannot meet the declared bias budget."""


def _phi(z: float) -> float:
    return 0.5 * (1.0 + erf(z / sqrt(2.0)))


def _phi_inv(p: float) -> float:
    lo, hi = -8.0, 8.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if _phi(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def operating_point_from_auroc(auroc: float) -> float:
    """Symmetric binormal operating point. Se = Sp = Phi(d'/2), d' = sqrt(2)*Phi^-1(AUROC).

    This is an UPPER bound on realised accuracy: it assumes equal variances, the
    optimal threshold, and no transfer loss between the derivation platform and
    the target platform. A proxy derived on one assay technology and applied to
    another does worse than this.
    """
    if not 0.5 < auroc < 1.0:
        raise ValueError("auroc must be in (0.5, 1.0); got %r" % (auroc,))
    return _phi(sqrt(2.0) * _phi_inv(auroc) / 2.0)


def residual_bias_after_imputed_matching(
    prognostic_gap: float,
    prevalence: float,
    auroc: Optional[float] = None,
    sensitivity: Optional[float] = None,
    specificity: Optional[float] = None,
) -> dict:
    """Bias remaining when the comparator is matched on an imputed marker.

    prevalence must be the prevalence IN THE COMPARATOR POPULATION, which is the
    population the proxy was not derived on. If that number is unknown, this
    function cannot be used, and that is the answer.
    """
    if sensitivity is None or specificity is None:
        if auroc is None:
            raise ValueError("supply auroc, or both sensitivity and specificity")
        sensitivity = specificity = operating_point_from_auroc(auroc)
    tp = sensitivity * prevalence
    fp = (1.0 - specificity) * (1.0 - prevalence)
    ppv = tp / (tp + fp) if (tp + fp) > 0 else float("nan")
    return {
        "sensitivity": sensitivity,
        "specificity": specificity,
        "prevalence": prevalence,
        "ppv": ppv,
        "true_positive_fraction_trial_arm": 1.0,
        "true_positive_fraction_comparator": ppv,
        "residual_bias": prognostic_gap * (1.0 - ppv),
        "prognostic_gap": prognostic_gap,
    }


def assert_imputed_matching_within_budget(
    prognostic_gap: float,
    prevalence: float,
    bias_budget: float,
    auroc: Optional[float] = None,
    sensitivity: Optional[float] = None,
    specificity: Optional[float] = None,
) -> dict:
    """Fail-closed gate. Raises unless residual bias fits the declared budget."""
    r = residual_bias_after_imputed_matching(
        prognostic_gap, prevalence, auroc, sensitivity, specificity
    )
    if not (r["residual_bias"] <= bias_budget):
        raise ImputedMatchingRefused(
            "Imputed-covariate matching leaves %.3f of unmatched prognostic bias "
            "against a budget of %.3f (PPV %.4f at prevalence %.4f, Se=Sp %.4f). "
            "The residual is not estimable post hoc: it depends on the true labels "
            "the comparator does not have. Measure the marker in the comparator, "
            "or do not gate on it."
            % (r["residual_bias"], bias_budget, r["ppv"], r["prevalence"], r["sensitivity"])
        )
    r["within_budget"] = True
    return r


def required_auroc_for_budget(prognostic_gap, prevalence, bias_budget, tol=1e-9):
    """Smallest symmetric-operating-point AUROC meeting the budget, or None if unattainable."""
    lo, hi = 0.5 + 1e-9, 1.0 - 1e-12
    if residual_bias_after_imputed_matching(prognostic_gap, prevalence, auroc=hi)["residual_bias"] > bias_budget:
        return None
    while hi - lo > tol:
        mid = (lo + hi) / 2.0
        if residual_bias_after_imputed_matching(prognostic_gap, prevalence, auroc=mid)["residual_bias"] > bias_budget:
            lo = mid
        else:
            hi = mid
    return hi
