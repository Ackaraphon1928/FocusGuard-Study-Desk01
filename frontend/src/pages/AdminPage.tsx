import { Suspense, lazy, useEffect } from 'react';
import { zodResolver } from '@hookform/resolvers/zod';
import { ArrowLeft, Check, Lock, TriangleAlert, Unlock } from 'lucide-react';
import { useForm, useWatch } from 'react-hook-form';
import { Link, useLocation } from 'react-router-dom';
import { Button, buttonClasses, Card, EmptyState, ErrorNotice, LoadingState } from '../components/console';
import { AdminPinGate } from '../components/settings/AdminPinGate';
import { CameraSetup } from '../components/settings/CameraSetup';
import { FormSection, NumberField, SaveBar, ToggleRow, inputClassName } from '../components/settings/fields';
import { useSettingsSave } from '../components/settings/useSettingsSave';
import { clearAdminUnlocked, useAdminUnlocked } from '../lib/assignments';
import { isDevBuild } from '../lib/env';
import { useAssignments, useDesk, usePairing } from '../lib/queries';
import { adminFieldNames, adminSchema, weightTotal, type AdminForm, type NumericSettingName } from '../lib/settings-schema';
import type { Settings } from '../lib/types';

// Development tools never reach a release bundle: import.meta.env.DEV is replaced by `false` at build time,
// so this import() is removed with its branch and its chunk is never emitted. isDevBuild() is the runtime check (and the test seam).
const DeveloperSection = import.meta.env.DEV
  ? lazy(() => import('../components/settings/DeveloperSection').then(module => ({ default: module.DeveloperSection })))
  : null;

const weightFields = [
  { name: 'noise', label: 'Noise' },
  { name: 'temperature', label: 'Temperature' },
  { name: 'humidity', label: 'Humidity' },
  { name: 'posture', label: 'Posture' },
] as const;

function pickAdmin(settings: Settings): AdminForm {
  return Object.fromEntries(adminFieldNames.map(name => [name, settings[name]])) as AdminForm;
}

function EngineSettings({ settings }: { settings: Settings }) {
  const { register, handleSubmit, reset, control, formState: { errors, isDirty } } = useForm<AdminForm>({ resolver: zodResolver(adminSchema), mode: 'onBlur', defaultValues: pickAdmin(settings) });
  const { save, saving } = useSettingsSave();
  const weights = useWatch({ control, name: 'weights' });
  const total = weightTotal(weights);
  const balanced = Math.abs(total - 1) <= 0.001;
  const submit = handleSubmit(async values => {
    const saved = await save(values, settings);
    if (saved) reset(pickAdmin(saved));
  });
  const field = (name: NumericSettingName & keyof AdminForm) => <NumberField key={name} name={name} registration={register(name, { valueAsNumber: true })} error={errors[name]?.message} />;

  return <form noValidate onSubmit={event => void submit(event)} className="space-y-6">
    <fieldset disabled={saving} className="m-0 min-w-0 border-0 p-0">
      <legend className="sr-only">Sessions and sensors</legend>
      <FormSection title="Sessions and sensors" description="When a session starts and ends, how fresh a reading must be, and how the study conditions score is weighed.">
        <ToggleRow id="auto_session" title="Start a session when you sit down" description="Uses the Smart Chair, or the camera when the chair isn’t reporting." registration={register('auto_session')} />
        <div className="mt-4 grid gap-x-8 gap-y-6 border-t border-line pt-6 sm:grid-cols-2">
          {field('occupancy_pause_seconds')}
          {field('occupancy_end_minutes')}
          {field('sensor_stale_seconds')}
          {field('confidence_min')}
        </div>
        <div className="mt-6 border-t border-line pt-6">
          <fieldset aria-describedby="weight-total" className="m-0 min-w-0 border-0 p-0">
            <legend className="text-sm font-semibold">Score weights</legend>
            <p className="mt-1 text-xs leading-5 text-muted-strong">How much each part counts in the study conditions score. They must add up to 1.</p>
            <div className="mt-4 grid gap-x-8 gap-y-5 sm:grid-cols-2">
              {weightFields.map(({ name, label }) => {
                const error = errors.weights?.[name]?.message;
                return <div key={name}>
                  <label htmlFor={`weight-${name}`} className="text-sm font-medium">{label} weight</label>
                  <input id={`weight-${name}`} type="number" inputMode="decimal" min={0} max={1} step={0.01} className={`${inputClassName} mt-2 max-w-40`}
                    aria-invalid={error ? true : undefined} aria-describedby={error ? `weight-${name}-error` : undefined} {...register(`weights.${name}`, { valueAsNumber: true })} />
                  {error && <p id={`weight-${name}-error`} className="mt-1.5 text-xs font-medium text-danger-ink">{error}</p>}
                </div>;
              })}
            </div>
            <p id="weight-total" aria-live="polite" className="mt-4 flex items-center gap-2 text-sm font-medium tabular-nums">
              {balanced ? <Check aria-hidden className="size-4 text-pine" /> : <TriangleAlert aria-hidden className="size-4 text-warning-ink-strong" />}
              Total weight: {total.toFixed(3)} of 1.000{balanced ? '' : '. It must add up to 1.'}
            </p>
            {errors.weights?.message && <p role="alert" className="mt-2 text-xs font-medium text-danger-ink">{errors.weights.message}</p>}
          </fieldset>
        </div>
      </FormSection>
    </fieldset>
    <SaveBar dirty={isDirty} saving={saving} />
  </form>;
}

