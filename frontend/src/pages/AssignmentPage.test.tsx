import { describe, expect, it, vi } from 'vitest';
import { QueryClientProvider } from '@tanstack/react-query';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { AssignmentView, FamilyRulesView } from '../client';
import { App } from '../App';
import { ToastProvider } from '../components/console';
import { formatTime } from '../lib/format';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { AssignmentPage } from './AssignmentPage';

const startAfterIso = new Date(2026, 10, 30, 17, 0).toISOString();
const dueByIso = new Date(2026, 10, 30, 20, 0).toISOString();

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
    expect(screen.getByText('Hand-in arrives in a later update')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Hand in' })).toBeDisabled();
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
