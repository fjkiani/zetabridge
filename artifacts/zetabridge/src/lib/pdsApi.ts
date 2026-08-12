/**
 * PDS → BreAK external-control client.
 *
 * Implements the front-end half of `docs/PDS_BREAK_INTEGRATION_SPEC.md` section 5.
 *
 * The spec requires the panel to refuse to render a non-citable stratum as a headline
 * number "by construction, not by a reviewer noticing". A `if (!citable) return null`
 * inside a component is not construction — it is a convention that the next component
 * has to remember. So the refusal is moved into the type system and into the shape of
 * the runtime object, here, once:
 *
 *   - `normaliseStratum()` returns a **discriminated union**. The `refused` variant has
 *     no `s365`, no `events`, no `median_pfs_days` and no CI fields *in its type*, so
 *     `stratum.s365` on a refused row is a compile error, not a runtime check.
 *   - It also **deletes those fields from the object**. A caller who escapes the type
 *     system with `as any` gets `undefined`, not a withdrawn number. Both layers, because
 *     a type-only guarantee disappears the moment somebody writes `any`.
 *
 * The three other section-5 requirements are enforced the same way:
 *
 *   - The contamination band is exposed only as `{ lowerPp, upperPp }`. There is no
 *     exported function anywhere in this module that returns a single MSI-adjusted rate,
 *     so a component cannot render one by calling the wrong helper.
 *   - `read_level` is non-optional on `SurvivalSeries`, so a survival figure that omits
 *     it does not typecheck.
 *   - `SurvivalSeries` is passed to figures singly, never as an array, so a two-arm
 *     PDS-vs-BreAK figure is not expressible with these types.
 *
 * There is deliberately **no snapshot fallback** on this surface, unlike `signalsApi.ts`.
 * A baked comparator number is a number that survives its own withdrawal: the withdrawal
 * lands in the backend registry and the stale copy keeps rendering. When the backend is
 * unreachable this module surfaces the outage. It does not substitute a remembered value.
 */

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") ?? "";
const API_KEY = (import.meta.env.VITE_ZETA_API_KEY as string | undefined) ?? "";

export const PDS_API_CONFIGURED = Boolean(API_BASE);

// ---------------------------------------------------------------------------
// mandatory section 3.2 flags — present at the top level of every response
// ---------------------------------------------------------------------------
export type ReadLevel = "central" | "investigator";

export interface MandatoryFlags {
  msi_matched: false;
  population_unselected_for_defining_variable: boolean;
  landmark_selected: boolean;
  read_level: ReadLevel;
  is_control_arm: false;
  dosed_patients_in_index_trial: 0;
}

/** `msi_matched: false` and `is_control_arm: false` are literal types, not `boolean`.
 *  A payload that flips either one fails to typecheck at the call site. */
export const MANDATORY_FLAG_KEYS = [
  "msi_matched",
  "population_unselected_for_defining_variable",
  "landmark_selected",
  "read_level",
  "is_control_arm",
  "dosed_patients_in_index_trial",
] as const;

export interface Refusal {
  may_be_cited_as_a_benchmark: false;
  renderable_as_headline: false;
  reason: string | null;
  http_status_rationale: string;
  permitted_uses: string[];
  forbidden_uses: string[];
  withdrawn?: boolean;
  withdrawn_on?: string | null;
  withdrawn_witnesses?: number | null;
  withdrawn_quantity?: string | null;
  numerator_deliberately_absent?: boolean;
  numerator_absent_because?: string;
  not_recomputable_here?: string;
  not_recomputable_policy?: string;
}

export interface FilterStep {
  step: string;
  n_after: number;
}

interface StratumCommon {
  stratum_id: string;
  n: number | null;
  read_level: ReadLevel;
  landmark_selected: boolean;
  derivation: "recomputed_from_ipd" | "spec_declared";
  time_col_label: string;
  event_col_label: string;
  discrepancy_note: string | null;
  filter_chain?: FilterStep[];
}

/** Citable: carries numbers, and may be rendered as a headline. */
export interface CitableStratum extends StratumCommon {
  kind: "citable";
  may_be_cited_as_a_benchmark: true;
  events: number;
  median_pfs_days: number | null;
  s365: number;
  s365_ci_low: number;
  s365_ci_high: number;
}

/** Refused: carries a reason. It does not carry numbers — not in the type, and not in
 *  the object. This is the load-bearing declaration in this file. */
export interface RefusedStratum extends StratumCommon {
  kind: "refused";
  may_be_cited_as_a_benchmark: false;
  refusal: Refusal;
}

export type Stratum = CitableStratum | RefusedStratum;

export function isCitable(s: Stratum): s is CitableStratum {
  return s.kind === "citable";
}

/** Fields stripped from a refused row at runtime. Belt and braces with the union type:
 *  the type stops honest code, this stops `as any`. */
