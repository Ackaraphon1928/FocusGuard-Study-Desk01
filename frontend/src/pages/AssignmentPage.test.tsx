import { describe, expect, it, vi } from 'vitest';
import { QueryClientProvider } from '@tanstack/react-query';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { AssignmentView, FamilyRulesView, LedgerTotals, LedgerView } from '../client';
import { App } from '../App';
import { ToastProvider } from '../components/console';
import { formatTime } from '../lib/format';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { AssignmentPage } from './AssignmentPage';

const startAfterIso = new Date(2026, 10, 30, 17, 0).toISOString();
const dueByIso = new Date(2026, 10, 30, 20, 0).toISOString();
const pausedAtIso = new Date(2026, 10, 30, 17, 42).toISOString();
const checkSinceIso = new Date(2026, 10, 30, 17, 30).toISOString();

function makeLedgerTotals(
  seconds: LedgerTotals['seconds'] = {},
  unverifiedByReason: LedgerTotals['unverified_by_reason'] = {},
): LedgerTotals {
  return {
    seconds: {
      on_task: 0,
      screen: 0,
      off_task: 0,
      break: 0,
      unverified: 0,
      paused: 0,
      offline: 0,
      ...seconds,
    },
    unverified_by_reason: unverifiedByReason,
  };
}

function makeLedgerView(assignmentId: string, totals: LedgerTotals): LedgerView {
  return {
    assignment_id: assignmentId,
    attempt: 1,
    provisional_seconds: 0,
    runs: [],
    totals,
  };
}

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
    start_after: startAfterIso,
    due_by: dueByIso,
    allow_late: true,
    handin_methods: ['photo', 'file', 'mark_done'],
    handin_default: 'photo',
    state: 'SCHEDULED',
    seen_at: null,
    redo_count: 0,
    current: null,
    ledger: null,
    ...overrides,
  };
}

function makeFamilyRulesView(overrides: Partial<FamilyRulesView> = {}): FamilyRulesView {
  return {
    paired: true,
    locked: false,
    rules: {
      age_profile: 'lower_secondary',
      spot_checks: 'normal',
      ai_images: true,
      enforcement_buzzer: true,
      evidence_photos: {
        off_task: true,
        posture: false,
      },
      report_persona: 'supportive',
      cousin_name: '',
    },
    ...overrides,
  };
}

function mountAssignment(
  route: string,
  respond: (path: string, init?: RequestInit) => Response,
) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    respond(String(input).split('?')[0]!, init),
  );
  vi.stubGlobal('fetch', fetchMock);
  const view = renderWorkspace(
    <Routes>
      <Route path="/assignments/:id" element={<AssignmentPage />} />
      <Route path="/home" element={<p>Home screen</p>} />
    </Routes>,
    route,
  );
  return { fetchMock, ...view };
}

