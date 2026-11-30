import type { LedgerTotals } from '../client';
import { LEDGER_CLASSES, LEDGER_LABELS, LEDGER_ORDER, formatMinutes, ledgerAriaLabel, ledgerSeconds } from '../lib/assignments';
import { cx } from './ui';

const sentenceCase = (text: string) => (text ? text[0]!.toUpperCase() + text.slice(1) : text);

/** Stacked proportional bar of an assignment's time ledger, with an optional legend. */
export function LedgerBar({ totals, size = 'md', showLegend = true, className }: { totals: LedgerTotals | null | undefined; size?: 'md' | 'lg'; showLegend?: boolean; className?: string }) {
  const seconds = ledgerSeconds(totals);
  const segments = LEDGER_ORDER.filter(category => seconds[category] > 0).map(category => ({ category, seconds: seconds[category] }));
  const total = segments.reduce((sum, segment) => sum + segment.seconds, 0);
  return <div className={cx('grid gap-2.5', className)}>
    <div role="img" aria-label={ledgerAriaLabel(totals)} className={cx('flex w-full overflow-hidden rounded-full bg-neutral-bg', size === 'lg' ? 'h-4' : 'h-2.5')}>
      {segments.map(({ category, seconds: value }) => (
        <span key={category} data-category={category} className={cx('block h-full shrink-0', LEDGER_CLASSES[category])} style={{ width: `${(value / total) * 100}%` }} />
      ))}
    </div>
    {showLegend && segments.length > 0 && <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1.5 p-0 text-xs leading-5">
      {segments.map(({ category, seconds: value }) => <li key={category} className="inline-flex items-center gap-1.5">
        <span aria-hidden className={cx('size-2.5 shrink-0 rounded-full', LEDGER_CLASSES[category])} />
        <span className="text-ink">{sentenceCase(LEDGER_LABELS[category])}</span>
        <span className="tabular-nums text-muted-strong">{formatMinutes(value)}</span>
      </li>)}
    </ul>}
  </div>;
}
