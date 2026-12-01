import { CheckCircle2, CircleAlert, Info, TriangleAlert, X } from 'lucide-react';
import type { ToastItem, ToastTone } from '../../lib/toast-types';
import { cx } from './cx';

const icons = { danger: CircleAlert, warning: TriangleAlert, info: Info, success: CheckCircle2 } as const;
const iconTone: Record<ToastTone, string> = { danger: 'text-danger-ink', warning: 'text-warning-ink', info: 'text-info-ink', success: 'text-pine' };

/** The toast itself (presentational). Raise one with `notify` / `notifyError` / `notifySuccess` from lib/toast. */
export function Toast({ toast, onDismiss }: { toast: Pick<ToastItem, 'message' | 'tone' | 'actionLabel' | 'onAction'>; onDismiss: () => void }) {
  const Icon = icons[toast.tone];
  return <div role={toast.tone === 'danger' ? 'alert' : 'status'} className="pointer-events-auto box-border flex min-h-13 w-full max-w-110 animate-[ps-toast-in_180ms_cubic-bezier(0.2,0.8,0.2,1)] items-center gap-3 rounded-xl border border-line bg-surface py-2 pr-2 pl-4 text-sm leading-5 text-ink shadow-dialog">
    <Icon aria-hidden className={cx('size-[18px] shrink-0', iconTone[toast.tone])} />
    <span className="flex-1 py-1.5">{toast.message}</span>
    {toast.actionLabel && <button type="button" onClick={() => { toast.onAction?.(); onDismiss(); }} className="inline-grid min-h-11 shrink-0 place-items-center rounded-lg px-3 text-sm font-semibold text-pine hover:bg-sage-light">{toast.actionLabel}</button>}
    <button type="button" aria-label="Dismiss" onClick={onDismiss} className="inline-grid size-11 shrink-0 place-items-center rounded-lg text-muted-strong hover:bg-sage-light"><X aria-hidden className="size-4" /></button>
  </div>;
}
