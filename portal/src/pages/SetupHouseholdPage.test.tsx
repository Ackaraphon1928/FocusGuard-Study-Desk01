import { describe, expect, it } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';
import { getMeQueryKey } from '../client/@tanstack/react-query.gen';
import { ME_EMPTY, HOUSEHOLD, STUDENT } from '../test/fixtures';
import { mockApi, renderWithProviders } from '../test/render';
import { SetupHouseholdPage } from './SetupHouseholdPage';

function Where() { const l = useLocation(); return <p>at {l.pathname}</p>; }
function renderSetup() {
  return renderWithProviders(
    <Routes>
      <Route path="/setup" element={<SetupHouseholdPage />} />
      <Route path="*" element={<Where />} />
    </Routes>,
    { route: '/setup' },
  );
}

describe('SetupHouseholdPage (P-01)', () => {
  it('creates the household, then the student, then goes to pairing', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({
      'GET /v1/me': ME_EMPTY,
      'POST /v1/households': { ...HOUSEHOLD, devices: [] },
      'POST /v1/households/h1/students': STUDENT,
    });
    renderSetup();
    await user.clear(await screen.findByLabelText('Household name'));
    await user.type(screen.getByLabelText('Household name'), 'Wongsakul family');
    expect(screen.getByLabelText('Time zone')).toHaveValue('Asia/Bangkok');
    await user.type(screen.getByLabelText('Student’s name'), 'Ploy');
    await user.selectOptions(screen.getByLabelText('Grade'), 'M2');
    await user.click(screen.getByRole('button', { name: 'Continue' }));

    expect(await screen.findByText('at /pair')).toBeInTheDocument();
    const posts = calls.filter(call => call.method === 'POST');
    expect(posts.map(call => call.path)).toEqual(['/v1/households', '/v1/households/h1/students']);
    expect(posts[0]!.body).toEqual({ name: 'Wongsakul family', timezone: 'Asia/Bangkok' });
    expect(posts[1]!.body).toEqual({ display_name: 'Ploy', grade: 'M2' });
  });

  it('keeps the household when the student step fails and does not create it twice', async () => {
    const user = userEvent.setup();
    let attempts = 0;
    const { calls } = mockApi({
      'GET /v1/me': ME_EMPTY,
      'POST /v1/households': { ...HOUSEHOLD, devices: [] },
      'POST /v1/households/h1/students': () => (attempts++ === 0 ? new Response(JSON.stringify({ detail: 'Enter a student name' }), { status: 422 }) : STUDENT),
    });
    renderSetup();
    await user.type(await screen.findByLabelText('Household name'), 'Wongsakul family');
    await user.type(screen.getByLabelText('Student’s name'), 'Ploy');
    await user.selectOptions(screen.getByLabelText('Grade'), 'M2');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter a student name');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText('at /pair')).toBeInTheDocument();
    expect(calls.filter(call => call.path === '/v1/households' && call.method === 'POST')).toHaveLength(1);
  });

  it('needs a household name, a student name and a grade before it can continue', async () => {
    const user = userEvent.setup();
    mockApi({ 'GET /v1/me': ME_EMPTY });
    renderSetup();
    const button = await screen.findByRole('button', { name: 'Continue' });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText('Household name'), 'Wongsakul family');
    await user.type(screen.getByLabelText('Student’s name'), 'Ploy');
    expect(button).toBeDisabled();
    await user.selectOptions(screen.getByLabelText('Grade'), 'M2');
    await waitFor(() => { expect(button).toBeEnabled(); });
  });

  it('shows an error screen when the initial load fails, but keeps the form if a background refetch fails', async () => {
    const user = userEvent.setup();
    let fail = true;
    mockApi({
      'GET /v1/me': () => (fail ? new Response(JSON.stringify({ detail: 'Offline' }), { status: 503 }) : ME_EMPTY),
    });
    const { queryClient } = renderSetup();

    expect(await screen.findByText('We couldn’t load your household. Check your connection and try again.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument();

    fail = false;
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    const householdInput = await screen.findByLabelText('Household name');
    await user.type(householdInput, 'Wongsakul family');

    fail = true;
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: getMeQueryKey() });
    });

    expect(screen.queryByText('We couldn’t load your household. Check your connection and try again.')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Household name')).toHaveValue('Wongsakul family');
  });
});
