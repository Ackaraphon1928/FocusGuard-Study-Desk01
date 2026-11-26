import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Bell, Clock3, Coffee, Fan, Lightbulb, Pause, Play, Zap } from 'lucide-react';
import { api } from '../lib/api';
import { clamp, errorMessage, formatDuration, formatTime, shortDuration } from '../lib/format';
import { useDesk, useDeskMutation, useEvents, useHistory } from '../lib/queries';
import { historyMetrics, type HistoryMetric } from '../lib/studyConditions';
import type { ControlAction, DeskState } from '../lib/types';
import { Card, Button, Badge, ErrorNotice, LoadingState } from '../components/ui';
import { useToast } from '../components/ToastProvider';
import { ConditionScore } from '../components/ConditionScore';
import { DeskIllustration } from '../components/DeskIllustration';
import { GyroscopeCard } from '../components/GyroscopeCard';
import { PcCameraPanel } from '../components/PcCameraPanel';
import { EventsList, LiveLabel } from '../components/EventsList';
import { HistoryChart } from '../components/charts/HistoryChart';

function CurrentSession({ state, offline, busy, onControl }: { state: DeskState; offline: boolean; busy: boolean; onControl: (action: ControlAction) => void }) {
  const { mode, session, settings } = state;
  const active = session?.state === 'ACTIVE';
  const onBreak = session?.state === 'BREAK';
  const sitting = session?.continuous_sitting_seconds ?? 0;
  const interval = session?.break_interval_effective_seconds ?? settings.break_interval_minutes * 60;
  const remaining = session?.break_due_in_seconds ?? Math.max(0, interval - sitting);

  return <Card className="flex min-w-0 flex-col p-5 sm:p-6">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="flex items-center gap-2 text-sm font-semibold"><Clock3 className="size-4 text-pine" aria-hidden="true" />Current session</h3>
      <Badge tone={onBreak ? 'warning' : active ? 'good' : 'muted'}>{onBreak ? 'On a break' : active ? 'In progress' : session ? 'Paused' : 'Ready'}</Badge>
    </div>
    <p className="mt-6 text-[38px] leading-none font-medium tracking-tighter tabular-nums">{formatDuration(session?.elapsed_seconds)}</p>
    <p className="mt-2 text-xs text-muted">{session ? `Started at ${formatTime(session.started_at)} · ${mode === 'demo' ? 'Demo' : 'Study'} session` : settings.auto_session ? 'Occupancy can start a session automatically.' : 'Start when you’re ready.'}</p>
    <div className="mt-6 flex justify-between gap-2 text-xs text-muted"><span>{onBreak ? 'Movement break ends in' : 'Next movement break'}</span><strong className="font-medium text-pine">{onBreak ? shortDuration(session.break_remaining_seconds) : session ? `${Math.ceil(remaining / 60)} min` : '—'}</strong></div>
    <div aria-hidden="true" className="mt-2 h-1 overflow-hidden rounded-full bg-sage-light"><div className="h-full rounded-full bg-sage motion-safe:transition-[width]" style={{ width: `${clamp(sitting / interval * 100)}%` }} /></div>
    <div className="mt-5 flex flex-wrap gap-2">
      {!session ? <Button className="flex-1" onClick={() => onControl('start')} disabled={busy || offline}><Play />Start session</Button>
        : onBreak ? <Button className="flex-1" onClick={() => onControl('finish_break')} disabled={busy}><Play />Back to desk</Button>
        : <>
          <Button variant="secondary" className="flex-1" onClick={() => onControl(active ? 'pause' : 'resume')} disabled={busy}>{active ? <Pause /> : <Play />}{active ? 'Pause' : 'Resume'}</Button>
          {active && <Button className="flex-1 whitespace-nowrap" onClick={() => onControl('break')} disabled={busy}><Coffee />Take a break</Button>}
        </>}
    </div>
    {session && <div className="mt-auto flex justify-between gap-2 pt-4 text-xs text-muted"><span>{session.breaks} breaks taken</span><button onClick={() => onControl('end')} disabled={busy} className="font-medium text-pine disabled:opacity-50">End session</button></div>}
  </Card>;
}

