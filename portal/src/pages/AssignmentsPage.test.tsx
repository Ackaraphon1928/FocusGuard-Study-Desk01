import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { HouseholdGate } from '../components/HouseholdGate';
import { assignment, ME, STUDENTS } from '../test/fixtures';
import { fixNow } from '../test/clock';
import { mockApi, renderWithProviders } from '../test/render';
import { AssignmentsPage } from './AssignmentsPage';

fixNow();

function renderList(items = [
  assignment({ assignment_id: 'a1', title: 'Math worksheet 4.2', state: 'ACTIVE', sync: 'synced' }),
  assignment({ assignment_id: 'a2', title: 'Science notes ch. 3', redo_count: 1, start_after: '2026-12-02T10:00:00Z', due_by: '2026-12-02T13:00:00Z', sync: 'waiting_for_desk' }),
  assignment({ assignment_id: 'a3', title: 'Math worksheet 4.3', start_after: '2026-12-09T10:00:00Z', due_by: '2026-12-09T13:00:00Z', sync: 'waiting_for_desk' }),
  assignment({ assignment_id: 'a4', title: 'Spelling list 9', state: 'SUBMITTED', start_after: '2026-11-30T10:00:00Z', due_by: '2026-11-30T12:00:00Z' }),
  assignment({ assignment_id: 'a5', title: 'Vocab quiz prep', kind: 'study_block', state: 'FINISHED', start_after: '2026-11-29T10:00:00Z', due_by: '2026-11-29T12:00:00Z' }),
]) {
  mockApi({ 'GET /v1/me': ME, 'GET /v1/households/h1/students': STUDENTS, 'GET /v1/assignments': items });
  return renderWithProviders(<Routes><Route element={<HouseholdGate />}><Route path="/assignments" element={<AssignmentsPage />} /></Route></Routes>, { route: '/assignments' });
}

describe('AssignmentsPage (P-06)', () => {
  it('groups by day, shows state chips, and links each row to the right place', async () => {
    renderList();
    const today = (await screen.findByRole('heading', { name: /^Today/ })).closest('section')!;
    const row = within(today).getByRole('link', { name: /Math worksheet 4\.2/ });
    expect(row).toHaveAttribute('href', '/assignments/a1/live');
    expect(within(row).getByText('Running')).toBeInTheDocument();
    const coming = screen.getByRole('heading', { name: 'Coming up' }).closest('section')!;
    expect(within(coming).getByRole('link', { name: /Science notes ch\. 3 · redo 1/ })).toHaveAttribute('href', '/assignments/a2/edit');
    expect(screen.getByRole('link', { name: /Spelling list 9/ })).toHaveAttribute('href', '/assignments/a4');
  });

  it('shows "Waiting for the desk" while the desk has not confirmed, and the 24 h note for far-off work', async () => {
    renderList();
    const coming = (await screen.findByRole('heading', { name: 'Coming up' })).closest('section')!;
    const near = within(coming).getByRole('link', { name: /Science notes ch\. 3/ });
    expect(within(near).getByText('Waiting for the desk')).toBeInTheDocument();
    const far = within(coming).getByRole('link', { name: /Math worksheet 4\.3/ });
    expect(within(far).getByText('Syncs to the desk 24 h before')).toBeInTheDocument();
  });

  it('filters to what needs review and to what is done', async () => {
    const user = userEvent.setup();
    renderList();
    await screen.findByRole('heading', { name: 'Coming up' });
    await user.click(screen.getByRole('button', { name: 'To review' }));
    expect(screen.getByText('Spelling list 9')).toBeInTheDocument();
    expect(screen.queryByText('Math worksheet 4.2')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.getByText('Vocab quiz prep')).toBeInTheDocument();
    expect(screen.queryByText('Spelling list 9')).not.toBeInTheDocument();
  });

  it('says so when the list is empty', async () => {
    renderList([]);
    expect(await screen.findByText('No assignments yet')).toBeInTheDocument();
  });
});
