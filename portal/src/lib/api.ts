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

/** Point the generated client at the Portal API and attach the guardian's ID token to every request. */
export function configurePortalClient(getToken: () => Promise<string | null>): void {
  client.setConfig({ baseUrl: readConfig().apiUrl, cache: 'no-store' });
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
  notifyError(errorText(error), action);
}
