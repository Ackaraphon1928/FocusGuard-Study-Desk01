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

describe('session refresh', () => {
  function setup(responses: Response[], hooks: { refresh: () => Promise<boolean>; onSessionLost: () => void }) {
    vi.stubEnv('VITE_PORTAL_API_URL', 'https://api.example.test');
    let token = 'old';
    const fetchMock = vi.fn<(request: Request) => Promise<Response>>(async () => responses.shift() ?? jsonResponse({}, 500));
    vi.stubGlobal('fetch', fetchMock);
    const refresh = vi.fn(async () => { const ok = await hooks.refresh(); if (ok) token = 'fresh'; return ok; });
    configurePortalClient(async () => token, { refresh, onSessionLost: hooks.onSessionLost });
    return { fetchMock, refresh };
  }

  it('refreshes once after a 401 and retries the request with the new token', async () => {
    const onSessionLost = vi.fn();
    const { fetchMock, refresh } = setup(
      [jsonResponse({ detail: 'Sign in required' }, 401), jsonResponse({ user_id: 'u1', households: [] })],
      { refresh: async () => true, onSessionLost },
    );

    const { data } = await getMe();

    expect(data?.user_id).toBe('u1');
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[0]![0].headers.get('Authorization')).toBe('Bearer old');
    expect(fetchMock.mock.calls[1]![0].headers.get('Authorization')).toBe('Bearer fresh');
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(onSessionLost).not.toHaveBeenCalled();
  });

  it('does not loop: a second 401 after a refresh is returned as the error', async () => {
    const onSessionLost = vi.fn();
    const { fetchMock, refresh } = setup(
      [jsonResponse({ detail: 'Sign in required' }, 401), jsonResponse({ detail: 'Sign in required' }, 401)],
      { refresh: async () => true, onSessionLost },
    );
    await expect(getMe({ throwOnError: true })).rejects.toMatchObject({ status: 401 });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it('reports a lost session when the refresh fails', async () => {
    const onSessionLost = vi.fn();
    const { fetchMock } = setup([jsonResponse({ detail: 'Sign in required' }, 401)], { refresh: async () => false, onSessionLost });

    await expect(getMe({ throwOnError: true })).rejects.toMatchObject({ status: 401 });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(onSessionLost).toHaveBeenCalledTimes(1);
  });

  it('shares one refresh between simultaneous 401s', async () => {
    const onSessionLost = vi.fn();
    const { fetchMock, refresh } = setup(
      [
        jsonResponse({}, 401), jsonResponse({}, 401),
        jsonResponse({ user_id: 'a', households: [] }), jsonResponse({ user_id: 'b', households: [] }),
      ],
      { refresh: async () => true, onSessionLost },
    );
    const results = await Promise.all([getMe(), getMe()]);
    expect(results.every(result => result.response?.ok)).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it('reports the lost session once when simultaneous requests all fail to refresh', async () => {
    const onSessionLost = vi.fn();
    setup([jsonResponse({}, 401), jsonResponse({}, 401), jsonResponse({}, 401)], { refresh: async () => false, onSessionLost });
    await Promise.all([getMe(), getMe(), getMe()]);
    expect(onSessionLost).toHaveBeenCalledTimes(1);
  });
});
