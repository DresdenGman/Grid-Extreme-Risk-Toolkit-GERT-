import { readFileSync } from 'node:fs';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { FanHour } from '@/lib/observatory';

const now = Date.parse('2026-12-27T12:00:00Z');

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('observatory data provenance', () => {
  it.each([
    ['/live', 1, false, false],
    ['/live', 13, true, false],
    ['/observatory', 15 * 24, true, true],
  ])('shows badges for %s at age %s hours', async (base, hours, stale, local) => {
    vi.stubEnv('NEXT_PUBLIC_OBSERVATORY_URL', base);
    vi.spyOn(Date, 'now').mockReturnValue(now);
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('status.json')
      ? new Response(JSON.stringify({
        generated_at: new Date(now - hours * 3600000).toISOString(),
        ledger: { records: 1, head: 'abc', records_by_kind: {} },
        gate_overall: 'undecided',
        model: { id: 'model', trained: false, metadata: {} },
      }))
      : new Response(null, { status: 404 })));
    vi.resetModules();
    const { default: Page } = await import('../../app/(studio)/observatory/page');
    render(<Page />);
    await screen.findByText('Last cycle');
    expect(screen.getByText('This cycle did not report source health.')).toBeInTheDocument();
    expect(Boolean(screen.queryByText('Stale'))).toBe(stale);
    expect(Boolean(screen.queryByText('Local copy, not live'))).toBe(local);
  });

  it('distinguishes a missing forecast from a healthy feed and dates the outage', async () => {
    const since = '2026-12-27T06:00:00Z';
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('status.json')
      ? Response.json({
        generated_at: new Date(now).toISOString(),
        ledger: { records: 2, head: 'abc', records_by_kind: {} },
        gate_overall: 'undecided',
        this_cycle: { source_health: {
          official: { status: 'failed', failing_since: since, consecutive_failures: 2 },
          actual: { status: 'ok', failing_since: null, consecutive_failures: 0 },
          weather: { status: 'failed', failing_since: new Date(now).toISOString(), consecutive_failures: 1 },
        } },
      })
      : new Response(null, { status: 404 })));
    vi.resetModules();
    const { default: Page } = await import('../../app/(studio)/observatory/page');
    render(<Page />);
    await screen.findByRole('heading', { name: 'Source health at last cycle' });
    const forecast = screen.getByText('ERCOT load forecast').nextElementSibling;
    expect(forecast).toHaveTextContent('Failed for 2 cycles since');
    expect(forecast?.querySelector('time')).toHaveAttribute('datetime', since);
    expect(screen.getByText('ERCOT actual load').nextElementSibling).toHaveTextContent('OK');
    expect(screen.getByText('Open-Meteo ensemble').nextElementSibling).toHaveTextContent('Failed for 1 cycle since');
    expect(screen.getByText(/No new ERCOT load forecast arrived/)).toBeInTheDocument();
  });
});

describe('observatory gate section', () => {
  const decision = {
    status: 'undecided', cs_lower: 0, cs_upper: 1, band: [0.45, 0.55], n_blocks: 0, bucket: '24-48h',
  };

  async function renderWithGates(body: string) {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('gates.json')
      ? new Response(body)
      : new Response(null, { status: 404 })));
    vi.resetModules();
    const { default: Page } = await import('../../app/(studio)/observatory/page');
    render(<Page />);
    await screen.findByText('A gate that never closes the window.');
  }

  it('shows a dash for an estimate that does not exist yet', async () => {
    await renderWithGates(JSON.stringify({
      spec_version: '2.0',
      spec_sha256: 'abc',
      results: [{
        issuer: 'gert',
        model_id: 'model',
        overall: 'undecided',
        decisions: [
          { ...decision, name: 'coverage q50', estimate: null, n_hours: 0 },
          { ...decision, name: 'coverage q90', estimate: 0.875, n_hours: 8 },
        ],
      }],
    }));
    const observed = (name: string) => screen.getByText(name).closest('tr')?.children[2].textContent;
    expect(observed('coverage q50')).toBe('—');
    expect(observed('coverage q90')).toBe('0.875');
  });

  it('says so when gates.json cannot be parsed', async () => {
    await renderWithGates('{"results": [{"estimate": NaN}]}');
    expect(screen.getByRole('alert')).toHaveTextContent('gates.json was found but could not be read');
  });
});

