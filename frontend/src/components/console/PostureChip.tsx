import { CircleHelp, PersonStanding, UserRoundX, type LucideIcon } from 'lucide-react';
import { postureWords } from '../../lib/format';
import type { Posture } from '../../lib/types';
import { cx } from './cx';

type Look = { tone: string; icon: LucideIcon; real: boolean };

const looks: Record<Posture, Look> = {
  GOOD: { tone: 'bg-sage-light text-pine', icon: PersonStanding, real: true },
  SLOUCH: { tone: 'bg-warning-bg text-warning-ink-strong', icon: PersonStanding, real: true },
  LEAN_FORWARD: { tone: 'bg-warning-bg text-warning-ink-strong', icon: PersonStanding, real: true },
  LEAN_LEFT_RIGHT: { tone: 'bg-warning-bg text-warning-ink-strong', icon: PersonStanding, real: true },
  // Not a posture reading: neutral, never warning-coloured, no confidence.
  NO_PERSON: { tone: 'bg-neutral-bg text-neutral-ink', icon: UserRoundX, real: false },
  UNKNOWN: { tone: 'bg-neutral-bg text-neutral-ink', icon: CircleHelp, real: false },
};

/** The live posture in plain words. `confidence` is 0-1 and shown only for the four real postures. */
export function PostureChip({ label, confidence, className }: { label: Posture; confidence?: number | null; className?: string }) {
  const { tone, icon: Icon, real } = looks[label];
  const percent = real && confidence != null && Number.isFinite(confidence) ? Math.round(Math.min(1, Math.max(0, confidence)) * 100) : null;
  return <span className={cx('inline-flex min-h-7 items-center gap-1.5 rounded-full px-2.5 text-[13px] leading-none font-semibold', tone, className)}>
    <Icon aria-hidden className="size-3.5" />{postureWords[label]}
    {percent !== null && <span title="How sure the desk is" className="font-mono text-xs font-medium tabular-nums opacity-80">{percent}%</span>}
  </span>;
}
