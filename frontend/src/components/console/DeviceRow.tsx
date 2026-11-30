import type { LucideIcon } from 'lucide-react';
import { Badge, type BadgeTone } from './Badge';
import { cx } from './cx';

export type DeviceStatus = 'ok' | 'warning' | 'error' | 'off';

const looks: Record<DeviceStatus, { icon: string; badge: BadgeTone; label: string }> = {
  ok: { icon: 'bg-sage-light text-pine', badge: 'good', label: 'Working' },
  warning: { icon: 'bg-warning-bg text-warning-ink', badge: 'warning', label: 'Needs attention' },
  error: { icon: 'bg-danger-bg text-danger-ink', badge: 'danger', label: 'Not reporting' },
  off: { icon: 'bg-neutral-bg text-neutral-ink', badge: 'muted', label: 'Not set up' },
};

/** One part of the desk: its status word, the latest value (`detail`) and, when it fails, what to check (`hint`). */
export function DeviceRow({ icon: Icon, name, status, statusLabel, detail, hint, className }: { icon: LucideIcon; name: string; status: DeviceStatus; statusLabel?: string; detail?: string; hint?: string; className?: string }) {
  const look = looks[status];
  return <div className={cx('flex gap-3 border-b border-line py-4 last:border-b-0', className)}>
    <div className={cx('grid size-9 shrink-0 place-items-center rounded-lg', look.icon)}><Icon aria-hidden className="size-[18px]" /></div>
    <div className="flex min-w-0 flex-1 flex-col gap-1">
      <div className="flex items-center justify-between gap-2"><span className="text-[15px] font-semibold">{name}</span><Badge tone={look.badge} dot>{statusLabel ?? look.label}</Badge></div>
      {detail && <p className="m-0 text-[13px] leading-5 tabular-nums">{detail}</p>}
      {hint && <p className="m-0 text-xs leading-[18px] text-muted-strong">{hint}</p>}
    </div>
  </div>;
}
