import type { DeskEvent } from './types';

/** Stored events can predate the current API schema; only display usable reminders. */
export function isDeskEvent(value: unknown): value is DeskEvent {
  if (!value || typeof value !== 'object') return false;
  const event = value as Record<string, unknown>;
  return typeof event.id === 'string' && typeof event.event_type === 'string' &&
    typeof event.timestamp === 'string' && typeof event.message === 'string' && typeof event.severity === 'string';
}
