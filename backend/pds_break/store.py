"""Authoritative registry of ``pds_break.stratum`` rows.

Normative source: ``docs/PDS_BREAK_INTEGRATION_SPEC.md`` sections 3.1 and 8.

Why an in-process registry and not "just Postgres"
--------------------------------------------------
The spec's acceptance tests have to run in CI, and CI has no database. If the schema were
the only place the invariants lived, the invariants would be untested exactly where they
matter — in the process that serves the API. So the registry is built in Python, the same
constraints the DDL declares are re-declared here as executable checks, and the DDL is
applied on top when a DSN happens to be configured. Two enforcement points, one source of
truth for the rows.

The registry is assembled from three places, and which place a row came from is recorded on
the row itself as ``derivation``:

* ``recomputed_from_ipd`` — the primary stratum, recomputed on load from the v5 IPD
  backbone by :mod:`pds_break.derive`. Never read from a stored number.
* ``spec_declared`` — the three lesion-level strata, which require a RECIST lesion ladder
  that is not present in any artifact this repository has. They are declared, flagged
  non-citable, and are not recomputable here. They are not *guessed*.
* ``spec_declared`` (withdrawn) — the withdrawn ETS row, retained so a request for it
  returns a reasoned refusal instead of a 404.

Build-time refusals
-------------------
``build_registry()`` raises rather than serving a row that would violate the schema. The
important one is ``may_be_cited_as_a_benchmark``: a missing value is not defaulted to False
"to be safe". A row that forgot to declare its citability is a bug in the row, and
defaulting it would hide the bug while producing output that looks disciplined.
"""
from __future__ import annotations

import os
from typing import Any

from . import derive as _derive
from . import discrepancy as _discrepancy
from .spec import (
    EVENT_COL_LABEL,
    PRIMARY_DISCREPANCY_NOTE,
    PRIMARY_STRATUM_ID,
    SPEC_DECLARED_STRATA,
    STRATUM_DDL,
    TIME_COL_LABEL,
    WITHDRAWN_ETS_STRATUM,
)

VALID_READ_LEVELS = ("central", "investigator")
VALID_DERIVATIONS = ("recomputed_from_ipd", "spec_declared")

# Fields that must never appear on the withdrawn row. A withdrawn rate that ships as
# `numerator`/`denominator` is a withdrawn rate that ships.
FORBIDDEN_ON_WITHDRAWN = ("rate", "proportion", "numerator", "ets_rate", "responders")

# Acceptance test 1, as SQL. Executed against Postgres when a DSN is configured and
# re-implemented over the registry so it also runs in CI.
ACCEPTANCE_1_SQL = (
    "SELECT count(*) FROM pds_break.stratum WHERE may_be_cited_as_a_benchmark IS NULL"
)


class RegistryViolation(RuntimeError):
    """A row would violate the schema. Raised at build time, not serve time."""


_REGISTRY: dict[str, dict[str, Any]] | None = None


def _validate(row: dict[str, Any]) -> None:
    sid = row.get("stratum_id")
    if not sid:
        raise RegistryViolation("row has no stratum_id")

    if row.get("may_be_cited_as_a_benchmark") is None:
        raise RegistryViolation(
            f"{sid}: may_be_cited_as_a_benchmark is NULL. Not defaulted to False — a row "
            "that has not declared its citability is a defect, and defaulting it would "
            "produce disciplined-looking output over an undeclared claim."
        )
    if not isinstance(row["may_be_cited_as_a_benchmark"], bool):
        raise RegistryViolation(f"{sid}: may_be_cited_as_a_benchmark must be a bool")

    # Mirrors CHECK stratum_benchmark_needs_numbers.
    if row["may_be_cited_as_a_benchmark"] and (row.get("s365") is None or row.get("events") is None):
        raise RegistryViolation(
            f"{sid}: citable as a benchmark but s365/events are absent. A citable row "
            "without numbers is an invitation to supply them from somewhere else."
        )

    if row.get("read_level") not in VALID_READ_LEVELS:
        raise RegistryViolation(f"{sid}: read_level {row.get('read_level')!r} not in {VALID_READ_LEVELS}")
    if row.get("derivation") not in VALID_DERIVATIONS:
        raise RegistryViolation(f"{sid}: derivation {row.get('derivation')!r} not in {VALID_DERIVATIONS}")
    if not row.get("time_col_label") or not row.get("event_col_label"):
        raise RegistryViolation(f"{sid}: verbatim time/event column labels are mandatory")
    if not isinstance(row.get("filter_chain"), list) or not row["filter_chain"]:
        raise RegistryViolation(f"{sid}: filter_chain is mandatory and must be non-empty")
    if not row["may_be_cited_as_a_benchmark"] and not row.get("refusal_reason"):
        raise RegistryViolation(
            f"{sid}: non-citable rows must carry a refusal_reason. 'false' with no reason "
            "is a flag a consumer will argue with; a reason is one they cannot."
        )
    if row.get("withdrawn"):
        leaked = [k for k in FORBIDDEN_ON_WITHDRAWN if row.get(k) is not None]
        if leaked:
            raise RegistryViolation(
                f"{sid}: withdrawn row carries {leaked}. The withdrawn quantity must not be "
                "reachable as a number from this payload."
            )


