import { Bell, Check, Clock3, Coffee, Droplets, PersonStanding, Thermometer, Volume2 } from 'lucide-react';
import { formatTime, humanize } from '../lib/format';
import type { DeskEvent } from '../lib/types';
import { cx } from './console';

function iconFor(event: DeskEvent) {
  const name = event.event_type;
  return (name.includes('POSTURE') || name.includes('LEAN')) ? PersonStanding
    : name.includes('WARM') ? Thermometer
    : name.includes('HUMIDITY') ? Droplets
    : name.includes('BREAK') ? Coffee
    : name.includes('SESSION') ? Clock3
    : name.includes('NOISE') ? Volume2
    : event.severity === 'info' ? Check
    : Bell;
}

const tones: Record<DeskEvent['severity'], string> = {
  info: 'bg-sage-light text-pine',
  warning: 'bg-warning-bg text-warning-ink-strong',
  critical: 'bg-danger-bg text-danger-ink',
};

/** The newest events, one row each: an icon, what happened and when. */
export function EventsList({ events, limit = 5 }: { events: DeskEvent[]; limit?: number }) {
  if (!events.length) return <p className="py-8 text-center text-sm text-muted-strong">Nothing yet. Reminders and desk events show up here.</p>;
  return <ul className="divide-y divide-line">{events.slice(0, limit).map(event => {
    const Icon = iconFor(event);
    return <li key={event.id} className="flex items-start gap-3 py-3">
      <span className={cx('mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg', tones[event.severity])}><Icon aria-hidden className="size-4" /></span>
      <span className="min-w-0 flex-1"><span className="block text-sm font-medium text-ink">{humanize(event.event_type)}</span><span className="mt-0.5 block text-xs leading-5 text-muted-strong">{event.message}</span></span>
      <time dateTime={event.timestamp} className="shrink-0 pt-0.5 text-xs tabular-nums text-muted-strong">{formatTime(event.timestamp)}</time>
    </li>;
  })}</ul>;
}
