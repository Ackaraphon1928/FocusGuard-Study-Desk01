import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AssignmentState, AssignmentView, PairingView } from '../client';
import { ADMIN_SESSION_MS, clearAdminUnlocked, isAdminUnlocked, markAdminUnlocked } from '../lib/assignments';
import { initialVisionSnapshot, type VisionSnapshot } from '../lib/vision/protocol';
import type { Settings } from '../lib/types';
import { makeDesk, metricsFixture } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { AdminPage } from './AdminPage';

const dev = vi.hoisted(() => ({ value: false }));
vi.mock('../lib/env', () => ({ isDevBuild: () => dev.value }));

let snapshot: VisionSnapshot;

function makeAssignment(state: AssignmentState): AssignmentView {
  return {
    assignment_id: 'asg-1',
    household_id: 'hh-1',
    student_id: 'stu-1',
    thing_id: 'desk-1',
    created_by: 'parent-1',
    kind: 'homework',
    title: 'Math worksheet 4.2',
    subject: 'Math',
    work_type: 'paper',
    expected_minutes: 45,
    start_after: '2026-11-30T10:00:00Z',
    due_by: '2026-11-30T13:00:00Z',
    allow_late: true,
    handin_methods: ['photo', 'mark_done'],
    handin_default: 'photo',
    state,
    seen_at: '2026-11-30T10:05:00Z',
    redo_count: 0,
    current: null,
    ledger: null,
  };
}

function makePairing(overrides: Partial<PairingView> = {}): PairingView {
  return {
    paired: false,
    code: null,
    expires_at: null,
    household_name: null,
    student_name: null,
    pin_set: true,
    ...overrides,
  };
}

interface MountOptions {
  calibrate409?: boolean;
  route?: string;
  pairing?: PairingView | 'disabled' | 'error';
  assignments?: AssignmentView[];
  unlockResponse?: (body: Record<string, unknown>) => Response;
  withSetupRoute?: boolean;
}

