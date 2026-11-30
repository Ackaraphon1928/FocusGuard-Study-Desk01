import { Coffee, Pause, Play, Square } from 'lucide-react';
import type { DeskState } from '../../lib/types';
import { breakLine, formatClock, liveSession } from '../../lib/desk';
import { Badge, Button, Card, type BadgeTone } from '../console';

const chip: Record<'ACTIVE' | 'PAUSED' | 'BREAK', { label: string; tone: BadgeTone }> = {
  ACTIVE: { label: 'Studying', tone: 'good' },
  PAUSED: { label: 'Paused', tone: 'muted' },
  BREAK: { label: 'On a break', tone: 'info' },
};

/** The session at a glance: state, elapsed time, the next break and the controls. No success toasts: the bar itself changes. */
export function SessionBar({ state, onControl, busy }: { state: DeskState; onControl: (action: 'start' | 'pause' | 'resume' | 'end' | 'break' | 'finish_break') => void; busy: boolean }) {
  const session = liveSession(state.session);
  if (!session) {
    return <Card className="flex flex-wrap items-center justify-between gap-x-6 gap-y-4 p-5 sm:p-6">
      <div className="grid gap-1">
        <h2 className="type-display-m">No session right now</h2>
        <p className="m-0 text-sm text-muted-strong">{state.settings.auto_session ? 'Sitting down starts a session by itself.' : 'Start one when you sit down to study.'}</p>
      </div>
      <Button touch disabled={busy} onClick={() => onControl('start')}><Play aria-hidden />Start</Button>
    </Card>;
  }
  const { label, tone } = chip[session.state];
  const line = breakLine(session);
  return <Card className="grid gap-5 p-5 sm:p-6 md:grid-cols-[1fr_auto] md:items-center">
    <div className="grid gap-2">
      <div><Badge tone={tone} dot>{label}</Badge></div>
      <div className="type-timer max-sm:text-5xl" aria-label="Time in this session">{formatClock(session.elapsed_seconds)}</div>
      {line && <p className="m-0 text-sm text-muted-strong tabular-nums">{line}</p>}
      {session.state === 'PAUSED' && <p className="m-0 text-sm text-muted-strong">{session.pause_reason === 'away' ? 'You stepped away. It picks up when you sit back down.' : 'The clock is stopped.'}</p>}
    </div>
    <div className="flex flex-wrap items-center gap-2">
      {session.state === 'ACTIVE' && <>
        <Button touch disabled={busy} onClick={() => onControl('break')}><Coffee aria-hidden />Take a break</Button>
        <Button touch variant="secondary" disabled={busy} onClick={() => onControl('pause')}><Pause aria-hidden />Pause</Button>
        <Button touch variant="ghost" disabled={busy} onClick={() => onControl('end')}><Square aria-hidden />End session</Button>
      </>}
      {session.state === 'PAUSED' && <>
        <Button touch disabled={busy} onClick={() => onControl('resume')}><Play aria-hidden />Resume</Button>
        <Button touch variant="ghost" disabled={busy} onClick={() => onControl('end')}><Square aria-hidden />End session</Button>
      </>}
      {session.state === 'BREAK' && <Button touch disabled={busy} onClick={() => onControl('finish_break')}><Play aria-hidden />Back to desk</Button>}
    </div>
  </Card>;
}
