'use client';

import { useEffect, useState } from 'react';
import { Area, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ArrowUpRight, Hash, Radio, Scale, Swords, TimerReset } from 'lucide-react';
import {
  dataAge,
  fanRows,
  formatProbability,
  gateCounts,
  loadObservatory,
  OBSERVATORY_BASE,
  OBSERVATORY_REPO_URL,
  tightestHours,
  type FanHour,
  type ObservatoryData,
} from '@/lib/observatory';
const ARENA_URL = `${OBSERVATORY_REPO_URL}/tree/main/arena`;

function when(iso?: string) {
  if (!iso || !Number.isFinite(Date.parse(iso))) return '—';
  return new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', dateStyle: 'medium', timeStyle: 'short' }).format(new Date(iso));
}

const mw = (value: number | null | undefined) => (value === null || value === undefined ? '—' : `${Math.round(value).toLocaleString('en-US')} MW`);

const centralTime = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/Chicago', month: 'short', day: 'numeric', year: 'numeric',
  hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
});
function hourEnding(iso: string) {
  const time = Date.parse(iso);
  return Number.isFinite(time) ? centralTime.format(time) : '—';
}

const sourceNames: Record<string, string> = {
  official: 'ERCOT load forecast',
  actual: 'ERCOT actual load',
  adequacy: 'ERCOT system adequacy',
  wind: 'ERCOT wind',
  solar: 'ERCOT solar',
  weather: 'Open-Meteo ensemble',
};

function SourceHealth({ status }: { status: NonNullable<ObservatoryData['status']> }) {
  const sources = status.this_cycle?.source_health;
  if (!sources || !Object.keys(sources).length) {
    return <p className="mt-4 text-sm text-[#514e48]">This cycle did not report source health.</p>;
  }
  return (
    <section aria-labelledby="sources-heading" className="mt-5">
      <h2 id="sources-heading" className="technical-label text-[#514e48]">Source health at last cycle</h2>
      <dl className="mt-2 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
        {Object.entries(sources).map(([name, source]) => (
          <div key={name} className="border-t border-black/20 py-2">
            <dt className="font-semibold">{sourceNames[name] ?? name}</dt>
            {source.status === 'ok' ? (
              <dd className="text-[#2f6b4f]">OK</dd>
            ) : (
              <dd className="text-[#a83400]">
                Failed for {source.consecutive_failures} {source.consecutive_failures === 1 ? 'cycle' : 'cycles'}
                {source.failing_since && <> since <time dateTime={source.failing_since}>{hourEnding(source.failing_since)}</time></>}
              </dd>
            )}
          </div>
        ))}
      </dl>
      {sources.official?.status === 'failed' && (
        <p className="mt-2 border border-amber-700 bg-amber-50 p-3 text-sm">
          No new ERCOT load forecast arrived. Any forecast or bulletin below is from an earlier cycle.
        </p>
      )}
    </section>
  );
}

const forecastColumns = [
  ['official_mw', 'ERCOT official'],
  ['gert_q50', 'P50'],
  ['gert_q90', 'P90'],
  ['gert_q95', 'P95'],
  ['gert_q99', 'P99'],
  ['gert_q999', 'P99.9'],
] as const;
// Keep the published precision in the table, including fractional official MW.
const forecastNumber = new Intl.NumberFormat('en-US', { maximumFractionDigits: 20 });

