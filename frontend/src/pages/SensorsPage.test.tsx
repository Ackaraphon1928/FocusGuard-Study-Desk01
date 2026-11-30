import { describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import type { DeskState } from '../lib/types';
import { chairFixture, makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { SensorsPage } from './SensorsPage';

function serve(state: DeskState, vision: unknown = {}) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => Response.json(String(input) === '/api/vision/status' ? vision : state)));
}

const hardware = (overrides: Partial<DeskState> = {}) => {
  const base = makeDesk();
  return makeDesk({
    mode: 'hardware', vision_source: 'hardware_camera', devices: [],
    health: { ...base.health, mqtt: 'not_configured' },
    hardware: { profile: 'pi', parts: { servo: { status: 'ok', error: null }, buzzer: { status: 'ok', error: null }, dht11: { status: 'ok', error: null }, mic: { status: 'ok', error: null } }, tracking: { enabled: true } },
    ...overrides,
  });
};
const row = async (name: string) => within((await screen.findByText(name)).closest('li') as HTMLElement);

describe('Desk & sensors', () => {
  it('lists every part with the chair as "Not set up" when the chair is disabled', async () => {
    serve(hardware());
    renderWorkspace(<SensorsPage />, '/sensors');
    expect(screen.getByRole('heading', { level: 1, name: 'Desk & sensors' })).toBeInTheDocument();
    await screen.findByText('Smart Chair');
    for (const name of ['Smart Chair', 'Temperature and humidity (DHT11)', 'Microphone', 'Camera and posture model', 'Camera turning (pan servo)', 'Buzzer', 'Local storage', 'Cloud link', 'Desk service']) {
      expect(screen.getByText(name)).toBeInTheDocument();
    }
    const chair = await row('Smart Chair');
    expect(chair.getByText('Not set up')).toBeInTheDocument();
    expect((await row('Cloud link')).getByText('Not set up')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Recalibrate posture' })).toHaveAttribute('href', '/settings/admin#camera');
    expect(screen.getByRole('link', { name: 'Camera setup' })).toHaveAttribute('href', '/settings/admin#camera');
  });

  it('shows the chair error and the adapter hint when it is unreachable', async () => {
    const hint = 'Port 1883 is plain MQTT; set CHAIR_MQTT_PLAINTEXT=true for a loopback broker or use the TLS port 8883.';
    serve(hardware({ chair: { ...chairFixture, status: 'unreachable', error: 'timed out', hint, connecting_since: null } }));
    renderWorkspace(<SensorsPage />, '/sensors');
    const chair = await row('Smart Chair');
    expect(chair.getByText('Unreachable')).toBeInTheDocument();
    expect(chair.getByText(/timed out/)).toBeInTheDocument();
    expect(chair.getByText(hint)).toBeInTheDocument();
    expect(screen.getByText(/need attention|needs attention/)).toBeInTheDocument();
  });

  it('gives a bridge that is offline a default hint when the adapter has none', async () => {
    serve(hardware({ chair: { ...chairFixture, status: 'bridge_offline', error: null, hint: null } }));
    renderWorkspace(<SensorsPage />, '/sensors');
    expect((await row('Smart Chair')).getByText(/chair bridge on the Pi isn’t running/)).toBeInTheDocument();
  });

  it('shows a connected chair with its battery in volts and Low state', async () => {
    serve(hardware({ chair: { ...chairFixture, status: 'connected', battery_mv: 3380, movement_batches_lost: 4 } }));
    renderWorkspace(<SensorsPage />, '/sensors');
    const chair = await row('Smart Chair');
    expect(chair.getByText('Battery low')).toBeInTheDocument();
    expect(chair.getByText(/3\.38 V/)).toBeInTheDocument();
    expect(chair.getByText(/Charge the chair battery soon/)).toBeInTheDocument();
    expect(chair.getByText(/4 movement batches lost/)).toBeInTheDocument();
  });

  it('keeps missing readings and failed parts honest', async () => {
    const base = hardware();
    serve({
      ...base,
      sensors: { ...base.sensors, temperature_c: 25, humidity_percent: null, noise_dbfs: null, vision_available: false, fps: null, posture: 'UNKNOWN' },
      hardware: { ...base.hardware, parts: { ...base.hardware.parts, servo: { status: 'unavailable', error: 'PWM overlay missing' } } },
      vision_runtime: { ...base.vision_runtime, status: 'idle' },
    });
    renderWorkspace(<SensorsPage />, '/sensors');
    expect((await row('Temperature and humidity (DHT11)')).getByText(/25\.0 °C · Humidity: no reading/)).toBeInTheDocument();
    expect((await row('Microphone')).getByText('No reading')).toBeInTheDocument();
    const servo = await row('Camera turning (pan servo)');
    expect(servo.getByText('PWM overlay missing')).toBeInTheDocument();
    expect(servo.getByText(/camera stays at its home view/)).toBeInTheDocument();
    expect((await row('Camera and posture model')).getByText('Not running')).toBeInTheDocument();
  });

  it('shows calibration from the camera status and the camera view', async () => {
    const base = hardware();
    serve({ ...base, sensors: { ...base.sensors, fps: 14.7 }, vision_runtime: { ...base.vision_runtime, status: 'running', view: 'front', cameraMoving: false, trackerState: 'CENTERED' } }, { status: 'running', observation: { result: { calibration: { status: 'ready' } } } });
    renderWorkspace(<SensorsPage />, '/sensors');
    const camera = await row('Camera and posture model');
    expect(await camera.findByText(/Front view · 14\.7 FPS · Calibrated/)).toBeInTheDocument();
    expect(camera.getByText('Frames stay on the desk. Posture is the only result kept.')).toBeInTheDocument();
    expect((await row('Camera turning (pan servo)')).getByText('Centred on you')).toBeInTheDocument();
  });

  it('marks simulated rows in demo mode', async () => {
    serve(makeDesk());
    renderWorkspace(<SensorsPage />, '/sensors');
    expect((await row('Smart Chair')).getByText(/^Simulated/)).toBeInTheDocument();
    expect((await row('Temperature and humidity (DHT11)')).getByText(/Simulated · 25\.2 °C · 52 %/)).toBeInTheDocument();
    expect((await row('Buzzer')).getByText(/^Simulated/)).toBeInTheDocument();
    expect((await row('Local storage')).getByText('Saved on this desk only')).toBeInTheDocument();
    expect(screen.getByText('Every part that’s set up is working')).toBeInTheDocument();
  });
});
