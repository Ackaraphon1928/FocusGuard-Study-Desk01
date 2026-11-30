import { afterEach, beforeEach, vi } from 'vitest';

/** 2026-12-01 17:30 in Bangkok. Only `Date` is faked, so timers, promises and user-event keep working. */
export const NOW = '2026-12-01T10:30:00Z';

export function fixNow(now = NOW): void {
  beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'] }); vi.setSystemTime(new Date(now)); });
  afterEach(() => { vi.useRealTimers(); });
}
