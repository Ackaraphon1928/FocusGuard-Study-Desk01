import { z } from 'zod';

/** Plain-words label, unit and limits for each numeric setting. Limits mirror backend/API.md. */
export const numericSettingFields = {
  posture_warning_seconds: { label: 'Slouch reminder delay', unit: 'seconds', min: 1, max: 600, step: 1, help: 'How long you slouch before the desk reminds you.' },
  lean_warning_seconds: { label: 'Lean reminder delay', unit: 'seconds', min: 1, max: 1800, step: 1, help: 'How long you lean forward or to the side before a reminder.' },
  noise_warning_seconds: { label: 'Noise reminder delay', unit: 'seconds', min: 1, max: 600, step: 1, help: 'How long the room stays loud before a reminder.' },
  environment_warning_seconds: { label: 'Room comfort reminder delay', unit: 'seconds', min: 1, max: 1800, step: 1, help: 'How long the room stays too warm before a reminder.' },
  warm_warning_c: { label: 'Warm room temperature', unit: '°C', min: 15, max: 50, step: 0.5, help: 'The room counts as warm from this temperature.' },
  warning_cooldown_seconds: { label: 'Time between reminders', unit: 'seconds', min: 1, max: 3600, step: 1, help: 'The desk waits this long before it repeats the same reminder.' },
  break_interval_minutes: { label: 'Movement break interval', unit: 'minutes', min: 0.1, max: 180, step: 0.1, help: 'How long you sit before the desk suggests a break.' },
  eye_break_interval_minutes: { label: 'Look-away interval', unit: 'minutes', min: 0.1, max: 120, step: 0.01, help: 'How often the desk suggests looking away from the screen.' },
  break_duration_seconds: { label: 'Break length', unit: 'seconds', min: 5, max: 1800, step: 1, help: 'How long a break lasts before the desk asks you back.' },
  occupancy_pause_seconds: { label: 'Pause after being away', unit: 'seconds', min: 1, max: 300, step: 1, help: 'A session pauses when nobody has been at the desk this long.' },
  occupancy_end_minutes: { label: 'End session after being away', unit: 'minutes', min: 0.5, max: 240, step: 0.1, help: 'A paused session ends after this long away.' },
  sensor_stale_seconds: { label: 'Sensor freshness limit', unit: 'seconds', min: 2, max: 300, step: 1, help: 'A reading older than this counts as missing.' },
  noise_warning_dbfs: { label: 'Noise threshold', unit: 'dBFS, relative', min: -90, max: 0, step: 1, help: '0 is the loudest the microphone can read; quieter rooms are more negative. The microphone is uncalibrated.' },
  quiet_dbfs: { label: 'Quiet level', unit: 'dBFS, relative', min: -90, max: 0, step: 1, help: 'The room counts as quiet below this level. It must be below the noise threshold.' },
  confidence_min: { label: 'Minimum pose confidence', unit: '0 to 1', min: 0.1, max: 1, step: 0.05, help: 'Posture is ignored when the camera is less sure than this.' },
} as const;

export type NumericSettingName = keyof typeof numericSettingFields;

const numericSetting = (name: NumericSettingName) => {
  const { label, min, max } = numericSettingFields[name];
  return z.number({ error: `${label} must be a number.` }).finite(`${label} must be a number.`).min(min, `${label} must be at least ${min}.`).max(max, `${label} must be at most ${max}.`);
};

const weight = z.number({ error: 'Use a weight between 0 and 1.' }).finite().min(0, 'Use a weight between 0 and 1.').max(1, 'Use a weight between 0 and 1.');

