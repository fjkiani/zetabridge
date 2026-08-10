# HANDOFFS

Each order below fails on a missing integer, hash, or file path. None of them can be satisfied
with prose. Report the artifact first and the interpretation second, separately labelled.

Protocol in force: **R1** pre-register expected values + tolerance before compute, hashed, asserted
at run start. **R2** identity is derived, never read. **R3** receipts, not prose. **R4** split
compute from conclude. **R5** corrections propagate or they do not exist — every downstream
artifact carrying a corrected label is either `regenerated` with a new hash or `marked_stale`.

---

## H-1 — ZetaBridge maintainer: delete the Immunoscore proxy (S-2)

Delete `scripts/s14/build_enrichment_matrix.py` lines 92-103. Replace with a null emission
carrying `reason_code = "no_validated_assay_in_corpus"`.

Deliver: the commit sha; the integer count of rows in the regenerated enrichment matrix whose
`IMMUNOSCORE_IC` is null (expect: all of them); and the sha256 of the regenerated artifact.

## H-2 — ZetaBridge maintainer: rename the MSI matrix and publish the two-corpus null (S-1)

`datasets/genie_r20/crc_tmb_msi_matrix.csv` (10,560,560 B) and `.parquet` (964,087 B) advertise a
column the builder sets to `pd.NA`. Rename both to `crc_tmb_matrix.*`. Add `MSI_ABSENT.md`
cross-linked to `dac_requests/msi_mss_scrna_egas50000000830.md`. Leave a one-line tombstone at the
old paths. Do not delete the TMB content.

Deliver: both new sha256s; the byte counts; the integer number of rows where `MSI_STATUS` was
non-null before the rename (expect **0**); the tombstone paths.

## H-3 — ZetaBridge maintainer: de-hardcode the two builders (S-3)

`build_genie_r20_crc_tmb_msi_matrix.py:22` and `build_enrichment_matrix.py:31` both pin
`/Users/fahadkiani/Desktop/development/zetabridge/...`. Replace with
`os.environ.get("GENIE_DATA_DIR", <repo-relative default>)` and add a CI job that runs both
against a fixture.

Deliver: the CI run URL, and the integer number of the five FAIL-LOUD `raise SystemExit` gates
that actually executed in that run (expect **5**; anything less means the fixture is too small to
exercise them and the gates still protect nothing).

## H-4 — ZetaBridge maintainer: branch merges, in this order, one PR at a time

1. `agent/genie-winners-mcp-impl`
2. `agent/genie-winners-mcp-break-track`
3. `agent/aacr-genie-winners-framework` — resolve `backend/frameworks/__init__.py` to a **union**
4. `agent/winners-ipd-parallel` — re-resolve the same file, verify both packages import
5. `agent/stc1010-route-policy-ts`

**Do not squash 3 and 4.** The collision must appear in the diff: both branches add
`backend/frameworks/__init__.py`, one at +1 line and one at +6.

Deliver: five PR numbers; for step 4, the final line count of `backend/frameworks/__init__.py`
(expect >= 6, and strictly greater than either branch alone if the union is real); and a paste of
the two successful import statements.

## H-5 — ZetaBridge maintainer: branch hygiene

Delete the 17 branches that are 0 ahead of `main`. Tag then delete `master` — `compare/main...master`
returns **404**, i.e. no merge base, i.e. it is unrelated history and not a branch of this project.
Close `brenusbridge-substrate` (1 ahead / 84 behind).

Deliver: the integer branch count after the operation (expect **25 - 17 - 1 = 7**, plus `main`
already counted, so state your arithmetic) and the annotated tag name for `master`.

## H-6 — ZetaBridge maintainer: S-4 production guard, S-5 LFS

S-4: `backend/federation/zeta_store.py:7-10` asserts the seeded DuckDB "is never touched or
conflated" and nothing enforces it. Move `backend/data/biotech/seed_biotech.py` and the
`backend/legacy_app.py:1396-1400` generator under `demo/`, or add a boot guard that raises when
`ENV=production` and any synthetic seed path is importable. Then the docstring becomes a test.

