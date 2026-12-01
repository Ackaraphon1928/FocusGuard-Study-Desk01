import { StrictMode } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import type { AssignmentView, HandinView } from '../client';
import { renderWorkspace } from '../test/render';
import { HandinCapturePage } from './HandinCapturePage';
import { HandinPage } from './HandinPage';

const assignment: AssignmentView = {
  assignment_id: 'a1', household_id: 'home', thing_id: 'desk', student_id: 'student', created_by: 'guardian',
  title: 'Math worksheet', subject: 'Math', kind: 'homework', work_type: 'paper',
  start_after: '2026-12-01T09:00:00Z', due_by: '2026-12-01T12:00:00Z', expected_minutes: 30,
  handin_methods: ['photo', 'mark_done'], handin_default: 'photo', allow_late: false,
  state: 'ACTIVE', seen_at: null, redo_count: 0, current: null, ledger: null,
};

const view: HandinView = {
  handin_id: 'draft', assignment_id: 'a1', method: 'photo', pages: 0,
  status: 'capturing', verdict: null, error: null,
};

afterEach(() => vi.useRealTimers());

function mount(route: string, handin = view, preview: () => Response = () => new Response(null, { status: 404 })) {
  const fetchMock = vi.fn(async (input: string) => {
    if (input === '/api/handin/preview') return preview();
    if (input === '/api/assignments') return Response.json([assignment]);
    if (input === '/api/handin/draft') return Response.json(handin);
    if (input === '/api/handin/draft/capture') {
      return Response.json({ detail: 'Keep faces out of the camera view.' }, { status: 422 });
    }
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetchMock);
  const rendered = renderWorkspace(<Routes>
    <Route path="/assignments/:id/handin" element={<HandinPage />} />
    <Route path="/assignments/:id/handin/capture" element={<HandinCapturePage />} />
  </Routes>, route);
  return { ...rendered, fetchMock };
}

const previews = (fetchMock: ReturnType<typeof mount>['fetchMock']) => fetchMock.mock.calls
  .filter(([input]) => input === '/api/handin/preview').length;

it('preselects the allowed default photo method', async () => {
  mount('/assignments/a1/handin');
  expect(await screen.findByRole('radio', { name: /Photo at the desk/ })).toBeChecked();
  expect(screen.getByRole('radio', { name: /Mark as done/ })).not.toBeChecked();
});

it('shows a page rejection as a warning toast', async () => {
  const user = userEvent.setup();
  mount('/assignments/a1/handin/capture?draft=draft');
  await user.click(await screen.findByRole('button', { name: 'Capture' }));
  expect(await screen.findByText('Keep faces out of the camera view.')).toBeInTheDocument();
});

it('keeps polling the live preview after a face blocks it, and shows the frame hint', async () => {
  let call = 0;
  const { fetchMock } = mount('/assignments/a1/handin/capture?draft=draft', view, () => {
    call += 1;
    return call === 2
      ? Response.json({ detail: 'Keep faces out of the camera view.' }, { status: 422 })
      : new Response(new Blob(['jpeg'], { type: 'image/jpeg' }));
  });
  expect(await screen.findByAltText('Live preview of the desk area')).toBeInTheDocument();
  expect(await screen.findByText(/Move the page into the frame/)).toBeInTheDocument();
  expect(screen.queryByAltText('Live preview of the desk area')).not.toBeInTheDocument();
  // The preview comes back by itself once the face has gone.
  expect(await screen.findByAltText('Live preview of the desk area')).toBeInTheDocument();
  expect(previews(fetchMock)).toBeGreaterThanOrEqual(3);
});

it('stops polling the preview when capture is gone', async () => {
  const { fetchMock } = mount('/assignments/a1/handin/capture?draft=draft');
  await screen.findByText(/Waiting for the camera preview/);
  await new Promise(resolve => setTimeout(resolve, 1300));
  expect(previews(fetchMock)).toBe(1);
});

it('offers retry and the allowed self-report fallback', async () => {
  mount('/assignments/a1/handin?draft=draft', { ...view, status: 'failed', error: "Couldn't upload. Retrying." });
  expect(await screen.findByText("Couldn't upload. Retrying.")).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Retry now' })).toBeEnabled();
  expect(screen.getByRole('button', { name: 'Mark as done instead' })).toBeEnabled();
});

it('shows the redo deadline in Bangkok time and the guardian note', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date('2026-12-01T10:00:00Z'));
  mount('/assignments/a1/handin?draft=draft', {
    ...view, status: 'done', decision: { action: 'REDO', due_by: '2026-12-01T12:00:00Z', note: 'Show the working for Q5' },
  });
  expect(await screen.findByText('Redo by 19:00: Show the working for Q5')).toBeInTheDocument();
});

it('creates and revokes live preview blob URLs inside the same effect under StrictMode', async () => {
  let seq = 0;
  const created: string[] = [];
  const revoked = new Set<string>();
  vi.spyOn(URL, 'createObjectURL').mockImplementation(() => {
    const url = `blob:test-${++seq}`;
    created.push(url);
    return url;
  });
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation((url: string) => {
    revoked.add(url);
  });

  const fetchMock = vi.fn(async (input: string) => {
    if (input === '/api/handin/preview') return new Response(new Blob(['jpeg'], { type: 'image/jpeg' }));
    if (input === '/api/assignments') return Response.json([assignment]);
    if (input === '/api/handin/draft') return Response.json(view);
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetchMock);

  const { unmount } = renderWorkspace(
    <StrictMode>
      <Routes>
        <Route path="/assignments/:id/handin/capture" element={<HandinCapturePage />} />
      </Routes>
    </StrictMode>,
    '/assignments/a1/handin/capture?draft=draft',
  );

  const img = await screen.findByAltText('Live preview of the desk area');
  const activeSrc = img.getAttribute('src');
  expect(activeSrc).toMatch(/^blob:test-/);
  expect(revoked.has(activeSrc!)).toBe(false);

  unmount();
  await waitFor(() => {
    for (const url of created) expect(revoked.has(url)).toBe(true);
  });
});
