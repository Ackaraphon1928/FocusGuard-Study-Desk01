import { useMemo, useState } from 'react';
import { Download } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { Card, EmptyState, ErrorNotice, LoadingState, buttonClasses } from '../components/console';
import { SeriesChart } from '../components/charts/SeriesChart';
import { SegmentedControl } from '../components/settings/SegmentedControl';
import { SessionRow } from '../components/history/SessionRow';
import { HISTORY_POINT_LIMIT, deriveSeries, makeBuckets, parseRange, rangeMinutes, ranges, sessionInRange, sittingFromSessions, totalMinutes, type RangeKey } from '../components/history/derive';
import { exportUrl } from '../lib/api';
import { durationWords, formatDay, formatTime } from '../lib/format';
import { isHistoryPoint, isStudySession } from '../lib/history-records';
import { useDesk, useHistory, useQueryErrorToast, useSessions } from '../lib/queries';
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
  const history = useHistory(mode, minutes);
  const sessionsQuery = useSessions(mode);
  useQueryErrorToast(history, 'Couldn’t load your readings.');
  useQueryErrorToast(sessionsQuery, 'Couldn’t load your sessions.');

  const [points, hasOlderPoints] = useMemo(() => {
    const rows = history.data ?? [];
    const valid = rows.filter(isHistoryPoint);
    return [valid.filter(point => point.mode === mode), valid.length !== rows.length] as const;
  }, [history.data, mode]);
  const [validSessions, hasOlderSessions] = useMemo(() => {
    const rows = sessionsQuery.data ?? [];
    const valid = rows.filter(isStudySession);
    return [valid, valid.length !== rows.length] as const;
  }, [sessionsQuery.data]);
  const newest = points.reduce((latest, point) => Math.max(latest, Date.parse(point.timestamp) || 0), 0);
  const now = Math.max(openedAt, newest);
  const buckets = useMemo(() => makeBuckets(range, now), [range, now]);
  const rangeStart = buckets[0]?.start ?? now;
  const truncated = (history.data?.length ?? 0) >= HISTORY_POINT_LIMIT;
  const inRange = useMemo(() => validSessions.filter(session => session.mode === mode && sessionInRange(session, rangeStart, now)), [validSessions, mode, rangeStart, now]);
  const olderRecords = hasOlderPoints || hasOlderSessions;
  const series = useMemo(() => {
    const derived = deriveSeries(points, buckets);
    // The newest 10,000 readings cover under three hours; for longer ranges saved sessions carry time at the desk.
    return truncated ? { ...derived, sitting: sittingFromSessions(inRange, buckets) } : derived;
  }, [points, buckets, truncated, inRange]);
  const loadedFrom = points[0]?.timestamp;
  const sittingTotal = totalMinutes(series.sitting);
  const setRange = (next: RangeKey) => setParams(previous => { const copy = new URLSearchParams(previous); copy.set('range', next); return copy; }, { replace: true });
  const rangeLabel = ranges.find(item => item.value === range)?.label ?? '';

  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <h1 className="font-display text-3xl font-bold tracking-tight">My history</h1>
      <SegmentedControl label="Time range" value={range} options={ranges} onChange={setRange} />
    </div>

    {truncated && <ErrorNotice tone="info">The desk keeps a reading every second and this page loads the newest {HISTORY_POINT_LIMIT.toLocaleString('en')}, from {formatDay(loadedFrom)} {formatTime(loadedFrom)}. Posture and temperature are blank before that. Time at the desk comes from your saved sessions.</ErrorNotice>}
    {olderRecords && <ErrorNotice tone="info">Some older records cannot be shown here because they lack fields this view needs. They remain stored and can be exported below.</ErrorNotice>}

    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="min-w-0 p-5 lg:col-span-2">
        <h2 className="text-base font-semibold">Time at the desk</h2>
        <p className="mt-1 text-sm text-muted-strong">{range === 'hour' ? 'Minutes per 5 minutes' : range === 'today' ? 'Minutes per hour' : 'Minutes per day'}{sittingTotal != null && <> · <span className="tabular-nums">{durationWords(sittingTotal * 60)}</span> in total</>}</p>
        <div className="mt-4">
          {history.isPending ? <LoadingState message="Loading readings…" /> : <SeriesChart title={`Time at the desk, ${rangeLabel}`} points={series.sitting} kind="bar" unit="min" digits={0} emptyText="No time at the desk recorded in this range." />}
        </div>
      </Card>
      <Card className="min-w-0 p-5">
        <h2 className="text-base font-semibold">Good posture</h2>
        <p className="mt-1 text-sm text-muted-strong">Share of the time posture could be read</p>
        <div className="mt-4">
          {history.isPending ? <LoadingState message="Loading readings…" /> : <SeriesChart title={`Good posture, ${rangeLabel}`} points={series.posture} kind="line" unit="%" digits={0} domain={[0, 100]} emptyText="Posture wasn’t read in this range." />}
        </div>
      </Card>
      <Card className="min-w-0 p-5">
        <h2 className="text-base font-semibold">Temperature</h2>
        <p className="mt-1 text-sm text-muted-strong">Room temperature, average per bucket</p>
        <div className="mt-4">
          {history.isPending ? <LoadingState message="Loading readings…" /> : <SeriesChart title={`Temperature, ${rangeLabel}`} points={series.temperature} kind="line" unit="°C" digits={1} emptyText="No temperature readings in this range." />}
        </div>
      </Card>
    </div>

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
  </div>;
}
