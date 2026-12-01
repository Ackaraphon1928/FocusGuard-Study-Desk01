import { ArrowLeft, PenLine } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { Button, Card, EmptyState, LoadingState, buttonClasses } from '../components/console';
import { ApiError } from '../lib/api';
import { writeSessionSummary } from '../lib/actions-api';
import { durationWords, errorMessage, formatDay, formatNumber, formatTime } from '../lib/format';
import { isStudySession } from '../lib/history-records';
import { useDeskMutation, useQueryErrorToast, useSession } from '../lib/queries';
import { notifyError } from '../lib/toast';
import type { HistorySession } from '../lib/types';

const NO_READING = 'No reading';

function summaryText(session: HistorySession): string | null {
  const value: unknown = session.summary;
  if (typeof value === 'string' && value.trim()) return value;
  return value && typeof value === 'object' && 'text' in value && typeof value.text === 'string' && value.text.trim() ? value.text : null;
}

function percent(value: number | null | undefined, digits = 0): string {
  return value == null ? NO_READING : `${formatNumber(value, digits)} %`;
}

function share(fraction: number | null | undefined): string {
  return percent(fraction == null ? null : fraction * 100);
}

function BackLink() {
  return <Link to="/history" className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-pine no-underline hover:underline"><ArrowLeft aria-hidden className="size-4" />My history</Link>;
}

export function SessionSummaryPage() {
  const { id = '' } = useParams();
  const query = useSession(id);
  const missing = query.error instanceof ApiError && query.error.status === 404;
  useQueryErrorToast({ isError: query.isError && !missing, error: query.error, refetch: query.refetch }, 'Couldn’t load this session.');

  if (missing) {
    return <div className="space-y-6"><BackLink /><EmptyState title="This session isn’t on this desk." description="It may have been removed, or it was recorded on another desk." action={<Link to="/history" className={buttonClasses({ variant: 'secondary', touch: true })}>Back to My history</Link>} /></div>;
  }
  if (!query.data) {
    return <div className="space-y-6"><BackLink />{query.isError ? <EmptyState title="This session didn’t load" description="Try again in a moment." action={<Button variant="secondary" touch onClick={() => void query.refetch()}>Try again</Button>} /> : <LoadingState variant="session" />}</div>;
  }
  if (!isStudySession(query.data)) {
    return <div className="space-y-6"><BackLink /><EmptyState title="This older session can’t be displayed" description="It is still stored on the desk and can be exported from My history." /></div>;
  }
  return <SessionSummary session={query.data} />;
}

function SessionSummary({ session }: { session: HistorySession }) {
  const write = useDeskMutation<string, unknown>(writeSessionSummary);
  const end = session.ended_at ?? session.window_end;
  const text = summaryText(session);
  const structured = session.structured_summary;
  const ratio = structured?.posture?.ratio;
  const movement = structured?.movement;
  const noise = structured?.environment?.noise_avg_dbfs;

  async function writeSummary() {
    try { await write.mutateAsync(session.id); }
    catch (error) { notifyError(errorMessage(error), { label: 'Try again', onAction: () => { void writeSummary(); } }); }
  }

  const rows: Array<[string, string]> = [
    ['Time at the desk', durationWords(session.elapsed_seconds ?? session.duration_seconds)],
    ['Sitting', durationWords(session.sitting_seconds)],
    ['Breaks taken', String(session.breaks)],
    ['Good posture', percent(session.good_posture_percent)],
    ['Average conditions score', session.average_score == null ? NO_READING : `${formatNumber(session.average_score)} / 100`],
    ['Average temperature', session.average_temperature == null ? NO_READING : `${formatNumber(session.average_temperature, 1)} °C`],
    ['Noise-warning time', durationWords(session.noise_warning_seconds)],
    ['Longest sitting', durationWords(session.longest_sitting_seconds)],
  ];

  return <div className="space-y-6">
    <BackLink />
    <h1 className="font-display text-3xl font-bold tracking-tight tabular-nums">{formatDay(session.started_at)}, {formatTime(session.started_at)}–{end ? formatTime(end) : 'now'}</h1>

    <Card className="p-5 sm:p-6">
      <dl className="grid gap-x-8 gap-y-1 sm:grid-cols-2">
        {rows.map(([label, value]) => <div key={label} className="flex min-h-11 items-baseline justify-between gap-4 border-b border-line py-2"><dt className="text-sm text-muted-strong">{label}</dt><dd className="text-right text-sm font-semibold tabular-nums">{value}</dd></div>)}
      </dl>
    </Card>

    {structured && <Card className="p-5 sm:p-6">
      <h2 className="text-base font-semibold">From the session totals</h2>
      <dl className="mt-3 grid gap-x-8 gap-y-1 sm:grid-cols-2">
        {([
          ['Posture split', ratio ? `Good ${share(ratio.GOOD)} · slouch ${share(ratio.SLOUCH)} · forward ${share(ratio.LEAN_FORWARD)} · side ${share(ratio.LEAN_LEFT_RIGHT)}` : NO_READING],
          ['Average noise', noise == null ? NO_READING : `${formatNumber(noise, 1)} dBFS · relative`],
          ['Chair movement', movement && movement.coverage != null && movement.episode_count != null && movement.moving_seconds != null ? `${movement.episode_count} episodes · moving ${durationWords(movement.moving_seconds)}` : NO_READING],
        ] satisfies Array<[string, string]>).map(([label, value]) => <div key={label} className="flex min-h-11 items-baseline justify-between gap-4 border-b border-line py-2 sm:col-span-2"><dt className="text-sm text-muted-strong">{label}</dt><dd className="text-right text-sm font-semibold tabular-nums">{value}</dd></div>)}
      </dl>
    </Card>}

    <Card className="p-5 sm:p-6">
      <h2 className="text-base font-semibold">Looking back</h2>
      {text
        ? <>
          <p className="mt-3 max-w-prose whitespace-pre-line text-sm leading-7">{text}</p>
          <p className="mt-3 text-xs text-muted-strong">{session.summary_source && session.summary_source !== 'local' ? 'Summary written with cloud AI from session totals' : 'Summary written on this desk'}</p>
        </>
        : <>
          <p className="mt-3 max-w-prose text-sm leading-7 text-muted-strong">There’s no summary for this session yet.</p>
          <Button className="mt-4" touch disabled={write.isPending} onClick={() => void writeSummary()}><PenLine aria-hidden />{write.isPending ? 'Writing…' : 'Write a summary'}</Button>
        </>}
    </Card>
  </div>;
}
