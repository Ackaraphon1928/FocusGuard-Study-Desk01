import { Link } from 'react-router-dom';
import { History, Play, Sofa } from 'lucide-react';
import { useAssignments, useDesk } from '../lib/queries';
import { breakLine, liveSession, sessionHeadline, useDeskControl } from '../lib/desk';
import { AssignmentCard } from '../components/assignments';
import { Button, buttonClasses, Card, EmptyState } from '../components/console';

export function HomePage() {
  const desk = useDesk();
  const assignments = useAssignments();
  const control = useDeskControl();
  const state = desk.data;
  const session = liveSession(state?.session);
  const line = breakLine(session);
  const showUpcoming = !assignments.disabled && assignments.upcoming.length > 0;

  return <div className="grid gap-8">
    <h1 className="type-display-l">Hi. This time is yours.</h1>
    <Card className="flex flex-wrap items-center justify-between gap-x-6 gap-y-4 p-5 sm:p-6">
      <div className="grid gap-1">
        <h2 className="type-display-m tabular-nums">{state ? sessionHeadline(state.session) : 'Connecting to your desk…'}</h2>
        {state && <p className="m-0 text-sm text-muted-strong">{line ?? 'No checks run in self time.'}</p>}
      </div>
      {state && (session
        ? <Link to="/desk" className={buttonClasses({ touch: true })}><Sofa aria-hidden />Open My desk</Link>
        : <Button touch disabled={control.pending} onClick={() => { void control.run('start'); }}><Play aria-hidden />Start</Button>)}
    </Card>
    <section aria-labelledby="up-next" className="grid gap-3">
      <h2 id="up-next" className="type-display-m">Up next</h2>
      {showUpcoming
        ? <div className="grid gap-3">
            {assignments.upcoming.map(item => <AssignmentCard key={item.assignment_id} assignment={item} />)}
          </div>
        : <Card><EmptyState title="No assignments right now. This time is yours." description="Assignments appear here once your desk is paired with a guardian." /></Card>}
    </section>
    <div className="flex flex-wrap gap-3">
      <Link to="/desk" className={buttonClasses({ variant: 'secondary' })}><Sofa aria-hidden />My desk</Link>
      <Link to="/history" className={buttonClasses({ variant: 'secondary' })}><History aria-hidden />My history</Link>
    </div>
  </div>;
}