def _primary_row() -> dict[str, Any]:
    d = _derive.derive_primary_stratum()
    row = d.as_row()
    row.update(
        {
            "landmark_selected": False,
            "discrepancy_note": PRIMARY_DISCREPANCY_NOTE,
            "discrepancy": _discrepancy.receipt(),
            "refusal_reason": None,
            "withdrawn": False,
            "receipt": d.receipt,
        }
    )
    return row


def _declared_row(src: dict[str, Any]) -> dict[str, Any]:
    row = {
        "stratum_id": src["stratum_id"],
        "n": src.get("n"),
        "events": src.get("events"),
        "median_pfs_days": src.get("median_pfs_days"),
        "s365": src.get("s365"),
        "s365_ci_low": src.get("s365_ci_low"),
        "s365_ci_high": src.get("s365_ci_high"),
        "time_col_label": TIME_COL_LABEL,
        "event_col_label": EVENT_COL_LABEL,
        "read_level": "central",
        "may_be_cited_as_a_benchmark": src["may_be_cited_as_a_benchmark"],
        "filter_chain": src["filter_chain"],
        "derivation": "spec_declared",
        "landmark_selected": src["landmark_selected"],
        "discrepancy_note": None,
        "refusal_reason": src.get("refusal_reason"),
        "withdrawn": bool(src.get("withdrawn", False)),
    }
    for k in ("requires", "withdrawn_on", "withdrawn_witnesses", "withdrawn_quantity"):
        if k in src:
            row[k] = src[k]
    row["not_recomputable_here"] = src.get(
        "requires",
        "lesion-level RECIST table absent from every artifact available to this repository",
    )
    return row


def build_registry() -> dict[str, dict[str, Any]]:
    rows: list[dict[str, Any]] = [_primary_row()]
    rows += [_declared_row(s) for s in SPEC_DECLARED_STRATA]
    rows.append(_declared_row(WITHDRAWN_ETS_STRATUM))

    for r in rows:
        _validate(r)

    ids = [r["stratum_id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise RegistryViolation(f"duplicate stratum_id in registry: {ids}")
    if PRIMARY_STRATUM_ID not in ids:
        raise RegistryViolation(f"primary stratum {PRIMARY_STRATUM_ID} missing from registry")

    return {r["stratum_id"]: r for r in rows}


def registry(force: bool = False) -> dict[str, dict[str, Any]]:
    """Return the registry, building (and validating) it on first use."""
    global _REGISTRY
    if _REGISTRY is None or force:
        _REGISTRY = build_registry()
    return _REGISTRY


def get(stratum_id: str) -> dict[str, Any] | None:
    return registry().get(stratum_id)


def acceptance_test_1() -> dict[str, Any]:
    """count(*) WHERE may_be_cited_as_a_benchmark IS NULL == 0, over the registry."""
    reg = registry()
    nulls = [sid for sid, r in reg.items() if r.get("may_be_cited_as_a_benchmark") is None]
    return {
        "sql": ACCEPTANCE_1_SQL,
        "rows": len(reg),
        "null_citability_rows": len(nulls),
        "offenders": nulls,
        "passes": len(nulls) == 0,
        "note": (
            "the registry cannot actually reach a nonzero count here: build_registry() "
            "raises RegistryViolation on a NULL citability flag before a row is served. "
            "The test is retained because the assertion is what the spec pins, and a "
            "future code path that bypasses the builder must still fail it."
        ),
    }


def dsn() -> str | None:
    return os.environ.get("PDS_BREAK_DSN") or os.environ.get("DATABASE_URL") or None


def apply_ddl(target_dsn: str | None = None) -> dict[str, Any]:
    """Apply ``STRATUM_DDL`` when a DSN is configured. A no-op, reported, when not.

    Not raising on a missing DSN is deliberate: the API and the acceptance tests must both
    work without Postgres, and a hard requirement here would make the schema a deployment
    dependency of a read-only endpoint that does not need one.
    """
    d = target_dsn or dsn()
    if not d:
        return {
            "applied": False,
            "reason": "no PDS_BREAK_DSN / DATABASE_URL configured",
            "registry_is_authoritative": True,
        }
    import psycopg2

    with psycopg2.connect(d) as conn:
        with conn.cursor() as cur:
            cur.execute(STRATUM_DDL)
        conn.commit()
    return {"applied": True, "statements": "pds_break.stratum + pds_break.contamination_band"}
