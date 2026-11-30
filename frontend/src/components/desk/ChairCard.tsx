import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { DeskState } from '../../lib/types';
import { batteryIsLow, chairMovement, chairView, formatVolts, liveSession, occupancyWords, sittingText } from '../../lib/desk';
import { Badge, Card, ErrorNotice } from '../console';

function Row({ label, children }: { label: string; children: ReactNode }) {
  return <div className="flex items-baseline justify-between gap-4 border-t border-line py-2.5 first:border-t-0">
    <dt className="text-sm text-muted-strong">{label}</dt>
    <dd className="m-0 text-right text-sm font-semibold tabular-nums">{children}</dd>
  </div>;
}

const seeSensors = <Link to="/sensors" className="font-semibold text-pine underline-offset-4 hover:underline">Desk &amp; sensors</Link>;

export function ChairCard({ state }: { state: DeskState }) {
  const view = chairView(state);
  const { sensors } = state;
  const session = liveSession(state.session);
  return <Card className="grid content-start gap-3 p-5">
    <h2 className="text-base font-semibold">Smart Chair</h2>
    {view.kind === 'off' && <ErrorNotice tone="info" action={seeSensors}>No chair connected. Presence uses the camera alone.</ErrorNotice>}
    {view.kind === 'connecting' && <ErrorNotice tone="info" action={seeSensors}>Connecting to the chair. Presence uses the camera until it answers.</ErrorNotice>}
    {view.kind === 'down' && <ErrorNotice tone="warning" action={seeSensors}>
      <p className="m-0 font-semibold">The chair isn’t reporting. Presence falls back to the camera.</p>
      {view.chair.hint && <p className="m-0 mt-1">{view.chair.hint}</p>}
      {view.chair.error && <p className="m-0 mt-1 font-mono text-[11px]">{view.chair.error}</p>}
    </ErrorNotice>}
    {view.kind === 'ok' && <ChairReadings state={state} sessionSitting={session?.continuous_sitting_seconds ?? null} longest={session?.longest_sitting_seconds ?? null} hasSession={session !== null} occupied={sensors.occupied} />}
  </Card>;
}

function ChairReadings({ state, sessionSitting, longest, hasSession, occupied }: { state: DeskState; sessionSitting: number | null; longest: number | null; hasSession: boolean; occupied: DeskState['sensors']['occupied'] }) {
  const movement = chairMovement(state.sensors);
  const volts = formatVolts(state.chair?.battery_mv);
  const low = batteryIsLow(state.chair?.battery_mv);
  return <>
    <p className="m-0 text-xl font-semibold">{occupancyWords(occupied)}</p>
    {occupied === 0 && <p className="m-0 text-sm text-muted-strong">The chair sleeps while nobody sits. That’s normal.</p>}
    <dl className="m-0">
      <Row label="Sitting time">{hasSession && sessionSitting !== null ? sittingText(sessionSitting) : 'No session'}</Row>
      <Row label="Longest sitting">{hasSession && longest != null ? sittingText(longest) : 'No reading'}</Row>
      <Row label="Movement">{occupied !== 1 ? 'No movement data' : movement.kind === 'none' ? 'Still' : movement.label}</Row>
      <Row label="Battery">{volts ?? 'No reading'}{low && <Badge tone="warning" className="ml-2 align-middle">Low</Badge>}</Row>
    </dl>
    {low && <p className="m-0 text-xs leading-5 text-muted-strong">Below 3.4 V. This is an initial limit, not a measured one.</p>}
    {occupied === 1 && movement.kind === 'none' && <p className="m-0 text-xs leading-5 text-muted-strong">The chair reports only while you move, so no report means you’re sitting still.</p>}
  </>;
}
