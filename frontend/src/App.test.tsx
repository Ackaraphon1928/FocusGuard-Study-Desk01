import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { AssignmentView } from './client';
import { App } from './App';
import { deskKeys } from './lib/queries';
import { makeDesk } from './test/fixtures';
import { renderWorkspace } from './test/render';

function makeAssignment(overrides: Partial<AssignmentView> = {}): AssignmentView {
  return {
    assignment_id: 'a-1',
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
    state: 'ACTIVE',
    seen_at: '2026-11-30T10:05:00Z',
    redo_count: 0,
    current: {
      category: 'on_task',
      reason: null,
      elapsed_seconds: 600,
      remaining_seconds: 2100,
      since: '2026-11-30T10:10:00Z',
    },
    ledger: null,
    ...overrides,
  };
}

function mockDesk(state = makeDesk()) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const path = url.split('?')[0]!;
    if (path === '/api/state') return Response.json(state);
    if (path.startsWith('/api/sessions/')) return Response.json({ detail: 'Session not found' }, { status: 404 });
    return Response.json([]);
  }));
}

describe('Student Console shell', () => {
  it('offers the five destinations and opens each page', async () => {
    mockDesk();
    renderWorkspace(<App />, '/');
    const user = userEvent.setup();
    expect(await screen.findByRole('heading', { name: 'Hi. This time is yours.' }, { timeout: 5000 })).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    expect(within(nav).getAllByRole('link').map(link => link.textContent)).toEqual(['Home', 'My desk', 'History', 'Desk & sensors', 'Settings']);
    for (const [link, heading] of [['My desk', 'My desk'], ['History', 'My history'], ['Desk & sensors', 'Desk & sensors'], ['Settings', 'Settings'], ['Home', 'Hi. This time is yours.']] as const) {
      await user.click(within(nav).getByRole('link', { name: link }));
      // The History page is lazy-loaded together with generated schema validators.
      expect(await screen.findByRole('heading', { level: 1, name: heading }, { timeout: 5000 })).toBeInTheDocument();
      expect(within(nav).getByRole('link', { name: link })).toHaveAttribute('aria-current', 'page');
    }
    expect(screen.getByRole('link', { name: 'ParentSense home' })).toHaveTextContent('ParentSense');
  }, 15000);

  it.each([
    ['/overview', 'My desk'],
    ['/sessions', 'My history'],
    ['/analytics', 'My history'],
    ['/devices', 'Desk & sensors'],
    ['/nowhere', 'Hi. This time is yours.'],
  ])('redirects %s', async (route, heading) => {
    mockDesk();
    renderWorkspace(<App />, route);
    expect(await screen.findByRole('heading', { level: 1, name: heading }, { timeout: 5000 })).toBeInTheDocument();
  });

  it('routes the session summary and admin pages and titles the document', async () => {
    mockDesk();
    const { unmount } = renderWorkspace(<App />, '/history/abc');
    expect(await screen.findByText('This session isn’t on this desk.', undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(document.title).toBe('Session · ParentSense');
    unmount();
    renderWorkspace(<App />, '/settings/admin');
    expect(await screen.findByRole('heading', { level: 1, name: 'Admin' }, { timeout: 5000 })).toBeInTheDocument();
    expect(document.title).toBe('Admin · ParentSense');
    unmount();
    renderWorkspace(<App />, '/calibrate');
    expect(await screen.findByRole('heading', { level: 1, name: 'Calibrate posture' }, { timeout: 5000 })).toBeInTheDocument();
    expect(document.title).toBe('Calibrate posture · ParentSense');
  });

  it('labels simulated data in demo mode only, and has no marketing chrome', async () => {
    mockDesk();
    const { unmount } = renderWorkspace(<App />, '/home');
    expect(await screen.findByText('Simulated data', undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(await screen.findByText('Desk online')).toBeInTheDocument();
    for (const gone of [/Try a scenario/, /Export data/, /My study space/, /Designed for your privacy/, /demo workspace/i]) expect(screen.queryByText(gone)).not.toBeInTheDocument();
    unmount();
    mockDesk(makeDesk({ mode: 'hardware' }));
    renderWorkspace(<App />, '/home');
    expect(await screen.findByText('Desk online', undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByText('Simulated data')).not.toBeInTheDocument();
  });

  it('says the desk service cannot be reached when no data has arrived and keeps a Retry action', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch'); }));
    renderWorkspace(<App />, '/home');
    expect(await screen.findByText('Can’t reach the desk service. It reconnects by itself once it’s running.', undefined, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    expect(screen.getByText('Reconnecting…')).toBeInTheDocument();
  });

  it('keeps showing the last readings when the service drops', async () => {
    let fail = false;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      if (fail) throw new TypeError('Failed to fetch');
      if (String(input).split('?')[0] === '/api/state') return Response.json(makeDesk());
      return Response.json([]);
    }));
    const { queryClient } = renderWorkspace(<App />, '/home');
    await screen.findByText('Desk online', undefined, { timeout: 5000 });
    fail = true;
    await queryClient.invalidateQueries({ queryKey: deskKeys.state });
    expect(await screen.findByText('Can’t reach the desk service. Showing the last readings.', undefined, { timeout: 6000 })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('Reconnecting…')).toBeInTheDocument());
  }, 12000);

  it('manages the desk unreachable toast lifecycle across retry, message swap, and recovery', async () => {
    const user = userEvent.setup();
    let fail = true;
    let stateCalls = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0]!;
      if (path === '/api/state') {
        stateCalls += 1;
        if (fail) throw new TypeError('Failed to fetch');
        return Response.json(makeDesk());
      }
      return Response.json([]);
    }));

    const { queryClient } = renderWorkspace(<App />, '/home');
    const noStateMessage = 'Can’t reach the desk service. It reconnects by itself once it’s running.';
    const hasStateMessage = 'Can’t reach the desk service. Showing the last readings.';

    expect(await screen.findByText(noStateMessage, undefined, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.getAllByText(/Can’t reach the desk service/)).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();

    const callsBeforeRetry = stateCalls;
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(stateCalls).toBeGreaterThanOrEqual(callsBeforeRetry + 2), { timeout: 6000 });
    expect(await screen.findByText(noStateMessage, undefined, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.getAllByText(/Can’t reach the desk service/)).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: 'Retry' })).toHaveLength(1);

    // Recovering dismisses the unreachable toast automatically.
    fail = false;
    await queryClient.invalidateQueries({ queryKey: deskKeys.state });
    await screen.findByText('Desk online', undefined, { timeout: 6000 });
    await waitFor(() => expect(screen.queryByText(/Can’t reach the desk service/)).not.toBeInTheDocument());

    // Dropping after readings arrived shows the has-state message as a single toast, and recovering dismisses it.
    fail = true;
    await queryClient.invalidateQueries({ queryKey: deskKeys.state });
    expect(await screen.findByText(hasStateMessage, undefined, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.getAllByText(/Can’t reach the desk service/)).toHaveLength(1);

    fail = false;
    await queryClient.invalidateQueries({ queryKey: deskKeys.state });
    await screen.findByText('Desk online', undefined, { timeout: 6000 });
    await waitFor(() => expect(screen.queryByText(/Can’t reach the desk service/)).not.toBeInTheDocument());
  }, 20000);

  it('shows LockBanner in the shell on /home when an assignment is ACTIVE, and does not duplicate it on /assignments/:id', async () => {
    const active = makeAssignment({ assignment_id: 'a-live', state: 'ACTIVE' });
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0]!;
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments') return Response.json([active]);
      if (path === '/api/family-rules') return Response.json({ paired: true, locked: true, rules: null });
      if (path === '/api/assignments/a-live/ledger') {
        return Response.json({
          assignment_id: 'a-live',
          attempt: 1,
          provisional_seconds: 0,
          runs: [],
          totals: { seconds: { on_task: 600 }, unverified_by_reason: {} },
        });
      }
      return Response.json([]);
    }));

    const { unmount } = renderWorkspace(<App />, '/home');
    expect(await screen.findByText('Assignment running · checks on · settings locked', undefined, { timeout: 5000 })).toBeInTheDocument();
    const shellBanner = screen.getByRole('status');
    expect(shellBanner).toHaveTextContent('Assignment running · checks on · settings locked');
    expect(within(shellBanner).getByRole('link', { name: 'Open assignment' })).toHaveAttribute('href', '/assignments/a-live');
    unmount();

    renderWorkspace(<App />, '/assignments/a-live');
    expect(await screen.findByRole('heading', { level: 1, name: 'Math worksheet 4.2' }, { timeout: 5000 })).toBeInTheDocument();
    const banners = screen.getAllByRole('status');
    expect(banners).toHaveLength(1);
    expect(banners[0]).toHaveTextContent('Assignment running · checks on · settings locked');
    expect(within(banners[0]!).queryByRole('link', { name: 'Open assignment' })).not.toBeInTheDocument();
  });

  it('redirects /home to /setup when pairing reports pin_set is false and no assignment is locking', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0]!;
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments') return Response.json([]);
      if (path === '/api/pairing') {
        return Response.json({
          paired: false,
          code: null,
          expires_at: null,
          household_name: null,
          student_name: null,
          pin_set: false,
        });
      }
      return Response.json([]);
    }));

    renderWorkspace(<App />, '/home');
    expect(await screen.findByRole('heading', { level: 1, name: 'Choose a desk PIN' }, { timeout: 5000 })).toBeInTheDocument();
    expect(document.title).toBe('Setup · ParentSense');
  });

  it('stays on /home when pairing reports pin_set is true or returns 404', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0]!;
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments') return Response.json([]);
      if (path === '/api/pairing') {
        return Response.json({
          paired: false,
          code: null,
          expires_at: null,
          household_name: null,
          student_name: null,
          pin_set: true,
        });
      }
      return Response.json([]);
    }));

    const { unmount } = renderWorkspace(<App />, '/home');
    expect(await screen.findByRole('heading', { level: 1, name: 'Hi. This time is yours.' }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 1, name: 'Choose a desk PIN' })).not.toBeInTheDocument();
    unmount();

    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0]!;
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments') return Response.json([]);
      if (path === '/api/pairing') return Response.json({ detail: 'Not found' }, { status: 404 });
      return Response.json([]);
    }));

    renderWorkspace(<App />, '/home');
    expect(await screen.findByRole('heading', { level: 1, name: 'Hi. This time is yours.' }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 1, name: 'Choose a desk PIN' })).not.toBeInTheDocument();
  });

  it('does not redirect to /setup when an assignment is locking even if pin_set is false', async () => {
    const active = makeAssignment({ assignment_id: 'a-live', state: 'ACTIVE' });
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0]!;
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments') return Response.json([active]);
      if (path === '/api/pairing') {
        return Response.json({
          paired: false,
          code: null,
          expires_at: null,
          household_name: null,
          student_name: null,
          pin_set: false,
        });
      }
      return Response.json([]);
    }));

    renderWorkspace(<App />, '/home');
    expect(await screen.findByText('Assignment running · checks on · settings locked', undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 1, name: 'Choose a desk PIN' })).not.toBeInTheDocument();
  });
});
