import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DeskEvent, DeskState, HistoryPoint, StudySession } from '../lib/types';
import { historyFixture, makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { HistoryPage } from './HistoryPage';

function session(overrides: Partial<StudySession> = {}): StudySession {
  const base = makeDesk().session!;
  const start = Date.now() - 2 * 3600_000;
  return {
    ...base, id: 's-1', mode: 'demo', state: 'ENDED', started_epoch: start / 1000, started_at: new Date(start).toISOString(),
    ended_at: new Date(start + 3600_000).toISOString(), elapsed_seconds: 3600, sitting_seconds: 3300, breaks: 2,
    good_posture_percent: 74, average_score: 78, ...overrides,
  };
}

function recentPoints(count = 5): HistoryPoint[] {
  const start = Date.now() - 20_000;
  return Array.from({ length: count }, (_, index) => ({ ...historyFixture[0]!, timestamp: new Date(start + index * 1000).toISOString() }));
}

function event(minutesAgo: number, overrides: Partial<DeskEvent> = {}): DeskEvent {
  return { id: `e-${minutesAgo}`, event_type: 'POSTURE_WARNING', severity: 'warning', message: `Warning ${minutesAgo} minutes ago`, timestamp: new Date(Date.now() - minutesAgo * 60_000).toISOString(), mode: 'demo', ...overrides };
}

function mountPage({ state = makeDesk(), sessions = [session()], points = recentPoints(), events = [], route = '/history' }: { state?: DeskState; sessions?: Array<StudySession | Record<string, unknown>>; points?: Array<HistoryPoint | Record<string, unknown>>; events?: Array<DeskEvent | Record<string, unknown>>; route?: string } = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const [path] = String(input).split('?');
    if (path === '/api/state') return Response.json(state);
    if (path === '/api/history') return Response.json(points);
    if (path === '/api/sessions') return Response.json(sessions);
    if (path === '/api/events') return Response.json(events);
    throw new Error(`Unexpected request: ${String(input)}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  const view = renderWorkspace(<HistoryPage />, route);
  const historyRequests = () => fetchMock.mock.calls.map(([input]) => new URL(String(input), 'http://desk')).filter(url => url.pathname === '/api/history');
  return { ...view, fetchMock, historyRequests };
}

describe('My history', () => {
  // Fixtures start two hours before "now": pin the clock to local midday so they stay on today's date at any hour.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    const midday = new Date();
    midday.setHours(12, 0, 0, 0);
    vi.setSystemTime(midday);
  });
  afterEach(() => { vi.useRealTimers(); });

  it('explains when old records cannot be displayed and keeps exports available', async () => {
    mountPage({ sessions: [{ id: 'old-session', mode: 'demo' }], points: [{ mode: 'demo' }] });
    expect(await screen.findByText(/Some older records cannot be shown here/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Export sessions as CSV' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Export readings as CSV' })).toBeInTheDocument();
  });

  it('shows legacy sessions and samples without newer fields, including sitting totals', async () => {
    const legacySession: Record<string, unknown> = { ...session() };
    for (const key of ['camera_fallback_seconds', 'confirmed_break_seconds', 'disagreement_seconds', 'reportable', 'last_present_at', 'last_present_epoch', 'vision_input', 'structured_summary']) delete legacySession[key];
    const legacyPoint: Record<string, unknown> = { ...recentPoints(1)[0] };
    delete legacyPoint.lux_estimate;
    const points = Array.from({ length: 10000 }, () => legacyPoint);
    mountPage({ sessions: [legacySession], points, route: '/history?range=week' });
    expect(await screen.findByRole('link', { name: /1 h/ })).toHaveAttribute('href', '/history/s-1');
    expect(screen.queryByText(/Some older records cannot be shown here/)).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Time at the desk' }).nextElementSibling).toHaveTextContent('55 min in total');
  });

  it('shows the three charts, the session journal and the exports', async () => {
    mountPage();
    expect(await screen.findByRole('heading', { level: 1, name: 'My history' })).toBeInTheDocument();
    for (const name of ['Time at the desk', 'Good posture', 'Temperature']) expect(await screen.findByRole('heading', { level: 2, name })).toBeInTheDocument();
    expect(await screen.findByText(/Time at the desk, Today/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Export sessions as CSV' })).toHaveAttribute('href', '/api/export?kind=sessions&mode=demo&minutes=1440');
    expect(screen.getByRole('link', { name: 'Export readings as CSV' })).toHaveAttribute('href', expect.stringMatching(/^\/api\/export\?kind=history&mode=demo&minutes=\d+$/));
    for (const link of screen.getAllByRole('link', { name: /Export/ })) expect(link).toHaveAttribute('download');
  });

  it('asks for 60 minutes, minutes since midnight, then 10080 as the range changes, and keeps the choice in the URL', async () => {
    const user = userEvent.setup();
    const { historyRequests } = mountPage({ route: '/history?range=hour' });
    await waitFor(() => expect(historyRequests().map(url => url.searchParams.get('minutes'))).toContain('60'));
    expect(screen.getByRole('radio', { name: 'Last hour' })).toBeChecked();

    await user.click(screen.getByRole('radio', { name: 'Today' }));
    await waitFor(() => expect(historyRequests().length).toBeGreaterThan(1));
    const today = Number(historyRequests().at(-1)!.searchParams.get('minutes'));
    expect(today).toBeGreaterThanOrEqual(1);
    expect(today).toBeLessThanOrEqual(24 * 60 + 1);
    expect(screen.getByRole('radio', { name: 'Today' })).toBeChecked();

    await user.click(screen.getByRole('radio', { name: '7 days' }));
    await waitFor(() => expect(historyRequests().at(-1)!.searchParams.get('minutes')).toBe('10080'));
    expect(historyRequests().at(-1)!.searchParams.get('mode')).toBe('demo');
    expect(screen.getByRole('radio', { name: '7 days' })).toBeChecked();
  });

  it('links each session to its summary and shows duration, good posture, breaks and score', async () => {
    mountPage();
    const link = await screen.findByRole('link', { name: /1 h/ });
    expect(link).toHaveAttribute('href', '/history/s-1');
    expect(link).toHaveTextContent('1 h');
    expect(link).toHaveTextContent('Good posture 74 %');
    expect(link).toHaveTextContent('2 breaks');
    expect(link).toHaveTextContent('78');
  });

  it('says "No score" and "No reading" instead of a zero', async () => {
    mountPage({ sessions: [session({ average_score: null, good_posture_percent: null, breaks: 1 })] });
    const link = await screen.findByRole('link', { name: /No score/ });
    expect(link).toHaveTextContent('Good posture No reading');
    expect(link).toHaveTextContent('1 break');
    expect(link).not.toHaveTextContent(/\b0\b/);
  });

  it('shows the empty state for automatic sessions and for manual ones', async () => {
    const { unmount } = mountPage({ sessions: [] });
    expect(await screen.findByText('No sessions yet')).toBeInTheDocument();
    expect(screen.getByText('Sit down at the desk and one starts by itself.')).toBeInTheDocument();
    unmount();
    const manual = makeDesk();
    manual.settings = { ...manual.settings, auto_session: false };
    mountPage({ state: manual, sessions: [] });
    expect(await screen.findByText('Press Start on My desk.')).toBeInTheDocument();
  });

  it('leaves gaps and says so when there are no readings', async () => {
    mountPage({ points: [], sessions: [] });
    expect(await screen.findByText('Posture wasn’t read in this range.')).toBeInTheDocument();
    expect(screen.getByText('No temperature readings in this range.')).toBeInTheDocument();
    expect(screen.getByText('No time at the desk recorded in this range.')).toBeInTheDocument();
  });

  it('puts the readings in a text table, with "No reading" for empty buckets', async () => {
    mountPage({ route: '/history?range=hour' });
    const table = await screen.findByRole('table', { name: /Time at the desk, Last hour/ });
    expect(within(table).getAllByText('No reading').length).toBeGreaterThan(0);
    expect(within(table).getAllByRole('row').length).toBe(13);
  });

  it('only shows sessions from the current data mode', async () => {
    mountPage({ sessions: [session(), session({ id: 's-hw', mode: 'hardware' })] });
    await screen.findByRole('link', { name: /1 h/ });
    expect(screen.getAllByRole('link', { name: /breaks?/ })).toHaveLength(1);
  });

  it('says honestly when the history list was cut off', async () => {
    const points = Array.from({ length: 10000 }, (_, index) => ({ ...historyFixture[0]!, timestamp: new Date(Date.now() - (10000 - index) * 1000).toISOString() }));
    mountPage({ points });
    expect(await screen.findByText(/loads the newest 10,000/)).toBeInTheDocument();
  });

  describe('condition, humidity, noise and the events list', () => {
    function readings(overrides: Array<Partial<HistoryPoint>>): HistoryPoint[] {
      const start = Date.now() - 20_000;
      return overrides.map((override, index) => ({ ...historyFixture[0]!, timestamp: new Date(start + index * 1000).toISOString(), ...override }));
    }

    it('draws the condition score, humidity and noise from the readings, labelling the microphone as uncalibrated', async () => {
      mountPage({ points: readings([{ score: 80, humidity_percent: 50, noise_dbfs: -40 }, { score: 60, humidity_percent: 60, noise_dbfs: -50 }]) });
      for (const name of ['Condition score', 'Humidity', 'Noise']) expect(await screen.findByRole('heading', { level: 2, name })).toBeInTheDocument();
      expect(within(await screen.findByRole('table', { name: 'Condition score, Today' })).getByText('70 / 100')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Humidity, Today' })).getByText('55 %')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Noise, Today' })).getByText('-45 dBFS')).toBeInTheDocument();
      expect(screen.getByText(/Uncalibrated/)).toBeInTheDocument();
    });

    it('leaves gaps for readings the desk did not have, never zeros', async () => {
      mountPage({ route: '/history?range=hour', points: readings([
        { score: null, humidity_percent: null, noise_dbfs: null },
        { score: 90, humidity_percent: null, noise_dbfs: -30 },
      ]) });
      const noise = await screen.findByRole('table', { name: 'Noise, Last hour' });
      // The null reading is skipped, not averaged in as 0: the bucket holds -30 only, and the other 11 say "No reading".
      expect(within(noise).getByText('-30 dBFS')).toBeInTheDocument();
      expect(within(noise).getAllByText('No reading')).toHaveLength(11);
      expect(within(screen.getByRole('table', { name: 'Condition score, Last hour' })).getByText('90 / 100')).toBeInTheDocument();
      expect(screen.getByText('No humidity readings in this range.')).toBeInTheDocument();
    });

    it('treats records that lack the newer sensors as gaps', async () => {
      const old: Record<string, unknown> = { ...readings([{}])[0] };
      for (const key of ['score', 'humidity_percent', 'noise_dbfs', 'fps', 'gyro_x']) delete old[key];
      mountPage({ points: [old] });
      expect(await screen.findByText('No humidity readings in this range.')).toBeInTheDocument();
      expect(screen.getByText('No microphone readings in this range.')).toBeInTheDocument();
      expect(screen.getByText('No condition score in this range.')).toBeInTheDocument();
    });

    it('lists the warnings and events of the range, newest first, with a count', async () => {
      mountPage({ events: [
        event(90, { event_type: 'NOISE_WARNING', message: 'Too loud for a while' }),
        event(5, { event_type: 'POSTURE_WARNING', message: 'Slouching for 30 seconds', beep: true }),
        event(30, { event_type: 'SESSION_STARTED', severity: 'info', message: 'Study session started.' }),
        event(3 * 24 * 60, { message: 'From three days ago' }),
      ] });
      const heading = await screen.findByRole('heading', { level: 2, name: /Warnings and events/ });
      await waitFor(() => expect(heading).toHaveTextContent('(3)'));
      const items = within(heading.parentElement!).getAllByRole('listitem');
      expect(items.map(item => item.textContent)).toEqual([
        expect.stringContaining('Slouching for 30 seconds'),
        expect.stringContaining('Study session started.'),
        expect.stringContaining('Too loud for a while'),
      ]);
      expect(items[0]).toHaveTextContent('Posture warning');
      expect(items[0]).toHaveTextContent('Buzzer');
      expect(items[1]).not.toHaveTextContent('Buzzer');
      expect(screen.queryByText('From three days ago')).not.toBeInTheDocument();
    });

    it('widens the events list with the range and says so when nothing happened', async () => {
      const user = userEvent.setup();
      mountPage({ events: [event(3 * 24 * 60, { message: 'From three days ago' })] });
      expect(await screen.findByText('No warnings or events in this range.')).toBeInTheDocument();
      await user.click(screen.getByRole('radio', { name: '7 days' }));
      expect(await screen.findByText('From three days ago')).toBeInTheDocument();
    });
  });

  describe('Details', () => {
    it('is closed by default and draws nothing until opened', async () => {
      mountPage();
      await screen.findByRole('heading', { level: 2, name: 'Noise' });
      const summary = screen.getByText('Details', { selector: 'summary' });
      const details = summary.closest('details')!;
      expect(details).not.toHaveAttribute('open');
      expect(screen.queryByRole('heading', { name: 'Gyroscope X' })).not.toBeInTheDocument();
      expect(screen.queryByRole('heading', { name: 'Score coverage' })).not.toBeInTheDocument();
    });

    it('shows occupancy, score coverage, the three gyroscope axes and camera speed once opened', async () => {
      const user = userEvent.setup();
      const start = Date.now() - 20_000;
      const points = [{ gyro_x: 3, gyro_y: -4, gyro_z: null, fps: 12, score_coverage_percent: 80, occupied: true }, { gyro_x: -1, gyro_y: 0, gyro_z: null, fps: 8, score_coverage_percent: 60, occupied: false }]
        .map((override, index) => ({ ...historyFixture[0]!, timestamp: new Date(start + index * 1000).toISOString(), ...override }));
      mountPage({ points });
      await user.click(await screen.findByText('Details', { selector: 'summary' }));
      for (const name of ['At the desk', 'Score coverage', 'Gyroscope X', 'Gyroscope Y', 'Gyroscope Z', 'Camera speed']) expect(await screen.findByRole('heading', { level: 2, name })).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Gyroscope X, Today' })).getByText('2.0 °/s')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Score coverage, Today' })).getByText('70 %')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Camera speed, Today' })).getByText('10.0 fps')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'At the desk, Today' })).getByText('50 %')).toBeInTheDocument();
      expect(screen.getByText('No chair movement readings in this range.')).toBeInTheDocument();
    });
  });
});
