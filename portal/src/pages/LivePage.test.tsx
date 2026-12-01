import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';
import type { DeviceStatus } from '../client';
import { HouseholdGate } from '../components/HouseholdGate';
import { assignment, ME, ONLINE_STATUS, SETTINGS, STUDENTS, report, timelineItem } from '../test/fixtures';
import { mockApi, renderWithProviders, type Routes as ApiRoutes } from '../test/render';
import { LivePage } from './LivePage';

function Where() { const l = useLocation(); return <p>at {l.pathname}</p>; }

const running = (state: 'ACTIVE' | 'PAUSED' = 'ACTIVE'): DeviceStatus => ({
  ...ONLINE_STATUS,
  current: {
    assignment_id: 'a1', title: 'Math worksheet 4.2', kind: 'homework', state, attempt: 1, started_at: '2026-12-01T10:07:00Z',
    current_label: 'WRITING', provisional: false,
    totals: { seconds: { on_task: 1500, unverified: 360 }, unverified_by_reason: { no_check: 360 } },
  },
});

const base = (status: DeviceStatus = running()): ApiRoutes => ({
  'GET /v1/me': ME,
  'GET /v1/households/h1/students': STUDENTS,
  'GET /v1/assignments/a1/report': report({ assignment: assignment({ state: status.current?.state ?? 'ACTIVE' }), windows: [], timeline: [timelineItem({ ts: '2026-12-01T10:30:00Z', text: 'Writing, checked on desk' })] }),
  'GET /v1/devices/desk001/status': status,
});

function renderLive(route = '/assignments/a1/live') {
  return renderWithProviders(
    <Routes>
      <Route element={<HouseholdGate />}>
        <Route path="/assignments/:assignmentId/live" element={<LivePage />} />
        <Route path="/assignments/:assignmentId" element={<Where />} />
        <Route path="/assignments" element={<Where />} />
      </Route>
    </Routes>,
    { route },
  );
}

describe('LivePage (P-07)', () => {
  it('shows the minutes so far, the ledger, the text timeline and the enabled Peek and Nudge', async () => {
    mockApi(base());
    renderLive();
    expect(await screen.findByText('31 min')).toBeInTheDocument();
    expect(screen.getByText(/of 45 · due 20:00/)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '25 min on task, 6 min unverified' })).toBeInTheDocument();
    expect(screen.getByText('Writing, checked on desk')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Peek' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Nudge' })).toBeEnabled();
  });

  it('sends a selected nudge and shows an offline response', async () => {
    const user = userEvent.setup();
    const command = { cmd_id: 'c1', kind: 'nudge', status: 'device_offline', issued_at: new Date().toISOString(), check_id: null, verdict: null };
    const { calls } = mockApi({ ...base(), 'GET /v1/devices/desk001/settings': SETTINGS,
      'GET /v1/nudge-presets': ['Nice focus today.'], 'POST /v1/devices/desk001/cmd': { ...command, status: 'sent' },
      'GET /v1/cmd/c1': command });
    renderLive();
    await user.click(await screen.findByRole('button', { name: 'Nudge' }));
    await user.click(await screen.findByRole('button', { name: 'Nice focus today.' }));
    await user.click(screen.getByRole('button', { name: 'Send nudge' }));
    expect(await screen.findByText("The desk didn't answer. It may be offline.")).toBeInTheDocument();
    expect(calls.find(call => call.method === 'POST')?.body).toEqual({ kind: 'nudge', message: 'Nice focus today.' });
  });

  it('shows the result of a Peek', async () => {
    const user = userEvent.setup();
    const command = { cmd_id: 'c2', kind: 'capture_now', status: 'done', issued_at: new Date().toISOString(), check_id: 'check',
      verdict: { label: 'WRITING', confidence: 0.86 } };
    mockApi({ ...base(), 'POST /v1/devices/desk001/cmd': { ...command, status: 'sent', verdict: null }, 'GET /v1/cmd/c2': command });
    renderLive();
    await user.click(await screen.findByRole('button', { name: 'Peek' }));
    expect(await screen.findByText('Writing, 0.86')).toBeInTheDocument();
  });

  it('shows who the desk is paused for and when', async () => {
    const api = base(running('PAUSED'));
    api['GET /v1/assignments/a1/report'] = report({ assignment: assignment({ state: 'PAUSED' }), windows: [], timeline: [timelineItem({ kind: 'transition', state: 'PAUSED', ts: '2026-12-01T10:42:00Z', text: 'Paused' })] });
    mockApi(api);
    renderLive();
    expect(await screen.findByText('Paused at 17:42')).toBeInTheDocument();
  });

  it('shows an offline desk as a lasting notice and labels the state with when it was last seen', async () => {
    const offline: DeviceStatus = { ...running(), online: false, last_seen: '2026-12-01T10:42:00Z' };
    mockApi(base(offline));
    renderLive();
    expect(await screen.findByText(/The desk is offline\./)).toBeInTheDocument();
    expect(screen.getByText('Running (last seen 17:42)')).toBeInTheDocument();
  });

  it('cancels only after a confirmation and then goes to the list', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base(), 'DELETE /v1/assignments/a1': new Response(null, { status: 204 }) });
    renderLive();
    await user.click(await screen.findByRole('button', { name: 'Cancel assignment' }));
    expect(calls.some(call => call.method === 'DELETE')).toBe(false);
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel assignment' }));
    expect(await screen.findByText('at /assignments')).toBeInTheDocument();
  });

  it('shows Not found, and no toast, for another household’s assignment', async () => {
    mockApi({ ...base(), 'GET /v1/assignments/a1/report': new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 }) });
    renderLive();
    expect(await screen.findByText('Not found')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('goes to the report once the assignment is no longer running', async () => {
    const api = base();
    api['GET /v1/assignments/a1/report'] = report({ assignment: assignment({ state: 'SUBMITTED' }) });
    mockApi(api);
    renderLive();
    expect(await screen.findByText('at /assignments/a1')).toBeInTheDocument();
  });
});

describe('LivePage polling', () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'setTimeout', 'clearTimeout', 'Date'] }); });
  afterEach(() => { vi.useRealTimers(); });

  it('polls the device status every 5 seconds', async () => {
    const { calls } = mockApi(base());
    renderLive();
    const statusCalls = () => calls.filter(call => call.path === '/v1/devices/desk001/status').length;
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(statusCalls()).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(statusCalls()).toBe(2);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(statusCalls()).toBe(3);
  });

  it('stops polling after a 404', async () => {
    const { calls } = mockApi({ ...base(), 'GET /v1/assignments/a1/report': new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 }) });
    renderLive();
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(screen.getByText('Not found')).toBeInTheDocument();
    const before = calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
    expect(calls.length).toBe(before);
  });

  it('polls the report timeline every 15 seconds, slower than the desk status', async () => {
    const { calls } = mockApi(base());
    renderLive();
    const reportCalls = () => calls.filter(call => call.path === '/v1/assignments/a1/report').length;
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(reportCalls()).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
    expect(reportCalls()).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(reportCalls()).toBe(2);
  });
});
