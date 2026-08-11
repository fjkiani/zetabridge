"""Re-derive the PRIME comparator strata from individual patient data.

Normative source: ``docs/PDS_BREAK_INTEGRATION_SPEC.md`` sections 2 and 3.1.

Why this module exists at all
-----------------------------
``backend/resources/crc_ipd/crc_ipd_harmonized_v3.csv`` is the obvious seam and it is
the wrong one. Per ``AUDIT_2026-08_HEX.md`` section 4 it belongs to the **v3 artifact
family carrying retired labels**, and the spec's rule is that these numbers must be
**re-derived, not re-served**. Serving a stored number is indistinguishable, from the
consumer's side, from computing it — which is precisely how a withdrawn figure survives
its own withdrawal. So the primary stratum is recomputed here, on every call, from the
non-retired v5 feature backbone, and the recomputation carries a receipt.

Identity is derived, never read
-------------------------------
Two rules from spec section 2, both enforced below with hard failures:

* **Arm** is resolved by the verbatim ADaM ``TRT`` label ``"FOLFOX alone"``. Not by
  position, not by "the arm that isn't the experimental one", not by a caslib name.
* **KRAS** is resolved from the wide paired-column genotype layout
  (``BMMTNM<k>`` = analyte name, ``BMMTR<k>`` = result), where gene identity lives in
  row *values*. The upstream harmoniser resolved marker name
  ``"KRAS exon 2 (c12/13)"`` out of ``BMMTNM1``; a column-name scanner would have
  returned a false negative here. This module consumes the resolved column and pins the
  provenance of that resolution in the receipt rather than re-asserting it.

If a verbatim label is missing from the data, this module raises. It never falls back to
a fuzzy match, a positional index, or a human trial label.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BACKBONE = (
    _REPO_ROOT / "backend" / "resources" / "pds_break" / "crc_ipd_features_backbone_v5.csv"
)
BACKBONE_SHA256 = "f86e1e06da14365459692706ca81e0e5672071d869045f27173978c20d38f706"

# --- verbatim identifiers. Changing any string here changes the population. ------------
DEPOSIT = "Colorec_Amgen_2006_309"
STUDYID = "20050203"
TRIAL_KEY = "PRIME_20050203"
ARM_LABEL_VERBATIM = "FOLFOX alone"
KRAS_MUTANT_TOKEN = "MUT"
KRAS_MARKER_NAME_VERBATIM = "KRAS exon 2 (c12/13)"
GENOTYPE_LAYOUT = "wide paired columns BMMTNM<k> (analyte name) / BMMTR<k> (result)"

# The sibling deposit is the SAME 935 patients in a disjoint SUBJID namespace.
# Loading both double-counts every subject while looking like a larger cohort.
FORBIDDEN_SIBLING_DEPOSIT = "Colorec_Amgen_2006_264"

TIME_COL_LABEL = "PFS Day (Central, RECIST)"
EVENT_COL_LABEL = "PD on Study (Central, RECIST) or Death"
READ_LEVEL = "central"

LANDMARK_DAY = 365

# The spec's declared filter chain, at source-table granularity. Reproduced verbatim so
# the executed chain below can be checked against it rather than against prose.
SPEC_FILTER_CHAIN: list[tuple[str, int]] = [
    ("adsl_pds2019", 935),
    ("biomark_pds2019", 935),
    ("inner join on SUBJID", 935),
    ("TRT == 'FOLFOX alone'", 466),
    ("KRAS == 'Mutant'", 176),
]


class DerivationRefusal(RuntimeError):
    """Raised when the data cannot support the derivation the caller asked for.

    Deliberately not a subclass of anything the API layer catches into a 500. A refusal
    is a result, not a crash.
    """


@dataclass(frozen=True)
class StratumDerivation:
    stratum_id: str
    n: int
    events: int
    median_pfs_days: float | None
    s365: float
    s365_ci_low: float
    s365_ci_high: float
    time_col_label: str
    event_col_label: str
    read_level: str
    may_be_cited_as_a_benchmark: bool
    filter_chain: list[dict[str, Any]]
    derivation: str
    receipt: dict[str, Any] = field(default_factory=dict)

    def as_row(self) -> dict[str, Any]:
        return {
            "stratum_id": self.stratum_id,
            "n": self.n,
            "events": self.events,
            "median_pfs_days": self.median_pfs_days,
            "s365": self.s365,
            "s365_ci_low": self.s365_ci_low,
            "s365_ci_high": self.s365_ci_high,
            "time_col_label": self.time_col_label,
            "event_col_label": self.event_col_label,
            "read_level": self.read_level,
            "may_be_cited_as_a_benchmark": self.may_be_cited_as_a_benchmark,
            "filter_chain": self.filter_chain,
            "derivation": self.derivation,
        }


def backbone_path() -> Path:
    return Path(os.environ.get("PDS_BREAK_BACKBONE_CSV", DEFAULT_BACKBONE))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_backbone(path: Path | None = None, verify_hash: bool = True):
    """Load the v5 IPD backbone, refusing a silently-substituted file."""
    import pandas as pd

    p = Path(path) if path is not None else backbone_path()
    if not p.exists():
        raise DerivationRefusal(f"IPD backbone not found at {p}")
    if verify_hash:
        got = _sha256(p)
        if got != BACKBONE_SHA256:
            raise DerivationRefusal(
                "IPD backbone sha256 mismatch — refusing to derive a comparator from an "
                f"unverified file. expected={BACKBONE_SHA256} got={got}"
            )
    df = pd.read_csv(p)
    reject_sibling_contamination(df)
    return df


#: Columns that could carry a deposit identity. Checked by *value*, because the
#: sibling deposit is a value in a provenance column, never a column name.
DEPOSIT_BEARING_COLUMNS = ("source_file", "deposit", "source_deposit", "trial", "study")


def reject_sibling_contamination(df) -> None:
    """Refuse a frame that carries both PRIME deposits.

    ``Colorec_Amgen_2006_264`` and ``Colorec_Amgen_2006_309`` are the *same* 935
    patients under disjoint SUBJID namespaces. A join across both does not fail,
    does not warn, and does not produce duplicate SUBJIDs — it silently doubles
    the cohort while every row looks unique. Nothing downstream can detect it, so
    it has to be refused here.

    This runs on the frame, not on the file, so a caller who assembles a frame by
    some other route cannot walk around the disk-path check.
    """
    for col in DEPOSIT_BEARING_COLUMNS:
        if col not in getattr(df, "columns", []):
            continue
        values = set(map(str, df[col].dropna().unique()))
        if FORBIDDEN_SIBLING_DEPOSIT in values:
            raise DerivationRefusal(
                f"{FORBIDDEN_SIBLING_DEPOSIT} present in column {col!r} alongside "
                f"{DEPOSIT}: these are the same 935 patients in a disjoint SUBJID "
                "namespace. Load one, never both."
            )


def _require_verbatim(series, label: str, what: str) -> None:
    """Fail loudly if a verbatim identifier is absent. Never fuzzy-match."""
    present = set(map(str, series.dropna().unique()))
    if label not in present:
        raise DerivationRefusal(
            f"verbatim {what} label {label!r} not present in the data. Observed: "
            f"{sorted(present)[:12]}. Refusing to fuzzy-match, index by position, or "
            "substitute a human trial label — identity is derived, never read."
        )


def km_with_loglog_ci(durations, events, landmark: int = LANDMARK_DAY):
    """Kaplan-Meier point estimate and **log-log (exponential Greenwood)** 95% CI.

    Not Wald. At S(t) near the tails a Wald interval on the survival scale runs outside
    [0, 1]; the log-log transform is bounded by construction and is what the spec
    specifies. This is lifelines' default for ``KaplanMeierFitter``.

    The survival curve is a right-continuous step function, so "at day 365" means the
    last step at or before day 365 (``asof`` semantics), not an interpolation and not
    the next event time. The CI is read at that same step, which is why the interval
    reported for S(365) is indexed at the last event day <= 365.
    """
    from lifelines import KaplanMeierFitter

    kmf = KaplanMeierFitter()
    kmf.fit(durations, event_observed=events)

    sf = kmf.survival_function_.iloc[:, 0]
    ci = kmf.confidence_interval_

    s = float(sf.asof(landmark))
    ci_idx = ci.index.asof(landmark)
    lo = float(ci.loc[ci_idx].iloc[0])
    hi = float(ci.loc[ci_idx].iloc[1])

    med = kmf.median_survival_time_
    med = None if med != med or med == float("inf") else float(med)  # NaN/inf -> None

    return {
        "s": s,
        "ci_low": lo,
        "ci_high": hi,
        "median": med,
        "ci_index_day": float(ci_idx),
        "ci_method": "log-log (exponential Greenwood), two-sided 95%",
        "landmark_day": landmark,
        "step_semantics": "asof — last step at or before the landmark",
    }


def derive_primary_stratum(df=None, stratum_id: str | None = None) -> StratumDerivation:
    """Recompute ``PRIME_309_KRASMUT_FOLFOX_RANDOMISED`` from IPD.

    Executes the filter chain against the v5 backbone and checks the terminal n against
    the spec's independently-declared source-table chain. Two paths, one number.
    """
    import pandas as pd  # noqa: F401  (import kept local so the module imports cheaply)

    from .spec import PRIMARY_STRATUM_ID

    sid = stratum_id or PRIMARY_STRATUM_ID
    if df is None:
        df = load_backbone()
    else:
        # A caller-supplied frame did not come through load_backbone(), so it has
        # had neither the hash check nor the contamination check. Re-run the one
        # that is decidable from the data itself.
        reject_sibling_contamination(df)

    chain: list[dict[str, Any]] = [{"step": "crc_ipd_features_backbone_v5.csv", "n_after": len(df)}]

    _require_verbatim(df["trial"], TRIAL_KEY, "trial")
    d = df[df["trial"] == TRIAL_KEY]
    chain.append({"step": f"trial == {TRIAL_KEY!r}", "n_after": int(len(d))})

    _require_verbatim(d["treat_arm"], ARM_LABEL_VERBATIM, "ADaM TRT arm")
    d = d[d["treat_arm"] == ARM_LABEL_VERBATIM]
    chain.append({"step": f"treat_arm == {ARM_LABEL_VERBATIM!r}", "n_after": int(len(d))})

    _require_verbatim(d["kras"], KRAS_MUTANT_TOKEN, "KRAS genotype")
    d = d[d["kras"] == KRAS_MUTANT_TOKEN]
    chain.append(
        {
            "step": f"kras == {KRAS_MUTANT_TOKEN!r} "
            f"(resolved upstream from {KRAS_MARKER_NAME_VERBATIM!r} in BMMTNM1)",
            "n_after": int(len(d)),
        }
    )

    d = d[d["pfs_days"].notna() & d["pfs_event"].notna()]
    chain.append({"step": "PFS time and status both present", "n_after": int(len(d))})

    if len(d) == 0:
        raise DerivationRefusal("filter chain emptied the cohort; refusing to emit a stratum")

    km = km_with_loglog_ci(d["pfs_days"].astype(float), d["pfs_event"].astype(int))

    spec_terminal_n = SPEC_FILTER_CHAIN[-1][1]
    executed_terminal_n = int(len(d))

    receipt = {
        "deposit": DEPOSIT,
        "studyid": STUDYID,
        "source_of_record": "PRIME 2019 ADaM re-release, tables adsl_pds2019 + biomark_pds2019",
        "forbidden_sibling_deposit": FORBIDDEN_SIBLING_DEPOSIT,
        "forbidden_sibling_reason": (
            "same 935 patients, disjoint SUBJID namespace — loading both double-counts "
            "every subject while presenting as a larger cohort"
        ),
        "ipd_file": str(backbone_path().relative_to(_REPO_ROOT)),
        "ipd_sha256": BACKBONE_SHA256,
        "ipd_family": "v5 feature backbone (non-retired)",
        "not_used": "backend/resources/crc_ipd/crc_ipd_harmonized_v3.csv",
        "not_used_reason": (
            "v3 artifact family carries retired labels; AUDIT_2026-08_HEX section 4 "
            "requires re-derivation, not re-service"
        ),
        "genotype_layout": GENOTYPE_LAYOUT,
        "genotype_resolution": (
            f"marker identity read from row VALUES, not column names; KRAS resolved by "
            f"verbatim marker name {KRAS_MARKER_NAME_VERBATIM!r}. A column-name scanner "
            "returns a false negative on this layout."
        ),
        "arm_resolution": f"verbatim ADaM TRT label {ARM_LABEL_VERBATIM!r}",
        "spec_filter_chain": [{"step": s, "n_after": n} for s, n in SPEC_FILTER_CHAIN],
        "executed_filter_chain": chain,
        "spec_terminal_n": spec_terminal_n,
        "executed_terminal_n": executed_terminal_n,
        "terminal_n_agrees": executed_terminal_n == spec_terminal_n,
        "km": km,
        "computed_not_stored": True,
    }

    return StratumDerivation(
        stratum_id=sid,
        n=executed_terminal_n,
        events=int(d["pfs_event"].astype(int).sum()),
        median_pfs_days=km["median"],
        s365=km["s"],
        s365_ci_low=km["ci_low"],
        s365_ci_high=km["ci_high"],
        time_col_label=TIME_COL_LABEL,
        event_col_label=EVENT_COL_LABEL,
        read_level=READ_LEVEL,
        may_be_cited_as_a_benchmark=True,
        filter_chain=chain,
        derivation="recomputed_from_ipd",
        receipt=receipt,
    )
