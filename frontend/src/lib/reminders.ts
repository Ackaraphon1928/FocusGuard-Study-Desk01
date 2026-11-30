import type { ReminderKind } from '../components/console';
import type { DeskEvent } from './types';

interface ReminderCopy { kind: ReminderKind; title: string; body: string }

/** Backend `EventType` values (backend/events.py) that become a reminder card, with the words the student sees. */
export const REMINDER_COPY: Record<string, ReminderCopy> = {
  POSTURE_WARNING: { kind: 'posture', title: 'Sit back a little', body: 'You’ve been slouching for a while.' },
  LEAN_WARNING: { kind: 'posture', title: 'Sit back in the middle', body: 'You’ve been leaning to one side for a while.' },
  NOISE_WARNING: { kind: 'noise', title: 'It’s getting loud', body: 'It has been noisy at your desk for a while.' },
  WARM_WARNING: { kind: 'warm', title: 'It’s warm at your desk', body: 'A little fresh air might feel better.' },
  HUMIDITY_WARNING: { kind: 'humidity', title: 'The air feels off', body: 'The humidity at your desk is outside the comfortable range.' },
  BREAK_REMINDER: { kind: 'break', title: 'Time for a break', body: 'You’ve been sitting for a while. Stand up and stretch for a moment.' },
  EYE_BREAK_REMINDER: { kind: 'eye', title: 'Rest your eyes', body: 'Look at something far away for a moment.' },
};

/** The newest enforcement alert (the guardian’s buzzer rule firing) not in `skip`. */
export function pickEnforcement(events: DeskEvent[], skip: ReadonlySet<string>): DeskEvent | null {
  let best: DeskEvent | null = null;
  let bestTime = -Infinity;
  for (const event of events) {
    if (event.event_type !== 'ENFORCEMENT_ALERT' || skip.has(event.id)) continue;
    const time = Date.parse(event.timestamp);
    const value = Number.isNaN(time) ? -Infinity : time;
    if (best === null || value > bestTime) { best = event; bestTime = value; }
  }
  return best;
}

/** The newest event that is a reminder, not in `skip`. */
export function pickReminder(events: DeskEvent[], skip: ReadonlySet<string>): DeskEvent | null {
  let best: DeskEvent | null = null;
  let bestTime = -Infinity;
  for (const event of events) {
    if (!(event.event_type in REMINDER_COPY) || skip.has(event.id)) continue;
    const time = Date.parse(event.timestamp);
    const value = Number.isNaN(time) ? -Infinity : time;
    if (best === null || value > bestTime) { best = event; bestTime = value; }
  }
  return best;
}
