import { describe, expect, it } from 'vitest';
import type { HistoryPoint, StudySession } from '../../lib/types';
import { historyFixture } from '../../test/fixtures';
import { deriveSeries, makeBuckets, parseRange, rangeMinutes, sittingFromSessions, sessionInRange } from './derive';

const NOON = new Date(2026, 10, 30, 12, 22, 30).getTime();

function point(offsetSeconds: number, overrides: Partial<HistoryPoint> = {}): HistoryPoint {
  const base = historyFixture[0]!;
  return { ...base, timestamp: new Date(NOON + offsetSeconds * 1000).toISOString(), ...overrides };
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

describe('derived series', () => {
  const buckets = makeBuckets('hour', NOON);

  it('counts time at the desk from occupied readings and leaves unrecorded buckets empty', () => {
    const points = [point(0), point(1), point(2), point(3, { occupied: false })];
    const series = deriveSeries(points, buckets);
    expect(series.sitting[0]!.value).toBeNull();
    const bucket = series.sitting.find(item => item.value != null)!;
    expect(bucket.value).toBeCloseTo(3 / 60 + 0, 1); // three readings of 1 s, one empty
  });

  it('reports the share of observed posture that was GOOD and ignores unknown or absent readings', () => {
    const points = [
      point(0, { posture: 'GOOD' }), point(1, { posture: 'GOOD' }), point(2, { posture: 'SLOUCH' }),
      point(3, { posture: 'UNKNOWN' }), point(4, { posture: 'NO_PERSON' }), point(5, { posture: 'GOOD', occupied: false }),
    ];
    const bucket = deriveSeries(points, buckets).posture.find(item => item.value != null)!;
    expect(bucket.value).toBeCloseTo(66.7, 0);
  });

  it('keeps a bucket with only unobserved posture as a gap, not 0 %', () => {
    const series = deriveSeries([point(0, { posture: 'UNKNOWN' }), point(1, { posture: 'NO_PERSON' })], buckets);
    expect(series.posture.every(item => item.value === null)).toBe(true);
    expect(series.sitting.some(item => item.value != null)).toBe(true);
  });

  it('averages temperature and skips missing readings', () => {
    const series = deriveSeries([point(0, { temperature_c: 24 }), point(1, { temperature_c: 26 }), point(2, { temperature_c: null })], buckets);
    expect(series.temperature.find(item => item.value != null)!.value).toBe(25);
    expect(series.temperature.filter(item => item.value != null)).toHaveLength(1);
  });

  it('ignores readings outside the range', () => {
    const series = deriveSeries([point(-3 * 3600)], buckets);
    expect(series.sitting.every(item => item.value === null)).toBe(true);
  });
});

describe('sessions as the fallback for time at the desk', () => {
  const start = new Date(2026, 10, 29, 22, 0, 0).getTime();
  const session = { id: 's1', started_at: new Date(start).toISOString(), started_epoch: start / 1000, ended_at: new Date(start + 4 * 3600_000).toISOString(), elapsed_seconds: 4 * 3600, sitting_seconds: 3600 } as StudySession;

  it('spreads sitting time over the days a session touched and leaves other days blank', () => {
    const buckets = makeBuckets('week', NOON);
    const series = sittingFromSessions([session], buckets);
    const filled = series.filter(item => item.value != null);
    expect(filled).toHaveLength(2);
    expect(filled.reduce((sum, item) => sum + item.value!, 0)).toBeCloseTo(60, 5);
    expect(series.filter(item => item.value == null)).toHaveLength(5);
  });

  it('finds sessions that overlap a range', () => {
    expect(sessionInRange(session, start - 1000, start + 1000)).toBe(true);
    expect(sessionInRange(session, start + 5 * 3600_000, start + 6 * 3600_000)).toBe(false);
  });
});

describe('derived sensor series', () => {
  const buckets = makeBuckets('hour', NOON);
  const filled = (series: { value: number | null }[]) => series.filter(item => item.value != null);

  it('averages each sensor per bucket and leaves buckets without readings as gaps', () => {
    const series = deriveSeries([
      point(0, { score: 80, humidity_percent: 40, noise_dbfs: -30, fps: 10, score_coverage_percent: 100 }),
      point(1, { score: 60, humidity_percent: 60, noise_dbfs: -50, fps: 20, score_coverage_percent: 50 }),
    ], buckets);
    expect(filled(series.score).map(item => item.value)).toEqual([70]);
    expect(filled(series.humidity).map(item => item.value)).toEqual([50]);
    expect(filled(series.noise).map(item => item.value)).toEqual([-40]);
    expect(filled(series.fps).map(item => item.value)).toEqual([15]);
    expect(filled(series.coverage).map(item => item.value)).toEqual([75]);
    expect(series.score.filter(item => item.value == null)).toHaveLength(buckets.length - 1);
  });

  it('skips null, missing and non-finite readings instead of counting them as zero', () => {
    const series = deriveSeries([
      point(0, { score: null, noise_dbfs: null, humidity_percent: Number.NaN }),
      point(1, { score: 40, noise_dbfs: -20 }),
    ], buckets);
    expect(filled(series.score).map(item => item.value)).toEqual([40]);
    expect(filled(series.noise).map(item => item.value)).toEqual([-20]);
    expect(filled(series.humidity).map(item => item.value)).toEqual([52]);
    const none = deriveSeries([point(0, { score: null, fps: null, gyro_x: null })], buckets);
    expect(filled(none.score)).toHaveLength(0);
    expect(filled(none.fps)).toHaveLength(0);
    expect(filled(none.gyro.x)).toHaveLength(0);
  });

  it('averages gyroscope speed without direction, so opposite turns do not cancel', () => {
    const series = deriveSeries([point(0, { gyro_x: 4, gyro_y: -2 }), point(1, { gyro_x: -4, gyro_y: 2 })], buckets);
    expect(filled(series.gyro.x).map(item => item.value)).toEqual([4]);
    expect(filled(series.gyro.y).map(item => item.value)).toEqual([2]);
  });

  it('reports the share of recorded time someone was seated', () => {
    const series = deriveSeries([point(0), point(1), point(2, { occupied: false }), point(3, { occupied: false })], buckets);
    expect(filled(series.occupancy).map(item => item.value)).toEqual([50]);
  });
});
