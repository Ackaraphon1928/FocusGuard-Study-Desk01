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

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;

export interface Bucket { start: number; end: number; label: string; fullLabel: string }

function localMidnight(ms: number, dayOffset = 0): number {
  const date = new Date(ms);
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + dayOffset).getTime();
}

/** How many minutes of history to ask for. Last hour: 60. Today: since local midnight. 7 days: 10080. */
export function rangeMinutes(range: RangeKey, now: number): number {
  if (range === 'hour') return 60;
  if (range === 'week') return 10080;
  return Math.min(10080, Math.max(1, Math.ceil((now - localMidnight(now)) / MINUTE)));
}

/**
 * The buckets a range is drawn in, oldest first: 12 five-minute buckets for the last hour,
 * hourly buckets from midnight for today, and seven local days for 7 days. The last bucket holds `now`.
 */
export function makeBuckets(range: RangeKey, now: number): Bucket[] {
  if (range === 'hour') {
    const size = 5 * MINUTE;
    const end = Math.ceil(now / size) * size;
    return Array.from({ length: 12 }, (_, index) => {
      const start = end - (12 - index) * size;
      return { start, end: start + size, label: formatTime(start), fullLabel: `${formatDay(start)}, ${formatTime(start)}` };
    });
  }
  if (range === 'today') {
    const midnight = localMidnight(now);
    const hours = Math.max(1, Math.floor((now - midnight) / HOUR) + 1);
    return Array.from({ length: hours }, (_, hour) => {
      const date = new Date(midnight);
      const start = new Date(date.getFullYear(), date.getMonth(), date.getDate(), hour).getTime();
      const end = new Date(date.getFullYear(), date.getMonth(), date.getDate(), hour + 1).getTime();
      return { start, end, label: String(hour).padStart(2, '0'), fullLabel: `${formatDay(start)}, ${formatTime(start)}–${formatTime(end)}` };
    });
  }
  return Array.from({ length: 7 }, (_, index) => {
    const start = localMidnight(now, index - 6);
    const end = localMidnight(now, index - 5);
    return { start, end, label: new Date(start).toLocaleDateString('en-GB', { weekday: 'short' }), fullLabel: formatDay(start) };
  });
}

function bucketIndex(buckets: Bucket[], time: number): number {
  return buckets.findIndex(bucket => time >= bucket.start && time < bucket.end);
}

function inSeries(buckets: Bucket[], values: Array<number | null>): SeriesPoint[] {
  return buckets.map((bucket, index) => ({ key: String(bucket.start), label: bucket.label, fullLabel: bucket.fullLabel, value: values[index] ?? null }));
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

type MeanField = 'score' | 'temperature_c' | 'humidity_percent' | 'score_coverage_percent' | 'fps' | 'gyro_x' | 'gyro_y' | 'gyro_z';

/** A finite number, or null: a missing or non-numeric field is a gap, never zero. */
function finite(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/** How wide the server's intervals are for a range. Hour: 5 min (the chart's own buckets). Today and 7 days: 1 h. */
export function bucketSeconds(range: RangeKey): number {
  return range === 'hour' ? 300 : 3600;
}

/**
 * Charts from the server's history intervals (`/api/history/buckets`), regrouped into the range's buckets
 * (one hour holds 12 five-minute buckets; a day holds 24 one-hour intervals). A bucket with no reading is null,
 * so the chart leaves a gap. Means are weighted by each interval's sample count.
 */
export function deriveSeries(rows: HistoryBucket[], buckets: Bucket[]): RangeSeries {
  const size = buckets.length;
  const zeros = () => Array<number>(size).fill(0);
  const sums = new Map<MeanField, { sum: number[]; weight: number[] }>();
  const fields: MeanField[] = ['score', 'temperature_c', 'humidity_percent', 'score_coverage_percent', 'fps', 'gyro_x', 'gyro_y', 'gyro_z'];
  for (const field of fields) sums.set(field, { sum: zeros(), weight: zeros() });
  const loudest = Array<number | null>(size).fill(null);
  const covered = zeros(), seated = zeros(), goodPosture = zeros(), postureSamples = zeros();
  for (const row of rows) {
    const index = bucketIndex(buckets, row.start * 1000);
    if (index < 0) continue;
    const samples = finite(row.samples) ?? 0;
    for (const field of fields) {
      const value = finite(row[field]);
      if (value == null || samples <= 0) continue;
      const total = sums.get(field)!;
      total.sum[index]! += value * samples;
      total.weight[index]! += samples;
    }
    const noise = finite(row.noise_dbfs_max);
    if (noise != null) loudest[index] = Math.max(loudest[index] ?? -Infinity, noise);
    covered[index]! += finite(row.covered_seconds) ?? 0;
    seated[index]! += finite(row.occupied_seconds) ?? 0;
    const share = finite(row.good_posture_share), observed = finite(row.posture_samples) ?? 0;
    if (share != null && observed > 0) {
      goodPosture[index]! += share * observed;
      postureSamples[index]! += observed;
    }
  }
  const mean = (field: MeanField) => {
    const total = sums.get(field)!;
    return inSeries(buckets, total.sum.map((sum, i) => total.weight[i]! > 0 ? sum / total.weight[i]! : null));
  };
  return {
    sitting: inSeries(buckets, buckets.map((_, i) => covered[i]! > 0 ? seated[i]! / 60 : null)),
    posture: inSeries(buckets, buckets.map((_, i) => postureSamples[i]! > 0 ? goodPosture[i]! / postureSamples[i]! * 100 : null)),
    temperature: mean('temperature_c'),
    score: mean('score'),
    humidity: mean('humidity_percent'),
    noise: inSeries(buckets, loudest),
    occupancy: inSeries(buckets, buckets.map((_, i) => covered[i]! > 0 ? seated[i]! / covered[i]! * 100 : null)),
    coverage: mean('score_coverage_percent'),
    gyro: { x: mean('gyro_x'), y: mean('gyro_y'), z: mean('gyro_z') },
    fps: mean('fps'),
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
