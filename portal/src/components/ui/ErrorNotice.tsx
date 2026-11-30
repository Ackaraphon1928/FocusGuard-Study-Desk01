import type { ReactNode } from 'react';
import { CircleAlert, Info, TriangleAlert } from 'lucide-react';
import { errorText as errorMessage } from '../../lib/api';
import { cx } from './cx';

export type NoticeTone = 'danger' | 'warning' | 'info';

const tones: Record<NoticeTone, { box: string; icon: typeof Info }> = {
  danger: { box: 'border-danger-line bg-danger-bg text-danger-ink', icon: CircleAlert },
  warning: { box: 'border-warning-line bg-warning-bg text-warning-ink-strong', icon: TriangleAlert },
  info: { box: 'border-line bg-info-bg text-info-ink', icon: Info },
};

/**
 * An inline notice for a condition that LASTS (desk unreachable, chair not reporting).
 * One-off errors are toasts (lib/toast.ts). Pass children, or an `error` to show its message; renders nothing when both are empty.
 */
export function ErrorNotice({ children, error, tone = 'warning', action, className }: { children?: ReactNode; error?: unknown; tone?: NoticeTone; action?: ReactNode; className?: string }) {
  const content = children ?? (error ? errorMessage(error) : null);
  if (!content) return null;
  const { box, icon: Icon } = tones[tone];
  return <div role={tone === 'danger' || (children === undefined && error) ? 'alert' : 'status'} className={cx('flex items-start gap-3 rounded-xl border p-4 text-xs leading-6', box, className)}>
    <Icon aria-hidden className="mt-1 size-4 shrink-0" />
    <div className="grid gap-2"><div>{content}</div>{action && <div className="flex flex-wrap gap-2">{action}</div>}</div>
  </div>;
}
