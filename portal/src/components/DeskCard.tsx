import { Link } from 'react-router-dom';
import type { DeviceStatus } from '../client';
import { ACTIVITY_TEXT, workedSeconds } from '../lib/assignments';
import { formatClock } from '../lib/time';
import { LedgerBar } from './LedgerBar';
import { StateChip } from './StateChip';
import { Badge, Card, ErrorNotice } from './ui';

/** The desk on Home: online state, what is running and the ledger so far. */
export function DeskCard({ studentName, status, timezone, expectedMinutes }: { studentName: string; status: DeviceStatus; timezone: string; expectedMinutes?: number }) {
  const { current } = status;
  const offline = !status.online;
  const worked = current ? Math.floor(workedSeconds(current.totals) / 60) : 0;
  const body = <>
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-base font-semibold">{studentName}’s desk</span>
      {offline
        ? <Badge tone="muted">{status.last_seen ? `Offline since ${formatClock(status.last_seen, timezone)}` : 'Not seen yet'}</Badge>
        : <Badge dot>Online</Badge>}
      <span className="grow" />
      {current && <StateChip state={current.state} label={current.provisional ? 'Overdue (desk offline)' : undefined} />}
    </div>
    {current
      ? <>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="font-display text-[22px] leading-7 font-bold">{current.title}</span>
            <span className="text-[15px] font-semibold text-muted-strong tabular-nums">{expectedMinutes ? `${worked} of ${expectedMinutes} min` : `${worked} min`}</span>
          </div>
          <LedgerBar totals={current.totals} showLegend={false} />
          {current.current_label && <p className="m-0 text-sm text-muted-strong">Now: {ACTIVITY_TEXT[current.current_label]}</p>}
          <span className="text-[13px] font-semibold text-pine">Open live view</span>
        </>
      : <p className="m-0 text-sm text-muted-strong">{offline ? 'Nothing is running that we know of.' : 'Nothing is running right now.'}</p>}
  </>;
  return <div className="grid gap-3">
    {offline && <ErrorNotice>The desk is offline. It keeps recording on its own and sends everything when it reconnects.</ErrorNotice>}
    {status.health?.clock_synced === false && <ErrorNotice tone="info">The desk’s clock hasn’t synced yet, so scheduled assignments won’t start by themselves. {studentName} can still press Start.</ErrorNotice>}
    {current
      ? <Link to={`/assignments/${current.assignment_id}/live`} className="block rounded-2xl text-ink no-underline"><Card className="grid gap-3 p-4 hover:bg-sage-light sm:p-5">{body}</Card></Link>
      : <Card className="grid gap-3 p-4 sm:p-5">{body}</Card>}
  </div>;
}
