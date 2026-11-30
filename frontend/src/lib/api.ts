import type { DataMode } from './types';
import { client } from '../client/client.gen';

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

let interceptorInstalled = false;

/** Configure the generated client for this dashboard's origin and error format. */
export function configureClient(): void {
  client.setConfig({ baseUrl: window.location.origin, cache: 'no-store' });
  if (interceptorInstalled) return;
  client.interceptors.error.use((error, response) => {
    if (!response || response.ok) return error;
    let message = `Request failed (${response.status})`;
    if (error && typeof error === 'object' && 'detail' in error) {
      const detail = error.detail;
      message = typeof detail === 'string' ? detail : JSON.stringify(detail);
    }
    return new ApiError(message, response.status);
  });
  interceptorInstalled = true;
}

// Non-JSON endpoints stay outside the generated client: this CSV download,
// the MJPEG preview, and the /api/live and /api/vision/pc-camera WebSockets.
export function exportUrl(kind: 'history' | 'sessions' | 'events', mode: DataMode, minutes = 1440): string {
  return `/api/export?${new URLSearchParams({ kind, mode, minutes: String(minutes) })}`;
}