export function AdminPage() {
  const desk = useDesk();
  const pairing = usePairing();
  const assignments = useAssignments();
  const adminUnlocked = useAdminUnlocked();
  const { hash } = useLocation();

  const checkingAccess = pairing.isLoading && !pairing.disabled && pairing.data === undefined;
  const accessError = pairing.isError && !pairing.disabled && pairing.data === undefined;
  const requiresPin = pairing.data?.pin_set === true && !adminUnlocked;
  const controlsVisible = !checkingAccess && !accessError && !requiresPin;
  const loaded = Boolean(desk.data) && controlsVisible;

  // The Camera section is deep-linked as /settings/admin#camera from other screens.
  useEffect(() => {
    if (hash && loaded) document.getElementById(hash.slice(1))?.scrollIntoView?.({ block: 'start' });
  }, [hash, loaded]);

  return <div className="space-y-6">
    <Link to="/settings" className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-pine no-underline hover:underline"><ArrowLeft aria-hidden className="size-4" />Settings</Link>
    <div>
      <h1 className="font-display text-3xl font-bold tracking-tight">Admin</h1>
      <p className="mt-2 text-sm text-muted-strong">For your guardian: pairing, maintenance and device settings.</p>
    </div>
    {checkingAccess ? (
      <LoadingState variant="card" message="Checking admin access…" />
    ) : accessError ? (
      <ErrorNotice
        action={
          <Button variant="secondary" className="min-h-11" onClick={() => { void pairing.refetch(); }}>
            Retry
          </Button>
        }
      >
        Could not check admin access.
      </ErrorNotice>
    ) : requiresPin ? (
      <AdminPinGate locked={assignments.locked} />
    ) : (
      <>
        {pairing.data?.pin_set === false && (
          <ErrorNotice
            tone="info"
            action={
              <Link to="/setup" className={buttonClasses({ variant: 'secondary', className: 'min-h-11' })}>
                Set up desk PIN
              </Link>
            }
          >
            No desk PIN is set yet.
          </ErrorNotice>
        )}
        {pairing.data?.pin_set === true && adminUnlocked && (
          <Card className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
            <div className="flex items-center gap-2.5 text-sm font-medium text-ink">
              <Unlock aria-hidden className="size-4 shrink-0 text-pine" />
              <span>Admin unlocked</span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Link to="/setup" className={buttonClasses({ variant: 'secondary', className: 'min-h-11' })}>
                Show pairing code
              </Link>
              <Button variant="ghost" className="min-h-11" onClick={clearAdminUnlocked}>
                <Lock aria-hidden />Lock
              </Button>
            </div>
          </Card>
        )}
        {assignments.locked && (
          <ErrorNotice tone="warning">
            Desk settings and camera controls are locked while an assignment is running.
          </ErrorNotice>
        )}
        {desk.data
          ? <EngineSettings key={desk.data.mode} settings={desk.data.settings} />
          : desk.isError ? <EmptyState title="Settings aren’t loading" description="The desk service can’t be reached. They appear once it is." /> : <LoadingState variant="settings" message="Loading settings…" />}
        <CameraSetup />
        {DeveloperSection && isDevBuild() && desk.data && <Suspense fallback={<LoadingState variant="card" />}><DeveloperSection state={desk.data} /></Suspense>}
      </>
    )}
  </div>;
}
