import { ShieldOff } from 'lucide-react';
import type { CheckStatus } from '../../client';
import { cx } from '../console';

export interface CheckIndicatorProps {
  status: CheckStatus | undefined;
  className?: string;
}

/** Lasting inline notice when AI checks are turned off for this desk (D15). */
export function CheckIndicator({ status, className }: CheckIndicatorProps) {
  if (!status || status.ai_images !== false) return null;
  return (
    <p
      role="status"
      className={cx(
        'flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium border border-line bg-neutral-bg text-neutral-ink',
        className,
      )}
    >
      <ShieldOff aria-hidden className="size-4 shrink-0" />
      AI checks are off for this desk
    </p>
  );
}
