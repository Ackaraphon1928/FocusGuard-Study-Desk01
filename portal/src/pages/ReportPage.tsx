import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import type { HandinVerdict, LedgerCategory, WindowSummary } from '../client';
import { getHandinOptions, getReportOptions } from '../client/@tanstack/react-query.gen';
import { DecisionBar } from '../components/DecisionBar';
import { EvidenceStrip } from '../components/EvidenceStrip';
import { HandinPanel } from '../components/HandinPanel';
import { LedgerBar } from '../components/LedgerBar';
import { StateChip } from '../components/StateChip';
import { Timeline } from '../components/Timeline';
import { Button, Card, ErrorNotice, LoadingState } from '../components/ui';
import { isNotFound } from '../lib/api';
import { LEDGER_CLASSES, formatMinutes, kindLabel, ledgerSeconds, reasonText } from '../lib/assignments';
import { useHousehold } from '../lib/household';
import { formatClock, formatDay } from '../lib/time';
import { NotFoundPage } from './NotFoundPage';

const REPORT_PENDING = 'Your report is being prepared.';
const NO_READING = 'No reading';
const minutes = (seconds: number) => `${Math.round(seconds / 60)} min`;

function ReportHandin({ handinId, verdict }: { handinId: string; verdict: HandinVerdict }) {
  const download = useQuery({
    ...getHandinOptions({ path: { handinId } }),
    enabled: verdict.method !== 'mark_done',
    staleTime: 8 * 60_000,
  });
  return <HandinPanel verdict={verdict} files={download.data?.files} loadingFiles={verdict.method !== 'mark_done' && download.isPending} />;
}

function Row({ label, swatch, value, note }: { label: string; swatch?: LedgerCategory; value: string; note?: string }) {
  return <tr className="border-b border-line last:border-b-0">
    <th scope="row" className="py-3 pr-3 text-left align-top text-[15px] font-normal">
      {swatch && <span aria-hidden className={`mr-2 inline-block size-2.5 rounded-full align-baseline ${LEDGER_CLASSES[swatch]}`} />}{label}
    </th>
    <td className="py-3 text-right align-top text-[15px] font-semibold tabular-nums">
      {value}{note && <small className="block text-xs font-normal text-muted-strong">{note}</small>}
    </td>
  </tr>;
}

function LedgerTable({ window }: { window: WindowSummary }) {
  const seconds = ledgerSeconds(window.totals);
  const reasons = Object.entries(window.totals.unverified_by_reason)
    .filter(([, value]) => value > 0).sort((a, b) => b[1] - a[1])
    .map(([reason, value]) => `${formatMinutes(value)} ${reasonText(reason as Parameters<typeof reasonText>[0])}`).join(', ');
  const { conditions } = window;
  const room = conditions.temperature_c_avg == null ? NO_READING : `${conditions.temperature_c_avg.toFixed(1)} °C`;
  const noise = conditions.noise_dbfs_avg == null ? undefined : `noise ${conditions.noise_dbfs_avg.toFixed(0).replace('-', '−')} dBFS avg (relative)`;
  return <table className="w-full border-collapse"><tbody>
    <Row swatch="on_task" label="On task" value={minutes(seconds.on_task)} />
    <Row swatch="screen" label="Screen" value={minutes(seconds.screen)} note="content not checked" />
    <Row swatch="off_task" label="Off task" value={minutes(seconds.off_task)} />
    <Row swatch="break" label="Break" value={minutes(seconds.break)} />
    <Row swatch="unverified" label="Unverified" value={minutes(seconds.unverified)} note={reasons || undefined} />
    <Row label="Paused / offline" value={`${Math.round(seconds.paused / 60)} / ${Math.round(seconds.offline / 60)} min`} />
    <Row label="Phone parked" value={minutes(window.phone_parked_seconds)} />
    <Row label="Room" value={room} note={noise} />
    <Row label="Posture" value={conditions.posture_good_ratio == null ? NO_READING : `${Math.round(conditions.posture_good_ratio * 100)}% good`} note={conditions.posture_good_ratio == null ? undefined : 'of the time posture could be read'} />
  </tbody></table>;
}

/** P-08: the ledger, the timeline and the guardian's decision. */
export function ReportPage() {
  const { assignmentId = '' } = useParams();
  const { student, timezone } = useHousehold();
  const report = useQuery({
    ...getReportOptions({ path: { assignmentId } }),
    refetchInterval: query => query.state.data && !query.state.data.narrative ? 5000 : false,
  });
  if (isNotFound(report.error)) return <NotFoundPage />;
  if (report.isPending) return <LoadingState variant="report" />;
  if (report.isError) {
    return <ErrorNotice tone="danger" action={<Button variant="secondary" onClick={() => { void report.refetch(); }}>Try again</Button>}>We couldn’t load this report. Check your connection and try again.</ErrorNotice>;
  }

  const { assignment, windows, timeline, handin, narrative, evidence } = report.data;
  const state = assignment.state ?? 'SCHEDULED';
  const latest = [...windows].sort((a, b) => a.attempt - b.attempt).at(-1);
  const handinId = handin?.handin_id ?? latest?.handin_id ?? null;
  const when = latest
    ? `${formatDay(latest.started_at, timezone)} ${formatClock(latest.started_at, timezone)}–${formatClock(latest.ended_at, timezone)}`
    : `${formatDay(assignment.start_after, timezone)} ${formatClock(assignment.start_after, timezone)}–${formatClock(assignment.due_by, timezone)}`;
  const summaryTitle = narrative?.persona === 'asian_parent' ? 'Summary · Asian Parent Mode' : 'Summary';

  return <div className="grid gap-5">
    <div className="grid gap-1.5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="type-display-m m-0">{assignment.title}</h1>
        <StateChip state={state} />
      </div>
      <p className="m-0 text-sm text-muted-strong">{kindLabel(assignment.kind)} · {when} · {student.display_name}</p>
    </div>

    {handin && handinId
      ? <ReportHandin handinId={handinId} verdict={handin} />
      : assignment.kind === 'homework' && <HandinPanel verdict={null} />}

    <Card className="grid gap-4 p-4 sm:p-5">
      <h2 className="m-0 text-base font-semibold">Time breakdown</h2>
      {latest
        ? <><LedgerBar totals={latest.totals} showLegend={false} /><LedgerTable window={latest} /></>
        : <p className="m-0 text-sm text-muted-strong">No time was recorded for this assignment.</p>}
    </Card>

    <Timeline items={timeline} timezone={timezone} title="Timeline" />
    <EvidenceStrip photos={evidence} timezone={timezone} />

    <section aria-label={summaryTitle}><Card className="grid gap-2 p-4 sm:p-5">
      <h2 className="m-0 text-base font-semibold">{summaryTitle}</h2>
      {narrative
        ? <>
            <p className="m-0 text-sm leading-7">{narrative.text}</p>
            {narrative.cousin_line && <p className="m-0 text-sm leading-7">{narrative.cousin_line}</p>}
            {narrative.footnote && <p className="m-0 text-xs text-muted-strong">{narrative.footnote}</p>}
          </>
        : <p className="m-0 text-sm text-muted-strong">{REPORT_PENDING}</p>}
    </Card></section>

    {state === 'SUBMITTED' && handinId && <DecisionBar key={handinId} handinId={handinId} timezone={timezone} studentName={student.display_name} />}
  </div>;
}
