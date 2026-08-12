# ZetaBridge deep audit — 2026-08

Auditor: Hex/CAS analytical agent. Method: GitHub API enumeration of all 25 branches, the full
448-blob `main` tree, raw-fetch scan of 100 Python files, and targeted reads. No clone; nothing
was executed. Every finding below is a file path plus a line number or an integer.

---

## SECTION 1 — Branch hygiene: 17 of 25 branches are dead weight

| class | n | branches | action |
|---|---|---|---|
| fully merged (0 ahead of main) | 17 | all `zeta/session*`, `feat/*`, `fix/audit-hardening`, `zeta/probe-write-*` | **delete** |
| unmerged agent work | 5 | `agent/aacr-genie-winners-framework` (+2), `agent/genie-winners-mcp-break-track` (+2), `agent/winners-ipd-parallel` (+2), `agent/genie-winners-mcp-impl` (+1), `agent/stc1010-route-policy-ts` (+1) | review, then merge in the order below |
| orphaned unrelated history | 1 | `master` (2026-04-03) — `compare/main...master` returns **404**, i.e. no merge base | **delete or archive with a tag**; it is not a branch of this project |
| stale diverged | 1 | `brenusbridge-substrate` — 1 ahead / **84 behind**, a May rename refactor | close; rebase is not worth 84 commits |

### Merge collision that will silently clobber work
`agent/aacr-genie-winners-framework` and `agent/winners-ipd-parallel` **both add**
`backend/frameworks/__init__.py` — one at +1 line, the other at +6. They are independent branches
adding the same package root with different contents. Merging both in either order without
resolving this will drop one of the two `__init__` bodies and, depending on what those 6 lines
export, break imports for `ipd_winners` or `aacr_winners` at runtime rather than at merge time.

Similarly, `agent/genie-winners-mcp-impl` and `agent/genie-winners-mcp-break-track` both modify
`backend/mcp_servers/genie_winners_mcp/genie_winners_mcp/server.py` (+86/-3 on the latter).

**Required merge order, one PR at a time, CI green between each:**
1. `agent/genie-winners-mcp-impl` (base implementation)
2. `agent/genie-winners-mcp-break-track` (rebases onto 1; its server.py delta assumes 1 landed)
3. `agent/aacr-genie-winners-framework` — resolve `backend/frameworks/__init__.py` to a union
4. `agent/winners-ipd-parallel` — re-resolve the same file, then verify both packages import
5. `agent/stc1010-route-policy-ts` — independent, merge last or first, no collision

Do not use "Squash and merge" on 3 and 4; the collision must appear in the diff.

---

## SECTION 2 — The slop, ranked by how much a reader would be misled

### S-1 (severe) — A 10.5 MB file named `crc_tmb_msi_matrix.csv` contains **zero MSI**
`scripts/s14/build_genie_r20_crc_tmb_msi_matrix.py` sets, explicitly:

```
mat["MSI_STATUS"] = pd.NA
mat["MSI_AVAILABLE"] = False
```

with the docstring "MSI: not present in R20-public clinical tables — recorded as missing."

The code is honest. **The filename is not.** `datasets/genie_r20/crc_tmb_msi_matrix.csv`
(10,560,560 B) and its `.parquet` twin (964,087 B) advertise a variable that is null in every
row, and the name is what survives into a downstream import, a slide, or another agent's
`load()` call. This is the same defect class as a test pinning a withdrawn constant: the
artifact's identifier asserts something its contents refute.

**Fix:** rename to `crc_tmb_matrix.csv`; add a sibling `MSI_ABSENT.md` stating the receipted
null; leave a one-line tombstone at the old path. Do not delete the file — the TMB content is
real and gated by five FAIL-LOUD join checks, which is good work.

**Cross-corpus corroboration, and it is load-bearing:** an independent 94-deposit sweep of the
SAS Project Data Sphere corpus (45,949 columns, 27,872 character columns, 614,738 enumerated
values, 0 surviving hits after adjudication) reached the identical conclusion — MSI/MMR status is
**not recoverable from the deposited data**. Two corpora, two methods, same null. That is worth
publishing as a finding rather than leaving as two separate silent absences.

### S-2 (severe) — A live imputation the sibling programme rejected four times
`scripts/s14/build_enrichment_matrix.py` lines 92-103:

```
# Until AtezoTRIBE / HalioDx data is available, we fall back to a dummy proxy or MSI
proxy_score = "high" if t_data["value"] >= 20.0 else "low"
immunoscore_data[pid] = {"score": proxy_score, "is_proxy": True,
                         "proxy_method": "tissue_TMB_imputation"}
```

An immune-infiltrate score (`IMMUNOSCORE_IC_PROXY`) is being derived from a mutation count with an
**unjustified hard threshold of 20.0 mut/Mb**. The `is_proxy: True` flag is good practice and does
not rescue it: the field name claims Immunoscore-IC, a specific validated IHC assay, and no
calibration between tissue TMB and that assay is cited anywhere in the repo.

