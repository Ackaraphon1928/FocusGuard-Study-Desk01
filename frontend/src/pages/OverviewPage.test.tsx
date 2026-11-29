import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { OverviewPage } from './OverviewPage';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';

vi.mock('../components/charts/HistoryChart', () => ({
  HistoryChart: () => <div aria-label="History chart" />,
}));

describe('live session controls', () => {
  it('pauses through the API and updates available actions from returned state', async () => {
    let state = makeDesk();
    const fetchMock = vi.fn(async (url: string, options?: RequestInit) => {
      if (url === '/api/control') {
        expect(JSON.parse(String(options?.body))).toEqual({ action: 'pause' });
        state = { ...state, running: false, session: { ...state.session!, state: 'PAUSED' } };
        return Response.json(state);
      }
      return Response.json(url === '/api/state' ? state : []);
    });
    vi.stubGlobal('fetch', fetchMock);
    renderWorkspace(<OverviewPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Pause' }));
    expect(await screen.findByRole('button', { name: 'Resume' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Take a break' })).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/control')).toBe(true);
  });

  it('uses continuous sitting rather than all-time sitting for the next break', async () => {
    const state = makeDesk();
    state.session = { ...state.session!, sitting_seconds: 3000, continuous_sitting_seconds: 0, break_due_in_seconds: 2700, breaks: 1 };
    vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url === '/api/state' ? state : [])));
    renderWorkspace(<OverviewPage />);
    expect(await screen.findByText('45 min')).toBeInTheDocument();
    expect(screen.getByText('1 breaks taken')).toBeInTheDocument();
  });

  it('shows unknown sensors without fabricating a healthy score or confidence', async () => {
    const state = makeDesk({ mode: 'hardware', session: null, occupancy: 'EMPTY', running: false });
    const unavailable = { noise: null, temperature: null, humidity: null, posture: null };
    state.score = { ...state.score, total: null, status: 'UNAVAILABLE', components: unavailable, contributions: unavailable, coverage_percent: 0 };
    state.sensors = { occupied: null, noise_dbfs: null, gyro_x: null, gyro_y: null, gyro_z: null, accel_x: null, accel_y: null, accel_z: null, accel_dyn_g: null, temperature_c: null, humidity_percent: null, person_detected: null, posture: 'UNKNOWN', confidence: null, fps: null, vision_available: false, lux_estimate: null };
    vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url === '/api/state' ? state : [])));
    renderWorkspace(<OverviewPage />);
    expect(await screen.findByText('Not enough data')).toBeInTheDocument();
    expect(screen.getByText('Occupancy unknown')).toBeInTheDocument();
    expect(screen.getByText('Waiting for the binary occupancy reading.')).toBeInTheDocument();
    expect(screen.getByText('Awaiting all axes')).toBeInTheDocument();
    expect(screen.getByText('0% coverage')).toBeInTheDocument();
    expect(screen.queryByText('100% confidence')).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Start session' })).toBeEnabled());
  });

  it('distinguishes explicit empty occupancy from unavailable occupancy', async () => {
    const state = makeDesk();
    state.sensors = { ...state.sensors, occupied: 0, person_detected: false, posture: 'NO_PERSON' };
    state.score = { ...state.score, total: null, status: 'EMPTY' };
    vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url === '/api/state' ? state : [])));
    renderWorkspace(<OverviewPage />);
    expect(await screen.findByText('Score paused')).toBeInTheDocument();
    expect(screen.getByText('Desk empty')).toBeInTheDocument();
    expect(screen.getByText('NO_PERSON', { selector: 'code' })).toBeInTheDocument();
  });

  it('shows partial coverage and separates gyro magnitude from the score factors', async () => {
    const state = makeDesk();
    state.sensors = { ...state.sensors, posture: 'UNKNOWN', gyro_x: 3, gyro_y: -4, gyro_z: 0 };
    state.score = { ...state.score, total: 99.7, coverage_percent: 65, components: { ...state.score.components, posture: null }, contributions: { ...state.score.contributions, posture: null } };
    vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url === '/api/state' ? state : [])));
    renderWorkspace(<OverviewPage />);
    expect(await screen.findByText('65% coverage · Partial score')).toBeInTheDocument();
    expect(screen.getByText('-49.8 dBFS')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Chair motion (IMU)' })).toBeInTheDocument();
    expect(screen.getByText('5.0')).toBeInTheDocument();
    expect(screen.getByText('-4.0')).toBeInTheDocument();
    expect(screen.getByText('0.015')).toBeInTheDocument();
    expect(screen.getByText('0.012')).toBeInTheDocument();
    expect(screen.getByText('-0.008')).toBeInTheDocument();
    expect(screen.getByText('0.004')).toBeInTheDocument();
  });

  it('shows Camera fallback with green indicator and coverage guidance when chair occupancy is unknown but person is present', async () => {
    const state = makeDesk({ mode: 'hardware', occupancy: 'USER_PRESENT' });
    state.sensors = { ...state.sensors, occupied: null };
    state.score = { ...state.score, total: null, status: 'UNAVAILABLE', coverage_percent: 35, minimum_coverage_percent: 50 };
    vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url === '/api/state' ? state : [])));
    renderWorkspace(<OverviewPage />);
    const badgeText = await screen.findByText('Camera fallback');
    expect(badgeText).toBeInTheDocument();
    expect(badgeText.querySelector('.bg-lime')).not.toBeNull();
    expect(screen.queryByText('Occupancy unknown')).not.toBeInTheDocument();
    expect(screen.getByText('Scoring requires at least 50% of the configured weight to be observable.')).toBeInTheDocument();
    expect(screen.queryByText('Waiting for the binary occupancy reading.')).not.toBeInTheDocument();
  });
});
