import { afterEach, expect, it, vi } from 'vitest';
import { control } from '../client';
import { ApiError, configureClient } from './api';

afterEach(() => vi.unstubAllGlobals());

it('preserves the API error message and HTTP status', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'nope' }, { status: 500 })));
  configureClient();
  await expect(control({ body: { action: 'start' }, throwOnError: true })).rejects.toMatchObject({
    message: 'nope',
    status: 500,
    name: new ApiError('nope', 500).name,
  });
});
