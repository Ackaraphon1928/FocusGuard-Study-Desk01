import { afterEach, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWorkspace } from '../../test/render';
import { EvidenceNotice } from './EvidenceNotice';

afterEach(() => vi.useRealTimers());

it('announces a new photo and posts the student’s dispute', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date('2026-12-01T12:00:00Z'));
  const fetchMock = vi.fn(async (path: string) => path === '/api/evidence'
    ? Response.json([{
      evidence_id: 'e1', assignment_id: 'a1', attempt: 1, kind: 'off_task',
      at: '2026-12-01T12:00:00Z', label: 'PHONE_IN_USE', uploaded: false, disputed: false,
    }])
    : new Response(null, { status: 204 }));
  vi.stubGlobal('fetch', fetchMock);
  const user = userEvent.setup();
  renderWorkspace(<EvidenceNotice enabled />);
  expect(await screen.findByText('Photo saved for your guardian: phone in use')).toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: "That's not right" }));
  await user.type(screen.getByLabelText('Note'), "It's a calculator");
  await user.click(screen.getByRole('button', { name: 'Send dispute' }));
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/evidence/e1/dispute', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ note: "It's a calculator" }),
  })));
});