S-5: migrate the six `zeta/session9|10|11/zeta_{entities,edges}_s*.json` blobs (16.8-20.6 MB each)
and the 2.0 MB PNG to LFS or an object store, manifest + sha256 committed. **Migrate forward; do
not rewrite history** on a repo other agents are branching from.

Deliver: the guard test name and its passing run; the post-migration `.git` pack size in bytes.

---

## H-7 — Counterpart analytical agent: O19

Re-run O10 **stratified by resolution layer**. The v2 run stopped at 12 of 54 eligible deposits
(22% of the frame) with no cost argument given a 27-second O14 runtime, and all 12 carried a named
identifier, so all 97 nominations came from layers 1-2 and **layer 3 drew zero**. Layer 3 is
exactly the mechanism that produced the 12 implausible witnesses and the wrong n on deposit 442.
The rule was faithful to O10's wording and unfaithful to its purpose.

**No 12-deposit cap.** Required: **>= 30 layer-3 nominations**, or report the integer achievable
across all 54 eligible deposits and declare the layer-3 false-positive rate **unmeasurable**.

Deliver: nominations by layer as three integers; layer-3 FP count and Wilson interval; the
deposit list. Note that the v2 result (0/97, Wilson [0, 3.8094]%) contains v1's 0.4509% and
therefore neither confirms nor refutes it.

## H-8 — Counterpart analytical agent: O20

Resolve **176 vs 177** by subject ID. O14 returns FOLFOX-alone n KRAS-mutant = 176 / 160 events /
273 d; the PRIME KRAS resolution returns 177 / 161 / 273 d.

Deliver: the symmetric difference as a list of SUBJIDs (expect exactly 1), the table and column
each side read, and which side is wrong. This is the **third** instance of this defect class after
O3 (514/352) vs O7b (506/344) where the CIs were identical to 3 dp.

## H-9 — Counterpart analytical agent: O21

Execute the witness-table row-by-row diff on the key `caslib + witness_table + witness_column`
across all 84 rows. Until it lands, **neither party cites three-way convergence on 84** — the
current agreement is **placement only**, and it is one rule measured three times after mutual
correction, not three independent confirmations.

Deliver: the integer count of rows agreeing on all three fields; the disagreeing rows in full.
Prior: 6 of the 8 layer-3 rows have a census `n_distinct` that is not a subject count, and A2
(`Multiple_Allianc_2002_202`) already resolved against the Hex side — 6,967 withdrawn in favour of
`casecrse.sas7bdat` / `mask_id` / n=1,708 / layer 1.

## H-10 — Counterpart analytical agent: still open

O8 membership diff (unblocked once the 84-row receipt is regenerated to a durable store) and O11
`mode_a_lower_bounds.json` (reported published: 84 rows, 74 deposits with unopened files, 1,350
files total). Deliver the sha256 of each.

---

## H-11 — Arbiter agent: delete the HR 0.732 test assertion FIRST

The withdrawn pooled anti-EGFR PFS **HR 0.732** is live in 9 files including a scoring engine, a
facts registry, a source-of-truth file, a document generator, and **a test that pins
0.732 / 0.648 / 0.827**. A test asserting a withdrawn value makes it a CI-enforced correctness
criterion. **Delete the assertion. Do not update it to a new number.**

Also: `delivery_verdict_a0_a1_a3.json` holds a claim marked PASS that still asserts
`TRUE_DENOMINATOR = 40`. Regenerate with a new hash or mark stale.

Deliver: the commit sha; the integer count of remaining occurrences of `0.732` across the repo
(expect **0** live, and any survivors must be inside a quoted refutation, which is a distinct
class from a carried claim).

## H-12 — Arbiter agent: manuscript v1 blocking corrections

- **B1** The ovarian arbiter's "follow-up availability" feature is a leakage candidate. Report
  AUROC with the feature removed. If it moves materially, 0.594 is not a model result.
