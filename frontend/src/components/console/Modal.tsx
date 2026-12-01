import { useEffect, useId, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { cx } from './cx';

/** A native <dialog> with focus trap, Escape and backdrop click. Use only for tasks that need interruption. */
export function Modal({ open, onClose, title, description, children, className, drawer = false, dismissible = true }: { open: boolean; onClose: () => void; title: string; description?: string; children: ReactNode; className?: string; drawer?: boolean; dismissible?: boolean }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    else if (!open && dialog.open) dialog.close();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = previous; };
  }, [open]);

  return <dialog ref={dialogRef} aria-labelledby={titleId} aria-describedby={description ? descriptionId : undefined}
    onCancel={(event) => { event.preventDefault(); if (dismissible) onClose(); }}
    onClose={() => { if (open) onClose(); }}
    onClick={(event) => {
      if (!dismissible || event.target !== event.currentTarget) return;
      const rect = event.currentTarget.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onClose();
    }}
    className={cx(
      drawer ? 'fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-dvh w-lg max-w-full rounded-l-2xl' : 'm-auto max-h-[90dvh] w-2xl max-w-[calc(100%-2rem)] rounded-2xl',
      'overflow-y-auto border border-line bg-surface p-6 text-ink shadow-dialog backdrop:bg-ink/40 sm:p-8',
      className,
    )}>
    <div className="mb-5 flex items-start justify-between gap-4">
      <div><h2 id={titleId} className="text-xl font-semibold tracking-tight">{title}</h2>{description && <p id={descriptionId} className="mt-3 text-sm leading-7 text-muted-strong">{description}</p>}</div>
      <button type="button" aria-label={`Close ${title}`} disabled={!dismissible} onClick={onClose} className="-mt-1 -mr-2 grid size-11 shrink-0 place-items-center rounded-lg text-muted-strong hover:bg-sage-light disabled:cursor-not-allowed disabled:opacity-50"><X aria-hidden className="size-5" /></button>
    </div>
    {open ? children : null}
  </dialog>;
}
