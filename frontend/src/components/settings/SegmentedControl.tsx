import { useId } from 'react';
import { cx } from '../console';

export interface SegmentOption<T extends string> { value: T; label: string }

/** A short single-choice control (native radios, so arrow keys and screen readers work). Each segment is at least 44 px tall. */
export function SegmentedControl<T extends string>({ label, value, options, onChange, disabled = false, className }: {
  label: string;
  value: T;
  options: ReadonlyArray<SegmentOption<T>>;
  onChange: (value: T) => void;
  disabled?: boolean;
  className?: string;
}) {
  const name = useId();
  return <div role="radiogroup" aria-label={label} className={cx('inline-flex rounded-xl border border-line bg-canvas p-1', className)}>
    {options.map(option => <label key={option.value} className={cx('relative', disabled && 'opacity-50')}>
      <input type="radio" name={name} value={option.value} checked={value === option.value} disabled={disabled} onChange={() => onChange(option.value)} className="peer sr-only" />
      <span className="flex min-h-11 min-w-20 cursor-pointer items-center justify-center rounded-lg px-4 text-sm font-medium text-muted-strong transition-colors peer-checked:bg-surface peer-checked:font-semibold peer-checked:text-pine peer-checked:shadow-[0_0_0_1px_var(--line)] peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-pine peer-disabled:cursor-not-allowed hover:text-ink">{option.label}</span>
    </label>)}
  </div>;
}
