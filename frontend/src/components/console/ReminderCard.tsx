import { Coffee, Crosshair, Droplets, Eye, PersonStanding, Thermometer, Volume2, type LucideIcon } from 'lucide-react';
import { Button } from './Button';
import { cx } from './cx';

export type ReminderKind = 'posture' | 'break' | 'eye' | 'noise' | 'warm' | 'humidity' | 'calibrate';

const icons: Record<ReminderKind, LucideIcon> = {
  posture: PersonStanding, break: Coffee, eye: Eye, noise: Volume2, warm: Thermometer, humidity: Droplets, calibrate: Crosshair,
};

/** A comfort reminder from the student's own rules. Advice, not an error: a card, never a toast. */
export function ReminderCard({ kind, title, body, actionLabel = 'Got it', actionDisabled = false, onAction, secondaryLabel, onSecondary, className }: { kind: ReminderKind; title: string; body: string; actionLabel?: string; actionDisabled?: boolean; onAction?: () => void; secondaryLabel?: string; onSecondary?: () => void; className?: string }) {
  const Icon = icons[kind];
  return <div role="status" aria-live="polite" className={cx('flex flex-wrap items-center gap-3 rounded-xl border border-line bg-surface p-4 text-ink shadow-dialog', className)}>
    <div className="grid size-10 shrink-0 place-items-center rounded-full bg-lime text-on-lime"><Icon aria-hidden className="size-5" /></div>
    <div className="flex min-w-0 flex-1 basis-40 flex-col gap-0.5 text-sm leading-5"><b className="text-[15px]">{title}</b><span className="text-muted-strong">{body}</span></div>
    <div className="flex shrink-0 gap-2">
      {secondaryLabel && <Button variant="secondary" touch onClick={onSecondary}>{secondaryLabel}</Button>}
      <Button touch disabled={actionDisabled} onClick={onAction}>{actionLabel}</Button>
    </div>
  </div>;
}