const NUMERIC_FIELDS = [
  "s365",
  "s365_ci_low",
  "s365_ci_high",
  "events",
  "median_pfs_days",
] as const;

export function normaliseStratum(raw: any, refusal?: Refusal | null): Stratum {
  const common: StratumCommon = {
    stratum_id: String(raw.stratum_id),
    n: raw.n ?? null,
    read_level: (raw.read_level ?? "central") as ReadLevel,
    landmark_selected: Boolean(raw.landmark_selected),
    derivation: raw.derivation,
    time_col_label: raw.time_col_label,
    event_col_label: raw.event_col_label,
    discrepancy_note: raw.discrepancy_note ?? null,
    filter_chain: raw.filter_chain ?? undefined,
  };

  if (raw.may_be_cited_as_a_benchmark === true) {
    return {
      ...common,
      kind: "citable",
      may_be_cited_as_a_benchmark: true,
      events: Number(raw.events),
      median_pfs_days: raw.median_pfs_days ?? null,
      s365: Number(raw.s365),
      s365_ci_low: Number(raw.s365_ci_low),
      s365_ci_high: Number(raw.s365_ci_high),
    };
  }

  // Not citable — and not `false ?? undefined`. A row that failed to declare citability
  // is treated as refused *and* reported as a contract violation, because a silently
  // defaulted flag is how an undeclared number gets rendered.
  const declared = raw.may_be_cited_as_a_benchmark === false;
  const row: any = { ...common, kind: "refused", may_be_cited_as_a_benchmark: false };
  for (const f of NUMERIC_FIELDS) delete row[f];
  row.refusal = refusal ?? {
    may_be_cited_as_a_benchmark: false,
    renderable_as_headline: false,
    reason: declared
      ? "non-citable stratum"
      : "row did not declare may_be_cited_as_a_benchmark; treated as refused",
    http_status_rationale:
      "200, not 404 — a 404 invites the consumer to recompute the number from raw data",
    permitted_uses: ["displaying the refusal reason", "displaying the filter chain"],
    forbidden_uses: ["a headline number", "a benchmark against BreAK", "an effect estimate"],
  };
  return row as RefusedStratum;
}

// ---------------------------------------------------------------------------
// contamination band — an interval, and only an interval
// ---------------------------------------------------------------------------
export interface ContaminationBand {
  citation: string;
  doi: string;
  pooled_trials: string[];
  numerator: number;
  denominator: number;
  /** 0.0500. A point estimate. Never render this as a bound. */
  point_estimate: number;
  bound_lower: number;
  /** 0.0582 — the Wilson upper limit, the only quantity that may be called a bound. */
  bound_upper: number;
  band_width_pp_at_bound: number;
  method: string;
  rate_independent: boolean;
  endpoint_independent: boolean;
  citation_defect_corrected: string;
  point_estimate_is_not_a_bound: string;
}

/** The band as a renderable interval in percentage points around an observed rate.
 *
 *  Returns two endpoints. There is no sibling function returning one number, and adding
 *  one would be the defect: an adjusted rate implies the contaminating stratum's rate is
 *  known, and it is not identified — only the width of the interval it induces is. */
export function bandIntervalPp(
  observedPp: number,
  bandWidthPp: number,
  q: number,
): { lowerPp: number; upperPp: number; widthPp: number } {
  const s = observedPp / 100;
  const lower = ((s - q) / (1 - q)) * 100;
  const upper = (s / (1 - q)) * 100;
  return { lowerPp: lower, upperPp: upper, widthPp: bandWidthPp };
}

export interface BiasDirection {
  bias: string;
  magnitude_pp: number | null;
  magnitude_note: string;
  direction: string;
  mechanism?: string;
  flatters_index_arm: boolean;
  caveat?: string;
}

export interface StratumBand {
  band_width_pp: number;
  sampling_ci_width_pp: number | null;
  ratio_sampling_to_band: number | null;
  which_dominates?: "sampling" | "contamination";
  sampling_ci?: { low: number; high: number; method: string };
  contamination_band: ContaminationBand & Record<string, unknown>;
  bias_directions: BiasDirection[];
  bias_summary: string;
  denominator_honesty: string;
  identification_interval?: Record<string, any>;
  unavailable_because?: string;
}

export interface ReceiptedNull {
  field: string;
  corpus: string;
  reason_code: string;
  search: Record<string, unknown>;
  admits_estimate: false;
  admits_imputation: false;
  admits_proxy: false;
  consequence: string;
  does_not_establish?: string;
  corroboration?: Record<string, unknown>;
}

/** A single survival series. `read_level` is required, so a figure cannot be rendered
 *  without declaring which read produced it. Figures take one of these — not an array —
 *  so a PDS-vs-BreAK two-arm figure is not expressible. */
export interface SurvivalSeries {
  label: string;
  read_level: ReadLevel;
  s365: number;
  ci: [number, number];
  n: number;
}

