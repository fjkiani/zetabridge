#!/usr/bin/env python3
"""CLI: run H1 / H1b TreatMarkerEngine held-out Cox (RUO).

H1 (metastatic PRIME/PEAK/PaniBSC):

  python -m backend.frameworks.ipd_winners.cli \\
    --hypothesis H1 \\
    --backbone ../Brenus-repo/engagements/brenus/pds_extraction/crc_ipd_features_backbone_v5.csv \\
    --out ../Brenus-repo/engagements/brenus/genie_synapse/parallel_ipd_winners \\
    --seed 20260805

H1b (Alliance N0147 adjuvant — separate W0, not pooled with H1):

  python -m backend.frameworks.ipd_winners.cli \\
    --hypothesis H1b \\
    --backbone ../Brenus-repo/engagements/brenus/pds_extraction/crc_ipd_features_backbone_v5.csv \\
    --out ../Brenus-repo/engagements/brenus/genie_synapse/parallel_ipd_winners \\
    --seed 202608052 \\
    --outcomes-parquet ../Brenus-repo/engagements/brenus/pds_extraction/outcomes/local/outcomes_Colorec_Allianc_2004_161.parquet
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow running as script without install
_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.frameworks.ipd_winners.treat_marker_engine import (
    run_h1_anti_egfr_kras,
    run_h1b_alliance_n0147,
)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="TreatMarkerEngine held-out runner (RUO)")
    p.add_argument(
        "--hypothesis",
        choices=["H1", "H1b"],
        default="H1",
        help="H1=metastatic antiEGFR×KRAS; H1b=N0147 adjuvant DFS (not pooled)",
    )
    p.add_argument("--backbone", required=True, help="Path to crc_ipd_features_backbone_v5.csv")
    p.add_argument("--out", required=True, help="Output directory for receipts")
    p.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Pre-reg seed (must match W0). Defaults: H1=20260805, H1b=202608052",
    )
    p.add_argument(
        "--outcomes-parquet",
        default=None,
        help="H1b only: Alliance outcomes parquet for DFS verify join",
    )
    args = p.parse_args(argv)

    if args.hypothesis == "H1b":
        seed = 202608052 if args.seed is None else args.seed
        receipt = run_h1b_alliance_n0147(
            args.backbone,
            args.out,
            seed=seed,
            outcomes_parquet=args.outcomes_parquet,
        )
    else:
        seed = 20260805 if args.seed is None else args.seed
        receipt = run_h1_anti_egfr_kras(args.backbone, args.out, seed=seed)

    print(
        json.dumps(
            {
                "hypothesis": args.hypothesis,
                "verdict": receipt.get("verdict"),
                "money": receipt.get("money"),
                "success_pass": (receipt.get("success_rule_eval") or {}).get("pass"),
                "receipt_sha256": receipt.get("receipt_sha256"),
                "interaction": (
                    (receipt.get("primary_heldout_cox_interaction") or {})
                    .get("coefs", {})
                    .get("treat_x_marker")
                ),
                "endpoint": (receipt.get("cohort") or {}).get("endpoint"),
            },
            indent=2,
            default=str,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
