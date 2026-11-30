import { expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWorkspace } from '../../test/render';
import { EvidenceNotice } from './EvidenceNotice';

const photo = {
  evidence_id: 'e1', assignment_id: 'a1', attempt: 1, kind: 'off_task',
  at: '2026-12-01T12:00:00Z', label: 'PHONE_IN_USE', uploaded: false, disputed: false, notice_seconds_left: 8,
};

it('shows the notice from the desk’s remaining time, whatever this browser’s clock says', async () => {
  // The photo's own timestamp can be any distance from this browser's clock; only the desk's remaining time counts.
  vi.stubGlobal('fetch', vi.fn(async () => Response.json([photo])));
  const { unmount } = renderWorkspace(<EvidenceNotice enabled />);
  expect(await screen.findByText('Photo saved for your guardian: phone in use')).toBeInTheDocument();
  unmount();
  vi.stubGlobal('fetch', vi.fn(async () => Response.json([{ ...photo, notice_seconds_left: 0 }])));
  renderWorkspace(<EvidenceNotice enabled />);
  await waitFor(() => expect(screen.queryByText(/Photo saved for your guardian/)).not.toBeInTheDocument());
});

it('announces a new photo and posts the student’s dispute', async () => {
  const fetchMock = vi.fn(async (path: string) => path === '/api/evidence'
    ? Response.json([photo])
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
