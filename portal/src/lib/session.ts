import type { Auth } from './auth';
import { configurePortalClient } from './api';

const listeners = new Set<() => void>();

/** Subscribe to "the session could not be renewed". Returns an unsubscribe. */
export function onSessionLost(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Wire the generated client to this sign-in provider: bearer token, one refresh on 401, then sign out. */
export function connectSession(auth: Auth): void {
  configurePortalClient(() => auth.token(), {
    refresh: () => auth.refresh(),
    onSessionLost: () => {
      auth.signOut();
      listeners.forEach(listener => listener());
    },
  });
}

export const SESSION_LOST_MESSAGE = 'Signed out. Sign in again to keep watching.';

/** The only redirect target a sign-in link may carry: a path inside the Portal. */
export function safeNext(next: string | null): string {
  return next && next.startsWith('/') && !next.startsWith('//') ? next : '/';
}
