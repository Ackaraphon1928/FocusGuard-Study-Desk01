import '@testing-library/jest-dom/vitest';
import { afterEach, vi } from 'vitest';
import { cleanup } from '@testing-library/react';
import { dismissToast } from '../lib/toast';
import { configureClient } from '../lib/api';
import { client } from '../client/client.gen';

configureClient();
// Existing component fixtures mock relative fetch calls. Adapt the generated
// client's Request objects at the test boundary without changing production.
client.setConfig({ fetch: async (input, init) => {
  if (!(input instanceof Request)) return globalThis.fetch(input, init);
  const url = new URL(input.url);
  return globalThis.fetch(`${url.pathname}${url.search}`, {
    method: input.method,
    headers: input.headers,
    body: input.body ? await input.clone().text() : undefined,
    signal: input.signal,
    keepalive: input.keepalive,
    cache: input.cache,
  });
} });

afterEach(() => { cleanup(); dismissToast(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
  configurable: true,
  value(this: HTMLDialogElement) { this.setAttribute('open', ''); },
});
Object.defineProperty(HTMLDialogElement.prototype, 'close', {
  configurable: true,
  value(this: HTMLDialogElement) { this.removeAttribute('open'); this.dispatchEvent(new Event('close')); },
});

class TestResizeObserver implements ResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
Object.defineProperty(globalThis, 'ResizeObserver', { configurable: true, writable: true, value: TestResizeObserver });
Object.defineProperty(window, 'matchMedia', {
  configurable: true,
  value: (query: string) => ({ matches: false, media: query, onchange: null, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false }),
});
Object.defineProperty(window, 'scrollTo', { configurable: true, value: () => {} });
if (!Element.prototype.setPointerCapture) {
  Object.defineProperty(Element.prototype, 'setPointerCapture', { configurable: true, value: () => {} });
}
if (!Element.prototype.releasePointerCapture) {
  Object.defineProperty(Element.prototype, 'releasePointerCapture', { configurable: true, value: () => {} });
}
