import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Eye, Send } from 'lucide-react';
import { Navigate, useNavigate, useParams } from 'react-router-dom';
import { cancelAssignmentMutation, getCommandOptions, getDeviceStatusOptions, getReportOptions, getSettingsOptions, listNudgePresetsOptions, sendCommandMutation } from '../client/@tanstack/react-query.gen';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { LedgerBar } from '../components/LedgerBar';
import { StateChip } from '../components/StateChip';
import { Timeline } from '../components/Timeline';
import { Button, Card, ErrorNotice, LoadingState, Skeleton } from '../components/ui';
import { isNotFound, toToast } from '../lib/api';
import { isRunning, kindLabel, workedSeconds } from '../lib/assignments';
import { useHousehold } from '../lib/household';
import { formatClock } from '../lib/time';
import { notify } from '../lib/toast';
import { NotFoundPage } from './NotFoundPage';

export const LIVE_POLL_MS = 5000;
/** The timeline changes less often than the desk status, so it is polled more slowly. */
export const REPORT_POLL_MS = 15000;

/** P-07: one assignment while it runs. Polls the desk status every 5 seconds. */
export function LivePage() {
  const { assignmentId = '' } = useParams();
  const { student, timezone } = useHousehold();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const report = useQuery({ ...getReportOptions({ path: { assignmentId } }), refetchInterval: query => (isNotFound(query.state.error) ? false : REPORT_POLL_MS) });
  const thingId = report.data?.assignment.thing_id ?? '';
  const status = useQuery({ ...getDeviceStatusOptions({ path: { thingId } }), enabled: thingId !== '', refetchInterval: query => (isNotFound(query.state.error) ? false : LIVE_POLL_MS) });
  const cancel = useMutation(cancelAssignmentMutation());
  const [confirming, setConfirming] = useState(false);
  const [nudgeOpen, setNudgeOpen] = useState(false);
  const [message, setMessage] = useState('');
  const [commandId, setCommandId] = useState('');
  const send = useMutation(sendCommandMutation());
  const settings = useQuery({ ...getSettingsOptions({ path: { thingId } }), enabled: !!thingId });
  const persona = settings.data?.rules.report_persona ?? 'supportive';
  const presets = useQuery({ ...listNudgePresetsOptions({ query: { persona } }), enabled: nudgeOpen && !!settings.data });
  const command = useQuery({ ...getCommandOptions({ path: { cmdId: commandId } }), enabled: !!commandId,
    refetchInterval: query => {
      const result = query.state.data;
      return !result || result.status === 'sent' || (result.kind === 'capture_now' && result.status === 'done' && !result.verdict && Date.now() - Date.parse(result.issued_at) < 120_000) ? 1000 : false;
    } });

  async function sendNow(kind: 'nudge' | 'capture_now') {
    try {
      const result = await send.mutateAsync({ path: { thingId }, body: { kind, ...(kind === 'nudge' ? { message } : {}) } });
      setCommandId(result.cmd_id);
      setNudgeOpen(false);
      setMessage('');
    } catch (error) { toToast(error); }
  }


  if (isNotFound(report.error)) return <NotFoundPage />;
  if (report.isPending) return <LoadingState variant="live" />;
  if (report.isError) {
    return <ErrorNotice tone="danger" action={<Button variant="secondary" onClick={() => { void report.refetch(); }}>Try again</Button>}>We couldn’t load this assignment. Check your connection and try again.</ErrorNotice>;
  }

  const { assignment, timeline } = report.data;
  const current = status.data?.current?.assignment_id === assignmentId ? status.data.current : null;
  const state = current?.state ?? assignment.state ?? 'SCHEDULED';
  if (state === 'SCHEDULED') return <Navigate replace to={`/assignments/${assignmentId}/edit`} />;
  if (!isRunning(state)) return <Navigate replace to={`/assignments/${assignmentId}`} />;

  const offline = status.data ? !status.data.online : false;
  const lastSeen = status.data?.last_seen ?? null;
  const worked = Math.floor(workedSeconds(current?.totals) / 60);
  const pausedAt = [...timeline].filter(item => item.kind === 'transition' && item.state === 'PAUSED').sort((a, b) => b.ts.localeCompare(a.ts))[0]?.ts;

  async function cancelNow() {
    try {
      await cancel.mutateAsync({ path: { assignmentId } });
      await queryClient.invalidateQueries();
      notify({ message: 'Assignment cancelled.', tone: 'info' });
      void navigate('/assignments');
    } catch (error) {
      setConfirming(false);
      toToast(error);
    }
  }

  return <div className="grid gap-5">
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <h1 className="type-display-m m-0">{assignment.title}</h1>
      <StateChip state={state} label={offline && state === 'ACTIVE' ? `Running (last seen ${formatClock(lastSeen, timezone)})` : undefined} />
    </div>
    <p className="-mt-3 mb-0 text-sm text-muted-strong">{kindLabel(assignment.kind)} · {student.display_name}</p>

    {offline && <ErrorNotice>The desk is offline. It keeps recording on its own and sends everything when it reconnects. Minutes since {formatClock(lastSeen, timezone)} show as offline until the desk catches up.</ErrorNotice>}
    {state === 'PAUSED' && <ErrorNotice tone="info">{pausedAt ? `Paused at ${formatClock(pausedAt, timezone)}` : 'Paused'}</ErrorNotice>}

    <Card className="grid gap-4 p-4 sm:p-5">
      {status.isPending && !status.data ? (
        <div role="status" aria-busy="true" className="grid gap-3">
          <span className="sr-only">Loading desk status…</span>
          <Skeleton className="h-9 w-36" />
          <Skeleton className="h-3.5 w-full rounded-full" />
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline gap-x-3">
            <span className="type-stat tabular-nums">{worked} min</span>
            <span className="text-sm text-muted-strong">of {assignment.expected_minutes} · due {formatClock(assignment.due_by, timezone)}</span>
          </div>
          <LedgerBar totals={current?.totals} size="lg" />
        </>
      )}
    </Card>

    <Card className="grid gap-3 p-4 sm:p-5">
      <h2 className="m-0 text-base font-semibold">Check in</h2>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" disabled={state !== 'ACTIVE' || send.isPending} onClick={() => { void sendNow('capture_now'); }}><Eye aria-hidden />Peek</Button>
        <Button variant="secondary" disabled={state !== 'ACTIVE' || send.isPending} onClick={() => setNudgeOpen(!nudgeOpen)}><Send aria-hidden />Nudge</Button>
      </div>
      {nudgeOpen && <div className="grid gap-2">
        <p className="m-0">Choose a message or write your own.</p>
        {presets.data?.map(preset => <Button key={preset} variant="secondary" onClick={() => setMessage(preset)}>{preset}</Button>)}
        <label htmlFor="nudge-message">Message</label>
        <textarea id="nudge-message" maxLength={80} rows={2} value={message} onChange={event => setMessage(event.target.value)} className="min-h-20 w-full rounded-lg border border-line bg-surface p-3 text-sm text-ink" />
        <Button disabled={!message.trim() || send.isPending} onClick={() => { void sendNow('nudge'); }}>Send nudge</Button>
      </div>}
      {commandId && <p role="status" className="m-0 text-sm text-muted-strong">
        {!command.data || command.data.status === 'sent' ? 'Checking…' : command.data.status === 'device_offline' ? "The desk didn't answer. It may be offline." : command.data.verdict ? `${command.data.verdict.label.replaceAll('_', ' ').toLowerCase().replace(/^./, letter => letter.toUpperCase())}, ${command.data.verdict.confidence.toFixed(2)}` : command.data.status === 'done' && command.data.kind === 'capture_now' ? (command.dataUpdatedAt - Date.parse(command.data.issued_at) >= 120_000 ? 'No check result arrived.' : 'Checking…') : command.data.status === 'done' ? 'Sent to the desk.' : `Desk response: ${command.data.status.replaceAll('_', ' ')}`}
      </p>}
    </Card>

    <Timeline items={timeline} timezone={timezone} title="Activity" />

    <Button variant="danger" onClick={() => setConfirming(true)}>Cancel assignment</Button>
    <ConfirmDialog open={confirming} title="Cancel this assignment?" description={`${student.display_name} will see on the desk that it was cancelled. This can’t be undone.`}
      confirmLabel="Cancel assignment" busy={cancel.isPending} onConfirm={() => { void cancelNow(); }} onClose={() => setConfirming(false)} />
  </div>;
}
