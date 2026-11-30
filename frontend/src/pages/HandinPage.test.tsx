import { afterEach, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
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

function mount(route: string, handin = view) {
  const fetchMock = vi.fn(async (input: string) => {
    if (input === '/api/assignments') return Response.json([assignment]);
    if (input === '/api/handin/draft') return Response.json(handin);
    if (input === '/api/handin/draft/capture') {
      return Response.json({ detail: 'Keep faces out of the camera view.' }, { status: 422 });
    }
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetchMock);
  return renderWorkspace(<Routes>
    <Route path="/assignments/:id/handin" element={<HandinPage />} />
    <Route path="/assignments/:id/handin/capture" element={<HandinCapturePage />} />
  </Routes>, route);
}

it('preselects the allowed default photo method', async () => {
  mount('/assignments/a1/handin');
  expect(await screen.findByRole('radio', { name: /Photo at the desk/ })).toBeChecked();
  expect(screen.getByRole('radio', { name: /Mark as done/ })).not.toBeChecked();
});

it('shows a page rejection inline', async () => {
  const user = userEvent.setup();
  mount('/assignments/a1/handin/capture?draft=draft');
  await user.click(await screen.findByRole('button', { name: 'Capture' }));
  expect(await screen.findByText('Keep faces out of the camera view.')).toBeInTheDocument();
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
