import { Button, Modal } from './ui';

/** A destructive confirmation: a dialog with a plain question and two buttons. */
export function ConfirmDialog({ open, title, description, confirmLabel, cancelLabel = 'Keep it', busy, onConfirm, onClose }: {
  open: boolean; title: string; description: string; confirmLabel: string; cancelLabel?: string; busy?: boolean; onConfirm: () => void; onClose: () => void;
}) {
  return <Modal open={open} onClose={() => { if (!busy) onClose(); }} title={title} description={description} className="max-w-md">
    <div className="flex flex-wrap justify-end gap-2">
      <Button variant="secondary" disabled={busy} onClick={onClose}>{cancelLabel}</Button>
      <Button variant="danger" disabled={busy} onClick={onConfirm}>{confirmLabel}</Button>
    </div>
  </Modal>;
}