function mountPage({
  calibrate409 = false,
  route = '/settings/admin',
  pairing = 'disabled',
  assignments = [],
  unlockResponse,
  withSetupRoute = false,
}: MountOptions = {}) {
  let state = makeDesk();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const path = String(input).split('?')[0]!;
    const body = options?.body ? JSON.parse(String(options.body)) as Record<string, unknown> : {};
    if (path === '/api/state') return Response.json(state);
    if (path === '/api/pairing') {
      if (pairing === 'disabled') return Response.json({ detail: 'Not found' }, { status: 404 });
      if (pairing === 'error') return Response.json({ detail: 'Server error' }, { status: 500 });
      return Response.json(pairing);
    }
    if (path === '/api/assignments') return Response.json(assignments);
    if (path === '/api/admin/unlock' && options?.method === 'POST') {
      if (unlockResponse) return unlockResponse(body);
      return Response.json({ expires_at: '2026-11-30T14:10:00Z' });
    }
    if (path === '/api/vision/status') return Response.json(snapshot);
    if (path === '/api/metrics') return Response.json(metricsFixture);
    if (path === '/api/settings' && options?.method === 'PATCH') { state = { ...state, settings: body as unknown as Settings }; return Response.json(body); }
    if (path === '/api/vision/start') { snapshot = { ...snapshot, status: 'running', view: body.view as VisionSnapshot['view'] }; return Response.json(snapshot); }
    if (path === '/api/vision/stop') { snapshot = { ...snapshot, status: 'stopped' }; return Response.json(snapshot); }
    if (path === '/api/vision/view') { snapshot = { ...snapshot, view: body.view as VisionSnapshot['view'] }; return Response.json(snapshot); }
    if (path === '/api/vision/preview') { snapshot = { ...snapshot, previewEnabled: Boolean(body.enabled) }; return Response.json(snapshot); }
    if (path === '/api/vision/calibrate') return calibrate409 ? Response.json({ detail: 'Camera is not running' }, { status: 409 }) : Response.json(snapshot);
    if (path === '/api/mode') { state = { ...state, mode: body.mode as typeof state.mode }; return Response.json(state); }
    throw new Error(`Unexpected request: ${path}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  const element = withSetupRoute
    ? (
      <Routes>
        <Route path="/settings/admin" element={<AdminPage />} />
        <Route path="/setup" element={<h1>Setup route destination</h1>} />
      </Routes>
    )
    : <AdminPage />;
  const view = renderWorkspace(element, route);
  return { ...view, fetchMock, calls: (path: string) => fetchMock.mock.calls.filter(([input]) => String(input).split('?')[0] === path) };
}

beforeEach(() => {
  dev.value = false;
  snapshot = { ...initialVisionSnapshot };
  clearAdminUnlocked();
});

describe('Admin', () => {
  it('has a back link, guardian subtitle without placeholder PIN note, and the sessions form with the weights total', async () => {
    mountPage();
    expect(screen.getByRole('link', { name: 'Settings' })).toHaveAttribute('href', '/settings');
    expect(screen.getByRole('heading', { level: 1, name: 'Admin' })).toBeInTheDocument();
    expect(screen.queryByText('A desk PIN will protect this page once pairing is built.')).not.toBeInTheDocument();
    expect(screen.getByText('For your guardian: pairing, maintenance and device settings.')).toBeInTheDocument();
    expect(await screen.findByRole('switch', { name: /Start a session when you sit down/ })).toBeChecked();
    expect(screen.getByRole('spinbutton', { name: 'Pause after being away' })).toHaveValue(15);
    expect(screen.getByRole('spinbutton', { name: 'Minimum pose confidence' })).toHaveValue(0.6);
    expect(screen.getByText(/Total weight: 1\.000 of 1\.000/)).toBeInTheDocument();
  });

  it('shows a total that is not 1 in words, blocks the save and keeps the other fields untouched', async () => {
    const user = userEvent.setup();
    const { calls } = mountPage();
    const posture = await screen.findByRole('spinbutton', { name: 'Posture weight' });
    await user.clear(posture);
    await user.type(posture, '0.6');
    expect(screen.getByText(/Total weight: 1\.250 of 1\.000\. It must add up to 1\./)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByText('Weights add up to 1.250. Adjust them to total 1.00.')).toBeInTheDocument();
    expect(calls('/api/settings')).toHaveLength(0);
  });

  it('saves with the comfort fields and cloud consent preserved', async () => {
    const user = userEvent.setup();
    const original = makeDesk();
    const { fetchMock } = mountPage();
    await user.click(await screen.findByRole('switch', { name: /Start a session when you sit down/ }));
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByText('Settings saved')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith('/api/settings', expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ ...original.settings, auto_session: false }) }));
  });

  it('shows the camera section with its status and starts the camera', async () => {
    const user = userEvent.setup();
    const { calls } = mountPage();
    const camera = (await screen.findByRole('heading', { level: 2, name: 'Camera' })).closest('section, div[id]') as HTMLElement;
    expect(document.getElementById('camera')).toContainElement(screen.getByRole('heading', { level: 2, name: 'Camera' }));
    expect(await within(camera).findByText('Camera off')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Start camera' }));
    expect(await screen.findByRole('button', { name: 'Stop camera' })).toBeInTheDocument();
    expect(JSON.parse(String(calls('/api/vision/start')[0]![1]!.body))).toEqual({ camera_index: 0, view: 'front' });
    expect(await screen.findByText('Camera on')).toBeInTheDocument();
  });

  it('switches the view and explains calibration', async () => {
    const user = userEvent.setup();
    const { calls } = mountPage();
    await user.click(await screen.findByRole('radio', { name: 'Side' }));
    await waitFor(() => expect(calls('/api/vision/view')).toHaveLength(1));
    expect(JSON.parse(String(calls('/api/vision/view')[0]![1]!.body))).toEqual({ view: 'side' });
    expect(screen.getByText('Sit upright, look at your work, hold still for a few seconds.')).toBeInTheDocument();
  });

  it('turns an unready calibration (409) into a short toast', async () => {
    const user = userEvent.setup();
    mountPage({ calibrate409: true });
    await user.click(await screen.findByRole('button', { name: 'Calibrate posture' }));
    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Start the camera first.');
    expect(within(toast).queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
  });

  it('turns the local preview on by itself while the camera runs and off when leaving', async () => {
    snapshot = { ...snapshot, status: 'running' };
    const { calls, unmount } = mountPage();
    expect(await screen.findByAltText('Local camera preview with posture outline')).toHaveAttribute('src', '/api/vision/preview.mjpeg');
    expect(JSON.parse(String(calls('/api/vision/preview')[0]![1]!.body))).toEqual({ enabled: true });
    expect(screen.getByText(/never saved or sent, and it turns off when you leave this page/)).toBeInTheDocument();
    unmount();
    await waitFor(() => expect(calls('/api/vision/preview')).toHaveLength(2));
    expect(JSON.parse(String(calls('/api/vision/preview')[1]![1]!.body))).toEqual({ enabled: false });
  });

  it('turns the preview off when the tab is closed', async () => {
    snapshot = { ...snapshot, status: 'running' };
    const { calls } = mountPage();
    await screen.findByAltText('Local camera preview with posture outline');
    window.dispatchEvent(new Event('pagehide'));
    await waitFor(() => expect(calls('/api/vision/preview')).toHaveLength(2));
    expect(JSON.parse(String(calls('/api/vision/preview')[1]![1]!.body))).toEqual({ enabled: false });
  });

  it('keeps the preview off while the camera is off and lets you hide it', async () => {
    const user = userEvent.setup();
    const first = mountPage();
    expect(await screen.findByText('The preview appears once the camera is on.')).toBeInTheDocument();
    expect(first.calls('/api/vision/preview')).toHaveLength(0);
    first.unmount();
    snapshot = { ...snapshot, status: 'running', previewEnabled: false };
    const { calls } = mountPage();
    await user.click(await screen.findByRole('button', { name: 'Hide preview' }));
    await waitFor(() => expect(screen.queryByAltText(/Local camera preview/)).not.toBeInTheDocument());
    expect(JSON.parse(String(calls('/api/vision/preview').at(-1)![1]!.body))).toEqual({ enabled: false });
    expect(await screen.findByRole('button', { name: 'Show preview' })).toBeInTheDocument();
  });

  it('scrolls to the camera section for the #camera link', async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    mountPage({ route: '/settings/admin#camera' });
    await waitFor(() => expect(scroll).toHaveBeenCalled());
    expect(scroll.mock.contexts[0]).toBe(document.getElementById('camera'));
  });
});

describe('Admin developer section', () => {
  it('is hidden in a release build', async () => {
    mountPage();
    await screen.findByRole('switch', { name: /Start a session/ });
    expect(screen.queryByRole('heading', { name: 'Developer' })).not.toBeInTheDocument();
    for (const gone of [/Open the scenario lab/, /Show the PC camera lab/, /Data source/, /Diagnostics/]) expect(screen.queryByText(gone)).not.toBeInTheDocument();
  });

  it('shows the data source, scenario lab, vision source, PC camera lab and diagnostics in a development build', async () => {
    dev.value = true;
    const { calls } = mountPage();
    expect(await screen.findByRole('heading', { level: 2, name: 'Developer' })).toBeInTheDocument();
    expect(screen.getByText('Only in development builds.')).toBeInTheDocument();
    expect(screen.getByRole('radiogroup', { name: 'Data source' })).toBeInTheDocument();
    expect(screen.getByRole('radiogroup', { name: 'Vision source' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open the scenario lab' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show the PC camera lab' })).toBeInTheDocument();
    expect(await screen.findByText('Accepted readings')).toBeInTheDocument();
    expect(screen.getByText('Rejected readings')).toBeInTheDocument();
    expect(screen.getByText('Ingestion latency')).toBeInTheDocument();
    expect(calls('/api/mode')).toHaveLength(0);
  });

  it('asks before switching the data source because it ends the session', async () => {
    dev.value = true;
    const user = userEvent.setup();
    const { calls } = mountPage();
    await user.click(await screen.findByRole('radio', { name: 'Desk hardware' }));
    expect(await screen.findByText('This ends the current session and clears the readings.')).toBeInTheDocument();
    expect(calls('/api/mode')).toHaveLength(0);
    await user.click(screen.getByRole('button', { name: 'Keep current source' }));
    expect(calls('/api/mode')).toHaveLength(0);
    await user.click(screen.getByRole('radio', { name: 'Desk hardware' }));
    await user.click(screen.getByRole('button', { name: 'End session and switch' }));
    await waitFor(() => expect(calls('/api/mode')).toHaveLength(1));
    expect(JSON.parse(String(calls('/api/mode')[0]![1]!.body))).toEqual({ mode: 'hardware' });
  });
});

describe('Admin PIN gate (C-12)', () => {
  it('shows the PIN prompt and hides engine settings and camera controls until unlocked', async () => {
    mountPage({ pairing: makePairing({ pin_set: true }) });

    expect(await screen.findByLabelText('Desk PIN')).toBeInTheDocument();
    expect(screen.getByText('5 wrong tries: wait 10 minutes.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Unlock' })).toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: /Start a session/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 2, name: 'Camera' })).not.toBeInTheDocument();
  });

  it('validates 6-digit PIN locally and sends nothing when invalid', async () => {
    const user = userEvent.setup();
    const { calls } = mountPage({ pairing: makePairing({ pin_set: true }) });

    await user.type(await screen.findByLabelText('Desk PIN'), '123');
    await user.click(screen.getByRole('button', { name: 'Unlock' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Enter the 6-digit PIN.');
    expect(calls('/api/admin/unlock')).toHaveLength(0);
  });

  it('shows a calm toast on wrong PIN (401) and keeps settings hidden', async () => {
    const user = userEvent.setup();
    mountPage({
      pairing: makePairing({ pin_set: true }),
      unlockResponse: () => Response.json({ detail: 'Wrong PIN' }, { status: 401 }),
    });

    await user.type(await screen.findByLabelText('Desk PIN'), '000000');
    await user.click(screen.getByRole('button', { name: 'Unlock' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong PIN.');
    expect(screen.queryByRole('switch', { name: /Start a session/ })).not.toBeInTheDocument();
  });

  it('unlocks on 200, reveals settings and camera, offers pairing link, and locks again on Lock', async () => {
    const user = userEvent.setup();
    const { calls } = mountPage({ pairing: makePairing({ pin_set: true }) });

    await user.type(await screen.findByLabelText('Desk PIN'), '482913');
    await user.click(screen.getByRole('button', { name: 'Unlock' }));

    expect(await screen.findByRole('switch', { name: /Start a session when you sit down/ })).toBeInTheDocument();
    expect(calls('/api/admin/unlock')).toHaveLength(1);
    expect(JSON.parse(String(calls('/api/admin/unlock')[0]![1]!.body))).toEqual({ pin: '482913' });
    expect(screen.getByText('Admin unlocked')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Show pairing code' })).toHaveAttribute('href', '/setup');
    expect(screen.getByRole('heading', { level: 2, name: 'Camera' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Lock' }));
    expect(await screen.findByLabelText('Desk PIN')).toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: /Start a session/ })).not.toBeInTheDocument();
  });

  it('shows rate-limit toast on 429', async () => {
    const user = userEvent.setup();
    mountPage({
      pairing: makePairing({ pin_set: true }),
      unlockResponse: () => Response.json({ detail: 'Too many tries' }, { status: 429 }),
    });

    await user.type(await screen.findByLabelText('Desk PIN'), '111111');
    await user.click(screen.getByRole('button', { name: 'Unlock' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Too many tries. Wait 10 minutes.');
  });

  it('shows locked toast on 423 during an assignment with NO unlock-anyway dialog', async () => {
    const user = userEvent.setup();
    mountPage({
      pairing: makePairing({ pin_set: true }),
      assignments: [makeAssignment('ACTIVE')],
      unlockResponse: () => Response.json({ detail: 'Locked' }, { status: 423 }),
    });

    expect(await screen.findByText('Desk settings are locked while an assignment is running.')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Desk PIN'), '482913');
    await user.click(screen.getByRole('button', { name: 'Unlock' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Locked during an assignment.');
    expect(screen.queryByText(/Unlock anyway/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Unlock during an assignment/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('navigates to /setup when POST /api/admin/unlock returns 409 (No PIN set)', async () => {
    const user = userEvent.setup();
    mountPage({
      pairing: makePairing({ pin_set: true }),
      unlockResponse: () => Response.json({ detail: 'No PIN set' }, { status: 409 }),
      withSetupRoute: true,
    });

    await user.type(await screen.findByLabelText('Desk PIN'), '482913');
    await user.click(screen.getByRole('button', { name: 'Unlock' }));

    expect(await screen.findByRole('heading', { level: 1, name: 'Setup route destination' })).toBeInTheDocument();
  });

  it('shows a calm notice with setup link when pin_set is false', async () => {
    mountPage({ pairing: makePairing({ pin_set: false }) });

    expect(await screen.findByText('No desk PIN is set yet.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Set up desk PIN' })).toHaveAttribute('href', '/setup');
    expect(await screen.findByRole('switch', { name: /Start a session/ })).toBeInTheDocument();
  });

  it('re-locks automatically when the admin unlock window expires', async () => {
    expect(ADMIN_SESSION_MS).toBe(10 * 60 * 1000);
    mountPage({ pairing: makePairing({ pin_set: true }) });
    await screen.findByLabelText('Desk PIN');

    act(() => {
      markAdminUnlocked(60);
    });
    expect(isAdminUnlocked()).toBe(true);
    expect(await screen.findByText('Admin unlocked')).toBeInTheDocument();

    expect(await screen.findByLabelText('Desk PIN')).toBeInTheDocument();
    expect(isAdminUnlocked()).toBe(false);
  });

  it('keeps admin controls hidden and shows a retry notice when /api/pairing errors', async () => {
    mountPage({ pairing: 'error' });

    expect(await screen.findByText('Could not check admin access.', {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: /Start a session/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 2, name: 'Camera' })).not.toBeInTheDocument();
  });
});

describe('CameraSetup R48 lock safety', () => {
  it.each(['ACTIVE', 'PAUSED', 'HANDIN_PENDING'] as const)(
    'does not automatically turn preview on while an assignment is %s',
    async (assignmentState) => {
      snapshot = { ...snapshot, status: 'running', previewEnabled: false };
      const { calls, unmount } = mountPage({
        pairing: 'disabled',
        assignments: [makeAssignment(assignmentState)],
      });

      expect(await screen.findByText('Camera on')).toBeInTheDocument();
      expect(await screen.findByText('Desk settings and camera controls are locked while an assignment is running.')).toBeInTheDocument();
      await waitFor(() => expect(calls('/api/assignments').length).toBeGreaterThan(0));
      expect(calls('/api/vision/preview')).toHaveLength(0);
      expect(screen.queryByAltText('Local camera preview with posture outline')).not.toBeInTheDocument();

      unmount();
      expect(calls('/api/vision/preview')).toHaveLength(0);
    },
  );
});
