import { ChevronRight, Lock, ShieldCheck } from 'lucide-react';
import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router-dom';
import { Card, EmptyState, LoadingState } from '../components/console';
import { FormSection, NumberField, SaveBar, ToggleRow } from '../components/settings/fields';
import { SegmentedControl } from '../components/settings/SegmentedControl';
import { useSettingsSave } from '../components/settings/useSettingsSave';
import { isDevBuild } from '../lib/env';
import { useDesk } from '../lib/queries';
import { comfortFieldNames, comfortSchema, type ComfortForm, type NumericSettingName } from '../lib/settings-schema';
import { useTheme, type ThemePreference } from '../lib/theme';
import type { Settings } from '../lib/types';

const themeOptions: ReadonlyArray<{ value: ThemePreference; label: string }> = [
  { value: 'system', label: 'System' },
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
];

const sharing = [
  { id: 'share-room', title: 'Room conditions', description: 'Room temperature and noise level.' },
  { id: 'share-posture', title: 'Posture', description: 'Posture and chair readings.' },
  { id: 'share-sessions', title: 'Session reports', description: 'A summary after each session.' },
];

function pickComfort(settings: Settings): ComfortForm {
  return Object.fromEntries(comfortFieldNames.map(name => [name, settings[name]])) as ComfortForm;
}

function ComfortSettings({ settings }: { settings: Settings }) {
  const { register, handleSubmit, reset, formState: { errors, isDirty } } = useForm<ComfortForm>({ resolver: zodResolver(comfortSchema), mode: 'onBlur', defaultValues: pickComfort(settings) });
  const { save, saving } = useSettingsSave();
  const submit = handleSubmit(async values => {
    const saved = await save(values, settings);
    if (saved) reset(pickComfort(saved));
  });
  const field = (name: NumericSettingName & keyof ComfortForm) => <NumberField key={name} name={name} registration={register(name, { valueAsNumber: true })} error={errors[name]?.message} />;

  return <form noValidate onSubmit={event => void submit(event)} className="space-y-6">
    <fieldset disabled={saving} className="m-0 min-w-0 space-y-6 border-0 p-0">
      <legend className="sr-only">Reminders and sound</legend>
      <FormSection title="Reminders" description="When the desk speaks up. A longer delay means fewer reminders.">
        <div className="grid gap-x-8 gap-y-6 sm:grid-cols-2">
          {field('posture_warning_seconds')}
          {field('lean_warning_seconds')}
          {field('break_interval_minutes')}
          {field('eye_break_interval_minutes')}
          {field('break_duration_seconds')}
          {field('warning_cooldown_seconds')}
          {field('noise_warning_dbfs')}
          {field('quiet_dbfs')}
          {field('noise_warning_seconds')}
          {field('warm_warning_c')}
          {field('environment_warning_seconds')}
        </div>
        <div className="mt-6 border-t border-line pt-3">
          <ToggleRow id="adaptive_reminders" title="Adapt reminders to the room" description="Break reminders come 20% sooner while the study conditions score is below 60." registration={register('adaptive_reminders')} />
        </div>
      </FormSection>
      <FormSection title="Sound">
        <ToggleRow id="buzzer_enabled" title="Beep for reminders" description="Two short beeps with each reminder. The desk waits between reminders." registration={register('buzzer_enabled')} />
      </FormSection>
    </fieldset>
    <SaveBar dirty={isDirty} saving={saving} />
  </form>;
}

export function SettingsPage() {
  const desk = useDesk();
  const theme = useTheme();
  const settings = desk.data?.settings;

  return <div className="space-y-6">
    <h1 className="font-display text-3xl font-bold tracking-tight">Settings</h1>
    {settings ? <ComfortSettings key={desk.data?.mode} settings={settings} /> : desk.isError ? <EmptyState title="Settings aren’t loading" description="The desk service can’t be reached. Your settings appear once it is." /> : <LoadingState variant="settings" message="Loading settings…" />}

    <FormSection title="Theme" description="Applies at once on this screen and is remembered in this browser.">
      <SegmentedControl label="Theme" value={theme.preference} options={themeOptions} onChange={theme.setPreference} />
    </FormSection>

    <FormSection title="Share during self time">
      <div className="divide-y divide-line">
        {sharing.map(item => <ToggleRow key={item.id} id={item.id} title={item.title} description={item.description} disabled checked={false} />)}
      </div>
      <p className="mt-3 flex items-center gap-2 text-sm text-muted-strong"><Lock aria-hidden className="size-4 shrink-0" />Available once your desk is paired with a guardian.</p>
    </FormSection>

    <FormSection title="Privacy on this desk">
      <div className="max-w-prose space-y-3 text-sm leading-7">
        <p className="flex items-start gap-3"><ShieldCheck aria-hidden className="mt-1 size-4 shrink-0 text-pine" /><span>Camera frames and audio stay on this desk. Nothing here records you.</span></p>
        <p>Only derived values are stored: your posture label, a sound level number and the room readings.</p>
        <p>Nothing is uploaded unless a guardian turns it on later.</p>
      </div>
    </FormSection>

    <Card>
      <Link to="/guardian-view" className="flex min-h-16 items-center justify-between gap-4 rounded-2xl p-5 text-ink no-underline hover:bg-sage-light sm:p-6">
        <span><span className="block font-display text-xl font-bold tracking-tight">What my guardian sees</span><span className="mt-1 block text-sm text-muted-strong">Active family rules, sharing summary and lock status.</span></span>
        <ChevronRight aria-hidden className="size-5 shrink-0 text-muted-strong" />
      </Link>
    </Card>

    <Card>
      <Link to="/settings/admin" className="flex min-h-16 items-center justify-between gap-4 rounded-2xl p-5 text-ink no-underline hover:bg-sage-light sm:p-6">
        <span><span className="block font-display text-xl font-bold tracking-tight">Admin</span><span className="mt-1 block text-sm text-muted-strong">{isDevBuild() ? 'Camera setup, sensor timing and developer tools.' : 'Camera setup and sensor timing.'}</span></span>
        <ChevronRight aria-hidden className="size-5 shrink-0 text-muted-strong" />
      </Link>
    </Card>
  </div>;
}
