import { describe, expect, it } from 'vitest';
import nextConfig from '../../next.config.mjs';
import { dataAge, fanRows, formatProbability, gateCounts, loadObservatory, tightestHours, type AdequacyHour, type GateDecision } from '../../lib/observatory';

describe('observatory artifacts', () => {
  it('allows the observatory page to fetch artifacts from GitHub Pages', async () => {
    const rules = await nextConfig.headers!();
    const policy = rules
      .filter(({ source }) => source === '/observatory' || source === '/(.*)')
      .flatMap(({ headers }) => headers)
      .find(({ key }) => key === 'Content-Security-Policy');
    const connect = policy?.value.split(';').map((directive) => directive.trim().split(/\s+/))
      .find(([name]) => name === 'connect-src');
    expect(connect).toContain('https://dresdengman.github.io');
  });

  it('formats age boundaries and flags only data older than 12 hours', () => {
    const now = Date.parse('2026-12-27T12:00:00Z');
    const ago = (ms: number) => new Date(now - ms).toISOString();
    expect(dataAge(ago(-1), now)).toEqual({ label: '0 min ago', stale: false });
    expect(dataAge('invalid', now)).toEqual({ label: 'age unknown', stale: false });
    expect(dataAge(ago(59 * 60000), now).label).toBe('59 min ago');
    expect(dataAge(ago(60 * 60000), now).label).toBe('1 h ago');
    expect(dataAge(ago(12 * 3600000), now).stale).toBe(false);
    expect(dataAge(ago(12 * 3600000 + 1), now).stale).toBe(true);
    expect(dataAge(ago(48 * 3600000 - 1), now).label).toBe('47 h ago');
    expect(dataAge(ago(48 * 3600000), now).label).toBe('2 d ago');
  });
  it('builds fan-chart bands from published quantiles', () => {
    const [row] = fanRows([{ target_time: '2026-12-12T18:00:00Z', official_mw: 50000, gert_q50: 50200, gert_q90: 52000, gert_q99: 54000 }]);
    expect(row.official).toBe(50000);
    expect(row.band90).toEqual([50200, 52000]);
    expect(row.band99).toEqual([52000, 54000]);
    expect(row.label).toMatch(/12 PM/);
  });

  it('orders the tightest hours by the 1-in-100 margin', () => {
    const hour = (t: string, m: number): AdequacyHour => ({ target_time: t, available_capacity_mw: 0, load_p50_mw: 0, load_p99_mw: 0, margin_p50_mw: 0, margin_p01_mw: m, lolp: 0, eue_mwh: 0 });
    expect(tightestHours([hour('a', 9000), hour('b', -200), hour('c', 3000)], 2).map((h) => h.target_time)).toEqual(['b', 'c']);
  });

  it('formats small probabilities without false precision', () => {
    expect(formatProbability(0.0004)).toBe('<0.1%');
    expect(formatProbability(0.004)).toBe('0.4%');
    expect(formatProbability(0.27)).toBe('27%');
    expect(formatProbability(undefined)).toBe('—');
  });

  it('counts gate statuses', () => {
    const d = (status: GateDecision['status']) => ({ status } as GateDecision);
    expect(gateCounts([d('pass'), d('undecided'), d('undecided')])).toEqual({ pass: 1, fail: 0, undecided: 2 });
  });

  it('tolerates missing artifacts instead of inventing them', async () => {
    const fakeFetch = (async (url: string) =>
      url.endsWith('status.json')
        ? new Response(JSON.stringify({ generated_at: 'x', ledger: { records: 1, head: 'h', records_by_kind: {} }, gate_overall: 'undecided', model: { id: 'm', trained: true, metadata: {} } }))
        : new Response('missing', { status: 404 })) as typeof fetch;
    const data = await loadObservatory(fakeFetch, '/observatory');
    expect(data.status?.ledger.records).toBe(1);
    expect(data.forecast).toBeNull();
    expect(data.gates).toBeNull();
    expect(data.unreadable).toEqual([]);
  });

  it('separates a file that cannot be parsed from a missing one', async () => {
    const fakeFetch = (async (url: string) =>
      url.endsWith('gates.json') ? new Response('{"estimate": NaN}') : new Response('missing', { status: 404 })) as typeof fetch;
    const data = await loadObservatory(fakeFetch, '/observatory');
    expect(data.gates).toBeNull();
    expect(data.unreadable).toEqual(['gates']);
  });
});
