import { describe, expect, it, vi } from 'vitest';
import { getMe } from '../client';
import { ApiError, configurePortalClient } from './api';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('configurePortalClient', () => {
  it('sends the bearer token to the Portal API base URL', async () => {
    vi.stubEnv('VITE_PORTAL_API_URL', 'https://api.example.test/');
    const fetchMock = vi.fn<(request: Request) => Promise<Response>>(async () => jsonResponse({ user_id: 'u1', households: [] }));
    vi.stubGlobal('fetch', fetchMock);
    configurePortalClient(async () => 't0k');

    const { data } = await getMe();

    expect(data?.user_id).toBe('u1');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const request = fetchMock.mock.calls[0]![0];
    expect(request.url).toBe('https://api.example.test/v1/me');
    expect(request.headers.get('Authorization')).toBe('Bearer t0k');
  });

  it('turns an error response into an ApiError with the server message', async () => {
    vi.stubEnv('VITE_PORTAL_API_URL', 'https://api.example.test');
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'This desk is already paired' }, 409)));
    configurePortalClient(async () => 't0k');

    await expect(getMe({ throwOnError: true })).rejects.toMatchObject({
      name: 'ApiError', status: 409, message: 'This desk is already paired',
    });
    await expect(getMe({ throwOnError: true })).rejects.toBeInstanceOf(ApiError);
  });

  it('sends no Authorization header while signed out', async () => {
    vi.stubEnv('VITE_PORTAL_API_URL', 'https://api.example.test');
    const fetchMock = vi.fn<(request: Request) => Promise<Response>>(async () => jsonResponse({ detail: 'Sign in required' }, 401));
    vi.stubGlobal('fetch', fetchMock);
    configurePortalClient(async () => null);
    await getMe();
    expect(fetchMock.mock.calls[0]![0].headers.has('Authorization')).toBe(false);
  });
});
