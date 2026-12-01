import { Link } from 'react-router-dom';
import { Eye, History, Play, Sofa } from 'lucide-react';
import { elapsedSecondsFromTotals, formatTimer, kindLabel } from '../lib/assignments';
import { useAssignments, useDesk } from '../lib/queries';
import { breakLine, liveSession, sessionHeadline, useDeskControl } from '../lib/desk';
import { AssignmentCard, StateChip } from '../components/assignments';
import { Button, buttonClasses, Card, EmptyState, LoadingState, Skeleton } from '../components/console';

export function HomePage() {
  const desk = useDesk();
  const assignments = useAssignments();
  const control = useDeskControl();
  const state = desk.data;
  const session = liveSession(state?.session);
  const line = breakLine(session);
  const activeAssignment = !assignments.disabled ? assignments.active : null;
  const isLocked = !assignments.disabled && assignments.locked;
  const activeElapsed = activeAssignment
    ? (activeAssignment.current?.elapsed_seconds ?? (activeAssignment.ledger ? elapsedSecondsFromTotals(activeAssignment.ledger) : null))
    : null;
  const activeSummary = activeAssignment
    ? (activeElapsed !== null
        ? `${formatTimer(activeElapsed)} of ${formatTimer(activeAssignment.expected_minutes * 60)} · ${kindLabel(activeAssignment.kind)}`
        : `${kindLabel(activeAssignment.kind)} · ${activeAssignment.expected_minutes} min goal`)
    : null;
  const showUpcoming = !assignments.disabled && assignments.upcoming.length > 0;

  return <div className="grid gap-8">
    <h1 className="type-display-l">{isLocked ? 'Hi.' : 'Hi. This time is yours.'}</h1>
    {activeAssignment && (
      <Card className="flex flex-wrap items-center justify-between gap-x-6 gap-y-4 p-5 sm:p-6">
        <div className="grid gap-1.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="type-display-m">{activeAssignment.title}</h2>
            <StateChip state={activeAssignment.state} />
          </div>
          {activeSummary && <p className="m-0 text-sm tabular-nums text-muted-strong">{activeSummary}</p>}
        </div>
        <Link to={`/assignments/${activeAssignment.assignment_id}`} className={buttonClasses({ touch: true })}>
          Open assignment
        </Link>
      </Card>
    )}
    <Card className="flex flex-wrap items-center justify-between gap-x-6 gap-y-4 p-5 sm:p-6">
      {!state && desk.isPending ? (
        <>
          <div className="grid gap-2">
            <Skeleton className="h-7 w-52" />
            <Skeleton className="h-4 w-40" />
          </div>
          <Skeleton className="h-12 w-28" />
        </>
      ) : (
        <>
          <div className="grid gap-1">
            <h2 className="type-display-m tabular-nums">{state ? sessionHeadline(state.session) : 'Waiting for your desk'}</h2>
            <p className="m-0 text-sm text-muted-strong">{state ? (line ?? 'No checks run in self time.') : 'Reconnecting to the desk service…'}</p>
          </div>
          {state && (session
            ? <Link to="/desk" className={buttonClasses({ touch: true })}><Sofa aria-hidden />Open My desk</Link>
            : <Button touch disabled={control.pending} onClick={() => { void control.run('start'); }}><Play aria-hidden />Start</Button>)}
        </>
      )}
    </Card>
    <section aria-labelledby="up-next" className="grid gap-3">
      <h2 id="up-next" className="type-display-m">Up next</h2>
      {assignments.isLoading && !assignments.disabled
        ? <Card className="overflow-hidden"><LoadingState variant="rows" message="Loading assignments…" /></Card>
        : showUpcoming
          ? <div className="grid gap-3">
              {assignments.upcoming.map(item => <AssignmentCard key={item.assignment_id} assignment={item} />)}
            </div>
          : isLocked
            ? <Card><EmptyState title="Nothing else is scheduled." description="More assignments appear here when your guardian schedules them." /></Card>
            : <Card><EmptyState title="No assignments right now. This time is yours." description="Assignments appear here once your desk is paired with a guardian." /></Card>}
    </section>
    <div className="flex flex-wrap gap-3">
      <Link to="/desk" className={buttonClasses({ variant: 'secondary' })}><Sofa aria-hidden />My desk</Link>
      <Link to="/history" className={buttonClasses({ variant: 'secondary' })}><History aria-hidden />My history</Link>
      <Link to="/guardian-view" className={buttonClasses({ variant: 'secondary' })}><Eye aria-hidden />What my guardian sees</Link>
    </div>
  </div>;
}
