import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { DeskState } from '../lib/types';
import { chairFixture, makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { MyDeskPage } from './MyDeskPage';

const hardware = (overrides: Partial<DeskState> = {}) => makeDesk({ mode: 'hardware', vision_source: 'hardware_camera', ...overrides });
const card = async (name: string) => within((await screen.findByRole('heading', { name })).closest('div.rounded-2xl') as HTMLElement);

function serve(state: DeskState, control?: (body: unknown) => Response) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    if (String(input) === '/api/control') return control ? control(JSON.parse(String(options?.body))) : Response.json(state);
    return Response.json(state);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('My desk', () => {
  it('shows "No reading" for a missing temperature, never 0, and labels noise as relative', async () => {
    const base = makeDesk();
    serve({ ...base, sensors: { ...base.sensors, temperature_c: null, humidity_percent: null, lux_estimate: null } });
    renderWorkspace(<MyDeskPage />, '/desk');
    const room = within(await screen.findByRole('region', { name: 'Room' }));
    expect(room.getAllByText('No reading')).toHaveLength(3);
    expect(room.getByText('The sensor hasn’t answered')).toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
    expect(screen.queryByText('0.0')).not.toBeInTheDocument();
    expect(screen.getAllByText(/Relative level/).length).toBeGreaterThan(0);
    expect(screen.getByText('dBFS')).toBeInTheDocument();
  });

  it('warns on a noisy or warm room using the settings thresholds', async () => {
    const base = makeDesk();
    serve({ ...base, sensors: { ...base.sensors, noise_dbfs: -18, temperature_c: 31 } });
    renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByText(/louder than your limit \(-20\)/)).toBeInTheDocument();
    expect(screen.getByText('Warm. Your limit is 30 °C')).toBeInTheDocument();
  });

  it('shows the light estimate with its hint, and hides it while the camera turns', async () => {
    const base = makeDesk();
    const sensors = { ...base.sensors, lux_estimate: 312.4 };
    serve({ ...base, sensors });
    const first = renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByText('≈ 312')).toBeInTheDocument();
    expect(screen.getByText('Estimate from the camera')).toBeInTheDocument();
    first.unmount();
    serve({ ...base, sensors, vision_runtime: { ...base.vision_runtime, cameraMoving: true } });
    renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByText('Hidden while the camera turns')).toBeInTheDocument();
    expect(screen.queryByText('≈ 312')).not.toBeInTheDocument();
    expect(screen.getByText(/Camera is turning to find you/)).toBeInTheDocument();
  });

  it('labels an unsure posture "Not sure right now" without any warning styling', async () => {
    const base = makeDesk();
    serve({ ...base, sensors: { ...base.sensors, posture: 'UNKNOWN', confidence: null } });
    renderWorkspace(<MyDeskPage />, '/desk');
    const chip = await screen.findByText('Not sure right now');
    expect(chip.closest('span')?.className).not.toMatch(/warning|danger/);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Recalibrate' })).toHaveAttribute('href', '/settings/admin#camera');
  });

  it('gives the share of good posture this session', async () => {
    serve(makeDesk());
    renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByText('Good posture for 100% of this session')).toBeInTheDocument();
  });

  it('flags a chair battery under 3.4 V as Low and shows volts', async () => {
    serve(hardware({ chair: { ...chairFixture, status: 'connected', battery_mv: 3380 } }));
    renderWorkspace(<MyDeskPage />, '/desk');
    const chair = await card('Smart Chair');
    expect(await chair.findByText('3.38 V')).toBeInTheDocument();
    expect(chair.getByText('Low')).toBeInTheDocument();
  });

  it('shows a healthy battery without the Low badge, and "No reading" without a battery value', async () => {
    serve(hardware({ chair: { ...chairFixture, status: 'connected', battery_mv: 3920 } }));
    const first = renderWorkspace(<MyDeskPage />, '/desk');
    const chair = await card('Smart Chair');
    expect(await chair.findByText('3.92 V')).toBeInTheDocument();
    expect(chair.queryByText('Low')).not.toBeInTheDocument();
    first.unmount();
    serve(hardware({ chair: { ...chairFixture, status: 'connected', battery_mv: null } }));
    renderWorkspace(<MyDeskPage />, '/desk');
    expect((await (await card('Smart Chair')).findAllByText('No reading')).length).toBeGreaterThan(0);
  });

  it('derives Moving from chair data and reads silence from an occupied connected chair as Still', async () => {
    const base = hardware({ chair: { ...chairFixture, status: 'connected', battery_mv: 3900 } });
    serve({ ...base, sensors: { ...base.sensors, occupied: 1, gyro_x: 25, gyro_y: 10, gyro_z: 5, accel_dyn_g: 0.2 } });
    const first = renderWorkspace(<MyDeskPage />, '/desk');
    expect(await (await card('Smart Chair')).findByText('Moving')).toBeInTheDocument();
    first.unmount();
    serve({ ...base, sensors: { ...base.sensors, occupied: 1, gyro_x: null, gyro_y: null, gyro_z: null, accel_dyn_g: null } });
    renderWorkspace(<MyDeskPage />, '/desk');
    expect(await (await card('Smart Chair')).findByText('Still')).toBeInTheDocument();
    expect(screen.getByText(/no report means you’re sitting still/)).toBeInTheDocument();
  });

  it('explains an unreachable chair with the adapter hint and links to Desk & sensors', async () => {
    const hint = 'Port 1883 is plain MQTT; use the TLS port 8883.';
    serve(hardware({ chair: { ...chairFixture, status: 'unreachable', error: 'timed out', hint } }));
    renderWorkspace(<MyDeskPage />, '/desk');
    const chair = await card('Smart Chair');
    expect(await chair.findByText(hint)).toBeInTheDocument();
    expect(chair.getByText(/Presence falls back to the camera/)).toBeInTheDocument();
    expect(chair.getByRole('link', { name: 'Desk & sensors' })).toHaveAttribute('href', '/sensors');
  });

  it('starts a session with POST /api/control and shows no success toast', async () => {
    const user = userEvent.setup();
    const fetchMock = serve(makeDesk({ session: null }));
    renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByText('No session right now')).toBeInTheDocument();
    expect(screen.getByText('Sitting down starts a session by itself.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Start' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/control', expect.objectContaining({ method: 'POST', body: JSON.stringify({ action: 'start' }) })));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('turns a failed control into an error toast with Retry', async () => {
    const user = userEvent.setup();
    const fetchMock = serve(makeDesk(), () => new Response(JSON.stringify({ detail: 'nope' }), { status: 500 }));
    renderWorkspace(<MyDeskPage />, '/desk');
    await user.click(await screen.findByRole('button', { name: 'Take a break' }));
    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Couldn’t start the break. The desk service didn’t answer.');
    expect(within(toast).getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    await user.click(within(toast).getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(fetchMock.mock.calls.filter(([path]) => String(path) === '/api/control')).toHaveLength(2));
  });

  it('offers the right controls per session state', async () => {
    const base = makeDesk();
    serve({ ...base, session: { ...base.session!, state: 'ACTIVE' } });
    const view = renderWorkspace(<MyDeskPage />, '/desk');
    for (const name of ['Take a break', 'Pause', 'End session']) expect(await screen.findByRole('button', { name })).toBeInTheDocument();
    expect(screen.getByText('Next break in 45 min')).toBeInTheDocument();
    view.unmount();
    serve({ ...base, session: { ...base.session!, state: 'PAUSED', pause_reason: 'away' } });
    const paused = renderWorkspace(<MyDeskPage />, '/desk');
    for (const name of ['Resume', 'End session']) expect(await screen.findByRole('button', { name })).toBeInTheDocument();
    paused.unmount();
    serve({ ...base, session: { ...base.session!, state: 'BREAK', break_remaining_seconds: 102 } });
    renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByRole('button', { name: 'Back to desk' })).toBeInTheDocument();
    expect(screen.getByText('Break ends in 1:42')).toBeInTheDocument();
  });

  it('describes the score with its four parts, and says so honestly when there are too few readings', async () => {
    const base = makeDesk();
    serve({ ...base, score: { ...base.score, total: null, status: 'UNAVAILABLE', coverage_percent: 25, components: { noise: null, temperature: 100, humidity: null, posture: null } } });
    renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByText('Not enough readings yet')).toBeInTheDocument();
    expect(screen.getByText(/uses 25% of its readings/)).toBeInTheDocument();
    expect(screen.getByText('Describes your desk conditions, not how focused you are.')).toBeInTheDocument();
    const conditions = await card('Study conditions');
    expect(conditions.getAllByText('No reading')).toHaveLength(3);
  });

  it('lists the last reminders, or says there are none', async () => {
    const base = makeDesk();
    serve({ ...base, events: [{ id: 'r1', event_type: 'POSTURE_WARNING', severity: 'warning', message: 'Sit back a little.', timestamp: '1970-01-01T00:20:00Z', mode: 'demo', vision_source: 'simulated', vision_input: null }, ...base.events] });
    const view = renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByText('Sit back a little.')).toBeInTheDocument();
    expect(screen.queryByText('Study session started.')).not.toBeInTheDocument();
    view.unmount();
    serve(base);
    renderWorkspace(<MyDeskPage />, '/desk');
    expect(await screen.findByText('No reminders yet.')).toBeInTheDocument();
  });
});
