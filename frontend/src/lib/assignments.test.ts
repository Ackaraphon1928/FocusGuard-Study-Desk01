import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, screen, waitFor } from '@testing-library/react';
import { createElement, type ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import type { AssignmentView, LiveStatus, UnverifiedReason } from '../client';
import { ToastProvider } from '../components/console';
import { ApiError } from './api';
import {
  assignmentErrorMessage,
  elapsedSecondsFromTotals,
  formatTimer,
  handinMethodLabel,
  kindLabel,
  ledgerAriaLabel,
  normalizeLedgerSeconds,
  reasonText,
  remainingText,
  upcomingSorted,
} from './assignments';
import {
  useAssignmentAction,
  useAssignments,
  useFamilyRules,
  useGuardianView,
  useLedger,
  usePairing,
  useSetPinMutation,
} from './queries';
import { dismissToast } from './toast';

function makeAssignment(overrides: Partial<AssignmentView> = {}): AssignmentView {
  return {
    assignment_id: 'asg-1',
    household_id: 'hh-1',
    student_id: 'stu-1',
    thing_id: 'desk-1',
    created_by: 'parent-1',
    kind: 'homework',
    title: 'Math worksheet',
    subject: 'Math',
    work_type: 'paper',
    expected_minutes: 30,
    start_after: '2026-11-30T14:00:00Z',
    due_by: '2026-11-30T17:00:00Z',
    allow_late: true,
    handin_methods: ['photo', 'mark_done'],
    handin_default: 'photo',
    state: 'SCHEDULED',
    seen_at: null,
    redo_count: 0,
    current: null,
    ledger: null,
    ...overrides,
  };
}

function makeWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(
      QueryClientProvider,
      { client: queryClient },
      createElement(ToastProvider, null, children),
    );
  };
}

