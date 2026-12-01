import { describe, expect, it } from 'vitest';
import type { HistoryBucket } from '../../client';
import type { StudySession } from '../../lib/types';
import { bucketSeconds, deriveSeries, makeBuckets, parseRange, rangeMinutes, sessionInRange } from './derive';

const NOON = new Date(2026, 10, 30, 12, 22, 30).getTime();

/** One server interval, `offsetSeconds` after the start of the hour bucket that holds NOON. */
function row(offsetSeconds: number, overrides: Partial<HistoryBucket> = {}): HistoryBucket {
  return {
    start: Math.floor(NOON / 1000) + offsetSeconds, samples: 10, covered_seconds: 10, occupied_seconds: 10, occupied_share: 1,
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

  it('asks for 60 minutes, minutes since local midnight, and 10080 minutes', () => {
    expect(rangeMinutes('hour', NOON)).toBe(60);
    expect(rangeMinutes('today', NOON)).toBe(12 * 60 + 23);
    expect(rangeMinutes('week', NOON)).toBe(10080);
  });

  it('never asks for less than a minute just after midnight', () => {
    expect(rangeMinutes('today', new Date(2026, 10, 30, 0, 0, 10).getTime())).toBe(1);
  });

  it('buckets: 12 five-minute slots, hours since midnight, 7 local days', () => {
    expect(makeBuckets('hour', NOON)).toHaveLength(12);
    expect(makeBuckets('hour', NOON).at(-1)!.end - makeBuckets('hour', NOON)[0]!.start).toBe(60 * 60_000);
    expect(makeBuckets('today', NOON)).toHaveLength(13);
    expect(makeBuckets('week', NOON)).toHaveLength(7);
  });
});

describe('derived series from server intervals', () => {
  const buckets = makeBuckets('hour', NOON);
  const filled = (series: { value: number | null }[]) => series.filter(item => item.value != null).map(item => item.value);

  it('asks for the range\'s own interval width', () => {
    expect(bucketSeconds('hour')).toBe(300);
    expect(bucketSeconds('today')).toBe(3600);
    expect(bucketSeconds('week')).toBe(3600);
  });

  it('counts time at the desk from occupied seconds and leaves unrecorded buckets empty', () => {
    const series = deriveSeries([row(0, { covered_seconds: 300, occupied_seconds: 90 })], buckets);
    expect(filled(series.sitting)).toEqual([1.5]);
    expect(series.sitting.filter(item => item.value == null)).toHaveLength(buckets.length - 1);
  });

  it('reports the share of observed posture that was GOOD, weighted by the readings behind each share', () => {
    const series = deriveSeries([row(0, { posture_samples: 30, good_posture_share: 1 }), row(60, { posture_samples: 10, good_posture_share: 0.5 })], buckets);
    expect(filled(series.posture)[0]).toBeCloseTo(87.5, 5);
  });

  it('keeps a bucket with no observed posture as a gap, not 0 %', () => {
    const series = deriveSeries([row(0, { posture_samples: 0, good_posture_share: null })], buckets);
    expect(filled(series.posture)).toEqual([]);
    expect(filled(series.sitting)).toHaveLength(1);
  });

  it('averages each sensor weighted by samples and leaves buckets without readings as gaps', () => {
    const series = deriveSeries([
      row(0, { samples: 30, score: 80, humidity_percent: 40, fps: 10, score_coverage_percent: 100 }),
      row(60, { samples: 10, score: 40, humidity_percent: 60, fps: 20, score_coverage_percent: 50 }),
    ], buckets);
    expect(filled(series.score)).toEqual([70]);
    expect(filled(series.humidity)).toEqual([45]);
    expect(filled(series.fps)).toEqual([12.5]);
    expect(filled(series.coverage)).toEqual([87.5]);
    expect(series.score.filter(item => item.value == null)).toHaveLength(buckets.length - 1);
  });

  it('draws the loudest noise of a bucket, not the mean', () => {
    const series = deriveSeries([row(0, { noise_dbfs_max: -50 }), row(60, { noise_dbfs_max: -15 }), row(120, { noise_dbfs_max: -30 })], buckets);
    expect(filled(series.noise)).toEqual([-15]);
  });

  it('skips null and non-finite values instead of counting them as zero', () => {
    const series = deriveSeries([
      row(0, { score: null, noise_dbfs_max: null, humidity_percent: Number.NaN, gyro_x: null }),
      row(60, { score: 40, noise_dbfs_max: -20 }),
    ], buckets);
    expect(filled(series.score)).toEqual([40]);
    expect(filled(series.noise)).toEqual([-20]);
    expect(filled(series.humidity)).toEqual([50]);
    expect(filled(series.gyro.x)).toEqual([1]);
    const none = deriveSeries([row(0, { score: null, fps: null, gyro_x: null, noise_dbfs_max: null, temperature_c: null })], buckets);
    for (const series of [none.score, none.fps, none.gyro.x, none.noise, none.temperature]) expect(filled(series)).toEqual([]);
  });

  it('averages the gyroscope RMS as sent', () => {
    const series = deriveSeries([row(0, { gyro_x: 4, gyro_y: 2 }), row(60, { gyro_x: 2, gyro_y: 2 })], buckets);
    expect(filled(series.gyro.x)).toEqual([3]);
    expect(filled(series.gyro.y)).toEqual([2]);
  });

  it('reports the share of recorded time someone was seated', () => {
    const series = deriveSeries([row(0, { covered_seconds: 100, occupied_seconds: 25 }), row(60, { covered_seconds: 100, occupied_seconds: 25 })], buckets);
    expect(filled(series.occupancy)).toEqual([25]);
  });

  it('regroups hourly intervals into the days of a week', () => {
    const days = makeBuckets('week', NOON);
    const noon = Math.floor(NOON / 1000);
    const series = deriveSeries([
      { ...row(0), start: noon - 3600, samples: 10, temperature_c: 20 },
      { ...row(0), start: noon, samples: 30, temperature_c: 24 },
    ], days);
    expect(filled(series.temperature)).toEqual([23]);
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
