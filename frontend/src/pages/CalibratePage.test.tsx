import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, type InitialEntry } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AssignmentView, PairingView } from '../client';
import { ToastProvider } from '../components/console';
import { clearAdminUnlocked } from '../lib/assignments';
import { visionStatusKey } from '../lib/queries';
import { initialVisionSnapshot, type VisionSnapshot } from '../lib/vision/protocol';
import { makeDesk } from '../test/fixtures';
import { CalibratePage } from './CalibratePage';

let snapshot: VisionSnapshot;

function makeAssignment(state: AssignmentView['state']): AssignmentView {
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

function mountCalibrate({
  pairing = makePairing(),
  assignments = [],
  calibrate409 = false,
  calibrateReply,
  unlockResponse,
  entry = '/calibrate',
}: {
  pairing?: PairingView | 'disabled';
  assignments?: AssignmentView[];
  calibrate409?: boolean;
  calibrateReply?: VisionSnapshot | ((current: VisionSnapshot) => VisionSnapshot);
  unlockResponse?: (body: Record<string, unknown>) => Response;
  entry?: InitialEntry;
} = {}) {
  let currentAssignments = assignments;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const path = String(input).split('?')[0]!;
    const body = options?.body ? JSON.parse(String(options.body)) as Record<string, unknown> : {};
    if (path === '/api/state') return Response.json(makeDesk());
    if (path === '/api/pairing') {
      if (pairing === 'disabled') return Response.json({ detail: 'Not found' }, { status: 404 });
      return Response.json(pairing);
    }
    if (path === '/api/assignments') return Response.json(currentAssignments);
    if (path === '/api/admin/unlock' && options?.method === 'POST') {
      if (unlockResponse) return unlockResponse(body);
      return Response.json({ expires_at: '2026-11-30T14:10:00Z' });
    }
    if (path === '/api/vision/status') return Response.json(snapshot);
    if (path === '/api/vision/start') { snapshot = { ...snapshot, status: 'running', view: body.view as VisionSnapshot['view'] }; return Response.json(snapshot); }
    if (path === '/api/vision/stop') { snapshot = { ...snapshot, status: 'stopped' }; return Response.json(snapshot); }
    if (path === '/api/vision/view') { snapshot = { ...snapshot, view: body.view as VisionSnapshot['view'] }; return Response.json(snapshot); }
    if (path === '/api/vision/preview') { snapshot = { ...snapshot, previewEnabled: Boolean(body.enabled) }; return Response.json(snapshot); }
    if (path === '/api/vision/calibrate') {
      if (calibrate409) return Response.json({ detail: 'Camera is not running' }, { status: 409 });
      if (calibrateReply) {
        snapshot = typeof calibrateReply === 'function' ? calibrateReply(snapshot) : calibrateReply;
        return Response.json(snapshot);
      }
      snapshot = {
        ...snapshot,
        observation: {
          type: 'result',
          fps: 15,
          inferenceMs: 12,
          landmarks: [],
          width: 640,
          height: 480,
          people: 1,
          result: {
            posture: 'UNKNOWN',
            confidence: 0,
            reason: 'calibrating',
            candidate: 'UNKNOWN',
            personDetected: true,
            geometry: null,
            calibration: { status: 'collecting', frames: 2, required: 30 },
          },
        },
      };
      return Response.json(snapshot);
    }
    throw new Error(`Unexpected request: ${path}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[entry]}>
        <ToastProvider>
          <CalibratePage />
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const pushStatus = async (next: VisionSnapshot) => {
    snapshot = next;
    await act(async () => {
      queryClient.setQueryData(visionStatusKey, next);
      await new Promise(resolve => setTimeout(resolve, 10));
    });
  };
  const setAssignments = async (next: AssignmentView[]) => {
    currentAssignments = next;
    await act(async () => {
      await queryClient.invalidateQueries();
    });
  };
  return {
    ...view,
    queryClient,
    fetchMock,
    pushStatus,
    setAssignments,
    calls: (path: string) => fetchMock.mock.calls.filter(([input]) => String(input).split('?')[0] === path),
  };
}

beforeEach(() => {
  snapshot = { ...initialVisionSnapshot };
  clearAdminUnlocked();
});

function makeCalibratingSnapshot(calibrationStatus: 'collecting' | 'ready' | 'needs_calibration', frames = 0, required = 30): VisionSnapshot {
  return {
    ...initialVisionSnapshot,
    status: 'running',
    observation: {
      type: 'result',
      fps: 15,
      inferenceMs: 12,
      landmarks: [],
      width: 640,
      height: 480,
      people: 1,
      result: {
        posture: 'UNKNOWN',
        confidence: 0,
        reason: calibrationStatus === 'ready' ? 'ok' : 'calibrating',
        candidate: 'UNKNOWN',
        personDetected: true,
        geometry: null,
        calibration: { status: calibrationStatus, frames, required },
      },
    },
  };
}

describe('CalibratePage', () => {
  it('shows the PIN gate first and never auto-calibrates or auto-opens preview', async () => {
    const user = userEvent.setup();
    snapshot = { ...snapshot, status: 'running' };
    const { calls } = mountCalibrate();

    const pinInput = await screen.findByLabelText('Desk PIN');
    expect(screen.queryByRole('button', { name: 'Start calibration' })).not.toBeInTheDocument();
    expect(calls('/api/vision/calibrate')).toHaveLength(0);
    expect(calls('/api/vision/preview')).toHaveLength(0);

    await user.type(pinInput, '123456');
    await user.click(screen.getByRole('button', { name: 'Unlock' }));

    expect(await screen.findByRole('button', { name: 'Start calibration' })).toBeInTheDocument();
    expect(calls('/api/vision/calibrate')).toHaveLength(0);
    expect(calls('/api/vision/preview')).toHaveLength(0);
    expect(screen.queryByAltText('Local camera preview with posture outline')).not.toBeInTheDocument();
  });

  it('starts calibration only when the user explicitly clicks Start calibration', async () => {
    const user = userEvent.setup();
    snapshot = { ...snapshot, status: 'running' };
    const { calls } = mountCalibrate({ pairing: makePairing({ pin_set: false }) });

    const startBtn = await screen.findByRole('button', { name: 'Start calibration' });
    expect(calls('/api/vision/calibrate')).toHaveLength(0);

    await user.click(startBtn);
    await waitFor(() => expect(calls('/api/vision/calibrate')).toHaveLength(1));
    expect(await screen.findByText('Collecting: 2 of 30 good frames.')).toBeInTheDocument();
    expect(screen.getByRole('progressbar', { name: 'Calibration progress' })).toHaveAttribute('aria-valuenow', '2');
  });

  it('turns an unready calibration (409) into a short toast without Try again', async () => {
    const user = userEvent.setup();
    const { calls } = mountCalibrate({ pairing: 'disabled', calibrate409: true });

    await user.click(await screen.findByRole('button', { name: 'Start calibration' }));
    await waitFor(() => expect(calls('/api/vision/calibrate')).toHaveLength(1));
    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Start the camera first.');
    expect(within(toast).queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
  });

  it('keeps local preview opt-in and turns it off when leaving the page', async () => {
    const user = userEvent.setup();
    snapshot = { ...snapshot, status: 'running' };
    const { calls, unmount } = mountCalibrate({ pairing: 'disabled' });

    const showBtn = await screen.findByRole('button', { name: 'Show preview' });
    expect(calls('/api/vision/preview')).toHaveLength(0);
    expect(screen.queryByAltText('Local camera preview with posture outline')).not.toBeInTheDocument();

    await user.click(showBtn);
    expect(await screen.findByAltText('Local camera preview with posture outline')).toHaveAttribute('src', '/api/vision/preview.mjpeg');
    expect(JSON.parse(String(calls('/api/vision/preview')[0]![1]!.body))).toEqual({ enabled: true });

    unmount();
    await waitFor(() => expect(calls('/api/vision/preview')).toHaveLength(2));
    expect(JSON.parse(String(calls('/api/vision/preview')[1]![1]!.body))).toEqual({ enabled: false });
  });

  it('lets a student calibrate during an assignment without a PIN while locking camera controls', async () => {
    const user = userEvent.setup();
    snapshot = { ...snapshot, status: 'running' };
    const { calls } = mountCalibrate({ pairing: makePairing({ pin_set: true }), assignments: [makeAssignment('ACTIVE')] });

    expect(await screen.findByText('Camera controls are locked while an assignment is running. You can still calibrate your posture.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Desk PIN')).not.toBeInTheDocument();
    const startBtn = screen.getByRole('button', { name: 'Start calibration' });
    expect(startBtn).toBeEnabled();
    expect(await screen.findByRole('button', { name: 'Stop camera' })).toBeDisabled();
    expect(screen.getByRole('radio', { name: 'Front' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Show preview' })).toBeDisabled();

    await user.click(startBtn);
    await waitFor(() => expect(calls('/api/vision/calibrate')).toHaveLength(1));
  });

  it('keeps Calibrate disabled until the camera reports collecting, so a second click cannot restart it', async () => {
    const user = userEvent.setup();
    snapshot = { ...snapshot, status: 'running', observation: null };
    const { calls, pushStatus } = mountCalibrate({
      pairing: 'disabled',
      calibrateReply: current => ({ ...current, observation: null }),
    });

    await user.click(await screen.findByRole('button', { name: 'Start calibration' }));
    await waitFor(() => expect(calls('/api/vision/calibrate')).toHaveLength(1));

    const busyBtn = await screen.findByRole('button', { name: 'Calibrating…' });
    expect(busyBtn).toBeDisabled();
    await user.click(busyBtn);
    expect(calls('/api/vision/calibrate')).toHaveLength(1);

    await pushStatus(makeCalibratingSnapshot('collecting', 3, 30));
    expect(screen.getByRole('button', { name: 'Calibrating…' })).toBeDisabled();
    expect(screen.getByText('Collecting: 3 of 30 good frames.')).toBeInTheDocument();

    await pushStatus(makeCalibratingSnapshot('ready', 30, 30));
    expect(await screen.findByRole('button', { name: 'Recalibrate posture' })).toBeEnabled();

    // Even when recalibrating from ready returns the previous ready snapshot, keep disabled until collecting arrives.
    await user.click(screen.getByRole('button', { name: 'Recalibrate posture' }));
    await waitFor(() => expect(calls('/api/vision/calibrate')).toHaveLength(2));
    expect(screen.getByRole('button', { name: 'Calibrating…' })).toBeDisabled();

    await pushStatus(makeCalibratingSnapshot('collecting', 1, 30));
    expect(screen.getByRole('button', { name: 'Calibrating…' })).toBeDisabled();
  });

  it('keeps Hide preview enabled and turns preview off on unmount even while locked', async () => {
    const user = userEvent.setup();
    snapshot = { ...snapshot, status: 'running' };
    const { calls, setAssignments, unmount } = mountCalibrate({ pairing: makePairing({ pin_set: false }) });

    await user.click(await screen.findByRole('button', { name: 'Show preview' }));
    expect(await screen.findByRole('button', { name: 'Hide preview' })).toBeEnabled();

    await setAssignments([makeAssignment('ACTIVE')]);
    expect(await screen.findByText('Camera controls are locked while an assignment is running. You can still calibrate your posture.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Hide preview' })).toBeEnabled();

    unmount();
    await waitFor(() => expect(calls('/api/vision/preview')).toHaveLength(2));
    expect(JSON.parse(String(calls('/api/vision/preview')[1]![1]!.body))).toEqual({ enabled: false });
  });

  it('returns to any safe internal from path and falls back for external paths', async () => {
    snapshot = makeCalibratingSnapshot('ready', 30, 30);
    const { unmount } = mountCalibrate({
      pairing: 'disabled',
      entry: { pathname: '/calibrate', state: { from: '/assignments/asg-1' } },
    });
    expect(screen.getByRole('link', { name: 'Assignment' })).toHaveAttribute('href', '/assignments/asg-1');
    expect(await screen.findByRole('link', { name: 'Back to Assignment' })).toHaveAttribute('href', '/assignments/asg-1');
    unmount();

    const custom = mountCalibrate({
      pairing: 'disabled',
      entry: { pathname: '/calibrate', state: { from: '/custom/path?tab=1' } },
    });
    expect(await screen.findByRole('button', { name: 'Recalibrate posture' })).toBeInTheDocument();
    const backLinks = screen.getAllByRole('link', { name: 'Back' });
    expect(backLinks).toHaveLength(2);
    for (const link of backLinks) expect(link).toHaveAttribute('href', '/custom/path?tab=1');
    custom.unmount();

    mountCalibrate({
      pairing: 'disabled',
      entry: { pathname: '/calibrate', state: { from: '//evil.example' } },
    });
    expect(screen.getByRole('link', { name: 'My desk' })).toHaveAttribute('href', '/desk');
    expect(await screen.findByRole('link', { name: 'Back to My desk' })).toHaveAttribute('href', '/desk');
  });
});
