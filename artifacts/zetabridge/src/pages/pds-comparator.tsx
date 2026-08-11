/**
 * PDS → BreAK comparator panel.
 *
 * Implements `docs/PDS_BREAK_INTEGRATION_SPEC.md` section 5.
 *
 * The four section-5 requirements are satisfied by the types in `@/lib/pdsApi`, not by
 * the code below being careful:
 *
 *  1. A non-citable stratum arrives as `RefusedStratum`, which has no `s365` field in its
 *     type and none on the object. `<Headline>` only accepts a `CitableStratum`, so the
 *     withdrawn 21.25% / n=80 figure is unrenderable as a benchmark: there is no
 *     expression in this file that could produce it, and adding one would not compile.
 *  2. The contamination band is drawn from `bandIntervalPp()`, which returns two
 *     endpoints. No helper in the client returns a single MSI-adjusted rate.
 *  3. `<SurvivalFigure>` requires a `SurvivalSeries`, whose `read_level` is non-optional.
 *     A figure without a declared read does not typecheck.
 *  4. `<SurvivalFigure>` takes one series, not an array. A PDS-vs-BreAK two-arm figure is
 *     not expressible here. There is also no BreAK data source imported anywhere in this
 *     file, which is the other half of the same guarantee.
 */
import { useEffect, useState } from "react";
import { AlertTriangle, Ban, Loader2, Ruler, ShieldAlert, Sigma } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  bandIntervalPp,
  getContaminationBand,
  getNulls,
  getStrata,
  getStratumBand,
  isCitable,
  PdsBackendUnavailable,
  PDS_API_CONFIGURED,
  PRIMARY_STRATUM_ID,
  type BiasDirection,
  type CitableStratum,
  type ContaminationBand,
  type ReceiptedNull,
  type Stratum,
  type StratumBand,
  type SurvivalSeries,
} from "@/lib/pdsApi";

const pp = (x: number, d = 2) => `${x.toFixed(d)} pp`;
const pct = (x: number, d = 2) => `${(x * 100).toFixed(d)}%`;

/** read_level is a required prop. Section 5: displayed on every survival figure. */
function ReadLevelBadge({ readLevel }: { readLevel: "central" | "investigator" }) {
  return (
    <Badge variant="outline" className="text-[10px] border-primary/40 text-primary" data-testid="read-level-badge">
      read: {readLevel}
    </Badge>
  );
}

/** One series. Never an array — see the file header, requirement 4. */
function SurvivalFigure({ series, band }: { series: SurvivalSeries; band?: StratumBand | null }) {
  const obsPp = series.s365 * 100;
  const ciLoPp = series.ci[0] * 100;
  const ciHiPp = series.ci[1] * 100;
  const q = band?.contamination_band?.bound_upper ?? 0.0582;
  const bandWidth = band?.band_width_pp ?? 0;
  const interval = bandWidth ? bandIntervalPp(obsPp, bandWidth, q) : null;

  const lo = Math.min(ciLoPp, interval?.lowerPp ?? ciLoPp) - 2;
  const hi = Math.max(ciHiPp, interval?.upperPp ?? ciHiPp) + 2;
  const span = Math.max(hi - lo, 1e-9);
  const x = (v: number) => `${((v - lo) / span) * 100}%`;
  const w = (a: number, b: number) => `${((b - a) / span) * 100}%`;

  return (
    <div className="space-y-3" data-testid="survival-figure">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-sm font-medium">{series.label}</span>
        <Badge variant="secondary" className="text-[10px]">n = {series.n}</Badge>
        <ReadLevelBadge readLevel={series.read_level} />
      </div>

      <div className="relative h-16">
        {/* sampling CI — the dominant uncertainty, drawn first and widest */}
        <div
          className="absolute top-3 h-3 rounded bg-sky-500/25 border border-sky-500/50"
          style={{ left: x(ciLoPp), width: w(ciLoPp, ciHiPp) }}
          title={`95% CI ${pp(ciLoPp)} – ${pp(ciHiPp)}`}
        />
        {/* contamination band — an interval, always drawn against the CI, never alone */}
        {interval && (
          <div
            className="absolute top-9 h-3 rounded bg-amber-500/25 border border-amber-500/50"
            style={{ left: x(interval.lowerPp), width: w(interval.lowerPp, interval.upperPp) }}
            title={`contamination band ${pp(interval.lowerPp)} – ${pp(interval.upperPp)}`}
          />
        )}
        {/* point estimate */}
        <div className="absolute top-1 h-7 w-[2px] bg-foreground" style={{ left: x(obsPp) }} />
        <div className="absolute top-0 text-[10px] text-foreground -translate-x-1/2" style={{ left: x(obsPp) }}>
          {obsPp.toFixed(2)}%
        </div>
      </div>

      <div className="flex flex-wrap gap-x-5 gap-y-1 text-[11px] text-muted-foreground">
        <span><span className="inline-block w-2 h-2 mr-1 rounded-sm bg-sky-500/60" />95% CI (log-log) {pp(ciLoPp)} – {pp(ciHiPp)}</span>
        {interval && (
          <span><span className="inline-block w-2 h-2 mr-1 rounded-sm bg-amber-500/60" />contamination band {pp(interval.lowerPp)} – {pp(interval.upperPp)}</span>
        )}
        {band?.ratio_sampling_to_band != null && (
          <span>sampling CI is <span className="text-foreground font-medium">{band.ratio_sampling_to_band.toFixed(2)}x</span> the band</span>
        )}
      </div>
    </div>
  );
}

