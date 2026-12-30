import { describe, expect, it } from 'vitest';

import {
  hourEndingInstant,
  latestCapacityForHour,
  latestPositiveLoad,
} from '@/lib/server/gert';

function dayRows() {
  const rows: Record<string, unknown>[] = [];
  for (const day of ['12/21/2026', '12/22/2026']) {
    for (let hour = 1; hour <= 24; hour += 1) {
      rows.push({
        operatingDay: day,
        hourEnding: `${String(hour).padStart(2, '0')}:00`,
        total: 30000 + (day === '12/22/2026' ? 2200 : 2100) + 10 * hour,
      });
    }
  }
  return rows;
}

// Deterministic shuffle so the test is repeatable.
function shuffled<T>(items: T[]) {
  const out = [...items];
  let seed = 7;
  for (let i = out.length - 1; i > 0; i -= 1) {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    const j = seed % (i + 1);
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

describe('ERCOT load picks the newest operating hour', () => {
  it('returns the same newest hour for ascending, descending and shuffled rows', () => {
    const rows = dayRows();
    for (const ordered of [rows, [...rows].reverse(), shuffled(rows)]) {
      const result = latestPositiveLoad({ data: ordered }, ['total', 'totalload']);
      expect(result.mw).toBe(30000 + 2200 + 240);
      expect(result.hour).toEqual({ day: '2026-12-22', hourEnding: 24, standard: false });
    }
  });

  it('orders the repeated November hour so the dstFlag N pass is later', () => {
    const rows = [
      { operatingDay: '11/01/2026', hourEnding: '01:00', dstFlag: 'Y', total: 50000 },
      { operatingDay: '11/01/2026', hourEnding: '01:00', dstFlag: 'N', total: 49000 },
      { operatingDay: '11/01/2026', hourEnding: '02:00', dstFlag: 'N', total: 48000 },
    ];
    for (const ordered of [rows, [...rows].reverse(), shuffled(rows)]) {
      const result = latestPositiveLoad({ data: ordered }, ['total']);
      expect(result.mw).toBe(48000);
      expect(result.hour && hourEndingInstant(result.hour)).toBe('2026-11-01T08:00:00.000Z');
    }
    const repeated = latestPositiveLoad({ data: rows.slice(0, 2) }, ['total']);
    expect(repeated.mw).toBe(49000);
    expect(repeated.hour && hourEndingInstant(repeated.hour)).toBe('2026-11-01T07:00:00.000Z');
  });

  it('reports the hour ending in Central time, including daylight time', () => {
    const december = latestPositiveLoad(
      { data: [{ operatingDay: '12/22/2026', hourEnding: '24:00', total: 61000 }] },
      ['total'],
    );
    expect(december.hour && hourEndingInstant(december.hour)).toBe('2026-12-23T06:00:00.000Z');

    const july = latestPositiveLoad(
      { data: [{ operatingDay: '07/01/2026', hourEnding: '24:00', total: 61000 }] },
      ['total'],
    );
    expect(july.hour && hourEndingInstant(july.hour)).toBe('2026-07-02T05:00:00.000Z');
  });

  it('uses keyed rows over rows without a day and hour', () => {
    const mixed = latestPositiveLoad(
      {
        data: [
          { total: 1000 },
          { operatingDay: '2026-12-22', hourEnding: '01:00', total: 5000 },
        ],
      },
      ['total'],
    );
    expect(mixed.mw).toBe(5000);

    const unkeyed = latestPositiveLoad({ data: [{ total: 1000 }, { total: 2000 }] }, ['total']);
    expect(unkeyed).toEqual({ mw: 1000 });
  });

  it('takes capacity only from the same operating hour as the load', () => {
    const payload = {
      data: [
        { deliveryDate: '12/22/2026', hourEnding: '23:00', availCapGen: 90000 },
        { deliveryDate: '12/22/2026', hourEnding: '24:00', availCapGen: 84321 },
      ],
    };
    const load = latestPositiveLoad({ data: dayRows() }, ['total']);
    expect(latestCapacityForHour(payload, { day: '2026-12-22', hourEnding: 24, standard: false })).toBe(
      84321,
    );
    expect(latestCapacityForHour(payload, { day: '2026-12-21', hourEnding: 24, standard: false })).toBeUndefined();
    expect(latestCapacityForHour(payload, undefined)).toBeUndefined();
    expect(load.hour?.day).toBe('2026-12-22');
  });
});
