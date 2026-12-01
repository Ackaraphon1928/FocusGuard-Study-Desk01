import { isDeskEvent } from '../lib/events';
import { useDesk } from '../lib/queries';
import { useDeskControl } from '../lib/desk';
import { LoadingState } from '../components/console';
import { SessionBar } from '../components/desk/SessionBar';
import { PostureCard } from '../components/desk/PostureCard';
import { ChairCard } from '../components/desk/ChairCard';
import { RoomTiles } from '../components/desk/RoomTiles';
import { ConditionsCard } from '../components/desk/ConditionsCard';
import { RemindersList } from '../components/desk/RemindersList';

export function MyDeskPage() {
  const desk = useDesk();
  const control = useDeskControl();
  const state = desk.data;
  return <div className="grid gap-6">
    <h1 className="type-display-l">My desk</h1>
    {!state ? <LoadingState variant="desk" message="Waiting for your desk…" /> : <>
      <SessionBar state={state} busy={control.pending} onControl={action => { void control.run(action); }} />
      <div className="grid gap-6 lg:grid-cols-2">
        <PostureCard state={state} />
        <ChairCard state={state} />
      </div>
      <section aria-labelledby="room-heading" className="grid gap-3">
        <h2 id="room-heading" className="text-base font-semibold">Room</h2>
        <RoomTiles state={state} />
      </section>
      <div className="grid gap-6 lg:grid-cols-2">
        <ConditionsCard state={state} />
        <RemindersList events={state.events.filter(isDeskEvent)} />
      </div>
    </>}
  </div>;
}
