import { useState } from 'react';
import type { TimelineItem } from '../client';
import { formatClock } from '../lib/time';
import { Button, Card } from './ui';

/** The activity timeline as plain text, newest first. Long lists start collapsed. */
export function Timeline({ items, timezone, limit = 6, title }: { items: TimelineItem[]; timezone: string; limit?: number; title?: string }) {
  const [all, setAll] = useState(false);
  const sorted = [...items].sort((a, b) => b.ts.localeCompare(a.ts));
  const shown = all ? sorted : sorted.slice(0, limit);
  return <Card className="grid gap-1 p-4 sm:p-5">
    {title && <h2 className="m-0 mb-2 text-base font-semibold">{title}</h2>}
    {sorted.length === 0
      ? <p className="m-0 text-sm text-muted-strong">Nothing has been checked yet. Checks show here as the desk makes them.</p>
      : <ul className="m-0 grid list-none gap-0 p-0">
          {shown.map((item, index) => <li key={`${item.ts}-${index}`} className="flex gap-3 border-b border-line py-2.5 text-sm leading-6 last:border-b-0">
            <span className="type-time w-12 shrink-0 text-muted-strong">{formatClock(item.ts, timezone)}</span>
            <span className="min-w-0">{item.text}</span>
          </li>)}
        </ul>}
    {sorted.length > limit && <Button variant="ghost" className="justify-self-start" onClick={() => setAll(value => !value)}>{all ? 'Show fewer' : `Show all ${sorted.length}`}</Button>}
  </Card>;
}
