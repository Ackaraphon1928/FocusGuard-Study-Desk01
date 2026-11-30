import { describe, expect, it } from 'vitest';
import { ageText, batteryIsLow, breakLine, chairMovement, deviceRows, deviceSummary, formatClock, formatCountdown, formatVolts, recentReminders, sessionHeadline, sittingText } from './desk';
import { makeDesk } from '../test/fixtures';
import type { DeskEvent } from './types';

describe('time words', () => {
  it('formats clocks, countdowns and sitting time', () => {
    expect(formatClock(2530)).toBe('0:42:10');
    expect(formatClock(null)).toBe('0:00:00');
    expect(formatCountdown(102)).toBe('1:42');
    expect(sittingText(32 * 60 + 5)).toBe('32 min');
    expect(sittingText(3900)).toBe('1 h 05 min');
    expect(sittingText(20)).toBe('Under a minute');
    expect(ageText('2026-01-01T00:00:00Z', '2026-01-01T00:02:30Z')).toBe('2 min ago');
    expect(ageText(null, '2026-01-01T00:02:30Z')).toBeNull();
  });
});

describe('session words', () => {
  const session = makeDesk().session!;
  it('names each state in plain words', () => {
    expect(sessionHeadline(null)).toBe('Not studying right now');
    expect(sessionHeadline({ ...session, state: 'ENDED' })).toBe('Not studying right now');
    expect(sessionHeadline({ ...session, elapsed_seconds: 2530 })).toBe('Studying · 0:42:10');
    expect(sessionHeadline({ ...session, state: 'BREAK', break_remaining_seconds: 150 })).toBe('On a break · 3 min left');
    expect(sessionHeadline({ ...session, state: 'PAUSED', pause_reason: 'away' })).toBe('Paused (you stepped away)');
    expect(sessionHeadline({ ...session, state: 'PAUSED', pause_reason: 'manual' })).toBe('Paused');
  });
  it('says when the next break is', () => {
    expect(breakLine({ ...session, break_due_in_seconds: 780 })).toBe('Next break in 13 min');
    expect(breakLine({ ...session, break_due_in_seconds: 0 })).toBe('A break is due');
    expect(breakLine({ ...session, state: 'PAUSED' })).toBeNull();
  });
});

describe('chair readings', () => {
  it('never reports Still without movement data', () => {
    expect(chairMovement({ gyro_x: null, gyro_y: null, gyro_z: null, accel_dyn_g: null }).kind).toBe('none');
    expect(chairMovement({ gyro_x: 0.8, gyro_y: -0.4, gyro_z: 1.2, accel_dyn_g: 0.015 }).kind).toBe('still');
    expect(chairMovement({ gyro_x: 20, gyro_y: 0, gyro_z: 0, accel_dyn_g: null }).kind).toBe('moving');
    expect(chairMovement({ gyro_x: null, gyro_y: null, gyro_z: null, accel_dyn_g: 0.2 }).kind).toBe('moving');
  });
  it('shows the battery in volts and calls it low under 3.4 V only when there is a reading', () => {
    expect(formatVolts(3920)).toBe('3.92 V');
    expect(formatVolts(null)).toBeNull();
    expect(formatVolts(0)).toBeNull();
    expect(batteryIsLow(3399)).toBe(true);
    expect(batteryIsLow(3400)).toBe(false);
    expect(batteryIsLow(null)).toBe(false);
  });
});

describe('reminders', () => {
  const event = (id: string, event_type: string, timestamp: string): DeskEvent => ({ id, event_type, severity: 'warning', message: id, timestamp, mode: 'demo', vision_source: 'simulated', vision_input: null });
  it('keeps only reminder events, newest first, at most the limit', () => {
    const events = [event('a', 'POSTURE_WARNING', '2026-01-01T00:01:00Z'), event('b', 'SESSION_STARTED', '2026-01-01T00:09:00Z'), event('c', 'BREAK_REMINDER', '2026-01-01T00:05:00Z')];
    expect(recentReminders(events, 5).map(item => item.id)).toEqual(['c', 'a']);
    expect(recentReminders(events, 1).map(item => item.id)).toEqual(['c']);
  });
});

describe('device rows', () => {
  it('counts parts that need attention', () => {
    const state = makeDesk({ mode: 'hardware' });
    state.hardware.parts.dht11 = { status: 'unavailable', error: 'read failed' };
    const rows = deviceRows(state);
    expect(rows.find(row => row.id === 'dht11')).toMatchObject({ status: 'error', detail: 'read failed' });
    expect(deviceSummary(rows)).toMatch(/need attention$|needs attention$/);
  });
});
