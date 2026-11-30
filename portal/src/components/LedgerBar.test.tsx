import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { LedgerTotals } from '../client';
import { LedgerBar } from './LedgerBar';

const totals = (seconds: Record<string, number>): LedgerTotals => ({ seconds, unverified_by_reason: {} });

describe('LedgerBar', () => {
  it('draws only non-zero categories in the Console order, with an accessible label', () => {
    render(<LedgerBar totals={totals({ unverified: 60, on_task: 120, screen: 0 })} />);
    const bar = screen.getByRole('img', { name: '2 min on task, 1 min unverified' });
    const segments = bar.querySelectorAll<HTMLElement>('[data-category]');
    expect(Array.from(segments).map(el => el.dataset.category)).toEqual(['on_task', 'unverified']);
    expect(segments[0]).toHaveClass('bg-ledger-task');
    expect(segments[1]).toHaveClass('bg-ledger-unverified');
    expect(screen.getByText('On task')).toBeInTheDocument();
  });

  it('says so when nothing is recorded yet instead of drawing zeros', () => {
    render(<LedgerBar totals={null} />);
    expect(screen.getByRole('img', { name: 'No time recorded yet' })).toBeInTheDocument();
  });
});