const settingsShape = z.object({
  posture_warning_seconds: numericSetting('posture_warning_seconds'),
  lean_warning_seconds: numericSetting('lean_warning_seconds'),
  noise_warning_seconds: numericSetting('noise_warning_seconds'),
  environment_warning_seconds: numericSetting('environment_warning_seconds'),
  warm_warning_c: numericSetting('warm_warning_c'),
  warning_cooldown_seconds: numericSetting('warning_cooldown_seconds'),
  break_interval_minutes: numericSetting('break_interval_minutes'),
  eye_break_interval_minutes: numericSetting('eye_break_interval_minutes'),
  break_duration_seconds: numericSetting('break_duration_seconds'),
  occupancy_pause_seconds: numericSetting('occupancy_pause_seconds'),
  occupancy_end_minutes: numericSetting('occupancy_end_minutes'),
  sensor_stale_seconds: numericSetting('sensor_stale_seconds'),
  noise_warning_dbfs: numericSetting('noise_warning_dbfs'),
  quiet_dbfs: numericSetting('quiet_dbfs'),
  confidence_min: numericSetting('confidence_min'),
  auto_session: z.boolean(),
  adaptive_reminders: z.boolean(),
  buzzer_enabled: z.boolean(),
  cloud_ai_consent: z.boolean(),
  weights: z.object({ noise: weight, temperature: weight, humidity: weight, posture: weight }),
});

type Checked = { quiet_dbfs: number; noise_warning_dbfs: number };
type Weighted = { weights: Record<'noise' | 'temperature' | 'humidity' | 'posture', number> };

function checkQuiet(settings: Checked, context: z.core.$RefinementCtx) {
  if (settings.quiet_dbfs >= settings.noise_warning_dbfs) {
    context.addIssue({ code: 'custom', path: ['quiet_dbfs'], message: 'Quiet level must be below the noise threshold.' });
  }
}

export function weightTotal(weights: Weighted['weights']): number {
  return Object.values(weights).reduce((sum, value) => sum + (Number.isFinite(value) ? value : 0), 0);
}

function checkWeights(settings: Weighted, context: z.core.$RefinementCtx) {
  const total = weightTotal(settings.weights);
  if (Math.abs(total - 1) > 0.001) {
    context.addIssue({ code: 'custom', path: ['weights'], message: `Weights add up to ${total.toFixed(3)}. Adjust them to total 1.00.` });
  }
}

/** Every setting; the contract the backend accepts. */
export const settingsSchema = settingsShape.superRefine((settings, context) => { checkQuiet(settings, context); checkWeights(settings, context); });
export type SettingsForm = z.infer<typeof settingsSchema>;

/** Settings (student): reminders and sound. */
export const comfortFieldNames = [
  'posture_warning_seconds', 'lean_warning_seconds', 'break_interval_minutes', 'eye_break_interval_minutes', 'break_duration_seconds',
  'noise_warning_dbfs', 'quiet_dbfs', 'noise_warning_seconds', 'warm_warning_c', 'environment_warning_seconds', 'warning_cooldown_seconds',
  'adaptive_reminders', 'buzzer_enabled',
] as const;
export const comfortSchema = settingsShape.pick({
  posture_warning_seconds: true, lean_warning_seconds: true, break_interval_minutes: true, eye_break_interval_minutes: true, break_duration_seconds: true,
  noise_warning_dbfs: true, quiet_dbfs: true, noise_warning_seconds: true, warm_warning_c: true, environment_warning_seconds: true, warning_cooldown_seconds: true,
  adaptive_reminders: true, buzzer_enabled: true,
}).superRefine(checkQuiet);
export type ComfortForm = z.infer<typeof comfortSchema>;

/** Admin: when sessions start and end, how fresh readings must be, and the score weights. */
export const adminFieldNames = ['auto_session', 'occupancy_pause_seconds', 'occupancy_end_minutes', 'sensor_stale_seconds', 'confidence_min', 'weights'] as const;
export const adminSchema = settingsShape.pick({
  auto_session: true, occupancy_pause_seconds: true, occupancy_end_minutes: true, sensor_stale_seconds: true, confidence_min: true, weights: true,
}).superRefine(checkWeights);
export type AdminForm = z.infer<typeof adminSchema>;
