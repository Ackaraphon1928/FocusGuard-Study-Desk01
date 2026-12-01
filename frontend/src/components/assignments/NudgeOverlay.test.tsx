import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { NudgeOverlay } from './NudgeOverlay';

const result = vi.hoisted(() => ({ data: { message: 'Keep going!', at: '2026-12-01T10:00:00Z' } }));
vi.mock('@tanstack/react-query', async (original) => ({
  ...await original<typeof import('@tanstack/react-query')>(), useQuery: () => result,
}));

describe('NudgeOverlay', () => {
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date('2026-12-01T10:00:00Z')); });
  afterEach(() => vi.useRealTimers());

  it('shows a recent message for ten seconds', () => {
    render(<NudgeOverlay />);
    act(() => { vi.advanceTimersByTime(1); });
    expect(screen.getByText('From your guardian')).toBeInTheDocument();
    expect(screen.getByText('Keep going!')).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(10_000); });
    expect(screen.queryByText('Keep going!')).not.toBeInTheDocument();
  });

  it('does not replay an old message after a refresh', () => {
    vi.setSystemTime(new Date('2026-12-01T10:01:00Z'));
    render(<NudgeOverlay />);
    act(() => { vi.advanceTimersByTime(1); });
    expect(screen.queryByText('Keep going!')).not.toBeInTheDocument();
  });
});
