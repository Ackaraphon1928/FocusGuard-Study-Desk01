import { z } from 'zod';

export const numericSettingFields = {
  posture_warning_seconds: { label: 'Sustained posture warning', unit: 'sec', min: 1, max: 600, step: 1 },
  lean_warning_seconds: { label: 'Sustained lean hint', unit: 'sec', min: 1, max: 1800, step: 1 },
  noise_warning_seconds: { label: 'Sustained noise warning', unit: 'sec', min: 1, max: 600, step: 1 },
  environment_warning_seconds: { label: 'Sustained comfort hint', unit: 'sec', min: 1, max: 1800, step: 1 },
  warm_warning_c: { label: 'Warm temperature hint', unit: '°C', min: 15, max: 50, step: 0.5 },
  warning_cooldown_seconds: { label: 'Reminder cooldown', unit: 'sec', min: 1, max: 3600, step: 1 },
  break_interval_minutes: { label: 'Movement break every', unit: 'min', min: 0.1, max: 180, step: 0.1 },
  eye_break_interval_minutes: { label: 'Look-away reminder every', unit: 'min', min: 0.1, max: 120, step: 0.01 },
  break_duration_seconds: { label: 'Movement break duration', unit: 'sec', min: 5, max: 1800, step: 1 },
  occupancy_pause_seconds: { label: 'Pause when away after', unit: 'sec', min: 1, max: 300, step: 1 },
  occupancy_end_minutes: { label: 'End inactive session after', unit: 'min', min: 0.5, max: 240, step: 0.1 },
  sensor_stale_seconds: { label: 'Sensor freshness limit', unit: 'sec', min: 2, max: 300, step: 1 },
  noise_warning_dbfs: { label: 'Noise warning threshold', unit: 'dBFS', min: -90, max: 0, step: 1 },
  quiet_dbfs: { label: 'Quiet level', unit: 'dBFS', min: -90, max: 0, step: 1 },
  confidence_min: { label: 'Minimum pose confidence', unit: '0–1', min: 0.1, max: 1, step: 0.05 },
} as const;

export type NumericSettingName = keyof typeof numericSettingFields;

const numericSetting = (name: NumericSettingName) => {
  const { label, min, max } = numericSettingFields[name];
  return z.number().finite().min(min, `${label} must be at least ${min}.`).max(max, `${label} must be at most ${max}.`);
};

const weight = z.number().finite().min(0, 'Use a weight between 0 and 1.').max(1, 'Use a weight between 0 and 1.');

export const settingsSchema = z.object({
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
}).superRefine((settings, context) => {
  if (settings.quiet_dbfs >= settings.noise_warning_dbfs) {
    context.addIssue({ code: 'custom', path: ['quiet_dbfs'], message: 'Quiet level must be below the noise warning threshold.' });
  }
  const total = Object.values(settings.weights).reduce((sum, value) => sum + value, 0);
  if (Math.abs(total - 1) > 0.001) {
    context.addIssue({ code: 'custom', path: ['weights'], message: `Weights add up to ${total.toFixed(3)}. Adjust them to total 1.00.` });
  }
});

export type SettingsForm = z.infer<typeof settingsSchema>;
