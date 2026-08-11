"""
CRC IPD lifespan seed — hash-gated upsert of crc_ipd_harmonized_v3 into Postgres.

Self-contained for Render (rootDir=backend): does NOT import scripts/pds.

Env:
  CRC_IPD_SEED_ON_BOOT=1     — enable (default off; render.yaml sets 1)
  CRC_IPD_DSN / DATABASE_URL — connection string
  CRC_IPD_CSV_PATH           — optional override of CSV path
"""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Sequence

log = logging.getLogger("crc_ipd_seed")

_BACKEND = Path(__file__).resolve().parents[1]
_DEFAULT_CSV = _BACKEND / "resources" / "crc_ipd" / "crc_ipd_harmonized_v3.csv"
# Fallback when developing against ingest out-dir (gitignored)
_FALLBACK_CSV = _BACKEND / "data" / "features" / "crc_ipd_from_zips" / "crc_ipd_harmonized_v3.csv"

# ---------------------------------------------------------------------------
# PDS_BREAK_INTEGRATION_SPEC.md acceptance test 7
#
#   "Seed job fails loudly if crc_ipd_harmonized_v3.csv is present and
#    unmodified."
#
# v3 is RETIRED. The PDS strata are re-derived from the v5 backbone
# (backend/resources/pds_break/crc_ipd_features_backbone_v5.csv), which is the
# only artifact that reproduces the spec's primary stratum (n=176, events=160,
# median 273.0 d, S(365)=0.292528). v3 does not carry `treat_arm` /
# `ras_extended` and cannot reproduce it; seeding it lets a stale backbone back
# into the serving path under a name that looks current.
#
# "Unmodified" is defined by content hash, not mtime — a copy, a redeploy or a
# fresh clone all preserve the hash, and all of them are the failure we care
# about. A genuinely re-derived v3 has a different hash and is allowed through.
#
# There is deliberately NO environment-variable bypass. Documented fix paths:
#   (a) delete backend/resources/crc_ipd/crc_ipd_harmonized_v3.csv, or
#   (b) re-derive it so its content hash changes, or
#   (c) point CRC_IPD_CSV_PATH at the v5 backbone.
# ---------------------------------------------------------------------------
RETIRED_V3_SHA256 = "fac95a3ea9cba9a7634e27fde11285c414966521ace5bcff1b931e5b3e000762"
RETIRED_V3_BASENAME = "crc_ipd_harmonized_v3.csv"
RETIRED_V3_REASON = "retired_by_pds_break_spec__superseded_by_crc_ipd_features_backbone_v5"
SUPERSEDING_ARTIFACT = "backend/resources/pds_break/crc_ipd_features_backbone_v5.csv"
SUPERSEDING_SHA256 = "f86e1e06da14365459692706ca81e0e5672071d869045f27173978c20d38f706"


class RetiredArtifactSeedRefusal(RuntimeError):
    """The boot seeder was pointed at a retired artifact. Spec acceptance test 7.

    Deliberately NOT a subclass of anything main.py's generic handler catches
    first — main.py re-raises this before its `except Exception` downgrade, so
    the failure is loud rather than a WARNING line in a log nobody reads.
    """


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def refuse_retired_artifact(csv_path: Path) -> Dict[str, Any]:
    """Raise if `csv_path` is the retired, unmodified v3 backbone.

    Returns a receipt when the artifact is admissible.
    """
    digest = _file_sha256(csv_path)
    receipt = {
        "csv": str(csv_path),
        "sha256": digest,
        "retired_sha256": RETIRED_V3_SHA256,
        "is_retired_artifact": digest == RETIRED_V3_SHA256,
    }
    if digest != RETIRED_V3_SHA256:
        receipt["status"] = "admissible"
        return receipt

    raise RetiredArtifactSeedRefusal(
        f"refusing to seed retired artifact {csv_path} "
        f"(sha256={digest}, matches RETIRED_V3_SHA256 exactly, so it is present and unmodified). "
        f"reason={RETIRED_V3_REASON}. "
        f"v3 cannot reproduce the PDS primary stratum (n=176, events=160, median 273.0 d, "
        f"S(365)=0.292528); only {SUPERSEDING_ARTIFACT} (sha256={SUPERSEDING_SHA256}) can. "
        "Fix: delete the v3 CSV, re-derive it so its hash changes, or set CRC_IPD_CSV_PATH "
        "to the v5 backbone. There is no environment-variable bypass."
    )

SCHEMA_COLS: List[str] = [
    "subjid",
    "trial",
    "arm",
    "arm_class",
    "liver_met",
    "kras",
    "nras",
    "ras",
    "braf_mut",
    "ecog",
    "age",
    "sex",
    "pfs_days",
    "pfs_event",
    "os_days",
    "os_event",
    "liver_met_missing",
    "kras_missing",
    "nras_missing",
    "ras_missing",
    "subset_scale",
    "published_n",
    "available_n",
    "pack_role",
]


def _resolve_csv() -> Path | None:
    override = os.getenv("CRC_IPD_CSV_PATH")
    if override:
        p = Path(override)
        return p if p.exists() else None
    if _DEFAULT_CSV.exists():
        return _DEFAULT_CSV
    if _FALLBACK_CSV.exists():
        return _FALLBACK_CSV
    return None


