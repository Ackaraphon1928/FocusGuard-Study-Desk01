import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { StudySession } from '../lib/types';
import { deskFixture, makeDesk } from '../test/fixtures';
import { ToastProvider } from '../components/ToastProvider';
import { SessionsPage } from './SessionsPage';

const clients: QueryClient[] = [];
const session: StudySession = {
  id: 'demo-session', mode: 'demo', state: 'ENDED', started_at: '2026-10-24T01:00:00Z', ended_at: '2026-10-24T01:10:00Z', started_epoch: 1792803600,
  elapsed_seconds: 600, duration_seconds: 600, sitting_seconds: 600, continuous_sitting_seconds: 600, screen_seconds: 600, breaks: 0,
  good_posture_percent: null, average_score: null, slouch_events: 0, noise_warning_seconds: 0,
  average_temperature: null, sample_count: 0, summary: null, pause_reason: null,
};
const desk = makeDesk({ mode: 'demo', settings: { ...deskFixture.settings, cloud_ai_consent: true } });

function mountPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  clients.push(client);
  return render(<QueryClientProvider client={client}><ToastProvider><SessionsPage /></ToastProvider></QueryClientProvider>);
}

afterEach(() => { cleanup(); clients.splice(0).forEach((client) => client.clear()); vi.unstubAllGlobals(); });

describe('session journal', () => {
  it('preserves unknown statistics and labels a local fallback accurately with cloud consent enabled', async () => {
    const user = userEvent.setup();
    let saved = { ...session };
    const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      const path = String(input);
      if (path === '/api/state') return Response.json(desk);
      if (path.startsWith('/api/sessions?')) return Response.json([saved]);
      if (path === '/api/sessions/demo-session/summary' && options?.method === 'POST') {
        saved = { ...saved, summary: 'There were not enough sensor observations to calculate a session score.', summary_source: 'local' };
        return Response.json({ session_id: session.id, summary: saved.summary, source: 'local', summary_source: 'local', cloud_sent: false, note: 'AWS Bedrock is not configured. Summary generated locally.' });
      }
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal('fetch', fetchMock);
    mountPage();

    await user.click(await screen.findByRole('button', { name: /view session/i }));
    const modal = screen.getByRole('dialog');
    expect(within(modal).getAllByText('—').length).toBeGreaterThan(0);
    expect(screen.getByText('Unobserved')).toBeInTheDocument();
    expect(within(modal).queryByText('0%')).not.toBeInTheDocument();
    await user.click(within(modal).getByRole('button', { name: 'Generate summary' }));

    expect(await within(modal).findByText('There were not enough sensor observations to calculate a session score.')).toBeInTheDocument();
    expect(within(modal).getByText('Generated locally · aggregate statistics')).toBeInTheDocument();
    expect(within(modal).getByText('AWS Bedrock is not configured. Summary generated locally.')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith('/api/sessions/demo-session/summary', expect.objectContaining({ method: 'POST', body: '{}' }));
    expect(screen.getByRole('link', { name: 'Export CSV' })).toHaveAttribute('href', '/api/export?kind=sessions&mode=demo&minutes=1440');
  });

  it('shows an empty journal and excludes sessions from the other workspace', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/api/state') return Response.json(desk);
      if (path.startsWith('/api/sessions?')) return Response.json([{ ...session, id: 'hardware-session', mode: 'hardware' }]);
      throw new Error(`Unexpected request: ${path}`);
    }));
    mountPage();
    expect(await screen.findByText('Your first chapter is ahead.')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('button', { name: /view session/i })).not.toBeInTheDocument());
  });

  it('labels a hardware session recorded by the backend camera as the desk camera', async () => {
    const hardwareDesk = makeDesk({ mode: 'hardware', vision_source: 'hardware_camera' });
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/api/state') return Response.json(hardwareDesk);
      if (path.startsWith('/api/sessions?')) return Response.json([{ ...session, id: 'hardware-session', mode: 'hardware', vision_source: 'hardware_camera' }]);
      throw new Error(`Unexpected request: ${path}`);
    }));
    mountPage();
    expect(await screen.findByText('Desk camera')).toBeInTheDocument();
  });

  it('shows Brief (<1m) badge for non-reportable sessions and structured summary SCI breakdown in the modal', async () => {
    const user = userEvent.setup();
    const enriched: StudySession = {
      ...session,
      id: 'brief-session',
      elapsed_seconds: 42,
      reportable: false,
      structured_summary: {
        schema_version: 1,
        session_id: 'brief-session',
        window_start: session.started_at,
        window_end: '2026-10-24T01:00:42Z',
        mode: 'demo',
        vision_source: 'simulated',
        occupied_seconds: 42,
        camera_fallback_seconds: 15,
        confirmed_break_seconds: 0,
        longest_sitting_seconds: 42,
        reportable: false,
        environment: {
          temperature_avg_c: 25.4,
          humidity_avg_pct: 51.0,
          noise_avg_dbfs: -44.2,
          noise_spike_count: 1,
          coverage: { temperature: 1, humidity: 1, noise: 1 },
        },
        posture: {
          valid_coverage: 0.85,
          ratio: { GOOD: 0.8, SLOUCH: 0.2, LEAN_FORWARD: 0, LEAN_LEFT_RIGHT: 0 },
          posture_entropy: 0.72,
          no_person_seconds: 0,
          unknown_seconds: 6,
        },
        movement: {
          episode_count: 2,
          moving_seconds: 8,
          gyro_rms_deg_s: 2.1,
          accel_dyn_rms_g: 0.018,
          coverage: 1,
        },
        quality: { sensor_disagreement_ratio: 0 },
        sci: { environmental: 92.5, ergonomic: 80.0, movement_break: 65.0, routine: null, total: null },
      },
    };
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/api/state') return Response.json(desk);
      if (path.startsWith('/api/sessions?')) return Response.json([enriched]);
      throw new Error(`Unexpected request: ${path}`);
    }));
    mountPage();

    expect(await screen.findByText('Brief (<1m)')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /view session/i }));
    const modal = screen.getByRole('dialog');
    expect(within(modal).getByText('Confirmed breaks')).toBeInTheDocument();
    expect(within(modal).getByText('Camera fallback')).toBeInTheDocument();
    expect(within(modal).getByText('0m 15s')).toBeInTheDocument();
    expect(within(modal).getByText('Chair motion')).toBeInTheDocument();
    expect(within(modal).getByText(/0m 8s \(2 ep\) · 0\.018 g/)).toBeInTheDocument();
    expect(within(modal).getByText('Noise energy avg')).toBeInTheDocument();
    expect(within(modal).getByText('-44.2 dBFS')).toBeInTheDocument();
    expect(within(modal).getByText('Posture coverage')).toBeInTheDocument();
    expect(within(modal).getByText('85%')).toBeInTheDocument();
    expect(within(modal).getByText('Environmental')).toBeInTheDocument();
    expect(within(modal).getByText('92.5')).toBeInTheDocument();
    expect(within(modal).getByText('Ergonomic')).toBeInTheDocument();
    expect(within(modal).getByText('80.0')).toBeInTheDocument();
    expect(within(modal).getByText('Movement & Break')).toBeInTheDocument();
    expect(within(modal).getByText('65.0')).toBeInTheDocument();
    expect(within(modal).getByText('Routine')).toBeInTheDocument();
  });
});
