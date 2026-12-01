import { describe, expect, it } from 'vitest';
import { fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';
import { HouseholdGate } from '../components/HouseholdGate';
import { assignment, ME, STUDENTS } from '../test/fixtures';
import { fixNow } from '../test/clock';
import { mockApi, renderWithProviders, type Routes as ApiRoutes } from '../test/render';
import { EditAssignmentPage, NewAssignmentPage } from './AssignmentEditorPage';

fixNow();

function Where() { const l = useLocation(); return <p>at {l.pathname}</p>; }
const base: ApiRoutes = { 'GET /v1/me': ME, 'GET /v1/households/h1/students': STUDENTS };

function renderEditor(route: string) {
  return renderWithProviders(
    <Routes>
      <Route element={<HouseholdGate />}>
        <Route path="/assignments/new" element={<NewAssignmentPage />} />
        <Route path="/assignments/:assignmentId/edit" element={<EditAssignmentPage />} />
        <Route path="/assignments" element={<Where />} />
      </Route>
    </Routes>,
    { route },
  );
}

function fill(title = 'Math worksheet 4.2') {
  fireEvent.change(screen.getByLabelText('Title'), { target: { value: title } });
  fireEvent.change(screen.getByLabelText('Can start from'), { target: { value: '2026-12-01T18:00' } });
  fireEvent.change(screen.getByLabelText('Due by'), { target: { value: '2026-12-01T20:00' } });
}

describe('New assignment (P-05)', () => {
  it('saves a homework body with UTC times computed from the household zone', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'POST /v1/assignments': assignment() });
    renderEditor('/assignments/new');
    await screen.findByLabelText('Title');
    fill();
    await user.click(screen.getByRole('button', { name: 'Save assignment' }));
    expect(await screen.findByText('at /assignments')).toBeInTheDocument();
    expect(calls.find(call => call.method === 'POST')!.body).toEqual({
      thing_id: 'desk001', kind: 'homework', title: 'Math worksheet 4.2', subject: 'Math', work_type: 'paper',
      start_after: '2026-12-01T11:00:00.000Z', due_by: '2026-12-01T13:00:00.000Z', expected_minutes: 45,
      handin_methods: ['photo', 'mark_done'], handin_default: 'photo', allow_late: true,
    });
  });

  it('disables Save for homework with no hand-in method and says why', async () => {
    const user = userEvent.setup();
    mockApi(base);
    renderEditor('/assignments/new');
    await screen.findByLabelText('Title');
    fill();
    expect(screen.getByRole('button', { name: 'Save assignment' })).toBeEnabled();
    await user.click(screen.getByLabelText('Photo at the desk'));
    await user.click(screen.getByLabelText('Mark as done'));
    expect(screen.getByRole('button', { name: 'Save assignment' })).toBeDisabled();
    expect(screen.getByText('Choose at least one hand-in method')).toBeInTheDocument();
  });

  it('lets a study block save without hand-in methods', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'POST /v1/assignments': assignment({ kind: 'study_block' }) });
    renderEditor('/assignments/new');
    await screen.findByLabelText('Title');
    await user.click(screen.getByRole('radio', { name: 'Study block' }));
    fill('Thai reading');
    expect(screen.queryByText('How Ploy can hand in')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Allow late hand-in')).not.toBeInTheDocument();
    expect(screen.queryByText(/late allowed/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save assignment' }));
    await screen.findByText('at /assignments');
    expect(calls.find(call => call.method === 'POST')!.body).toMatchObject({
      kind: 'study_block',
      handin_methods: [],
      handin_default: null,
      allow_late: false,
    });
  });

  it('blocks a due time that is not after the start, and expected time that does not fit', async () => {
    mockApi(base);
    renderEditor('/assignments/new');
    await screen.findByLabelText('Title');
    fill();
    fireEvent.change(screen.getByLabelText('Due by'), { target: { value: '2026-12-01T17:00' } });
    expect(screen.getByText('The due time must be after the start time.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save assignment' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Due by'), { target: { value: '2026-12-01T18:30' } });
    expect(screen.getByText('Expected time must fit between the start and due times.')).toBeInTheDocument();
  });

  it('shows a rejected save as a toast and keeps the form', async () => {
    const user = userEvent.setup();
    mockApi({ ...base, 'POST /v1/assignments': new Response(JSON.stringify({ detail: 'There are too many pending desk changes.' }), { status: 409 }) });
    renderEditor('/assignments/new');
    await screen.findByLabelText('Title');
    fill();
    await user.click(screen.getByRole('button', { name: 'Save assignment' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('There are too many pending desk changes.');
    expect(screen.getByLabelText('Title')).toHaveValue('Math worksheet 4.2');
  });
});

describe('Edit assignment', () => {
  const existing = assignment();
  const report = (state = existing.state) => ({ assignment: { ...existing, state }, windows: [], timeline: [], handin: null, narrative: null, evidence: [] });

  it('fills the form in the household zone and sends only what changed', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'GET /v1/assignments/a1/report': report(), 'PATCH /v1/assignments/a1': existing });
    renderEditor('/assignments/a1/edit');
    expect(await screen.findByLabelText('Can start from')).toHaveValue('2026-12-01T17:00');
    await user.clear(screen.getByLabelText('Title'));
    await user.type(screen.getByLabelText('Title'), 'Math worksheet 4.3');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    await screen.findByText('at /assignments');
    expect(calls.find(call => call.method === 'PATCH')!.body).toEqual({ title: 'Math worksheet 4.3' });
  });

  it('shows "The assignment has already started." as a toast on a 409', async () => {
    const user = userEvent.setup();
    mockApi({ ...base, 'GET /v1/assignments/a1/report': report(), 'PATCH /v1/assignments/a1': new Response(JSON.stringify({ detail: 'The assignment has already started.' }), { status: 409 }) });
    renderEditor('/assignments/a1/edit');
    await user.type(await screen.findByLabelText('Title'), '!');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The assignment has already started.');
  });

  it('explains instead of showing a form once the assignment has started', async () => {
    mockApi({ ...base, 'GET /v1/assignments/a1/report': report('ACTIVE') });
    renderEditor('/assignments/a1/edit');
    expect(await screen.findByText('The assignment has already started, so it can’t be edited here.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Title')).not.toBeInTheDocument();
  });

  it('cancels only after a confirmation dialog', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'GET /v1/assignments/a1/report': report(), 'DELETE /v1/assignments/a1': new Response(null, { status: 204 }) });
    renderEditor('/assignments/a1/edit');
    await user.click(await screen.findByRole('button', { name: 'Cancel assignment' }));
    expect(calls.some(call => call.method === 'DELETE')).toBe(false);
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel assignment' }));
    await screen.findByText('at /assignments');
    expect(calls.some(call => call.method === 'DELETE' && call.path === '/v1/assignments/a1')).toBe(true);
  });

  it('shows Not found, and no toast, when the API says 404', async () => {
    mockApi({ ...base, 'GET /v1/assignments/x/report': new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 }) });
    renderEditor('/assignments/x/edit');
    expect(await screen.findByText('Not found')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to home' })).toHaveAttribute('href', '/');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
