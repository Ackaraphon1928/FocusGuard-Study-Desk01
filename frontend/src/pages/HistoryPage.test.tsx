import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { HistoryBucket } from '../client';
import type { DeskEvent, DeskState, StudySession } from '../lib/types';
import { makeDesk } from '../test/fixtures';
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

/** One interval of the desk's bucketed history, five minutes before "now" so it falls in the last hour and in today's buckets. */
function bucket(overrides: Partial<HistoryBucket> = {}, minutesAgo = 5): HistoryBucket {
  return {
    start: Math.floor((Date.now() - minutesAgo * 60_000) / 300_000) * 300, samples: 300, covered_seconds: 300, occupied_seconds: 300,
    occupied_share: 1, posture_samples: 300, good_posture_share: 0.8, score: 99.8, temperature_c: 25.2, humidity_percent: 52,
    score_coverage_percent: 100, fps: 10, noise_dbfs_max: -49.8, gyro_x: 0.8, gyro_y: 0.4, gyro_z: 1.2, ...overrides,
  };
}

function event(minutesAgo: number, overrides: Partial<DeskEvent> = {}): DeskEvent {
  return { id: `e-${minutesAgo}`, event_type: 'POSTURE_WARNING', severity: 'warning', message: `Warning ${minutesAgo} minutes ago`, timestamp: new Date(Date.now() - minutesAgo * 60_000).toISOString(), mode: 'demo', ...overrides };
}

