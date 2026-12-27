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
