# MSI is absent from this corpus — a receipted two-corpus null

**Status:** published finding, not a gap in the build.
**Raised by:** `AUDIT_2026-08_HEX.md` S-1.
**Applies to:** `datasets/genie_r20/crc_tmb_matrix.{csv,parquet}` (formerly
`crc_tmb_msi_matrix.*`, renamed under S-1) and to every downstream consumer of PDS-derived
comparator strata in `backend/pds_break/`.

---

## 1. What was renamed and why

The artifact was called `crc_tmb_msi_matrix.csv` (10,560,560 B) with a `.parquet` twin
(964,087 B). Its own builder, `scripts/s14/build_genie_r20_crc_tmb_msi_matrix.py`, sets:

```python
mat["MSI_STATUS"] = pd.NA
mat["MSI_AVAILABLE"] = False
```

The code was honest; the filename was not. A filename is the part of an artifact that
survives being copied into a slide, an import statement, or another agent's `load()` call.
An identifier that asserts a variable its contents refute is the same defect class as a
test pinning a withdrawn constant.

Measured on the shipped artifact before the rename:

| quantity | value |
|---|---|
| rows | 24,109 |
| distinct `SAMPLE_ID` | 24,109 |
| distinct `PATIENT_ID` | 22,782 |
| `MSI_STATUS` non-null | **0** |
| `MSI_STATUS` null fraction | **1.000000** |
| `MSI_AVAILABLE == True` | **0** |
| `tmb` non-null | 24,109 (100%) |
| `IS_GUARDANT_PTMB == True` | 0 |
| sha256 (csv) | `61fed244a497a7ad0fe5be91f2879a8f04a6eaec0f57938f5082e8ef02fb95b6` |
| sha256 (parquet) | `308f4325a59a102e307a66e9213b59593c869c1d139ef65564d4509256f03121` |

Those two hashes are byte-identical to the ones recorded in `crc_tmb_msi_qc_receipt.json`,
so the file that shipped is the file the receipt describes. Only the name changed.

**The file was not deleted.** The TMB content is real and is gated by five FAIL-LOUD join
checks (case-list integrity, cancer-type purity, sample⨝TMB row-count parity, patient-join
completeness, and a `tmb_bin` vs `tmb × 1e6` consistency check). The `MSI_*` columns were
also kept: an in-band declared null is the honest form, and it is now the *only* place the
word MSI appears in the artifact.

**Tombstones.** `crc_tmb_msi_matrix.csv` and `crc_tmb_msi_matrix.parquet` still exist at the
old paths as a single header line and zero rows. This is deliberate. A stale reader gets

```
KeyError: 'MSI_STATUS'
```

on a DataFrame whose one column is literally named
`RENAMED__crc_tmb_msi_matrix_IS_NOW_crc_tmb_matrix__MSI_WAS_NEVER_POPULATED_IN_THIS_FILE__see_MSI_ABSENT.md`.
A `FileNotFoundError` would have been quieter and more dangerous — it invites the caller to
"repair" the situation by regenerating or re-downloading something.

---

## 2. The null is corroborated by a second, independent corpus

Two corpora, two methods, one answer. This is why it is published as a finding rather than
left as two separate silent absences.

### Corpus A — AACR GENIE 20.0-public (this artifact)

MSI/MMR is **not present in the R20-public clinical tables**. The builder scans
`data_clinical_sample` and `data_clinical_patient` for any column matching `MSI`, `MMR`,
`MS_STATUS`, or `INSTAB` and finds none, so `MSI_AVAILABLE` is `False` **structurally** —
it is not a high missingness rate, it is the absence of a field.

This distinction matters for the statistics. A null caused by a missing column has no
denominator, so it admits no prevalence estimate, no imputation model, and no bound. There
is nothing to be 95% confident about. Any method that would return a number here — MICE, a
mutation-density proxy, a learned bridge — is manufacturing the variable, not recovering it.

### Corpus B — SAS Project Data Sphere, 94 deposits

An independent sweep of the SAS PDS corpus reached the identical conclusion:

| quantity | value |
|---|---|
| deposits swept | 94 |
| columns enumerated | 45,949 |
| character columns | 27,872 |
| distinct values enumerated | 614,738 |
| high-cardinality `WHERE` probes | 750 + 2,334 |
| columns left unscanned | **0** |
| raw value hits on MSI/MMR vocabulary | 53 |
| hits surviving adjudication | **0** |

A column-name scanner alone would have been insufficient and would have produced a false
negative for a different reason: PDS genotype tables use a wide paired-column layout
(`BMMTNM<k>` = analyte name, `BMMTR<k>` = result), so gene and marker identity lives in row
*values*, not in column headers. The sweep therefore enumerated values, not just names, and
the 53 raw hits were adjudicated individually to zero.

---

## 3. What this null does and does not establish

**It establishes:** MSI/MMR status is not recoverable from the deposited data in either
corpus, by any method that does not invent it.

**It does not establish that MMR was never measured.** Both trials predate routine MMR
reporting in this setting; the finding is about what was *deposited*, not about what was
*assayed in clinic*. Reporting it the other way round would overstate it.

**Consequences that are enforced in code, not documented:**

1. `msi_matched` is `false` at the top level of every `/api/signals/pds/*` response, and no
   code path may set it true. See `backend/pds_break/service.py` and acceptance test 2.
2. No imputation of MSI from mutation density, TMB, sidedness, or BRAF. The rejected
   attempts to date include MICE, BRAF inference, a learned RF/XGB bridge
   (**AUC 0.5329 vs a null of 0.4991, p = 0.134** — indistinguishable from chance), a
   TMB/mutation-density proxy, and this repository's own Immunoscore-from-TMB proxy, which
   is S-2 of the same audit and is now deleted.
3. **No propensity-score matching to "fix" MSI.** The mismatch between an MSS/pMMR-selected
   index population and an MMR-unselected comparator is a *population-definition* mismatch,
   not a covariate imbalance. PSM corrects the second and cannot touch the first: matching
   on sidedness, BRAF, or any other correlate reweights a sample that never contained the
   defining variable. In a single-arm, zero-dosed setting a PS-matched arm additionally
   emits an object that reads as a treatment comparison and cannot be one.
4. The residual-contamination consequence is carried as an explicit interval, not a point
   adjustment — see `pds_break.contamination_band` and `/api/signals/pds/contamination_band`.

---

## 4. The only legitimate route to the variable

A Data Access Committee request, already filed: `dac_requests/msi_mss_scrna_egas50000000830.md`
(EGA `EGAS50000000830`). Tracking: `dac_requests/tracking.csv`.

Until that returns, MSI is null with a reason code. It is not estimated, not proxied, and not
matched around.
