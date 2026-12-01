import type { CSSProperties } from 'react';
import { cx } from './cx';

/** Pulsing skeleton block used to reserve layout geometry while data loads. */
export function Skeleton({ className, style }: { className?: string; style?: CSSProperties }) {
  return <div aria-hidden="true" style={style} className={cx('animate-pulse motion-reduce:animate-none rounded-lg bg-line/75', className)} />;
}
