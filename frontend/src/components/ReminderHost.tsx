import { useEffect, useState } from 'react';
import { sendControl } from '../lib/actions-api';
import { isDeskEvent } from '../lib/events';
import { errorMessage } from '../lib/format';
import { useDesk, useDeskMutation } from '../lib/queries';
import { notifyError } from '../lib/toast';
import type { ControlAction } from '../lib/types';
import { ReminderCard } from './console';
import { REMINDER_COPY, pickReminder } from '../lib/reminders';

/**
 * Shows one ReminderCard at a time for warning events that appear AFTER the first state load.
 * "New" means the event id was not in the first state the page received, so a skewed desk clock cannot hide or replay reminders.
 * Dismissed ids are kept in memory only.
 * Information-only reminders dismiss themselves after REMINDER_AUTO_DISMISS_MS; the timer pauses while the
 * pointer or keyboard focus is on the card. The break reminder asks for a decision, so it stays.
 */
export const REMINDER_AUTO_DISMISS_MS = 10_000;

export function ReminderHost() {
  const desk = useDesk();
  const events = desk.data?.events.filter(isDeskEvent);
  const [baseline, setBaseline] = useState<ReadonlySet<string> | null>(null);
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(() => new Set());
  const [paused, setPaused] = useState(false);
  const breakMutation = useDeskMutation<ControlAction, unknown>(sendControl);

  if (baseline === null && events) setBaseline(new Set(events.map(event => event.id)));
  const event = baseline && events ? pickReminder(events, new Set([...baseline, ...dismissed])) : null;

  const dismiss = (id: string) => setDismissed(previous => new Set(previous).add(id));
  const startBreak = async (id: string) => {
    try { await breakMutation.mutateAsync('break'); dismiss(id); }
    catch (error) { notifyError(`Couldn’t start your break. ${errorMessage(error)}`); }
  };

  const eventId = event?.id;
  const autoDismiss = event !== null && event.event_type !== 'BREAK_REMINDER';
  useEffect(() => {
    if (eventId === undefined || !autoDismiss || paused) return;
    const timer = setTimeout(() => setDismissed(previous => new Set(previous).add(eventId)), REMINDER_AUTO_DISMISS_MS);
    return () => clearTimeout(timer);
  }, [eventId, autoDismiss, paused]);

  if (!event) return null;
  const copy = REMINDER_COPY[event.event_type]!;
  const isBreak = event.event_type === 'BREAK_REMINDER';
  return <div className="fixed inset-x-4 z-50 flex justify-center sm:inset-x-auto sm:right-6 sm:w-[26rem] sm:justify-end" style={{ bottom: 'var(--reminder-bottom)' }}
    onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}
    onFocus={() => setPaused(true)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setPaused(false); }}>
    <ReminderCard key={event.id} className="w-full" kind={copy.kind} title={copy.title} body={copy.body}
      actionLabel={isBreak ? 'Take a break' : 'Got it'} onAction={isBreak ? () => void startBreak(event.id) : () => dismiss(event.id)}
      secondaryLabel={isBreak ? 'Not now' : undefined} onSecondary={isBreak ? () => dismiss(event.id) : undefined} />
  </div>;
}
