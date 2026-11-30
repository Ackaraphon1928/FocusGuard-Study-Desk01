import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getMeOptions } from '../client/@tanstack/react-query.gen';
import { RequireAuth } from '../components/RequireAuth';
import { AuthError, createMemoryAuth } from '../lib/auth';
import { mockApi, renderWithProviders } from '../test/render';
import { SignInPage } from './SignInPage';

function Where() { const l = useLocation(); return <p>at {l.pathname}</p>; }

function renderRoutes(route: string, auth = createMemoryAuth()) {
  return renderWithProviders(
    <Routes>
      <Route path="/sign-in" element={<SignInPage />} />
      <Route path="*" element={<Where />} />
    </Routes>,
    { route, auth },
  );
}

describe('SignInPage', () => {
  it('submits email and password to auth.signIn and goes to next', async () => {
    const user = userEvent.setup();
    const auth = createMemoryAuth();
    renderRoutes('/sign-in?next=%2Fassignments', auth);
    await user.type(screen.getByLabelText('Email'), 'parent@example.com');
    await user.type(screen.getByLabelText('Password'), 'Secret-123');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('at /assignments')).toBeInTheDocument();
    expect(auth.calls).toContain('signIn:parent@example.com');
  });

  it('shows a wrong password as a toast and stays on the page', async () => {
    const user = userEvent.setup();
    const auth = createMemoryAuth({ signInError: new AuthError('The email or password is not right.', 'NotAuthorizedException') });
    renderRoutes('/sign-in', auth);
    await user.type(screen.getByLabelText('Email'), 'parent@example.com');
    await user.type(screen.getByLabelText('Password'), 'nope');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The email or password is not right.');
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('creates an account, asks for the emailed code, then signs in', async () => {
    const user = userEvent.setup();
    const auth = createMemoryAuth();
    renderRoutes('/sign-in', auth);
    await user.click(screen.getByRole('button', { name: 'Create an account' }));
    await user.type(screen.getByLabelText('Email'), 'parent@example.com');
    await user.type(screen.getByLabelText('Password'), 'Secret-123');
    await user.click(screen.getByRole('button', { name: 'Create account' }));
    await user.type(await screen.findByLabelText('Code from your email'), '123456');
    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByText('at /')).toBeInTheDocument();
    expect(auth.calls).toEqual(['signUp:parent@example.com', 'confirm:parent@example.com:123456', 'signIn:parent@example.com']);
  });

  it('says why the guardian is back here after the session ended', () => {
    renderRoutes('/sign-in?expired=1');
    expect(screen.getByRole('status')).toHaveTextContent('Signed out. Sign in again to keep watching.');
  });
});

describe('resending the confirmation code', () => {
  async function toConfirm(auth = createMemoryAuth()) {
    const user = userEvent.setup();
    renderRoutes('/sign-in', auth);
    await user.click(screen.getByRole('button', { name: 'Create an account' }));
    await user.type(screen.getByLabelText('Email'), 'parent@example.com');
    await user.type(screen.getByLabelText('Password'), 'Secret-123');
    await user.click(screen.getByRole('button', { name: 'Create account' }));
    await screen.findByLabelText('Code from your email');
    return { user, auth };
  }

  it('asks for a new code and says so inline', async () => {
    const { user, auth } = await toConfirm();
    await user.click(screen.getByRole('button', { name: 'Send a new code' }));
    expect(await screen.findByText('We sent a new code.')).toBeInTheDocument();
    expect(auth.calls).toContain('resend:parent@example.com');
  });

  it('shows a failed resend as a toast', async () => {
    const auth = createMemoryAuth({ resendError: new AuthError('Too many tries. Wait a few minutes.', 'LimitExceededException') });
    const { user } = await toConfirm(auth);
    await user.click(screen.getByRole('button', { name: 'Send a new code' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many tries. Wait a few minutes.');
    expect(screen.queryByText('We sent a new code.')).not.toBeInTheDocument();
  });
});

describe('an expired session while watching', () => {
  function Probe() {
    const { data } = useQuery(getMeOptions());
    return <p>signed in as {data?.user_id ?? '…'}</p>;
  }

  it('lands on sign-in with the message when the 401 refresh fails', async () => {
    mockApi({ 'GET /v1/me': new Response(JSON.stringify({ detail: 'Sign in required' }), { status: 401 }) });
    const auth = createMemoryAuth({ token: 'old', refreshTo: null });
    renderWithProviders(
      <Routes>
        <Route path="/sign-in" element={<SignInPage />} />
        <Route path="*" element={<RequireAuth><Probe /></RequireAuth>} />
      </Routes>,
      { route: '/assignments/a1/live', auth },
    );
    expect(await screen.findByText('Signed out. Sign in again to keep watching.')).toBeInTheDocument();
    expect(auth.calls).toEqual(['refresh', 'signOut']);
    expect(await auth.token()).toBeNull();
  });

  it('retries once with the refreshed token and stays signed in', async () => {
    let calls = 0;
    mockApi({ 'GET /v1/me': () => (calls++ === 0 ? new Response('{}', { status: 401 }) : { user_id: 'u1', households: [] }) });
    const auth = createMemoryAuth({ token: 'old', refreshTo: 'fresh' });
    renderWithProviders(
      <Routes><Route path="*" element={<RequireAuth><Probe /></RequireAuth>} /></Routes>,
      { route: '/', auth },
    );
    await waitFor(() => { expect(screen.getByText('signed in as u1')).toBeInTheDocument(); });
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(2);
  });
});
