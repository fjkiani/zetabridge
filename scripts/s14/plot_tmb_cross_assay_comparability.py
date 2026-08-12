#!/usr/bin/env python3
"""Figure for AUDIT_2026-08_HEX S-2 secondary evaluation.

Renders the three claims in datasets/genie_r20/TMB_NOT_COMPARABLE.md:

  A. Per-assay median TMB falls with panel gene count (log-log), steeper than
     the -1 a pure denominator effect predicts.
  B. The retired 20 mut/Mb cut is not flat across panel-size strata.
  C. Within a single centre, the TMB gap tracks the panel-size gap, and it
     collapses for centres running two similarly sized panels. This is the
     panel that could have falsified the whole account.

Reads the checked-in matrix and the JSON receipt; writes PNG + SVG.

Usage:
    python scripts/s14/plot_tmb_cross_assay_comparability.py [--outdir DIR]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FixedLocator, NullFormatter, ScalarFormatter  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_enrichment_matrix import (  # noqa: E402
    MIN_SAMPLES_PER_ASSAY,
    RETIRED_PROXY_CUT_MUT_PER_MB,
    TMB_ASSAY_ID_COLUMN,
    TMB_PANEL_SIZE_COLUMN,
    TMB_VALUE_COLUMN,
    _median,
    _to_int,
)

MATRIX = _REPO_ROOT / "datasets" / "genie_r20" / "crc_tmb_matrix.csv"
RECEIPT = _REPO_ROOT / "datasets" / "genie_r20" / "tmb_cross_assay_comparability.json"

# Okabe-Ito, colourblind-safe.
OKABE = {
    "black": "#000000",
    "orange": "#E69F00",
    "sky": "#56B4E9",
    "green": "#009E73",
    "yellow": "#F0E442",
    "blue": "#0072B2",
    "vermillion": "#D55E00",
    "purple": "#CC79A7",
}

matplotlib.rcParams["font.family"] = ["Liberation Sans", "Arimo", "DejaVu Sans"]
matplotlib.rcParams["svg.fonttype"] = "none"
matplotlib.rcParams["axes.spines.top"] = False
matplotlib.rcParams["axes.spines.right"] = False


def load_assay_summary():
    by_assay = {}
    for row in csv.DictReader(open(MATRIX)):
        raw = (row.get(TMB_VALUE_COLUMN) or "").strip()
        try:
            v = float(raw)
        except (TypeError, ValueError):
            continue
        if v <= 0:
            continue
        genes = _to_int(row.get(TMB_PANEL_SIZE_COLUMN))
        if not genes:
            continue
        by_assay.setdefault(row.get(TMB_ASSAY_ID_COLUMN) or "unknown", []).append((v, genes))
    out = []
    for assay, vals in by_assay.items():
        if len(vals) < MIN_SAMPLES_PER_ASSAY:
            continue
        out.append(
            {
                "assay": assay,
                "n": len(vals),
                "median": _median([v for v, _ in vals]),
                "genes": _median([g for _, g in vals]),
            }
        )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", type=Path, default=_REPO_ROOT / "datasets" / "genie_r20" / "figures")
    ap.add_argument("--also-copy-to", type=Path, default=None)
    args = ap.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    receipt = json.loads(RECEIPT.read_text())
    core = receipt["marginal_and_variance"]
    wic = receipt["within_institution_controls"]
    dr = wic["dose_response"]
    assays = load_assay_summary()

    fig, axes = plt.subplots(1, 3, figsize=(17.6, 5.6))
    ax_a, ax_b, ax_c = axes

    # -------------------------------------------------- A: median TMB vs panel
    xs = [a["genes"] for a in assays]
    ys = [a["median"] for a in assays]
    ns = [a["n"] for a in assays]
    sizes = [18 + 170 * math.sqrt(n / max(ns)) for n in ns]
    ax_a.scatter(
        xs, ys, s=sizes, c=OKABE["blue"], alpha=0.55, edgecolors=OKABE["black"], linewidths=0.6, zorder=3
    )

    lx = [math.log10(x) for x in xs]
    ly = [math.log10(y) for y in ys]
    mx, my = sum(lx) / len(lx), sum(ly) / len(ly)
    sxx = sum((x - mx) ** 2 for x in lx)
    slope_assay = sum((x - mx) * (y - my) for x, y in zip(lx, ly)) / sxx
    inter = my - slope_assay * mx
    gx = [min(xs) * 0.85, max(xs) * 1.15]
    ax_a.plot(
        gx,
        [10 ** (inter + slope_assay * math.log10(g)) for g in gx],
        color=OKABE["black"],
        ls="--",
        lw=1.6,
        zorder=4,
        label=f"per-assay fit, slope {slope_assay:.2f}",
    )
    ax_a.plot(
        gx,
        [10 ** (my - 1.0 * (math.log10(g) - mx)) for g in gx],
        color=OKABE["vermillion"],
        ls=":",
        lw=1.6,
        zorder=4,
        label="slope −1 (denominator only)",
    )
    ax_a.axhline(
        RETIRED_PROXY_CUT_MUT_PER_MB,
        color=OKABE["orange"],
        lw=1.4,
        zorder=2,
        label=f"retired cut, {RETIRED_PROXY_CUT_MUT_PER_MB:.0f} mut/Mb",
    )

    top = wic["controls"][0]
    for assay, mk in ((top["high_assay"], "^"), (top["low_assay"], "v")):
        hit = next((a for a in assays if a["assay"] == assay), None)
        if hit:
            ax_a.scatter(
                [hit["genes"]],
                [hit["median"]],
                s=150,
                facecolors="none",
                edgecolors=OKABE["vermillion"],
                linewidths=2.0,
                marker=mk,
                zorder=6,
                label=(
                    f"{top['center']}: {top['high_assay']} vs {top['low_assay']}"
                    f" ({top['median_ratio']:.0f}×)"
                    if mk == "^"
                    else None
                ),
            )
    ax_a.set_xscale("log")
    ax_a.set_yscale("log")
    ax_a.set_xlabel("panel size (genes)")
    ax_a.set_ylabel("median TMB (mut/Mb)")
    ax_a.set_title("A  Per-assay median TMB vs panel size", loc="left", fontsize=11, fontweight="bold")
    ax_a.set_xlim(min(xs) * 0.8, max(xs) * 1.3)
    ax_a.set_ylim(min(ys) * 0.55, max(ys) * 2.2)
    ax_a.xaxis.set_major_locator(FixedLocator([30, 50, 100, 200, 500, 1000]))
    ax_a.xaxis.set_major_formatter(ScalarFormatter())
    ax_a.xaxis.set_minor_formatter(NullFormatter())
    ax_a.yaxis.set_minor_formatter(NullFormatter())
    ax_a.grid(alpha=0.18, which="major")

    size_keys = [50, 500, 3000]
    handles = [
        Line2D(
            [], [], ls="none", marker="o", markerfacecolor=OKABE["blue"], markeredgecolor=OKABE["black"],
            alpha=0.55, markersize=math.sqrt(18 + 170 * math.sqrt(k / max(ns))) * 0.75, label=f"{k:,}"
        )
        for k in size_keys
        if k <= max(ns)
    ]
    leg_sz = ax_a.legend(
        handles=handles, title="samples per assay", loc="lower left", frameon=False,
        fontsize=8, title_fontsize=8, labelspacing=1.0, borderpad=0.4, handletextpad=1.1,
    )
    ax_a.add_artist(leg_sz)
    ax_a.legend(loc="upper right", frameon=False, fontsize=8)

    # ------------------------------------------- B: retired cut by panel stratum
    strata = core["by_panel_size_stratum"]
    names = list(strata.keys())
    fracs = [strata[k]["fraction_at_or_above_retired_cut"] for k in names]
    counts = [strata[k]["n"] for k in names]
    bars = ax_b.bar(
        range(len(names)), fracs, color=OKABE["sky"], edgecolor=OKABE["black"], linewidth=0.7, zorder=3
    )
    for rect, f in zip(bars, fracs):
        ax_b.text(
            rect.get_x() + rect.get_width() / 2, rect.get_height() + 0.018, f"{100 * f:.1f}%",
            ha="center", va="bottom", fontsize=9,
        )
    ax_b.axhline(
        core["pooled_fraction_at_or_above_retired_cut"], color=OKABE["vermillion"], ls="--", lw=1.5,
        zorder=4, label=f"pooled, {100 * core['pooled_fraction_at_or_above_retired_cut']:.1f}%",
    )
    ax_b.set_xticks(range(len(names)))
    ax_b.set_xticklabels([f"{k}\nn={c:,}" for k, c in zip(names, counts)], fontsize=9)
    ax_b.set_xlabel("panel size (genes)")
    ax_b.set_ylabel(f"fraction ≥ {RETIRED_PROXY_CUT_MUT_PER_MB:.0f} mut/Mb")
    ax_b.set_title("B  The retired cut across panel strata", loc="left", fontsize=11, fontweight="bold")
    ax_b.set_ylim(0, 1.16)
    ax_b.legend(loc="upper right", frameon=False, fontsize=8)
    ax_b.grid(axis="y", alpha=0.18, zorder=0)

    # ------------------------------------------------ C: within-centre control
    pts = [
        (
            c["high_panel_genes_median"] / c["low_panel_genes_median"],
            c["median_ratio"],
            c["center"],
            max(c["high_panel_genes_median"], c["low_panel_genes_median"])
            / min(c["high_panel_genes_median"], c["low_panel_genes_median"]),
        )
        for c in wic["controls"]
        if c["median_ratio"] and c["high_panel_genes_median"] and c["low_panel_genes_median"]
    ]
    ax_c.axvspan(1 / 1.5, 1.5, color=OKABE["yellow"], alpha=0.35, zorder=0)
    for gr, mr, center, spread in pts:
        colour = OKABE["green"] if spread <= 1.5 else OKABE["purple"]
        ax_c.scatter(
            1.0 / gr, mr, s=90, color=colour, edgecolors=OKABE["black"], linewidths=0.7, zorder=3
        )
    # Label the four widest splits plus the tightest pair, and nudge labels apart
    # in log space so the control cluster stays readable.
    ranked = sorted(pts, key=lambda p: -p[1])
    labelled = ranked[:4] + ranked[-1:]
    placed = []
    for gr, mr, center, _spread in sorted(labelled, key=lambda p: -p[1]):
        x, y = 1.0 / gr, mr
        ly = math.log10(y)
        while any(
            abs(ly - py) < 0.085 and abs(math.log10(x) - px) < 0.30 for px, py in placed
        ):
            ly += 0.095
        placed.append((math.log10(x), ly))
        ax_c.annotate(
            center,
            (x, y),
            xytext=(x * 1.14, 10**ly),
            fontsize=8,
            va="center",
            arrowprops=dict(arrowstyle="-", lw=0.6, color=OKABE["black"], shrinkA=0, shrinkB=3),
        )
    gxr = [min(1.0 / p[0] for p in pts) * 0.8, max(1.0 / p[0] for p in pts) * 1.3]
    ax_c.plot(
        gxr,
        [10 ** (dr["intercept"] + dr["slope"] * math.log10(g)) for g in gxr],
        color=OKABE["black"], ls="--", lw=1.6, zorder=4,
        label=f"slope {dr['slope']:.2f}, r = {dr['pearson_r']:.2f}",
    )
    ax_c.axhline(1.0, color=OKABE["black"], lw=0.8, alpha=0.5, zorder=1)
    ax_c.set_xscale("log")
    ax_c.set_yscale("log")
    ax_c.set_xlabel("panel-size ratio within centre (larger ÷ smaller panel)")
    ax_c.set_ylabel("median TMB ratio within centre")
    ax_c.set_title("C  Same centre, different panel", loc="left", fontsize=11, fontweight="bold")
    ax_c.xaxis.set_major_locator(FixedLocator([1, 2, 5, 10, 20]))
    ax_c.xaxis.set_major_formatter(ScalarFormatter())
    ax_c.xaxis.set_minor_formatter(NullFormatter())
    ax_c.yaxis.set_minor_formatter(NullFormatter())
    ax_c.grid(alpha=0.18, which="major")
    extra = [
        Line2D([], [], ls="none", marker="o", color=OKABE["green"], markeredgecolor=OKABE["black"],
               markersize=8, label="panels within 1.5× (control)"),
        Line2D([], [], ls="none", marker="o", color=OKABE["purple"], markeredgecolor=OKABE["black"],
               markersize=8, label="panels differ > 1.5×"),
        Patch(facecolor=OKABE["yellow"], alpha=0.35, edgecolor="none", label="within-1.5× band"),
    ]
    ax_c.legend(
        handles=extra + ax_c.get_legend_handles_labels()[0], loc="upper left", frameon=False, fontsize=8
    )

    fig.tight_layout(w_pad=2.2)
    png = args.outdir / "s2_tmb_panel_size_confound.png"
    svg = args.outdir / "s2_tmb_panel_size_confound.svg"
    fig.savefig(png, dpi=200, bbox_inches="tight")
    fig.savefig(svg, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {png}")
    print(f"wrote {svg}")
    if args.also_copy_to:
        args.also_copy_to.mkdir(parents=True, exist_ok=True)
        for p in (png, svg):
            (args.also_copy_to / p.name).write_bytes(p.read_bytes())
            print(f"copied {p.name} -> {args.also_copy_to}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