describe('Assignment detail (C-02)', () => {
  it('POSTs /api/assignments/:id/seen once when opening an unseen assignment, even across rerenders', async () => {
    const assignment = makeAssignment({ assignment_id: 'a-1', seen_at: null });
    let seenCalls = 0;

    const { rerender, queryClient } = mountAssignment('/assignments/a-1', (path, init) => {
      if (path === '/api/assignments') return Response.json([assignment]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/assignments/a-1/seen' && init?.method === 'POST') {
        seenCalls += 1;
        return Response.json(assignment);
      }
      return Response.json({});
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Math worksheet 4.2' })).toBeInTheDocument();
    await waitFor(() => expect(seenCalls).toBe(1));

    rerender(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/assignments/a-1']}>
          <ToastProvider>
            <Routes>
              <Route path="/assignments/:id" element={<AssignmentPage />} />
              <Route path="/home" element={<p>Home screen</p>} />
            </Routes>
          </ToastProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await queryClient.invalidateQueries();
    await waitFor(() => expect(seenCalls).toBe(1));
  });

  it('shows title, kind, schedule, goal, hand-in methods, family rules, and a touch Start button', async () => {
    const assignment = makeAssignment({ seen_at: '2026-11-30T10:05:00Z' });
    mountAssignment('/assignments/a-1', (path) => {
      if (path === '/api/assignments') return Response.json([assignment]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      return Response.json({});
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Math worksheet 4.2' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/home');
    expect(screen.getByText('Scheduled')).toBeInTheDocument();
    expect(screen.getByText('Homework · Math · on paper')).toBeInTheDocument();

    expect(screen.getByText('Can start from').nextElementSibling).toHaveTextContent(formatTime(startAfterIso));
    expect(screen.getByText('Due by').nextElementSibling).toHaveTextContent(formatTime(dueByIso));
    expect(screen.getByText('Goal').nextElementSibling).toHaveTextContent('45 min');

    expect(screen.getByRole('heading', { level: 2, name: 'How you can hand in' })).toBeInTheDocument();
    expect(screen.getByText('Photo at the desk')).toBeInTheDocument();
    expect(screen.getByText('AI-checked photo, taken live at the desk')).toBeInTheDocument();
    expect(screen.getByText('Default')).toBeInTheDocument();
    expect(screen.getByText('Upload a file')).toBeInTheDocument();
    expect(screen.getByText('AI-checked file')).toBeInTheDocument();
    expect(screen.getByText('Mark as done')).toBeInTheDocument();
    expect(screen.getByText('Self-reported, no AI check')).toBeInTheDocument();
    expect(screen.getByText('Late hand-in is allowed up to 24 hours after due time.')).toBeInTheDocument();

    expect(screen.getByRole('heading', { level: 2, name: 'While it runs' })).toBeInTheDocument();
    expect(await screen.findByText('On (about every 90 s)')).toBeInTheDocument();
    expect(screen.getByText('Random checks').nextElementSibling).toHaveTextContent('On (about every 90 s)');
    expect(screen.getByText('Desk-area photo to cloud AI when the desk can’t tell (below the shoulders, never stored)').nextElementSibling).toHaveTextContent('On');
    expect(screen.getByText('Buzzer when off-task is confirmed twice').nextElementSibling).toHaveTextContent('On');
    expect(screen.getByText('Photos of off-task moments').nextElementSibling).toHaveTextContent('On');
    expect(screen.getByText('Photos of posture warnings').nextElementSibling).toHaveTextContent('Off');
    expect(screen.getByText('Settings on this desk').nextElementSibling).toHaveTextContent('Locked');
    expect(screen.getByRole('link', { name: 'See what your guardian sees' })).toHaveAttribute('href', '/guardian-view');

    expect(screen.getByText('Starting turns checks on until you hand in.')).toBeInTheDocument();
    const startButton = screen.getByRole('button', { name: 'Start' });
    expect(startButton).toBeInTheDocument();
    expect(startButton.className).toContain('min-h-12');
  });

  it('POSTs /api/assignments/:id/start when Start is clicked', async () => {
    const initial = makeAssignment({ assignment_id: 'a-1', seen_at: '2026-11-30T10:05:00Z' });
    const started = makeAssignment({ assignment_id: 'a-1', seen_at: '2026-11-30T10:05:00Z', state: 'ACTIVE' });
    let current = initial;

    const { fetchMock } = mountAssignment('/assignments/a-1', (path, init) => {
      if (path === '/api/assignments') return Response.json([current]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/assignments/a-1/start' && init?.method === 'POST') {
        current = started;
        return Response.json(started);
      }
      return Response.json({});
    });

    const user = userEvent.setup();
    const startButton = await screen.findByRole('button', { name: 'Start' });
    await user.click(startButton);

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/assignments/a-1/start',
        expect.objectContaining({ method: 'POST' }),
      );
    });
  });

  it('shows a calm toast when /api/assignments/:id/start returns 409', async () => {
    const assignment = makeAssignment({ assignment_id: 'a-1', seen_at: '2026-11-30T10:05:00Z' });

    mountAssignment('/assignments/a-1', (path, init) => {
      if (path === '/api/assignments') return Response.json([assignment]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/assignments/a-1/start' && init?.method === 'POST') {
        return Response.json({ detail: 'Another assignment is running' }, { status: 409 });
      }
      return Response.json({});
    });

    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Start' }));

    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Another assignment is already running.');
  });

  it('shows empty state with Back to Home link when assignment id is unknown', async () => {
    const assignment = makeAssignment({ assignment_id: 'a-1' });
    mountAssignment('/assignments/unknown-id', (path) => {
      if (path === '/api/assignments') return Response.json([assignment]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      return Response.json({});
    });

    expect(await screen.findByText('This assignment isn’t on this desk.')).toBeInTheDocument();
    expect(screen.getByText('It may have been removed or hasn’t synced yet.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to Home' })).toHaveAttribute('href', '/home');
  });

  it('handles study blocks, null family rules, and overdue notices cleanly', async () => {
    const studyBlock = makeAssignment({
      assignment_id: 'sb-1',
      kind: 'study_block',
      title: 'Read chapter 4',
      subject: 'History',
      work_type: 'paper',
      handin_methods: [],
      handin_default: null,
      allow_late: false,
      seen_at: '2026-11-30T10:05:00Z',
    });

    const { unmount } = mountAssignment('/assignments/sb-1', (path) => {
      if (path === '/api/assignments') return Response.json([studyBlock]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView({ paired: false, rules: null }));
      return Response.json({});
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Read chapter 4' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 2, name: 'How you can hand in' })).not.toBeInTheDocument();
    expect(screen.getByText('No guardian rules are set on this desk yet. Desk settings stay locked while an assignment runs.')).toBeInTheDocument();
    expect(screen.getByText('Starting turns checks on until you finish.')).toBeInTheDocument();
    unmount();

    const overdueLate = makeAssignment({
      assignment_id: 'ov-1',
      state: 'OVERDUE',
      allow_late: true,
      seen_at: '2026-11-30T10:05:00Z',
    });
    const { unmount: unmountLate } = mountAssignment('/assignments/ov-1', (path) => {
      if (path === '/api/assignments') return Response.json([overdueLate]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      return Response.json({});
    });

    expect(await screen.findByText('Overdue · hand in late is allowed.')).toBeInTheDocument();
    expect(screen.getByText('You can hand in up to 24 hours after the due time.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Hand in' })).toHaveAttribute('href', '/assignments/ov-1/handin?new=1');
    unmountLate();

    const overdueStrict = makeAssignment({
      assignment_id: 'ov-2',
      state: 'OVERDUE',
      allow_late: false,
      seen_at: '2026-11-30T10:05:00Z',
    });
    mountAssignment('/assignments/ov-2', (path) => {
      if (path === '/api/assignments') return Response.json([overdueStrict]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      return Response.json({});
    });

    expect(await screen.findByText(`This was due at ${formatTime(dueByIso)}. Ask your guardian for a new time.`)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Hand in' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Start' })).not.toBeInTheDocument();
  });

  it('routes /assignments/:id inside App and sets document title to Assignment', async () => {
    const assignment = makeAssignment({ assignment_id: 'a-1', seen_at: '2026-11-30T10:05:00Z' });
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0];
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments') return Response.json([assignment]);
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      return Response.json([]);
    }));

    renderWorkspace(<App />, '/assignments/a-1');
    expect(await screen.findByRole('heading', { level: 1, name: 'Math worksheet 4.2' }, { timeout: 5000 })).toBeInTheDocument();
    expect(document.title).toBe('Assignment · ParentSense');
  });
});