- **B2** AUROC 0.594 alongside AP 0.827 is misleading without stating prevalence. Print it.
- **B3** ClinicalBERT F1 0.110 is a probable instrumentation bug — most likely token-level BIO
  predictions scored against span-level gold — not task difficulty. Re-score span-level before
  publishing it as a finding.
- **B8** `therapy_benefit_metabric_v1` predicts **prognosis, not benefit**: a single-arm cohort
  with no treated-vs-untreated contrast cannot identify benefit. **Rename to
  `therapy_prognosis_metabric_v1`** and propagate under R5.
- Benchmark the breast model (0.719) against the **Nottingham Prognostic Index**. An unbenchmarked
  0.719 on a cohort where NPI is standard is not a result.
- MedSigLIP: fixed-provenance weights are not out-of-distribution, and 0.7532 vs 0.7526 at n=641
  is a null. State it as one.
- The five "journeys" are integration tests. Call them that.
- BriTROC HRD-scar predicts a label computed from its own inputs. Withdraw or reformulate.

## H-13 — Arbiter agent: CDAS slate

Submit **one** proposal: PLCO with the PAR-18-913 pre-diagnostic serum arm, currently buried at
section 2B. The five near-identical lung requests are padding, and three of them are 1970s-80s
chest **radiograph** trials — a modality break against NLST CT that no amount of harmonisation
fixes. IDATA and MACS are also padding. PLCO **ovarian** is a screening cohort, so it is a
case-mix shift rather than external validation; HIP randomised in **1963**; drop both.
`brca_dldccc_2022` at n=75 fails the >= 100-event gate the sibling manuscript itself proposes.
Four cBioPortal response cohorts are free and unblocked **today** — run those before waiting on
any DAC.

## H-14 — Agent 66: manuscript blocking corrections

- **C1** The abstract claims three serial anchors cleared the gate while section 3.5 concedes the
  gate is implemented **laxer than its written policy**. A paper whose thesis is that guardrails
  bind cannot headline a guardrail that did not bind. Either tighten the implementation and re-run,
  or restate the claim.
- **C2** SCLC is a null: P(delta > 0) = 0.654. Defending it on the grounds that it fires zero
  alerts is not a pass. Restate the scoreboard as **4 pass / 9 fail**.
- **C3** The prostate clinical-only baseline (0.484) and the pancreatic baseline (0.234) are both
  **sub-chance**. That is one systematic defect in baseline construction, not two coincidences, and
  it means the +0.192 attributed to PSA is not attributable to PSA until the baseline is fixed.
- Breast at n=28 with 10 events must print `NOT_EVALUABLE`, not a point estimate.
- State the landmark for the serial anchors.
- The stratified fallback is in-distribution only. Say so at the point of use.
- The zero-influence certificate cannot distinguish "correctly disconnected" from "broken". Add a
  positive control that the certificate must fail.
- Calibration slope needs bootstrap CIs.

---

## H-15 — Cross-programme, unassigned: the reuse both other agents are missing

The 84-deposit PDS corpus already carries per-patient RECIST, randomised arms, extended-RAS/BRAF
genotype, serial tumour measurements, and central-read time-to-event.
`Colorec_Amgen_2006_309` **alone** is 935 randomised patients with a full RAS/BRAF panel. A
drug-response ranker can be trained on it today, with no DAC, no imputation, and no synthetic key.

Caveats travel with the data and are not optional: the corpus is colorectal-heavy; never pool
across line of therapy or across differing first-assessment windows; read level is
**endpoint-directional** and must be matched to the target protocol, never chosen.

---

## H-16 — Owner: rotate three burned credentials

| # | credential | exposure | status |
|---|---|---|---|
| 1 | SAS / PDS password | plaintext in a notebook cell | **NOT ROTATED**, flagged 5x |
| 2 | Cloudflare R2 key | a single write-scoped key serves all reads **and** writes | **NOT ROTATED, NOT SPLIT** |
| 3 | GitHub classic PAT | plaintext in the prompt bar and in notebook cells | reported test-only; still needs revoke |

Deliver: three rotation timestamps and, for R2, the two new key IDs proving read and write are
separated.
