import { Eye, ScanSearch, ShieldOff } from 'lucide-react';
import type { CheckStatus } from '../../client';
import { cx } from '../console';

export interface CheckIndicatorProps {
  status: CheckStatus | undefined;
  className?: string;
}

/** What the desk check is doing right now, in words. Quiet (nothing shown) while no check is open. */
export function CheckIndicator({ status, className }: CheckIndicatorProps) {
  if (!status) return null;
  const base = 'flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium';

  if (status.state === 'idle') {
    if (status.ai_images) return null;
    return (
      <p role="status" className={cx(base, 'border border-line bg-neutral-bg text-neutral-ink', className)}>
        <ShieldOff aria-hidden className="size-4 shrink-0" />
        AI checks are off for this desk
      </p>
    );
  }

  const sent = status.state === 'sent_to_cloud';
  const Icon = status.by_guardian ? Eye : ScanSearch;
  return (
    <p role="status" aria-live="polite" className={cx(base, 'bg-info-bg text-info-ink', className)}>
      <Icon aria-hidden className="size-4 shrink-0" />
      <span>{sent ? 'Sent to cloud AI' : 'Checking…'}</span>
      {status.by_guardian && <span className="font-normal">Your guardian asked for a look</span>}
    </p>
  );
}
