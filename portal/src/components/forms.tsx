import type { ReactNode } from 'react';
import { cx } from './ui';

export const controlClasses = 'box-border h-11 w-full rounded-lg border border-line bg-surface px-3 text-[15px] text-ink placeholder:text-muted-strong disabled:opacity-50';

/** A labelled control. The label is the first child of the <label>, so `getByLabelText` finds the control. */
export function Field({ label, hint, error, children, className }: { label: string; hint?: string; error?: string | null; children: ReactNode; className?: string }) {
  return <div className={cx('grid content-start gap-1.5', className)}>
    <label className="grid gap-1.5 text-[13px] font-semibold text-ink">{label}{children}</label>
    {hint && !error && <span className="text-xs leading-5 text-muted-strong">{hint}</span>}
    {error && <span role="alert" className="text-xs leading-5 text-danger-ink">{error}</span>}
  </div>;
}

/** A row with a title, a description and a switch-style checkbox on the right (44 px tap area). */
export function ToggleRow({ title, description, checked, onChange, disabled }: { title: string; description?: string; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean }) {
  return <label className="flex min-h-14 items-start justify-between gap-4 border-b border-line py-3.5 last:border-b-0">
    <span className="grid gap-1">
      <b className="text-[15px] font-semibold text-ink">{title}</b>
      {description && <small className="text-[13px] leading-5 text-muted-strong">{description}</small>}
    </span>
    <input type="checkbox" checked={checked} disabled={disabled} onChange={event => onChange(event.target.checked)} className="mt-0.5 size-[22px] shrink-0" />
  </label>;
}
