import { describe, expect, it } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { jsonResponse, mockApi, renderWithProviders } from '../test/render';
import { ME, STUDENTS } from '../test/fixtures';
import { HouseholdGate } from './HouseholdGate';

function renderGate() {
  return renderWithProviders(<Routes><Route element={<HouseholdGate />}><Route path="/" element={<p>inside</p>} /></Route></Routes>);
}

describe('HouseholdGate', () => {
  it('retries only /v1/me when it failed, never students with an empty household id', async () => {
    let fail = true;
    const { calls } = mockApi({
      'GET /v1/me': () => (fail ? jsonResponse({ detail: 'down' }, 503) : ME),
      'GET /v1/households/h1/students': STUDENTS,
    });
    renderGate();
    const retry = await screen.findByRole('button', { name: 'Try again' });
    fail = false;
    await userEvent.click(retry);
    expect(await screen.findByText('inside')).toBeInTheDocument();
    expect(calls.map(call => call.path)).not.toContain('/v1/households//students');
  });
});
