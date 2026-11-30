import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { AssignmentView, LedgerTotals } from '../../client';
import { AssignmentCard, LedgerBar, LockBanner, StateChip } from '.';

function makeAssignment(overrides: Partial<AssignmentView> = {}): AssignmentView {
  return {
    assignment_id: 'asg-1',
    household_id: 'hh-1',
    student_id: 'stu-1',
    thing_id: 'desk-1',
    created_by: 'parent-1',
    kind: 'homework',
    title: 'Fractions worksheet',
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

describe('LedgerBar', () => {
  it('renders only non-zero segments in canonical order with an accessible label', () => {
    render(
      <LedgerBar
        totals={{ on_task: 120, unverified: 60, screen: 0, off_task: 0, break: 0, paused: 0, offline: 0 }}
      />,
    );

    const bar = screen.getByRole('img', { name: '2 min on task, 1 min unverified' });
    const segments = bar.querySelectorAll<HTMLElement>('[data-category]');
    expect(segments).toHaveLength(2);
    expect(Array.from(segments).map(el => el.dataset.category)).toEqual(['on_task', 'unverified']);
    expect(segments[0]).toHaveClass('bg-ledger-task');
    expect(segments[1]).toHaveClass('bg-ledger-unverified');
    expect(screen.getByText('2 min')).toBeInTheDocument();
    expect(screen.getByText('1 min')).toBeInTheDocument();
  });

  it('accepts LedgerTotals objects and renders the same segments and label', () => {
    const totals: LedgerTotals = {
      seconds: { on_task: 120, unverified: 60 },
      unverified_by_reason: { no_check: 60 },
    };
    render(<LedgerBar totals={totals} size="lg" />);

    const bar = screen.getByRole('img', { name: '2 min on task, 1 min unverified' });
    const segments = bar.querySelectorAll<HTMLElement>('[data-category]');
    expect(segments).toHaveLength(2);
    expect(Array.from(segments).map(el => el.dataset.category)).toEqual(['on_task', 'unverified']);
  });

  it('renders empty track without segments or legend when totals are zero or null', () => {
    const { rerender } = render(<LedgerBar totals={{ on_task: 0, unverified: 0 }} />);
    const bar = screen.getByRole('img', { name: 'No time recorded yet' });
    expect(bar.querySelectorAll('[data-category]')).toHaveLength(0);
    expect(screen.queryByRole('list')).not.toBeInTheDocument();

    rerender(<LedgerBar totals={null} />);
    expect(screen.getByRole('img', { name: 'No time recorded yet' }).querySelectorAll('[data-category]')).toHaveLength(0);
  });

  it('hides the legend when showLegend is false', () => {
    render(<LedgerBar totals={{ on_task: 120 }} showLegend={false} />);
    expect(screen.getByRole('img', { name: '2 min on task' })).toBeInTheDocument();
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
  });
});

describe('StateChip, LockBanner, and AssignmentCard', () => {
  it('renders StateChip labels for assignment states', () => {
    const { rerender } = render(<StateChip state="ACTIVE" />);
    expect(screen.getByText('Running')).toBeInTheDocument();
    rerender(<StateChip state="HANDIN_PENDING" />);
    expect(screen.getByText('Handing in')).toBeInTheDocument();
    rerender(<StateChip state="OVERDUE" />);
    expect(screen.getByText('Overdue')).toBeInTheDocument();
  });

  it('renders LockBanner running and paused wording with optional action', () => {
    const { rerender } = render(<LockBanner action={<a href="/assignments/asg-1">Open</a>} />);
    expect(screen.getByRole('status')).toHaveTextContent('Assignment running · checks on · settings locked');
    expect(screen.getByRole('link', { name: 'Open' })).toBeInTheDocument();

    rerender(<LockBanner paused />);
    expect(screen.getByRole('status')).toHaveTextContent('Sharing paused · settings locked');
  });

  it('renders AssignmentCard with New/Redo badges, metadata, and link', () => {
    render(
      <MemoryRouter>
        <AssignmentCard assignment={makeAssignment({ redo_count: 1 })} />
      </MemoryRouter>,
    );
    const link = screen.getByRole('link', { name: /Fractions worksheet/ });
    expect(link).toHaveAttribute('href', '/assignments/asg-1');
    expect(screen.getByText('New')).toBeInTheDocument();
    expect(screen.getByText('Redo')).toBeInTheDocument();
    expect(screen.getByText('Scheduled')).toBeInTheDocument();
    expect(screen.getByText(/Homework · Math · Due .* · 30 min · photo or mark as done/)).toBeInTheDocument();
  });
});
