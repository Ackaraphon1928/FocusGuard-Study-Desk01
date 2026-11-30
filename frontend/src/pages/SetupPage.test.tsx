import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { PairingView } from '../client';
import { renderWorkspace } from '../test/render';
import { SetupPage } from './SetupPage';

function makePairing(overrides: Partial<PairingView> = {}): PairingView {
  return {
    paired: false,
    code: null,
    expires_at: null,
    household_name: null,
    student_name: null,
    pin_set: false,
    ...overrides,
  };
}

interface MountOptions {
  pairing?: PairingView | 'disabled';
  pinResponse?: () => Response;
}

function mountSetup({ pairing = makePairing(), pinResponse }: MountOptions = {}) {
  let currentPairing = pairing;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const path = String(input).split('?')[0]!;
    if (path === '/api/pairing') {
      if (currentPairing === 'disabled') {
        return Response.json({ detail: 'Not found' }, { status: 404 });
      }
      return Response.json(currentPairing);
    }
    if (path === '/api/admin/pin' && options?.method === 'POST') {
      if (pinResponse) return pinResponse();
      if (currentPairing !== 'disabled') {
        currentPairing = { ...currentPairing, pin_set: true };
      }
      return new Response(null, { status: 204 });
    }
    throw new Error(`Unexpected request: ${path}`);
  });

  vi.stubGlobal('fetch', fetchMock);
  const view = renderWorkspace(<SetupPage />, '/setup');
  return {
    ...view,
    fetchMock,
    calls: (path: string) => fetchMock.mock.calls.filter(([input]) => String(input).split('?')[0] === path),
  };
}

describe('SetupPage', () => {
  it('shows inline error when PINs do not match and sends nothing', async () => {
    const user = userEvent.setup();
    const { calls } = mountSetup();

    expect(await screen.findByRole('heading', { level: 1, name: 'Choose a desk PIN' })).toBeInTheDocument();
    expect(screen.getByText('Needed for pairing and maintenance. Keep it from your student.')).toBeInTheDocument();

    await user.type(screen.getByLabelText('New PIN (6 digits)'), '482913');
    await user.type(screen.getByLabelText('Type it again'), '482914');
    await user.click(screen.getByRole('button', { name: 'Save PIN and continue' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent("PINs don't match");
    expect(calls('/api/admin/pin')).toHaveLength(0);
  });

  it('shows inline error for an invalid non-6-digit PIN and sends nothing', async () => {
    const user = userEvent.setup();
    const { calls } = mountSetup();

    await screen.findByRole('heading', { level: 1, name: 'Choose a desk PIN' });
    await user.type(screen.getByLabelText('New PIN (6 digits)'), '12345');
    await user.type(screen.getByLabelText('Type it again'), '12345');
    await user.click(screen.getByRole('button', { name: 'Save PIN and continue' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Enter a 6-digit PIN.');
    expect(calls('/api/admin/pin')).toHaveLength(0);
  });

  it('saves a matching 6-digit PIN and transitions to Step 2 with cloud update notice when code is null', async () => {
    const user = userEvent.setup();
    const { calls } = mountSetup();

    await screen.findByRole('heading', { level: 1, name: 'Choose a desk PIN' });
    await user.type(screen.getByLabelText('New PIN (6 digits)'), '482913');
    await user.type(screen.getByLabelText('Type it again'), '482913');
    await user.click(screen.getByRole('button', { name: 'Save PIN and continue' }));

    expect(await screen.findByRole('heading', { level: 1, name: 'Pair with your Portal' })).toBeInTheDocument();
    expect(calls('/api/admin/pin')).toHaveLength(1);
    expect(JSON.parse(String(calls('/api/admin/pin')[0]![1]!.body))).toEqual({ pin: '482913' });
    expect(screen.getByText('Pairing arrives with the cloud update')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Continue to Home' })).toHaveAttribute('href', '/home');
  });

  it('displays the pairing code and expiry in Step 2 when code is present', async () => {
    mountSetup({
      pairing: makePairing({
        pin_set: true,
        paired: false,
        code: 'K7Q2-M9XD',
        expires_at: '2026-11-30T15:30:00Z',
      }),
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Pair with your Portal' })).toBeInTheDocument();
    expect(screen.getByText('K7Q2-M9XD')).toBeInTheDocument();
    expect(screen.getByText('Waiting for the Portal…')).toBeInTheDocument();
    expect(screen.getByText(/Expires/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Continue to Home' })).toHaveAttribute('href', '/home');
  });

  it('shows paired household and student details in Step 3 when paired is true', async () => {
    mountSetup({
      pairing: makePairing({
        pin_set: true,
        paired: true,
        household_name: 'Wongsakul family',
        student_name: 'Ploy',
      }),
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Desk paired' })).toBeInTheDocument();
    expect(screen.getByText('Paired with Wongsakul family · Ploy.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Continue to Home' })).toHaveAttribute('href', '/home');
  });

  it('shows a calm toast when POST /api/admin/pin returns 423 during an assignment', async () => {
    const user = userEvent.setup();
    mountSetup({
      pinResponse: () => Response.json({ detail: 'Locked' }, { status: 423 }),
    });

    await screen.findByRole('heading', { level: 1, name: 'Choose a desk PIN' });
    await user.type(screen.getByLabelText('New PIN (6 digits)'), '482913');
    await user.type(screen.getByLabelText('Type it again'), '482913');
    await user.click(screen.getByRole('button', { name: 'Save PIN and continue' }));

    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Locked during an assignment.');
    expect(screen.getByRole('heading', { level: 1, name: 'Choose a desk PIN' })).toBeInTheDocument();
  });

  it('shows a calm toast and refreshes pairing on 409 when a PIN is already set', async () => {
    const user = userEvent.setup();
    let getPairingCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      const path = String(input).split('?')[0]!;
      if (path === '/api/pairing') {
        getPairingCalls += 1;
        return Response.json(makePairing({ pin_set: getPairingCalls > 1 }));
      }
      if (path === '/api/admin/pin' && options?.method === 'POST') {
        return Response.json({ detail: 'PIN already set' }, { status: 409 });
      }
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal('fetch', fetchMock);
    renderWorkspace(<SetupPage />, '/setup');

    await screen.findByRole('heading', { level: 1, name: 'Choose a desk PIN' });
    await user.type(screen.getByLabelText('New PIN (6 digits)'), '482913');
    await user.type(screen.getByLabelText('Type it again'), '482913');
    await user.click(screen.getByRole('button', { name: 'Save PIN and continue' }));

    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('A desk PIN is already set.');
    await waitFor(() => expect(getPairingCalls).toBeGreaterThanOrEqual(2));
    expect(await screen.findByRole('heading', { level: 1, name: 'Pair with your Portal' })).toBeInTheDocument();
  });

  it('shows unavailable empty state when ParentSense is disabled (404)', async () => {
    mountSetup({ pairing: 'disabled' });

    expect(await screen.findByText('Setup isn’t available')).toBeInTheDocument();
    expect(screen.getByText('ParentSense is turned off on this desk.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to Home' })).toHaveAttribute('href', '/home');
  });
});
