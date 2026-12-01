import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { dismissToast, notify, notifyError, notifySuccess, TOAST_DURATION_MS } from '../../lib/toast';
import { ToastProvider } from './Toast';

describe('Portal Toast', () => {
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); });
  afterEach(() => { vi.useRealTimers(); });

  it('renders notifyError with role="alert" and auto-dismisses after TOAST_DURATION_MS when it has no action', async () => {
    render(<ToastProvider />);
    act(() => { notifyError('Couldn’t save. Try again in a moment.'); });
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t save.');
    act(() => { vi.advanceTimersByTime(TOAST_DURATION_MS - 100); });
    expect(screen.getByRole('alert')).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(400); });
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it('renders notifySuccess and info/warning notify tones with role="status"', async () => {
    render(<ToastProvider />);
    act(() => { notifySuccess('Saved.'); });
    expect(await screen.findByRole('status')).toHaveTextContent('Saved.');

    act(() => { notify({ message: 'Assignment cancelled.', tone: 'info' }); });
    await waitFor(() => expect(screen.getByText('Assignment cancelled.').closest('[role]')).toHaveAttribute('role', 'status'));

    act(() => { notify({ message: 'Desk offline.', tone: 'warning' }); });
    await waitFor(() => expect(screen.getByText('Desk offline.').closest('[role]')).toHaveAttribute('role', 'status'));
  });

  it('stays past TOAST_DURATION_MS * 3 when it has an action, invokes onAction once, and dismisses', async () => {
    const onAction = vi.fn();
    render(<ToastProvider />);
    act(() => { notifyError('Save failed.', { label: 'Try again', onAction }); });
    await screen.findByRole('alert');
    act(() => { vi.advanceTimersByTime(TOAST_DURATION_MS * 3); });
    const retry = screen.getByRole('button', { name: 'Try again' });
    await userEvent.click(retry, { advanceTimers: vi.advanceTimersByTime });
    expect(onAction).toHaveBeenCalledOnce();
    act(() => { vi.advanceTimersByTime(300); });
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it('dismisses via the Dismiss button and dismissToast(id)', async () => {
    render(<ToastProvider />);
    let firstId: string | number = '';
    act(() => {
      firstId = notifyError('First problem.');
      notify({ message: 'Second thing.', tone: 'info' });
    });
    expect(await screen.findByText('First problem.')).toBeInTheDocument();
    expect(await screen.findByText('Second thing.')).toBeInTheDocument();

    act(() => { dismissToast(firstId); });
    act(() => { vi.advanceTimersByTime(300); });
    await waitFor(() => expect(screen.queryByText('First problem.')).not.toBeInTheDocument());
    expect(screen.getByText('Second thing.')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }), { advanceTimers: vi.advanceTimersByTime });
    act(() => { vi.advanceTimersByTime(300); });
    await waitFor(() => expect(screen.queryByText('Second thing.')).not.toBeInTheDocument());
  });

  it('does not dismiss on Escape when focus is in an outside input', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(
      <>
        <input aria-label="Outside input" />
        <ToastProvider />
      </>,
    );
    act(() => { notifyError('Save failed.', { label: 'Retry', onAction: vi.fn() }); });
    await screen.findByRole('alert');

    screen.getByLabelText('Outside input').focus();
    await user.keyboard('{Escape}');
    expect(screen.getByRole('alert')).toHaveTextContent('Save failed.');
  });

  it('uses route-aware bottom offsets inside a router', async () => {
    const { unmount } = render(
      <MemoryRouter initialEntries={['/sign-in']}>
        <ToastProvider />
      </MemoryRouter>,
    );
    act(() => { notify({ message: 'Signed out.', tone: 'info' }); });
    const signInToast = await screen.findByRole('status');
    const signInList = signInToast.closest('ol');
    expect(signInList?.style.getPropertyValue('--offset-bottom')).toBe('calc(1.5rem + env(safe-area-inset-bottom, 0px))');
    unmount();

    act(() => { dismissToast(); });
    render(
      <MemoryRouter initialEntries={['/rules']}>
        <ToastProvider />
      </MemoryRouter>,
    );
    act(() => { notify({ message: 'Rules saved.', tone: 'success' }); });
    const rulesToast = await screen.findByRole('status');
    const rulesList = rulesToast.closest('ol');
    expect(rulesList?.style.getPropertyValue('--offset-bottom')).toBe('var(--toast-bottom)');
  });

  it('deduplicates identical toasts while stacking distinct messages', async () => {
    render(<ToastProvider />);
    const onAction = vi.fn();
    act(() => {
      notifyError('Boom', { label: 'Retry', onAction });
      notifyError('Boom', { label: 'Retry', onAction });
    });
    expect(await screen.findAllByRole('alert')).toHaveLength(1);

    act(() => { notifyError('Boom', { label: 'Retry', onAction }); });
    act(() => { vi.advanceTimersByTime(0); });
    expect(screen.getAllByRole('alert')).toHaveLength(1);

    act(() => {
      notifyError('First.');
      notifyError('Second.');
    });
    await waitFor(() => expect(screen.getByText('First.')).toBeInTheDocument());
    await waitFor(() => expect(screen.getByText('Second.')).toBeInTheDocument());
    expect(screen.getAllByRole('alert')).toHaveLength(3);
  });
});
