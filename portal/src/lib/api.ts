import { client } from '../client/client.gen';
import { readConfig } from './config';
import { notifyError } from './toast';

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

let errorInterceptorInstalled = false;

export interface SessionHooks {
  /** Get a fresh ID token. Resolves false when the session can't be renewed. */
  refresh: () => Promise<boolean>;
  /** Called once when the session can't be renewed, so the app can send the guardian to sign in. */
  onSessionLost: () => void;
}

/**
 * Point the generated client at the Portal API and attach the guardian's ID token to every request.
 * With `hooks`, a 401 refreshes the session once and retries the request once; a failed refresh
 * reports the lost session.
 */
export function configurePortalClient(getToken: () => Promise<string | null>, hooks?: SessionHooks): void {
  let refreshing: Promise<boolean> | null = null;
  const refreshOnce = (): Promise<boolean> => {
    // Simultaneous 401s (two polls, a poll and a click) share one refresh.
    // A failed refresh reports the lost session once, here, not once per waiting request.
    refreshing ??= hooks!.refresh().catch(() => false).then(ok => { if (!ok) hooks!.onSessionLost(); return ok; }).finally(() => { refreshing = null; });
    return refreshing;
  };

  const withRetry = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    // The generated client always passes a Request; anything else goes straight through.
    if (!(input instanceof Request)) return globalThis.fetch(input, init);
    const request = input;
    const spare = request.clone();
    const response = await globalThis.fetch(request);
    if (response.status !== 401 || !hooks) return response;
    if (!(await refreshOnce())) return response;
    const token = await getToken();
    if (token) spare.headers.set('Authorization', `Bearer ${token}`);
    return globalThis.fetch(spare);
  };

  client.setConfig({ baseUrl: readConfig().apiUrl, cache: 'no-store', fetch: withRetry });
  client.interceptors.request.clear();
  client.interceptors.request.use(async (request) => {
    const token = await getToken();
    if (token) request.headers.set('Authorization', `Bearer ${token}`);
    else request.headers.delete('Authorization');
    return request;
  });
  if (errorInterceptorInstalled) return;
  client.interceptors.error.use((error, response) => {
    if (!response || response.ok) return error;
    let message = `Request failed (${response.status})`;
    if (error && typeof error === 'object' && 'detail' in error) {
      const detail = error.detail;
      message = typeof detail === 'string' ? detail : 'Check what you entered and try again.';
    }
    return new ApiError(message, response.status);
  });
  errorInterceptorInstalled = true;
}

const CONNECTION_MESSAGE = "Can't reach ParentSense. Check your connection and try again.";

/** The sentence a guardian reads for an error: the server's message, or a plain fallback. */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return CONNECTION_MESSAGE;
}

/** One-off failures are toasts with at most one action. */
export function toToast(error: unknown, action?: { label: string; onAction: () => void }): void {
  // A 401 that survived the refresh means the guardian is being sent to sign in: no toast on top of that.
  if (error instanceof ApiError && error.status === 401) return;
  notifyError(errorText(error), action);
}