describe('observatory arena', () => {
  const entry = {
    issuer: 'arena:team', model_id: 'entry-one', rank: 1, common_targets: 24,
    mean_quantile_score: 9, top_quantile_coverage: 0.875,
  };
  const reference = { issuer: 'gert-baseline', model_id: 'test-reference' };

  async function renderBoard(rows: unknown[], paired = true) {
    const body = {
      buckets: { '24-48h': rows },
      ...(paired && { skill_reference: reference, minimum_paired_hours: 24 }),
    };
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('leaderboard.json')
      ? new Response(JSON.stringify(body))
      : new Response(null, { status: 404 })));
    vi.resetModules();
    const { default: Page } = await import('../../app/(studio)/observatory/page');
    render(<Page />);
    await screen.findByText('Same ledger. Same referee. Anyone can enter.');
  }

  it('explains per-entry hours and shows positive, zero and negative skill', async () => {
    await renderBoard([
      { ...entry, skill_vs_reference: 0.1 },
      { ...entry, ...reference, rank: 2, skill_vs_reference: 0, common_targets: 48, top_quantile_coverage: 1 },
      { ...entry, model_id: 'entry-two', rank: 3, skill_vs_reference: -0.25, top_quantile_coverage: 0 },
    ]);
    expect(screen.getByText(/Hours can differ across rows/)).toBeInTheDocument();
    expect(screen.getByText(/gert-baseline.*test-reference/)).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Paired hours' })).toBeInTheDocument();
    expect(screen.getByRole('rowheader', { name: 'arena:team entry-one' })).toBeInTheDocument();
    expect(within(screen.getByRole('row', { name: /entry-one/ })).getByText('10%')).toBeInTheDocument();
    expect(within(screen.getByRole('row', { name: /test-reference/ })).getByText('0%')).toBeInTheDocument();
    expect(within(screen.getByRole('row', { name: /entry-two/ })).getByText('-25%')).toBeInTheDocument();
    expect(screen.getByText('87.5%')).toBeInTheDocument();
  });

  it('keeps short overlaps visible and distinguishes a zero reference loss', async () => {
    await renderBoard([
      { ...entry, rank: null, common_targets: 1, skill_vs_reference: null,
        mean_quantile_score: null, top_quantile_coverage: null },
      { ...entry, model_id: 'entry-two', rank: null, skill_vs_reference: null },
    ]);
    const short = screen.getByRole('row', { name: /entry-one/ });
    expect(short).toHaveTextContent('Not ranked yet');
    expect(within(short).getByRole('cell', { name: '1' })).toBeInTheDocument();
    expect(screen.getByRole('row', { name: /entry-two/ })).not.toHaveTextContent('Not ranked yet');
    expect(screen.getByText(/reference loss is zero/i)).toBeInTheDocument();
  });

  it('keeps older snapshots labelled with the all-entry comparison', async () => {
    await renderBoard([entry], false);
    expect(screen.getByRole('columnheader', { name: 'Common hours' })).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Skill' })).toBeNull();
    expect(screen.getByText(/earlier.*all ranked entries/i)).toBeInTheDocument();
  });
});

describe('observatory hourly forecast', () => {
  async function renderForecast(hours: FanHour[]) {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 800, 360));
    vi.stubGlobal('ResizeObserver', class {
      observe() {}
      unobserve() {}
      disconnect() {}
    });
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('forecast.json')
      ? Response.json({ hours })
      : new Response(null, { status: 404 })));
    vi.resetModules();
    const { default: Page } = await import('../../app/(studio)/observatory/page');
    render(<Page />);
    const summary = await screen.findByText('View hourly forecasts');
    expect(summary.closest('details')).not.toHaveAttribute('open');
    fireEvent.click(summary);
    return screen.getByRole('table', { name: 'Hourly load forecasts in MW' }) as HTMLTableElement;
  }

  it('lists every seed hour and preserves all six values in the first row', async () => {
    const { hours }: { hours: FanHour[] } = JSON.parse(readFileSync('public/observatory/forecast.json', 'utf8'));
    const table = await renderForecast(hours);
    expect(screen.getByRole('img', { name: /ERCOT.*GERT/ })).toBeInTheDocument();
    expect(Array.from(table.rows[0].cells, (cell) => cell.textContent)).toEqual([
      'Hour ending, US Central', 'ERCOT official', 'P50', 'P90', 'P95', 'P99', 'P99.9',
    ]);
    expect(table.tBodies[0].rows).toHaveLength(hours.length);
    const first = hours[0];
    const cells = Array.from(table.tBodies[0].rows[0].cells);
    expect(cells[0].querySelector('time')).toHaveAttribute('datetime', first.target_time);
    expect(cells.slice(1).map((cell) => Number(cell.textContent?.replaceAll(',', '')))).toEqual([
      first.official_mw, first.gert_q50, first.gert_q90, first.gert_q95, first.gert_q99, first.gert_q999,
    ]);
  });

  it('leaves missing quantiles unavailable even when the official forecast is present', async () => {
    const table = await renderForecast([{ target_time: '2026-12-12T08:00:00Z', official_mw: 41000 }]);
    expect(screen.getByText(/ERCOT.*peaks at/)).toHaveTextContent('GERT P99 for that hour is unavailable');
    expect(table.rows[1].cells[5]).toHaveTextContent('Unavailable');
  });

  it('uses P99 at the official peak and distinguishes the repeated Central hour', async () => {
    const table = await renderForecast([
      { target_time: '2026-11-01T06:00:00Z', official_mw: 40000, gert_q50: 0, gert_q99: 57000 },
      { target_time: '2026-11-01T07:00:00Z', official_mw: 50000, gert_q99: 53000 },
    ]);
    expect(screen.getByText(/ERCOT.*peaks at/)).toHaveTextContent(/50,000 MW.*1:00 AM CST.*53,000 MW/);
    expect(table.rows[1].cells[0]).toHaveTextContent('1:00 AM CDT');
    expect(table.rows[2].cells[0]).toHaveTextContent('1:00 AM CST');
    expect(table.rows[1].cells[2]).toHaveTextContent('0');
    expect(table.rows[1].cells[4]).toHaveTextContent('Unavailable');
  });
});
