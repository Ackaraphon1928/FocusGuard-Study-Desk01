import { describe, expect, it } from 'vitest';
import { dayKey, formatClock, utcToZonedInput, zonedInputToUtc } from './time';

describe('household time zone helpers', () => {
  it('reads a wall-clock input in the household zone as UTC', () => {
    expect(zonedInputToUtc('2026-12-01T17:00', 'Asia/Bangkok')?.toISOString()).toBe('2026-12-01T10:00:00.000Z');
    expect(zonedInputToUtc('2026-12-01T17:00', 'UTC')?.toISOString()).toBe('2026-12-01T17:00:00.000Z');
    expect(zonedInputToUtc('2026-07-01T09:30', 'America/New_York')?.toISOString()).toBe('2026-07-01T13:30:00.000Z');
  });

  it('handles the daylight-saving change in the zone', () => {
    expect(zonedInputToUtc('2026-03-08T12:00', 'America/New_York')?.toISOString()).toBe('2026-03-08T16:00:00.000Z');
    expect(zonedInputToUtc('2026-03-07T12:00', 'America/New_York')?.toISOString()).toBe('2026-03-07T17:00:00.000Z');
  });

  it('rejects text that is not a date and time', () => {
    expect(zonedInputToUtc('', 'Asia/Bangkok')).toBeNull();
    expect(zonedInputToUtc('tomorrow', 'Asia/Bangkok')).toBeNull();
  });

  it('shows a UTC time as an input value in the zone and round-trips it', () => {
    expect(utcToZonedInput('2026-12-01T10:00:00Z', 'Asia/Bangkok')).toBe('2026-12-01T17:00');
    expect(zonedInputToUtc(utcToZonedInput('2026-12-01T10:00:00Z', 'Asia/Bangkok'), 'Asia/Bangkok')?.toISOString()).toBe('2026-12-01T10:00:00.000Z');
  });

  it('formats clock times in the zone, not the browser zone', () => {
    expect(formatClock('2026-12-01T10:42:00Z', 'Asia/Bangkok')).toBe('17:42');
    expect(formatClock('2026-12-01T10:42:00Z', 'UTC')).toBe('10:42');
    expect(formatClock(null, 'UTC')).toBe('No reading');
  });

  it('groups by calendar day in the zone', () => {
    expect(dayKey('2026-12-01T20:00:00Z', 'Asia/Bangkok')).toBe('2026-12-02');
    expect(dayKey('2026-12-01T20:00:00Z', 'UTC')).toBe('2026-12-01');
  });
});
