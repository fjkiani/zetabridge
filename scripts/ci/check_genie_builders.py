#!/usr/bin/env python3
"""CI gate: the GENIE builders read their input and fail loud when it drifts.

AUDIT_2026-08_HEX S-3. The defect this replaces was not a wrong number; it was
a builder that read two columns which do not exist, found nothing, wrote a
zero-row scaffold and exited 0. Every assertion downstream was then vacuously
true. A builder that cannot fail is not evidence.

Two checks, both executed rather than inspected:

  1. Happy path  - run the builder against a fixture carved from the checked-in
                   matrix. It must exit 0 AND write a positive row count.
  2. Drift       - delete the value column from that fixture and run again. It
                   must exit non-zero and name the missing column. Silently
                   substituting the mut/base column is the failure mode.

Exit 0 when both hold.
"""
from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
BUILDER = _REPO / "scripts" / "s14" / "build_enrichment_matrix.py"
MATRIX = _REPO / "datasets" / "genie_r20" / "crc_tmb_matrix.csv"
FEED = _REPO / "datasets" / "genie_r20" / "enrichment_model_v1_feed.json"
VALUE_COLUMN = "tmb_mut_per_mb"
FIXTURE_ROWS = 3000


def _carve(dest: Path, drop_column: str | None = None) -> int:
    with open(MATRIX, newline="") as fh:
        reader = csv.DictReader(fh)
        fields = [f for f in (reader.fieldnames or []) if f != drop_column]
        rows = []
        for i, row in enumerate(reader):
            if i >= FIXTURE_ROWS:
                break
            rows.append({k: row.get(k, "") for k in fields})
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    # The builder reads the liver-metastasis feed from the same directory. It
    # is copied unmodified: this gate varies the TMB schema and nothing else.
    if FEED.exists():
        shutil.copy2(FEED, dest.parent / FEED.name)
    return len(rows)


def _run(data_dir: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, GENIE_DATA_DIR=str(data_dir))
    return subprocess.run(
        [sys.executable, str(BUILDER)],
        cwd=str(_REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
    )


def main() -> int:
    if not MATRIX.exists():
        print(f"FAIL: source matrix missing at {MATRIX}", file=sys.stderr)
        return 1

    failures: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="genie_ci_"))
    try:
        good = tmp / "good"
        n = _carve(good / MATRIX.name)
        proc = _run(good)
        if proc.returncode != 0:
            failures.append(
                f"happy path exited {proc.returncode} on a {n}-row fixture\n"
                f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
            )
        else:
            combined = proc.stdout + proc.stderr
            if "0 rows" in combined or "(0 rows)" in combined:
                failures.append(
                    "builder exited 0 but wrote 0 rows - this is the vacuous "
                    f"success S-3 exists to prevent:\n{combined[-2000:]}"
                )
            else:
                print(f"OK: builder consumed a {n}-row fixture and exited 0.")

        drift = tmp / "drift"
        _carve(drift / MATRIX.name, drop_column=VALUE_COLUMN)
        proc = _run(drift)
        combined = proc.stdout + proc.stderr
        if proc.returncode == 0:
            failures.append(
                f"builder exited 0 with {VALUE_COLUMN} deleted from its input; "
                "schema drift is being absorbed instead of raised"
            )
        elif VALUE_COLUMN not in combined:
            failures.append(
                f"builder failed on drift but did not name {VALUE_COLUMN}:\n"
                f"{combined[-2000:]}"
            )
        else:
            print(
                f"OK: builder exited {proc.returncode} and named {VALUE_COLUMN} "
                "when the column was removed."
            )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        print("FAIL:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
