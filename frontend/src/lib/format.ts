import type { Posture } from './types';

export function formatNumber(value: number | null | undefined, digits = 0): string {
  return value == null || !Number.isFinite(value) ? '—' : value.toFixed(digits);
}

export function clamp(value: number, min = 0, max = 100): number {
  return Math.max(min, Math.min(max, Number.isFinite(value) ? value : min));
}

export function formatDuration(seconds: number | undefined | null): string {
  const n = Math.max(0, Math.floor(seconds ?? 0));
  return [Math.floor(n / 3600), Math.floor(n % 3600 / 60), n % 60].map(v => String(v).padStart(2, '0')).join(':');
}

export function shortDuration(seconds: number | undefined | null): string {
  const n = Math.max(0, Math.floor(seconds ?? 0));
  return n >= 3600 ? `${Math.floor(n / 3600)}h ${Math.floor(n % 3600 / 60)}m` : `${Math.floor(n / 60)}m ${n % 60}s`;
}

export function formatTime(value: string | number | null | undefined): string {
  if (value == null) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
}

export function formatDate(value: string | number | null | undefined): string {
  if (value == null) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

/** "Mon 1 Dec": the day a session or reading belongs to. */
export function formatDay(value: string | number | null | undefined): string {
  if (value == null) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
}

/** "1 h 12 min", "40 min", "45 s": a length of time in plain words. Null or negative reads as "No reading". */
export function durationWords(seconds: number | undefined | null): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return 'No reading';
  const n = Math.round(seconds);
  if (n < 60) return `${n} s`;
  const hours = Math.floor(n / 3600);
  const minutes = Math.floor(n % 3600 / 60);
  return hours ? (minutes ? `${hours} h ${minutes} min` : `${hours} h`) : `${minutes} min`;
}

export function humanize(value: string | null | undefined): string {
  return String(value ?? 'unknown').toLowerCase().replaceAll('_', ' ').replace(/^\w/, c => c.toUpperCase());
}

export function postureLabel(posture: Posture | undefined): string {
  return ({ GOOD: 'Upright', SLOUCH: 'Slouching', LEAN_FORWARD: 'Leaning in', LEAN_LEFT_RIGHT: 'Side lean', NO_PERSON: 'Away', UNKNOWN: 'Unavailable' } as const)[posture ?? 'UNKNOWN'];
}

/** The six fixed posture labels in plain words, as the student sees them. UNKNOWN is never a warning. */
export const postureWords: Record<Posture, string> = {
  GOOD: 'Good posture',
  SLOUCH: 'Slouching',
  LEAN_FORWARD: 'Leaning forward',
  LEAN_LEFT_RIGHT: 'Leaning to the side',
  NO_PERSON: 'Nobody in view',
  UNKNOWN: 'Not sure right now',
};

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong. Please try again.';
}
