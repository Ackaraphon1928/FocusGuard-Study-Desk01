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


it('preserves a successful response parsing error instead of labeling it an HTTP error', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{invalid json', { status: 200, headers: { 'Content-Type': 'application/json' } })));
  configureClient();
  const failure = await control({ body: { action: 'start' }, throwOnError: true }).catch(error => error);
  expect(failure).toBeInstanceOf(SyntaxError);
  expect(failure).not.toBeInstanceOf(ApiError);
});


it('starts the generated client without a schema-file base URL', async () => {
  vi.resetModules();
  const { client } = await import('../client/client.gen');
  expect(client.getConfig().baseUrl ?? '').toBe('');
});
