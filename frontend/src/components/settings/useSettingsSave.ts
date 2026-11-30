import { api } from '../../lib/api';
import { errorMessage } from '../../lib/format';
import { useDeskMutation } from '../../lib/queries';
import { notify, notifyError } from '../../lib/toast';
import type { Settings } from '../../lib/types';

/**
 * Saves one form's values by PATCHing the WHOLE settings object: the values merged over the desk's current settings,
 * so the fields this form doesn't show (the other screen's, and cloud_ai_consent) go back unchanged.
 * Resolves to the saved settings, or null after showing an error toast with Retry.
 */
export function useSettingsSave() {
  const mutation = useDeskMutation<Settings, Settings>(settings => api<Settings>('/settings', { method: 'PATCH', body: JSON.stringify(settings) }));
  async function save(values: Partial<Settings>, current: Settings): Promise<Settings | null> {
    try {
      const saved = await mutation.mutateAsync({ ...current, ...values });
      notify({ message: 'Settings saved', tone: 'info' });
      return saved;
    } catch (error) {
      notifyError(`${errorMessage(error)} Your changes are still here.`, { label: 'Retry', onAction: () => { void save(values, current); } });
      return null;
    }
  }
  return { save, saving: mutation.isPending };
}