def _content_hash(df_bytes: bytes) -> str:
    return hashlib.sha256(df_bytes).hexdigest()


def _ensure_contract_cols(df: Any) -> Any:
    import pandas as pd

    for c in SCHEMA_COLS:
        if c in df.columns:
            continue
        if c.endswith("_missing"):
            base = c.replace("_missing", "")
            df[c] = df[base].isna().astype(float) if base in df.columns else 1.0
        elif c == "subset_scale":
            df[c] = 1.0
        elif c == "pack_role":
            df[c] = "full_ipd"
        else:
            df[c] = None
    return df[SCHEMA_COLS]


def write_postgres(df: Any, dsn: str, table: str = "crc_ipd_harmonized_v3") -> Dict[str, Any]:
    """Upsert with content-hash skip. Uses psycopg2 (requirements.txt)."""
    import pandas as pd
    import psycopg2
    from psycopg2.extras import execute_batch

    df = _ensure_contract_cols(df)
    # Stable hash over CSV round-trip of schema cols
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    h = _content_hash(csv_bytes)

    ddl = f"""
    CREATE TABLE IF NOT EXISTS {table} (
      subjid text,
      trial text,
      arm text,
      arm_class text,
      liver_met double precision,
      kras double precision,
      nras double precision,
      ras double precision,
      braf_mut double precision,
      ecog double precision,
      age double precision,
      sex text,
      pfs_days double precision,
      pfs_event double precision,
      os_days double precision,
      os_event double precision,
      liver_met_missing double precision,
      kras_missing double precision,
      nras_missing double precision,
      ras_missing double precision,
      subset_scale double precision,
      published_n double precision,
      available_n double precision,
      pack_role text,
      PRIMARY KEY (trial, subjid)
    );
    CREATE TABLE IF NOT EXISTS {table}_meta (
      key text PRIMARY KEY,
      value text,
      updated_at timestamptz DEFAULT now()
    );
    """
    cols: Sequence[str] = SCHEMA_COLS
    update_set = ", ".join(f"{c}=EXCLUDED.{c}" for c in cols if c not in ("trial", "subjid"))
    insert_sql = f"""
    INSERT INTO {table} ({", ".join(cols)})
    VALUES ({", ".join(["%s"] * len(cols))})
    ON CONFLICT (trial, subjid) DO UPDATE SET {update_set}
    """

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(ddl)
            cur.execute(f"SELECT value FROM {table}_meta WHERE key = 'content_sha256'")
            row = cur.fetchone()
            if row and row[0] == h:
                return {
                    "postgres": "skipped",
                    "reason": "content_hash_match",
                    "content_sha256": h,
                    "table": table,
                }

            batch: List[tuple] = []
            n = 0
            for tup in df[list(cols)].itertuples(index=False, name=None):
                batch.append(tuple(None if pd.isna(x) else x for x in tup))
                if len(batch) >= 2000:
                    execute_batch(cur, insert_sql, batch, page_size=500)
                    n += len(batch)
                    batch = []
            if batch:
                execute_batch(cur, insert_sql, batch, page_size=500)
                n += len(batch)

            cur.execute(
                f"""
                INSERT INTO {table}_meta (key, value) VALUES ('content_sha256', %s)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
                """,
                (h,),
            )
            cur.execute(
                f"""
                INSERT INTO {table}_meta (key, value) VALUES ('n_rows', %s)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
                """,
                (str(n),),
            )
        conn.commit()
    finally:
        conn.close()

    return {"postgres": "ok", "table": table, "upserted": n, "content_sha256": h}


def seed_crc_ipd_if_configured() -> Dict[str, Any]:
    if os.getenv("CRC_IPD_SEED_ON_BOOT", "0") != "1":
        return {"crc_ipd_seed": "skipped", "reason": "CRC_IPD_SEED_ON_BOOT!=1"}

    # Resolve the artifact BEFORE looking at the DSN. Acceptance test 7 must
    # fire on a machine with no database configured — otherwise "no DSN" masks
    # "you are about to seed a retired backbone", and the check only ever runs
    # in the one environment where it is most expensive to discover.
    csv_path = _resolve_csv()
    if not csv_path:
        return {
            "crc_ipd_seed": "skipped",
            "reason": f"missing csv (tried {_DEFAULT_CSV} and {_FALLBACK_CSV})",
        }

    # Outside the try/except below on purpose: this refusal must not be
    # downgraded to {"crc_ipd_seed": "error"}.
    artifact_receipt = refuse_retired_artifact(csv_path)

    dsn = os.getenv("CRC_IPD_DSN") or os.getenv("DATABASE_URL")
    if not dsn:
        return {
            "crc_ipd_seed": "skipped",
            "reason": "no DATABASE_URL/CRC_IPD_DSN",
            "artifact": artifact_receipt,
        }

    try:
        import pandas as pd

        df = pd.read_csv(csv_path)
        result = write_postgres(df, dsn)
        log.info("CRC IPD seed from %s: %s", csv_path, result)
        return {"crc_ipd_seed": result, "csv": str(csv_path), "artifact": artifact_receipt}
    except Exception as e:
        log.exception("CRC IPD seed failed")
        return {"crc_ipd_seed": "error", "error": str(e), "csv": str(csv_path)}
