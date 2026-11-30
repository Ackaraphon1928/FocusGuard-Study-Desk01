import { describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { EnforcementAlert } from './EnforcementAlert';
import { deskKeys } from '../lib/queries';
import type { DeskEvent, DeskState } from '../lib/types';
import { makeDesk } from '../test/fixtures';
import { renderWorkspace } from '../test/render';

function event(id: string, event_type: string, message: string): DeskEvent {
  return { id, event_type, severity: 'warning', message, timestamp: '1970-01-01T00:20:00Z', mode: 'hardware', vision_source: 'hardware_camera', vision_input: null };
}

function setup(initial: DeskState) {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json(initial)));
  const view = renderWorkspace(<EnforcementAlert />);
  const push = (next: DeskState) => { act(() => { view.queryClient.setQueryData(deskKeys.state, next); }); };
  return { ...view, push };
}

describe('EnforcementAlert', () => {
  it('shows the alert message for a new enforcement event and dismisses it for good', async () => {
    const { push, queryClient } = setup(makeDesk());
    await waitFor(() => expect(queryClient.getQueryData(deskKeys.state)).toBeDefined());
    await act(async () => {});
    const next = makeDesk();
    next.events = [event('e1', 'ENFORCEMENT_ALERT', 'Phone away, back to the worksheet.')];
    push(next);
    expect(await screen.findByRole('alertdialog')).toBeInTheDocument();
    expect(screen.getByText('Phone away, back to the worksheet.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Okay, back to work' }));
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    push({ ...next });
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
  });

  it('stays quiet for an alert that was already there when the page loaded', async () => {
    const state = makeDesk();
    state.events = [event('old', 'ENFORCEMENT_ALERT', 'Head up, back to work.')];
    const { queryClient } = setup(state);
    await waitFor(() => expect(queryClient.getQueryData(deskKeys.state)).toBeDefined());
    await new Promise(resolve => setTimeout(resolve, 50));
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
  });

  it('ignores other events', async () => {
    const { push, queryClient } = setup(makeDesk());
    await waitFor(() => expect(queryClient.getQueryData(deskKeys.state)).toBeDefined());
    await act(async () => {});
    const next = makeDesk();
    next.events = [event('p', 'POSTURE_WARNING', 'Posture')];
    push(next);
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
  });
});
