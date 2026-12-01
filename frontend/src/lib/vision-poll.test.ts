import { describe, expect, it } from 'vitest';
import { visionPollInterval } from './queries';

describe('visionPollInterval', () => {
  it('polls once a second while the camera is starting or running', () => {
    expect(visionPollInterval('running')).toBe(1000);
    expect(visionPollInterval('loading')).toBe(1000);
  });

  it('slows down to five seconds while the camera is off, failed or not yet known', () => {
    for (const status of ['idle', 'stopped', 'error', undefined] as const) expect(visionPollInterval(status)).toBe(5000);
  });
});
