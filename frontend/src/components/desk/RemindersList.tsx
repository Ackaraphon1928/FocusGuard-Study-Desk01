import type { DeskEvent } from '../../lib/types';
import { formatTime } from '../../lib/format';
import { recentReminders } from '../../lib/desk';
import { Card } from '../console';

export function RemindersList({ events }: { events: DeskEvent[] }) {
  const items = recentReminders(events, 5);
  return <Card className="grid content-start gap-3 p-5">
    <h2 className="text-base font-semibold">Recent reminders</h2>
    {items.length === 0
      ? <p className="m-0 text-sm text-muted-strong">No reminders yet.</p>
      : <ul className="m-0 list-none p-0">{items.map(event => <li key={event.id} className="flex items-baseline gap-4 border-t border-line py-2.5 first:border-t-0">
        <time dateTime={event.timestamp} className="type-time shrink-0 text-muted-strong">{formatTime(event.timestamp)}</time>
        <span className="min-w-0 text-sm leading-6">{event.message}</span>
      </li>)}</ul>}
  </Card>;
}
