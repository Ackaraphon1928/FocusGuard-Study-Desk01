import { useMemo, useState, type ReactNode } from 'react';
import { Download } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { EventsList } from '../components/EventsList';
import { Card, EmptyState, ErrorNotice, LoadingState, buttonClasses, cx } from '../components/console';
import { SeriesChart } from '../components/charts/SeriesChart';
import { SegmentedControl } from '../components/settings/SegmentedControl';
import { SessionRow } from '../components/history/SessionRow';
import { bucketSeconds, deriveSeries, makeBuckets, parseRange, rangeMinutes, ranges, sessionInRange, totalMinutes, type RangeKey, type RangeSeries } from '../components/history/derive';
import { exportUrl } from '../lib/api';
import { durationWords } from '../lib/format';
import { isDeskEvent, isStudySession } from '../lib/history-records';
import { EVENTS_LIMIT, useDesk, useEvents, useHistoryBuckets, useQueryErrorToast, useSessions } from '../lib/queries';
import type { DataMode } from '../lib/types';

export function HistoryPage() {
  const desk = useDesk();
  if (!desk.data) {
    return <><h1 className="font-display text-3xl font-bold tracking-tight">My history</h1>{desk.isError ? <EmptyState title="Your history isn’t loading yet" description="The desk service can’t be reached. This page fills in once it is." /> : <LoadingState />}</>;
  }
  return <HistoryView key={desk.data.mode} mode={desk.data.mode} autoSession={desk.data.settings.auto_session} />;
}

