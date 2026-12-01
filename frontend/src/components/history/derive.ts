import type { HistoryBucket } from '../../client';
import type { HistorySession } from '../../lib/types';
import { formatDay, formatTime } from '../../lib/format';
import type { SeriesPoint } from '../charts/SeriesChart';

export type RangeKey = 'hour' | 'today' | 'week';

export const ranges: ReadonlyArray<{ value: RangeKey; label: string }> = [
  { value: 'hour', label: 'Last hour' },
  { value: 'today', label: 'Today' },
  { value: 'week', label: '7 days' },
];

export function parseRange(value: string | null): RangeKey {
  return value === 'hour' || value === 'today' || value === 'week' ? value : 'today';
}

const HOUR = 3_600_000;

export interface Bucket { start: number; end: number; label: string; fullLabel: string }

function localMidnight(ms: number, dayOffset = 0): number {
  const date = new Date(ms);
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + dayOffset).getTime();
}

/**
 * The buckets a range is drawn in, oldest first: 12 five-minute buckets for the last hour,
 * hourly buckets from midnight for today, and seven local days for 7 days. The last bucket holds `now`.
 */
export function makeBuckets(range: RangeKey, now: number): Bucket[] {
  if (range === 'hour') {
    const size = 300_000;
    const end = Math.floor(now / size) * size + size;
    return Array.from({ length: 12 }, (_, index) => {
      const start = end - (12 - index) * size;
      return { start, end: start + size, label: formatTime(start), fullLabel: `${formatDay(start)}, ${formatTime(start)}` };
    });
  }
  if (range === 'today') {
    const midnight = localMidnight(now);
    const hours = Math.max(1, Math.floor((now - midnight) / HOUR) + 1);
    return Array.from({ length: hours }, (_, hour) => {
      const start = midnight + hour * HOUR;
      const end = Math.min(start + HOUR, localMidnight(now, 1));
      return { start, end, label: formatTime(start), fullLabel: `${formatDay(start)}, ${formatTime(start)}–${formatTime(end)}` };
    });
  }
  return Array.from({ length: 7 }, (_, index) => {
    const start = localMidnight(now, index - 6);
    const end = localMidnight(now, index - 5);
    return { start, end, label: new Date(start).toLocaleDateString('en-GB', { weekday: 'short' }), fullLabel: formatDay(start) };
  });
}

export interface RangeSeries {
  /** Minutes someone was at the desk per bucket. null where the desk recorded nothing. */
  sitting: SeriesPoint[];
  /** Share of the observed posture that was GOOD, 0 to 100. null where no posture was observed. */
  posture: SeriesPoint[];
  /** Average room temperature per bucket. null where no temperature was read. */
  temperature: SeriesPoint[];
  /** Average condition score per bucket, 0 to 100. null where no score was computed. */
  score: SeriesPoint[];
  /** Average relative humidity per bucket, %. null where none was read. */
  humidity: SeriesPoint[];
  /** The loudest microphone reading per bucket, dBFS (uncalibrated, 0 or below). null where the mic gave nothing. */
  noise: SeriesPoint[];
  /** Share of the recorded time someone was at the desk per bucket, 0 to 100. null where nothing was recorded. */
  occupancy: SeriesPoint[];
  /** Average share of the score inputs that were available per bucket, 0 to 100. */
  coverage: SeriesPoint[];
  /** Average chair gyroscope speed (RMS per axis) per bucket, °/s. The chair only reports while someone sits and moves. */
  gyro: { x: SeriesPoint[]; y: SeriesPoint[]; z: SeriesPoint[] };
  /** Average frames per second of the local vision per bucket. null where the camera wasn't running. */
  fps: SeriesPoint[];
}

export function deriveSeries(rows: HistoryBucket[], buckets: Bucket[]): RangeSeries {
  const byStart = new Map(rows.map(row => [row.start * 1000, row]));
  const series = (valueOf: (row: HistoryBucket) => number | null): SeriesPoint[] => buckets.map(bucket => {
    const row = byStart.get(bucket.start);
    return {
      key: String(bucket.start),
      label: bucket.label,
      fullLabel: bucket.fullLabel,
      value: row ? valueOf(row) : null,
    };
  });

  return {
    sitting: series(row => row.occupied_seconds / 60),
    posture: series(row => row.good_posture_share == null ? null : 100 * row.good_posture_share),
    temperature: series(row => row.temperature_c),
    score: series(row => row.score),
    humidity: series(row => row.humidity_percent),
    noise: series(row => row.noise_dbfs_max),
    occupancy: series(row => row.covered_seconds > 0 ? 100 * row.occupied_seconds / row.covered_seconds : null),
    coverage: series(row => row.score_coverage_percent),
    gyro: { x: series(row => row.gyro_x), y: series(row => row.gyro_y), z: series(row => row.gyro_z) },
    fps: series(row => row.fps),
  };
}

function sessionWindow(session: HistorySession): { start: number; end: number } | null {
  const start = session.started_epoch != null && Number.isFinite(session.started_epoch) ? session.started_epoch * 1000 : Date.parse(session.started_at);
  if (!Number.isFinite(start)) return null;
  const endedAt = Date.parse(session.ended_at ?? session.window_end ?? '');
  const end = Number.isFinite(endedAt) ? endedAt : start + (session.elapsed_seconds ?? session.duration_seconds ?? 0) * 1000;
  return { start, end: Math.max(end, start) };
}

/** Whether a session overlaps [from, to]. */
export function sessionInRange(session: HistorySession, from: number, to: number): boolean {
  const window = sessionWindow(session);
  return window != null && window.end >= from && window.start <= to;
}

export function totalMinutes(points: SeriesPoint[]): number | null {
  const values = points.map(point => point.value).filter((value): value is number => value != null);
  return values.length ? values.reduce((sum, value) => sum + value, 0) : null;
}
