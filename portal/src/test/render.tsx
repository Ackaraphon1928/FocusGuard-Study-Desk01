import type { ReactElement } from 'react';
import { vi } from 'vitest';
import { render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider } from '../components/AuthProvider';
import { SessionWatcher } from '../components/SessionWatcher';
import { ToastProvider } from '../components/ui';
import type { Auth } from '../lib/auth';
import { createMemoryAuth } from '../lib/auth';
import { connectSession } from '../lib/session';

export function jsonResponse(body: unknown, status = 200): Response {
  if (status === 204) return new Response(null, { status });
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

export interface Call { method: string; path: string; search: string; body: unknown; headers: Headers }

/**
 * Route table for the `fetch` mock: keys are "METHOD /path" (query ignored). A value is a Response,
 * a JSON body (200), or a function of the call. Returns the recorded calls.
 */
export type Routes = Record<string, Response | unknown | ((call: Call) => Response | unknown)>;

export function mockApi(routes: Routes): { calls: Call[] } {
  const calls: Call[] = [];
  vi.stubEnv('VITE_PORTAL_API_URL', 'https://api.example.test');
  vi.stubGlobal('fetch', vi.fn(async (input: Request | string) => {
    const request = input instanceof Request ? input : new Request(input);
    const url = new URL(request.url);
    const text = request.method === 'GET' ? '' : await request.clone().text();
    const call: Call = {
      method: request.method, path: url.pathname, search: url.search,
      body: text ? JSON.parse(text) as unknown : undefined, headers: request.headers,
    };
    calls.push(call);
    const handler = routes[`${call.method} ${call.path}`];
    if (handler === undefined) return jsonResponse({ detail: `No mock for ${call.method} ${call.path}` }, 500);
    const value = typeof handler === 'function' ? (handler as (c: Call) => unknown)(call) : handler;
    return value instanceof Response ? value : jsonResponse(value);
  }));
  return { calls };
}

export function renderWithProviders(
  ui: ReactElement,
  { route = '/', auth = createMemoryAuth({ token: 'tok' }) }: { route?: string; auth?: Auth } = {},
) {
  connectSession(auth);
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  return {
    auth,
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider auth={auth}>
          <MemoryRouter initialEntries={[route]}>
            <ToastProvider>
              <SessionWatcher />
              {ui}
            </ToastProvider>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    ),
  };
}