describe('assignment helpers', () => {
  it('maps every UnverifiedReason to plain wording and empty string for nullish', () => {
    const expected: Record<UnverifiedReason, string> = {
      no_check: 'No check yet',
      camera_moving: 'Camera was turning',
      camera_dark: "Camera couldn't see",
      no_person_seen: 'Nobody in view',
      model_unknown: 'Posture unclear',
      sensors_stale: 'Camera not reporting',
      lock_violation: 'A setting change was blocked',
      unclear: "Couldn't tell",
      budget_exhausted: 'Daily AI checks used up',
      ai_unavailable: 'AI check unavailable',
      chair_unavailable: 'Chair says nobody is sitting',
    };

    for (const [reason, text] of Object.entries(expected)) {
      expect(reasonText(reason as UnverifiedReason)).toBe(text);
    }
    expect(reasonText(null)).toBe('');
    expect(reasonText(undefined)).toBe('');
  });

  it('orders upcoming assignments by due_by ascending and drops terminal states', () => {
    const items = [
      makeAssignment({ assignment_id: 'done', state: 'ACCEPTED', due_by: '2026-11-30T12:00:00Z' }),
      makeAssignment({ assignment_id: 'fin', state: 'FINISHED', due_by: '2026-11-30T12:30:00Z' }),
      makeAssignment({ assignment_id: 'can', state: 'CANCELLED', due_by: '2026-11-30T12:45:00Z' }),
      makeAssignment({ assignment_id: 'late', state: 'SCHEDULED', due_by: '2026-11-30T18:00:00Z' }),
      makeAssignment({ assignment_id: 'tie-b', state: 'SCHEDULED', due_by: '2026-11-30T15:00:00Z', start_after: '2026-11-30T14:00:00Z' }),
      makeAssignment({ assignment_id: 'tie-a', state: 'OVERDUE', due_by: '2026-11-30T15:00:00Z', start_after: '2026-11-30T13:00:00Z' }),
      makeAssignment({ assignment_id: 'soon', state: 'ACTIVE', due_by: '2026-11-30T14:30:00Z' }),
    ];

    const sorted = upcomingSorted(items, new Date('2026-11-30T16:00:00Z'));
    expect(sorted.map(a => a.assignment_id)).toEqual(['soon', 'tie-a', 'tie-b', 'late']);
  });

  it('formats timers under and above one hour', () => {
    expect(formatTimer(600)).toBe('10:00');
    expect(formatTimer(5)).toBe('00:05');
    expect(formatTimer(0)).toBe('00:00');
    expect(formatTimer(-25)).toBe('00:00');
    expect(formatTimer(null)).toBe('00:00');
    expect(formatTimer(undefined)).toBe('00:00');
    expect(formatTimer(3600)).toBe('1:00:00');
    expect(formatTimer(3665)).toBe('1:01:05');
  });

  it('formats remaining text from live status', () => {
    const live = (remaining_seconds: number | null): LiveStatus => ({
      category: 'on_task',
      elapsed_seconds: 120,
      reason: null,
      remaining_seconds,
      since: '2026-11-30T14:00:00Z',
    });

    expect(remainingText(null)).toBe('');
    expect(remainingText(undefined)).toBe('');
    expect(remainingText(live(null))).toBe('');
    expect(remainingText(live(0))).toBe('Goal reached');
    expect(remainingText(live(-10))).toBe('Goal reached');
    expect(remainingText(live(45))).toBe('< 1 min left');
    expect(remainingText(live(60))).toBe('1 min left');
    expect(remainingText(live(61))).toBe('2 min left');
    expect(remainingText(live(3600))).toBe('1 h left');
    expect(remainingText(live(5400))).toBe('1 h 30 min left');
  });

  it('normalizes ledger totals, computes elapsed seconds, and builds aria labels', () => {
    expect(normalizeLedgerSeconds({ seconds: { on_task: 120, unverified: 60 }, unverified_by_reason: {} })).toEqual({
      on_task: 120,
      screen: 0,
      off_task: 0,
      break: 0,
      unverified: 60,
      paused: 0,
      offline: 0,
    });
    expect(elapsedSecondsFromTotals({
      seconds: { on_task: 120, screen: 30, off_task: 10, break: 20, unverified: 40, paused: 300, offline: 600 },
      unverified_by_reason: {},
    })).toBe(220);
    expect(ledgerAriaLabel({ on_task: 120, unverified: 60 })).toBe('2 min on task, 1 min unverified');
    expect(ledgerAriaLabel({ on_task: 30 })).toBe('< 1 min on task');
    expect(ledgerAriaLabel(null)).toBe('No time recorded yet');
  });

  it('formats labels and API error messages', () => {
    expect(kindLabel('study_block')).toBe('Study block');
    expect(kindLabel('homework')).toBe('Homework');
    expect(handinMethodLabel('photo')).toBe('photo');
    expect(handinMethodLabel('file')).toBe('file');
    expect(handinMethodLabel('mark_done')).toBe('mark as done');
    expect(assignmentErrorMessage(new ApiError('conflict', 409))).toBe('Another assignment is already running.');
    expect(assignmentErrorMessage(new ApiError('locked', 423))).toBe('Locked during an assignment.');
    expect(assignmentErrorMessage(new ApiError('rate limited', 429))).toBe('Too many tries. Wait 10 minutes.');
    expect(assignmentErrorMessage(new Error('Desk unreachable'))).toBe('Desk unreachable');
  });
});

