import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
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
  afterEach(() => {
    vi.useRealTimers();
  });

  it('announces guardian Peek once across repeated 1s polls', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    const payload = makeStatus({ check_id: 'c-peek', state: 'checking', trigger: 'T5', by_guardian: true });
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(payload)));

    const { queryClient } = renderHost(true);

    expect(await screen.findByText('Your guardian asked for a check.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenCalledTimes(1);
    expect(notifySpy).toHaveBeenCalledWith({
      id: 'check:c-peek',
      message: 'Your guardian asked for a check.',
      tone: 'info',
    });

    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });

    expect(notifySpy).toHaveBeenCalledTimes(1);
  });

  it('updates a single check toast in place across checking (by_guardian) -> sent_to_cloud -> verdict and keeps Guardian check:', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    let current = makeStatus({ check_id: 'c-flow', state: 'checking', trigger: 'T5', by_guardian: true });
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(current)));

    const { queryClient } = renderHost(true);

    expect(await screen.findByText('Your guardian asked for a check.')).toBeInTheDocument();
    expect(screen.getAllByRole('status')).toHaveLength(1);

    current = makeStatus({ check_id: 'c-flow', state: 'sent_to_cloud', trigger: 'T5', by_guardian: true });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Your guardian asked for a check · Sent to cloud AI.')).toBeInTheDocument();
    expect(screen.getAllByRole('status')).toHaveLength(1);
    expect(screen.queryByText('Your guardian asked for a check.')).not.toBeInTheDocument();

    current = makeStatus({
      check_id: null,
      state: 'idle',
      trigger: null,
      by_guardian: false,
      last: makeVerdict({ check_id: 'c-flow', cmd_id: 'cmd-flow', tier: 3, label: 'WRITING' }),
    });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Guardian check: Writing.')).toBeInTheDocument();
    expect(screen.getAllByRole('status')).toHaveLength(1);
    expect(notifySpy).toHaveBeenLastCalledWith({
      id: 'check:c-flow',
      message: 'Guardian check: Writing.',
      tone: 'success',
    });
  });

  it('announces Sent to cloud AI once across repeated polls and handles combined by_guardian + sent_to_cloud', async () => {
    const notifySpy = vi.spyOn(toastModule, 'notify');
    let current = makeStatus({ check_id: 'c-cloud', state: 'sent_to_cloud', trigger: 'T4', by_guardian: false });
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(current)));

    const { queryClient } = renderHost(true);
    expect(await screen.findByText('Sent to cloud AI.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenCalledTimes(1);
    expect(notifySpy).toHaveBeenLastCalledWith({
      id: 'check:c-cloud',
      message: 'Sent to cloud AI.',
      tone: 'info',
    });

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
      id: 'check:c-both',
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
    expect(notifySpy).toHaveBeenLastCalledWith({ id: 'check:v1', message: 'Check result: Writing.', tone: 'success' });

    current = makeStatus({ last: makeVerdict({ check_id: 'v2', label: 'PHONE_IN_USE', tier: 2 }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Check result: Phone in use.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({ id: 'check:v2', message: 'Check result: Phone in use.', tone: 'warning' });

    current = makeStatus({ last: makeVerdict({ check_id: 'v3', label: 'UNCLEAR', reason: 'camera_dark', tier: 2 }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText("Check result: Camera couldn't see.")).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({
      id: 'check:v3',
      message: "Check result: Camera couldn't see.",
      tone: 'info',
    });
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
    expect(notifySpy).toHaveBeenLastCalledWith({ id: 'check:v-peek', message: 'Guardian check: Reading.', tone: 'success' });

    current = makeStatus({ last: makeVerdict({ check_id: 'v-cloud', cmd_id: null, tier: 3, label: 'SCREEN_WORK' }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Cloud AI check: On a screen.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({ id: 'check:v-cloud', message: 'Cloud AI check: On a screen.', tone: 'info' });

    current = makeStatus({ last: makeVerdict({ check_id: 'v-both', cmd_id: 'cmd-2', tier: 3, label: 'OTHER' }) });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getCurrentCheckQueryKey() });
    });
    expect(await screen.findByText('Guardian check (cloud AI): Off task.')).toBeInTheDocument();
    expect(notifySpy).toHaveBeenLastCalledWith({
      id: 'check:v-both',
      message: 'Guardian check (cloud AI): Off task.',
      tone: 'warning',
    });
  });

  it('ignores stale cached checking (by_guardian) across enabled true -> false -> true until a new fetch completes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const notifySpy = vi.spyOn(toastModule, 'notify');
    let resolveNextFetch: ((value: Response) => void) | null = null;
    const fetchMock = vi.fn(() => new Promise<Response>(resolve => {
      resolveNextFetch = resolve;
    }));
    vi.stubGlobal('fetch', fetchMock);

    const { queryClient, rerender } = renderHost(true);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    await act(async () => {
      resolveNextFetch?.(Response.json(makeStatus()));
    });
    expect(notifySpy).not.toHaveBeenCalled();

    // Disable polling and put a stale checking (by_guardian) snapshot in React Query's cache.
    rerender(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <CheckToastHost enabled={false} />
        </ToastProvider>
      </QueryClientProvider>,
    );
    act(() => {
      vi.advanceTimersByTime(1000);
      queryClient.setQueryData(
        getCurrentCheckQueryKey(),
        makeStatus({ check_id: 'c-stale', state: 'checking', trigger: 'T5', by_guardian: true }),
      );
    });

    // Re-enable before the fresh fetch settles: stale cached Peek must NOT toast.
    rerender(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <CheckToastHost enabled />
        </ToastProvider>
      </QueryClientProvider>,
    );
    expect(notifySpy).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await act(async () => {
      resolveNextFetch?.(Response.json(makeStatus()));
    });
    expect(notifySpy).not.toHaveBeenCalled();
  });

  it('keeps polling an in-flight check after enabled flips true -> false until idle and announces its verdict', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const notifySpy = vi.spyOn(toastModule, 'notify');
    let current = makeStatus({ check_id: 'c-finishing', state: 'checking', trigger: 'T5', by_guardian: true });
    const fetchMock = vi.fn(async () => Response.json(current));
    vi.stubGlobal('fetch', fetchMock);

    const { queryClient, rerender } = renderHost(true);
    expect(await screen.findByText('Your guardian asked for a check.')).toBeInTheDocument();

    // Assignment ends while c-finishing is still open.
    rerender(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <CheckToastHost enabled={false} />
        </ToastProvider>
      </QueryClientProvider>,
    );

    const callsBeforeFinish = fetchMock.mock.calls.length;
    current = makeStatus({
      check_id: null,
      state: 'idle',
      trigger: null,
      by_guardian: false,
      last: makeVerdict({ check_id: 'c-finishing', cmd_id: 'cmd-fin', label: 'WRITING', tier: 2 }),
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
    });

    expect(fetchMock.mock.calls.length).toBeGreaterThan(callsBeforeFinish);
    expect(await screen.findByText('Guardian check: Writing.')).toBeInTheDocument();
    expect(screen.getAllByRole('status')).toHaveLength(1);
    expect(notifySpy).toHaveBeenLastCalledWith({
      id: 'check:c-finishing',
      message: 'Guardian check: Writing.',
      tone: 'success',
    });

    // Polling stops once idle arrived and enabled is false.
    const callsAfterFinish = fetchMock.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    expect(fetchMock).toHaveBeenCalledTimes(callsAfterFinish);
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

    fetchMock.mockClear();
    renderHost(false);
    await act(async () => {
      await Promise.resolve();
    });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(notifySpy).not.toHaveBeenCalled();
  });
});
