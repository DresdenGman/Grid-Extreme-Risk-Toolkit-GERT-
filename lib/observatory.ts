// Static observatory artifacts written by `python -m observatory.run cycle`.
// The site never computes a forecast; it only reads the ledger's published
// JSON, so every number on the page can be traced back to the ledger.

export const OBSERVATORY_REPO_URL = process.env.NEXT_PUBLIC_OBSERVATORY_REPO_URL || 'https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-';

export const OBSERVATORY_BASE = (process.env.NEXT_PUBLIC_OBSERVATORY_URL || '/observatory').replace(/\/$/, '');

export type FanHour = {
  target_time: string;
  official_mw: number;
  gert_q50?: number;
  gert_q90?: number;
  gert_q95?: number;
  gert_q99?: number;
  gert_q999?: number;
  temp_mean_c?: number | null;
  temp_spread_c?: number | null;
};

export type AdequacyHour = {
  target_time: string;
  available_capacity_mw: number;
  load_p50_mw: number;
  load_p99_mw: number;
  margin_p50_mw: number;
  margin_p01_mw: number;
  lolp: number;
  eue_mwh: number;
  p_below_eea_like_2500?: number;
};

export type GateDecision = {
  name: string;
  status: 'pass' | 'fail' | 'undecided';
  /** null until the first hour, or the first complete block, has been scored. */
  estimate: number | null;
  cs_lower: number;
  cs_upper: number;
  band: [number, number];
  n_hours: number;
  n_blocks: number;
  bucket: string;
  note?: string;
};

export type ObservatoryData = {
  status: null | {
    generated_at: string;
    this_cycle?: {
      source_health?: Record<string, {
        status: 'ok' | 'failed';
        failing_since: string | null;
        consecutive_failures: number;
      }>;
    };
    ledger: { records: number; head: string; records_by_kind: Record<string, number> };
    gate_overall: string;
    model: { id: string; trained: boolean; metadata: Record<string, unknown> };
  };
  forecast: null | { issued_at: string; hours: FanHour[] };
  adequacy: null | {
    issued_at: string;
    hours: AdequacyHour[];
    window: Record<string, number | string>;
    assumptions: Record<string, number | string>;
  };
  gates: null | {
    spec_version: string;
    spec_sha256: string;
    results: { issuer: string; model_id: string; overall: string; decisions: GateDecision[] }[];
  };
  leaderboard: null | {
    // Older snapshots compare all entrants at once and have no reference or skill.
    skill_reference?: { issuer: string; model_id: string };
    minimum_paired_hours?: number;
    buckets: Record<string, {
      rank: number | null;
      issuer: string;
      model_id: string;
      common_targets: number;
      mean_quantile_score: number | null;
      top_quantile_coverage: number | null;
      skill_vs_reference?: number | null;
    }[]>;
  };
  bulletin: null | { issued_at: string; level: string; text: string[] };
  hindcast: null | { cases: { case_id: string; title: string; sample?: string; summary?: Record<string, number>; error?: string }[] };
  /** Artifacts that were served but are not valid JSON. A missing file is only null. */
  unreadable: Artifact[];
};

type Artifact = Exclude<keyof ObservatoryData, 'unreadable'>;

const FILES: Record<Artifact, string> = {
  status: 'status.json',
  forecast: 'forecast.json',
  adequacy: 'adequacy.json',
  gates: 'gates.json',
  leaderboard: 'leaderboard.json',
  bulletin: 'bulletin.json',
  hindcast: 'hindcast/index.json',
};

export async function loadObservatory(
  fetchImpl: typeof fetch = fetch,
  base: string = OBSERVATORY_BASE,
): Promise<ObservatoryData> {
  const unreadable: Artifact[] = [];
  const entries = await Promise.all(
    (Object.keys(FILES) as Artifact[]).map(async (key) => {
      let body: string;
      try {
        const response = await fetchImpl(`${base}/${FILES[key]}`, { cache: 'no-store' });
        if (!response.ok) return [key, null] as const;
        body = await response.text();
      } catch {
        return [key, null] as const;
      }
      try {
        return [key, JSON.parse(body)] as const;
      } catch {
        unreadable.push(key);
        return [key, null] as const;
      }
    }),
  );
  return { ...Object.fromEntries(entries), unreadable } as ObservatoryData;
}

export function dataAge(timestamp: string | undefined, now: number): { label: string; stale: boolean } {
  const time = timestamp ? Date.parse(timestamp) : NaN;
  if (!Number.isFinite(time) || !Number.isFinite(now)) return { label: 'age unknown', stale: false };
  const elapsed = Math.max(0, now - time);
  const minutes = Math.floor(elapsed / 60000);
  const hours = Math.floor(minutes / 60);
  const label = minutes < 60 ? `${minutes} min ago` : hours < 48 ? `${hours} h ago` : `${Math.floor(hours / 24)} d ago`;
  return { label, stale: elapsed > 12 * 60 * 60 * 1000 };
}

export type FanRow = {
  label: string;
  official: number;
  median: number | null;
  band90: [number, number] | null;
  band99: [number, number] | null;
  q99: number | null;
};

export function fanRows(hours: FanHour[], timeZone = 'America/Chicago'): FanRow[] {
  const format = new Intl.DateTimeFormat('en-US', { timeZone, weekday: 'short', hour: 'numeric' });
  return hours.map((hour) => {
    const median = hour.gert_q50 ?? null;
    return {
      label: format.format(new Date(hour.target_time)),
      official: hour.official_mw,
      median,
      band90: median !== null && hour.gert_q90 !== undefined ? [median, hour.gert_q90] : null,
      band99: hour.gert_q90 !== undefined && hour.gert_q99 !== undefined ? [hour.gert_q90, hour.gert_q99] : null,
      q99: hour.gert_q99 ?? null,
    };
  });
}

export function tightestHours(hours: AdequacyHour[], count = 5): AdequacyHour[] {
  return [...hours].sort((a, b) => a.margin_p01_mw - b.margin_p01_mw).slice(0, count);
}

export function formatProbability(p: number | null | undefined): string {
  if (p === null || p === undefined || Number.isNaN(p)) return '—';
  if (p < 0.001) return '<0.1%';
  if (p < 0.01) return `${(p * 100).toFixed(1)}%`;
  return `${Math.round(p * 100)}%`;
}

export function gateCounts(decisions: GateDecision[]): Record<GateDecision['status'], number> {
  return decisions.reduce(
    (acc, decision) => ({ ...acc, [decision.status]: acc[decision.status] + 1 }),
    { pass: 0, fail: 0, undecided: 0 } as Record<GateDecision['status'], number>,
  );
}
