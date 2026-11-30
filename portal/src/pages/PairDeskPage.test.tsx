import { describe, expect, it } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { HouseholdGate } from '../components/HouseholdGate';
import { ME_UNPAIRED, ME, STUDENTS } from '../test/fixtures';
import { mockApi, renderWithProviders, type Routes as ApiRoutes } from '../test/render';
import { PairDeskPage } from './PairDeskPage';

function renderPair() {
  return renderWithProviders(
    <Routes><Route element={<HouseholdGate />}><Route path="/pair" element={<PairDeskPage />} /></Route></Routes>,
    { route: '/pair' },
  );
}
const base: ApiRoutes = { 'GET /v1/me': ME_UNPAIRED, 'GET /v1/households/h1/students': STUDENTS };

describe('PairDeskPage (P-02)', () => {
  it('tells the guardian where the code is', async () => {
    mockApi(base);
    renderPair();
    expect(await screen.findByText('Open the desk’s Console. The code is on the setup screen.')).toBeInTheDocument();
  });

  it('posts the code as typed with the chosen student and says the desk is paired', async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({ ...base, 'POST /v1/households/h1/devices/pair': { thing_id: 'desk001', student_id: 's1' } });
    renderPair();
    await user.type(await screen.findByLabelText('Code from the desk'), 'k7q2m9xd');
    await user.click(screen.getByRole('button', { name: 'Pair desk' }));
    expect(await screen.findByText('Paired with Ploy’s desk')).toBeInTheDocument();
    expect(calls.find(call => call.method === 'POST')!.body).toEqual({ code: 'k7q2m9xd', student_id: 's1' });
    expect(screen.getByRole('link', { name: 'Set the family rules' })).toHaveAttribute('href', '/rules');
  });

  it.each([
    [404, 'No desk with that code', 'That code didn’t match a desk. Check it and try again.'],
    [429, 'Too many tries. Wait 10 minutes.', 'Too many tries. Wait 10 minutes.'],
    [409, 'This desk is already paired', 'This desk is paired with another household.'],
  ])('shows a %i as a toast with the plan wording', async (status, detail, message) => {
    const user = userEvent.setup();
    mockApi({ ...base, 'POST /v1/households/h1/devices/pair': new Response(JSON.stringify({ detail }), { status }) });
    renderPair();
    await user.type(await screen.findByLabelText('Code from the desk'), 'K7Q2-M9XD');
    await user.click(screen.getByRole('button', { name: 'Pair desk' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.queryByText('Paired with Ploy’s desk')).not.toBeInTheDocument();
  });

  it('shows the server wording for a 409 that is not about another household', async () => {
    const user = userEvent.setup();
    mockApi({ ...base, 'POST /v1/households/h1/devices/pair': new Response(JSON.stringify({ detail: 'The desk settings changed. Try again.' }), { status: 409 }) });
    renderPair();
    await user.type(await screen.findByLabelText('Code from the desk'), 'K7Q2-M9XD');
    await user.click(screen.getByRole('button', { name: 'Pair desk' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The desk settings changed. Try again.');
  });

  it('shows the paired state when the household already has a desk', async () => {
    mockApi({ ...base, 'GET /v1/me': ME });
    renderPair();
    expect(await screen.findByText('Paired with Ploy’s desk')).toBeInTheDocument();
  });
});
