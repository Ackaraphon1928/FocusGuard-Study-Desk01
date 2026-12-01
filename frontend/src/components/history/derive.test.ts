import { describe, expect, it } from 'vitest';
import type { HistoryBucket } from '../../client';
import type { StudySession } from '../../lib/types';
import { deriveSeries, makeBuckets, parseRange, sessionInRange } from './derive';

const NOON = new Date(2026, 10, 30, 12, 22, 30).getTime();

/** One server interval, `offsetSeconds` from the start of the bucket containing NOON. */
function row(offsetSeconds: number, overrides: Partial<HistoryBucket> = {}): HistoryBucket {
  return {
    start: Math.floor(NOON / 300_000) * 300 + offsetSeconds, samples: 10, covered_seconds: 10, occupied_seconds: 10, occupied_share: 1,
    posture_samples: 10, good_posture_share: 1, score: 80, temperature_c: 25, humidity_percent: 50, score_coverage_percent: 100,
    fps: 10, noise_dbfs_max: -40, gyro_x: 1, gyro_y: 2, gyro_z: 3, ...overrides,
  };
}

describe('history ranges', () => {
  it('defaults to today and accepts only the three ranges', () => {
    expect(parseRange(null)).toBe('today');
    expect(parseRange('nonsense')).toBe('today');
    expect(parseRange('hour')).toBe('hour');
    expect(parseRange('week')).toBe('week');
  });

  it('buckets: 12 five-minute slots, hours since midnight, 7 local days', () => {
    expect(makeBuckets('hour', NOON)).toHaveLength(12);
    expect(makeBuckets('hour', NOON).at(-1)!.end - makeBuckets('hour', NOON)[0]!.start).toBe(60 * 60_000);
    expect(makeBuckets('today', NOON)).toHaveLength(13);
    expect(makeBuckets('week', NOON)).toHaveLength(7);
  });

  it('includes the current interval at an exact five-minute boundary', () => {
    const now = new Date(2026, 10, 30, 12, 0).getTime();
    expect(makeBuckets('hour', now).at(-1)!.start).toBe(now);
  });
});

describe('derived series from server intervals', () => {
  const buckets = makeBuckets('hour', NOON);
  const filled = (series: { value: number | null }[]) => series.filter(item => item.value != null).map(item => item.value);

  it('counts time at the desk from occupied seconds and leaves unrecorded buckets empty', () => {
    const series = deriveSeries([row(0, { covered_seconds: 300, occupied_seconds: 90 })], buckets);
    expect(filled(series.sitting)).toEqual([1.5]);
    expect(series.sitting.filter(item => item.value == null)).toHaveLength(buckets.length - 1);
  });

  it('uses the exact daily aggregates and keeps fields missing from a bucket as gaps', () => {
    const days = makeBuckets('week', NOON);
    const series = deriveSeries([
      row(0, { start: days[0]!.start / 1000, score: null, good_posture_share: null }),
      row(0, { start: days[1]!.start / 1000, score: 92.5, good_posture_share: 0.875, noise_dbfs_max: -15, occupied_seconds: 30, covered_seconds: 60 }),
    ], days);
    expect(series.score.map(point => point.value)).toEqual([null, 92.5, null, null, null, null, null]);
    expect(filled(series.posture)).toEqual([87.5]);
    expect(series.noise[1]!.value).toBe(-15);
    expect(series.occupancy[1]!.value).toBe(50);
  });

  it('ignores intervals outside the range', () => {
    const series = deriveSeries([row(-3 * 3600)], buckets);
    expect(series.sitting.every(item => item.value === null)).toBe(true);
  });
});

describe('sessions in a range', () => {
  const start = new Date(2026, 10, 29, 22, 0, 0).getTime();
  const session = { id: 's1', started_at: new Date(start).toISOString(), started_epoch: start / 1000, ended_at: new Date(start + 4 * 3600_000).toISOString(), elapsed_seconds: 4 * 3600, sitting_seconds: 3600 } as StudySession;

  it('finds sessions that overlap a range', () => {
    expect(sessionInRange(session, start - 1000, start + 1000)).toBe(true);
    expect(sessionInRange(session, start + 5 * 3600_000, start + 6 * 3600_000)).toBe(false);
  });
});