describe('Assignment running, paused and finished (C-03, C-04, C-13)', () => {
  it('shows server elapsed time 10:00, lock banner, LedgerBar, and plain unverified reason for ACTIVE assignment', async () => {
    const totals = makeLedgerTotals(
      { on_task: 480, unverified: 120 },
      { camera_moving: 120 },
    );
    const active = makeAssignment({
      assignment_id: 'a-run',
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      expected_minutes: 45,
      current: {
        category: 'unverified',
        reason: 'camera_moving',
        elapsed_seconds: 600,
        remaining_seconds: 2100,
        since: checkSinceIso,
      },
      ledger: totals,
    });

    mountAssignment('/assignments/a-run', (path) => {
      if (path === '/api/assignments') return Response.json([active]);
      if (path === '/api/assignments/a-run/ledger') return Response.json(makeLedgerView('a-run', totals));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/state') return Response.json(makeDesk());
      return Response.json({});
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Math worksheet 4.2' })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Assignment running · checks on · settings locked');
    expect(screen.getByText('10:00')).toBeInTheDocument();
    expect(screen.getByText('of 45:00')).toBeInTheDocument();
    expect(screen.getByText('35 min left')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '8 min on task, 2 min unverified' })).toBeInTheDocument();
    expect(screen.getByText('Camera was turning')).toBeInTheDocument();
    expect(screen.getByText(`Since ${formatTime(checkSinceIso)}`)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'What my guardian sees' })).toHaveAttribute('href', '/guardian-view');
  });

  it('POSTs /pause, switches to paused view with paused time, and POSTs /resume', async () => {
    const runningTotals = makeLedgerTotals({ on_task: 600 });
    const pausedTotals = makeLedgerTotals({ on_task: 600, paused: 252 });
    const running = makeAssignment({
      assignment_id: 'a-pause',
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      expected_minutes: 45,
      current: {
        category: 'on_task',
        reason: null,
        elapsed_seconds: 600,
        remaining_seconds: 2100,
        since: checkSinceIso,
      },
      ledger: runningTotals,
    });
    const paused = makeAssignment({
      assignment_id: 'a-pause',
      state: 'PAUSED',
      seen_at: '2026-11-30T10:05:00Z',
      expected_minutes: 45,
      current: {
        category: 'paused',
        reason: null,
        elapsed_seconds: 600,
        remaining_seconds: 2100,
        since: pausedAtIso,
      },
      ledger: pausedTotals,
    });

    let current = running;
    let currentTotals = runningTotals;
    const { fetchMock } = mountAssignment('/assignments/a-pause', (path, init) => {
      if (path === '/api/assignments') return Response.json([current]);
      if (path === '/api/assignments/a-pause/ledger') return Response.json(makeLedgerView('a-pause', currentTotals));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments/a-pause/pause' && init?.method === 'POST') {
        current = paused;
        currentTotals = pausedTotals;
        return Response.json(paused);
      }
      if (path === '/api/assignments/a-pause/resume' && init?.method === 'POST') {
        current = running;
        currentTotals = runningTotals;
        return Response.json(running);
      }
      return Response.json({});
    });

    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Pause sharing' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/assignments/a-pause/pause',
        expect.objectContaining({ method: 'POST' }),
      );
    });

    expect(await screen.findByText('Sharing paused at 17:42. Your guardian sees that you paused.')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Sharing paused · since 17:42 · your guardian sees the pause');
    expect(screen.getByText('04:12')).toBeInTheDocument();
    expect(screen.getByText('paused · 10:00 of 45:00 so far')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: 'While sharing is paused' })).toBeInTheDocument();
    expect(screen.getByText('No checks run, and nothing about you is sent.')).toBeInTheDocument();
    expect(screen.getByText('Your own posture and break reminders keep going.')).toBeInTheDocument();
    expect(screen.getByText('Your guardian sees when you paused and the paused minutes in the report.')).toBeInTheDocument();
    expect(screen.getByText('You can still hand in from here.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Resume' }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/assignments/a-pause/resume',
        expect.objectContaining({ method: 'POST' }),
      );
    });
    expect(await screen.findByRole('button', { name: 'Pause sharing' })).toBeInTheDocument();
  });

  it('POSTs /api/control with break when Take a break is clicked, and finish_break during a break', async () => {
    const active = makeAssignment({
      assignment_id: 'a-brk',
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      current: {
        category: 'on_task',
        reason: null,
        elapsed_seconds: 300,
        remaining_seconds: 2400,
        since: checkSinceIso,
      },
      ledger: makeLedgerTotals({ on_task: 300 }),
    });
    let deskState = makeDesk();

    const { fetchMock } = mountAssignment('/assignments/a-brk', (path, init) => {
      if (path === '/api/assignments') return Response.json([active]);
      if (path === '/api/assignments/a-brk/ledger') return Response.json(makeLedgerView('a-brk', makeLedgerTotals({ on_task: 300 })));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/state') return Response.json(deskState);
      if (path === '/api/control' && init?.method === 'POST') {
        const parsed = JSON.parse(String(init.body)) as { action: string };
        if (parsed.action === 'break') {
          deskState = makeDesk({ session: { ...deskState.session!, state: 'BREAK' } });
        } else if (parsed.action === 'finish_break') {
          deskState = makeDesk({ session: { ...deskState.session!, state: 'ACTIVE' } });
        }
        return Response.json(deskState);
      }
      return Response.json({});
    });

    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Take a break' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/control',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ action: 'break' }),
        }),
      );
    });

    const backButton = await screen.findByRole('button', { name: 'Back to desk' });
    await user.click(backButton);
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/control',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ action: 'finish_break' }),
        }),
      );
    });
  });

  it('opens the hand-in flow for a running homework assignment', async () => {
    const homework = makeAssignment({
      assignment_id: 'a-hw',
      kind: 'homework',
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      current: {
        category: 'on_task',
        reason: null,
        elapsed_seconds: 600,
        remaining_seconds: 2100,
        since: checkSinceIso,
      },
      ledger: makeLedgerTotals({ on_task: 600 }),
    });

    mountAssignment('/assignments/a-hw', (path) => {
      if (path === '/api/assignments') return Response.json([homework]);
      if (path === '/api/assignments/a-hw/ledger') return Response.json(makeLedgerView('a-hw', makeLedgerTotals({ on_task: 600 })));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/state') return Response.json(makeDesk());
      return Response.json({});
    });

    const handIn = await screen.findByRole('link', { name: 'Hand in' });
    expect(handIn).toHaveAttribute('href', '/assignments/a-hw/handin?new=1');
    expect(screen.queryByRole('button', { name: 'Finish' })).not.toBeInTheDocument();
  });

  it('opens Finish early confirmation modal for an early study block and POSTs /finish on confirm', async () => {
    const totals = makeLedgerTotals({ on_task: 600 });
    const studyBlock = makeAssignment({
      assignment_id: 'sb-run',
      kind: 'study_block',
      title: 'Read for 30 min',
      subject: 'Reading',
      expected_minutes: 30,
      handin_methods: [],
      handin_default: null,
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      current: {
        category: 'on_task',
        reason: null,
        elapsed_seconds: 600,
        remaining_seconds: 1200,
        since: checkSinceIso,
      },
      ledger: totals,
    });
    const finished = makeAssignment({
      ...studyBlock,
      state: 'FINISHED',
      current: null,
    });
    let current = studyBlock;

    const { fetchMock } = mountAssignment('/assignments/sb-run', (path, init) => {
      if (path === '/api/assignments') return Response.json([current]);
      if (path === '/api/assignments/sb-run/ledger') return Response.json(makeLedgerView('sb-run', totals));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments/sb-run/finish' && init?.method === 'POST') {
        current = finished;
        return Response.json(finished);
      }
      return Response.json({});
    });

    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Finish' }));

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('heading', { name: 'Finish early?' })).toBeInTheDocument();
    expect(within(dialog).getByText('10 of 30 minutes so far. Your guardian sees that you finished early.')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Keep going' })).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalledWith('/api/assignments/sb-run/finish', expect.anything());

    await user.click(within(dialog).getByRole('button', { name: 'Finish early' }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/assignments/sb-run/finish',
        expect.objectContaining({ method: 'POST' }),
      );
    });
  });

  it('finishes directly without a modal when study block goal is reached', async () => {
    const totals = makeLedgerTotals({ on_task: 1800 });
    const studyBlock = makeAssignment({
      assignment_id: 'sb-goal',
      kind: 'study_block',
      title: 'Read for 30 min',
      subject: 'Reading',
      expected_minutes: 30,
      handin_methods: [],
      handin_default: null,
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      current: {
        category: 'on_task',
        reason: null,
        elapsed_seconds: 1800,
        remaining_seconds: 0,
        since: checkSinceIso,
      },
      ledger: totals,
    });
    const finished = makeAssignment({ ...studyBlock, state: 'FINISHED', current: null });
    let current = studyBlock;

    const { fetchMock } = mountAssignment('/assignments/sb-goal', (path, init) => {
      if (path === '/api/assignments') return Response.json([current]);
      if (path === '/api/assignments/sb-goal/ledger') return Response.json(makeLedgerView('sb-goal', totals));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/state') return Response.json(makeDesk());
      if (path === '/api/assignments/sb-goal/finish' && init?.method === 'POST') {
        current = finished;
        return Response.json(finished);
      }
      return Response.json({});
    });

    const user = userEvent.setup();
    expect(await screen.findByText('Goal reached · 30 of 30 min')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Finish' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/assignments/sb-goal/finish',
        expect.objectContaining({ method: 'POST' }),
      );
    });
  });

  it('shows Finished early summary and full ledger table including unverified reasons for FINISHED study block', async () => {
    const totals = makeLedgerTotals(
      {
        on_task: 900,
        screen: 0,
        off_task: 60,
        break: 180,
        unverified: 180,
        paused: 0,
        offline: 0,
      },
      {
        no_check: 120,
        camera_moving: 60,
      },
    );
    const finished = makeAssignment({
      assignment_id: 'sb-done',
      kind: 'study_block',
      title: 'Read for 30 min',
      subject: 'Reading',
      expected_minutes: 30,
      handin_methods: [],
      handin_default: null,
      state: 'FINISHED',
      seen_at: '2026-11-30T10:05:00Z',
      current: null,
      ledger: totals,
    });

    mountAssignment('/assignments/sb-done', (path) => {
      if (path === '/api/assignments') return Response.json([finished]);
      if (path === '/api/assignments/sb-done/ledger') return Response.json(makeLedgerView('sb-done', totals));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      return Response.json({});
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Read for 30 min' })).toBeInTheDocument();
    expect(screen.getByText('Finished early, 22 of 30 minutes')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '15 min on task, 1 min off task, 3 min break, 3 min unverified' })).toBeInTheDocument();

    const table = screen.getByRole('table');
    const rows = within(table).getAllByRole('row');
    expect(rows.map(row => row.querySelector('th')?.textContent)).toEqual([
      'On task',
      'Screen (content not verified)',
      'Off task',
      'Break',
      'Unverified',
      'Paused',
      'Offline',
    ]);
    expect(rows[0]!.querySelector('td')).toHaveTextContent('15 min');
    expect(rows[1]!.querySelector('td')).toHaveTextContent('0 min');
    expect(rows[2]!.querySelector('td')).toHaveTextContent('1 min');
    expect(rows[3]!.querySelector('td')).toHaveTextContent('3 min');
    expect(rows[4]!.querySelector('td')).toHaveTextContent('3 min · 2 min No check yet, 1 min Camera was turning');
    expect(rows[5]!.querySelector('td')).toHaveTextContent('0 min');
    expect(rows[6]!.querySelector('td')).toHaveTextContent('0 min');

    expect(screen.getByText('Your guardian sees this same summary.')).toBeInTheDocument();
    expect(screen.getByText('Checks are off. The desk is yours again.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to Home' })).toHaveAttribute('href', '/home');
  });

  it('restores exact server elapsed time when reopening the page with a brand-new QueryClient', async () => {
    const totals = makeLedgerTotals({ on_task: 600 });
    const active = makeAssignment({
      assignment_id: 'a-reopen',
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      expected_minutes: 45,
      current: {
        category: 'on_task',
        reason: null,
        elapsed_seconds: 600,
        remaining_seconds: 2100,
        since: checkSinceIso,
      },
      ledger: totals,
    });
    const respond = (path: string) => {
      if (path === '/api/assignments') return Response.json([active]);
      if (path === '/api/assignments/a-reopen/ledger') return Response.json(makeLedgerView('a-reopen', totals));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/state') return Response.json(makeDesk());
      return Response.json({});
    };

    const first = mountAssignment('/assignments/a-reopen', respond);
    expect(await screen.findByText('10:00')).toBeInTheDocument();
    first.unmount();

    mountAssignment('/assignments/a-reopen', respond);
    expect(await screen.findByText('10:00')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Assignment running · checks on · settings locked');
  });

  it('uses elementary wording when age_profile is elementary', async () => {
    const totals = makeLedgerTotals({ on_task: 665 });
    const active = makeAssignment({
      assignment_id: 'sb-elem',
      kind: 'study_block',
      title: 'Read for 25 min',
      subject: 'Reading',
      expected_minutes: 25,
      handin_methods: [],
      handin_default: null,
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      current: {
        category: 'on_task',
        reason: null,
        elapsed_seconds: 665,
        remaining_seconds: 835,
        since: checkSinceIso,
      },
      ledger: totals,
    });

    mountAssignment('/assignments/sb-elem', (path) => {
      if (path === '/api/assignments') return Response.json([active]);
      if (path === '/api/assignments/sb-elem/ledger') return Response.json(makeLedgerView('sb-elem', totals));
      if (path === '/api/family-rules') {
        return Response.json(makeFamilyRulesView({
          rules: {
            ...makeFamilyRulesView().rules!,
            age_profile: 'elementary',
          },
        }));
      }
      if (path === '/api/state') return Response.json(makeDesk());
      return Response.json({});
    });

    expect(await screen.findByRole('button', { name: 'Stop for now' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'I’m done' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Take a break' })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Assignment running · Your guardian can see how it’s going');
    expect(screen.getByText('Getting up counts as a break.')).toBeInTheDocument();
    expect(screen.getByText('11:05')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pause sharing' })).not.toBeInTheDocument();
  });

  it('handles HANDIN_PENDING and CANCELLED states cleanly', async () => {
    const handinPending = makeAssignment({
      assignment_id: 'a-hp',
      state: 'HANDIN_PENDING',
      seen_at: '2026-11-30T10:05:00Z',
      ledger: makeLedgerTotals({ on_task: 900 }),
    });
    const { unmount } = mountAssignment('/assignments/a-hp', (path) => {
      if (path === '/api/assignments') return Response.json([handinPending]);
      if (path === '/api/assignments/a-hp/ledger') return Response.json(makeLedgerView('a-hp', makeLedgerTotals({ on_task: 900 })));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      return Response.json({});
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Math worksheet 4.2' })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Assignment running · hand-in in progress · settings locked');
    expect(screen.getByRole('link', { name: 'View hand-in' })).toHaveAttribute('href', '/assignments/a-hp/handin');
    expect(screen.getByRole('link', { name: 'Back to Home' })).toHaveAttribute('href', '/home');
    unmount();

    const cancelled = makeAssignment({
      assignment_id: 'a-can',
      title: 'History essay',
      state: 'CANCELLED',
      seen_at: '2026-11-30T10:05:00Z',
    });
    mountAssignment('/assignments/a-can', (path) => {
      if (path === '/api/assignments') return Response.json([cancelled]);
      if (path === '/api/assignments/a-can/ledger') return Response.json({ detail: 'Not found' }, { status: 404 });
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      return Response.json({});
    });

    expect(await screen.findByText('Your guardian cancelled History essay.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to Home' })).toHaveAttribute('href', '/home');
  });

  it('renders gate_reason on the assignment status card when present', async () => {
    const totals = makeLedgerTotals({ unverified: 45 });
    const active = makeAssignment({
      assignment_id: 'a-gate',
      state: 'ACTIVE',
      seen_at: '2026-11-30T10:05:00Z',
      expected_minutes: 45,
      current: {
        category: 'unverified',
        reason: 'chair_unavailable',
        elapsed_seconds: 45,
        remaining_seconds: 2655,
        since: checkSinceIso,
        gate_reason: 'Chair says nobody is sitting',
      },
      ledger: totals,
    });

    const first = mountAssignment('/assignments/a-gate', (path) => {
      if (path === '/api/assignments') return Response.json([active]);
      if (path === '/api/assignments/a-gate/ledger') return Response.json(makeLedgerView('a-gate', totals));
      if (path === '/api/family-rules') return Response.json(makeFamilyRulesView());
      if (path === '/api/state') return Response.json(makeDesk());
      return Response.json({});
    });

    expect(await screen.findByText('Chair says nobody is sitting')).toBeInTheDocument();
    expect(screen.getAllByText('Unverified').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Chair says nobody is sitting')).toHaveLength(1);
    expect(screen.queryByText('On a break')).not.toBeInTheDocument();
    first.unmount();

    mountAssignment('/assignments/a-gate', (path) => {
      if (path === '/api/assignments') return Response.json([active]);
      if (path === '/api/assignments/a-gate/ledger') return Response.json(makeLedgerView('a-gate', totals));
      if (path === '/api/family-rules') {
        return Response.json(makeFamilyRulesView({
          rules: {
            ...makeFamilyRulesView().rules!,
            age_profile: 'elementary',
          },
        }));
      }
      if (path === '/api/state') return Response.json(makeDesk());
      return Response.json({});
    });

    expect(await screen.findByText('Chair says nobody is sitting')).toBeInTheDocument();
  });
});
