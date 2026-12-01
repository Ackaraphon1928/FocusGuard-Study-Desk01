import { z } from 'zod';
import type { DeskEvent, HistoryChartPoint } from './types';

// History charts only need these fields; older samples can lack newer sensors.
export function isHistoryPoint(value: unknown): value is HistoryChartPoint {
  if (!value || typeof value !== 'object') return false;
  const point = value as Record<string, unknown>;
  return typeof point.timestamp === 'string' && (point.mode === 'demo' || point.mode === 'hardware') &&
    typeof point.occupied === 'boolean' &&
    (point.posture === 'GOOD' || point.posture === 'SLOUCH' || point.posture === 'LEAN_FORWARD' || point.posture === 'LEAN_LEFT_RIGHT' || point.posture === 'NO_PERSON' || point.posture === 'UNKNOWN') &&
    (point.temperature_c === null || (typeof point.temperature_c === 'number' && Number.isFinite(point.temperature_c)));
}

const optionalNumber = z.number().nullable().optional();
const ratio = z.object({ GOOD: optionalNumber, SLOUCH: optionalNumber, LEAN_FORWARD: optionalNumber, LEAN_LEFT_RIGHT: optionalNumber });
const historySession = z.object({
  id: z.string(), mode: z.enum(['demo', 'hardware']), started_at: z.string(),
  started_epoch: z.number().optional(), state: z.string().optional(), sitting_seconds: z.number(),
  elapsed_seconds: z.number().optional(), duration_seconds: z.number().optional(),
  ended_at: z.string().optional(), window_end: z.string().optional(), breaks: z.number(),
  reportable: z.boolean().optional(), good_posture_percent: optionalNumber, average_score: optionalNumber,
  average_temperature: optionalNumber, noise_warning_seconds: optionalNumber, longest_sitting_seconds: optionalNumber,
  summary: z.union([z.string(), z.object({ text: z.string() })]).nullable().optional(),
  summary_source: z.string().optional(),
  structured_summary: z.object({
    posture: z.object({ ratio: ratio.nullable().optional() }).optional(),
    environment: z.object({ noise_avg_dbfs: optionalNumber }).optional(),
    movement: z.object({ coverage: optionalNumber, episode_count: optionalNumber, moving_seconds: optionalNumber }).optional(),
  }).nullable().optional(),
});
export type HistorySession = z.infer<typeof historySession>;

export function isStudySession(value: unknown): value is HistorySession {
  return historySession.safeParse(value).success;
}

/** The events list shows these fields; the API may also return rows of another shape. */
export function isDeskEvent(value: unknown): value is DeskEvent {
  if (!value || typeof value !== 'object') return false;
  const event = value as Record<string, unknown>;
  return typeof event.id === 'string' && typeof event.event_type === 'string' && typeof event.timestamp === 'string' &&
    typeof event.severity === 'string' && typeof event.message === 'string';
}
