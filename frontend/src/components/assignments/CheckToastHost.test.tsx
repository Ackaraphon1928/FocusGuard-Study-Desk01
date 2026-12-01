import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { CheckStatus, Verdict } from '../../client';
import { getCurrentCheckQueryKey } from '../../client/@tanstack/react-query.gen';
import * as toastModule from '../../lib/toast';
import { ToastProvider } from '../console';
import { CheckToastHost } from './CheckToastHost';

function makeVerdict(overrides: Partial<Verdict> = {}): Verdict {
  return {
    check_id: 'c1',
    captured_at: '2026-12-01T12:00:00Z',
    label: 'WRITING',
    confidence: 0.92,
    tier: 2,
    trigger: 'T4',
    ...overrides,
  };
}

function makeStatus(overrides: Partial<CheckStatus> = {}): CheckStatus {
  return {
    check_id: null,
    state: 'idle',
    trigger: null,
    opened_at: null,
    by_guardian: false,
    last: null,
    ai_images: true,
    budget_left_today: null,
    ...overrides,
  };
}

function renderHost(enabled = true) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <CheckToastHost enabled={enabled} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { queryClient, ...view };
}

describe('CheckToastHost', () => {
  it('announces guardian Peek once across repeated 1s polls', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    const payload = makeStatus({ check_id: 'c-peek', state: 'checking', trigger: 'T5', by_guardian: true });
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(payload)));

    const { queryClient } = renderHost(true);

    expect(await screen.findByText('Your guardian asked for a check.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenCalledTimes(1);
    expect(notifySpy).toHaveBeenCalledWith({ message: 'Your guardian asked for a check.', tone: 'info' });

    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });

    expect(notifySpy).toHaveBeenCalledTimes(1);
  });

  it('announces Sent to cloud AI once across repeated polls and combines by_guardian + sent_to_cloud', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    let current = makeStatus({ check_id: 'c-cloud', state: 'sent_to_cloud', trigger: 'T4', by_guardian: false });
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(current)));

    const { queryClient } = renderHost(true);
    expect(await screen.findByText('Sent to cloud AI.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenCalledTimes(1);
    expect(notifySpy).toHaveBeenLastCalledWith({ message: 'Sent to cloud AI.', tone: 'info' });

    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(notifySpy).toHaveBeenCalledTimes(1);

    current = makeStatus({ check_id: 'c-both', state: 'sent_to_cloud', trigger: 'T5', by_guardian: true });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });

    expect(await screen.findByText('Your guardian asked for a check · Sent to cloud AI.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenCalledTimes(2);
    expect(notifySpy).toHaveBeenLastCalledWith({
      message: 'Your guardian asked for a check · Sent to cloud AI.',
      tone: 'info',
    });
  });

  it('announces new verdicts with the matching tone and reason text', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    let current = makeStatus();
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(current)));

    const { queryClient } = renderHost(true);
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    expect(notifySpy).not.toHaveBeenCalled();

    current = makeStatus({ last: makeVerdict({ check_id: 'v1', label: 'WRITING', tier: 2 }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Check result: Writing.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({ message: 'Check result: Writing.', tone: 'success' });

    current = makeStatus({ last: makeVerdict({ check_id: 'v2', label: 'PHONE_IN_USE', tier: 2 }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Check result: Phone in use.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({ message: 'Check result: Phone in use.', tone: 'warning' });

    current = makeStatus({ last: makeVerdict({ check_id: 'v3', label: 'UNCLEAR', reason: 'camera_dark', tier: 2 }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText("Check result: Camera couldn't see.")).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({ message: "Check result: Camera couldn't see.", tone: 'info' });
  });

  it('does not replay an existing last verdict already present on initial mount', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    const initial = makeStatus({ last: makeVerdict({ check_id: 'v-old', label: 'WRITING', tier: 2 }) });
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(initial)));

    renderHost(true);
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));

    expect(notifySpy).not.toHaveBeenCalled();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('still tells the student about fast-completed Peek and tier-3 cloud checks missed between polls', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    let current = makeStatus();
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(current)));

    const { queryClient } = renderHost(true);
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));

    current = makeStatus({ last: makeVerdict({ check_id: 'v-peek', cmd_id: 'cmd-1', tier: 2, label: 'READING' }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Guardian check: Reading.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({ message: 'Guardian check: Reading.', tone: 'success' });

    current = makeStatus({ last: makeVerdict({ check_id: 'v-cloud', cmd_id: null, tier: 3, label: 'SCREEN_WORK' }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Cloud AI check: On a screen.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({ message: 'Cloud AI check: On a screen.', tone: 'info' });

    current = makeStatus({ last: makeVerdict({ check_id: 'v-both', cmd_id: 'cmd-2', tier: 3, label: 'OTHER' }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Guardian check (cloud AI): Off task.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({ message: 'Guardian check (cloud AI): Off task.', tone: 'warning' });
  });

  it('ignores invalid payloads like [] and does nothing when disabled', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    const fetchMock = vi.fn(async () => Response.json([]));
    vi.stubGlobal('fetch', fetchMock);

    const { queryClient, rerender } = renderHost(true);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(notifySpy).not.toHaveBeenCalled();

    rerender(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <CheckToastHost enabled={false} />
        </ToastProvider>
      </QueryClientProvider>,
    );
    expect(notifySpy).not.toHaveBeenCalled();

    // When disabled, a separate mount with enabled={false} does not even poll.
    fetchMock.mockClear();
    renderHost(false);
    await act(async () => {
      await Promise.resolve();
    });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(notifySpy).not.toHaveBeenCalled();
  });
});