This exact substitution — mutation density standing in for an immune/MSI axis — was formally
refused in the sibling programme with four receipts, the decisive one being that in the PRIME
deposit **0 of 352 KRAS-mutant subjects carry a BRAF result while 489 of 514 wild-types do**, so
the hotspot panel has an empty intersection with the stratum of interest by assay design. It also
inverts the biology: MSI-H mCRC is BRAF-enriched and KRAS-depleted, so a TMB/hotspot filter
strips exactly the population you are trying to describe.

**Fix:** delete the proxy. Emit `IMMUNOSCORE_IC = null` with `reason_code =
"no_validated_assay_in_corpus"`. A null with a reason code is a usable input; a proxy with a flag
is a number that will be plotted.

### S-3 (severe) — Two scripts are hardcoded to one laptop
`scripts/s14/build_genie_r20_crc_tmb_msi_matrix.py:22` and
`scripts/s14/build_enrichment_matrix.py:31`:

```
BASE = Path("/Users/fahadkiani/Desktop/development/zetabridge/backend/data/features/genie_crc")
```

Neither script runs on CI, on Render, or on any other machine. Both are the *generators* of
committed 10 MB artifacts, so the artifacts are currently **unreproducible by anyone but one
user on one filesystem** — which means the FAIL-LOUD gates they contain protect nothing in
practice. `os.environ.get("GENIE_DATA_DIR", ...)` with a repo-relative default, and a CI job that
runs both with a fixture.

### S-4 (moderate) — Synthetic demo data ships inside the backend package
`backend/data/biotech/seed_biotech.py`: 46 slop-marker lines, `random.seed(42)`, "All data is
synthetic but structurally faithful to real research schemas." `backend/legacy_app.py` generates
random products/regions/amounts at lines 1396-1400.

`backend/federation/zeta_store.py:7-10` states the seeded DuckDB "is never touched or conflated
with these live stores" — a good invariant, **asserted in a docstring and enforced nowhere**. No
test in the repo proves a live route cannot fall through to `biotech.duckdb`.

**Fix:** move both files under `demo/` outside the deployed package, or add a boot-time guard
that raises when `ENV=production` and any synthetic seed path is importable. Then the docstring
becomes a test.

### S-5 (moderate) — 130 MB of graph JSON committed to git
`zeta/session9/10/11` ship six JSON blobs of 16.8–20.6 MB each (`zeta_entities_s*.json`,
`zeta_edges_s*.json`), plus a 2.0 MB PNG. Every clone pays for all of them forever. These are
build outputs of the session pipeline, not source.

**Fix:** git-lfs or an object store, with the manifest + sha256 committed. Do not rewrite history
on a repo other agents are branching from — migrate forward and stop adding new ones.

### S-6 (minor, but it is the honest kind) — the tests are labelled correctly
The `mock`/`fake` hits in `test_argo_client.py`, `test_source_gateway.py`, `test_argo_routes.py`,
`test_sources_api.py` are contract tests that say so in their docstrings, and `live_smoke.py`
explicitly exists to refute "fake passing tests". `bridge_resolver.py`'s "synthetic foreign key"
is a named, logged **refusal** class. That is the standard the rest of the repo should meet, and
it should not be swept up in a slop purge.

---

## SECTION 3 — What is genuinely good and must not be gutted
- **The refusal ledger.** `backend/federation/bridge_resolver.py` logs joins it declines to mint,
  including `"synthetic foreign key mapping MSK patient -> PDS patient"`. That is the correct
  answer to cross-corpus linkage and it is already implemented.
- **FAIL-LOUD join gates** in the GENIE builder: five `raise SystemExit` checks on case-list
  integrity, TMB duplication, row-count parity, and cancer-type purity. Keep every one.
- **`live_smoke.py`** — an anti-sandbagging harness that hits real endpoints.
- **The DAC request set** (`dac_requests/`, 5 files) including
  `msi_mss_scrna_egas50000000830.md` — note this is an **EGA MSI/MSS single-cell request**, i.e.
  the repo already knows where MSI lives when it is not in GENIE or PDS. That request is the
  correct response to S-1 and should be cross-linked from the tombstone.

---

## SECTION 4 — The wiring gap this audit was commissioned to close
The BreAK CRC-001 / STC-1010 external-control programme has produced a body of receipted results
that currently exist only as JSON on scattered filesystems and in one Hex notebook. ZetaBridge
already has: a PDS connector, a CRC IPD seed path into Postgres, a federation API, a signals
router, and 141 `.tsx` files of front end. The two have never been joined.

`backend/resources/crc_ipd/crc_ipd_harmonized_v3.csv` (9,418 rows) is the seam. It is also,
per the sibling programme's relabel audit, part of the **v3 artifact family carrying retired
labels** and must be re-derived, not re-served.

Full wiring specification: `docs/PDS_BREAK_INTEGRATION_SPEC.md` in this branch.

---

## SECTION 5 — Priority order
1. S-2 delete the Immunoscore proxy (a wrong number is worse than a missing one)
2. S-1 rename the MSI matrix and publish the two-corpus null
3. S-3 de-hardcode the two builders so the FAIL-LOUD gates actually run
4. Branch merges 1→5 in the stated order, resolving `backend/frameworks/__init__.py` explicitly
5. Delete the 17 merged branches and tag-then-delete `master`
6. S-4 guard, S-5 LFS migration