function HistoryView({ mode, autoSession }: { mode: DataMode; autoSession: boolean }) {
  const [params, setParams] = useSearchParams();
  const range = parseRange(params.get('range'));
  // The time the page opened. Today's request length and the buckets are built from it (and from the newest reading).
  const [openedAt] = useState(() => Date.now());
  const minutes = rangeMinutes(range, openedAt);
  // The intervals line up with the range's own buckets as they were when the page opened, so the request stays the same while it is open.
  const openedStart = makeBuckets(range, openedAt)[0]?.start ?? openedAt;
  const history = useHistoryBuckets(mode, minutes, bucketSeconds(range), openedStart / 1000);
  const sessionsQuery = useSessions(mode);
  const eventsQuery = useEvents(mode, Math.floor(openedStart / 1000));
  useQueryErrorToast(history, 'Couldn’t load your readings.');
  useQueryErrorToast(eventsQuery, 'Couldn’t load your events.');
  useQueryErrorToast(sessionsQuery, 'Couldn’t load your sessions.');

  const rows = useMemo(() => history.data ?? [], [history.data]);
  const [validSessions, hasOlderSessions] = useMemo(() => {
    const sessions = sessionsQuery.data ?? [];
    const valid = sessions.filter(isStudySession);
    return [valid, valid.length !== sessions.length] as const;
  }, [sessionsQuery.data]);
  const newest = rows.reduce((latest, row) => Math.max(latest, row.start * 1000), 0);
  const now = Math.max(openedAt, newest);
  const buckets = useMemo(() => makeBuckets(range, now), [range, now]);
  const rangeStart = buckets[0]?.start ?? now;
  const inRange = useMemo(() => validSessions.filter(session => session.mode === mode && sessionInRange(session, rangeStart, now)), [validSessions, mode, rangeStart, now]);
  const series = useMemo(() => deriveSeries(rows, buckets), [rows, buckets]);
  // The desk returns the newest events since the page opened, up to a limit. A full response may have left older ones out.
  const rangeEvents = useMemo(() => (eventsQuery.data ?? []).filter(isDeskEvent)
    .map(event => ({ event, time: Date.parse(event.timestamp) }))
    .filter(({ time }) => Number.isFinite(time) && time >= rangeStart)
    .sort((a, b) => b.time - a.time)
    .map(({ event }) => event), [eventsQuery.data, rangeStart]);
  const eventsCutOff = (eventsQuery.data?.length ?? 0) >= EVENTS_LIMIT;
  const sittingTotal = totalMinutes(series.sitting);
  const setRange = (next: RangeKey) => setParams(previous => { const copy = new URLSearchParams(previous); copy.set('range', next); return copy; }, { replace: true });
  const rangeLabel = ranges.find(item => item.value === range)?.label ?? '';

  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <h1 className="font-display text-3xl font-bold tracking-tight">My history</h1>
      <SegmentedControl label="Time range" value={range} options={ranges} onChange={setRange} />
    </div>

    {hasOlderSessions && <ErrorNotice tone="info">Some older sessions cannot be shown here because they lack fields this view needs. They remain stored and can be exported below.</ErrorNotice>}

    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="min-w-0 p-5 lg:col-span-2">
        <h2 className="text-base font-semibold">Time at the desk</h2>
        <p className="mt-1 text-sm text-muted-strong">{range === 'hour' ? 'Minutes per 5 minutes' : range === 'today' ? 'Minutes per hour' : 'Minutes per day'}{sittingTotal != null && <> · <span className="tabular-nums">{durationWords(sittingTotal * 60)}</span> in total</>}</p>
        <div className="mt-4">
          {history.isPending ? <LoadingState message="Loading readings…" /> : <SeriesChart title={`Time at the desk, ${rangeLabel}`} points={series.sitting} kind="bar" unit="min" digits={0} emptyText="No time at the desk recorded in this range." />}
        </div>
      </Card>
      <ChartCard title="Condition score" subtitle="Condition score out of 100, average per bucket" loading={history.isPending} className="lg:col-span-2">
        <SeriesChart title={`Condition score, ${rangeLabel}`} points={series.score} kind="line" unit="/ 100" digits={0} domain={[0, 100]} emptyText="No condition score in this range." />
      </ChartCard>
      <ChartCard title="Good posture" subtitle="Share of the time posture could be read" loading={history.isPending}>
        <SeriesChart title={`Good posture, ${rangeLabel}`} points={series.posture} kind="line" unit="%" digits={0} domain={[0, 100]} emptyText="Posture wasn’t read in this range." />
      </ChartCard>
      <ChartCard title="Temperature" subtitle="Room temperature, average per bucket" loading={history.isPending}>
        <SeriesChart title={`Temperature, ${rangeLabel}`} points={series.temperature} kind="line" unit="°C" digits={1} emptyText="No temperature readings in this range." />
      </ChartCard>
      <ChartCard title="Humidity" subtitle="Room humidity, average per bucket" loading={history.isPending}>
        <SeriesChart title={`Humidity, ${rangeLabel}`} points={series.humidity} kind="line" unit="%" digits={0} emptyText="No humidity readings in this range." />
      </ChartCard>
      <ChartCard title="Noise" subtitle="Loudest moment per interval, uncalibrated dBFS" note="Uncalibrated: dBFS is relative to the microphone’s maximum, so 0 is the loudest it can hear." loading={history.isPending}>
        <SeriesChart title={`Noise, ${rangeLabel}`} points={series.noise} kind="line" unit="dBFS" digits={0} emptyText="No microphone readings in this range." />
      </ChartCard>
    </div>

    <section aria-labelledby="events-heading">
      <h2 id="events-heading" className="mb-3 font-display text-xl font-bold tracking-tight">Warnings and events{!eventsQuery.isPending && <span className="ml-2 text-base font-normal text-muted-strong tabular-nums">({rangeEvents.length.toLocaleString('en')}{eventsCutOff && '+'})</span>}</h2>
      <Card className="px-5">
        {eventsQuery.isPending ? <LoadingState message="Loading events…" /> : <EventsList events={rangeEvents} limit={EVENT_LIST_LIMIT} showDay={range !== 'hour'} emptyText="No warnings or events in this range." />}
      </Card>
      {eventsCutOff && <ErrorNotice tone="info">The desk sent its newest {EVENTS_LIMIT.toLocaleString('en')} events. Older events in this range are not shown.</ErrorNotice>}
      {rangeEvents.length > EVENT_LIST_LIMIT && <p className="mt-2 text-sm text-muted-strong">Showing the newest {EVENT_LIST_LIMIT} of {rangeEvents.length.toLocaleString('en')}{eventsCutOff && '+'}.</p>}
    </section>

    <section aria-labelledby="journal-heading">
      <h2 id="journal-heading" className="mb-3 font-display text-xl font-bold tracking-tight">Sessions</h2>
      <Card className="overflow-hidden">
        {sessionsQuery.isPending ? <LoadingState message="Loading sessions…" />
          : inRange.length ? <ul className="divide-y divide-line">{inRange.map(session => <SessionRow key={session.id} session={session} />)}</ul>
          : <EmptyState title="No sessions yet" description={autoSession ? 'Sit down at the desk and one starts by itself.' : 'Press Start on My desk.'} />}
      </Card>
    </section>

    <div className="flex flex-wrap gap-3">
      <a href={exportUrl('sessions', mode)} download className={buttonClasses({ variant: 'secondary', touch: true })}><Download aria-hidden />Export sessions as CSV</a>
      <a href={exportUrl('history', mode, minutes)} download className={buttonClasses({ variant: 'secondary', touch: true })}><Download aria-hidden />Export readings as CSV</a>
    </div>

    <DiagnosticDetails series={series} rangeLabel={rangeLabel} loading={history.isPending} />
  </div>;
}

