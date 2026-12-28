import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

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
    expect(Boolean(screen.queryByText('Stale'))).toBe(stale);
    expect(Boolean(screen.queryByText('Local copy, not live'))).toBe(local);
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
