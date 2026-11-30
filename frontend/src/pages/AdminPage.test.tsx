import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { initialVisionSnapshot, type VisionSnapshot } from '../lib/vision/protocol';
import type { Settings } from '../lib/types';
import { makeDesk, metricsFixture } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { AdminPage } from './AdminPage';

const dev = vi.hoisted(() => ({ value: false }));
vi.mock('../lib/env', () => ({ isDevBuild: () => dev.value }));

let snapshot: VisionSnapshot;

function mountPage({ calibrate409 = false, route = '/settings/admin' } = {}) {
  let state = makeDesk();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const path = String(input);
    const body = options?.body ? JSON.parse(String(options.body)) as Record<string, unknown> : {};
    if (path === '/api/state') return Response.json(state);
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
  const view = renderWorkspace(<AdminPage />, route);
  return { ...view, fetchMock, calls: (path: string) => fetchMock.mock.calls.filter(([input]) => String(input) === path) };
}

beforeEach(() => { dev.value = false; snapshot = { ...initialVisionSnapshot }; });

describe('Admin', () => {
  it('has a back link, the PIN note and the sessions form with the weights total', async () => {
    mountPage();
    expect(screen.getByRole('link', { name: 'Settings' })).toHaveAttribute('href', '/settings');
    expect(screen.getByRole('heading', { level: 1, name: 'Admin' })).toBeInTheDocument();
    expect(screen.getByText('A desk PIN will protect this page once pairing is built.')).toBeInTheDocument();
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
