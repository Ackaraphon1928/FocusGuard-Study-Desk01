import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ConfirmDialog } from './ConfirmDialog';

describe('ConfirmDialog & Modal', () => {
  it('blocks cancel and header close while busy, but still syncs if the native dialog force-closes', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <ConfirmDialog
        open
        busy
        title="Cancel this assignment?"
        description="Cannot be undone."
        confirmLabel="Cancel assignment"
        onConfirm={vi.fn()}
        onClose={onClose}
      />,
    );

    const dialog = screen.getByRole('dialog');
    expect(screen.getByRole('button', { name: 'Close Cancel this assignment?' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Keep it' })).toBeDisabled();

    fireEvent(dialog, new Event('cancel', { cancelable: true }));
    expect(onClose).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Close Cancel this assignment?' }));
    expect(onClose).not.toHaveBeenCalled();

    // Browser-forced close while open is still true keeps parent state in sync.
    fireEvent(dialog, new Event('close'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('calls onClose once when closing normally via Escape', () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <ConfirmDialog
        open
        title="Cancel this assignment?"
        description="Cannot be undone."
        confirmLabel="Cancel assignment"
        onConfirm={vi.fn()}
        onClose={() => {
          onClose();
          rerender(
            <ConfirmDialog
              open={false}
              title="Cancel this assignment?"
              description="Cannot be undone."
              confirmLabel="Cancel assignment"
              onConfirm={vi.fn()}
              onClose={onClose}
            />,
          );
        }}
      />,
    );

    fireEvent(screen.getByRole('dialog'), new Event('cancel', { cancelable: true }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
