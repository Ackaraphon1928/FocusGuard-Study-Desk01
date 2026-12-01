import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { CheckStatus } from '../../client';
import { CheckIndicator } from '.';

function status(overrides: Partial<CheckStatus> = {}): CheckStatus {
  return {
    check_id: null,
    state: 'idle',
    trigger: null,
    opened_at: null,
    by_guardian: false,
    last: null,
    ai_images: true,
    budget_left_today: null,
    ...overrides,
  };
}

describe('CheckIndicator', () => {
  it('shows the lasting inline notice when ai_images is false (idle or checking)', () => {
    const { rerender } = render(<CheckIndicator status={status({ ai_images: false })} />);
    expect(screen.getByRole('status')).toHaveTextContent('AI checks are off for this desk');

    rerender(<CheckIndicator status={status({ ai_images: false, state: 'checking', check_id: 'c1', trigger: 'T4' })} />);
    expect(screen.getByRole('status')).toHaveTextContent('AI checks are off for this desk');
  });

  it('returns nothing for transient check states or idle when ai_images is true, and nothing before first reply', () => {
    const { container, rerender } = render(<CheckIndicator status={undefined} />);
    expect(container).toBeEmptyDOMElement();

    rerender(<CheckIndicator status={status()} />);
    expect(container).toBeEmptyDOMElement();

    rerender(<CheckIndicator status={status({ state: 'checking', check_id: 'c1', trigger: 'T4' })} />);
    expect(container).toBeEmptyDOMElement();

    rerender(<CheckIndicator status={status({ state: 'sent_to_cloud', check_id: 'c1', trigger: 'T4' })} />);
    expect(container).toBeEmptyDOMElement();

    rerender(<CheckIndicator status={status({ state: 'checking', check_id: 'c1', trigger: 'T5', by_guardian: true })} />);
    expect(container).toBeEmptyDOMElement();
  });
});
