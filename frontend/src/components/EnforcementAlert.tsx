import { useState } from 'react';
import { BellRing } from 'lucide-react';
import { isDeskEvent } from '../lib/events';
import { useDesk } from '../lib/queries';
import { pickEnforcement } from '../lib/reminders';
import { Button } from './console';

/**
 * The overlay for an enforcement alert: the guardian's rule fired after two agreeing off-task checks.
 * It appears only for alerts that arrive AFTER the first state load (same baseline rule as reminders),
 * says what the buzzer said, and stays until the student dismisses it.
 */
export function EnforcementAlert() {
  const desk = useDesk();
  const events = desk.data?.events.filter(isDeskEvent);
  const [baseline, setBaseline] = useState<ReadonlySet<string> | null>(null);
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(() => new Set());

  if (baseline === null && events) setBaseline(new Set(events.map(event => event.id)));
  const event = baseline && events ? pickEnforcement(events, new Set([...baseline, ...dismissed])) : null;
  if (!event) return null;

  return <div className="fixed inset-0 z-60 grid place-items-center bg-ink/40 p-4">
    <div role="alertdialog" aria-modal="true" aria-labelledby="enforcement-title" aria-describedby="enforcement-message"
      className="grid w-full max-w-md justify-items-center gap-4 rounded-2xl border border-warning-line bg-surface p-8 text-center text-ink shadow-dialog">
      <span className="grid size-14 place-items-center rounded-full bg-warning-bg text-warning-ink-strong"><BellRing aria-hidden className="size-7" /></span>
      <h2 id="enforcement-title" className="text-xl font-semibold tracking-tight">Time to refocus</h2>
      <p id="enforcement-message" className="m-0 text-base leading-7 text-muted-strong">{event.message}</p>
      <Button touch onClick={() => setDismissed(previous => new Set(previous).add(event.id))}>Okay, back to work</Button>
    </div>
  </div>;
}
