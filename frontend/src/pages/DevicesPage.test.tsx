import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DeskState } from '../lib/types';
import { chairFixture, makeDesk } from '../test/fixtures';
import { ToastProvider } from '../components/ToastProvider';
import { DevicesPage } from './DevicesPage';

const clients: QueryClient[] = [];

function stateFixture(): DeskState {
  return makeDesk({
    mode: 'demo', now: '2026-10-24T01:00:20Z', devices: [],
    health: { mqtt: 'demo', influxdb: 'not_configured', ai: 'consent_required', storage: 'local_sqlite', vision: 'offline' },
    actuators: { buzzer: true },
    sensors: { occupied: null, noise_dbfs: null, gyro_x: null, gyro_y: null, gyro_z: null, accel_x: null, accel_y: null, accel_z: null, accel_dyn_g: null, temperature_c: null, humidity_percent: null, person_detected: null, posture: 'UNKNOWN', confidence: null, fps: null, vision_available: false, lux_estimate: null },
  });
}

function mountPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  clients.push(client);
  render(<QueryClientProvider client={client}><ToastProvider><DevicesPage /></ToastProvider></QueryClientProvider>);
}

afterEach(() => { cleanup(); clients.splice(0).forEach((client) => client.clear()); vi.unstubAllGlobals(); });

