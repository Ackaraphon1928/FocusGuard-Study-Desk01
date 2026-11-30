import { patchSettings } from '../client';
import type { Settings } from './types';

/** Save settings using the generated client. */
export async function saveSettings(settings: Partial<Settings>): Promise<Settings> {
  const { data } = await patchSettings({ body: settings, throwOnError: true });
  return data;
}
