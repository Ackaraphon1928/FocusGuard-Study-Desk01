import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { REMINDER_AUTO_DISMISS_MS, ReminderHost } from './ReminderHost';
import { deskKeys } from '../lib/queries';
import type { DeskEvent, DeskState } from '../lib/types';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';

function event(id: string, event_type: string, timestamp = '1970-01-01T00:20:00Z'): DeskEvent {
  return { id, event_type, severity: 'warning', message: 'backend text', timestamp, mode: 'demo', vision_source: 'simulated', vision_input: null };
}

function setup(initial: DeskState) {
  let current = initial;
  const fetchMock = vi.fn(async (...args: [string, RequestInit?]) => {
    void args;
    return Response.json(current);
  });
  vi.stubGlobal('fetch', fetchMock);
  const view = renderWorkspace(<ReminderHost />);
  const push = (next: DeskState) => { current = next; act(() => { view.queryClient.setQueryData(deskKeys.state, next); }); };
  return { ...view, push, fetchMock };
}

describe('ReminderHost', () => {
  it('stays quiet for events that were already there when the page loaded', async () => {
    const state = makeDesk();
    state.events = [event('old', 'POSTURE_WARNING')];
    const { fetchMock } = setup(state);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise(resolve => setTimeout(resolve, 50));
    expect(screen.queryByText('Sit back a little')).not.toBeInTheDocument();
  });

  it('shows a card for a new posture warning and "Got it" dismisses it for good', async () => {
    const state = makeDesk();
    const { push, queryClient } = setup(state);
    await waitFor(() => expect(queryClient.getQueryData(deskKeys.state)).toBeDefined());
    await act(async () => {});
    const next = makeDesk();
    next.events = [event('w1', 'POSTURE_WARNING'), ...state.events];
    push(next);
    expect(await screen.findByText('Sit back a little')).toBeInTheDocument();
    expect(screen.getByText('You’ve been slouching for a while.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(screen.queryByText('Sit back a little')).not.toBeInTheDocument();
    push({ ...next }); // same event comes back on the next poll
    expect(screen.queryByText('Sit back a little')).not.toBeInTheDocument();
  });

  it('shows the newest new reminder, one at a time', async () => {
    const { push, queryClient } = setup(makeDesk());
    await waitFor(() => expect(queryClient.getQueryData(deskKeys.state)).toBeDefined());
    await act(async () => {});
    const next = makeDesk();
    next.events = [event('n', 'NOISE_WARNING', '1970-01-01T00:21:00Z'), event('p', 'POSTURE_WARNING', '1970-01-01T00:20:00Z'), event('s', 'SESSION_STARTED')];
    push(next);
    expect(await screen.findByText('It’s getting loud')).toBeInTheDocument();
    expect(screen.queryByText('Sit back a little')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(await screen.findByText('Sit back a little')).toBeInTheDocument();
  });

  it('offers "Take a break" for a break reminder and calls /api/control', async () => {
    const { push, queryClient, fetchMock } = setup(makeDesk());
    await waitFor(() => expect(queryClient.getQueryData(deskKeys.state)).toBeDefined());
    await act(async () => {});
    const next = makeDesk();
    next.events = [event('b', 'BREAK_REMINDER')];
    push(next);
    await userEvent.click(await screen.findByRole('button', { name: 'Take a break' }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([url]) => url === '/api/control');
      expect(call).toBeDefined();
      expect(JSON.parse(String(call?.[1]?.body))).toEqual({ action: 'break' });
    });
    await waitFor(() => expect(screen.queryByText('Time for a break')).not.toBeInTheDocument());
  });

  it('"Not now" dismisses a break reminder without calling control', async () => {
    const { push, queryClient, fetchMock } = setup(makeDesk());
    await waitFor(() => expect(queryClient.getQueryData(deskKeys.state)).toBeDefined());
    await act(async () => {});
    const next = makeDesk();
    next.events = [event('b', 'BREAK_REMINDER')];
    push(next);
    await userEvent.click(await screen.findByRole('button', { name: 'Not now' }));
    expect(screen.queryByText('Time for a break')).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/control')).toBe(false);
  });
  describe('auto-dismiss', () => {
    async function showNew(type: string) {
      const { push, queryClient } = setup(makeDesk());
      await waitFor(() => expect(queryClient.getQueryData(deskKeys.state)).toBeDefined());
      await act(async () => {});
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const next = makeDesk();
      next.events = [event('a1', type)];
      push(next);
      return push;
    }

    afterEach(() => { vi.useRealTimers(); });

    it('removes an information reminder by itself after the timeout', async () => {
      await showNew('WARM_WARNING');
      expect(await screen.findByText('It’s warm at your desk')).toBeInTheDocument();
      act(() => { vi.advanceTimersByTime(REMINDER_AUTO_DISMISS_MS - 100); });
      expect(screen.getByText('It’s warm at your desk')).toBeInTheDocument();
      act(() => { vi.advanceTimersByTime(200); });
      expect(screen.queryByText('It’s warm at your desk')).not.toBeInTheDocument();
    });

    it('keeps the break reminder until the student decides', async () => {
      await showNew('BREAK_REMINDER');
      expect(await screen.findByText('Time for a break')).toBeInTheDocument();
      act(() => { vi.advanceTimersByTime(REMINDER_AUTO_DISMISS_MS * 3); });
      expect(screen.getByText('Time for a break')).toBeInTheDocument();
    });

    it('pauses while the pointer is on the card and restarts after it leaves', async () => {
      await showNew('NOISE_WARNING');
      const title = await screen.findByText('It’s getting loud');
      const card = title.closest('div.fixed')!;
      act(() => { card.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })); });
      act(() => { vi.advanceTimersByTime(REMINDER_AUTO_DISMISS_MS * 2); });
      expect(screen.getByText('It’s getting loud')).toBeInTheDocument();
      act(() => { card.dispatchEvent(new MouseEvent('mouseout', { bubbles: true })); });
      act(() => { vi.advanceTimersByTime(REMINDER_AUTO_DISMISS_MS + 100); });
      expect(screen.queryByText('It’s getting loud')).not.toBeInTheDocument();
    });
  });
});