function HourlyForecasts({ hours }: { hours: FanHour[] }) {
  return (
    <details className="mt-4 border border-black/20 bg-[#f7f6f2] p-4">
      <summary className="cursor-pointer text-sm font-semibold">View hourly forecasts</summary>
      <div className="mt-3 max-h-96 overflow-auto" tabIndex={0} role="region" aria-label="Hourly forecasts">
        <table className="w-full text-right text-xs">
          <caption className="pb-2 text-left">Hourly load forecasts in MW</caption>
          <thead className="sticky top-0 z-10 bg-[#eee6cf]">
            <tr>
              <th scope="col" className="sticky left-0 bg-[#eee6cf] p-2 text-left">Hour ending, US Central</th>
              {forecastColumns.map(([key, label]) => <th key={key} scope="col" className="p-2">{label}</th>)}
            </tr>
          </thead>
          <tbody className="font-mono">
            {hours.map((hour) => (
              <tr key={hour.target_time} className="border-t border-black/10">
                <th scope="row" className="sticky left-0 min-w-28 bg-[#f7f6f2] p-2 text-left font-normal">
                  <time dateTime={hour.target_time}>{hourEnding(hour.target_time)}</time>
                </th>
                {forecastColumns.map(([key]) => (
                  <td key={key} className="p-2">{hour[key] == null ? 'Unavailable' : forecastNumber.format(hour[key])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

const arenaPercent = new Intl.NumberFormat('en-US', { style: 'percent', maximumFractionDigits: 2 });

function ArenaLeaderboard({ leaderboard }: { leaderboard: ObservatoryData['leaderboard'] }) {
  if (!leaderboard) {
    return <p className="mt-3 text-sm text-[#6d6b66]">Leaderboard data is unavailable.</p>;
  }
  const board = leaderboard.buckets['24-48h'] ?? [];
  const reference = leaderboard.skill_reference;
  const minimum = leaderboard.minimum_paired_hours ?? 24;
  return (
    <>
      {board.length > 0 && !reference ? (
        <p className="mt-3 text-sm text-[#514e48]">These earlier results compare hours shared by all ranked entries.</p>
      ) : (
        <p className="mt-3 max-w-3xl text-sm leading-6 text-[#514e48]">
          Each entry needs at least {minimum} paired hours with the reference
          {reference && <> <code className="[overflow-wrap:anywhere]">{reference.issuer}/{reference.model_id}</code></>}.{' '}
          <strong>Hours can differ across rows.</strong> Higher skill ranks first. A skill of 10% means 10% less
          mean pinball loss than the reference on that entry’s own hours. If the reference loss is zero, skill
          and rank are undefined.
        </p>
      )}
      {board.length ? (
        <div className="@container mt-4 overflow-x-auto" tabIndex={0} role="region" aria-label="Arena results">
          <p className="mb-1 text-xs text-[#514e48] @min-[34rem]:hidden">Scroll across for {reference && 'skill, '}loss and coverage.</p>
          <table className="w-full min-w-[34rem] table-fixed text-left text-xs [overflow-wrap:anywhere] [&_td]:pr-2 [&_th]:pr-2">
            <caption className="sr-only">Forecast entries at 24–48 hours lead</caption>
            <thead className="technical-label text-[#6d6b66]">
              <tr>
                <th scope="col" className="w-[15%] py-2">Rank</th>
                <th scope="col" className="w-1/4">Issuer / model</th>
                <th scope="col" className="w-[12%]">{reference ? 'Paired hours' : 'Common hours'}</th>
                {reference && <th scope="col">Skill</th>}
                <th scope="col">Mean loss</th>
                <th scope="col">P99 coverage</th>
              </tr>
            </thead>
            <tbody className="font-mono">
              {board.map((entry) => (
                <tr key={`${entry.issuer}/${entry.model_id}`} className="border-t border-black/10">
                  <td className="py-2">{entry.rank ?? (entry.common_targets < minimum ? 'Not ranked yet' : '—')}</td>
                  <th scope="row" className="py-2 font-normal">
                    <span className="block text-[#514e48]">{entry.issuer}</span>{' '}{entry.model_id}
                  </th>
                  <td>{entry.common_targets}</td>
                  {reference && <td>{entry.skill_vs_reference == null ? '—' : arenaPercent.format(entry.skill_vs_reference)}</td>}
                  <td>{entry.mean_quantile_score ?? '—'}</td>
                  <td>{entry.top_quantile_coverage == null ? '—' : arenaPercent.format(entry.top_quantile_coverage)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="mt-3 text-sm text-[#6d6b66]">No scored entries yet for this lead time.</p>
      )}
    </>
  );
}

export default function ObservatoryPage() {
  const [data, setData] = useState<ObservatoryData | null>(null);

  useEffect(() => {
    let alive = true;
    loadObservatory().then((result) => alive && setData(result));
    return () => {
      alive = false;
    };
  }, []);

  if (!data) {
    return <div className="max-w-5xl py-10 technical-label text-[#6d6b66]">Reading the ledger…</div>;
  }

  const { status, forecast, adequacy, gates, leaderboard, bulletin, hindcast, unreadable } = data;
  const age = dataAge(status?.generated_at, Date.now());
  const hours = forecast?.hours ?? [];
  const rows = fanRows(hours);
  const dailyTicks = rows.filter((_, index) => index % 24 === 0).map((row) => row.label);
  const peak = hours.length ? hours.reduce((highest, hour) =>
    hour.official_mw > highest.official_mw ? hour : highest) : null;
  const gert = gates?.results.find((result) => result.issuer === 'gert');
  const counts = gert ? gateCounts(gert.decisions) : null;

  return (
    <div className="max-w-6xl space-y-10 pb-16">
      <header className="border-b border-black/20 pb-8">
        <span className="technical-label text-[#a83400]">Observatory / prospective ledger</span>
        <h1 className="display-serif mt-4 text-[clamp(2.8rem,6.5vw,5.6rem)] leading-[0.95] tracking-[-0.05em]">
          Written down first.
          <br />
          Scored in public.
        </h1>
        <p className="mt-6 max-w-3xl text-base leading-7 text-[#514e48]">
          Every forecast below was hash-chained into a public ledger before its hour arrived. ERCOT says what is most likely; GERT
          says how far it could plausibly be exceeded, and what that means for the reserve margin. Calibration is judged
          continuously by confidence sequences, not by one frozen window.
        </p>
        {status ? (
          <dl className="mt-6 grid gap-3 text-xs sm:grid-cols-4">
            <div className="border border-black/25 p-3">
              <dt className="technical-label text-[#6d6b66]">Last cycle</dt>
              <dd className="mt-1 font-mono">{when(status.generated_at)} · {age.label}</dd>
              {age.stale && <dd className="mt-1 inline-block bg-amber-100 px-2 py-1 text-amber-900">Stale</dd>}
              {OBSERVATORY_BASE === '/observatory' && <dd className="mt-1 block bg-amber-100 px-2 py-1 text-amber-900">Local copy, not live</dd>}
            </div>
            <div className="border border-black/25 p-3"><dt className="technical-label text-[#6d6b66]">Ledger records</dt><dd className="mt-1 font-mono">{status.ledger.records.toLocaleString('en-US')}</dd></div>
            <div className="border border-black/25 p-3"><dt className="technical-label text-[#6d6b66]">Chain head</dt><dd className="mt-1 flex items-center gap-1 font-mono"><Hash size={12} />{status.ledger.head.slice(0, 16)}</dd></div>
            <div className="border border-black/25 p-3"><dt className="technical-label text-[#6d6b66]">Calibration gate</dt><dd className="mt-1 font-mono uppercase">{status.gate_overall}</dd></div>
          </dl>
        ) : (
          <p className="mt-6 border border-amber-700 bg-amber-50 p-4 text-sm">
            No ledger output found at <span className="font-mono">{OBSERVATORY_BASE}</span>. Run{' '}
            <span className="font-mono">python -m observatory.run cycle</span> or set <span className="font-mono">NEXT_PUBLIC_OBSERVATORY_URL</span>.
          </p>
        )}
        {status && <SourceHealth status={status} />}
      </header>

      {bulletin && (
        <section aria-labelledby="bulletin-heading" className="border border-[#141414] bg-[#f7f6f2] p-6 shadow-[4px_4px_0_#141414]">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="technical-label flex items-center gap-2 text-[#175a73]"><Radio size={14} /> 01 / Seven-day bulletin · {when(bulletin.issued_at)}</span>
            <span className="technical-label border border-[#141414] px-3 py-1">{bulletin.level}</span>
          </div>
          <h2 id="bulletin-heading" className="display-serif mt-3 text-3xl">What the next week looks like.</h2>
          <ul className="mt-4 space-y-2 text-sm leading-6">
            {bulletin.text.map((line) => <li key={line}>{line}</li>)}
          </ul>
          <a href={`${OBSERVATORY_BASE}/feed.xml`} className="mt-4 inline-flex items-center gap-1 text-xs underline">RSS feed <ArrowUpRight size={12} /></a>
        </section>
      )}

      {peak && (
        <section aria-labelledby="fan-heading">
          <span className="technical-label text-[#a83400]">02 / Official forecast and GERT&apos;s tail · issued {when(forecast?.issued_at)}</span>
          <h2 id="fan-heading" className="display-serif mt-3 text-4xl">The line, and how far past it.</h2>
          <p className="mt-3 max-w-3xl text-sm leading-6">
            Hour ending, US Central · {hourEnding(hours[0].target_time)} through {hourEnding(hours[hours.length - 1].target_time)}.
            {' '}ERCOT&apos;s official forecast peaks at {mw(peak.official_mw)} on {hourEnding(peak.target_time)}.
            {' '}GERT P99 for that hour is {peak.gert_q99 == null ? 'unavailable' : mw(peak.gert_q99)}.
          </p>
          <div className="mt-5 h-[360px] border border-black/20 bg-white p-3" role="img" aria-label="ERCOT official load forecast and GERT prediction bands">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={rows} margin={{ top: 10, right: 16, bottom: 0, left: 8 }}>
                <CartesianGrid stroke="#e4e3e0" vertical={false} />
                <XAxis dataKey="label" ticks={dailyTicks} interval="preserveStart" tick={{ fontSize: 11 }} />
                <YAxis tickFormatter={(v: number) => `${Math.round(v / 1000)}k`} tick={{ fontSize: 11 }} domain={['auto', 'auto']} />
                <Tooltip formatter={(value: unknown) => (Array.isArray(value) ? value.map((v) => mw(v as number)).join(' – ') : mw(value as number))} />
                <Legend />
                <Area dataKey="band99" name="P90–P99" fill="#ff4d00" fillOpacity={0.18} stroke="none" isAnimationActive={false} />
                <Area dataKey="band90" name="P50–P90" fill="#ff4d00" fillOpacity={0.35} stroke="none" isAnimationActive={false} />
                <Line dataKey="official" name="ERCOT official" stroke="#141414" dot={false} strokeWidth={2} isAnimationActive={false} />
                <Line dataKey="q99" name="GERT P99" stroke="#a83400" dot={false} strokeDasharray="4 3" isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <HourlyForecasts hours={hours} />
        </section>
      )}

      {adequacy && adequacy.hours.length > 0 && (
        <section aria-labelledby="adequacy-heading" className="border-t border-black/20 pt-8">
          <span className="technical-label flex items-center gap-2 text-[#175a73]"><Scale size={14} /> 03 / Reserve margin, not just load</span>
          <h2 id="adequacy-heading" className="display-serif mt-3 text-4xl">Odds of a tight hour.</h2>
          <div className="mt-5 grid gap-4 sm:grid-cols-3">
            {[
              ['Any hour below 2,500 MW', adequacy.window.p_any_below_eea_like_2500],
              ['Any supply shortfall', adequacy.window.p_any_shortfall],
              ['Expected unserved energy', adequacy.window.eue_mwh],
            ].map(([label, value], index) => (
              <article key={label as string} className="border border-[#141414] bg-[#f7f6f2] p-5">
                <p className="font-mono text-3xl">{index === 2 ? `${Number(value).toFixed(1)} MWh` : formatProbability(Number(value))}</p>
                <h3 className="mt-2 text-sm font-semibold">{label as string}</h3>
              </article>
            ))}
          </div>
          <div className="mt-5 overflow-x-auto" tabIndex={0} role="region" aria-label="Reserve margins">
            <table className="w-full min-w-[40rem] text-left text-xs [&_td]:pr-2 [&_th]:pr-2">
              <caption className="technical-label text-left text-[#6d6b66]">Tightest hours</caption>
              <thead className="technical-label text-[#6d6b66]">
                <tr>
                  <th className="py-2">Hour ending, US Central</th>
                  <th>Available</th><th>Load P99</th><th>Margin median</th><th>Margin 1-in-100</th><th>P(&lt;2,500 MW)</th>
                </tr>
              </thead>
              <tbody className="font-mono">
                {tightestHours(adequacy.hours).map((hour) => (
                  <tr key={hour.target_time} className="border-t border-black/10">
                    <th scope="row" className="py-2 font-normal"><time dateTime={hour.target_time}>{hourEnding(hour.target_time)}</time></th>
                    <td>{mw(hour.available_capacity_mw)}</td>
                    <td>{mw(hour.load_p99_mw)}</td>
                    <td>{mw(hour.margin_p50_mw)}</td>
                    <td>{mw(hour.margin_p01_mw)}</td>
                    <td>{formatProbability(hour.p_below_eea_like_2500)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-3 max-w-3xl text-xs leading-5 text-[#6d6b66]">
            Available capacity is ERCOT&apos;s Short-Term System Adequacy Report. Renewable error and unplanned outages use stated
            assumptions ({String(adequacy.assumptions.label ?? '')}). The 2,500 MW line is a comparison point, not ERCOT&apos;s alert procedure.
          </p>
        </section>
      )}

      {unreadable.includes('gates') && (
        <section aria-labelledby="gate-heading" className="border-t border-black/20 pt-8">
          <span className="technical-label flex items-center gap-2 text-[#a83400]"><TimerReset size={14} /> 04 / Gate</span>
          <h2 id="gate-heading" className="display-serif mt-3 text-4xl">A gate that never closes the window.</h2>
          <p role="alert" className="mt-3 max-w-3xl border border-amber-700 bg-amber-50 p-4 text-sm"><span className="font-mono">gates.json</span> was found but could not be read, so no gate decisions are shown.</p>
        </section>
      )}

      {!gert && gates && (
        <section aria-labelledby="gate-heading" className="border-t border-black/20 pt-8">
          <span className="technical-label flex items-center gap-2 text-[#a83400]"><TimerReset size={14} /> 04 / Gate spec {gates.spec_version} · sha256 {gates.spec_sha256.slice(0, 12)}</span>
          <h2 id="gate-heading" className="display-serif mt-3 text-4xl">A gate that never closes the window.</h2>
          <p className="mt-3 max-w-3xl text-sm leading-6">No GERT forecast hour has been observed yet, so there is nothing to judge. The gate spec is already hashed into the ledger; decisions appear here as hours arrive, and a P99 decision is expected to take about a year of evidence.</p>
        </section>
      )}

      {gert && counts && (
        <section aria-labelledby="gate-heading" className="border-t border-black/20 pt-8">
          <span className="technical-label flex items-center gap-2 text-[#a83400]"><TimerReset size={14} /> 04 / Gate spec {gates?.spec_version} · sha256 {gates?.spec_sha256.slice(0, 12)}</span>
          <h2 id="gate-heading" className="display-serif mt-3 text-4xl">A gate that never closes the window.</h2>
          <p className="mt-3 text-sm">{counts.pass} pass · {counts.fail} fail · {counts.undecided} undecided — a decision is reached only when the 95% confidence sequence leaves no doubt.</p>
          <table className="mt-4 w-full text-left text-xs">
            <thead className="technical-label text-[#6d6b66]"><tr><th className="py-2">Gate</th><th>Lead</th><th>Observed</th><th>Confidence sequence</th><th>Band</th><th>Blocks</th><th>Status</th></tr></thead>
            <tbody className="font-mono">
              {gert.decisions.map((decision) => (
                <tr key={`${decision.bucket}-${decision.name}`} className="border-t border-black/10">
                  <td className="py-2">{decision.name}</td><td>{decision.bucket}</td><td>{decision.estimate === null ? '—' : decision.estimate.toFixed(3)}</td>
                  <td>[{decision.cs_lower.toFixed(3)}, {decision.cs_upper.toFixed(3)}]</td><td>[{decision.band[0]}, {decision.band[1]}]</td><td>{decision.n_blocks}</td>
                  <td className={decision.status === 'pass' ? 'text-[#2f6b4f]' : decision.status === 'fail' ? 'text-[#c52f19]' : 'text-[#8a4b00]'}>{decision.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <section aria-labelledby="arena-heading" className="border-t border-black/20 pt-8">
        <span className="technical-label flex items-center gap-2 text-[#175a73]"><Swords size={14} /> 05 / Arena · 24–48 h lead</span>
        <h2 id="arena-heading" className="display-serif mt-3 text-4xl">Same ledger. Same referee. Anyone can enter.</h2>
        <ArenaLeaderboard leaderboard={leaderboard} />
        <a href={ARENA_URL} target="_blank" rel="noreferrer" className="mt-4 inline-flex items-center gap-2 bg-[#141414] px-5 py-3 text-sm font-semibold text-white">How to submit a forecast <ArrowUpRight size={16} /></a>
      </section>

      {hindcast && hindcast.cases.length > 0 && (
        <section aria-labelledby="hindcast-heading" className="border-t border-black/20 pt-8">
          <span className="technical-label text-[#a83400]">06 / Hindcast theatre</span>
          <h2 id="hindcast-heading" className="display-serif mt-3 text-4xl">What would GERT have said?</h2>
          <div className="mt-5 grid gap-4 md:grid-cols-2">
            {hindcast.cases.map((item) => (
              <article key={item.case_id} className="border border-black/25 bg-[#eee6cf] p-5">
                <div className="flex items-center justify-between gap-3"><h3 className="text-lg font-semibold">{item.title}</h3><span className="technical-label">{item.sample?.replace('_', ' ') ?? 'unavailable'}</span></div>
                {item.summary ? (
                  <p className="mt-2 text-sm leading-6">
                    Peak {mw(item.summary.peak_actual_mw)} vs official {mw(item.summary.peak_official_mw)}. Actual load exceeded the official day-ahead forecast in {item.summary.hours_actual_above_official} of {item.summary.hours} hours, and GERT&apos;s P99 in {item.summary.hours_actual_above_gert_q99}.
                  </p>
                ) : (
                  <p className="mt-2 text-sm text-[#6d6b66]">{item.error}</p>
                )}
              </article>
            ))}
          </div>
          <p className="mt-3 text-xs leading-5 text-[#6d6b66]">In-sample replays are illustrative only. February 2021 load was curtailed by load shed, so recorded demand understates need.</p>
        </section>
      )}
    </div>
  );
}
