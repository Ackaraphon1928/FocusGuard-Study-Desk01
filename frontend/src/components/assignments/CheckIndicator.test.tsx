import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { CheckStatus } from '../../client';
import { CheckIndicator } from '.';

function status(overrides: Partial<CheckStatus> = {}): CheckStatus {
  return {
    check_id: null, state: 'idle', trigger: null, opened_at: null, by_guardian: false, last: null,
    ai_images: true, budget_left_today: null, ...overrides,
  };
}

describe('CheckIndicator', () => {
  it('says Checking… while a check is open', () => {
    render(<CheckIndicator status={status({ state: 'checking', check_id: 'c1', trigger: 'T4' })} />);
    expect(screen.getByText('Checking…')).toBeInTheDocument();
  });

  it('says Sent to cloud AI once the crop is on its way', () => {
    render(<CheckIndicator status={status({ state: 'sent_to_cloud', check_id: 'c1', trigger: 'T4' })} />);
    expect(screen.getByText('Sent to cloud AI')).toBeInTheDocument();
    expect(screen.queryByText('Checking…')).not.toBeInTheDocument();
  });

  it('says so when a guardian peeks', () => {
    render(<CheckIndicator status={status({ state: 'checking', check_id: 'c1', trigger: 'T5', by_guardian: true })} />);
    expect(screen.getByText('Your guardian asked for a look')).toBeInTheDocument();
  });

  it('shows nothing while idle with AI checks on, and nothing before the first reply', () => {
    const { container, rerender } = render(<CheckIndicator status={status()} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<CheckIndicator status={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('says AI checks are off for this desk when ai_images is off', () => {
    render(<CheckIndicator status={status({ ai_images: false })} />);
    expect(screen.getByText('AI checks are off for this desk')).toBeInTheDocument();
  });
});