describe('useAssignments and useAssignmentAction', () => {
  it('treats a 404 as ParentSense disabled without error state or toast', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'Not found' }, { status: 404 })));

    const { result } = renderHook(
      () => useAssignments(),
      { wrapper: makeWrapper() },
    );

    await waitFor(() => expect(result.current.disabled).toBe(true));
    expect(result.current.items).toEqual([]);
    expect(result.current.active).toBeNull();
    expect(result.current.locked).toBe(false);
    expect(result.current.isError).toBe(false);
    expect(result.current.error).toBeNull();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('returns an ACTIVE item in active and locking, sets locked, and excludes it from upcoming', async () => {
    const activeItem = makeAssignment({ assignment_id: 'a-active', state: 'ACTIVE', due_by: '2026-11-30T15:00:00Z' });
    const nextItem = makeAssignment({ assignment_id: 'a-next', state: 'SCHEDULED', due_by: '2026-11-30T16:00:00Z' });
    const doneItem = makeAssignment({ assignment_id: 'a-done', state: 'FINISHED', due_by: '2026-11-30T14:00:00Z' });
    vi.stubGlobal('fetch', vi.fn(async () => Response.json([nextItem, doneItem, activeItem])));

    const { result } = renderHook(() => useAssignments(), { wrapper: makeWrapper() });

    await waitFor(() => expect(result.current.items).toHaveLength(3));
    expect(result.current.disabled).toBe(false);
    expect(result.current.active?.assignment_id).toBe('a-active');
    expect(result.current.locking?.assignment_id).toBe('a-active');
    expect(result.current.locked).toBe(true);
    expect(result.current.upcoming.map(a => a.assignment_id)).toEqual(['a-next']);
  });

  it('shows calm toasts on 409 and 423 from useAssignmentAction("start") without Retry', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'Already active' }, { status: 409 })));
    const { result } = renderHook(() => useAssignmentAction('start'), { wrapper: makeWrapper() });

    await act(async () => { result.current.mutate('asg-1'); });
    const conflictToast = await screen.findByRole('alert');
    expect(conflictToast).toHaveTextContent('Another assignment is already running.');
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();

    act(() => dismissToast());
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());

    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'Locked' }, { status: 423 })));
    await act(async () => { result.current.mutate('asg-1'); });
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Locked during an assignment.'));
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
  });

  it('offers Retry on transient server errors from useAssignmentAction("start")', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'Desk busy' }, { status: 500 })));
    const { result } = renderHook(() => useAssignmentAction('start'), { wrapper: makeWrapper() });

    await act(async () => { result.current.mutate('asg-1'); });
    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Desk busy');
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });

  it('updates cached assignments on useAssignmentAction("start") success and stays quiet on seen error', async () => {
    const initial = makeAssignment({ assignment_id: 'asg-1', state: 'SCHEDULED' });
    const started = makeAssignment({ assignment_id: 'asg-1', state: 'ACTIVE' });
    let current = initial;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/api/assignments') return Response.json([current]);
      if (path === '/api/assignments/asg-1/start') {
        current = started;
        return Response.json(started);
      }
      if (path === '/api/assignments/asg-1/seen') {
        return Response.json({ detail: 'Failed' }, { status: 500 });
      }
      return Response.json({});
    }));

    const { result } = renderHook(
      () => ({
        assignments: useAssignments(),
        start: useAssignmentAction('start'),
        seen: useAssignmentAction('seen'),
      }),
      { wrapper: makeWrapper() },
    );

    await waitFor(() => expect(result.current.assignments.items).toHaveLength(1));
    expect(result.current.assignments.active).toBeNull();

    await act(async () => { await result.current.start.mutateAsync('asg-1'); });
    await waitFor(() => expect(result.current.assignments.active?.state).toBe('ACTIVE'));

    await act(async () => { result.current.seen.mutate('asg-1'); });
    await waitFor(() => expect(result.current.seen.isError).toBe(true));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('handles 404 disabled state for family rules, guardian view, pairing, and supports ledger + setPin', async () => {
    let pairingCalls = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/api/family-rules' || path === '/api/guardian-view') {
        return Response.json({ detail: 'Not found' }, { status: 404 });
      }
      if (path === '/api/pairing') {
        pairingCalls += 1;
        return Response.json({
          paired: false,
          code: '123456',
          expires_at: null,
          household_name: null,
          student_name: null,
          pin_set: pairingCalls > 1,
        });
      }
      if (path === '/api/admin/pin') {
        return new Response(null, { status: 204 });
      }
      if (path === '/api/assignments/asg-1/ledger') {
        return Response.json({
          assignment_id: 'asg-1',
          attempt: 1,
          provisional_seconds: 0,
          runs: [],
          totals: { seconds: { on_task: 120 }, unverified_by_reason: {} },
        });
      }
      return Response.json({ detail: 'Unexpected' }, { status: 404 });
    }));

    const { result } = renderHook(
      () => ({
        rules: useFamilyRules(),
        guardian: useGuardianView(),
        pairing: usePairing(),
        ledger: useLedger('asg-1'),
        setPin: useSetPinMutation(),
      }),
      { wrapper: makeWrapper() },
    );

    await waitFor(() => {
      expect(result.current.rules.disabled).toBe(true);
      expect(result.current.guardian.disabled).toBe(true);
      expect(result.current.pairing.data?.pin_set).toBe(false);
      expect(result.current.ledger.data?.totals.seconds.on_task).toBe(120);
    });
    expect(result.current.rules.isError).toBe(false);
    expect(result.current.guardian.isError).toBe(false);

    await act(async () => {
      await result.current.setPin.mutateAsync({ body: { pin: '123456' } });
    });
    await waitFor(() => expect(result.current.pairing.data?.pin_set).toBe(true));
  });
});
