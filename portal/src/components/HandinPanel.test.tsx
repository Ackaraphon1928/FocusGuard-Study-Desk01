import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import type { HandinVerdict } from '../client';
import { HandinPanel } from './HandinPanel';

const verdict: HandinVerdict = {
  handin_id: 'h1', method: 'photo', completion: 'MOSTLY', confidence: 0.82,
  material: 'Worksheet', matches_subject: 'YES', evidence: 'The final problem is blank.',
  reuse_suspected: false, late: false,
};

it('shows the photo evidence strength and the model result', () => {
  render(<HandinPanel verdict={verdict} files={[{ name: 'p1.jpg', url: 'https://example.test/p1' }]} />);
  expect(screen.getByText('AI-checked photo')).toBeInTheDocument();
  expect(screen.getByText('Mostly complete (0.82)')).toBeInTheDocument();
  expect(screen.getByText('The final problem is blank.')).toBeInTheDocument();
  expect(screen.getByRole('img', { name: 'Hand-in page 1' })).toBeInTheDocument();
});

it('identifies mark as done as self-reported', () => {
  render(<HandinPanel verdict={{ ...verdict, method: 'mark_done', completion: 'SELF_REPORTED', confidence: null }} />);
  expect(screen.getByText('Self-reported')).toBeInTheDocument();
});