describe('devices and network', () => {
  it('posts the selected source and keeps unavailable hardware readings and outputs unknown', async () => {
    const user = userEvent.setup();
    let state = stateFixture();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      const path = String(input);
      if (path === '/api/state') return Response.json(state);
      if (path === '/api/mode' && options?.method === 'POST') {
        state = { ...state, mode: 'hardware', health: { ...state.health, mqtt: 'not_configured' } };
        return Response.json(state);
      }
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal('fetch', fetchMock);
    mountPage();

    const source = await screen.findByRole('combobox', { name: 'Data source' });
    await user.selectOptions(source, 'hardware');
    await waitFor(() => expect(source).toHaveValue('hardware'));
    expect(fetchMock).toHaveBeenCalledWith('/api/mode', expect.objectContaining({ method: 'POST', body: JSON.stringify({ mode: 'hardware' }) }));
    // Chair, DHT11 and microphone have no reading; missing data is never 0.
    expect(await screen.findAllByText('Unavailable')).not.toHaveLength(0);
    expect(screen.getByText('Sound level unavailable')).toBeInTheDocument();
    expect(screen.getByText('Tracking disabled')).toBeInTheDocument();
    expect(screen.getByText('Light estimate unavailable')).toBeInTheDocument();
    expect(screen.queryByText('57 cm')).not.toBeInTheDocument();
    // Removed hardware is not shown at all.
    for (const removed of [/Desk lamp/, /Desk fan/, /\blux\b/, /hPa/, /Motion/, /nodeB/]) expect(screen.queryByText(removed)).not.toBeInTheDocument();
  });

  it('shows the six hardware cards, the light estimate and a servo marked unavailable with its error', async () => {
    const base = stateFixture();
    const state: DeskState = {
      ...base, mode: 'hardware', vision_source: 'hardware_camera',
      sensors: { ...base.sensors, lux_estimate: 312.4 },
      vision_runtime: { trackerState: 'SETTLING', cameraMoving: true },
      hardware: { profile: 'pi', parts: { servo: { status: 'unavailable', error: 'PWM overlay missing' }, buzzer: { status: 'ok', error: null }, dht11: { status: 'ok', error: null }, mic: { status: 'ok', error: null } }, tracking: { enabled: true } },
    };
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(state)));
    mountPage();
    for (const title of ['Smart Chair', 'Pi DHT11', 'Pi I2S microphone', 'Local vision', 'Pan servo', 'Buzzer']) expect(await screen.findByRole('heading', { name: title })).toBeInTheDocument();
    expect(screen.getByText('Light (estimate) 312 lux')).toBeInTheDocument();
    expect(screen.getByText('Tracker: Settling · camera moving')).toBeInTheDocument();
    expect(screen.getByText('Camera · Picamera2 + MediaPipe')).toBeInTheDocument();
    const servo = within(screen.getByRole('heading', { name: 'Pan servo' }).parentElement!.parentElement!.parentElement!);
    expect(servo.getAllByText('Unavailable')).toHaveLength(2);
    expect(servo.getByText('PWM overlay missing')).toBeInTheDocument();
    // Only the chair shows a topic-style line; no MQTT gateway topics remain.
    expect(screen.getByText('chair_mqtt · ChairClient')).toBeInTheDocument();
    expect(screen.queryByText(/focusguard\//)).not.toBeInTheDocument();
  });

  it('builds the DHT11 reading from the parts that are present and never shows a dash for humidity', async () => {
    const base = stateFixture();
    const state: DeskState = { ...base, sensors: { ...base.sensors, temperature_c: 25, humidity_percent: null }, hardware: { ...base.hardware, tracking: { enabled: true } } };
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(state)));
    mountPage();
    expect(await screen.findByText('25.0 °C · Humidity unavailable')).toBeInTheDocument();
    expect(screen.getByText('Tracker state unavailable')).toBeInTheDocument();
  });

  it('shows PC camera metadata over local HTTP while desk nodes remain simulated', async () => {
    const state = makeDesk({ vision_source: 'pc_camera' });
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(state)));
    mountPage();
    const heading = await screen.findByRole('heading', { name: 'Local vision' });
    const vision = within(heading.parentElement!.parentElement!.parentElement!);
    expect(vision.getByText('PC webcam · Python + MediaPipe')).toBeInTheDocument();
    expect(vision.getByText('PC camera online')).toBeInTheDocument();
    expect(vision.getByText('Python pipeline · derived metadata')).toBeInTheDocument();
    expect(vision.getByText('/api/vision/status')).toBeInTheDocument();
    expect(vision.queryByText('Internal simulator')).not.toBeInTheDocument();
    expect(vision.queryByText('Simulated')).not.toBeInTheDocument();
    expect(screen.getAllByText('Internal simulator')).toHaveLength(3);
    expect(screen.getByText(/Python captures the PC webcam/)).toBeInTheDocument();
  });

  it('keeps an unavailable Raspberry Pi pipeline distinct from the PC webcam demo', async () => {
    const state = { ...stateFixture(), mode: 'hardware' as const, vision_source: 'hardware_camera' as const };
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(state)));
    mountPage();
    expect(await screen.findByText('Camera · OpenCV + MediaPipe')).toBeInTheDocument();
    expect(screen.queryByText('PC webcam · Python + MediaPipe')).not.toBeInTheDocument();
    expect(screen.queryByText(/PC camera online|PC camera unavailable/)).not.toBeInTheDocument();
    expect(screen.getByText('chair_mqtt library')).toBeInTheDocument();
    expect(screen.queryByText('focusguard/nodeA/user')).not.toBeInTheDocument();
    expect(screen.getAllByText('No packets yet')).toHaveLength(4);
  });

  it('chair card shows the hint and error when unreachable', async () => {
    const base = stateFixture();
    const hint = 'Port 1883 is plain MQTT; set CHAIR_MQTT_PLAINTEXT=true for a loopback broker or use the TLS port 8883.';
    const state: DeskState = {
      ...base, mode: 'hardware', vision_source: 'hardware_camera',
      health: { ...base.health, chair: 'unreachable' },
      chair: { ...chairFixture, status: 'unreachable', error: 'timed out', hint, connecting_since: 1000 },
    };
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(state)));
    mountPage();
    const chair = within((await screen.findByRole('heading', { name: 'Smart Chair' })).parentElement!.parentElement!.parentElement!);
    expect(chair.getByText('Unreachable')).toBeInTheDocument();
    expect(chair.getByText(hint)).toBeInTheDocument();
    expect(chair.getByText('timed out')).toBeInTheDocument();
  });

  it('chair card adds no link lines once the chair is connected', async () => {
    const base = stateFixture();
    const state: DeskState = { ...base, mode: 'hardware', chair: { ...chairFixture, status: 'connected', hint: 'stale hint' } };
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(state)));
    mountPage();
    const chair = within((await screen.findByRole('heading', { name: 'Smart Chair' })).parentElement!.parentElement!.parentElement!);
    expect(chair.queryByText('stale hint')).not.toBeInTheDocument();
    expect(chair.queryByText('Connection')).not.toBeInTheDocument();
  });

  it('shows dynamic acceleration alongside rotation on the Smart Chair card when available', async () => {
    const state = makeDesk();
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(state)));
    mountPage();
    const chair = within((await screen.findByRole('heading', { name: 'Smart Chair' })).parentElement!.parentElement!.parentElement!);
    expect(chair.getByText(/Chair rotation 1\.5 °\/s · Dynamic accel 0\.015 g/)).toBeInTheDocument();
  });
});
