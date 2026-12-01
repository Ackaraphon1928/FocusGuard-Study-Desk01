import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';
import { CalibrationPrompt } from './CalibrationPrompt';
import { visionStatusKey } from '../lib/queries';
import { initialVisionSnapshot, type VisionSnapshot } from '../lib/vision/protocol';
import { renderWorkspace } from '../test/render';

type Calibration = { status: string; frames: number; required: number } | null;

function snapshot(status: VisionSnapshot['status'], calibration: Calibration, view: VisionSnapshot['view'] = 'front'): VisionSnapshot {
  const observation = calibration ? { result: { calibration } } as unknown as VisionSnapshot['observation'] : null;
  return { ...initialVisionSnapshot, status, view, observation };
}

const TITLE = 'Calibrate your posture first';

function RouteProbe() {
  const location = useLocation();
  return <p>route {location.pathname}</p>;
}

function setup(initial: VisionSnapshot, route = '/home') {
  let current = initial;
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input).split('?')[0];
    if (path === '/api/vision/status') return Response.json(current);
    if (path === '/api/state') return Response.json({});
    throw new Error(`Unexpected request: ${path}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  const view = renderWorkspace(
    <>
      <CalibrationPrompt />
      <Routes>
        <Route path="*" element={<RouteProbe />} />
      </Routes>
    </>,
    route,
  );
  // Query observers are notified on a timer, so wait one tick for the page to see this poll.
  const push = (next: VisionSnapshot) => {
    current = next;
    return act(async () => { view.queryClient.setQueryData(visionStatusKey, next); await new Promise(resolve => setTimeout(resolve, 10)); });
  };
  const calls = (path: string) => fetchMock.mock.calls.filter(([input]) => String(input).split('?')[0] === path);
  return { ...view, push, calls };
}

const uncalibrated = { status: 'needs_calibration', frames: 0, required: 18 };
const collecting = (frames: number) => ({ status: 'collecting', frames, required: 18 });
const ready = { status: 'ready', frames: 18, required: 18 };

afterEach(() => vi.unstubAllGlobals());

describe('CalibrationPrompt', () => {
  it('shows when the camera runs and posture is not calibrated', async () => {
    setup(snapshot('running', uncalibrated));
    expect(await screen.findByText(TITLE)).toBeInTheDocument();
    expect(screen.getByText(/Open the calibrate page to enter the desk PIN/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Calibrate now' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Later' })).toBeInTheDocument();
  });

  it('is a card on the page, not a dialog, so it cannot cover alerts, notices or toasts', async () => {
    setup(snapshot('running', uncalibrated));
    const title = await screen.findByText(TITLE);
    expect(title.closest('dialog')).toBeNull();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(title.closest('.z-30')).not.toBeNull(); // under the toast, alert and evidence notice (z-40 and up)
  });

  it('waits for the first observation so a saved calibration does not make it flash', async () => {
    const { calls, push } = setup(snapshot('running', null));
    await waitFor(() => expect(calls('/api/vision/status').length).toBeGreaterThan(0));
    await act(async () => {});
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
    await push(snapshot('running', ready));
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
  });

  it.each([
    ['calibrated', snapshot('running', ready)],
    ['collecting on its own', snapshot('running', collecting(4))],
    ['stopped', snapshot('stopped', uncalibrated)],
    ['starting', snapshot('loading', null)],
    ['starting without an observation', snapshot('running', null)],
  ])('stays hidden when the camera is %s', async (_name, state) => {
    const { calls } = setup(state);
    await waitFor(() => expect(calls('/api/vision/status').length).toBeGreaterThan(0));
    await act(async () => {});
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
  });

  it.each([
    '/settings/admin',
    '/calibrate',
  ])('stays off %s, which has its own calibration controls', async (route) => {
    const { calls } = setup(snapshot('running', uncalibrated), route);
    await waitFor(() => expect(calls('/api/vision/status').length).toBeGreaterThan(0));
    await act(async () => {});
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
  });

  it('"Calibrate now" navigates to /calibrate without triggering calibration', async () => {
    const { calls } = setup(snapshot('running', uncalibrated));
    await userEvent.click(await screen.findByRole('button', { name: 'Calibrate now' }));
    expect(await screen.findByText('route /calibrate')).toBeInTheDocument();
    expect(calls('/api/vision/calibrate')).toHaveLength(0);
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
  });

  it('"Later" hides it for the rest of that camera run', async () => {
    const { push, calls } = setup(snapshot('running', uncalibrated));
    await userEvent.click(await screen.findByRole('button', { name: 'Later' }));
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
    await push({ ...snapshot('running', uncalibrated), fps: 12 }); // the next poll
    await act(async () => {});
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
    expect(calls('/api/vision/calibrate')).toHaveLength(0);
  });

  it('comes back after the camera is stopped and started again', async () => {
    const { push } = setup(snapshot('running', uncalibrated));
    await userEvent.click(await screen.findByRole('button', { name: 'Later' }));
    await push(snapshot('stopped', null));
    await push(snapshot('running', uncalibrated));
    expect(await screen.findByText(TITLE)).toBeInTheDocument();
  });

  it('comes back when the view changes', async () => {
    const { push } = setup(snapshot('running', uncalibrated, 'front'));
    await userEvent.click(await screen.findByRole('button', { name: 'Later' }));
    await push(snapshot('running', uncalibrated, 'side'));
    expect(await screen.findByText(TITLE)).toBeInTheDocument();
  });
});
