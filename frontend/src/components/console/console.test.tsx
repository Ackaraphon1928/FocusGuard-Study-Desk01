import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Thermometer } from 'lucide-react';
import { notify, notifyError, TOAST_DURATION_MS } from '../../lib/toast';
import type { Posture } from '../../lib/types';
import { DeviceRow, ErrorNotice, Modal, PostureChip, ReadingTile, ReminderCard, ToastProvider } from '.';

describe('ReadingTile', () => {
  it('reads "No reading" for missing data, never 0', () => {
    render(<ReadingTile label="Temperature" value={null} unit="°C" icon={Thermometer} />);
    expect(screen.getByText('No reading')).toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
    expect(screen.queryByText('°C')).not.toBeInTheDocument();
  });

  it('shows a value with its unit and hint', () => {
    render(<ReadingTile label="Noise" value={-49.8} unit="dBFS" hint="Relative level" />);
    expect(screen.getByText('-49.8')).toBeInTheDocument();
    expect(screen.getByText('dBFS')).toBeInTheDocument();
    expect(screen.getByText('Relative level')).toBeInTheDocument();
  });

  it('treats NaN like a missing value, and a real zero as a value', () => {
    const { rerender } = render(<ReadingTile label="Humidity" value={Number.NaN} />);
    expect(screen.getByText('No reading')).toBeInTheDocument();
    rerender(<ReadingTile label="Humidity" value={0} />);
    expect(screen.getByText('0')).toBeInTheDocument();
  });
});

describe('PostureChip', () => {
  it('uses plain words for all six labels', () => {
    const words: Record<Posture, string> = { GOOD: 'Good posture', SLOUCH: 'Slouching', LEAN_FORWARD: 'Leaning forward', LEAN_LEFT_RIGHT: 'Leaning to the side', NO_PERSON: 'Nobody in view', UNKNOWN: 'Not sure right now' };
    for (const [label, text] of Object.entries(words)) {
      const { unmount } = render(<PostureChip label={label as Posture} />);
      expect(screen.getByText(text)).toBeInTheDocument();
      unmount();
    }
  });

  it('keeps UNKNOWN neutral and hides its confidence', () => {
    render(<PostureChip label="UNKNOWN" confidence={0.9} />);
    const chip = screen.getByText('Not sure right now');
    expect(chip.className).toContain('text-neutral-ink');
    expect(chip.className).not.toContain('warning');
    expect(screen.queryByText('90%')).not.toBeInTheDocument();
  });

  it('shows confidence as a percent for a real posture', () => {
    render(<PostureChip label="SLOUCH" confidence={0.874} />);
    expect(screen.getByText('87%')).toBeInTheDocument();
  });
});

describe('DeviceRow and ErrorNotice', () => {
  it('shows status word, detail and hint', () => {
    render(<DeviceRow icon={Thermometer} name="Smart Chair" status="error" detail="No data for 5 min" hint="Check the chair battery." />);
    expect(screen.getByText('Not reporting')).toBeInTheDocument();
    expect(screen.getByText('No data for 5 min')).toBeInTheDocument();
    expect(screen.getByText('Check the chair battery.')).toBeInTheDocument();
  });

  it('renders nothing without content, and an error message from an Error', () => {
    const { container, rerender } = render(<ErrorNotice />);
    expect(container).toBeEmptyDOMElement();
    rerender(<ErrorNotice tone="danger" error={new Error('Disk full')} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Disk full');
  });
});

describe('ReminderCard', () => {
  it('is a polite live region with a default "Got it" action', async () => {
    const onAction = vi.fn();
    const onSecondary = vi.fn();
    render(<ReminderCard kind="break" title="Time for a break" body="Stand up." onAction={onAction} secondaryLabel="Not now" onSecondary={onSecondary} />);
    expect(screen.getByRole('status')).toHaveAttribute('aria-live', 'polite');
    await userEvent.click(screen.getByRole('button', { name: 'Got it' }));
    await userEvent.click(screen.getByRole('button', { name: 'Not now' }));
    expect(onAction).toHaveBeenCalledOnce();
    expect(onSecondary).toHaveBeenCalledOnce();
  });
});

describe('Toast', () => {
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); });
  afterEach(() => { vi.useRealTimers(); });

  it('hides itself after 6 seconds when it has no action', () => {
    render(<ToastProvider />);
    act(() => notifyError('Couldn’t save. Check the desk and try again.'));
    expect(screen.getByRole('alert')).toHaveTextContent('Couldn’t save');
    act(() => { vi.advanceTimersByTime(TOAST_DURATION_MS - 100); });
    expect(screen.getByRole('alert')).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(200); });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('stays while it has an action, runs it once and closes', async () => {
    const onAction = vi.fn();
    render(<ToastProvider />);
    act(() => notifyError('Upload failed.', { label: 'Retry', onAction }));
    act(() => { vi.advanceTimersByTime(TOAST_DURATION_MS * 3); });
    const retry = screen.getByRole('button', { name: 'Retry' });
    await userEvent.click(retry, { advanceTimers: vi.advanceTimersByTime });
    expect(onAction).toHaveBeenCalledOnce();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows one toast at a time, uses role=status for non-danger tones and can be dismissed', async () => {
    render(<ToastProvider />);
    act(() => notifyError('First problem.'));
    act(() => notify({ message: 'Second thing.', tone: 'info' }));
    expect(screen.queryByText('First problem.')).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Second thing.');
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }), { advanceTimers: vi.advanceTimersByTime });
    expect(screen.queryByText('Second thing.')).not.toBeInTheDocument();
  });

  it('only dismisses on Escape when focus is inside the toast viewport', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(
      <>
        <input aria-label="Outside field" />
        <ToastProvider />
      </>,
    );
    act(() => notifyError('Upload failed.', { label: 'Retry', onAction: vi.fn() }));
    const outside = screen.getByLabelText('Outside field');
    outside.focus();
    await user.keyboard('{Escape}');
    expect(screen.getByRole('alert')).toHaveTextContent('Upload failed.');

    screen.getByRole('button', { name: 'Retry' }).focus();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

describe('Modal', () => {
  it('calls onClose once on cancel and syncs if the native dialog closes while open', () => {
    const onClose = vi.fn();
    function Harness() {
      const [open, setOpen] = useState(true);
      return (
        <Modal open={open} onClose={() => { onClose(); setOpen(false); }} title="Confirm">
          <p>Body</p>
        </Modal>
      );
    }
    render(<Harness />);
    const dialog = screen.getByRole('dialog');
    fireEvent(dialog, new Event('cancel', { cancelable: true }));
    expect(onClose).toHaveBeenCalledTimes(1);

    const forceClose = vi.fn();
    render(
      <Modal open onClose={forceClose} dismissible={false} title="Busy">
        <p>Working</p>
      </Modal>,
    );
    const dialogs = screen.getAllByRole('dialog');
    const busyDialog = dialogs[dialogs.length - 1]!;
    fireEvent(busyDialog, new Event('cancel', { cancelable: true }));
    expect(forceClose).not.toHaveBeenCalled();

    // Native forced close (e.g. second Escape in close-watcher) still notifies parent while open is true.
    fireEvent(busyDialog, new Event('close'));
    expect(forceClose).toHaveBeenCalledTimes(1);
  });
});