function mountPage({ state = makeDesk(), sessions = [session()], buckets = [bucket()], events = [], route = '/history' }: { state?: DeskState; sessions?: Array<StudySession | Record<string, unknown>>; buckets?: HistoryBucket[]; events?: Array<DeskEvent | Record<string, unknown>>; route?: string } = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const [path] = String(input).split('?');
    if (path === '/api/state') return Response.json(state);
    if (path === '/api/history/buckets') return Response.json(buckets);
    if (path === '/api/sessions') return Response.json(sessions);
    if (path === '/api/events') return Response.json(events);
    throw new Error(`Unexpected request: ${String(input)}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  const view = renderWorkspace(<HistoryPage />, route);
  const requests = (path: string) => fetchMock.mock.calls.map(([input]) => new URL(String(input), 'http://desk')).filter(url => url.pathname === path);
  const historyRequests = () => requests('/api/history/buckets');
  return { ...view, fetchMock, historyRequests, eventRequests: () => requests('/api/events') };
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
    mountPage({ sessions: [{ id: 'old-session', mode: 'demo' }] });
    expect(await screen.findByText(/Some older sessions cannot be shown here/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Export sessions as CSV' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Export readings as CSV' })).toBeInTheDocument();
  });

  it('shows legacy sessions without newer fields', async () => {
    const legacySession: Record<string, unknown> = { ...session() };
    for (const key of ['camera_fallback_seconds', 'confirmed_break_seconds', 'disagreement_seconds', 'reportable', 'last_present_at', 'last_present_epoch', 'vision_input', 'structured_summary']) delete legacySession[key];
    mountPage({ sessions: [legacySession], route: '/history?range=week' });
    expect(await screen.findByRole('link', { name: /1 h/ })).toHaveAttribute('href', '/history/s-1');
    expect(screen.queryByText(/Some older sessions cannot be shown here/)).not.toBeInTheDocument();
  });

  it('shows the charts, the session journal and the exports', async () => {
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
    mountPage({ buckets: [], sessions: [] });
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

  it('covers the whole range from the desk\'s intervals, however many readings it holds', async () => {
    // Five hours ago is further back than the newest 10,000 raw readings (under three hours) reach.
    mountPage({ buckets: [bucket({ temperature_c: 21 }, 5 * 60), bucket({ temperature_c: 25 })] });
    const table = await screen.findByRole('table', { name: 'Temperature, Today' });
    expect(within(table).getByText('21.0 °C')).toBeInTheDocument();
    expect(within(table).getByText('25.0 °C')).toBeInTheDocument();
    expect(screen.queryByText(/loads the newest/)).not.toBeInTheDocument();
  });

  it('asks the desk for intervals that line up with the range', async () => {
    const user = userEvent.setup();
    const { historyRequests } = mountPage({ route: '/history?range=hour' });
    await waitFor(() => expect(historyRequests()).toHaveLength(1));
    expect(historyRequests()[0]!.searchParams.get('bucket_seconds')).toBe('300');
    expect(Number(historyRequests()[0]!.searchParams.get('origin')) % 300).toBe(0);
    await user.click(screen.getByRole('radio', { name: 'Today' }));
    await waitFor(() => expect(historyRequests().at(-1)!.searchParams.get('bucket_seconds')).toBe('3600'));
    const midnight = new Date();
    midnight.setHours(0, 0, 0, 0);
    expect(Number(historyRequests().at(-1)!.searchParams.get('origin'))).toBe(midnight.getTime() / 1000);
  });

  describe('condition, humidity, noise and the events list', () => {
    it('draws the condition score, humidity and the loudest noise, labelling the microphone as uncalibrated', async () => {
      mountPage({ buckets: [bucket({ score: 70, humidity_percent: 55, noise_dbfs_max: -15 })] });
      for (const name of ['Condition score', 'Humidity', 'Noise']) expect(await screen.findByRole('heading', { level: 2, name })).toBeInTheDocument();
      expect(within(await screen.findByRole('table', { name: 'Condition score, Today' })).getByText('70 / 100')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Humidity, Today' })).getByText('55 %')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Noise, Today' })).getByText('-15 dBFS')).toBeInTheDocument();
      expect(screen.getByText(/Loudest moment per interval, uncalibrated dBFS/)).toBeInTheDocument();
      expect(screen.getByText(/Uncalibrated: dBFS is relative/)).toBeInTheDocument();
    });

    it('leaves gaps for values the desk did not have, never zeros', async () => {
      mountPage({ route: '/history?range=hour', buckets: [
        bucket({ score: null, humidity_percent: null, noise_dbfs_max: null }, 10),
        bucket({ score: 90, humidity_percent: null, noise_dbfs_max: -30 }),
      ] });
      const noise = await screen.findByRole('table', { name: 'Noise, Last hour' });
      expect(within(noise).getByText('-30 dBFS')).toBeInTheDocument();
      expect(within(noise).getAllByText('No reading')).toHaveLength(11);
      expect(within(screen.getByRole('table', { name: 'Condition score, Last hour' })).getByText('90 / 100')).toBeInTheDocument();
      expect(screen.getByText('No humidity readings in this range.')).toBeInTheDocument();
    });

    it('lists the warnings and events of the range, newest first, with a count', async () => {
      const { eventRequests } = mountPage({ events: [
        event(90, { event_type: 'NOISE_WARNING', message: 'Too loud for a while' }),
        event(5, { event_type: 'POSTURE_WARNING', message: 'Slouching for 30 seconds', beep: true, mode: 'hardware' }),
        event(30, { event_type: 'SESSION_STARTED', severity: 'info', message: 'Study session started.', beep: true }),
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
      // The buzzer only sounds in hardware mode: a demo-mode beep request is not labelled as a buzzer.
      expect(items[0]).toHaveTextContent('Buzzer');
      expect(items[1]).not.toHaveTextContent('Buzzer');
      expect(screen.queryByText('From three days ago')).not.toBeInTheDocument();
      expect(screen.queryByText(/Older events in this range are not shown/)).not.toBeInTheDocument();
      // The desk filters by time, so the range's start is sent along with the limit.
      const midnight = new Date();
      midnight.setHours(0, 0, 0, 0);
      expect(eventRequests()[0]!.searchParams.get('since')).toBe(String(midnight.getTime() / 1000));
      expect(eventRequests()[0]!.searchParams.get('limit')).toBe('1000');
    });

    it('widens the events list with the range and says so when nothing happened', async () => {
      const user = userEvent.setup();
      const { eventRequests } = mountPage({ events: [event(3 * 24 * 60, { message: 'From three days ago' })] });
      expect(await screen.findByText('No warnings or events in this range.')).toBeInTheDocument();
      await user.click(screen.getByRole('radio', { name: '7 days' }));
      expect(await screen.findByText('From three days ago')).toBeInTheDocument();
      expect(Number(eventRequests().at(-1)!.searchParams.get('since'))).toBeLessThan(Date.now() / 1000 - 5 * 86400);
    });

    it('counts "1,000+" and says older events are not shown when the desk sent a full page', async () => {
      const events = Array.from({ length: 1000 }, (_, index) => event(index / 10 + 1, { id: `many-${index}`, message: `Event ${index}` }));
      mountPage({ events });
      const heading = await screen.findByRole('heading', { level: 2, name: /Warnings and events/ });
      await waitFor(() => expect(heading).toHaveTextContent('(1,000+)'));
      expect(screen.getByText(/The desk sent its newest 1,000 events. Older events in this range are not shown./)).toBeInTheDocument();
      expect(screen.getByText(/Showing the newest 50 of 1,000\+/)).toBeInTheDocument();
    });
  });

  describe('Details', () => {
    it('is closed by default and draws nothing until opened', async () => {
      mountPage();
      await screen.findByRole('heading', { level: 2, name: 'Noise' });
      const summary = screen.getByText('Details', { selector: 'summary' });
      expect(summary.closest('details')).not.toHaveAttribute('open');
      expect(screen.queryByRole('heading', { name: 'Gyroscope X' })).not.toBeInTheDocument();
      expect(screen.queryByRole('heading', { name: 'Score coverage' })).not.toBeInTheDocument();
    });

    it('shows occupancy, score coverage, the three gyroscope axes and camera speed once opened', async () => {
      const user = userEvent.setup();
      mountPage({ buckets: [bucket({ gyro_x: 3, gyro_y: 4, gyro_z: null, fps: 10, score_coverage_percent: 70, covered_seconds: 200, occupied_seconds: 100 })] });
      await user.click(await screen.findByText('Details', { selector: 'summary' }));
      for (const name of ['At the desk', 'Score coverage', 'Gyroscope X', 'Gyroscope Y', 'Gyroscope Z', 'Camera speed']) expect(await screen.findByRole('heading', { level: 2, name })).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Gyroscope X, Today' })).getByText('3.0 °/s')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Score coverage, Today' })).getByText('70 %')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'Camera speed, Today' })).getByText('10.0 fps')).toBeInTheDocument();
      expect(within(screen.getByRole('table', { name: 'At the desk, Today' })).getByText('50 %')).toBeInTheDocument();
      expect(screen.getByText('No chair movement readings in this range.')).toBeInTheDocument();
    });
  });
});
