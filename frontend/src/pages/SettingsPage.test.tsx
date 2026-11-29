import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/ToastProvider';
import { deskKeys } from '../lib/queries';
import type { DeskState, Settings } from '../lib/types';
import { makeDesk } from '../test/fixtures';
import { SettingsPage } from './SettingsPage';

const clients: QueryClient[] = [];

function mountPage(initialState = makeDesk()) {
  let state = initialState;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const path = String(input);
    if (path === '/api/state') return Response.json(state);
    if (path === '/api/settings' && options?.method === 'PATCH') {
      const settings = JSON.parse(String(options.body)) as Settings;
      state = { ...state, settings };
      return Response.json(settings);
    }
    throw new Error(`Unexpected request: ${path}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  clients.push(client);
  render(<QueryClientProvider client={client}><ToastProvider><SettingsPage /></ToastProvider></QueryClientProvider>);
  return {
    client,
    fetchMock,
    setServerState: (next: DeskState) => { state = next; },
    writesTo: (path: string) => fetchMock.mock.calls.filter(([input, options]) => String(input) === path && options?.method !== undefined),
  };
}

afterEach(() => { cleanup(); clients.splice(0).forEach((client) => client.clear()); });

describe('desk preferences', () => {
  it('keeps unsaved edits through a state refetch and saves the selected numbers and consent', async () => {
    const user = userEvent.setup();
    const original = makeDesk();
    const { client, fetchMock, setServerState } = mountPage(original);
    const postureDelay = await screen.findByRole('spinbutton', { name: 'Sustained posture warning (sec)' });
    const cloudConsent = screen.getByRole('checkbox', { name: /^Optional AI session summaries/ });
    expect(postureDelay).toHaveValue(30);
    expect(cloudConsent).not.toBeChecked();

    await user.clear(postureDelay);
    await user.type(postureDelay, '55');
    await user.click(cloudConsent);
    setServerState({ ...original, settings: { ...original.settings, posture_warning_seconds: 45 } });
    await act(async () => { await client.refetchQueries({ queryKey: deskKeys.state }); });

    expect(client.getQueryData<DeskState>(deskKeys.state)?.settings.posture_warning_seconds).toBe(45);
    expect(postureDelay).toHaveValue(55);
    expect(cloudConsent).toBeChecked();
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save preferences' }));

    expect(await screen.findByText('Preferences saved. Your desk is up to date.')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith('/api/settings', expect.objectContaining({
      method: 'PATCH',
      body: JSON.stringify({ ...original.settings, posture_warning_seconds: 55, cloud_ai_consent: true }),
    }));
    expect(screen.getByText('Preferences up to date')).toBeInTheDocument();
    expect(postureDelay).toHaveValue(55);
  });

  it('shows the quiet level control with its saved value', async () => {
    mountPage();
    expect(await screen.findByRole('spinbutton', { name: 'Quiet level (dBFS)' })).toHaveValue(-50);
    expect(screen.getByRole('spinbutton', { name: 'Sustained lean hint (sec)' })).toHaveValue(180);
    expect(screen.getByRole('spinbutton', { name: 'Sustained comfort hint (sec)' })).toHaveValue(120);
    expect(screen.getByRole('spinbutton', { name: 'Warm temperature hint (°C)' })).toHaveValue(30);
  });

  it('shows the invalid weight total and blocks the settings request', async () => {
    const user = userEvent.setup();
    const { writesTo } = mountPage();
    const postureWeight = await screen.findByRole('spinbutton', { name: 'Posture weight' });
    await user.clear(postureWeight);
    await user.type(postureWeight, '0.6');
    await user.click(screen.getByRole('button', { name: 'Save preferences' }));

    expect(await screen.findByText('Weights add up to 1.250. Adjust them to total 1.00.')).toBeInTheDocument();
    expect(screen.getByText('Total weight: 1.250 / 1.000')).toBeInTheDocument();
    expect(writesTo('/api/settings')).toHaveLength(0);
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
  });

  it('offers no lamp or fan controls and edits the noise threshold in dBFS', async () => {
    mountPage();
    const threshold = await screen.findByRole('spinbutton', { name: /Noise warning threshold/ });
    expect(threshold).toHaveValue(-20);
    expect(threshold).toHaveAttribute('min', '-90');
    expect(threshold).toHaveAttribute('max', '0');
    expect(screen.queryByRole('combobox', { name: /Lamp mode|Fan mode/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('slider', { name: 'Lamp brightness' })).not.toBeInTheDocument();
    expect(screen.queryByText(/lux|Turn fan on/)).not.toBeInTheDocument();
  });
});
