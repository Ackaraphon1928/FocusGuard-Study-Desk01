import type { ReactNode } from 'react';
import type { UseFormRegisterReturn } from 'react-hook-form';
import { Button, Card, cx } from '../console';
import { numericSettingFields, type NumericSettingName } from '../../lib/settings-schema';

export const inputClassName = 'block w-full min-h-11 rounded-lg border border-line bg-surface px-3 py-2 text-sm tabular-nums text-ink disabled:cursor-not-allowed disabled:opacity-50 aria-[invalid=true]:border-danger-ink';

/** One group of settings in a card with a heading. */
export function FormSection({ id, title, description, children }: { id?: string; title: string; description?: string; children: ReactNode }) {
  return <Card id={id} className="scroll-mt-20 p-5 sm:p-6">
    <h2 className="font-display text-xl font-bold tracking-tight">{title}</h2>
    {description && <p className="mt-2 max-w-prose text-sm leading-6 text-muted-strong">{description}</p>}
    <div className="mt-5">{children}</div>
  </Card>;
}

/** A labelled number input with its unit, help line and inline validation message. */
export function NumberField({ name, registration, error }: { name: NumericSettingName; registration: UseFormRegisterReturn; error?: string }) {
  const field = numericSettingFields[name];
  const detail = `${name}-detail`;
  return <div>
    <label htmlFor={name} className="text-sm font-medium text-ink">{field.label}</label>
    <div className="mt-2 flex items-center gap-3">
      <input id={name} type="number" inputMode="decimal" min={field.min} max={field.max} step={field.step} className={cx(inputClassName, 'max-w-40')}
        aria-invalid={error ? true : undefined} aria-describedby={error ? `${name}-error ${detail}` : detail} {...registration} />
      <span aria-hidden className="text-sm text-muted-strong">{field.unit}</span>
    </div>
    <p id={detail} className="mt-1.5 text-xs leading-5 text-muted-strong"><span className="sr-only">Unit: {field.unit}. </span>{field.help}</p>
    {error && <p id={`${name}-error`} className="mt-1.5 text-xs font-medium text-danger-ink">{error}</p>}
  </div>;
}

/** A switch row: title, one-line explanation, native checkbox underneath so it works with forms and screen readers. */
export function ToggleRow({ id, title, description, registration, disabled = false, checked, onChange }: {
  id: string;
  title: string;
  description: string;
  registration?: UseFormRegisterReturn;
  disabled?: boolean;
  checked?: boolean;
  onChange?: (checked: boolean) => void;
}) {
  return <label htmlFor={id} className={cx('flex min-h-14 items-start justify-between gap-5 py-3', disabled ? 'cursor-not-allowed' : 'cursor-pointer')}>
    <span className={cx(disabled && 'opacity-70')}><span className="block text-sm font-semibold text-ink">{title}</span><span id={`${id}-description`} className="mt-1 block max-w-lg text-xs leading-5 text-muted-strong">{description}</span></span>
    <span className={cx('relative mt-0.5 inline-flex shrink-0 items-center', disabled && 'opacity-50')}>
      <input id={id} type="checkbox" role="switch" disabled={disabled} className="peer sr-only" aria-describedby={`${id}-description`}
        {...(registration ?? { checked: checked ?? false, onChange: (event: { target: { checked: boolean } }) => onChange?.(event.target.checked) })} />
      <span aria-hidden className="h-7 w-12 rounded-full bg-muted transition-colors peer-checked:bg-pine peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-pine" />
      <span aria-hidden className="pointer-events-none absolute left-1 size-5 rounded-full bg-surface transition-transform peer-checked:translate-x-5" />
    </span>
  </label>;
}

/** Sticks above the tab bar. The primary button is disabled until something changed. */
export function SaveBar({ dirty, saving }: { dirty: boolean; saving: boolean }) {
  return <div className="sticky bottom-[calc(var(--tabbar-h)+env(safe-area-inset-bottom,0px)+0.75rem)] z-30 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-surface px-5 py-3">
    <p role="status" className="text-sm text-muted-strong">{dirty ? <span className="font-semibold text-ink">Unsaved changes</span> : 'No changes to save'}</p>
    <Button type="submit" touch disabled={!dirty || saving}>{saving ? 'Saving…' : 'Save changes'}</Button>
  </div>;
}
