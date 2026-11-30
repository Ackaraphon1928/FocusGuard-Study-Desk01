import { describe, expect, it } from 'vitest';
import { adminFieldNames, adminSchema, comfortFieldNames, comfortSchema, settingsSchema, weightTotal } from './settings-schema';
import type { Settings } from './types';

// Independent API contract fixture: backend/API.md default settings.
const defaults: Settings = {
  posture_warning_seconds: 30,
  lean_warning_seconds: 180,
  noise_warning_seconds: 10,
  environment_warning_seconds: 120,
  warm_warning_c: 30,
  warning_cooldown_seconds: 60,
  break_interval_minutes: 45,
  eye_break_interval_minutes: 20,
  break_duration_seconds: 120,
  occupancy_pause_seconds: 15,
  occupancy_end_minutes: 15,
  sensor_stale_seconds: 15,
  noise_warning_dbfs: -20,
  quiet_dbfs: -50,
  confidence_min: 0.6,
  auto_session: true,
  adaptive_reminders: true,
  buzzer_enabled: true,
  cloud_ai_consent: false,
  weights: { noise: 0.30, temperature: 0.20, humidity: 0.15, posture: 0.35 },
};

const contractBounds = [
  ['posture_warning_seconds', 1, 600],
  ['lean_warning_seconds', 1, 1800],
  ['noise_warning_seconds', 1, 600],
  ['environment_warning_seconds', 1, 1800],
  ['warm_warning_c', 15, 50],
  ['warning_cooldown_seconds', 1, 3600],
  ['break_interval_minutes', 0.1, 180],
  ['eye_break_interval_minutes', 0.1, 120],
  ['break_duration_seconds', 5, 1800],
  ['occupancy_pause_seconds', 1, 300],
  ['occupancy_end_minutes', 0.5, 240],
  ['sensor_stale_seconds', 2, 300],
  ['noise_warning_dbfs', -90, 0],
  ['confidence_min', 0.1, 1],
] as const;

// quiet_dbfs shares the -90..0 range but must stay below the warning threshold, so it is bounded separately.
const quietBounds = [['quiet_dbfs', -90, 0]] as const;

describe('settings API contract validation', () => {
  it('accepts the documented defaults without changing consent or weights', () => {
    expect(settingsSchema.parse(defaults)).toEqual(defaults);
  });

  it('accepts documented lower and upper bounds, including fractional timing', () => {
    const lower = Object.fromEntries(contractBounds.map(([name, min]) => [name, min]));
    const upper = Object.fromEntries(contractBounds.map(([name, , max]) => [name, max]));
    expect(settingsSchema.safeParse({ ...defaults, ...lower, noise_warning_dbfs: -89, quiet_dbfs: -90 }).success).toBe(true);
    expect(settingsSchema.safeParse({ ...defaults, ...upper }).success).toBe(true);
    expect(settingsSchema.safeParse({ ...defaults, eye_break_interval_minutes: 0.33, break_interval_minutes: 0.5 }).success).toBe(true);
  });

  it.each([...contractBounds, ...quietBounds])('rejects %s outside the API range', (name, min, max) => {
    for (const value of [min - 0.01, max + 0.01]) {
      const result = settingsSchema.safeParse({ ...defaults, [name]: value });
      expect(result.success).toBe(false);
      if (!result.success) expect(result.error.issues.some((issue) => issue.path[0] === name)).toBe(true);
    }
  });

  it.each([Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY])('rejects missing or nonfinite numeric inputs (%s)', (posture_warning_seconds) => {
    expect(settingsSchema.safeParse({ ...defaults, posture_warning_seconds }).success).toBe(false);
  });

  it('accepts quiet_dbfs at its lower bound and requires it below the noise warning threshold', () => {
    expect(settingsSchema.safeParse({ ...defaults, quiet_dbfs: -90 }).success).toBe(true);
    for (const quiet_dbfs of [-20, -10]) {
      const result = settingsSchema.safeParse({ ...defaults, quiet_dbfs });
      expect(result.success).toBe(false);
      if (!result.success) expect(result.error.issues.some((issue) => issue.path[0] === 'quiet_dbfs')).toBe(true);
    }
  });

  it('requires all four weights and a total within the API tolerance', () => {
    expect(settingsSchema.safeParse({ ...defaults, weights: { noise: 0.5, posture: 0.5 } }).success).toBe(false);
    expect(settingsSchema.safeParse({ ...defaults, weights: { ...defaults.weights, posture: 0.3505 } }).success).toBe(true);
    const result = settingsSchema.safeParse({ ...defaults, weights: { ...defaults.weights, posture: 0.45 } });
    expect(result.success).toBe(false);
    if (!result.success) expect(result.error.issues).toEqual(expect.arrayContaining([expect.objectContaining({ path: ['weights'] })]));
  });

  it('rejects negative or oversized weights even when the total remains one', () => {
    expect(settingsSchema.safeParse({ ...defaults, weights: { noise: -0.2, temperature: 0, humidity: 0, posture: 1.2 } }).success).toBe(false);
  });

  it.each(['auto_session', 'adaptive_reminders', 'buzzer_enabled', 'cloud_ai_consent'])('requires %s to be a boolean', (name) => {
    expect(settingsSchema.safeParse({ ...defaults, [name]: 'true' }).success).toBe(false);
  });
});

describe('split schemas', () => {
  it('comfortSchema validates only the reminder and sound fields', () => {
    const comfort = Object.fromEntries(comfortFieldNames.map(name => [name, defaults[name]]));
    expect(comfortSchema.parse(comfort)).toEqual(comfort);
    expect(comfortSchema.safeParse({ ...comfort, quiet_dbfs: -10 }).success).toBe(false);
    expect(comfortSchema.safeParse({ ...comfort, posture_warning_seconds: 0 }).success).toBe(false);
    expect('weights' in comfortSchema.parse(comfort)).toBe(false);
  });

  it('adminSchema validates session timing, confidence and the weights total', () => {
    const admin = Object.fromEntries(adminFieldNames.map(name => [name, defaults[name]]));
    expect(adminSchema.parse(admin)).toEqual(admin);
    expect(adminSchema.safeParse({ ...admin, occupancy_end_minutes: 0.1 }).success).toBe(false);
    expect(adminSchema.safeParse({ ...admin, weights: { ...defaults.weights, posture: 0.6 } }).success).toBe(false);
    expect(adminSchema.safeParse({ ...admin, auto_session: 'yes' }).success).toBe(false);
  });

  it('gives a plain message when a number field is left empty', () => {
    const result = settingsSchema.safeParse({ ...defaults, posture_warning_seconds: Number.NaN });
    expect(result.success).toBe(false);
    if (!result.success) expect(result.error.issues[0]?.message).toBe('Slouch reminder delay must be a number.');
  });

  it('adds up weights for display and treats a missing weight as nothing', () => {
    expect(weightTotal(defaults.weights)).toBeCloseTo(1, 10);
    expect(weightTotal({ ...defaults.weights, posture: Number.NaN })).toBeCloseTo(0.65, 10);
  });
});
