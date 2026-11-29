import type { HistoryPoint, OccupancyInput, Posture, ScoreComponent, VisionSource } from './types';

export type HistoryMetric = 'score' | 'noise_dbfs' | 'temperature_c' | 'humidity_percent' | 'rotation_rate' | 'accel_dyn_g';

export const historyMetrics: { key: HistoryMetric; label: string; unit: string; color: string; digits: number }[] = [
  { key: 'score', label: 'Study Condition Score', unit: '/ 100', color: '#537b50', digits: 1 },
  { key: 'noise_dbfs', label: 'Sound level (uncalibrated)', unit: 'dBFS', color: '#92663f', digits: 1 },
  { key: 'temperature_c', label: 'Temperature', unit: '°C', color: '#a76248', digits: 1 },
  { key: 'humidity_percent', label: 'Humidity', unit: '% RH', color: '#577b94', digits: 1 },
  { key: 'rotation_rate', label: 'Gyroscope rotation rate', unit: '°/s', color: '#795f94', digits: 1 },
  { key: 'accel_dyn_g', label: 'Dynamic acceleration', unit: 'g', color: '#3b8270', digits: 3 },
];

export const scoreFactors = [
  { key: 'noise', label: 'Noise', target: '−50 dBFS or quieter (provisional)' },
  { key: 'temperature', label: 'Temperature', target: '23–27 °C' },
  { key: 'humidity', label: 'Humidity', target: '40–60% RH' },
  { key: 'posture', label: 'Posture', target: 'Upright (GOOD)' },
] as const satisfies ReadonlyArray<{ key: ScoreComponent; label: string; target: string }>;

export function occupancyLabel(occupied: OccupancyInput | undefined): string {
  if (occupied === 1) return 'Desk occupied';
  if (occupied === 0) return 'Desk empty';
  return 'Occupancy unknown';
}

type Gyroscope = { gyro_x?: number | null; gyro_y?: number | null; gyro_z?: number | null };

export function rotationRate({ gyro_x: x, gyro_y: y, gyro_z: z }: Gyroscope): number | null {
  if (x == null || y == null || z == null) return null;
  const rate = Math.hypot(x, y, z);
  return Number.isFinite(rate) ? rate : null;
}

export function recordedScore(point: HistoryPoint): number | null {
  // A score counts only while the chair (or camera fallback) reported the desk occupied.
  if (point.occupancy_input === 0) return null;
  if (point.occupancy_input === 1 || point.occupied) return point.score;
  return null;
}

export const postureNames: Record<Posture, string> = {
  GOOD: 'Upright',
  SLOUCH: 'Slouch',
  LEAN_FORWARD: 'Forward lean',
  LEAN_LEFT_RIGHT: 'Side lean',
  NO_PERSON: 'No person in frame',
  UNKNOWN: 'Unknown pose',
};

export const visionSourceNames: Record<VisionSource, string> = {
  pc_camera: 'PC camera',
  hardware_camera: 'Desk camera',
  simulated: 'Simulated',
};

/** History postures are already sanitized by the engine: low-confidence or stale vision is UNKNOWN. */
export function recordedPosture(point: HistoryPoint): Posture {
  return point.posture;
}

export type OccupancyTrack = 'occupied' | 'empty' | 'unknown' | 'gap';
export type PostureTrack = Posture | 'gap';
export type ObservationSegment<T extends string> = { start: number; end: number; value: T; source: VisionSource | null };

function append<T extends string>(series: ObservationSegment<T>[], segment: ObservationSegment<T>) {
  const previous = series.at(-1);
  if (previous && previous.end === segment.start && previous.value === segment.value && previous.source === segment.source) {
    previous.end = segment.end;
  } else {
    series.push(segment);
  }
}

export function observationTimeline(points: HistoryPoint[]) {
  const sorted = points.map(point => ({ point, start: Date.parse(point.timestamp) }))
    .filter(({ start }) => Number.isFinite(start))
    .sort((a, b) => a.start - b.start);
  const occupancy: ObservationSegment<OccupancyTrack>[] = [];
  const camera: ObservationSegment<PostureTrack>[] = [];
  sorted.forEach(({ point, start }, index) => {
    const next = sorted[index + 1]?.start ?? start + 1000;
    if (next <= start) return;
    const end = next - start > 5000 ? start + 1000 : next;
    const occupied = point.occupancy_input;
    const source = point.vision_source ?? (point.mode === 'demo' ? 'simulated' : 'hardware_camera');
    append(occupancy, { start, end, value: occupied === 1 ? 'occupied' : occupied === 0 ? 'empty' : 'unknown', source: null });
    append(camera, { start, end, value: recordedPosture(point), source });
    if (end < next) {
      append(occupancy, { start: end, end: next, value: 'gap', source: null });
      append(camera, { start: end, end: next, value: 'gap', source: null });
    }
  });
  return { occupancy, camera, start: sorted[0]?.start, end: sorted.at(-1)?.start };
}
