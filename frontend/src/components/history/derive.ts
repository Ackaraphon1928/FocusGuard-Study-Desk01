import type { HistoryChartPoint, HistorySession } from '../../lib/types';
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

/** The backend returns at most this many points (the newest ones); see backend/API.md. */
export const HISTORY_POINT_LIMIT = 10000;
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
/** Readings further apart than this are not joined: the gap is real. */
const MAX_READING_GAP_MS = 5_000;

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

interface Sorted { time: number; weight: number; point: HistoryChartPoint }

/** Points in time order with the time each one stands for: until the next reading, up to 5 s; the last one counts 1 s. */
function weighted(points: HistoryChartPoint[]): Sorted[] {
  const sorted = points
    .map(point => ({ time: Date.parse(point.timestamp), point }))
    .filter(entry => Number.isFinite(entry.time))
    .sort((a, b) => a.time - b.time);
  return sorted.map((entry, index) => {
    const next = sorted[index + 1]?.time;
    const weight = next == null ? 1000 : Math.min(Math.max(next - entry.time, 0), MAX_READING_GAP_MS);
    return { ...entry, weight };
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
  /** Average microphone level per bucket, dBFS (uncalibrated, 0 or below). null where the mic gave nothing. */
  noise: SeriesPoint[];
  /** Share of the recorded time someone was at the desk per bucket, 0 to 100. null where nothing was recorded. */
  occupancy: SeriesPoint[];
  /** Average share of the score inputs that were available per bucket, 0 to 100. */
  coverage: SeriesPoint[];
  /** Average gyroscope speed per axis per bucket, °/s, direction ignored (opposite turns would cancel out in a plain average). */
  gyro: { x: SeriesPoint[]; y: SeriesPoint[]; z: SeriesPoint[] };
  /** Average frames per second of the local vision per bucket. null where the camera wasn't running. */
  fps: SeriesPoint[];
}

/** A finite number, or null: a missing or non-numeric field is a gap, never zero. */
function finite(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/** Per-bucket mean of one field. Readings without it are skipped; a bucket with none stays null. */
class Mean {
  private readonly sum: number[];
  private readonly count: number[];
  constructor(size: number) { this.sum = Array<number>(size).fill(0); this.count = Array<number>(size).fill(0); }
  add(index: number, value: number | null): void {
    if (value == null) return;
    this.sum[index]! += value;
    this.count[index]! += 1;
  }
  values(): Array<number | null> { return this.sum.map((sum, index) => this.count[index]! > 0 ? sum / this.count[index]! : null); }
}

/** Charts from the history points. A bucket with no reading is null, so the chart leaves a gap. */
export function deriveSeries(points: HistoryChartPoint[], buckets: Bucket[]): RangeSeries {
  const covered = buckets.map(() => 0);
  const seated = buckets.map(() => 0);
  const goodMs = buckets.map(() => 0);
  const observedMs = buckets.map(() => 0);
  const mean = () => new Mean(buckets.length);
  const temperature = mean(), score = mean(), humidity = mean(), noise = mean(), coverage = mean(), fps = mean();
  const gyroX = mean(), gyroY = mean(), gyroZ = mean();
  const absolute = (value: unknown) => { const number = finite(value); return number == null ? null : Math.abs(number); };
  for (const { time, weight, point } of weighted(points)) {
    const index = bucketIndex(buckets, time);
    if (index < 0) continue;
    covered[index]! += weight;
    if (point.occupied) {
      seated[index]! += weight;
      // Posture counts only while someone sits and the camera could read it: UNKNOWN and NO_PERSON are not observations.
      if (point.posture !== 'UNKNOWN' && point.posture !== 'NO_PERSON') {
        observedMs[index]! += weight;
        if (point.posture === 'GOOD') goodMs[index]! += weight;
      }
    }
    temperature.add(index, finite(point.temperature_c));
    score.add(index, finite(point.score));
    humidity.add(index, finite(point.humidity_percent));
    noise.add(index, finite(point.noise_dbfs));
    coverage.add(index, finite(point.score_coverage_percent));
    fps.add(index, finite(point.fps));
    gyroX.add(index, absolute(point.gyro_x));
    gyroY.add(index, absolute(point.gyro_y));
    gyroZ.add(index, absolute(point.gyro_z));
  }
  return {
    sitting: inSeries(buckets, buckets.map((_, i) => covered[i]! > 0 ? seated[i]! / MINUTE : null)),
    posture: inSeries(buckets, buckets.map((_, i) => observedMs[i]! > 0 ? goodMs[i]! / observedMs[i]! * 100 : null)),
    temperature: inSeries(buckets, temperature.values()),
    score: inSeries(buckets, score.values()),
    humidity: inSeries(buckets, humidity.values()),
    noise: inSeries(buckets, noise.values()),
    occupancy: inSeries(buckets, buckets.map((_, i) => covered[i]! > 0 ? seated[i]! / covered[i]! * 100 : null)),
    coverage: inSeries(buckets, coverage.values()),
    gyro: { x: inSeries(buckets, gyroX.values()), y: inSeries(buckets, gyroY.values()), z: inSeries(buckets, gyroZ.values()) },
    fps: inSeries(buckets, fps.values()),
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

/**
 * Minutes at the desk per bucket from saved sessions: a session's sitting time is spread over its
 * start–end window in proportion to the overlap. Used when the history list was cut off at its point limit.
 * null where no session touched the bucket.
 */
export function sittingFromSessions(sessions: HistorySession[], buckets: Bucket[]): SeriesPoint[] {
  const minutes: Array<number | null> = buckets.map(() => null);
  for (const session of sessions) {
    const window = sessionWindow(session);
    if (!window) continue;
    const span = Math.max(window.end - window.start, 1);
    buckets.forEach((bucket, index) => {
      const overlap = Math.min(window.end, bucket.end) - Math.max(window.start, bucket.start);
      if (overlap <= 0 && !(window.start === window.end && window.start >= bucket.start && window.start < bucket.end)) return;
      const share = Math.max(overlap, 0) / span;
      minutes[index] = (minutes[index] ?? 0) + session.sitting_seconds * share / 60;
    });
  }
  return inSeries(buckets, minutes);
}

export function totalMinutes(points: SeriesPoint[]): number | null {
  const values = points.map(point => point.value).filter((value): value is number => value != null);
  return values.length ? values.reduce((sum, value) => sum + value, 0) : null;
}
