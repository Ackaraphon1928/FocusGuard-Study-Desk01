import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { deskKeys } from '../lib/queries';
import { THEME_STORAGE_KEY } from '../lib/theme';
import type { DeskState, Settings } from '../lib/types';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';
import { SettingsPage } from './SettingsPage';

function mountPage(initial = makeDesk(), patch?: (settings: Settings) => Response) {
  let state = initial;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const path = String(input);
    if (path === '/api/state') return Response.json(state);
    if (path === '/api/settings' && options?.method === 'PATCH') {
      const settings = JSON.parse(String(options.body)) as Settings;
      if (patch) return patch(settings);
      state = { ...state, settings };
      return Response.json(settings);
    }
    throw new Error(`Unexpected request: ${path}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  const view = renderWorkspace(<SettingsPage />, '/settings');
  return {
    ...view,
    fetchMock,
    setServerState: (next: DeskState) => { state = next; },
    writes: () => fetchMock.mock.calls.filter(([, options]) => options?.method === 'PATCH'),
  };
}

describe('Settings', () => {
  it('lists the reminder settings with human labels and units, and no admin or consent controls', async () => {
    mountPage();
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' })).toBeInTheDocument();
    expect(await screen.findByRole('spinbutton', { name: 'Slouch reminder delay' })).toHaveValue(30);
    expect(screen.getByRole('spinbutton', { name: 'Movement break interval' })).toHaveValue(45);
    expect(screen.getByRole('spinbutton', { name: 'Noise threshold' })).toHaveValue(-20);
    expect(screen.getByRole('spinbutton', { name: 'Quiet level' })).toHaveValue(-50);
    expect(screen.getByRole('switch', { name: /Beep for reminders/ })).toBeChecked();
    expect(screen.getByRole('switch', { name: /Adapt reminders/ })).toBeChecked();
    expect(screen.queryByRole('switch', { name: /Start a session/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/cloud AI|Optional AI/i)).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: /What my guardian sees/ })).toHaveAttribute('href', '/guardian-view');
    expect(screen.getByRole('link', { name: /Admin/ })).toHaveAttribute('href', '/settings/admin');
  });

  it('shows the sharing switches disabled, with the reason and no request', async () => {
    const { fetchMock } = mountPage();
    await screen.findByRole('spinbutton', { name: 'Slouch reminder delay' });
    for (const name of [/Room conditions/, /^Posture/, /Session reports/]) expect(screen.getByRole('switch', { name })).toBeDisabled();
    expect(screen.getByText('Available once your desk is paired with a guardian.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /What my guardian sees/ })).toHaveAttribute('href', '/guardian-view');
    expect(fetchMock.mock.calls.every(([input]) => String(input) === '/api/state')).toBe(true);
  });

  it('says what stays on the desk', async () => {
    mountPage();
    expect(await screen.findByText(/Camera frames and audio stay on this desk/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing is uploaded unless a guardian turns it on later/)).toBeInTheDocument();
  });

  it('changes the theme at once without touching the form', async () => {
    const user = userEvent.setup();
    const { writes } = mountPage();
    await screen.findByRole('spinbutton', { name: 'Slouch reminder delay' });
    await user.click(screen.getByRole('radio', { name: 'Dark' }));
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled();
    expect(writes()).toHaveLength(0);
    await user.click(screen.getByRole('radio', { name: 'System' }));
  });

  it('keeps unsaved edits through a refetch, then saves the whole settings object with the admin fields and consent unchanged', async () => {
    const user = userEvent.setup();
    const original = makeDesk();
    const { queryClient, fetchMock, setServerState } = mountPage(original);
    const delay = await screen.findByRole('spinbutton', { name: 'Slouch reminder delay' });
    const save = screen.getByRole('button', { name: 'Save changes' });
    expect(save).toBeDisabled();

    await user.clear(delay);
    await user.type(delay, '55');
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
    setServerState({ ...original, settings: { ...original.settings, posture_warning_seconds: 45 } });
    await act(async () => { await queryClient.refetchQueries({ queryKey: deskKeys.state }); });
    expect(delay).toHaveValue(55);

    expect(save).toBeEnabled();
    await user.click(save);
    expect(await screen.findByText('Settings saved')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith('/api/settings', expect.objectContaining({
      method: 'PATCH',
      body: JSON.stringify({ ...original.settings, posture_warning_seconds: 55 }),
    }));
    const sent = JSON.parse(String(fetchMock.mock.calls.find(([, options]) => options?.method === 'PATCH')?.[1]?.body)) as Settings;
    expect(sent.cloud_ai_consent).toBe(false);
    expect(sent.auto_session).toBe(true);
    expect(sent.weights).toEqual(original.settings.weights);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled());
  });

  it('saves the sound switch', async () => {
    const user = userEvent.setup();
    const original = makeDesk();
    const { fetchMock } = mountPage(original);
    await user.click(await screen.findByRole('switch', { name: /Beep for reminders/ }));
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    await screen.findByText('Settings saved');
    expect(fetchMock).toHaveBeenCalledWith('/api/settings', expect.objectContaining({ body: JSON.stringify({ ...original.settings, buzzer_enabled: false }) }));
  });

  it('shows validation next to the field and sends nothing', async () => {
    const user = userEvent.setup();
    const { writes } = mountPage();
    const delay = await screen.findByRole('spinbutton', { name: 'Slouch reminder delay' });
    await user.clear(delay);
    await user.type(delay, '9999');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByText('Slouch reminder delay must be at most 600.')).toBeInTheDocument();
    expect(delay).toHaveAccessibleDescription(/must be at most 600/);
    expect(delay).toHaveAttribute('aria-invalid', 'true');
    expect(writes()).toHaveLength(0);
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
  });

  it('requires the quiet level to stay below the noise threshold', async () => {
    const user = userEvent.setup();
    const { writes } = mountPage();
    const quiet = await screen.findByRole('spinbutton', { name: 'Quiet level' });
    await user.clear(quiet);
    await user.type(quiet, '-10');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByText('Quiet level must be below the noise threshold.')).toBeInTheDocument();
    expect(writes()).toHaveLength(0);
  });

  it('raises an error toast with Retry when saving fails, keeps the edit, and retries', async () => {
    const user = userEvent.setup();
    let fail = true;
    mountPage(makeDesk(), settings => fail ? Response.json({ detail: 'Disk is full' }, { status: 500 }) : Response.json(settings));
    const delay = await screen.findByRole('spinbutton', { name: 'Slouch reminder delay' });
    await user.clear(delay);
    await user.type(delay, '40');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Disk is full');
    expect(delay).toHaveValue(40);
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
    fail = false;
    await user.click(within(toast).getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Settings saved')).toBeInTheDocument();
  });
});