// ---------------------------------------------------------------------------
// fetch
// ---------------------------------------------------------------------------
export class PdsBackendUnavailable extends Error {}

async function pdsFetch(path: string): Promise<any> {
  if (!API_BASE) {
    throw new PdsBackendUnavailable(
      "No VITE_API_BASE configured. Comparator values are served live or not at all — " +
        "there is no baked fallback for this surface.",
    );
  }
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      headers: API_KEY ? { "X-Zeta-Api-Key": API_KEY } : {},
    });
  } catch (e) {
    throw new PdsBackendUnavailable(String(e));
  }
  if (res.status >= 500) throw new PdsBackendUnavailable(`Backend ${res.status}`);
  if (!res.ok) throw new Error(`${res.status}: ${(await res.text().catch(() => "")) || res.statusText}`);
  return res.json();
}

/** Fail closed if the backend ever drops a mandatory flag. Not a warning — the flags are
 *  the contract, and a payload without them is not a payload this UI knows how to label. */
function assertFlags(p: any, path: string): MandatoryFlags {
  const missing = MANDATORY_FLAG_KEYS.filter((k) => !(k in p));
  if (missing.length) {
    throw new Error(`${path}: response is missing mandatory flag(s): ${missing.join(", ")}`);
  }
  if (p.msi_matched !== false || p.is_control_arm !== false || p.dosed_patients_in_index_trial !== 0) {
    throw new Error(
      `${path}: mandatory flags carry impossible values ` +
        `(msi_matched=${p.msi_matched}, is_control_arm=${p.is_control_arm}, ` +
        `dosed=${p.dosed_patients_in_index_trial})`,
    );
  }
  return p as MandatoryFlags;
}

export interface StrataResult {
  flags: MandatoryFlags;
  strata: Stratum[];
  citable: number;
  nonCitable: number;
  governing_sentence: string;
  index_trial: Record<string, unknown>;
}

export async function getStrata(): Promise<StrataResult> {
  const raw = await pdsFetch("/api/signals/pds/strata");
  const flags = assertFlags(raw, "/pds/strata");
  const refusals: Record<string, Refusal> = raw.refusals ?? {};
  const strata = (raw.strata ?? []).map((s: any) => normaliseStratum(s, refusals[s.stratum_id]));
  return {
    flags,
    strata,
    citable: raw.citable ?? strata.filter(isCitable).length,
    nonCitable: raw.non_citable ?? strata.filter((s: Stratum) => !isCitable(s)).length,
    governing_sentence: raw.governing_sentence,
    index_trial: raw.index_trial,
  };
}

export async function getStratum(id: string): Promise<{ flags: MandatoryFlags; stratum: Stratum }> {
  const raw = await pdsFetch(`/api/signals/pds/strata/${encodeURIComponent(id)}`);
  const flags = assertFlags(raw, `/pds/strata/${id}`);
  return { flags, stratum: normaliseStratum(raw.stratum, raw.refusal) };
}

export async function getStratumBand(id: string): Promise<{ flags: MandatoryFlags; band: StratumBand }> {
  const raw = await pdsFetch(`/api/signals/pds/strata/${encodeURIComponent(id)}/band`);
  const flags = assertFlags(raw, `/pds/strata/${id}/band`);
  return { flags, band: raw.band as StratumBand };
}

export async function getContaminationBand(): Promise<{
  flags: MandatoryFlags;
  band: ContaminationBand & Record<string, unknown>;
  perStratum: Array<{
    stratum_id: string;
    n: number | null;
    sampling_ci_width_pp: number | null;
    ratio_sampling_to_band: number | null;
    may_be_cited_as_a_benchmark: boolean;
  }>;
  biasDirections: BiasDirection[];
  biasSummary: string;
  denominatorHonesty: string;
}> {
  const raw = await pdsFetch("/api/signals/pds/contamination_band");
  const flags = assertFlags(raw, "/pds/contamination_band");
  return {
    flags,
    band: raw.contamination_band,
    perStratum: raw.per_stratum_ratios ?? [],
    biasDirections: raw.bias_directions ?? [],
    biasSummary: raw.bias_summary,
    denominatorHonesty: raw.denominator_honesty,
  };
}

export async function getNulls(): Promise<{ flags: MandatoryFlags; nulls: ReceiptedNull[]; summary: string }> {
  const raw = await pdsFetch("/api/signals/pds/nulls");
  const flags = assertFlags(raw, "/pds/nulls");
  return { flags, nulls: raw.nulls ?? [], summary: raw.summary };
}

export const PRIMARY_STRATUM_ID = "PRIME_309_KRASMUT_FOLFOX_RANDOMISED";
export const WITHDRAWN_ETS_STRATUM_ID = "PRIME_309_R1_INDEPENDENT_EVALUABLE_KRASMUT_ETS30_D56";
