import { act, cleanup, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AssignmentState, AssignmentView } from '../client';
import { listAssignmentsQueryKey } from '../client/@tanstack/react-query.gen';
import { PcCameraPanel } from './PcCameraPanel';
import { deskKeys, useDesk } from '../lib/queries';
import { initialVisionSnapshot, type VisionSnapshot, type PoseObservation } from '../lib/vision/protocol';
import { visionStatusKey } from '../lib/vision/usePcCamera';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import type { DeskState } from '../lib/types';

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

function Harness() {
  const { data } = useDesk();
  return data ? <PcCameraPanel state={data} /> : null;
}

function observation(): PoseObservation {
  return {
    type: 'result', people: 1, fps: 15.5, inferenceMs: 28, width: 640, height: 480, landmarks: [],
    result: {
      posture: 'GOOD', candidate: 'GOOD', confidence: 0.95, personDetected: true,
      geometry: { trackingMode: 'upper_body', headHeightRatio: 0.5, headOffsetRatio: 0, torsoAngleDeg: 0, shoulderAngleDeg: 0, forwardRatio: null, neckForwardRatio: null, confidence: 0.95, forwardSource: 'unavailable' },
      calibration: { status: 'ready', frames: 30, required: 30 }, reason: 'tracking_upper_body',
    },
  };
}

let currentState: DeskState;
let currentSnapshot: VisionSnapshot;
let backendSnapshot: VisionSnapshot;
let currentAssignments: AssignmentView[];
let fetchMock: ReturnType<typeof vi.fn<(input: RequestInfo | URL, options?: RequestInit) => Promise<Response>>>;
let getUserMedia: ReturnType<typeof vi.fn>;
const originalMediaDevices = Object.getOwnPropertyDescriptor(navigator, 'mediaDevices');

function calls(path: string) { return fetchMock.mock.calls.filter(([input]) => String(input).split('?')[0] === `/api${path}`); }

beforeEach(() => {
  currentState = makeDesk();
  currentSnapshot = { ...initialVisionSnapshot };
  backendSnapshot = { ...initialVisionSnapshot };
  currentAssignments = [];
  getUserMedia = vi.fn();
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia } });
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  vi.stubGlobal('Worker', vi.fn());
  vi.stubGlobal('createImageBitmap', vi.fn());
  fetchMock = vi.fn(async (input, options) => {
    const path = String(input).split('?')[0]!;
    if (path === '/api/state') return Response.json(currentState);
    if (path === '/api/assignments') return Response.json(currentAssignments);
    if (path === '/api/vision/status') return Response.json(currentSnapshot);
    const body = options?.body ? JSON.parse(String(options.body)) : {};
    if (path === '/api/vision/input') {
      if (body.mode === 'pc_camera') {
        backendSnapshot = currentSnapshot;
        currentState = { ...currentState, vision_source: 'pc_camera' };
        currentSnapshot = { ...currentSnapshot, inputMode: 'pc_camera', status: 'loading', view: body.view, frames: 0, observation: null };
        return Response.json({ ...currentSnapshot, browserToken: 'private-test-lease' });
      }
      currentSnapshot = { ...backendSnapshot, inputMode: 'python_backend' };
    } else if (path === '/api/vision/start') {
      currentState = { ...currentState, vision_source: currentState.mode === 'demo' ? 'pc_camera' : 'hardware_camera' };
      currentSnapshot = { ...currentSnapshot, status: 'running', cameraIndex: body.camera_index, view: body.view, delegate: 'CPU', observation: observation(), fps: 15.5, inferenceMs: 28, frames: 75 };
    } else if (path === '/api/vision/stop') {
      currentSnapshot = { ...currentSnapshot, status: 'stopped', observation: null, fps: 0, previewEnabled: false };
    } else if (path === '/api/vision/calibrate') {
      currentSnapshot = { ...currentSnapshot, observation: { ...observation(), result: { ...observation().result, posture: 'UNKNOWN', candidate: 'UNKNOWN', calibration: { status: 'collecting', frames: 1, required: 30 }, reason: 'calibrating' } } };
    } else if (path === '/api/vision/view') {
      currentSnapshot = { ...currentSnapshot, view: body.view, observation: null };
    } else if (path === '/api/vision/preview') {
      currentSnapshot = { ...currentSnapshot, previewEnabled: body.enabled };
    } else if (path === '/api/demo/vision-source') {
      currentState = { ...currentState, vision_source: body.source };
      currentSnapshot = { ...currentSnapshot, inputMode: 'python_backend', status: 'stopped', observation: null };
      return Response.json(currentState);
    } else throw new Error(`Unexpected request: ${path}`);
    return Response.json(currentSnapshot);
  });
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  if (originalMediaDevices) Object.defineProperty(navigator, 'mediaDevices', originalMediaDevices);
  else Reflect.deleteProperty(navigator, 'mediaDevices');
});

