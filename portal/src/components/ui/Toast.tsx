import { useEffect, useState, type ReactNode } from 'react';
import { CheckCircle2, CircleAlert, Info, TriangleAlert, X } from 'lucide-react';
import { useInRouterContext, useLocation } from 'react-router-dom';
import { TOAST_DURATION_MS, dismissToast, useCurrentToast, type ToastItem, type ToastTone } from '../../lib/toast';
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

function ToastViewport({ toast, bottom }: { toast: ToastItem | null; bottom: string }) {
  const id = toast?.id;
  const hasAction = Boolean(toast?.actionLabel);
  const [pausedId, setPausedId] = useState<number | null>(null);
  const paused = id !== undefined && pausedId === id;

  useEffect(() => {
    if (id === undefined || hasAction || paused) return;
    const timer = setTimeout(() => dismissToast(id), TOAST_DURATION_MS);
    return () => clearTimeout(timer);
  }, [id, hasAction, paused]);

  useEffect(() => {
    if (id === undefined) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || document.querySelector('dialog[open]')) return;
      dismissToast(id);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [id]);

  return <div
    aria-live="polite"
    aria-atomic="true"
    onMouseEnter={() => { if (id !== undefined) setPausedId(id); }}
    onMouseLeave={() => setPausedId(null)}
    onFocusCapture={() => { if (id !== undefined) setPausedId(id); }}
    onBlurCapture={() => setPausedId(null)}
    className="pointer-events-none fixed inset-x-4 z-60 grid justify-items-center"
    style={{ bottom }}
  >
    {toast && <Toast key={toast.id} toast={toast} onDismiss={() => dismissToast(toast.id)} />}
  </div>;
}

function RouterToastViewport({ toast }: { toast: ToastItem | null }) {
  const { pathname } = useLocation();
  const noTabBar = pathname === '/sign-in' || pathname === '/setup';
  const bottom = noTabBar ? 'calc(1.5rem + env(safe-area-inset-bottom, 0px))' : 'var(--toast-bottom)';
  return <ToastViewport toast={toast} bottom={bottom} />;
}

/** Renders the current toast bottom centre, above the mobile tab bar. Mount once, inside the router. */
export function ToastProvider({ children }: { children?: ReactNode }) {
  const toast = useCurrentToast();
  const inRouter = useInRouterContext();
  return <>
    {children}
    {inRouter ? <RouterToastViewport toast={toast} /> : <ToastViewport toast={toast} bottom="var(--toast-bottom)" />}
  </>;
}
