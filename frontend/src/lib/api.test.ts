import { describe, expect, it, vi } from 'vitest';
import { control, state } from '../client';
import { ApiError, exportUrl } from './api';

describe('generated API boundary', () => {
  it('forwards cancellation and encodes mutation bodies as JSON', async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({}));
    vi.stubGlobal('fetch', fetchMock);
    const abort = new AbortController();
    await control({ body: { action: 'start' }, signal: abort.signal, throwOnError: true });
    const [url, options] = fetchMock.mock.calls[0]!;
    expect(url).toBe('/api/control');
    expect(options.headers.get('Content-Type')).toBe('application/json');
    expect(JSON.parse(options.body)).toEqual({ action: 'start' });
    abort.abort();
    expect(options.signal.aborted).toBe(true);
  });

  it('surfaces domain validation instead of swallowing failed controls', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ detail: 'A session is already running' }, { status: 422 })));
    await expect(control({ body: { action: 'start' }, throwOnError: true })).rejects.toMatchObject({
      name: new ApiError('', 422).name, status: 422, message: 'A session is already running',
    });
  });

  it('retains HTTP status when an upstream failure is not JSON', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('Unavailable', { status: 503 })));
    await expect(state({ throwOnError: true })).rejects.toThrow('Request failed (503)');
  });

  it('exports the selected workspace and duration explicitly', () => {
    const url = new URL(exportUrl('history', 'hardware', 360), 'http://localhost');
    expect(url.searchParams.get('mode')).toBe('hardware');
    expect(url.searchParams.get('minutes')).toBe('360');
    expect(url.searchParams.get('kind')).toBe('history');
  });
});
