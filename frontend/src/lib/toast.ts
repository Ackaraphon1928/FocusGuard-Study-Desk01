import { createElement } from 'react';
import { toast as sonnerToast } from 'sonner';
import { Toast } from '../components/console/ToastView';
import {
  TOAST_DURATION_MS,
  type ToastId,
  type ToastItem,
  type ToastOptions,
  type ToastTone,
} from './toast-types';

export { TOAST_DURATION_MS, type ToastId, type ToastItem, type ToastOptions, type ToastTone };

export function notify(options: ToastOptions): ToastId {
  const tone: ToastTone = options.tone ?? 'danger';
  const id = options.id ?? `${tone}:${options.message}`;
  return sonnerToast.custom(
    toastId =>
      createElement(Toast, {
        toast: {
          message: options.message,
          tone,
          actionLabel: options.actionLabel,
          onAction: options.onAction,
        },
        onDismiss: () => sonnerToast.dismiss(toastId),
      }),
    {
      id,
      duration: options.actionLabel ? Infinity : TOAST_DURATION_MS,
    },
  );
}

/** The common case: an error with an optional retry. */
export function notifyError(message: string, action?: { label: string; onAction: () => void }): ToastId {
  return notify({ message, tone: 'danger', actionLabel: action?.label, onAction: action?.onAction });
}

/** Positive confirmation for completed actions. */
export function notifySuccess(message: string): ToastId {
  return notify({ message, tone: 'success' });
}

export function dismissToast(id?: ToastId): void {
  sonnerToast.dismiss(id);
}

/** Same functions as the module exports; handy for components that prefer a hook. */
export function useToast() {
  return { notify, notifyError, notifySuccess, dismiss: dismissToast };
}