async function startRunning() {
  await userEvent.click(await screen.findByRole('button', { name: 'Start backend camera' }));
  await screen.findByText('Live Python vision');
}

describe('Python camera controls and monitoring', () => {
  it('polls metadata without starting capture, opening browser APIs or loading an image', async () => {
    renderWorkspace(<Harness />);
    await screen.findByRole('button', { name: 'Start backend camera' });
    await waitFor(() => expect(calls('/vision/status').length).toBeGreaterThan(0));
    expect(calls('/vision/start')).toHaveLength(0);
    expect(calls('/vision/stop')).toHaveLength(0);
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(Worker).not.toHaveBeenCalled();
    expect(createImageBitmap).not.toHaveBeenCalled();
    expect(document.querySelector('video')?.srcObject).toBeFalsy();
    expect(document.querySelector('canvas,img')).toBeNull();
    expect(screen.getByRole('checkbox', { name: 'Enable local debug preview' })).not.toBeChecked();
    expect(screen.getByRole('button', { name: 'Calibrate upright posture' })).toBeDisabled();
  });

  it('starts the selected backend camera and displays Python results without publishing browser metadata', async () => {
    renderWorkspace(<Harness />);
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Backend camera index' }), '2');
    await startRunning();
    expect(JSON.parse(String(calls('/vision/start')[0][1]?.body))).toEqual({ camera_index: 2, view: 'front' });
    expect(screen.getByText('15.5 actual FPS')).toBeInTheDocument();
    expect(screen.getByText('Python · CPU')).toBeInTheDocument();
    expect(screen.getByText('Calibrated')).toBeInTheDocument();
    expect(screen.getByLabelText('Python tracking diagnostics')).toHaveTextContent('75 processed frames');
    expect(calls('/demo/vision')).toHaveLength(0);
    expect(calls('/demo/vision-source')).toHaveLength(0);
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(screen.getByRole('combobox', { name: 'Backend camera index' })).toBeDisabled();
  });

  it('uses subsequent status snapshots for live labels and diagnostics', async () => {
    renderWorkspace(<Harness />);
    await startRunning();
    currentSnapshot = { ...currentSnapshot, fps: 12.1, frames: 100, observation: { ...observation(), result: { ...observation().result, posture: 'SLOUCH', candidate: 'SLOUCH' } } };
    await screen.findByText('12.1 actual FPS', {}, { timeout: 1800 });
    expect(screen.getByLabelText('Python tracking diagnostics')).toHaveTextContent('Candidate: SLOUCH');
    expect(screen.getByLabelText('Python tracking diagnostics')).toHaveTextContent('100 processed frames');
    expect(calls('/vision/status').length).toBeGreaterThan(1);
  });

  it.each(['world', 'normalized'] as const)('displays Python %s neck evidence and foreground selection without deriving posture in the browser', async (source) => {
    const observed = observation();
    observed.people = 2;
    observed.result.subject = { index: 1, ambiguous: false, detected: 2, reason: 'dominant_foreground' };
    observed.result.geometry!.upperBody = {
      shoulderSpanRatio: .45, faceSpanRatio: .18, faceReference: 'ears',
      headHeightRatio: .4, headOffsetRatio: 0, shoulderAngleDeg: 0,
      headLevelRatio: null, shoulderLevelRatio: null,
      headRollDeg: 0, headPitchRatio: .2, facePitchRatio: .5, confidence: .95,
      neckDepthSource: source, neckDepthRatio: .5, neckHeightRatio3d: .35, neckInclinationDeg: 54.64,
    };
    currentSnapshot = { ...currentSnapshot, status: 'running', delegate: 'CPU', observation: observed };
    renderWorkspace(<Harness />);
    const diagnostics = await screen.findByLabelText('Python tracking diagnostics');
    await waitFor(() => expect(diagnostics).toHaveTextContent('Neck inclination: 54.6°'));
    expect(diagnostics).toHaveTextContent(source === 'world' ? 'World coordinates' : 'Normalized coordinates');
    expect(diagnostics).toHaveTextContent('relative depth, not camera distance');
    expect(diagnostics).toHaveTextContent('Detected people: 2 · Selected foreground: 2');
    expect(diagnostics).toHaveTextContent('Candidate: GOOD');
    expect(calls('/demo/vision')).toHaveLength(0);
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(Worker).not.toHaveBeenCalled();
  });

  it('shows uncertain competing subjects and preserves Python UNKNOWN without depth claims', async () => {
    const observed = observation();
    observed.people = 2;
    observed.result = { ...observed.result, posture: 'UNKNOWN', candidate: 'UNKNOWN', geometry: null,
      reason: 'multiple_people', subject: { index: null, ambiguous: true, detected: 2, reason: 'unreliable_competing_subject' } };
    currentSnapshot = { ...currentSnapshot, status: 'running', delegate: 'CPU', observation: observed };
    renderWorkspace(<Harness />);
    const diagnostics = await screen.findByLabelText('Python tracking diagnostics');
    expect(diagnostics).toHaveTextContent('Detected people: 2 · Subject selection is uncertain');
    expect(diagnostics).toHaveTextContent('Candidate: UNKNOWN');
    expect(diagnostics).not.toHaveTextContent('Neck inclination');
    expect(await screen.findByText(/Keep one person clearly in the foreground/)).toBeInTheDocument();
  });

  it('presents a Python head-only bow as SLOUCH without inventing shoulder or torso angles', async () => {
    const observed = observation();
    observed.result = { ...observed.result, posture: 'SLOUCH', candidate: 'SLOUCH', reason: 'tracking_head_bow',
      geometry: { trackingMode: 'head_only', headHeightRatio: null, headOffsetRatio: null,
        torsoAngleDeg: null, shoulderAngleDeg: null, forwardRatio: null, neckForwardRatio: null,
        forwardSource: 'unavailable', confidence: .96,
        headBow: { noseEarPitchRatio: .68, eyeEarPitchRatio: .37, mouthPitchRatio: .2,
          headRollDeg: 4, noseOffsetRatio: 0, eyeOffsetRatio: 0, mouthOffsetRatio: 0,
          eyeSpanRatio: .2, faceSpanRatio: .3, confidence: .96 } } };
    currentSnapshot = { ...currentSnapshot, status: 'running', delegate: 'CPU', observation: observed };
    renderWorkspace(<Harness />);
    const diagnostics = await screen.findByLabelText('Python tracking diagnostics');
    expect(diagnostics).toHaveTextContent('Head only · pronounced bow');
    expect(diagnostics).toHaveTextContent('Candidate: SLOUCH');
    expect(diagnostics).not.toHaveTextContent('Full body');
    expect(diagnostics).not.toHaveTextContent('Neck inclination');
    expect(screen.getByText('Face landmark reliability')).toBeInTheDocument();
    expect(screen.getByText('96%')).toBeInTheDocument();
    expect(screen.getByText('Body angle')).toBeInTheDocument();
    expect(screen.getByText('Unavailable')).toBeInTheDocument();
    expect(screen.queryByText('Torso angle')).not.toBeInTheDocument();
    expect(screen.queryByText('Shoulder tilt')).not.toBeInTheDocument();
    expect(await screen.findByText(/this head-only path can report SLOUCH only/)).toBeInTheDocument();
  });

  it('sends calibration and view controls to Python rather than applying local posture logic', async () => {
    renderWorkspace(<Harness />);
    await startRunning();
    await userEvent.click(screen.getByRole('button', { name: 'Recalibrate upright posture' }));
    expect(await screen.findByText('Collecting')).toBeInTheDocument();
    expect(JSON.parse(String(calls('/vision/calibrate')[0][1]?.body))).toEqual({});
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Camera view' }), 'side');
    await waitFor(() => expect(calls('/vision/view')).toHaveLength(1));
    expect(JSON.parse(String(calls('/vision/view')[0][1]?.body))).toEqual({ view: 'side' });
    expect(currentSnapshot.view).toBe('side');
  });

  it('streams the local debug preview only after explicit opt-in and removes it when disabled', async () => {
    renderWorkspace(<Harness />);
    await startRunning();
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
    const preview = screen.getByRole('checkbox', { name: 'Enable local debug preview' });
    await userEvent.click(preview);
    expect(await screen.findByRole('img', { name: 'Optional Python camera preview with pose overlay' })).toHaveAttribute('src', '/api/vision/preview.mjpeg');
    expect(JSON.parse(String(calls('/vision/preview')[0][1]?.body))).toEqual({ enabled: true });
    await userEvent.click(preview);
    await waitFor(() => expect(screen.queryByRole('img')).not.toBeInTheDocument());
    expect(JSON.parse(String(calls('/vision/preview')[1][1]?.body))).toEqual({ enabled: false });
  });

  it('reports backend startup errors and allows retry without browser permissions', async () => {
    const defaultFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((input, options) => String(input) === '/api/vision/start'
      ? Promise.resolve(Response.json({ detail: 'Camera 0 could not be opened. Close other camera apps.' }, { status: 503 })) : defaultFetch(input, options));
    renderWorkspace(<Harness />);
    await userEvent.click(await screen.findByRole('button', { name: 'Start backend camera' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Camera 0 could not be opened');
    expect(screen.getByRole('button', { name: 'Start backend camera' })).toBeEnabled();
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it.each(['stop', 'unmount', 'hidden tab', 'mode change', 'source change'] as const)('stops a UI-owned Python camera on %s and retains explicit source selection', async (action) => {
    const mounted = renderWorkspace(<Harness />);
    await startRunning();
    if (action === 'stop') await userEvent.click(screen.getByRole('button', { name: 'Stop camera' }));
    else if (action === 'unmount') mounted.unmount();
    else await act(async () => {
      if (action === 'hidden tab') {
        vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
        document.dispatchEvent(new Event('visibilitychange'));
      } else {
        currentState = action === 'mode change' ? { ...currentState, mode: 'hardware', vision_source: 'hardware_camera' } : { ...currentState, vision_source: 'simulated' };
        mounted.queryClient.setQueryData(deskKeys.state, currentState);
      }
    });
    await waitFor(() => expect(calls('/vision/stop')).toHaveLength(1));
    expect(calls('/vision/stop')[0][1]?.keepalive).toBe(true);
    expect(calls('/demo/vision-source')).toHaveLength(0);
    expect(calls('/demo/vision')).toHaveLength(0);
  });

  it('preserves a pre-existing headless pipeline when the dashboard unmounts', async () => {
    currentState = makeDesk({ mode: 'hardware', vision_source: 'hardware_camera' });
    currentSnapshot = { ...currentSnapshot, status: 'running', delegate: 'CPU', view: 'side', cameraIndex: 1, fps: 15.5, observation: observation() };
    const mounted = renderWorkspace(<Harness />);
    await screen.findByText('Live Python vision');
    expect(screen.getByRole('combobox', { name: 'Camera view' })).toHaveValue('side');
    expect(screen.getByRole('combobox', { name: 'Backend camera index' })).toHaveValue('1');
    mounted.unmount();
    expect(calls('/vision/start')).toHaveLength(0);
    expect(calls('/vision/stop')).toHaveLength(0);
  });

  it('allows the same Python camera controls in the hardware workspace', async () => {
    currentState = makeDesk({ mode: 'hardware', vision_source: 'hardware_camera' });
    renderWorkspace(<Harness />);
    await startRunning();
    expect(currentState.vision_source).toBe('hardware_camera');
    expect(screen.queryByRole('button', { name: 'Use simulated vision' })).not.toBeInTheDocument();
    expect(screen.getByText(/Python camera observations join the real sensor metadata/)).toBeInTheDocument();
  });

  it('stops Python before explicitly switching back to simulated vision', async () => {
    renderWorkspace(<Harness />);
    await startRunning();
    await userEvent.click(await screen.findByRole('button', { name: 'Use simulated vision' }));
    await waitFor(() => expect(calls('/demo/vision-source')).toHaveLength(1));
    const paths = fetchMock.mock.calls.map(([input]) => String(input));
    expect(paths.indexOf('/api/vision/stop')).toBeLessThan(paths.indexOf('/api/demo/vision-source'));
    expect(JSON.parse(String(calls('/demo/vision-source')[0][1]?.body))).toEqual({ source: 'simulated' });
    expect(currentState.vision_source).toBe('simulated');
  });

  it('compensates a late Start response after Stop instead of reviving the camera', async () => {
    let resolveStart!: (response: Response) => void;
    const defaultFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((input, options) => String(input) === '/api/vision/start'
      ? new Promise<Response>((resolve) => { resolveStart = resolve; }) : defaultFetch(input, options));
    renderWorkspace(<Harness />);
    await userEvent.click(await screen.findByRole('button', { name: 'Start backend camera' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Starting the camera attached to the Python backend');
    await userEvent.click(screen.getByRole('button', { name: 'Stop camera' }));
    await act(async () => resolveStart(Response.json({ ...initialVisionSnapshot, status: 'running' })));
    await waitFor(() => expect(calls('/vision/stop')).toHaveLength(2));
    expect(screen.queryByText('Live Python vision')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start backend camera' })).toBeEnabled();
  });

  it('displays asynchronous Python pipeline errors from polling', async () => {
    const mounted = renderWorkspace(<Harness />);
    await startRunning();
    await act(async () => {
      currentSnapshot = { ...currentSnapshot, status: 'error', error: 'The camera disconnected. Reconnect it and start again.', observation: null };
      mounted.queryClient.setQueryData(visionStatusKey, currentSnapshot);
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('The camera disconnected');
    expect(screen.getByRole('button', { name: 'Start backend camera' })).toBeEnabled();
  });
});

class CameraSocket {
  static OPEN = 1;
  static CONNECTING = 0;
  static instances: CameraSocket[] = [];
  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  send = vi.fn<(blob: Blob) => void>();
  close = vi.fn(() => { this.readyState = 3; });
  constructor(readonly url: string, readonly protocols: string[]) { CameraSocket.instances.push(this); }
  open() { this.readyState = 1; this.onopen?.(); }
  acknowledge(next: VisionSnapshot) { currentSnapshot = next; this.onmessage?.({ data: JSON.stringify(next) }); }
}

function setupBrowserCamera() {
  const track = { stop: vi.fn(), onended: null };
  const stream = { getTracks: () => [track], getVideoTracks: () => [track] } as unknown as MediaStream;
  getUserMedia.mockResolvedValue(stream);
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue();
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'readyState', 'get').mockReturnValue(4);
  vi.spyOn(HTMLVideoElement.prototype, 'videoWidth', 'get').mockReturnValue(1280);
  vi.spyOn(HTMLVideoElement.prototype, 'videoHeight', 'get').mockReturnValue(720);
  const drawImage = vi.fn();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ drawImage } as unknown as CanvasRenderingContext2D);
  const toBlob = vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(callback => callback(new Blob(['jpeg'], { type: 'image/jpeg' })));
  CameraSocket.instances = [];
  vi.stubGlobal('WebSocket', CameraSocket);
  return { track, stream, drawImage, toBlob };
}

async function startPcMode() {
  await userEvent.click(await screen.findByRole('checkbox', { name: 'PC camera mode' }));
  await waitFor(() => expect(CameraSocket.instances).toHaveLength(1));
  await act(async () => CameraSocket.instances[0].open());
  return CameraSocket.instances[0];
}

function pcResult(): VisionSnapshot {
  return { ...initialVisionSnapshot, inputMode: 'pc_camera', status: 'running', delegate: 'CPU', observation: observation(), fps: 9.3, inferenceMs: 28, frames: 1 };
}

describe('PC webcam input with Python inference', () => {
  it('requests browser permission only after activating PC mode and keeps its lease out of public query data', async () => {
    setupBrowserCamera();
    const mounted = renderWorkspace(<Harness />);
    await screen.findByRole('checkbox', { name: 'PC camera mode' });
    expect(getUserMedia).not.toHaveBeenCalled();
    getUserMedia.mockImplementation(async () => {
      expect(JSON.parse(String(calls('/vision/input')[0][1]?.body))).toEqual({ mode: 'pc_camera', view: 'front' });
      return { getTracks: () => [], getVideoTracks: () => [] } as unknown as MediaStream;
    });
    const socket = await startPcMode();
    expect(getUserMedia).toHaveBeenCalledWith({ audio: false, video: { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15, max: 30 } } });
    expect(socket.url).toBe(`ws://${window.location.host}/api/vision/pc-camera`);
    expect(socket.protocols).toEqual(['focusguard-pc', 'private-test-lease']);
    expect(socket.url).not.toContain('private-test-lease');
    expect(mounted.queryClient.getQueryData(visionStatusKey)).not.toHaveProperty('browserToken');
    expect(Worker).not.toHaveBeenCalled();
    expect(createImageBitmap).not.toHaveBeenCalled();
    expect(calls('/demo/vision')).toHaveLength(0);
  });

  it('sends bounded JPEG frames with one in flight and renders only Python ACK labels', async () => {
    const { drawImage, toBlob } = setupBrowserCamera();
    renderWorkspace(<Harness />);
    const socket = await startPcMode();
    expect(socket.send).toHaveBeenCalledOnce();
    expect(socket.send.mock.calls[0][0]).toBeInstanceOf(Blob);
    expect(socket.send.mock.calls[0][0].type).toBe('image/jpeg');
    expect(drawImage).toHaveBeenCalledWith(screen.getByLabelText('PC camera local preview'), 0, 0, 640, 360);
    expect(toBlob).toHaveBeenCalledWith(expect.any(Function), 'image/jpeg', 0.7);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 230)); });
    expect(socket.send).toHaveBeenCalledOnce();
    expect(screen.queryByText('PC camera → Python')).not.toBeInTheDocument();
    await act(async () => socket.acknowledge(pcResult()));
    expect(await screen.findByText('PC camera → Python')).toBeInTheDocument();
    expect(screen.getByLabelText('Python tracking diagnostics')).toHaveTextContent('Candidate: GOOD');
    await waitFor(() => expect(socket.send).toHaveBeenCalledTimes(2));
    expect(calls('/demo/vision')).toHaveLength(0);
  });

  it('turns PC mode off and restores a running native pipeline without stopping it', async () => {
    const { track } = setupBrowserCamera();
    currentSnapshot = { ...initialVisionSnapshot, status: 'running', view: 'side', cameraIndex: 2, observation: observation(), frames: 99, delegate: 'CPU' };
    const mounted = renderWorkspace(<Harness />);
    const socket = await startPcMode();
    await act(async () => socket.acknowledge(pcResult()));
    await userEvent.click(screen.getByRole('checkbox', { name: 'PC camera mode' }));
    expect(await screen.findByText('Live Python vision')).toBeInTheDocument();
    expect(JSON.parse(String(calls('/vision/input')[1][1]?.body))).toEqual({ mode: 'python_backend', token: 'private-test-lease' });
    expect(track.stop).toHaveBeenCalledOnce();
    expect(socket.close).toHaveBeenCalledOnce();
    expect(screen.getByRole('combobox', { name: 'Camera view' })).toHaveValue('side');
    expect(screen.getByRole('combobox', { name: 'Backend camera index' })).toHaveValue('2');
    expect(screen.getByText('Calibrated')).toBeInTheDocument();
    mounted.unmount();
    expect(calls('/vision/stop')).toHaveLength(0);
    expect(calls('/demo/vision-source')).toHaveLength(0);
  });

  it('restores the backend when browser permission is denied', async () => {
    setupBrowserCamera();
    getUserMedia.mockRejectedValue(new DOMException('Denied', 'NotAllowedError'));
    renderWorkspace(<Harness />);
    await userEvent.click(await screen.findByRole('checkbox', { name: 'PC camera mode' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Camera permission was denied');
    await waitFor(() => expect(calls('/vision/input')).toHaveLength(2));
    expect(screen.getByRole('checkbox', { name: 'PC camera mode' })).not.toBeChecked();
    expect(CameraSocket.instances).toHaveLength(0);
    expect(calls('/vision/stop')).toHaveLength(0);
  });

  it('releases a late permission stream after PC mode was turned off', async () => {
    const { track, stream } = setupBrowserCamera();
    let allow!: (stream: MediaStream) => void;
    getUserMedia.mockImplementation(() => new Promise<MediaStream>(resolve => { allow = resolve; }));
    renderWorkspace(<Harness />);
    await userEvent.click(await screen.findByRole('checkbox', { name: 'PC camera mode' }));
    await waitFor(() => expect(getUserMedia).toHaveBeenCalledOnce());
    await userEvent.click(screen.getByRole('checkbox', { name: 'PC camera mode' }));
    await act(async () => allow(stream));
    expect(track.stop).toHaveBeenCalledOnce();
    expect(CameraSocket.instances).toHaveLength(0);
    expect(calls('/vision/stop')).toHaveLength(0);
    expect(screen.getByRole('checkbox', { name: 'PC camera mode' })).not.toBeChecked();
  });

  it('restores a lease from a late activation response without requesting camera access', async () => {
    setupBrowserCamera();
    let activate!: (response: Response) => void;
    const defaultFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((input, options) => String(input) === '/api/vision/input' && JSON.parse(String(options?.body)).mode === 'pc_camera'
      ? new Promise<Response>(resolve => { activate = resolve; }) : defaultFetch(input, options));
    renderWorkspace(<Harness />);
    await userEvent.click(await screen.findByRole('checkbox', { name: 'PC camera mode' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'PC camera mode' }));
    await act(async () => activate(Response.json({ ...initialVisionSnapshot, inputMode: 'pc_camera', status: 'loading', browserToken: 'private-test-lease' })));
    await waitFor(() => expect(calls('/vision/input')).toHaveLength(2));
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(CameraSocket.instances).toHaveLength(0);
  });

  it.each(['stop', 'unmount', 'hidden tab', 'mode change', 'source change'] as const)('releases PC mode and restores backend on %s', async action => {
    const { track } = setupBrowserCamera();
    const mounted = renderWorkspace(<Harness />);
    const socket = await startPcMode();
    await act(async () => socket.acknowledge(pcResult()));
    if (action === 'stop') await userEvent.click(screen.getByRole('button', { name: 'Stop camera' }));
    else if (action === 'unmount') mounted.unmount();
    else await act(async () => {
      if (action === 'hidden tab') {
        vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
        document.dispatchEvent(new Event('visibilitychange'));
      } else {
        currentState = action === 'mode change' ? { ...currentState, mode: 'hardware', vision_source: 'hardware_camera' } : { ...currentState, vision_source: 'simulated' };
        mounted.queryClient.setQueryData(deskKeys.state, currentState);
      }
    });
    await waitFor(() => expect(calls('/vision/input')).toHaveLength(2));
    expect(track.stop).toHaveBeenCalledOnce();
    expect(socket.close).toHaveBeenCalledOnce();
    expect(calls('/vision/stop')).toHaveLength(0);
    expect(calls('/demo/vision-source')).toHaveLength(0);
  });

  it('restores on socket loss and never silently reopens the webcam', async () => {
    const { track } = setupBrowserCamera();
    renderWorkspace(<Harness />);
    const socket = await startPcMode();
    await act(async () => socket.onclose?.());
    expect(await screen.findByRole('alert')).toHaveTextContent('connection closed');
    await waitFor(() => expect(calls('/vision/input')).toHaveLength(2));
    expect(track.stop).toHaveBeenCalledOnce();
    expect(getUserMedia).toHaveBeenCalledOnce();
    expect(screen.getByRole('checkbox', { name: 'PC camera mode' })).not.toBeChecked();
  });

  it('keeps the PC toggle disabled in the hardware workspace', async () => {
    setupBrowserCamera();
    currentState = makeDesk({ mode: 'hardware', vision_source: 'hardware_camera' });
    renderWorkspace(<Harness />);
    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'PC camera mode' })).toBeDisabled());
    expect(screen.getByRole('button', { name: 'Start backend camera' })).toBeEnabled();
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it('leaves a different browser-owned PC mode untouched', async () => {
    setupBrowserCamera();
    currentSnapshot = pcResult();
    const mounted = renderWorkspace(<Harness />);
    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'PC camera mode' })).toBeDisabled());
    expect(screen.getByRole('button', { name: 'Stop camera' })).toBeDisabled();
    mounted.unmount();
    expect(calls('/vision/input')).toHaveLength(0);
    expect(calls('/vision/stop')).toHaveLength(0);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it('selects simulated vision directly without briefly reopening native capture', async () => {
    const { track } = setupBrowserCamera();
    currentSnapshot = { ...initialVisionSnapshot, status: 'running', delegate: 'CPU', observation: observation() };
    const mounted = renderWorkspace(<Harness />);
    const socket = await startPcMode();
    await act(async () => socket.acknowledge(pcResult()));
    await userEvent.click(await screen.findByRole('button', { name: 'Use simulated vision' }));
    await waitFor(() => expect(calls('/demo/vision-source')).toHaveLength(1));
    expect(calls('/vision/input')).toHaveLength(1);
    expect(JSON.parse(String(calls('/vision/input')[0][1]?.body)).mode).toBe('pc_camera');
    expect(calls('/vision/stop')).toHaveLength(0);
    expect(track.stop).toHaveBeenCalledOnce();
    expect(socket.close).toHaveBeenCalledOnce();
    mounted.unmount();
    expect(calls('/vision/stop')).toHaveLength(0);
  });

  it('does not let a cancelled native Start response stop a newer PC pipeline', async () => {
    setupBrowserCamera();
    let finishStart!: (response: Response) => void;
    const defaultFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((input, options) => String(input) === '/api/vision/start'
      ? new Promise<Response>(resolve => { finishStart = resolve; }) : defaultFetch(input, options));
    renderWorkspace(<Harness />);
    await userEvent.click(await screen.findByRole('button', { name: 'Start backend camera' }));
    await userEvent.click(screen.getByRole('button', { name: 'Stop camera' }));
    const socket = await startPcMode();
    await act(async () => socket.acknowledge(pcResult()));
    await act(async () => finishStart(Response.json({ ...initialVisionSnapshot, status: 'running' })));
    expect(calls('/vision/stop')).toHaveLength(1);
    expect(socket.close).not.toHaveBeenCalled();
    expect(screen.getByText('PC camera → Python')).toBeInTheDocument();
  });

  it('does not let a stale PC activation clear a newer browser session', async () => {
    const { track, stream } = setupBrowserCamera();
    let finishOldActivation!: (response: Response) => void;
    let activations = 0;
    const defaultFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((input, options) => {
      if (String(input) === '/api/vision/input') {
        const body = JSON.parse(String(options?.body));
        if (body.mode === 'pc_camera' && ++activations === 1) return new Promise<Response>(resolve => { finishOldActivation = resolve; });
        if (body.token === 'old-lease') return Promise.resolve(Response.json({ detail: 'Lease already replaced' }, { status: 409 }));
      }
      return defaultFetch(input, options);
    });
    renderWorkspace(<Harness />);
    await userEvent.click(await screen.findByRole('checkbox', { name: 'PC camera mode' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'PC camera mode' }));
    const socket = await startPcMode();
    await act(async () => socket.acknowledge(pcResult()));
    await act(async () => finishOldActivation(Response.json({ ...initialVisionSnapshot, inputMode: 'pc_camera', status: 'loading', browserToken: 'old-lease' })));
    await waitFor(() => expect(calls('/vision/input')).toHaveLength(3));
    expect(screen.getByRole('checkbox', { name: 'PC camera mode' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'PC camera mode' })).toBeEnabled();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByLabelText('PC camera local preview')).toHaveProperty('srcObject', stream);
    expect(track.stop).not.toHaveBeenCalled();
    expect(socket.close).not.toHaveBeenCalled();
  });
});

describe('R48 camera lock safety during assignments', () => {
  it.each(['ACTIVE', 'PAUSED', 'HANDIN_PENDING'] as const)(
    'skips automatic /api/vision/stop on hidden tab, pagehide, mode change, and unmount while assignment is %s',
    async (assignmentState) => {
      currentAssignments = [makeAssignment(assignmentState)];
      const mounted = renderWorkspace(<Harness />);
      await startRunning();
      await waitFor(() => {
        expect(mounted.queryClient.getQueryData(listAssignmentsQueryKey())).toHaveLength(1);
      });

      await act(async () => {
        vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
        document.dispatchEvent(new Event('visibilitychange'));
      });
      await act(async () => {
        window.dispatchEvent(new Event('pagehide'));
      });
      await act(async () => {
        currentState = { ...currentState, mode: 'hardware', vision_source: 'hardware_camera' };
        mounted.queryClient.setQueryData(deskKeys.state, currentState);
      });
      mounted.unmount();

      expect(calls('/vision/stop')).toHaveLength(0);
    },
  );

  it('skips automatic /api/vision/input restore while an assignment is ACTIVE while still releasing local browser resources', async () => {
    const { track } = setupBrowserCamera();
    currentAssignments = [makeAssignment('ACTIVE')];
    const mounted = renderWorkspace(<Harness />);
    const socket = await startPcMode();
    await act(async () => socket.acknowledge(pcResult()));
    await waitFor(() => {
      expect(mounted.queryClient.getQueryData(listAssignmentsQueryKey())).toHaveLength(1);
    });

    await act(async () => {
      vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
      document.dispatchEvent(new Event('visibilitychange'));
    });
    mounted.unmount();

    // Only the initial activation call to /api/vision/input; never a python_backend restore or stop.
    expect(calls('/vision/input')).toHaveLength(1);
    expect(calls('/vision/stop')).toHaveLength(0);
    expect(track.stop).toHaveBeenCalledOnce();
    expect(socket.close).toHaveBeenCalledOnce();
  });
});
