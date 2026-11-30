import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { renderWithProviders } from '../test/render';
import { EvidenceStrip } from './EvidenceStrip';

it('shows the dispute with the photo in the evidence list', () => {
  renderWithProviders(<EvidenceStrip timezone="Asia/Bangkok" photos={[{
    evidence_id: 'e1', assignment_id: 'a1', attempt: 1, at: '2026-12-01T11:09:00Z', kind: 'off_task',
    label: 'PHONE_IN_USE', disputed: true, dispute_note: "it's a calculator", url: 'https://example.test/e1',
  }]} />);
  expect(screen.getByText("Disputed: it's a calculator")).toBeInTheDocument();
});
