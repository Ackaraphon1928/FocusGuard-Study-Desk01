import type { ReactNode } from 'react';
import { cx } from './cx';

export type BadgeTone = 'good' | 'warning' | 'danger' | 'info' | 'muted';

const tones: Record<BadgeTone, string> = {
  good: 'bg-sage-light text-pine',
  warning: 'bg-warning-bg text-warning-ink-strong',
  danger: 'bg-danger-bg text-danger-ink',
  info: 'bg-info-bg text-info-ink',
  muted: 'bg-neutral-bg text-neutral-ink',
};

/** A short status word. Always a word, never colour alone. */
export function Badge({ children, tone = 'good', dot = false, className }: { children: ReactNode; tone?: BadgeTone; dot?: boolean; className?: string }) {
  return <span className={cx('inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[10px] leading-[14px] font-medium', tones[tone], className)}>
    {dot && <span aria-hidden className="size-1.5 rounded-full bg-current" />}{children}
  </span>;
}
