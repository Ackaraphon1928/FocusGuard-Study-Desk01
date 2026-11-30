import type { HTMLAttributes } from 'react';
import { cx } from './cx';

/** A bordered surface for one group of content. Padding is the caller's. Don't nest cards. */
export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cx('rounded-2xl border border-line bg-surface text-ink', className)} {...props} />;
}
