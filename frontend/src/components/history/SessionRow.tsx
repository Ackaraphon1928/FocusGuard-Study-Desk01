import { ChevronRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Badge } from '../console';
import { durationWords, formatDay, formatNumber, formatTime } from '../../lib/format';
import type { HistorySession } from '../../lib/types';

/** One line of the session journal. The whole row is the link to the summary. */
export function SessionRow({ session }: { session: HistorySession }) {
  const seconds = session.elapsed_seconds ?? session.duration_seconds;
  const end = session.ended_at ?? session.window_end;
  const breaks = session.breaks;
  return <li>
    <Link to={`/history/${encodeURIComponent(session.id)}`} className="flex min-h-16 items-center gap-4 px-4 py-3 text-ink no-underline transition-colors hover:bg-sage-light sm:px-5">
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-semibold tabular-nums">{formatDay(session.started_at)} · {formatTime(session.started_at)}{end ? `–${formatTime(end)}` : ''}</span>
          {session.state !== 'ENDED' && <Badge tone="good" dot>In progress</Badge>}
          {session.reportable === false && <Badge tone="muted">Under a minute</Badge>}
        </span>
        <span className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-strong">
          <span className="tabular-nums">{durationWords(seconds)}</span>
          <span>Good posture <span className="tabular-nums">{session.good_posture_percent == null ? 'No reading' : `${formatNumber(session.good_posture_percent)} %`}</span></span>
          <span className="tabular-nums">{breaks} {breaks === 1 ? 'break' : 'breaks'}</span>
        </span>
      </span>
      <span className="shrink-0 text-right">
        {session.average_score == null
          ? <span className="text-sm text-muted-strong">No score</span>
          : <><span className="text-2xl font-semibold tabular-nums">{formatNumber(session.average_score)}</span><span className="block text-xs text-muted-strong">Score</span></>}
      </span>
      <ChevronRight aria-hidden className="size-5 shrink-0 text-muted-strong" />
    </Link>
  </li>;
}
