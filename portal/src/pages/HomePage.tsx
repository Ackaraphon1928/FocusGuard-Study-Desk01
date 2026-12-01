import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { getDeviceStatusOptions, listAssignmentsOptions } from '../client/@tanstack/react-query.gen';
import { AssignmentRow } from '../components/AssignmentRow';
import { DeskCard } from '../components/DeskCard';
import { Button, Card, EmptyState, ErrorNotice, LoadingState, buttonClasses, cx } from '../components/ui';
import { isNotFound } from '../lib/api';
import { isTerminal, stateOf } from '../lib/assignments';
import { useHousehold } from '../lib/household';
import { useNow } from '../lib/now';
import { dayKey } from '../lib/time';

export const POLL_MS = 5000;

/** P-04: the desk, what needs review and what is coming today. */
export function HomePage() {
  const { device, student, timezone } = useHousehold();
  if (!device) return <NoDesk name={student.display_name} />;
  return <Home thingId={device.thing_id} name={student.display_name} timezone={timezone} />;
}

function NoDesk({ name }: { name: string }) {
  return <div className="grid gap-5">
    <h1 className="type-display-m m-0">No desk paired yet</h1>
    <Card><EmptyState title={`Pair ${name}’s desk to begin`} description="Assignments go to the desk, so it needs pairing first. It only takes a code from the desk screen." /></Card>
    <Link to="/pair" className={buttonClasses({ touch: true })}>Pair a desk</Link>
  </div>;
}

function Home({ thingId, name, timezone }: { thingId: string; name: string; timezone: string }) {
  const status = useQuery({ ...getDeviceStatusOptions({ path: { thingId } }), refetchInterval: query => (isNotFound(query.state.error) ? false : POLL_MS) });
  const assignments = useQuery(listAssignmentsOptions({ query: { thingId } }));
  const now = useNow();
  const today = dayKey(new Date(now), timezone);

  const { review, later, expected } = useMemo(() => {
    const items = assignments.data ?? [];
    return {
      review: items.filter(item => stateOf(item) === 'SUBMITTED'),
      later: items.filter(item => stateOf(item) === 'SCHEDULED' && dayKey(item.start_after, timezone) === today)
        .sort((a, b) => a.start_after.localeCompare(b.start_after)),
      expected: new Map(items.map(item => [item.assignment_id, item.expected_minutes])),
    };
  }, [assignments.data, timezone, today]);

  if (status.isError && !status.data) {
    return <ErrorNotice tone="danger" action={<Button variant="secondary" onClick={() => { void status.refetch(); }}>Try again</Button>}>We couldn’t load the desk. Check your connection and try again.</ErrorNotice>;
  }
  if (!status.data) return <LoadingState variant="home" />;

  return <div className="grid gap-5">
    <h1 className="sr-only">{name}’s desk</h1>
    <DeskCard studentName={name} status={status.data} timezone={timezone}
      expectedMinutes={status.data.current ? expected.get(status.data.current.assignment_id) : undefined} />
    {review.length > 0 && <section className="grid gap-2.5">
      <h2 className="m-0 text-base font-semibold">Needs your review</h2>
      <Card>{review.map(item => <AssignmentRow key={item.assignment_id} item={item} timezone={timezone} now={now} showDay />)}</Card>
    </section>}
    <section className="grid gap-2.5">
      <h2 className="m-0 text-base font-semibold">Later today</h2>
      {assignments.isError
        ? <ErrorNotice tone="danger" action={<Button variant="secondary" onClick={() => { void assignments.refetch(); }}>Try again</Button>}>We couldn’t load the assignments.</ErrorNotice>
        : assignments.isPending ? <LoadingState variant="rows" />
        : later.length > 0 ? <Card>{later.map(item => <AssignmentRow key={item.assignment_id} item={item} timezone={timezone} now={now} />)}</Card>
        : <p className={cx('m-0 text-sm text-muted-strong')}>{(assignments.data ?? []).some(item => !isTerminal(stateOf(item))) ? 'Nothing else is scheduled for today.' : 'No assignments yet. Create one and the desk picks it up.'}</p>}
    </section>
    <Link to="/assignments/new" className={buttonClasses({ touch: true })}>New assignment</Link>
  </div>;
}
