import type { ReactNode } from 'react';
import { Lock } from 'lucide-react';
import { cx } from '../console';

export interface LockBannerProps {
  paused?: boolean;
  detail?: string;
  action?: ReactNode;
  className?: string;
}

/** Calm status strip shown whenever an assignment locks desk settings. */
export function LockBanner({ paused = false, detail, action, className }: LockBannerProps) {
  const text = paused
    ? (detail ? `Sharing paused · ${detail}` : 'Sharing paused · settings locked')
    : (detail ? `Assignment running · ${detail}` : 'Assignment running · checks on · settings locked');

  return (
    <div
      role="status"
      className={cx(
        'flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-sm font-medium',
        paused ? 'border-warning-line bg-warning-bg text-warning-ink-strong' : 'border-line bg-sage-light text-pine',
        className,
      )}
    >
      <div className="flex items-center gap-2.5">
        <Lock aria-hidden className="size-4 shrink-0" />
        <span>{text}</span>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}
