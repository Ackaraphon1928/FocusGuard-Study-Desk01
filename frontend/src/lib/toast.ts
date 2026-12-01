import { useSyncExternalStore } from 'react';

export type ToastTone = 'danger' | 'warning' | 'info' | 'success';

export interface ToastOptions {
  /** One sentence: what happened and what to do. */
  message: string;
  /** Defaults to 'danger'. */
  tone?: ToastTone;
  /** At most one action (Retry, Try again). A toast with an action stays until used or dismissed. */
  actionLabel?: string;
  onAction?: () => void;
}

export interface ToastItem extends ToastOptions { id: number; tone: ToastTone }

/** How long a toast without an action stays on screen. */
export const TOAST_DURATION_MS = 6000;

// A module-level store, so non-component code (query callbacks, event handlers) can raise a toast.
// One toast at a time: a new one replaces the old.
let current: ToastItem | null = null;
let nextId = 1;
const listeners = new Set<() => void>();

function emit() { listeners.forEach(listener => listener()); }

export function notify(options: ToastOptions): void {
  current = { ...options, tone: options.tone ?? 'danger', id: nextId++ };
  emit();
}

/** The common case: an error with an optional retry. */
export function notifyError(message: string, action?: { label: string; onAction: () => void }): void {
  notify({ message, tone: 'danger', actionLabel: action?.label, onAction: action?.onAction });
}

/** Positive confirmation for completed actions. */
export function notifySuccess(message: string): void {
  notify({ message, tone: 'success' });
}

export function getCurrentToast(): ToastItem | null {
  return current;
}

export function dismissToast(id?: number): void {
  if (current && (id === undefined || current.id === id)) { current = null; emit(); }
}

export function useCurrentToast(): ToastItem | null {
  return useSyncExternalStore(
    listener => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    () => current,
    () => current,
  );
}

/** Same functions as the module exports; handy for components that prefer a hook. */
export function useToast() {
  return { notify, notifyError, notifySuccess, dismiss: dismissToast };
}
