export type ToastTone = 'danger' | 'warning' | 'info' | 'success';

export type ToastId = string | number;

export interface ToastOptions {
  /** One sentence: what happened and what to do. */
  message: string;
  /** Defaults to 'danger'. */
  tone?: ToastTone;
  /** At most one action (Retry, Try again). A toast with an action stays until used or dismissed. */
  actionLabel?: string;
  onAction?: () => void;
  /** Optional stable ID for deduplication or targeted dismissal. */
  id?: ToastId;
}

export type ToastItem = Pick<ToastOptions, 'message' | 'actionLabel' | 'onAction'> & {
  id: ToastId;
  tone: ToastTone;
};

/** How long a toast without an action stays on screen. */
export const TOAST_DURATION_MS = 6000;