/** Accepts only a citable stratum. This signature is the enforcement point. */
function Headline({ s, band }: { s: CitableStratum; band?: StratumBand | null }) {
  const series: SurvivalSeries = {
    label: s.stratum_id,
    read_level: s.read_level,
    s365: s.s365,
    ci: [s.s365_ci_low, s.s365_ci_high],
    n: s.n ?? 0,
  };
  return (
    <div className="space-y-4">
      <SurvivalFigure series={series} band={band} />
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
        <Metric label="S(365)" value={pct(s.s365)} />
        <Metric label="events" value={String(s.events)} />
        <Metric label="median PFS" value={s.median_pfs_days == null ? "not reached" : `${s.median_pfs_days} d`} />
        <Metric label="derivation" value={s.derivation === "recomputed_from_ipd" ? "recomputed from IPD" : "spec-declared"} />
      </div>
      <div className="text-[11px] text-muted-foreground space-y-1">
        <div><span className="text-foreground/80">time:</span> {s.time_col_label}</div>
        <div><span className="text-foreground/80">event:</span> {s.event_col_label}</div>
        {s.discrepancy_note && (
          <div className="text-amber-400" data-testid="discrepancy-note">
            <AlertTriangle className="inline w-3 h-3 mr-1" />{s.discrepancy_note}
          </div>
        )}
      </div>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded border border-border/60 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className="text-sm font-medium">{value}</div>
    </div>
  );
}

/** The refusal render. No numbers reach this component; there are none on the object. */
function RefusalCard({ s }: { s: Extract<Stratum, { kind: "refused" }> }) {
  const r = s.refusal;
  return (
    <Card className="border-red-500/30" data-testid={`refusal-${s.stratum_id}`}>
      <CardContent className="p-4 space-y-2">
        <div className="flex items-center gap-2 flex-wrap">
          <Ban className="w-4 h-4 text-red-400 shrink-0" />
          <span className="text-sm font-medium break-all">{s.stratum_id}</span>
          <Badge variant="outline" className="text-[10px] border-red-500/40 text-red-400">
            not citable as a benchmark
          </Badge>
          {r.withdrawn && (
            <Badge variant="outline" className="text-[10px] border-red-500/40 text-red-400">
              withdrawn {r.withdrawn_on} · {r.withdrawn_witnesses} witnesses
            </Badge>
          )}
          {s.n != null && <Badge variant="secondary" className="text-[10px]">n = {s.n}</Badge>}
          <ReadLevelBadge readLevel={s.read_level} />
        </div>

        {r.reason && <p className="text-xs text-muted-foreground leading-relaxed">{r.reason}</p>}
        {r.withdrawn_quantity && (
          <p className="text-[11px] text-muted-foreground leading-relaxed">
            <span className="text-foreground/80 font-medium">Withdrawn quantity:</span> {r.withdrawn_quantity}
          </p>
        )}
        {r.numerator_absent_because && (
          <p className="text-[11px] text-muted-foreground leading-relaxed">
            <span className="text-foreground/80 font-medium">Numerator absent:</span> {r.numerator_absent_because}
          </p>
        )}
        {r.not_recomputable_here && (
          <p className="text-[11px] text-muted-foreground leading-relaxed">
            <span className="text-foreground/80 font-medium">Not recomputable here:</span> {r.not_recomputable_here}
          </p>
        )}

        {s.filter_chain && s.filter_chain.length > 0 && (
          <div className="text-[11px] text-muted-foreground pt-1">
            <span className="text-foreground/80 font-medium">Filter chain:</span>{" "}
            {s.filter_chain.map((f) => `${f.step} → n=${f.n_after}`).join("  ·  ")}
          </div>
        )}

        <div className="text-[10px] text-muted-foreground/80 pt-1">
          Permitted: {r.permitted_uses.join(", ")}. Forbidden: {r.forbidden_uses.join(", ")}.
        </div>
      </CardContent>
    </Card>
  );
}

