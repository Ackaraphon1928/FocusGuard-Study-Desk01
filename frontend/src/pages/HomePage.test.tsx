import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import type { AssignmentView } from '../client';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { HomePage } from './HomePage';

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
    state: 'SCHEDULED',
    seen_at: null,
    redo_count: 0,
    current: null,
    ledger: null,
    ...overrides,
  };
}

function mockHomeFetch(options: {
  desk?: ReturnType<typeof makeDesk>;
  assignments?: AssignmentView[] | 'disabled';
} = {}) {
  const desk = options.desk ?? makeDesk({ session: null });
  const assignments = options.assignments ?? [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input).split('?')[0];
    if (path === '/api/state') return Response.json(desk);
    if (path === '/api/assignments') {
      if (assignments === 'disabled') {
        return Response.json({ detail: 'Not found' }, { status: 404 });
      }
      return Response.json(assignments);
    }
    return Response.json({});
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('Home', () => {
  it('shows the no-assignments empty state and no invented assignments', async () => {
    mockHomeFetch({ desk: makeDesk({ session: null }), assignments: [] });
    renderWorkspace(<HomePage />);
    expect(screen.getByRole('heading', { level: 1, name: 'Hi. This time is yours.' })).toBeInTheDocument();
    expect(await screen.findByText('No assignments right now. This time is yours.')).toBeInTheDocument();
    expect(screen.getByText('Assignments appear here once your desk is paired with a guardian.')).toBeInTheDocument();
    expect(await screen.findByText('Not studying right now')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /My desk/ })).toHaveAttribute('href', '/desk');
    expect(screen.getByRole('link', { name: /My history/ })).toHaveAttribute('href', '/history');
    expect(screen.getByRole('link', { name: /What my guardian sees/ })).toHaveAttribute('href', '/guardian-view');
  });

  it('says what the session is doing and opens My desk instead of offering Start', async () => {
    mockHomeFetch({ desk: makeDesk(), assignments: [] });
    renderWorkspace(<HomePage />);
    expect(await screen.findByText('Studying · 0:00:03')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open My desk' })).toHaveAttribute('href', '/desk');
    expect(screen.queryByRole('button', { name: 'Start' })).not.toBeInTheDocument();
  });

  it('lists scheduled assignments under Up next ordered by earliest due_by first', async () => {
    const later = makeAssignment({
      assignment_id: 'a-late',
      title: 'Science notes ch. 3',
      subject: 'Science',
      due_by: '2026-11-30T18:00:00Z',
    });
    const earlier = makeAssignment({
      assignment_id: 'a-early',
      title: 'Math worksheet 4.2',
      subject: 'Math',
      due_by: '2026-11-30T15:00:00Z',
    });
    mockHomeFetch({
      desk: makeDesk({ session: null }),
      assignments: [later, earlier],
    });

    renderWorkspace(<HomePage />);
    expect(await screen.findByText('Math worksheet 4.2')).toBeInTheDocument();
    expect(screen.getByText('Science notes ch. 3')).toBeInTheDocument();
    expect(screen.queryByText('No assignments right now. This time is yours.')).not.toBeInTheDocument();

    const upNext = screen.getByRole('region', { name: 'Up next' });
    const links = within(upNext).getAllByRole('link');
    expect(links.map(link => link.getAttribute('href'))).toEqual([
      '/assignments/a-early',
      '/assignments/a-late',
    ]);
    expect(links[0]).toHaveTextContent('Math worksheet 4.2');
    expect(links[1]).toHaveTextContent('Science notes ch. 3');
  });

  it('shows self-time Home without error toasts when /api/assignments returns 404', async () => {
    const fetchMock = mockHomeFetch({
      desk: makeDesk({ session: null }),
      assignments: 'disabled',
    });

    renderWorkspace(<HomePage />);
    expect(await screen.findByText('Not studying right now')).toBeInTheDocument();
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith('/api/assignments', expect.anything());
    });
    expect(screen.getByText('No assignments right now. This time is yours.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('prominently links to an ACTIVE assignment above Up next', async () => {
    const running = makeAssignment({
      assignment_id: 'a-run',
      title: 'Math worksheet 4.2',
      state: 'ACTIVE',
      expected_minutes: 45,
      current: {
        category: 'on_task',
        reason: null,
        elapsed_seconds: 600,
        remaining_seconds: 2100,
        since: '2026-11-30T10:10:00Z',
      },
    });
    mockHomeFetch({
      desk: makeDesk(),
      assignments: [running],
    });

    renderWorkspace(<HomePage />);
    expect(await screen.findByText('Math worksheet 4.2')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: 'Hi.' })).toBeInTheDocument();
    expect(screen.queryByText(/This time is yours/)).not.toBeInTheDocument();
    expect(screen.getByText('Nothing else is scheduled.')).toBeInTheDocument();
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.getByText(/10:00 of 45:00/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open assignment' })).toHaveAttribute('href', '/assignments/a-run');
  });

  it('prominently links to a PAUSED assignment', async () => {
    const paused = makeAssignment({
      assignment_id: 'a-paused',
      title: 'Read chapter 4',
      kind: 'study_block',
      state: 'PAUSED',
      expected_minutes: 30,
      current: {
        category: 'paused',
        reason: null,
        elapsed_seconds: 900,
        remaining_seconds: 900,
        since: '2026-11-30T10:15:00Z',
      },
    });
    mockHomeFetch({
      desk: makeDesk(),
      assignments: [paused],
    });

    renderWorkspace(<HomePage />);
    expect(await screen.findByText('Read chapter 4')).toBeInTheDocument();
    expect(screen.getByText('Paused')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open assignment' })).toHaveAttribute('href', '/assignments/a-paused');
  });
});