export function OverviewPage() {
  const desk = useDesk();
  const state = desk.data;
  const mode = state?.mode ?? 'demo';
  const history = useHistory(mode);
  const events = useEvents(mode);
  const [metric, setMetric] = useState<HistoryMetric>('score');
  const { notify } = useToast();
  const controls = useDeskMutation<ControlAction>(action => api<DeskState>('/control', { method: 'POST', body: JSON.stringify({ action }) }));
  if (!state) return <><ErrorNotice error={desk.error} /><LoadingState /></>;
  const { actuators, settings } = state;
  const pcCamera = state.vision_source === 'pc_camera';

  async function control(action: ControlAction) {
    try {
      await controls.mutateAsync(action);
      notify(({ start: 'Your session is ready.', pause: 'Session paused. Take your time.', resume: 'Welcome back to your desk.', end: 'Session saved. Your reflection is being prepared in Session history.', break: 'Step away, stretch, and take a breath.', finish_break: 'Welcome back to your desk.' })[action]);
    } catch (error) { notify(errorMessage(error), 'error'); }
  }

  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-base font-semibold tracking-tight">Your desk, at a glance</h2><LiveLabel demo={mode === 'demo'} pcCamera={pcCamera} offline={desk.isError} /></div>
    <ErrorNotice error={controls.error} />
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.9fr)_minmax(0,1fr)]">
      <ConditionScore state={state} />
      <CurrentSession state={state} offline={desk.isError} busy={controls.isPending} onControl={(action) => void control(action)} />
    </div>
    <div className="grid gap-4 md:grid-cols-2">
      <DeskIllustration state={state} />
      <GyroscopeCard state={state} />
    </div>
    <PcCameraPanel state={state} />
    <Card className="flex flex-wrap items-center gap-x-5 gap-y-3 px-5 py-4 text-xs">
      <span className="flex items-center gap-2 text-muted"><Zap className="size-4 text-sage" />{mode === 'demo' ? 'Simulated desk controls' : 'Requested desk controls'}</span>
      <span className="flex items-center gap-2 text-muted"><Lightbulb className="size-4" />Lamp <strong className="font-medium text-pine">{actuators.lamp_percent}%</strong><Badge tone="muted">{actuators.lamp_mode}</Badge></span>
      <span className="flex items-center gap-2 text-muted"><Fan className="size-4" />Fan <strong className="font-medium text-pine">{actuators.fan ? 'On' : 'Off'}</strong><Badge tone="muted">{actuators.fan_mode}</Badge></span>
      <span className="flex items-center gap-2 text-muted"><Bell className="size-4" />{actuators.buzzer ? 'Beeping' : settings.buzzer_enabled ? 'Reminders enabled' : 'Reminders muted'}</span>
      <Link to="/settings" className="ml-auto inline-flex items-center gap-1.5 text-xs text-pine">Adjust controls<ArrowRight className="size-3" /></Link>
    </Card>
    <div className="grid gap-4 xl:grid-cols-[1.65fr_1fr]">
      <Card className="min-w-0 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><h2 className="text-base font-semibold tracking-tight">Last hour</h2><p className="mt-1.5 text-xs text-muted">Recent desk readings</p></div>
          <select aria-label="History metric" value={metric} onChange={event => setMetric(event.target.value as HistoryMetric)} className="max-w-44 rounded-lg border border-line bg-white px-2.5 py-2 text-xs text-pine">
            {historyMetrics.map(item => <option key={item.key} value={item.key}>{item.label}</option>)}
          </select>
        </div>
        <ErrorNotice error={history.error} />
        <div className="mt-5"><HistoryChart points={history.data ?? []} metric={metric} height={190} /></div>
        <Link to="/analytics" className="mt-4 inline-flex items-center gap-1 text-xs font-medium text-pine">Explore history<ArrowRight className="size-3" /></Link>
      </Card>
      <Card className="p-5"><h2 className="text-base font-semibold tracking-tight">Recent events</h2><EventsList events={events.data ?? state.events} limit={4} /></Card>
    </div>
  </div>;
}
