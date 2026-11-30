import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DeskState, HistoryPoint, StudySession } from '../lib/types';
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

function mountPage({ state = makeDesk(), sessions = [session()], points = recentPoints(), route = '/history' }: { state?: DeskState; sessions?: Array<StudySession | Record<string, unknown>>; points?: Array<HistoryPoint | Record<string, unknown>>; route?: string } = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const [path] = String(input).split('?');
    if (path === '/api/state') return Response.json(state);
    if (path === '/api/history') return Response.json(points);
    if (path === '/api/sessions') return Response.json(sessions);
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
});
