import type { LucideIcon } from 'lucide-react';
import { cx } from './cx';

/**
 * One live desk value. `value` null (or not a finite number) reads "No reading": missing data is never shown as 0.
 * `hint` says what the number means ("dBFS, relative", "estimate from the camera").
 */
export function ReadingTile({ label, value, unit, hint, icon: Icon, tone = 'default', className }: { label: string; value: string | number | null; unit?: string; hint?: string; icon?: LucideIcon; tone?: 'default' | 'warning'; className?: string }) {
  const missing = value === null || (typeof value === 'number' && !Number.isFinite(value));
  const warning = tone === 'warning' && !missing;
  return <div className={cx('flex min-w-0 flex-col gap-1.5 rounded-xl border p-4', warning ? 'border-warning-line bg-warning-bg' : 'border-line bg-surface', className)}>
    <div className="flex items-center gap-1.5 text-xs font-semibold text-muted-strong">{Icon && <Icon aria-hidden className="size-3.5 text-pine" />}{label}</div>
    {missing
      ? <div className="text-[15px] leading-[30px] font-medium text-muted-strong">No reading</div>
      : <div className={cx('font-display text-[26px] leading-[30px] font-bold tabular-nums', warning ? 'text-warning-ink-strong' : 'text-ink')}>{value}{unit && <span className="ml-1 font-sans text-sm leading-none font-medium text-muted-strong">{unit}</span>}</div>}
    {hint && <p className="m-0 text-xs leading-[18px] text-muted-strong">{hint}</p>}
  </div>;
}
