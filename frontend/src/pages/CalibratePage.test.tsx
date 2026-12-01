import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AssignmentView, PairingView } from '../client';
import { clearAdminUnlocked } from '../lib/assignments';
import { initialVisionSnapshot, type VisionSnapshot } from '../lib/vision/protocol';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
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
  unlockResponse,
}: {
  pairing?: PairingView | 'disabled';
  assignments?: AssignmentView[];
  calibrate409?: boolean;
  unlockResponse?: (body: Record<string, unknown>) => Response;
} = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const path = String(input).split('?')[0]!;
    const body = options?.body ? JSON.parse(String(options.body)) as Record<string, unknown> : {};
    if (path === '/api/state') return Response.json(makeDesk());
    if (path === '/api/pairing') {
      if (pairing === 'disabled') return Response.json({ detail: 'Not found' }, { status: 404 });
      return Response.json(pairing);
    }
    if (path === '/api/assignments') return Response.json(assignments);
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
  const view = renderWorkspace(<CalibratePage />, '/calibrate');
  return { ...view, fetchMock, calls: (path: string) => fetchMock.mock.calls.filter(([input]) => String(input).split('?')[0] === path) };
}

beforeEach(() => {
  snapshot = { ...initialVisionSnapshot };
  clearAdminUnlocked();
});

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

  it('locks calibration controls while an assignment is running', async () => {
    snapshot = { ...snapshot, status: 'running' };
    mountCalibrate({ pairing: makePairing({ pin_set: false }), assignments: [makeAssignment('ACTIVE')] });

    expect(await screen.findByText('Calibration and camera controls are locked while an assignment is running.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start calibration' })).toBeDisabled();
    expect(await screen.findByRole('button', { name: 'Stop camera' })).toBeDisabled();
  });
});
