import { Bell, Check, Clock3, Coffee, Droplets, PersonStanding, Thermometer, Volume2 } from 'lucide-react';
import { formatDay, formatTime, humanize } from '../lib/format';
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

interface Props {
  events: DeskEvent[];
  limit?: number;
  /** Put the day before the time, for lists that span more than one day. */
  showDay?: boolean;
  emptyText?: string;
}

/** The newest events, one row each: an icon, what happened and when. A beep that the desk sounded (hardware mode) is marked "Buzzer". */
export function EventsList({ events, limit = 5, showDay = false, emptyText = 'Nothing yet. Reminders and desk events show up here.' }: Props) {
  if (!events.length) return <p className="py-8 text-center text-sm text-muted-strong">{emptyText}</p>;
  return <ul className="divide-y divide-line">{events.slice(0, limit).map(event => {
    const Icon = iconFor(event);
    return <li key={event.id} className="flex items-start gap-3 py-3">
      <span className={cx('mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg', tones[event.severity])}><Icon aria-hidden className="size-4" /></span>
      <span className="min-w-0 flex-1"><span className="block text-sm font-medium text-ink">{humanize(event.event_type)}{event.beep && event.mode === 'hardware' && <span className="ml-2 rounded-full bg-warning-bg px-2 py-0.5 align-middle text-xs font-normal text-warning-ink-strong">Buzzer</span>}</span><span className="mt-0.5 block text-xs leading-5 text-muted-strong">{event.message}</span></span>
      <time dateTime={event.timestamp} className="shrink-0 pt-0.5 text-right text-xs tabular-nums text-muted-strong">{showDay && <>{formatDay(event.timestamp)}<br /></>}{formatTime(event.timestamp)}</time>
    </li>;
  })}</ul>;
}