const EVENT_LIST_LIMIT = 50;

function ChartCard({ title, subtitle, note, loading, className, children }: { title: string; subtitle: string; note?: string; loading: boolean; className?: string; children: ReactNode }) {
  return <Card className={cx('min-w-0 p-5', className)}>
    <h2 className="text-base font-semibold">{title}</h2>
    <p className="mt-1 text-sm text-muted-strong">{subtitle}</p>
    {note && <p className="mt-0.5 text-xs text-muted-strong">{note}</p>}
    <div className="mt-4">{loading ? <LoadingState message="Loading readings…" /> : children}</div>
  </Card>;
}

/** For tinkering and for checking the desk's sensors; closed by default and not drawn until opened. */
function DiagnosticDetails({ series, rangeLabel, loading }: { series: RangeSeries; rangeLabel: string; loading: boolean }) {
  const [open, setOpen] = useState(false);
  return <details open={open} onToggle={event => setOpen(event.currentTarget.open)} className="rounded-2xl border border-line bg-surface">
    <summary className="cursor-pointer px-5 py-4 text-base font-semibold">Details</summary>
    {open && <div className="grid gap-4 px-5 pb-5 lg:grid-cols-2">
      <ChartCard title="At the desk" subtitle="Share of the recorded time someone was seated" loading={loading}>
        <SeriesChart title={`At the desk, ${rangeLabel}`} points={series.occupancy} kind="bar" unit="%" digits={0} domain={[0, 100]} emptyText="Nobody was recorded at the desk in this range." />
      </ChartCard>
      <ChartCard title="Score coverage" subtitle="How much of the score had data behind it" loading={loading}>
        <SeriesChart title={`Score coverage, ${rangeLabel}`} points={series.coverage} kind="line" unit="%" digits={0} domain={[0, 100]} emptyText="No score coverage in this range." />
      </ChartCard>
      {(['x', 'y', 'z'] as const).map(axis => <ChartCard key={axis} title={`Gyroscope ${axis.toUpperCase()}`} subtitle="Chair movement while someone sits, average per bucket" loading={loading}>
        <SeriesChart title={`Gyroscope ${axis.toUpperCase()}, ${rangeLabel}`} points={series.gyro[axis]} kind="line" unit="°/s" digits={1} emptyText="No chair movement readings in this range." />
      </ChartCard>)}
      <ChartCard title="Camera speed" subtitle="Frames per second the local vision ran at, average per bucket" loading={loading}>
        <SeriesChart title={`Camera speed, ${rangeLabel}`} points={series.fps} kind="line" unit="fps" digits={1} emptyText="The camera wasn’t running in this range." />
      </ChartCard>
    </div>}
  </details>;
}