function BiasRow({ b }: { b: BiasDirection }) {
  return (
    <div className="flex items-start gap-2 text-[11px]">
      <span className={b.flatters_index_arm ? "text-red-400" : "text-sky-400"}>
        {b.flatters_index_arm ? "▼" : "▲"}
      </span>
      <div>
        <span className="text-foreground/90 font-medium">{b.bias}</span>
        {b.magnitude_pp != null && <span className="text-foreground"> {b.magnitude_pp > 0 ? "+" : ""}{b.magnitude_pp} pp</span>}
        <span className="text-muted-foreground"> — {b.direction}</span>
        <div className="text-muted-foreground/80">{b.magnitude_note}</div>
        {b.caveat && <div className="text-amber-400/80">caveat: {b.caveat}</div>}
      </div>
    </div>
  );
}

export default function PdsComparator() {
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [strata, setStrata] = useState<Stratum[]>([]);
  const [governing, setGoverning] = useState<string>("");
  const [primaryBand, setPrimaryBand] = useState<StratumBand | null>(null);
  const [cband, setCband] = useState<(ContaminationBand & Record<string, unknown>) | null>(null);
  const [ratios, setRatios] = useState<Array<{ stratum_id: string; n: number | null; sampling_ci_width_pp: number | null; ratio_sampling_to_band: number | null; may_be_cited_as_a_benchmark: boolean }>>([]);
  const [bias, setBias] = useState<BiasDirection[]>([]);
  const [biasSummary, setBiasSummary] = useState("");
  const [denomHonesty, setDenomHonesty] = useState("");
  const [nulls, setNulls] = useState<ReceiptedNull[]>([]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [s, b, cb, n] = await Promise.all([
          getStrata(),
          getStratumBand(PRIMARY_STRATUM_ID),
          getContaminationBand(),
          getNulls(),
        ]);
        if (!alive) return;
        setStrata(s.strata);
        setGoverning(s.governing_sentence);
        setPrimaryBand(b.band);
        setCband(cb.band);
        setRatios(cb.perStratum);
        setBias(cb.biasDirections);
        setBiasSummary(cb.biasSummary);
        setDenomHonesty(cb.denominatorHonesty);
        setNulls(n.nulls);
      } catch (e) {
        if (!alive) return;
        if (e instanceof PdsBackendUnavailable) setOffline(true);
        else setErr(String(e));
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  const citable = strata.filter(isCitable);
  const refused = strata.filter((s): s is Extract<Stratum, { kind: "refused" }> => !isCitable(s));

  return (
    <div className="p-6 space-y-6 max-w-6xl" data-testid="pds-comparator">
      <div className="space-y-2">
        <h1 className="text-xl font-semibold tracking-tight flex items-center gap-2">
          <Sigma className="w-5 h-5 text-primary" />
          PDS comparator distributions
        </h1>
        {governing && (
          <p className="text-xs text-amber-400/90 leading-relaxed border-l-2 border-amber-500/50 pl-3" data-testid="governing-sentence">
            {governing}
          </p>
        )}
      </div>

      {loading && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="w-4 h-4 animate-spin" /> loading comparator registry…
        </div>
      )}

      {offline && (
        <Card className="border-amber-500/40">
          <CardContent className="p-4 text-sm space-y-1">
            <div className="flex items-center gap-2 font-medium">
              <ShieldAlert className="w-4 h-4 text-amber-400" /> Comparator API unreachable
            </div>
            <p className="text-xs text-muted-foreground leading-relaxed">
              This surface has no baked fallback. A cached comparator is a number that survives its own
              withdrawal, so nothing is rendered from memory here.
              {!PDS_API_CONFIGURED && " VITE_API_BASE is not configured for this build."}
            </p>
          </CardContent>
        </Card>
      )}

      {err && (
        <Card className="border-red-500/40">
          <CardContent className="p-4 text-xs text-red-400">{err}</CardContent>
        </Card>
      )}

      {citable.map((s) => (
        <Card key={s.stratum_id} data-testid={`citable-${s.stratum_id}`}>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium break-all">{s.stratum_id}</CardTitle>
          </CardHeader>
          <CardContent>
            <Headline s={s} band={s.stratum_id === PRIMARY_STRATUM_ID ? primaryBand : null} />
          </CardContent>
        </Card>
      ))}

      {refused.length > 0 && (
        <div className="space-y-3">
          <h2 className="text-sm font-semibold flex items-center gap-2">
            <Ban className="w-4 h-4 text-red-400" /> Refused as benchmarks ({refused.length})
          </h2>
          {refused.map((s) => (
            <RefusalCard key={s.stratum_id} s={s} />
          ))}
        </div>
      )}

      {cband && (
        <Card data-testid="contamination-band">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium flex items-center gap-2">
              <Ruler className="w-4 h-4 text-amber-400" /> Residual MSI-H contamination — band, not adjustment
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <Metric label="bound (Wilson upper)" value={pct(cband.bound_upper)} />
              <Metric label="bound lower" value={pct(cband.bound_lower)} />
              <Metric label="point estimate (not a bound)" value={pct(cband.point_estimate)} />
              <Metric label="band width" value={pp(cband.band_width_pp_at_bound, 4)} />
            </div>
            <p className="text-[11px] text-muted-foreground leading-relaxed">
              {cband.numerator}/{cband.denominator} · {cband.citation} · {cband.pooled_trials.join(", ")} ·{" "}
              {cband.citation_defect_corrected}
            </p>
            <p className="text-[11px] text-amber-400/90 leading-relaxed">{cband.point_estimate_is_not_a_bound}</p>

            <div className="space-y-1">
              <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
                band vs each stratum&apos;s own sampling CI
              </div>
              {ratios.map((r) => (
                <div key={r.stratum_id} className="flex items-center justify-between gap-3 text-[11px] border-b border-border/40 py-1">
                  <span className="break-all">{r.stratum_id}</span>
                  <span className="shrink-0 text-muted-foreground">
                    n={r.n ?? "—"} ·{" "}
                    {r.sampling_ci_width_pp == null ? "no interval" : `CI ${pp(r.sampling_ci_width_pp)}`} ·{" "}
                    {r.ratio_sampling_to_band == null ? "—" : `${r.ratio_sampling_to_band.toFixed(2)}x band`}
                    {!r.may_be_cited_as_a_benchmark && <span className="text-red-400"> · not citable</span>}
                  </span>
                </div>
              ))}
            </div>

            {denomHonesty && <p className="text-[11px] text-foreground/90 leading-relaxed">{denomHonesty}</p>}

            <div className="space-y-2 pt-1">
              <div className="text-[10px] uppercase tracking-wide text-muted-foreground">direction of bias</div>
              {bias.map((b) => (
                <BiasRow key={b.bias} b={b} />
              ))}
              {biasSummary && <p className="text-[11px] text-amber-400/90 leading-relaxed">{biasSummary}</p>}
            </div>
          </CardContent>
        </Card>
      )}

      {nulls.length > 0 && (
        <Card data-testid="receipted-nulls">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium">Receipted nulls ({nulls.length})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {nulls.map((n) => (
              <div key={n.field} className="border-b border-border/40 pb-2 last:border-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-xs font-medium">{n.field}</span>
                  <Badge variant="outline" className="text-[10px]">{n.reason_code}</Badge>
                  <Badge variant="outline" className="text-[10px] border-red-500/40 text-red-400">
                    no estimate · no imputation · no proxy
                  </Badge>
                </div>
                <div className="text-[11px] text-muted-foreground pt-1">
                  searched: {Object.entries(n.search).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(" · ")}
                </div>
                <p className="text-[11px] text-muted-foreground leading-relaxed pt-1">{n.consequence}</p>
                {n.does_not_establish && (
                  <p className="text-[11px] text-amber-400/80 leading-relaxed pt-1">
                    does not establish: {n.does_not_establish}
                  </p>
                )}
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
