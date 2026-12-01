import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import type { AssignmentListItem } from '../client';
import { listAssignmentsOptions } from '../client/@tanstack/react-query.gen';
import { AssignmentRow } from '../components/AssignmentRow';
import { Button, Card, EmptyState, ErrorNotice, LoadingState, buttonClasses, cx } from '../components/ui';
import { isTerminal, stateOf } from '../lib/assignments';
import { useHousehold } from '../lib/household';
import { useNow } from '../lib/now';
import { dayKey, formatDay } from '../lib/time';

type Filter = 'week' | 'review' | 'done';
const FILTERS: Array<{ value: Filter; label: string }> = [
  { value: 'week', label: 'This week' }, { value: 'review', label: 'To review' }, { value: 'done', label: 'Done' },
];
const WEEK_MS = 7 * 24 * 3600 * 1000;

function matches(filter: Filter, item: AssignmentListItem, now: number): boolean {
  const state = stateOf(item);
  if (filter === 'review') return state === 'SUBMITTED';
  if (filter === 'done') return state === 'ACCEPTED' || state === 'FINISHED' || state === 'CANCELLED';
  // This week: everything still open, plus what ended in the past week.
  return !isTerminal(state) || Date.parse(item.due_by) > now - WEEK_MS;
}

/** P-06: every assignment with its state and whether the desk has it. */
export function AssignmentsPage() {
  const { device, student, timezone } = useHousehold();
  const thingId = device?.thing_id ?? '';
  const list = useQuery({ ...listAssignmentsOptions({ query: { thingId } }), enabled: Boolean(device) });
  const [filter, setFilter] = useState<Filter>('week');
  const now = useNow();

  const groups = useMemo(() => {
    const items = (list.data ?? []).filter(item => matches(filter, item, now)).sort((a, b) => a.start_after.localeCompare(b.start_after));
    const today = dayKey(new Date(now), timezone);
    const result: Array<{ title: string; items: AssignmentListItem[] }> = [
      { title: `Today · ${formatDay(new Date(now).toISOString(), timezone)}`, items: [] },
      { title: 'Coming up', items: [] },
      { title: 'Earlier', items: [] },
    ];
    for (const item of items) {
      const day = dayKey(item.start_after, timezone);
      const dueDay = dayKey(item.due_by, timezone);
      if (day <= today && dueDay >= today) result[0]!.items.push(item);
      else if (day > today) result[1]!.items.push(item);
      else result[2]!.items.push(item);
    }
    result[2]!.items.reverse();
    return result.filter(group => group.items.length > 0);
  }, [list.data, filter, timezone, now]);

  return <div className="grid gap-5">
    <div className="flex items-center gap-3">
      <h1 className="type-display-m m-0 grow">Assignments</h1>
      {device && <Link to="/assignments/new" className={buttonClasses({ variant: 'secondary' })}>New</Link>}
    </div>
    {!device
      ? <Card><EmptyState title={`Pair ${student.display_name}’s desk to begin`} description="Assignments go to the desk, so it needs pairing first."
          action={<Link to="/pair" className={buttonClasses({ touch: true })}>Pair a desk</Link>} /></Card>
      : <>
          <div role="group" aria-label="Show" className="flex flex-wrap gap-2">
            {FILTERS.map(option => <button key={option.value} type="button" aria-pressed={filter === option.value} onClick={() => setFilter(option.value)}
              className={cx('inline-flex min-h-11 items-center rounded-full border px-4 text-[13px] font-semibold', filter === option.value ? 'border-pine bg-pine text-on-pine' : 'border-line bg-surface text-ink hover:bg-sage-light')}>{option.label}</button>)}
          </div>
          {list.isError
            ? <ErrorNotice tone="danger" action={<Button variant="secondary" onClick={() => { void list.refetch(); }}>Try again</Button>}>We couldn’t load the assignments. Check your connection and try again.</ErrorNotice>
            : list.isPending ? <LoadingState variant="assignments" />
            : groups.length === 0
              ? <Card>
                  {filter === 'review' ? (
                    <EmptyState
                      title="All caught up"
                      description="Nothing is waiting for your review."
                      action={<Button variant="secondary" onClick={() => setFilter('week')}>Show this week</Button>}
                    />
                  ) : (
                    <EmptyState
                      title="No assignments yet"
                      description="Create an assignment and the desk picks it up."
                      action={<Link to="/assignments/new" className={buttonClasses({ touch: true })}>New assignment</Link>}
                    />
                  )}
                </Card>
              : groups.map(group => <section key={group.title} className="grid gap-2.5">
                  <h2 className="m-0 text-base font-semibold">{group.title}</h2>
                  <Card>{group.items.map(item => <AssignmentRow key={item.assignment_id} item={item} timezone={timezone} now={now} showDay={!group.title.startsWith('Today')} />)}</Card>
                </section>)}
        </>}
  </div>;
}
